"""手机菜单“指南”入口只读定位；不执行任何动作。"""

from __future__ import annotations

import re
from typing import Any

from astralpilot.core.types import Perception

CONTEXT_TEXTS = ("指南", "导航", "任务")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _ocr_evidence(perception: Perception | dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(perception, dict):
        return [
            {
                "text": str(item.get("text", "")),
                "score": float(item.get("score", 0.0)),
                "rect": list(item.get("rect", [])),
            }
            for item in perception.get("ocr", [])
            if isinstance(item, dict)
        ]
    return [
        {
            "text": hit.text,
            "score": float(hit.score),
            "rect": list(hit.rect.as_tuple()),
        }
        for hit in perception.texts
    ]


def locate_guide_entry(
    perception: Perception | dict[str, Any],
    *,
    min_ocr_score: float = 0.90,
) -> dict[str, Any]:
    if perception is None:
        raise ValueError("perception 不能为空")
    if not 0.0 <= min_ocr_score <= 1.0:
        raise ValueError("OCR 阈值必须位于 [0, 1]")

    screen_id = str(
        perception.get("screen_id", "") if isinstance(perception, dict)
        else getattr(perception, "screen_id", "")
    )
    base = {
        "schema_version": 1,
        "mode": "read_only_phone_guide_locator",
        "known": False,
        "label": "指南",
        "x": None,
        "y": None,
        "rect": None,
        "confidence": 0.0,
        "source": "ocr",
        "reason": "",
        "screen_id": screen_id,
        "context": {},
        "candidates": [],
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }
    if screen_id not in ("", "unknown", "phone_menu"):
        base["reason"] = f"当前界面不是手机菜单: {screen_id}"
        return base

    evidence = _ocr_evidence(perception)
    text_scores: dict[str, float] = {}
    for item in evidence:
        text = _normalize(item["text"])
        if text:
            text_scores[text] = max(text_scores.get(text, 0.0), item["score"])
    base["context"] = {
        text: round(text_scores.get(text, 0.0), 5)
        for text in CONTEXT_TEXTS
    }
    if any(text_scores.get(text, 0.0) < min_ocr_score for text in CONTEXT_TEXTS):
        base["reason"] = "手机菜单语义组不完整或置信度不足"
        return base

    candidates: list[dict[str, Any]] = []
    for item in evidence:
        if _normalize(item["text"]) != "指南" or item["score"] < min_ocr_score:
            continue
        rect = item["rect"]
        if len(rect) < 4:
            continue
        x, y, w, h = (float(value) for value in rect[:4])
        candidates.append({
            "x": int(x + w / 2 + 0.5),
            "y": int(y + h / 2 + 0.5),
            "rect": [int(x), int(y), int(w), int(h)],
            "score": round(item["score"], 5),
        })
    base["candidates"] = candidates
    if not candidates:
        base["reason"] = "没有达到阈值的指南候选"
        return base
    if len(candidates) > 1:
        base["reason"] = "多个指南候选，拒绝猜测"
        return base

    best = candidates[0]
    base.update({
        "known": True,
        "x": best["x"],
        "y": best["y"],
        "rect": best["rect"],
        "confidence": best["score"],
        "reason": "ocr:指南+导航+任务",
    })
    return base
