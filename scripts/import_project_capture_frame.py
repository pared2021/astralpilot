"""把项目只读捕获的既有真实帧导入语料、JSONL 标注和 UINet 数据集。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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


def _load_capture_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("来源报告必须是 JSON 对象")
    if report.get("capture_only") is not True or report.get("capture_ok") is not True:
        raise ValueError("来源报告必须明确 capture_only=true 且 capture_ok=true")
    if report.get("click_requested") is not False or report.get("click_attempted") is not False:
        raise ValueError("来源报告包含点击请求或点击尝试，拒绝作为只读样本")
    for key in ("input_controller_created", "keyboard_mouse_input_sent", "input_sent_to_game"):
        if key in report and report[key] is not False:
            raise ValueError(f"来源报告包含输入行为：{key}={report[key]}")
    return report


def import_project_capture_frame(
    image_path: str | Path,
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
    image = Path(image_path).expanduser().resolve()
    source_report_path = Path(source_report_path).expanduser().resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    if not image.is_file():
        raise FileNotFoundError(f"画面文件不存在：{image}")
    report = _load_capture_report(source_report_path)
    output = Path(str(report.get("output") or "")).expanduser().resolve()
    if not output or image.parent != output or image.name != "before.png":
        raise ValueError("画面必须与来源报告 output/before.png 完全匹配")
    source_image = capture_real_frame.read_image(image)
    height, width = source_image.shape[:2]
    if [width, height] != [int(report.get("width", -1)), int(report.get("height", -1))]:
        raise ValueError(f"画面尺寸与来源报告不一致：实际 {width}x{height}")
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"截图必须为严格 16:9，实际为 {width}x{height}")

    source_sha256 = _sha256(image)
    source_report_sha256 = _sha256(source_report_path)
    capture = capture_real_frame.save_capture(
        image=source_image,
        out_dir=corpus_dir,
        label=label,
        note=note or "项目 capture-only 既有真实帧导入",
        source_kind="window_capture",
        source_path=image,
        backend=str(report.get("backend") or "project_capture_only"),
        window_title=str(report.get("window_title") or ""),
    )
    if capture.get("label") != label or capture.get("source_kind") != "window_capture":
        raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")

    record = {
        "id": 1,
        "kind": "human",
        "screen_id": label,
        "labels": [label],
        "teacher": "verified_project_capture",
        "confidence": 1.0,
        "ts": time.time(),
        "frame_path": capture["path"],
        "frame_sha256": capture["sha256"],
        "meta": {
            "fixture": False,
            "source_kind": "window_capture",
            "source_path": str(image),
            "source_sha256": source_sha256,
            "source_report": str(source_report_path),
            "source_report_sha256": source_report_sha256,
            "capture_report": report,
            "note": note or "项目 capture-only 既有真实帧导入",
            "input_controller_created": False,
            "keyboard_mouse_input_sent_to_game": False,
        },
    }
    jsonl = Path(jsonl_path).expanduser().resolve()
    _atomic_text(jsonl, json.dumps(record, ensure_ascii=False) + "\n")
    imported = import_labels_jsonl([jsonl], dataset_dir, check_dataset=True)
    result = {
        "schema_version": 1,
        "label": label,
        "source_image": str(image),
        "source_sha256": source_sha256,
        "source_report": str(source_report_path),
        "source_report_sha256": source_report_sha256,
        "capture": capture,
        "jsonl": str(jsonl),
        "dataset": imported,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    _atomic_json(Path(out_report_path).expanduser().resolve(), result)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="导入项目 capture-only 真实帧；不连接游戏、不发送输入")
    parser.add_argument("--image", required=True, help="来源报告 output/before.png")
    parser.add_argument("--source-report", required=True, help="verify_real_mode.py 生成的 report.json")
    parser.add_argument("--label", required=True, help="语料标签，例如 world/map/login")
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    try:
        result = import_project_capture_frame(
            args.image,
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
