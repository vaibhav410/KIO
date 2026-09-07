"""Validated output shape for the contribution guidance writer (FR-F6).

The step skeleton is deterministic - built from the cached public analysis - so guidance
exists even when no model is reachable. The model only fills in issue-specific prose and
points at areas of the repo. Any path it names that the analysis never saw is dropped,
exactly as review findings and documentation module notes are.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

GUIDANCE_PROMPT_VERSION = "guidance_v1"

#: Step ids the writer may annotate. Anything else it invents is discarded.
STEP_IDS = ("understand", "setup", "locate", "implement", "test", "submit")


def _clean(v: object, limit: int) -> str:
    s = "" if v is None else str(v)
    return s.strip()[:limit]


def _bullets(v: object, *, limit: int, count: int) -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [_clean(x, limit) for x in v if _clean(x, limit)][:count]


class GuidanceOutput(BaseModel):
    """What the model is allowed to contribute to a guidance document."""

    summary: str = Field(default="", max_length=1200)
    where_to_look: list[str] = Field(default_factory=list, max_length=8)
    step_notes: dict[str, str] = Field(default_factory=dict)
    pitfalls: list[str] = Field(default_factory=list, max_length=6)
    questions: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("summary", mode="before")
    @classmethod
    def _s(cls, v: object) -> str:
        return _clean(v, 1200)

    @field_validator("where_to_look", mode="before")
    @classmethod
    def _w(cls, v: object) -> list[str]:
        return _bullets(v, limit=200, count=8)

    @field_validator("pitfalls", mode="before")
    @classmethod
    def _p(cls, v: object) -> list[str]:
        return _bullets(v, limit=300, count=6)

    @field_validator("questions", mode="before")
    @classmethod
    def _q(cls, v: object) -> list[str]:
        return _bullets(v, limit=300, count=5)

    @field_validator("step_notes", mode="before")
    @classmethod
    def _n(cls, v: object) -> dict[str, str]:
        if isinstance(v, list):  # some models emit [{"id": ..., "note": ...}]
            v = {
                str(item.get("id") or item.get("step") or ""): item.get("note")
                or item.get("detail")
                for item in v
                if isinstance(item, dict)
            }
        if not isinstance(v, dict):
            return {}
        return {
            str(k): _clean(val, 600)
            for k, val in v.items()
            if str(k) in STEP_IDS and _clean(val, 600)
        }

    def drop_unknown_paths(self, is_known: object) -> int:
        """Hallucination filter. `is_known` is a predicate over repo paths; anything it
        rejects is removed from where_to_look. Surviving paths are normalised, so a model
        writing "./docs/" and one writing "docs" both link to the same place. Returns how
        many were dropped."""
        check = is_known if callable(is_known) else (lambda _p: True)
        before = len(self.where_to_look)
        kept: list[str] = []
        for raw in self.where_to_look:
            if not check(raw):
                continue
            clean = str(raw).strip().strip("`").lstrip("./").rstrip("/")
            if clean and clean not in kept:
                kept.append(clean)
        self.where_to_look = kept
        return before - len(self.where_to_look)
