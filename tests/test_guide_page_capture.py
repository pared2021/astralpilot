"""指南页严格语义只读捕获测试。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.config import Config
from astralpilot.core.types import Frame, OcrHit, Perception, Rect
from scripts import capture_real_target as target
from scripts import verify_guide_page_capture as verifier


class FakeCapture:
    backend = "printwindow"
    window = SimpleNamespace(title="崩坏：星穹铁道", class_name="UnityWndClass",
                             client_size=(1920, 1080), hwnd=123)

    def __init__(self):
        self.closed = False

    def open(self):
        return None

    def grab(self):
        return np.full((1080, 1920, 3), 20, dtype=np.uint8)

    def close(self):
        self.closed = True


def install(monkeypatch, perception):
    capture = FakeCapture()
    monkeypatch.setattr(target, "WindowCapture", Mock(return_value=capture))
    monkeypatch.setattr(target, "_perceive", lambda cfg, path: perception)
    return capture


def guide_perception(**overrides):
    result = {
        "screen_id": "guide_page",
        "primary": "guide_page",
        "known": True,
        "confidence": 0.92,
        "ocr": [
            {"text": "星际和平指南", "score": 0.99, "rect": [20, 20, 200, 40]},
            {"text": "每日实训", "score": 0.98, "rect": [20, 80, 200, 40]},
        ],
    }
    result.update(overrides)
    return result


def test_guide_semantics_require_title_and_training_term():
    matched, _, groups = target._semantic_match("guide_page", [
        {"text": "星际和平指南", "score": 0.99},
        {"text": "每日实训", "score": 0.98},
    ])
    assert matched is True
    assert groups == ["星际和平指南+每日实训"]

    matched, _, groups = target._semantic_match("guide_page", [
        {"text": "星际和平指南"},
    ])
    assert matched is False and groups == []

    matched, _, groups = target._semantic_match("guide_page", [
        {"text": "每日实训"}, {"text": "活跃度"},
    ])
    assert matched is False and groups == []


def test_low_ocr_score_cannot_satisfy_guide_gate():
    matched, _, groups = target._semantic_match("guide_page", [
        {"text": "星际和平指南", "score": 0.89},
        {"text": "每日实训", "score": 0.99},
    ])
    assert matched is False and groups == []


def test_guide_title_cannot_be_assembled_across_ocr_items():
    matched, _, groups = target._semantic_match("guide_page", [
        {"text": "星际和平", "score": 0.99},
        {"text": "指南", "score": 0.99},
        {"text": "每日实训", "score": 0.99},
    ])
    assert matched is False
    assert groups == []


def test_custom_keywords_cannot_weaken_guide_gate():
    matched, _, groups = target._semantic_match(
        "guide_page", [{"text": "指南"}], ["指南"],
    )
    assert matched is False and groups == []


def test_guide_target_is_captured_only_with_strict_semantics(tmp_path, monkeypatch):
    capture = install(monkeypatch, guide_perception())

    report, code = target.capture_target(
        tmp_path, label="guide_page", max_attempts=2, interval_seconds=0,
        cfg=Config(),
    )

    assert code == 0 and report["captured"] is True
    assert report["attempts"][0]["matched_target"] == "guide_page"
    assert report["attempts"][0]["matched_keywords"] == ["星际和平指南+每日实训"]
    assert report["attempts"][0]["ocr"][0]["score"] == 0.99
    manifest = json.loads((tmp_path / "corpus" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["label"] == "guide_page"
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
    assert capture.closed is True


@pytest.mark.parametrize("ocr", [
    [{"text": "星际和平指南"}],
    [{"text": "每日实训"}],
    [{"text": "指南"}, {"text": "每日实训"}],
])
def test_partial_guide_semantics_are_not_captured(tmp_path, monkeypatch, ocr):
    install(monkeypatch, guide_perception(ocr=ocr))

    report, code = target.capture_target(
        tmp_path, label="guide_page", max_attempts=1, interval_seconds=0,
        cfg=Config(),
    )

    assert code == 1 and report["captured"] is False
    assert report["attempts"][0]["semantic_match"] is False
    assert not (tmp_path / "corpus").exists()


def test_other_screen_with_guide_words_is_not_captured(tmp_path, monkeypatch):
    install(monkeypatch, guide_perception(screen_id="task_menu", primary="task_menu"))

    report, code = target.capture_target(
        tmp_path, label="guide_page", max_attempts=1, interval_seconds=0,
        cfg=Config(),
    )

    assert code == 1 and report["captured"] is False
    assert report["attempts"][0]["semantic_match"] is False
    assert not (tmp_path / "corpus").exists()


def test_generated_graph_has_non_actionable_guide_node():
    graph = ScreenGraph.from_yaml([Path("assets/screens/screens.yaml")])
    node = graph.require("guide_page")

    assert node.actionable is False
    assert len(node.edges) == 1
    assert node.edges[0].passive is True
    assert node.edges[0].target == "phone_menu"
    assert "manual_only" in node.edges[0].tags
    assert node.meta["capture_only"] is True
    open_edge = graph.require("phone_menu").edge("manual_open_guide")
    assert open_edge is not None
    assert open_edge.passive is True
    assert open_edge.kind == "wait"
    assert open_edge.target == "guide_page"
    assert "manual_only" in open_edge.tags
    assert node.ocr_semantic_groups == [
        ["星际和平指南", "每日实训"],
        ["星际和平指南", "活跃度"],
        ["星际和平指南", "领取奖励"],
    ]


@pytest.mark.parametrize("term", ["每日实训", "活跃度", "领取奖励"])
def test_guide_ocr_group_drives_fusion_without_nn(term):
    graph = ScreenGraph.from_yaml([Path("assets/screens/screens.yaml")])
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[
            OcrHit("星际和平指南", Rect(20, 20, 200, 40), 0.99),
            OcrHit(term, Rect(20, 80, 200, 40), 0.98),
        ],
    )

    estimate = StateEstimator(graph, FusionConfig(unknown_threshold=0.45)).estimate(perception)

    assert estimate.screen_id == "guide_page"
    assert estimate.known is True


def test_daily_training_wins_when_all_training_terms_are_present():
    graph = ScreenGraph.from_yaml([Path("assets/screens/screens.yaml")])
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[
            OcrHit("星际和平指南", Rect(20, 20, 200, 40), 0.99),
            OcrHit("每日实训", Rect(20, 80, 200, 40), 0.98),
            OcrHit("活跃度", Rect(20, 140, 200, 40), 0.97),
        ],
    )

    estimate = StateEstimator(graph, FusionConfig(unknown_threshold=0.45)).estimate(perception)

    assert estimate.screen_id == "daily_training"
    assert estimate.known is True


def test_verifier_rejects_real_style_phone_menu(tmp_path, monkeypatch):
    image = tmp_path / "frame.png"
    image.write_bytes(b"fake-image")
    monkeypatch.setattr(verifier.Config, "load", lambda: Config())
    monkeypatch.setattr(verifier, "_perceive", lambda cfg, path: {
        "screen_id": "phone_menu",
        "known": True,
        "confidence": 0.9,
        "ocr": [{"text": "指南"}, {"text": "每日实训"}],
    })

    report = verifier.verify(image, expect="reject", min_confidence=0.45)

    assert report["passed"] is True
    assert report["fixture"] is False
    assert report["would_capture"] is False
    assert report["semantic_match"] is False
    assert report["input_controller_created"] is False
    assert report["coverage_counted"] is False


def test_verifier_accepts_strict_guide_semantics(tmp_path, monkeypatch):
    image = tmp_path / "frame.png"
    image.write_bytes(b"fake-image")
    monkeypatch.setattr(verifier.Config, "load", lambda: Config())
    monkeypatch.setattr(verifier, "_perceive", lambda cfg, path: guide_perception())

    report = verifier.verify(image, expect="capture", min_confidence=0.45, fixture=True)

    assert report["passed"] is True
    assert report["fixture"] is True
    assert report["would_capture"] is True
    assert report["matched_groups"] == ["星际和平指南+每日实训"]
    assert report["ocr"][0]["score"] == 0.99


def test_verifier_expectation_mismatch_fails(tmp_path, monkeypatch):
    image = tmp_path / "frame.png"
    image.write_bytes(b"fake-image")
    monkeypatch.setattr(verifier.Config, "load", lambda: Config())
    monkeypatch.setattr(verifier, "_perceive", lambda cfg, path: guide_perception())

    report = verifier.verify(image, expect="reject", min_confidence=0.45)

    assert report["passed"] is False
    assert report["would_capture"] is True
