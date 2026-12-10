"""G8：真实标题屏（登录界面）必须能被识别，且不得在其他真实画面误命中。

背景：冻结干净集 17 帧里 12 帧是游戏真实标题屏（label=login），但界面图的 login 节点
此前**只有 mock 锚点**，真实画面必然落 unknown/world → 12/17 必然判错（clean top-1 17.6%）。

本文件锁住五件事：
1. 界面图 login 节点确实挂上了这两个真实锚点（生成脚本是单一来源）——**这一条不依赖本地素材，任何克隆都能跑**；
2. 真实模板素材与索引登记齐全；
3. 在**非模板来源帧**上模板命中（功能证据）；
4. 在其它真实画面上不命中（负对照）；
5. 在错窗桌面帧上不命中（负对照）。

注意：12 张登录帧互为近重复（同会话 dHash ≤8），因此第 3 条只是功能证据，
不能当作跨会话泛化证据（泛化属 F 的采集范围）。

**clean clone 口径**（round14 修）：`assets/templates/real/`、`data/real_frames/`、
`data/real_captures/` 都按 .gitignore 不入库，所以依赖本地素材的用例必须 skip，
不能让干净克隆/CI 变红（独立复核在 round13 上实测到 4 条新增失败）。
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.core.types import Frame
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.matcher import TemplateMatcher

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"
REAL_INDEX = ROOT / "assets" / "templates" / "real" / "index.yaml"
LOGIN_DIR = ROOT / "data" / "real_frames" / "login_live_20261129"
WRONG_DIR = ROOT / "data" / "real_captures"
LOGIN_TEMPLATES = ("real/login/icon_update_real", "real/login/icon_logout_real")
# 模板裁剪自这张帧，它不能同时充当"命中"的测试样本
TEMPLATE_SOURCE = "frame_00_initial.png"


def _require_local_assets() -> None:
    """真实素材按 .gitignore 只在本地存在；缺失就跳过，不能让干净克隆变红。"""
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板素材（assets/templates/real/ 按 .gitignore 不入库）")
    if not LOGIN_DIR.is_dir():
        pytest.skip("本地没有真实登录帧（data/real_frames/ 按 .gitignore 不入库）")


def _store() -> AssetStore:
    store = AssetStore(namespaces=("mock", "real"))
    store.load_index(force=True)
    return store


def _frames() -> list[dict]:
    return json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]


def _load(path: str) -> Frame:
    image = cv2.imread(path)
    assert image is not None, f"读不出真实帧：{path}"
    return Frame(image=image)


def _hit_scores(matcher: TemplateMatcher, frame: Frame, template_id: str) -> list[float]:
    return [hit.score for hit in matcher.match_one(frame, template_id)]


def test_screen_graph_login_node_carries_real_anchors() -> None:
    """界面图接线（只读入库文件，任何克隆都能跑）。"""
    import yaml

    data = yaml.safe_load((ROOT / "assets/screens/screens.yaml").read_text(encoding="utf-8"))
    anchors = data["screens"]["login"]["anchors"]
    for template_id in LOGIN_TEMPLATES:
        assert template_id in anchors, f"login 节点没挂上真实锚点：{template_id}"


def test_real_login_templates_are_registered_and_present() -> None:
    _require_local_assets()
    import yaml

    index = yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8"))
    entries = {item["template_id"]: item for item in index["templates"]}
    for template_id in LOGIN_TEMPLATES:
        assert template_id in entries, f"真实模板未登记：{template_id}"
        path = Path(entries[template_id]["path"])
        assert path.is_file(), f"真实模板文件缺失：{path}"
        assert entries[template_id]["screen_id"] == "login"
    thresholds = yaml.safe_load((ROOT / "assets/templates/thresholds.yaml").read_text(encoding="utf-8"))
    for template_id in LOGIN_TEMPLATES:
        assert template_id in thresholds["thresholds"]


def test_login_templates_hit_real_title_frames() -> None:
    _require_local_assets()
    store = _store()
    matcher = TemplateMatcher(store)
    targets = [f for f in _frames()
                if f["label"] == "login" and Path(f["path"]).name != TEMPLATE_SOURCE]
    assert targets, "冻结集里没有可用的登录帧"
    for record in targets:
        frame = _load(record["path"])
        for template_id in LOGIN_TEMPLATES:
            scores = _hit_scores(matcher, frame, template_id)
            assert scores and max(scores) >= 0.9, (
                f"{Path(record['path']).name} 上 {template_id} 未命中（最高 {max(scores) if scores else None}）")


def test_login_templates_do_not_fire_on_other_real_screens() -> None:
    """负对照：其它真实画面上不得命中登录锚点。"""
    _require_local_assets()
    store = _store()
    matcher = TemplateMatcher(store)
    negatives = [f for f in _frames() if f["label"] != "login"]
    assert negatives, "缺少负对照样本"
    for record in negatives:
        frame = _load(record["path"])
        for template_id in LOGIN_TEMPLATES:
            scores = _hit_scores(matcher, frame, template_id)
            assert not scores or max(scores) < 0.9, (
                f"{record['label']} 帧上 {template_id} 误命中（{max(scores)}）")


def test_login_templates_do_not_fire_on_wrong_window_frames() -> None:
    """负对照：抓错窗口的桌面截图上不得命中登录锚点。"""
    _require_local_assets()
    wrong = sorted(WRONG_DIR.glob("*/*/frame.png"))
    if not wrong:
        pytest.skip("本地没有错窗桌面帧（data/real_captures/ 按 .gitignore 不入库）")
    store = _store()
    matcher = TemplateMatcher(store)
    for path in wrong:
        frame = _load(str(path))
        for template_id in LOGIN_TEMPLATES:
            scores = _hit_scores(matcher, frame, template_id)
            assert not scores or max(scores) < 0.9, (
                f"错窗帧 {path.parent.parent.name} 上 {template_id} 误命中（{max(scores)}）")


def test_login_template_source_frame_is_excluded_from_heldout() -> None:
    """模板来源帧必须被标出来，避免把自证当泛化。"""
    source = [f for f in _frames() if Path(f["path"]).name == TEMPLATE_SOURCE]
    assert source, "找不到模板来源帧，测试口径需要更新"
    assert source[0]["label"] == "login"


def test_real_title_frame_is_decided_as_login_end_to_end() -> None:
    """产品级断言：真实标题屏帧经"模板 -> 融合 -> 界面判定"必须判成 login。

    这条锁的是 G8 的真正价值：此前模板命中 1.000 也会被"必需锚点缺失"一票否决成 unknown。
    """
    _require_local_assets()
    from astralpilot.cognition.screens import ScreenGraph
    from astralpilot.cognition.state import FusionConfig, StateEstimator
    from astralpilot.core.types import Perception

    store = _store()
    matcher = TemplateMatcher(store)
    graph = ScreenGraph.from_yaml(sorted((ROOT / "assets/screens").glob("*.yaml")))
    estimator = StateEstimator(graph, FusionConfig())

    target = [f for f in _frames()
              if f["label"] == "login" and Path(f["path"]).name != TEMPLATE_SOURCE][0]
    frame = _load(target["path"])
    hits = matcher.match_many(frame)
    estimate = estimator.estimate(Perception(frame, templates=hits))
    assert estimate.screen_id == "login", (estimate.screen_id, estimate.reason)
    assert estimate.known, estimate.reason


def test_other_real_frames_are_not_decided_as_login() -> None:
    """负对照（界面级）：其它真实画面不得被判成登录界面。"""
    _require_local_assets()
    from astralpilot.cognition.screens import ScreenGraph
    from astralpilot.cognition.state import FusionConfig, StateEstimator
    from astralpilot.core.types import Perception

    store = _store()
    matcher = TemplateMatcher(store)
    graph = ScreenGraph.from_yaml(sorted((ROOT / "assets/screens").glob("*.yaml")))
    estimator = StateEstimator(graph, FusionConfig())

    for record in [f for f in _frames() if f["label"] != "login"]:
        frame = _load(record["path"])
        hits = matcher.match_many(frame)
        estimate = estimator.estimate(Perception(frame, templates=hits))
        assert estimate.screen_id != "login", (record["label"], estimate.reason)