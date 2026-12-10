"""G12：三个"原本零真实锚点"的界面必须有真实标题锚点，并且真的能命中。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import pytest

ROOT = Path(__file__).resolve().parents[1]
REAL_INDEX = ROOT / "assets" / "templates" / "real" / "index.yaml"
PROBE = ROOT / "data" / "reports" / "round16" / "_probe_title_templates.json"

#: screen -> (模板 id, 标题文字, 负对照帧)
ANCHORS = {
    "mail": ("real/mail/title_real", "邮箱", "world"),
    "daily_training": ("real/daily_training/title_real", "每日实训", "mail"),
    "daily_reward": ("real/daily_reward/title_real", "获得物品", "mail"),
}


def _entries() -> dict:
    import yaml

    index = yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8")) or {}
    return {item["template_id"]: item for item in index.get("templates") or []}


def _require_local_assets() -> None:
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板素材（assets/templates/real/ 按 .gitignore 不入库）")
    if not (ROOT / "data" / "real_frames").is_dir():
        pytest.skip("本地没有真实帧（data/real_frames/ 按 .gitignore 不入库）")


def test_title_anchors_are_registered() -> None:
    _require_local_assets()
    entries = _entries()
    for screen_id, (template_id, text, _neg) in ANCHORS.items():
        assert template_id in entries, f"{template_id} 未登记"
        entry = entries[template_id]
        assert entry["screen_id"] == screen_id
        assert entry["text"] == text
        assert Path(entry["path"]).is_file()


def test_title_anchors_are_wired_into_the_screen_graph() -> None:
    """界面图接线不依赖本地素材，任何克隆都能跑。"""
    import yaml

    data = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))["screens"]
    for screen_id, (template_id, _text, _neg) in ANCHORS.items():
        assert template_id in data[screen_id]["anchors"], f"{screen_id} 没挂上 {template_id}"
    # 原本带 mock 必需锚点的界面，真实渲染也要能过"必需锚点"这道闸
    required = data["daily_reward"]["required_anchors"]
    assert "real/daily_reward/title_real" in required


def test_title_anchor_discrimination_is_measured() -> None:
    """判别力必须来自实测（round16 探针），不能凭感觉。"""
    probe = json.loads(PROBE.read_text(encoding="utf-8"))["candidates"]
    for screen_id, (_template_id, text, _neg) in ANCHORS.items():
        info = probe[screen_id]
        assert info["text"] == text
        assert info["own_min"] is not None and info["own_min"] >= 0.95, (
            f"{screen_id} 自有帧最低分 {info['own_min']} 不足 0.95")
        # 负对照只用**带标签且标签不同**的帧；语料里大量无标签帧是同一画面的其它副本
        # （live_session / 用户导入），它们命中是同屏副本，不算误命中。
        labeled_negative = info["other_labeled_max"]
        assert labeled_negative is not None and labeled_negative < 0.9, (
            f"{screen_id} 在其它**带标签**界面上最高 {labeled_negative}，越过 0.9 阈值")
        assert info["own_min"] is not None and info["own_min"] > labeled_negative


def test_title_anchor_hits_heldout_frames_and_not_others() -> None:
    """现场复核：目标帧命中、其它界面不命中。"""
    _require_local_assets()
    from astralpilot.core.types import Frame
    from astralpilot.perception.assets import AssetStore
    from astralpilot.perception.matcher import TemplateMatcher

    store = AssetStore(namespaces=("mock", "real"))
    store.load_index(force=True)
    matcher = TemplateMatcher(store)
    frames = {
        "mail": ROOT / "data/real_frames/mail_live_20261130/m2_02_after_cancel.png",
        "daily_training": ROOT / "data/real_frames/daily_training_live_20261130/hs_03_base.png",
        "daily_reward": ROOT / "data/real_frames/daily_reward_live_20261130/dp_04_popup.png",
    }
    negatives = {
        "mail": ROOT / "data/real_frames/world_live_20261130/smart_00.png",
        "daily_training": ROOT / "data/real_frames/mail_live_20261130/m2_00_mail.png",
        "daily_reward": ROOT / "data/real_frames/mail_live_20261130/m2_00_mail.png",
    }
    for screen_id, (template_id, _text, _neg) in ANCHORS.items():
        positive = frames[screen_id]
        negative = negatives[screen_id]
        if not positive.exists() or not negative.exists():
            pytest.skip(f"缺少复核帧：{positive} / {negative}")
        for path, expect_hit in ((positive, True), (negative, False)):
            image = cv2.imread(str(path))
            assert image is not None
            hits = matcher.match_one(Frame(image=image), template_id)
            score = max((h.score for h in hits), default=0.0)
            if expect_hit:
                assert score >= 0.9, f"{screen_id} 未命中 {template_id}（{score:.4f}）"
            else:
                assert score < 0.9, f"{screen_id} 在 {path.name} 上误命中（{score:.4f}）"
