"""离线评测真实语料帧；只运行感知，不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections import Counter, defaultdict
from numbers import Real
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.audit_missing_target_frames import read_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402

REAL_SOURCE_KINDS = {"window_capture", "offline_image"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_samples(
    manifest_paths: list[str | Path],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for raw_manifest in manifest_paths:
        manifest_path = Path(raw_manifest).resolve()
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            excluded.append({"manifest": str(manifest_path), "reason": "manifest_error", "error": str(exc)})
            continue
        frames = manifest.get("frames") if isinstance(manifest, dict) else None
        if not isinstance(frames, list):
            excluded.append({"manifest": str(manifest_path), "reason": "frames_not_list"})
            continue
        for index, frame in enumerate(frames):
            base = {"manifest": str(manifest_path), "index": index}
            if not isinstance(frame, dict):
                excluded.append({**base, "reason": "frame_not_object"})
                continue
            label = str(frame.get("label") or "").strip()
            source_kind = str(frame.get("source_kind") or "").strip()
            if frame.get("fixture") is True or source_kind not in REAL_SOURCE_KINDS:
                excluded.append({**base, "reason": "not_real_source", "label": label, "source_kind": source_kind})
                continue
            if not label:
                excluded.append({**base, "reason": "empty_label"})
                continue
            raw_path = str(frame.get("path") or "").strip()
            if not raw_path:
                excluded.append({**base, "reason": "empty_path", "label": label})
                continue
            path = Path(raw_path)
            if not path.is_absolute():
                path = manifest_path.parent / path
            path = path.resolve()
            if not path.is_file():
                excluded.append({**base, "reason": "missing_file", "label": label, "path": str(path)})
                continue
            actual_hash = sha256_file(path)
            expected_hash = str(frame.get("sha256") or "").strip().lower()
            if expected_hash and actual_hash != expected_hash:
                excluded.append({
                    **base,
                    "reason": "sha256_mismatch",
                    "label": label,
                    "path": str(path),
                    "expected_sha256": expected_hash,
                    "actual_sha256": actual_hash,
                })
                continue
            sample = {
                "label": label,
                "path": str(path),
                "sha256": actual_hash,
                "source_kind": source_kind,
                "source_path": str(frame.get("source_path") or ""),
                "manifest": str(manifest_path),
                "manifest_index": index,
                "width": frame.get("width"),
                "height": frame.get("height"),
            }
            candidates.append(sample)
            by_hash[actual_hash].append(sample)

    conflicts: list[dict[str, Any]] = []
    conflicted_hashes: set[str] = set()
    for digest, records in by_hash.items():
        labels = sorted({record["label"] for record in records})
        if len(labels) > 1:
            conflicted_hashes.add(digest)
            conflicts.append({
                "sha256": digest,
                "labels": labels,
                "paths": [record["path"] for record in records],
            })

    samples: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in candidates:
        digest = record["sha256"]
        if digest in conflicted_hashes:
            excluded.append({**record, "reason": "cross_label_conflict"})
            continue
        if digest in seen:
            excluded.append({**record, "reason": "duplicate_sha256"})
            continue
        seen.add(digest)
        samples.append(record)
    return samples, excluded, conflicts


def summarize(frames: list[dict[str, Any]]) -> dict[str, Any]:
    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for frame in frames:
        if frame.get("error"):
            continue
        by_label[str(frame["label"])].append(frame)

    labels: dict[str, Any] = {}
    total = matched_screen = matched_known = 0
    confidence_values: list[float] = []
    wall_values: list[float] = []
    predictions: Counter[str] = Counter()
    for label in sorted(by_label):
        records = by_label[label]
        label_predictions: Counter[str] = Counter()
        label_confidence: list[float] = []
        label_wall: list[float] = []
        label_screen = label_known = 0
        for record in records:
            screen_id = str(record.get("screen_id") or "unknown")
            known = bool(record.get("known"))
            screen_match = screen_id == label
            known_match = screen_match and known
            label_screen += int(screen_match)
            label_known += int(known_match)
            label_predictions[screen_id] += 1
            label_confidence.append(float(record.get("confidence") or 0.0))
            label_wall.append(float(record.get("wall_ms") or 0.0))
        count = len(records)
        labels[label] = {
            "samples": count,
            "screen_match": label_screen,
            "screen_match_rate": round(label_screen / count, 6),
            "known_match": label_known,
            "known_match_rate": round(label_known / count, 6),
            "mean_confidence": round(sum(label_confidence) / count, 6),
            "mean_wall_ms": round(sum(label_wall) / count, 2),
            "predictions": dict(label_predictions),
        }
        total += count
        matched_screen += label_screen
        matched_known += label_known
        confidence_values.extend(label_confidence)
        wall_values.extend(label_wall)
        predictions.update(label_predictions)

    return {
        "samples": total,
        "screen_match": matched_screen,
        "screen_match_rate": round(matched_screen / total, 6) if total else 0.0,
        "known_match": matched_known,
        "known_match_rate": round(matched_known / total, 6) if total else 0.0,
        "mean_confidence": round(sum(confidence_values) / total, 6) if total else 0.0,
        "mean_wall_ms": round(sum(wall_values) / total, 2) if total else 0.0,
        "predictions": dict(predictions),
        "labels": labels,
        "limitation": "Rates describe only the supplied real frames; small per-label counts do not establish generalization.",
    }


def _model_label_metadata(frames: list[dict[str, Any]]) -> tuple[list[str], str | None]:
    metadata: list[tuple[str, ...]] = []
    invalid_reason: str | None = None
    for frame in frames:
        if frame.get("error"):
            continue
        model = frame.get("model")
        labels = model.get("labels") if isinstance(model, dict) else None
        if not isinstance(labels, list) or not labels:
            invalid_reason = "missing_model_labels"
            continue
        if any(not isinstance(label, str) or not label.strip() for label in labels):
            invalid_reason = "invalid_model_labels"
            continue
        normalized = tuple(label.strip() for label in labels)
        if len(set(normalized)) != len(normalized):
            invalid_reason = "duplicate_model_labels"
            continue
        metadata.append(normalized)
    if invalid_reason or not metadata:
        return [], invalid_reason or "missing_model_labels"
    if any(item != metadata[0] for item in metadata[1:]):
        return [], "inconsistent_model_labels"
    return list(metadata[0]), None


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _parse_nn_output(
    nn: Any,
    model_labels: list[str],
) -> tuple[str | None, float | None, bool | None, float | None, str | None]:
    if not isinstance(nn, dict):
        return None, None, None, None, "nn_output_not_object"
    labels = nn.get("labels")
    if not isinstance(labels, dict) or not labels:
        return None, None, None, None, "empty_nn_labels"
    probabilities: dict[str, float] = {}
    for label, value in labels.items():
        if not isinstance(label, str) or not label.strip():
            return None, None, None, None, "invalid_nn_label"
        if isinstance(value, bool) or not isinstance(value, Real):
            return None, None, None, None, "invalid_nn_probability"
        probability = _finite_float(value)
        if probability is None or not 0.0 <= probability <= 1.0:
            return None, None, None, None, "invalid_nn_probability"
        probabilities[label] = probability
    if model_labels and any(label not in model_labels for label in probabilities):
        return None, None, None, None, "nn_label_outside_model_metadata"
    if max(probabilities.values()) <= 0.0:
        return None, None, None, None, "invalid_nn_probability"
    known = nn.get("known")
    if not isinstance(known, bool):
        return None, None, None, None, "invalid_nn_known_flag"
    ood_score = nn.get("ood_score")
    if isinstance(ood_score, bool) or not isinstance(ood_score, Real):
        return None, None, None, None, "invalid_nn_ood_score"
    ood_value = _finite_float(ood_score)
    if ood_value is None or not 0.0 <= ood_value <= 1.0:
        return None, None, None, None, "invalid_nn_ood_score"
    predicted = max(probabilities, key=probabilities.get)
    return predicted, probabilities[predicted], known, ood_value, None


def summarize_nn(frames: list[dict[str, Any]]) -> dict[str, Any]:
    model_labels, metadata_error = _model_label_metadata(frames)
    labels_source = "model_metadata" if model_labels else metadata_error
    records: list[dict[str, Any]] = []
    supported: list[dict[str, Any]] = []
    open_set: list[dict[str, Any]] = []
    invalid_predictions: list[dict[str, Any]] = []
    per_class = {
        label: {"samples": 0, "tp": 0, "fp": 0, "fn": 0}
        for label in model_labels
    }
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    calibration: list[tuple[float, int]] = []

    for frame in frames:
        if frame.get("error"):
            continue
        predicted, confidence, known, ood_score, prediction_error = _parse_nn_output(
            frame.get("nn"), model_labels,
        )
        true_label = str(frame.get("label") or "unknown")
        is_supported = true_label in model_labels if model_labels else None
        correct = (
            is_supported is True and prediction_error is None and predicted == true_label
        )
        record = {
            "label": true_label,
            "predicted": predicted,
            "confidence": round(confidence, 6) if confidence is not None else None,
            "known": known,
            "ood_score": round(ood_score, 6) if ood_score is not None else None,
            "supported": is_supported,
            "top1_correct": correct if prediction_error is None and is_supported is not None else None,
            "prediction_error": prediction_error,
        }
        records.append(record)
        if prediction_error is not None:
            invalid_predictions.append(record)
            continue
        if is_supported is None:
            continue
        if not is_supported:
            open_set.append(record)
            continue
        supported.append(record)
        assert confidence is not None and predicted is not None
        calibration.append((confidence, int(correct)))
        confusion[true_label][predicted] += 1
        per_class[true_label]["samples"] += 1
        if correct:
            per_class[true_label]["tp"] += 1
        else:
            per_class[true_label]["fn"] += 1
            per_class.setdefault(predicted, {"samples": 0, "tp": 0, "fp": 0, "fn": 0})
            per_class[predicted]["fp"] += 1

    for label, counts in per_class.items():
        precision_denominator = counts["tp"] + counts["fp"]
        recall_denominator = counts["tp"] + counts["fn"]
        counts["precision"] = round(counts["tp"] / precision_denominator, 6) if precision_denominator else None
        counts["recall"] = round(counts["tp"] / recall_denominator, 6) if recall_denominator else None

    bins: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for confidence, correct in calibration:
        bins[min(int(confidence * 10), 9)].append((confidence, correct))
    ece = 0.0
    if calibration:
        for items in bins.values():
            count = len(items)
            average_confidence = sum(item[0] for item in items) / count
            accuracy = sum(item[1] for item in items) / count
            ece += count / len(calibration) * abs(average_confidence - accuracy)

    supported_count = len(supported)
    top1_correct = sum(record["top1_correct"] for record in supported)
    known_match = sum(record["top1_correct"] and record["known"] for record in supported)
    metadata_available = bool(model_labels)
    return {
        "model_labels": model_labels,
        "model_labels_source": labels_source,
        "metrics_available": metadata_available,
        "samples": len(records),
        "valid_prediction_samples": len(records) - len(invalid_predictions),
        "invalid_prediction_samples": len(invalid_predictions),
        "metadata_unavailable_samples": len(records) if not metadata_available else 0,
        "supported_samples": supported_count if metadata_available else None,
        "unsupported_samples": len(open_set) if metadata_available else None,
        "supported_top1_correct": top1_correct if metadata_available else None,
        "supported_top1_accuracy": round(top1_correct / supported_count, 6) if supported_count else None,
        "supported_known_match": known_match if metadata_available else None,
        "supported_known_match_rate": round(known_match / supported_count, 6) if supported_count else None,
        "per_class": per_class,
        "confusion_matrix": {
            true_label: dict(predictions)
            for true_label, predictions in sorted(confusion.items())
        },
        "calibration": {
            "method": "top_label_brier_and_10_bin_ece_on_valid_supported_samples",
            "top_label_brier": round(
                sum((confidence - correct) ** 2 for confidence, correct in calibration) / len(calibration),
                6,
            ) if calibration else None,
            "ece": round(ece, 6) if calibration else None,
            "bins": {
                str(index): {
                    "samples": len(items),
                    "mean_confidence": round(sum(item[0] for item in items) / len(items), 6),
                    "accuracy": round(sum(item[1] for item in items) / len(items), 6),
                }
                for index, items in sorted(bins.items())
            },
        },
        "ood": {
            "supported_known_accept_rate": round(
                sum(record["known"] for record in supported) / supported_count, 6,
            ) if supported_count else None,
            "supported_rejected": sum(not record["known"] for record in supported),
            "open_set_rejection_rate": round(
                sum(not record["known"] for record in open_set) / len(open_set), 6,
            ) if open_set else None,
            "open_set_false_accepts": sum(record["known"] for record in open_set),
        },
        "frames": records,
        "limitation": (
            "NN metrics use only supplied real frames and valid top-k output probabilities; "
            "unsupported true labels are excluded from classification metrics and reported as open-set. "
            "Invalid predictions are excluded from all rate denominators. "
            "Missing or inconsistent model metadata makes support-set metrics unavailable. "
            "Small per-label counts do not establish generalization."
        ),
    }


def evaluate_samples(
    samples: list[dict[str, Any]],
    *,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    runner_factory: Callable[..., Any] = RealPerceptionRunner,
) -> list[dict[str, Any]]:
    runner: Any | None = None
    results: list[dict[str, Any]] = []
    for seq, sample in enumerate(samples, start=1):
        started = time.perf_counter()
        try:
            frame = read_frame(Path(sample["path"]))
            height, width = frame.image.shape[:2]
            if abs(width / height - 16 / 9) > 1e-6:
                raise ValueError(f"截图不是严格 16:9 全帧: {width}x{height}")
            if sample.get("width") is not None and int(sample["width"]) != width:
                raise ValueError(f"manifest 宽度与截图不一致: {sample['width']} != {width}")
            if sample.get("height") is not None and int(sample["height"]) != height:
                raise ValueError(f"manifest 高度与截图不一致: {sample['height']} != {height}")
            if runner is None:
                runner = runner_factory(assets_root, nn_device)
            perception = runner.perceive(frame)
            results.append({
                **sample,
                "seq": seq,
                "actual_width": width,
                "actual_height": height,
                "screen_id": perception.get("screen_id"),
                "primary": perception.get("primary"),
                "known": bool(perception.get("known")),
                "confidence": float(perception.get("confidence") or 0.0),
                "reason": perception.get("reason"),
                "sources": perception.get("sources"),
                "candidates": perception.get("candidates"),
                "templates": perception.get("templates"),
                "ocr": perception.get("ocr"),
                "nn": perception.get("nn"),
                "model": perception.get("model"),
                "elapsed_ms": perception.get("elapsed_ms"),
                "wall_ms": float(perception.get("wall_ms") or 0.0),
                "engine": perception.get("engine"),
                "error": None,
            })
        except Exception as exc:  # noqa: BLE001
            results.append({
                **sample,
                "seq": seq,
                "screen_id": None,
                "primary": None,
                "known": False,
                "confidence": 0.0,
                "wall_ms": round((time.perf_counter() - started) * 1000, 2),
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
    return results


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="离线评测真实语料帧；只运行感知，不连接游戏、不发送输入")
    parser.add_argument("--manifest", action="append", required=True, help="真实语料 manifest，可重复")
    parser.add_argument("--out", required=True, help="评测报告 JSON 路径")
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--min-known-rate", type=float, default=None,
                        help="可选门禁：known_match_rate 低于该值时退出码 1")
    args = parser.parse_args(argv)
    if args.min_known_rate is not None and not 0 <= args.min_known_rate <= 1:
        parser.error("--min-known-rate 必须在 0 到 1 之间")

    samples, excluded, conflicts = load_samples(args.manifest)
    frames = evaluate_samples(samples, assets_root=args.assets_root, nn_device=args.nn_device)
    summary = summarize(frames)
    nn_summary = summarize_nn(frames)
    errors = [frame for frame in frames if frame.get("error")]
    gate_passed = None if args.min_known_rate is None else summary["known_match_rate"] >= args.min_known_rate
    report = {
        "schema_version": 1,
        "mode": "offline_real_sample_evaluation",
        "manifests": [str(Path(path).resolve()) for path in args.manifest],
        "assets_root": str(Path(args.assets_root).resolve()),
        "nn_device": args.nn_device,
        "samples_loaded": len(samples),
        "excluded": excluded,
        "conflicts": conflicts,
        "frames": frames,
        "summary": summary,
        "nn_summary": nn_summary,
        "error_count": len(errors),
        "min_known_rate": args.min_known_rate,
        "gate_passed": gate_passed,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    }
    out_path = Path(args.out).resolve()
    write_report(out_path, report)
    print(json.dumps({
        "report": str(out_path),
        "samples_loaded": len(samples),
        "excluded": len(excluded),
        "conflicts": len(conflicts),
        "error_count": len(errors),
        "summary": summary,
        "nn_summary": nn_summary,
        "gate_passed": gate_passed,
    }, ensure_ascii=False, indent=2))
    if not samples or errors or gate_passed is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
