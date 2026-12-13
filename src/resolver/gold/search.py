"""Catalogue search for the labelling app.

Fuzzy word-set matching over product descriptions, with two fixes found on dev item
748386abd130, where the right code ranked 868th of ~3,800 and the app showed 15:

- Spelling variants are normalised on both sides. LPD writes "Pre Finished", Deanta and
  most invoices write "prefinished"; as different words, "prefinished" in a query matched
  every Deanta title and none of LPD's, burying LPD's prefinished products.
- Ties are broken by the line's width. A range comes in many sizes with identical
  descriptions apart from the numbers, so the right size could fall past the cut-off.

The default query is the line's first line only: later lines are often room lists.
"""

import re

import pandas as pd
from rapidfuzz import fuzz, process

from resolver.normalise.dimensions import parse_sizes
from resolver.normalise.parse import normalise_text

VARIANTS = [
    (re.compile(r"\bpre[\s-]+finished\b"), "prefinished"),
    (re.compile(r"\bun[\s-]+finished\b"), "unfinished"),
]
WIDTH_TOLERANCE_MM = 10


def normalise_query(text: str) -> str:
    text = text.lower()
    for pattern, replacement in VARIANTS:
        text = pattern.sub(replacement, text)
    return text


def default_query(description: str) -> str:
    lines = [line.strip() for line in description.splitlines() if line.strip()]
    return lines[0].lower() if lines else ""


def width_hint(description: str) -> int | None:
    sizes = parse_sizes(normalise_text(description))
    if sizes.size is not None:
        return sizes.size.width_mm
    return sizes.width_only_mm


def search(
    query: str, pool: pd.DataFrame, width_mm: int | None = None, limit: int = 15
) -> list[tuple[str, float]]:
    """(code, score) for the best matches; `pool` is indexed by code."""
    choices = pool["official_description"].map(normalise_query).to_dict()
    hits = process.extract(normalise_query(query), choices, scorer=fuzz.token_set_ratio, limit=None)

    widths = {str(code): float(w) for code, w in pool["width_mm"].items()}

    def width_miss(code: str) -> int:
        if width_mm is None:
            return 0
        return int(abs(widths[code] - width_mm) > WIDTH_TOLERANCE_MM)

    ranked = sorted(hits, key=lambda h: (-h[1], width_miss(str(h[2]))))
    return [(str(code), float(score)) for _, score, code in ranked[:limit]]
