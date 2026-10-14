import pytest

from resolver.normalise.dimensions import Size
from resolver.normalise.parse import correct_spelling, normalise_text, parse_line

VOCAB = ["belize", "prefinished", "unfinished", "vancouver", "mexicano", "seville"]


def parse(text: str):  # type: ignore[no-untyped-def]
    return parse_line(text, vocabulary=VOCAB)


def test_abbreviations_expand() -> None:
    assert normalise_text("Ely P/F oak") == "ely prefinished oak"
    assert normalise_text("oak u/f bi-fold FD 30") == "oak unfinished bifold fd30"


def test_spelling_snaps_to_catalogue_vocabulary() -> None:
    text, fixes = correct_spelling("belise prefinshed oak vancover", VOCAB)
    assert text == "belize prefinished oak vancouver"
    assert fixes == {"belise": "belize", "prefinshed": "prefinished", "vancover": "vancouver"}


def test_short_and_unrelated_words_are_left_alone() -> None:
    text, fixes = correct_spelling("oak door kitchen", VOCAB)
    assert text == "oak door kitchen" and not fixes


def test_unstated_attributes_stay_unknown() -> None:
    p = parse("ely oak 686 x 1981")
    assert p.fire_rating is None
    assert p.glazing is None
    assert p.finish is None
    assert p.door_type is None
    assert p.sizes.size == Size(1981, 686)
    assert p.materials == ["oak"]


@pytest.mark.parametrize(
    ("text", "fire", "glazing", "finish"),
    [
        ("vancouver prefinished walnut fd30 door 762 x 1981", 30, None, "prefinished"),
        ("seville fire door white primed 686 x 1981", 30, None, "primed"),
        ("seville prefinished walnut 4 light 762 x 1981", None, "glazed", "prefinished"),
        ("unglazed malton hardwood 838 x 1981", None, "unglazed", None),
        ("ely half glazed u/f 610 x 1981", None, "glazed", "unfinished"),
    ],
)
def test_attributes(text: str, fire: int | None, glazing: str | None, finish: str | None) -> None:
    p = parse(text)
    assert (p.fire_rating, p.glazing, p.finish) == (fire, glazing, finish)


def test_door_type_and_external_signals() -> None:
    assert parse("oak french doors 1981 x 1168").door_type == "pair"
    assert parse("galway bifold 762 x 1981").door_type == "bifold"
    assert parse("hardwood external door 838 x 1981").external
    assert not parse("ely oak 686 x 1981").external


def test_code_like_tokens() -> None:
    assert parse("white mexicano texmex5p30").code_tokens == ["texmex5p30"]
    assert parse("ely oak fd30 686x1981 35mm").code_tokens == []


def test_colour_phrases_prefer_the_longest() -> None:
    assert parse("charcoal black vancouver 686 x 1981").colours == ["charcoal black"]


@pytest.mark.parametrize(
    ("word", "vocab"),
    [
        ("chester", ["rochester"]),  # a different (legacy) range, not a typo
        ("right", ["light"]),
        ("blank", ["black"]),
        ("bifold", ["fold"]),
    ],
)
def test_real_words_are_not_corrected(word: str, vocab: list[str]) -> None:
    assert correct_spelling(word, vocab) == (word, {})
