"""把审计候选的人工复核决定写入队列外独立 JSONL；不修改不可变队列。"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.queue_audited_candidates import (  # noqa: E402
    TARGET_LABELS,
    _load_manifest,
    _manifest_lock,
    _sha256,
)

DECISIONS = ("accept", "reject")
REVIEW_ROOT = ROOT / "data" / "review_decisions"
SAFETY_FALSE_FIELDS = (
    "game_window_connected",
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "model_trained",
    "coverage_counted",
    "dataset_imported",
    "corpus_created",
)


def _absolute_no_symlink(path: str | Path) -> Path:
    absolute = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
    current = absolute
    while True:
        if current.is_symlink():
            raise ValueError(f"路径不能包含符号链接：{current}")
        if current.parent == current:
            return absolute
        current = current.parent


def _canonical_line(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def _decision_hash(record: dict[str, Any]) -> str:
    content = dict(record)
    content.pop("decision_sha256", None)
    return hashlib.sha256(_canonical_line(content)).hexdigest()


def _load_decisions(path: Path, queue_sha256: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"复核决定路径不是常规文件：{path}")
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError("复核决定 JSONL 必须以换行结束")
    decisions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行解析失败：{exc}") from exc
        if (
            not isinstance(record, dict)
            or record.get("schema_version") != 1
            or record.get("kind") != "human_review_decision"
        ):
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行格式无效")
        digest = str(record.get("sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or digest in seen:
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行 SHA-256 无效或重复")
        seen.add(digest)
        if record.get("queue_manifest_sha256") != queue_sha256:
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行来源队列哈希不一致")
        if record.get("decision") not in DECISIONS:
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行 decision 无效")
        label = str(record.get("human_label") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行标签无效")
        if not str(record.get("reviewer") or "").strip():
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行缺少 reviewer")
        if any(record.get(key) is not False for key in SAFETY_FALSE_FIELDS):
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行安全字段无效")
        candidate = record.get("candidate")
        if not isinstance(candidate, dict) or candidate.get("sha256") != digest:
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行候选快照不一致")
        expected_hash = str(record.get("decision_sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", expected_hash) or expected_hash != _decision_hash(record):
            raise ValueError(f"复核决定 JSONL 第 {line_number} 行 decision_sha256 不一致")
        decisions.append(record)
    return decisions


def _atomic_append(path: Path, existing: bytes, line: bytes) -> None:
    path = _absolute_no_symlink(path)
    if path.is_symlink():
        raise ValueError(f"复核决定路径不能是符号链接：{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(existing)
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def review_audited_candidate(
    manifest_path: str | Path,
    *,
    sha256: str,
    decision: str,
    label: str,
    reviewer: str,
    note: str = "",
) -> dict[str, Any]:
    started = time.perf_counter()
    digest = str(sha256).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("sha256 必须为 64 位小写十六进制")
    if decision not in DECISIONS:
        raise ValueError("decision 只能为 accept/reject")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    if label not in TARGET_LABELS:
        raise ValueError("label 不在已注册白名单中")
    reviewer = reviewer.strip()
    if not reviewer:
        raise ValueError("reviewer 不能为空")
    if not isinstance(note, str):
        raise ValueError("note 必须为字符串")

    manifest_path = _absolute_no_symlink(manifest_path)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"不可变候选队列不存在：{manifest_path}")
    initial_queue_sha256 = _sha256(manifest_path)
    review_root = _absolute_no_symlink(REVIEW_ROOT)
    out_path = review_root / f"{initial_queue_sha256}.reviews.jsonl"
    if out_path.is_relative_to(manifest_path.parent):
        raise ValueError("复核决定必须写在不可变队列目录之外")

    with _manifest_lock(out_path.with_suffix(".lock")):
        queue_bytes = manifest_path.read_bytes()
        queue_sha256 = hashlib.sha256(queue_bytes).hexdigest()
        if queue_sha256 != initial_queue_sha256:
            raise RuntimeError("不可变候选队列在复核期间被修改，拒绝写入复核决定")
        manifest = _load_manifest(manifest_path)
        if manifest != json.loads(queue_bytes.decode("utf-8")):
            raise RuntimeError("候选队列解析结果与哈希快照不一致，拒绝写入复核决定")
        record = next(
            (
                item for item in manifest["records"]
                if isinstance(item, dict) and str(item.get("sha256") or "").lower() == digest
            ),
            None,
        )
        if record is None:
            raise ValueError(f"候选队列中不存在 SHA-256：{digest}")
        if record.get("review_status") != "pending_review" or record.get("reviewed") is not False:
            raise ValueError("只允许复核 pending_review 且 reviewed=false 的候选")
        if record.get("human_label") is not None or record.get("reviewer") is not None:
            raise ValueError("候选已包含人工复核字段，拒绝覆盖")
        if record.get("candidate_status") != "strong":
            raise ValueError("只允许 strong 候选进入人工复核")
        if label != record.get("proposed_label") and not note.strip():
            raise ValueError("人工标签与建议不同，必须填写备注说明纠正原因")
        frame_path = _absolute_no_symlink(str(record.get("frame_path") or ""))
        if not frame_path.is_file() or _sha256(frame_path) != digest:
            raise ValueError(f"候选帧缺失或 SHA-256 不一致：{frame_path}")

        existing = out_path.read_bytes() if out_path.exists() else b""
        decisions = _load_decisions(out_path, queue_sha256)
        previous = next((item for item in decisions if item["sha256"] == digest), None)
        if previous is not None:
            same = (
                previous.get("decision") == decision
                and previous.get("human_label") == label
                and previous.get("reviewer") == reviewer
                and previous.get("review_note", "") == note
            )
            if not same:
                raise ValueError("该候选已有不同复核决定，拒绝覆盖")
            return {
                "schema_version": 1,
                "mode": "audited_candidate_human_review",
                "sha256": digest,
                "decision": decision,
                "review_status": previous.get("review_status"),
                "human_label": label,
                "reviewer": reviewer,
                "already_recorded": True,
                "decision_path": str(out_path),
                "decision_sha256": previous.get("decision_sha256"),
                "queue_manifest": str(manifest_path),
                "queue_manifest_sha256": queue_sha256,
                "queue_manifest_unchanged": _sha256(manifest_path) == queue_sha256,
                "coverage_counted": False,
                "dataset_imported": False,
                "corpus_created": False,
                "model_trained": False,
                "game_window_connected": False,
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
            }

        reviewed_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "schema_version": 1,
            "kind": "human_review_decision",
            "sha256": digest,
            "decision": decision,
            "review_status": "reviewed" if decision == "accept" else "rejected",
            "reviewed": True,
            "human_label": label,
            "reviewer": reviewer,
            "review_note": note,
            "reviewed_at": reviewed_at,
            "queue_manifest": str(manifest_path),
            "queue_manifest_sha256": queue_sha256,
            "source_report_sha256": manifest.get("source_report_sha256"),
            "candidate": copy.deepcopy(record),
            "coverage_counted": False,
            "dataset_imported": False,
            "corpus_created": False,
            "model_trained": False,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }
        payload["decision_sha256"] = _decision_hash(payload)
        line = _canonical_line(payload)
        if manifest_path.read_bytes() != queue_bytes:
            raise RuntimeError("不可变候选队列在复核期间被修改，拒绝写入复核决定")
        _atomic_append(out_path, existing, line)

    return {
        "schema_version": 1,
        "mode": "audited_candidate_human_review",
        "sha256": digest,
        "decision": decision,
        "review_status": payload["review_status"],
        "human_label": label,
        "reviewer": reviewer,
        "already_recorded": False,
        "decision_path": str(out_path),
        "decision_sha256": payload["decision_sha256"],
        "decision_file_sha256": _sha256(out_path),
        "queue_manifest": str(manifest_path),
        "queue_manifest_sha256": queue_sha256,
        "queue_manifest_unchanged": _sha256(manifest_path) == queue_sha256,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
        "model_trained": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="审计候选人工复核落盘；不修改队列、不写语料")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--decision", required=True, choices=DECISIONS)
    parser.add_argument("--label", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    try:
        result = review_audited_candidate(
            args.manifest,
            sha256=args.sha256,
            decision=args.decision,
            label=args.label,
            reviewer=args.reviewer,
            note=args.note,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
