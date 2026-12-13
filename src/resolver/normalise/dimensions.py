"""Door-size parsing for hand-typed invoice lines.

Fixes the v1 parser's known failures (tests/legacy/test_v1_parser.py):
- '1,981mm' thousands separators
- feet-and-inches ('2'6 x 6'6', '2' 6" x 6' 6"')
- 'altered to / cut down to' sizes being read as the catalogue size

Sizes are written in any order (usually width x height). Each number is converted to mm
and assigned a role by plausibility: height 1700-2500 mm, width 300-1700 mm,
thickness 25-60 mm.
"""

import re
from dataclasses import dataclass

# Imperial door sizes (inches) -> the nominal metric size used in UK catalogues.
INCH_TO_MM = {
    15: 381, 18: 457, 21: 533, 24: 610, 27: 686, 28: 711, 30: 762, 32: 813, 33: 838,
    34: 864, 36: 914, 42: 1067, 46: 1168, 48: 1219, 54: 1372, 60: 1524,
    78: 1981, 80: 2032, 81: 2057, 82: 2083, 84: 2134,
}  # fmt: skip

HEIGHT_MM = (1700, 2500)
WIDTH_MM = (300, 1700)
THICKNESS_MM = (25, 60)

BESPOKE_PATTERNS = re.compile(
    r"\b(cut(?:ting)? down|cut to|down to|altered?|alteration|reduced? to|"
    r"trimm?(?:ed|ing)? to|sized down|made to measure|made to (?=\d)|to size|bespoke|"
    r"re-?lip(?:ped)?|special size)\b"
)
# Made to measure: no stock door was cut, so there's no base code (NO_MATCH bespoke_size).
# "made to" only counts when a size follows ("made to 720 x 1440"), not "made to fit".
MADE_TO_MEASURE_PATTERNS = re.compile(r"\b(made to measure|bespoke|special size|made to (?=\d))")
# "640 x 1835 made out of 686 x 1981": the size AFTER these phrases is the one ordered.
SOURCE_SIZE_PATTERNS = re.compile(r"\b(made (?:out )?of|cut from|from an?|from)\b")

_FEET_MARK = r"(?:'|\u2019|ft)"
_INCH_MARK = r"(?:\"|\u201d|in(?:ch(?:es)?)?)"
_FEET_INCHES = re.compile(rf"(\d)\s*{_FEET_MARK}\s*(\d{{1,2}})?\s*{_INCH_MARK}?")
_NUMBER = re.compile(r"\d{1,2},\d{3}|\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Size:
    height_mm: int
    width_mm: int
    thickness_mm: int | None = None


@dataclass(frozen=True)
class ParsedSizes:
    size: Size | None  # the size as ordered (before any alteration)
    altered_size: Size | None  # the size it was cut/altered to, if stated
    all_sizes: list[Size]  # every complete size on the line (multi-door lines)
    bespoke: bool  # altered OR made to measure
    # Only a width was given ("ely 26" = 2'6", "ihh 726 fire door"); height unknown.
    width_only_mm: int | None = None
    made_to_measure: bool = False

    @property
    def altered(self) -> bool:
        """A stock door, identified by its ordered size, that was then cut down / re-sized.

        Labelling policy v2: such lines get the base door's code plus altered=True.
        Made-to-measure doors have no base door, so they stay NO_MATCH.
        """
        return self.bespoke and not self.made_to_measure and self.size is not None


# Trade shorthand: a width in feet-and-inches written without the mark ("ely 26" = 2'6").
# Only values that are never inch door widths, so there's no ambiguity with "30" = 30".
FEET_SHORTHAND_MM = {20: 610, 23: 686, 26: 762, 29: 838}
# Metric door widths that appear without a height ("726 fire door").
STANDARD_WIDTHS_MM = {457, 526, 533, 610, 626, 686, 711, 726, 762, 813, 826, 838, 864, 914, 926}


def _to_mm(value: float, inches: bool) -> int:
    """Convert one number to mm, reading it as inches when `inches` is set."""
    if not inches:
        return int(value)
    if int(value) == value and int(value) in INCH_TO_MM:
        return INCH_TO_MM[int(value)]
    return round(value * 25.4)


def _feet_inches_to_mm(feet: int, inches: int) -> int:
    total = feet * 12 + inches
    return INCH_TO_MM.get(total, round(total * 25.4))


def _numbers_in(segment: str) -> list[int]:
    """All dimension-like numbers in one size expression, in mm, in order of appearance.

    Units are decided for the expression as a whole: if it contains an inch-sized
    height (70-96), every small number in it is inches ("32 x 80", "31 x 79"). Otherwise
    small numbers are inches only when they are standard inch door widths that aren't
    also door thicknesses, so "1981 x 762 x 35" keeps 35 mm.
    """

    def repl(m: re.Match[str]) -> str:
        mm = _feet_inches_to_mm(int(m.group(1)), int(m.group(2) or 0))
        return f" {mm}mm "

    segment = _FEET_INCHES.sub(repl, segment)
    tokens: list[tuple[float, str]] = []
    for m in _NUMBER.finditer(segment):
        value = float(m.group(0).replace(",", ""))
        unit = segment[m.end() : m.end() + 4].lstrip()
        if unit.startswith("mm"):
            tokens.append((value, "mm"))
        elif unit.startswith(('"', "\u201d", "in")):
            tokens.append((value, "in"))
        else:
            tokens.append((value, "?"))

    imperial_expr = any(u != "mm" and 70 <= v <= 96 for v, u in tokens)
    has_metric_height = any(HEIGHT_MM[0] <= v <= HEIGHT_MM[1] for v, u in tokens if u != "in")
    out: list[int] = []
    for value, unit in tokens:
        if unit == "mm":
            out.append(int(value))
        elif unit == "in":
            out.append(_to_mm(value, inches=True))
        elif value > 96:
            out.append(int(value))
        elif (imperial_expr and not has_metric_height) or (
            int(value) in INCH_TO_MM and not THICKNESS_MM[0] <= value <= THICKNESS_MM[1]
        ):
            out.append(_to_mm(value, inches=True))
        else:
            out.append(int(value))  # a thickness in mm, or noise
    return out


def _size_from_numbers(numbers: list[int]) -> Size | None:
    heights = [n for n in numbers if HEIGHT_MM[0] <= n <= HEIGHT_MM[1]]
    widths = [n for n in numbers if WIDTH_MM[0] <= n <= WIDTH_MM[1]]
    thicknesses = [n for n in numbers if THICKNESS_MM[0] <= n <= THICKNESS_MM[1]]
    if not heights:
        # Non-standard (cupboard / cut-down) door, e.g. "628 x 1195": keep it, the larger
        # side is the height. It won't match the catalogue, which is the point.
        big = sorted((n for n in numbers if n >= WIDTH_MM[0]), reverse=True)
        if len(big) >= 2 and big[0] >= 900:
            return Size(big[0], big[1], thicknesses[0] if thicknesses else None)
        return None
    if not widths:
        return None
    height = heights[0]
    width = next((w for w in widths if w != height), None)
    if width is None:
        return None
    return Size(height, width, thicknesses[0] if thicknesses else None)


# A "size expression": 2-3 dimensions joined by x / by / *. A dimension is a number with an
# optional unit; a second number is only allowed after a feet mark (2' 6"). The lookbehind
# stops a match starting inside a token like "fd30".
_NUM = r"\d[\d,\.]*"
_DIM = rf"{_NUM}\s*(?:{_FEET_MARK}\s*(?:\d{{1,2}}\s*{_INCH_MARK}?)?|mm|{_INCH_MARK})?"
_SIZE_EXPR = re.compile(rf"(?<![a-z\d])(?:{_DIM}\s*(?:x|by|\*|\u00d7)\s*){{1,2}}{_DIM}", re.I)


def parse_sizes(text: str) -> ParsedSizes:
    text = text.lower()
    bespoke_match = BESPOKE_PATTERNS.search(text)
    source_match = SOURCE_SIZE_PATTERNS.search(text)
    # "made to 640 x 1835 out of 686 x 1981" names a source door, so it's an alteration.
    made_to_measure = bool(MADE_TO_MEASURE_PATTERNS.search(text)) and not source_match
    sizes: list[tuple[int, Size]] = []
    for m in _SIZE_EXPR.finditer(text):
        size = _size_from_numbers(_numbers_in(m.group(0)))
        if size:
            # Pick up a thickness written just before the expression ("44 x 1981 x 838",
            # "35 762 x 1981") if the expression itself had none.
            if size.thickness_mm is None:
                before = re.search(r"(?<![a-z\d])(\d{2})\s*(?:mm)?\s*(?:x\s*)?$", text[: m.start()])
                if before and THICKNESS_MM[0] <= int(before.group(1)) <= THICKNESS_MM[1]:
                    size = Size(size.height_mm, size.width_mm, int(before.group(1)))
            sizes.append((m.start(), size))

    if not sizes:
        loose = _loose_size(text)
        if loose:
            sizes.append((0, loose))
    if not sizes:
        return ParsedSizes(
            None,
            None,
            [],
            bespoke=bool(bespoke_match),
            width_only_mm=_width_only(text),
            made_to_measure=made_to_measure,
        )

    ordered = sizes[0][1]
    altered = None
    # A size on each side of "made out of / from" is itself evidence of an alteration.
    if source_match and len(sizes) >= 2:
        after_source = [s for pos, s in sizes if pos > source_match.start()]
        before_source = [s for pos, s in sizes if pos < source_match.start()]
        if after_source and before_source:
            return ParsedSizes(
                size=after_source[0],
                altered_size=before_source[0],
                all_sizes=[s for _, s in sizes],
                bespoke=True,
            )
    if bespoke_match:
        # A size that appears after "cut down to / altered to" is the altered size.
        sizes_after = [s for pos, s in sizes if pos > bespoke_match.start()]
        sizes_before = [s for pos, s in sizes if pos < bespoke_match.start()]
        if sizes_after:
            altered = sizes_after[0]
            ordered = sizes_before[0] if sizes_before else ordered
        if altered is None:
            # "altered to 1840 high": a single number after the phrase
            tail = text[bespoke_match.end() :]
            single = re.search(r"\d[\d,]*", tail)
            if single:
                value = int(single.group(0).replace(",", ""))
                if HEIGHT_MM[0] <= value <= HEIGHT_MM[1]:
                    altered = Size(value, ordered.width_mm, ordered.thickness_mm)
                elif WIDTH_MM[0] <= value <= WIDTH_MM[1] and "high" not in tail[:20]:
                    altered = Size(ordered.height_mm, value, ordered.thickness_mm)
                elif "high" in tail[:20] and value > 500:
                    altered = Size(value, ordered.width_mm, ordered.thickness_mm)
    return ParsedSizes(
        size=ordered,
        altered_size=altered,
        all_sizes=[s for _, s in sizes],
        bespoke=bool(bespoke_match),
        made_to_measure=made_to_measure,
    )


_LOOSE_NUMBER = re.compile(r"(?<![\d.])(?:\d{1,2},\d{3}|\d{2,4})(?![\d.])")


def _loose_size(text: str) -> Size | None:
    """Fallback when there's no 'A x B' expression: 'ely 686 1981', '762 xx 1981',
    '686v x 1981', '30 78'. Needs one door-height and one door-width number."""
    cleaned = re.sub(r"\bfd\s?\d+\b", " ", text)  # fire ratings aren't sizes
    cleaned = re.sub(r"(?<=\d)[a-z]+\b", " ", cleaned)  # '686v' -> '686'
    values = [int(v.replace(",", "")) for v in _LOOSE_NUMBER.findall(cleaned)]
    if any(70 <= v <= 96 for v in values) and not any(v > 96 for v in values):
        values = [INCH_TO_MM.get(v, v) for v in values]  # '30 78' -> inches
    return _size_from_numbers([v for v in values if v >= WIDTH_MM[0]])


def _width_only(text: str) -> int | None:
    """A single width with no height: '2'6', 'ely 26', '726 fire door'. None if ambiguous."""
    feet = _FEET_INCHES.search(text)
    if feet:
        return _feet_inches_to_mm(int(feet.group(1)), int(feet.group(2) or 0))
    cleaned = re.sub(r"\bfd\s?\d+\b", " ", text)
    found = {
        FEET_SHORTHAND_MM.get(v, v)
        for v in (int(t) for t in re.findall(r"(?<![\d.,])\d{2,3}(?![\d.,])", cleaned))
        if v in FEET_SHORTHAND_MM or v in STANDARD_WIDTHS_MM
    }
    return found.pop() if len(found) == 1 else None
