"""CPU fine-tuning smoke run for the bi-encoder: time and memory, not quality.

    uv run --group learn python -u -m resolver.learn.train --limit 300

One pass over a few hundred pairs with the in-batch ranking loss (MNRL): each line must score
its own product above every other product in the batch, its hard negative included. Prints
the loss, minutes and peak memory. The model isn't scored on dev or used by the matcher.
"""

import argparse
import random
import time
from pathlib import Path

from resolver.gold.schema import read_jsonl
from resolver.learn.pairs import PAIRS_PATH, ROOT, Triple

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
OUT_DIR = ROOT / "data" / "learn" / "models" / "smoke"
MAX_TOKENS = 48
SCALE = 20.0  # MNRL's usual inverse temperature for cosine scores

Row = tuple[str, str, str]  # anchor, positive, one hard negative


def rows(triples: list[Triple]) -> list[Row]:
    return [(t.anchor, t.positive, n) for t in triples for n in t.negatives]


def batches(data: list[Row], size: int, rng: random.Random) -> list[list[Row]]:
    """Shuffled batches in which no text repeats, and no row's product is another row's hard
    negative: in-batch scoring would treat a right answer as a wrong one. A row that fits no
    open batch starts a new one; batches of one are dropped (nothing to contrast)."""
    shuffled = data[:]
    rng.shuffle(shuffled)
    done: list[list[Row]] = []
    open_: list[tuple[list[Row], set[str]]] = []
    for row in shuffled:
        for batch, used in open_:
            if used.isdisjoint(row):
                batch.append(row)
                used.update(row)
                if len(batch) == size:
                    done.append(batch)
                    open_.remove((batch, used))
                break
        else:
            open_.append(([row], set(row)))
    return done + [batch for batch, _ in open_ if len(batch) > 1]


def peak_memory_mb() -> tuple[float, float]:
    """Peak working set and peak committed memory of this process."""
    import psutil

    info = psutil.Process().memory_info()
    peak = getattr(info, "peak_wset", info.rss)  # the peaks are Windows-only
    return peak / 2**20, getattr(info, "peak_pagefile", info.vms) / 2**20


def train(data: list[Row], out: Path, batch_size: int, lr: float, seed: int) -> dict[str, float]:
    import torch
    from sentence_transformers import SentenceTransformer

    torch.manual_seed(seed)
    model = SentenceTransformer(MODEL, device="cpu")
    model.max_seq_length = MAX_TOKENS
    model.train()
    optimiser = torch.optim.AdamW(model.parameters(), lr=lr)

    def embed(texts: list[str]) -> "torch.Tensor":
        vectors = model(model.preprocess(texts))["sentence_embedding"]
        return torch.nn.functional.normalize(vectors, dim=1)

    plan = batches(data, batch_size, random.Random(seed))
    losses: list[float] = []
    start = time.perf_counter()
    for i, batch in enumerate(plan, 1):
        anchors, positives, negatives = (list(column) for column in zip(*batch, strict=True))
        products = torch.cat([embed(positives), embed(negatives)])
        scores = SCALE * embed(anchors) @ products.T
        loss = torch.nn.functional.cross_entropy(scores, torch.arange(len(batch)))
        loss.backward()
        optimiser.step()
        optimiser.zero_grad()
        losses.append(loss.item())
        if i % 5 == 0 or i == len(plan):
            print(f"  step {i}/{len(plan)}, loss {losses[-1]:.3f}")
    minutes = (time.perf_counter() - start) / 60
    out.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(out))
    working_set, committed = peak_memory_mb()
    k = min(5, len(losses))
    return {
        "rows_trained": sum(len(b) for b in plan),
        "steps": len(plan),
        "minutes": minutes,
        "loss_first_steps": sum(losses[:k]) / k,
        "loss_last_steps": sum(losses[-k:]) / k,
        "peak_working_set_mb": working_set,
        "peak_committed_mb": committed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=300, help="training rows")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    data = rows(list(read_jsonl(PAIRS_PATH, Triple)))
    if not data:
        raise SystemExit("No pairs yet: run `python -m resolver.learn.pairs` first.")
    random.Random(args.seed).shuffle(data)
    report = train(data[: args.limit], args.out, args.batch_size, args.lr, args.seed)
    for k, v in report.items():
        print(f"{k}: {v:.2f}" if isinstance(v, float) else f"{k}: {v}")


if __name__ == "__main__":
    main()
