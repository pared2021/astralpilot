"""Frozen-frame candidate model probe tests."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.core.types import NnPrediction
from scripts import evaluate_new_model_probe as probe_module


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(tmp_path: Path, *, source_kind: str = "offline_image", tamper: bool = False) -> tuple[Path, Path]:
    frame = tmp_path / "frame.png"
    ok, encoded = cv2.imencode(".png", np.zeros((9, 16, 3), np.uint8))
    assert ok
    frame.write_bytes(encoded.tobytes())
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "frames": [{
            "path": "frame.png",
            "label": "map",
            "source_kind": source_kind,
            "sha256": "0" * 64 if tamper else _sha(frame),
        }],
    }), encoding="utf-8")
    return manifest, frame


class FakePredictor:
    def __init__(self, cfg):
        self.cfg = cfg

    def ensure_loaded(self):
        return None

    def info(self):
        model_hash = (
            hashlib.sha256(self.cfg.model_bytes).hexdigest()
            if self.cfg.model_bytes is not None
            else _sha(Path(self.cfg.model_path))
        )
        ood_hash = (
            hashlib.sha256(self.cfg.ood_bytes).hexdigest()
            if self.cfg.ood_bytes is not None
            else _sha(Path(self.cfg.ood_path))
        )
        return {
            "ready": True,
            "ood": True,
            "artifact_sha256": model_hash,
            "ood_sha256": ood_hash,
            "source_checkpoint_sha256": model_hash,
            "embedding_head_sha256": "embedding-hash",
        }

    def predict(self, image_bgr, with_ood=True):
        assert with_ood is True
        self.last_pixel = int(image_bgr[0, 0, 0])
        return NnPrediction(
            labels={"map": 0.91, "main_menu": 0.09},
            known=True,
            ood_score=0.21,
            elapsed_ms=2.5,
            model_version="fake:model",
        )


def test_load_frozen_frames_verifies_hash_and_source(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)

    frames, manifests = probe_module.load_frozen_frames([manifest], root=tmp_path)

    assert len(frames) == 1
    assert frames[0]["label"] == "map"
    assert frames[0]["source_kind"] == "offline_image"
    assert manifests[0]["sha256"] == _sha(manifest)


def test_load_frozen_frames_rejects_duplicate_manifest(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)

    with pytest.raises(ValueError, match="输入 manifest 重复"):
        probe_module.load_frozen_frames([manifest, manifest], root=tmp_path)


def test_load_frozen_frames_rejects_duplicate_frame_across_manifests(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_bytes(manifest.read_bytes())

    with pytest.raises(ValueError, match="同 SHA 别名"):
        probe_module.load_frozen_frames([manifest, duplicate], root=tmp_path)


def test_verify_holdout_rejects_same_sha_alias(tmp_path):
    manifest, frame = _manifest(tmp_path)
    alias = tmp_path / "alias.png"
    alias.write_bytes(frame.read_bytes())
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["frames"].append({
        "path": "alias.png",
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(alias),
    })
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    holdout = [{
        "path": name,
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(frame),
        "source_manifest": "manifest.json",
        "source_manifest_sha256": _sha(manifest),
    } for name in ("frame.png", "alias.png")]

    with pytest.raises(ValueError, match="同 SHA 别名帧"):
        probe_module._verify_holdout(tmp_path, holdout)


def test_probe_uses_validated_image_bytes_after_frame_replacement(tmp_path, monkeypatch):
    manifest, frame = _manifest(tmp_path)
    frames, _ = probe_module.load_frozen_frames([manifest], root=tmp_path)
    validated_hash = frames[0]["sha256"]
    ok, replacement = cv2.imencode(".png", np.full((9, 16, 3), 255, np.uint8))
    assert ok
    frame.write_bytes(replacement.tobytes())
    model = tmp_path / "uinet.pt"
    ood = tmp_path / "uinet_ood.npz"
    model.write_bytes(b"model")
    ood.write_bytes(b"ood")
    instances = []

    class RecordingPredictor(FakePredictor):
        def __init__(self, cfg):
            super().__init__(cfg)
            instances.append(self)

    monkeypatch.setattr(probe_module, "UiNetPredictor", RecordingPredictor)

    report = probe_module.probe(
        model,
        frames,
        ood_path=ood,
        expected_model_sha256=_sha(model),
        expected_ood_sha256=_sha(ood),
        root=tmp_path,
    )

    assert report["frames"][0]["sha256"] == validated_hash
    assert report["frames"][0]["sha256"] != _sha(frame)
    assert instances[0].last_pixel == 0
    assert report["model_info"] is not None


def test_load_frozen_frames_rejects_fixture(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path, source_kind="fixture")

    with pytest.raises(ValueError, match="不是真实截图来源"):
        probe_module.load_frozen_frames([manifest], root=tmp_path)


def test_load_frozen_frames_rejects_tampered_hash(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path, tamper=True)

    with pytest.raises(ValueError, match="哈希不符"):
        probe_module.load_frozen_frames([manifest], root=tmp_path)


def test_load_frozen_frames_rejects_unlisted_frame(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)

    with pytest.raises(ValueError, match="冻结帧集合与 trust artifact 不一致"):
        probe_module.load_frozen_frames([manifest], root=tmp_path, allowed_frames=[])


def test_load_frozen_frames_rejects_unbound_source_manifest(tmp_path, monkeypatch):
    manifest, frame = _manifest(tmp_path)
    pseudo = tmp_path / "pseudo.json"
    pseudo.write_bytes(manifest.read_bytes())
    allowed = [{
        "path": "frame.png",
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(frame),
        "source_manifest": "manifest.json",
        "source_manifest_sha256": _sha(manifest),
    }]

    with pytest.raises(ValueError, match="输入 manifest 与 trust artifact 来源链不一致"):
        probe_module.load_frozen_frames([pseudo], root=tmp_path, allowed_frames=allowed)


def test_load_trust_context_rejects_ledger_hash_mismatch(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    trust = tmp_path / "trust.json"
    trust.write_bytes(b"{}")
    ledger.write_text(json.dumps({
        "record_type": "round",
        "round_id": "r",
        "result": "passed",
        "artifacts": [{"path": "trust.json", "sha256": "0" * 64}],
    }) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="trust artifact 哈希与轮次账本不符"):
        probe_module.load_trust_context(
            root=tmp_path,
            ledger_path="ledger.jsonl",
            round_id="r",
            trust_artifact="trust.json",
        )


def test_load_trust_context_reports_exact_ledger_hash_and_protected_paths(tmp_path):
    manifest, frame = _manifest(tmp_path)
    holdout = [{
        "path": "frame.png",
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(frame),
        "source_manifest": "manifest.json",
        "source_manifest_sha256": _sha(manifest),
    }]
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"schema_version": 1, "round_id": "r", "holdout": holdout}), encoding="utf-8")
    trust = tmp_path / "trust.json"
    trust.write_text(json.dumps({
        "schema_version": 1,
        "round_id": "r",
        "split_manifest": "split.json",
        "split_manifest_sha256": _sha(split),
        "holdout": holdout,
        "model": "model.pt",
        "ood": "ood.npz",
        "model_sha256": "m" * 64,
        "ood_sha256": "o" * 64,
    }), encoding="utf-8")
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({
        "record_type": "round",
        "round_id": "r",
        "result": "passed",
        "report_path": "report.md",
        "snapshot_manifest_path": "snapshot_manifest.json",
        "artifacts": [
            {"path": "split.json", "sha256": _sha(split)},
            {"path": "trust.json", "sha256": _sha(trust)},
        ],
    }) + "\n", encoding="utf-8")

    context = probe_module.load_trust_context(
        root=tmp_path,
        ledger_path="ledger.jsonl",
        round_id="r",
        trust_artifact="trust.json",
    )

    assert context["ledger_sha256"] == _sha(ledger)
    assert {"report.md", "snapshot_manifest.json", "split.json", "trust.json"} <= set(context["protected_paths"])


def test_load_trust_context_parses_the_same_bytes_it_hashed(tmp_path, monkeypatch):
    manifest, frame = _manifest(tmp_path)
    holdout = [{
        "path": "frame.png",
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(frame),
        "source_manifest": "manifest.json",
        "source_manifest_sha256": _sha(manifest),
    }]
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"schema_version": 1, "round_id": "r", "holdout": holdout}), encoding="utf-8")
    trust = tmp_path / "trust.json"
    trusted_payload = {
        "schema_version": 1,
        "round_id": "r",
        "split_manifest": "split.json",
        "split_manifest_sha256": _sha(split),
        "holdout": holdout,
        "model": "trusted.pt",
        "ood": "trusted.npz",
        "model_sha256": "m" * 64,
        "ood_sha256": "o" * 64,
    }
    trusted_bytes = json.dumps(trusted_payload).encode("utf-8")
    trust.write_bytes(trusted_bytes)
    replacement = dict(trusted_payload, model="replacement.pt", ood="replacement.npz")
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({
        "record_type": "round",
        "round_id": "r",
        "result": "passed",
        "artifacts": [
            {"path": "split.json", "sha256": _sha(split)},
            {"path": "trust.json", "sha256": hashlib.sha256(trusted_bytes).hexdigest()},
        ],
    }) + "\n", encoding="utf-8")
    original_parse = probe_module._parse_json_bytes

    def replace_after_read(data, source):
        if Path(source) == trust:
            trust.write_text(json.dumps(replacement), encoding="utf-8")
        return original_parse(data, source)

    monkeypatch.setattr(probe_module, "_parse_json_bytes", replace_after_read)

    context = probe_module.load_trust_context(
        root=tmp_path,
        ledger_path="ledger.jsonl",
        round_id="r",
        trust_artifact="trust.json",
    )

    assert context["model"] == "trusted.pt"
    assert context["ood"] == "trusted.npz"
    assert context["trust_sha256"] == hashlib.sha256(trusted_bytes).hexdigest()
    assert _sha(trust) != context["trust_sha256"]


def test_real_predictor_loads_model_and_ood_from_bytes() -> None:
    root = Path(__file__).resolve().parents[1]
    model = root / "assets/models/uinet.pt"
    ood = root / "assets/models/uinet_ood.npz"
    cfg = probe_module.InferConfig(
        model_path=str(model),
        ood_path=str(ood),
        model_bytes=model.read_bytes(),
        ood_bytes=ood.read_bytes(),
        artifact_name=model.name,
        backend="torch",
        prefer_onnx=False,
        device="cpu",
    )
    predictor = probe_module.UiNetPredictor(cfg)

    predictor.ensure_loaded()
    info = predictor.info()

    assert info["ready"] is True
    assert info["ood"] is True
    assert info["artifact_sha256"] == _sha(model)
    assert info["ood_sha256"] == _sha(ood)
    assert info["source_checkpoint_sha256"] == _sha(model)
    assert info["model_version"] == f"torch:{model.name}:{_sha(model)}"


def test_load_trust_context_rejects_wrong_split_round(tmp_path):
    manifest, frame = _manifest(tmp_path)
    holdout = [{
        "path": "frame.png",
        "label": "map",
        "source_kind": "offline_image",
        "sha256": _sha(frame),
        "source_manifest": "manifest.json",
        "source_manifest_sha256": _sha(manifest),
    }]
    split = tmp_path / "split.json"
    split.write_text(json.dumps({
        "schema_version": 1,
        "round_id": "other",
        "holdout": holdout,
    }), encoding="utf-8")
    trust = tmp_path / "trust.json"
    trust.write_text(json.dumps({
        "schema_version": 1,
        "round_id": "r",
        "split_manifest": "split.json",
        "split_manifest_sha256": _sha(split),
        "holdout": holdout,
        "model": "model.pt",
        "ood": "ood.npz",
        "model_sha256": "m" * 64,
        "ood_sha256": "o" * 64,
    }), encoding="utf-8")
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({
        "record_type": "round",
        "round_id": "r",
        "result": "passed",
        "artifacts": [
            {"path": "split.json", "sha256": _sha(split)},
            {"path": "trust.json", "sha256": _sha(trust)},
        ],
    }) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="split manifest schema/round_id 不匹配"):
        probe_module.load_trust_context(
            root=tmp_path,
            ledger_path="ledger.jsonl",
            round_id="r",
            trust_artifact="trust.json",
        )


def test_probe_binds_model_ood_and_reports_metrics(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)
    model = tmp_path / "uinet.pt"
    ood = tmp_path / "uinet_ood.npz"
    model.write_bytes(b"model")
    ood.write_bytes(b"ood")
    monkeypatch.setattr(probe_module, "UiNetPredictor", FakePredictor)
    frames, _ = probe_module.load_frozen_frames([manifest], root=tmp_path)

    report = probe_module.probe(
        model,
        frames,
        ood_path=ood,
        expected_model_sha256=_sha(model),
        expected_ood_sha256=_sha(ood),
        root=tmp_path,
    )

    assert report["model_sha256"] == _sha(model)
    assert report["ood_sha256"] == _sha(ood)
    assert report["summary"]["samples"] == 1
    assert report["summary"]["top1_accuracy"] == 1.0
    assert report["summary"]["known_match_rate"] == 1.0
    assert report["frames"][0]["ood_score"] == 0.21


def test_probe_rejects_unexpected_ood_hash(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)
    model = tmp_path / "uinet.pt"
    ood = tmp_path / "uinet_ood.npz"
    model.write_bytes(b"model")
    ood.write_bytes(b"ood")
    frames, _ = probe_module.load_frozen_frames([manifest], root=tmp_path)

    with pytest.raises(ValueError, match="OOD 哈希与 trust artifact 不符"):
        probe_module.probe(
            model,
            frames,
            ood_path=ood,
            expected_model_sha256=_sha(model),
            expected_ood_sha256="0" * 64,
            root=tmp_path,
        )


def test_probe_uses_model_ood_byte_snapshots_after_original_replacement(tmp_path, monkeypatch):
    manifest, _ = _manifest(tmp_path)
    frames, _ = probe_module.load_frozen_frames([manifest], root=tmp_path)
    model = tmp_path / "uinet.pt"
    ood = tmp_path / "uinet_ood.npz"
    model.write_bytes(b"model")
    ood.write_bytes(b"ood")
    expected_model_hash = _sha(model)
    expected_ood_hash = _sha(ood)

    class ReplacingPredictor(FakePredictor):
        def __init__(self, cfg):
            model.write_bytes(b"replaced-model")
            ood.write_bytes(b"replaced-ood")
            super().__init__(cfg)

    monkeypatch.setattr(probe_module, "UiNetPredictor", ReplacingPredictor)

    report = probe_module.probe(
        model,
        frames,
        ood_path=ood,
        expected_model_sha256=expected_model_hash,
        expected_ood_sha256=expected_ood_hash,
        root=tmp_path,
    )

    assert report["model_sha256"] == expected_model_hash
    assert report["ood_sha256"] == expected_ood_hash
    assert report["model_info"]["artifact_snapshot_sha256"] == expected_model_hash
    assert report["model_info"]["ood_snapshot_sha256"] == expected_ood_hash
    assert _sha(model) != expected_model_hash
    assert _sha(ood) != expected_ood_hash


@pytest.mark.parametrize("rate,expected", [(0.5, 1), (1.0, 0)])
def test_main_threshold_gate(tmp_path, monkeypatch, rate, expected):
    out = tmp_path / "data/reports/objective_rounds/r/report.json"
    out.parent.mkdir(parents=True)
    monkeypatch.setattr(probe_module, "load_trust_context", lambda **kwargs: {
        "holdout": [],
        "model": "model.pt",
        "ood": "ood.npz",
        "expected_model_sha256": "m",
        "expected_ood_sha256": "o",
        "trust_sha256": "t",
        "trust_artifact": "data/reports/objective_rounds/r/trust.json",
        "round_id": "r",
        "ledger": "ledger.jsonl",
    })
    monkeypatch.setattr(probe_module, "load_frozen_frames", lambda paths, root, allowed_frames: ([], []))
    monkeypatch.setattr(probe_module, "probe", lambda *args, **kwargs: {
        "summary": {"known_match_rate": rate},
        "model_sha256": "m",
        "ood_sha256": "o",
    })
    monkeypatch.setattr(sys, "argv", [
        "evaluate_new_model_probe.py", "--root", str(tmp_path),
        "--ledger", "ledger.jsonl", "--round-id", "r", "--trust-artifact", "data/reports/objective_rounds/r/trust.json",
        "--manifest", "manifest.json", "--out", str(out), "--min-known-rate", "0.8",
    ])

    assert probe_module.main() == expected
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["gate_passed"] is (rate >= 0.8)


def test_main_rejects_output_outside_root(tmp_path, monkeypatch):
    outside = tmp_path.parent / "outside_probe.json"
    monkeypatch.setattr(probe_module, "load_trust_context", lambda **kwargs: {
        "holdout": [], "model": "model.pt", "ood": "ood.npz",
        "expected_model_sha256": "m", "expected_ood_sha256": "o",
        "trust_sha256": "t", "trust_artifact": "trust.json", "round_id": "r", "ledger": "ledger.jsonl",
    })
    monkeypatch.setattr(probe_module, "load_frozen_frames", lambda paths, root, allowed_frames: ([], []))
    monkeypatch.setattr(probe_module, "probe", lambda *args, **kwargs: {
        "summary": {"known_match_rate": 1.0}, "model_sha256": "m", "ood_sha256": "o",
    })
    monkeypatch.setattr(sys, "argv", [
        "evaluate_new_model_probe.py", "--root", str(tmp_path),
        "--ledger", "ledger.jsonl", "--round-id", "r", "--trust-artifact", "data/reports/objective_rounds/r/trust.json",
        "--manifest", "manifest.json", "--out", str(outside),
    ])

    assert probe_module.main() == 2
    assert not outside.exists()


def test_validate_output_rejects_trust_input_overwrite(tmp_path):
    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="拒绝覆盖信任输入"):
        probe_module._validate_output_path(
            tmp_path,
            trust,
            trust_artifact="data/reports/objective_rounds/r/trust.json",
            protected_paths=["data/reports/objective_rounds/r/trust.json"],
        )

    assert trust.read_text(encoding="utf-8") == "{}"


def test_validate_output_rejects_existing_non_probe_file(tmp_path):
    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")
    snapshot = trust.parent / "snapshot_manifest.json"
    snapshot.write_text(json.dumps({"schema_version": 1, "files": []}), encoding="utf-8")
    before = snapshot.read_bytes()

    with pytest.raises(ValueError, match="拒绝覆盖既有输出"):
        probe_module._validate_output_path(
            tmp_path,
            snapshot,
            trust_artifact="data/reports/objective_rounds/r/trust.json",
            protected_paths=[],
        )

    assert snapshot.read_bytes() == before


def test_validate_output_rejects_other_round_directory(tmp_path):
    with pytest.raises(ValueError, match="输出必须直接位于 trust artifact 所在轮次目录"):
        probe_module._validate_output_path(
            tmp_path,
            "data/reports/objective_rounds/other/report.json",
            trust_artifact="data/reports/objective_rounds/r/trust.json",
            protected_paths=[],
        )


def test_validate_output_rejects_nested_directory(tmp_path):
    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")
    nested = trust.parent / "nested"
    nested.mkdir()

    with pytest.raises(ValueError, match="输出必须直接位于"):
        probe_module._validate_output_path(
            tmp_path,
            nested / "report.json",
            trust_artifact="data/reports/objective_rounds/r/trust.json",
            protected_paths=[],
        )


def test_write_json_publishes_once_without_overwrite(tmp_path):
    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")
    target = probe_module._validate_output_path(
        tmp_path,
        trust.parent / "report.json",
        trust_artifact="data/reports/objective_rounds/r/trust.json",
        protected_paths=[],
    )

    probe_module._write_json(target, {"mode": "candidate_model_frozen_frame_probe", "value": 1})
    before = target.path.read_bytes()

    with pytest.raises(FileExistsError, match="拒绝覆盖既有输出"):
        probe_module._write_json(target, {"mode": "candidate_model_frozen_frame_probe", "value": 2})

    assert target.path.read_bytes() == before
    assert not list(trust.parent.glob("report.json.*.tmp"))


def test_write_json_rejects_replaced_parent_directory(tmp_path):
    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")
    target = probe_module._validate_output_path(
        tmp_path,
        trust.parent / "report.json",
        trust_artifact="data/reports/objective_rounds/r/trust.json",
        protected_paths=[],
    )
    original = trust.parent.with_name("original")
    trust.parent.rename(original)
    trust.parent.mkdir()

    with pytest.raises(ValueError, match="输出目录身份已变化|reparse point"):
        probe_module._write_json(target, {"mode": "candidate_model_frozen_frame_probe"})

    assert not target.path.exists()


@pytest.mark.skipif(probe_module.os.name != "nt", reason="Windows junction race regression")
def test_write_json_rejects_junction_replacement_race(tmp_path):
    import subprocess

    trust = tmp_path / "data/reports/objective_rounds/r/trust.json"
    trust.parent.mkdir(parents=True)
    trust.write_text("{}", encoding="utf-8")
    target = probe_module._validate_output_path(
        tmp_path,
        trust.parent / "report.json",
        trust_artifact="data/reports/objective_rounds/r/trust.json",
        protected_paths=[],
    )
    protected_dir = tmp_path / "data/reports/objective_rounds/protected"
    protected_dir.mkdir()
    protected = protected_dir / "report.json"
    protected.write_text('{"sentinel": true}\n', encoding="utf-8")
    before = protected.read_bytes()
    original = trust.parent.with_name("original")
    trust.parent.rename(original)
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(trust.parent), str(protected_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    try:
        with pytest.raises(ValueError, match="reparse point|输出目录身份已变化"):
            probe_module._write_json(target, {"mode": "candidate_model_frozen_frame_probe"})
        assert protected.read_bytes() == before
    finally:
        subprocess.run(["cmd", "/c", "rmdir", str(trust.parent)], capture_output=True, check=False)
        original.rename(trust.parent)
