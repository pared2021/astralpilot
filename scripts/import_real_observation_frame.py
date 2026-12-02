"""把只读任务观察报告中的真实帧导入语料、JSONL 和 UINet 数据集。"""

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


def _load_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("观察报告必须是 JSON 对象")
    if report.get("mode") != "read_only_task_observer":
        raise ValueError("只接受 read_only_task_observer 报告")
    if report.get("capture_source") != "real_window" or report.get("real_game_connected") is not True:
        raise ValueError("观察帧必须来自已连接的真实窗口")
    for key in ("input_controller_created", "keyboard_mouse_input_sent"):
        if report.get(key) is not False:
            raise ValueError(f"观察报告包含输入行为或缺少安全证据：{key}")
    return report


def import_observation_frame(
    report_path: str | Path,
    *,
    attempt: int,
    label: str,
    corpus_dir: str | Path,
    jsonl_path: str | Path,
    dataset_dir: str | Path,
    out_report_path: str | Path,
    note: str = "",
) -> dict[str, Any]:
    started = time.perf_counter()
    if attempt < 1:
        raise ValueError("attempt 必须为正整数")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    report_path = Path(report_path).expanduser().resolve()
    report = _load_report(report_path)
    frames = report.get("frames")
    if not isinstance(frames, list) or attempt > len(frames):
        raise ValueError(f"观察报告没有第 {attempt} 帧")
    frame = frames[attempt - 1]
    if not isinstance(frame, dict):
        raise ValueError("观察帧格式错误")
    if frame.get("known") is not True:
        raise ValueError("只导入 known=true 的观察帧")
    if frame.get("screen_id") != label:
        raise ValueError(f"标签不一致：请求 {label}，观察为 {frame.get('screen_id')}")
    for key in ("input_controller_created", "keyboard_mouse_input_sent"):
        if key in frame and frame[key] is not False:
            raise ValueError(f"观察帧包含输入行为：{key}={frame[key]}")

    image = Path(str(frame.get("path") or "")).expanduser().resolve()
    if not image.is_file():
        raise FileNotFoundError(f"观察帧不存在：{image}")
    expected_sha = str(frame.get("sha256") or "")
    if not expected_sha or _sha256(image) != expected_sha:
        raise ValueError("观察帧 SHA-256 与报告不一致")
    source_image = capture_real_frame.read_image(image)
    height, width = source_image.shape[:2]
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"观察帧必须为严格 16:9，实际为 {width}x{height}")

    source_report_sha256 = _sha256(report_path)
    capture = capture_real_frame.save_capture(
        image=source_image,
        out_dir=corpus_dir,
        label=label,
        note=note or "只读任务观察真实帧导入",
        source_kind="window_capture",
        source_path=image,
        backend="read_only_task_observer",
        window_title=str((report.get("window") or {}).get("title", "")),
    )
    if capture.get("label") != label or capture.get("source_kind") != "window_capture":
        raise ValueError("语料 manifest 中已有同哈希但标签或来源不同的记录")

    record = {
        "id": 1,
        "kind": "human",
        "screen_id": label,
        "labels": [label],
        "teacher": "verified_read_only_observation",
        "confidence": 1.0,
        "ts": time.time(),
        "frame_path": capture["path"],
        "frame_sha256": capture["sha256"],
        "meta": {
            "fixture": False,
            "source_kind": "window_capture",
            "source_path": str(image),
            "source_sha256": expected_sha,
            "source_report": str(report_path),
            "source_report_sha256": source_report_sha256,
            "observation_attempt": attempt,
            "observation_confidence": frame.get("confidence"),
            "note": note or "只读任务观察真实帧导入",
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
        "attempt": attempt,
        "source_report": str(report_path),
        "source_report_sha256": source_report_sha256,
        "source_image": str(image),
        "source_sha256": expected_sha,
        "capture": capture,
        "jsonl": str(jsonl),
        "dataset": imported,
        "coverage_scope": "extended_real_corpus",
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    write_report(Path(out_report_path).expanduser().resolve(), result)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="导入只读任务观察真实帧；不连接游戏、不发送输入")
    parser.add_argument("--report", required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--corpus-dir", required=True)
    parser.add_argument("--jsonl", required=True)
    parser.add_argument("--dataset-dir", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    try:
        result = import_observation_frame(
            args.report,
            attempt=args.attempt,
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
