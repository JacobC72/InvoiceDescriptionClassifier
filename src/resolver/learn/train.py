"""Fine-tune the bi-encoder on CPU and pick a checkpoint without looking at dev.

    uv run --group learn python -u -m resolver.learn.train               # both learning rates
    uv run --group learn python -u -m resolver.learn.train --limit 300 --epochs 1 --lr 2e-5

Loss: the in-batch ranking loss (MNRL). Each line must score its own product above every other
product in the batch, its hard negative included.

About 15% of the weak labels are held out, split by wording. After each epoch the model ranks
all catalogue products of the right size for every held-out line, and the checkpoint with the
best mean reciprocal rank (MRR) wins. That is agreement with weak labels, so it chooses
between checkpoints and is never reported as accuracy (docs/learning_loop.md, section 4).

Every epoch is saved under data/learn/models/, and re-running the same command resumes. If the
pairs have changed since, the new run gets its own folder, named by the data's hash.
"""

import argparse
import hashlib
import json
import random
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from resolver.catalogue.build import load_catalogue
from resolver.gold.schema import read_jsonl
from resolver.learn.pairs import PAIRS_PATH, ROOT, NegativeSampler, Triple, wording
from resolver.retrieve.embeddings import MAX_TOKENS

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MODELS_DIR = ROOT / "data" / "learn" / "models"
SELECTION_PATH = MODELS_DIR / "selection.json"
SCALE = 20.0  # MNRL's usual inverse temperature for cosine scores
HELD_OUT = 0.15

Row = tuple[str, str, str]  # anchor, positive, one hard negative
Embed = Callable[[list[str]], np.ndarray]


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


def split(
    triples: list[Triple], share: float = HELD_OUT, seed: int = 0
) -> tuple[list[Triple], list[Triple]]:
    """(train, held out), split by wording: lines that differ only in units or punctuation
    stay on the same side."""
    groups: dict[str, list[Triple]] = {}
    for t in triples:
        groups.setdefault(wording(t.anchor), []).append(t)
    keys = sorted(groups)
    random.Random(seed).shuffle(keys)
    train: list[Triple] = []
    held: list[Triple] = []
    for key in keys:
        (held if len(held) < share * len(triples) else train).extend(groups[key])
    return train, held


def same_size_texts(triples: Sequence[Triple], sampler: NegativeSampler) -> list[list[str]]:
    """For each line, the distinct texts of every product in the right product's size."""
    return [
        sorted({sampler.texts[i] for i in sampler.by_size[sampler.sizes[sampler.index[t.code]]]})
        for t in triples
    ]


def held_out_scores(
    held: Sequence[Triple], pools: Sequence[list[str]], embed: Embed
) -> dict[str, float]:
    """MRR and top-1 of the right product among all products of its size. Ties count against."""
    texts = sorted({t for pool in pools for t in pool})
    index = {t: i for i, t in enumerate(texts)}
    products = embed(texts)
    lines = embed([t.anchor for t in held])
    ranks = []
    for vector, triple, pool in zip(lines, held, pools, strict=True):
        scores = products[[index[t] for t in pool]] @ vector
        ranks.append(int((scores >= scores[pool.index(triple.positive)]).sum()))
    return {
        "mrr": float(np.mean([1 / r for r in ranks])),
        "top1": float(np.mean([r == 1 for r in ranks])),
    }


def peak_memory_mb() -> tuple[float, float]:
    """Peak working set and peak committed memory of this process."""
    import psutil

    info = psutil.Process().memory_info()
    peak = getattr(info, "peak_wset", info.rss)  # the peaks are Windows-only
    return peak / 2**20, getattr(info, "peak_pagefile", info.vms) / 2**20


def data_hash(data: list[Row]) -> str:
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()[:12]


def config_for(data: list[Row], batch_size: int, lr: float, seed: int) -> dict[str, Any]:
    return {
        "model": MODEL,
        "data": data_hash(data),
        "batch_size": batch_size,
        "lr": lr,
        "seed": seed,
    }


def run_folder(folder: Path, data: list[Row]) -> Path:
    """`folder`, unless it holds a run on other data: then a sibling named by this data's hash,
    so a retrain neither resumes from nor overwrites the earlier models."""
    history = folder / "history.json"
    digest = data_hash(data)
    if history.exists():
        saved = json.loads(history.read_text(encoding="utf-8"))["config"]["data"]
        if saved != digest:
            return folder.with_name(f"{folder.name}-{digest}")
    return folder


def load_history(run: Path, config: dict[str, Any]) -> list[dict[str, float]]:
    """Finished epochs of this run; refuses a folder trained with other data or settings."""
    path = run / "history.json"
    if not path.exists():
        return []
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved["config"] != config:
        raise SystemExit(f"{run} holds a run with other data or settings; move it away first.")
    epochs: list[dict[str, float]] = saved["epochs"]
    return epochs


def train(
    data: list[Row],
    run: Path,
    epochs: int,
    batch_size: int,
    lr: float,
    seed: int,
    score: Callable[[Embed], dict[str, float]],
) -> list[dict[str, float]]:
    """Train up to `epochs` epochs, resuming after the last finished one. Epoch 0 is the
    untuned model. history.json is written last, so an epoch counts only once it is saved."""
    import torch
    from sentence_transformers import SentenceTransformer

    config = config_for(data, batch_size, lr, seed)
    history = load_history(run, config)
    done = len(history) - 1
    if done >= epochs:
        return history
    run.mkdir(parents=True, exist_ok=True)
    source = str(run / f"epoch-{done}") if done > 0 else MODEL
    model = SentenceTransformer(source, device="cpu")
    model.max_seq_length = MAX_TOKENS
    optimiser = torch.optim.AdamW(model.parameters(), lr=lr)
    if done > 0:
        optimiser.load_state_dict(torch.load(run / f"optimiser-{done}.pt", weights_only=True))

    def encode(texts: list[str]) -> np.ndarray:
        vectors: np.ndarray = model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors

    def embed(texts: list[str]) -> "torch.Tensor":
        vectors = model(model.preprocess(texts))["sentence_embedding"]
        return torch.nn.functional.normalize(vectors, dim=1)

    def record(entry: dict[str, float]) -> None:
        history.append(entry)
        tmp = run / "history.tmp"
        tmp.write_text(json.dumps({"config": config, "epochs": history}, indent=2), "utf-8")
        tmp.replace(run / "history.json")
        print("  " + ", ".join(f"{k} {v:.3f}" for k, v in entry.items()))

    if not history:
        record({"epoch": 0, **score(encode)})
    for epoch in range(max(done, 0) + 1, epochs + 1):
        # Seeded per epoch, so a resumed run sees the same batches and dropout.
        torch.manual_seed(1000 * seed + epoch)
        plan = batches(data, batch_size, random.Random(1000 * seed + epoch))
        model.train()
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
            if i % 10 == 0 or i == len(plan):
                print(f"  epoch {epoch}, step {i}/{len(plan)}, loss {losses[-1]:.3f}")
        minutes = (time.perf_counter() - start) / 60
        model.save(str(run / f"epoch-{epoch}"))
        torch.save(optimiser.state_dict(), run / f"optimiser-{epoch}.pt")
        record(
            {
                "epoch": epoch,
                **score(encode),
                "mean_loss": sum(losses) / len(losses),
                "minutes": minutes,
                "peak_working_set_mb": peak_memory_mb()[0],
            }
        )
        (run / f"optimiser-{epoch - 1}.pt").unlink(missing_ok=True)  # only the last is needed
    return history


def best_checkpoint(histories: dict[str, list[dict[str, float]]]) -> tuple[str, int]:
    """(run, epoch) with the best held-out MRR; ties go to the earlier epoch. Epoch 0 is the
    untuned model, which the gate scores anyway, so it can't be chosen here."""
    options = [
        (-e["mrr"], int(e["epoch"]), run)
        for run, history in histories.items()
        for e in history
        if e["epoch"] > 0
    ]
    _, epoch, run = min(options)
    return run, epoch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lr", type=float, nargs="+", default=[2e-5, 5e-5])
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=int, help="smoke run on this many training rows")
    args = parser.parse_args()
    triples = list(read_jsonl(PAIRS_PATH, Triple))
    if not triples:
        raise SystemExit("No pairs yet: run `python -m resolver.learn.pairs` first.")
    kept, held = split(triples, seed=args.seed)
    data = rows(kept)
    random.Random(args.seed).shuffle(data)
    data = data[: args.limit]
    pools = same_size_texts(held, NegativeSampler(load_catalogue()))
    print(f"{len(data)} training rows from {len(kept)} examples, {len(held)} examples held out")
    histories = {}
    for lr in args.lr:
        name = f"lr{lr:g}-bs{args.batch_size}-s{args.seed}"
        if args.limit:
            name = f"smoke{args.limit}-{name}"
        run_dir = run_folder(MODELS_DIR / name, data)
        print(run_dir.name)
        histories[run_dir.name] = train(
            data,
            run_dir,
            args.epochs,
            args.batch_size,
            lr,
            args.seed,
            lambda embed: held_out_scores(held, pools, embed),
        )
    run, epoch = best_checkpoint(histories)
    print(f"best on the held-out slice: {run}, epoch {epoch}")
    if not args.limit:
        chosen = {"path": str((MODELS_DIR / run / f"epoch-{epoch}").relative_to(ROOT).as_posix())}
        SELECTION_PATH.write_text(json.dumps({**chosen, "histories": histories}, indent=2), "utf-8")


if __name__ == "__main__":
    main()
