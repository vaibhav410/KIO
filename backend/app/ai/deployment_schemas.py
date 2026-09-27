"""Validated output shape for the deployment-failure-analysis writer.

The model is given exactly Vercel's own error report and, when available, a tail of the
build log - nothing else. What it is allowed to return is a diagnosis of THAT evidence, not
free invention: `evidence` must quote from what it was given, and the source location is
dropped by the caller (see services/deployment_analysis.py) unless it can be found verbatim
in the evidence text. This schema only shapes and bounds the model's prose; the "did this
actually come from the evidence" check happens after validation, where the raw evidence is
available to compare against.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

DEPLOYMENT_ANALYSIS_PROMPT_VERSION = "deployment_analysis_v1"

CATEGORIES = (
    "TypeScript",
    "JavaScript",
    "ESLint",
    "Build",
    "Dependency",
    "Package Manager",
    "Next.js",
    "React",
    "Python",
    "Runtime",
    "Environment Configuration",
    "Vercel Configuration",
    "Network",
    "Infrastructure",
    "Unknown",
)
CONFIDENCE_LEVELS = ("high", "medium", "low")


def _clean(v: object, limit: int) -> str:
    s = "" if v is None else str(v)
    return s.strip()[:limit]


class SourceLocation(BaseModel):
    file: str = Field(default="", max_length=400)
    line: int | None = Field(default=None, ge=1, le=1_000_000)
    column: int | None = Field(default=None, ge=1, le=100_000)

    @field_validator("file", mode="before")
    @classmethod
    def _clean_file(cls, v: object) -> str:
        return _clean(v, 400)


class DeploymentAnalysisOutput(BaseModel):
    """What the model may contribute. `summary` and `evidence` are required - everything
    else may be empty, which the renderer treats as "the model did not have enough to say
    more", never as an error."""

    category: str = Field(default="Unknown", max_length=40)
    summary: str = Field(default="", max_length=600)
    likely_cause: str = Field(default="", max_length=800)
    confidence: str = Field(default="low")
    evidence: list[str] = Field(default_factory=list, max_length=6)
    source_location: SourceLocation | None = None
    suggested_action: str = Field(default="", max_length=600)
    related_files: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("category", mode="before")
    @classmethod
    def _known_category(cls, v: object) -> str:
        s = _clean(v, 40)
        by_lower = {c.lower(): c for c in CATEGORIES}
        return by_lower.get(s.lower(), "Unknown")

    @field_validator("confidence", mode="before")
    @classmethod
    def _known_confidence(cls, v: object) -> str:
        s = _clean(v, 8).lower()
        return s if s in CONFIDENCE_LEVELS else "low"

    @field_validator("summary", "likely_cause", "suggested_action", mode="before")
    @classmethod
    def _clean_prose(cls, v: object) -> str:
        return _clean(v, 800)

    @field_validator("evidence", "related_files", mode="before")
    @classmethod
    def _clean_list(cls, v: object) -> list[str]:
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return []
        return [_clean(x, 300) for x in v if _clean(x, 300)][:6]
