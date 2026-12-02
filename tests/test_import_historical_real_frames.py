from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts.import_historical_real_frames import import_historical_real_frames


def _png(color: tuple[int, int, int]) -> bytes:
    image = np.zeros((180, 320, 3), dtype=np.uint8)
    image[:] = color
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def _source(tmp_path: Path, *, title: str = "崩坏：星穹铁道") -> tuple[Path, Path, dict[str, str]]:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    first = _png((10, 20, 30))
    second = _png((40, 50, 60))
    (source_dir / "frame_00.png").write_bytes(first)
    (source_dir / "frame_01.png").write_bytes(second)
    report = {
        "mode": "login_input_barrier_diagnosis",
        "generated_at": "2026-11-29T15:53:58.716585+00:00",
        "real_game_connected": True,
        "game_window": {
            "title": title,
            "version": "CNPRODWin4.7.0",
            "rect": [0, 0, 1920, 1080],
            "class": "UnityWndClass",
        },
        "scene": "login",
        "input_controller_created": True,
        "keyboard_mouse_input_sent": True,
        "synthetic_input_blocked_at_login": True,
        "safety_decision": "stop synthetic input",
        "frame_evidence": ["frame_00.png", "frame_01.png"],
    }
    report_path = tmp_path / "source_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    hash_report = {
        "before": {"path": "frame_00.png", "sha256": hashlib.sha256(first).hexdigest()},
        "after": {"path": "frame_01.png", "sha256": hashlib.sha256(second).hexdigest()},
    }
    (source_dir / "enter_game_report.json").write_text(json.dumps(hash_report), encoding="utf-8")
    return report_path, source_dir, {"frame_00.png": first, "frame_01.png": second}


def _run(tmp_path: Path, report_path: Path, source_dir: Path, **overrides):
    kwargs = {
        "source_report": report_path,
        "source_dir": source_dir,
        "out_dir": tmp_path / "corpus",
        "out_report": tmp_path / "import_report.json",
        "label": "login",
        "session_label": "login_live_20261129",
        "expected_window_title": "崩坏：星穹铁道",
        "expected_game_version": "CNPRODWin4.7.0",
    }
    kwargs.update(overrides)
    return import_historical_real_frames(**kwargs)


def test_import_copies_bytes_and_records_provenance(tmp_path: Path) -> None:
    report_path, source_dir, frames = _source(tmp_path)
    result = _run(tmp_path, report_path, source_dir)
    manifest = json.loads((tmp_path / "corpus/manifest.json").read_text(encoding="utf-8"))

    assert result["status"] == "imported"
    assert result["frames_imported"] == 2
    assert result["frames_with_recorded_source_hash"] == 2
    assert manifest["session_label"] == "login_live_20261129"
    assert manifest["historical_input_evidence"]["keyboard_mouse_input_sent"] is True
    assert manifest["input_controller_created"] is False
    assert manifest["keyboard_mouse_input_sent"] is False
    assert manifest["game_window_connected"] is False
    for record in manifest["frames"]:
        copied = tmp_path / "corpus" / record["path"]
        assert copied.read_bytes() == frames[record["path"]]
        assert record["sha256"] == hashlib.sha256(copied.read_bytes()).hexdigest()
        assert record["data_type"] == "real"
        assert record["upload_allowed"] is False
        assert record["source_hash_recorded"] is True
        assert isinstance(record["perceptual_hash"], int)


def test_rejects_wrong_window_title(tmp_path: Path) -> None:
    report_path, source_dir, _ = _source(tmp_path, title="Other Game")
    with pytest.raises(ValueError, match="窗口标题"):
        _run(tmp_path, report_path, source_dir)
    assert not (tmp_path / "corpus").exists()


def test_rejects_path_traversal(tmp_path: Path) -> None:
    report_path, source_dir, _ = _source(tmp_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["frame_evidence"] = ["../outside.png"]
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="文件名非法"):
        _run(tmp_path, report_path, source_dir)


def test_rejects_recorded_hash_mismatch(tmp_path: Path) -> None:
    report_path, source_dir, _ = _source(tmp_path)
    hash_report_path = source_dir / "enter_game_report.json"
    hash_report = json.loads(hash_report_path.read_text(encoding="utf-8"))
    hash_report["before"]["sha256"] = "0" * 64
    hash_report_path.write_text(json.dumps(hash_report), encoding="utf-8")
    with pytest.raises(ValueError, match="哈希不一致"):
        _run(tmp_path, report_path, source_dir)
    assert not (tmp_path / "corpus").exists()


def test_rejects_non_empty_output(tmp_path: Path) -> None:
    report_path, source_dir, _ = _source(tmp_path)
    output = tmp_path / "corpus"
    output.mkdir()
    (output / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError, match="输出目录非空"):
        _run(tmp_path, report_path, source_dir)
    assert (output / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_rejects_report_inside_source_dir(tmp_path: Path) -> None:
    report_path, source_dir, _ = _source(tmp_path)
    with pytest.raises(ValueError, match="导入报告不能写入来源目录"):
        _run(tmp_path, report_path, source_dir, out_report=source_dir / "new_report.json")


def test_rejects_report_frame_path_collision(tmp_path: Path) -> None:
    report_path, source_dir, frames = _source(tmp_path)
    collision = tmp_path / "corpus" / "frame_00.png"
    with pytest.raises(ValueError, match="导入报告路径不能覆盖 corpus 帧"):
        _run(tmp_path, report_path, source_dir, out_report=collision)
    assert not (tmp_path / "corpus").exists()
    assert (source_dir / "frame_00.png").read_bytes() == frames["frame_00.png"]
