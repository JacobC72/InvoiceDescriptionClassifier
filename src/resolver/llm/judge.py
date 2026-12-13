"""LLM judge: choose among retrieved candidates, or NONE.

The choice is constrained to the candidate codes (+ NONE) by a per-request enum in the
output schema, so the model can't invent a code.
"""

from functools import cache
from importlib.resources import files
from typing import Any, Literal, cast

import pandas as pd
from pydantic import BaseModel, create_model

from resolver.llm.client import LLMClient
from resolver.normalise.pii import scrub

PROMPT_VERSION = "judge_v2"  # v2: altered stock doors -> base door, not NONE
NONE = "NONE"


class JudgeDecision(BaseModel):
    choice: str
    confidence: Literal["high", "medium", "low"]
    reason: str


@cache
def system_prompt() -> str:
    return (files("resolver.llm") / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")


def decision_schema(codes: tuple[str, ...]) -> type[BaseModel]:
    choices = cast(Any, Literal.__getitem__((*codes, NONE)))
    return create_model(
        "JudgeChoice",
        choice=(choices, ...),
        confidence=(cast(Any, Literal["high", "medium", "low"]), ...),
        reason=(str, ...),
    )


def describe(row: pd.Series) -> str:
    fire = f"FD{row['fire_rating']}" if row["fire_rating"] else "not fire rated"
    return (
        f"{row['code']}: {row['official_description']} | supplier {row['supplier']} | "
        f"finish {row['finish'] if isinstance(row['finish'], str) else 'unknown'} | "
        f"{row['glazing']} | {row['door_type']} | {fire}"
    )


def judge(llm: LLMClient, text: str, candidates: pd.DataFrame) -> JudgeDecision:
    scrubbed, _ = scrub(text)
    codes = tuple(str(c) for c in candidates["code"])
    listing = "\n".join(describe(row) for _, row in candidates.iterrows())
    result = llm.structured(
        purpose="judge",
        system=system_prompt(),
        user=f"Invoice line: {scrubbed!r}\n\nCandidates:\n{listing}",
        schema=decision_schema(codes),
        prompt_version=PROMPT_VERSION,
        max_tokens=2048,  # headroom: Haiku 5.5's adaptive thinking counts toward max_tokens
    )
    return JudgeDecision.model_validate(result.model_dump())
