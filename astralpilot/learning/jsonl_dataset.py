"""把经验库导出的 JSONL 标注校验、去重并转成 UINet 可训练数据集。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import tempfile
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from astralpilot.core.encoding import ensure_utf8_stdio


class LabelImportError(ValueError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _labels(record: dict[str, Any], line: int) -> list[str]:
    raw = record.get("labels")
    if not isinstance(raw, list) or not raw:
        raise LabelImportError(f"第 {line} 行 labels 必须是非空列表")
    if any(not isinstance(name, str) for name in raw):
        raise LabelImportError(f"第 {line} 行 labels 必须全部是字符串")
    names = sorted({name.strip() for name in raw if name.strip()})
    if not names:
        raise LabelImportError(f"第 {line} 行 labels 为空")
    return names


def _check_dataset(root: Path) -> dict[str, Any]:
    from astralpilot.perception.uinet.dataset import UiDataset, discover_labels

    labels = discover_labels([root])
    train = UiDataset([root], labels, split="train")
    val = UiDataset([root], labels, split="val")
    total = len(train) + len(val)
    if total == 0:
        raise LabelImportError("生成的数据集无法被 UiDataset 读取")
    dataset = train if len(train) else val
    image, target, indices = dataset[0]
    return {
        "loadable": True,
        "labels": labels,
        "train_items": len(train),
        "val_items": len(val),
        "tensor_shape": list(image.shape),
        "target_shape": list(target.shape),
        "positive_labels": int(target.sum().item()),
        "index_tensor_shape": list(indices.shape),
    }


def import_labels_jsonl(
    inputs: Sequence[str | Path],
    out_dir: str | Path,
    *,
    allow_fixtures: bool = False,
    kinds: Sequence[str] = ("human", "pseudo"),
    check_dataset: bool = False,
) -> dict[str, Any]:
    started = time.perf_counter()
    out = Path(out_dir).resolve()
    if out.exists():
        if not out.is_dir() or any(out.iterdir()):
            raise FileExistsError(f"输出目录必须不存在或为空: {out}")
        out.rmdir()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{out.name}.tmp-", dir=out.parent))
    images_dir = work / "images"
    images_dir.mkdir()
    allowed_kinds = set(kinds)
    seen: dict[str, tuple[tuple[str, ...], str, bool, str]] = {}
    rows: list[dict[str, str]] = []
    input_reports: list[dict[str, Any]] = []
    records_seen = 0
    duplicates = 0
    skipped_fixtures = 0
    skipped_kinds = 0
    fixture_imported = 0
    non_fixture_imported = 0

    try:
        for raw_input in inputs:
            source = Path(raw_input).expanduser().resolve()
            data = source.read_bytes()
            input_reports.append({"path": str(source), "sha256": _sha256(data)})
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise LabelImportError(f"{source}: 不是 UTF-8 文本: {exc}") from exc
            for line_no, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                records_seen += 1
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise LabelImportError(f"{source}:{line_no}: JSON 解析失败: {exc}") from exc
                if not isinstance(record, dict):
                    raise LabelImportError(f"{source}:{line_no}: 记录必须是对象")
                kind = str(record.get("kind") or "")
                if kind not in allowed_kinds:
                    skipped_kinds += 1
                    continue
                names = _labels(record, line_no)
                screen_id = str(record.get("screen_id") or "").strip()
                if not screen_id:
                    raise LabelImportError(f"{source}:{line_no}: screen_id 为空")
                meta = record.get("meta") or {}
                if not isinstance(meta, dict):
                    raise LabelImportError(f"{source}:{line_no}: meta 必须是对象")
                fixture = bool(meta.get("fixture")) or meta.get("source_kind") == "fixture"
                if fixture and not allow_fixtures:
                    skipped_fixtures += 1
                    continue
                frame_value = record.get("frame_path")
                expected_hash = str(record.get("frame_sha256") or "").lower()
                if not isinstance(frame_value, str) or not frame_value:
                    raise LabelImportError(f"{source}:{line_no}: frame_path 为空")
                if len(expected_hash) != 64 or any(ch not in "0123456789abcdef" for ch in expected_hash):
                    raise LabelImportError(f"{source}:{line_no}: frame_sha256 格式错误")
                frame = Path(frame_value).expanduser()
                if not frame.is_absolute():
                    frame = source.parent / frame
                frame = frame.resolve()
                try:
                    frame_data = frame.read_bytes()
                except OSError as exc:
                    raise LabelImportError(f"{source}:{line_no}: 读取画面失败: {exc}") from exc
                actual_hash = _sha256(frame_data)
                if actual_hash != expected_hash:
                    raise LabelImportError(
                        f"{source}:{line_no}: 画面哈希不符: expected={expected_hash} actual={actual_hash}"
                    )
                image = cv2.imdecode(np.frombuffer(frame_data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is None or image.size == 0:
                    raise LabelImportError(f"{source}:{line_no}: 画面不是可解码图片: {frame}")
                key = actual_hash
                label_key = tuple(names)
                if key in seen:
                    old_labels, old_screen, old_fixture, old_frame = seen[key]
                    if old_labels != label_key or old_screen != screen_id:
                        raise LabelImportError(
                            f"{source}:{line_no}: 同一画面标签冲突: "
                            f"{old_frame}=({old_screen},{old_labels}) {frame}=({screen_id},{label_key})"
                        )
                    if old_fixture != fixture:
                        raise LabelImportError(f"{source}:{line_no}: 同一画面来源冲突: {old_frame} / {frame}")
                    duplicates += 1
                    continue
                seen[key] = (label_key, screen_id, fixture, str(frame))
                suffix = frame.suffix.lower() if frame.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"} else ".png"
                filename = f"{actual_hash}{suffix}"
                (images_dir / filename).write_bytes(frame_data)
                source_name = f"jsonl:fixture:{kind}" if fixture else f"jsonl:{kind}"
                rows.append({
                    "filename": filename,
                    "screen_id": screen_id,
                    "labels": ";".join(names),
                    "split": "train",
                    "source": source_name,
                })
                if fixture:
                    fixture_imported += 1
                else:
                    non_fixture_imported += 1

        if not rows:
            raise LabelImportError("没有可导入的标注样本")
        fields = ["filename", "screen_id", "labels", "split", "source"]
        with (work / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        per_label: Counter[str] = Counter()
        per_kind: Counter[str] = Counter()
        for row in rows:
            per_kind[row["source"]] += 1
            per_label.update(row["labels"].split(";"))
        dataset_check = _check_dataset(work) if check_dataset else None
        report = {
            "schema_version": 1,
            "inputs": input_reports,
            "out": str(out),
            "records_seen": records_seen,
            "imported": len(rows),
            "duplicates": duplicates,
            "skipped_fixtures": skipped_fixtures,
            "skipped_kinds": skipped_kinds,
            "fixture_records_imported": fixture_imported,
            "non_fixture_records_imported": non_fixture_imported,
            "per_label": dict(sorted(per_label.items())),
            "per_source": dict(sorted(per_kind.items())),
            "labels_csv_sha256": _sha256((work / "labels.csv").read_bytes()),
            "dataset_check": dataset_check,
            "provenance_note": "non_fixture 仅表示未标记为 fixture，不单独证明真实游戏来源",
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        with (work / "import_report.json").open("w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
        work.replace(out)
        report["out"] = str(out)
        return report
    finally:
        if work.exists():
            shutil.rmtree(work)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="校验 JSONL 标注并生成 UINet 数据集")
    parser.add_argument("--input", nargs="+", required=True, help="ExperienceStore 导出的 JSONL 文件")
    parser.add_argument("--out", required=True, help="不存在或为空的数据集目录")
    parser.add_argument("--allow-fixtures", action="store_true", help="允许导入 meta.fixture=true 的夹具")
    parser.add_argument("--kinds", default="human,pseudo", help="允许的标注类型，逗号分隔")
    parser.add_argument("--check", action="store_true", help="用 UiDataset 实际读取生成的数据集")
    args = parser.parse_args(argv)
    try:
        report = import_labels_jsonl(
            args.input,
            args.out,
            allow_fixtures=args.allow_fixtures,
            kinds=[name.strip() for name in args.kinds.split(",") if name.strip()],
            check_dataset=args.check,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (LabelImportError, OSError) as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    except Exception as exc:  # noqa: BLE001
        print(traceback.format_exc())
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
