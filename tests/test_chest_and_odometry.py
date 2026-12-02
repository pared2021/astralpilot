"""chest 攻坚的回归测试：mockgame 开箱动画锁 + Navigator 里程计/前沿探索。

两个真实失败的固化：
1. 双宝箱静默同开（e2e chest 9/10）：开箱动画中第二次交互把 _pending_chest 覆盖，
   物理开了 10 个箱、计数只记 9 个。修复 = 动画期间交互无效（真实游戏锁定行为）。
2. 探索在世界边缘震荡：无记忆螺旋漂到边界后沿边界震荡 ~100 步直到预算耗尽。
   修复 = 航位推算 + 覆盖格 + 前沿探索 + 撞墙记账。
"""

from __future__ import annotations

import math

import pytest

from astralpilot.core.types import Action


# ------------------------------------------------------------------ #
# mockgame：开箱动画锁
# ------------------------------------------------------------------ #
@pytest.fixture()
def chest_env():
    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=3, width=640, height=360, scenario="chest")
    env.reset()
    env.force_screen("world")
    w = env.world
    # 把两个宝箱摆到玩家脚边（都在交互半径内），其余搬远，排除干扰
    for i, c in enumerate(w.chests):
        if i < 2:
            c.x, c.y = w.px + 1.0 + i, w.py
            c.opened = False
        else:
            c.x, c.y = w.px + 200.0, w.py + 200.0
    return env


def test_chest_anim_locks_second_interact(chest_env) -> None:
    """动画进行中第二次交互必须无效，且不得覆盖待结算的宝箱。"""
    env = chest_env
    w = env.world
    c0, c1 = w.chests[0], w.chests[1]

    env.step(Action.press("f", reason="开第一个箱"))
    assert c0.opened, "第一次交互应开启 chest0"

    env.step(Action.press("f", reason="动画中再交互"))
    assert not c1.opened, "开箱动画中角色被锁定，第二个箱不能被静默打开"

    env.step(Action.wait_for(0.6, reason="等动画播完"))
    assert env.progress["chests_opened"] == 1
    assert env.screen_id == "chest_reward"
    env.force_screen("world")

    env.step(Action.press("f", reason="开第二个箱"))
    assert c1.opened
    env.step(Action.wait_for(0.6, reason="等动画播完"))
    assert env.progress["chests_opened"] == 2, "两次开箱必须各计一次，不得静默丢失"


# ------------------------------------------------------------------ #
# Navigator：里程计
# ------------------------------------------------------------------ #
def test_odometry_integrates_walk_and_turn() -> None:
    from astralpilot.cognition.navigator import Navigator

    nav = Navigator()
    nav._last_cmd = ("walk", ["w"], 1.0, 0)
    nav._integrate(scene_moved=5.0)          # 画面动了：正常积分
    assert nav._odo[0] == pytest.approx(0.0, abs=1e-6)
    assert nav._odo[1] == pytest.approx(6.0)  # 朝北(0°)走 1s×6m/s

    nav._last_cmd = ("turn", 64)              # 64px ÷ 6.4px/° = 10°
    nav._integrate(scene_moved=0.0)
    assert nav._odo[2] == pytest.approx(10.0)

    nav._last_cmd = ("walk", ["w"], 1.0, 0)
    nav._integrate(scene_moved=5.0)
    assert nav._odo[0] == pytest.approx(6 * math.sin(math.radians(10)), abs=1e-6)
    assert nav._odo[1] == pytest.approx(6 + 6 * math.cos(math.radians(10)), abs=1e-6)
    assert nav._last_cmd is None, "指令必须一次性消费，防止重复积分"


def test_collision_freezes_odometry() -> None:
    from astralpilot.cognition.navigator import Navigator

    nav = Navigator()
    nav._visited.add((0, 0))
    nav._last_cmd = ("walk", ["w"], 1.0, 0)
    nav._integrate(scene_moved=0.0)           # 指令前进但画面没动 = 撞墙
    assert nav._odo == [0.0, 0.0, 0.0], "撞墙不得积分（防幻影漂移）"
    assert nav.stats["collisions"] == 1
    assert nav._collision_flag is True


def test_frontier_blocked_after_repeated_bumps() -> None:
    """朝同一前沿格连撞 3 次后必须判不可达并换目标（边界震荡的根治）。"""
    from astralpilot.cognition.navigator import Navigator

    nav = Navigator()
    nav._visited.add((0, 0))
    first = nav._nearest_frontier()
    assert first is not None

    for _ in range(3):
        nav._collision_flag = True
        nav._frontier_target = first
        nav.explore(None)
    assert first in nav._blocked
    assert nav._nearest_frontier() != first


def test_frontier_explore_prefers_unvisited_cell() -> None:
    """有前沿格时探索必须是"走向代价最小的未覆盖格"，而不是无记忆螺旋。

    α=0（纯贪心）时就是"最近前沿"；这里显式固定 α=0 测机制本身，
    默认 α=1 的"由内向外"偏好另有 test_frontier_home_weight_biases_inward。
    """
    from astralpilot.cognition.navigator import Navigator, NavigatorConfig

    nav = Navigator(NavigatorConfig(frontier_home_weight=0.0))
    # 机器人位于格 (0,0) 中心（cs=12 -> (6,6)），东西南三格已覆盖 → 唯一最近前沿是正北的 (0,1)
    nav._visited.update({(0, 0), (1, 0), (-1, 0), (0, -1)})
    nav._odo[:] = [6.0, 6.0, 0.0]              # 朝北，位于格心
    act = nav.explore(None)
    assert nav._frontier_target == (0, 1)
    assert act.kind.value == "hold_move" and act.keys == ["w"], "已对准唯一前沿格，应直接前进"
    assert nav.stats["frontier_walks"] == 1
    assert nav._last_cmd == ("walk", ["w"], nav.cfg.explore_stride, 0), "前进指令必须登记进里程计"

    # 朝向偏离前沿格时应先转向
    nav2 = Navigator(NavigatorConfig(frontier_home_weight=0.0))
    nav2._visited.update({(0, 0), (1, 0), (-1, 0), (0, -1)})
    nav2._odo[:] = [6.0, 6.0, 180.0]           # 朝南，前沿在正北 180° 外
    act2 = nav2.explore(None)
    assert act2.kind.value == "move", "背对前沿格应先转向"
    assert nav2._last_cmd[0] == "turn"


def test_frontier_home_weight_biases_inward() -> None:
    """默认 α=1：代价 = 距机器人 + 距出生点，覆盖由内向外紧凑扩张。

    纯贪心（α=0）在 seed=1 实测一路远征到世界角落、出生点西侧 25m 的宝箱从未覆盖；
    α=1 时同一局面下 (-1,-1)（朝出生点方向，代价 25.5）优先于 (0,1)（向外，代价 31.0）。
    """
    from astralpilot.cognition.navigator import Navigator

    nav = Navigator()                          # 默认 frontier_home_weight=1.0
    assert nav.cfg.frontier_home_weight == 1.0
    nav._visited.update({(0, 0), (1, 0), (-1, 0), (0, -1)})
    nav._odo[:] = [6.0, 6.0, 0.0]
    assert nav._nearest_frontier() == (-1, -1)
    act = nav.explore(None)
    # 目标在左后 135°，应先转向而不是直走
    assert act.kind.value == "move" and nav._last_cmd[0] == "turn"


def test_chest_subgoal_budget_covers_interrupts() -> None:
    """子目标步数上限必须 > 探索预算 + 打断开销（预算口径回归）。

    探索预算只数 world/interact_prompt 步，而子目标上限数**全部**步。
    seed=1 实测每 260 世界步约 70 步打断（战斗/对话/结算/加载）；
    旧 +60 余量使 320 步上限先触顶，12 箱全开仍判"子目标未达成"（e2e 2/5）。
    """
    from astralpilot.tasks.base import TaskContext
    from astralpilot.tasks.chest import ChestTask

    task = ChestTask()
    ctx = TaskContext(task_id="chest", task=task)
    hunt = next(s for s in task.subgoals(ctx) if s.name == "探测并开启宝箱")
    assert hunt.max_steps >= task.max_explore_steps + 150, "必须留出打断开销余量"
    assert hunt.timeout >= 600


def test_covered_marking_respects_minimap_range() -> None:
    """覆盖标记必须是"格心在 r_eff 盘内"，而不是"踩到过这个格"。

    r_eff = 30 − 12×0.71 ≈ 21.5m：格心在盘内 => 格内任意点 ≤ 格心距 + 半对角线(8.5) ≤ 30m，曾可见。
    对角格 (1,1) 格心距 17m 在盘内（最远角 25.5m 确实可见）；
    两格外的 (0,2) 格心距 24m 在盘外（其远端超 30m 盲区），必须保持未覆盖 -> 仍是前沿。
    """
    from astralpilot.cognition.navigator import Navigator

    nav = Navigator()
    nav._odo[:] = [6.0, 6.0, 0.0]              # 站在格 (0,0) 中心
    nav._mark_covered()
    assert (0, 0) in nav._visited
    assert (0, 1) in nav._visited              # 格心 (6,18)，距 12m ≤ 21.5m
    assert (1, 1) in nav._visited              # 格心 (18,18)，距 17m ≤ 21.5m
    assert (0, 2) not in nav._visited          # 格心 (6,30)，距 24m > 21.5m
    f = nav._nearest_frontier()
    assert f is not None and f != (0, 1)
