"""Versioned prompt files. PROMPT_VERSION is stored on every review for eval comparability."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPT_VERSION = "review_v2"
_DIR = Path(__file__).parent


@lru_cache
def load_prompt(name: str = PROMPT_VERSION) -> str:
    path = _DIR / f"{name}.md"
    return path.read_text(encoding="utf-8")


REPAIR_INSTRUCTION = (
    "Your last output failed validation: {errors}. Return the corrected JSON object only - "
    "same schema, no prose."
)
