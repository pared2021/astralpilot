"""批量导入用户显式提供的离线截图；不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from scripts import capture_real_checklist, capture_real_frame  # noqa: E402
from scripts.import_target_capture_report import _restore_file, _snapshot_file  # noqa: E402
from scripts.queue_audited_candidates import _manifest_lock  # noqa: E402

IMPORT_LOCK = ROOT / "data/.user_screenshot_import.lock"
DEFAULT_CHECKLIST = capture_real_checklist.DEFAULT_CHECKLIST


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _absolute_no_symlink(path: str | Path) -> Path:
    absolute = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
    current = absolute
    while True:
        if current.is_symlink():
            raise ValueError(f"路径不能包含符号链接：{current}")
        if current.parent == current:
            return absolute
        current = current.parent


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_label(label: str, checklist_path: Path) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    allowed = {screen["label"] for screen in capture_real_checklist.load_checklist(checklist_path)}
    if label not in allowed:
        raise ValueError(f"label 不在采集清单白名单中：{label}")


def _validate_preflight_report(
    path: str | Path,
    prepared: list[dict[str, Any]],
    label: str,
) -> dict[str, Any]:
    report_path = _absolute_no_symlink(path)
    if not report_path.is_file():
        raise FileNotFoundError(f"批次预检报告不存在：{report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        not isinstance(report, dict)
        or report.get("mode") != "user_screenshot_batch_preflight"
        or report.get("ready_for_real_import") is not True
        or report.get("material_type") != "real"
    ):
        raise ValueError("真实截图必须提供 ready_for_real_import=true 的批次预检报告")
    frames = report.get("frames")
    if not isinstance(frames, list):
        raise ValueError("批次预检报告 frames 无效")
    by_path = {
        Path(str(frame.get("path") or "")).resolve(): frame
        for frame in frames
        if isinstance(frame, dict)
    }
    for item in prepared:
        source = Path(str(item["source_path"])).resolve()
        frame = by_path.get(source)
        if (
            not isinstance(frame, dict)
            or frame.get("label") != label
            or frame.get("sha256") != item["source_sha256"]
        ):
            raise ValueError(f"截图不在预检报告或路径/标签/哈希不一致：{source}")
    return {
        "path": str(report_path.resolve()),
        "sha256": _sha256(report_path),
        "batch_id": str(report.get("batch_id") or ""),
        "session_id": str(report.get("session_id") or ""),
    }


def _prepare_images(
    image_paths: Sequence[str | Path],
    *,
    label: str,
    source_kind: str,
) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()
    for raw_path in image_paths:
        path = _absolute_no_symlink(raw_path)
        if path in seen_paths:
            raise ValueError(f"重复输入路径：{path}")
        seen_paths.add(path)
        if not path.is_file():
            raise FileNotFoundError(f"截图文件不存在：{path}")
        source_bytes = path.read_bytes()
        image = cv2.imdecode(np.frombuffer(source_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise ValueError(f"截图无法解码：{path}")
        source_height, source_width = image.shape[:2]
        if (source_width, source_height) == (1920, 1080):
            normalized = image
            transform = {"type": "none", "from": [source_width, source_height], "to": [1920, 1080]}
        else:
            normalized = cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_LANCZOS4)
            transform = {
                "type": "resize",
                "from": [source_width, source_height],
                "to": [1920, 1080],
                "interpolation": "lanczos4",
            }
        ok, encoded = cv2.imencode(".png", normalized)
        if not ok:
            raise RuntimeError(f"PNG 编码失败：{path}")
        png_bytes = encoded.tobytes()
        prepared.append({
            "source_path": path,
            "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "source_width": source_width,
            "source_height": source_height,
            "image": normalized,
            "png_bytes": png_bytes,
            "sha256": hashlib.sha256(png_bytes).hexdigest(),
            "transform": transform,
            "label": label,
            "source_kind": source_kind,
        })
    return prepared


def _preflight_corpus(corpus: Path, prepared: list[dict[str, Any]]) -> None:
    if corpus.exists() and not corpus.is_dir():
        raise ValueError(f"corpus 路径不是目录：{corpus}")
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    manifest = capture_real_frame.load_manifest(manifest_path)
    by_hash = {str(item.get("sha256")): item for item in manifest["frames"]}
    for item in prepared:
        existing = by_hash.get(item["sha256"])
        if existing is None:
            continue
        if existing.get("label") != item["label"] or existing.get("source_kind") != item["source_kind"]:
            raise ValueError(
                "语料中已有相同归一化画面，但标签或来源不同："
                f"{existing.get('label')}/{existing.get('source_kind')} != "
                f"{item['label']}/{item['source_kind']}"
            )
        existing_path = Path(str(existing.get("path") or ""))
        if not existing_path.is_file():
            raise FileNotFoundError(f"语料 manifest 中的既有截图缺失：{existing_path}")


def _validate_output_paths(
    corpus: Path,
    jsonl: Path,
    dataset: Path,
    out_report: Path,
) -> None:
    paths = [corpus, jsonl, dataset, out_report]
    if len(set(paths)) != len(paths):
        raise ValueError("corpus/jsonl/dataset/out_report 路径必须互不相同")
    for index, path in enumerate(paths):
        for other in paths[index + 1:]:
            if path.is_relative_to(other) or other.is_relative_to(path):
                raise ValueError("发布路径不能互相嵌套")
    if jsonl.exists() and (not jsonl.is_file() or jsonl.stat().st_size != 0):
        raise FileExistsError(f"JSONL 已存在且非空，拒绝覆盖：{jsonl}")
    if dataset.exists() and (not dataset.is_dir() or any(dataset.iterdir())):
        raise FileExistsError(f"数据集目录必须不存在或为空：{dataset}")
    if out_report.exists():
        raise FileExistsError(f"导入报告已存在，拒绝覆盖：{out_report}")


def _rollback(
    *,
    corpus: Path,
    corpus_existed: bool,
    manifest_path: Path,
    manifest_snapshot: tuple[bool, bytes | None],
    captures: list[dict[str, Any]],
    jsonl: Path,
    jsonl_snapshot: tuple[bool, bytes | None],
    dataset: Path,
    dataset_existed: bool,
    out_report: Path,
    out_report_snapshot: tuple[bool, bytes | None],
) -> list[str]:
    errors: list[str] = []

    def attempt(name: str, action) -> None:  # noqa: ANN001
        try:
            action()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}: {exc}")

    attempt("restore manifest", lambda: _restore_file(manifest_path, manifest_snapshot))
    for capture in captures:
        if capture.get("written") is True:
            capture_path = Path(str(capture.get("path") or ""))
            attempt("remove new capture", lambda capture_path=capture_path: capture_path.unlink(missing_ok=True))
    if not corpus_existed:
        attempt("remove empty corpus dir", corpus.rmdir)

    def restore_dataset() -> None:
        if dataset.exists():
            shutil.rmtree(dataset)
        if dataset_existed:
            dataset.mkdir(parents=True, exist_ok=True)

    attempt("restore dataset", restore_dataset)
    attempt("restore jsonl", lambda: _restore_file(jsonl, jsonl_snapshot))
    attempt("restore out report", lambda: _restore_file(out_report, out_report_snapshot))
    return errors


def _import_user_screenshots(
    image_paths: Sequence[str | Path],
    *,
    label: str,
    provenance: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    checklist_path: str | Path = DEFAULT_CHECKLIST,
    preflight_report_path: str | Path | None = None,
    fixture: bool = False,
) -> dict[str, Any]:
    if not isinstance(fixture, bool):
        raise ValueError("fixture 必须为布尔值")
    if not image_paths:
        raise ValueError("至少需要一张截图")
    provenance = str(provenance or "").strip()
    if not fixture and not provenance:
        raise ValueError("真实截图必须提供用户来源声明")
    checklist = _absolute_no_symlink(checklist_path)
    _validate_label(label, checklist)
    source_kind = "fixture" if fixture else "offline_image"
    prepared = _prepare_images(image_paths, label=label, source_kind=source_kind)
    preflight_binding = None
    if not fixture:
        if preflight_report_path is None:
            raise ValueError("真实截图必须提供批次预检报告")
        preflight_binding = _validate_preflight_report(preflight_report_path, prepared, label)

    corpus = _absolute_no_symlink(corpus_dir)
    jsonl = _absolute_no_symlink(jsonl_path)
    dataset = _absolute_no_symlink(dataset_dir)
    out_report = _absolute_no_symlink(out_report_path)
    _validate_output_paths(corpus, jsonl, dataset, out_report)
    _preflight_corpus(corpus, prepared)

    started = time.perf_counter()
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    corpus_existed = corpus.exists()
    manifest_snapshot = _snapshot_file(manifest_path)
    jsonl_snapshot = _snapshot_file(jsonl)
    dataset_existed = dataset.exists()
    out_report_snapshot = _snapshot_file(out_report)
    captures: list[dict[str, Any]] = []
    try:
        records: list[dict[str, Any]] = []
        for index, item in enumerate(prepared, start=1):
            capture = capture_real_frame.save_capture(
                image=item["image"],
                out_dir=corpus,
                label=label,
                note=provenance or "test-only user screenshot fixture",
                source_kind=source_kind,
                source_path=item["source_path"],
                backend="user_provided_screenshot",
                png_bytes=item["png_bytes"],
            )
            captures.append(capture)
            if capture.get("label") != label or capture.get("source_kind") != source_kind:
                raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")
            records.append({
                "id": index,
                "kind": "human",
                "screen_id": label,
                "labels": [label],
                "teacher": "user_provided_screenshot",
                "confidence": 1.0,
                "ts": time.time(),
                "frame_path": capture["path"],
                "frame_sha256": capture["sha256"],
                "meta": {
                    "fixture": fixture,
                    "source_kind": source_kind,
                    "source_path": str(item["source_path"]),
                    "source_sha256": item["source_sha256"],
                    "source_width": item["source_width"],
                    "source_height": item["source_height"],
                    "transform": item["transform"],
                    "provenance": "user_provided_screenshot",
                    "user_attested_real": not fixture,
                    "provenance_note": provenance,
                    "preflight_report_path": preflight_binding["path"] if preflight_binding else None,
                    "preflight_report_sha256": preflight_binding["sha256"] if preflight_binding else None,
                    "batch_id": preflight_binding["batch_id"] if preflight_binding else None,
                    "session_id": preflight_binding["session_id"] if preflight_binding else None,
                    "input_controller_created": False,
                    "keyboard_mouse_input_sent_to_game": False,
                },
            })
        _atomic_bytes(
            jsonl,
            ("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)).encode("utf-8"),
        )
        imported = import_labels_jsonl(
            [jsonl],
            dataset,
            allow_fixtures=fixture,
            check_dataset=True,
        )
        result = {
            "schema_version": 1,
            "mode": "user_provided_screenshot_import",
            "label": label,
            "fixture": fixture,
            "provenance": provenance,
            "preflight_report": preflight_binding,
            "images_seen": len(prepared),
            "captures_written": sum(capture.get("written") is True for capture in captures),
            "duplicate_captures": sum(capture.get("duplicate") is True for capture in captures),
            "imported": imported["imported"],
            "source_images": [
                {
                    "path": str(item["source_path"]),
                    "sha256": item["source_sha256"],
                    "width": item["source_width"],
                    "height": item["source_height"],
                    "transform": item["transform"],
                }
                for item in prepared
            ],
            "captures": captures,
            "jsonl_path": str(jsonl),
            "dataset_path": str(dataset),
            "dataset": imported,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "game_window_connected": False,
            "model_trained": False,
            "coverage_counted": False,
            "corpus_created": not corpus_existed,
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        _atomic_bytes(out_report, (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return result
    except Exception as exc:
        rollback_errors = _rollback(
            corpus=corpus,
            corpus_existed=corpus_existed,
            manifest_path=manifest_path,
            manifest_snapshot=manifest_snapshot,
            captures=captures,
            jsonl=jsonl,
            jsonl_snapshot=jsonl_snapshot,
            dataset=dataset,
            dataset_existed=dataset_existed,
            out_report=out_report,
            out_report_snapshot=out_report_snapshot,
        )
        if rollback_errors:
            exc.add_note("发布回滚未完全成功 -> " + " | ".join(rollback_errors))
        raise


def import_user_screenshots(
    image_paths: Sequence[str | Path],
    *,
    label: str,
    provenance: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    checklist_path: str | Path = DEFAULT_CHECKLIST,
    preflight_report_path: str | Path | None = None,
    fixture: bool = False,
) -> dict[str, Any]:
    with _manifest_lock(IMPORT_LOCK):
        return _import_user_screenshots(
            image_paths,
            label=label,
            provenance=provenance,
            corpus_dir=corpus_dir,
            jsonl_path=jsonl_path,
            dataset_dir=dataset_dir,
            out_report_path=out_report_path,
            checklist_path=checklist_path,
            preflight_report_path=preflight_report_path,
            fixture=fixture,
        )


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="批量导入用户显式提供的离线截图；不连接游戏、不发送输入")
    parser.add_argument("--image", action="append", required=True, help="截图路径，可重复")
    parser.add_argument("--label", required=True)
    parser.add_argument("--provenance", required=True, help="用户来源声明，例如：手动截取邮件界面")
    parser.add_argument("--user-provided-real", action="store_true")
    parser.add_argument("--fixture", action="store_true", help="仅供测试，写入 fixture 标记且不计真实覆盖")
    parser.add_argument("--checklist", default=DEFAULT_CHECKLIST)
    parser.add_argument("--preflight-report", help="真实截图必需的批次预检报告")
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    args = parser.parse_args(argv)
    if args.fixture == args.user_provided_real:
        print(json.dumps({
            "error": "ArgumentError",
            "message": "--fixture 与 --user-provided-real 必须且只能选择一个",
        }, ensure_ascii=False, indent=2))
        return 1
    if args.user_provided_real and not args.preflight_report:
        print(json.dumps({
            "error": "ArgumentError",
            "message": "真实截图导入必须提供 --preflight-report",
        }, ensure_ascii=False, indent=2))
        return 1
    try:
        result = import_user_screenshots(
            args.image,
            label=args.label,
            provenance=args.provenance,
            corpus_dir=args.corpus_dir,
            jsonl_path=args.jsonl,
            dataset_dir=args.dataset_dir,
            out_report_path=args.out_report,
            checklist_path=args.checklist,
            preflight_report_path=args.preflight_report,
            fixture=args.fixture,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
