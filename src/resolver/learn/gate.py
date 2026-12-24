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
Dev only; test is never scored here.
"""

import argparse
import json
from collections.abc import Sequence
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


def check_incumbent(ranks: Ranks) -> None:
    now = {
        "rules_top1": hits(ranks.rules, 1),
        "b4_top10": hits(ranks.b4, 10),
        "b4_top5": hits(ranks.b4, 5),
    }
    if now != INCUMBENT:
        raise SystemExit(f"Today's system scores {now}, not {INCUMBENT}: find out why first.")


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, help="Hugging Face name or checkpoint folder")
    parser.add_argument("--label", required=True, help="name for the record")
    parser.add_argument("--fusion", type=Path, help="learned fusion weights (default: RRF)")
    args = parser.parse_args()

    embedder = SentenceTransformerEmbedder(args.model)
    fusion = LinearFusion.load(args.fusion) if args.fusion else None
    name = f"{embedder.name}+{fusion.name}" if fusion else embedder.name
    check_slot(load_record(RECORD_PATH), name)
    dev = [(i, label) for i, label in load_gold() if i.split == Split.DEV and label.is_match]
    catalogue = load_catalogue()
    llm = LLMClient(LLMSettings(budget_per_run_usd=0.0))  # replay only: a miss is refused
    incumbent = dev_ranks(dev, catalogue, llm)
    check_incumbent(incumbent)
    verdict = decide(incumbent, dev_ranks(dev, catalogue, llm, embedder, fusion))
    add_to_record(RECORD_PATH, args.label, name, verdict)

    print(f"{args.label} ({name}), {len(dev)} dev lines with a code")
    for name, c in verdict.counts.items():
        if isinstance(c, dict):
            print(f"  {name:12} {c['before']} -> {c['after']}  +{c['fixed']} -{c['broken']}")
    for reason in verdict.reasons:
        print(f"  {reason}")
    print("PROMOTE" if verdict.promote else "REJECT")


if __name__ == "__main__":
    main()
