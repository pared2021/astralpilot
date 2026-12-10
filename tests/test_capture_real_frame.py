from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from scripts import capture_real_frame


@pytest.fixture
def image() -> np.ndarray:
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    frame[100:300, 200:600] = (20, 80, 200)
    return frame


def test_read_verified_capture_freezes_bytes_for_atomic_copy(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    capture = capture_real_frame.save_capture(image, out, "world")
    source, data = capture_real_frame.read_verified_capture(
        capture["path"], capture["sha256"], root=out,
    )
    source.write_bytes(b"changed after validation")
    target = tmp_path / "queue" / "frame.png"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old")

    capture_real_frame.atomic_write_bytes(target, data)

    assert hashlib.sha256(target.read_bytes()).hexdigest() == capture["sha256"]
    assert not target.with_name(target.name + ".tmp").exists()


def test_atomic_write_bytes_cleans_temp_when_replace_fails(tmp_path, monkeypatch) -> None:
    target = tmp_path / "frame.png"
    target.write_bytes(b"old")
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("replace failed")))

    with pytest.raises(OSError, match="replace failed"):
        capture_real_frame.atomic_write_bytes(target, b"new")

    assert target.read_bytes() == b"old"
    assert not target.with_name(target.name + ".tmp").exists()


def test_offline_capture_writes_frame_and_manifest(image, tmp_path, monkeypatch, capsys) -> None:
    capture = Mock(side_effect=AssertionError("offline import must not open game window"))
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", capture)
    source = tmp_path / "source.png"
    assert cv2.imwrite(str(source), image)
    out = tmp_path / "corpus"

    assert capture_real_frame.main([
        "--image", str(source), "--label", "world", "--note", "offline test",
        "--out-dir", str(out),
    ]) == 0

    report = json.loads(capsys.readouterr().out)
    target = Path(report["path"])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert report["written"] is True
    assert report["duplicate"] is False
    assert report["source_kind"] == "offline_image"
    assert target.is_file()
    assert len(manifest["frames"]) == 1
    record = manifest["frames"][0]
    assert record["label"] == "world"
    assert record["note"] == "offline test"
    assert record["width"] == 1920 and record["height"] == 1080
    assert record["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert record["input_controller_created"] is False
    assert record["keyboard_mouse_input_sent"] is False
    capture.assert_not_called()


def test_duplicate_capture_reuses_existing_frame(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    first = capture_real_frame.save_capture(image, out, "world")
    second = capture_real_frame.save_capture(image, out, "world", note="duplicate")

    assert first["written"] is True
    assert second["written"] is False
    assert second["duplicate"] is True
    assert second["path"] == first["path"]
    assert len(list(out.glob("*.png"))) == 1
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["frames"]) == 1


def test_distinct_capture_appends_manifest(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    capture_real_frame.save_capture(image, out, "world")
    changed = image.copy()
    changed[400:500, 700:900] = (255, 0, 0)

    second = capture_real_frame.save_capture(changed, out, "menu", source_kind="fixture")

    assert second["written"] is True
    assert second["duplicate"] is False
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert [item["label"] for item in manifest["frames"]] == ["world", "menu"]
    assert [item["source_kind"] for item in manifest["frames"]] == ["offline_image", "fixture"]
    assert len(list(out.glob("*.png"))) == 2


def test_invalid_aspect_ratio_is_rejected_before_writes(tmp_path) -> None:
    out = tmp_path / "corpus"
    with pytest.raises(ValueError, match="16:9"):
        capture_real_frame.save_capture(np.zeros((768, 1024, 3), dtype=np.uint8), out, "world")
    assert not out.exists()


def test_manifest_failure_removes_new_frame(image, tmp_path, monkeypatch) -> None:
    out = tmp_path / "corpus"
    monkeypatch.setattr(
        capture_real_frame, "write_manifest",
        Mock(side_effect=OSError("manifest write failed")),
    )
    with pytest.raises(OSError, match="manifest write failed"):
        capture_real_frame.save_capture(image, out, "world")
    assert not list(out.glob("*.png"))
    assert not (out / "manifest.json").exists()
    assert not (out / "manifest.json.tmp").exists()


def test_corrupt_manifest_is_not_overwritten(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    out.mkdir()
    manifest = out / "manifest.json"
    manifest.write_text("{broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        capture_real_frame.save_capture(image, out, "world")
    assert manifest.read_text(encoding="utf-8") == "{broken"
    assert not list(out.glob("*.png"))


def test_window_capture_uses_only_capture_and_closes(image, tmp_path, monkeypatch) -> None:
    class FakeCapture:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.backend = "printwindow"
            self.window = SimpleNamespace(title="崩坏：星穹铁道")
            self.closed = False

        def open(self):
            self.opened = True

        def grab(self):
            return image.copy()

        def close(self):
            self.closed = True

    made: list[FakeCapture] = []

    def factory(**kwargs):
        capture = FakeCapture(**kwargs)
        made.append(capture)
        return capture

    controller = Mock(side_effect=AssertionError("must not create input controller"))
    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", factory)
    monkeypatch.setattr("astralpilot.action.win32ctl.Win32Controller", controller)
    out = tmp_path / "corpus"

    report = capture_real_frame.capture_window(out, "world", backend="printwindow", background=True)

    assert report["written"] is True
    assert report["source_kind"] == "window_capture"
    # 采集路径必须开启 mss ↔ PrintWindow 交叉校验：
    # 2026-11-30 出现过"报告写着游戏窗口、像素却是别的程序"的帧（round029 的失败根因）。
    assert made[0].kwargs == {"backend": "printwindow", "background": True, "verify_every": 1}
    assert made[0].closed is True
    record = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["frames"][0]
    assert record["window_title"] == "崩坏：星穹铁道"
    assert record["input_controller_created"] is False
    controller.assert_not_called()


def test_discard_capture_moves_file_and_removes_manifest(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    capture = capture_real_frame.save_capture(image, out, "world", source_kind="fixture")
    source = Path(capture["path"])

    discarded = capture_real_frame.discard_capture(source, capture["sha256"])

    assert not source.exists()
    assert Path(discarded["discarded_path"]).is_file()
    manifest = capture_real_frame.load_manifest(out / "manifest.json")
    assert manifest["frames"] == []


def test_discard_capture_rejects_hash_mismatch(image, tmp_path) -> None:
    out = tmp_path / "corpus"
    capture = capture_real_frame.save_capture(image, out, "world")
    with pytest.raises(ValueError, match="哈希不匹配"):
        capture_real_frame.discard_capture(capture["path"], "0" * 64)
    assert Path(capture["path"]).is_file()
    assert len(capture_real_frame.load_manifest(out / "manifest.json")["frames"]) == 1


@pytest.mark.parametrize("mutation", ["tampered", "missing"])
def test_discard_capture_allows_explicit_integrity_failure(image, tmp_path, mutation) -> None:
    out = tmp_path / "corpus"
    capture = capture_real_frame.save_capture(image, out, "world")
    source = Path(capture["path"])
    if mutation == "tampered":
        source.write_bytes(b"tampered")
    else:
        source.unlink()

    discarded = capture_real_frame.discard_capture(
        source, capture["sha256"], allow_integrity_failure=True,
    )

    assert capture_real_frame.load_manifest(out / "manifest.json")["frames"] == []
    if mutation == "tampered":
        assert discarded["hash_mismatch"] is True
        assert discarded["missing"] is False
        assert Path(discarded["discarded_path"]).is_file()
        assert discarded["sha256"] == hashlib.sha256(Path(discarded["discarded_path"]).read_bytes()).hexdigest()
    else:
        assert discarded["missing"] is True
        assert discarded["discarded_path"] == ""


def test_discard_capture_restores_file_when_manifest_write_fails(image, tmp_path, monkeypatch) -> None:
    out = tmp_path / "corpus"
    capture = capture_real_frame.save_capture(image, out, "world")
    source = Path(capture["path"])
    monkeypatch.setattr(
        capture_real_frame, "write_manifest",
        Mock(side_effect=OSError("manifest write failed")),
    )
    with pytest.raises(OSError, match="manifest write failed"):
        capture_real_frame.discard_capture(source, capture["sha256"])
    assert source.is_file()
    assert not list((out / "discarded").glob("*.png"))
    assert len(capture_real_frame.load_manifest(out / "manifest.json")["frames"]) == 1


def test_main_rejects_background_with_image(image, tmp_path) -> None:
    source = tmp_path / "source.png"
    assert cv2.imwrite(str(source), image)
    with pytest.raises(SystemExit) as exc:
        capture_real_frame.main(["--image", str(source), "--label", "world", "--background"])
    assert exc.value.code == 2
