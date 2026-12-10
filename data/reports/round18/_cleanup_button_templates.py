"""round18 清理：把评测时误注册进正式素材库的按钮模板摘掉（保留评测裁图）。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path("D:/xiix")
INDEX = ROOT / "assets/templates/real/index.yaml"
THRESHOLDS = ROOT / "assets/templates/thresholds.yaml"
MEASURE_DIR = ROOT / "data/reports/round17/manifest_weak_186.json"

EVALUATOR = ROOT / "scripts/evaluate_button_recall.py"
NAMES = {
    ("mail", "全部领取"): "btn_claim_all_real",
    ("mail", "删除"): "btn_delete_real",
    ("mail", "删除已读"): "btn_delete_read_real",
    ("daily_training", "领取"): "btn_claim_real",
    ("daily_training", "前往"): "btn_goto_real",
    ("task_menu", "前往"): "btn_goto_real",
    ("phone_menu", "合成"): "btn_synthesize_real",
    ("phone_menu", "展开"): "btn_expand_real",
    ("travel_stories", "前往参与"): "btn_join_real",
    ("travel_stories", "已领取"): "btn_claimed_real",
}


def write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def main() -> int:
    index = yaml.safe_load(INDEX.read_text(encoding="utf-8")) or {}
    thresholds = yaml.safe_load(THRESHOLDS.read_text(encoding="utf-8")) or {}
    table = thresholds.setdefault("thresholds", {})
    targets = {f"real/{screen}/{name}" for (screen, _text), name in NAMES.items()}
    removed = []
    kept = []
    for item in index.get("templates") or []:
        tid = item.get("template_id")
        if tid in targets:
            removed.append(tid)
            path = Path(item.get("path", ""))
            if path.is_file():
                path.unlink()
            table.pop(tid, None)
        else:
            kept.append(item)
    index["templates"] = kept
    write_yaml(INDEX, index)
    write_yaml(THRESHOLDS, thresholds)
    print(json.dumps({"removed": len(removed), "ids": sorted(removed)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
