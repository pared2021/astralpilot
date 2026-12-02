"""真实 dialog OCR 变体验证器测试。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.core.config import ASSETS_DIR
from astralpilot.core.types import OcrHit, Rect
from scripts import verify_dialog_ocr_variants as verifier


def hit(text: str, score: float = 0.95) -> OcrHit:
    return OcrHit(text=text, rect=Rect(10, 10, 100, 30), score=score)


def write_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), np.full((540, 960, 3), 30, dtype=np.uint8))


def test_semantic_match_requires_exact_high_score_items():
    matched, texts, groups = verifier.match_semantic([
        hit("我如何遇到你的父亲"),
        hit("与同伴们商讨对策"),
    ])
    assert matched is True
    assert groups == ["我如何遇到你的父亲+与同伴们商讨对策"]
    assert texts == ["我如何遇到你的父亲", "与同伴们商讨对策"]


def test_semantic_match_rejects_low_score_and_cross_item_assembly():
    low = verifier.match_semantic([
        hit("我如何遇到你的父亲", 0.79),
        hit("与同伴们商讨对策"),
    ])
    split = verifier.match_semantic([
        hit("我如何遇到你的"),
        hit("父亲与同伴们商讨对策"),
    ])
    assert low[0] is False
    assert split[0] is False


def test_default_variants_are_bounded_and_unique():
    names = [item["name"] for item in verifier.DEFAULT_VARIANTS]
    assert len(names) == len(set(names))
    assert len(names) == 16
    assert all(item["preprocess"] in {"none", "auto", "binarize"} for item in verifier.DEFAULT_VARIANTS)
    assert all(item["scale"] in {1.0, 2.0} for item in verifier.DEFAULT_VARIANTS)


def test_dialog_graph_contains_verified_semantic_groups():
    paths = sorted((ASSETS_DIR / "screens").glob("*.yaml"))
    graph = ScreenGraph.from_yaml(paths)
    groups = graph.require("dialog").ocr_semantic_groups
    assert ["Enter", "旁听"] in groups
    assert ["自动", "加速"] in groups


def test_recognize_roi_variant_uses_public_ocr_interface():
    class FakeOcr:
        def __init__(self):
            self.calls = []

        def recognize(self, frame, regions=None, force=False, preprocess=None):
            self.calls.append((regions, force, preprocess))
            return [hit("Enter"), hit("旁听")]

        @staticmethod
        def _preprocess(image, mode):
            return image

    fake = FakeOcr()
    frame = verifier.Frame(np.zeros((540, 960, 3), dtype=np.uint8), source="test")
    variant = {"name": "left", "roi": (40, 760, 1450, 260),
               "preprocess": "auto", "scale": 1.0}

    hits, prepared, elapsed = verifier.recognize_variant(frame, variant, fake)

    assert [item.text for item in hits] == ["Enter", "旁听"]
    assert fake.calls[0][0][0].as_tuple() == (40, 760, 1450, 260)
    assert fake.calls[0][1] is True
    assert fake.calls[0][2] == "auto"
    assert prepared.shape == (260, 1450, 3)
    assert elapsed >= 0


def test_run_variants_selects_semantic_best(tmp_path):
    image = tmp_path / "dialog.png"
    write_image(image)

    class FakeOcr:
        def __init__(self, config):
            self.config = config

        def recognize(self, frame, regions=None, force=False, preprocess=None):
            if regions and regions[0].as_tuple() == (40, 760, 1450, 260):
                return [hit("Enter"), hit("旁听")]
            return []

        @staticmethod
        def _preprocess(image, mode):
            return image

    report = verifier.run_variants(
        image,
        variants=[{
            "name": "left_auto", "roi": (40, 760, 1450, 260),
            "preprocess": "auto", "scale": 1.0,
        }],
        ocr_factory=FakeOcr,
    )

    assert report["summary"]["semantic_match"] == 1
    assert report["best"]["name"] == "left_auto"
    assert report["best"]["matched_groups"] == ["Enter+旁听"]
    assert report["input_controller_created"] is False


def test_cli_writes_fail_closed_report(tmp_path, monkeypatch, capsys):
    image = tmp_path / "dialog.png"
    write_image(image)
    out = tmp_path / "report.json"
    monkeypatch.setattr(verifier, "run_variants", lambda *args, **kwargs: {
        "schema_version": 1,
        "summary": {"variants_total": 1, "variants_ok": 1,
                    "variants_error": 0, "semantic_match": 0,
                    "best_variant": "full_auto"},
        "best": {"name": "full_auto", "semantic_match": False,
                 "matched_groups": [], "text_count": 0, "elapsed_ms": 1.0},
    })

    code = verifier.main(["--image", str(image), "--out-report", str(out)])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 1
    assert report["summary"]["semantic_match"] == 0
    assert "best_variant" in capsys.readouterr().out
