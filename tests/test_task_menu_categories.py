"""真实任务页分类只读识别测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.core.types import Frame, OcrHit, Perception, Rect, TemplateHit
from astralpilot.perception.task_menu import CATEGORIES, classify_task_menu


def _perception(
    *,
    template_id: str = "",
    template_score: float = 0.99,
    texts: tuple[tuple[str, float], ...] = (("任务", 0.99),),
) -> Perception:
    templates = []
    if template_id:
        templates.append(TemplateHit(template_id, Rect(0, 0, 80, 100), template_score))
    return Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        templates=templates,
        texts=[OcrHit(text, Rect(20, 20, 200, 30), score) for text, score in texts],
    )


@pytest.mark.parametrize("category_id", ["all_tasks", "exploration", "continuation", "companion"])
def test_selected_template_identifies_category(category_id):
    meta = CATEGORIES[category_id]
    result = classify_task_menu(_perception(template_id=meta["template_id"]))
    assert result["known"] is True
    assert result["category"] == category_id
    assert result["cn_name"] == meta["cn_name"]
    assert result["source"] == "template"
    assert result["confidence"] >= 0.90


def test_adventure_uses_exact_title_ocr_without_selected_template():
    result = classify_task_menu(
        _perception(texts=(("任务", 0.99), ("冒险任务", 0.98))),
    )
    assert result["known"] is True
    assert result["category"] == "adventure"
    assert result["source"] == "ocr"
    assert result["confidence"] == 0.98


def test_low_template_score_is_rejected():
    result = classify_task_menu(
        _perception(template_id=CATEGORIES["exploration"]["template_id"], template_score=0.89),
    )
    assert result["known"] is False
    assert result["category"] == "unknown"


def test_low_task_title_score_is_rejected():
    result = classify_task_menu(
        _perception(
            template_id=CATEGORIES["exploration"]["template_id"],
            texts=(("任务", 0.89),),
        ),
    )
    assert result["known"] is False
    assert "标题 OCR 不足" in result["reason"]


def test_multiple_selected_templates_are_ambiguous():
    perception = _perception(template_id=CATEGORIES["exploration"]["template_id"])
    perception.templates.append(
        TemplateHit(CATEGORIES["companion"]["template_id"], Rect(0, 0, 80, 100), 0.98),
    )
    result = classify_task_menu(perception)
    assert result["known"] is False
    assert result["category"] == "unknown"
    assert len(result["candidates"]) == 2
    assert "多个分类" in result["reason"]


def test_adventure_title_without_task_page_title_is_rejected():
    result = classify_task_menu(_perception(texts=(("冒险任务", 0.99),)))
    assert result["known"] is False
    assert result["category"] == "unknown"


def test_no_category_evidence_is_rejected():
    result = classify_task_menu(_perception())
    assert result["known"] is False
    assert result["category"] == "unknown"
    assert result["candidates"] == []


def test_classifier_never_claims_input_or_coverage():
    result = classify_task_menu(_perception(template_id=CATEGORIES["all_tasks"]["template_id"]))
    assert result["input_controller_created"] is False
    assert result["keyboard_mouse_input_sent_to_game"] is False
    assert "coverage_counted" not in result


def test_invalid_thresholds_are_rejected():
    with pytest.raises(ValueError, match="阈值"):
        classify_task_menu(_perception(), min_template_score=1.1)
