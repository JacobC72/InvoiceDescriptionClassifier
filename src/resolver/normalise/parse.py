"""Parse one messy invoice line into structured, *optional* attributes.

An attribute that isn't written stays None: unknown, not mismatched
(docs/02_research_and_approaches.md, "Missing attributes are unknown"). Only what the text
supports is extracted. Inference and defaults happen later, at ranking time.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from rapidfuzz import fuzz, process

from resolver.catalogue.attributes import COLOURS, MATERIALS
from resolver.normalise.dimensions import ParsedSizes, parse_sizes

# Shorthand seen in the invoices (mined from dev-period lines only).
ABBREVIATIONS = {
    r"\bp\s?/\s?f\b": "prefinished",
    r"\bpre\s?fin(?:ished)?\b": "prefinished",
    r"\bu\s?/\s?f\b": "unfinished",
    r"\bun\s?fin(?:ished)?\b": "unfinished",
    r"\bw\s?/\s?p\b": "white primed",
    r"\bc\s?/\s?w\b": "complete with",
    r"\bglz\b": "glazed",
    r"\bbi\s?-?\s?folds?\b": "bifold",
    r"\bfd\s?(30|60)\b": r"fd\1",
    r"\bfire\s?check\b": "fd30",
    r"\bcol\b": "colonial",
    r"\bxgg\b": "2xg",
    r"\btext\b": "textured",
    r"\b0ak\b": "oak",  # zero for O
    # Catalogue titles use both "4P"/"4L" and "4 Panel"/"4 Light": emit both forms.
    r"\b(\d) ?(?:panels?|p)\b": r"\1p \1 panel",
    r"\b(\d) ?(?:lights?|l)\b": r"\1l \1 light",
}

EXTERNAL_WORDS = re.compile(
    r"\b(external|exterior|front door|back door|outside|composite|upvc|cill|sill|letterbox|"
    r"threshold|stable door|garage)\b"
)


@dataclass(frozen=True)
class ParsedLine:
    raw: str
    text: str  # normalised, abbreviations expanded, typos corrected
    sizes: ParsedSizes
    fire_rating: int | None  # None = not stated
    glazing: str | None  # glazed | unglazed | None
    finish: str | None  # prefinished | unfinished | primed | laminate | None
    door_type: str | None  # pair | bifold | pocket | None (= probably single)
    colours: list[str] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    external: bool = False
    code_tokens: list[str] = field(default_factory=list)  # look like supplier codes
    corrections: dict[str, str] = field(default_factory=dict)  # typo -> catalogue word
    # Filled only by LLM extraction (resolver.llm.extract.merge):
    range_hint: str | None = None
    supplier_hint: str | None = None
    llm_is_door: bool | None = None


def normalise_text(text: str) -> str:
    text = text.lower().replace("\r\n", "\n")
    quotes: dict[str, str | int | None] = {
        "\u2019": "'",
        "\u2018": "'",
        "\u201d": '"',
        "\u201c": '"',
        "\u00d7": "x",
    }
    text = text.translate(str.maketrans(quotes))
    text = re.sub(r"\s+", " ", text).strip()
    for pattern, replacement in ABBREVIATIONS.items():
        text = re.sub(pattern, replacement, text)
    return text


@lru_cache(maxsize=1)
def _default_vocabulary() -> tuple[str, ...]:
    from resolver.catalogue.build import load_catalogue

    catalogue = load_catalogue()
    words: set[str] = set()
    for column in ("range_name", "title"):
        for value in catalogue[column].dropna():
            words.update(re.findall(r"[a-z]{4,}", str(value).lower()))
    return tuple(sorted(words))


# Real words that sit close to a catalogue word and must not be "corrected". Found by
# inspecting every correction made on dev-period lines (blank -> black, lounge -> long ...).
PROTECTED_WORDS = {"lounge", "longe", "blank", "rated", "width", "liner"}


def correct_spelling(text: str, vocabulary: Iterable[str]) -> tuple[str, dict[str, str]]:
    """Snap near-miss words onto the catalogue vocabulary ('belise' -> 'belize',
    'prefinshed' -> 'prefinished').

    Guards against false corrections: 5+ letters, similarity >= 80, same first letter
    (typos rarely change it; this blocks 'chester' -> 'rochester', 'right' -> 'light'),
    and a small list of protected real words.
    """
    vocab = list(vocabulary)
    vocab_set = set(vocab)
    corrections: dict[str, str] = {}

    def fix(m: re.Match[str]) -> str:
        word = m.group(0)
        if word in vocab_set or len(word) < 5 or word in PROTECTED_WORDS:
            return word
        same_initial = [v for v in vocab if v[0] == word[0]]
        hit = process.extractOne(word, same_initial, scorer=fuzz.ratio, score_cutoff=80)
        if hit is None:
            return word
        corrections[word] = hit[0]
        return str(hit[0])

    return re.sub(r"[a-z]+", fix, text), corrections


def _first(patterns: list[tuple[str, str]], text: str) -> str | None:
    for pattern, value in patterns:
        if re.search(pattern, text):
            return value
    return None


def parse_line(raw: str, vocabulary: Iterable[str] | None = None) -> ParsedLine:
    text = normalise_text(raw)
    text, corrections = correct_spelling(text, vocabulary or _default_vocabulary())

    fire = re.search(r"\bfd(30|60)\b|\b(30|60) ?min", text)
    fire_rating = (
        int(fire.group(1) or fire.group(2))
        if fire
        else (30 if re.search(r"\bfire (?:door|rated)\b", text) else None)
    )
    glazing = _first(
        [
            (r"\bunglazed\b|\bno glass\b", "unglazed"),
            (
                r"\bglazed\b|\bglass\b|\b\d+ ?x?l\b|\b\d+ ?lights?\b|\blite\b|\bvision\b|\bxg\b"
                r"|\bclear\b|\bobscure\b|\bfrosted\b|\betched\b",
                "glazed",
            ),
        ],
        text,
    )
    finish = _first(
        [
            (r"\bprefinished\b|\bpre finished\b", "prefinished"),
            (r"\bunfinished\b|\bun finished\b", "unfinished"),
            (r"\bprimed\b", "primed"),
            (r"\blaminated?\b", "laminate"),
        ],
        text,
    )
    door_type = _first(
        [
            (r"\bpairs?\b|\bfrench\b|\bdouble doors?\b", "pair"),
            (r"\bbifold\b", "bifold"),
            (r"\bpocket\b", "pocket"),
        ],
        text,
    )
    colours = [c for c in COLOURS if re.search(rf"\b{re.escape(c)}\b", text)]
    materials = [m for m in MATERIALS if re.search(rf"\b{m}\b", text)]
    code_tokens = [
        t
        for t in re.findall(r"\b(?=[a-z0-9-]*[a-z])(?=[a-z0-9-]*\d)[a-z0-9-]{6,}\b", text)
        if not re.fullmatch(r"fd\d+|\d+(mm|x\d+)?|\d+x\d+(x\d+)?", t)
    ]
    return ParsedLine(
        raw=raw,
        text=text,
        sizes=parse_sizes(text),
        fire_rating=fire_rating,
        glazing=glazing,
        finish=finish,
        door_type=door_type,
        colours=[c for c in colours if not any(c != o and c in o for o in colours)],
        materials=materials,
        external=bool(EXTERNAL_WORDS.search(text)),
        code_tokens=code_tokens,
        corrections=corrections,
    )
