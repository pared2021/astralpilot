"""round01 只读探针：实测当前 GUI 第一眼画面与成品定义的差距。

方案阶段使用，不启动任何任务、不发送任何键鼠输入、不修改仓库文件。
只构造窗口（offscreen）并枚举控件文本，输出 JSON 供现状账本引用。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget  # noqa: E402

from astralpilot.gui.app import create_app  # noqa: E402
from astralpilot.gui.context import TASK_IDS, TASK_NAMES  # noqa: E402

REQUIRED_TASK_ENTRIES = ("每日", "主线", "宝箱", "锄大地")
REQUIRED_BUTTONS = ("开始", "授权执行", "急停")


def main() -> int:
    app, window = create_app()
    window.show()
    app.processEvents()

    buttons: list[str] = []
    labels: list[str] = []
    for widget in window.findChildren(QWidget):
        if isinstance(widget, QAbstractButton):
            text = widget.text().strip()
            if text:
                buttons.append(text)
        elif isinstance(widget, QLabel):
            text = widget.text().strip()
            if text and len(text) <= 40:
                labels.append(text)

    first_page = window.dashboard
    first_page_buttons = [b.text().strip() for b in first_page.findChildren(QAbstractButton) if b.text().strip()]

    report = {
        "mode": "round01_first_screen_probe",
        "platform": os.environ.get("QT_QPA_PLATFORM"),
        "window_title": window.windowTitle(),
        "window_visible_offscreen": bool(window.isVisible()),
        "window_size": [window.width(), window.height()],
        "nav_pages_declared_in_source": [
            "首页", "任务", "画面识别", "AI 模型", "待标注", "运行记录", "设置", "日志", "目标采集", "候选复核",
        ],
        "task_ids": list(TASK_IDS),
        "task_names": {str(k): str(v) for k, v in dict(TASK_NAMES).items()},
        "unique_button_texts": sorted(set(buttons)),
        "first_page_button_texts": sorted(set(first_page_buttons)),
        "first_page_has_preview_widget": hasattr(first_page, "preview"),
        "required_task_entries_found": {
            name: any(name in text for text in list(TASK_NAMES.values()) + buttons + labels)
            for name in REQUIRED_TASK_ENTRIES
        },
        "required_buttons_found": {
            name: any(name == text for text in buttons) for name in REQUIRED_BUTTONS
        },
        "authorization_gate_symbol_found": False,
        "note": "探针只读控件文本；nav 页签文本取自 astralpilot/gui/app.py 源码，未在运行时枚举。",
    }

    out = ROOT / "data/reports/round01/probe_first_screen.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    window.close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
