"""Validated output shapes for the documentation writer and the report narrator (FR-E1/E2)."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

DOCS_PROMPT_VERSION = "docs_v1"
REPORT_PROMPT_VERSION = "report_v1"


def _clean(v: object, limit: int) -> str:
    s = "" if v is None else str(v)
    return s.strip()[:limit]


class ModuleNote(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    purpose: str = Field(default="", max_length=400)

    @field_validator("purpose", mode="before")
    @classmethod
    def _p(cls, v: object) -> str:
        return _clean(v, 400)


class DocsOutput(BaseModel):
    overview: str = Field(default="", max_length=2000)
    architecture: str = Field(default="", max_length=2000)
    getting_started: str = Field(default="", max_length=2000)
    modules: list[ModuleNote] = Field(default_factory=list, max_length=40)
    notes: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("overview", "architecture", "getting_started", mode="before")
    @classmethod
    def _text(cls, v: object) -> str:
        return _clean(v, 2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, v: object) -> list[str]:
        if not isinstance(v, list):
            return []
        return [_clean(x, 300) for x in v if _clean(x, 300)][:10]

    def drop_unknown_modules(self, known: set[str]) -> int:
        """Hallucination filter: a module note that names a path the analysis never saw is
        dropped, exactly as review findings are. Returns how many were removed."""
        before = len(self.modules)
        self.modules = [m for m in self.modules if m.path in known]
        return before - len(self.modules)


class ReportNarrative(BaseModel):
    summary: str = Field(default="", max_length=2500)
    highlights: list[str] = Field(default_factory=list, max_length=10)
    risks: list[str] = Field(default_factory=list, max_length=10)
    next_steps: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("summary", mode="before")
    @classmethod
    def _s(cls, v: object) -> str:
        return _clean(v, 2500)

    @field_validator("highlights", "risks", "next_steps", mode="before")
    @classmethod
    def _bullets(cls, v: object) -> list[str]:
        if not isinstance(v, list):
            return []
        return [_clean(x, 300) for x in v if _clean(x, 300)][:10]
