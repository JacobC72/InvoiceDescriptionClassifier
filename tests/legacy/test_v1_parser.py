"""Characterisation tests for the v1 attribute parser (legacy/product_matcher).

Passing cases pin down behaviour worth keeping when the parser is ported to v2.
Known v1 failures are strict xfails: when the v2 parser fixes them, port the case
across and flip it to a normal assertion.
"""

from typing import Any

import pytest

from legacy.product_matcher.src.description_parsing import parse_attributes


def parse(text: str) -> dict[str, Any]:
    result: dict[str, Any] = parse_attributes(text)
    return result


@pytest.mark.parametrize(
    ("text", "height", "width"),
    [
        ("zorvan unfinished oak 610 x 1981", 1981, 610),
        ("ely glz 686x1981", 1981, 686),
        ("lpd solid white primed zorvan 2040 x 726 x 40", 2040, 726),
        ("fd60 oak 2040x826", 2040, 826),
        # Imperial: 30" x 78" -> 762 x 1981 mm
        ("fd30 30 x 78 zorvan prefinished", 1981, 762),
    ],
)
def test_dimensions(text: str, height: int, width: int) -> None:
    attrs = parse(text)
    assert (attrs["height"], attrs["width"]) == (height, width)


def test_fire_rating_is_removed_before_dimension_parsing() -> None:
    # "30" in "fd30" must not be read as a 30" width.
    attrs = parse("fd30 30 x 78 zorvan prefinished")
    assert attrs["fire_rating"] == 30
    assert attrs["finish"] == "prefinished"


@pytest.mark.parametrize(
    ("text", "glazing"),
    [
        ("zorvan unfinished oak half  glazed 610 x 1981", "glazed"),
        ("unglazed zorvan hardwood door 838 x 1981", "unglazed"),
        ("ely glz 686x1981", "glazed"),
        ("zorvan unfinished oak 610 x 1981", None),
    ],
)
def test_glazing_intent(text: str, glazing: str | None) -> None:
    assert parse(text)["glazing"] == glazing


def test_clean_text_keeps_range_name() -> None:
    assert parse("zorvan unfinished oak 610 x 1981")["clean_text"].split() == ["zorvan", "oak"]


def test_non_door_line_has_no_dimensions() -> None:
    attrs = parse("delivery")
    assert attrs["height"] is None
    assert attrs["width"] is None


# --- Known v1 failures (see docs/01_current_state.md §4.3) -------------------------


@pytest.mark.xfail(strict=True, reason="v1 reads the altered size as the width")
def test_altered_size_is_not_the_catalogue_width() -> None:
    attrs = parse("zorvan white primed 610 x 1981 altered to 1840 high")
    assert (attrs["height"], attrs["width"]) == (1981, 610)


@pytest.mark.xfail(strict=True, reason="v1 has no feet-and-inches support")
def test_feet_and_inches() -> None:
    attrs = parse("oak door 2'6 x 6'6")
    assert (attrs["height"], attrs["width"]) == (1981, 762)


@pytest.mark.xfail(strict=True, reason="v1 splits '1,981' on the thousands separator")
def test_thousands_separator() -> None:
    attrs = parse("1,981mm x 762mm oak")
    assert (attrs["height"], attrs["width"]) == (1981, 762)
