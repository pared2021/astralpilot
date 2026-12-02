"""有界只读观察真实任务进度；不创建输入控制器、不发送键鼠输入。"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.gui.workers import OFFLINE_TASK_IDS, OfflinePerceptionWorker  # noqa: E402
from astralpilot.perception.task_menu import classify_task_menu  # noqa: E402
from scripts import capture_real_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402

Perceiver = Callable[[Config, Path, str], dict[str, Any]]


def _perceive_image(
    cfg: Config,
    image_path: Path,
    task_id: str,
    shared_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    worker = OfflinePerceptionWorker(
        cfg, str(image_path), task_id, shared_state=shared_state,
    )
    worker.done.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    if errors:
        raise RuntimeError(errors[0])
    if len(results) != 1 or not isinstance(results[0], dict):
        raise RuntimeError(f"感知 worker 返回数量异常：{len(results)}")
    return results[0]


def _build_perceiver(
    perceiver: Perceiver | None,
    reuse_engine: bool,
) -> Perceiver:
    if perceiver is not None or not reuse_engine:
        return perceiver or _perceive_image
    shared_state: dict[str, Any] = {}

    def perceive(cfg: Config, image_path: Path, task_id: str) -> dict[str, Any]:
        return _perceive_image(cfg, image_path, task_id, shared_state)

    return perceive


def _empty_aggregate(task_id: str) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "screen_id": "",
        "known": False,
        "progress": {},
        "complete": False,
        "subgoals": [],
        "required_completed": 0,
        "required_total": 0,
    }


def _finalize_aggregate(aggregate: dict[str, Any]) -> None:
    required = [item for item in aggregate["subgoals"] if not item.get("optional")]
    aggregate["required_total"] = len(required)
    aggregate["required_completed"] = sum(bool(item.get("done")) for item in required)
    if required and aggregate["required_completed"] == len(required):
        aggregate["complete"] = True


def _merge_snapshot(aggregate: dict[str, Any], snapshot: dict[str, Any]) -> None:
    if snapshot.get("task_id") != aggregate["task_id"]:
        raise ValueError("任务快照 task_id 与观察器不一致")
    aggregate["screen_id"] = str(snapshot.get("screen_id") or "")
    aggregate["known"] = bool(snapshot.get("known"))

    for key, value in (snapshot.get("progress") or {}).items():
        previous = aggregate["progress"].get(key)
        if isinstance(previous, bool) and isinstance(value, bool):
            aggregate["progress"][key] = previous or value
        elif (
            isinstance(previous, (int, float))
            and not isinstance(previous, bool)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        ):
            aggregate["progress"][key] = max(previous, value)
        else:
            aggregate["progress"][key] = value

    incoming = snapshot.get("subgoals")
    if not isinstance(incoming, list):
        raise ValueError("任务快照缺少 subgoals")
    while len(aggregate["subgoals"]) < len(incoming):
        aggregate["subgoals"].append({
            "index": len(aggregate["subgoals"]),
            "name": "",
            "screen_id": None,
            "done": False,
            "optional": False,
            "needs_ocr": False,
        })
    for index, item in enumerate(incoming):
        if not isinstance(item, dict):
            raise ValueError("任务快照 subgoal 格式错误")
        current = aggregate["subgoals"][index]
        current["done"] = bool(current.get("done")) or bool(item.get("done"))
        current["name"] = str(item.get("name") or current.get("name") or "")
        current["screen_id"] = item.get("screen_id")
        current["optional"] = bool(item.get("optional"))
        current["needs_ocr"] = bool(item.get("needs_ocr"))

    if snapshot.get("complete") is True:
        aggregate["complete"] = True
    _finalize_aggregate(aggregate)


def _task_suggestion(
    result: dict[str, Any],
    aggregate: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if result.get("known") is not True:
        return None
    if result.get("screen_id") == "light_cone_detail":
        return {
            "kind": "return_to_task",
            "message": "当前为光锥详情，请手动返回手机或背包后继续任务。",
            "input_sent": False,
        }
    snapshot = aggregate if isinstance(aggregate, dict) else result.get("task_snapshot")
    if not isinstance(snapshot, dict):
        return None
    task_id = snapshot.get("task_id")
    if task_id not in ("daily", "main_story"):
        return None
    if snapshot.get("complete") is True:
        return None
    suggestions = {
        "回到主界面": ("return_to_main_menu", "请手动返回游戏主界面后继续观察。"),
        "打开签到": ("open_sign_in", "请手动打开签到界面后继续观察。"),
        "完成签到": ("complete_sign_in", "请手动完成签到后继续观察。"),
        "打开邮件": ("open_mail", "请手动打开邮件界面后继续观察。"),
        "领取邮件": ("claim_mail", "请手动领取邮件后继续观察。"),
        "打开派遣": ("open_assignment", "请手动打开派遣界面后继续观察。"),
        "派遣领取与重派": (
            "complete_assignment",
            "请手动完成派遣领取与重派后继续观察。",
        ),
        "打开每日实训": (
            "open_daily_training",
            "请手动打开每日实训后继续观察。",
        ),
        "完成实训条目": (
            "complete_training",
            "请手动完成实训条目并确认活跃度后继续观察。",
        ),
        "领取实训奖励": (
            "claim_training_reward",
            "请手动领取实训奖励后继续观察。",
        ),
    }
    for item in snapshot.get("subgoals") or []:
        if not isinstance(item, dict) or item.get("optional") or item.get("done"):
            continue
        name = str(item.get("name") or "")
        if task_id == "main_story":
            if name == "回到大世界":
                suggestion = ("enter_world", "请手动进入大世界后继续观察。")
            elif name.startswith("推进第") and name.endswith("章") and name[3:-1].isdigit():
                chapter = name[3:-1]
                suggestion = (
                    "advance_story_chapter",
                    f"请手动推进第{chapter}章后继续观察。",
                )
            else:
                return None
        else:
            suggestion = suggestions.get(name)
            if suggestion is None:
                return None
        return {
            "kind": suggestion[0],
            "message": suggestion[1],
            "input_sent": False,
        }
    return None


def _task_menu_category(result: dict[str, Any]) -> dict[str, Any] | None:
    if result.get("screen_id") != "task_menu" or result.get("known") is not True:
        return None
    title_ocr = []
    for item in result.get("ocr", []):
        if not isinstance(item, dict):
            continue
        rect = item.get("rect")
        if not isinstance(rect, (list, tuple)) or len(rect) < 4:
            continue
        x, y, w, h = (float(value) for value in rect[:4])
        center_x, center_y = x + w / 2, y + h / 2
        if 20 <= center_x <= 720 and 20 <= center_y <= 140:
            title_ocr.append(item)
    return classify_task_menu({
        "templates": result.get("templates", []),
        "ocr": title_ocr,
    })


def _frame_diagnostics(result: dict[str, Any]) -> dict[str, Any]:
    nn = result.get("nn") if isinstance(result.get("nn"), dict) else {}
    labels = nn.get("labels") if isinstance(nn.get("labels"), dict) else {}
    top_labels = sorted(
        ((str(key), value) for key, value in labels.items()),
        key=lambda item: -float(item[1]),
    )[:5]
    ocr = result.get("ocr") if isinstance(result.get("ocr"), list) else []
    decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
    return {
        "primary": result.get("primary"),
        "reason": result.get("reason"),
        "sources": result.get("sources"),
        "nn_top_labels": [
            {"label": label, "score": score} for label, score in top_labels
        ],
        "nn_ood_score": nn.get("ood_score"),
        "ocr": [
            {"text": item.get("text"), "score": item.get("score")}
            for item in ocr[:12] if isinstance(item, dict)
        ],
        "decision_subgoal": decision.get("subgoal"),
        "decision_reason": decision.get("reason"),
        "decision_source": decision.get("source"),
        "decision_dry_run": decision.get("dry_run"),
        "decision_input_sent": decision.get("input_sent"),
        "elapsed_ms": result.get("elapsed_ms"),
    }


def _append_timeline(
    report: dict[str, Any], previous: dict[str, Any],
) -> None:
    frame = report["frames"][-1]
    current = frame["task_snapshot"]
    attempt = frame["attempt"]
    previous_frames = report["frames"][:-1]
    previous_screen = previous_frames[-1]["task_snapshot"] if previous_frames else {}
    screen_changed = (
        not previous_frames
        or current.get("screen_id") != previous_screen.get("screen_id")
        or current.get("known") != previous_screen.get("known")
    )
    if screen_changed:
        report["timeline"].append({
            "attempt": attempt,
            "kind": "screen_observed" if not previous_frames else "screen_changed",
            "from_screen_id": previous_screen.get("screen_id"),
            "from_known": previous_screen.get("known"),
            "to_screen_id": current.get("screen_id"),
            "to_known": current.get("known"),
            "confidence": frame.get("confidence"),
        })
    if previous_frames and previous_frames[-1].get("sha256") == frame.get("sha256"):
        report["timeline"].append({
            "attempt": attempt,
            "kind": "duplicate_frame",
            "sha256": frame.get("sha256"),
        })

    current_suggestion = frame.get("suggestion")
    previous_suggestion = (
        previous_frames[-1].get("suggestion") if previous_frames else None
    )
    if current_suggestion != previous_suggestion:
        if current_suggestion is None:
            kind = "suggestion_cleared"
        elif previous_suggestion is None:
            kind = "suggestion_raised"
        else:
            kind = "suggestion_changed"
        report["timeline"].append({
            "attempt": attempt,
            "kind": kind,
            "from_kind": (
                previous_suggestion.get("kind")
                if isinstance(previous_suggestion, dict) else None
            ),
            "to_kind": (
                current_suggestion.get("kind")
                if isinstance(current_suggestion, dict) else None
            ),
            "message": (
                current_suggestion.get("message")
                if isinstance(current_suggestion, dict)
                else previous_suggestion.get("message")
                if isinstance(previous_suggestion, dict) else None
            ),
            "input_sent": False,
        })

    current_category = frame.get("task_menu_category")
    previous_category = (
        previous_frames[-1].get("task_menu_category") if previous_frames else None
    )
    if current_category != previous_category:
        if current_category is None:
            kind = "task_menu_category_cleared"
        elif previous_category is None:
            kind = "task_menu_category_observed"
        else:
            kind = "task_menu_category_changed"
        report["timeline"].append({
            "attempt": attempt,
            "kind": kind,
            "from_category": (
                previous_category.get("category")
                if isinstance(previous_category, dict) else None
            ),
            "to_category": (
                current_category.get("category")
                if isinstance(current_category, dict) else None
            ),
            "cn_name": (
                current_category.get("cn_name")
                if isinstance(current_category, dict) else None
            ),
            "confidence": (
                current_category.get("confidence")
                if isinstance(current_category, dict) else None
            ),
            "source": (
                current_category.get("source")
                if isinstance(current_category, dict) else None
            ),
            "input_sent": False,
        })

    previous_frame = previous_frames[-1]["task_snapshot"] if previous_frames else {}
    previous_progress = previous_frame.get("progress") or {}
    for key, value in (current.get("progress") or {}).items():
        old = previous_progress.get(key)
        if key not in previous_progress or type(old) is not type(value) or old != value:
            report["timeline"].append({
                "attempt": attempt,
                "kind": "progress_changed",
                "key": key,
                "from": old,
                "to": value,
                "aggregate_value": (report["aggregate"].get("progress") or {}).get(key),
            })

    previous_subgoals = previous.get("subgoals") or []
    for index, item in enumerate(current.get("subgoals") or []):
        was_done = (
            bool(previous_subgoals[index].get("done"))
            if index < len(previous_subgoals) else False
        )
        if item.get("done") and not was_done:
            report["timeline"].append({
                "attempt": attempt,
                "kind": "subgoal_completed",
                "index": index,
                "name": item.get("name"),
            })


def _base_report(
    out_dir: Path,
    *,
    task_id: str,
    capture_source: str,
    max_attempts: int,
    interval_seconds: float,
    reuse_engine: bool,
) -> tuple[Path, dict[str, Any]]:
    directory = out_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "task_observation_report.json"
    report: dict[str, Any] = {
        "schema_version": 1,
        "mode": "read_only_task_observer",
        "task_id": task_id,
        "capture_source": capture_source,
        "max_attempts": max_attempts,
        "interval_seconds": interval_seconds,
        "reuse_engine": reuse_engine,
        "frames": [],
        "timeline": [],
        "aggregate": _empty_aggregate(task_id),
        "complete": False,
        "stop_reason": "",
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "report_path": str(report_path),
    }
    return report_path, report


def _process_frame(
    *,
    source_path: Path,
    frame_path: Path,
    cfg: Config,
    task_id: str,
    aggregate: dict[str, Any],
    report: dict[str, Any],
    perceiver: Perceiver,
) -> None:
    data = source_path.read_bytes()
    frame_path.parent.mkdir(parents=True, exist_ok=True)
    frame_path.write_bytes(data)
    result = perceiver(cfg, source_path, task_id)
    snapshot = result.get("task_snapshot")
    if not isinstance(snapshot, dict):
        raise RuntimeError("感知结果缺少 task_snapshot")
    previous = copy.deepcopy(aggregate)
    _merge_snapshot(aggregate, snapshot)
    suggestion = _task_suggestion(result, aggregate)
    category = _task_menu_category(result)
    diagnostics = _frame_diagnostics(result)
    diagnostics["suggestion"] = suggestion
    report["frames"].append({
        "attempt": len(report["frames"]) + 1,
        "source_path": str(source_path.resolve()),
        "path": str(frame_path.resolve()),
        "sha256": hashlib.sha256(data).hexdigest(),
        "screen_id": result.get("screen_id"),
        "known": result.get("known"),
        "confidence": result.get("confidence"),
        "nn": result.get("nn"),
        "suggestion": suggestion,
        "task_menu_category": category,
        "diagnostics": diagnostics,
        "task_snapshot": snapshot,
        "wall_ms": result.get("wall_ms"),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    })
    report.setdefault("timeline", [])
    _append_timeline(report, previous)
    report["aggregate"] = aggregate
    report["complete"] = bool(aggregate["complete"])
    write_report(Path(report["report_path"]), report)


def _wait(interval_seconds: float, stop_event: Any | None) -> bool:
    if interval_seconds <= 0:
        return bool(stop_event is not None and stop_event.is_set())
    if stop_event is not None:
        return bool(stop_event.wait(interval_seconds))
    time.sleep(interval_seconds)
    return False


def observe_fixture_frames(
    image_paths: Sequence[str | Path],
    out_dir: str | Path,
    cfg: Config,
    *,
    task_id: str = "daily",
    max_attempts: int = 20,
    interval_seconds: float = 0.0,
    stop_event: Any | None = None,
    perceiver: Perceiver | None = None,
    reuse_engine: bool = False,
) -> tuple[dict[str, Any], int]:
    if task_id not in OFFLINE_TASK_IDS:
        raise ValueError(f"不支持的 task_id：{task_id}")
    if max_attempts < 1:
        raise ValueError("max_attempts 必须为正整数")
    if interval_seconds < 0:
        raise ValueError("interval_seconds 不能为负数")
    paths = [Path(item).expanduser().resolve() for item in image_paths]
    if not paths:
        raise ValueError("至少需要一张观察帧")
    report_path, report = _base_report(
        Path(out_dir), task_id=task_id, capture_source="fixture_sequence",
        max_attempts=max_attempts, interval_seconds=interval_seconds,
        reuse_engine=reuse_engine,
    )
    perceive = _build_perceiver(perceiver, reuse_engine)
    try:
        for index, source_path in enumerate(paths[:max_attempts], start=1):
            if stop_event is not None and stop_event.is_set():
                report["stop_reason"] = "cancelled"
                break
            if not source_path.is_file():
                raise FileNotFoundError(f"观察帧不存在：{source_path}")
            frame_path = Path(report_path).parent / "frames" / f"frame_{index:03d}.png"
            _process_frame(
                source_path=source_path,
                frame_path=frame_path,
                cfg=cfg,
                task_id=task_id,
                aggregate=report["aggregate"],
                report=report,
                perceiver=perceive,
            )
            if report["complete"]:
                report["stop_reason"] = "completed"
                break
            if index < min(len(paths), max_attempts) and _wait(interval_seconds, stop_event):
                report["stop_reason"] = "cancelled"
                break
        else:
            report["stop_reason"] = "attempt_limit"
        if not report["stop_reason"]:
            report["stop_reason"] = "attempt_limit"
        write_report(report_path, report)
        return report, 0 if report["complete"] else 1
    except Exception as exc:
        report.update({
            "stop_reason": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
        })
        write_report(report_path, report)
        return report, 1


def observe_real_task(
    out_dir: str | Path,
    cfg: Config,
    *,
    task_id: str = "daily",
    max_attempts: int = 20,
    interval_seconds: float = 1.0,
    background: bool = True,
    stop_event: Any | None = None,
    perceiver: Perceiver | None = None,
    reuse_engine: bool = False,
) -> tuple[dict[str, Any], int]:
    if task_id not in OFFLINE_TASK_IDS:
        raise ValueError(f"不支持的 task_id：{task_id}")
    if max_attempts < 1:
        raise ValueError("max_attempts 必须为正整数")
    if interval_seconds < 0:
        raise ValueError("interval_seconds 不能为负数")

    from astralpilot.capture.window import WindowCapture

    report_path, report = _base_report(
        Path(out_dir), task_id=task_id, capture_source="real_window",
        max_attempts=max_attempts, interval_seconds=interval_seconds,
        reuse_engine=reuse_engine,
    )
    report["real_game_connected"] = False
    perceive = _build_perceiver(perceiver, reuse_engine)
    capture = WindowCapture(backend="auto", background=background)
    try:
        capture.open()
        report["real_game_connected"] = True
        report["window"] = {
            "title": str(getattr(capture.window, "title", "") or ""),
            "class_name": str(getattr(capture.window, "class_name", "") or ""),
            "client_size": list(getattr(capture.window, "client_size", ()) or ()),
            "hwnd": int(getattr(capture.window, "hwnd", 0) or 0),
        }
        for index in range(1, max_attempts + 1):
            if stop_event is not None and stop_event.is_set():
                report["stop_reason"] = "cancelled"
                break
            image = capture.grab()
            png, _, _ = capture_real_frame.encode_frame(image)
            source_path = Path(report_path).parent / "raw" / f"frame_{index:03d}.png"
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_bytes(png)
            frame_path = Path(report_path).parent / "frames" / f"frame_{index:03d}.png"
            _process_frame(
                source_path=source_path,
                frame_path=frame_path,
                cfg=cfg,
                task_id=task_id,
                aggregate=report["aggregate"],
                report=report,
                perceiver=perceive,
            )
            if report["complete"]:
                report["stop_reason"] = "completed"
                break
            if index < max_attempts and _wait(interval_seconds, stop_event):
                report["stop_reason"] = "cancelled"
                break
        else:
            report["stop_reason"] = "attempt_limit"
        if not report["stop_reason"]:
            report["stop_reason"] = "attempt_limit"
        write_report(report_path, report)
        return report, 0 if report["complete"] else 1
    except Exception as exc:
        report.update({
            "stop_reason": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
        })
        write_report(report_path, report)
        return report, 1
    finally:
        capture.close()


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="有界只读观察任务进度；不发送键鼠输入")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--task", choices=OFFLINE_TASK_IDS, default="daily")
    parser.add_argument("--fixture-dir", default="", help="按文件名排序读取 PNG，不连接游戏")
    parser.add_argument("--max-attempts", type=int, default=20)
    parser.add_argument("--interval-seconds", type=float, default=1.0)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--foreground", dest="background", action="store_false")
    parser.add_argument("--reuse-engine", action="store_true", help="跨帧复用资产、模板、OCR 和 NN")
    parser.add_argument("--cancel-after", type=float, default=0.0)
    parser.set_defaults(background=True)
    args = parser.parse_args(argv)

    cfg = Config.load()
    stop_event = threading.Event() if args.cancel_after > 0 else None
    timer = None
    if stop_event is not None:
        timer = threading.Timer(args.cancel_after, stop_event.set)
        timer.daemon = True
        timer.start()
    try:
        if args.fixture_dir:
            directory = Path(args.fixture_dir).resolve()
            paths = sorted(directory.glob("*.png"))
            report, exit_code = observe_fixture_frames(
                paths,
                args.out_dir,
                cfg,
                task_id=args.task,
                max_attempts=args.max_attempts,
                interval_seconds=args.interval_seconds,
                stop_event=stop_event,
                reuse_engine=args.reuse_engine,
            )
        else:
            report, exit_code = observe_real_task(
                args.out_dir,
                cfg,
                task_id=args.task,
                max_attempts=args.max_attempts,
                interval_seconds=args.interval_seconds,
                background=args.background,
                stop_event=stop_event,
                reuse_engine=args.reuse_engine,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return exit_code
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        if timer is not None:
            timer.cancel()


if __name__ == "__main__":
    raise SystemExit(main())
