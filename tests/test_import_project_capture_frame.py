"""项目 capture-only 真实帧导入语料和训练数据集的测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_project_capture_frame as importer


def make_capture(root: Path, *, clicked: bool = False, wrong_size: bool = False):
    output = root / "capture"
    output.mkdir(parents=True)
    image = output / "before.png"
    height, width = (768, 1365) if wrong_size else (1080, 1920)
    assert cv2.imwrite(str(image), np.full((height, width, 3), 40, dtype=np.uint8))
    report = {
        "capture_only": True,
        "capture_ok": True,
        "click_requested": clicked,
        "click_attempted": clicked,
        "output": str(output),
        "width": width,
        "height": height,
        "hwnd": 123,
    }
    report_path = root / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return image, report_path


def test_import_capture_only_frame_publishes_corpus_jsonl_and_dataset(tmp_path):
    image, report = make_capture(tmp_path)
    corpus = tmp_path / "corpus"
    jsonl = tmp_path / "labels.jsonl"
    dataset = tmp_path / "dataset"
    out = tmp_path / "import_report.json"

    result = importer.import_project_capture_frame(
        image, report, label="world", corpus_dir=corpus, jsonl_path=jsonl,
        dataset_dir=dataset, out_report_path=out,
    )

    assert result["capture"]["source_kind"] == "window_capture"
    assert result["capture"]["label"] == "world"
    assert result["dataset"]["imported"] == 1
    assert result["dataset"]["dataset_check"]["loadable"] is True
    assert result["input_controller_created"] is False
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["source_path"] == str(image.resolve())
    record = json.loads(jsonl.read_text(encoding="utf-8"))
    assert record["labels"] == ["world"]
    assert record["meta"]["fixture"] is False
    assert record["meta"]["source_sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert record["meta"]["source_report_sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()
    assert json.loads(out.read_text(encoding="utf-8"))["dataset"]["imported"] == 1


def test_clicked_capture_is_rejected_before_publishing(tmp_path):
    image, report = make_capture(tmp_path, clicked=True)
    corpus = tmp_path / "corpus"

    with pytest.raises(ValueError, match="点击请求或点击尝试"):
        importer.import_project_capture_frame(
            image, report, label="world", corpus_dir=corpus,
            jsonl_path=tmp_path / "labels.jsonl", dataset_dir=tmp_path / "dataset",
            out_report_path=tmp_path / "report_out.json",
        )

    assert not corpus.exists()
    assert not (tmp_path / "labels.jsonl").exists()
    assert not (tmp_path / "dataset").exists()


def test_report_image_path_must_match_output_before(tmp_path):
    image, report = make_capture(tmp_path)
    moved = tmp_path / "moved.png"
    image.replace(moved)

    with pytest.raises(ValueError, match="output/before.png"):
        importer.import_project_capture_frame(
            moved, report, label="world", corpus_dir=tmp_path / "corpus",
            jsonl_path=tmp_path / "labels.jsonl", dataset_dir=tmp_path / "dataset",
            out_report_path=tmp_path / "report_out.json",
        )


def test_non_16_9_capture_is_rejected_without_dataset(tmp_path):
    image, report = make_capture(tmp_path, wrong_size=True)

    with pytest.raises(ValueError, match="16:9"):
        importer.import_project_capture_frame(
            image, report, label="world", corpus_dir=tmp_path / "corpus",
            jsonl_path=tmp_path / "labels.jsonl", dataset_dir=tmp_path / "dataset",
            out_report_path=tmp_path / "report_out.json",
        )

    assert not (tmp_path / "dataset").exists()
