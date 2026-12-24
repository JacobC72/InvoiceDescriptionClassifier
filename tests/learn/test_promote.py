"""Retrain -> gate -> promote tests: made-up ranks and text, no gold data, no downloads.

Only the ONNX parity test needs the `learn` group; it builds a tiny random model."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from resolver.catalogue.build import load_catalogue
from resolver.gold.schema import write_jsonl
from resolver.learn import gate as gate_module
from resolver.learn import promote as promote_module
from resolver.learn.gate import INCUMBENT, NO_HIT, GateRun, Ranks, decide, run_gate
from resolver.learn.pairs import Triple
from resolver.learn.promote import PARITY_TEXTS, STEPS, TOLERANCE, max_difference, run_steps
from resolver.learn.train import config_for, run_folder
from resolver.retrieve import embeddings
from resolver.retrieve.embeddings import (
    MAX_TOKENS,
    ONNX_FILE,
    TOKENIZER_FILE,
    Embedder,
    OnnxEmbedder,
    SentenceTransformerEmbedder,
    onnx_name,
)
from resolver.retrieve.fusion import LinearFusion
from resolver.retrieve.hybrid import HybridMatcher
from resolver.retrieve.promoted import MANIFEST_FILE, load_promoted, promoted_matcher

# 96 lines that score 83 / 94 / 91 like today's system, and a clear improvement on them.
OLD = Ranks(rules=[1] * 83 + [2] * 13, b4=[1] * 91 + [6] * 3 + [NO_HIT] * 2)
BETTER = Ranks(rules=[1] * 89 + [2] * 7, b4=OLD.b4)


class FakeTorch:
    """Stands in for the torch model: a text's vector depends only on its length."""

    name = "st-fake"
    shift = 0.0

    def embed(self, texts: list[str]) -> np.ndarray:
        angle = np.array([len(t) for t in texts]) / 50 + self.shift
        return np.column_stack([np.cos(angle), np.sin(angle)])


class FakeOnnx(FakeTorch):
    def __init__(self, folder: Path) -> None:
        self.name = onnx_name(folder / ONNX_FILE)
        self.shift = float((folder / ONNX_FILE).read_text())


def exporter(shift: float) -> Any:
    def export(_: SentenceTransformerEmbedder, folder: Path) -> None:
        (folder / ONNX_FILE).write_text(str(shift))
        (folder / TOKENIZER_FILE).write_text("{}")

    return export


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("resolver.retrieve.promoted.OnnxEmbedder", FakeOnnx)
    monkeypatch.setattr(embeddings, "CACHE_DIR", tmp_path / "cache")


@pytest.fixture
def pairs(tmp_path: Path) -> Path:
    path = tmp_path / "pairs.jsonl"
    row = Triple(
        anchor="oak door",
        positive="right",
        negatives=["wrong", "other"],
        code="C",
        negative_codes=["N", "M"],
        range_name="R",
        source="weak",
    )
    write_jsonl(path, [row, row.model_copy(update={"source": "feedback"})])
    return path


def gate_run(candidate: Ranks = BETTER, exported: Ranks | None = None) -> GateRun:
    return GateRun(
        label="synthetic",
        name="st-fake+fusion-fake",
        verdict=decide(OLD, candidate),
        incumbent=OLD,
        embedder=cast(SentenceTransformerEmbedder, FakeTorch()),
        fusion=LinearFusion(0.0, 1.0, 0.0, embedder=FakeTorch.name),
        score=lambda e, f: exported or candidate,
    )


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    return load_catalogue()


def test_a_pass_writes_a_manifest_the_matcher_loads(
    tmp_path: Path, pairs: Path, catalogue: pd.DataFrame
) -> None:
    root = tmp_path / "promoted"
    manifest = promote_module.promote(gate_run(), pairs, root, exporter(0.0))
    loaded = load_promoted(root)
    assert loaded and loaded.manifest == manifest
    assert manifest.dev == {"rules_top1": 89, "b4_top10": 94, "b4_top5": 91}
    assert manifest.data["examples"] == 2 and manifest.data["examples_feedback"] == 1
    assert manifest.data["negatives"] == 4 and manifest.data["ranges"] == 1
    assert set(manifest.files) == {ONNX_FILE, TOKENIZER_FILE, "fusion.json"}
    assert "oak door" not in (root / MANIFEST_FILE).read_text(encoding="utf-8")

    matcher = promoted_matcher(catalogue, root)
    assert matcher.name == "b3_promoted"
    assert matcher.fusion and matcher.fusion.attributes == 1.0
    assert matcher.embedder and matcher.fusion.embedder == matcher.embedder.name
    assert matcher.rank("oak door 1981 x 762")


def test_no_manifest_means_todays_ranking(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    assert load_promoted(tmp_path) is None
    matcher, today = promoted_matcher(catalogue, tmp_path), HybridMatcher(catalogue)
    assert matcher.name == today.name == "b3_hybrid_no_dense"
    for line in ("oak door 1981 x 762", "white primed fd30 door 1981 x 686"):
        assert matcher.rank(line) == today.rank(line)


def test_files_changed_after_promotion_are_refused(tmp_path: Path, pairs: Path) -> None:
    root = tmp_path / "promoted"
    manifest = promote_module.promote(gate_run(), pairs, root, exporter(0.0))
    (root / manifest.folder / ONNX_FILE).write_text("0.5")
    with pytest.raises(ValueError, match="doesn't hold the files"):
        load_promoted(root)


@pytest.mark.parametrize("shift", [1e-3, float("nan")])
def test_an_export_that_differs_from_torch_is_not_promoted(
    tmp_path: Path, pairs: Path, shift: float
) -> None:
    root = tmp_path / "promoted"
    first = promote_module.promote(gate_run(), pairs, root, exporter(0.0))
    with pytest.raises(SystemExit, match="differ from torch"):
        promote_module.promote(replace_name(gate_run()), pairs, root, exporter(shift))
    still = load_promoted(root)
    assert still and still.manifest == first


def replace_name(run: GateRun) -> GateRun:
    """Another candidate (folders are named by time and candidate)."""
    return GateRun(**{**run.__dict__, "name": "st-other"})


def test_an_export_that_fails_the_gate_is_not_promoted(tmp_path: Path, pairs: Path) -> None:
    with pytest.raises(SystemExit, match="don't pass the gate"):
        promote_module.promote(gate_run(exported=OLD), pairs, tmp_path / "p", exporter(0.0))
    assert load_promoted(tmp_path / "p") is None


def test_a_rejected_model_cannot_be_promoted(tmp_path: Path, pairs: Path) -> None:
    with pytest.raises(ValueError, match="rejected"):
        promote_module.promote(gate_run(OLD), pairs, tmp_path / "p", exporter(0.0))
    assert not (tmp_path / "p").exists()


@pytest.mark.parametrize(("candidate", "outcome"), [(BETTER, "promoted"), (OLD, "not promoted")])
def test_the_command_ends_in_one_of_two_outcomes(
    candidate: Ranks,
    outcome: str,
    tmp_path: Path,
    pairs: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "promoted"
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"path": "somewhere"}))
    real = promote_module.promote
    monkeypatch.setattr(promote_module, "SELECTION_PATH", selection)
    monkeypatch.setattr(promote_module, "run_steps", lambda: None)
    monkeypatch.setattr(promote_module, "run_gate", lambda *a: gate_run(candidate))
    monkeypatch.setattr(promote_module, "PROMOTED_DIR", root)
    monkeypatch.setattr(promote_module, "promote", lambda g: real(g, pairs, root, exporter(0.0)))
    monkeypatch.setattr(sys, "argv", ["promote"])
    promote_module.main()
    assert capsys.readouterr().out.splitlines()[-1].startswith(f"{outcome}:")
    assert (load_promoted(root) is not None) == (outcome == "promoted")


def test_steps_run_in_order_and_a_failure_stops_the_loop() -> None:
    seen: list[str] = []
    run_steps(lambda command: seen.append(command[-1]))
    assert tuple(seen) == STEPS

    def fail(command: list[str]) -> None:
        seen.append(command[-1])
        raise RuntimeError

    seen.clear()
    with pytest.raises(RuntimeError):
        run_steps(fail)
    assert seen == [STEPS[0]]


@pytest.fixture
def fake_gate(monkeypatch: pytest.MonkeyPatch) -> list[Embedder | None]:
    """run_gate without torch, gold data or an LLM. Returns the embedders scored on dev."""
    scored: list[Embedder | None] = []

    def ranks(dev: Any, catalogue: Any, llm: Any, e: Embedder | None, f: Any) -> Ranks:
        scored.append(e)
        return OLD if e is None else BETTER

    monkeypatch.setattr(gate_module, "SentenceTransformerEmbedder", lambda model: FakeTorch())
    monkeypatch.setattr(gate_module, "load_gold", lambda: [])
    monkeypatch.setattr(gate_module, "load_catalogue", lambda: None)
    monkeypatch.setattr(gate_module, "LLMClient", lambda settings: None)
    monkeypatch.setattr(gate_module, "dev_ranks", ranks)
    return scored


def test_an_unrecorded_model_is_not_scored_unless_asked(
    tmp_path: Path, fake_gate: list[Embedder | None]
) -> None:
    record = tmp_path / "gate.json"
    with pytest.raises(SystemExit, match="--new-configuration"):
        run_gate("m", None, None, False, record, tmp_path)
    assert not fake_gate and not record.exists()

    assert run_gate("m", None, "first", True, record, tmp_path).verdict.promote
    again = run_gate("m", None, None, False, record, tmp_path)  # recorded now: free
    assert again.label == "first" and len(json.loads(record.read_text())) == 1


def test_a_promoted_model_becomes_the_one_to_beat(
    tmp_path: Path, pairs: Path, fake_gate: list[Embedder | None]
) -> None:
    root = tmp_path / "promoted"
    manifest = promote_module.promote(gate_run(), pairs, root, exporter(0.0))
    assert manifest.dev != INCUMBENT
    run = run_gate("m", None, "next", True, tmp_path / "gate.json", root)
    assert None not in fake_gate  # today's no-dense system is no longer the comparison
    assert run.incumbent == BETTER and not run.verdict.promote


def test_changed_pairs_get_their_own_folder(tmp_path: Path) -> None:
    old, new = [("a", "b", "c")], [("a", "b", "d")]
    folder = tmp_path / "lr1"
    assert run_folder(folder, old) == folder
    folder.mkdir()
    saved = {"config": config_for(old, 16, 2e-5, 0), "epochs": []}
    (folder / "history.json").write_text(json.dumps(saved))
    assert run_folder(folder, old) == folder
    other = run_folder(folder, new)
    assert other != folder and other.parent == tmp_path and other.name.startswith("lr1-")


def tiny_model(folder: Path) -> SentenceTransformerEmbedder:
    """A two-layer BERT with random weights and a vocabulary of letters."""
    import torch
    from sentence_transformers import SentenceTransformer
    from sentence_transformers.sentence_transformer.modules import Normalize, Pooling, Transformer
    from transformers import BertConfig, BertModel, BertTokenizerFast

    letters = "abcdefghijklmnopqrstuvwxyz"
    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "door", *letters]
    vocab = {w: i for i, w in enumerate([*words, *(f"##{c}" for c in letters)])}
    torch.manual_seed(0)
    config = BertConfig(
        vocab_size=len(vocab),
        hidden_size=32,
        num_hidden_layers=2,
        num_attention_heads=4,
        intermediate_size=64,
        max_position_embeddings=128,
    )
    BertModel(config).save_pretrained(folder / "bert")
    BertTokenizerFast(vocab=vocab).save_pretrained(folder / "bert")
    transformer = Transformer(str(folder / "bert"))
    model = SentenceTransformer(modules=[transformer, Pooling(32), Normalize()], device="cpu")
    model.save(str(folder / "st"))
    return SentenceTransformerEmbedder(str(folder / "st"))


def test_the_onnx_export_gives_the_torch_vectors(tmp_path: Path) -> None:
    pytest.importorskip("onnxscript")
    pytest.importorskip("sentence_transformers")
    torch_model = tiny_model(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    promote_module.export_onnx(torch_model, out)
    onnx = OnnxEmbedder(out)
    assert max_difference(torch_model, onnx) <= TOLERANCE

    lengths = [len(torch_model.model.tokenizer(t)["input_ids"]) for t in PARITY_TEXTS]
    assert min(lengths) <= 3 and max(lengths) > MAX_TOKENS  # truncation is covered
    vectors = onnx.embed(["oak door", *PARITY_TEXTS, "oak door"])
    assert (vectors[0] == vectors[-1]).all()  # the same text ties exactly
    assert np.abs(vectors[0] - vectors[1]).max() > 0.01  # and the model isn't constant


def test_onnx_name_follows_the_file(tmp_path: Path) -> None:
    path = tmp_path / ONNX_FILE
    path.write_text("a")
    first = onnx_name(path)
    path.write_text("b")
    assert onnx_name(path) != first
    assert SimpleNamespace(name=first).name.startswith(f"onnx-{MAX_TOKENS}-")
