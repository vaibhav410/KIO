"""Canonical AI output schemas (AI Engine Spec 3.4). Everything the model says is validated."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import (
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
_SEVERITY_ALIASES = {
    "CRIT": "CRITICAL",
    "BLOCKER": "CRITICAL",
    "ERROR": "HIGH",
    "WARNING": "MEDIUM",
    "WARN": "MEDIUM",
    "MINOR": "LOW",
    "NOTE": "INFO",
    "INFORMATIONAL": "INFO",
}

VERDICTS = ("APPROVE", "APPROVE_WITH_MINOR_CHANGES", "CHANGES_REQUESTED", "HIGH_RISK")
_VERDICT_ALIASES = {
    "APPROVED": "APPROVE",
    "LGTM": "APPROVE",
    "APPROVE WITH MINOR CHANGES": "APPROVE_WITH_MINOR_CHANGES",
    "MINOR": "APPROVE_WITH_MINOR_CHANGES",
    "CHANGES REQUESTED": "CHANGES_REQUESTED",
    "REQUEST_CHANGES": "CHANGES_REQUESTED",
    "REJECT": "CHANGES_REQUESTED",
    "HIGH RISK": "HIGH_RISK",
    "HIGH RISK - DO NOT MERGE": "HIGH_RISK",
    "DO_NOT_MERGE": "HIGH_RISK",
    "BLOCK": "HIGH_RISK",
}

ISSUE_TYPES = {
    "missing_validation",
    "broken_dependency",
    "logic_error",
    "error_handling",
    "security",
    "concurrency",
    "data_integrity",
    "missing_test",
    "performance",
    "api_contract",
}


class Explanation(BaseModel):
    what: str = Field(default="", max_length=600)
    where: str = Field(default="", max_length=400)
    why: str = Field(default="", max_length=600)
    impact: str = Field(default="", max_length=400)

    @model_validator(mode="before")
    @classmethod
    def _accept_prose(cls, v: object) -> object:
        """Models sometimes answer with a sentence instead of the four fields."""
        if isinstance(v, str):
            return {"what": v}
        if isinstance(v, dict):
            return {k: ("" if val is None else val) for k, val in v.items()}
        return v

    @field_validator("what", "where", "why", "impact", mode="before")
    @classmethod
    def _stringify(cls, v: object) -> str:
        if v is None:
            return ""
        if isinstance(v, list | dict):
            return str(v)[:600]
        return str(v)[:600]


class Finding(BaseModel):
    severity: Severity
    issue_type: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    file_path: str = Field(min_length=1, max_length=500)
    line_number: int | None = None
    end_line: int | None = None
    explanation: Explanation
    evidence: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("evidence", mode="before")
    @classmethod
    def _evidence_list(cls, v: object) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return [str(x) for x in v if x][:12]
        return []

    needs_verification: bool = False
    suggested_fix: str | None = Field(default=None, max_length=600)
    fixed_code: str | None = Field(default=None, max_length=4000)

    @field_validator("title", "file_path", mode="before")
    @classmethod
    def _strip_text(cls, v: object) -> str:
        return str(v or "").strip()[:500]

    @field_validator("issue_type", mode="before")
    @classmethod
    def _normalize_issue_type(cls, v: object) -> str:
        s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
        return s if s in ISSUE_TYPES else "logic_error"

    @field_validator("severity", mode="before")
    @classmethod
    def _upper(cls, v: object) -> str:
        s = str(v or "").strip().upper()
        s = _SEVERITY_ALIASES.get(s, s)
        return s if s in SEVERITY_ORDER else "MEDIUM"

    @field_validator("fixed_code", mode="before")
    @classmethod
    def _strip_fences(cls, v: object) -> str | None:
        if v is None:
            return None
        s = str(v)
        s = re.sub(r"^\s*```[\w+-]*\n", "", s)
        s = re.sub(r"\n?```\s*$", "", s)
        return s.rstrip("\n")[:4000]

    @model_validator(mode="after")
    def _range(self) -> Finding:
        if self.line_number is None:
            self.end_line = None
        elif self.end_line is None or self.end_line < self.line_number:
            self.end_line = self.line_number
        return self

    @field_validator("line_number", "end_line", mode="before")
    @classmethod
    def _int_or_none(cls, v: object) -> int | None:
        if v is None or v == "" or v == "null":
            return None
        if isinstance(v, bool):
            return None
        if isinstance(v, int | float):
            n = int(v)
        elif isinstance(v, str):
            try:
                n = int(v.strip())
            except ValueError:
                return None
        else:
            return None
        return n if n > 0 else None


class ReviewOutput(BaseModel):
    summary: str = Field(default="", max_length=2000)
    verdict: str = ""
    testing: str = Field(default="", max_length=1500)
    positives: list[str] = Field(default_factory=list, max_length=10)
    findings: list[Finding] = Field(default_factory=list, max_length=40)
    dropped_invalid: int = 0

    @field_validator("verdict", mode="before")
    @classmethod
    def _verdict(cls, v: object) -> str:
        s = str(v or "").strip().upper().replace("-", " ").strip()
        s = s.replace("  ", " ")
        s = _VERDICT_ALIASES.get(s, s.replace(" ", "_"))
        s = _VERDICT_ALIASES.get(s, s)
        return s if s in VERDICTS else ""

    @field_validator("testing", mode="before")
    @classmethod
    def _testing(cls, v: object) -> str:
        return "" if v is None else str(v).strip()[:1500]

    @field_validator("positives", mode="before")
    @classmethod
    def _positives(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [v.strip()[:300]] if v.strip() else []
        if not isinstance(v, list):
            return []
        return [str(x).strip()[:300] for x in v if str(x).strip()][:10]

    @model_validator(mode="before")
    @classmethod
    def _tolerate(cls, v: object) -> object:
        """Accept a bare list of findings, and validate findings one at a time so a
        single malformed entry is dropped instead of failing the entire review."""
        if isinstance(v, list):
            v = {"findings": v}
        if not isinstance(v, dict):
            return v
        data = dict(v)
        raw = data.get("findings")
        if raw is None:
            raw = data.get("issues") or data.get("results") or []
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, list):
            raw = []
        kept: list[Any] = []
        dropped = 0
        for item in raw[:60]:
            if isinstance(item, Finding):
                kept.append(item)
                continue
            try:
                kept.append(Finding.model_validate(item))
            except ValidationError:
                dropped += 1
        data["findings"] = kept[:40]
        data["dropped_invalid"] = dropped + int(data.get("dropped_invalid", 0) or 0)
        summary = data.get("summary")
        if summary is not None and not isinstance(summary, str):
            data["summary"] = str(summary)
        return data
