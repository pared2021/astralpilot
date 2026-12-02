"""大世界模型：实体数据类、按 scenario 生成世界、导航查询与移动规则。

世界坐标系：x=东, y=北, 单位米；heading 度，0=北(+y)，顺时针。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

SPEED = 6.0          # 米/秒
TURN_RATE = 0.16     # 度/像素
CHEST_RADIUS = 4.0
HARVEST_RADIUS = 3.0
NPC_RADIUS = 4.0
STORY_RADIUS = 5.0


@dataclass
class Chest:
    id: str
    x: float
    y: float
    opened: bool = False
    tier: str = "normal"  # normal|rare


@dataclass
class Enemy:
    id: str
    x: float
    y: float
    alive: bool = True
    level: int = 40
    aggro: float = 12.0


@dataclass
class Harvest:
    id: str
    x: float
    y: float
    taken: bool = False
    kind: str = "material"


@dataclass
class Npc:
    id: str
    x: float
    y: float
    dialog_id: str
    name: str


@dataclass
class WorldState:
    width: float = 240.0
    height: float = 240.0
    px: float = 120.0
    py: float = 120.0
    heading: float = 0.0
    speed: float = SPEED
    turn_rate: float = TURN_RATE
    chests: list[Chest] = field(default_factory=list)
    enemies: list[Enemy] = field(default_factory=list)
    harvests: list[Harvest] = field(default_factory=list)
    npcs: list[Npc] = field(default_factory=list)
    warps: list[tuple[str, float, float]] = field(default_factory=list)
    story_x: float = 120.0
    story_y: float = 140.0

    # ---------------- 几何 ---------------- #
    def clamp_pos(self) -> None:
        self.px = min(max(self.px, 2.0), self.width - 2.0)
        self.py = min(max(self.py, 2.0), self.height - 2.0)

    def turn(self, dx: float) -> None:
        self.heading = (self.heading + dx * self.turn_rate) % 360.0

    def move(self, keys: list[str], duration: float) -> float:
        """按 HOLD_MOVE 语义移动，返回实际位移（米）。duration 上限 3 秒。"""
        t = min(max(float(duration), 0.0), 3.0)
        h = math.radians(self.heading)
        fwd = (math.sin(h), math.cos(h))
        right = (math.cos(h), -math.sin(h))
        vx = vy = 0.0
        if "w" in keys:
            vx += fwd[0]; vy += fwd[1]
        if "s" in keys:
            vx -= fwd[0]; vy -= fwd[1]
        if "d" in keys:
            vx += right[0]; vy += right[1]
        if "a" in keys:
            vx -= right[0]; vy -= right[1]
        norm = math.hypot(vx, vy)
        if norm < 1e-9:
            return 0.0
        dist = self.speed * t
        self.px += vx / norm * dist
        self.py += vy / norm * dist
        self.clamp_pos()
        return dist

    # ---------------- 查询 ---------------- #
    def bearing_to(self, x: float, y: float) -> float:
        """目标相对正北的方位角（度，顺时针）。"""
        return math.degrees(math.atan2(x - self.px, y - self.py)) % 360.0

    def dist_to(self, x: float, y: float) -> float:
        return math.hypot(x - self.px, y - self.py)

    def relative_bearing(self, x: float, y: float) -> float:
        """目标相对玩家朝向的夹角（度，-180~180，正=右侧）。"""
        d = (self.bearing_to(x, y) - self.heading + 180.0) % 360.0 - 180.0
        return d

    def interactables(self) -> list[dict]:
        """半径内所有可交互物，含 kind/id/dist/bearing/label/obj。"""
        out: list[dict] = []
        for c in self.chests:
            if not c.opened:
                d = self.dist_to(c.x, c.y)
                if d <= CHEST_RADIUS:
                    out.append({"kind": "chest", "id": c.id, "dist": d,
                                "bearing": self.relative_bearing(c.x, c.y),
                                "label": "开启宝箱" + ("（稀有）" if c.tier == "rare" else ""),
                                "obj": c})
        for h in self.harvests:
            if not h.taken:
                d = self.dist_to(h.x, h.y)
                if d <= HARVEST_RADIUS:
                    out.append({"kind": "harvest", "id": h.id, "dist": d,
                                "bearing": self.relative_bearing(h.x, h.y),
                                "label": "采集", "obj": h})
        for n in self.npcs:
            d = self.dist_to(n.x, n.y)
            if d <= NPC_RADIUS:
                out.append({"kind": "npc", "id": n.id, "dist": d,
                            "bearing": self.relative_bearing(n.x, n.y),
                            "label": f"对话 {n.name}", "obj": n})
        if self.story_x is not None:
            d = self.dist_to(self.story_x, self.story_y)
            if d <= STORY_RADIUS:
                out.append({"kind": "story", "id": "story_point", "dist": d,
                            "bearing": self.relative_bearing(self.story_x, self.story_y),
                            "label": "继续任务", "obj": None})
        out.sort(key=lambda i: i["dist"])
        return out

    def aggro_enemy(self) -> Enemy | None:
        """半径内触发仇恨的最近存活敌人。"""
        best: Enemy | None = None
        bd = 1e9
        for e in self.enemies:
            if not e.alive:
                continue
            d = self.dist_to(e.x, e.y)
            if d <= e.aggro and d < bd:
                best, bd = e, d
        return best


# --------------------------------------------------------------------------- #
# 按 scenario 生成世界
# --------------------------------------------------------------------------- #
_WARP_NAMES = ["空间站", "贝洛伯格", "磐岩镇", "仙舟罗浮", "绥园", "匹诺康尼", "黄金的时刻", "稚子梦"]


def _ring(rng: random.Random, cx: float, cy: float, rmin: float, rmax: float) -> tuple[float, float]:
    a = rng.uniform(0, 2 * math.pi)
    r = rng.uniform(rmin, rmax)
    x = min(max(cx + r * math.cos(a), 5.0), 235.0)
    y = min(max(cy + r * math.sin(a), 5.0), 235.0)
    return x, y


def make_world(scenario: str, rng: random.Random) -> WorldState:
    """生成对应 scenario 的世界。所有随机均来自传入的 rng，保证确定性。"""
    w = WorldState()
    n_chest, n_enemy, n_harvest, n_warp = 6, 4, 5, 6
    spawn_story_gap = 20.0
    if scenario == "daily":
        n_chest, n_enemy, n_harvest, n_warp = 2, 1, 2, 5
    elif scenario == "main_story":
        n_chest, n_enemy, n_harvest, n_warp = 3, 2, 2, 6
        spawn_story_gap = 3.0  # 出生点紧邻主线任务点
    elif scenario == "chest":
        n_chest, n_enemy, n_harvest, n_warp = 12, 1, 2, 6
    elif scenario == "farming":
        n_chest, n_enemy, n_harvest, n_warp = 6, 8, 10, 6
    elif scenario == "stress":
        n_chest, n_enemy, n_harvest, n_warp = 6, 5, 5, 8

    w.px, w.py = 120.0, 120.0
    sa = rng.uniform(0, 2 * math.pi)
    w.story_x = min(max(120 + spawn_story_gap * math.cos(sa), 10.0), 230.0)
    w.story_y = min(max(120 + spawn_story_gap * math.sin(sa), 10.0), 230.0)

    for i in range(n_chest):
        x, y = _ring(rng, 120, 120, 8.0, 45.0)
        w.chests.append(Chest(f"chest_{i}", x, y, tier="rare" if rng.random() < 0.25 else "normal"))
    for i in range(n_enemy):
        x, y = _ring(rng, 120, 120, 20.0 if scenario == "farming" else 40.0, 80.0)
        w.enemies.append(Enemy(f"enemy_{i}", x, y, level=40 + i * 2))
    for i in range(n_harvest):
        x, y = _ring(rng, 120, 120, 6.0, 40.0)
        w.harvests.append(Harvest(f"harvest_{i}", x, y,
                                  kind=rng.choice(["material", "material", "consumable"])))
    w.npcs.append(Npc("npc_himeko", *_ring(rng, 120, 120, 10.0, 30.0),
                      dialog_id="npc_himeko", name="姬子"))
    if scenario in ("sandbox", "stress"):
        w.npcs.append(Npc("npc_march7th", *_ring(rng, 120, 120, 10.0, 35.0),
                          dialog_id="npc_himeko", name="三月七"))
    for i in range(n_warp):
        x, y = _ring(rng, 120, 120, 30.0, 100.0)
        w.warps.append((_WARP_NAMES[i % len(_WARP_NAMES)], x, y))
    return w
