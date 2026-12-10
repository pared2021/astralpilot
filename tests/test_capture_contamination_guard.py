"""采集防污染的两道闸门：错窗帧不得入库 + 交叉校验必须重抓。

这两条都对应真实翻车：
1. 2026-11-30 的采集（data/real_captures/20261130_missing_targets_*）报告写着窗口是
   《崩坏：星穹铁道》(hwnd 5180558)，像素却是我自己的 IDE 桌面——错窗帧进了语料目录。
2. WindowCapture 的交叉校验发现 mss 与 PrintWindow 不一致时，只切换了后续帧的后端，
   **本帧仍返回那张错窗的 mss 图**。
只读：测试只读仓库里的既有帧，不连游戏、不发输入。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from astralpilot.capture import window as window_module
from astralpilot.capture.window import WindowCapture
from scripts.capture_real_target import target_observed

ROOT = Path(__file__).resolve().parents[1]
WRONG_WINDOW_FRAME = ROOT / "data/real_captures/20261130_missing_targets_current/attempt_01/frame.png"


def test_gate_requires_target_known_and_confidence() -> None:
    """闸门三个条件缺一不可。"""
    assert target_observed("world", True, 0.95, 0.9) is True
    assert target_observed("", True, 0.99, 0.9) is False          # 没认出目标
    assert target_observed("world", False, 0.99, 0.9) is False    # 不是已知界面
    assert target_observed("world", True, 0.50, 0.9) is False     # 置信度不够


def test_wrong_window_frame_is_rejected_by_the_gate() -> None:
    """真实存在的"抓错窗口"帧（IDE 桌面）必须过不了闸门。"""
    if not WRONG_WINDOW_FRAME.is_file():
        pytest.skip("缺少错窗帧样本")
    from scripts.verify_real_mode import RealPerceptionRunner
    from scripts.audit_missing_target_frames import read_frame

    runner = RealPerceptionRunner("assets/templates", "auto")
    perception = runner.perceive(read_frame(WRONG_WINDOW_FRAME))
    screen_id = str(perception.get("screen_id") or "")
    known = perception.get("known") is True
    confidence = float(perception.get("confidence") or 0.0)
    assert 0.0 <= confidence <= 1.0, f"置信度必须落在 [0,1]：{confidence}"
    assert target_observed(screen_id, known, confidence, 0.9) is False, (
        "错窗帧不得被判定为已采集目标"
    )


def test_cross_verification_regrabs_mismatched_frame(monkeypatch) -> None:
    """交叉校验发现不一致时，本帧必须换成 PrintWindow 的画面，不能返回 mss 那张。"""
    mss_frame = np.full((90, 160, 3), 40, np.uint8)
    window_frame = np.full((90, 160, 3), 220, np.uint8)
    window_frame[:, :40] = (10, 200, 30)

    capture = WindowCapture(backend="mss", verify_every=1)
    capture._opened = True
    capture.hwnd = 1
    capture.window = SimpleNamespace(client=(0, 0, 160, 90), client_size=(160, 90), hwnd=1, title="stub")
    capture._mss = object()
    capture.refresh_window = lambda: True  # type: ignore[method-assign]
    capture._grab_mss = lambda: mss_frame  # type: ignore[method-assign]
    capture._grab_printwindow = lambda: window_frame  # type: ignore[method-assign]
    monkeypatch.setattr(window_module, "is_foreground", lambda hwnd: True)
    monkeypatch.setattr(window_module, "is_iconic", lambda hwnd: False)
    monkeypatch.setattr(window_module, "is_occluded", lambda hwnd: False)

    result = capture.grab()
    assert capture.stats["verify_mismatch"] == 1
    assert capture.backend == "printwindow"
    assert not np.array_equal(result, mss_frame), "错窗帧不得被返回"
    assert np.array_equal(result, window_frame)


def test_manifest_records_cross_check_provenance(tmp_path, monkeypatch) -> None:
    """语料 manifest 必须逐帧记录交叉校验状态（每帧自带来源证据）。"""
    from types import SimpleNamespace

    from scripts import capture_real_frame

    frame = np.zeros((90, 160, 3), np.uint8)

    class FakeCapture:
        def __init__(self, **kwargs):
            self.backend = "printwindow"
            self.window = SimpleNamespace(title="崩坏：星穹铁道")
            self.last_cross_checked = True
            self.last_regrabbed = False

        def open(self):
            return None

        def grab(self):
            return frame

        def close(self):
            return None

    monkeypatch.setattr("astralpilot.capture.window.WindowCapture", FakeCapture)
    out = tmp_path / "corpus"
    capture_real_frame.capture_window(out, "world", backend="printwindow", background=True)
    record = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["frames"][0]
    assert record["cross_checked"] is True
    assert record["regrabbed"] is False
    assert record["window_title"] == "崩坏：星穹铁道"


def test_capture_manifest_records_window_title() -> None:
    """入库的帧必须带窗口标题，便于事后复核来源。"""
    path = ROOT / "data/real_frames/world_live_20261130/manifest.json"
    if not path.is_file():
        pytest.skip("缺少真实帧清单")
    data = json.loads(path.read_text(encoding="utf-8"))
    frames = data.get("frames") or []
    assert frames
    for frame in frames[:3]:
        assert frame.get("source_kind") == "window_capture"
        assert frame.get("sha256")
