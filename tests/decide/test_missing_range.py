"""The missing-range check: which names count as "not in the catalogue"."""

import pytest

from resolver.decide.missing_range import names_missing_range
from tests.llm.test_llm import extraction


@pytest.mark.parametrize(
    ("named", "assigned", "missing"),
    [
        ("Ely", "Eton", True),
        ("Miami", "Mexicano", True),
        ("Ely", None, True),  # the assigned product has no range name
        ("Rio 4L", "Shaker 4L", True),  # a shared light count isn't a resemblance
        ("Rio Half Light", "Ely Half Light", True),
        ("Utah", "Utah 3L", False),  # the short form of a range we have
        ("downham", "Downham 9 Light", False),
        ("Ey", "Ely", False),  # misspellings
        ("killboune", "Kilburn 1L", False),
        ("4 Light", "Ely", False),  # no range named, only a variant
        ("", "Ely", False),
        (None, "Ely", False),
    ],
)
def test_names_missing_range(named: str | None, assigned: str | None, missing: bool) -> None:
    x = extraction(range_name=named, range_in_vocabulary=False)
    assert names_missing_range(x, assigned) is missing


def test_a_range_in_the_catalogue_is_never_missing() -> None:
    assert not names_missing_range(extraction(range_name="Ely"), "Eton")


def test_no_extraction_is_never_missing() -> None:
    assert not names_missing_range(None, "Eton")
