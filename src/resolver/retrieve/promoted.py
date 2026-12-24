"""The retriever the learning loop last promoted, if any.

`resolver.learn.promote` writes data/learn/promoted/ (gitignored: fine-tuned weights can
memorise invoice text):

    manifest.json     what was promoted, on what data, its dev numbers, and file hashes
    <folder>/         model.onnx, tokenizer.json and, with learned fusion, fusion.json

With no manifest, `promoted_matcher` is today's b3 without dense.

The service doesn't use this. tau_review was set on today's retrieval score, and a promoted
retriever scores on another scale, so moving one into b5 needs a paid dev run and a new
tau_review first (docs/learning_loop.md, section 5).
"""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pydantic import BaseModel

from resolver.retrieve.embeddings import Embedder, OnnxEmbedder, file_sha256
from resolver.retrieve.fusion import LinearFusion
from resolver.retrieve.hybrid import HybridMatcher

ROOT = Path(__file__).resolve().parents[3]
PROMOTED_DIR = ROOT / "data" / "learn" / "promoted"
MANIFEST_FILE = "manifest.json"
FUSION_FILE = "fusion.json"


class Manifest(BaseModel):
    promoted_at: str
    label: str
    candidate: str  # its name in docs/learning_gate.json (torch weights + fusion hashes)
    folder: str
    files: dict[str, str]  # file name -> sha256
    data: dict[str, int]  # training-data counts
    pairs_sha256: str
    catalogue_sha256: str
    dev: dict[str, int]  # the gate's three counts, scored with the exported files
    reasons: list[str]
    onnx_max_difference: float  # largest gap to the torch vectors, on synthetic text


@dataclass(frozen=True)
class Promoted:
    manifest: Manifest
    embedder: Embedder
    fusion: LinearFusion | None


def load_files(folder: Path) -> tuple[Embedder, LinearFusion | None]:
    fusion = folder / FUSION_FILE
    return OnnxEmbedder(folder), LinearFusion.load(fusion) if fusion.exists() else None


def load_promoted(root: Path = PROMOTED_DIR) -> Promoted | None:
    """None if nothing was promoted. Files that differ from the manifest are an error, never a
    quiet return to the old retriever."""
    path = root / MANIFEST_FILE
    if not path.exists():
        return None
    manifest = Manifest.model_validate_json(path.read_text(encoding="utf-8"))
    folder = root / manifest.folder
    found = {p.name: file_sha256(p) for p in folder.glob("*") if p.is_file()}
    if found != manifest.files:
        raise ValueError(f"{folder} doesn't hold the files that {path} names")
    embedder, fusion = load_files(folder)
    return Promoted(manifest, embedder, fusion)


def promoted_matcher(catalogue: pd.DataFrame, root: Path = PROMOTED_DIR) -> HybridMatcher:
    promoted = load_promoted(root)
    if promoted is None:
        return HybridMatcher(catalogue)
    matcher = HybridMatcher(catalogue, promoted.embedder, promoted.fusion)
    matcher.name = "b3_promoted"
    return matcher
