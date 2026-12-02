"""轮次 20 验收：小地图双约定 + 转向校准双源观测。

north-up（真实游戏约定，RESEARCH §4.1 源码证据）：实体点角 = 绝对方位，扇形随 heading 旋转；
heading-up（合成旧约定，保留为鲁棒性对照）：实体点角 = 相对方位，扇形固定朝上。
Navigator 须在线判别约定并把方位统一换算成相对值再伺服；
TurnCalibrator 在两种约定下都应拿到有效样本（north-up 扇形航向差 / heading-up 静态目标方位差）。
"""
from __future__ import annotations

from astralpilot.cognition.navigator import Navigator
from astralpilot.core.types import Action, ActionKind, Frame
from mockgame.env import MockHSREnv


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _ref_env(north: bool) -> MockHSREnv:
    env = MockHSREnv(seed=5, scenario="farming", minimap_north_up=north)
    env.reset()
    env.force_screen("world")
    w = env.world
    foe = w.enemies[0]
    w.chests.clear()
    w.harvests.clear()
    w.npcs.clear()
    w.warps.clear()
    w.enemies.clear()
    w.enemies.append(foe)
    foe.alive = True
    foe.x, foe.y = w.px + 12.0, w.py   # 正东 12m 参照点
    env.progress["main_story_finished"] = True
    return env


def _scan(nav: Navigator, env: MockHSREnv):
    return nav.scan(Frame(image=env.render(), source="synthetic"))


def _warmup_convention(nav: Navigator, env: MockHSREnv) -> None:
    """约定判别需要一次真实转向观测：发转向指令→环境步进→再扫描。"""
    nav._last_cmd = None
    _scan(nav, env)
    act = nav.turn_to(40.0)
    assert act.kind is ActionKind.MOVE
    obs = env.step(act)
    nav.scan(Frame(image=obs.frame, source="synthetic"))


def test_north_up_converts_bearing_to_relative():
    env = _ref_env(True)
    nav = Navigator()
    w = env.world
    _warmup_convention(nav, env)
    assert nav.convention == "north"
    for heading in (0.0, 90.0, 200.0):
        w.heading = heading
        nav._last_cmd = None
        snap = _scan(nav, env)
        t = snap.nearest("enemy")
        assert t is not None, f"heading={heading} 未检出敌人光点"
        want = _wrap(w.bearing_to(w.enemies[0].x, w.enemies[0].y) - heading)
        assert abs(_wrap(t.bearing - want)) < 8, (heading, t.bearing, want)
        assert snap.heading is not None, "north-up 扇形应能估出航向"
        assert abs(_wrap(snap.heading - heading)) < 10, (heading, snap.heading)
    # 伺服方向 sanity：heading=0、敌在正东 → 应向右转（dx>0），而不是"已对准"
    w.heading = 0.0
    nav._last_cmd = None
    snap = _scan(nav, env)
    act = nav.approach(snap, "enemy")
    assert act is not None and act.kind is ActionKind.MOVE and act.dx > 0


def test_heading_up_keeps_relative_bearing():
    env = _ref_env(False)
    nav = Navigator()
    w = env.world
    _warmup_convention(nav, env)
    assert nav.convention == "heading"
    for heading in (0.0, 90.0, 200.0):
        w.heading = heading
        nav._last_cmd = None
        snap = _scan(nav, env)
        t = snap.nearest("enemy")
        assert t is not None, f"heading={heading} 未检出敌人光点"
        want = _wrap(w.bearing_to(w.enemies[0].x, w.enemies[0].y) - heading)
        assert abs(_wrap(t.bearing - want)) < 8, (heading, t.bearing, want)
    w.heading = 0.0
    nav._last_cmd = None
    snap = _scan(nav, env)
    act = nav.approach(snap, "enemy")
    assert act is not None and act.kind is ActionKind.MOVE and act.dx > 0


def test_calibrator_samples_under_both_conventions():
    for north in (True, False):
        env = _ref_env(north)
        nav = Navigator()
        env.world.heading = 0.0
        nav._last_cmd = None
        _scan(nav, env)
        for _ in range(3):
            act = nav.turn_to(40.0)   # 相对方位 40° → 必发转向指令
            assert act.kind is ActionKind.MOVE
            obs = env.step(act)
            nav.scan(Frame(image=obs.frame, source="synthetic"))
        rep = nav.calib.report()
        assert rep["samples"] >= 2, (north, rep)
        assert 4.0 <= rep["px_per_deg"] <= 9.0, (north, rep)
        assert nav.convention == ("north" if north else "heading"), (north, nav.convention)