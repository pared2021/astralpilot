"""已验证真实截图归一化导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_verified_real_screenshot as importer


def make_report(root: Path, *, connected: bool = True, width: int = 1365, height: int = 768):
    image = root / "map.png"
    assert cv2.imwrite(str(image), np.full((height, width, 3), 50, dtype=np.uint8))
    report = {
        "real_game_connected": connected,
        "window": {"title": "崩坏：星穹铁道"},
        "screenshots": [{
            "path": str(image.resolve()),
            "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
            "bytes": image.stat().st_size,
            "width": width,
            "height": height,
        }],
    }
    report_path = root / "computer_use_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return image, report_path


def test_verified_screenshot_is_normalized_and_imported(tmp_path):
    image, report = make_report(tmp_path)
    corpus = tmp_path / "corpus"
    jsonl = tmp_path / "map.jsonl"
    dataset = tmp_path / "dataset"
    out = tmp_path / "import_report.json"

    result = importer.import_verified_real_screenshot(
        image, report, label="map", screenshot_index=0, corpus_dir=corpus,
        jsonl_path=jsonl, dataset_dir=dataset, out_report_path=out,
    )

    assert result["transform"] == {
        "type": "resize", "from": [1365, 768], "to": [1920, 1080],
        "interpolation": "lanczos4",
    }
    assert result["capture"]["source_kind"] == "offline_image"
    assert result["capture"]["width"] == 1920 and result["capture"]["height"] == 1080
    assert result["dataset"]["dataset_check"]["loadable"] is True
    record = json.loads(jsonl.read_text(encoding="utf-8"))
    assert record["labels"] == ["map"]
    assert record["meta"]["source_sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert record["meta"]["transform"]["type"] == "resize"
    assert record["meta"]["input_controller_created"] is False
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["source_kind"] == "offline_image"


def test_unconnected_report_is_rejected_before_publishing(tmp_path):
    image, report = make_report(tmp_path, connected=False)
    with pytest.raises(ValueError, match="real_game_connected=true"):
        importer.import_verified_real_screenshot(
            image, report, label="map", screenshot_index=0,
            corpus_dir=tmp_path / "corpus", jsonl_path=tmp_path / "map.jsonl",
            dataset_dir=tmp_path / "dataset", out_report_path=tmp_path / "out.json",
        )
    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_hash_mismatch_is_rejected_before_publishing(tmp_path):
    image, report = make_report(tmp_path)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["screenshots"][0]["sha256"] = "0" * 64
    report.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 不匹配"):
        importer.import_verified_real_screenshot(
            image, report, label="map", screenshot_index=0,
            corpus_dir=tmp_path / "corpus", jsonl_path=tmp_path / "map.jsonl",
            dataset_dir=tmp_path / "dataset", out_report_path=tmp_path / "out.json",
        )
    assert not (tmp_path / "dataset").exists()


def test_full_hd_screenshot_keeps_original_pixels(tmp_path):
    image, report = make_report(tmp_path, width=1920, height=1080)
    result = importer.import_verified_real_screenshot(
        image, report, label="map", screenshot_index=0,
        corpus_dir=tmp_path / "corpus", jsonl_path=tmp_path / "map.jsonl",
        dataset_dir=tmp_path / "dataset", out_report_path=tmp_path / "out.json",
    )
    assert result["transform"]["type"] == "none"
    assert result["source_sha256"] == result["capture"]["sha256"]
