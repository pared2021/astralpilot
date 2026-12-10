"""round14：核对现版生成器产物与入库 screens.yaml 的差异节点。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
COMMITTED = ROOT / "assets" / "screens" / "screens.yaml"
GENERATED = ROOT / "data" / "reports" / "round13" / "screens_regenerated.yaml"


def main() -> int:
    a = yaml.safe_load(COMMITTED.read_text(encoding="utf-8"))["screens"]
    b = yaml.safe_load(GENERATED.read_text(encoding="utf-8"))["screens"]
    diff_nodes = sorted(sid for sid in set(a) | set(b) if a.get(sid) != b.get(sid))
    focus = {}
    for sid in ("login", "map", "daily_training", "mail", "phone_menu"):
        focus[sid] = {
            "identical": a.get(sid) == b.get(sid),
            "committed_required_anchors": (a.get(sid) or {}).get("required_anchors"),
            "generated_required_anchors": (b.get(sid) or {}).get("required_anchors"),
        }
    out = {
        "committed_screens": len(a),
        "generated_screens": len(b),
        "diff_nodes": diff_nodes,
        "diff_node_count": len(diff_nodes),
        "focus": focus,
        "login_identical": focus["login"]["identical"],
        "map_identical": focus["map"]["identical"],
        "note": ("diff_nodes 是生成器复现不了的节点（既有漂移，HEAD 即存在，非 round13 引入）；"
                 "round13 只做 login/map 的最小增量，所以这两个节点必须与生成器输出逐字段一致。"),
    }
    dest = ROOT / "data" / "reports" / "round14" / "screens_regen_diff.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())