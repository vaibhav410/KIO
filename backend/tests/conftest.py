from __future__ import annotations

import base64
import io
import json
import tarfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.provider import FakeProvider
from app.core.auth import SessionClaims
from app.core.config import Settings
from app.core.crypto import generate_key
from app.core.errors import UnauthorizedError
from app.core.resilience import breakers
from app.db import Database
from app.main import create_app
from app.models import Base
from app.services.jobs import InlineJobRunner

GITHUB_API = "https://api.github.test"
GITHUB_WEB = "https://github.test"
RAW_TOKEN = "gho_" + "x" * 36


class FakeVerifier:
    """Accepts tokens of the form 'user:<clerk_id>'; everything else is invalid."""

    def verify(self, token: str) -> SessionClaims:
        if token.startswith("user:"):
            return SessionClaims(sub=token[5:], exp=int(time.time()) + 300, iat=int(time.time()))
        raise UnauthorizedError("invalid session token")


SAMPLE_REPO: dict[str, str] = {
    "README.md": "# hello-world\n",
    "pyproject.toml": "[project]\nname='hello'\n[tool.pytest.ini_options]\naddopts='-q'\n",
    "package.json": '{"name":"web","scripts":{"test":"vitest run"}}',
    ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: pytest -q --cov=app\n",
    "app/__init__.py": "",
    "app/models/__init__.py": "",
    "app/models/order.py": "class Order:\n    total: float = 0.0\n\n\nclass Coupon:\n    amount: float = 0.0\n\n    def expired(self) -> bool:\n        return False\n",
    "app/api/__init__.py": "",
    "app/api/coupons.py": "from app.models.order import Coupon, Order\nfrom app.services.pricing import apply_discount\n\nrouter = type('R', (), {'post': lambda self, p: (lambda f: f)})()\n\n\n@router.post('/coupons/redeem')\ndef redeem(order: Order, code: str) -> Order:\n    coupon = Coupon()\n    order.total = apply_discount(order.total, coupon)\n    if coupon.expired():\n        raise ValueError(code)\n    return order\n",
    "app/api/routes.py": "from app.api.coupons import redeem\n\nALL = [redeem]\n",
    "app/services/__init__.py": "",
    "app/services/pricing.py": "from app.models.order import Coupon\n\n\ndef apply_discount(total: float, coupon: Coupon) -> float:\n    return max(0.0, total - coupon.amount)\n",
    "tests/__init__.py": "",
    "tests/test_coupons.py": "from app.api.coupons import redeem\n\n\ndef test_redeem():\n    assert redeem\n",
    "web/src/lib/utils.ts": "export function cn(...a: string[]) { return a.join(' ') }\n",
    "web/src/lib/api.ts": "import { cn } from './utils'\nexport async function apiRequest(path: string) { return cn(path) }\nexport const API_URL = 'x'\n",
    "web/src/lib/api.test.ts": "import { apiRequest } from './api'\ntest('x', () => apiRequest('/'))\n",
    "web/src/app/api/health/route.ts": "export async function GET() { return new Response('ok') }\n",
    "web/src/server.ts": "const app: any = {}\napp.get('/ping', () => 'pong')\n",
    "assets/logo.png": "\x89PNG binary",
}


def build_tarball(files: dict[str, str], root: str = "octocat-hello-world-abc123") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, text in files.items():
            data = text.encode("utf-8", errors="replace")
            info = tarfile.TarInfo(name=f"{root}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


COUPONS_PATCH = "@@ -6,7 +6,8 @@ router = type('R', (), {'post': lambda self, p: (lambda f: f)})()\n @router.post('/coupons/redeem')\n def redeem(order: Order, code: str) -> Order:\n     coupon = Coupon()\n-    order.total -= coupon.amount\n+    order.total = apply_discount(order.total, coupon)\n+    # applied before expiry check\n     if coupon.expired():\n         raise ValueError(code)\n     return order\n"


@dataclass
class FakeGitHub:
    """Scriptable GitHub API behind httpx.MockTransport."""

    user: dict[str, Any] = field(
        default_factory=lambda: {
            "id": 4242,
            "login": "octocat",
            "avatar_url": "https://img/octo.png",
        }
    )
    repos: list[dict[str, Any]] = field(default_factory=list)
    fail_with: int | None = None  # force a status for API calls
    rate_limited: bool = False
    calls: list[str] = field(default_factory=list)
    etag: str = '"etag-1"'
    token_seen: list[str] = field(default_factory=list)
    public_repos: dict[str, dict[str, Any]] = field(default_factory=dict)
    tree: list[dict[str, Any]] = field(default_factory=list)
    tree_truncated: bool = False
    issues: list[dict[str, Any]] = field(default_factory=list)
    sample_files: dict[str, str] = field(default_factory=lambda: dict(SAMPLE_REPO))
    created_pulls: list[dict[str, Any]] = field(default_factory=list)
    blobs: list[dict[str, Any]] = field(default_factory=list)
    trees: list[dict[str, Any]] = field(default_factory=list)
    commits: list[dict[str, Any]] = field(default_factory=list)
    refs: list[dict[str, Any]] = field(default_factory=list)
    comments: list[dict[str, Any]] = field(default_factory=list)
    pull_files: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.public_repos:
            self.public_repos = {
                "octocat/hello-world": _public_repo("octocat", "hello-world"),
                "octocat/secret": {**_public_repo("octocat", "secret"), "private": True},
            }
        if not self.tree:
            dirs = {
                "src",
                "src/app",
                "src/lib",
                "backend",
                "backend/app",
                "backend/app/api",
                "tests",
                "docs",
                ".github",
                ".github/workflows",
            }
            files = [
                "README.md",
                "package.json",
                "pyproject.toml",
                "src/app/page.tsx",
                "src/app/layout.tsx",
                "src/lib/api.ts",
                "backend/app/main.py",
                "backend/app/api/routes.py",
                "tests/test_api.py",
                "docs/guide.md",
                ".github/workflows/ci.yml",
            ]
            self.tree = [{"path": p, "type": "tree"} for p in sorted(dirs)] + [
                {"path": p, "type": "blob"} for p in files
            ]
        if not self.issues:
            self.issues = [
                _issue(
                    1,
                    "Fix typo in README",
                    ["good first issue", "documentation"],
                    "Small typo on line 3.",
                ),
                _issue(
                    2,
                    "Add retry to fetch helper",
                    ["enhancement"],
                    "The fetch helper should retry on 5xx with backoff. " * 5,
                ),
                _issue(3, "Rewrite scheduler to avoid race condition", ["bug"], "x" * 3000),
                _issue(
                    4, "Security: token leaks in logs", ["security"], "Tokens appear in debug logs."
                ),
                {
                    **_issue(5, "PR not an issue", [], ""),
                    "pull_request": {"url": "https://api.github.test/pulls/5"},
                },
            ]
        if not self.repos:
            self.repos = [
                _repo(1001, "octocat", "hello-world", private=False, language="Python"),
                _repo(1002, "octocat", "spoon-knife", private=True, language="TypeScript"),
            ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path == "/login/oauth/access_token":
            body = dict(x.split("=", 1) for x in request.content.decode().split("&"))
            if body.get("code") == "bad-code":
                return httpx.Response(200, json={"error": "bad_verification_code"})
            return httpx.Response(
                200,
                json={"access_token": RAW_TOKEN, "scope": "repo,read:user", "token_type": "bearer"},
            )

        auth = request.headers.get("Authorization", "")
        self.token_seen.append(auth)
        headers = {"X-RateLimit-Remaining": "0" if self.rate_limited else "4999"}
        if path == "/search/issues":
            if getattr(self, "search_fail", False):
                return httpx.Response(
                    403, json={"message": "API rate limit exceeded"}, headers=headers
                )
            q = request.url.params.get("q", "")
            items = [
                {
                    "number": 7,
                    "title": "Add coupon redemption",
                    "state": "open",
                    "draft": False,
                    "user": {"login": "octocat"},
                    "updated_at": "2026-09-01T00:00:00Z",
                    "html_url": "https://github.com/octocat/hello-world/pull/7",
                    "repository_url": "https://api.github.test/repos/octocat/hello-world",
                    "pull_request": {"merged_at": None},
                },
                {
                    "number": 3,
                    "title": "Fix fork sync",
                    "state": "open",
                    "draft": False,
                    "user": {"login": "octocat"},
                    "updated_at": "2026-09-03T00:00:00Z",
                    "html_url": "https://github.com/octocat/spoon-knife/pull/3",
                    "repository_url": "https://api.github.test/repos/octocat/spoon-knife",
                    "pull_request": {"merged_at": None},
                },
            ]
            if "state:open" not in q:
                items.append(
                    {
                        "number": 2,
                        "title": "Old merged PR",
                        "state": "closed",
                        "draft": False,
                        "user": {"login": "octocat"},
                        "updated_at": "2026-07-01T00:00:00Z",
                        "html_url": "https://github.com/octocat/spoon-knife/pull/2",
                        "repository_url": "https://api.github.test/repos/octocat/spoon-knife",
                        "pull_request": {"merged_at": "2026-07-02T00:00:00Z"},
                    }
                )
            return httpx.Response(
                200, json={"total_count": len(items), "items": items}, headers=headers
            )
        if self.rate_limited:
            headers["X-RateLimit-Reset"] = str(int(time.time()) + 60)
            return httpx.Response(403, json={"message": "rate limited"}, headers=headers)
        if self.fail_with is not None:
            return httpx.Response(self.fail_with, json={"message": "forced"}, headers=headers)
        if request.headers.get("If-None-Match") == self.etag:
            return httpx.Response(304, headers=headers)
        headers["ETag"] = self.etag

        if path == "/user":
            return httpx.Response(200, json=self.user, headers=headers)
        if path.startswith("/repos/"):
            parts = path.split("/")
            key = f"{parts[2]}/{parts[3]}"
            rest = parts[4:]
            repo = self.public_repos.get(key) or next(
                (r for r in self.repos if r["full_name"] == key), None
            )
            if repo is None:
                return httpx.Response(404, json={"message": "Not Found"}, headers=headers)
            if not rest:
                return httpx.Response(200, json=repo, headers=headers)
            if rest[0] == "tarball":
                return httpx.Response(
                    200,
                    content=build_tarball(self.sample_files),
                    headers={**headers, "Content-Type": "application/x-gzip"},
                )
            if rest == ["pulls"] and request.method == "POST":
                body = json.loads(request.content.decode())
                number = 900 + len(self.created_pulls)
                self.created_pulls.append({**body, "number": number})
                return httpx.Response(
                    201,
                    json={
                        "number": number,
                        "html_url": f"https://github.com/{key}/pull/{number}",
                        "head": {"ref": body.get("head")},
                        "base": {"ref": body.get("base")},
                    },
                    headers=headers,
                )
            if rest[0] == "commits" and len(rest) == 2 and request.method == "GET":
                # REST commits endpoint: accepts a branch, tag or sha
                ref = rest[1]
                resolved = "resolvedsha1234567890" if ref in ("main", "master") else ref
                return httpx.Response(
                    200,
                    json={"sha": resolved, "commit": {"tree": {"sha": "tree-base"}}},
                    headers=headers,
                )
            if rest[:2] == ["git", "commits"] and request.method == "GET":
                return httpx.Response(
                    200, json={"sha": rest[2], "tree": {"sha": "tree-base"}}, headers=headers
                )
            if rest[:2] == ["git", "blobs"] and request.method == "POST":
                body = json.loads(request.content.decode())
                self.blobs.append(body)
                return httpx.Response(201, json={"sha": f"blob-{len(self.blobs)}"}, headers=headers)
            if rest[:2] == ["git", "trees"] and request.method == "POST":
                body = json.loads(request.content.decode())
                self.trees.append(body)
                return httpx.Response(201, json={"sha": "tree-new"}, headers=headers)
            if rest[:2] == ["git", "commits"] and request.method == "POST":
                body = json.loads(request.content.decode())
                self.commits.append(body)
                return httpx.Response(201, json={"sha": "commit-new"}, headers=headers)
            if rest[:2] == ["git", "refs"] and request.method == "POST":
                body = json.loads(request.content.decode())
                self.refs.append(body)
                return httpx.Response(
                    201, json={"ref": body["ref"], "object": {"sha": body["sha"]}}, headers=headers
                )
            if rest == ["pulls"]:
                pulls = [
                    {
                        "number": 7,
                        "title": "Add coupon redemption",
                        "user": {"login": "octocat"},
                        "head": {"sha": "headsha123"},
                        "updated_at": "2026-09-01T00:00:00Z",
                        "html_url": f"https://github.com/{key}/pull/7",
                        "draft": False,
                    },
                    {
                        "number": 8,
                        "title": "Docs tweak",
                        "user": {"login": "octocat"},
                        "head": {"sha": "sha8"},
                        "updated_at": "2026-09-02T00:00:00Z",
                        "html_url": f"https://github.com/{key}/pull/8",
                        "draft": True,
                    },
                ]
                for p in pulls:
                    p.setdefault("state", "open")
                    p.setdefault("merged_at", None)
                if request.url.params.get("state", "open") != "open":
                    pulls.append(
                        {
                            "number": 5,
                            "title": "Old refactor (merged)",
                            "user": {"login": "octocat"},
                            "head": {"sha": "sha5"},
                            "updated_at": "2026-08-20T00:00:00Z",
                            "html_url": f"https://github.com/{key}/pull/5",
                            "draft": False,
                            "state": "closed",
                            "merged_at": "2026-08-21T00:00:00Z",
                        }
                    )
                return httpx.Response(200, json=pulls, headers=headers)
            if (
                rest[0] == "issues"
                and len(rest) == 3
                and rest[2] == "comments"
                and request.method == "POST"
            ):
                body = json.loads(request.content.decode())
                self.comments.append({"number": int(rest[1]), "body": body.get("body", "")})
                return httpx.Response(
                    201,
                    json={
                        "id": 1,
                        "html_url": f"https://github.com/{key}/pull/{rest[1]}#issuecomment-1",
                    },
                    headers=headers,
                )
            if rest[0] == "pulls" and len(rest) >= 2:
                number = int(rest[1])
                if number == 404:
                    return httpx.Response(404, json={"message": "Not Found"}, headers=headers)
                if len(rest) == 2:
                    pull = {
                        "number": number,
                        "title": "Add coupon redemption",
                        "html_url": f"https://github.com/{key}/pull/{number}",
                        "head": {"sha": "headsha123"},
                        "base": {"ref": "main"},
                        "state": "open",
                        "merged_at": None,
                        "user": {"login": "octocat"},
                        "additions": 2,
                        "deletions": 1,
                        "changed_files": 2,
                        "updated_at": "2026-09-01T00:00:00Z",
                        "body": "Adds coupon redemption endpoint.",
                        "draft": False,
                    }
                    return httpx.Response(200, json=pull, headers=headers)
                if rest[2] == "files":
                    page = int(request.url.params.get("page", "1"))
                    files = self.pull_files or [
                        {
                            "filename": "app/api/coupons.py",
                            "status": "modified",
                            "additions": 2,
                            "deletions": 1,
                            "patch": COUPONS_PATCH,
                        },
                        {
                            "filename": "assets/logo.png",
                            "status": "added",
                            "additions": 0,
                            "deletions": 0,
                        },
                    ]
                    return httpx.Response(200, json=files if page == 1 else [], headers=headers)
            if rest == ["commits"]:
                commits = [
                    {"sha": "c3", "parents": [{"sha": "c2"}], "commit": {"message": "third"}},
                    {"sha": "c2", "parents": [{"sha": "c1"}], "commit": {"message": "second"}},
                    {"sha": "c1", "parents": [{"sha": "c0"}], "commit": {"message": "first"}},
                ]
                n = int(request.url.params.get("per_page", "20"))
                return httpx.Response(200, json=commits[:n], headers=headers)
            if rest[0] == "compare" and len(rest) == 2:
                files = [
                    {
                        "filename": "app/api/coupons.py",
                        "status": "modified",
                        "additions": 2,
                        "deletions": 1,
                        "patch": COUPONS_PATCH,
                    }
                ]
                return httpx.Response(
                    200, json={"status": "ahead", "files": files}, headers=headers
                )
            if rest[0] == "contents":
                path = "/".join(rest[1:])
                text = self.sample_files.get(path)
                if text is None:
                    return httpx.Response(404, json={"message": "Not Found"}, headers=headers)
                encoded = base64.b64encode(text.encode()).decode()
                return httpx.Response(
                    200,
                    json={"encoding": "base64", "content": encoded, "path": path},
                    headers=headers,
                )
            if rest[:2] == ["git", "trees"]:
                return httpx.Response(
                    200,
                    json={"sha": "abc", "truncated": self.tree_truncated, "tree": self.tree},
                    headers=headers,
                )
            if rest == ["languages"]:
                return httpx.Response(
                    200, json={"Python": 70000, "TypeScript": 25000, "Shell": 5000}, headers=headers
                )
            if rest == ["issues"]:
                return httpx.Response(200, json=self.issues, headers=headers)
            return httpx.Response(404, json={"message": "unmapped"}, headers=headers)
        if path == "/user/repos":
            per_page = int(request.url.params.get("per_page", "100"))
            page = int(request.url.params.get("page", "1"))
            start = (page - 1) * per_page
            return httpx.Response(200, json=self.repos[start : start + per_page], headers=headers)
        if path.startswith("/repositories/"):
            repo_id = int(path.rsplit("/", 1)[1])
            for repo in self.repos:
                if repo["id"] == repo_id:
                    return httpx.Response(200, json=repo, headers=headers)
            return httpx.Response(404, json={"message": "Not Found"}, headers=headers)
        return httpx.Response(404, json={"message": "unmapped"}, headers=headers)


def _public_repo(owner: str, name: str) -> dict[str, Any]:
    return {
        "id": 777,
        "name": name,
        "full_name": f"{owner}/{name}",
        "owner": {"login": owner},
        "private": False,
        "html_url": f"https://github.com/{owner}/{name}",
        "description": "A demo repository",
        "language": "Python",
        "default_branch": "main",
        "stargazers_count": 42,
        "forks_count": 7,
        "open_issues_count": 4,
        "license": {"spdx_id": "MIT"},
        "topics": ["demo", "python"],
        "pushed_at": "2026-09-01T10:00:00Z",
    }


def _issue(number: int, title: str, labels: list[str], body: str) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "html_url": f"https://github.com/octocat/hello-world/issues/{number}",
        "labels": [{"name": lb} for lb in labels],
        "body": body,
        "comments": number,
        "created_at": "2026-08-01T00:00:00Z",
    }


def _repo(repo_id: int, owner: str, name: str, *, private: bool, language: str) -> dict[str, Any]:
    return {
        "id": repo_id,
        "name": name,
        "full_name": f"{owner}/{name}",
        "owner": {"login": owner},
        "private": private,
        "html_url": f"https://github.com/{owner}/{name}",
        "description": f"{name} repo",
        "language": language,
        "default_branch": "main",
        "updated_at": "2026-09-01T10:00:00Z",
    }


@pytest.fixture(autouse=True)
def _reset_breakers() -> Iterator[None]:
    breakers.reset_all()
    yield
    breakers.reset_all()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # never read the developer's real .env in tests
        app_env="test",
        database_url="sqlite+pysqlite:///:memory:",
        token_encryption_key=generate_key(),
        clerk_issuer="https://test.clerk.accounts.dev",
        frontend_url="http://localhost:3000",
        github_client_id="cid-123",
        github_client_secret="csecret-123",
        github_redirect_uri="http://localhost:8000/api/auth/github/callback",
        github_api_base_url=GITHUB_API,
        github_oauth_base_url=GITHUB_WEB,
        db_retry_attempts=2,
        scheduler_enabled=False,  # tests drive scheduler.tick() with an injected clock
        sandbox_install_deps=False,  # the fixture repo has no deps; KIO's interpreter runs pytest
        sandbox_timeout_seconds=120,
    )


@pytest.fixture
def database(settings: Settings) -> Iterator[Database]:
    db = Database(settings)
    Base.metadata.create_all(db.engine)
    yield db
    db.dispose()


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def llm() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(
    settings: Settings, database: Database, github: FakeGitHub, llm: FakeProvider
) -> Iterator[TestClient]:
    app = create_app(
        settings,
        database=database,
        token_verifier=FakeVerifier(),
        github_transport=httpx.MockTransport(github.handler),
        job_runner=InlineJobRunner(database),
        llm_provider=llm,
    )
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def auth(user: str = "user_alice") -> dict[str, str]:
    return {"Authorization": f"Bearer user:{user}"}


def connect_github(client: TestClient, user: str = "user_alice") -> None:
    """Drive the full OAuth round-trip for a user against the fake GitHub."""
    start = client.get("/api/auth/github", headers=auth(user))
    assert start.status_code == 200, start.text
    state = httpx.URL(start.json()["authorize_url"]).params["state"]
    done = client.get(
        "/api/auth/github/callback",
        params={"code": "good-code", "state": state},
        follow_redirects=False,
    )
    assert done.status_code == 307, done.text
    assert done.headers["location"].endswith("github=connected"), done.headers["location"]


def error_code(response: httpx.Response) -> str:
    return str(json.loads(response.text)["error"]["code"])
