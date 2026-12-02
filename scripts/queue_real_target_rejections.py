"""把真实目标捕获的拒绝帧写入待人工复核队列；不发布语料或数据集。"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("mode") != "read_only_target_capture":
        raise ValueError("只接受 read_only_target_capture 报告")
    for key in ("input_controller_created", "keyboard_mouse_input_sent"):
        if report.get(key) is not False:
            raise ValueError(f"目标捕获报告包含输入行为或缺少安全证据：{key}")
    if not isinstance(report.get("attempts"), list):
        raise ValueError("目标捕获报告缺少 attempts")
    return report


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "schema_version": 1,
            "mode": "real_target_rejection_review",
            "records": [],
        }
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("mode") != "real_target_rejection_review"
        or not isinstance(manifest.get("records"), list)
    ):
        raise ValueError("现有复核队列格式无效")
    return manifest


def _copy_frame(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def queue_target_rejections(
    report_path: str | Path,
    out_dir: str | Path,
) -> dict[str, Any]:
    report_path = Path(report_path).expanduser().resolve()
    out_dir = Path(out_dir).expanduser().resolve()
    report = _load_report(report_path)
    report_sha256 = _sha256(report_path)
    manifest_path = out_dir / "review_manifest.json"
    manifest = _load_manifest(manifest_path)
    existing = {str(item.get("sha256")) for item in manifest["records"] if isinstance(item, dict)}
    added = 0
    duplicates = 0
    rejected = 0

    for index, attempt in enumerate(report["attempts"], start=1):
        if not isinstance(attempt, dict):
            raise ValueError(f"第 {index} 次捕获格式错误")
        for key in ("input_controller_created", "keyboard_mouse_input_sent"):
            if key in attempt and attempt[key] is not False:
                raise ValueError(f"捕获帧包含输入行为：{key}={attempt[key]}")
        if attempt.get("known") is True and attempt.get("semantic_match") is True:
            continue
        source = Path(str(attempt.get("path") or "")).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"捕获帧不存在：{source}")
        expected_sha = str(attempt.get("sha256") or "")
        if not expected_sha or _sha256(source) != expected_sha:
            raise ValueError(f"捕获帧 SHA-256 与报告不一致：{source}")
        rejected += 1
        if expected_sha in existing:
            duplicates += 1
            continue
        destination = out_dir / "frames" / f"{expected_sha}.png"
        _copy_frame(source, destination)
        record = {
            "sha256": expected_sha,
            "status": "pending_review",
            "reviewed": False,
            "human_label": None,
            "source_report": str(report_path),
            "source_report_sha256": report_sha256,
            "source_path": str(source),
            "frame_path": str(destination),
            "attempt": attempt.get("attempt", index),
            "target_labels": report.get("target_labels", []),
            "screen_id": attempt.get("screen_id"),
            "primary": attempt.get("primary"),
            "known": attempt.get("known"),
            "confidence": attempt.get("confidence"),
            "reason": attempt.get("reason"),
            "sources": attempt.get("sources", {}),
            "candidates": attempt.get("candidates", []),
            "nn": attempt.get("nn", {}),
            "ocr_texts": attempt.get("ocr_texts", []),
            "semantic_match": attempt.get("semantic_match"),
            "semantic_matches": attempt.get("semantic_matches", {}),
            "coverage_counted": False,
            "dataset_imported": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "queued_at": datetime.now(timezone.utc).isoformat(),
        }
        manifest["records"].append(record)
        existing.add(expected_sha)
        added += 1

    manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
    manifest.setdefault("created_at", manifest["updated_at"])
    write_report(manifest_path, manifest)
    return {
        "schema_version": 1,
        "mode": "real_target_rejection_review",
        "source_report": str(report_path),
        "source_report_sha256": report_sha256,
        "manifest": str(manifest_path),
        "added": added,
        "duplicates": duplicates,
        "rejected_frames_seen": rejected,
        "pending_review": sum(
            item.get("status") == "pending_review"
            for item in manifest["records"]
            if isinstance(item, dict)
        ),
        "coverage_counted": False,
        "dataset_imported": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实目标捕获拒绝帧人工复核队列；不写语料/数据集")
    parser.add_argument("--report", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    try:
        result = queue_target_rejections(args.report, args.out_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
