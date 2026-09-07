"""Open-source explorer (FR-F1..F4): public repo analysis, mind map, contribution opportunities.

No auth. Public repositories only. Results cached 24h so repeat visits cost no GitHub quota.
Difficulty classification is rule-based (transparent, deterministic); LLM assist is a later,
optional refinement per PRD 5.3.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    ForbiddenError,
    GitHubRateLimited,
    KIOError,
    NotFoundError,
    ValidationFailed,
)
from app.models import ContributionOpportunity, PublicRepoAnalysis
from app.services.github_client import GitHubClientFactory

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OpportunityMatch:
    """One ranked opportunity plus the skills that put it there (FR-F5)."""

    opportunity: ContributionOpportunity
    matched_skills: list[str]


# ---------------------------------------------------------------- url parsing

_REPO_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?$"
)
_SHORT_RE = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


def parse_repo_url(value: str) -> tuple[str, str]:
    text = value.strip()
    m = _REPO_RE.match(text) or _SHORT_RE.match(text)
    if not m:
        raise ValidationFailed(
            "Enter a public GitHub repository URL like https://github.com/owner/repo",
            details={"repo_url": value},
        )
    owner, name = m.group(1), m.group(2)
    if owner in {"orgs", "settings", "topics", "search"} or name.startswith("."):
        raise ValidationFailed(
            "That does not look like a repository URL", details={"repo_url": value}
        )
    return owner, name


def canonical_url(owner: str, name: str) -> str:
    return f"https://github.com/{owner}/{name}"


# ---------------------------------------------------------------- heuristics

ROLE_RULES: list[tuple[str, frozenset[str]]] = [
    (
        "tests",
        frozenset({"test", "tests", "__tests__", "spec", "specs", "e2e", "testing", "fixtures"}),
    ),
    (
        "docs",
        frozenset(
            {"docs", "doc", "documentation", "examples", "example", "samples", "guides", "wiki"}
        ),
    ),
    (
        "infra",
        frozenset(
            {
                ".github",
                "ci",
                ".circleci",
                "scripts",
                "script",
                "deploy",
                "deployment",
                "docker",
                "infra",
                "terraform",
                "k8s",
                "helm",
                "build",
                "tools",
                "tooling",
                ".devcontainer",
                "ansible",
            }
        ),
    ),
    (
        "frontend",
        frozenset(
            {
                "frontend",
                "web",
                "client",
                "ui",
                "app",
                "pages",
                "components",
                "public",
                "static",
                "assets",
                "styles",
                "views",
                "templates",
                "www",
                "site",
            }
        ),
    ),
    (
        "backend",
        frozenset(
            {
                "backend",
                "server",
                "api",
                "services",
                "service",
                "core",
                "internal",
                "pkg",
                "cmd",
                "handlers",
                "controllers",
                "models",
                "routes",
                "workers",
                "jobs",
                "db",
                "database",
                "migrations",
            }
        ),
    ),
    ("config", frozenset({"config", "configs", "conf", "settings", ".vscode", ".idea"})),
]

FRAMEWORK_FILES: list[tuple[str, str]] = [
    ("next.config.js", "Next.js"),
    ("next.config.mjs", "Next.js"),
    ("next.config.ts", "Next.js"),
    ("nuxt.config.js", "Nuxt"),
    ("nuxt.config.ts", "Nuxt"),
    ("angular.json", "Angular"),
    ("vite.config.js", "Vite"),
    ("vite.config.ts", "Vite"),
    ("svelte.config.js", "Svelte"),
    ("remix.config.js", "Remix"),
    ("astro.config.mjs", "Astro"),
    ("gatsby-config.js", "Gatsby"),
    ("package.json", "Node.js"),
    ("tsconfig.json", "TypeScript"),
    ("tailwind.config.js", "Tailwind CSS"),
    ("tailwind.config.ts", "Tailwind CSS"),
    ("pyproject.toml", "Python"),
    ("setup.py", "Python"),
    ("requirements.txt", "Python"),
    ("manage.py", "Django"),
    ("Pipfile", "Python"),
    ("poetry.lock", "Poetry"),
    ("go.mod", "Go"),
    ("Cargo.toml", "Rust"),
    ("pom.xml", "Maven / JVM"),
    ("build.gradle", "Gradle / JVM"),
    ("build.gradle.kts", "Gradle / JVM"),
    ("Gemfile", "Ruby"),
    ("composer.json", "PHP"),
    ("mix.exs", "Elixir"),
    ("pubspec.yaml", "Flutter / Dart"),
    ("Package.swift", "Swift"),
    ("CMakeLists.txt", "CMake"),
    ("Makefile", "Make"),
    ("Dockerfile", "Docker"),
    ("docker-compose.yml", "Docker Compose"),
    ("docker-compose.yaml", "Docker Compose"),
    ("serverless.yml", "Serverless"),
    ("vercel.json", "Vercel"),
    ("netlify.toml", "Netlify"),
    ("fly.toml", "Fly.io"),
    ("render.yaml", "Render"),
    ("Procfile", "Heroku"),
    ("prisma/schema.prisma", "Prisma"),
    ("alembic.ini", "Alembic"),
    (".github/workflows", "GitHub Actions"),
    ("jest.config.js", "Jest"),
    ("vitest.config.ts", "Vitest"),
    ("pytest.ini", "pytest"),
    ("tox.ini", "tox"),
    ("Cargo.lock", "Rust"),
    ("deno.json", "Deno"),
    ("bun.lockb", "Bun"),
    ("pnpm-lock.yaml", "pnpm"),
]

KEY_FILE_NAMES = (
    "README.md",
    "README.rst",
    "README",
    # Contribution guides are not always Markdown at the root - Flask's is CONTRIBUTING.rst,
    # and many projects hide theirs in .github/. Guidance (FR-F6) points at whichever exists.
    "CONTRIBUTING.md",
    "CONTRIBUTING.rst",
    "CONTRIBUTING",
    ".github/CONTRIBUTING.md",
    "docs/CONTRIBUTING.md",
    "LICENSE",
    "LICENSE.md",
    "CODE_OF_CONDUCT.md",
    "CODE_OF_CONDUCT.rst",
    "SECURITY.md",
    "CHANGELOG.md",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "go.mod",
    "Cargo.toml",
)

BEGINNER_LABELS = {
    "good first issue",
    "good-first-issue",
    "goodfirstissue",
    "beginner",
    "beginner-friendly",
    "easy",
    "starter",
    "first-timers-only",
    "first timers only",
    "newcomer",
    "documentation",
    "docs",
    "typo",
    "low-hanging-fruit",
    "e-easy",
    "difficulty: easy",
    "level: easy",
}
ADVANCED_LABELS = {
    "breaking change",
    "breaking-change",
    "architecture",
    "performance",
    "security",
    "refactor",
    "refactoring",
    "rfc",
    "design",
    "epic",
    "hard",
    "complex",
    "difficulty: hard",
    "level: hard",
    "e-hard",
    "needs-design",
    "core",
    "compiler",
    "kernel",
}
ADVANCED_TITLE_WORDS = (
    "rewrite",
    "migrate",
    "migration",
    "architecture",
    "race condition",
    "deadlock",
    "memory leak",
    "concurrency",
    "rfc",
    "redesign",
    "overhaul",
    "protocol",
    "scheduler",
)
BEGINNER_TITLE_WORDS = (
    "typo",
    "readme",
    "docs",
    "documentation",
    "spelling",
    "broken link",
    "rename",
    "add example",
    "comment",
)

SKILL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "docs": ("doc", "readme", "typo", "guide", "tutorial", "wiki"),
    "testing": ("test", "coverage", "flaky", "spec", "e2e", "ci fail"),
    "ui": (
        "ui",
        "css",
        "layout",
        "button",
        "style",
        "responsive",
        "dark mode",
        "accessib",
        "a11y",
        "component",
    ),
    "api": ("api", "endpoint", "http", "rest", "graphql", "webhook", "sdk"),
    "ci": ("ci", "workflow", "github action", "pipeline", "build fail", "release"),
    "performance": ("perf", "slow", "latency", "memory", "optimi", "cache"),
    "security": ("security", "vuln", "cve", "xss", "injection", "auth", "token", "permission"),
    "database": ("database", "sql", "migration", "query", "postgres", "sqlite", "mongo", "redis"),
    "cli": ("cli", "command line", "flag", "argparse", "terminal"),
    "i18n": ("i18n", "translation", "locale", "localization"),
    "devops": ("docker", "kubernetes", "k8s", "helm", "deploy", "terraform"),
}


def _role_for_dir(name: str) -> str:
    lowered = name.lower()
    for role, names in ROLE_RULES:
        if lowered in names:
            return role
    return "source"


@dataclass
class _DirNode:
    path: str
    depth: int
    files: int = 0
    children: dict[str, _DirNode] = field(default_factory=dict)
    languages: Counter[str] = field(default_factory=Counter)


EXT_LANG = {
    "py": "Python",
    "ts": "TypeScript",
    "tsx": "TypeScript",
    "js": "JavaScript",
    "jsx": "JavaScript",
    "mjs": "JavaScript",
    "go": "Go",
    "rs": "Rust",
    "java": "Java",
    "kt": "Kotlin",
    "rb": "Ruby",
    "php": "PHP",
    "cs": "C#",
    "cpp": "C++",
    "cc": "C++",
    "c": "C",
    "h": "C",
    "swift": "Swift",
    "m": "Objective-C",
    "scala": "Scala",
    "ex": "Elixir",
    "exs": "Elixir",
    "dart": "Dart",
    "sh": "Shell",
    "bash": "Shell",
    "md": "Markdown",
    "yml": "YAML",
    "yaml": "YAML",
    "json": "JSON",
    "toml": "TOML",
    "html": "HTML",
    "css": "CSS",
    "scss": "SCSS",
    "sql": "SQL",
    "vue": "Vue",
    "svelte": "Svelte",
}


def build_structure(
    meta: dict[str, Any], tree: dict[str, Any], languages: dict[str, int], max_files: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pure function: GitHub payloads -> (structure_json, mind_map_data)."""
    entries = [e for e in tree.get("tree", []) if isinstance(e, dict)]
    blobs = [e for e in entries if e.get("type") == "blob"]
    dirs = [e for e in entries if e.get("type") == "tree"]
    truncated = bool(tree.get("truncated")) or len(blobs) > max_files
    blobs = blobs[:max_files]
    paths = {str(e.get("path", "")) for e in entries}

    root = _DirNode(path="", depth=0)
    max_depth = 0
    for b in blobs:
        path = str(b.get("path", ""))
        parts = path.split("/")
        max_depth = max(max_depth, len(parts) - 1)
        ext = parts[-1].rsplit(".", 1)[-1].lower() if "." in parts[-1] else ""
        lang = EXT_LANG.get(ext)
        node = root
        node.files += 1
        if lang:
            node.languages[lang] += 1
        for i, part in enumerate(parts[:-1]):
            child = node.children.get(part)
            if child is None:
                child = _DirNode(path="/".join(parts[: i + 1]), depth=i + 1)
                node.children[part] = child
            child.files += 1
            if lang:
                child.languages[lang] += 1
            node = child

    total_bytes = sum(languages.values()) or 1
    lang_rows = [
        {"name": k, "bytes": v, "percent": round(v * 100 / total_bytes, 1)}
        for k, v in sorted(languages.items(), key=lambda kv: -kv[1])
    ]
    frameworks: list[str] = []
    for marker, fw in FRAMEWORK_FILES:
        present = marker in paths or (
            marker.endswith("workflows") and any(p.startswith(marker + "/") for p in paths)
        )
        if present and fw not in frameworks:
            frameworks.append(fw)
    key_files = [p for p in KEY_FILE_NAMES if p in paths]
    root_files = sum(1 for b in blobs if "/" not in str(b.get("path", "")))

    top_level = [
        {"path": c.path, "files": c.files, "role": _role_for_dir(name), "depth": 1}
        for name, c in sorted(root.children.items(), key=lambda kv: -kv[1].files)
    ]

    structure = {
        "version": 1,
        "repo": {
            "full_name": meta.get("full_name"),
            "description": meta.get("description"),
            "default_branch": meta.get("default_branch") or "main",
            "stars": meta.get("stargazers_count", 0),
            "forks": meta.get("forks_count", 0),
            "open_issues": meta.get("open_issues_count", 0),
            "license": (meta.get("license") or {}).get("spdx_id")
            if isinstance(meta.get("license"), dict)
            else None,
            "topics": list(meta.get("topics") or [])[:12],
            "primary_language": meta.get("language"),
            "html_url": meta.get("html_url"),
            "pushed_at": meta.get("pushed_at"),
        },
        "stats": {
            "files": len(blobs),
            "dirs": len(dirs),
            "root_files": root_files,
            "max_depth": max_depth,
            "truncated": truncated,
        },
        "languages": lang_rows,
        "frameworks": frameworks,
        "top_level": top_level,
        "key_files": key_files,
        "generated_at": datetime.now(UTC).isoformat(),
    }

    # ---- mind map: root -> top-level dirs -> biggest subdirs; capped for readability (NFR-2)
    node_limit = 140
    nodes: list[dict[str, Any]] = [
        {
            "id": "root",
            "label": str(meta.get("name") or "repo"),
            "type": "root",
            "role": "root",
            "files": len(blobs),
            "depth": 0,
            "path": "",
        }
    ]
    edges: list[dict[str, str]] = []
    level1 = sorted(root.children.values(), key=lambda c: -c.files)[:40]
    for c in level1:
        nid = f"d:{c.path}"
        top_lang = c.languages.most_common(1)[0][0] if c.languages else None
        nodes.append(
            {
                "id": nid,
                "label": c.path.rsplit("/", 1)[-1],
                "type": "dir",
                "role": _role_for_dir(c.path.rsplit("/", 1)[-1]),
                "files": c.files,
                "depth": 1,
                "path": c.path,
                "language": top_lang,
            }
        )
        edges.append({"source": "root", "target": nid})
    if root_files:
        nodes.append(
            {
                "id": "f:root",
                "label": f"{root_files} root files",
                "type": "files",
                "role": "config",
                "files": root_files,
                "depth": 1,
                "path": "",
            }
        )
        edges.append({"source": "root", "target": "f:root"})
    for c in level1:
        if len(nodes) >= node_limit:
            break
        parent_role = _role_for_dir(c.path.rsplit("/", 1)[-1])
        for sub in sorted(c.children.values(), key=lambda s: -s.files)[:6]:
            if len(nodes) >= node_limit:
                break
            sid = f"d:{sub.path}"
            sub_name = sub.path.rsplit("/", 1)[-1]
            role = _role_for_dir(sub_name)
            top_lang = sub.languages.most_common(1)[0][0] if sub.languages else None
            nodes.append(
                {
                    "id": sid,
                    "label": sub_name,
                    "type": "dir",
                    "role": role if role != "source" else parent_role,
                    "files": sub.files,
                    "depth": 2,
                    "path": sub.path,
                    "language": top_lang,
                }
            )
            edges.append({"source": f"d:{c.path}", "target": sid})
    for kf in key_files[:6]:
        if len(nodes) >= node_limit + 8:
            break
        nodes.append(
            {
                "id": f"k:{kf}",
                "label": kf,
                "type": "file",
                "role": "docs"
                if kf.upper().startswith(
                    ("README", "CONTRIB", "CODE_OF", "SECURITY", "CHANGELOG", "LICENSE")
                )
                else "config",
                "files": 1,
                "depth": 1,
                "path": kf,
            }
        )
        edges.append({"source": "root", "target": f"k:{kf}"})

    mind_map = {
        "version": 1,
        "nodes": nodes,
        "edges": edges,
        "meta": {"node_limit": node_limit, "truncated": truncated or len(root.children) > 40},
    }
    return structure, mind_map


def classify_issue(
    issue: dict[str, Any], primary_language: str | None
) -> tuple[str, list[str], str]:
    """Rule-based difficulty + skill tags. Returns (difficulty, tags, reason)."""
    labels = [
        str(lb.get("name", "") if isinstance(lb, dict) else lb).lower()
        for lb in issue.get("labels") or []
    ]
    title = str(issue.get("title") or "").lower()
    body = str(issue.get("body") or "")
    body_len = len(body)
    text = f"{title} {body[:2000].lower()}"

    tags: list[str] = []
    for skill, words in SKILL_KEYWORDS.items():
        if any(w in text for w in words) or any(w in lb for lb in labels for w in words):
            tags.append(skill)
    if primary_language:
        tags.append(primary_language.lower())
    for lb in labels:
        cleaned = lb.replace("area:", "").replace("kind/", "").strip()
        if (
            cleaned
            and cleaned not in BEGINNER_LABELS
            and cleaned not in ADVANCED_LABELS
            and cleaned not in {"bug", "enhancement", "help wanted", "question"}
            and len(cleaned) <= 24
        ):
            tags.append(cleaned)
    tags = list(dict.fromkeys(tags))[:8]

    if any(lb in BEGINNER_LABELS for lb in labels):
        return "beginner", tags, "labelled as a beginner-friendly issue"
    if any(lb in ADVANCED_LABELS for lb in labels):
        return "advanced", tags, "labelled as architecture/performance/security-level work"
    if any(w in title for w in ADVANCED_TITLE_WORDS):
        return "advanced", tags, "title indicates a cross-cutting or systems-level change"
    if body_len > 2500:
        return "advanced", tags, "long, detailed issue - likely multi-file scope"
    if any(w in title for w in BEGINNER_TITLE_WORDS) and body_len < 800:
        return "beginner", tags, "small, well-scoped change (docs/typo/rename)"
    return "intermediate", tags, "typical bug or enhancement with moderate scope"


# ---------------------------------------------------------------- quota guard


class FreshAnalysisBudget:
    """Process-local sliding window over an hour, protecting one free-tier quota.

    The explorer is unauthenticated, so every expensive path behind it - a fresh GitHub
    analysis, a fresh guidance generation - needs a ceiling that costs nothing to enforce
    (NFR-10). Callers supply the message and error their quota deserves.
    """

    def __init__(
        self,
        per_hour: int,
        *,
        message: str = (
            "Explorer is busy - fresh analyses are limited to protect GitHub's free quota. "
            "Try a cached repo or retry later."
        ),
        error: type[KIOError] = GitHubRateLimited,
    ) -> None:
        self.per_hour = per_hour
        self._message = message
        self._error = error
        self._stamps: list[float] = []
        self._lock = threading.Lock()

    def take(self) -> None:
        now = time.monotonic()
        with self._lock:
            self._stamps = [t for t in self._stamps if now - t < 3600]
            if len(self._stamps) >= self.per_hour:
                retry = int(3600 - (now - self._stamps[0])) + 1
                raise self._error(
                    self._message,
                    details={"retry_after_seconds": retry, "fresh_per_hour": self.per_hour},
                )
            self._stamps.append(now)


# ---------------------------------------------------------------- service


class PublicRepoService:
    def __init__(self, settings: Settings, factory: GitHubClientFactory) -> None:
        self._settings = settings
        self._factory = factory
        per_hour = settings.public_fresh_analyses_per_hour * (25 if factory.has_server_token else 1)
        self.budget = FreshAnalysisBudget(per_hour)

    # ---- cache ----------------------------------------------------------------------

    def get_cached(self, db: Session, owner: str, name: str) -> PublicRepoAnalysis | None:
        return db.execute(
            select(PublicRepoAnalysis).where(
                PublicRepoAnalysis.repo_url == canonical_url(owner, name)
            )
        ).scalar_one_or_none()

    def is_fresh(self, row: PublicRepoAnalysis) -> bool:
        cached_at = row.cached_at if row.cached_at.tzinfo else row.cached_at.replace(tzinfo=UTC)
        return datetime.now(UTC) - cached_at < timedelta(
            hours=self._settings.public_cache_ttl_hours
        )

    # ---- analysis -------------------------------------------------------------------

    async def analyze(
        self, db: Session, repo_url: str, *, force: bool = False
    ) -> tuple[PublicRepoAnalysis, bool]:
        """Return (analysis, from_cache)."""
        owner, name = parse_repo_url(repo_url)
        row = self.get_cached(db, owner, name)
        if row is not None and not force and self.is_fresh(row):
            return row, True

        self.budget.take()
        client = self._factory.public()
        full_name = f"{owner}/{name}"
        try:
            meta = await client.get_repo(full_name)
        except NotFoundError as exc:
            raise NotFoundError(
                f"Repository {full_name} was not found on GitHub (or it is private)"
            ) from exc
        if meta.get("private"):
            raise ForbiddenError(
                "The explorer analyzes public repositories only", details={"repo": full_name}
            )
        # canonical owner/name (handles renames / case)
        owner = str(meta.get("owner", {}).get("login") or owner)
        name = str(meta.get("name") or name)
        full_name = f"{owner}/{name}"

        branch = str(meta.get("default_branch") or "main")
        tree = await client.get_tree(full_name, branch)
        languages = await client.get_languages(full_name)
        issues = await client.list_open_issues(full_name, per_page=50)

        structure, mind_map = build_structure(
            meta, tree, languages, self._settings.public_max_files
        )

        row = self.get_cached(db, owner, name)
        if row is None:
            row = PublicRepoAnalysis(
                repo_url=canonical_url(owner, name),
                owner=owner,
                name=name,
                structure_json=structure,
                mind_map_data=mind_map,
            )
            db.add(row)
        else:
            row.structure_json = structure
            row.mind_map_data = mind_map
            row.cached_at = datetime.now(UTC)
            row.opportunities.clear()
        db.flush()

        primary = structure["repo"].get("primary_language")
        for issue in issues:
            difficulty, tags, reason = classify_issue(issue, primary)
            created = issue.get("created_at")
            body = str(issue.get("body") or "").strip()
            row.opportunities.append(
                ContributionOpportunity(
                    number=int(issue.get("number", 0)),
                    title=str(issue.get("title") or "")[:500],
                    issue_url=str(issue.get("html_url") or ""),
                    difficulty=difficulty,
                    skills_tags={"tags": tags},
                    labels={
                        "labels": [
                            str(lb.get("name", "")) if isinstance(lb, dict) else str(lb)
                            for lb in issue.get("labels") or []
                        ]
                    },
                    reason=reason,
                    body_excerpt=body[:2000] or None,
                    comments=int(issue.get("comments", 0) or 0),
                    created_at_github=datetime.fromisoformat(str(created).replace("Z", "+00:00"))
                    if created
                    else None,
                )
            )
        db.commit()
        db.refresh(row)
        log.info(
            "public analysis %s files=%s issues=%s",
            full_name,
            structure["stats"]["files"],
            len(issues),
        )
        return row, False

    async def get_or_analyze(self, db: Session, repo: str) -> PublicRepoAnalysis:
        row, _ = await self.analyze(db, repo)
        return row

    @staticmethod
    def match(
        row: PublicRepoAnalysis,
        difficulty: str | None = None,
        skills: Sequence[str] = (),
    ) -> list[OpportunityMatch]:
        """Rank open issues against the visitor's skills (FR-F5).

        With no skills given this is the plain listing, easiest first. With skills given only
        issues sharing at least one tag survive - an irrelevant skill returns nothing rather
        than a noisy full list - and they are ordered by how many of those skills overlap.
        Ordering is a pure function of the inputs, so the same query always ranks the same.
        """
        wanted = list(dict.fromkeys(s.strip().lower() for s in skills if s and s.strip()))
        items = list(row.opportunities)
        if difficulty:
            items = [o for o in items if o.difficulty == difficulty]

        matches: list[OpportunityMatch] = []
        for o in items:
            tags = [t.lower() for t in (o.skills_tags or {}).get("tags", []) or []]
            matched = [w for w in wanted if w in tags]
            if wanted and not matched:
                continue
            matches.append(OpportunityMatch(opportunity=o, matched_skills=matched))

        order = {"beginner": 0, "intermediate": 1, "advanced": 2}
        matches.sort(
            key=lambda m: (
                -len(m.matched_skills),
                order.get(m.opportunity.difficulty, 9),
                -m.opportunity.comments,
                m.opportunity.number,
            )
        )
        return matches

    @classmethod
    def opportunities(
        cls, row: PublicRepoAnalysis, difficulty: str | None = None, skill: str | None = None
    ) -> list[ContributionOpportunity]:
        """Backward-compatible single-skill view over `match`."""
        skills = [skill] if skill else []
        return [m.opportunity for m in cls.match(row, difficulty=difficulty, skills=skills)]

    @staticmethod
    def summary(row: PublicRepoAnalysis) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for o in row.opportunities:
            counts[o.difficulty] += 1
        return {
            "beginner": counts["beginner"],
            "intermediate": counts["intermediate"],
            "advanced": counts["advanced"],
            "total": len(row.opportunities),
        }
