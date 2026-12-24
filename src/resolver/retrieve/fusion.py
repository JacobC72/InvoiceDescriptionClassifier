"""Ways to combine the retrieval signals of one line's candidates into one score.

- `rrf`: reciprocal-rank fusion, the default. It uses places, not scores, so a small
  difference on a signal with many ties can cost hundreds of places.
- `LinearFusion`: a learned weight per signal, on the scores themselves
  (fitted by `resolver.learn.fusion`).
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

RRF_K = 60


def ranks(values: np.ndarray) -> np.ndarray:
    """Rank positions (0 = best) for scores where higher is better; ties share a rank."""
    order = (-values).argsort(kind="stable")
    out = np.empty(len(values), dtype=float)
    out[order] = np.arange(len(values))
    # average ranks over ties so equal scores contribute equally
    for v in np.unique(values):
        mask = values == v
        if mask.sum() > 1:
            out[mask] = out[mask].mean()
    return out


def rrf(*signals: np.ndarray) -> np.ndarray:
    total = 1 / (RRF_K + ranks(signals[0]))
    for signal in signals[1:]:
        total = total + 1 / (RRF_K + ranks(signal))
    return total


def features(lexical: np.ndarray, attributes: np.ndarray, cosine: np.ndarray) -> np.ndarray:
    """One row per candidate. BM25 grows with the length of the line, so it is divided by the
    line's best score; the other two are already on a fixed scale."""
    best = lexical.max(initial=0.0)
    return np.column_stack([lexical / best if best > 0 else lexical * 0.0, attributes, cosine])


@dataclass(frozen=True)
class LinearFusion:
    lexical: float
    attributes: float
    cosine: float
    embedder: str  # name of the bi-encoder whose cosines the weights were fitted for

    @property
    def name(self) -> str:
        return "fusion-" + hashlib.sha256(json.dumps(asdict(self)).encode()).hexdigest()[:12]

    def scores(self, lexical: np.ndarray, attributes: np.ndarray, cosine: np.ndarray) -> np.ndarray:
        weights = np.array([self.lexical, self.attributes, self.cosine])
        total: np.ndarray = features(lexical, attributes, cosine) @ weights
        return total

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "LinearFusion":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def softmax(scores: np.ndarray) -> np.ndarray:
    e = np.exp(scores - scores.max())
    out: np.ndarray = e / e.sum()
    return out
