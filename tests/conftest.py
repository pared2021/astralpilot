"""pytest 共享夹具：一个极简的"合成 UI 渲染器"，用于在不依赖 mockgame 的情况下
验证 认一认 → 想一想 → 按一下 的完整链路。

每个合成界面都有：独特底色 + 独特几何徽标 + 一个可点击按钮 + 一段文字区域。
按钮被裁剪成模板存入临时素材库，因此模板匹配走的是与真实运行时完全相同的代码路径。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml

from astralpilot.cognition.navigator import Navigator, NavigatorConfig
from astralpilot.cognition.planner import Planner, Policy, PolicyConfig
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import LOGICAL_H, LOGICAL_W, Frame, Rect
from astralpilot.memory.experience import ExperienceStore
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
from scripts import preflight_user_screenshot_batch as preflight

FAKE_SCREENS = {
    # screen_id: (底色, 徽标形状, 按钮文本区, 按钮位置)
    "menu": ((34, 40, 62), "circle", "开始", (760, 620, 400, 90)),
    "panel": ((52, 34, 44), "rect", "领取", (1300, 840, 340, 84)),
    "world": ((30, 58, 34), "tri", "交互", (1500, 520, 300, 80)),
    "battle": ((60, 26, 30), "diamond", "自动", (1620, 180, 240, 76)),
}


def draw_screen(screen_id: str, jitter: int = 0, brightness: int = 0,
                size: tuple[int, int] = (LOGICAL_W, LOGICAL_H), seed: int = 0) -> np.ndarray:
    """渲染一个合成界面（BGR，逻辑分辨率）。"""
    base, shape, text, btn = FAKE_SCREENS[screen_id]
    rng = np.random.RandomState(seed)
    W, H = size
    sx, sy = W / LOGICAL_W, H / LOGICAL_H
    img = np.full((H, W, 3), base, np.uint8)
    # 背景纹理（让不同界面有不同的频域特征）
    for i in range(0, H, max(8, int(28 * sy))):
        cv2.line(img, (0, i), (W, i), tuple(int(c * 1.25) for c in base), 1)
    cx, cy = int(W * 0.5), int(H * 0.32)
    r = int(90 * min(sx, sy))
    color = (240, 200, 90) if shape != "diamond" else (90, 200, 240)
    if shape == "circle":
        cv2.circle(img, (cx, cy), r, color, -1)
    elif shape == "rect":
        cv2.rectangle(img, (cx - r, cy - r // 2), (cx + r, cy + r // 2), color, -1)
    elif shape == "tri":
        cv2.fillPoly(img, [np.array([[cx, cy - r], [cx + r, cy + r], [cx - r, cy + r]], np.int32)], color)
    else:
        cv2.fillPoly(img, [np.array([[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]], np.int32)], color)
    # 徽标内部纹理：真实游戏 UI 的图标有丰富的内部细节，纯色块会让特征点匹配无从下手
    for i in range(0, r * 2, max(6, r // 8)):
        cv2.line(img, (cx - r + i, cy - r), (cx - r + i, cy + r),
                 tuple(int(c * 0.72) for c in color), 2)
    cv2.circle(img, (cx, cy), max(6, r // 4), (255, 255, 255), 3)
    # 按钮
    x, y, w, h = (int(v * s) for v, s in zip(btn, (sx, sy, sx, sy)))
    x += rng.randint(-jitter, jitter + 1) if jitter else 0
    y += rng.randint(-jitter, jitter + 1) if jitter else 0
    cv2.rectangle(img, (x, y), (x + w, y + h), (210, 175, 120), -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), (255, 240, 200), 3)
    # 文字条（模拟 UI 文本行，供 OCR/关键词测试用；这里用高对比色块代替真实汉字）
    for i in range(3):
        ty = int(H * 0.62) + i * int(46 * sy)
        cv2.rectangle(img, (int(W * 0.18), ty), (int(W * (0.5 + 0.12 * i)), ty + int(20 * sy)),
                      (235, 235, 235), -1)
    if brightness:
        img = np.clip(img.astype(np.int16) + brightness, 0, 255).astype(np.uint8)
    return img


def draw_minimap(frame: np.ndarray, targets: list[tuple[str, float, float]],
                 heading_deg: float = 0.0, rect: Rect = Rect(30, 30, 260, 260)) -> np.ndarray:
    """在合成帧左上角画一个小地图圆盘 + 目标光点 + 玩家朝向扇形。"""
    img = frame.copy()
    cx, cy = rect.cx, rect.cy
    rad = min(rect.w, rect.h) // 2 - 4
    cv2.circle(img, (cx, cy), rad + 3, (60, 60, 60), -1)
    cv2.circle(img, (cx, cy), rad, (46, 74, 46), -1)
    colors = {"chest": (60, 215, 240), "enemy": (60, 60, 235), "harvest": (80, 200, 80),
              "npc": (235, 140, 60), "warp": (235, 235, 80), "objective": (60, 215, 240)}
    # 玩家朝向扇形（白）：指向 heading（0=上，顺时针）
    import math

    a = math.radians(heading_deg)
    spread = math.radians(28)
    pts = [(cx, cy)]
    for t in np.linspace(a - spread, a + spread, 14):
        pts.append((int(cx + math.sin(t) * rad * 0.42), int(cy - math.cos(t) * rad * 0.42)))
    cv2.fillPoly(img, [np.array(pts, np.int32)], (250, 250, 250))
    for kind, dx, dy in targets:
        p = (int(cx + dx), int(cy + dy))
        cv2.circle(img, p, 6, colors.get(kind, (255, 255, 255)), -1)
    return img


# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def fake_assets(tmp_path_factory) -> Path:
    """把合成界面的按钮裁成模板 + 写 index.yaml + 写界面图 yaml。"""
    root = tmp_path_factory.mktemp("assets")
    tpl_root = root / "templates" / "mock"
    screens_dir = root / "screens"
    screens_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    screens: dict[str, dict] = {}
    for sid, (base, shape, text, btn) in FAKE_SCREENS.items():
        img = draw_screen(sid)
        x, y, w, h = btn
        sub = img[y : y + h, x : x + w]
        d = tpl_root / sid
        d.mkdir(parents=True, exist_ok=True)
        tid = f"mock/{sid}/btn_main"
        cv2.imwrite(str(root / "templates" / "mock" / sid / "btn_main.png"), sub)
        entries.append({"template_id": tid, "screen_id": sid, "kind": "button", "label": f"{sid}主按钮",
                        "text": text, "rect": {"x": x, "y": y, "w": w, "h": h}, "threshold": 0.80})
        logo = img[int(LOGICAL_H * 0.32) - 90 : int(LOGICAL_H * 0.32) + 90,
                   LOGICAL_W // 2 - 90 : LOGICAL_W // 2 + 90]
        cv2.imwrite(str(d / "logo.png"), logo)
        entries.append({"template_id": f"mock/{sid}/logo", "screen_id": sid, "kind": "icon",
                        "label": f"{sid}徽标", "rect": {"x": LOGICAL_W // 2 - 90, "y": int(LOGICAL_H * 0.32) - 90,
                                                       "w": 180, "h": 180}, "threshold": 0.78})
        screens[sid] = {
            "cn_name": sid,
            "anchors": {tid: 1.0, f"mock/{sid}/logo": 0.9},
            "keywords": [text],
            "min_anchors": 1,
            "edges": {
                "click_main": {"target": "world" if sid != "world" else "panel",
                               "kind": "click_template", "template_id": tid, "cost": 1.0},
                "back": {"target": "menu", "kind": "key", "key": "esc", "cost": 1.6},
            },
        }
    screens["unknown"] = {"cn_name": "未知", "anchors": {}, "min_anchors": 99, "actionable": False, "edges": {}}
    (tpl_root / "index.yaml").write_text(
        yaml.safe_dump({"templates": entries}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (screens_dir / "fake.yaml").write_text(
        yaml.safe_dump({"screens": screens}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return root


@pytest.fixture
def real_preflight_factory(tmp_path):
    def make(images: list[Path], label: str, checklist: Path) -> Path:
        manifest_path = tmp_path / f"batch_manifest_{label}_{len(list(tmp_path.glob('batch_manifest_*.json')))}.json"
        manifest = {
            "schema_version": 1,
            "mode": "user_screenshot_batch",
            "batch_id": manifest_path.stem,
            "session_id": f"session-{label}",
            "material_type": "real",
            "capture_type": "screenshot",
            "collected_at": "2026-11-28T10:00:00Z",
            "game_version": "4.0.3",
            "environment": {
                "windows_version": "10.0.26340",
                "dpi": 96,
                "hdr": False,
                "window_mode": "borderless",
                "resolution": [1920, 1080],
                "fps": None,
            },
            "source": {"collector": "user-a", "method": "manual_screenshot", "task_intent": label},
            "license": "user-provided-local-only",
            "privacy": "contains_account_info",
            "upload_allowed": False,
            "user_attested_real": True,
            "annotators": ["user-a", "user-b"],
            "disagreements": [],
            "frames": [
                {
                    "path": image.name,
                    "label": label,
                    "captured_at": "2026-11-28T10:00:01Z",
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "annotations": [
                        {"annotator": "user-a", "label": label},
                        {"annotator": "user-b", "label": label},
                    ],
                }
                for image in images
            ],
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        report_path = tmp_path / f"preflight_{label}_{len(list(tmp_path.glob('preflight_*.json')))}.json"
        report = preflight.preflight_user_screenshot_batch(
            manifest_path,
            checklist_path=checklist,
            registry_root=tmp_path,
            import_root=tmp_path / "imports",
        )
        assert report["ready_for_real_import"] is True, report["errors"]
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report_path

    return make


@pytest.fixture
def store(fake_assets) -> AssetStore:
    s = AssetStore(root=fake_assets / "templates", namespaces=("mock",))
    s.load_index(force=True)
    return s


@pytest.fixture
def graph(fake_assets) -> ScreenGraph:
    return ScreenGraph.from_yaml(sorted((fake_assets / "screens").glob("*.yaml")))


@pytest.fixture
def matcher(store) -> TemplateMatcher:
    return TemplateMatcher(store, MatcherConfig(default_threshold=0.80, use_pyramid=True))


@pytest.fixture
def estimator(graph) -> StateEstimator:
    return StateEstimator(graph, FusionConfig())


@pytest.fixture
def exp_db(tmp_path) -> ExperienceStore:
    p = tmp_path / "exp.db"
    s = ExperienceStore(p)
    yield s
    s.close()


@pytest.fixture
def planner(graph, store, exp_db) -> Planner:
    pol = Policy(exp_db, PolicyConfig(epsilon=0.0))
    nav = Navigator(NavigatorConfig(px_per_deg=6.4))
    return Planner(graph, store, policy=pol, navigator=nav, experience=exp_db, rng_seed=0)


@pytest.fixture
def frame_factory():
    def make(screen_id: str, seq: int = 1, **kw) -> Frame:
        img = draw_screen(screen_id, **kw)
        return Frame(image=img, seq=seq, source="fake")
    return make


@pytest.fixture
def cleanup_tmp():
    yield
    # 会话结束时清理会话级临时目录由 pytest 自己负责


# --------------------------------------------------------------------------- #
# 以 fixture 形式暴露绘制函数：site-packages 里存在同名 `tests` 包，
# 因此测试模块不能用 `from tests.conftest import ...`（会解析到错误的模块）。
# --------------------------------------------------------------------------- #
@pytest.fixture
def draw_screen_fn():
    return draw_screen


@pytest.fixture
def draw_minimap_fn():
    return draw_minimap


@pytest.fixture
def fake_screens():
    return dict(FAKE_SCREENS)
