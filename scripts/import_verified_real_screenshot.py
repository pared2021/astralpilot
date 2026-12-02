"""校验 computer-use 报告中的真实截图，必要时归一化到 1920x1080 后导入语料。"""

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

import cv2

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


def _select_screenshot(report: dict[str, Any], image: Path, index: int) -> dict[str, Any]:
    if report.get("real_game_connected") is not True:
        raise ValueError("来源报告必须明确 real_game_connected=true")
    screenshots = report.get("screenshots")
    if not isinstance(screenshots, list) or not screenshots:
        raise ValueError("来源报告缺少 screenshots 列表")
    if index < 0 or index >= len(screenshots):
        raise IndexError(f"screenshot-index 超出范围：{index}/{len(screenshots)}")
    item = screenshots[index]
    if not isinstance(item, dict):
        raise ValueError("截图记录必须是对象")
    recorded = Path(str(item.get("path") or "")).expanduser().resolve()
    if recorded != image:
        raise ValueError(f"截图路径与报告不一致：{recorded} != {image}")
    expected_hash = str(item.get("sha256") or "").lower()
    if len(expected_hash) != 64 or any(ch not in "0123456789abcdef" for ch in expected_hash):
        raise ValueError("截图 SHA-256 格式错误")
    actual_hash = _sha256(image)
    if actual_hash != expected_hash:
        raise ValueError(f"截图 SHA-256 不匹配：expected={expected_hash} actual={actual_hash}")
    if int(item.get("bytes", -1)) != image.stat().st_size:
        raise ValueError("截图字节数与来源报告不一致")
    return item


def import_verified_real_screenshot(
    image_path: str | Path,
    source_report_path: str | Path,
    *,
    label: str,
    screenshot_index: int,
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
        raise FileNotFoundError(f"截图文件不存在：{image}")
    report = json.loads(source_report_path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("来源报告必须是 JSON 对象")
    screenshot = _select_screenshot(report, image, screenshot_index)
    source_image = capture_real_frame.read_image(image)
    source_height, source_width = source_image.shape[:2]
    if [source_width, source_height] != [int(screenshot.get("width", -1)), int(screenshot.get("height", -1))]:
        raise ValueError("截图尺寸与来源报告不一致")

    target_width, target_height = 1920, 1080
    if (source_width, source_height) == (target_width, target_height):
        normalized = source_image
        transform = {"type": "none", "from": [source_width, source_height],
                     "to": [target_width, target_height]}
    else:
        normalized = cv2.resize(source_image, (target_width, target_height), interpolation=cv2.INTER_LANCZOS4)
        transform = {"type": "resize", "from": [source_width, source_height],
                     "to": [target_width, target_height], "interpolation": "lanczos4"}

    source_sha256 = _sha256(image)
    source_report_sha256 = _sha256(source_report_path)
    capture = capture_real_frame.save_capture(
        image=normalized,
        out_dir=corpus_dir,
        label=label,
        note=note or "已验证真实截图归一化后导入",
        source_kind="offline_image",
        source_path=image,
        backend="verified_screenshot_import",
        window_title=str((report.get("window") or {}).get("title") or ""),
    )
    if capture.get("label") != label or capture.get("source_kind") != "offline_image":
        raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")

    record = {
        "id": screenshot_index + 1,
        "kind": "human",
        "screen_id": label,
        "labels": [label],
        "teacher": "verified_real_screenshot",
        "confidence": 1.0,
        "ts": time.time(),
        "frame_path": capture["path"],
        "frame_sha256": capture["sha256"],
        "meta": {
            "fixture": False,
            "source_kind": "offline_image",
            "source_path": str(image),
            "source_sha256": source_sha256,
            "source_report": str(source_report_path),
            "source_report_sha256": source_report_sha256,
            "screenshot_index": screenshot_index,
            "transform": transform,
            "note": note or "已验证真实截图归一化后导入",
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
        "screenshot_index": screenshot_index,
        "transform": transform,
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
    parser = argparse.ArgumentParser(description="导入已验证真实截图；不连接游戏、不发送输入")
    parser.add_argument("--image", required=True)
    parser.add_argument("--source-report", required=True)
    parser.add_argument("--screenshot-index", type=int, default=0)
    parser.add_argument("--label", required=True)
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    try:
        result = import_verified_real_screenshot(
            args.image,
            args.source_report,
            label=args.label,
            screenshot_index=args.screenshot_index,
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
