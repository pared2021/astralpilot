"""把历史审计强候选写入待人工复核清单；不发布语料或数据集。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts import capture_real_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

REPORT_MODE = "read_only_dialog_lightcone_frame_audit"
MANIFEST_MODE = "audited_candidate_review"
TARGET_LABELS = ("dialog", "light_cone_detail", "daily_reward", "mail", "sign_in")
SEMANTIC_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "dialog": (
        ("Enter", "旁听"),
        ("自动", "加速"),
    ),
    "light_cone_detail": (
        ("光锥详情", "叠影"),
        ("光锥详情", "消耗材料"),
        ("详情", "叠影", "自动置入"),
    ),
    "daily_reward": (
        ("实训奖励", "确认"),
        ("获得", "确认"),
    ),
    "mail": (
        ("邮件", "一键领取"),
        ("邮件", "全部领取"),
        ("邮件", "已领取"),
        ("邮件", "帕姆"),
        ("邮件", "系统"),
    ),
    "sign_in": (
        ("每日签到",),
        ("签到", "已签到"),
    ),
}
SAFETY_FALSE_FIELDS = (
    "game_window_connected",
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "coverage_counted",
    "dataset_imported",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


@contextmanager
def _manifest_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            if path.stat().st_size == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _load_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        raise ValueError("审计报告 schema_version 必须为 1")
    if report.get("mode") != REPORT_MODE:
        raise ValueError(f"只接受 {REPORT_MODE} 审计报告")
    if report.get("source_kind") == "mock_offline_validation":
        raise ValueError("mock 离线审计报告不得进入真实复核队列")
    for key in SAFETY_FALSE_FIELDS:
        if report.get(key) is not False:
            raise ValueError(f"审计报告包含非只读行为或缺少安全证据：{key}")
    labels = report.get("labels")
    if (
        not isinstance(labels, list)
        or not labels
        or any(label not in TARGET_LABELS for label in labels)
    ):
        raise ValueError("审计报告 labels 无效")
    threshold = float(report.get("min_confidence", -1.0))
    ocr_threshold = float(report.get("min_ocr_score", -1.0))
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("审计报告 min_confidence 无效")
    if not math.isfinite(ocr_threshold) or not 0 <= ocr_threshold <= 1:
        raise ValueError("审计报告 min_ocr_score 无效")
    for key in ("model_trained", "corpus_created"):
        if key in report and report.get(key) is not False:
            raise ValueError(f"审计报告包含非只读行为或缺少安全证据：{key}")
    if not isinstance(report.get("frames"), list):
        raise ValueError("审计报告缺少 frames")
    semantic_groups = report.get("semantic_groups")
    expected_groups = {
        label: ["+".join(group) for group in SEMANTIC_GROUPS[label]]
        for label in labels
    }
    if semantic_groups != expected_groups:
        raise ValueError("审计报告 semantic_groups 与固定白名单不一致")
    candidates = report.get("candidates")
    if (
        not isinstance(candidates, dict)
        or any(not isinstance(candidates.get(label), list) for label in labels)
    ):
        raise ValueError("审计报告缺少候选分组")
    return report


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        now = datetime.now(timezone.utc).isoformat()
        return {
            "schema_version": 1,
            "mode": MANIFEST_MODE,
            "created_at": now,
            "updated_at": now,
            "records": [],
        }
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("mode") != MANIFEST_MODE
        or not isinstance(manifest.get("records"), list)
        or any(not isinstance(item, dict) for item in manifest["records"])
    ):
        raise ValueError("现有候选复核清单格式无效")
    seen: set[str] = set()
    for index, record in enumerate(manifest["records"], start=1):
        digest = str(record.get("sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or digest in seen:
            raise ValueError(f"现有复核清单第 {index} 条 SHA-256 无效或重复")
        seen.add(digest)
        if record.get("proposed_label") not in TARGET_LABELS or record.get("candidate_status") != "strong":
            raise ValueError(f"现有复核清单第 {index} 条候选标签无效")
        status = record.get("review_status")
        if status not in ("pending_review", "reviewed", "rejected"):
            raise ValueError(f"现有复核清单第 {index} 条复核状态无效")
        if status == "pending_review":
            if record.get("reviewed") is not False or record.get("human_label") is not None or record.get("reviewer") is not None:
                raise ValueError(f"现有复核清单第 {index} 条 pending_review 状态不一致")
        else:
            label = str(record.get("human_label") or "")
            if record.get("reviewed") is not True or not re.fullmatch(r"[A-Za-z0-9_-]+", label):
                raise ValueError(f"现有复核清单第 {index} 条已复核标签无效")
            if not str(record.get("reviewer") or "").strip():
                raise ValueError(f"现有复核清单第 {index} 条缺少 reviewer")
        for key in (*SAFETY_FALSE_FIELDS, "model_trained"):
            if record.get(key) is not False:
                raise ValueError(f"现有复核清单第 {index} 条安全字段无效：{key}")
        frame_path = Path(str(record.get("frame_path") or "")).expanduser().resolve()
        if not frame_path.is_file() or _sha256(frame_path) != digest:
            raise ValueError(f"现有复核清单第 {index} 条帧缺失或哈希不一致")
        source_digest = str(record.get("source_report_sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", source_digest):
            raise ValueError(f"现有复核清单第 {index} 条来源报告哈希无效")
    return manifest


def _copy_frame(
    source: Path,
    destination: Path,
    *,
    expected_sha256: str,
    expected_size: tuple[int, int],
) -> None:
    if destination.exists():
        raise FileExistsError(f"复核目标帧已存在，拒绝覆盖：{destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        if _sha256(temporary) != expected_sha256:
            raise ValueError(f"复核副本 SHA-256 与候选不一致：{source}")
        image = capture_real_frame.read_image(temporary)
        height, width = image.shape[:2]
        if (width, height) != expected_size or width * 9 != height * 16:
            raise ValueError(f"复核副本尺寸无效：{width}x{height}: {source}")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_candidate(
    report: dict[str, Any],
    label: str,
    candidate: dict[str, Any],
    frame_by_hash: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], Path]:
    digest = str(candidate.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"候选 SHA-256 格式无效：{label}")
    if candidate.get("status") != "strong":
        raise ValueError(f"只允许 strong 候选进入复核清单：{label}/{digest}")
    if candidate.get("screen_id") != label or candidate.get("known") is not True:
        raise ValueError(f"候选融合标签或 known 状态不一致：{label}/{digest}")
    confidence = float(candidate.get("confidence") or 0.0)
    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError(f"候选置信度不是有限数值：{label}/{digest}")
    if confidence < float(report["min_confidence"]):
        raise ValueError(f"候选置信度低于审计门禁：{label}/{digest}")
    matched_groups = candidate.get("matched_groups")
    if not isinstance(matched_groups, list) or not matched_groups:
        raise ValueError(f"候选缺少 OCR 语义组证据：{label}/{digest}")
    allowed_groups = report.get("semantic_groups", {}).get(label)
    if not isinstance(allowed_groups, list) or any(group not in allowed_groups for group in matched_groups):
        raise ValueError(f"候选语义组不在审计白名单：{label}/{digest}")

    frame = frame_by_hash.get(digest)
    if frame is None:
        raise ValueError(f"审计报告找不到候选逐帧证据：{label}/{digest}")
    frame_confidence = float(frame.get("confidence") or 0.0)
    if (
        frame.get("screen_id") != label
        or frame.get("known") is not True
        or not math.isfinite(frame_confidence)
        or frame_confidence < float(report["min_confidence"])
        or round(frame_confidence, 5) != round(confidence, 5)
    ):
        raise ValueError(f"候选顶层融合证据不一致：{label}/{digest}")
    result = frame.get("labels", {}).get(label)
    if not isinstance(result, dict) or result.get("status") != "strong":
        raise ValueError(f"候选逐帧标签不是 strong：{label}/{digest}")
    if result.get("semantic_match") is not True or result.get("known") is not True:
        raise ValueError(f"候选逐帧语义或 known 证据不足：{label}/{digest}")
    result_confidence = float(result.get("confidence") or 0.0)
    if not math.isfinite(result_confidence) or not 0 <= result_confidence <= 1:
        raise ValueError(f"候选逐帧置信度不是有限数值：{label}/{digest}")
    if result.get("screen_id") != label or result_confidence < float(report["min_confidence"]):
        raise ValueError(f"候选逐帧融合门禁不通过：{label}/{digest}")
    if round(confidence, 5) != round(result_confidence, 5):
        raise ValueError(f"候选与逐帧置信度不一致：{label}/{digest}")
    if result.get("matched_groups") != matched_groups:
        raise ValueError(f"候选与逐帧语义组不一致：{label}/{digest}")

    ocr_evidence = result.get("ocr_evidence")
    if not isinstance(ocr_evidence, list) or not ocr_evidence:
        raise ValueError(f"候选缺少逐条 OCR 证据：{label}/{digest}")
    eligible_texts: set[str] = set()
    for item in ocr_evidence:
        if not isinstance(item, dict):
            raise ValueError(f"候选 OCR 证据格式无效：{label}/{digest}")
        score = float(item.get("score") or 0.0)
        rect = item.get("rect")
        if not math.isfinite(score) or not 0 <= score <= 1 or score < float(report["min_ocr_score"]):
            raise ValueError(f"候选 OCR 分数低于门禁或无效：{label}/{digest}")
        if (
            not isinstance(rect, list)
            or len(rect) != 4
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                for value in rect
            )
            or rect[0] < 0
            or rect[1] < 0
            or rect[2] <= 0
            or rect[3] <= 0
        ):
            raise ValueError(f"候选 OCR 矩形无效：{label}/{digest}")
        text = _normalize(str(item.get("text") or ""))
        if not text:
            raise ValueError(f"候选 OCR 文本为空：{label}/{digest}")
        eligible_texts.add(text)
    for group in matched_groups:
        if not all(_normalize(term) in eligible_texts for term in str(group).split("+")):
            raise ValueError(f"候选语义组缺少逐条 OCR 支撑：{label}/{digest}")

    source = Path(str(candidate.get("path") or "")).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"候选原图不存在：{source}")
    if _sha256(source) != digest:
        raise ValueError(f"候选原图 SHA-256 与审计报告不一致：{source}")
    image = capture_real_frame.read_image(source)
    height, width = image.shape[:2]
    if width * 9 != height * 16:
        raise ValueError(f"候选必须为严格 16:9，实际为 {width}x{height}: {source}")
    frame_width = frame.get("width")
    frame_height = frame.get("height")
    if (
        isinstance(frame_width, bool)
        or isinstance(frame_height, bool)
        or not isinstance(frame_width, int)
        or not isinstance(frame_height, int)
        or [width, height] != [frame_width, frame_height]
    ):
        raise ValueError(f"候选尺寸与审计逐帧证据不一致：{source}")
    for item in ocr_evidence:
        rect = item["rect"]
        if rect[0] + rect[2] > width or rect[1] + rect[3] > height:
            raise ValueError(f"候选 OCR 矩形超出画面范围：{label}/{digest}")

    record = {
        "sha256": digest,
        "proposed_label": label,
        "candidate_status": "strong",
        "review_status": "pending_review",
        "reviewed": False,
        "human_label": None,
        "reviewer": None,
        "review_note": "",
        "reviewed_at": None,
        "screen_id": label,
        "known": True,
        "confidence": round(confidence, 5),
        "width": width,
        "height": height,
        "matched_groups": list(matched_groups),
        "ocr_texts": result.get("ocr_texts", []),
        "ocr_evidence": result.get("ocr_evidence", []),
        "nn": frame.get("nn", {}),
        "templates": frame.get("templates", []),
        "sources": frame.get("sources", {}),
        "perception_wall_ms": frame.get("perception_wall_ms"),
        "game_window_connected": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "model_trained": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    return record, source


def queue_audited_candidates(
    report_path: str | Path,
    out_dir: str | Path,
    *,
    labels: Sequence[str] | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    out_dir = Path(out_dir).expanduser().resolve()
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"复核目录不是目录：{out_dir}")
    with _manifest_lock(out_dir / ".review_manifest.lock"):
        result = _queue_audited_candidates_locked(
            report_path,
            out_dir,
            labels=labels,
        )
    result["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return result


def _queue_audited_candidates_locked(
    report_path: str | Path,
    out_dir: str | Path,
    *,
    labels: Sequence[str] | None,
) -> dict[str, Any]:
    started = time.perf_counter()
    report_path = Path(report_path).expanduser().resolve()
    out_dir = Path(out_dir).expanduser().resolve()
    if not report_path.is_file():
        raise FileNotFoundError(f"审计报告不存在：{report_path}")
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"复核目录不是目录：{out_dir}")
    report = _load_report(report_path)
    selected_labels = tuple(dict.fromkeys(report["labels"] if labels is None else labels))
    if not selected_labels or any(label not in TARGET_LABELS for label in selected_labels):
        raise ValueError("labels 只能包含已注册的审计标签")
    report_sha256 = _sha256(report_path)
    frame_by_hash = {
        str(frame.get("sha256") or "").lower(): frame
        for frame in report["frames"]
        if isinstance(frame, dict)
    }
    manifest_path = out_dir / "review_manifest.json"
    manifest_existed = manifest_path.exists()
    manifest_snapshot = manifest_path.read_bytes() if manifest_existed else None
    manifest = _load_manifest(manifest_path)
    existing = {str(item.get("sha256") or "").lower(): item for item in manifest["records"]}

    prepared: list[tuple[dict[str, Any], Path, Path]] = []
    duplicates = 0
    skipped_non_strong = 0
    candidates_seen = 0
    prepared_hashes: dict[str, str] = {}
    for label in selected_labels:
        for candidate in report["candidates"][label]:
            if not isinstance(candidate, dict):
                raise ValueError(f"候选记录不是对象：{label}")
            candidates_seen += 1
            digest = str(candidate.get("sha256") or "").lower()
            if candidate.get("status") != "strong":
                skipped_non_strong += 1
                continue
            if digest in existing:
                record = existing[digest]
                if record.get("proposed_label") != label:
                    raise ValueError(f"同一候选已存在于不同标签：{digest}")
                frame_path = Path(str(record.get("frame_path") or "")).expanduser().resolve()
                if not frame_path.is_file() or _sha256(frame_path) != digest:
                    raise ValueError(f"已有复核帧缺失或哈希不一致：{frame_path}")
                duplicates += 1
                continue
            if digest in prepared_hashes and prepared_hashes[digest] != label:
                raise ValueError(f"同一候选跨标签冲突：{digest}")
            record, source = _validate_candidate(report, label, candidate, frame_by_hash)
            destination = out_dir / "frames" / f"{digest}.png"
            if destination.exists():
                raise FileExistsError(f"复核目标帧已存在，拒绝覆盖：{destination}")
            record.update({
                "source_report": str(report_path),
                "source_report_sha256": report_sha256,
                "source_path": str(source),
                "frame_path": str(destination),
            })
            prepared.append((record, source, destination))
            prepared_hashes[digest] = label

    if candidates_seen == 0:
        raise ValueError("审计报告中没有选中标签的候选")
    if not prepared and duplicates == 0:
        raise ValueError("没有可入队的 strong 候选")
    if manifest_existed and prepared:
        raise ValueError("复核清单首次发布后不可变；新增候选请使用新的 out-dir")

    if prepared:
        copied: list[Path] = []
        try:
            for record, source, destination in prepared:
                _copy_frame(
                    source,
                    destination,
                    expected_sha256=record["sha256"],
                    expected_size=(record["width"], record["height"]),
                )
                copied.append(destination)
                record["queued_at"] = datetime.now(timezone.utc).isoformat()
                manifest["records"].append(record)
                existing[record["sha256"]] = record
            manifest["source_report"] = str(report_path)
            manifest["source_report_sha256"] = report_sha256
            manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
            current_snapshot = manifest_path.read_bytes() if manifest_path.exists() else None
            if current_snapshot != manifest_snapshot:
                raise RuntimeError("复核清单在队列生成期间被其他进程修改，拒绝覆盖")
            write_report(manifest_path, manifest)
        except Exception:
            for path in copied:
                path.unlink(missing_ok=True)
            raise

    pending_review = sum(
        item.get("review_status") == "pending_review"
        for item in manifest["records"]
    )
    queued_by_label = {
        label: sum(
            item.get("proposed_label") == label and item.get("review_status") == "pending_review"
            for item in manifest["records"]
        )
        for label in selected_labels
    }
    return {
        "schema_version": 1,
        "mode": MANIFEST_MODE,
        "source_report": str(report_path),
        "source_report_sha256": report_sha256,
        "manifest": str(manifest_path),
        "labels": list(selected_labels),
        "candidates_seen": candidates_seen,
        "queued": len(prepared),
        "duplicates": duplicates,
        "skipped_non_strong": skipped_non_strong,
        "pending_review": pending_review,
        "pending_by_label": queued_by_label,
        "gate": {
            "has_pending_candidates": pending_review > 0,
            "passed": pending_review > 0,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="历史审计强候选人工复核队列；不写语料/数据集")
    parser.add_argument("--report", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--label", nargs="+", choices=TARGET_LABELS, default=None)
    args = parser.parse_args(argv)
    try:
        result = queue_audited_candidates(args.report, args.out_dir, labels=args.label)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["gate"]["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
