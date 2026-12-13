import pytest

from resolver.normalise.dimensions import Size, parse_sizes


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("zorvan unfinished oak 610 x 1981", Size(1981, 610)),
        ("1981x686 ely", Size(1981, 686)),
        ("920 mm x 2080 mm rose on white", Size(2080, 920)),
        ("lpd solid white primed zorvan 2040 x 726 x 40", Size(2040, 726, 40)),
        ("fd30 30 x 78 zorvan prefinished", Size(1981, 762)),  # inches; '30' of fd30 ignored
        ('30" x 78" oak', Size(1981, 762)),
        ("ash veneered flush - 44 x 1981 x 838 fd30", Size(1981, 838, 44)),
        ("1981x838x100mm pocket", Size(1981, 838)),  # 100 = wall, not door thickness
        # --- the three v1 failures ---
        ("1,981mm x 762mm oak", Size(1981, 762)),
        ("oak door 2'6 x 6'6", Size(1981, 762)),
        ("oak door 2' 6\" x 6' 6\"", Size(1981, 762)),
    ],
)
def test_parse_size(text: str, expected: Size) -> None:
    assert parse_sizes(text).size == expected


def test_altered_size_is_separated_from_catalogue_size() -> None:
    parsed = parse_sizes("zorvan white primed 610 x 1981 altered to 1840 high")
    assert parsed.size == Size(1981, 610)
    assert parsed.altered_size == Size(1840, 610)
    assert parsed.bespoke


def test_cut_down_with_full_altered_size() -> None:
    parsed = parse_sizes("zorvan fd30 32 x80 cut down to 31 x 79, relip both sides")
    assert parsed.size == Size(2032, 813)
    assert parsed.bespoke
    assert parsed.altered_size is not None
    assert parsed.altered_size.height_mm < 2032


@pytest.mark.parametrize(
    ("text", "altered"),
    [
        ("ely oak 686 x 1981 cut down to 686 x 1850", True),
        ("mexicano 762 x 1981 sized down to 1930", True),
        ("zorvan fire door 838 x 1981 trimmed and relipped", True),
        ("oak door 655 x1820 made out of 686 x 1981", True),  # source door named
        ("bespoke door made to 700 x 1500 oak", False),  # made to measure
        ("made to measure oak door 700 x 1500", False),
        ("ely oak 686 x 1981", False),
        ("ely oak altered", False),  # no ordered size -> no identifiable base door
        ("oak frame made to fit 838 x 1981", False),  # "made to fit" isn't bespoke
    ],
)
def test_altered_flag_policy_v2(text: str, altered: bool) -> None:
    assert parse_sizes(text).altered is altered


def test_multi_door_line_keeps_every_size() -> None:
    parsed = parse_sizes("6 ely oak doors - 5 x 1981 x 762, 1 fire door 1981 x 686")
    assert [s.width_mm for s in parsed.all_sizes] == [762, 686]


@pytest.mark.parametrize("text", ["delivery", "fitting labour", "hinges 4 inch pair"])
def test_no_size(text: str) -> None:
    assert parse_sizes(text).size is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("zorvan 634 x 1210 unfinished oak", Size(1210, 634)),  # cupboard door
        ("zorvan 686 1981 pre finshed soild oak", Size(1981, 686)),  # no separator
        ("zorvan primed oak 762 xx 1981 glazed door", Size(1981, 762)),
        ("dark grey zorvan 686v x 1981", Size(1981, 686)),
        ("edmondton pre finished oak 30 78 fd30", Size(1981, 762)),
    ],
)
def test_loose_and_non_standard_sizes(text: str, expected: Size) -> None:
    assert parse_sizes(text).size == expected


def test_made_out_of_puts_ordered_size_after_the_phrase() -> None:
    parsed = parse_sizes("zorvan oak primed 655 x1820 made out of 686 x 1981")
    assert parsed.size == Size(1981, 686)
    assert parsed.altered_size == Size(1820, 655)
    assert parsed.bespoke


@pytest.mark.parametrize(
    ("text", "width"),
    [
        ("deanta ely unfinished oak door 26", 762),  # 26 = 2'6"
        ("ely oak 2'9", 838),
        ("ihh 726 fire door", 726),
        ("ely oak fd30", None),
        ("2 x ely 686 and 762", None),  # two widths: ambiguous
    ],
)
def test_width_only(text: str, width: int | None) -> None:
    parsed = parse_sizes(text)
    assert parsed.size is None
    assert parsed.width_only_mm == width
