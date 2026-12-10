"""G10：按钮级真值与召回评测必须存在、口径自洽。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GT = ROOT / "data/reports/round18/button_gt.json"
RECALL = ROOT / "data/reports/round18/button_recall.json"


def _load(path: Path) -> dict:
    assert path.exists(), f"缺少产物：{path}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_button_ground_truth_schema_is_valid() -> None:
    gt = _load(GT)
    assert gt["mode"] == "button_ground_truth"
    assert gt["buttons"], "按钮真值为空"
    for entry in gt["buttons"]:
        assert entry["screen_id"] and entry["button_text"]
        assert len(entry["rect"]) == 4
        assert entry["frames"] >= 1
        assert entry["frame_paths"]
        assert entry["gt_source"]
        assert entry["label_nature"].startswith("derived")


def test_button_recall_is_measured_with_no_cross_screen_false_positive() -> None:
    data = _load(RECALL)
    summary = data["summary"]
    assert summary["buttons_measured"] >= 1
    assert 0.0 < summary["button_recall"] <= 1.0
    # 跨界面误命中必须为 0：同形按钮（例如"前往"）在别的界面命中属于识别事故
    assert summary["false_positive_buttons"] == 0, summary


def test_button_recall_protocol_is_declared() -> None:
    data = _load(RECALL)
    protocol = data["protocol"]
    assert "button_gt.json" in protocol["ground_truth"]
    assert "search_pad" in protocol["detector"]
    assert protocol["threshold"] > 0
