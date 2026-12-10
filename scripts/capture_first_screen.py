"""第一屏可视证据抓取（离屏）。

用途：给"人能亲眼复核"的证据——第一屏长什么样、失败时显示什么。

用法：
  python scripts/capture_first_screen.py --demo --out data/reports/round03/first_screen_demo.png
  python scripts/capture_first_screen.py --no-window --out data/reports/round03/first_screen_no_window.png

--demo 用一张**合成**演示帧（画面来源会明确标注"合成画面，非真实游戏画面"），
--no-window 用真实画面源（此时本机没有游戏窗口，界面应显示失败原因）。
两种情况都不发送任何键鼠输入。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.gui import first_screen as fs  # noqa: E402


def demo_frame(width: int = 960, height: int = 540) -> np.ndarray:
    """画一张合成演示帧（明确不是真实游戏画面）。"""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:, :] = (58, 42, 34)
    cv2.rectangle(img, (60, 60), (360, 200), (120, 90, 60), -1)
    cv2.putText(img, "DEMO", (120, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (240, 240, 240), 3)
    cv2.circle(img, (700, 320), 110, (90, 180, 240), -1)
    cv2.putText(img, "synthetic frame", (40, height - 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (200, 200, 200), 2)
    return img


class DemoSource:
    def __init__(self) -> None:
        self.image = demo_frame()

    def grab(self):
        return self.image, "演示帧（合成画面，非真实游戏画面）"

    def close(self) -> None:
        pass


class DemoRecognizer:
    def recognize(self, image, seq=0):
        return {
            "screen_id": "daily_training",
            "confidence": 0.912,
            "known": True,
            "sources": {"template": 0.91, "ocr": 0.72},
            "candidates": [["daily_training", 0.912], ["world", 0.41]],
            "reason": "演示识别结果（合成帧，非真实评测）",
            "perception_ms": {"template": 9.0, "ocr": 21.0},
            "elapsed_ms": 30.0,
        }

    def graph(self):
        from types import SimpleNamespace

        return SimpleNamespace(nodes={"daily_training": object(), "world": object(), "chest_reward": object()})


def main() -> int:
    parser = argparse.ArgumentParser(description="第一屏可视证据抓取")
    parser.add_argument("--demo", action="store_true", help="用合成演示帧")
    parser.add_argument("--no-window", action="store_true", help="用真实画面源（本机无游戏窗口时应显示失败）")
    parser.add_argument("--import", dest="import_path", default="",
                        help="导入一张真实截图做离线识别（画命中框 + 给结论与拒识原因）")
    parser.add_argument("--task", default="",
                        help="跑一遍任务链 dry-run（合成环境）并截取后置条件判定")
    parser.add_argument("--out", required=True, help="输出 PNG 路径")
    parser.add_argument("--wait", type=float, default=2.0, help="截图前等待秒数")
    args = parser.parse_args()

    source = DemoSource() if args.demo else fs.WindowObservationSource()
    recognizer = DemoRecognizer() if args.demo else fs.SceneRecognizer()

    app, window = fs.create_first_screen(source=source, recognizer=recognizer,
                                          audit_path=Path("data/logs/first_screen_audit.jsonl"))
    window.show()
    app.processEvents()
    if args.import_path:
        window.import_frame(args.import_path)
    elif args.task:
        window._select_task(args.task)
        window.on_start()
    else:
        window.on_observe()
    # 等到真有结果再截图：导入识别要加载模型并跑 OCR，固定等待会拍到半成品。
    limit = max(args.wait, 60.0) if args.import_path else args.wait
    if args.task:
        limit = max(limit, 600.0)
    deadline = __import__("time").perf_counter() + limit
    while __import__("time").perf_counter() < deadline:
        app.processEvents()
        state = window.lb_state.text()
        if args.import_path:
            if state.startswith("已识别") or state.startswith("失败"):
                break
        elif args.task:
            if state.startswith("任务链已结束") or state.startswith("失败"):
                break
        elif not window.shot.pixmap().isNull() or state.startswith("失败"):
            break
        __import__("time").sleep(0.05)
    app.processEvents()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pixmap = window.grab()
    pixmap.save(str(out))
    summary = {
        "out": str(out),
        "mode": ("import" if args.import_path else
                 ("task" if args.task else ("demo" if args.demo else "real_window"))),
        "import_path": args.import_path,
        "task": args.task,
        "verdict": window.lb_verdict.text(),
        "conditions": window.lb_conditions.text(),
        "state": window.lb_state.text(),
        "scene": window.lb_scene.text(),
        "confidence": window.lb_conf.text(),
        "source": window.lb_source.text(),
        "auth": window.lb_auth.text(),
        "caption": window.shot_caption.text(),
        "size": [pixmap.width(), pixmap.height()],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
