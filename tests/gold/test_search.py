"""Label-app catalogue search. Synthetic lines only (no invoice text in the repo)."""

import pandas as pd
import pytest

from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.gold.search import default_query, normalise_query, search, width_hint


def test_pre_finished_spellings_normalise() -> None:
    for text in ("Oak Carini 7P Pre Finished", "oak carini pre-finished", "PREFINISHED"):
        assert "prefinished" in normalise_query(text)
    assert normalise_query("Un Finished oak") == "unfinished oak"
    assert normalise_query("prefinished") == "prefinished"


def test_default_query_drops_the_room_list() -> None:
    assert default_query("Oak Door 762 x 1981\nkitchen x1\nbedroom x 2") == "oak door 762 x 1981"
    assert default_query("\n\n") == ""


def test_width_hint() -> None:
    assert width_hint("oak door 762 x 1981") == 762
    assert width_hint("oak door") is None


def toy() -> pd.DataFrame:
    rows = [
        ("LPD-PF-610", "Oak Carini 7P Pre Finished 1981 x 610 x 35 mm", 610),
        ("LPD-PF-762", "Oak Carini 7P Pre Finished 1981 x 762 x 35 mm", 762),
        ("DEA-PF-762", "Amalfi Prefinished Oak 1981 x 762 x 35 mm", 762),
    ]
    df = pd.DataFrame(rows, columns=["code", "official_description", "width_mm"])
    return df.set_index("code", drop=False)


def test_lpd_two_word_spelling_matches_a_one_word_query() -> None:
    codes = [c for c, _ in search("carini prefinished", toy(), limit=2)]
    assert set(codes) == {"LPD-PF-610", "LPD-PF-762"}


def test_ties_break_towards_the_line_width() -> None:
    assert search("carini prefinished", toy(), width_mm=762, limit=1)[0][0] == "LPD-PF-762"
    assert search("carini prefinished", toy(), width_mm=610, limit=1)[0][0] == "LPD-PF-610"


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue().set_index("code", drop=False)


def test_real_catalogue_finds_lpd_prefinished(catalogue: pd.DataFrame) -> None:
    # Before the fix this query ranked OCARPF30 667th of ~3,800 (the app shows 15).
    codes = [c for c, _ in search("carini prefinished", catalogue, width_mm=762)]
    assert codes[0] == "OCARPF30"
