"""大世界导航：视觉伺服（visual servoing）而非录制路线。

**为什么不用录制路线**（同类项目的做法及其短板）：
- ZZZ-OneDragon / StarRailCopilot 都是"录制绝对坐标路点 + 回放按键"，换分辨率、版本地形微调、
  或中途被怪打断就整条路线失效；ASU 用预录 8192x8192 大地图暴力相关定位，体积大且只对固定副本有效。
- 本模块改为**闭环视觉伺服**：从小地图上实时检测目标光点（宝箱/敌人/采集点/传送点），
  转动视角直到目标位于小地图正上方，再前进；每帧重新观测，因此天然抗打断、抗地形变化、跨分辨率。

小地图几何约定：以玩家为中心，画面上方 = 玩家当前朝向的前方（北向），右 = 东。
目标相对方位 bearing = atan2(dx, -dy)（顺时针，0=正前方）。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

import cv2
import numpy as np

from astralpilot.core.logger import get_logger
from astralpilot.core.types import Action, ActionKind, Frame, Rect

log = get_logger("navigator")

#: HSV 颜色范围（H 0~179, S/V 0~255）。真实游戏素材需要用 scripts/calibrate_colors.py 现场标定。
DEFAULT_COLORS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "chest": ((18, 120, 150), (36, 255, 255)),      # 黄
    "enemy": ((0, 120, 120), (10, 255, 255)),        # 红（低段）
    "enemy2": ((170, 120, 120), (179, 255, 255)),    # 红（高段）
    "harvest": ((36, 90, 120), (85, 255, 255)),      # 绿
    "npc": ((95, 90, 120), (128, 255, 255)),         # 蓝
    "warp": ((85, 90, 150), (98, 255, 255)),         # 青
    "objective": ((18, 120, 150), (36, 255, 255)),   # 主线目标（金色）
    "player": ((20, 60, 140), (45, 140, 215)),        # 朝向扇形（alpha 叠加后 BGR≈(107,171,166)）
}

KIND_ALIAS = {"enemy2": "enemy"}


@dataclass
class MinimapTarget:
    kind: str
    dx: float  # 相对小地图中心的像素偏移（右为正）
    dy: float  # 下为正
    dist_px: float = 0.0
    bearing: float = 0.0  # 度，0=正前方，顺时针
    area: float = 0.0
    pos: tuple[int, int] = (0, 0)  # 逻辑坐标下的绝对位置

    @property
    def ahead(self) -> bool:
        """是否已在正前方 ±18 度内（可以直接前进）。"""
        return abs(self.bearing) < 18.0

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "dx": round(self.dx, 1), "dy": round(self.dy, 1),
                "dist_px": round(self.dist_px, 1), "bearing": round(self.bearing, 1),
                "area": round(self.area, 1), "pos": list(self.pos)}


@dataclass
class WorldSnapshot:
    """一次小地图观测的结果。"""

    targets: list[MinimapTarget] = field(default_factory=list)
    heading: float | None = None
    minimap_found: bool = False
    center: tuple[int, int] = (0, 0)
    radius: float = 0.0
    moved: float = 0.0  # 与上一帧相比的画面位移（光流估计），用于卡住检测
    scene_moved: float = 0.0  # 整帧（含滚动地形）帧差：区分"真的动了 / 撞边界没动"
    elapsed_ms: float = 0.0

    def nearest(self, kind: str) -> MinimapTarget | None:
        cands = [t for t in self.targets if t.kind == kind]
        return min(cands, key=lambda t: t.dist_px) if cands else None

    def by_kind(self, kind: str) -> list[MinimapTarget]:
        return sorted([t for t in self.targets if t.kind == kind], key=lambda t: t.dist_px)

    def kinds(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in self.targets:
            out[t.kind] = out.get(t.kind, 0) + 1
        return out


@dataclass
class NavigatorConfig:
    minimap_rect: Rect = field(default_factory=lambda: Rect(30, 30, 260, 260))
    colors: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = field(
        default_factory=lambda: dict(DEFAULT_COLORS))
    min_area: float = 12.0
    max_area: float = 4000.0
    #: 每度视角需要多少像素的鼠标相对位移（可在线学习校准）
    px_per_deg: float = 6.4
    #: 一次转动的最大像素（防止过冲）
    max_turn_px: int = 480
    #: 认为"已对准"的角度容差
    align_tolerance_deg: float = 12.0
    #: 前进一次的时长（秒）
    step_duration: float = 0.55
    #: 距离小于该像素值时认为已到达（改用交互键而不是继续走）
    arrive_px: float = 14.0
    #: "已到达"但交互没成功时，前压一小段的时长（秒）。游戏不会告诉你还差多远，
    #: 只反复按 F 会在差一点点的地方永久空转。
    creep_duration: float = 0.20
    #: 探索模式：每段前进时长与转向角
    explore_stride: float = 0.8
    explore_turn_deg: float = 32.0
    stuck_move_threshold: float = 0.6
    #: 航位推算的步行速度估计（米/秒）。不要求精确：覆盖判定是格粒度的，
    #: 速度误差只造成缓慢漂移，远小于"无记忆螺旋在世界边缘震荡"的损失
    walk_speed_mps: float = 6.0
    #: 覆盖格边长（米）。覆盖判定用"格心距路径 ≤ 小地图半径 − 格半对角线"，
    #: 保证标为已覆盖的格子里任意点都曾落在小地图可见范围内
    cell_size_m: float = 12.0
    #: 小地图世界半径（米）：合成环境 MAP_RANGE_M=30；真实游戏按分辨率标定
    minimap_range_m: float = 30.0
    #: 碰撞判定的整帧差阈值：纯前进指令后帧差低于它 = 撞墙没动（确定性渲染下边界处恰为 0）
    collision_eps: float = 0.6
    #: 前沿探索开关（False 回退旧螺旋扫描，供 A/B 对照）
    frontier_explore: bool = True
    #: 前沿代价 = 距机器人 + α × 距出生点。α=0 是纯贪心"最近前沿"：
    #: 最近的前沿永远在前进方向正前方，覆盖退化成一条射线（实测 seed=1 一路远征到世界角落，
    #: 出生点西侧 25m 的两个宝箱从未被覆盖）。α>0 让覆盖由内向外紧凑扩张
    frontier_home_weight: float = 1.0


class TurnCalibrator:
    """在线学习"鼠标位移 -> 实际转角"的比例（借鉴 OneDragon 的 AngleTurnCompensator）。

    不同分辨率/DPI/游戏灵敏度设置下这个比例不同，硬编码必然出错，所以让它自己收敛。
    """

    def __init__(self, px_per_deg: float = 6.4, lr: float = 0.25) -> None:
        self.px_per_deg = float(px_per_deg)
        self.lr = lr
        self.samples: list[tuple[float, float]] = []  # (期望转角, 实测转角)
        self.calls = 0

    def observe(self, sent_px: float, observed_deg: float) -> None:
        if abs(sent_px) < 20 or abs(observed_deg) < 1.0:
            return
        measured = abs(sent_px) / abs(observed_deg)
        self.samples.append((measured, observed_deg))
        self.calls += 1
        # 指数滑动平均，异常值（打滑/被战斗打断）自动被稀释
        self.px_per_deg = (1 - self.lr) * self.px_per_deg + self.lr * measured
        self.px_per_deg = float(np.clip(self.px_per_deg, 1.0, 40.0))

    def px_for(self, deg: float) -> int:
        return int(round(np.clip(deg * self.px_per_deg, -self_limit(), self_limit())))

    def report(self) -> dict[str, Any]:
        return {"px_per_deg": round(self.px_per_deg, 3), "samples": len(self.samples), "calls": self.calls}


def self_limit() -> float:
    return 1200.0


class Navigator:
    def __init__(self, config: NavigatorConfig | None = None) -> None:
        self.cfg = config or NavigatorConfig()
        self.calib = TurnCalibrator(self.cfg.px_per_deg)
        self._prev_small: np.ndarray | None = None
        self._explore_phase = 0
        self._explore_turns = 0
        self._last_heading: float | None = None
        #: 每种目标各自的"已到达"连击计数。任务每步会依次探测 敌人/采集/宝箱，
        #: 共用一个计数器会被"另一种目标不存在"清零，导致永远只按 F、从不前压
        #: （实测 farming 连续 130 步 harvest 已到达、奖励 -0.2、0 采集）。
        self._arrive_streaks: dict[str, int] = {}
        #: 航位推算（dead reckoning）：[x东, y北, heading 0=北顺时针]，相对出生点的估计位姿。
        #: 曾因地面上没有它，"无目标时的螺旋扫描"漂到世界边缘后沿边界震荡 ~100 步
        #: （剩余宝箱在 130m 外的小地图盲区，随机式覆盖永远走不回去），chest 9/10 判负。
        self._odo: list[float] = [0.0, 0.0, 0.0]
        #: 覆盖记忆：踩过 / 判定不可达（碰撞）的格
        self._visited: set[tuple[int, int]] = set()
        self._blocked: set[tuple[int, int]] = set()
        #: 上一步由 Navigator 发出的运动指令，下一次 scan 时结合帧差积分进里程计
        self._last_cmd: tuple | None = None
        self._prev_scene: np.ndarray | None = None
        #: 小地图约定在线判别结果："north"（真实游戏）/ "heading"（对照）/ None（未判别）
        self.convention: str | None = None
        #: 上一帧光点 (kind, dist_px, 原始bearing)，供 heading-up 下用静态目标方位差做校准观测
        self._prev_targets: list[tuple[str, float, float]] = []
        #: 前沿探索的撞墙记账：朝同一前沿格连撞 3 次 -> 判不可达，换目标
        self._collision_flag = False
        self._frontier_target: tuple[int, int] | None = None
        self._frontier_bumps: dict[tuple[int, int], int] = {}
        self.stats = {"scans": 0, "targets": 0, "turns": 0, "stuck": 0, "total_ms": 0.0,
                      "collisions": 0, "frontier_walks": 0}

    # ------------------------------------------------------------------ #
    def scan(self, frame: Frame) -> WorldSnapshot:
        """检测小地图上的目标光点与玩家朝向，并把上一步运动指令积分进里程计。"""
        t0 = time.perf_counter()
        img = frame.logical
        # 整帧帧差：地形随玩家位置滚动，空世界里也能区分"真的动了 / 撞墙没动"
        # （小地图帧差不行：无实体光点时平移不改变小地图）
        scene = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.float32)
        scene_moved = 0.0 if self._prev_scene is None else float(np.abs(scene - self._prev_scene).mean())
        self._prev_scene = scene
        prev_cmd, prev_heading = self._last_cmd, self._last_heading
        self._integrate(scene_moved)
        self._mark_covered()
        r = self.cfg.minimap_rect.clamped()
        sub = img[r.y : r.y2, r.x : r.x2]
        snap = WorldSnapshot(center=(r.cx, r.cy), radius=min(r.w, r.h) / 2)
        snap.scene_moved = scene_moved
        if sub.size == 0:
            snap.elapsed_ms = (time.perf_counter() - t0) * 1000
            return snap

        # 圆形 mask：只保留小地图圆盘内部，排除周边 UI
        h, w = sub.shape[:2]
        yy, xx = np.ogrid[:h, :w]
        cx, cy = w / 2, h / 2
        rad = min(w, h) / 2 - 4
        circle = ((xx - cx) ** 2 + (yy - cy) ** 2) <= rad ** 2
        snap.minimap_found = True
        snap.radius = float(rad)

        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        found: list[MinimapTarget] = []
        for kind, (lo, hi) in self.cfg.colors.items():
            if kind == "player":
                continue
            mask = cv2.inRange(hsv, np.array(lo), np.array(hi)) & circle.astype(np.uint8) * 255
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            real_kind = KIND_ALIAS.get(kind, kind)
            for c in cnts:
                area = float(cv2.contourArea(c))
                if area < self.cfg.min_area or area > self.cfg.max_area:
                    continue
                m = cv2.moments(c)
                if m["m00"] <= 0:
                    x, y, cw, ch = cv2.boundingRect(c)
                    mx, my = x + cw / 2, y + ch / 2
                else:
                    mx, my = m["m10"] / m["m00"], m["m01"] / m["m00"]
                dx, dy = mx - cx, my - cy
                dist = math.hypot(dx, dy)
                if dist > rad + 2:
                    continue
                bearing = math.degrees(math.atan2(dx, -dy))  # 0=正前方，顺时针
                found.append(MinimapTarget(
                    kind=real_kind, dx=dx, dy=dy, dist_px=dist,
                    bearing=((bearing + 180) % 360) - 180, area=area,
                    pos=(int(r.x + mx), int(r.y + my)),
                ))
        # 同类目标过于接近时合并（一个图标可能有多个连通域）
        snap.targets = self._merge(found)
        snap.heading = self._estimate_heading(sub, circle, cx, cy, rad)
        # 在线转向校准 + 约定判别：north-up 用扇形航向差；heading-up 扇形不转（航向差恒 0），
        # 改用静态目标方位差（取负 = 实际转角）。曾玩家颜色阈值与 alpha 叠加后的扇形不匹配
        # （V≈171<200）→ 航向恒 None → samples=0，70 次转向累积漂移 ~100m 漏箱。
        self._observe_turn(prev_cmd, prev_heading, snap)
        self._prev_targets = [(t.kind, t.dist_px, t.bearing) for t in snap.targets]
        if self.convention == "north" and snap.heading is not None:
            for t in snap.targets:
                t.bearing = ((t.bearing - snap.heading + 180.0) % 360.0) - 180.0
        self._last_heading = snap.heading
        snap.moved = self._motion(sub)
        snap.elapsed_ms = (time.perf_counter() - t0) * 1000
        self.stats["scans"] += 1
        self.stats["targets"] += len(snap.targets)
        self.stats["total_ms"] += snap.elapsed_ms
        return snap

    @staticmethod
    def _merge(targets: list[MinimapTarget], min_dist: float = 7.0) -> list[MinimapTarget]:
        out: list[MinimapTarget] = []
        for t in sorted(targets, key=lambda z: -z.area):
            if any(t.kind == o.kind and math.hypot(t.dx - o.dx, t.dy - o.dy) < min_dist for o in out):
                continue
            out.append(t)
        return out

    def _observe_turn(self, prev_cmd: tuple | None, prev_heading: float | None,
                      snap: WorldSnapshot) -> None:
        """转向指令后的双源观测：判别小地图约定并把实际转角喂给校准器。"""
        if prev_cmd is None or prev_cmd[0] != "turn":
            return
        fan_delta = None
        if prev_heading is not None and snap.heading is not None:
            fan_delta = (snap.heading - prev_heading + 180.0) % 360.0 - 180.0
        shift = None if self.convention == "north" else self._bearing_shift(snap)
        if fan_delta is not None and abs(fan_delta) >= 1.0 and (shift is None or abs(shift) < 1.0):
            self.convention = "north"
            self.calib.observe(float(prev_cmd[1]), fan_delta)
        elif shift is not None and abs(shift) >= 1.0 and (fan_delta is None or abs(fan_delta) < 1.0):
            self.convention = "heading"
            self.calib.observe(float(prev_cmd[1]), -shift)

    def _bearing_shift(self, snap: WorldSnapshot) -> float | None:
        """距离匹配的静态光点方位差均值；目标在移动/匹配歧义时返回 None。"""
        if not self._prev_targets:
            return None
        diffs: list[float] = []
        for kind, dist, bearing in self._prev_targets:
            cands = [t for t in snap.targets if t.kind == kind and abs(t.dist_px - dist) <= 4.0]
            if len(cands) != 1:
                continue
            diffs.append(((cands[0].bearing - bearing + 180.0) % 360.0) - 180.0)
        if not diffs or max(diffs) - min(diffs) > 6.0:
            return None
        return sum(diffs) / len(diffs)

    def _estimate_heading(self, sub: np.ndarray, circle: np.ndarray, cx: float, cy: float, rad: float) -> float | None:
        """从玩家朝向扇形估计朝向：取中心附近高亮像素质心的方位角。"""
        lo, hi = self.cfg.colors.get("player", ((0, 0, 200), (179, 60, 255)))
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array(lo), np.array(hi)) & circle.astype(np.uint8) * 255
        # 只看中心 45% 半径内，避免把远处的白色图标当成玩家
        h, w = sub.shape[:2]
        yy, xx = np.ogrid[:h, :w]
        inner = ((xx - cx) ** 2 + (yy - cy) ** 2) <= (rad * 0.45) ** 2
        mask &= (inner.astype(np.uint8) * 255)
        if mask.sum() < 255 * 20:
            return None
        m = cv2.moments(mask)
        if m["m00"] <= 0:
            return None
        mx, my = m["m10"] / m["m00"], m["m01"] / m["m00"]
        dx, dy = mx - cx, my - cy
        if math.hypot(dx, dy) < 3:
            return self._last_heading  # 质心几乎在中心，朝向不可辨
        deg = math.degrees(math.atan2(dx, -dy))
        self._last_heading = ((deg + 180) % 360) - 180
        return self._last_heading

    def _motion(self, sub: np.ndarray) -> float:
        """用小地图区域的帧差估计"世界是否在动"，用于卡住检测。"""
        small = cv2.resize(cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY), (96, 96))
        if self._prev_small is None:
            self._prev_small = small
            return 0.0
        diff = float(np.abs(small.astype(np.int16) - self._prev_small.astype(np.int16)).mean())
        self._prev_small = small
        return diff

    # ------------------------------------------------------------------ #
    # 里程计与覆盖记忆（前沿探索的地基）
    # ------------------------------------------------------------------ #
    def _cell(self, x: float, y: float) -> tuple[int, int]:
        cs = self.cfg.cell_size_m
        return int(math.floor(x / cs)), int(math.floor(y / cs))

    def _mark_covered(self) -> None:
        """把"以当前估计位置为心、r_eff 为半径"内的格标为已覆盖。

        r_eff = 小地图半径 − 格半对角线：只要格心在这个半径内，
        格内任意点到机器人的距离都 ≤ 小地图半径（曾可见）。
        只按"踩到过格子"标记是不够的——斜穿格角时格内远端超出可见半径，
        会把藏着宝箱的格子错标成已覆盖（实测 chest 剩余宝箱 32.7m 恰在盲区，
        机器人从此走向世界边缘再不回头）。
        """
        cs = self.cfg.cell_size_m
        r_eff = max(self.cfg.minimap_range_m - cs * 0.71, cs * 0.5)
        reach = int(math.ceil(r_eff / cs))
        c0 = self._cell(self._odo[0], self._odo[1])
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                c = (c0[0] + dx, c0[1] + dy)
                tx, ty = (c[0] + 0.5) * cs, (c[1] + 0.5) * cs
                if math.hypot(tx - self._odo[0], ty - self._odo[1]) <= r_eff:
                    self._visited.add(c)

    def _integrate(self, scene_moved: float) -> None:
        """把上一步 Navigator 发出的运动指令积分进航位推算。

        碰撞判定：指令要求前进 >1m 但整帧几乎没变 = 撞边界/障碍，
        不积分位置并把前方格标为不可达（前沿探索会自动绕开）。
        """
        cmd, self._last_cmd = self._last_cmd, None
        if cmd is None:
            return
        pxd = max(self.calib.px_per_deg, 1e-6)
        if cmd[0] == "turn":
            self._odo[2] = (self._odo[2] + cmd[1] / pxd) % 360.0
            return
        if cmd[0] != "walk":
            return
        keys, dur, dx = cmd[1], cmd[2], cmd[3]
        if dx:
            self._odo[2] = (self._odo[2] + dx / pxd) % 360.0
        h = math.radians(self._odo[2])
        fwd = (math.sin(h), math.cos(h))
        rgt = (math.cos(h), -math.sin(h))
        vx = vy = 0.0
        if "w" in keys:
            vx += fwd[0]; vy += fwd[1]
        if "s" in keys:
            vx -= fwd[0]; vy -= fwd[1]
        if "d" in keys:
            vx += rgt[0]; vy += rgt[1]
        if "a" in keys:
            vx -= rgt[0]; vy -= rgt[1]
        n = math.hypot(vx, vy)
        if n < 1e-9:
            return
        dist = self.cfg.walk_speed_mps * min(max(float(dur), 0.0), 3.0)
        mx, my = vx / n * dist, vy / n * dist
        if dist > 1.0 and scene_moved < self.cfg.collision_eps:
            self.stats["collisions"] += 1
            self._collision_flag = True
            dest = self._cell(self._odo[0] + mx, self._odo[1] + my)
            if dest != self._cell(self._odo[0], self._odo[1]):
                self._blocked.add(dest)
            return
        self._odo[0] += mx
        self._odo[1] += my

    def _nearest_frontier(self) -> tuple[int, int] | None:
        """代价最小的前沿格（已覆盖格旁边还没覆盖的格，经典 frontier exploration）。

        代价 = 距机器人 + α × 距出生点；α 见 `frontier_home_weight`。
        """
        cs = self.cfg.cell_size_m
        alpha = self.cfg.frontier_home_weight
        best: tuple[int, int] | None = None
        best_d = float("inf")
        for cx, cy in self._visited:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    c = (cx + dx, cy + dy)
                    if c in self._visited or c in self._blocked:
                        continue
                    tx, ty = (c[0] + 0.5) * cs, (c[1] + 0.5) * cs
                    d = math.hypot(tx - self._odo[0], ty - self._odo[1]) + alpha * math.hypot(tx, ty)
                    if d < best_d:
                        best, best_d = c, d
        return best

    def reset_odometry(self) -> None:
        self._odo = [0.0, 0.0, 0.0]
        self._visited.clear()
        self._blocked.clear()
        self._last_cmd = None
        self._collision_flag = False
        self._frontier_target = None
        self._frontier_bumps.clear()
        self._last_heading = None

    def odo_report(self) -> dict[str, Any]:
        return {"pos": [round(self._odo[0], 1), round(self._odo[1], 1)],
                "heading": round(self._odo[2], 1),
                "visited_cells": len(self._visited), "blocked_cells": len(self._blocked),
                "frontier": self._nearest_frontier()}

    # ------------------------------------------------------------------ #
    def turn_to(self, bearing_deg: float) -> Action:
        """转动视角，使 bearing 归零（目标转到正前方）。"""
        err = ((bearing_deg + 180) % 360) - 180
        px = self.calib.px_for(err)
        px = int(np.clip(px, -self.cfg.max_turn_px, self.cfg.max_turn_px))
        if abs(err) <= self.cfg.align_tolerance_deg:
            self._last_cmd = None
            return Action.noop(f"已对准(误差{err:.1f}°)")
        self.stats["turns"] += 1
        self._last_cmd = ("turn", px)
        return Action.turn(dx=px, reason=f"转向目标 误差{err:.1f}° -> {px}px")

    def approach(self, snap: WorldSnapshot, kind: str) -> Action | None:
        """朝最近的目标前进/对准；返回 None 表示该类型目标不存在。"""
        t = snap.nearest(kind)
        if t is None:
            self._arrive_streaks.pop(kind, None)
            return None
        if t.dist_px <= self.cfg.arrive_px:
            n = self._arrive_streaks.get(kind, 0) + 1
            self._arrive_streaks[kind] = n
            # 敌人靠"贴上去"触发战斗，按 F 无效：到达后继续前压直到开打
            if kind == "enemy" or n % 2 == 0:
                self._last_cmd = ("walk", ["w"], self.cfg.creep_duration, 0)
                return Action.hold_move(["w"], self.cfg.creep_duration,
                                        reason=f"{kind} 已到达({t.dist_px:.0f}px)，前压逼近 第{n}次")
            self._last_cmd = None
            return Action.press("f", reason=f"{kind} 已到达({t.dist_px:.0f}px)，尝试交互 第{n}次")
        self._arrive_streaks.pop(kind, None)
        if not t.ahead:
            return self.turn_to(t.bearing)
        # 已对准：前进一段，距离越近走得越短，避免冲过头
        frac = float(np.clip(t.dist_px / max(snap.radius, 1), 0.15, 1.0))
        dur = round(self.cfg.step_duration * frac, 2)
        self._last_cmd = ("walk", ["w"], dur, 0)
        return Action.hold_move(["w"], dur, reason=f"前进接近 {kind}（{t.dist_px:.0f}px, {dur:.2f}s）")

    def explore(self, snap: WorldSnapshot | None = None) -> Action:
        """没有可见目标时的系统性探索。

        首选**前沿探索**：里程计维护"踩过哪些格"，每次朝最近的未覆盖格走。
        覆盖是单调扩张的，撞过的边界格会被绕开，因此能走回旧区域。
        旧的"走一段+转一角"螺旋是纯反应式的，没有空间记忆——实测 chest 任务
        开完第 9 个箱后漂到世界边缘，沿边界震荡 ~100 步直到预算耗尽（9/10 判负），
        剩余宝箱始终在 130m 外的小地图盲区里。螺旋保留为前沿不可用时的兜底。
        """
        self._explore_phase += 1
        if self.cfg.frontier_explore:
            # 朝同一前沿格反复撞墙（边界/障碍）：判为不可达，换目标，
            # 否则会重演"沿世界边界震荡"的旧失败
            if self._collision_flag and self._frontier_target is not None:
                n = self._frontier_bumps.get(self._frontier_target, 0) + 1
                self._frontier_bumps[self._frontier_target] = n
                if n >= 3:
                    self._blocked.add(self._frontier_target)
                    self._frontier_bumps.pop(self._frontier_target, None)
            self._collision_flag = False
            target = self._nearest_frontier()
            if target is not None:
                self._frontier_target = target
                cs = self.cfg.cell_size_m
                tx, ty = (target[0] + 0.5) * cs, (target[1] + 0.5) * cs
                bearing = math.degrees(math.atan2(tx - self._odo[0], ty - self._odo[1]))
                err = ((bearing - self._odo[2] + 180) % 360) - 180
                if abs(err) > self.cfg.align_tolerance_deg:
                    act = self.turn_to(err)
                    act.reason = f"前沿探索：转向未覆盖格{target}（{err:+.0f}°）"
                    return act
                self.stats["frontier_walks"] += 1
                dur = self.cfg.explore_stride
                self._last_cmd = ("walk", ["w"], dur, 0)
                return Action.hold_move(
                    ["w"], dur,
                    reason=f"前沿探索：前往未覆盖格{target}（估计位姿 "
                           f"{self._odo[0]:.0f},{self._odo[1]:.0f},{self._odo[2]:.0f}°）")
        if self._explore_phase % 2 == 1:
            self._last_cmd = ("walk", ["w"], self.cfg.explore_stride, 0)
            return Action.hold_move(["w"], self.cfg.explore_stride,
                                    reason=f"探索前进 {self.cfg.explore_stride:.1f}s")
        self._explore_turns += 1
        # 交替左右并逐步加大角度，形成螺旋扫描
        sign = 1 if self._explore_turns % 2 else -1
        deg = self.cfg.explore_turn_deg * (1 + (self._explore_turns // 6) * 0.5)
        px = self.calib.px_for(sign * deg)
        px = int(np.clip(px, -self.cfg.max_turn_px, self.cfg.max_turn_px))
        self._last_cmd = ("turn", px)
        return Action.turn(dx=px, reason=f"探索转向 {sign * deg:.0f}°")

    def unstick(self, attempt: int = 0) -> Action:
        """脱困动作库（分层升级，借鉴 OneDragon 的 get_rid_of_stuck）。"""
        table: list[Action] = [
            Action.hold_move(["s"], 0.5, reason="脱困：后退"),
            Action.hold_move(["a"], 0.45, reason="脱困：左平移"),
            Action.hold_move(["d"], 0.45, reason="脱困：右平移"),
            Action.turn(dx=self.calib.px_for(75), reason="脱困：大幅右转"),
            Action.hold_move(["w", "a"], 0.6, reason="脱困：左前绕行"),
            Action.hold_move(["w", "d"], 0.6, reason="脱困：右前绕行"),
            Action.press("space", reason="脱困：跳跃"),
            Action.hold_move(["s", "d"], 0.7, reason="脱困：右后绕行"),
        ]
        self.stats["stuck"] += 1
        act = table[attempt % len(table)]
        if act.kind is ActionKind.HOLD_MOVE:
            self._last_cmd = ("walk", list(act.keys), act.duration, 0)
        elif act.kind is ActionKind.MOVE:
            self._last_cmd = ("turn", act.dx)
        else:
            self._last_cmd = None
        return act

    def reset_explore(self) -> None:
        self._explore_phase = 0
        self._explore_turns = 0

    def report(self) -> dict[str, Any]:
        n = max(1, self.stats["scans"])
        return {
            "scans": self.stats["scans"],
            "avg_targets": round(self.stats["targets"] / n, 2),
            "turns": self.stats["turns"],
            "stuck_actions": self.stats["stuck"],
            "collisions": self.stats["collisions"],
            "frontier_walks": self.stats["frontier_walks"],
            "avg_scan_ms": round(self.stats["total_ms"] / n, 2),
            "convention": self.convention,
            "calibration": self.calib.report(),
            "odometry": self.odo_report(),
        }
