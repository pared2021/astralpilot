"""mail 完整 OCR 语义组融合测试。"""

from __future__ import annotations

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import StateEstimator
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import Frame, NnPrediction, OcrHit, Perception, Rect


def graph() -> ScreenGraph:
    return ScreenGraph.from_yaml([ASSETS_DIR / "screens" / "screens.yaml"])


def perception(texts: list[tuple[str, float]]) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [OcrHit(text=text, rect=Rect(0, 0, 10, 10), score=score) for text, score in texts]
    return Perception(
        frame=frame,
        texts=hits,
        nn=NnPrediction(labels={"unknown": 0.72, "phone_menu": 0.18}, known=False),
    )


@pytest.mark.parametrize("second", ["一键领取", "全部领取", "已领取", "帕姆", "系统"])
def test_mail_complete_group_overrides_nn_rejection(second):
    est = StateEstimator(graph())
    out = est.estimate(perception([("邮件", 0.99), (second, 0.99)]))

    assert out.screen_id == "mail"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert out.sources["ocr"] == 1.0
    assert "ocr_semantic" in out.reason


def test_mail_partial_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("邮件", 0.99)]))

    assert out.screen_id != "mail"
    assert out.known is False


def test_mail_low_score_group_does_not_override_nn_rejection():
    est = StateEstimator(graph())
    out = est.estimate(perception([("邮件", 0.99), ("一键领取", 0.89)]))

    assert out.screen_id != "mail"
    assert out.known is False


def test_mail_substring_is_not_complete_match():
    est = StateEstimator(graph())
    out = est.estimate(perception([("邮件列表", 0.99), ("一键领取", 0.99)]))

    assert out.screen_id != "mail"
    assert out.known is False


def test_phone_menu_mail_icon_does_not_create_mail_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("指南", 0.99), ("导航", 0.99), ("任务", 0.99),
        ("邮件", 0.99), ("短信", 0.99), ("跃迁", 0.99), ("角色", 0.99),
    ]))

    assert out.screen_id == "phone_menu"
    assert out.known is True
    assert out.sources["ocr_semantic"] is True
    assert "mail" not in out.labels


def test_assign_claim_button_does_not_create_mail_semantics():
    est = StateEstimator(graph())
    out = est.estimate(perception([("派遣委托", 0.99), ("一键领取", 0.99)]))

    assert out.screen_id != "mail"
    assert out.known is False


@pytest.mark.parametrize("second", ["全部领取"])
def test_real_mail_page_with_mailbox_title_is_mail(second):
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("邮箱", 0.99), (second, 0.99), ("登录奖励", 0.99), ("删除", 0.99),
    ]))

    assert out.screen_id == "mail"
    assert out.known is True


def test_phone_menu_is_vetoed_by_mailbox_header():
    est = StateEstimator(graph())
    out = est.estimate(perception([
        ("邮箱", 0.99), ("全部领取", 0.99), ("指南", 0.99), ("任务", 0.99),
    ]))

    assert out.screen_id == "mail"
    assert out.known is True


def test_mail_groups_survive_yaml_roundtrip(tmp_path):
    original = graph()
    path = original.save_yaml(tmp_path / "screens.yaml")
    loaded = ScreenGraph.from_yaml([path])

    assert loaded.get("mail").ocr_semantic_groups == [
        ["邮件", "一键领取"],
        ["邮件", "全部领取"],
        ["邮件", "已领取"],
        ["邮件", "帕姆"],
        ["邮件", "系统"],
        ["邮箱", "全部领取"],
        ["邮件附件", "全部领取"],
        ["邮箱", "规则说明"],
    ]
