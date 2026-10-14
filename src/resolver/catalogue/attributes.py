"""Derive structured attributes from supplier product titles and size strings.

Supplier pages are inconsistent ("Pre-Finished", "Prefinished", "Pre  Finished"), so
everything goes through `normalise_title` first and is matched on whole words.
"""

import re
from dataclasses import dataclass

from resolver.catalogue.schema import DoorType, Finish, Glazing

# Longest phrases first so "charcoal black" wins over "black".
COLOURS = [
    "light ash grey",
    "dark ash grey",
    "black ash",
    "ash grey",
    "charcoal black",
    "anthracite grey",
    "light grey",
    "medium grey",
    "dark grey",
    "umber grey",
    "white grey",
    "silver grey",
    "smoked",
    "white",
    "grey",
    "black",
    "cream",
    "sage",
    "blonde",
]
MATERIALS = ["walnut", "oak", "pine", "hemlock", "hardwood", "softwood", "sapele"]
GLASS_TYPES = ["clear", "obscure", "etched", "frosted", "reeded", "tinted"]

FINISH_PATTERNS: list[tuple[str, Finish]] = [
    (r"\bpre ?finished\b", Finish.PREFINISHED),
    (r"\bun ?finished\b", Finish.UNFINISHED),
    (r"\bprimed\b", Finish.PRIMED),
    (r"\blaminated?\b", Finish.LAMINATE),
]

# Words that describe attributes captured elsewhere; what's left of a title is the range.
_NON_RANGE_WORDS = {
    "deanta",
    "lpd",
    "internal",
    "interior",
    "door",
    "doors",
    "with",
    "and",
    "glass",
    "glazed",
    "unglazed",
    "fire",
    "fd30",
    "fd60",
    "pre",
    "prefinished",
    "finished",
    "unfinished",
    "primed",
    "plus",
    "laminate",
    "laminated",
    "pair",
    "rebated",
    "bi",
    "fold",
    "bifold",
    "pocket",
    "textured",
    "moulded",
    "smooth",
    "solid",
    "medium",
    "dark",
    "charcoal",
    "anthracite",
    "umber",
    "silver",
    "brushed",
    "toughened",
}

FIRE_WORDS = re.compile(r"\bfd ?(30|60)\b|\b(30|60) ?min")


def normalise_title(title: str) -> str:
    """Lowercase, unify hyphens/whitespace: 'Pre-Finished  Oak' -> 'pre finished oak'."""
    text = title.lower().replace("-", " ").replace("/", " ")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _first_phrase(text: str, phrases: list[str]) -> str | None:
    for phrase in phrases:
        if re.search(rf"\b{re.escape(phrase)}\b", text):
            return phrase
    return None


def finish_from_text(text: str) -> Finish | None:
    norm = normalise_title(text)
    for pattern, finish in FINISH_PATTERNS:
        if re.search(pattern, norm):
            return finish
    return None


def glazing_from_title(title: str) -> Glazing:
    norm = normalise_title(title)
    if re.search(r"\bunglazed\b", norm):
        return Glazing.UNGLAZED
    # "Glazed", "with Glass", or light counts like "1L", "4L", "3 Light", "1SL"
    if re.search(r"\bglazed\b|\bglass\b|\b\d+ ?s?l\b|\b\d+ light\b|\blite\b", norm):
        return Glazing.GLAZED
    return Glazing.SOLID


def door_type_from_title(title: str, subcategory: str | None = None) -> DoorType:
    norm = normalise_title(title)
    sub = normalise_title(subcategory or "")
    if "room divider" in norm or "room divider" in sub or "roomfold" in sub:
        return DoorType.ROOM_DIVIDER
    if re.search(r"\bpocket\b", norm):
        return DoorType.POCKET
    if re.search(r"\bbi ?fold\b", norm):
        return DoorType.BIFOLD
    if re.search(r"\bpairs?\b", norm) or "pair" in sub:
        return DoorType.PAIR
    return DoorType.SINGLE


def fire_rating_from_text(*texts: str | None) -> int:
    for text in texts:
        if not text:
            continue
        match = FIRE_WORDS.search(normalise_title(text))
        if match:
            return int(match.group(1) or match.group(2))
    return 0


def range_from_title(title: str) -> str:
    """What's left after removing supplier, colour, material, finish and door words."""
    norm = normalise_title(title)
    for phrase in COLOURS + MATERIALS + GLASS_TYPES:
        norm = re.sub(rf"\b{re.escape(phrase)}\b", " ", norm)
    tokens = [t for t in norm.split() if t not in _NON_RANGE_WORDS]
    return " ".join(
        t.upper() if re.fullmatch(r"\d+[a-z]+|[a-z]+\d+", t) else t.title() for t in tokens
    )


@dataclass(frozen=True)
class TitleAttributes:
    range_name: str
    material: str | None
    colour: str | None
    finish: Finish | None
    glazing: Glazing
    glass_type: str | None
    door_type: DoorType
    fire_rating: int


def attributes_from_title(title: str, subcategory: str | None = None) -> TitleAttributes:
    norm = normalise_title(title)
    glazing = glazing_from_title(title)
    return TitleAttributes(
        range_name=range_from_title(title),
        material=_first_phrase(norm, MATERIALS),
        colour=_first_phrase(norm, COLOURS),
        finish=finish_from_text(title),
        glazing=glazing,
        glass_type=_first_phrase(norm, GLASS_TYPES) if glazing == Glazing.GLAZED else None,
        door_type=door_type_from_title(title, subcategory),
        fire_rating=fire_rating_from_text(title),
    )


@dataclass(frozen=True)
class Size:
    height_mm: int
    width_mm: int
    thickness_mm: int | None


def parse_size(text: str) -> Size | None:
    """Parse supplier size strings, always written height x width [x thickness].

    Handles '1981 x 686mm / 27" x 35', '2040 x 726mm x 40', '1981 x 610 x 35 mm',
    '1981x838x100mm'. Imperial annotations ('/ 27"') are dropped; mm is authoritative.
    """
    cleaned = re.sub(r"/\s*\d+(\.\d+)?\s*\"", " ", text)
    numbers = [int(n) for n in re.findall(r"\d+", cleaned)]
    if len(numbers) < 2:
        return None
    height, width = numbers[0], numbers[1]
    thickness = numbers[2] if len(numbers) > 2 else None
    if not (1000 <= height <= 3000 and 250 <= width <= 2500):
        return None
    # Pocket-door kits list wall thickness (100/125 mm) in the third slot.
    if thickness is not None and not 20 <= thickness <= 70:
        thickness = None
    return Size(height, width, thickness)


def generated_code(prefix: str, title: str, size: Size) -> str:
    """Deterministic, human-readable key for products without a supplier code.

    'Deanta Ely White Internal FD60 Fire Door', 1981x610x54 -> 'DEA-ELY-WHITE-FD60-610x1981x54'
    """
    stop = {"deanta", "lpd", "internal", "interior", "door", "doors", "with", "and", "fire"}
    tokens = [t for t in normalise_title(title).split() if t not in stop]
    slug = "-".join(tokens).upper()
    dims = f"{size.width_mm}x{size.height_mm}"
    if size.thickness_mm:
        dims += f"x{size.thickness_mm}"
    return f"{prefix}-{slug}-{dims}"
