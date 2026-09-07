"""Verification sandbox (AI Engine Spec §4.1): ephemeral workspace, one test command, empty env.

Boundary (v1.0 free-tier worker): a fresh directory under the sandbox root, populated from the
repository tarball at the reviewed commit; a subprocess with a wall-clock timeout, an output cap,
and an environment that contains only PATH/HOME-class variables - never KIO secrets. Everything
is deleted in `finally`. The only command executed is the repository's own detected test command
(plus, optionally, its dependency install); AI output is never a command.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_ENV_KEEP = (
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "WINDIR",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "LANG",
    "LC_ALL",
    "PATHEXT",
)


def minimal_env(workspace: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update(
        {
            "CI": "1",
            "NO_COLOR": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "KIO_SANDBOX": "1",
            "HOME": env.get("HOME", str(workspace)),
        }
    )
    return env


@dataclass
class RunResult:
    command: str
    exit_code: int | None
    duration_ms: int
    output: str
    timed_out: bool = False
    started: bool = True

    def to_json(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "started": self.started,
            "output_tail": self.output[-4000:],
        }


@dataclass
class TestCounts:
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failing: list[str] = field(default_factory=list)
    parser: str | None = None  # junit | pytest | jest | vitest | None (=unparseable)
    # nodeid -> passed | failed | error | skipped. Complete only when a JUnit report was
    # produced; text parsers can name the failures but not the passes.
    results: dict[str, str] = field(default_factory=dict)

    @property
    def parsable(self) -> bool:
        return self.parser is not None

    @property
    def executed(self) -> int:
        return self.passed + self.failed + self.errors

    def to_json(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failed": self.failed,
            "errors": self.errors,
            "skipped": self.skipped,
            "failing": self.failing[:50],
            "parser": self.parser,
            "complete": self.complete,
            "results": dict(list(self.results.items())[:500]),
        }

    @property
    def complete(self) -> bool:
        """True when every executed test is named, so baseline/after can be compared
        test by test rather than by counting."""
        return bool(self.results) and len(self.results) >= self.executed


# ---- output parsing (pytest, jest, vitest) ---------------------------------------------------

_PYTEST_SUMMARY = re.compile(
    r"^(?:=+ )?((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|warnings?)(?:, )?)+.*?) in [\d.]+s",
    re.M,
)
_PYTEST_KV = re.compile(r"(\d+) (passed|failed|error|errors|skipped|xfailed|xpassed)")
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)
_PYTEST_COLLECT = re.compile(r"([0-9]+) errors? during collection")
_JEST_TESTS = re.compile(r"Tests:\s+(.*?)\s*$", re.M)
_JEST_KV = re.compile(r"(\d+) (failed|passed|skipped|todo|total)")
_VITEST_TESTS = re.compile(r"Tests\s+(.*?)\s*$", re.M)
_VITEST_KV = re.compile(r"(\d+) (passed|failed|skipped)")
_JS_FAIL_LINE = re.compile(r"^\s*(?:\u2717|\u00d7|\u2715|FAIL|\u276f)\s+(\S.*?)\s*$", re.M)


def parse_test_output(text: str) -> TestCounts:
    out = TestCounts()
    matches = list(_PYTEST_SUMMARY.finditer(text))
    m = matches[-1] if matches else None
    if m:
        out.parser = "pytest"
        for n, kind in _PYTEST_KV.findall(m.group(1)):
            if kind == "passed":
                out.passed += int(n)
            elif kind == "failed":
                out.failed += int(n)
            elif kind.startswith("error"):
                out.errors += int(n)
            elif kind == "skipped":
                out.skipped += int(n)
        out.failing = sorted(set(_PYTEST_FAILED.findall(text)))
        out.results = dict.fromkeys(out.failing, "failed")
        return out
    if "no tests ran" in text:
        out.parser = "pytest"
        return out
    cm = _PYTEST_COLLECT.search(text)
    if cm:  # import/collection errors: pytest prints no timing summary
        out.parser = "pytest"
        out.errors = int(cm.group(1))
        out.failing = sorted(set(_PYTEST_FAILED.findall(text)))
        return out
    jm = _JEST_TESTS.search(text)
    if jm and "total" in jm.group(1):
        out.parser = "jest"
        for n, kind in _JEST_KV.findall(jm.group(1)):
            if kind == "passed":
                out.passed = int(n)
            elif kind == "failed":
                out.failed = int(n)
            elif kind == "skipped":
                out.skipped = int(n)
        out.failing = sorted(set(_JS_FAIL_LINE.findall(text)))[:50]
        return out
    vm = _VITEST_TESTS.search(text)
    if vm and ("passed" in vm.group(1) or "failed" in vm.group(1)):
        out.parser = "vitest"
        for n, kind in _VITEST_KV.findall(vm.group(1)):
            if kind == "passed":
                out.passed = int(n)
            elif kind == "failed":
                out.failed = int(n)
            elif kind == "skipped":
                out.skipped = int(n)
        out.failing = sorted(set(_JS_FAIL_LINE.findall(text)))[:50]
        return out
    return out  # parser None -> counts unavailable -> NEEDS_MANUAL


JUNIT_NAME = ".kio-junit.xml"


def parse_junit(xml_text: str) -> TestCounts | None:
    """Exact counts + failing test ids from a JUnit report (pytest --junitxml). Independent of
    verbosity flags, which is why the sandbox always asks pytest for one."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)  # noqa: S314 - trusted local file, no external entities
    except ET.ParseError:
        return None
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if not suites:
        return None
    out = TestCounts(parser="junit")
    for suite in suites:
        for case in suite.iter("testcase"):
            name = f"{case.get('classname', '')}::{case.get('name', '')}".strip(":")
            if case.find("failure") is not None:
                out.failed += 1
                out.failing.append(name)
                out.results[name] = "failed"
            elif case.find("error") is not None:
                out.errors += 1
                out.failing.append(name)
                out.results[name] = "error"
            elif case.find("skipped") is not None:
                out.skipped += 1
                out.results[name] = "skipped"
            else:
                out.passed += 1
                out.results[name] = "passed"
    out.failing = sorted(set(out.failing))
    return out


# ---- workspace ---------------------------------------------------------------------------------


def _on_rm_error(func: Any, path: str, _exc: Any) -> None:
    with contextlib.suppress(OSError):
        os.chmod(path, stat.S_IWRITE)
        func(path)


class Workspace:
    """`tmp/verify-<uuid>/` - created on enter, destroyed on exit, even on crash."""

    def __init__(self, root: str | None = None) -> None:
        self.id = uuid.uuid4().hex[:12]
        base = Path(root) if root else Path(tempfile.gettempdir())
        self.path = base / f"verify-{self.id}"
        self.log: list[str] = []
        self._python: str | None = None

    def __enter__(self) -> Workspace:
        self.path.mkdir(parents=True, exist_ok=False)
        return self

    def __exit__(self, *_exc: object) -> None:
        shutil.rmtree(self.path, onerror=_on_rm_error)

    # -- population --

    def materialize(self, tarball: bytes, *, max_bytes: int) -> int:
        """Extract a GitHub tarball (top-level dir stripped). Refuses absolute paths, `..`,
        links and devices; stops at max_bytes. Returns the number of files written."""
        written = 0
        total = 0
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:*") as tar:
            for member in tar:
                parts = member.name.split("/", 1)
                if len(parts) < 2 or not parts[1]:
                    continue
                rel = parts[1]
                if rel.startswith("/") or ".." in rel.split("/"):
                    raise ValueError(f"unsafe path in archive: {member.name}")
                if not member.isfile():
                    if member.isdir():
                        (self.path / rel).mkdir(parents=True, exist_ok=True)
                    continue  # links / devices are never materialized
                total += member.size
                if total > max_bytes:
                    raise ValueError("archive exceeds the sandbox size cap")
                src = tar.extractfile(member)
                if src is None:
                    continue
                target = self.path / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                written += 1
        self.log.append(f"materialized {written} files ({total} bytes) into {self.path.name}")
        return written

    def read_text(self, rel: str) -> str | None:
        try:
            return (self.path / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def write_text(self, rel: str, text: str) -> None:
        target = self.path / rel
        if ".." in rel.split("/"):
            raise ValueError("unsafe path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    # -- execution --

    def run(
        self,
        command: str | list[str],
        *,
        timeout: float,
        output_cap: int,
        cwd: Path | None = None,
    ) -> RunResult:
        shown = command if isinstance(command, str) else " ".join(command)
        env = minimal_env(self.path)
        start = time.monotonic()
        try:
            proc = subprocess.run(  # noqa: S603 - the repo's own declared test command, sandboxed
                command,
                cwd=str(cwd or self.path),
                env=env,
                shell=isinstance(command, str),
                capture_output=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
                text=True,
            )
        except subprocess.TimeoutExpired as exc:
            out = (
                ((exc.stdout or "") + "\n" + (exc.stderr or ""))
                if isinstance(exc.stdout, str)
                else ""
            )
            res = RunResult(
                shown,
                None,
                int((time.monotonic() - start) * 1000),
                out[-output_cap:],
                timed_out=True,
            )
            self.log.append(f"$ {shown}\n[timeout after {timeout:.0f}s]")
            return res
        except OSError as exc:
            self.log.append(f"$ {shown}\n[could not start: {exc}]")
            return RunResult(shown, None, 0, str(exc), started=False)
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        res = RunResult(
            shown, proc.returncode, int((time.monotonic() - start) * 1000), out[-output_cap:]
        )
        self.log.append(
            f"$ {shown}\n[exit {proc.returncode} in {res.duration_ms} ms]\n{res.output[-1500:]}"
        )
        return res

    # -- language helpers --

    def python(self) -> str:
        """Interpreter for Python commands: the workspace venv when one was created, else KIO's."""
        return self._python or sys.executable

    def install_python_deps(
        self, *, timeout: float, output_cap: int, test_command: str | None = None
    ) -> RunResult | None:
        req = next(
            (
                p
                for p in ("requirements.txt", "requirements-dev.txt", "requirements/dev.txt")
                if (self.path / p).exists()
            ),
            None,
        )
        has_pyproject = (self.path / "pyproject.toml").exists()
        if req is None and not has_pyproject:
            return None
        venv = self.path / ".kio-venv"
        res = self.run(
            [sys.executable, "-m", "venv", str(venv)], timeout=timeout, output_cap=output_cap
        )
        if res.exit_code != 0:
            return res
        py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self._python = str(py)
        args = [str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "pytest"]
        if "--cov" in (test_command or ""):
            args.append("pytest-cov")
        if req:
            args += ["-r", req]
        elif has_pyproject:
            args += ["-e", "."]
        return self.run(args, timeout=timeout, output_cap=output_cap)

    def install_node_deps(self, *, timeout: float, output_cap: int) -> RunResult | None:
        if not (self.path / "package.json").exists():
            return None
        npm = "npm.cmd" if os.name == "nt" else "npm"
        cmd = (
            [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
            if (self.path / "package-lock.json").exists()
            else [npm, "install", "--ignore-scripts", "--no-audit", "--no-fund"]
        )
        return self.run(cmd, timeout=timeout, output_cap=output_cap)

    def resolve_test_command(self, test_command: str) -> str | list[str]:
        """pytest -> run through the sandbox interpreter (so it is found in the empty env);
        everything else runs as the manifest wrote it."""
        parts = test_command.split()
        extra = ["-p", "no:cacheprovider", f"--junitxml={JUNIT_NAME}", "-o", "junit_family=xunit2"]
        if parts and parts[0] in ("pytest", "py.test"):
            return [self.python(), "-m", "pytest", *parts[1:], *extra]
        if parts[:3] == ["python", "-m", "pytest"] or parts[:3] == ["python3", "-m", "pytest"]:
            return [self.python(), "-m", "pytest", *parts[3:], *extra]
        return test_command

    def test_counts(self, run: RunResult) -> TestCounts:
        """Prefer the JUnit report (exact, verbosity-proof); fall back to parsing the output."""
        report = self.path / JUNIT_NAME
        if report.exists():
            try:
                parsed = parse_junit(report.read_text(encoding="utf-8", errors="replace"))
            finally:
                with contextlib.suppress(OSError):
                    report.unlink()
            if parsed is not None:
                return parsed
        return parse_test_output(run.output)
