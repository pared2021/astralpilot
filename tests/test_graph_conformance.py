"""界面图 ↔ mock 真值 的一致性回归测试。

踩过的坑（实测代价：三个任务 0% 目标达成、共 6 分钟无效跑批）：
1. mock 里 `esc_menu` 的 `key_esc`/`click_btn_back` 目标是 `'*'`（回到打开它的界面），
   生成器却一律落成 `world`。规划器据此以为"在 esc_menu 按 ESC 能回大世界"，
   实际回到了 main_menu —— 计划与观测长期不一致。
2. 任务层又在 main_menu 上硬编码 `press("esc")`（把枢纽界面当成了游戏内暂停菜单），
   于是 main_menu→esc_menu→main_menu 死循环，永远进不了大世界。

这两条都不是"识别错了"，识别准确率当时是 100%。所以必须有独立的结构性断言。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.core.config import ASSETS_DIR

TASKS_DIR = Path(__file__).resolve().parents[1] / "astralpilot" / "tasks"


@pytest.fixture(scope="module")
def graph() -> ScreenGraph:
    g = ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])
    assert len(g), "界面图为空，请先运行 scripts/build_screen_graph.py"
    return g


@pytest.fixture(scope="module")
def specs() -> dict:
    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0)
    env.reset()
    return dict(env.specs)


def _parents(graph: ScreenGraph) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {sid: set() for sid in graph.ids()}
    for src in graph.ids():
        for e in graph.require(src).edges:
            if not e.passive and e.target in out and e.target != src:
                out[e.target].add(src)
    return out


def test_concrete_goto_targets_exist_in_graph(graph: ScreenGraph, specs: dict) -> None:
    """mock 里每一条确定的转移，界面图必须有对应的边（否则寻路会绕远或失败）。"""
    missing: list[str] = []
    for sid, spec in specs.items():
        node = graph.get(sid)
        if node is None:
            continue
        have = {e.target for e in node.edges}
        for name, target in (getattr(spec, "goto", {}) or {}).items():
            if target in ("*", "") or target not in graph:
                continue
            if target not in have:
                missing.append(f"{sid}.{name}->{target}")
    assert not missing, f"界面图缺少 mock 中真实存在的转移边: {missing[:12]}"


def test_star_back_edges_point_to_openers(graph: ScreenGraph, specs: dict) -> None:
    """`'*'` 返回边必须至少能回到一个"打开它的界面"，不能只有默认落点。"""
    parents = _parents(graph)
    bad: list[str] = []
    for sid, spec in specs.items():
        node = graph.get(sid)
        if node is None:
            continue
        star_actions = [n for n, t in (getattr(spec, "goto", {}) or {}).items() if t == "*"]
        if not star_actions:
            continue
        pars = parents.get(sid, set())
        if len(pars) < 2:
            continue  # 只有一个来源界面时默认落点就够了
        targets = {e.target for e in node.edges if not e.passive}
        if targets & pars:
            continue
        # 例外：loading 这类界面里 `'*'` 动作只能落成自环等待，
        # "落到哪"由被动边（arrive_*）表达；只要被动边覆盖了任一来源界面就算建模正确。
        if {e.target for e in node.edges if e.passive} & pars:
            continue
        bad.append(f"{sid}(父界面={sorted(pars)}, 图中主动落点={sorted(targets)})")
    assert not bad, f"这些界面的返回边不指向任何打开它的界面: {bad}"


def test_no_task_presses_esc_on_main_menu() -> None:
    """任务层不得在 main_menu 上按 ESC —— 那只会打开 esc_menu，形成死循环。"""
    offenders: list[str] = []
    for py in sorted(TASKS_DIR.glob("*.py")):
        lines = py.read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(lines):
            if not re.search(r'sid\s*(==|in)\s*.*"main_menu"', ln):
                continue
            block = "\n".join(lines[i:i + 8])
            if re.search(r'press\(\s*["\']esc["\']', block):
                offenders.append(f"{py.name}:{i + 1}")
    assert not offenders, f"main_menu 上硬编码 ESC 的位置: {offenders}"


def test_main_menu_can_reach_world_in_one_active_hop(graph: ScreenGraph) -> None:
    """从枢纽界面进大世界必须是 1 跳主动边（点「开始探索」），而不是靠按键瞎试。"""
    path = graph.path("main_menu", "world")
    assert path[:2] == ["main_menu", "world"], f"main_menu->world 不是直达: {path}"
    edges = graph.actions_along("main_menu", "world")
    assert edges, "找不到 main_menu->world 的可执行边"
    first = edges[0][0]
    assert not first.passive, f"进入大世界的第一条边是被动的({first.name})，规划器只会干等"
    assert first.kind != "key", f"进入大世界不应依赖按键 {first.key!r}（mock 里 main_menu 无此转移）"


def test_every_edge_template_is_matchable_on_its_screen(graph: ScreenGraph) -> None:
    """界面上的每个可点控件，都必须能在"身处该界面"时被匹配到。

    判别力审计会剪掉跨界面误命中的锚点，但同一个模板常常正是该界面的点击目标；
    候选集若只由锚点构成，剪枝就会连带把控件"变成不可点"（实测 daily 打不开签到）。
    """
    missing: list[str] = []
    for sid in graph.ids():
        node = graph.require(sid)
        cands = set(graph.candidate_templates([sid], expand=0))
        for e in node.edges:
            if e.template_id and e.template_id not in cands:
                missing.append(f"{sid}.{e.name}->{e.template_id}")
    assert not missing, f"这些出边模板不在本界面候选集里，等于点不到: {missing[:12]}"


def test_interact_prompt_is_not_dismissible(graph: ScreenGraph) -> None:
    """交互提示是"机会"不是"遮挡"：规划器不得把它当弹窗盲关。

    实测 chest 任务在 world 里对准宝箱后，连续 56 步执行"盲关叠加层 interact_prompt"
    （点右上角 1795,135），每步奖励 -0.70，chests_opened 始终为 0。
    """
    prompt = graph.require("interact_prompt")
    assert prompt.overlay, "interact_prompt 应当仍被标记为叠加层（primary 口径需要它）"
    assert not prompt.dismiss, "interact_prompt 必须标记为不可盲关"
    for sid in ("popup", "network_error"):
        assert graph.require(sid).dismiss, f"{sid} 是真遮挡，必须可被关闭"
