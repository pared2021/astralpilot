"""第一屏「导入截图」链路测试（headless）。

对应目标提示词 §2 验收第 3 条："喂一段真人录屏或真实截图，识别结果与帧的对应关系可复核"。
要验的：
1. 导入一张**真实**帧 → 右侧给出识别结论 + 命中框 + 拒识原因；
2. 审计日志里有 imported_frame 事件（含 sha256、结论、拒识原因）；
3. 读不出来的文件 → 显示失败，不假装成功；
4. 导入全程不发送任何键鼠输入。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.gui import first_screen as fs  # noqa: E402
from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL_FRAME = ROOT / "data/real_frames/login_live_20261129/frame_00_initial.png"


class _Source:
    """占位画面源：本文件只测导入链路，不会启动观察线程。"""

    def grab(self):
        raise fs.ObservationError("本测试不启动实时观察")

    def close(self) -> None:
        return None


class _Recognizer:
    """固定结论的识别器：模拟"未见过界面 → 拒识"的真实输出形状。"""

    def recognize(self, image, seq=0):
        return {
            "screen_id": "unknown",
            "confidence": 0.0,
            "known": False,
            "sources": {"template": 0.0, "ocr": 0.0, "nn": 0.79},
            "candidates": [],
            "reason": "证据不足",
            "templates": [{"template_id": "real/world/btn_map", "score": 0.61,
                           "rect": [100, 100, 40, 40]}],
            "ocr_texts": [{"text": "点击进入", "score": 0.91}],
            "nn": {"top1": "unknown", "top1_prob": 0.79, "ood_score": 0.4666,
                   "known": True, "rejected_by": "unknown_class"},
            "perception_ms": {"template": 12.0, "ocr": 900.0, "nn": 26.0},
            "elapsed_ms": 940.0,
            "rejection_reason": "模型自己判为 unknown 类，模板与文字证据均不足",
            "decision_text": "拒识（模型自己判为 unknown 类，模板与文字证据均不足）",
        }

    def graph(self):
        from types import SimpleNamespace

        return SimpleNamespace(nodes={"daily_training": object(), "world": object()})


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def window(qapp, tmp_path):
    win = fs.FirstScreenWindow(source=_Source(), recognizer=_Recognizer(),
                               audit_path=tmp_path / "audit.jsonl")
    win.resize(1180, 720)
    win.show()
    qapp.processEvents()
    yield win, tmp_path
    win.close()
    qapp.processEvents()


def _audit(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _pump(qapp, win, predicate, timeout=8.0) -> bool:
    import time

    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def test_import_real_frame_shows_evidence(window, qapp) -> None:
    win, tmp = window
    assert REAL_FRAME.is_file(), "缺少真实帧样本"
    win.import_frame(str(REAL_FRAME))
    assert _pump(qapp, win, lambda: not win.shot.pixmap().isNull()), "导入后应显示帧"
    caption = win.shot_caption.text()
    assert "sha256" in caption
    assert "模板命中" in caption
    assert "拒识" in caption
    events = [e for e in _audit(tmp / "audit.jsonl") if e["event"] == "imported_frame"]
    assert events, "审计里应有 imported_frame 事件"
    record = events[0]
    assert record["sha256"]
    assert record["real_input"] is False
    assert "decision" in record and record["decision"]
    assert record["rejection_reason"]


def test_import_draws_evidence_boxes(window, qapp) -> None:
    """命中框必须画在帧上（帧-结果对应关系肉眼可复核）。"""
    win, _tmp = window
    image = fs.load_image(REAL_FRAME)
    result = _Recognizer().recognize(image)
    canvas = fs.draw_evidence(image, result)
    assert canvas.shape == image.shape
    assert not np.array_equal(canvas, image), "命中框/结论条必须改变像素"


def test_import_reports_failure_for_unreadable_file(window, qapp) -> None:
    win, tmp = window
    broken = tmp / "broken.png"
    broken.write_bytes(b"not-an-image")
    win.import_frame(str(broken))
    qapp.processEvents()
    assert win.lb_state.text().startswith("失败")
    assert any(e["event"] == "import_failed" for e in _audit(tmp / "audit.jsonl"))


def test_import_never_sends_input(window, qapp) -> None:
    win, _tmp = window
    win.import_frame(str(REAL_FRAME))
    _pump(qapp, win, lambda: not win.shot.pixmap().isNull())
    from astralpilot.action.authorization import get_gate

    assert get_gate().current_grant is None
    assert get_gate().state()["authorized"] is False
