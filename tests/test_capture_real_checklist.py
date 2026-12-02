from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from scripts import capture_real_checklist, capture_real_frame

ROOT = Path(__file__).resolve().parents[1]


def _write_checklist(path: Path, labels: list[str]) -> None:
    path.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": label, "note": f"画面 {label}"} for label in labels],
    }, ensure_ascii=False), encoding="utf-8")


def _write_image(path: Path, value: int) -> None:
    image = np.full((1080, 1920, 3), value, dtype=np.uint8)
    assert cv2.imwrite(str(path), image)


def test_default_checklist_contains_eight_non_battle_screens() -> None:
    screens = capture_real_checklist.load_checklist(ROOT / "assets/real_capture_checklist.example.json")
    assert [item["label"] for item in screens] == [
        "login", "main_menu", "world", "map", "daily_training", "daily_reward", "mail", "sign_in",
    ]


def test_checklist_rejects_duplicate_labels(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["world", "world"])
    with pytest.raises(ValueError, match="重复"):
        capture_real_checklist.load_checklist(checklist)


def test_offline_checklist_captures_all_and_writes_manifest(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    images = tmp_path / "images"
    images.mkdir()
    _write_checklist(checklist, ["login", "world", "mail"])
    for index, label in enumerate(("login", "world", "mail"), start=10):
        _write_image(images / f"{label}.png", index)
    out = tmp_path / "corpus"

    report = capture_real_checklist.run_checklist(checklist, out, image_dir=images)

    assert report["total"] == 3
    assert report["captured"] == 3
    assert report["duplicates"] == 0
    assert report["errors"] == 0
    assert [item["status"] for item in report["results"]] == ["captured"] * 3
    assert all(item["source_kind"] == "fixture" for item in report["results"])
    manifest = capture_real_frame.load_manifest(out / "manifest.json")
    assert len(manifest["frames"]) == 3
    assert report["game_window_connected"] is False
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False


def test_checklist_records_missing_image_and_continues(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    images = tmp_path / "images"
    images.mkdir()
    _write_checklist(checklist, ["login", "world", "mail"])
    _write_image(images / "login.png", 10)
    _write_image(images / "mail.png", 30)
    out = tmp_path / "corpus"

    report = capture_real_checklist.run_checklist(checklist, out, image_dir=images)

    assert report["captured"] == 2
    assert report["errors"] == 1
    assert [item["status"] for item in report["results"]] == ["captured", "error", "captured"]
    assert "world.png" in report["results"][1]["error"]
    assert len(capture_real_frame.load_manifest(out / "manifest.json")["frames"]) == 2


def test_duplicate_frames_are_reported_without_extra_file(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    images = tmp_path / "images"
    images.mkdir()
    _write_checklist(checklist, ["login", "main_menu"])
    _write_image(images / "login.png", 20)
    _write_image(images / "main_menu.png", 20)
    out = tmp_path / "corpus"

    report = capture_real_checklist.run_checklist(checklist, out, image_dir=images)

    assert report["captured"] == 1
    assert report["duplicates"] == 1
    assert report["errors"] == 0
    assert report["results"][0]["path"] == report["results"][1]["path"]
    assert len(list(out.glob("*.png"))) == 1


def test_live_checklist_prompts_and_uses_capture_without_controller(tmp_path, monkeypatch) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["world", "map"])
    prompts: list[str] = []

    def capture_fn(**kwargs):
        image = np.full((1080, 1920, 3), 40 if kwargs["label"] == "world" else 50, dtype=np.uint8)
        return capture_real_frame.save_capture(
            image, kwargs["out_dir"], kwargs["label"], kwargs["note"], source_kind="window_capture",
        )

    controller = Mock(side_effect=AssertionError("must not create input controller"))
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    out = tmp_path / "corpus"

    report = capture_real_checklist.run_checklist(
        checklist, out, capture_fn=capture_fn, prompt_fn=prompts.append,
    )

    assert len(prompts) == 2
    assert "不会操作游戏" in prompts[0]
    assert report["captured"] == 2
    assert report["game_window_connected"] is True
    assert report["input_controller_created"] is False
    controller.assert_not_called()
