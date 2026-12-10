"""生成 round13 的 v2 干净集清单：排除登录模板的来源帧。

G8 的登录真实锚点裁自 login_live_20261129/frame_00_initial.png，
该帧不能再计入"命中"证据（否则是自证）。

round04 的冻结集与基线产物一律不改：v1 保留不动，v2 是另出的一份清单。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "data" / "reports" / "round04" / "manifest_clean.json"
DST = ROOT / "data" / "reports" / "round13" / "manifest_clean_v2.json"
TEMPLATE_SOURCE = "frame_00_initial.png"


def main() -> int:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    frames = data["frames"]
    kept = [f for f in frames if Path(f["path"]).name != TEMPLATE_SOURCE]
    dropped = [f for f in frames if Path(f["path"]).name == TEMPLATE_SOURCE]
    out = {
        "schema_version": 1,
        "mode": "frozen_real_test_set_manifest_v2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy": {
            "base": "data/reports/round04/manifest_clean.json（round04 冻结集 v1，不修改）",
            "change": "排除登录真实模板的来源帧 " + TEMPLATE_SOURCE,
            "reason": "该帧是 real/login/* 模板的裁剪来源，计入命中即自证",
            "caveat": ("12 张登录帧互为近重复（同会话 dHash <=8），login 命中率只是功能证据，""不能当跨会话泛化证据（泛化属 F 的采集范围）"),
        },
        "dropped_template_source": dropped,
        "frames": kept,
    }
    DST.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"frames": len(kept), "dropped": len(dropped),
                      "labels": sorted({f["label"] for f in kept})}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())