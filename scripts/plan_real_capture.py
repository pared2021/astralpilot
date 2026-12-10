"""生成真实素材缺口计划与采集清单（只读；不连游戏、不发输入）。

用法：
  python scripts/plan_real_capture.py
  python scripts/plan_real_capture.py --out data/reports/round08/real_capture_plan.json \\
      --checklist-out data/reports/round08/real_capture_checklist.generated.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.perception.capture_plan import build_plan, render_plan_text  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成真实素材缺口计划与采集清单（只读）")
    parser.add_argument("--out", default="data/reports/round08/real_capture_plan.json")
    parser.add_argument("--checklist-out",
                        default="data/reports/round08/real_capture_checklist.generated.json")
    args = parser.parse_args()

    plan = build_plan(ROOT)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    checklist_path = Path(args.checklist_out)
    checklist_path.parent.mkdir(parents=True, exist_ok=True)
    checklist_path.write_text(json.dumps(plan["checklist"], ensure_ascii=False, indent=2),
                              encoding="utf-8")

    print(render_plan_text(plan, limit=30))
    print("\\n用户要跑的两条命令（只读截图，不操作游戏）：")
    print(f"  python scripts/capture_real_checklist.py --checklist {checklist_path.as_posix()} "
          f"--out-dir data/real_frames/round08_capture")
    print("  # 采集完成后按界面逐个导入：")
    print("  python scripts/import_historical_real_frames.py --source-report <采集报告> "
          "--source-dir data/real_frames/round08_capture --out-dir data/real_frames/round08_capture "
          "--out-report data/reports/round08/import_report.json --label <界面> "
          "--session-label round08_capture")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
