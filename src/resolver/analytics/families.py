"""Keyword groups for what v1's "Other" and "Fitting" categories hold (family inventory).

A rough, transparent breakdown for counting, not a classifier: each line goes to the first
group whose pattern matches, in the order below, and "unmatched" otherwise. The words are
generic trade vocabulary. Order matters: labour comes first so "fit door and frame" counts
as a fitting charge, and the specific products (frames, glass, seals...) come before the
generic "door" group.
"""

import re

GROUPS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        (
            "labour",
            r"\b(fit|fits|fitting|fitted|fitter|refit|labour|install\w*|remov\w*|"
            r"take out|hang|hanging|call out|site visit)\b",
        ),
        ("delivery", r"\b(deliver\w*|carriage|postage|courier)\b"),
        (
            "external_door",
            r"\b(external|exterior|front door|back door|composite|upvc|cill|sill|"
            r"letter ?box|garage)\b",
        ),
        ("frame_lining", r"\b(frames?|linings?|casings?|jambs?|door ?sets?|stops?)\b"),
        ("architrave_trim", r"\b(architraves?|skirtings?|trims?|plinths?|mouldings?)\b"),
        ("glass_glazing", r"\b(glass|glazing|glazed|vision|beads?|beading|aperture)\b"),
        ("seals", r"\b(intumescent|tumescent|smoke|seals?|strips?|brush)\b"),
        ("closer", r"\b(closers?|closure|check|overhead)\b"),
        ("plates_signage", r"\b(kick|push|finger|plates?|signs?|keep shut)\b"),
        ("fixings", r"\b(screws?|woodscrews?|csk|pozi|bzp|zyp|nails?|plugs?|fixings?)\b"),
        ("paint_finish", r"\b(paint\w*|stain|varnish|oil|primer|lacquer)\b"),
        ("timber_board", r"\b(ply|plywood|mdf|softwood|timber|boards?|battens?)\b"),
        ("door_other", r"\b(doors?|blanks?|leaf|leaves|flush|fd30|fd60)\b"),
    )
)
UNMATCHED = "unmatched"
GROUP_NAMES = (*(name for name, _ in GROUPS), UNMATCHED)


def keyword_group(text: str) -> str:
    lowered = str(text).lower()
    for name, pattern in GROUPS:
        if pattern.search(lowered):
            return name
    return UNMATCHED
