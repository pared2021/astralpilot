"""导入已人工复核的真实目标拒绝帧；pending_review 不得发布。"""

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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from scripts import capture_real_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("mode") != "real_target_rejection_review"
        or not isinstance(manifest.get("records"), list)
    ):
        raise ValueError("复核清单格式无效")
    return manifest


def import_reviewed_rejection(
    manifest_path: str | Path,
    *,
    sha256: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
) -> dict[str, Any]:
    started = time.perf_counter()
    manifest_path = Path(manifest_path).expanduser().resolve()
    manifest = _load_manifest(manifest_path)
    record = next(
        (item for item in manifest["records"] if isinstance(item, dict) and item.get("sha256") == sha256),
        None,
    )
    if record is None:
        raise ValueError(f"复核清单中不存在 SHA-256：{sha256}")
    if record.get("status") != "reviewed" or record.get("reviewed") is not True:
        raise ValueError("只导入 status=reviewed 且 reviewed=true 的帧")
    label = str(record.get("human_label") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("复核标签无效")
    if not str(record.get("reviewer") or "").strip():
        raise ValueError("复核记录缺少 reviewer")
    for key in ("input_controller_created", "keyboard_mouse_input_sent"):
        if record.get(key) is not False:
            raise ValueError(f"复核记录包含输入行为或缺少安全证据：{key}")

    out_report = Path(out_report_path).expanduser().resolve()
    if record.get("dataset_imported") is True:
        if not Path(str(record.get("import_report") or "")).is_file():
            raise ValueError("记录标记已导入，但导入报告不存在")
        return {
            "schema_version": 1,
            "label": label,
            "sha256": sha256,
            "already_imported": True,
            "import_report": record.get("import_report"),
            "coverage_scope": "extended_real_corpus",
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }

    dataset = Path(dataset_dir).expanduser().resolve()
    if dataset.exists() and any(dataset.iterdir()):
        raise ValueError("目标数据集目录非空，拒绝覆盖")
    frame = Path(str(record.get("frame_path") or "")).expanduser().resolve()
    if not frame.is_file():
        raise FileNotFoundError(f"复核帧不存在：{frame}")
    if _sha256(frame) != sha256:
        raise ValueError("复核帧 SHA-256 与清单不一致")
    image = capture_real_frame.read_image(frame)
    height, width = image.shape[:2]
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"复核帧必须为严格 16:9，实际为 {width}x{height}")

    capture = capture_real_frame.save_capture(
        image=image,
        out_dir=corpus_dir,
        label=label,
        note="已复核真实目标拒绝帧导入",
        source_kind="window_capture",
        source_path=frame,
        backend="reviewed_target_rejection",
        window_title="",
    )
    if capture.get("label") != label or capture.get("source_kind") != "window_capture":
        raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")

    jsonl = Path(jsonl_path).expanduser().resolve()
    record_jsonl = {
        "id": 1,
        "kind": "human",
        "screen_id": label,
        "labels": [label],
        "teacher": "reviewed_target_rejection",
        "confidence": 1.0,
        "ts": time.time(),
        "frame_path": capture["path"],
        "frame_sha256": capture["sha256"],
        "meta": {
            "fixture": False,
            "source_kind": "window_capture",
            "source_path": str(frame),
            "source_sha256": sha256,
            "review_manifest": str(manifest_path),
            "review_manifest_sha256": _sha256(manifest_path),
            "reviewer": record.get("reviewer"),
            "review_note": record.get("review_note"),
            "reviewed_at": record.get("reviewed_at"),
            "original_screen_id": record.get("screen_id"),
            "original_known": record.get("known"),
            "original_confidence": record.get("confidence"),
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        },
    }
    _atomic_text(jsonl, json.dumps(record_jsonl, ensure_ascii=False) + "\n")
    imported = import_labels_jsonl([jsonl], dataset, check_dataset=True)
    result = {
        "schema_version": 1,
        "label": label,
        "sha256": sha256,
        "already_imported": False,
        "review_manifest": str(manifest_path),
        "capture": capture,
        "jsonl": str(jsonl),
        "dataset": imported,
        "coverage_scope": "extended_real_corpus",
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    write_report(out_report, result)
    record.update({
        "dataset_imported": True,
        "import_report": str(out_report),
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "corpus_path": capture["path"],
        "jsonl_path": str(jsonl),
        "dataset_path": str(dataset),
    })
    manifest["updated_at"] = record["imported_at"]
    write_report(manifest_path, manifest)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="导入已复核真实拒绝帧；不连接游戏、不发送输入")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    args = parser.parse_args(argv)
    try:
        result = import_reviewed_rejection(
            args.manifest,
            sha256=args.sha256,
            corpus_dir=args.corpus_dir,
            jsonl_path=args.jsonl,
            dataset_dir=args.dataset_dir,
            out_report_path=args.out_report,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
