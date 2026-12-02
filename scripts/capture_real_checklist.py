"""按清单逐画面确认并只读批量采集完整游戏截图。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts import capture_real_frame  # noqa: E402

DEFAULT_CHECKLIST = "assets/real_capture_checklist.example.json"


def load_checklist(path: str | Path) -> list[dict[str, str]]:
    source = Path(path)
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError(f"清单格式不受支持：{source}")
    screens = data.get("screens")
    if not isinstance(screens, list) or not screens:
        raise ValueError("清单 screens 必须为非空列表")
    labels: set[str] = set()
    result: list[dict[str, str]] = []
    for index, item in enumerate(screens):
        if not isinstance(item, dict):
            raise ValueError(f"清单第 {index + 1} 项必须是对象")
        label = str(item.get("label", ""))
        note = str(item.get("note", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
            raise ValueError(f"清单 label 非法：{label!r}")
        if label in labels:
            raise ValueError(f"清单 label 重复：{label}")
        labels.add(label)
        result.append({"label": label, "note": note})
    return result


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def run_checklist(
    checklist_path: str | Path,
    out_dir: str | Path,
    image_dir: str | Path | None = None,
    backend: str = "auto",
    background: bool = False,
    capture_fn: Callable[..., dict[str, Any]] | None = None,
    prompt_fn: Callable[[str], str] = input,
) -> dict[str, Any]:
    screens = load_checklist(checklist_path)
    directory = Path(out_dir).resolve()
    results: list[dict[str, Any]] = []
    for screen in screens:
        label = screen["label"]
        note = screen["note"]
        try:
            if image_dir is not None:
                source = Path(image_dir) / f"{label}.png"
                capture = capture_real_frame.save_capture(
                    image=capture_real_frame.read_image(source),
                    out_dir=directory,
                    label=label,
                    note=note,
                    source_kind="fixture",
                    source_path=source,
                )
            else:
                prompt_fn(f"请手动切换到「{note or label}」，按 Enter 采集；本程序不会操作游戏。")
                if capture_fn is None:
                    capture = capture_real_frame.capture_window(
                        out_dir=directory,
                        label=label,
                        note=note,
                        backend=backend,
                        background=background,
                    )
                else:
                    capture = capture_fn(
                        out_dir=directory,
                        label=label,
                        note=note,
                        backend=backend,
                        background=background,
                    )
            results.append({
                "label": label,
                "note": note,
                "status": "duplicate" if capture.get("duplicate") else "captured",
                "path": capture.get("path", ""),
                "sha256": capture.get("sha256", ""),
                "source_kind": capture.get("source_kind", ""),
            })
        except Exception as exc:  # noqa: BLE001 - 单项失败不应丢弃其他已采集画面
            results.append({
                "label": label,
                "note": note,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
            })
    captured = sum(item["status"] == "captured" for item in results)
    duplicates = sum(item["status"] == "duplicate" for item in results)
    errors = sum(item["status"] == "error" for item in results)
    return {
        "schema_version": 1,
        "checklist_path": str(Path(checklist_path).resolve()),
        "out_dir": str(directory),
        "image_dir": str(Path(image_dir).resolve()) if image_dir else "",
        "total": len(screens),
        "captured": captured,
        "duplicates": duplicates,
        "errors": errors,
        "results": results,
        "game_window_connected": any(item.get("source_kind") == "window_capture" for item in results),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="按清单只读批量采集游戏画面；不发送键鼠输入")
    parser.add_argument("--checklist", default=DEFAULT_CHECKLIST)
    parser.add_argument("--out-dir", default="data/real_frames/checklist")
    parser.add_argument("--image-dir", help="离线夹具目录，文件名为 <label>.png；不连接游戏")
    parser.add_argument("--backend", choices=("auto", "mss", "printwindow"), default="auto")
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args(argv)
    if args.image_dir and args.background:
        parser.error("--image-dir 不能与 --background 同时使用")
    try:
        report = run_checklist(
            checklist_path=resolve(args.checklist),
            out_dir=resolve(args.out_dir),
            image_dir=resolve(args.image_dir) if args.image_dir else None,
            backend=args.backend,
            background=args.background,
        )
        report_path = Path(report["out_dir"]) / "checklist_report.json"
        write_report(report_path, report)
        report["report_path"] = str(report_path)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report["errors"] else 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
