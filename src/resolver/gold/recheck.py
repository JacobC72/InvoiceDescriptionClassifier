"""Re-check queue for labelling policy changes.

Policy v2 (13 Dec 2026): a cut-down stock door gets its base code + altered=True;
external doors are not_a_door; a size the range isn't listed in is not_in_catalogue (sold
by the supplier) or too_vague (typo).
Policy v3 (13 Dec 2026, later): a pair / bi-fold line gets the supplier's set code if one
exists, otherwise the single door code (Deanta sells no sets).

Labels written before a change that could be affected by it are queued so the labeller
can revisit them in the app. The queue is computed from the item text and the old label
only. For the test split it is meant to be worked through by the human in the app: never
print test items elsewhere.
"""

import re

from resolver.gold.schema import (
    POLICY_V2_DATE,
    POLICY_V3_DATE,
    GoldItem,
    GoldLabel,
    NoMatchReason,
)
from resolver.normalise.dimensions import parse_sizes
from resolver.normalise.parse import EXTERNAL_WORDS, normalise_text

PAIR_WORDS = re.compile(r"\b(pairs?|bifolds?|french|double doors?)\b")


def recheck_reasons(item: GoldItem, label: GoldLabel) -> list[str]:
    """Why this label might need changing under the newer policies (empty = leave it)."""
    text = normalise_text(item.description)
    reasons = []
    if label.labelled_at < POLICY_V2_DATE:
        if parse_sizes(text).bespoke and not label.altered:
            reasons.append("alteration wording: base code + altered?")
        if EXTERNAL_WORDS.search(text) and label.no_match_reason != NoMatchReason.NOT_A_DOOR:
            reasons.append("external wording: not_a_door?")
        if label.no_match_reason == NoMatchReason.BESPOKE_SIZE:
            reasons.append("was bespoke_size: identifiable base door → code + altered?")
        if label.no_match_reason == NoMatchReason.NOT_IN_CATALOGUE:
            reasons.append("was not_in_catalogue: external → not_a_door; typo size → too_vague?")
    if label.labelled_at < POLICY_V3_DATE and PAIR_WORDS.search(text):
        reasons.append("pair/bifold: supplier's set code if it exists, else the single door")
    return reasons
