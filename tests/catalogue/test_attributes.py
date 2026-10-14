import pytest

from resolver.catalogue.attributes import (
    Size,
    attributes_from_title,
    fire_rating_from_text,
    generated_code,
    glazing_from_title,
    parse_size,
    range_from_title,
)
from resolver.catalogue.schema import DoorType, Finish, Glazing
from resolver.catalogue.sources import code_matches_size


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('1981 x 686mm / 27" x 35', Size(1981, 686, 35)),
        ("2040 x 726mm x 40", Size(2040, 726, 40)),
        ("1981 x 610 x 35 mm", Size(1981, 610, 35)),
        ("1981 x 1524 x 40 mm", Size(1981, 1524, 40)),  # pair
        ("1981x838x100mm", Size(1981, 838, None)),  # pocket kit: 100 is wall thickness
        ("2100 x 95mm x 28", None),  # door lining, not a door
        ('2.5"', None),
    ],
)
def test_parse_size(text: str, expected: Size | None) -> None:
    assert parse_size(text) == expected


@pytest.mark.parametrize(
    ("title", "glazing"),
    [
        ("Oak Vancouver Glazed 4L", Glazing.GLAZED),
        ("Deanta Ely White Internal Door with Glass", Glazing.GLAZED),
        ("Seville 1SL Prefinished Oak", Glazing.GLAZED),
        ("White Malton Unglazed 2L", Glazing.UNGLAZED),
        ("White Textured Mexicano", Glazing.SOLID),
    ],
)
def test_glazing(title: str, glazing: Glazing) -> None:
    assert glazing_from_title(title) == glazing


def test_attributes_from_lpd_title() -> None:
    attrs = attributes_from_title("Charcoal Black Vancouver Glazed 1L")
    assert attrs.range_name == "Vancouver 1L"
    assert attrs.colour == "charcoal black"
    assert attrs.glazing == Glazing.GLAZED
    assert attrs.door_type == DoorType.SINGLE


def test_attributes_from_deanta_title() -> None:
    attrs = attributes_from_title("Deanta Ely Half Light Prefinished Internal Oak Door with Glass")
    assert attrs.range_name == "Ely Half Light"
    assert attrs.material == "oak"
    assert attrs.finish == Finish.PREFINISHED


def test_attributes_from_xl_title() -> None:
    attrs = attributes_from_title("Palermo Internal Oak Rebated Door Pair with Clear Glass")
    assert attrs.door_type == DoorType.PAIR
    assert attrs.glass_type == "clear"
    assert attrs.range_name == "Palermo"


def test_colour_phrases_are_not_left_in_range() -> None:
    assert range_from_title("Deanta Montreal Prefinished Dark Ash Grey Internal Door") == "Montreal"
    assert range_from_title("Black Ash Laminated Vancouver Glazed 1L") == "Vancouver 1L"


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("Deanta Ely FD30 Fire Door", 30), ("60 Minutes", 60), ("Oak Wexford", 0), (None, 0)],
)
def test_fire_rating(text: str | None, minutes: int) -> None:
    assert fire_rating_from_text(text) == minutes


def test_generated_code_is_deterministic_and_readable() -> None:
    size = Size(1981, 610, 54)
    code = generated_code("DEA", "Deanta Ely White Internal FD60 Fire Door", size)
    assert code == "DEA-ELY-WHITE-FD60-610x1981x54"
    assert generated_code("DEA", "Deanta  Ely White Internal FD60 Fire Door", size) == code


@pytest.mark.parametrize(
    ("code", "size", "expected"),
    [
        ("TEXMEX5P27", Size(1981, 686, 35), True),  # 27" = 686 mm
        ("TEXMEX5P726", Size(2040, 726, 40), True),  # metric suffix
        ("OPFGOSUFP1027", Size(1981, 686, 35), True),  # pattern 10 + 27"
        ("ARNGREGL30", Size(1981, 686, 35), False),  # scraper misalignment: 30" on a 27" door
        ("GIRWP926", Size(2040, 826, 40), False),
        ("NOCODE", Size(1981, 686, 35), None),
    ],
)
def test_code_matches_size(code: str, size: Size, expected: bool | None) -> None:
    assert code_matches_size(code, size) is expected
