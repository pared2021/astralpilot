"""真实任务页分类只读识别；不执行任何动作。"""

from __future__ import annotations

import re
from typing import Any

from astralpilot.core.types import Perception

CATEGORIES: dict[str, dict[str, str]] = {
    "all_tasks": {
        "cn_name": "全部任务",
        "template_id": "real/task_menu/tab_01_selected_real",
        "title": "全部任务",
    },
    "exploration": {
        "cn_name": "开拓任务",
        "template_id": "real/task_menu/tab_02_selected_real",
        "title": "开拓任务",
    },
    "continuation": {
        "cn_name": "开拓续闻",
        "template_id": "real/task_menu/tab_03_selected_real",
        "title": "开拓续闻",
    },
    "companion": {
        "cn_name": "同行任务",
        "template_id": "real/task_menu/tab_04_selected_real",
        "title": "同行任务",
    },
    "adventure": {
        "cn_name": "冒险任务",
        "template_id": "",
        "title": "冒险任务",
    },
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _template_score(perception: Perception | dict[str, Any], template_id: str) -> float:
    if isinstance(perception, dict):
        return max(
            (
                float(item.get("score", 0.0))
                for item in perception.get("templates", [])
                if isinstance(item, dict) and item.get("template_id") == template_id
            ),
            default=0.0,
        )
    hit = perception.find(template_id)
    return float(hit.score) if hit is not None else 0.0


def _ocr_items(perception: Perception | dict[str, Any]) -> list[tuple[str, float]]:
    if isinstance(perception, dict):
        return [
            (str(item.get("text", "")), float(item.get("score", 0.0)))
            for item in perception.get("ocr", [])
            if isinstance(item, dict)
        ]
    return [(hit.text, float(hit.score)) for hit in perception.texts]


def classify_task_menu(
    perception: Perception | dict[str, Any],
    *,
    min_template_score: float = 0.90,
    min_ocr_score: float = 0.90,
) -> dict[str, Any]:
    if perception is None:
        raise ValueError("perception 不能为空")
    if not 0.0 <= min_template_score <= 1.0 or not 0.0 <= min_ocr_score <= 1.0:
        raise ValueError("识别阈值必须位于 [0, 1]")

    template_scores = {
        meta["template_id"]: _template_score(perception, meta["template_id"])
        for meta in CATEGORIES.values()
        if meta["template_id"]
    }
    ocr_scores: dict[str, float] = {}
    for text, score in _ocr_items(perception):
        normalized = _normalize(text)
        if normalized:
            ocr_scores[normalized] = max(ocr_scores.get(normalized, 0.0), score)

    task_title_score = ocr_scores.get("任务", 0.0)
    candidates: list[dict[str, Any]] = []
    for category_id, meta in CATEGORIES.items():
        template_id = meta["template_id"]
        if template_id and template_scores[template_id] >= min_template_score:
            candidates.append({
                "category": category_id,
                "cn_name": meta["cn_name"],
                "source": "template",
                "score": round(template_scores[template_id], 5),
                "evidence": template_id,
            })
        elif category_id == "adventure" and ocr_scores.get(meta["title"], 0.0) >= min_ocr_score:
            candidates.append({
                "category": category_id,
                "cn_name": meta["cn_name"],
                "source": "ocr",
                "score": round(ocr_scores[meta["title"]], 5),
                "evidence": meta["title"],
            })

    base = {
        "schema_version": 1,
        "mode": "read_only_task_menu_category",
        "known": False,
        "category": "unknown",
        "cn_name": "未知分类",
        "confidence": 0.0,
        "source": "none",
        "reason": "",
        "template_scores": {key: round(value, 5) for key, value in template_scores.items()},
        "ocr_evidence": {
            key: round(ocr_scores[key], 5)
            for key in ("任务", "全部任务", "开拓任务", "开拓续闻", "同行任务", "冒险任务")
            if key in ocr_scores
        },
        "candidates": candidates,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }
    if task_title_score < min_ocr_score:
        base["reason"] = f"任务页标题 OCR 不足: {task_title_score:.5f} < {min_ocr_score:.5f}"
        return base
    if len(candidates) > 1:
        base["reason"] = "多个分类同时命中，拒绝猜测"
        return base
    if not candidates:
        base["reason"] = "没有分类达到模板或 OCR 阈值"
        return base

    best = candidates[0]
    base.update({
        "known": True,
        "category": best["category"],
        "cn_name": best["cn_name"],
        "confidence": best["score"],
        "source": best["source"],
        "reason": f"{best['source']}:{best['evidence']}",
    })
    return base
