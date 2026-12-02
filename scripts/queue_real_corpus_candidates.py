"""把真实语料批量审计报告转换为人工复核队列输入；不连接游戏、不导入、不训练。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.queue_audited_candidates import (  # noqa: E402
    REPORT_MODE,
    SAFETY_FALSE_FIELDS,
    SEMANTIC_GROUPS,
    TARGET_LABELS,
    queue_audited_candidates,
)

AUDIT_MODE = "read_only_real_corpus_candidate_audit"
REAL_SOURCE_KIND = "real_offline_corpus"


def build_queue_report(
    audit_report: dict[str, Any],
    labels: Sequence[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(audit_report, dict) or audit_report.get("schema_version") != 1:
        raise ValueError("审计报告 schema_version 必须为 1")
    if audit_report.get("mode") != AUDIT_MODE:
        raise ValueError(f"只接受 {AUDIT_MODE} 审计报告")
    if audit_report.get("source_kind") != REAL_SOURCE_KIND:
        raise ValueError(
            f"审计报告 source_kind 必须为 {REAL_SOURCE_KIND}，"
            "fixture/mock 报告不得进入真实复核队列"
        )
    for key in SAFETY_FALSE_FIELDS:
        if audit_report.get(key) is not False:
            raise ValueError(f"审计报告包含非只读行为或缺少安全证据：{key}")
    if audit_report.get("invalid_frames") or audit_report.get("manifest_errors"):
        raise ValueError("审计报告存在坏帧或 manifest 错误，拒绝生成复核队列")
    available = audit_report.get("labels")
    if not isinstance(available, list) or not available:
        raise ValueError("审计报告 labels 无效")
    selected = list(dict.fromkeys(available if labels is None else labels))
    if not selected or any(label not in TARGET_LABELS or label not in available for label in selected):
        raise ValueError("请求标签不在审计报告或已注册白名单中")

    frames = audit_report.get("frames")
    candidates = audit_report.get("candidates")
    if not isinstance(frames, list) or not isinstance(candidates, dict):
        raise ValueError("审计报告缺少 frames 或 candidates")
    queue_frames = []
    for row in frames:
        if not isinstance(row, dict):
            raise ValueError("审计报告 frames 包含非对象记录")
        result_labels = row.get("labels")
        if not isinstance(result_labels, dict):
            raise ValueError("审计报告逐帧 labels 无效")
        queue_frames.append({
            "sha256": row.get("sha256"),
            "path": row.get("path"),
            "width": row.get("width"),
            "height": row.get("height"),
            "screen_id": row.get("screen_id"),
            "known": row.get("known"),
            "confidence": row.get("confidence"),
            "nn": row.get("nn") or {},
            "templates": row.get("templates") or [],
            "sources": row.get("sources") or {},
            "perception_wall_ms": row.get("perception_wall_ms"),
            "labels": {label: result_labels[label] for label in selected if label in result_labels},
        })
    queue_candidates = {
        label: list(candidates.get(label) or [])
        for label in selected
    }
    return {
        "schema_version": 1,
        "mode": REPORT_MODE,
        "source_kind": REAL_SOURCE_KIND,
        "labels": selected,
        "min_confidence": float(audit_report.get("min_confidence", 0.45)),
        "min_ocr_score": float(audit_report.get("min_ocr_score", 0.8)),
        "semantic_groups": {
            label: ["+".join(group) for group in SEMANTIC_GROUPS[label]]
            for label in selected
        },
        "frames": queue_frames,
        "candidates": queue_candidates,
        "source_audit_mode": AUDIT_MODE,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "model_trained": False,
        "corpus_created": False,
    }


def queue_real_corpus_candidates(
    audit_report_path: str | Path,
    out_dir: str | Path,
    *,
    labels: Sequence[str] | None = None,
) -> dict[str, Any]:
    audit_path = Path(audit_report_path).expanduser().resolve()
    audit_report = json.loads(audit_path.read_text(encoding="utf-8"))
    queue_report = build_queue_report(audit_report, labels)
    queue_report_path = audit_path.with_name(f"{audit_path.stem}_queue.json")
    write_report(queue_report_path, queue_report)
    result = queue_audited_candidates(queue_report_path, out_dir, labels=queue_report["labels"])
    result["audit_report"] = str(audit_path)
    result["queue_report"] = str(queue_report_path)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实语料审计报告转人工复核队列；只读")
    parser.add_argument("--audit-report", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--label", nargs="+", choices=TARGET_LABELS, default=None)
    args = parser.parse_args(argv)
    try:
        result = queue_real_corpus_candidates(
            args.audit_report,
            args.out_dir,
            labels=args.label,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({
            "mode": "real_corpus_candidate_queue_bridge",
            "passed": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
