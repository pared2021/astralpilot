"""可复用感知引擎对照测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from scripts import benchmark_reusable_perception as benchmark


def write_image(path: Path, value: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((1080, 1920, 3), value, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return path


def result(confidence: float = 0.4):
    return {
        "primary": "unknown", "screen_id": "unknown", "known": False,
        "confidence": confidence, "reason": "unknown", "sources": {},
        "candidates": [], "ocr": [],
    }


def test_benchmark_reuses_runner_and_matches_outputs(tmp_path):
    write_image(tmp_path / "real" / "before.png", 10)
    write_image(tmp_path / "real" / "capture.png", 20)
    baseline = Mock(side_effect=lambda frame, assets, device: result())
    runner = Mock()
    runner.perceive.side_effect = lambda frame: result()
    runner_type = Mock(return_value=runner)

    report = benchmark.benchmark(
        [tmp_path], max_frames=2, baseline_fn=baseline, runner_type=runner_type,
    )

    assert report["frames_compared"] == 2
    assert report["mismatch_count"] == 0
    assert report["passed"] is True
    assert baseline.call_count == 2
    assert runner_type.call_count == 1
    assert runner.perceive.call_count == 2
    assert report["speedup_ratio"] > 0


def test_benchmark_reports_output_mismatch(tmp_path):
    write_image(tmp_path / "real" / "before.png", 10)
    runner = Mock()
    runner.perceive.return_value = result(0.8)

    report = benchmark.benchmark(
        [tmp_path], max_frames=1,
        baseline_fn=lambda frame, assets, device: result(0.4),
        runner_type=Mock(return_value=runner),
    )

    assert report["passed"] is False
    assert report["mismatch_count"] == 1
    assert report["mismatches"][0]["field"] == "confidence"


def test_cli_writes_benchmark_report(tmp_path, monkeypatch, capsys):
    write_image(tmp_path / "real" / "before.png", 10)
    output = tmp_path / "benchmark.json"
    monkeypatch.setattr(benchmark, "benchmark", lambda *args, **kwargs: {
        "frames_compared": 1, "baseline_wall_ms": 10.0, "reused_wall_ms": 5.0,
        "speedup_ratio": 2.0, "wall_reduction_percent": 50.0, "mismatch_count": 0,
        "passed": True, "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    })

    code = benchmark.main([
        "--root", str(tmp_path / "real"),
        "--out", str(output),
        "--max-frames", "1",
    ])

    assert code == 0
    assert json.loads(output.read_text(encoding="utf-8"))["passed"] is True
    assert json.loads(capsys.readouterr().out)["frames_compared"] == 1


@pytest.mark.parametrize("value", ["0", "-1"])
def test_invalid_max_frames_is_rejected(value):
    with pytest.raises(SystemExit):
        benchmark.parse_args(["--root", "unused", "--out", "unused.json", "--max-frames", value])
