"""当前感知管线在一张"抓错窗口"的非游戏画面上会怎么判？

背景：data/real_captures/20261130_missing_targets_current/attempt_01/frame.png
的采集报告写着窗口是《崩坏：星穹铁道》(hwnd 5180558)，但像素其实是我自己的 IDE 桌面，
当时置信度 1.0413（>1，2026-11-30 的旧代码）。现在融合层已把置信度封顶到 1.0，
问题变成：**当前管线还会不会把这种帧当成游戏画面收进语料**。
只读：离线跑感知，不连游戏、不发输入。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402
from scripts.audit_missing_target_frames import read_frame  # noqa: E402

CASES = [
    ("抓错窗口（IDE 桌面）", "data/real_captures/20261130_missing_targets_current/attempt_01/frame.png"),
    ("真实大世界帧", "data/real_frames/world_live_20261130/attempt_01/frame.png"),
    ("真实标题屏帧", "data/real_frames/login_live_20261129/frame_00_initial.png"),
]


def main() -> int:
    runner = RealPerceptionRunner("assets/templates", "auto")
    rows = []
    for name, raw in CASES:
        path = ROOT / raw
        if not path.is_file():
            continue
        frame = read_frame(path)
        result = runner.perceive(frame)
        templates = result.get("templates") or []
        rows.append({
            "case": name,
            "path": raw,
            "screen_id": result.get("screen_id"),
            "primary": result.get("primary"),
            "known": result.get("known"),
            "confidence": result.get("confidence"),
            "reason": result.get("reason"),
            "top_templates": [{"id": t.get("template_id"), "score": t.get("score")} for t in templates[:3]],
            "nn_top1": (result.get("nn") or {}).get("labels"),
            "nn_known": (result.get("nn") or {}).get("known"),
            "nn_ood": (result.get("nn") or {}).get("ood_score"),
            "ocr_texts": [t.get("text") for t in (result.get("ocr") or [])[:5]],
        })
    payload = {"schema_version": 1, "mode": "wrong_window_frame_probe", "rows": rows}
    out = ROOT / "data/reports/round10/wrong_window_probe.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
