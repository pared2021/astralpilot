"""把有界只读目标捕获报告导入语料、human JSONL 和 UINet 数据集。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from scripts import capture_real_frame  # noqa: E402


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


def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    _atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _snapshot_file(path: Path) -> tuple[bool, bytes | None]:
    if not path.exists():
        return False, None
    return True, path.read_bytes()


def _restore_file(path: Path, snapshot: tuple[bool, bytes | None]) -> None:
    existed, data = snapshot
    if not existed:
        path.unlink(missing_ok=True)
        return
    if data is None:
        raise ValueError(f"文件快照缺少内容：{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".rollback.tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _rollback_publication(
    *,
    corpus_dir: Path,
    corpus_existed: bool,
    manifest_path: Path,
    manifest_snapshot: tuple[bool, bytes | None],
    capture: dict[str, Any] | None,
    jsonl_path: Path,
    jsonl_snapshot: tuple[bool, bytes | None],
    dataset_dir: Path,
    dataset_existed: bool,
    out_report_path: Path,
    out_report_snapshot: tuple[bool, bytes | None],
) -> list[str]:
    errors: list[str] = []

    def attempt(name: str, action) -> None:  # noqa: ANN001
        try:
            action()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}: {exc}")

    attempt("restore manifest", lambda: _restore_file(manifest_path, manifest_snapshot))
    if capture is not None and capture.get("written") is True:
        capture_path = Path(str(capture.get("path") or ""))
        attempt("remove new capture", lambda: capture_path.unlink(missing_ok=True))
    if not corpus_existed:
        attempt("remove empty corpus dir", corpus_dir.rmdir)

    def restore_dataset() -> None:
        if dataset_dir.exists():
            shutil.rmtree(dataset_dir)
        if dataset_existed:
            dataset_dir.mkdir(parents=True, exist_ok=True)

    attempt("restore dataset", restore_dataset)
    attempt("restore jsonl", lambda: _restore_file(jsonl_path, jsonl_snapshot))
    attempt("restore out report", lambda: _restore_file(out_report_path, out_report_snapshot))
    return errors


def _resolve_record_path(raw: str | Path, manifest_path: Path) -> Path:
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        path = manifest_path.parent / path
    return path.resolve()


def _load_target_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("目标捕获报告必须是 JSON 对象")
    if report.get("schema_version") != 1:
        raise ValueError("目标捕获报告 schema_version 必须为 1")
    if report.get("mode") != "read_only_target_capture":
        raise ValueError("目标捕获报告 mode 必须为 read_only_target_capture")
    if report.get("captured") is not True:
        raise ValueError("目标捕获报告未记录 captured=true")
    if report.get("stop_reason") != "target_observed":
        raise ValueError("目标捕获报告 stop_reason 必须为 target_observed")
    for key in ("input_controller_created", "keyboard_mouse_input_sent"):
        if report.get(key) is not False:
            raise ValueError(f"目标捕获报告包含输入行为：{key}={report.get(key)}")
    labels = report.get("target_labels")
    if (
        not isinstance(labels, list)
        or not labels
        or any(not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", item) for item in labels)
    ):
        raise ValueError("目标捕获报告 target_labels 无效")
    window = report.get("window")
    if not isinstance(window, dict) or not str(window.get("title") or "").strip():
        raise ValueError("目标捕获报告缺少真实窗口标题")
    capture = report.get("capture")
    if not isinstance(capture, dict):
        raise ValueError("目标捕获报告缺少 capture 记录")
    attempts = report.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        raise ValueError("目标捕获报告缺少 attempts")
    for attempt in attempts:
        if not isinstance(attempt, dict):
            raise ValueError("目标捕获报告 attempts 包含非对象记录")
        if attempt.get("input_controller_created") is not False:
            raise ValueError("目标捕获 attempt 包含输入控制器行为")
        if attempt.get("keyboard_mouse_input_sent") is not False:
            raise ValueError("目标捕获 attempt 包含键鼠输入行为")
    return report


def _validate_capture(
    report: dict[str, Any],
    report_path: Path,
    *,
    label: str,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    if label not in report["target_labels"]:
        raise ValueError(f"label 不在目标捕获报告 target_labels 中：{label}")

    capture = report["capture"]
    if capture.get("label") != label:
        raise ValueError("目标捕获 capture.label 与导入标签不一致")
    if capture.get("source_kind") != "window_capture":
        raise ValueError("目标捕获 capture.source_kind 必须为 window_capture")
    capture_path = Path(str(capture.get("path") or "")).expanduser().resolve()
    if not capture_path.is_file():
        raise FileNotFoundError(f"目标捕获画面不存在：{capture_path}")
    if capture_path.parent != (report_path.parent / "corpus").resolve():
        raise ValueError("目标捕获画面必须位于报告目录的 corpus 子目录")
    digest = str(capture.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("目标捕获画面 SHA-256 格式错误")
    if _sha256(capture_path) != digest:
        raise ValueError("目标捕获画面 SHA-256 与报告不一致")

    manifest_path = Path(str(capture.get("manifest_path") or "")).expanduser().resolve()
    if manifest_path != (capture_path.parent / capture_real_frame.MANIFEST_NAME).resolve():
        raise ValueError("目标捕获 manifest 路径与画面目录不一致")
    manifest = capture_real_frame.load_manifest(manifest_path)
    matches = [
        item for item in manifest["frames"]
        if _resolve_record_path(str(item.get("path") or ""), manifest_path) == capture_path
    ]
    if len(matches) != 1:
        raise ValueError("目标捕获 manifest 中未找到唯一匹配画面")
    record = matches[0]
    if str(record.get("sha256") or "").lower() != digest:
        raise ValueError("目标捕获 manifest SHA-256 与报告不一致")
    if record.get("label") != label or record.get("source_kind") != "window_capture":
        raise ValueError("目标捕获 manifest 标签或来源类型不一致")
    if record.get("input_controller_created") is not False:
        raise ValueError("目标捕获 manifest 包含输入控制器行为")
    if record.get("keyboard_mouse_input_sent") is not False:
        raise ValueError("目标捕获 manifest 包含键鼠输入行为")

    image = capture_real_frame.read_image(capture_path)
    height, width = image.shape[:2]
    if [width, height] != [int(capture.get("width", -1)), int(capture.get("height", -1))]:
        raise ValueError("目标捕获画面尺寸与报告不一致")
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"截图必须为严格 16:9，实际为 {width}x{height}")

    threshold = float(report.get("min_confidence", -1.0))
    if threshold < 0 or threshold > 1:
        raise ValueError("目标捕获报告 min_confidence 无效")
    matched_attempts = [
        attempt for attempt in report["attempts"]
        if str(attempt.get("sha256") or "").lower() == digest
        and attempt.get("screen_id") == label
        and attempt.get("known") is True
        and float(attempt.get("confidence") or 0.0) >= threshold
        and attempt.get("semantic_match") is True
        and attempt.get("matched_target") == label
        and bool(attempt.get("matched_keywords"))
    ]
    if not matched_attempts:
        raise ValueError("目标捕获报告缺少 known+置信度+语义命中的有效 attempt")
    return capture_path, record, matched_attempts[-1]


def preflight_target_import(
    source_report_path: str | Path,
    *,
    label: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
) -> dict[str, Any]:
    """只读校验目标导入，不写 corpus、JSONL、dataset 或报告。"""
    started = time.perf_counter()
    report_path = Path(source_report_path).expanduser().resolve()
    corpus = Path(corpus_dir).expanduser().resolve()
    jsonl = Path(jsonl_path).expanduser().resolve()
    dataset = Path(dataset_dir).expanduser().resolve()
    out_report = Path(out_report_path).expanduser().resolve()
    errors: list[str] = []
    result: dict[str, Any] = {
        "schema_version": 1,
        "mode": "read_only_import_preflight",
        "label": label,
        "source_report": str(report_path),
        "paths": {
            "corpus": str(corpus),
            "jsonl": str(jsonl),
            "dataset": str(dataset),
            "out_report": str(out_report),
        },
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
    }

    try:
        report = _load_target_report(report_path)
        source_image_path, manifest_record, matched_attempt = _validate_capture(
            report, report_path, label=label,
        )
        result.update({
            "source_image": str(source_image_path),
            "source_sha256": str(manifest_record["sha256"]),
            "capture": {
                "label": manifest_record.get("label"),
                "source_kind": manifest_record.get("source_kind"),
                "width": manifest_record.get("width"),
                "height": manifest_record.get("height"),
            },
            "matched_attempt": {
                "screen_id": matched_attempt.get("screen_id"),
                "confidence": matched_attempt.get("confidence"),
                "matched_keywords": matched_attempt.get("matched_keywords"),
            },
        })
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
        result.update({"passed": False, "errors": errors})
        result["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)
        return result

    publish_paths = [corpus, jsonl, dataset, out_report]
    if len(set(publish_paths)) != len(publish_paths):
        errors.append("ValueError: corpus/jsonl/dataset/out_report 路径必须互不相同")

    def parent_ready(path: Path) -> bool:
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        return parent.is_dir()

    duplicate_capture = False
    would_write_capture = True
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    if corpus.exists() and not corpus.is_dir():
        errors.append(f"ValueError: corpus 路径不是目录：{corpus}")
    elif not parent_ready(corpus):
        errors.append(f"ValueError: corpus 父目录不可用：{corpus.parent}")
    elif manifest_path.exists():
        try:
            manifest = capture_real_frame.load_manifest(manifest_path)
            duplicates = [
                item for item in manifest["frames"]
                if str(item.get("sha256") or "").lower() == str(manifest_record["sha256"]).lower()
            ]
            if duplicates:
                duplicate = duplicates[0]
                existing_path = _resolve_record_path(str(duplicate.get("path") or ""), manifest_path)
                if not existing_path.is_file():
                    errors.append(f"FileNotFoundError: 重复 capture 文件缺失：{existing_path}")
                elif duplicate.get("label") == label and duplicate.get("source_kind") == "window_capture":
                    duplicate_capture = True
                    would_write_capture = False
                else:
                    errors.append("ValueError: corpus 中已有同哈希但标签或来源不同的记录")
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: corpus manifest 校验失败：{exc}")

    dataset_ready = not dataset.exists() or (
        dataset.is_dir() and not any(dataset.iterdir())
    )
    if not dataset_ready:
        errors.append(f"FileExistsError: 输出目录必须不存在或为空: {dataset}")
    elif not parent_ready(dataset):
        errors.append(f"ValueError: dataset 父目录不可用：{dataset.parent}")

    if jsonl.exists() and not jsonl.is_file():
        errors.append(f"ValueError: JSONL 路径不是文件：{jsonl}")
    elif not parent_ready(jsonl):
        errors.append(f"ValueError: JSONL 父目录不可用：{jsonl.parent}")

    if out_report.exists() and not out_report.is_file():
        errors.append(f"ValueError: 导入报告路径不是文件：{out_report}")
    elif not parent_ready(out_report):
        errors.append(f"ValueError: 导入报告父目录不可用：{out_report.parent}")

    result.update({
        "passed": not errors,
        "errors": errors,
        "corpus": {
            "exists": corpus.exists(),
            "manifest_exists": manifest_path.exists(),
            "duplicate_capture": duplicate_capture,
            "would_write_capture": would_write_capture,
        },
        "dataset": {
            "exists": dataset.exists(),
            "ready": dataset_ready,
        },
        "jsonl": {"exists": jsonl.exists()},
        "out_report": {"exists": out_report.exists()},
    })
    result["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return result


def import_target_capture_report(
    source_report_path: str | Path,
    *,
    label: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    note: str = "",
) -> dict[str, Any]:
    started = time.perf_counter()
    report_path = Path(source_report_path).expanduser().resolve()
    if not report_path.is_file():
        raise FileNotFoundError(f"目标捕获报告不存在：{report_path}")
    report = _load_target_report(report_path)
    source_image_path, manifest_record, matched_attempt = _validate_capture(
        report, report_path, label=label,
    )
    corpus = Path(corpus_dir).expanduser().resolve()
    jsonl = Path(jsonl_path).expanduser().resolve()
    dataset = Path(dataset_dir).expanduser().resolve()
    out_report = Path(out_report_path).expanduser().resolve()
    if dataset.exists() and (not dataset.is_dir() or any(dataset.iterdir())):
        raise FileExistsError(f"输出目录必须不存在或为空: {dataset}")

    corpus_existed = corpus.exists()
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    manifest_snapshot = _snapshot_file(manifest_path)
    jsonl_snapshot = _snapshot_file(jsonl)
    dataset_existed = dataset.exists()
    out_report_snapshot = _snapshot_file(out_report)
    capture: dict[str, Any] | None = None

    try:
        source_image = capture_real_frame.read_image(source_image_path)
        source_report_sha256 = _sha256(report_path)
        capture = capture_real_frame.save_capture(
            image=source_image,
            out_dir=corpus,
            label=label,
            note=note or "有界只读目标捕获报告导入",
            source_kind="window_capture",
            source_path=source_image_path,
            backend="capture_real_target",
            window_title=str(report["window"]["title"]),
        )
        if capture.get("label") != label or capture.get("source_kind") != "window_capture":
            raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")

        record = {
            "id": 1,
            "kind": "human",
            "screen_id": label,
            "labels": [label],
            "teacher": "verified_target_capture",
            "confidence": 1.0,
            "ts": time.time(),
            "frame_path": capture["path"],
            "frame_sha256": capture["sha256"],
            "meta": {
                "fixture": False,
                "source_kind": "window_capture",
                "source_path": str(source_image_path),
                "source_sha256": str(manifest_record["sha256"]),
                "source_report": str(report_path),
                "source_report_sha256": source_report_sha256,
                "source_manifest": str(Path(str(report["capture"]["manifest_path"])).resolve()),
                "window_title": str(report["window"]["title"]),
                "target_labels": list(report["target_labels"]),
                "matched_attempt": matched_attempt,
                "note": note or "有界只读目标捕获报告导入",
                "input_controller_created": False,
                "keyboard_mouse_input_sent_to_game": False,
            },
        }
        _atomic_text(jsonl, json.dumps(record, ensure_ascii=False) + "\n")
        imported = import_labels_jsonl([jsonl], dataset, check_dataset=True)
        result = {
            "schema_version": 1,
            "label": label,
            "source_image": str(source_image_path),
            "source_sha256": str(manifest_record["sha256"]),
            "source_report": str(report_path),
            "source_report_sha256": source_report_sha256,
            "matched_attempt": matched_attempt,
            "capture": capture,
            "jsonl": str(jsonl),
            "dataset": imported,
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        _atomic_json(out_report, result)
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


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="导入有界只读目标捕获报告；不连接游戏、不发送输入")
    parser.add_argument("--source-report", required=True, help="capture_real_target.py 的 target_capture_report.json")
    parser.add_argument("--label", required=True, help="必须与报告 capture.label 一致")
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--note", default="")
    parser.add_argument("--preflight-only", action="store_true",
                        help="只读校验并打印 JSON，不写任何发布物")
    args = parser.parse_args(argv)
    try:
        if args.preflight_only:
            result = preflight_target_import(
                args.source_report,
                label=args.label,
                corpus_dir=args.corpus_dir,
                jsonl_path=args.jsonl,
                dataset_dir=args.dataset_dir,
                out_report_path=args.out_report,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["passed"] else 1
        result = import_target_capture_report(
            args.source_report,
            label=args.label,
            corpus_dir=args.corpus_dir,
            jsonl_path=args.jsonl,
            dataset_dir=args.dataset_dir,
            out_report_path=args.out_report,
            note=args.note,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
