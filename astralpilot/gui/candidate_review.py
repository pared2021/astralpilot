"""审计候选复核页的只读加载、决定门禁与导入路径契约。"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any

from PIL import Image

from scripts import review_audited_candidate as review_module
from scripts.queue_audited_candidates import TARGET_LABELS, _load_manifest

DEFAULT_MANIFEST = (
    "data/reports/iteration196_audited_candidate_review_queue/review/review_manifest.json"
)
DEFAULT_IMPORT_ROOT = "data/reviewed_candidate_imports"
SAFETY_FALSE_FIELDS = (
    "game_window_connected",
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "model_trained",
    "coverage_counted",
    "dataset_imported",
)


def absolute_no_symlink(path: str | Path) -> Path:
    absolute = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
    current = absolute
    while True:
        if current.is_symlink():
            raise ValueError(f"路径不能包含符号链接：{current}")
        if current.parent == current:
            return absolute
        current = current.parent


def decision_is_importable(decision: dict[str, Any]) -> bool:
    reviewer = str(decision.get("reviewer") or "").strip()
    note = str(decision.get("review_note") or "")
    return bool(
        decision.get("decision") == "accept"
        and decision.get("review_status") == "reviewed"
        and decision.get("reviewed") is True
        and reviewer
        and reviewer.lower() != "test-reviewer"
        and "test-only" not in note.lower()
        and "not user human confirmation" not in note.lower()
    )


def candidate_import_paths(base_dir: str | Path, digest: str) -> dict[str, Path]:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("候选 SHA-256 无效")
    base = absolute_no_symlink(base_dir)
    return {
        "corpus_dir": base / "corpus",
        "jsonl_path": base / "imports" / digest / "labels.jsonl",
        "dataset_dir": base / "imports" / digest / "dataset",
        "out_report_path": base / "imports" / digest / "receipt.json",
    }


def load_candidate_queue(manifest_path: str | Path) -> dict[str, Any]:
    path = absolute_no_symlink(manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"候选复核清单不存在：{path}")
    queue_bytes = path.read_bytes()
    queue_sha256 = hashlib.sha256(queue_bytes).hexdigest()
    manifest = _load_manifest(path)
    if manifest != json.loads(queue_bytes.decode("utf-8")):
        raise RuntimeError("候选队列解析结果与字节快照不一致")

    records = manifest["records"]
    if not records:
        raise ValueError("候选复核清单没有记录")
    frame_bytes_by_sha: dict[str, bytes] = {}
    for index, record in enumerate(records, start=1):
        digest = str(record.get("sha256") or "").lower()
        if record.get("review_status") != "pending_review" or record.get("reviewed") is not False:
            raise ValueError(f"第 {index} 条候选不是 pending_review")
        if record.get("human_label") is not None or record.get("reviewer") is not None:
            raise ValueError(f"第 {index} 条候选已包含人工复核字段")
        if record.get("proposed_label") not in TARGET_LABELS:
            raise ValueError(f"第 {index} 条候选标签无效")
        if any(record.get(key) is not False for key in SAFETY_FALSE_FIELDS):
            raise ValueError(f"第 {index} 条候选缺少只读安全证据")
        frame_path = absolute_no_symlink(str(record.get("frame_path") or ""))
        if not frame_path.is_file():
            raise FileNotFoundError(f"第 {index} 条候选帧不存在：{frame_path}")
        frame_bytes = frame_path.read_bytes()
        if hashlib.sha256(frame_bytes).hexdigest() != digest:
            raise ValueError(f"第 {index} 条候选帧 SHA-256 不一致")
        with Image.open(io.BytesIO(frame_bytes)) as image:
            image.load()
            width, height = image.size
        if width * 9 != height * 16:
            raise ValueError(f"第 {index} 条候选帧不是严格 16:9：{width}x{height}")
        frame_bytes_by_sha[digest] = frame_bytes

    decisions_path = review_module.REVIEW_ROOT / f"{queue_sha256}.reviews.jsonl"
    decisions = (
        review_module._load_decisions(decisions_path, queue_sha256)
        if decisions_path.exists()
        else []
    )
    decided_hashes = {item["sha256"] for item in decisions}
    return {
        "schema_version": 1,
        "mode": "audited_candidate_gui_queue",
        "manifest": str(path),
        "manifest_sha256": queue_sha256,
        "decisions_path": str(decisions_path),
        "records": records,
        "frame_bytes_by_sha": frame_bytes_by_sha,
        "decisions": decisions,
        "pending_review": sum(item["sha256"] not in decided_hashes for item in records),
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "corpus_created": False,
    }


def candidate_evidence_text(record: dict[str, Any]) -> str:
    ocr_lines = [
        f"{item.get('text')} | score={item.get('score')} | rect={item.get('rect')}"
        for item in record.get("ocr_evidence", [])
        if isinstance(item, dict)
    ]
    template_lines = [
        f"{item.get('template_id')} | score={item.get('score')} | rect={item.get('rect')}"
        for item in record.get("templates", [])
        if isinstance(item, dict)
    ]
    return "\n".join([
        f"SHA-256: {record.get('sha256')}",
        f"proposed_label: {record.get('proposed_label')}",
        f"screen_id: {record.get('screen_id')}",
        f"fusion: known={record.get('known')} confidence={record.get('confidence')} "
        f"matched_groups={record.get('matched_groups')}",
        f"sources: {json.dumps(record.get('sources', {}), ensure_ascii=False, sort_keys=True)}",
        f"NN: {json.dumps(record.get('nn', {}), ensure_ascii=False, sort_keys=True)}",
        "OCR evidence:",
        *(ocr_lines or ["—"]),
        "Template evidence:",
        *(template_lines or ["—"]),
        f"perception_wall_ms: {record.get('perception_wall_ms')}",
        "safety: game_window_connected=false input_controller_created=false "
        "keyboard_mouse_input_sent=false model_trained=false coverage_counted=false",
    ])
