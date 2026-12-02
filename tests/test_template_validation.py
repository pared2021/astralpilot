import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from astralpilot.core.types import Rect
from scripts import capture_templates, verify_template_set


def _write_png(path: Path, image: np.ndarray) -> None:
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    encoded.tofile(str(path))


def _fixture(tmp_path):
    root = tmp_path / "templates"
    rng = np.random.default_rng(23)
    template = rng.integers(0, 256, (55, 150, 3), dtype=np.uint8)
    region = Rect(680, 0, 150, 55)
    positive = np.zeros((1080, 1920, 3), np.uint8)
    positive[0:55, 680:830] = template
    negative = rng.integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    positive_path = tmp_path / "positive.png"
    negative_path = tmp_path / "negative.png"
    _write_png(positive_path, positive)
    _write_png(negative_path, negative)
    capture_templates.save_template(
        positive, region, root, "battle", "wave_counter", "战斗波次", "3-5 18%", 0.9, kind="text"
    )
    manifest = {
        "template_id": "real/battle/wave_counter",
        "assets_root": str(root),
        "source": "unit-test",
        "positive": [str(positive_path)],
        "negative": [{"path": str(negative_path), "screen_id": "main_menu"}],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path, manifest, positive, negative


def test_validation_reports_positive_recall_and_negative_fpr(tmp_path):
    manifest_path, _, _, _ = _fixture(tmp_path)
    report = verify_template_set.run_validation(manifest_path)
    assert report["positive"]["rate"] == 1.0
    assert report["negative"]["rate"] == 0.0
    assert report["negative_by_screen"]["main_menu"]["n"] == 1
    assert report["gates"]["passed"] is True
    assert report["game_window_connected"] is False
    assert report["input_controller_created"] is False
    assert all(len(row["sha256"]) == 64 for row in report["results"])


def test_validation_fails_gate_when_negative_contains_template(tmp_path):
    manifest_path, manifest, positive, _ = _fixture(tmp_path)
    negative_path = tmp_path / "false_positive.png"
    _write_png(negative_path, positive)
    manifest["negative"] = [{"path": str(negative_path), "screen_id": "main_menu"}]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = verify_template_set.run_validation(manifest_path)
    assert report["negative"]["rate"] == 1.0
    assert report["gates"]["passed"] is False


def test_validation_rejects_empty_negative_set(tmp_path):
    manifest_path, manifest, _, _ = _fixture(tmp_path)
    manifest["negative"] = []
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="negative 必须是非空列表"):
        verify_template_set.run_validation(manifest_path)


def test_validation_rejects_sample_in_both_sets(tmp_path):
    manifest_path, manifest, _, _ = _fixture(tmp_path)
    manifest["negative"] = manifest["positive"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="不能同时出现"):
        verify_template_set.run_validation(manifest_path)


def test_cli_writes_report_without_window_or_input(tmp_path, monkeypatch):
    manifest_path, _, _, _ = _fixture(tmp_path)
    capture = Mock(side_effect=AssertionError("must not capture game"))
    controller = Mock(side_effect=AssertionError("must not create input controller"))
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", capture)
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    output = tmp_path / "report.json"
    assert verify_template_set.main([
        "--manifest", str(manifest_path), "--out", str(output),
    ]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["gates"]["passed"] is True
    capture.assert_not_called()
    controller.assert_not_called()


def test_validation_rejects_non_widescreen_frame(tmp_path):
    manifest_path, manifest, _, _ = _fixture(tmp_path)
    path = tmp_path / "square.png"
    _write_png(path, np.zeros((1000, 1000, 3), np.uint8))
    manifest["positive"] = [str(path)]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="16:9"):
        verify_template_set.run_validation(manifest_path)
