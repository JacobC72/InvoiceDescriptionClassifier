"""Backfill tests: synthetic lines, real catalogue and retrieval, the scripted fake LLM."""

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from resolver.analytics.backfill import BASE_COLUMNS, backfill, connect, prepare
from resolver.analytics.families import GROUP_NAMES, keyword_group
from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.gold.sample import normalise
from resolver.llm.client import LLMClient
from resolver.serve.service import Resolver
from tests.llm.test_llm import FakeMessages, settings
from tests.serve.test_app import HIGH, LOW, MEDIUM, scripted

ROOT = Path(__file__).resolve().parents[2]

# (category, text): two Internal Door lines (one repeated), an "Other" line with a door
# size (in the door population), and two non-door lines that must never reach the LLM.
LINES = [
    ("Internal Door", HIGH),
    ("Internal Door", MEDIUM),
    ("Internal Door", HIGH),
    ("Other", LOW),
    ("Lock", "sash lock 64mm satin"),
    ("Other", "intumescent strips 15mm"),
]


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def synthetic_lines() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "line_no": range(len(LINES)),
            "InvoiceID": [f"INV{i // 2}" for i in range(len(LINES))],
            "date": pd.to_datetime("2024-03-01"),
            "Description": [t for _, t in LINES],
            "Quantity": 1.0,
            "LineAmount": [100.0 + i for i in range(len(LINES))],
            "Category": [c for c, _ in LINES],
        }
    )


def make_resolver(catalogue: pd.DataFrame, llm_dir: Path, total: float = 4.0) -> Resolver:
    llm = LLMClient(settings(llm_dir, total=total), messages_api=FakeMessages(scripted))
    return Resolver(catalogue, llm=llm)


def counting(resolver: Resolver) -> list[str]:
    calls: list[str] = []
    original = resolver.resolve

    def spy(text: str, line_id: str | None = None) -> Any:
        calls.append(text)
        return original(text, line_id)

    resolver.resolve = spy  # type: ignore[method-assign]
    return calls


def rows(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute("SELECT * FROM lines ORDER BY line_no").df()


@pytest.fixture
def base() -> pd.DataFrame:
    return prepare(synthetic_lines(), {normalise(MEDIUM): "test"})


def test_every_line_gets_a_row_and_only_door_lines_are_resolved(
    tmp_path: Path, catalogue: pd.DataFrame, base: pd.DataFrame
) -> None:
    con = connect(tmp_path / "b.duckdb")
    resolver = make_resolver(catalogue, tmp_path / "llm")
    calls = counting(resolver)
    stats = backfill(base, con, resolver, catalogue, log=lambda _: None)

    df = rows(con)
    assert list(df["line_no"]) == list(range(len(LINES)))
    assert list(df["door_line"]) == [True, True, True, True, False, False]
    # The repeated text is resolved once; the gold line (MEDIUM) not at all.
    assert sorted(calls) == sorted([HIGH, LOW])
    assert stats.family_only_written == 3 and stats.door_lines_resolved == 3
    assert stats.texts_resolved == 2 and stats.fallback_lines == 0

    high = df.iloc[0]
    assert high["decision"] == "ASSIGN" and high["code"] == "PFOMEX24"
    assert high["supplier"] and high["range_name"] and high["width_mm"] == 610
    assert high["is_door"] and not high["external"] and not high["fallback"]
    assert high["judge_confidence"] == "high" and high["judge_prompt"] and high["resolved_at"]
    assert df.iloc[2]["code"] == "PFOMEX24"  # the repeat got the same answer
    low = df.iloc[3]
    assert low["decision"] == "REVIEW" and pd.isna(low["code"])
    assert low["review_codes"].split(",")[0] == "TEXMEX5P30" and pd.isna(low["supplier"])

    for _, r in df[~df["door_line"]].iterrows():  # family only
        assert pd.isna(r["decision"]) and pd.isna(r["fallback"]) and pd.isna(r["is_door"])
        assert r["v1_category"] in {"Lock", "Other"}
    assert df.iloc[0]["invoice_date"] == pd.Timestamp("2024-03-01")
    assert df["line_amount"].tolist()[:2] == [100.0, 101.0]


def test_gold_items_are_marked_and_not_resolved(
    tmp_path: Path, catalogue: pd.DataFrame, base: pd.DataFrame
) -> None:
    con = connect(tmp_path / "b.duckdb")
    backfill(base, con, make_resolver(catalogue, tmp_path / "llm"), catalogue, log=print)
    df = rows(con).set_index("line_no")
    assert df.loc[1, "gold_split"] == "test" and df["gold_split"].drop(1).isna().all()
    assert df.loc[1, "door_line"] and pd.isna(df.loc[1, "decision"])
    # A rerun doesn't pick the gold line up as unfinished work.
    resolver = make_resolver(catalogue, tmp_path / "llm")
    calls = counting(resolver)
    backfill(base, con, resolver, catalogue, log=lambda _: None)
    assert calls == []


def test_resume_skips_lines_already_done(
    tmp_path: Path, catalogue: pd.DataFrame, base: pd.DataFrame
) -> None:
    con = connect(tmp_path / "b.duckdb")
    first = make_resolver(catalogue, tmp_path / "llm")
    backfill(base.iloc[:2], con, first, catalogue, log=lambda _: None)  # stopped halfway
    before = rows(con)

    second = make_resolver(catalogue, tmp_path / "llm")
    calls = counting(second)
    stats = backfill(base, con, second, catalogue, log=lambda _: None)
    assert sorted(calls) == sorted([HIGH, LOW])  # line 2 repeats HIGH but has no row yet
    assert stats.family_only_written == 2 and stats.door_lines_resolved == 2
    after = rows(con)
    assert len(after) == len(LINES)
    # Rows written by the first run are untouched.
    assert after.iloc[:2]["resolved_at"].equals(before["resolved_at"])

    calls.clear()
    stats = backfill(base, con, second, catalogue, log=lambda _: None)
    assert calls == [] and stats.family_only_written == 0 and stats.door_lines_resolved == 0


def test_fallback_lines_are_recorded_and_filled_on_a_rerun(
    tmp_path: Path, catalogue: pd.DataFrame, base: pd.DataFrame
) -> None:
    con = connect(tmp_path / "b.duckdb")
    broke = make_resolver(catalogue, tmp_path / "broke", total=0.0)  # every call refused
    stats = backfill(base, con, broke, catalogue, log=lambda _: None)
    door = rows(con)[lambda d: d["door_line"] & d["gold_split"].isna()]
    assert stats.fallback_lines == 3 and door["fallback"].all()
    assert (door["decision"] != "ASSIGN").all()
    assert door["is_door"].isna().all() and door["external"].isna().all()
    assert door["judge_confidence"].isna().all()

    funded = make_resolver(catalogue, tmp_path / "llm")
    calls = counting(funded)
    stats = backfill(base, con, funded, catalogue, log=lambda _: None)
    assert sorted(calls) == sorted([HIGH, LOW])  # only the fallback lines
    assert stats.family_only_written == 0 and stats.fallback_lines == 0
    door = rows(con)[lambda d: d["door_line"] & d["gold_split"].isna()]
    assert not door["fallback"].any() and door.iloc[0]["decision"] == "ASSIGN"


def test_prepare_gives_the_base_columns(base: pd.DataFrame) -> None:
    assert tuple(base.columns) == BASE_COLUMNS


# ---------- family keyword groups ----------


@pytest.mark.parametrize(
    ("text", "group"),
    [
        ("fit door and frame", "labour"),
        ("fitting charge", "labour"),
        ("delivery", "delivery"),
        ("external hardwood door with cill", "external_door"),
        ("softwood door frame", "frame_lining"),
        ("oak architrave set", "architrave_trim"),
        ("clear glass for vision panel", "glass_glazing"),
        ("intumescent strips", "seals"),
        ("overhead door closer", "closer"),
        ("stainless kick plate", "plates_signage"),
        ("pozi csk screws", "fixings"),
        ("white paint", "paint_finish"),
        ("18mm ply", "timber_board"),
        ("fd30 flush blank", "door_other"),
        ("something else", "unmatched"),
    ],
)
def test_keyword_groups(text: str, group: str) -> None:
    assert keyword_group(text) == group
    assert group in GROUP_NAMES


# ---------- the notebook ----------


def test_committed_notebooks_have_no_outputs() -> None:
    # Outputs would hold invoice-derived tables: they're cleared before every commit.
    notebooks = [*(ROOT / "notebooks").glob("*.ipynb"), *(ROOT / "legacy").rglob("*.ipynb")]
    assert len(notebooks) > 1
    for path in notebooks:
        raw = path.read_text(encoding="utf-8")
        if ".ipynb_checkpoints" in path.parts or not raw.strip():  # one v1 notebook is empty
            continue
        nb = json.loads(raw)
        for cell in nb["cells"]:
            if cell["cell_type"] == "code":
                assert cell.get("outputs") == [] and cell.get("execution_count") is None, path
