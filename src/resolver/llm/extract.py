"""LLM attribute extraction, merged with the rule-based parse.

Merge policy: rules win where they are reliable (sizes, an explicit FD rating, typed
codes); the LLM fills attributes the rules left unknown and adds what rules can't do well
(range names with typos, is_door / external / bespoke judgements). Text is PII-scrubbed
before it is sent.
"""

from dataclasses import replace
from functools import cache
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel

from resolver.llm.client import LLMClient
from resolver.normalise.dimensions import ParsedSizes, Size
from resolver.normalise.parse import ParsedLine
from resolver.normalise.pii import scrub

PROMPT_VERSION = "extract_v2"  # v2: made_to_measure separates altered from bespoke


class DoorExtraction(BaseModel):
    is_door: bool
    external: bool
    bespoke: bool
    made_to_measure: bool
    multi_product: bool
    supplier: Literal["LPD", "Deanta", "XL Joinery"] | None
    range_name: str | None
    range_in_vocabulary: bool
    finish: Literal["prefinished", "unfinished", "primed", "laminate"] | None
    glazing: Literal["glazed", "unglazed", "solid"] | None
    lights: int | None
    panels: int | None
    fire_rating: Literal[30, 60] | None
    door_type: Literal["single", "pair", "bifold", "pocket"] | None
    colour: str | None
    material: str | None
    width_mm: int | None
    height_mm: int | None
    thickness_mm: int | None


@cache
def system_prompt(range_vocabulary: tuple[str, ...]) -> str:
    template = (files("resolver.llm") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
        encoding="utf-8"
    )
    return template.replace("{range_vocabulary}", ", ".join(range_vocabulary))


MAX_TOKENS = 2048  # headroom: Haiku 5.5's adaptive thinking counts toward max_tokens


def _user(text: str) -> str:
    scrubbed, _ = scrub(text)
    return f"Line: {scrubbed!r}"


def extract(llm: LLMClient, text: str, range_vocabulary: tuple[str, ...]) -> DoorExtraction:
    return llm.structured(
        purpose="extract",
        system=system_prompt(range_vocabulary),
        user=_user(text),
        schema=DoorExtraction,
        prompt_version=PROMPT_VERSION,
        max_tokens=MAX_TOKENS,
    )


def extract_is_cached(llm: LLMClient, text: str, range_vocabulary: tuple[str, ...]) -> bool:
    """Is this line's extraction already in the disk cache (so it costs $0)?"""
    return llm.is_cached(
        system=system_prompt(range_vocabulary),
        user=_user(text),
        schema=DoorExtraction,
        prompt_version=PROMPT_VERSION,
        max_tokens=MAX_TOKENS,
    )


def merge(parsed: ParsedLine, x: DoorExtraction) -> ParsedLine:
    """Rule results first; LLM values only where the rules found nothing."""
    sizes = parsed.sizes
    if sizes.size is None and x.width_mm and x.height_mm:
        llm_size = Size(max(x.height_mm, x.width_mm), min(x.height_mm, x.width_mm), x.thickness_mm)
        sizes = ParsedSizes(
            size=llm_size,
            altered_size=sizes.altered_size,
            all_sizes=[llm_size],
            bespoke=sizes.bespoke or x.bespoke,
            width_only_mm=sizes.width_only_mm,
            made_to_measure=sizes.made_to_measure or x.made_to_measure,
        )
    else:
        # Bespoke / made-to-measure are judgements the LLM reads better than regex: OR them.
        sizes = replace(
            sizes,
            bespoke=sizes.bespoke or x.bespoke,
            made_to_measure=sizes.made_to_measure or x.made_to_measure,
        )
    return replace(
        parsed,
        sizes=sizes,
        fire_rating=parsed.fire_rating or x.fire_rating,
        glazing=parsed.glazing or (x.glazing if x.glazing != "solid" else None),
        finish=parsed.finish or x.finish,
        door_type=parsed.door_type or (x.door_type if x.door_type != "single" else None),
        colours=parsed.colours or ([x.colour.lower()] if x.colour else []),
        materials=parsed.materials or ([x.material.lower()] if x.material else []),
        external=parsed.external or x.external,
        range_hint=x.range_name,
        supplier_hint=x.supplier,
        llm_is_door=x.is_door,
    )
