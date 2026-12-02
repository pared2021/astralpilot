"""评测已复核审计候选导入；只接受显式 accept，fixture/test-only 不计真实覆盖。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts import import_reviewed_audited_candidate as importer  # noqa: E402
from scripts import review_audited_candidate as reviewer  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.evaluate_real_samples import evaluate_samples, summarize  # noqa: E402
from scripts.verify_real_mode import RealPerceptionRunner  # noqa: E402

DEFAULT_IMPORT_ROOT = "data/reviewed_candidate_imports"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decision_kind(decision: dict[str, Any]) -> str:
    reviewer_name = str(decision.get("reviewer") or "").strip().lower()
    note = str(decision.get("review_note") or "").strip().lower()
    if (
        reviewer_name == "test-reviewer"
        or "test-only" in note
        or "not user human confirmation" in note
    ):
        return "test_only"
    return "real"


def discover_receipts(import_root: str | Path, receipts: list[str] | None = None) -> list[Path]:
    if receipts:
        return [importer._absolute_path(path) for path in receipts]
    root = importer._absolute_path(import_root)
    if not root.exists():
        return []
    if not root.is_dir():
        raise ValueError(f"导入根目录不是目录：{root}")
    return sorted((root / "imports").glob("*/receipt.json"))


def protect_decision_references(decisions_path: Path, protected_paths: list[Path]) -> None:
    for line in decisions_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            decision = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(decision, dict):
            continue
        candidate = decision.get("candidate")
        frame_path = candidate.get("frame_path") if isinstance(candidate, dict) else None
        for raw_path in (decision.get("queue_manifest"), frame_path):
            if raw_path:
                protected_paths.append(importer._absolute_path(str(raw_path)))


def load_import_samples(
    receipt_paths: list[Path],
    protected_paths: list[Path] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    samples: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    receipt_rows: list[dict[str, Any]] = []
    for receipt_path in receipt_paths:
        try:
            receipt_path = importer._absolute_path(receipt_path)
            if protected_paths is not None:
                protected_paths.append(receipt_path)
            if not receipt_path.is_file():
                raise FileNotFoundError(f"导入回执不存在：{receipt_path}")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if (
                not isinstance(receipt, dict)
                or receipt.get("mode") != "reviewed_audited_candidate_import"
                or not isinstance(receipt.get("fixture"), bool)
            ):
                raise ValueError("导入回执模式或结构化 fixture 标记无效")
            jsonl_path = importer._absolute_path(str(receipt.get("jsonl") or ""))
            dataset_path = importer._absolute_path(str(receipt.get("dataset_path") or ""))
            capture = receipt.get("capture")
            if not isinstance(capture, dict):
                raise ValueError("导入回执缺少 capture")
            manifest_path = importer._absolute_path(capture.get("manifest_path") or "")
            corpus_dir = manifest_path.parent
            capture_path = importer._absolute_path(capture.get("path") or "")
            if protected_paths is not None:
                protected_paths.extend((jsonl_path, dataset_path, manifest_path, capture_path))
            if not capture_path.is_relative_to(corpus_dir):
                raise ValueError("导入回执的语料帧超出 corpus 目录")
            records = [
                json.loads(line)
                for line in jsonl_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if len(records) != 1 or not isinstance(records[0], dict):
                raise ValueError("导入 JSONL 必须只有一条记录")
            jsonl_record = records[0]
            meta = jsonl_record.get("meta")
            if not isinstance(meta, dict) or not isinstance(meta.get("fixture"), bool):
                raise ValueError("导入 JSONL 缺少结构化 fixture 标记")
            if meta["fixture"] != receipt["fixture"]:
                raise ValueError("导入回执与 JSONL 的 fixture 标记不一致")
            decisions_path = importer._absolute_path(str(meta.get("decisions_path") or ""))
            if protected_paths is not None:
                protected_paths.append(decisions_path)
                protect_decision_references(decisions_path, protected_paths)
                for raw_source in (meta.get("source_path"), receipt.get("source_frame")):
                    if raw_source:
                        protected_paths.append(importer._absolute_path(str(raw_source)))
            queue_sha256 = str(meta.get("queue_manifest_sha256") or "")
            decisions = reviewer._load_decisions(decisions_path, queue_sha256)
            digest = str(receipt.get("sha256") or "").lower()
            decision = next((item for item in decisions if item.get("sha256") == digest), None)
            if decision is None:
                raise ValueError("导入回执对应的复核决定不存在")
            if decision.get("decision") != "accept" or decision.get("review_status") != "reviewed":
                raise ValueError("导入回执不是显式 accept/reviewed")
            queue_path = importer._absolute_path(str(decision.get("queue_manifest") or ""))
            if protected_paths is not None:
                protected_paths.append(queue_path)
            queue_bytes = queue_path.read_bytes()
            actual_queue_sha256 = hashlib.sha256(queue_bytes).hexdigest()
            if actual_queue_sha256 != queue_sha256 or decision.get("queue_manifest_sha256") != queue_sha256:
                raise ValueError("复核决定或 JSONL 的来源队列哈希不一致")
            validated_decision, candidate, source_frame, _frame_bytes = importer._validate_decision(
                decisions_path,
                digest,
                queue_bytes,
                actual_queue_sha256,
            )
            if protected_paths is not None:
                protected_paths.append(source_frame)
            if validated_decision != decision or candidate != decision.get("candidate"):
                raise ValueError("复核决定与候选快照不一致")
            label = str(decision.get("human_label") or "")
            if (
                jsonl_record.get("screen_id") != label
                or jsonl_record.get("labels") != [label]
                or jsonl_record.get("frame_sha256") != digest
                or meta.get("source_sha256") != digest
                or meta.get("decision_sha256") != decision.get("decision_sha256")
                or meta.get("queue_manifest_sha256") != actual_queue_sha256
                or importer._absolute_path(str(meta.get("source_path") or "")) != source_frame
                or importer._absolute_path(str(receipt.get("source_frame") or "")) != source_frame
            ):
                raise ValueError("导入 JSONL 的标签、来源或决定摘要不一致")
            corpus_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            matches = [
                item for item in corpus_manifest.get("frames", [])
                if isinstance(item, dict)
                and importer._absolute_path(str(item.get("path") or "")) == capture_path
            ]
            if (
                len(matches) != 1
                or matches[0].get("sha256") != digest
                or matches[0].get("label") != label
            ):
                raise ValueError("语料 manifest 中不存在唯一匹配的导入帧")
            validated = importer._load_receipt(
                receipt_path,
                decision,
                corpus=corpus_dir,
                jsonl=jsonl_path,
                dataset=dataset_path,
            )
            if validated is None:
                raise ValueError("导入回执未通过哈希复验")
            kind = decision_kind(decision)
            if kind == "real" and meta["fixture"]:
                kind = "fixture"
            row = {
                "receipt": str(receipt_path),
                "receipt_sha256": sha256_file(receipt_path),
                "sha256": digest,
                "label": label,
                "reviewer": decision.get("reviewer"),
                "decision_sha256": decision.get("decision_sha256"),
                "kind": kind,
            }
            receipt_rows.append(row)
            if kind == "test_only":
                excluded.append({**row, "reason": "test_only"})
                continue
            samples.append({
                "label": label,
                "path": str(capture_path),
                "sha256": digest,
                "source_kind": "offline_image",
                "source_path": str(source_frame),
                "manifest": str(manifest_path),
                "manifest_index": None,
                "width": capture.get("width"),
                "height": capture.get("height"),
                "fixture": meta["fixture"],
                "reviewer": row["reviewer"],
                "decision_sha256": row["decision_sha256"],
                "receipt": row["receipt"],
                "receipt_sha256": row["receipt_sha256"],
            })
        except Exception as exc:  # noqa: BLE001 - 任一坏回执都使真实门禁失败
            errors.append({
                "receipt": str(receipt_path),
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
    return samples, excluded, errors, receipt_rows


def deduplicate_samples(
    samples: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        by_hash[sample["sha256"]].append(sample)
    conflicts: list[dict[str, Any]] = []
    conflicted: set[str] = set()
    for digest, records in by_hash.items():
        labels = sorted({record["label"] for record in records})
        if len(labels) > 1:
            conflicted.add(digest)
            conflicts.append({"sha256": digest, "labels": labels})
    selected: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sample in sorted(samples, key=lambda item: item.get("fixture") is True):
        digest = sample["sha256"]
        if digest in conflicted:
            excluded.append({**sample, "reason": "cross_label_conflict"})
        elif digest in seen:
            excluded.append({**sample, "reason": "duplicate_sha256"})
        else:
            seen.add(digest)
            selected.append(sample)
    return selected, excluded, conflicts


def summarize_ood(frames: list[dict[str, Any]]) -> dict[str, Any]:
    values: list[float] = []
    by_label: dict[str, list[float]] = defaultdict(list)
    for frame in frames:
        nn = frame.get("nn")
        if not isinstance(nn, dict) or nn.get("ood_score") is None:
            continue
        try:
            value = float(nn["ood_score"])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        values.append(value)
        by_label[str(frame["label"])].append(value)
    return {
        "samples_with_ood": len(values),
        "mean": round(sum(values) / len(values), 6) if values else None,
        "min": round(min(values), 6) if values else None,
        "max": round(max(values), 6) if values else None,
        "by_label": {
            label: {
                "samples": len(items),
                "mean": round(sum(items) / len(items), 6),
                "min": round(min(items), 6),
                "max": round(max(items), 6),
            }
            for label, items in sorted(by_label.items())
        },
        "limitation": "Descriptive OOD values only; no real acceptance threshold is inferred.",
    }


def validate_output_path(
    out_path: str | Path,
    protected_paths: list[Path],
    *,
    assets_root: str | Path | None = None,
    forbid_existing: bool = False,
) -> Path:
    output = importer._absolute_path(out_path)
    if assets_root is not None:
        assets = importer._absolute_path(assets_root)
        if output == assets or output.is_relative_to(assets):
            raise ValueError(f"评测输出路径不能写入资产目录：{output}")
    for protected in protected_paths:
        if output == protected or output.is_relative_to(protected.parent):
            raise ValueError(f"评测输出路径不能覆盖或写入输入：{output}")
    if forbid_existing and output.exists():
        raise ValueError(f"评测输入无效，禁止覆盖已有输出：{output}")
    return output


def evaluate_reviewed_imports(
    import_root: str | Path = DEFAULT_IMPORT_ROOT,
    *,
    receipts: list[str] | None = None,
    out_path: str | Path,
    allow_fixtures: bool = False,
    assets_root: str = "assets/templates",
    nn_device: str = "auto",
    min_known_rate: float | None = None,
    runner_factory: Callable[..., Any] = RealPerceptionRunner,
) -> dict[str, Any]:
    if min_known_rate is not None and not 0 <= min_known_rate <= 1:
        raise ValueError("min_known_rate 必须在 0 到 1 之间")
    started = time.perf_counter()
    receipt_paths = discover_receipts(import_root, receipts)
    protected_paths: list[Path] = []
    loaded, excluded, receipt_errors, receipt_rows = load_import_samples(receipt_paths, protected_paths)
    deduplicated, duplicate_exclusions, conflicts = deduplicate_samples(loaded)
    excluded.extend(duplicate_exclusions)
    errors = [*receipt_errors, *conflicts]
    output_path = validate_output_path(
        out_path,
        protected_paths,
        assets_root=assets_root,
        forbid_existing=bool(errors),
    )
    samples: list[dict[str, Any]] = []
    for sample in deduplicated:
        if sample.get("fixture") is True and not allow_fixtures:
            excluded.append({**sample, "reason": "fixture_excluded"})
        else:
            samples.append(sample)
    frames = evaluate_samples(
        samples,
        assets_root=assets_root,
        nn_device=nn_device,
        runner_factory=runner_factory,
    ) if samples and not errors else []
    frame_errors = [frame for frame in frames if frame.get("error")]
    summary = summarize(frames)
    ood = summarize_ood(frames)
    real_frames = [frame for frame in frames if frame.get("fixture") is not True]
    real_frame_errors = [frame for frame in real_frames if frame.get("error")]
    real_summary = summarize(real_frames)
    real_samples = sum(sample.get("fixture") is not True for sample in samples)
    fixture_samples = len(samples) - real_samples
    gate_passed = bool(samples) and not errors and not frame_errors and (
        min_known_rate is None or summary["known_match_rate"] >= min_known_rate
    )
    real_gate_passed = (
        bool(real_frames)
        and not errors
        and not real_frame_errors
        and min_known_rate is not None
        and real_summary["known_match_rate"] >= min_known_rate
    )
    if errors:
        status = "invalid_receipts"
    elif real_samples:
        status = "real_imports_evaluated"
    elif fixture_samples:
        status = "fixture_only"
    else:
        status = "no_user_confirmed_imports"
    report = {
        "schema_version": 1,
        "mode": "reviewed_candidate_import_evaluation",
        "import_root": str(importer._absolute_path(import_root)),
        "assets_root": str(Path(assets_root).resolve()),
        "nn_device": nn_device,
        "allow_fixtures": allow_fixtures,
        "receipts_seen": len(receipt_paths),
        "receipts": receipt_rows,
        "samples_loaded": len(samples),
        "real_samples": real_samples,
        "fixture_samples": fixture_samples,
        "excluded": excluded,
        "conflicts": conflicts,
        "errors": errors,
        "frames": frames,
        "summary": summary,
        "real_summary": real_summary,
        "ood": ood,
        "error_count": len(frame_errors),
        "status": status,
        "min_known_rate": min_known_rate,
        "evaluation_passed": gate_passed,
        "real_evaluation_passed": real_gate_passed,
        "fixture_only": fixture_samples > 0 and real_samples == 0,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    }
    write_report(output_path, report)
    return report


def evaluation_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("real_evaluation_passed") is True else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="评测已复核候选导入；零真实导入 fail-closed")
    parser.add_argument("--import-root", default=DEFAULT_IMPORT_ROOT)
    parser.add_argument("--receipt", action="append", help="指定回执，可重复；默认扫描 import-root/imports/*/receipt.json")
    parser.add_argument("--out", required=True)
    parser.add_argument("--allow-fixtures", action="store_true", help="仅用于夹具验证，结果仍不计真实覆盖")
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--min-known-rate", type=float, default=None)
    args = parser.parse_args(argv)
    try:
        report = evaluate_reviewed_imports(
            args.import_root,
            receipts=args.receipt,
            out_path=args.out,
            allow_fixtures=args.allow_fixtures,
            assets_root=args.assets_root,
            nn_device=args.nn_device,
            min_known_rate=args.min_known_rate,
        )
        print(json.dumps({
            "report": str(Path(args.out).resolve()),
            "status": report["status"],
            "receipts_seen": report["receipts_seen"],
            "samples_loaded": report["samples_loaded"],
            "real_samples": report["real_samples"],
            "fixture_samples": report["fixture_samples"],
            "evaluation_passed": report["evaluation_passed"],
            "real_evaluation_passed": report["real_evaluation_passed"],
            "summary": report["summary"],
            "real_summary": report["real_summary"],
            "ood": report["ood"],
        }, ensure_ascii=False, indent=2))
        return evaluation_exit_code(report)
    except Exception:
        import traceback

        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
