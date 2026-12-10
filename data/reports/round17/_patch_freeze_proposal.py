"""round17：把 206 帧弱标注基线写进冻结提案（替代 29 帧的小样本数字）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TARGET = ROOT / "data/reports/round13" / "freeze_proposal_v2.json"

data = json.loads(TARGET.read_text(encoding="utf-8"))
data["revised_by"] = "round17（206 帧弱监督评测集基线；29 帧的小样本数字不再作为冻结依据）"
data["measured_baseline_weak_206"] = {
    "manifest": "data/reports/round17/manifest_weak_186.json（206 帧，OCR 关键词弱监督 derived 标签）",
    "frames": 206,
    "screens": 9,
    "label_nature": "derived（弱监督，非人工标注）；已抽检 2 张目视复核正确",
    "caveat": "与已裁模板同属一个采集会话 → 不是跨会话泛化证据",
    "ocr_path_top1": 0.84466,
    "pure_template_fast_path_top1": 0.71845,
    "per_screen_ocr_path": {
        "daily_training": "35/35",
        "dialog": "26/26",
        "map": "22/22",
        "travel_stories": "20/30",
        "task_menu": "11/12",
        "phone_menu": "47/51",
        "mail": "13/14",
        "esc_menu": "0/15（无真实锚点）",
        "login": "0/1（该帧是转场帧）",
    },
    "why_this_is_the_honest_baseline": (
        "29 帧上 top-1=1.0 是小样本 + 同会话的乐观值；206 帧上 OCR 路径 0.845、"
        "纯模板快路径 0.718，才接近真实水平"
    ),
}
data["proposed_thresholds"]["screen_top1"]["baseline"] = 0.845
data["proposed_thresholds"]["screen_top1"]["baseline_fast_path"] = 0.718
data["proposed_thresholds"]["screen_top1"]["transition"] = 0.845
data["proposed_thresholds"]["screen_top1"]["gate"] = (
    "以 206 帧弱监督集为准：OCR 路径 0.845 / 纯模板快路径 0.718；"
    "esc_menu 无真实锚点（0/15）、travel_stories 10 帧仍落 world → 到 0.95 需要补素材（F）"
)
data["proposed_thresholds"]["screen_top1"]["caveat"] = (
    "206 帧的标签是 OCR 弱监督 derived，不是人工标注；样本来自单一采集会话"
)
data["blocking_inputs_needing_user"] = [
    "真实素材与按钮级标注：需要开着《崩坏：星穹铁道》采集；优先 esc_menu / dialog / travel_stories",
    "阈值冻结口径：采纳 206 帧基线（0.845 / 0.718）还是等跨会话素材补齐再定",
    "GitHub 推送确认：本地提交待推送",
]
TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"ok": True, "baseline": 0.845}, ensure_ascii=False))
