"""round29：把 206 帧的最新基线写回冻结提案（OCR 路径 0.9175 / 快路径 0.791）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TARGET = ROOT / "data/reports/round13/freeze_proposal_v2.json"

data = json.loads(TARGET.read_text(encoding="utf-8"))
base = data.setdefault("measured_baseline_weak_206", {})
base.update({
    "manifest": "data/reports/round17/manifest_weak_186.json（206 帧，9 个界面，OCR 关键词弱监督 derived 标签）",
    "frames": 206,
    "screens": 9,
    "ocr_path_top1": 0.917476,
    "ocr_path_correct": 189,
    "fast_path_top1": 0.791262,
    "fast_path_correct": 163,
    "per_screen_ocr_path": {
        "daily_training": "35/35",
        "dialog": "26/26",
        "map": "22/22",
        "esc_menu": "15/15",
        "travel_stories": "20/30",
        "phone_menu": "47/51",
        "mail": "13/14",
        "task_menu": "11/12",
        "login": "0/1",
    },
    "remaining_errors": {
        "travel_stories": "10 帧落 world（同会话同页面不同状态）",
        "phone_menu": "4 帧落 main_menu",
        "mail": "1 帧落 world",
        "task_menu": "1 帧 unknown",
        "login": "1 帧落 world（转场帧）",
    },
    "caveat": ("标签为 OCR 弱监督 derived（不是人工标注），且与模板同属一个采集会话 -> 不是跨会话泛化证据；"
               "travel_stories 的 10 帧与 dialog 的候选锚点问题说明部分界面的状态差异仍需真实素材与人工核对"),
})
data["proposed_thresholds"]["screen_top1"]["baseline"] = 0.917
data["proposed_thresholds"]["screen_top1"]["baseline_fast_path"] = 0.791
data["proposed_thresholds"]["screen_top1"]["transition"] = 0.917
data["proposed_thresholds"]["screen_top1"]["gate"] = (
    "206 帧弱监督集：OCR 路径 0.917（189/206）、无 OCR 快路径 0.791（163/206）；"
    "剩余错判集中在 travel_stories（10 帧落 world）与 phone_menu（4 帧落 main_menu），"
    "属状态差异与素材缺口，要到 0.95 需要跨会话素材 + 人工标注"
)
data.setdefault("mandatory_caveats", [])
extra = [
    "206 帧基线是 OCR 弱监督 derived 标签、同会话样本 -> 不是跨会话泛化证据；跨会话数字待 F 采集后重出。",
    "无 OCR 快路径 0.791 与 OCR 路径 0.917 是两条不同的能力线，冻结时要分别写明，不能混用。",
]
for item in extra:
    if item not in data["mandatory_caveats"]:
        data["mandatory_caveats"].append(item)
TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"ocr": base["ocr_path_top1"], "fast": base["fast_path_top1"]}, ensure_ascii=False))
