"""CLI 输入模式与无需重训的 kNN 扩充回归；子进程、数据库和模型写入均隔离。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from astralpilot import cli
from astralpilot.core.config import Config
from astralpilot.core.exceptions import ModelNotReadyError
from astralpilot.learning.selfimprove import SelfImprover
from astralpilot.memory.experience import ExperienceStore


@pytest.mark.parametrize("flags,mock", [([], True), (["--mock"], True), (["--real"], False)])
def test_run_mode_forwarding(monkeypatch, flags, mock):
    run = Mock(return_value=17)
    monkeypatch.setattr(cli, "_py", run)
    argv = ["run", *flags, "--task", "all", "--nn", "--max-steps", "5",
            "--seed", "7", "--repeat", "2", "--perturb", "blur",
            "--width", "960", "--height", "540", "--verbose"]

    args = cli.build_parser().parse_args(argv)
    assert args.mock is mock
    assert args.fn is cli.cmd_run
    assert cli.main(argv) == 17
    expected = ["scripts/run_e2e.py", "--task", "all", "--nn", "--max-steps", "5",
                "--seed", "7", "--repeat", "2", "--perturb", "blur",
                "--width", "960", "--height", "540", "--verbose"]
    if not mock:
        expected.append("--real")
    run.assert_called_once_with(*expected)


@pytest.mark.parametrize("flags", [("--real", "--mock"), ("--mock", "--real")])
def test_run_rejects_conflicting_modes(monkeypatch, capsys, flags):
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "_py", run)
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", *flags])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "--real" in error and "--mock" in error
    run.assert_not_called()


@pytest.fixture
def uinet():
    pytest.importorskip("torch")
    from astralpilot.perception.uinet import infer

    return infer


@pytest.fixture
def knn_runtime(tmp_path, monkeypatch, uinet):
    """真实 OOD 序列化配合假权重加载，不训练、不访问正式模型。"""
    from astralpilot.perception.uinet.ood import OodDetector

    detector = OodDetector(["world", "menu"])
    detector.source_checkpoint_sha256 = "a" * 64
    detector.embedding_head_sha256 = "b" * 64
    detector.bank = np.array([[1, 0, 0]], dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.array([[1, 2]], dtype=np.float32)
    ood_path = tmp_path / "ood.npz"
    detector.save(ood_path)
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "model.pt"), onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(ood_path), backend="torch", device="cpu", prefer_onnx=False,
    )

    def load_model(pred):
        pred._labels = list(detector.labels)
        pred._torch_model = object()
        pred._embedding_dim = 3
        pred._source_checkpoint_sha256 = "a" * 64
        pred._embedding_head_sha256 = "b" * 64

    loader = Mock(side_effect=load_model)
    monkeypatch.setattr(uinet.UiNetPredictor, "_load_torch", lambda pred: loader(pred))
    return cfg, detector, loader


def test_torch_model_identity_binds_loaded_artifacts(uinet, tmp_path, monkeypatch):
    from astralpilot.perception.uinet.ood import OodDetector

    model_path = tmp_path / "model.pt"
    model_path.write_bytes(b"torch artifact")
    ood_path = tmp_path / "ood.npz"
    detector = OodDetector(["world"])
    detector.source_checkpoint_sha256 = "a" * 64
    detector.embedding_head_sha256 = "b" * 64
    detector.bank = np.zeros((1, 1), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, 1), dtype=np.float32)
    detector.save(ood_path)
    cfg = uinet.InferConfig(
        model_path=str(model_path),
        onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(ood_path),
        backend="torch",
        device="cpu",
        prefer_onnx=False,
    )

    def load_model(pred):
        pred._labels = ["world"]
        pred._torch_model = object()
        pred._bind_model_artifact(model_path)
        pred._labels_source = "torch_checkpoint"
        pred._labels_artifact_path = model_path.resolve()
        pred._labels_artifact_sha256 = pred._artifact_sha256
        pred._embedding_dim = 1
        pred._source_checkpoint_sha256 = "a" * 64
        pred._embedding_head_sha256 = "b" * 64

    monkeypatch.setattr(uinet.UiNetPredictor, "_load_torch", load_model)
    pred = uinet.UiNetPredictor(cfg)
    info = pred.info()
    model_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()
    ood_sha256 = hashlib.sha256(ood_path.read_bytes()).hexdigest()

    assert info["artifact"] == str(model_path.resolve())
    assert info["artifact_sha256"] == model_sha256
    assert info["labels_source"] == "torch_checkpoint"
    assert info["labels_artifact"] == str(model_path.resolve())
    assert info["labels_artifact_sha256"] == model_sha256
    assert info["ood_artifact"] == str(ood_path.resolve())
    assert info["ood_sha256"] == ood_sha256
    assert info["model_version"] == f"torch:model.pt:{model_sha256}"
    assert pred.version == info["model_version"]


def test_onnx_model_identity_uses_onnx_artifact(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort

    from astralpilot.perception.uinet.ood import OodDetector

    onnx_path = tmp_path / "model.onnx"
    onnx_path.write_bytes(b"onnx artifact")
    ood_path = tmp_path / "ood.npz"
    OodDetector(["world"]).save(ood_path)

    class FakeSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={"labels": "world"})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [SimpleNamespace(shape=[1, 1])]

    monkeypatch.setattr(ort, "InferenceSession", lambda *_args, **_kwargs: FakeSession())
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "different_name.pt"),
        onnx_path=str(onnx_path),
        ood_path=str(ood_path),
        backend="onnx",
        device="cpu",
    )
    info = uinet.UiNetPredictor(cfg).info()
    onnx_sha256 = hashlib.sha256(onnx_path.read_bytes()).hexdigest()

    assert info["backend"] == "onnx"
    assert info["artifact"] == str(onnx_path.resolve())
    assert info["artifact_sha256"] == onnx_sha256
    assert info["labels_source"] == "onnx_metadata"
    assert info["labels_artifact"] is None
    assert info["labels_artifact_sha256"] == ""
    assert info["model_version"] == f"onnx:model.onnx:{onnx_sha256}"


def test_onnx_model_identity_uses_exact_bytes(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort

    from astralpilot.perception.uinet.ood import OodDetector

    onnx_bytes = b"onnx artifact"
    model_bytes = b"checkpoint artifact"
    ood_path = tmp_path / "ood.npz"
    OodDetector(["world"]).save(ood_path)
    captured = {}

    class FakeSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={"labels": "world"})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [SimpleNamespace(shape=[1, 1])]

    def fake_session(source, **_kwargs):
        captured["source"] = source
        return FakeSession()

    def mark_aligned(predictor):
        predictor._checkpoint_aligned = True
        predictor._embedding_dim = 128
        predictor._embedding_head_sha256 = "b" * 64
        predictor._source_checkpoint_sha256 = predictor._labels_artifact_sha256

    monkeypatch.setattr(ort, "InferenceSession", fake_session)
    monkeypatch.setattr(uinet.UiNetPredictor, "_verify_onnx_checkpoint_alignment", mark_aligned)
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "missing.pt"),
        onnx_path=str(tmp_path / "missing.onnx"),
        ood_path=str(ood_path),
        model_bytes=model_bytes,
        onnx_bytes=onnx_bytes,
        backend="onnx",
        device="cpu",
        artifact_name="uinet.onnx",
    )

    info = uinet.UiNetPredictor(cfg).info()
    onnx_sha256 = hashlib.sha256(onnx_bytes).hexdigest()
    checkpoint_sha256 = hashlib.sha256(model_bytes).hexdigest()

    assert captured["source"] == onnx_bytes
    assert info["artifact"] is None
    assert info["artifact_sha256"] == onnx_sha256
    assert info["labels_artifact"] is None
    assert info["labels_artifact_sha256"] == checkpoint_sha256
    assert info["model_version"] == f"onnx:uinet.onnx:{onnx_sha256}:labels={checkpoint_sha256}"


def test_onnx_fallback_labels_are_bound_to_checkpoint(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort
    import torch

    from astralpilot.perception.uinet.ood import OodDetector

    onnx_path = tmp_path / "model.onnx"
    onnx_path.write_bytes(b"onnx artifact")
    checkpoint_path = tmp_path / "labels.pt"
    checkpoint_path.write_bytes(b"checkpoint artifact")
    ood_path = tmp_path / "ood.npz"
    OodDetector(["world"]).save(ood_path)

    class FakeSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [SimpleNamespace(shape=[1, 1])]

    monkeypatch.setattr(ort, "InferenceSession", lambda *_args, **_kwargs: FakeSession())

    def mark_aligned(predictor):
        predictor._checkpoint_aligned = True
        predictor._embedding_dim = 128
        predictor._embedding_head_sha256 = "b" * 64
        predictor._source_checkpoint_sha256 = predictor._labels_artifact_sha256

    monkeypatch.setattr(uinet.UiNetPredictor, "_verify_onnx_checkpoint_alignment", mark_aligned)
    monkeypatch.setattr(torch, "load", lambda *_args, **_kwargs: {
        "config": {"labels": ["world"], "num_labels": 1},
    })
    cfg = uinet.InferConfig(
        model_path=str(checkpoint_path),
        onnx_path=str(onnx_path),
        ood_path=str(ood_path),
        backend="onnx",
        device="cpu",
    )
    info = uinet.UiNetPredictor(cfg).info()
    onnx_sha256 = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
    checkpoint_sha256 = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()

    assert info["labels_source"] == "torch_checkpoint"
    assert info["labels_artifact"] == str(checkpoint_path.resolve())
    assert info["labels_artifact_sha256"] == checkpoint_sha256
    assert info["model_version"] == (
        f"onnx:model.onnx:{onnx_sha256}:labels={checkpoint_sha256}"
    )


def test_onnx_embedded_labels_reject_output_dimension_mismatch(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort

    class FakeSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={"labels": "world"})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [SimpleNamespace(shape=[1, 2])]

    monkeypatch.setattr(ort, "InferenceSession", lambda *_args, **_kwargs: FakeSession())
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "missing.pt"),
        onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(tmp_path / "missing_ood.npz"),
        backend="onnx",
        device="cpu",
    )
    (tmp_path / "model.onnx").write_bytes(b"onnx artifact")

    info = uinet.UiNetPredictor(cfg).info()
    assert info["ready"] is False
    assert "输出维度与 labels 不一致" in info["error"]


def test_onnx_fallback_rejects_checkpoint_output_misalignment(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort
    import torch

    from astralpilot.perception.uinet.model import PilotNet, PilotNetConfig, save_checkpoint

    checkpoint_path = tmp_path / "labels.pt"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        model.cls_head.bias.fill_(10.0)
    save_checkpoint(checkpoint_path, model, model_cfg)

    class FakeSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [
                SimpleNamespace(shape=[1, 1]),
                SimpleNamespace(shape=[1, 4]),
            ]

        def run(self, *_args, **_kwargs):
            return [
                np.zeros((1, 1), dtype=np.float32),
                np.zeros((1, 4), dtype=np.float32),
            ]

    monkeypatch.setattr(ort, "InferenceSession", lambda *_args, **_kwargs: FakeSession())
    cfg = uinet.InferConfig(
        model_path=str(checkpoint_path),
        onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(tmp_path / "missing_ood.npz"),
        backend="onnx",
        device="cpu",
    )
    (tmp_path / "model.onnx").write_bytes(b"onnx artifact")

    info = uinet.UiNetPredictor(cfg).info()
    assert info["ready"] is False
    assert "分类输出不对齐" in info["error"]


def test_onnx_embedded_labels_require_multi_probe_alignment(uinet, tmp_path, monkeypatch):
    import onnxruntime as ort
    import torch

    from astralpilot.perception.uinet.model import PilotNet, PilotNetConfig, save_checkpoint

    checkpoint_path = tmp_path / "labels.pt"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        model.cls_head.bias.fill_(10.0)
    save_checkpoint(checkpoint_path, model, model_cfg)

    class ConditionalSession:
        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={"labels": "world"})

        def get_inputs(self):
            return [SimpleNamespace(name="input", shape=[1, 3, 8, 8])]

        def get_outputs(self):
            return [SimpleNamespace(shape=[1, 1]), SimpleNamespace(shape=[1, 4])]

        def run(self, _outputs, feeds):
            probe = next(iter(feeds.values()))
            logits = np.full((1, 1), 10.0 if not np.any(probe) else 0.0, dtype=np.float32)
            return [logits, np.zeros((1, 4), dtype=np.float32)]

    monkeypatch.setattr(ort, "InferenceSession", lambda *_args, **_kwargs: ConditionalSession())
    cfg = uinet.InferConfig(
        model_path=str(checkpoint_path),
        onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(tmp_path / "missing_ood.npz"),
        backend="onnx",
        device="cpu",
    )
    (tmp_path / "model.onnx").write_bytes(b"onnx artifact")

    info = uinet.UiNetPredictor(cfg).info()

    assert info["ready"] is True
    assert info["checkpoint_aligned"] is False
    assert ":labels=" not in info["model_version"]


def test_ood_embedding_dimension_mismatch_disables_ood(uinet, tmp_path):
    from astralpilot.perception.uinet.model import (
        PilotNet,
        PilotNetConfig,
        embedding_head_sha256,
        save_checkpoint,
    )
    from astralpilot.perception.uinet.ood import OodDetector

    checkpoint_path = tmp_path / "model.pt"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    save_checkpoint(checkpoint_path, model, model_cfg)
    ood_path = tmp_path / "ood.npz"
    detector = OodDetector(["world"])
    detector.source_checkpoint_sha256 = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    detector.embedding_head_sha256 = embedding_head_sha256(model)
    detector.bank = np.zeros((1, 3), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, model.feat_dim), dtype=np.float32)
    detector.save(ood_path)
    cfg = uinet.InferConfig(
        model_path=str(checkpoint_path),
        onnx_path=str(tmp_path / "missing.onnx"),
        ood_path=str(ood_path),
        backend="torch",
        device="cpu",
    )

    info = uinet.UiNetPredictor(cfg).info()

    assert info["ready"] is True
    assert info["ood"] is False
    assert "embedding 维度与模型不一致" in info["ood_error"]


def test_ood_same_dimension_wrong_embedding_head_disables_ood(uinet, tmp_path):
    from astralpilot.perception.uinet.model import PilotNet, PilotNetConfig, save_checkpoint
    from astralpilot.perception.uinet.ood import OodDetector

    checkpoint_path = tmp_path / "model.pt"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    save_checkpoint(checkpoint_path, model, model_cfg)
    ood_path = tmp_path / "ood.npz"
    detector = OodDetector(["world"])
    detector.source_checkpoint_sha256 = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    detector.embedding_head_sha256 = "0" * 64
    detector.bank = np.zeros((1, 4), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, model.feat_dim), dtype=np.float32)
    detector.save(ood_path)
    cfg = uinet.InferConfig(
        model_path=str(checkpoint_path),
        onnx_path=str(tmp_path / "missing.onnx"),
        ood_path=str(ood_path),
        backend="torch",
        device="cpu",
    )

    info = uinet.UiNetPredictor(cfg).info()

    assert info["ready"] is True
    assert info["ood"] is False
    assert "未绑定到来源 checkpoint 与 embedding head" in info["ood_error"]


def test_checkpoint_loader_rejects_pickle_execution(tmp_path):
    import torch

    from astralpilot.perception.uinet.model import load_checkpoint

    marker = tmp_path / "pickle_executed.txt"

    class Exploit:
        def __reduce__(self):
            return (open, (str(marker), "w"))

    checkpoint = tmp_path / "malicious.pt"
    torch.save(Exploit(), checkpoint)

    with pytest.raises(Exception):
        load_checkpoint(checkpoint, device="cpu")
    assert not marker.exists()


def test_extend_known_lazy_load_filters_and_persists(uinet, knn_runtime):
    cfg, original, loader = knn_runtime
    pred = uinet.UiNetPredictor(cfg)
    assert pred._ood is None and pred._labels == []
    loader.assert_not_called()
    embeddings = np.eye(3, dtype=np.float32)
    features = np.array([[3, 4], [5, 6], [7, 8]], dtype=np.float32)

    added = pred.extend_known(embeddings, ["menu", "not-a-model-label", "world"], features)

    assert added == 2
    loader.assert_called_once_with(pred)
    expected_bank = np.concatenate([original.bank, embeddings[[0, 2]]])
    expected_features = np.concatenate([original.features, features[[0, 2]]])
    for detector in (pred._ood, uinet.OodDetector.load(cfg.ood_path)):
        np.testing.assert_array_equal(detector.bank, expected_bank)
        np.testing.assert_array_equal(detector.bank_labels, [0, 1, 0])
        np.testing.assert_array_equal(detector.features, expected_features)
    pred.reload()
    assert loader.call_count == 2
    np.testing.assert_array_equal(pred._ood.bank, expected_bank)
    np.testing.assert_array_equal(pred._ood.bank_labels, [0, 1, 0])
    np.testing.assert_array_equal(pred._ood.features, expected_features)


def test_extend_known_unknown_labels_do_not_add_or_save(uinet, knn_runtime, monkeypatch):
    cfg, original, loader = knn_runtime
    pred = uinet.UiNetPredictor(cfg)
    before = Path(cfg.ood_path).read_bytes()
    save = Mock()
    monkeypatch.setattr(uinet.OodDetector, "save", save)

    assert pred.extend_known(original.bank, ["not-a-model-label"], original.features) == 0

    loader.assert_called_once_with(pred)
    np.testing.assert_array_equal(pred._ood.bank, original.bank)
    np.testing.assert_array_equal(pred._ood.bank_labels, original.bank_labels)
    np.testing.assert_array_equal(pred._ood.features, original.features)
    assert Path(cfg.ood_path).read_bytes() == before
    save.assert_not_called()


def test_extend_known_without_ood_returns_zero(uinet, knn_runtime, tmp_path):
    cfg, original, loader = knn_runtime
    cfg.ood_path = str(tmp_path / "missing_ood.npz")
    pred = uinet.UiNetPredictor(cfg)

    assert pred.extend_known(original.bank, ["world"], original.features) == 0

    loader.assert_called_once_with(pred)
    assert pred._ood is None
    assert not Path(cfg.ood_path).exists()


def test_extend_known_propagates_load_failure(uinet, tmp_path):
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "missing.pt"), onnx_path=str(tmp_path / "missing.onnx"),
        ood_path=str(tmp_path / "missing_ood.npz"), backend="torch", device="cpu",
    )
    pred = uinet.UiNetPredictor(cfg)
    with pytest.raises(ModelNotReadyError, match="missing.pt"):
        pred.extend_known(np.ones((1, 3), np.float32), ["world"], np.ones((1, 2), np.float32))
    assert pred.load_error
    assert pred._ood is None
    assert not Path(cfg.ood_path).exists()


def test_selfimprover_extend_knn_uses_fresh_predictor(uinet, knn_runtime):
    cfg, original, loader = knn_runtime
    store = Mock(spec=ExperienceStore)
    imp = SelfImprover(store, Config({"perception": {"nn": vars(cfg)}}))

    assert imp.extend_knn(original.bank, ["menu"], original.features) == 1

    loader.assert_called_once()
    saved = uinet.OodDetector.load(cfg.ood_path)
    np.testing.assert_array_equal(saved.bank, np.concatenate([original.bank, original.bank]))
    np.testing.assert_array_equal(saved.bank_labels, [0, 1])
    np.testing.assert_array_equal(saved.features, np.concatenate([original.features, original.features]))
    assert store.mock_calls == []


def test_selfimprover_extend_knn_handles_load_failure(uinet, knn_runtime):
    cfg, original, loader = knn_runtime
    loader.side_effect = FileNotFoundError("missing test checkpoint")
    before = Path(cfg.ood_path).read_bytes()
    imp = SelfImprover(Mock(spec=ExperienceStore), Config({"perception": {"nn": vars(cfg)}}))

    assert imp.extend_knn(original.bank, ["world"], original.features) == 0

    loader.assert_called_once()
    assert Path(cfg.ood_path).read_bytes() == before


def _bare_predictor(uinet, tmp_path, monkeypatch, ood_path):
    cfg = uinet.InferConfig(
        model_path=str(tmp_path / "model.pt"),
        onnx_path=str(tmp_path / "model.onnx"),
        ood_path=str(ood_path),
        backend="torch",
        device="cpu",
        prefer_onnx=False,
        input_h=8,
        input_w=8,
    )
    pred = uinet.UiNetPredictor(cfg)
    pred._labels = ["world"]
    pred._backend = "torch"
    pred._torch_model = object()
    monkeypatch.setattr(
        pred,
        "_forward",
        lambda _x: (
            np.array([[2.0]], dtype=np.float32),
            np.array([[1.0, 0.0]], dtype=np.float32),
            None,
        ),
    )
    pred._load_ood()
    return pred


def test_missing_ood_fails_closed(uinet, tmp_path, monkeypatch):
    pred = _bare_predictor(uinet, tmp_path, monkeypatch, tmp_path / "missing_ood.npz")

    result = pred.predict(np.zeros((8, 8, 3), np.uint8))

    assert result.known is False
    assert result.ood_score == 1.0


def test_corrupt_ood_fails_closed(uinet, tmp_path, monkeypatch):
    path = tmp_path / "corrupt_ood.npz"
    path.write_bytes(b"not an npz")
    pred = _bare_predictor(uinet, tmp_path, monkeypatch, path)

    result = pred.predict(np.zeros((8, 8, 3), np.uint8))

    assert result.known is False
    assert result.ood_score == 1.0


def test_mismatched_ood_labels_fail_closed(uinet, tmp_path, monkeypatch):
    path = tmp_path / "mismatched_ood.npz"
    detector = uinet.OodDetector(["battle"])
    detector.bank = np.array([[1.0, 0.0]], dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.array([[1.0, 2.0]], dtype=np.float32)
    detector.save(path)
    pred = _bare_predictor(uinet, tmp_path, monkeypatch, path)

    result = pred.predict(np.zeros((8, 8, 3), np.uint8))

    assert result.known is False
    assert result.ood_score == 1.0


def test_explicit_without_ood_still_allows_classification(uinet, tmp_path, monkeypatch):
    pred = _bare_predictor(uinet, tmp_path, monkeypatch, tmp_path / "missing_ood.npz")

    result = pred.predict(np.zeros((8, 8, 3), np.uint8), with_ood=False)

    assert result.known is True


def test_ood_fit_uses_only_training_features(uinet):
    import importlib

    train_module = importlib.import_module("astralpilot.perception.uinet.train")

    train_eval = {
        "embeddings": np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
        "features": np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
        "targets": np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
        "logits": np.array([[2.0, -2.0], [-2.0, 2.0]], dtype=np.float32),
    }
    val_eval = {
        "embeddings": np.array([[0.6, 0.8]], dtype=np.float32),
        "features": np.array([[0.6, 0.8]], dtype=np.float32),
        "targets": np.array([[1.0, 0.0]], dtype=np.float32),
        "logits": np.array([[2.0, -2.0]], dtype=np.float32),
    }

    detector = train_module.fit_ood_from_train(["world", "battle"], train_eval)

    np.testing.assert_array_equal(detector.bank, train_eval["embeddings"])
    np.testing.assert_array_equal(detector.features, train_eval["features"])
    assert len(detector.bank) == len(train_eval["embeddings"])
    assert len(detector.bank) != len(train_eval["embeddings"]) + len(val_eval["embeddings"])
    assert detector.calibration["bank_size"] == 2


def test_open_set_split_separates_calibration_and_test_by_content(tmp_path):
    import importlib

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    items = []
    for index in range(8):
        known = tmp_path / f"known_{index}.png"
        known.write_bytes(f"known-{index}".encode())
        items.append((known, [0]))
        holdout = tmp_path / f"holdout_{index}.png"
        holdout.write_bytes(f"holdout-{index}".encode())
        items.append((holdout, [1]))
    known_copy = tmp_path / "known_copy.png"
    known_copy.write_bytes(b"known-0")
    items.append((known_copy, [0]))
    shared_known = tmp_path / "shared_known.png"
    shared_holdout = tmp_path / "shared_holdout.png"
    shared_known.write_bytes(b"ambiguous")
    shared_holdout.write_bytes(b"ambiguous")
    items.extend(((shared_known, [0]), (shared_holdout, [1])))

    samples, info = train_module.split_open_set_samples(
        items,
        ["world", "battle"],
        ["world"],
        ["battle"],
        seed=7,
    )

    def hashes(paths):
        return {hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

    calibration_paths = samples["calibration"]["in"] + samples["calibration"]["out"]
    test_paths = samples["test"]["in"] + samples["test"]["out"]
    calibration_hashes = hashes(calibration_paths)
    test_hashes = hashes(test_paths)
    expected_hashes = {
        hashlib.sha256(path.read_bytes()).hexdigest()
        for path, idxs in items
        if idxs == [0] or idxs == [1]
    } - {hashlib.sha256(b"ambiguous").hexdigest()}
    assert samples["calibration"]["in"] and samples["calibration"]["out"]
    assert samples["test"]["in"] and samples["test"]["out"]
    assert not calibration_hashes & test_hashes
    assert calibration_hashes | test_hashes == expected_hashes
    assert (known_copy in calibration_paths) == (tmp_path / "known_0.png" in calibration_paths)
    assert shared_known not in calibration_paths + test_paths
    assert shared_holdout not in calibration_paths + test_paths
    assert info["ambiguous_content_groups"] == 1
    repeated, repeated_info = train_module.split_open_set_samples(
        items,
        ["world", "battle"],
        ["world"],
        ["battle"],
        seed=7,
    )
    assert repeated == samples
    assert repeated_info == info


def test_open_set_threshold_uses_only_calibration_scores(monkeypatch):
    import importlib

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    calibration = {
        "in_scores": [0.1, 0.2],
        "out_scores": [0.8, 0.9],
        "auroc": 1.0,
        "fpr95": 0.0,
    }
    test = {
        "in_scores": [0.3, 0.4],
        "out_scores": [0.7, 0.95],
        "auroc": 0.75,
        "fpr95": 0.5,
    }
    calls = []

    def fake_eval(_model, _ood, samples, _holdout, _cfg, _device):
        calls.append(samples)
        return dict(calibration if samples["in"][0].name == "cal_in" else test)

    monkeypatch.setattr(train_module, "_eval_open_set", fake_eval)
    ood = Mock()
    ood.cfg.threshold = 0.72

    def calibrate(_in_scores, _out_scores):
        ood.cfg.threshold = 0.61
        return 0.61

    ood.calibrate_threshold.side_effect = calibrate
    samples = {
        "calibration": {"in": [Path("cal_in")], "out": [Path("cal_out")]},
        "test": {"in": [Path("test_in")], "out": [Path("test_out")]},
    }

    calibrated, evaluated = train_module._evaluate_open_set_splits(
        object(), ood, samples, ["battle"], Mock(), "cpu"
    )

    ood.calibrate_threshold.assert_called_once_with(
        calibration["in_scores"], calibration["out_scores"]
    )
    assert calls == [samples["calibration"], samples["test"]]
    assert calibrated["threshold"] == 0.61
    assert evaluated["in_scores"] == test["in_scores"]
    assert evaluated["out_scores"] == test["out_scores"]
    assert evaluated["threshold"] == 0.61


def _write_validation_coverage_dataset(root):
    import csv

    import cv2

    images = root / "images"
    images.mkdir(parents=True)
    rows = []
    shared, encoded = cv2.imencode(".png", np.full((32, 48, 3), 80, dtype=np.uint8))
    assert shared
    for index in range(8):
        filename = f"world_{index}.png"
        (images / filename).write_bytes(encoded.tobytes())
        rows.append([filename, "world", "world", "train"])
    for index in range(8):
        filename = f"battle_{index}.png"
        image = np.zeros((32, 48, 3), dtype=np.uint8)
        cv2.rectangle(image, (2 + index * 2, 3), (18 + index * 2, 22),
                      (30 + index * 20, 170, 80), -1)
        cv2.circle(image, (36 - index, 8 + index * 2), 3 + index % 2,
                   (220, 40 + index * 20, 30), -1)
        ok, data = cv2.imencode(".png", image)
        assert ok
        (images / filename).write_bytes(data.tobytes())
        rows.append([filename, "battle", "battle", "train"])
    with (root / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        writer.writerows(rows)


def test_validation_coverage_audit_reports_missing_label(tmp_path):
    import importlib

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    dataset_module = importlib.import_module("astralpilot.perception.uinet.dataset")
    root = tmp_path / "dataset"
    _write_validation_coverage_dataset(root)
    labels = ["battle", "world"]
    train_ds = dataset_module.UiDataset([root], labels, split="train", val_ratio=0.25, seed=0)
    val_ds = dataset_module.UiDataset([root], labels, split="val", val_ratio=0.25, seed=0)

    coverage = train_module.audit_validation_coverage(labels, train_ds, val_ds)

    assert coverage["ok"] is False
    assert coverage["missing_from_train"] == []
    assert coverage["missing_from_val"] == ["world"]
    assert coverage["train_counts"]["world"] == 8
    assert coverage["val_counts"]["world"] == 0


def test_train_strict_validation_coverage_rejects_missing_label(tmp_path, monkeypatch):
    import importlib

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    root = tmp_path / "dataset"
    _write_validation_coverage_dataset(root)
    model = Mock()
    monkeypatch.setattr(train_module, "PilotNet", model)
    cfg = train_module.TrainConfig(
        epochs=1,
        batch_size=4,
        base_channels=4,
        embed_dim=8,
        input_h=32,
        input_w=48,
        dropout=0.0,
        val_ratio=0.25,
        device="cpu",
        out_dir=str(tmp_path / "model"),
        export_onnx=False,
        require_val_coverage=True,
    )

    with pytest.raises(RuntimeError, match="world"):
        train_module.train([root], cfg, labels=["battle", "world"], ood_holdout=["unknown"])
    model.assert_not_called()


def test_nn_dependency_floor_excludes_vulnerable_torch():
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    text = project.read_text(encoding="utf-8")

    assert '"torch>=2.6"' in text
    assert '"torchvision>=0.21"' in text
    assert '"opencv-python>=4.8,<5"' in text


def test_dependency_lock_preserves_nn_floors():
    lock = Path(__file__).resolve().parents[1] / "uv.lock"
    text = lock.read_text(encoding="utf-8")

    def locked_version(name: str) -> tuple[int, int]:
        match = re.search(rf'\[\[package\]\]\nname = "{re.escape(name)}"\nversion = "([^"]+)"', text)
        assert match is not None, f"uv.lock missing {name}"
        return tuple(int(part) for part in match.group(1).split(".")[:2])

    assert locked_version("torch") >= (2, 6)
    assert locked_version("torchvision") >= (0, 21)
    assert (4, 8) <= locked_version("opencv-python") < (5, 0)


def test_checkpoint_loader_rejects_vulnerable_torch_at_runtime(tmp_path, monkeypatch):
    import torch

    from astralpilot.perception.uinet.model import load_checkpoint

    monkeypatch.setattr(torch, "__version__", "2.5.1")

    with pytest.raises(RuntimeError, match="Torch >= 2.6"):
        load_checkpoint(tmp_path / "missing.pt", device="cpu")


def test_train_rejects_zero_epochs_before_loading_checkpoint(tmp_path):
    import importlib

    import torch

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    root = tmp_path / "dataset"
    _write_validation_coverage_dataset(root)
    out_dir = tmp_path / "model"
    out_dir.mkdir()
    marker = tmp_path / "pickle_executed.txt"

    class Exploit:
        def __reduce__(self):
            return (open, (str(marker), "w"))

    torch.save(Exploit(), out_dir / "uinet_best.pt")
    cfg = train_module.TrainConfig(
        epochs=0,
        batch_size=4,
        base_channels=4,
        embed_dim=8,
        input_h=32,
        input_w=48,
        dropout=0.0,
        device="cpu",
        out_dir=str(out_dir),
        export_onnx=False,
    )

    with pytest.raises(ValueError, match="epochs 必须至少为 1"):
        train_module.train([root], cfg, labels=["battle", "world"], ood_holdout=["unknown"])
    assert not marker.exists()


def test_train_report_evaluates_open_set_on_independent_test_split(tmp_path):
    import csv
    import importlib

    import cv2

    train_module = importlib.import_module("astralpilot.perception.uinet.train")
    dataset = tmp_path / "dataset"
    images = dataset / "images"
    images.mkdir(parents=True)
    labels = ["battle", "dialog", "world"]
    rows = []
    for label_index, label in enumerate(labels):
        for index in range(12):
            filename = f"{label}_{index:02d}.png"
            image = np.full((64, 96, 3), 10 + label_index * 40 + index, dtype=np.uint8)
            cv2.rectangle(
                image,
                (5 + index * 3, 8 + label_index * 4),
                (30 + index * 3, 32 + label_index * 4),
                (30 + index * 12, 180 - label_index * 30, 60 + label_index * 50),
                -1,
            )
            cv2.circle(
                image,
                (70 - index * 2, 20 + label_index * 12 + index),
                5 + index % 3,
                (220, 40 + label_index * 60, 30 + index * 15),
                -1,
            )
            assert cv2.imwrite(str(images / filename), image)
            rows.append([filename, label, label, "train"])
    with (dataset / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        writer.writerows(rows)
    cfg = train_module.TrainConfig(
        epochs=1,
        batch_size=8,
        base_channels=4,
        embed_dim=8,
        input_h=64,
        input_w=96,
        dropout=0.0,
        val_ratio=0.25,
        device="cpu",
        out_dir=str(tmp_path / "model"),
        export_onnx=False,
    )

    report = train_module.train(
        [dataset],
        cfg,
        labels=labels,
        ood_holdout=["dialog"],
    )

    open_set = report["open_set"]
    assert open_set["evaluation_split"] == "test"
    assert open_set["independent_from_calibration"] is True
    assert open_set["n_in"] > 0 and open_set["n_out"] > 0
    assert open_set["calibration"]["split"] == "calibration"
    assert open_set["calibration"]["used_for_threshold"] is True
    assert open_set["calibration"]["n_in"] > 0
    assert open_set["calibration"]["n_out"] > 0
    assert open_set["threshold"] == report["ood"]["threshold"]
    assert open_set["split_info"]["ambiguous_content_groups"] == 0
    assert report["ood_holdout"] == ["dialog"]
    assert report["validation_coverage"]["ok"] is True
    assert report["validation_coverage"]["missing_from_train"] == []
    assert report["validation_coverage"]["missing_from_val"] == []
    stored_report = json.loads((tmp_path / "model" / "train_report.json").read_text(encoding="utf-8"))
    assert stored_report["validation_coverage"] == report["validation_coverage"]
    assert stored_report["open_set"]["evaluation_split"] == "test"
    assert stored_report["open_set"]["calibration"]["used_for_threshold"] is True
    saved_ood = train_module.OodDetector.load(tmp_path / "model" / "uinet_ood.npz")
    assert saved_ood.cfg.threshold == pytest.approx(open_set["threshold"], abs=1e-6)
    checkpoint_hash = hashlib.sha256((tmp_path / "model" / "uinet.pt").read_bytes()).hexdigest()
    assert report["model_binding"]["checkpoint_sha256"] == checkpoint_hash
    assert saved_ood.source_checkpoint_sha256 == checkpoint_hash

    from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor
    from astralpilot.perception.uinet.model import embedding_head_sha256, load_checkpoint

    loaded_model, _, _ = load_checkpoint(tmp_path / "model" / "uinet.pt", device="cpu")
    assert saved_ood.embedding_head_sha256 == embedding_head_sha256(loaded_model)
    assert report["model_binding"]["embedding_head_sha256"] == saved_ood.embedding_head_sha256
    predictor = UiNetPredictor(InferConfig(
        model_path=str(tmp_path / "model" / "uinet.pt"),
        ood_path=str(tmp_path / "model" / "uinet_ood.npz"),
        backend="torch",
        device="cpu",
        prefer_onnx=False,
    ))
    info = predictor.info()
    assert info["ready"] is True
    assert info["ood"] is True
    assert info["checkpoint_aligned"] is True
    assert (tmp_path / "model" / "train_report.json").is_file()
    assert (tmp_path / "model" / "uinet_ood.npz").is_file()


def test_extend_known_real_checkpoint_roundtrip(uinet, tmp_path):
    """只读现有权重；所有 kNN 扩充写入临时 OOD 副本。"""
    model_dir = Path(__file__).resolve().parents[1] / "assets" / "models"
    model_path = model_dir / "uinet.pt"
    source_ood = model_dir / "uinet_ood.npz"
    if not model_path.is_file() or not source_ood.is_file():
        pytest.skip("需要已有 UINet 权重和 OOD 库；测试不会生成或训练模型")
    hashes = {p: hashlib.sha256(p.read_bytes()).digest() for p in (model_path, source_ood)}
    ood_path = tmp_path / "ood_copy.npz"
    shutil.copyfile(source_ood, ood_path)
    original = uinet.OodDetector.load(ood_path)
    cfg = uinet.InferConfig(
        model_path=str(model_path), onnx_path=str(tmp_path / "unused.onnx"),
        ood_path=str(ood_path), backend="torch", device="cpu", prefer_onnx=False,
    )
    pred = uinet.UiNetPredictor(cfg)
    assert pred._ood is None and pred._labels == []
    label = original.labels[int(original.bank_labels[0])]
    try:
        assert pred.extend_known(original.bank[:1], [label], original.features[:1]) == 1
        expected = np.concatenate([original.bank, original.bank[:1]])
        np.testing.assert_array_equal(pred._ood.bank, expected)
        pred.reload()
        np.testing.assert_array_equal(pred._ood.bank, expected)
        np.testing.assert_array_equal(
            pred._ood.bank_labels, np.concatenate([original.bank_labels, original.bank_labels[:1]]))
        np.testing.assert_array_equal(
            pred._ood.features, np.concatenate([original.features, original.features[:1]]))
    finally:
        for path, before in hashes.items():
            assert hashlib.sha256(path.read_bytes()).digest() == before
