"""真实 task_menu 节点、已验证入口和只读任务决策回归。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import ActionKind, Frame, OcrHit, Perception, Rect, TemplateHit
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import SubGoal, TaskContext
from astralpilot.tasks.daily import DailyTask


@pytest.fixture(scope="module")
def graph() -> ScreenGraph:
    paths = sorted((ASSETS_DIR / "screens").glob("*.yaml"))
    return ScreenGraph.from_yaml(paths)


@pytest.fixture(scope="module")
def real_store() -> AssetStore:
    store = AssetStore(root=ASSETS_DIR / "templates", namespaces=("real",))
    store.load_index(force=True)
    return store


def _perception(*, template_id: str = "", texts: tuple[str, ...] = ()) -> Perception:
    templates = []
    if template_id:
        templates.append(TemplateHit(template_id, Rect(30, 20, 240, 90), 0.99))
    return Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        templates=templates,
        texts=[OcrHit(text, Rect(20 + i * 10, 20, 180, 30), 0.99) for i, text in enumerate(texts)],
    )


def test_task_menu_is_explicit_real_only_node(graph):
    node = graph.require("task_menu")
    assert node.meta["real_only"] is True
    assert node.meta["entry_verified"] == "iteration130"
    assert node.meta["daily_training_entry_verified"] is False
    assert node.required_anchors == []
    assert node.needs_ocr


def test_phone_menu_task_entry_and_return_are_active_edges(graph):
    entry = graph.require("phone_menu").edge("click_btn_tasks_real")
    assert entry is not None
    assert entry.target == "task_menu"
    assert entry.template_id == "real/phone_menu/btn_tasks_real"
    assert not entry.passive
    assert graph.path("phone_menu", "task_menu") == ["phone_menu", "task_menu"]

    back = graph.require("task_menu").edge("key_esc")
    assert back is not None
    assert back.target == "phone_menu"
    assert back.kind == "key" and back.key == "esc"
    assert graph.path("task_menu", "phone_menu") == ["task_menu", "phone_menu"]


def test_task_menu_has_no_unverified_daily_training_edge(graph):
    assert graph.require("task_menu").edge_to("daily_training") is None


def test_task_menu_title_template_is_recognized(graph):
    estimate = StateEstimator(graph).estimate(
        _perception(template_id="real/task_menu/title_real"),
    )
    assert estimate.screen_id == "task_menu"
    assert estimate.known is True
    assert estimate.sources["template"] >= 0.85


def test_task_menu_ocr_semantic_group_is_recognized(graph):
    estimate = StateEstimator(graph).estimate(
        _perception(texts=("任务", "全部任务")),
    )
    assert estimate.screen_id == "task_menu"
    assert estimate.known is True
    assert estimate.sources["ocr_semantic"] is True


def test_daily_task_uses_verified_real_task_entry(real_store):
    task = DailyTask(store=real_store)
    ctx = TaskContext(
        task_id="daily",
        task=task,
        screen_id="phone_menu",
        subgoal=SubGoal(name="打开每日实训", screen_id="daily_training"),
        perception=_perception(texts=("任务",)),
    )
    ctx.perception.templates.append(
        TemplateHit("real/phone_menu/btn_tasks_real", Rect(1545, 810, 180, 130), 0.99),
    )
    decision = task.handle_screen(ctx)
    assert decision is not None
    assert decision.action.kind is ActionKind.CLICK
    assert (decision.action.x, decision.action.y) == (1635, 875)
    assert ctx.progress == {}


def test_generator_preserves_ocr_semantic_and_exclude_groups():
    from scripts.build_screen_graph import build

    screens = build()
    assert screens["phone_menu"]["ocr_semantic_groups"] == [
        ["指南", "导航", "任务"],
        ["短信", "跃迁", "角色"],
        ["商店", "好友", "委托"],
    ]
    assert ["每日实训", "前往"] in screens["daily_training"]["ocr_semantic_groups"]
    assert "前往" not in screens["daily_training"]["keywords"]
    assert screens["main_menu"]["ocr_exclude_groups"] == [
        ["背包", "光锥"],
        ["背包", "强化", "详情"],
        ["背包", "分解"],
    ]
    assert screens["stamina_farm"]["ocr_exclude_groups"] == screens["main_menu"]["ocr_exclude_groups"]
    assert screens["world"]["anchors"]["real/world/poi_currency_wars"] == 1.0
    assert screens["interact_prompt"]["anchors"]["real/interact_prompt/btn_currency_wars"] == 1.0
    assert screens["map"]["anchors"]["real/map/title_real"] == 1.0
    assert "星轨航图" in screens["map"]["keywords"]
    assert ["星轨航图", "导航"] in screens["map"]["ocr_semantic_groups"]
    task_menu = screens["task_menu"]
    assert not task_menu.get("required_anchors")
    assert task_menu["anchors"]["real/task_menu/tab_02_selected_real"] == 1.0
    assert ["任务", "冒险任务"] in task_menu["ocr_semantic_groups"]


def test_generated_task_menu_graph_recognizes_all_categories(tmp_path):
    import yaml

    from astralpilot.cognition.state import StateEstimator
    from astralpilot.perception.task_menu import CATEGORIES
    from scripts.build_screen_graph import build

    screens = build()
    path = tmp_path / "screens.yaml"
    path.write_text(yaml.safe_dump({"screens": screens}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    graph = ScreenGraph.from_yaml([path])
    estimator = StateEstimator(graph)
    for category_id, meta in CATEGORIES.items():
        templates = []
        if meta["template_id"]:
            templates.append(TemplateHit(meta["template_id"], Rect(0, 0, 80, 100), 0.99))
        perception = Perception(
            Frame(np.zeros((1080, 1920, 3), np.uint8)),
            templates=templates,
            texts=[
                OcrHit("任务", Rect(20, 20, 200, 30), 0.99),
                OcrHit(meta["title"], Rect(20, 60, 200, 30), 0.98),
            ],
        )
        estimate = estimator.estimate(perception)
        assert estimate.screen_id == "task_menu", category_id
        assert estimate.known is True, category_id


def test_daily_task_waits_for_manual_daily_training_entry():
    task = DailyTask()
    ctx = TaskContext(
        task_id="daily",
        task=task,
        screen_id="task_menu",
        subgoal=SubGoal(name="打开每日实训", screen_id="daily_training"),
        perception=_perception(template_id="real/task_menu/title_real"),
    )
    decision = task.handle_screen(ctx)
    assert decision is not None
    assert decision.action.kind is ActionKind.WAIT
    assert "每日实训入口尚未验证" in decision.reason
    assert "手动操作" in decision.reason
    assert ctx.progress == {}
    assert not task.is_complete(ctx)
