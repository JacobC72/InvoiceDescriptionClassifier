"""The promotion gate: does a candidate retriever beat today's retrieval on dev?

    uv run --group learn python -m resolver.learn.gate --label "MiniLM untuned" \
        --model sentence-transformers/all-MiniLM-L6-v2
    uv run --group learn python -m resolver.learn.gate --label "MiniLM fine-tuned" \
        --model data/learn/models/<run>/epoch-N [--fusion data/learn/models/fusion.json]

Conditions (docs/learning_loop.md, section 5), against b3/b4 without dense, on the dev lines
that have a code:
1. rules-only top-1 improves by a one-sided sign test at p <= 0.05
2. b4 top-10 loses at most 1 line
3. b4 top-5 doesn't drop

LLM budget 0: extractions come from the cache, and a miss stops the run. Each configuration
scored on dev is recorded in docs/learning_gate.json (counts only), and a fifth is refused.
Once a model has been promoted (resolver.learn.promote), it is the one to beat.
Dev only; test is never scored here.
"""

import argparse
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import comb
from pathlib import Path
from typing import Any

import pandas as pd

from resolver.catalogue.build import load_catalogue
from resolver.eval.run import ROOT, load_gold
from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel, Split
from resolver.llm.client import LLMClient
from resolver.llm.config import LLMSettings
from resolver.llm.matchers import LLMExtractMatcher
from resolver.retrieve.embeddings import Embedder, SentenceTransformerEmbedder
from resolver.retrieve.fusion import LinearFusion
from resolver.retrieve.promoted import PROMOTED_DIR, load_promoted

RECORD_PATH = ROOT / "docs" / "learning_gate.json"
MAX_CONFIGURATIONS = 4
MAX_P = 0.05
MAX_TOP10_LOSS = 1
TOP_K = (1, 3, 5, 10, 20)
# What today's system scored when the gate was agreed. If it no longer does, something else
# changed (labels, catalogue, cache), and the comparison wouldn't mean what was approved.
INCUMBENT = {"rules_top1": 83, "b4_top10": 94, "b4_top5": 91}

NO_HIT = 10**6  # rank when the right product isn't retrieved


@dataclass(frozen=True)
class Ranks:
    """Per dev line, the rank (1 = first) of the right product."""

    rules: list[int]
    b4: list[int]


@dataclass(frozen=True)
class Verdict:
    promote: bool
    reasons: list[str]
    counts: dict[str, Any]


def hits(ranks: Sequence[int], k: int) -> int:
    return sum(r <= k for r in ranks)


def changes(old: Sequence[int], new: Sequence[int], k: int) -> tuple[int, int]:
    """(fixed, broken): lines that enter and leave the top k."""
    pairs = list(zip(old, new, strict=True))
    return sum(o > k >= n for o, n in pairs), sum(n > k >= o for o, n in pairs)


def sign_test(fixed: int, broken: int) -> float:
    """One-sided p: the chance of at least this many fixes if a change were a coin toss."""
    n = fixed + broken
    return float(sum(comb(n, i) for i in range(fixed, n + 1)) / 2**n)


def decide(incumbent: Ranks, candidate: Ranks) -> Verdict:
    counts: dict[str, Any] = {}
    for name, old, new in (
        ("rules", incumbent.rules, candidate.rules),
        ("b4", incumbent.b4, candidate.b4),
    ):
        for k in TOP_K:
            fixed, broken = changes(old, new, k)
            counts[f"{name}_top{k}"] = {
                "before": hits(old, k),
                "after": hits(new, k),
                "fixed": fixed,
                "broken": broken,
            }
    top1, top5, top10 = counts["rules_top1"], counts["b4_top5"], counts["b4_top10"]
    p = sign_test(top1["fixed"], top1["broken"])
    checks = [
        (
            p <= MAX_P,
            f"rules-only top-1 {top1['before']} -> {top1['after']} ({top1['fixed']} fixed, "
            f"{top1['broken']} broken, p = {p:.3f}; needs p <= {MAX_P})",
        ),
        (
            top10["after"] >= top10["before"] - MAX_TOP10_LOSS,
            f"b4 top-10 {top10['before']} -> {top10['after']} (may lose {MAX_TOP10_LOSS})",
        ),
        (
            top5["after"] >= top5["before"],
            f"b4 top-5 {top5['before']} -> {top5['after']} (may not drop)",
        ),
    ]
    reasons = [f"{'pass' if ok else 'FAIL'}: {text}" for ok, text in checks]
    return Verdict(all(ok for ok, _ in checks), reasons, {**counts, "p_value": p})


def rank_of(ranked: Sequence[Ranked], label: GoldLabel) -> int:
    right = {*label.codes, *label.alternatives}
    return next((i for i, r in enumerate(ranked, 1) if r.code in right), NO_HIT)


def dev_ranks(
    dev: Sequence[tuple[GoldItem, GoldLabel]],
    catalogue: pd.DataFrame,
    llm: LLMClient,
    embedder: Embedder | None = None,
    fusion: LinearFusion | None = None,
) -> Ranks:
    if any(item.split != Split.DEV for item, _ in dev):
        raise ValueError("the gate scores dev only")
    b4 = LLMExtractMatcher(catalogue, llm, embedder, fusion)
    ranks = Ranks(
        rules=[rank_of(b4.hybrid.rank(item.description), label) for item, label in dev],
        b4=[rank_of(b4.rank(item.description), label) for item, label in dev],
    )
    if b4.fallbacks:
        raise SystemExit(f"{b4.fallbacks} extractions weren't cached; not gating on fallbacks.")
    return ranks


def gate_numbers(ranks: Ranks) -> dict[str, int]:
    """The three counts the conditions are about."""
    return {
        "rules_top1": hits(ranks.rules, 1),
        "b4_top10": hits(ranks.b4, 10),
        "b4_top5": hits(ranks.b4, 5),
    }


def check_incumbent(ranks: Ranks, expected: dict[str, int] = INCUMBENT) -> None:
    now = gate_numbers(ranks)
    if now != expected:
        raise SystemExit(f"Today's system scores {now}, not {expected}: find out why first.")


def load_record(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    record: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return record


def check_slot(record: Sequence[dict[str, Any]], model: str) -> None:
    """Scoring a recorded model again is free; a new one needs one of the four slots."""
    if model not in {r["model"] for r in record} and len(record) >= MAX_CONFIGURATIONS:
        raise SystemExit(f"{MAX_CONFIGURATIONS} configurations already scored on dev: no more.")


def add_to_record(path: Path, label: str, model: str, verdict: Verdict) -> None:
    entry = {
        "label": label,
        "model": model,
        "date": f"{datetime.now(UTC):%Y-%m-%d}",
        "promote": verdict.promote,
        "reasons": verdict.reasons,
        "counts": verdict.counts,
    }
    record = [r for r in load_record(path) if r["model"] != model]
    path.write_text(json.dumps([*record, entry], indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class GateRun:
    label: str
    name: str  # what the record knows the candidate by
    verdict: Verdict
    incumbent: Ranks
    embedder: SentenceTransformerEmbedder
    fusion: LinearFusion | None
    score: Callable[[Embedder | None, LinearFusion | None], Ranks]  # on the same dev lines


def run_gate(
    model: str,
    fusion_path: Path | None = None,
    label: str | None = None,
    new_configuration: bool = True,
    record_path: Path = RECORD_PATH,
    promoted_dir: Path = PROMOTED_DIR,
) -> GateRun:
    """Score a candidate against the incumbent on dev, record it and print the verdict.
    new_configuration=False: stop before scoring a model that isn't in the record yet."""
    embedder = SentenceTransformerEmbedder(model)
    fusion = LinearFusion.load(fusion_path) if fusion_path else None
    name = f"{embedder.name}+{fusion.name}" if fusion else embedder.name
    record = load_record(record_path)
    check_slot(record, name)
    recorded = {r["model"]: str(r["label"]) for r in record}
    if name not in recorded and not new_configuration:
        raise SystemExit(
            f"{name} hasn't been scored on dev, and doing so takes one of the "
            f"{MAX_CONFIGURATIONS} slots ({len(record)} used). Nothing was scored. To use a "
            "slot, run again with --new-configuration."
        )
    label = label or recorded.get(name, "retrain")

    dev = [(i, gold) for i, gold in load_gold() if i.split == Split.DEV and gold.is_match]
    catalogue = load_catalogue()
    llm = LLMClient(LLMSettings(budget_per_run_usd=0.0))  # replay only: a miss is refused

    def score(e: Embedder | None, f: LinearFusion | None) -> Ranks:
        return dev_ranks(dev, catalogue, llm, e, f)

    promoted = load_promoted(promoted_dir)
    if promoted:
        incumbent = score(promoted.embedder, promoted.fusion)
        check_incumbent(incumbent, promoted.manifest.dev)
    else:
        incumbent = score(None, None)
        check_incumbent(incumbent)
    verdict = decide(incumbent, score(embedder, fusion))
    add_to_record(record_path, label, name, verdict)

    print(f"{label} ({name}), {len(dev)} dev lines with a code")
    for path, c in verdict.counts.items():
        if isinstance(c, dict):
            print(f"  {path:12} {c['before']} -> {c['after']}  +{c['fixed']} -{c['broken']}")
    for reason in verdict.reasons:
        print(f"  {reason}")
    return GateRun(label, name, verdict, incumbent, embedder, fusion, score)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, help="Hugging Face name or checkpoint folder")
    parser.add_argument("--label", required=True, help="name for the record")
    parser.add_argument("--fusion", type=Path, help="learned fusion weights (default: RRF)")
    args = parser.parse_args()

    verdict = run_gate(args.model, args.fusion, args.label).verdict
    print("PROMOTE" if verdict.promote else "REJECT")


if __name__ == "__main__":
    main()
