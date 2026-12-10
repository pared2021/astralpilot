"""想一想（1/3）：数据驱动的界面图（Screen Graph）。

设计借鉴：
- March7thAssistant 的 `screens.json`：界面=节点、动作=边，加界面不改代码；
- ZZZ-OneDragon 的 `ScreenInfo.goto_list` + Floyd 最短路：自动规划"从当前界面到目标界面"的点击序列；
- 但把"字符串 eval 动作"换成**类型安全的 ActionSpec**（M7A 的 eval 字符串难以静态检查，是它的短板之一）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

from astralpilot.core.exceptions import NavigationError
from astralpilot.core.logger import get_logger
from astralpilot.core.types import Action, ActionKind, Rect

log = get_logger("screens")

UNKNOWN = "unknown"


@dataclass
class ActionSpec:
    """界面图上的一条边：在某个界面执行什么动作。"""

    name: str
    target: str  # 目标 screen_id
    kind: str = "click_template"
    # click_template: 点击某个模板命中处；click_ratio: 点击固定比例位置；
    # key: 按键；wait: 等待；click_point: 点击逻辑坐标
    template_id: str = ""
    ratio: tuple[float, float, float, float] | None = None  # x0,y0,x1,y1
    point: tuple[int, int] | None = None
    key: str = ""
    wait: float = 0.5
    #: 只有当这些模板/关键词存在时这条边才可用（前置条件）
    requires: list[str] = field(default_factory=list)
    requires_text: list[str] = field(default_factory=list)
    #: 期望的置信度下限；低于则不采用
    min_confidence: float = 0.0
    timeout: float = 10.0
    retry: int = 2
    tags: list[str] = field(default_factory=list)
    cost: float = 1.0  # 路径规划代价（越大越不优先，例如"退出到主菜单"代价高）
    #: 被动转移：不是点击某控件造成的，而是流程自然推进（对话结束/战斗胜利/加载完成）。
    #: 界面图必须有这类边，否则 dialog/battle/loading 会成为孤岛导致寻路失败。
    passive: bool = False

    def to_action(self, x: int = 0, y: int = 0, reason: str = "") -> Action:
        r = reason or f"{self.name}->{self.target}"
        if self.kind == "key":
            return Action(ActionKind.KEY, key=self.key, reason=r)
        if self.kind == "wait":
            return Action(ActionKind.WAIT, wait=self.wait, reason=r)
        if self.kind == "click_point" and self.point:
            return Action(ActionKind.CLICK, x=self.point[0], y=self.point[1], reason=r)
        return Action(ActionKind.CLICK, x=x or (self.point[0] if self.point else 0),
                      y=y or (self.point[1] if self.point else 0), reason=r)

    @classmethod
    def from_dict(cls, name: str, d: dict[str, Any]) -> "ActionSpec":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        kw = {k: v for k, v in (d or {}).items() if k in known}
        if "ratio" in kw and isinstance(kw["ratio"], (list, tuple)):
            kw["ratio"] = tuple(kw["ratio"])
        if "point" in kw and isinstance(kw["point"], (list, tuple)):
            kw["point"] = tuple(kw["point"])
        return cls(name=name, **kw)


@dataclass
class ScreenNode:
    """界面图节点。"""

    screen_id: str
    cn_name: str = ""
    #: 该界面的锚点模板 id -> 权重
    anchors: dict[str, float] = field(default_factory=dict)
    #: 命中任意一个即可确认（OR 语义）的关键锚点
    key_anchors: list[str] = field(default_factory=list)
    #: 必须同时命中的锚点（AND 语义）
    required_anchors: list[str] = field(default_factory=list)
    #: OCR 关键词（命中加分）与排斥词（命中则该界面不成立）
    keywords: list[str] = field(default_factory=list)
    #: 必须整组同时命中的完整 OCR 文本；用于 NN 拒识时的强语义佐证
    ocr_semantic_groups: list[list[str]] = field(default_factory=list)
    #: **位置受限**的 OCR 语义组：整组文本都必须出现在本界面登记的 ocr_regions 内。
    #: 为什么要有它：同一个词可能在多个界面的画面里出现（例：手机菜单里的「旅情事记」
    #: 按钮在 x=1299，旅情事记页面的标题在 x=104）。只按文本匹配会让两个界面同时点亮；
    #: 加上区域约束后互不串台（round30 实测：标题区 OCR 在 30/30 旅情事记帧命中、
    #: 0/176 其它帧命中，而整屏 OCR 下手机菜单帧也会读到「旅情事记」）。
    ocr_scoped_groups: list[list[str]] = field(default_factory=list)
    #: 整组高置信 OCR 文本命中时否决本界面；用于背包等覆盖层负例
    ocr_exclude_groups: list[list[str]] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    #: 排斥锚点：这些模板一旦命中，本界面就不成立。
    #: 用于区分共享同一套 HUD 骨架的界面族（world / main_menu / interact_prompt）：
    #: 它们的公共锚点互相命中，只能靠"对方独有的锚点没出现"来反证。
    exclude_templates: list[str] = field(default_factory=list)
    #: 至少命中几个锚点
    min_anchors: int = 1
    #: 出边
    edges: list[ActionSpec] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    #: 该界面上值得 OCR 的区域（限定 ROI 提速）
    ocr_regions: list[Rect] = field(default_factory=list)
    #: 是否叠加层（popup/network_error 可覆盖在任意界面之上）
    overlay: bool = False
    #: 叠加层是否"应当被关掉"。interact_prompt 这类是**交互机会**而不是遮挡，
    #: 规划器若一律盲关，就会把开箱/采集/对话的入口点掉（实测连点 56 次右上角、
    #: 每步 -0.70 奖励，任务处理器根本没机会运行）。
    dismiss: bool = True
    #: 是否允许机器人在此界面执行动作（unknown/loading 应只观察不点击）
    actionable: bool = True
    stable_seconds: float = 0.0  # 需要连续稳定多久才认为进入该界面
    #: 该界面必须每帧读 OCR（限定 ROI）。共享面板骨架的界面族（mail/assign/sign_in/…）
    #: 模板证据互相"很强"但全是误命中，只有标题文字能区分；不读 OCR 就会高置信地认错。
    needs_ocr: bool = False
    meta: dict[str, Any] = field(default_factory=dict)
    #: 同分时的确定性优先级；较大者胜出，避免 YAML 顺序影响识别。
    tie_priority: int = 0

    def anchor_ids(self) -> list[str]:
        return list(self.anchors) or list(self.key_anchors) + list(self.required_anchors)

    def edge(self, name: str) -> ActionSpec | None:
        for e in self.edges:
            if e.name == name:
                return e
        return None

    def edge_to(self, target: str) -> ActionSpec | None:
        for e in self.edges:
            if e.target == target:
                return e
        return None


class ScreenGraph:
    """界面图 + 最短路规划。"""

    #: 被动转移的最低规划代价。被动边代表"流程会自然发生"而不是"我能主动选择到达"，
    #: 若按普通边的低代价参与 Floyd，会规划出语义荒谬的捷径
    #: （实测曾出现 world>interact_prompt>reward_popup>sign_in 去签到）。
    PASSIVE_COST_FLOOR = 3.0

    def __init__(self, nodes: Iterable[ScreenNode] = ()) -> None:
        self._nodes: dict[str, ScreenNode] = {}
        self._dist: dict[tuple[str, str], float] = {}
        self._next_hop: dict[tuple[str, str], str] = {}
        self._dirty = True
        for n in nodes:
            self.add(n)

    # ------------------------------------------------------------------ #
    def add(self, node: ScreenNode) -> None:
        self._nodes[node.screen_id] = node
        self._dirty = True

    def get(self, screen_id: str) -> ScreenNode | None:
        return self._nodes.get(screen_id)

    def require(self, screen_id: str) -> ScreenNode:
        n = self._nodes.get(screen_id)
        if n is None:
            raise NavigationError(f"界面图中不存在节点: {screen_id}")
        return n

    @property
    def nodes(self) -> dict[str, ScreenNode]:
        return dict(self._nodes)

    def ids(self) -> list[str]:
        return sorted(self._nodes)

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, sid: object) -> bool:
        return sid in self._nodes

    # ------------------------------------------------------------------ #
    @classmethod
    def from_yaml(cls, paths: Iterable[str | Path]) -> "ScreenGraph":
        g = cls()
        for p in paths:
            g.merge_file(Path(p))
        g.rebuild()
        return g

    def merge_file(self, path: Path) -> int:
        if not path.exists():
            log.warning("界面图文件不存在: %s", path)
            return 0
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        raw = data.get("screens", data)
        items: Iterable[dict[str, Any]]
        if isinstance(raw, dict):
            items = [dict(screen_id=k, **(v or {})) for k, v in raw.items()]
        else:
            items = raw or []
        n = 0
        for s in items:
            node = self._parse_node(s)
            if node is not None:
                self.add(node)
                n += 1
        return n

    @staticmethod
    def _parse_node(s: dict[str, Any]) -> ScreenNode | None:
        sid = s.get("screen_id") or s.get("id")
        if not sid:
            return None
        anchors_raw = s.get("anchors", {}) or {}
        if isinstance(anchors_raw, list):
            anchors = {a: 1.0 for a in anchors_raw}
        else:
            anchors = {k: float(v) for k, v in anchors_raw.items()}
        edges: list[ActionSpec] = []
        er = s.get("edges", {}) or {}
        if isinstance(er, dict):
            for name, d in er.items():
                if isinstance(d, str):
                    edges.append(ActionSpec(name=name, target=d))
                else:
                    edges.append(ActionSpec.from_dict(name, d))
        elif isinstance(er, list):
            for d in er:
                name = d.get("name") or d.get("target") or f"edge{len(edges)}"
                edges.append(ActionSpec.from_dict(name, d))
        regions = [Rect(*r) if isinstance(r, (list, tuple)) else Rect(**r) for r in (s.get("ocr_regions") or [])]
        return ScreenNode(
            screen_id=str(sid),
            cn_name=s.get("cn_name", ""),
            anchors=anchors,
            key_anchors=list(s.get("key_anchors", []) or []),
            required_anchors=list(s.get("required_anchors", []) or []),
            keywords=list(s.get("keywords", []) or []),
            ocr_semantic_groups=[list(group) for group in (s.get("ocr_semantic_groups", []) or [])],
            ocr_scoped_groups=[list(group) for group in (s.get("ocr_scoped_groups", []) or [])],
            ocr_exclude_groups=[list(group) for group in (s.get("ocr_exclude_groups", []) or [])],
            exclude_keywords=list(s.get("exclude_keywords", []) or []),
            exclude_templates=list(s.get("exclude_templates", []) or []),
            min_anchors=int(s.get("min_anchors", 1)),
            edges=edges,
            tags=list(s.get("tags", []) or []),
            ocr_regions=regions,
            overlay=bool(s.get("overlay", False)),
            dismiss=bool(s.get("dismiss", True)),
            actionable=bool(s.get("actionable", True)),
            stable_seconds=float(s.get("stable_seconds", 0.0)),
            needs_ocr=bool(s.get("needs_ocr", False)),
            meta=dict(s.get("meta", {}) or {}),
            tie_priority=int(s.get("tie_priority", 0)),
        )

    # ------------------------------------------------------------------ #
    def rebuild(self) -> None:
        """Floyd-Warshall 全源最短路（界面数量级 ~30，O(n^3) 可忽略）。"""
        ids = list(self._nodes)
        idx = {s: i for i, s in enumerate(ids)}
        n = len(ids)
        INF = float("inf")
        dist = [[INF] * n for _ in range(n)]
        nxt = [[-1] * n for _ in range(n)]
        for i in range(n):
            dist[i][i] = 0.0
        for s in ids:
            i = idx[s]
            for e in self._nodes[s].edges:
                if e.target not in idx:
                    log.debug("边 %s.%s 指向未知界面 %s", s, e.name, e.target)
                    continue
                j = idx[e.target]
                w = max(0.01, float(e.cost))
                if e.passive:
                    w = max(w, self.PASSIVE_COST_FLOOR)
                if w < dist[i][j]:
                    dist[i][j] = w
                    nxt[i][j] = j
        for k in range(n):
            dk = dist[k]
            for i in range(n):
                dik = dist[i][k]
                if dik == INF:
                    continue
                di = dist[i]
                ni = nxt[i]
                for j in range(n):
                    if dk[j] == INF:
                        continue
                    cand = dik + dk[j]
                    if cand < di[j]:
                        di[j] = cand
                        ni[j] = nxt[i][k]
        self._dist = {}
        self._next_hop = {}
        for i, s in enumerate(ids):
            for j, t in enumerate(ids):
                if dist[i][j] != INF:
                    self._dist[(s, t)] = dist[i][j]
                    if nxt[i][j] >= 0:
                        self._next_hop[(s, t)] = ids[nxt[i][j]]
        self._dirty = False
        log.info("界面图重建完成：%d 节点，%d 条可达路径", n, len(self._dist))

    def _ensure(self) -> None:
        if self._dirty:
            self.rebuild()

    def distance(self, src: str, dst: str) -> float:
        self._ensure()
        return self._dist.get((src, dst), float("inf"))

    def reachable(self, src: str, dst: str) -> bool:
        return self.distance(src, dst) < float("inf")

    def next_hop(self, src: str, dst: str) -> str | None:
        self._ensure()
        if src == dst:
            return dst
        return self._next_hop.get((src, dst))

    def path(self, src: str, dst: str) -> list[str]:
        """返回 screen_id 序列（含起点与终点）。不可达抛 NavigationError。"""
        self._ensure()
        if src == dst:
            return [src]
        if (src, dst) not in self._dist:
            raise NavigationError(f"界面图上 {src} 无法到达 {dst}")
        out = [src]
        cur = src
        guard = 0
        while cur != dst and guard < len(self._nodes) + 2:
            nxt = self._next_hop.get((cur, dst))
            if not nxt:
                raise NavigationError(f"路径中断于 {cur} -> {dst}")
            out.append(nxt)
            cur = nxt
            guard += 1
        if cur != dst:
            raise NavigationError(f"路径搜索超出节点数上限: {src} -> {dst}")
        return out

    def actions_along(self, src: str, dst: str) -> list[tuple[ActionSpec, str, str]]:
        """返回 [(边, 起点界面, 终点界面)]，即从 src 走到 dst 需要依次执行的动作。"""
        p = self.path(src, dst)
        out: list[tuple[ActionSpec, str, str]] = []
        for a, b in zip(p, p[1:]):
            node = self.require(a)
            e = node.edge_to(b)
            if e is None:
                # 直接边不存在但 Floyd 认为可达 -> 说明 b 是通过多跳到达，逐跳展开
                raise NavigationError(f"{a} 没有直达 {b} 的边（图定义不完整）")
            out.append((e, a, b))
        return out

    def advance_edge(self, screen_id: str) -> ActionSpec | None:
        """该界面的"推进"动作：优先自环边，其次 wait。

        走被动转移时不能点击目标控件（根本不存在），只能反复执行推进动作，
        直到识别层观测到界面真的变了。
        """
        node = self._nodes.get(screen_id)
        if node is None:
            return None
        for e in node.edges:
            if e.target == screen_id and not e.passive:
                return e
        for e in node.edges:
            if e.target == screen_id:
                return e
        return None

    def neighbors(self, screen_id: str) -> list[str]:
        node = self._nodes.get(screen_id)
        if not node:
            return []
        return sorted({e.target for e in node.edges if e.target in self._nodes})

    def candidate_templates(self, screen_ids: Iterable[str], expand: int = 1) -> list[str]:
        """给出"当前可能界面"相关的模板集合，把匹配范围从全库缩小到少数几个（提速 3~8 倍）。"""
        cur = {s for s in screen_ids if s in self._nodes}
        frontier = set(cur)
        for _ in range(max(0, expand)):
            nxt: set[str] = set()
            for s in frontier:
                node = self._nodes.get(s)
                if not node:
                    continue
                nxt |= {e.target for e in node.edges if e.target in self._nodes}
            nxt -= cur
            if not nxt:
                break
            cur |= nxt
            frontier = nxt
        # 叠加层永远参与（popup / network_error 可能出现在任何界面之上）
        cur |= {sid for sid, n in self._nodes.items() if n.overlay}
        out: list[str] = []
        seen: set[str] = set()
        for sid in sorted(cur):
            node = self._nodes.get(sid)
            if not node:
                continue
            # 锚点（用于"认一认"）+ 出边模板（用于"按一下"）都要进候选集。
            # 只放锚点会踩坑：判别力审计把跨界面误命中的锚点剪掉后，
            # 同一个模板往往正是这个界面上的可点控件（实测 phone_menu/icon_sign 被剪，
            # 于是"打开签到"再也点不到，daily 从 3/4 掉到 1/4）。
            tids = list(node.anchor_ids()) + [e.template_id for e in node.edges if e.template_id]
            for tid in tids:
                if tid not in seen:
                    seen.add(tid)
                    out.append(tid)
        return out

    def stats(self) -> dict[str, Any]:
        self._ensure()
        edges = sum(len(n.edges) for n in self._nodes.values())
        passive = sum(1 for n in self._nodes.values() for e in n.edges if e.passive)
        isolated = [s for s, n in self._nodes.items() if not n.edges]
        # 连通性检查排除叠加层与兜底节点：它们只会被动出现，本来就不该被"导航到"
        skip = {s for s, n in self._nodes.items() if n.overlay or s == UNKNOWN}
        unreachable: list[list[str]] = []
        ids = [s for s in self._nodes if s not in skip]
        for a in ids:
            for b in ids:
                if a != b and not self.reachable(a, b):
                    unreachable.append([a, b])
        return {
            "nodes": len(self._nodes),
            "edges": edges,
            "passive_edges": passive,
            "reachable_pairs": len(self._dist),
            "isolated_nodes": isolated,
            "unreachable_pairs_sample": unreachable[:12],
            "unreachable_pairs": len(unreachable),
            "overlays": [s for s, n in self._nodes.items() if n.overlay],
            "connectivity_checked": len(ids),
        }

    # ------------------------------------------------------------------ #
    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for sid, n in sorted(self._nodes.items()):
            out[sid] = {
                "cn_name": n.cn_name,
                "anchors": n.anchors,
                "key_anchors": n.key_anchors,
                "required_anchors": n.required_anchors,
                "keywords": n.keywords,
                "ocr_semantic_groups": n.ocr_semantic_groups,
                "ocr_scoped_groups": n.ocr_scoped_groups,
                "ocr_exclude_groups": n.ocr_exclude_groups,
                "exclude_keywords": n.exclude_keywords,
                "exclude_templates": n.exclude_templates,
                "min_anchors": n.min_anchors,
                "tie_priority": n.tie_priority,
                "tags": n.tags,
                "overlay": n.overlay,
                "dismiss": n.dismiss,
                "actionable": n.actionable,
                "stable_seconds": n.stable_seconds,
                "needs_ocr": n.needs_ocr or None,
                "ocr_regions": [list(r.as_tuple()) for r in n.ocr_regions],
                "edges": {
                    e.name: {
                        k: v for k, v in {
                            "target": e.target, "kind": e.kind, "template_id": e.template_id,
                            "ratio": list(e.ratio) if e.ratio else None,
                            "point": list(e.point) if e.point else None,
                            "key": e.key, "wait": e.wait, "requires": e.requires,
                            "requires_text": e.requires_text, "cost": e.cost,
                            "timeout": e.timeout, "retry": e.retry, "tags": e.tags,
                            "passive": e.passive or None,
                        }.items() if v not in (None, "", [], 0, 0.0) or k in ("target", "kind", "cost")
                    } for e in n.edges
                },
                "meta": n.meta,
            }
        return out

    def save_yaml(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump({"screens": self.to_dict()}, f, allow_unicode=True, sort_keys=False)
        return p
