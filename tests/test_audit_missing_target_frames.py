"""历史真实截图缺失目标候选审计测试。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from scripts import audit_missing_target_frames as audit


def write_image(path: Path, value: int = 20, size: tuple[int, int] = (1920, 1080)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = size
    image = np.full((height, width, 3), value, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return path


def test_discovery_excludes_annotations_crops_and_fixtures(tmp_path):
    before = write_image(tmp_path / "real" / "before.png")
    after = write_image(tmp_path / "real" / "after.png")
    write_image(tmp_path / "real" / "perception.png", 30)
    write_image(tmp_path / "real" / "region.png", 30, (640, 360))
    write_image(tmp_path / "real" / "crop.png", 30, (800, 450))
    write_image(tmp_path / "real" / "top_right.png", 30, (440, 160))
    write_image(tmp_path / "fixtures" / "before.png", 30)
    write_image(tmp_path / "mock" / "before.png", 30)

    paths = audit.discover_paths([tmp_path])

    assert set(paths) == {before, after}


def test_audit_deduplicates_and_classifies_strong_and_semantic_candidates(tmp_path):
    write_image(tmp_path / "real" / "before.png", 20)
    write_image(tmp_path / "real" / "after.png", 20)
    second = write_image(tmp_path / "real" / "capture.png", 40)

    def perceive(frame, assets_root, nn_device):
        if float(frame.logical.mean()) < 30:
            return {
                "screen_id": "main_menu", "primary": "main_menu", "known": True,
                "confidence": 0.91, "ocr": [{"text": "开始探索"}],
                "reason": "template and OCR agree", "sources": {"ocr": 0.9},
                "nn": {"known": True}, "templates": [], "wall_ms": 1.0,
            }
        return {
            "screen_id": "unknown", "primary": "unknown", "known": False,
            "confidence": 0.36, "ocr": [{"text": "邮件"}, {"text": "一键领取"}],
            "reason": "unknown", "sources": {"ocr": 0.8},
            "nn": {"known": False}, "templates": [], "wall_ms": 1.0,
        }

    report = audit.audit_frames(
        [tmp_path], labels=("main_menu", "mail"), perceive_fn=perceive,
    )

    assert report["files_seen"] == 3
    assert report["unique_frames_seen"] == 2
    assert report["duplicate_frames"] == 1
    assert report["frames_audited"] == 2
    assert len(report["frames"]) == 2
    assert report["counts"]["main_menu"]["strong"] == 1
    assert report["counts"]["mail"]["semantic_only"] == 1
    assert Path(report["candidates"]["main_menu"][0]["path"]).name in {"before.png", "after.png"}
    assert report["candidates"]["mail"][0]["path"] == str(second)
    assert report["gate"]["passed"] is False
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False


def test_invalid_frame_is_reported_without_aborting_other_frames(tmp_path):
    write_image(tmp_path / "real" / "before.png")
    corrupt = tmp_path / "real" / "capture.png"
    corrupt.write_bytes(b"not an image")

    report = audit.audit_frames(
        [tmp_path], labels=("login",),
        perceive_fn=lambda frame, assets_root, device: {
            "screen_id": "login", "known": True, "confidence": 0.8,
            "ocr": [{"text": "开始游戏"}],
        },
    )

    assert report["frames_audited"] == 1
    assert len(report["invalid_frames"]) == 1
    assert report["invalid_frames"][0]["error_type"] == "ValueError"
    assert report["counts"]["login"]["strong"] == 1


def test_reuse_engine_flag_is_parsed():
    args = audit.parse_args([
        "--root", "unused",
        "--out", "unused.json",
        "--reuse-engine",
    ])

    assert args.reuse_engine is True


@pytest.mark.parametrize("arguments", [
    ["--root", "unused", "--out", "unused.json", "--max-frames", "0"],
    ["--root", "unused", "--out", "unused.json", "--min-confidence", "1.1"],
    ["--root", "unused", "--out", "unused.json", "--label", "world"],
])
def test_invalid_arguments_are_rejected(arguments):
    with pytest.raises(SystemExit):
        audit.parse_args(arguments)


def test_cli_writes_report_and_prints_summary(tmp_path, monkeypatch, capsys):
    write_image(tmp_path / "real" / "before.png")
    output = tmp_path / "audit.json"
    monkeypatch.setattr(audit, "run_real_perception", lambda *args: {
        "screen_id": "unknown", "known": False, "confidence": 0.3, "ocr": [],
    })

    code = audit.main([
        "--root", str(tmp_path / "real"),
        "--out", str(output),
        "--label", "mail",
    ])

    saved = json.loads(output.read_text(encoding="utf-8"))
    summary = json.loads(capsys.readouterr().out)
    assert code == 0
    assert saved["frames_audited"] == 1
    assert saved["counts"]["mail"]["rejected"] == 1
    assert summary["candidate_counts"] == {"mail": 0}
    assert summary["input_controller_created"] is False


def test_cli_reuse_engine_constructs_runner_once(tmp_path, monkeypatch, capsys):
    write_image(tmp_path / "real" / "before.png")
    output = tmp_path / "audit.json"
    class Runner:
        def __init__(self):
            self.calls = 0

        def perceive(self, frame):
            self.calls += 1
            return {
                "screen_id": "unknown", "known": False, "confidence": 0.3, "ocr": [],
            }

    runner = Runner()
    runner_type = Mock(return_value=runner)
    monkeypatch.setattr(audit, "RealPerceptionRunner", runner_type)

    code = audit.main([
        "--root", str(tmp_path / "real"),
        "--out", str(output),
        "--label", "mail",
        "--reuse-engine",
    ])

    saved = json.loads(output.read_text(encoding="utf-8"))
    summary = json.loads(capsys.readouterr().out)
    assert code == 0
    assert saved["reuse_engine"] is True
    assert summary["reuse_engine"] is True
    assert runner_type.call_count == 1
    assert runner.calls == 1
