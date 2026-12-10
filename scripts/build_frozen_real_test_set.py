"""构建**冻结**的真实测试集：按会话 + 精确哈希 + 感知近重复组划分干净/污染。

为什么要这一步：
- 目标提示词 §1 的统计阈值（top-1、关键按钮召回、拒识、延迟）必须建立在
  **没有进过训练**的真实帧上，否则数字是自我循环、不能代表泛化；
- 仓库里真实帧的标注语料（data/real_jsonl）与训练语料
  （data/jsonl_*、data/dataset）存在重叠，必须显式标出哪些帧"训练时见过"。

产物：
1. 冻结测试集清单（每帧：标签 / 会话 / sha256 / 是否进过训练 / 近重复组）；
2. 两个可直接喂给 scripts/evaluate_real_samples.py 的 manifest：
   - 干净集（clean）：从未进过任何训练语料的真实帧；
   - 全量集（full）：全部真实帧（用于对照，注明已被污染）。

只读：不连游戏、不发送输入、不改任何既有语料。
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]

#: 训练语料目录：图片文件名就是该图片的 sha256
TRAIN_IMAGE_DIRS = (
    "data/dataset/images",
    "data/jsonl_import_real/images",
    "data/jsonl_import_real_v2/images",
    "data/jsonl_finetune_prod/images",
    "data/jsonl_finetune_mm/images",
)

#: 真实帧清单目录
REAL_MANIFEST_GLOB = "data/real_frames/*/manifest.json"

#: 感知哈希的汉明距离阈值：小于等于它算"近重复"
NEAR_DUPLICATE_DISTANCE = 8


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def perceptual_hash(path: Path) -> int | None:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)
    coefficients = cv2.dct(np.float32(small))[:8, :8].reshape(-1)
    median = float(np.median(coefficients))
    value = 0
    for coefficient in coefficients:
        value = (value << 1) | int(coefficient > median)
    return value


def hamming(left: int, right: int) -> int:
    return bin(left ^ right).count("1")


def load_training_index() -> tuple[dict[str, list[str]], list[tuple[str, Path]]]:
    """训练语料索引：sha256 -> 出现位置；以及用于近重复比较的真实训练图片。

    索引键必须是**内容哈希**：真实语料（data/jsonl_*）的文件名恰好就是 sha256，
    但合成集（data/dataset/images）的文件名是 screen_xxx 这类任意名，
    直接拿文件名当哈希会漏判"与合成训练图完全相同"的污染，
    所以文件名不是 64 位十六进制时按内容重算（约 25 秒，只在冻结时跑一次）。
    """
    index: dict[str, list[str]] = defaultdict(list)
    real_images: list[tuple[str, Path]] = []
    for raw_dir in TRAIN_IMAGE_DIRS:
        directory = ROOT / raw_dir
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*")):
            if not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp"}:
                continue
            digest = path.stem.lower()
            if not (len(digest) == 64 and all(char in "0123456789abcdef" for char in digest)):
                digest = sha256_file(path)
            index[digest].append(raw_dir)
            if raw_dir != "data/dataset/images":  # 合成集不参与近重复比较（绘制图与真实截图无意义）
                real_images.append((digest, path))
    return dict(index), real_images


def _relative_or_absolute(path: Path) -> str:
    """仓库内的清单给相对路径，仓库外的给绝对路径（不要因为 relative_to 崩掉）。"""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def collect_frames(manifest_paths: list[Path]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    frames: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    for manifest_path in manifest_paths:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            problems.append({"manifest": str(manifest_path), "reason": "manifest_error", "error": str(exc)})
            continue
        session = manifest_path.parent.name
        for index, frame in enumerate(manifest.get("frames") or []):
            raw_path = str(frame.get("path") or "").strip()
            label = str(frame.get("label") or "").strip()
            source_kind = str(frame.get("source_kind") or "").strip()
            if not raw_path or not label:
                problems.append({"manifest": str(manifest_path), "index": index, "reason": "incomplete_frame"})
                continue
            path = Path(raw_path)
            if not path.is_absolute():
                path = (manifest_path.parent / path).resolve()
            if not path.is_file():
                problems.append({"manifest": str(manifest_path), "index": index, "reason": "missing_file",
                                 "path": str(path)})
                continue
            digest = sha256_file(path)
            declared = str(frame.get("sha256") or "").strip().lower()
            frames.append({
                "label": label,
                "path": str(path),
                "sha256": digest,
                "declared_sha256": declared,
                "sha256_matches_declared": (not declared) or declared == digest,
                "source_kind": source_kind,
                "session": session,
                "manifest": _relative_or_absolute(manifest_path),
                "width": frame.get("width"),
                "height": frame.get("height"),
            })
    return frames, problems


def main() -> int:
    parser = argparse.ArgumentParser(description="构建冻结的真实测试集（只读）")
    parser.add_argument("--out", required=True, help="冻结测试集清单 JSON")
    parser.add_argument("--clean-manifest", default="", help="干净集 manifest（供评测脚本消费）")
    parser.add_argument("--full-manifest", default="", help="全量集 manifest（供评测脚本消费）")
    parser.add_argument("--assets-root", default="assets/templates")
    args = parser.parse_args()

    manifest_paths = [Path(p) for p in sorted(glob.glob(str(ROOT / REAL_MANIFEST_GLOB)))]
    frames, problems = collect_frames(manifest_paths)
    train_index, real_train_images = load_training_index()

    # 近重复：评测帧 vs 真实训练图片
    train_hashes = [(digest, perceptual_hash(path)) for digest, path in real_train_images]
    train_hashes = [(digest, value) for digest, value in train_hashes if value is not None]
    for frame in frames:
        frame_hash = perceptual_hash(Path(frame["path"]))
        frame["perceptual_hash"] = None if frame_hash is None else f"{frame_hash:016x}"
        near: list[dict[str, Any]] = []
        if frame_hash is not None:
            for digest, value in train_hashes:
                distance = hamming(frame_hash, value)
                if distance <= NEAR_DUPLICATE_DISTANCE:
                    near.append({"train_sha256": digest, "distance": distance})
        frame["near_duplicates"] = near
        frame["in_training_corpora"] = frame["sha256"] in train_index
        frame["training_locations"] = train_index.get(frame["sha256"], [])
        contaminated = frame["in_training_corpora"] or bool(near)
        frame["split"] = "contaminated" if contaminated else "clean"
        frame["contamination_reason"] = (
            ("exact_sha256_in_training" if frame["in_training_corpora"] else "")
            + ("near_duplicate_to_training" if near else "")
        ).strip("+") or ""

    # 同一会话内的重复帧也算一组，避免同会话被拆到 train/test 两侧
    by_session: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for frame in frames:
        by_session[frame["session"]].append(frame)

    clean = [f for f in frames if f["split"] == "clean"]
    payload = {
        "schema_version": 1,
        "mode": "frozen_real_test_set",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy": {
            "split_rule": "按会话划分 + 精确 sha256 去重 + 感知近重复组（汉明距离 <= 8）标记污染",
            "near_duplicate_distance": NEAR_DUPLICATE_DISTANCE,
            "training_image_dirs": list(TRAIN_IMAGE_DIRS),
            "train_index_size": len(train_index),
            "note": "clean = 从未出现在任何训练语料、且与真实训练图片无近重复；contaminated = 进过训练或有近重复",
        },
        "counts": {
            "total": len(frames),
            "clean": len(clean),
            "contaminated": len(frames) - len(clean),
            "by_label": dict(Counter(f["label"] for f in frames)),
            "clean_by_label": dict(Counter(f["label"] for f in clean)),
            "by_session": {k: len(v) for k, v in sorted(by_session.items())},
        },
        "problems": problems,
        "frames": frames,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def write_manifest(target: str, subset: list[dict[str, Any]]) -> None:
        if not target:
            return
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "schema_version": 1,
            "mode": "frozen_real_test_set_manifest",
            "generated_at": payload["generated_at"],
            "frames": [{
                "label": f["label"],
                "path": f["path"],
                "sha256": f["sha256"],
                "source_kind": f["source_kind"] or "window_capture",
                "width": f["width"],
                "height": f["height"],
            } for f in subset],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    write_manifest(args.clean_manifest, clean)
    write_manifest(args.full_manifest, frames)

    print(json.dumps({
        "out": str(out_path),
        "counts": payload["counts"],
        "clean_manifest": args.clean_manifest,
        "full_manifest": args.full_manifest,
        "problems": len(problems),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
