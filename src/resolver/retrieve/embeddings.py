"""Text embeddings on CPU. The default is fastembed (ONNX, no torch); models being trained
are loaded with sentence-transformers, which needs the `learn` dependency group. A promoted
model is an ONNX export and needs neither.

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
ONNX_FILE = "model.onnx"
TOKENIZER_FILE = "tokenizer.json"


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

        self.model = SentenceTransformer(model, device="cpu")
        self.model.max_seq_length = MAX_TOKENS
        self.name = f"st-{MAX_TOKENS}-{weights_hash(self.model.state_dict())}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors: np.ndarray = self.model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors


class OnnxEmbedder:
    """A promoted model exported by `resolver.learn.promote`, run without torch.

    `name` holds the hash of the ONNX file, not of the torch weights it came from, so the two
    never share cached catalogue vectors.
    """

    BATCH = 32

    def __init__(self, folder: Path) -> None:
        from onnxruntime import InferenceSession
        from tokenizers import Tokenizer

        path = folder / ONNX_FILE
        self.name = onnx_name(path)
        self._session = InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self._inputs = [i.name for i in self._session.get_inputs()]
        self._tokenizer = Tokenizer.from_file(str(folder / TOKENIZER_FILE))
        # The saved tokenizer carries its own limits; training and torch inference used ours.
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=self._tokenizer.token_to_id("[PAD]"))

    def embed(self, texts: list[str]) -> np.ndarray:
        # Each distinct text is embedded once: products that share a text must tie exactly.
        distinct = sorted(set(texts), key=lambda t: (len(t), t))
        parts = [
            self._run(distinct[i : i + self.BATCH]) for i in range(0, len(distinct), self.BATCH)
        ]
        position = {t: i for i, t in enumerate(distinct)}
        vectors: np.ndarray = np.concatenate(parts)[[position[t] for t in texts]]
        return vectors

    def _run(self, texts: list[str]) -> np.ndarray:
        encoded = self._tokenizer.encode_batch(texts)
        columns = {
            "input_ids": [e.ids for e in encoded],
            "attention_mask": [e.attention_mask for e in encoded],
            "token_type_ids": [e.type_ids for e in encoded],
        }
        feed = {n: np.array(columns[n], dtype=np.int64) for n in self._inputs}
        vectors: np.ndarray = self._session.run(None, feed)[0]
        return vectors


def file_sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def onnx_name(path: Path) -> str:
    return f"onnx-{MAX_TOKENS}-{file_sha256(path)[:16]}"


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
