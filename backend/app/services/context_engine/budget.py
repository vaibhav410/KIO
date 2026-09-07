"""Token budgeting + chunking (AI Engine Spec 2.3). Never a silent truncation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.services.context_engine.retriever import Candidate

SYSTEM_TOKENS = 1_000
#: Room for the whole review_v2 answer: verdict, testing notes, positives and up to
#: `review_max_findings` findings that each carry the problematic and the corrected code.
#: Too small and the model is cut off mid-JSON; Groq then rejects its own output with a 400.
RESPONSE_TOKENS = 2_400
#: Groq's free tier allows this many tokens per request. SYSTEM + diff + context + response
#: must stay under it - `test_the_token_budget_fits_the_free_tier` holds us to it.
FREE_TIER_REQUEST_LIMIT = 8_000


def estimate_tokens(text: str) -> int:
    """chars/3 with a 10% safety margin: source code tokenizes denser than prose."""
    return (len(text) * 11 + 29) // 30  # integer ceil(len * 1.1 / 3): no float drift


@dataclass
class Included:
    path: str
    mode: str  # full | signatures | not_sent
    tokens: int
    weight: float
    reason: str
    note: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "mode": self.mode,
            "tokens": self.tokens,
            "weight": self.weight,
            "reason": self.reason,
            "note": self.note,
        }


@dataclass
class BudgetPlan:
    diff_tokens: int
    context_budget: int
    context_used: int = 0
    items: list[Included] = field(default_factory=list)
    diff_split_required: bool = False
    quality: str = "full"  # full | degraded

    @property
    def total_request_tokens(self) -> int:
        return SYSTEM_TOKENS + self.diff_tokens + self.context_used + RESPONSE_TOKENS

    def to_json(self) -> dict[str, Any]:
        return {
            "slots": {
                "system": SYSTEM_TOKENS,
                "diff": self.diff_tokens,
                "context": self.context_used,
                "context_budget": self.context_budget,
                "response": RESPONSE_TOKENS,
            },
            "total_request_tokens": self.total_request_tokens,
            "diff_split_required": self.diff_split_required,
            "quality": self.quality,
            "items": [i.to_json() for i in self.items],
        }


class TokenBudget:
    def __init__(self, *, diff_budget: int = 4_000, context_budget: int = 6_500) -> None:
        self.diff_budget = diff_budget
        self.context_budget = context_budget

    def plan(
        self,
        diff_text: str,
        candidates: list[Candidate],
        *,
        content_of: Callable[[str], str | None],
        signatures_of: Callable[[str], str],
    ) -> tuple[BudgetPlan, dict[str, str]]:
        """Fill by descending weight: full body -> signatures -> not sent. Returns (plan, texts)."""
        diff_tokens = estimate_tokens(diff_text)
        plan = BudgetPlan(
            diff_tokens=min(diff_tokens, self.diff_budget), context_budget=self.context_budget
        )
        if diff_tokens > self.diff_budget:
            plan.diff_split_required = True
            plan.quality = "degraded"
        texts: dict[str, str] = {}
        remaining = self.context_budget
        for c in candidates:
            body = content_of(c.path)
            if body is not None:
                t = estimate_tokens(body)
                if t <= remaining:
                    plan.items.append(Included(c.path, "full", t, c.weight, c.reason))
                    texts[c.path] = body
                    remaining -= t
                    continue
            sigs = signatures_of(c.path)
            t_sig = estimate_tokens(sigs) if sigs else 0
            if sigs and t_sig <= remaining:
                plan.items.append(
                    Included(
                        c.path, "signatures", t_sig, c.weight, c.reason, note="body over budget"
                    )
                )
                texts[c.path] = sigs
                remaining -= t_sig
            else:
                plan.items.append(
                    Included(c.path, "not_sent", 0, c.weight, c.reason, note="not sent (budget)")
                )
        plan.context_used = self.context_budget - remaining
        return plan, texts


def signatures_from_analysis(analysis: dict[str, Any], path: str) -> str:
    defs = analysis.get("symbols", {}).get(path, {}).get("defs", [])
    lines = [f"{d.get('signature')}  # L{d.get('line')}" for d in defs if d.get("signature")]
    return "\n".join(lines)
