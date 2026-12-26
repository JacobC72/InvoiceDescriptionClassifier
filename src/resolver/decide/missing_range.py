"""Hold back an ASSIGN when the line names a range the catalogue doesn't have.

The LLM extraction reports a range name and whether it is in the catalogue. In the drift
test (docs/drift_test.md) it had flagged every wrong code, and nothing used the flag.

The flag alone isn't enough: a line says "Utah" where the catalogue says "Utah 3L", or
misspells a name, and the extraction calls it missing. So a code is held back only if the
name also doesn't resemble the range of the product being assigned.
"""

from rapidfuzz import fuzz

from resolver.llm.extract import DoorExtraction

# 0-100. Anything from 60 to 75 gave the same answers on dev, the backfill and the drift
# test (26 Dec 2026), so this isn't a tuned value.
MIN_SIMILARITY = 70.0

# Words that describe a variant, not a range: sharing one isn't a resemblance.
VARIANT_WORDS = frozenset({"light", "lights", "half", "full", "panel", "panels", "door"})


def name_words(name: str) -> list[str]:
    """The words that identify a range: no counts ("4L", "9") and no variant words."""
    return [w for w in name.lower().split() if w.isalpha() and w not in VARIANT_WORDS]


def names_missing_range(extraction: DoorExtraction | None, assigned_range: str | None) -> bool:
    """Does the line name a range that is neither in the catalogue nor like the one assigned?

    assigned_range: None if the product has no range name; no name can resemble it."""
    if extraction is None or extraction.range_in_vocabulary or not extraction.range_name:
        return False
    named = name_words(extraction.range_name)
    if not named:  # only counts or variant words: no range was really named
        return False
    assigned = name_words(assigned_range or "")
    return all(fuzz.ratio(a, b) < MIN_SIMILARITY for a in named for b in assigned)
