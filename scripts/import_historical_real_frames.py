"""把带真实窗口来源记录的历史帧只读导入为可审计 corpus manifest。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.capture_real_frame import write_manifest  # noqa: E402


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_frame_name(value: Any) -> str:
    if not isinstance(value, str) or not value or Path(value).name != value:
        raise ValueError(f"历史帧文件名非法：{value!r}")
    if value in {".", ".."} or "\\" in value or "/" in value:
        raise ValueError(f"历史帧文件名非法：{value!r}")
    return value


def _recorded_hashes(source_dir: Path) -> tuple[dict[str, str], list[dict[str, str]]]:
    records: dict[str, str] = {}
    evidence: list[dict[str, str]] = []
    for path in sorted(source_dir.glob("enter_game_report*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("before", "after"):
            frame = data.get(key)
            if not isinstance(frame, dict):
                continue
            name = _safe_frame_name(frame.get("path"))
            digest = str(frame.get("sha256") or "")
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"历史哈希记录非法：{path}:{key}")
            previous = records.get(name)
            if previous is not None and previous != digest:
                raise ValueError(f"同一历史帧存在冲突哈希：{name}")
            records[name] = digest
            evidence.append({
                "path": str(path.resolve()),
                "sha256": _sha256(path.read_bytes()),
                "frame": name,
                "frame_sha256": digest,
            })
    return records, evidence


def _validate_source_report(report: dict[str, Any], expected_title: str, expected_version: str) -> None:
    if report.get("real_game_connected") is not True:
        raise ValueError("来源报告未确认真实游戏连接")
    window = report.get("game_window")
    if not isinstance(window, dict):
        raise ValueError("来源报告缺少 game_window")
    if window.get("title") != expected_title:
        raise ValueError("来源报告窗口标题与预期不一致")
    if window.get("version") != expected_version:
        raise ValueError("来源报告游戏版本与预期不一致")
    scene = str(report.get("scene") or "")
    if "login" not in scene.casefold():
        raise ValueError("来源报告场景不是 login")


def import_historical_real_frames(
    *,
    source_report: str | Path,
    source_dir: str | Path,
    out_dir: str | Path,
    out_report: str | Path,
    label: str,
    session_label: str,
    expected_window_title: str,
    expected_game_version: str,
) -> dict[str, Any]:
    started = time.perf_counter()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session_label):
        raise ValueError("session_label 只能包含字母、数字、短横线和下划线")
    report_path = Path(source_report).resolve()
    source_root = Path(source_dir).resolve()
    output_root = Path(out_dir).resolve()
    output_report = Path(out_report).resolve()
    if not report_path.is_file():
        raise FileNotFoundError(f"来源报告不存在：{report_path}")
    if not source_root.is_dir():
        raise FileNotFoundError(f"来源目录不存在：{source_root}")
    if output_root == source_root or output_root.is_relative_to(source_root):
        raise ValueError("输出目录不能覆盖或位于来源目录内")
    if output_report.is_relative_to(source_root):
        raise ValueError("导入报告不能写入来源目录")
    if output_report == output_root / "manifest.json":
        raise ValueError("导入报告路径不能覆盖 corpus manifest")
    if output_report.exists():
        raise FileExistsError(f"导入报告已存在，拒绝覆盖：{output_report}")
    if output_root.exists() and (not output_root.is_dir() or any(output_root.iterdir())):
        raise FileExistsError(f"输出目录非空，拒绝覆盖：{output_root}")

    report_bytes = report_path.read_bytes()
    source = json.loads(report_bytes.decode("utf-8"))
    if not isinstance(source, dict):
        raise ValueError("来源报告必须是 JSON 对象")
    _validate_source_report(source, expected_window_title, expected_game_version)
    frame_names = source.get("frame_evidence")
    if not isinstance(frame_names, list) or not frame_names:
        raise ValueError("来源报告缺少 frame_evidence")
    names = [_safe_frame_name(item) for item in frame_names]
    if len(set(names)) != len(names):
        raise ValueError("来源报告 frame_evidence 存在重复帧")
    if any(output_report == (output_root / name).resolve() for name in names):
        raise ValueError("导入报告路径不能覆盖 corpus 帧")
    recorded_hashes, hash_evidence = _recorded_hashes(source_root)

    prepared: list[dict[str, Any]] = []
    for name in names:
        path = source_root / name
        if not path.is_file():
            raise FileNotFoundError(f"历史帧不存在：{path}")
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"历史帧不是 PNG：{path}")
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"历史帧无法解码：{path}")
        height, width = image.shape[:2]
        if width * 9 != height * 16:
            raise ValueError(f"历史帧不是严格 16:9：{path} {width}x{height}")
        digest = _sha256(data)
        expected = recorded_hashes.get(name)
        if expected is not None and expected != digest:
            raise ValueError(f"历史帧与来源报告哈希不一致：{name}")
        prepared.append({
            "name": name,
            "data": data,
            "sha256": digest,
            "width": width,
            "height": height,
            "perceptual_hash": perceptual_hash(image),
            "captured_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            "recorded_sha256": expected,
        })

    output_root.mkdir(parents=True, exist_ok=True)
    frames: list[dict[str, Any]] = []
    for item in prepared:
        target = output_root / item["name"]
        with target.open("xb") as stream:
            stream.write(item["data"])
        frames.append({
            "id": f"{session_label}:{item['name']}",
            "path": item["name"],
            "label": label,
            "source_kind": "window_capture",
            "source_path": str((source_root / item["name"]).resolve()),
            "source_sha256": item["sha256"],
            "sha256": item["sha256"],
            "width": item["width"],
            "height": item["height"],
            "perceptual_hash": item["perceptual_hash"],
            "captured_at": item["captured_at"],
            "captured_at_basis": "source_file_mtime_utc",
            "evidence_recorded_at": source.get("generated_at"),
            "game_version": expected_game_version,
            "annotator": "Qoder implementation agent visual spot check; independent review separate",
            "processing": ["byte_for_byte_copy", "png_decode_validation", "sha256_recompute", "phash_compute"],
            "data_type": "real",
            "license": "Project code MIT; game imagery rights belong to HoYoverse; local research only",
            "privacy": "authenticated_login_screen_local_only_no_credentials_visible",
            "upload_allowed": False,
            "source_hash_recorded": item["recorded_sha256"] is not None,
            "recorded_source_sha256": item["recorded_sha256"],
        })

    manifest = {
        "schema_version": 1,
        "mode": "real_window_capture_batch",
        "source_kind": "window_capture",
        "session_label": session_label,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_report": {
            "path": str(report_path),
            "sha256": _sha256(report_bytes),
            "mode": source.get("mode"),
            "generated_at": source.get("generated_at"),
        },
        "environment": {
            "window_title": expected_window_title,
            "window_rect": source["game_window"].get("rect"),
            "window_class": source["game_window"].get("class"),
            "game_version": expected_game_version,
            "windows_version": "unknown_not_recorded",
            "dpi": "unknown_not_recorded",
            "hdr": "unknown_not_recorded",
            "window_mode": "unknown_not_recorded",
        },
        "historical_input_evidence": {
            "game_launched_by_assistant": source.get("game_launched_by_assistant"),
            "input_controller_created": source.get("input_controller_created"),
            "keyboard_mouse_input_sent": source.get("keyboard_mouse_input_sent"),
            "synthetic_input_blocked_at_login": source.get("synthetic_input_blocked_at_login"),
            "safety_decision": source.get("safety_decision"),
            "usage_scope": "historical frames used for perception research only; no input performed by this importer",
        },
        "hash_evidence": hash_evidence,
        "frames": frames,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "model_trained": False,
        "coverage_counted": False,
    }
    manifest_path = output_root / "manifest.json"
    write_manifest(manifest_path, manifest)
    result = {
        "schema_version": 1,
        "mode": "historical_real_frame_import",
        "status": "imported",
        "label": label,
        "session_label": session_label,
        "source_report": str(report_path),
        "source_report_sha256": _sha256(report_bytes),
        "manifest_path": str(manifest_path),
        "manifest_sha256": _sha256(manifest_path.read_bytes()),
        "frames_imported": len(frames),
        "frames_with_recorded_source_hash": sum(item["source_hash_recorded"] for item in frames),
        "frames": [
            {"path": str((output_root / item["path"]).resolve()), "sha256": item["sha256"]}
            for item in frames
        ],
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "model_trained": False,
        "coverage_counted": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    write_report(output_report, result)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="只读导入带真实窗口来源记录的历史帧")
    parser.add_argument("--source-report", required=True)
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--label", default="login")
    parser.add_argument("--session-label", default="login_live_20261129")
    parser.add_argument("--expected-window-title", default="崩坏：星穹铁道")
    parser.add_argument("--expected-game-version", default="CNPRODWin4.7.0")
    args = parser.parse_args(argv)
    try:
        result = import_historical_real_frames(
            source_report=args.source_report,
            source_dir=args.source_dir,
            out_dir=args.out_dir,
            out_report=args.out_report,
            label=args.label,
            session_label=args.session_label,
            expected_window_title=args.expected_window_title,
            expected_game_version=args.expected_game_version,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
