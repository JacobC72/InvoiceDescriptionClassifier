"""Retrain, gate, promote: one command that ends in "promoted" or "not promoted".

    uv run --group learn python -u -m resolver.learn.promote

1. pairs -> train -> fusion, each in its own process (its memory is freed before the next
   starts). Finished epochs are kept, so a stopped run carries on when re-run.
2. The gate, on dev at $0. A model that isn't in docs/learning_gate.json yet needs
   --new-configuration, so that changed data can't use up a dev slot unnoticed.
3. Pass: export to ONNX, check the vectors against torch, score the exported files on dev, and
   only then write the manifest that `resolver.retrieve.promoted` reads.
   Fail: nothing is written, and the incumbent stays.

Promoting changes the rules-only retriever, not the service (see `resolver.retrieve.promoted`).
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from resolver.catalogue.build import MANIFEST_PATH as CATALOGUE_MANIFEST
from resolver.gold.schema import read_jsonl
from resolver.learn.fusion import FUSION_PATH
from resolver.learn.gate import GateRun, decide, gate_numbers, run_gate
from resolver.learn.pairs import PAIRS_PATH, ROOT, Triple, range_key
from resolver.learn.train import SELECTION_PATH
from resolver.retrieve.embeddings import (
    ONNX_FILE,
    TOKENIZER_FILE,
    Embedder,
    SentenceTransformerEmbedder,
    file_sha256,
)
from resolver.retrieve.promoted import (
    FUSION_FILE,
    MANIFEST_FILE,
    PROMOTED_DIR,
    Manifest,
    load_files,
)

STEPS = ("resolver.learn.pairs", "resolver.learn.train", "resolver.learn.fusion")
TOLERANCE = 1e-5  # largest difference allowed in any element of a unit vector
# Synthetic, from one token to past the 48-token limit.
PARITY_TEXTS = [
    "door",
    "oak door",
    "white primed fire door",
    "Grey laminate door, clear glass (pair) - prefinished",
    "unfinished oak four panel shaker style internal door with bevelled glass",
    "caf\u00e9 style \u00a3 door & frame / lipping",
    " ".join(["solid core flush door with vision panel"] * 5),
    " ".join(["walnut veneer glazed door"] * 30),
]


def run_steps(run: Callable[[list[str]], object] | None = None) -> None:
    """A step that fails stops the loop before anything is scored."""
    run = run or (lambda command: subprocess.run(command, check=True))
    for step in STEPS:
        print(f"== {step}", flush=True)
        run([sys.executable, "-u", "-m", step])


def export_onnx(embedder: SentenceTransformerEmbedder, folder: Path) -> None:
    """The whole model (transformer, pooling, normalisation) as one ONNX file."""
    import torch

    names = ["input_ids", "attention_mask", "token_type_ids"]

    class Vectors(torch.nn.Module):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.model = embedder.model

        def forward(
            self,
            input_ids: torch.Tensor,
            attention_mask: torch.Tensor,
            token_type_ids: torch.Tensor,
        ) -> torch.Tensor:
            values = (input_ids, attention_mask, token_type_ids)
            out = self.model(dict(zip(names, values, strict=True)))["sentence_embedding"]
            return torch.nn.functional.normalize(out, dim=1)

    tokenizer = embedder.model.tokenizer
    encoded = tokenizer(PARITY_TEXTS[:3], padding=True, return_tensors="pt")
    shape = {0: torch.export.Dim.DYNAMIC, 1: torch.export.Dim.DYNAMIC}
    torch.onnx.export(
        Vectors().eval(),
        tuple(encoded[n] for n in names),
        str(folder / ONNX_FILE),
        input_names=names,
        output_names=["vectors"],  # "embedding" clashes with a name the exporter uses
        dynamic_shapes=(shape, shape, shape),
        dynamo=True,
        external_data=False,
        verbose=False,
    )
    tokenizer.backend_tokenizer.save(str(folder / TOKENIZER_FILE))


def max_difference(a: Embedder, b: Embedder) -> float:
    return float(np.abs(a.embed(PARITY_TEXTS) - b.embed(PARITY_TEXTS)).max())


def data_counts(triples: list[Triple]) -> dict[str, int]:
    return {
        "examples": len(triples),
        "examples_weak": sum(t.source == "weak" for t in triples),
        "examples_feedback": sum(t.source == "feedback" for t in triples),
        "negatives": sum(len(t.negatives) for t in triples),
        "ranges": len({range_key(t.range_name) for t in triples}),
    }


def promote(
    gate: GateRun,
    pairs_path: Path = PAIRS_PATH,
    root: Path = PROMOTED_DIR,
    export: Callable[[SentenceTransformerEmbedder, Path], None] = export_onnx,
) -> Manifest:
    """Export and check the candidate, then point the manifest at it. The manifest is replaced
    last and in one move, so stopping anywhere before that leaves the incumbent in place."""
    if not gate.verdict.promote:
        raise ValueError("the gate rejected this model")
    now = datetime.now(UTC)
    folder = root / f"{now:%Y%m%dT%H%M%S}-{gate.name}"
    folder.mkdir(parents=True)
    export(gate.embedder, folder)
    embedder, _ = load_files(folder)
    difference = max_difference(gate.embedder, embedder)
    if not difference <= TOLERANCE:  # also catches NaN
        raise SystemExit(
            f"Not promoted: the ONNX vectors differ from torch by {difference:.1e} "
            f"(limit {TOLERANCE:.0e}). The incumbent is unchanged."
        )
    fusion = None
    if gate.fusion:
        # Same weights, tied to the exported model instead of the torch one.
        fusion = replace(gate.fusion, embedder=embedder.name)
        fusion.save(folder / FUSION_FILE)
    # What will be used is the export, so the export has to pass too, and its numbers are the
    # ones the next candidate is checked against.
    ranks = gate.score(embedder, fusion)
    verdict = decide(gate.incumbent, ranks)
    if not verdict.promote:
        raise SystemExit(
            f"Not promoted: the exported files don't pass the gate ({'; '.join(verdict.reasons)}). "
            "The incumbent is unchanged."
        )
    manifest = Manifest(
        promoted_at=now.isoformat(timespec="seconds"),
        label=gate.label,
        candidate=gate.name,
        folder=folder.name,
        files={p.name: file_sha256(p) for p in folder.iterdir()},
        data=data_counts(list(read_jsonl(pairs_path, Triple))),
        pairs_sha256=file_sha256(pairs_path),
        catalogue_sha256=json.loads(CATALOGUE_MANIFEST.read_text(encoding="utf-8"))["sha256"],
        dev=gate_numbers(ranks),
        reasons=verdict.reasons,
        onnx_max_difference=difference,
    )
    tmp = root / "manifest.tmp"
    tmp.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    tmp.replace(root / MANIFEST_FILE)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--label", help="name for the gate's record (default: the recorded one)")
    parser.add_argument(
        "--new-configuration",
        action="store_true",
        help="allow scoring a model that isn't in the record, which takes a dev slot",
    )
    args = parser.parse_args()
    run_steps()
    print("== gate", flush=True)
    chosen = ROOT / json.loads(SELECTION_PATH.read_text(encoding="utf-8"))["path"]
    gate = run_gate(str(chosen), FUSION_PATH, args.label, args.new_configuration)
    if not gate.verdict.promote:
        print("not promoted: the incumbent is unchanged")
        return
    manifest = promote(gate)
    print(f"promoted: {manifest.candidate} -> {PROMOTED_DIR / manifest.folder}")


if __name__ == "__main__":
    main()
