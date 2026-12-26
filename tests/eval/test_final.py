"""The one-time test run (phase 5 exit): its rules, on synthetic lines only.

1. Nothing is fitted on test: the frozen DEFAULT_POLICY is applied as is.
2. Only aggregates leave the run: no line text, item ids or codes.
3. It runs once: a second run is refused once the record exists.
"""

import ast
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from resolver.decide.calibration import Scored, apply
from resolver.decide.policy import DEFAULT_POLICY
from resolver.eval import final, run
from resolver.eval.metrics import Case
from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel, NoMatchReason, Split

TAU = DEFAULT_POLICY.tau_review


def scored(i: int, gold: str | None, ranked: list[tuple[str, float]], retrieval: float) -> Scored:
    item = GoldItem(
        id=f"item-id-{i:04d}",
        split=Split.TEST,
        description=f"synthetic invoice line number {i}",
        invoice_date=date(2024, 1, 1),
        occurrences=1,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )
    label = GoldLabel(
        id=item.id,
        codes=[gold] if gold else [],
        no_match_reason=None if gold else NoMatchReason.NOT_IN_CATALOGUE,
        catalogue_sha256="sha",
        labelled_at=datetime.now(UTC),
    )
    case = Case(item, label, [Ranked(code=c, score=s) for c, s in ranked], pred_altered=False)
    return Scored(case, retrieval)


def lines() -> list[Scored]:
    return [
        scored(1, "CODEAAAA1", [("CODEAAAA1", 0.95)], 0.05),  # ASSIGN, right
        scored(2, "CODEAAAA2", [("CODEBBBB2", 0.7)], 0.05),  # ASSIGN, wrong
        scored(3, "CODEAAAA3", [("CODEAAAA3", 0.4)], 0.05),  # low pick: REVIEW
        scored(4, "CODEAAAA4", [("CODEZZZZ4", 0.05), ("CODEAAAA4", 0.04)], TAU),  # REVIEW
        scored(5, None, [("CODEZZZZ5", 0.05)], TAU - 1e-6),  # NO_MATCH, right
        scored(6, "CODEAAAA6", [("CODEZZZZ6", 0.05)], 0.0),  # NO_MATCH, a code lost
    ]


# ---------- 1. nothing is fitted on test ----------


def test_summary_is_the_frozen_policy_applied() -> None:
    rows = lines()
    s = final.summarise_split(rows)
    o = apply(rows, DEFAULT_POLICY)
    assert (s["assigned"], s["review"], s["no_match"]) == (o.assigned, o.review, o.no_match)
    assert (s["assigned"], s["wrong_assigns"], s["review"], s["no_match"]) == (2, 1, 2, 2)
    assert s["tau_assign"] == DEFAULT_POLICY.tau_assign
    assert s["tau_review"] == DEFAULT_POLICY.tau_review


def test_a_line_s_decision_does_not_depend_on_the_other_lines() -> None:
    """A fitted threshold would move with the score distribution; the frozen one can't."""
    borderline = scored(9, None, [("CODEZZZZ9", 0.05)], TAU - 1e-6)
    low = [scored(10 + i, "CODEAAAA1", [("CODEZZZZ1", 0.05)], 0.001) for i in range(20)]
    high = [scored(40 + i, "CODEAAAA1", [("CODEZZZZ1", 0.05)], 9.0) for i in range(20)]
    for others in (low, high):
        s = final.summarise_split([borderline, *others])
        assert s["no_match_right"] == 1  # the borderline line is NO_MATCH either way


def test_module_has_no_way_to_fit_a_threshold() -> None:
    tree = ast.parse(Path(final.__file__).read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    forbidden = {"choose_tau_review", "threshold_for_precision", "evaluate", "Policy"}
    assert not names & forbidden


# ---------- 2. aggregates only ----------


def test_summary_is_aggregates_only() -> None:
    rows = lines()
    s = final.summarise_split(rows)
    text = json.dumps(s)
    for r in rows:
        assert r.case.item.description not in text
        assert r.case.item.id not in text
        for code in r.case.acceptable | {x.code for x in r.case.ranked}:
            assert code not in text
    final.check_aggregates_only(text, rows)  # the runtime guard agrees


def test_guard_rejects_item_text() -> None:
    rows = lines()
    for leak in (rows[0].case.item.description, rows[1].case.item.id, "CODEBBBB2"):
        with pytest.raises(ValueError):
            final.check_aggregates_only(json.dumps({"x": leak}), rows)


def test_summary_counts_and_intervals() -> None:
    s = final.summarise_split(lines())
    assert (s["n"], s["n_match"], s["n_no_match"]) == (6, 5, 1)
    assert s["coverage"] == pytest.approx(2 / 6)
    assert s["precision"] == pytest.approx(0.5)
    assert s["review_fixable"] == 2
    assert s["match_lines_lost"] == 1
    assert s["top1"] == pytest.approx(2 / 5)  # lines 1 and 3 have their code first
    assert s["top3"] == pytest.approx(3 / 5)  # + line 4
    interval, top1 = s["top1_ci95"], s["top1"]
    assert isinstance(interval, tuple) and isinstance(top1, float)
    assert 0 <= interval[0] <= top1 <= interval[1] <= 1
    assert s["levels"] == {"high": 1, "medium": 1, "low": 1, "NONE": 3}


# ---------- 3. once ----------


def test_second_run_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = tmp_path / "test_run.json"
    monkeypatch.setattr(final, "RECORD_PATH", record)
    final.refuse_if_already_run()  # no record yet: fine
    record.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        final.refuse_if_already_run()


# ---------- publishing ----------


def record() -> dict[str, object]:
    test = final.summarise_split(lines())
    test |= {"usd_per_1k_lines": 0.6, "ms_per_line": 4000.0}
    dev = final.summarise_split(lines())
    dev |= {"usd_per_1k_lines": 0.6, "ms_per_line": 4000.0}
    return {
        "run_date": "2026-12-24",
        "judge_prompt": "judge_v4",
        "test": test,
        "dev": dev,
        "dev_runs": {"default": dev, "rerun1": dev},
        "run_spend_usd": 0.09,
    }


def test_headline_survives_the_leaderboard_and_ablations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "results.md"
    monkeypatch.setattr(run, "RESULTS_PATH", out)
    monkeypatch.setattr(final, "RESULTS_PATH", out)
    out.write_text(
        f"# Results\n\n{run.NOTES_START}\nby hand\n{run.NOTES_END}\n\nold leaderboard\n\n"
        f"{run.ABLATIONS_MARKER}\n\n## Ablations\n",
        encoding="utf-8",
    )
    final.publish(record())
    text = out.read_text(encoding="utf-8")
    assert text.index(final.HEADLINE_START) < text.index("old leaderboard")
    assert "## Ablations" in text
    run.publish([], 0, 0)  # regenerating the leaderboard keeps the headline
    text = out.read_text(encoding="utf-8")
    assert final.HEADLINE_START in text and "## Ablations" in text
    assert "old leaderboard" not in text and text.count("by hand") == 1  # and the notes
    final.publish(record())  # publishing again replaces it, doesn't duplicate it
    text = out.read_text(encoding="utf-8")
    assert text.count(final.HEADLINE_START) == 1 and text.count("by hand") == 1


def test_v1_summary_counts_no_code_lines_against_it() -> None:
    cases = [r.case for r in lines()]
    s = final.v1_summary(cases)
    assert s["coverage"] == 1.0  # every line has a top product
    assert s["precision"] == pytest.approx(2 / 6)  # lines 1 and 3; line 5 has no code
    assert s["top1"] == pytest.approx(2 / 5)


def test_headline_states_the_target_and_v1() -> None:
    rec = record() | {"v1": {"test": final.v1_summary([r.case for r in lines()])}}
    rec["v1"]["dev"] = rec["v1"]["test"]  # type: ignore[index]
    text = "\n".join(final.headline_md(rec))
    assert "below the 98% target" in text  # synthetic precision is 50%
    assert "v1 product matcher" in text


def test_headline_reads_like_the_phase_5_exit_form() -> None:
    text = "\n".join(final.headline_md(record()))
    assert "coded automatically" in text
    assert "to review" in text
    assert "NO_MATCH F1" in text
    assert "£" in text
    assert "nan" not in text.lower()
