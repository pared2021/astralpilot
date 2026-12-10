"""G26：esc_menu 的真实标题锚点必须登记、接线，并且有干净的判别力窗口。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "data/reports/round29/_probe_candidate_anchors.json"
REAL_INDEX = ROOT / "assets/templates/real/index.yaml"


def test_esc_menu_anchor_is_registered_and_wired() -> None:
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板索引（assets/templates/real/ 按 .gitignore 不入库）")
    index = yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8")) or {}
    entries = {item["template_id"]: item for item in index.get("templates") or []}
    assert "real/esc_menu/title_real" in entries
    assert entries["real/esc_menu/title_real"]["screen_id"] == "esc_menu"
    screens = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]
    assert "real/esc_menu/title_real" in screens["esc_menu"]["anchors"]


def test_esc_menu_anchor_has_a_clean_discrimination_window() -> None:
    """判别力必须来自实测（正样本最低 > 负样本最高），否则这个锚点不该接进图。"""
    probe = json.loads(PROBE.read_text(encoding="utf-8"))
    info = probe["candidates"]["esc_menu"]
    assert info["positive_min"] is not None and info["negative_max"] is not None
    assert info["negative_max"] < info["positive_min"], (
        f"esc_menu 标题锚点没有干净窗口：负样本 {info['negative_max']} / 正样本 {info['positive_min']}")
    assert info["margin"] >= 0.2, info["margin"]


def test_dialog_enter_candidate_was_rejected_with_evidence() -> None:
    """dialog 的『Enter』候选**被否掉**：负样本同样高分（世界帧里也弹对话），不能当排他锚点。"""
    probe = json.loads(PROBE.read_text(encoding="utf-8"))
    info = probe["candidates"]["dialog"]
    assert info["window_ok"] is False
    assert info["usable"] is False
    # 窗口宽度不足 0.05 → 等于没有区分力（世界帧里也弹对话提示）
    assert info["margin"] < 0.05, info["margin"]
