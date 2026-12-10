"""有界只读捕获指定真实界面；不创建输入控制器，不发送键鼠输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.capture.window import WindowCapture  # noqa: E402
from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.exceptions import GameWindowNotFoundError  # noqa: E402
from astralpilot.gui.workers import OfflinePerceptionWorker  # noqa: E402
from scripts import capture_real_frame  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


GUIDE_PAGE_TITLE = "星际和平指南"
GUIDE_PAGE_PRIMARY_TERMS = ("每日实训", "活跃度", "领取奖励")
GUIDE_PAGE_MIN_OCR_SCORE = 0.90

TARGET_KEYWORD_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "login": (("开始游戏",), ("登录",), ("星穹铁道", "登录")),
    "main_menu": (("开始探索",), ("副本挑战",), ("进行中：",), ("手机", "地图")),
    "daily_training": (("每日实训",), ("星际和平指南",), ("实训", "活跃度")),
    "daily_reward": (("实训奖励", "确认"), ("获得", "确认")),
    "mail": (
        ("邮件", "一键领取"),
        ("邮件", "全部领取"),
        ("邮件", "已领取"),
        ("邮件", "帕姆"),
        ("邮件", "系统"),
    ),
    "sign_in": (("每日签到",), ("签到", "已签到")),
    "guide_page": tuple((GUIDE_PAGE_TITLE, term) for term in GUIDE_PAGE_PRIMARY_TERMS),
}


def _normalized_text(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _guide_page_semantic_match(ocr_items: Any) -> tuple[bool, list[str], list[str]]:
    items = [
        item for item in (ocr_items if isinstance(ocr_items, list) else [])
        if isinstance(item, dict)
    ]
    texts = [
        _normalized_text(str(item.get("text") or ""))
        for item in items if str(item.get("text") or "").strip()
    ]
    eligible = [
        item for item in items
        if float(item.get("score", 0.0)) >= GUIDE_PAGE_MIN_OCR_SCORE
    ]
    title_scores = [
        float(item.get("score", 0.0)) for item in eligible
        if _normalized_text(str(item.get("text") or "")) == GUIDE_PAGE_TITLE
    ]
    if not title_scores:
        return False, texts, []
    matched: list[str] = []
    for term in GUIDE_PAGE_PRIMARY_TERMS:
        if any(
            _normalized_text(str(item.get("text") or "")) == term
            for item in eligible
        ):
            matched.append(f"{GUIDE_PAGE_TITLE}+{term}")
    return bool(matched), texts, matched


def _semantic_match(
    label: str,
    ocr_items: Any,
    custom_keywords: Sequence[str] | None = None,
) -> tuple[bool, list[str], list[str]]:
    if label == "guide_page":
        return _guide_page_semantic_match(ocr_items)
    texts = [
        _normalized_text(str(item.get("text") or ""))
        for item in (ocr_items if isinstance(ocr_items, list) else [])
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    if custom_keywords:
        groups = [(str(keyword),) for keyword in custom_keywords if str(keyword).strip()]
    else:
        groups = TARGET_KEYWORD_GROUPS.get(label, ())
    matched: list[str] = []
    for group in groups:
        if all(_normalized_text(keyword) in "".join(texts) for keyword in group):
            matched.append("+".join(group))
    return bool(matched), texts, matched


def _normalize_labels(label: str | Sequence[str]) -> tuple[str, ...]:
    raw = (label,) if isinstance(label, str) else tuple(label)
    labels = tuple(dict.fromkeys(str(item).strip() for item in raw if str(item).strip()))
    if not labels:
        raise ValueError("至少需要一个目标标签")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", item) for item in labels):
        raise ValueError("目标标签只能包含字母、数字、短横线和下划线")
    return labels


def _perceive(
    cfg: Config,
    image_path: Path,
    shared_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    worker = OfflinePerceptionWorker(
        cfg, str(image_path), "all", shared_state=shared_state,
    )
    worker.done.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    if errors:
        raise RuntimeError(errors[0])
    if len(results) != 1 or not isinstance(results[0], dict):
        raise RuntimeError(f"感知 worker 返回数量异常：{len(results)}")
    return results[0]


def target_observed(matched_target: str, known: bool, confidence: float, threshold: float) -> bool:
    """入库闸门：必须**同时**满足"认出了目标界面 + 该界面是已知 + 置信度达标"。

    三个条件缺一不可：
    - 只看置信度会放过"抓错窗口"的帧（mss 抓到别的程序时模板也可能给高分）；
    - 只看 known 会放过"乱猜"的帧；
    - 只看 matched_target 会放过低置信的误判。
    """
    return bool(matched_target) and bool(known) and float(confidence) >= float(threshold)


def capture_target(
    out_dir: str | Path,
    *,
    label: str | Sequence[str],
    max_attempts: int = 6,
    interval_seconds: float = 2.0,
    static_frame_limit: int = 3,
    background: bool = True,
    min_confidence: float | None = None,
    keywords: Sequence[str] | None = None,
    cfg: Config | None = None,
    stop_event: Any | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    reuse_engine: bool = False,
) -> tuple[dict[str, Any], int]:
    labels = _normalize_labels(label)
    if max_attempts < 1:
        raise ValueError("max_attempts 必须为正整数")
    if interval_seconds < 0:
        raise ValueError("interval_seconds 不能为负数")
    if static_frame_limit < 1:
        raise ValueError("static_frame_limit 必须为正整数")
    directory = Path(out_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "target_capture_report.json"
    cfg = cfg or Config.load()
    threshold = float(cfg.get("perception.fusion.unknown_threshold", 0.45)
                      if min_confidence is None else min_confidence)
    if threshold < 0 or threshold > 1:
        raise ValueError("min_confidence 必须在 0 到 1 之间")
    report: dict[str, Any] = {
        "schema_version": 1,
        "mode": "read_only_target_capture",
        "target_label": labels[0] if len(labels) == 1 else "",
        "target_labels": list(labels),
        "max_attempts": max_attempts,
        "interval_seconds": interval_seconds,
        "static_frame_limit": static_frame_limit,
        "background": background,
        "min_confidence": threshold,
        "custom_keywords": list(keywords or []),
        "reuse_engine": reuse_engine,
        "attempts": [],
        "progress_events": [],
        "captured": False,
        "cancelled": False,
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "report_path": str(report_path),
    }
    capture = WindowCapture(backend="auto", background=background)
    try:
        capture.open()
        report["game_window_connected"] = True
        report["window"] = {
            "title": str(getattr(capture.window, "title", "") or ""),
            "class_name": str(getattr(capture.window, "class_name", "") or ""),
            "client_size": list(getattr(capture.window, "client_size", ()) or ()),
            "hwnd": int(getattr(capture.window, "hwnd", 0) or 0),
        }
        previous_hash = ""
        shared_state: dict[str, Any] | None = {} if reuse_engine else None
        duplicate_frames = 0
        for index in range(1, max_attempts + 1):
            if stop_event is not None and stop_event.is_set():
                report.update({"cancelled": True, "stop_reason": "cancelled"})
                write_report(report_path, report)
                return report, 1
            started = time.perf_counter()
            image = capture.grab()
            png, width, height = capture_real_frame.encode_frame(image)
            digest = hashlib.sha256(png).hexdigest()
            duplicate = digest == previous_hash
            if duplicate:
                duplicate_frames += 1
            else:
                duplicate_frames = 0
            previous_hash = digest
            attempt_dir = directory / f"attempt_{index:02d}"
            attempt_dir.mkdir(parents=True, exist_ok=True)
            image_path = attempt_dir / "frame.png"
            image_path.write_bytes(png)
            if reuse_engine:
                perception = _perceive(cfg, image_path, shared_state)
            else:
                perception = _perceive(cfg, image_path)
            screen_id = str(perception.get("screen_id") or "")
            known = perception.get("known") is True
            confidence = float(perception.get("confidence") or 0.0)
            semantic_results: dict[str, bool] = {}
            ocr_texts: list[str] = []
            matched_keywords: list[str] = []
            matched_target = ""
            for candidate in labels:
                candidate_match, candidate_texts, candidate_keywords = _semantic_match(
                    candidate, perception.get("ocr"), keywords,
                )
                semantic_results[candidate] = candidate_match
                if candidate_texts:
                    ocr_texts = candidate_texts
                if screen_id == candidate and candidate_match:
                    matched_target = candidate
                    matched_keywords = candidate_keywords
                    break
            item = {
                "attempt": index,
                "path": str(image_path),
                "sha256": digest,
                "duplicate": duplicate,
                "duplicate_frames": duplicate_frames,
                "width": width,
                "height": height,
                "screen_id": screen_id,
                "primary": perception.get("primary"),
                "known": known,
                "confidence": confidence,
                "reason": perception.get("reason"),
                "sources": perception.get("sources"),
                "candidates": perception.get("candidates"),
                "state_candidates": perception.get("state_candidates"),
                "vetoed": perception.get("vetoed"),
                "nn": perception.get("nn"),
                "model": perception.get("model"),
                "timing": perception.get("elapsed_ms"),
                "ocr_texts": ocr_texts,
                "ocr": perception.get("ocr") or [],
                "semantic_match": bool(matched_target),
                "semantic_matches": semantic_results,
                "matched_target": matched_target,
                "matched_keywords": matched_keywords,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
            }
            event = {
                "attempt": index,
                "max_attempts": max_attempts,
                "screen_id": screen_id,
                "known": known,
                "confidence": confidence,
                "semantic_match": bool(matched_target),
                "duplicate": duplicate,
                "duplicate_frames": duplicate_frames,
                "static_frame_limit": static_frame_limit,
                "target_observed": target_observed(
                    matched_target, known, confidence, threshold
                ),
                "path": str(image_path),
            }
            report["attempts"].append(item)
            report["progress_events"].append(event)
            report["duplicate_frames"] = duplicate_frames
            write_report(report_path, report)
            if progress_callback is not None:
                progress_callback(event)
            if target_observed(matched_target, known, confidence, threshold):
                saved = capture_real_frame.save_capture(
                    image=image,
                    out_dir=directory / "corpus",
                    label=matched_target,
                    note=f"只读目标捕获：{matched_target}",
                    source_kind="window_capture",
                    backend=capture.backend or "auto",
                    window_title=str(getattr(capture.window, "title", "") or ""),
                )
                if saved.get("label") != matched_target or saved.get("source_kind") != "window_capture":
                    raise ValueError("目标语料 manifest 标签或来源不匹配")
                report.update({"captured": True, "capture": saved, "stop_reason": "target_observed"})
                write_report(report_path, report)
                return report, 0
            if duplicate_frames >= static_frame_limit:
                report["stop_reason"] = "static_frame"
                write_report(report_path, report)
                return report, 1
            if index < max_attempts and interval_seconds > 0:
                if stop_event is not None:
                    if stop_event.wait(interval_seconds):
                        report.update({"cancelled": True, "stop_reason": "cancelled"})
                        write_report(report_path, report)
                        return report, 1
                else:
                    time.sleep(interval_seconds)
        report["stop_reason"] = "attempt_limit"
        write_report(report_path, report)
        return report, 1
    except Exception as exc:
        report.update({"error_type": type(exc).__name__, "error": str(exc)})
        if isinstance(exc, GameWindowNotFoundError):
            report.update({
                "game_window_connected": False,
                "stop_reason": "window_not_found",
                "next_action": "请先启动《崩坏：星穹铁道》，再重新运行只读采集。",
            })
        else:
            report["stop_reason"] = "error"
        write_report(report_path, report)
        return report, 1
    finally:
        capture.close()


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="有界只读捕获指定真实界面；不发送键鼠输入")
    parser.add_argument("--label", nargs="+", required=True,
                        help="一个或多个目标 screen_id，例如 daily_training mail")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--max-attempts", type=int, default=6)
    parser.add_argument("--interval-seconds", type=float, default=2.0)
    parser.add_argument("--static-frame-limit", type=int, default=3,
                        help="允许连续相同帧次数；默认 3")
    parser.add_argument("--min-confidence", type=float, default=None)
    parser.add_argument("--keyword", action="append", default=None,
                        help="自定义语义关键词，可重复；任一命中即可")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--foreground", dest="background", action="store_false")
    parser.add_argument("--reuse-engine", action="store_true", help="跨帧复用资产、模板、OCR 和 NN")
    parser.set_defaults(background=True)
    args = parser.parse_args(argv)
    report, exit_code = capture_target(
        args.out_dir,
        label=args.label,
        max_attempts=args.max_attempts,
        interval_seconds=args.interval_seconds,
        static_frame_limit=args.static_frame_limit,
        background=args.background,
        min_confidence=args.min_confidence,
        keywords=args.keyword,
        reuse_engine=args.reuse_engine,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
