"""只读任务观察真实帧导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_real_observation_frame as importer


def make_observation(root: Path):
    frames = root / "frames"
    frames.mkdir(parents=True)
    image = frames / "frame_001.png"
    assert cv2.imwrite(str(image), np.full((1080, 1920, 3), 60, dtype=np.uint8))
    report = {
        "mode": "read_only_task_observer",
        "capture_source": "real_window",
        "real_game_connected": True,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "window": {"title": "崩坏：星穹铁道"},
        "frames": [{
            "path": str(image.resolve()),
            "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
            "screen_id": "light_cone_detail",
            "known": True,
            "confidence": 0.7381,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }],
    }
    report_path = root / "observation.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return image, report_path, report


def import_frame(tmp_path, report_path, *, label="light_cone_detail"):
    return importer.import_observation_frame(
        report_path,
        attempt=1,
        label=label,
        corpus_dir=tmp_path / "corpus",
        jsonl_path=tmp_path / "labels.jsonl",
        dataset_dir=tmp_path / "dataset",
        out_report_path=tmp_path / "import_report.json",
    )


def test_import_observation_frame_publishes_verified_real_sample(tmp_path):
    image, report_path, _ = make_observation(tmp_path)

    result = import_frame(tmp_path, report_path)

    assert result["capture"]["label"] == "light_cone_detail"
    assert result["capture"]["source_kind"] == "window_capture"
    assert result["dataset"]["imported"] == 1
    assert result["dataset"]["dataset_check"]["loadable"] is True
    assert result["coverage_scope"] == "extended_real_corpus"
    record = json.loads((tmp_path / "labels.jsonl").read_text(encoding="utf-8"))
    assert record["teacher"] == "verified_read_only_observation"
    assert record["meta"]["fixture"] is False
    assert record["meta"]["source_sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert record["meta"]["source_report_sha256"] == hashlib.sha256(report_path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("field", "value", "message"), [
    ("mode", "fixture_sequence", "read_only_task_observer"),
    ("capture_source", "fixture_sequence", "真实窗口"),
    ("real_game_connected", False, "真实窗口"),
    ("input_controller_created", True, "输入行为"),
    ("keyboard_mouse_input_sent", True, "输入行为"),
])
def test_invalid_observation_report_is_rejected(tmp_path, field, value, message):
    _, report_path, report = make_observation(tmp_path)
    report[field] = value
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        import_frame(tmp_path, report_path)

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_label_must_match_known_observation_screen(tmp_path):
    _, report_path, _ = make_observation(tmp_path)

    with pytest.raises(ValueError, match="标签不一致"):
        import_frame(tmp_path, report_path, label="main_menu")


def test_unknown_observation_frame_is_rejected(tmp_path):
    _, report_path, report = make_observation(tmp_path)
    report["frames"][0]["known"] = False
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="known=true"):
        import_frame(tmp_path, report_path)


def test_frame_hash_mismatch_is_rejected_before_publishing(tmp_path):
    image, report_path, _ = make_observation(tmp_path)
    image.write_bytes(image.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="SHA-256"):
        import_frame(tmp_path, report_path)

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "labels.jsonl").exists()
    assert not (tmp_path / "dataset").exists()
