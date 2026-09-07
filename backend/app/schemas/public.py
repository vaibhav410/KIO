from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models import ContributionOpportunity, PublicRepoAnalysis
from app.services.public_repo_service import OpportunityMatch


class AnalyzePublicRequest(BaseModel):
    repo_url: str = Field(min_length=3, max_length=300)
    force: bool = False


class OpportunityOut(BaseModel):
    number: int
    title: str
    issue_url: str
    difficulty: str
    skills_tags: list[str]
    labels: list[str]
    reason: str | None = None
    comments: int
    created_at: datetime | None = None
    #: Which of the requested skills this issue matched, and how many (FR-F5).
    matched_skills: list[str] = Field(default_factory=list)
    match_score: int = 0
    has_guidance: bool = False

    @classmethod
    def from_model(
        cls, o: ContributionOpportunity, matched: list[str] | None = None
    ) -> OpportunityOut:
        return cls(
            number=o.number,
            title=o.title,
            issue_url=o.issue_url,
            difficulty=o.difficulty,
            skills_tags=list((o.skills_tags or {}).get("tags", [])),
            labels=list((o.labels or {}).get("labels", [])),
            reason=o.reason,
            comments=o.comments,
            created_at=o.created_at_github,
            matched_skills=list(matched or []),
            match_score=len(matched or []),
            has_guidance=bool(o.guidance_json),
        )

    @classmethod
    def from_match(cls, m: OpportunityMatch) -> OpportunityOut:
        return cls.from_model(m.opportunity, m.matched_skills)


class PublicAnalysisOut(BaseModel):
    repo_url: str
    owner: str
    name: str
    cached: bool
    cached_at: datetime
    structure: dict[str, Any]
    mind_map: dict[str, Any]
    opportunities: list[OpportunityOut]
    opportunity_summary: dict[str, int]

    @classmethod
    def from_model(
        cls,
        row: PublicRepoAnalysis,
        *,
        cached: bool,
        opportunities: list[ContributionOpportunity],
        summary: dict[str, int],
    ) -> PublicAnalysisOut:
        return cls(
            repo_url=row.repo_url,
            owner=row.owner,
            name=row.name,
            cached=cached,
            cached_at=row.cached_at,
            structure=row.structure_json,
            mind_map=row.mind_map_data,
            opportunities=[OpportunityOut.from_model(o) for o in opportunities],
            opportunity_summary=summary,
        )


class MindMapOut(BaseModel):
    repo_url: str
    cached_at: datetime
    mind_map: dict[str, Any]


class ContributionsOut(BaseModel):
    repo_url: str
    summary: dict[str, int]
    #: Echo of the skills the ranking used, after splitting and de-duplication.
    skills: list[str] = Field(default_factory=list)
    items: list[OpportunityOut]


class GuidanceRequest(BaseModel):
    """FR-F6. Public: guidance is for a public repository's open issue."""

    repo_url: str = Field(min_length=3, max_length=300)
    issue_number: int = Field(ge=1)
    force: bool = False


class GuidanceOut(BaseModel):
    repo_url: str
    cached: bool
    guidance: dict[str, Any]
