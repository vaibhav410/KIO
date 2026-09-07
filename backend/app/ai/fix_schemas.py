"""Validated shapes for fix generation (FR-D2) and AI re-review (FR-D4).

The model returns *structured edits* (exact line ranges + verbatim originals); KIO derives the
unified diff deterministically from them (ADR-0007). That is what makes `git apply --check`
succeed almost always and what lets us reject any edit whose "original" does not match reality.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator, model_validator

from app.ai.schemas import _SEVERITY_ALIASES, SEVERITY_ORDER

FIX_PROMPT_VERSION = "fix_v1"
REREVIEW_PROMPT_VERSION = "rereview_v1"

_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]+\.py$|(^|/)[^/]+_test\.py$|\.(test|spec)\.[jt]sx?$"
)


def is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def _strip_fences(v: object) -> str:
    s = "" if v is None else str(v)
    s = re.sub(r"^\s*```[\w+-]*\n", "", s)
    s = re.sub(r"\n?```\s*$", "", s)
    return s.rstrip("\n")


class FixEdit(BaseModel):
    file_path: str = Field(min_length=1, max_length=500)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    original: str = Field(max_length=20_000)
    replacement: str = Field(max_length=20_000)

    @field_validator("original", "replacement", mode="before")
    @classmethod
    def _clean(cls, v: object) -> str:
        return _strip_fences(v)

    @model_validator(mode="after")
    def _range(self) -> FixEdit:
        if self.end_line < self.start_line:
            self.end_line = self.start_line
        return self


class NewTestFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=40_000)

    @field_validator("content", mode="before")
    @classmethod
    def _clean(cls, v: object) -> str:
        return _strip_fences(v) + "\n"

    @field_validator("path")
    @classmethod
    def _tests_only(cls, v: str) -> str:
        raw = v.strip().replace("\\", "/")
        if ".." in raw.split("/") or raw.startswith("/") or ":" in raw:
            raise ValueError("unsafe path")
        p = raw[2:] if raw.startswith("./") else raw
        if not is_test_path(p):
            raise ValueError("new files are allowed only for tests")
        return p


class FixOutput(BaseModel):
    rationale: str = Field(default="", max_length=1500)
    edits: list[FixEdit] = Field(default_factory=list, max_length=12)
    new_test_files: list[NewTestFile] = Field(default_factory=list, max_length=3)
    tests_note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="after")
    def _non_empty(self) -> FixOutput:
        if not self.edits and not self.new_test_files:
            raise ValueError("a fix must contain at least one edit or one new test file")
        return self

    @property
    def affected_files(self) -> list[str]:
        seen: list[str] = []
        for e in self.edits:
            if e.file_path not in seen:
                seen.append(e.file_path)
        for t in self.new_test_files:
            if t.path not in seen:
                seen.append(t.path)
        return seen


class NewIssue(BaseModel):
    severity: str = "MEDIUM"
    title: str = Field(min_length=1, max_length=300)
    file_path: str = Field(min_length=1, max_length=500)
    line_number: int | None = None
    what: str = Field(default="", max_length=600)

    @field_validator("severity", mode="before")
    @classmethod
    def _sev(cls, v: object) -> str:
        s = str(v or "").strip().upper()
        s = _SEVERITY_ALIASES.get(s, s)
        return s if s in SEVERITY_ORDER else "MEDIUM"

    @field_validator("line_number", mode="before")
    @classmethod
    def _line(cls, v: object) -> int | None:
        try:
            n = (
                int(str(v).strip())
                if v not in (None, "", "null") and not isinstance(v, bool)
                else None
            )
        except ValueError:
            return None
        return n if n and n > 0 else None


class ReReviewOutput(BaseModel):
    original_issue_resolved: bool = False
    reason: str = Field(default="", max_length=800)
    new_issues: list[NewIssue] = Field(default_factory=list, max_length=10)
