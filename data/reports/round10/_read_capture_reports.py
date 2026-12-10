"""读采集报告的 window / stop_reason / attempts 字段，确认抓错窗口是否被记录。"""
from __future__ import annotations

import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

for raw in sorted(glob.glob(str(ROOT / "data/real_captures/**/target_capture_report.json"), recursive=True)):
    data = json.loads(Path(raw).read_text(encoding="utf-8"))
    print("==", Path(raw).relative_to(ROOT))
    print("  window:", json.dumps(data.get("window"), ensure_ascii=False)[:400])
    print("  stop_reason:", json.dumps(data.get("stop_reason"), ensure_ascii=False)[:200])
    print("  captured:", data.get("captured"), "cancelled:", data.get("cancelled"),
          "game_window_connected:", data.get("game_window_connected"),
          "input_sent:", data.get("keyboard_mouse_input_sent"))
    attempts = data.get("attempts")
    if isinstance(attempts, list):
        print("  attempts:", len(attempts))
        for item in attempts[:2]:
            if isinstance(item, dict):
                print("   ", json.dumps({k: v for k, v in item.items()
                                         if k in ("label", "status", "path", "window_title", "source_kind",
                                                  "sha256", "confidence", "error")},
                                        ensure_ascii=False)[:400])
