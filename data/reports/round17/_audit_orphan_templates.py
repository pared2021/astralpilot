"""round17：审计"孤儿真实模板"——索引里有、但界面图任何节点都没挂上的真实模板。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path("D:/xiix")
index = yaml.safe_load((ROOT / "assets/templates/real/index.yaml").read_text(encoding="utf-8")) or {}
screens = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]

wired = set()
for screen_id, node in screens.items():
    for tid in (node.get("anchors") or {}):
        wired.add(tid)

rows = []
for item in index.get("templates") or []:
    tid = item.get("template_id")
    rows.append({
        "template_id": tid,
        "screen_id": item.get("screen_id"),
        "wired": tid in wired,
        "kind": item.get("kind"),
        "threshold": item.get("threshold"),
    })
orphans = [r for r in rows if not r["wired"]]
print("real templates:", len(rows), "wired:", len(rows) - len(orphans), "orphans:", len(orphans))
for row in orphans:
    print("   ORPHAN {:<48} screen={:<18} thr={}".format(
        row["template_id"], row["screen_id"], row["threshold"]))
missing_nodes = sorted({r["screen_id"] for r in orphans if r["screen_id"] and r["screen_id"] not in screens})
print("screens without a node:", missing_nodes)
dest = ROOT / "data/reports/round17/_orphan_templates.json"
dest.write_text(json.dumps({"rows": rows, "orphans": orphans, "screens_without_node": missing_nodes},
                            ensure_ascii=False, indent=2), encoding="utf-8")
