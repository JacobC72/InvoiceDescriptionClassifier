import pytest

from resolver.normalise.pii import scrub


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12 example road: 1 x 60x40 euro cylinder", "[ADDRESS]: 1 x 60x40 euro cylinder"),
        ("deliver to AB1 2CD please", "deliver to [POSTCODE] please"),
        ("call 07700 900123 on arrival", "call [PHONE] on arrival"),
        ("email someone@example.co.uk", "email [EMAIL]"),
    ],
)
def test_scrub(text: str, expected: str) -> None:
    assert scrub(text)[0] == expected


@pytest.mark.parametrize(
    "text",
    [
        "zorvan unfinished oak 686 x 1981",
        "fd30 30 x 78 zorvan prefinished",
        "texmex5p30 white mexicano",
        "2 x 1981 x 762 doors fitted",
        "lpd 4 panel ely",
    ],
)
def test_door_descriptions_are_untouched(text: str) -> None:
    assert scrub(text) == (text, [])
