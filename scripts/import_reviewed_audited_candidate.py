"""把显式已复核的审计候选事务导入扩展语料；test-only 决定拒绝发布。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from scripts import capture_real_frame  # noqa: E402
from scripts.import_target_capture_report import (  # noqa: E402
    _rollback_publication,
    _snapshot_file,
)
from scripts.queue_audited_candidates import (  # noqa: E402
    TARGET_LABELS,
    _load_manifest,
    _manifest_lock,
    _sha256,
)
from scripts.review_audited_candidate import _load_decisions  # noqa: E402

IMPORT_LOCK = ROOT / "data" / ".reviewed_candidate_import.lock"


def _absolute_path(path: str | Path) -> Path:
    absolute = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
    current = absolute
    while True:
        if current.is_symlink():
            raise ValueError(f"路径不能包含符号链接：{current}")
        if current.parent == current:
            return absolute
        current = current.parent


def _atomic_bytes(path: Path, data: bytes) -> None:
    if path.is_symlink():
        raise ValueError(f"发布路径不能是符号链接：{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _load_receipt(
    path: Path,
    decision: dict[str, Any],
    *,
    corpus: Path,
    jsonl: Path,
    dataset: Path,
) -> dict[str, Any] | None:
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"导入回执不是常规文件：{path}")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema_version") != 1
        or receipt.get("mode") != "reviewed_audited_candidate_import"
        or receipt.get("decision_sha256") != decision.get("decision_sha256")
        or receipt.get("queue_manifest_sha256") != decision.get("queue_manifest_sha256")
        or receipt.get("sha256") != decision.get("sha256")
        or receipt.get("label") != decision.get("human_label")
        or not isinstance(receipt.get("fixture"), bool)
        or receipt.get("jsonl") != str(jsonl)
        or receipt.get("dataset_path") != str(dataset)
    ):
        raise ValueError("现有导入回执与本次复核决定或发布路径不一致")
    capture = receipt.get("capture")
    imported = receipt.get("dataset")
    if (
        not isinstance(capture, dict)
        or not isinstance(imported, dict)
        or imported.get("dataset_check", {}).get("loadable") is not True
    ):
        raise ValueError("现有导入回执格式不完整")
    capture_path = Path(str(capture.get("path") or ""))
    capture_hash = str(capture.get("sha256") or "")
    if (
        not capture_path.is_file()
        or not re.fullmatch(r"[0-9a-f]{64}", capture_hash)
        or _sha256(capture_path) != capture_hash
    ):
        raise ValueError("现有导入回执的语料帧哈希不一致")
    if not jsonl.is_file() or not dataset.is_dir():
        raise ValueError("现有导入回执指向的 JSONL 或数据集缺失")
    jsonl_records = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    meta = jsonl_records[0].get("meta", {}) if len(jsonl_records) == 1 else {}
    if (
        len(jsonl_records) != 1
        or jsonl_records[0].get("frame_path") != str(capture_path)
        or jsonl_records[0].get("frame_sha256") != capture_hash
        or not isinstance(meta.get("fixture"), bool)
        or meta.get("fixture") != receipt.get("fixture")
        or meta.get("decision_sha256") != decision.get("decision_sha256")
    ):
        raise ValueError("现有导入回执的 JSONL 内容不一致")
    dataset_report = dataset / "import_report.json"
    labels_csv = dataset / "labels.csv"
    if not dataset_report.is_file() or not labels_csv.is_file():
        raise ValueError("现有导入回执的数据集报告缺失")
    stored_dataset_report = json.loads(dataset_report.read_text(encoding="utf-8"))
    if (
        stored_dataset_report.get("labels_csv_sha256") != _sha256(labels_csv)
        or not imported.get("inputs")
        or imported["inputs"][0].get("sha256") != _sha256(jsonl)
    ):
        raise ValueError("现有导入回执的数据集或 JSONL 哈希不一致")
    return receipt


def _validate_decision(
    decisions_path: Path,
    digest: str,
    queue_bytes: bytes,
    queue_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any], Path, bytes]:
    decisions = _load_decisions(decisions_path, queue_sha256)
    decision = next((item for item in decisions if item["sha256"] == digest), None)
    if decision is None:
        raise ValueError(f"复核决定中不存在 SHA-256：{digest}")
    if decision.get("decision") != "accept" or decision.get("review_status") != "reviewed":
        raise ValueError("只导入 decision=accept 且 review_status=reviewed 的候选")
    if decision.get("reviewed") is not True:
        raise ValueError("复核决定缺少 reviewed=true")
    label = str(decision.get("human_label") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("复核标签无效")
    if label not in TARGET_LABELS:
        raise ValueError("复核标签不在已注册白名单中")
    reviewer = str(decision.get("reviewer") or "").strip()
    note = str(decision.get("review_note") or "")
    if (
        not reviewer
        or reviewer.lower() == "test-reviewer"
        or "test-only" in note.lower()
        or "not user human confirmation" in note.lower()
    ):
        raise ValueError("test-only 复核决定不得导入真实语料")

    manifest = _load_manifest(_absolute_path(decision["queue_manifest"]))
    if manifest != json.loads(queue_bytes.decode("utf-8")):
        raise ValueError("候选队列解析结果与复核决定快照不一致")
    record = next(
        (
            item for item in manifest["records"]
            if isinstance(item, dict) and str(item.get("sha256") or "").lower() == digest
        ),
        None,
    )
    if record is None:
        raise ValueError(f"候选队列中不存在 SHA-256：{digest}")
    if decision.get("candidate") != record:
        raise ValueError("复核决定中的候选快照与不可变队列不一致")
    if record.get("review_status") != "pending_review" or record.get("reviewed") is not False:
        raise ValueError("候选队列记录不是 pending_review")
    if record.get("candidate_status") != "strong":
        raise ValueError("只导入 strong 候选")
    if label != record.get("proposed_label") and not str(decision.get("review_note") or "").strip():
        raise ValueError("人工标签与建议不同，复核决定必须包含纠正备注")
    frame_path = _absolute_path(record.get("frame_path") or "")
    frame_path, frame_bytes = capture_real_frame.read_verified_capture(
        frame_path,
        digest,
        description="候选帧",
    )
    return decision, record, frame_path, frame_bytes


def _import_reviewed_audited_candidate(
    decisions_path: str | Path,
    *,
    sha256: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    fixture: bool = False,
) -> dict[str, Any]:
    if not isinstance(fixture, bool):
        raise ValueError("fixture 必须为布尔值")
    started = time.perf_counter()
    digest = str(sha256).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("sha256 必须为 64 位小写十六进制")
    decisions_path = _absolute_path(decisions_path)
    corpus = _absolute_path(corpus_dir)
    jsonl = _absolute_path(jsonl_path)
    dataset = _absolute_path(dataset_dir)
    out_report = _absolute_path(out_report_path)
    if not decisions_path.is_file():
        raise FileNotFoundError(f"复核决定文件不存在：{decisions_path}")

    queue_path = _absolute_path(str(json.loads(decisions_path.read_text(encoding="utf-8").splitlines()[0]).get("queue_manifest") or ""))
    if not queue_path.is_file():
        raise FileNotFoundError(f"候选队列不存在：{queue_path}")
    queue_bytes = queue_path.read_bytes()
    queue_sha256 = hashlib.sha256(queue_bytes).hexdigest()
    decision, record, frame_path, frame_bytes = _validate_decision(
        decisions_path,
        digest,
        queue_bytes,
        queue_sha256,
    )

    publish_paths = [corpus, jsonl, dataset, out_report]
    if len(set(publish_paths)) != len(publish_paths):
        raise ValueError("corpus/jsonl/dataset/out_report 路径必须互不相同")
    for index, path in enumerate(publish_paths):
        for other in publish_paths[index + 1:]:
            if path.is_relative_to(other) or other.is_relative_to(path):
                raise ValueError("发布路径不能互相嵌套")
        if path.is_relative_to(queue_path.parent) or path.is_relative_to(decisions_path.parent):
            raise ValueError("发布路径不能位于候选队列或复核决定目录内")
        if path.is_symlink():
            raise ValueError(f"发布路径不能是符号链接：{path}")

    receipt = _load_receipt(out_report, decision, corpus=corpus, jsonl=jsonl, dataset=dataset)
    if receipt is not None:
        return {
            "schema_version": 1,
            "mode": "reviewed_audited_candidate_import",
            "sha256": digest,
            "label": decision["human_label"],
            "fixture": receipt.get("fixture", False),
            "already_imported": True,
            "import_report": str(out_report),
            "coverage_scope": "extended_corpus",
            "coverage_counted": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }

    if corpus.exists() and not corpus.is_dir():
        raise ValueError(f"corpus 路径不是目录：{corpus}")
    if dataset.exists() and (not dataset.is_dir() or any(dataset.iterdir())):
        raise FileExistsError(f"数据集目录必须不存在或为空：{dataset}")
    if jsonl.exists() and not jsonl.is_file():
        raise ValueError(f"JSONL 路径不是文件：{jsonl}")
    if jsonl.exists() and jsonl.stat().st_size != 0:
        raise FileExistsError(f"JSONL 已存在且非空，拒绝覆盖：{jsonl}")
    if out_report.exists() and not out_report.is_file():
        raise ValueError(f"导入回执路径不是文件：{out_report}")

    image = cv2.imdecode(np.frombuffer(frame_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"候选帧无法解码：{frame_path}")
    height, width = image.shape[:2]
    if width * 9 != height * 16:
        raise ValueError(f"候选帧必须为严格 16:9，实际为 {width}x{height}")

    corpus_existed = corpus.exists()
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    manifest_snapshot = _snapshot_file(manifest_path)
    jsonl_snapshot = _snapshot_file(jsonl)
    dataset_existed = dataset.exists()
    out_report_snapshot = _snapshot_file(out_report)
    capture: dict[str, Any] | None = None
    try:
        capture = capture_real_frame.save_capture(
            image=image,
            out_dir=corpus,
            label=decision["human_label"],
            note="已复核审计候选受控导入",
            source_kind="offline_image",
            source_path=frame_path,
            backend="reviewed_audited_candidate",
            png_bytes=frame_bytes,
        )
        if capture.get("sha256") != digest:
            raise ValueError("语料发布字节与已校验候选快照不一致")
        if capture.get("label") != decision["human_label"] or capture.get("source_kind") != "offline_image":
            raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")
        jsonl_record = {
            "id": 1,
            "kind": "human",
            "screen_id": decision["human_label"],
            "labels": [decision["human_label"]],
            "teacher": "reviewed_audited_candidate",
            "confidence": 1.0,
            "ts": time.time(),
            "frame_path": capture["path"],
            "frame_sha256": capture["sha256"],
            "meta": {
                "fixture": fixture,
                "source_kind": "offline_image",
                "source_path": str(frame_path),
                "source_sha256": digest,
                "decisions_path": str(decisions_path),
                "decision_sha256": decision["decision_sha256"],
                "queue_manifest": str(queue_path),
                "queue_manifest_sha256": queue_sha256,
                "reviewer": decision["reviewer"],
                "review_note": decision.get("review_note", ""),
                "reviewed_at": decision.get("reviewed_at"),
                "original_screen_id": record.get("screen_id"),
                "original_known": record.get("known"),
                "original_confidence": record.get("confidence"),
                "input_controller_created": False,
                "keyboard_mouse_input_sent_to_game": False,
            },
        }
        _atomic_bytes(jsonl, (json.dumps(jsonl_record, ensure_ascii=False) + "\n").encode("utf-8"))
        imported = import_labels_jsonl(
            [jsonl],
            dataset,
            allow_fixtures=fixture,
            check_dataset=True,
        )
        result = {
            "schema_version": 1,
            "mode": "reviewed_audited_candidate_import",
            "sha256": digest,
            "label": decision["human_label"],
            "fixture": fixture,
            "already_imported": False,
            "decision_sha256": decision["decision_sha256"],
            "queue_manifest": str(queue_path),
            "queue_manifest_sha256": queue_sha256,
            "source_frame": str(frame_path),
            "capture": capture,
            "jsonl": str(jsonl),
            "dataset_path": str(dataset),
            "dataset": imported,
            "coverage_scope": "extended_corpus",
            "coverage_counted": False,
            "corpus_created": not corpus_existed,
            "dataset_imported": True,
            "model_trained": False,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        _atomic_bytes(out_report, (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return result
    except Exception as exc:
        rollback_errors = _rollback_publication(
            corpus_dir=corpus,
            corpus_existed=corpus_existed,
            manifest_path=manifest_path,
            manifest_snapshot=manifest_snapshot,
            capture=capture,
            jsonl_path=jsonl,
            jsonl_snapshot=jsonl_snapshot,
            dataset_dir=dataset,
            dataset_existed=dataset_existed,
            out_report_path=out_report,
            out_report_snapshot=out_report_snapshot,
        )
        if rollback_errors:
            exc.add_note("发布回滚未完全成功 -> " + " | ".join(rollback_errors))
        raise


def import_reviewed_audited_candidate(
    decisions_path: str | Path,
    *,
    sha256: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    fixture: bool = False,
) -> dict[str, Any]:
    with _manifest_lock(IMPORT_LOCK):
        return _import_reviewed_audited_candidate(
            decisions_path,
            sha256=sha256,
            corpus_dir=corpus_dir,
            jsonl_path=jsonl_path,
            dataset_dir=dataset_dir,
            out_report_path=out_report_path,
            fixture=fixture,
        )


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="导入已复核审计候选；test-only 拒绝、不连接游戏")
    parser.add_argument("--decisions", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--fixture", action="store_true", help="仅供夹具验证；写入结构化 fixture 标记")
    args = parser.parse_args(argv)
    try:
        result = import_reviewed_audited_candidate(
            args.decisions,
            sha256=args.sha256,
            corpus_dir=args.corpus_dir,
            jsonl_path=args.jsonl,
            dataset_dir=args.dataset_dir,
            out_report_path=args.out_report,
            fixture=args.fixture,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
