"""G13：真实模板必须真的接进界面图（不能再有"录了却没用"的孤儿）。"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
REAL_INDEX = ROOT / "assets" / "templates" / "real" / "index.yaml"
SCREENS = ROOT / "assets/screens/screens.yaml"


def _screens() -> dict:
    return yaml.safe_load(SCREENS.read_text(encoding="utf-8"))["screens"]


def test_every_real_template_is_wired_into_a_node() -> None:
    """索引里的每个真实模板都必须挂在某个界面节点上（round17 之前有 14 个是孤儿）。"""
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板索引（assets/templates/real/ 按 .gitignore 不入库）")
    index = yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8")) or {}
    screens = _screens()
    wired = set()
    for node in screens.values():
        wired.update((node.get("anchors") or {}).keys())
    orphans = [item["template_id"] for item in index.get("templates") or []
                if item["template_id"] not in wired]
    assert not orphans, f"这些真实模板没接进界面图：{orphans}"


def test_every_real_template_screen_has_a_node() -> None:
    """模板登记的 screen_id 必须在界面图里存在（travel_stories 之前就没有节点）。"""
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板索引")
    index = yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8")) or {}
    screens = _screens()
    missing = sorted({item.get("screen_id") for item in index.get("templates") or []
                      if item.get("screen_id") and item["screen_id"] not in screens})
    assert not missing, f"这些界面在界面图里没有节点：{missing}"


def test_travel_stories_node_is_wired() -> None:
    """新增的旅情事记节点：真实锚点 + 从手机菜单进入的真实点击边。"""
    screens = _screens()
    assert "travel_stories" in screens
    node = screens["travel_stories"]
    assert "real/travel_stories/title_real" in (node.get("anchors") or {})
    edges = node.get("edges") or {}
    assert "key_esc" in edges and edges["key_esc"]["target"] == "phone_menu"
    phone_edges = screens["phone_menu"].get("edges") or {}
    assert "click_btn_travel_stories_real" in phone_edges
    assert phone_edges["click_btn_travel_stories_real"]["target"] == "travel_stories"


def test_strong_evidence_bar_is_configurable() -> None:
    """强证据门槛必须是配置项（真实模板按 0.80~0.90 标定，不能写死成 mock 时代的 0.85）。"""
    from astralpilot.cognition.state import FusionConfig

    config = FusionConfig()
    assert 0.75 <= config.strong_template_score <= 0.85, config.strong_template_score
