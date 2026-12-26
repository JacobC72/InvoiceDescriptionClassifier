"""Drift simulation tests: synthetic lines, the real catalogue, the scripted fake LLM.

The fake judge picks the first candidate, so a line whose range is held out gets another
range's code: the failure the report has to count.
"""

import shutil
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from resolver.analytics.backfill import backfill, connect, prepare
from resolver.analytics.drift import (
    NOTES_MARKER,
    DriftResult,
    Period,
    answer_texts,
    family_ranges,
    hold_out,
    quarterly_no_match,
    report,
    simulate,
    write_report,
)
from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.gold.sample import normalise
from resolver.llm.client import LLMClient
from resolver.serve.service import Resolver
from tests.llm.test_llm import FakeMessages, extraction, settings
from tests.serve.test_app import ALTERED, HIGH, LOW, MEDIUM, scripted

PERIODS = (
    Period("before", date(2022, 1, 1), date(2022, 2, 1)),
    Period("during", date(2022, 2, 1), date(2022, 3, 1), held_out=True),
    Period("after", date(2022, 3, 1), date(2022, 4, 1)),
)
# HIGH is a Mexicano line that gets assigned; it repeats in the held-out period. ALTERED is
# a gold line, so it must never be used.
LINES = [
    ("2022-01-10", HIGH),
    ("2022-02-10", HIGH),
    ("2022-02-11", HIGH),
    ("2022-02-12", MEDIUM),
    ("2022-02-13", ALTERED),
    ("2022-03-10", LOW),
]


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


@pytest.fixture(scope="module")
def seed(tmp_path_factory: pytest.TempPathFactory, catalogue: pd.DataFrame) -> Path:
    """A folder with a backfilled database (b.duckdb) and its LLM cache (llm/)."""
    folder = tmp_path_factory.mktemp("seed")
    n = len(LINES)
    lines = pd.DataFrame(
        {
            "line_no": range(n),
            "InvoiceID": [f"INV{i}" for i in range(n)],
            "date": pd.to_datetime([d for d, _ in LINES]),
            "Description": [t for _, t in LINES],
            "Quantity": 1.0,
            "LineAmount": 100.0,
            "Category": "Internal Door",
        }
    )
    db = connect(folder / "b.duckdb")
    base = prepare(lines, {normalise(ALTERED): "test"})
    backfill(base, db, Resolver(catalogue, llm=client(folder)()), catalogue, log=lambda _: None)
    db.close()
    return folder


@pytest.fixture(scope="module")
def first(seed: Path, catalogue: pd.DataFrame) -> tuple[DriftResult, Path]:
    """One finished run, and its folder. Tests only read the result or run again on it."""
    folder = seed.with_name("first")
    shutil.copytree(seed, folder)
    with duckdb.connect(str(folder / "b.duckdb")) as db:
        return run(db, catalogue, folder), folder


@pytest.fixture
def con(seed: Path, tmp_path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """This test's own copy of the seed, at tmp_path."""
    shutil.copytree(seed, tmp_path, dirs_exist_ok=True)
    with duckdb.connect(str(tmp_path / "b.duckdb")) as db:
        yield db


def client(tmp_path: Path, per_run: float = 1.0) -> Callable[[], LLMClient]:
    return lambda: LLMClient(
        settings(tmp_path / "llm", per_run=per_run), messages_api=FakeMessages(scripted)
    )


def run(
    con: duckdb.DuckDBPyConnection, catalogue: pd.DataFrame, tmp_path: Path, cap: float = 1.0
) -> DriftResult:
    return simulate(
        con,
        catalogue,
        family_ranges(catalogue, "Mexicano"),
        replay_llm=client(tmp_path, per_run=0),
        paid_llm=client(tmp_path, per_run=cap),
        periods=PERIODS,
        workers=2,
    )


def test_a_family_is_every_range_with_its_first_word(catalogue: pd.DataFrame) -> None:
    ely = family_ranges(catalogue, "Ely")
    assert {"Ely", "Ely Half Light"} <= set(ely) and all(n.startswith("Ely") for n in ely)
    reduced = hold_out(catalogue, ely)
    assert family_ranges(reduced, "Ely") == [] and 0 < len(reduced) < len(catalogue)
    assert list(reduced.index) == list(range(len(reduced)))


def test_held_out_lines_and_wrong_assigns_are_counted(first: tuple[DriftResult, Path]) -> None:
    result, _ = first
    assert [m.lines for _, m in result.metrics] == [1, 3, 1]  # the gold line isn't there
    assert result.without_drift.decisions["ASSIGN"] == 3
    p = result.paired
    assert p.family_lines == 2 and p.family_after["ASSIGN"] == 2  # both HIGH lines, now wrong
    assert p.wrong_pick_confidence == {"high": 2}
    assert not any(n.startswith("Mexicano") for n in p.wrong_pick_ranges)
    assert p.family_held_back == 0  # this fake extraction never says a range is missing
    assert p.other_lines == 1 and p.other_changed == 0  # Ely isn't affected
    assert result.spend_usd > 0


def test_the_missing_range_check_is_shown_before_and_after(
    con: duckdb.DuckDBPyConnection, catalogue: pd.DataFrame, tmp_path: Path
) -> None:
    def respond(fields: set[str], kw: dict[str, Any]) -> Any:
        if "choice" not in fields and "mexicano" in kw["messages"][0]["content"]:
            return extraction(range_name="Mexicano", range_in_vocabulary=False)
        return scripted(fields, kw)

    ranges = family_ranges(catalogue, "Mexicano")
    result = simulate(
        con,
        catalogue,
        ranges,
        replay_llm=client(tmp_path, per_run=0),
        paid_llm=lambda: LLMClient(
            settings(tmp_path / "flagged"), messages_api=FakeMessages(respond)
        ),
        periods=PERIODS,
    )
    p = result.paired
    assert p.family_after["ASSIGN"] == 0 and p.family_held_back == 2
    assert p.wrong_pick_confidence == {"high": 2} and p.other_held_back == 0
    text = report(result, "Mexicano", ranges, [0.2, 0.4])
    assert "| ASSIGN | 2 (100.0%) | 0 (0.0%) |" in text
    assert "| REVIEW | 0 (0.0%) | 2 (100.0%) |" in text


def test_a_rerun_is_free_and_gives_the_same_result(
    first: tuple[DriftResult, Path], catalogue: pd.DataFrame
) -> None:
    result, folder = first
    with duckdb.connect(str(folder / "b.duckdb")) as db:
        again = run(db, catalogue, folder, cap=0)
    assert again.spend_usd == 0 and again.paired == result.paired


def test_a_spent_cap_stops_the_run_without_a_result(
    con: duckdb.DuckDBPyConnection, catalogue: pd.DataFrame, tmp_path: Path
) -> None:
    with pytest.raises(RuntimeError, match="incomplete"):
        run(con, catalogue, tmp_path, cap=0)


def test_replay_must_match_the_backfill(
    con: duckdb.DuckDBPyConnection, catalogue: pd.DataFrame, tmp_path: Path
) -> None:
    con.execute("UPDATE lines SET code = 'OTHER' WHERE line_no = 0")
    with pytest.raises(RuntimeError, match="1 replayed answers differ"):
        run(con, catalogue, tmp_path)


def test_workers_give_the_same_answers_as_one(catalogue: pd.DataFrame, tmp_path: Path) -> None:
    texts = [HIGH, MEDIUM, LOW, HIGH]
    one, spend_one = answer_texts(texts, lambda: Resolver(catalogue, llm=client(tmp_path / "a")()))
    three, spend_three = answer_texts(
        texts, lambda: Resolver(catalogue, llm=client(tmp_path / "b")()), workers=3
    )
    assert {t: a.result for t, a in one.items()} == {t: a.result for t, a in three.items()}
    assert spend_one == pytest.approx(spend_three)
    ledger = client(tmp_path / "b")().budget
    assert ledger.total_spend() == pytest.approx(spend_three)  # no call lost from the ledger


def test_report_has_totals_and_no_invoice_text(
    first: tuple[DriftResult, Path], catalogue: pd.DataFrame, tmp_path: Path
) -> None:
    result, _ = first
    text = report(result, "Mexicano", family_ranges(catalogue, "Mexicano"), [0.2, 0.4])
    assert "from 20% to 40%" in text and "| ASSIGN | 2 (100.0%) | 2 (100.0%) |" in text
    for _, line in LINES:
        assert line not in text.lower()

    path = tmp_path / "report.md"
    write_report(text, path)
    path.write_text(path.read_text(encoding="utf-8") + f"\n{NOTES_MARKER}\nMy notes\n", "utf-8")
    write_report(text, path)
    kept = path.read_text(encoding="utf-8")
    assert kept.count("My notes") == 1 and kept.count("# Simulated drift test") == 1


def test_quarters_with_few_lines_are_left_out(con: duckdb.DuckDBPyConnection) -> None:
    assert quarterly_no_match(con) == []
