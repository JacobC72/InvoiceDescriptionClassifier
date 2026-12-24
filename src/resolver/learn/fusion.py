"""Learn how much the word, attribute and embedding scores should count, without dev.

    uv run --group learn python -u -m resolver.learn.fusion  # writes models/fusion.json

Model: one weight per signal. Among the products that pass the size and fire gate, the right
one should get the highest weighted sum (a softmax over the candidates, i.e. a conditional
logit). Three weights, because there are only about 400 examples.

Data: the weak labels behind the training pairs (gold lines already filtered out). The chosen
bi-encoder was trained on most of them, so its similarities there look better than they would
on a new line. So they come from 5 copies, each trained with the same settings on the other
four fifths. The weights are then used with the chosen bi-encoder itself.

The printed comparison is cross-validated agreement with weak labels, not accuracy
(docs/learning_loop.md, section 4). Only the gate scores dev.
"""

import json
import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from resolver.catalogue.build import load_catalogue
from resolver.gold.schema import read_jsonl
from resolver.learn.pairs import (
    PAIRS_PATH,
    ROOT,
    Example,
    NegativeSampler,
    Triple,
    combine,
    load_feedback,
    load_weak,
    wording,
)
from resolver.learn.train import (
    MODELS_DIR,
    SELECTION_PATH,
    held_out_scores,
    rows,
    run_folder,
    same_size_texts,
    train,
)
from resolver.normalise.parse import parse_line
from resolver.retrieve.embeddings import SentenceTransformerEmbedder
from resolver.retrieve.fusion import LinearFusion, features, rrf, softmax
from resolver.retrieve.hybrid import HybridMatcher, query_text

FUSION_PATH = MODELS_DIR / "fusion.json"
FOLDS = 5
L2 = 1.0  # fixed in advance, not tuned: only keeps the weights finite


@dataclass(frozen=True)
class Case:
    """One line's candidates: the three raw signals, and which candidate is right."""

    lexical: np.ndarray
    attributes: np.ndarray
    cosine: np.ndarray
    right: int

    @property
    def x(self) -> np.ndarray:
        return features(self.lexical, self.attributes, self.cosine)


def folds(triples: Sequence[Triple], k: int = FOLDS, seed: int = 0) -> list[list[Triple]]:
    """k parts, split by wording like the held-out slice in `train`."""
    groups: dict[str, list[Triple]] = {}
    for t in triples:
        groups.setdefault(wording(t.anchor), []).append(t)
    keys = sorted(groups)
    random.Random(seed).shuffle(keys)
    return [[t for key in keys[i::k] for t in groups[key]] for i in range(k)]


def source_texts(triples: Sequence[Triple], examples: Sequence[Example]) -> list[str]:
    """The invoice line behind each triple (pairs.jsonl keeps only its size-free text)."""
    lines: dict[tuple[str, str | None], str] = {}
    for e in examples:
        lines.setdefault((query_text(parse_line(e.text)), e.code), e.text)
    return [lines[t.anchor, t.code] for t in triples]


def fit(cases: Sequence[Case], l2: float = L2) -> np.ndarray:
    """Weights that maximise the penalised likelihood of the right candidates. The loss is
    convex, so Newton steps (halved if they overshoot) reach the one optimum."""
    data = [(c.x, c.right) for c in cases]

    def loss(w: np.ndarray) -> float:
        total = l2 / 2 * float(w @ w)
        for x, right in data:
            s = x @ w
            total += float(np.logaddexp.reduce(s) - s[right])
        return total

    w = np.zeros(3)
    current = loss(w)
    for _ in range(100):
        gradient, hessian = l2 * w, l2 * np.eye(3)
        for x, right in data:
            p = softmax(x @ w)
            mean = p @ x
            gradient = gradient + mean - x[right]
            hessian = hessian + (x * p[:, None]).T @ x - np.outer(mean, mean)
        step = np.linalg.solve(hessian, gradient)
        while (new := loss(w - step)) > current and np.abs(step).max() > 1e-9:
            step = step / 2
        if np.abs(step).max() <= 1e-9:
            break
        w, current = w - step, new
    return w


def rank_of_right(scores: np.ndarray, right: int) -> int:
    """1 = first. Ties count against, so a constant score gets no credit."""
    return int((scores >= scores[right]).sum())


def compare(parts: Sequence[Sequence[Case]]) -> dict[str, dict[str, float]]:
    """Each way to combine the signals, on the same lines. The learned weights are scored on
    the fold they weren't fitted on."""
    found: dict[str, list[int]] = {"RRF, no dense": [], "RRF + dense": [], "learned": []}
    for i, part in enumerate(parts):
        w = fit([c for j, other in enumerate(parts) if j != i for c in other])
        for c in part:
            found["RRF, no dense"].append(rank_of_right(rrf(c.lexical, c.attributes), c.right))
            found["RRF + dense"].append(
                rank_of_right(rrf(c.lexical, c.attributes, c.cosine), c.right)
            )
            found["learned"].append(rank_of_right(c.x @ w, c.right))
    return {
        name: {
            "top1": float(np.mean([r == 1 for r in ranks])),
            "mrr": float(np.mean([1 / r for r in ranks])),
        }
        for name, ranks in found.items()
    }


def fold_model(kept: list[Triple], held: list[Triple], fold: int, chosen: Path) -> Path:
    """Train a copy of the chosen bi-encoder, same settings and epochs, without this fold."""
    config = json.loads((chosen.parent / "history.json").read_text(encoding="utf-8"))["config"]
    epochs = int(chosen.name.removeprefix("epoch-"))
    data = rows(kept)
    random.Random(config["seed"]).shuffle(data)
    run = run_folder(MODELS_DIR / f"fold{fold}of{FOLDS}-{chosen.parent.name}", data)
    pools = same_size_texts(held, NegativeSampler(load_catalogue()))
    train(
        data,
        run,
        epochs,
        config["batch_size"],
        config["lr"],
        config["seed"],
        lambda embed: held_out_scores(held, pools, embed),
    )
    return run / f"epoch-{epochs}"


def cases_for(
    held: Sequence[Triple],
    lines: Sequence[str],
    matcher: HybridMatcher,
    texts: Sequence[str],
    embedder: SentenceTransformerEmbedder,
) -> list[Case]:
    """Signals for each line whose right product passes the gate (the others teach nothing
    about ranking)."""
    distinct = sorted(set(texts))
    position = {t: i for i, t in enumerate(distinct)}
    products = embedder.embed(distinct)[[position[t] for t in texts]]
    anchors = embedder.embed([t.anchor for t in held])
    codes = matcher.catalogue["code"].astype(str).to_numpy()
    cases = []
    for triple, line, vector in zip(held, lines, anchors, strict=True):
        parsed = parse_line(line)
        idx, _ = matcher.candidates(parsed)
        right = np.flatnonzero(codes[idx] == triple.code)
        if len(right) == 0:
            continue
        lexical, attributes = matcher.signals(parsed, idx)
        cases.append(Case(lexical, attributes, products[idx] @ vector, int(right[0])))
    return cases


def main() -> None:
    triples = list(read_jsonl(PAIRS_PATH, Triple))
    if not triples or not SELECTION_PATH.exists():
        raise SystemExit("Run `resolver.learn.pairs`, then `resolver.learn.train`, first.")
    chosen = ROOT / json.loads(SELECTION_PATH.read_text(encoding="utf-8"))["path"]
    examples = combine(load_weak(), load_feedback())
    catalogue = load_catalogue()
    matcher = HybridMatcher(catalogue)
    texts = NegativeSampler(catalogue).texts

    split = folds(triples)
    parts: list[list[Case]] = []
    for i, held in enumerate(split):
        print(f"fold {i + 1} of {FOLDS}: {len(held)} examples")
        kept = [t for j, part in enumerate(split) if j != i for t in part]
        embedder = SentenceTransformerEmbedder(str(fold_model(kept, held, i + 1, chosen)))
        parts.append(cases_for(held, source_texts(held, examples), matcher, texts, embedder))
    used = sum(len(p) for p in parts)
    print(f"{used} of {len(triples)} examples have the right product among the candidates")
    for name, score in compare(parts).items():
        print(f"  {name:14} top-1 {score['top1']:.3f}, MRR {score['mrr']:.3f} (weak labels)")

    w = fit([c for part in parts for c in part])
    name = SentenceTransformerEmbedder(str(chosen)).name
    lexical, attributes, cosine = (round(float(v), 4) for v in w)
    fusion = LinearFusion(lexical, attributes, cosine, embedder=name)
    fusion.save(FUSION_PATH)
    print(f"{fusion.name}: {fusion}")


if __name__ == "__main__":
    main()
