"""Text embeddings on CPU. The default is fastembed (ONNX, no torch); models being trained
are loaded with sentence-transformers, which needs the `learn` dependency group.

Catalogue embeddings are cached on disk per (model, catalogue hash), so they're computed
once per catalogue version.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = ROOT / ".cache"
DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
MAX_TOKENS = 48  # for the fine-tuned models, in training and in use


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> np.ndarray:
        """Return L2-normalised vectors, one row per text."""
        ...


class FastEmbedder:
    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        from fastembed import TextEmbedding

        self.name = model
        self._model = TextEmbedding(model, cache_dir=str(CACHE_DIR / "fastembed"))

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.clip(norms, 1e-12, None)


class SentenceTransformerEmbedder:
    """A sentence-transformers model, by Hugging Face name or local folder.

    `name` holds a hash of the weights: cached catalogue vectors are keyed on it, so two
    trainings can never share vectors, whatever their folders are called.
    """

    def __init__(self, model: str) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model, device="cpu")
        self._model.max_seq_length = MAX_TOKENS
        self.name = f"st-{MAX_TOKENS}-{weights_hash(self._model.state_dict())}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors: np.ndarray = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors


def weights_hash(state: Mapping[str, Any]) -> str:
    """Hash of a torch state dict (anything whose values have `.numpy()`)."""
    digest = hashlib.sha256()
    for key in sorted(state):
        digest.update(key.encode())
        digest.update(state[key].numpy().tobytes())
    return digest.hexdigest()[:16]


def cached_embeddings(embedder: Embedder, texts: list[str]) -> np.ndarray:
    key = hashlib.sha256(json.dumps([embedder.name, texts]).encode()).hexdigest()[:16]
    path = CACHE_DIR / "embeddings" / f"{key}.npy"
    if path.exists():
        cached: np.ndarray = np.load(path)
        return cached
    vectors = embedder.embed(texts)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, vectors)
    return vectors
