"""有界只读目标捕获报告导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from scripts import capture_real_frame
from scripts import import_target_capture_report as importer


def make_target_report(
    root: Path,
    *,
    captured: bool = True,
    label: str = "mail",
    wrong_size: bool = False,
) -> tuple[Path, Path]:
    target = root / "target"
    attempt_dir = target / "attempt_01"
    attempt_dir.mkdir(parents=True)
    height, width = (768, 1365) if wrong_size else (1080, 1920)
    image = np.full((height, width, 3), 48, dtype=np.uint8)
    capture = capture_real_frame.save_capture(
        image=image,
        out_dir=target / "corpus",
        label=label,
        source_kind="window_capture",
        source_path=attempt_dir / "frame.png",
        backend="test",
        window_title="崩坏：星穹铁道",
    )
    capture_path = Path(capture["path"])
    data = capture_path.read_bytes()
    attempt_path = attempt_dir / "frame.png"
    attempt_path.write_bytes(data)
    report = {
        "schema_version": 1,
        "mode": "read_only_target_capture",
        "target_label": label,
        "target_labels": [label],
        "max_attempts": 1,
        "interval_seconds": 0.0,
        "background": True,
        "min_confidence": 0.45,
        "custom_keywords": [],
        "attempts": [{
            "attempt": 1,
            "path": str(attempt_path),
            "sha256": hashlib.sha256(data).hexdigest(),
            "width": width,
            "height": height,
            "screen_id": label,
            "primary": label,
            "known": True,
            "confidence": 0.93,
            "ocr_texts": ["邮件", "领取"],
            "semantic_match": True,
            "semantic_matches": {label: True},
            "matched_target": label,
            "matched_keywords": ["邮件"],
            "elapsed_ms": 1.0,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }],
        "captured": captured,
        "stop_reason": "target_observed" if captured else "attempt_limit",
        "window": {
            "title": "崩坏：星穹铁道",
            "class_name": "StarRail",
            "client_size": [width, height],
            "hwnd": 123,
        },
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "report_path": str(target / "target_capture_report.json"),
    }
    if captured:
        report["capture"] = capture
    report_path = target / "target_capture_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return capture_path, report_path


def import_report(root: Path, report_path: Path, *, label: str = "mail"):
    return importer.import_target_capture_report(
        report_path,
        label=label,
        corpus_dir=root / "imported_corpus",
        jsonl_path=root / "mail.jsonl",
        dataset_dir=root / "dataset",
        out_report_path=root / "import_report.json",
    )


def test_success_publishes_corpus_jsonl_and_dataset(tmp_path):
    _, report_path = make_target_report(tmp_path)

    result = import_report(tmp_path, report_path)

    assert result["capture"]["label"] == "mail"
    assert result["capture"]["source_kind"] == "window_capture"
    assert result["matched_attempt"]["matched_keywords"] == ["邮件"]
    assert result["dataset"]["imported"] == 1
    assert result["dataset"]["dataset_check"]["loadable"] is True
    assert result["input_controller_created"] is False
    manifest = json.loads((tmp_path / "imported_corpus" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["source_kind"] == "window_capture"
    record = json.loads((tmp_path / "mail.jsonl").read_text(encoding="utf-8"))
    assert record["labels"] == ["mail"]
    assert record["meta"]["fixture"] is False
    assert record["meta"]["matched_attempt"]["semantic_match"] is True
    assert record["meta"]["source_report_sha256"] == hashlib.sha256(report_path.read_bytes()).hexdigest()


def test_uncaptured_report_is_rejected_without_publishing(tmp_path):
    _, report_path = make_target_report(tmp_path, captured=False)

    with pytest.raises(ValueError, match="captured=true"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_input_behavior_is_rejected_before_publishing(tmp_path):
    _, report_path = make_target_report(tmp_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["keyboard_mouse_input_sent"] = True
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="输入行为"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()


def test_label_must_match_capture_and_targets(tmp_path):
    _, report_path = make_target_report(tmp_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["target_labels"] = ["mail", "daily_training"]
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="capture.label"):
        import_report(tmp_path, report_path, label="daily_training")

    assert not (tmp_path / "imported_corpus").exists()


def test_capture_hash_mismatch_is_rejected(tmp_path):
    capture_path, report_path = make_target_report(tmp_path)
    capture_path.write_bytes(capture_path.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="SHA-256 与报告不一致"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()


def test_manifest_label_mismatch_is_rejected(tmp_path):
    _, report_path = make_target_report(tmp_path)
    manifest_path = report_path.parent / "corpus" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["frames"][0]["label"] = "daily_training"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="manifest 标签或来源类型不一致"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()


def test_semantic_evidence_is_required(tmp_path):
    _, report_path = make_target_report(tmp_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["attempts"][0]["semantic_match"] = False
    report["attempts"][0]["matched_keywords"] = []
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="语义命中"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()


def test_non_16_9_capture_is_rejected_without_dataset(tmp_path):
    _, report_path = make_target_report(tmp_path, wrong_size=True)

    with pytest.raises(ValueError, match="16:9"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_cli_returns_one_for_rejected_report(tmp_path, capsys):
    _, report_path = make_target_report(tmp_path, captured=False)

    code = importer.main([
        "--source-report", str(report_path),
        "--label", "mail",
        "--corpus-dir", str(tmp_path / "cli_corpus"),
        "--jsonl", str(tmp_path / "cli.jsonl"),
        "--dataset-dir", str(tmp_path / "cli_dataset"),
        "--out-report", str(tmp_path / "cli_report.json"),
    ])

    assert code == 1
    assert "captured=true" in capsys.readouterr().err
    assert not (tmp_path / "cli_corpus").exists()


def test_nonempty_dataset_is_rejected_before_any_publication(tmp_path):
    _, report_path = make_target_report(tmp_path)
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError, match="输出目录必须不存在或为空"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()
    assert (dataset / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_dataset_failure_restores_existing_corpus_jsonl_and_report(tmp_path, monkeypatch):
    capture_path, report_path = make_target_report(tmp_path)
    corpus = tmp_path / "imported_corpus"
    existing = capture_real_frame.save_capture(
        image=np.full((1080, 1920, 3), 80, dtype=np.uint8),
        out_dir=corpus,
        label="world",
        source_kind="window_capture",
        source_path=capture_path,
        window_title="崩坏：星穹铁道",
    )
    manifest_path = corpus / "manifest.json"
    manifest_before = manifest_path.read_bytes()
    jsonl = tmp_path / "mail.jsonl"
    jsonl.write_bytes(b"old-jsonl\n")
    out_report = tmp_path / "import_report.json"
    out_report.write_bytes(b"old-report\n")
    monkeypatch.setattr(
        importer,
        "import_labels_jsonl",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("dataset failed")),
    )

    with pytest.raises(RuntimeError, match="dataset failed"):
        import_report(tmp_path, report_path)

    assert manifest_path.read_bytes() == manifest_before
    assert Path(existing["path"]).is_file()
    assert len(json.loads(manifest_path.read_text(encoding="utf-8"))["frames"]) == 1
    assert jsonl.read_bytes() == b"old-jsonl\n"
    assert out_report.read_bytes() == b"old-report\n"
    assert not (tmp_path / "dataset").exists()


def test_dataset_failure_removes_new_publication_paths(tmp_path, monkeypatch):
    _, report_path = make_target_report(tmp_path)
    monkeypatch.setattr(
        importer,
        "import_labels_jsonl",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("dataset failed")),
    )

    with pytest.raises(RuntimeError, match="dataset failed"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()
    assert not (tmp_path / "dataset").exists()
    assert not (tmp_path / "import_report.json").exists()


def test_out_report_failure_rolls_back_dataset_corpus_and_jsonl(tmp_path, monkeypatch):
    _, report_path = make_target_report(tmp_path)

    def fail_report(*args, **kwargs):
        raise OSError("report failed")

    monkeypatch.setattr(importer, "_atomic_json", fail_report)

    with pytest.raises(OSError, match="report failed"):
        import_report(tmp_path, report_path)

    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()
    assert not (tmp_path / "dataset").exists()
    assert not (tmp_path / "import_report.json").exists()


def test_duplicate_corpus_capture_is_not_deleted_on_failure(tmp_path, monkeypatch):
    capture_path, report_path = make_target_report(tmp_path)
    corpus = tmp_path / "imported_corpus"
    existing = capture_real_frame.save_capture(
        image=capture_real_frame.read_image(capture_path),
        out_dir=corpus,
        label="mail",
        source_kind="window_capture",
        source_path=capture_path,
        window_title="崩坏：星穹铁道",
    )
    manifest_path = corpus / "manifest.json"
    manifest_before = manifest_path.read_bytes()
    monkeypatch.setattr(
        importer,
        "import_labels_jsonl",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("dataset failed")),
    )

    with pytest.raises(RuntimeError, match="dataset failed"):
        import_report(tmp_path, report_path)

    assert Path(existing["path"]).is_file()
    assert manifest_path.read_bytes() == manifest_before
    assert not (tmp_path / "mail.jsonl").exists()


def test_empty_dataset_directory_is_restored_after_failure(tmp_path, monkeypatch):
    _, report_path = make_target_report(tmp_path)
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    monkeypatch.setattr(
        importer,
        "import_labels_jsonl",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("dataset failed")),
    )

    with pytest.raises(RuntimeError, match="dataset failed"):
        import_report(tmp_path, report_path)

    assert dataset.is_dir()
    assert not any(dataset.iterdir())
    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()


def preflight(root: Path, report_path: Path, *, label: str = "mail", **overrides):
    paths = {
        "corpus_dir": root / "imported_corpus",
        "jsonl_path": root / "mail.jsonl",
        "dataset_dir": root / "dataset",
        "out_report_path": root / "import_report.json",
    }
    paths.update(overrides)
    return importer.preflight_target_import(report_path, label=label, **paths)


def test_preflight_passes_without_writing_any_publication(tmp_path):
    _, report_path = make_target_report(tmp_path)

    result = preflight(tmp_path, report_path)

    assert result["passed"] is True
    assert result["errors"] == []
    assert result["corpus"]["would_write_capture"] is True
    assert result["dataset"]["ready"] is True
    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()
    assert not (tmp_path / "dataset").exists()
    assert not (tmp_path / "import_report.json").exists()


def test_preflight_rejects_nonempty_dataset_without_writing(tmp_path):
    _, report_path = make_target_report(tmp_path)
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "keep.txt").write_text("keep", encoding="utf-8")

    result = preflight(tmp_path, report_path)

    assert result["passed"] is False
    assert result["dataset"]["ready"] is False
    assert any("输出目录必须不存在或为空" in error for error in result["errors"])
    assert not (tmp_path / "imported_corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()


def test_preflight_detects_same_duplicate_capture(tmp_path):
    capture_path, report_path = make_target_report(tmp_path)
    capture_real_frame.save_capture(
        image=capture_real_frame.read_image(capture_path),
        out_dir=tmp_path / "imported_corpus",
        label="mail",
        source_kind="window_capture",
        source_path=capture_path,
        window_title="崩坏：星穹铁道",
    )

    result = preflight(tmp_path, report_path)

    assert result["passed"] is True
    assert result["corpus"]["duplicate_capture"] is True
    assert result["corpus"]["would_write_capture"] is False


def test_preflight_rejects_duplicate_hash_with_different_label(tmp_path):
    capture_path, report_path = make_target_report(tmp_path)
    capture_real_frame.save_capture(
        image=capture_real_frame.read_image(capture_path),
        out_dir=tmp_path / "imported_corpus",
        label="world",
        source_kind="window_capture",
        source_path=capture_path,
        window_title="崩坏：星穹铁道",
    )

    result = preflight(tmp_path, report_path)

    assert result["passed"] is False
    assert any("标签或来源不同" in error for error in result["errors"])


def test_preflight_rejects_uncaptured_report(tmp_path):
    _, report_path = make_target_report(tmp_path, captured=False)

    result = preflight(tmp_path, report_path)

    assert result["passed"] is False
    assert any("captured=true" in error for error in result["errors"])
    assert not (tmp_path / "imported_corpus").exists()


def test_preflight_rejects_publish_path_collision(tmp_path):
    _, report_path = make_target_report(tmp_path)

    result = preflight(
        tmp_path,
        report_path,
        dataset_dir=tmp_path / "mail.jsonl",
    )

    assert result["passed"] is False
    assert any("路径必须互不相同" in error for error in result["errors"])


def test_cli_preflight_only_returns_zero_without_publication(tmp_path, capsys):
    _, report_path = make_target_report(tmp_path)

    code = importer.main([
        "--source-report", str(report_path),
        "--label", "mail",
        "--corpus-dir", str(tmp_path / "cli_corpus"),
        "--jsonl", str(tmp_path / "cli.jsonl"),
        "--dataset-dir", str(tmp_path / "cli_dataset"),
        "--out-report", str(tmp_path / "cli_report.json"),
        "--preflight-only",
    ])

    assert code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["passed"] is True
    assert not (tmp_path / "cli_corpus").exists()
    assert not (tmp_path / "cli.jsonl").exists()
    assert not (tmp_path / "cli_dataset").exists()
    assert not (tmp_path / "cli_report.json").exists()
