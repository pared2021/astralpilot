"""手机菜单指南入口只读定位测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from astralpilot.perception.phone_menu import locate_guide_entry


def _evidence(*, screen_id: str = "phone_menu", guide_score: float = 0.99,
              include_navigation: bool = True, include_task: bool = True,
              duplicate_guide: bool = False) -> dict:
    ocr = [
        {"text": "指南", "score": guide_score, "rect": [1319, 782, 47, 30]},
    ]
    if include_navigation:
        ocr.append({"text": "导航", "score": 0.99, "rect": [1579, 781, 46, 30]})
    if include_task:
        ocr.append({"text": "任务", "score": 0.99, "rect": [1545, 830, 80, 30]})
    if duplicate_guide:
        ocr.append({"text": "指南", "score": 0.98, "rect": [100, 100, 47, 30]})
    return {"screen_id": screen_id, "ocr": ocr}


def test_real_phone_menu_coordinates_are_located():
    result = locate_guide_entry(_evidence())
    assert result["known"] is True
    assert (result["x"], result["y"]) == (1343, 797)
    assert result["rect"] == [1319, 782, 47, 30]
    assert result["confidence"] == 0.99
    assert result["context"] == {"指南": 0.99, "导航": 0.99, "任务": 0.99}


def test_low_guide_score_is_rejected():
    result = locate_guide_entry(_evidence(guide_score=0.89))
    assert result["known"] is False
    assert result["x"] is None


def test_incomplete_phone_context_is_rejected():
    result = locate_guide_entry(_evidence(include_navigation=False))
    assert result["known"] is False
    assert "语义组不完整" in result["reason"]


def test_multiple_guide_candidates_are_rejected():
    result = locate_guide_entry(_evidence(duplicate_guide=True))
    assert result["known"] is False
    assert len(result["candidates"]) == 2
    assert "多个指南候选" in result["reason"]


def test_other_known_screen_is_rejected():
    result = locate_guide_entry(_evidence(screen_id="task_menu"))
    assert result["known"] is False
    assert "不是手机菜单" in result["reason"]


def test_unknown_screen_can_use_complete_ocr_context():
    result = locate_guide_entry(_evidence(screen_id="unknown"))
    assert result["known"] is True
    assert result["label"] == "指南"


def test_perception_objects_are_supported():
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[
            OcrHit("指南", Rect(1319, 782, 47, 30), 0.99),
            OcrHit("导航", Rect(1579, 781, 46, 30), 0.99),
            OcrHit("任务", Rect(1545, 830, 80, 30), 0.99),
        ],
    )
    result = locate_guide_entry(perception)
    assert result["known"] is True
    assert (result["x"], result["y"]) == (1343, 797)


def test_locator_never_claims_input_or_coverage():
    result = locate_guide_entry(_evidence())
    assert result["input_controller_created"] is False
    assert result["keyboard_mouse_input_sent_to_game"] is False
    assert result["coverage_counted"] is False
    assert result["dataset_imported"] is False


def test_invalid_threshold_is_rejected():
    with pytest.raises(ValueError, match="阈值"):
        locate_guide_entry(_evidence(), min_ocr_score=1.1)
