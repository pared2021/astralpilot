from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from scripts import audit_real_corpus


def _write_png(path: Path, color: tuple[int, int, int]) -> None:
    image = np.full((1080, 1920, 3), color, dtype=np.uint8)
    assert cv2.imwrite(str(path), image)


def _perception(primary: str, known: bool = True) -> dict:
    return {
        "primary": primary,
        "known": known,
        "confidence": 0.9,
        "sources": ["test"],
        "templates": [],
        "nn": None,
        "wall_ms": 1.0,
    }


def test_duplicate_battle_frames_fail_non_battle_gate(tmp_path, monkeypatch) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    _write_png(first, (10, 20, 30))
    _write_png(second, (10, 20, 30))
    calls = []

    def fake(frame, assets_root, nn_device):
        calls.append((frame.source, assets_root, nn_device))
        return _perception("battle")

    monkeypatch.setattr(audit_real_corpus, "run_real_perception", fake)

    report = audit_real_corpus.audit_corpus([first, second], min_non_battle=1)

    assert report["files_seen"] == 2
    assert report["unique_frames"] == 1
    assert report["duplicate_frames"] == 1
    assert report["counts"] == {"battle": 1, "non_battle_candidate": 0, "unknown": 0}
    assert report["gate"]["passed"] is False
    assert len(calls) == 1
    assert report["input_controller_created"] is False
    assert report["game_window_connected"] is False


def test_unique_frames_are_partitioned_and_gate_passes(tmp_path, monkeypatch) -> None:
    battle = tmp_path / "battle.png"
    world = tmp_path / "world.png"
    unknown = tmp_path / "unknown.png"
    _write_png(battle, (0, 0, 0))
    _write_png(world, (0, 0, 255))
    _write_png(unknown, (255, 0, 0))

    def fake(frame, assets_root, nn_device):
        if "battle" in frame.source:
            return _perception("battle")
        if "world" in frame.source:
            return _perception("world")
        return _perception("unknown", known=False)

    monkeypatch.setattr(audit_real_corpus, "run_real_perception", fake)

    report = audit_real_corpus.audit_corpus([battle, world, unknown], min_non_battle=1)

    assert report["counts"] == {"battle": 1, "non_battle_candidate": 1, "unknown": 1}
    assert report["gate"]["passed"] is True
    assert report["invalid_frames"] == []


def test_invalid_aspect_ratio_is_reported_and_fails_gate(tmp_path, monkeypatch) -> None:
    invalid = tmp_path / "invalid.png"
    image = np.zeros((768, 1024, 3), dtype=np.uint8)
    assert cv2.imwrite(str(invalid), image)

    def unexpected(*args):
        raise AssertionError("无效帧不应进入感知")

    monkeypatch.setattr(audit_real_corpus, "run_real_perception", unexpected)

    report = audit_real_corpus.audit_corpus([invalid], min_non_battle=0)

    assert report["unique_frames"] == 1
    assert report["counts"] == {"battle": 0, "non_battle_candidate": 0, "unknown": 0}
    assert len(report["invalid_frames"]) == 1
    assert report["gate"]["passed"] is False
