"""模板素材导出：按无扰动渲染结果裁剪每个 AnchorSpec.rect，供识别层做模板匹配。

用法：
    python -c "from pathlib import Path; from mockgame.assets_export import export_templates; export_templates(Path('assets/templates'))"
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from mockgame.env import MockHSREnv
from mockgame.screens import SCREEN_IDS


def export_templates(out_dir: Path, screens: list[str] | None = None) -> dict:
    """导出所有（或指定）界面的锚点模板 PNG + index.yaml。

    返回 {"count": n, "index_path": str, "skipped": [...]}。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    env = MockHSREnv(seed=0, width=1920, height=1080, scenario="sandbox")
    env.reset()
    env.set_perturbation()  # 明确无扰动
    targets = screens or SCREEN_IDS
    index: list[dict] = []
    skipped: list[str] = []
    for screen in targets:
        _prepare_screen(env, screen)
        frame = env._render_logical()[0]  # 无扰动逻辑帧
        for a in env.layout:
            if a.screen_id not in (screen, "interact_prompt", "popup", "network_error"):
                continue
            rect = a.rect
            if rect.w < 4 or rect.h < 4:
                skipped.append(a.template_id)
                continue
            crop = frame[rect.y:rect.y2, rect.x:rect.x2]
            if crop.size == 0:
                skipped.append(a.template_id)
                continue
            path = out_dir / f"{a.template_id}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(path), crop)
            threshold = {"button": 0.78, "title": 0.72, "text": 0.68, "icon": 0.75}.get(a.kind, 0.75)
            index.append({
                "template_id": a.template_id, "screen_id": a.screen_id,
                "rect": {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h},
                "kind": a.kind, "label": a.label, "text": a.text,
                "threshold": threshold,
            })
    _write_yaml(out_dir / "index.yaml", index)
    return {"count": len(index), "index_path": str(out_dir / "index.yaml"), "skipped": skipped}


def _prepare_screen(env: MockHSREnv, screen: str) -> None:
    """把环境置入某界面的典型展示状态（锚点齐全）。"""
    if screen == "dialog":
        env.force_screen("dialog", dialog_id="story_ch1", node_id="c1_n2")
    elif screen == "daily_training":
        # 初始状态（5 个「前往」按钮全可点）。曾用 tasks_done=2 导出，
        # btn_goto1/2 的模板图成了「已完成」灰钮，在新面板上永远匹配不中，
        # 机器人点不到「前往」→ 活跃度恒 0 → 领奖按钮禁用（daily 3/4 的根因之一）
        env.force_screen("daily_training", tasks_done=0)
    elif screen == "map":
        env.force_screen("map", selected=0)
    elif screen == "interact_prompt":
        env.force_screen("interact_prompt", label="开启宝箱")
    elif screen == "story_complete":
        env.progress["main_story_chapter"] = 1
        env.force_screen("story_complete")
    elif screen == "main_menu":
        env.force_screen("main_menu")
    else:
        env.force_screen(screen)


def _write_yaml(path: Path, index: list[dict]) -> None:
    lines = ["# MockHSR 模板索引（逻辑坐标 1920x1080）", "templates:"]
    for e in index:
        r = e["rect"]
        lines.append(f"  - template_id: {e['template_id']}")
        lines.append(f"    screen_id: {e['screen_id']}")
        lines.append(f"    rect: [{{x: {r['x']}, y: {r['y']}, w: {r['w']}, h: {r['h']}}}]")
        lines.append(f"    kind: {e['kind']}")
        lines.append(f"    label: \"{e['label']}\"")
        lines.append(f"    text: \"{e['text']}\"")
        lines.append(f"    threshold: {e['threshold']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    stats = export_templates(Path("assets/templates"))
    print(stats)
