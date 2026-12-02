"""星穹领航 GUI 入口脚本。

用法：
  python scripts/run_gui.py                      # 正常启动（真实游戏模式按需连接）
  python scripts/run_gui.py --offscreen --mock --screenshot data/gui_preview.png
  python scripts/run_gui.py --offscreen --mock --smoke   # 无头冒烟测试
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="星穹领航 AstralPilot GUI")
    p.add_argument("--offscreen", action="store_true", help="使用 Qt offscreen 平台插件（无头）")
    p.add_argument("--mock", action="store_true", help="启动时预建合成环境（mockgame）")
    p.add_argument("--scenario", default="daily",
                   choices=["sandbox", "daily", "main_story", "chest", "farming", "stress"],
                   help="合成环境剧本（配合 --mock）")
    p.add_argument("--target", default="",
                   choices=["login", "main_menu", "daily_training", "mail", "guide_page"],
                   help="预选目标采集界面并打开目标采集页")
    p.add_argument("--screenshot", default="", metavar="PATH",
                   help="启动后等待 --wait 秒抓主窗口截图存盘并退出")
    p.add_argument("--wait", type=float, default=4.0, help="截图前等待秒数（默认 4）")
    p.add_argument("--smoke", action="store_true",
                   help="冒烟测试：切换全部页签 + 合成环境跑 5 步任务后退出")
    return p.parse_args()


def run_smoke(app, window, ctx) -> int:  # noqa: ANN001
    """切换每个页签，再用 EngineWorker(QThread) 跑一次 5 步合成任务。"""
    failures: list[str] = []
    for i in range(9):
        window.switch_to_index(i)
        for _ in range(6):
            app.processEvents()
            time.sleep(0.02)
        print(f"[smoke] 页签 {i} 切换完成：{window.stackedWidget.currentWidget().objectName()}")

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window.switch_to_index(1)  # 任务页，观察按钮状态联动
    step_limit = 5
    window.tasks.steps_spin.setValue(step_limit)
    QTest.mouseClick(window.tasks.btn_start, Qt.LeftButton)
    worker = window.tasks.worker
    deadline = time.time() + 300.0
    if worker is None:
        failures.append("点击开始按钮后没有创建 EngineWorker")
    else:
        while worker.isRunning() and time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)
        worker.wait(5000)
        app.processEvents()
    engine = ctx.engine
    steps = len(engine.history) if engine is not None else 0
    status = window.tasks.status_label.text()
    progress = window.tasks.last_progress
    task_status = getattr(progress, "status", None)
    task_status = getattr(task_status, "value", task_status)
    print(f"[smoke] 引擎栈构建={'是' if engine is not None else '否'}，history 步数={steps}，"
          f"任务页状态={status}，5 步任务状态={task_status}")
    budget_stop = task_status == "failed" and status == f"失败：达到任务步数上限：{step_limit}"
    if status.startswith("失败") and not budget_stop:
        failures.append(f"EngineWorker 失败：{status}")
    if steps != step_limit:
        failures.append(f"引擎应执行 {step_limit} 步，实际 {steps} 步")
    # 引擎跑完后仪表盘应已收到事件
    app.processEvents()
    rows = window.dashboard.table.rowCount()
    print(f"[smoke] 仪表盘步骤表行数={rows}")
    if rows < 1:
        failures.append("仪表盘没有收到步骤事件")
    window.close()
    if failures:
        for f in failures:
            print(f"[smoke][FAIL] {f}")
        return 1
    print("[smoke] 冒烟检查全部通过（5 步任务不要求完成）")
    return 0


def main() -> int:
    sys.path.insert(0, str(ROOT))
    # Windows 控制台默认 GBK：必须在 argparse 等中文输出前纠正 stdio 编码
    from astralpilot.core.encoding import ensure_utf8_stdio
    ensure_utf8_stdio()

    args = parse_args()
    if args.offscreen:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext

    ctx = GuiContext()
    if args.mock:
        ctx.mode = "mock"
        ctx.ensure_mock_env(args.scenario)
        print(f"[gui] 合成环境就绪：scenario={args.scenario}")
    app, window = create_app(ctx)
    if args.target:
        if not window.target_capture.select_target(args.target):
            print(f"[gui] 未知目标：{args.target}")
            window.close()
            return 2
        window.switch_to_index(8)
        print(f"[gui] 已预选目标：{args.target}")
    window.show()

    if args.smoke:
        return run_smoke(app, window, ctx)

    if args.screenshot:
        out = Path(args.screenshot)
        out.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + max(0.5, args.wait)
        while time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)
        pix = window.grab()
        ok = pix.save(str(out))
        print(f"[gui] 截图 {'已保存' if ok else '保存失败'}：{out.resolve()} "
              f"({pix.width()}x{pix.height()})")
        window.close()
        return 0 if ok else 1

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
