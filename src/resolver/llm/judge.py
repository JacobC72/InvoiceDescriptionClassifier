"""LLM judge: choose among retrieved candidates, or NONE.

The choice is constrained to the candidate codes (+ NONE) by a per-request enum in the
output schema, so the model can't invent a code.
"""

from functools import cache
from importlib.resources import files
from typing import Any, Literal, cast

import pandas as pd
from pydantic import BaseModel, create_model

from resolver.llm.client import StructuredLLM
from resolver.normalise.pii import scrub

# v2: altered stock doors -> base door, not NONE.
# v4: any stated conflict -> NONE; thickness never disqualifies; colour and material words
#     (laminate only if stated); pairs and bi-folds judged within the named range;
#     external-door cues; a stock width with a slightly shorter height is a trimmed stock
#     door; reason before choice. (v3 and v5 were dev iterations, recorded in LOG.md
#     2026-12-13; their files were removed because their examples quoted dev lines.)
PROMPT_VERSION = "judge_v4"
NONE = "NONE"
RANGES_SLOT = "{range_vocabulary}"


class JudgeDecision(BaseModel):
    choice: str
    confidence: Literal["high", "medium", "low"]
    reason: str


@cache
def system_prompt(version: str = PROMPT_VERSION) -> str:
    return (files("resolver.llm") / "prompts" / f"{version}.md").read_text(encoding="utf-8")


def decision_schema(codes: tuple[str, ...]) -> type[BaseModel]:
    # Field order is generation order: the reason comes first so the choice follows from
    # the check, instead of the reason justifying a choice already made.
    choices = cast(Any, Literal.__getitem__((*codes, NONE)))
    return create_model(
        "JudgeChoice",
        reason=(str, ...),
        choice=(choices, ...),
        confidence=(cast(Any, Literal["high", "medium", "low"]), ...),
    )


def decision_schema_v2(codes: tuple[str, ...]) -> type[BaseModel]:
    """judge_v2's field order (choice first), kept so its cached answers stay valid."""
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


def full_system_prompt(version: str, ranges: tuple[str, ...] = ()) -> str:
    """The prompt file, with the catalogue's range list filled in where it asks for one
    (judge_v4_ranges, the range-list ablation)."""
    prompt = system_prompt(version)
    if RANGES_SLOT in prompt:
        if not ranges:
            raise ValueError(f"{version} needs the catalogue's range names")
        prompt = prompt.replace(RANGES_SLOT, ", ".join(ranges))
    return prompt


def judge(
    llm: StructuredLLM,
    text: str,
    candidates: pd.DataFrame,
    version: str = PROMPT_VERSION,
    ranges: tuple[str, ...] = (),
    cache_tag: str = "",
) -> JudgeDecision:
    scrubbed, _ = scrub(text)
    codes = tuple(str(c) for c in candidates["code"])
    listing = "\n".join(describe(row) for _, row in candidates.iterrows())
    schema = decision_schema_v2(codes) if version == "judge_v2" else decision_schema(codes)
    result = llm.structured(
        purpose="judge",
        system=full_system_prompt(version, ranges),
        user=f"Invoice line: {scrubbed!r}\n\nCandidates:\n{listing}",
        schema=schema,
        prompt_version=version,
        max_tokens=2048,  # headroom: Haiku 5.5's adaptive thinking counts toward max_tokens
        cache_tag=cache_tag,
    )
    return JudgeDecision.model_validate(result.model_dump())
