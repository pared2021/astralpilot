"""真实素材缺口分析：哪些界面还缺 real 锚点 / 真实帧，以及该怎么补。

背景（round04 实测）：26 个界面共 123 个锚点里只有 8 个是 real/，
真实匹配器只加载 real 命名空间 → 模板匹配对真实画面基本无效；
而且干净评测集里 70% 的帧（真实标题屏）在界面图里**根本没有对应节点**。

本模块只读：读界面图、素材库与已采集清单，算出缺口并给出可直接执行的采集命令。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

#: 四个任务入口关心的界面（优先级最高：任务链依赖它们）
TASK_RELEVANT: dict[str, tuple[str, ...]] = {
    "daily": ("main_menu", "phone_menu", "task_menu", "daily_training", "daily_reward",
              "mail", "assign", "sign_in", "reward_popup", "popup", "loading"),
    "main_story": ("world", "dialog", "cutscene", "battle", "battle_victory", "story_complete"),
    "chest": ("world", "chest_reward", "battle", "battle_victory", "reward_popup", "map"),
    "farming": ("world", "battle", "battle_victory", "interact_prompt", "reward_popup", "popup"),
}

#: 每个界面建议采集的帧数（够做模板匹配与按钮级标注的最小量）
SUGGESTED_FRAMES = 5


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


def screen_nodes(root: Path | None = None) -> dict[str, dict[str, Any]]:
    """从 assets/screens/*.yaml 读界面图（数据驱动，不写死界面清单）。"""
    base = root or _root()
    nodes: dict[str, dict[str, Any]] = {}
    for path in sorted((base / "assets/screens").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for screen_id, node in (data.get("screens") or {}).items():
            if not isinstance(node, dict):
                continue
            anchors = list((node.get("anchors") or {}).keys())
            nodes[str(screen_id)] = {
                "screen_id": str(screen_id),
                "cn_name": str(node.get("cn_name") or screen_id),
                "source_file": path.name,
                "anchors": anchors,
                "mock_anchors": [a for a in anchors if a.startswith("mock/")],
                "real_anchors": [a for a in anchors if a.startswith("real/")],
                "keywords": [str(k) for k in (node.get("keywords") or [])],
            }
    return nodes


def real_template_files(root: Path | None = None) -> dict[str, list[str]]:
    """磁盘上真实存在的 real 模板，按界面分组。"""
    base = root or _root()
    out: dict[str, list[str]] = {}
    root_dir = base / "assets/templates/real"
    if not root_dir.is_dir():
        return out
    for path in sorted(root_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp"}:
            continue
        parts = path.relative_to(root_dir).parts
        if len(parts) < 2:
            continue
        out.setdefault(parts[0], []).append(path.name)
    return out


def captured_frames(root: Path | None = None) -> tuple[dict[str, int], dict[str, list[str]]]:
    """已采集的真实帧：标签 -> 帧数；标签 -> 会话目录。"""
    base = root or _root()
    counts: Counter[str] = Counter()
    sessions: dict[str, list[str]] = {}
    for manifest_path in sorted((base / "data/real_frames").glob("*/manifest.json")):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for frame in data.get("frames") or []:
            label = str(frame.get("label") or "").strip()
            if not label:
                continue
            counts[label] += 1
            session = manifest_path.parent.name
            bucket = sessions.setdefault(label, [])
            if session not in bucket:
                bucket.append(session)
    return dict(counts), sessions


def frozen_eval_labels(root: Path | None = None) -> set[str]:
    """冻结评测集里用到的标签：这些界面的素材直接决定指标可信度。"""
    base = root or _root()
    path = base / "data/reports/round04/manifest_clean.json"
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    return {str(frame.get("label") or "") for frame in (data.get("frames") or []) if frame.get("label")}


def build_plan(root: Path | None = None) -> dict[str, Any]:
    """算出逐界面的素材缺口，并给出可直接喂给采集脚本的清单。"""
    base = root or _root()
    nodes = screen_nodes(base)
    templates = real_template_files(base)
    frame_counts, frame_sessions = captured_frames(base)
    eval_labels = frozen_eval_labels(base)
    relevant: set[str] = set()
    for screens in TASK_RELEVANT.values():
        relevant.update(screens)

    rows: list[dict[str, Any]] = []
    for screen_id, node in nodes.items():
        real_templates = templates.get(screen_id, [])
        frames = int(frame_counts.get(screen_id, 0))
        has_real_anchor = bool(node["real_anchors"])
        reasons: list[str] = []
        if not has_real_anchor:
            reasons.append("界面图里没有 real 锚点（只有 mock 合成锚点）")
        if frames < SUGGESTED_FRAMES:
            reasons.append(f"真实帧只有 {frames} 帧（建议 {SUGGESTED_FRAMES} 帧）")
        if screen_id in relevant:
            priority = "P0-任务链"
        elif screen_id in eval_labels:
            priority = "P1-评测集"
        else:
            priority = "P2-其它"
        rows.append({
            **node,
            "real_template_files": real_templates,
            "real_template_count": len(real_templates),
            "captured_frames": frames,
            "captured_sessions": frame_sessions.get(screen_id, []),
            "in_task_chain": screen_id in relevant,
            "priority": priority,
            "needs_capture": not (has_real_anchor and frames >= 1),
            "reason": "；".join(reasons),
            "suggested_anchor_slots": [a.split("/", 1)[-1] for a in node["mock_anchors"]][:6],
        })

    rows.sort(key=lambda r: (r["priority"], r["screen_id"]))
    needs = [r for r in rows if r["needs_capture"]]
    checklist = {
        "schema_version": 1,
        "screens": [
            {
                "label": row["screen_id"],
                "note": (f"{row['cn_name']}｜需要真实锚点与帧（建议 {SUGGESTED_FRAMES} 帧）"
                         f"｜参考槽位：{'、'.join(row['suggested_anchor_slots']) or '无'}"),
            }
            for row in needs
        ],
    }
    return {
        "schema_version": 1,
        "mode": "real_capture_plan",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "screens_total": len(rows),
            "screens_needing_capture": len(needs),
            "screens_with_real_anchor": sum(1 for r in rows if r["real_anchors"]),
            "screens_with_real_frames": sum(1 for r in rows if r["captured_frames"]),
            "real_template_files_total": sum(len(v) for v in templates.values()),
            "captured_frames_total": sum(frame_counts.values()),
        },
        "rows": rows,
        "checklist": checklist,
    }


def render_plan_text(plan: dict[str, Any], limit: int = 12) -> str:
    """人读的缺口摘要（GUI 与 CLI 共用）。"""
    summary = plan["summary"]
    lines = [
        f"界面总数 {summary['screens_total']}｜缺真实素材 {summary['screens_needing_capture']}｜"
        f"有 real 锚点的界面 {summary['screens_with_real_anchor']}｜"
        f"真实模板 {summary['real_template_files_total']} 张｜已采集真实帧 {summary['captured_frames_total']} 帧",
        "",
    ]
    shown = 0
    for row in plan["rows"]:
        if not row["needs_capture"]:
            continue
        lines.append(f"{row['priority']} {row['screen_id']}（{row['cn_name']}）"
                     f" real锚点={row['real_template_count']} 真实帧={row['captured_frames']}"
                     f"｜{row['reason']}")
        shown += 1
        if shown >= limit:
            lines.append(f"…（其余 {plan['summary']['screens_needing_capture'] - shown} 个见 JSON）")
            break
    return "\n".join(lines)
