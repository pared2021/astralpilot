"""冻结测试集构建器的负对照/篡改测试。

要证明的是"划分规则真的能抓污染"，而不是只对原图有效：
1. 训练图原样拷贝 -> 必须判污染（精确 sha256 命中）；
2. 训练图**轻微扰动**后的拷贝（sha256 变了）-> 必须仍判污染（感知近重复）；
3. 与训练语料无关的真实帧 -> 必须判干净。

只读：不修改 data/ 下任何语料，临时产物只落在 tmp_path。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts.build_frozen_real_test_set import (
    TRAIN_IMAGE_DIRS,
    collect_frames,
    hamming,
    load_training_index,
    perceptual_hash,
)

ROOT = Path(__file__).resolve().parents[1]


def _first_training_image() -> Path:
    """挑一张**真实**训练图（jsonl_* 目录，文件名即 sha256）。

    合成集（data/dataset/images）不参与感知近重复比对（绘制图 vs 真实截图无意义），
    所以近重复用例必须用真实训练图做基准。
    """
    for raw_dir in TRAIN_IMAGE_DIRS:
        if raw_dir == "data/dataset/images":
            continue
        directory = ROOT / raw_dir
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.png")):
            return path
    pytest.skip("没有可用的真实训练语料图片")


def _write_manifest(directory: Path, frames: list[dict]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps({"frames": frames}, ensure_ascii=False), encoding="utf-8")
    return manifest


def _classify(manifest: Path) -> dict:
    frames, _problems = collect_frames([manifest])
    index, real_train_images = load_training_index()
    train_hashes = []
    for digest, path in real_train_images:
        value = perceptual_hash(path)
        if value is not None:
            train_hashes.append((digest, value))
    result = {}
    for frame in frames:
        near = []
        frame_hash = perceptual_hash(Path(frame["path"]))
        for digest, value in train_hashes:
            distance = hamming(frame_hash, value)
            if distance <= 8:
                near.append({"train_sha256": digest, "distance": distance})
        contaminated = frame["sha256"] in index or bool(near)
        result[frame["path"]] = {
            "label": frame["label"],
            "exact": frame["sha256"] in index,
            "near": near,
            "contaminated": contaminated,
        }
    return result


def test_exact_training_copy_is_contaminated(tmp_path) -> None:
    source = _first_training_image()
    copy = tmp_path / "exact.png"
    shutil.copy2(source, copy)
    manifest = _write_manifest(tmp_path / "exact", [
        {"label": "world", "path": str(copy), "source_kind": "window_capture"},
    ])
    verdict = _classify(manifest)[str(copy)]
    assert verdict["exact"] is True
    assert verdict["contaminated"] is True


def test_perturbed_training_copy_is_still_contaminated(tmp_path) -> None:
    """sha256 变了（不再是精确命中），但感知近重复仍必须把它判成污染。"""
    source = _first_training_image()
    image = cv2.imread(str(source), cv2.IMREAD_COLOR)
    assert image is not None
    noisy = image.copy()
    rng = np.random.default_rng(1234)
    noisy = np.clip(noisy.astype(np.int16) + rng.integers(-6, 7, noisy.shape), 0, 255).astype(np.uint8)
    copy = tmp_path / "perturbed.png"
    cv2.imwrite(str(copy), noisy)
    manifest = _write_manifest(tmp_path / "perturbed", [
        {"label": "world", "path": str(copy), "source_kind": "window_capture"},
    ])
    verdict = _classify(manifest)[str(copy)]
    assert verdict["exact"] is False, "扰动后 sha256 必须变化，否则这条测的不是近重复"
    assert verdict["near"], "感知近重复必须命中训练图"
    assert verdict["contaminated"] is True


def test_unrelated_frame_stays_clean(tmp_path) -> None:
    """与训练语料无关的帧必须留在干净集（不能过度判污染）。"""
    samples = sorted((ROOT / "data/real_frames/daily_training_live_20261130").glob("*.png"))
    if not samples:
        pytest.skip("没有可用的干净真实帧")
    source = samples[0]
    copy = tmp_path / "clean.png"
    shutil.copy2(source, copy)
    manifest = _write_manifest(tmp_path / "clean", [
        {"label": "daily_training", "path": str(copy), "source_kind": "window_capture"},
    ])
    verdict = _classify(manifest)[str(copy)]
    assert verdict["exact"] is False
    assert verdict["near"] == []
    assert verdict["contaminated"] is False
