"""Re-check queue for labelling policy v2 (13 Dec 2026).

Policy v2 changed three rules: a cut-down stock door gets its base code + altered=True;
external doors are not_a_door; a size the range isn't listed in is not_in_catalogue (sold
by the supplier) or too_vague (typo). Labels written before the change that could be
affected are queued here so the labeller can revisit them in the app.

The queue is computed from the item text and the old label only. For the test split it is
meant to be worked through by the human in the app: never print test items elsewhere.
"""

from resolver.gold.schema import POLICY_V2_DATE, GoldItem, GoldLabel, NoMatchReason
from resolver.normalise.dimensions import parse_sizes
from resolver.normalise.parse import EXTERNAL_WORDS, normalise_text


def recheck_reasons(item: GoldItem, label: GoldLabel) -> list[str]:
    """Why this label might need changing under policy v2 (empty = leave it)."""
    if label.labelled_at >= POLICY_V2_DATE:
        return []  # already (re)labelled under v2
    text = normalise_text(item.description)
    reasons = []
    if parse_sizes(text).bespoke and not label.altered:
        reasons.append("alteration wording: base code + altered?")
    if EXTERNAL_WORDS.search(text) and label.no_match_reason != NoMatchReason.NOT_A_DOOR:
        reasons.append("external wording: not_a_door?")
    if label.no_match_reason == NoMatchReason.BESPOKE_SIZE:
        reasons.append("was bespoke_size: identifiable base door → code + altered?")
    if label.no_match_reason == NoMatchReason.NOT_IN_CATALOGUE:
        reasons.append("was not_in_catalogue: external → not_a_door; typo size → too_vague?")
    return reasons
