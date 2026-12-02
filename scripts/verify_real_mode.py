from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.config import Config, resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Action, ActionKind, Frame, Rect  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402


def save_png(path: Path, image: np.ndarray) -> None:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError(f"PNG 编码失败：{path}")
    with path.open("xb") as stream:
        stream.write(encoded.tobytes())


def _format_real_perception(
    frame: Frame,
    store: AssetStore,
    engine: Any,
    estimator: Any,
    nn: Any,
    started: float,
) -> dict:
    perception = engine.perceive(frame, need_ocr=True)
    estimate = estimator.estimate(perception)
    wall_ms = (time.perf_counter() - started) * 1000
    prediction = perception.nn
    assets = store.stats()
    return {
        "primary": estimate.primary,
        "screen_id": estimate.screen_id,
        "confidence": round(float(estimate.confidence), 5),
        "known": bool(estimate.known),
        "reason": estimate.reason,
        "sources": estimate.sources,
        "candidates": estimate.candidates[:8],
        "templates": [
            {"template_id": hit.template_id, "score": round(float(hit.score), 5),
             "rect": list(hit.rect.as_tuple())}
            for hit in sorted(perception.templates, key=lambda item: -item.score)[:20]
        ],
        "ocr": [
            {"text": hit.text, "score": round(float(hit.score), 5),
             "rect": list(hit.rect.as_tuple())}
            for hit in sorted(perception.texts, key=lambda item: -item.score)[:50]
        ],
        "nn": None if prediction is None else {
            "labels": prediction.labels,
            "known": bool(prediction.known),
            "ood_score": round(float(prediction.ood_score), 5),
            "model_version": prediction.model_version,
        },
        "model": nn.info(),
        "assets": {"templates": assets["templates"], "missing_files": assets["missing_files"]},
        "elapsed_ms": {key: round(float(value), 2) for key, value in perception.elapsed_ms.items()},
        "wall_ms": round(wall_ms, 2),
        "engine": engine.report(),
    }


class RealPerceptionRunner:
    """批次内复用真实截图感知引擎与状态估计器。"""

    def __init__(self, assets_root: str, nn_device: str = "auto") -> None:
        from astralpilot.cognition.screens import ScreenGraph
        from astralpilot.cognition.state import FusionConfig, StateEstimator
        from astralpilot.core.config import ASSETS_DIR
        from astralpilot.perception.fusion import PerceptionConfig, PerceptionEngine
        from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
        from astralpilot.perception.ocr import OcrConfig, OcrEngine
        from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

        self.store = AssetStore(root=resolve(assets_root), namespaces=("real",))
        self.store.load_index(force=True)
        screen_paths = sorted((ASSETS_DIR / "screens").glob("*.yaml"))
        self.graph = ScreenGraph.from_yaml(screen_paths)
        matcher = TemplateMatcher(self.store, MatcherConfig(default_threshold=0.70))
        ocr = OcrEngine(OcrConfig(min_interval=0.0, cache_seconds=0.0))
        self.nn = UiNetPredictor(InferConfig(device=nn_device))
        self.engine = PerceptionEngine(
            self.store, self.graph, matcher, ocr, self.nn,
            PerceptionConfig(enable_template=True, enable_ocr=True, enable_nn=True, force_ocr_every=1),
        )
        self.estimator = StateEstimator(self.graph, FusionConfig())

    def perceive(self, frame: Frame) -> dict:
        return _format_real_perception(
            frame, self.store, self.engine, self.estimator, self.nn, time.perf_counter(),
        )


def run_real_perception(frame: Frame, assets_root: str, nn_device: str = "auto") -> dict:
    return RealPerceptionRunner(assets_root, nn_device).perceive(frame)


def save_perception_png(path: Path, frame: Frame, result: dict) -> None:
    image = frame.logical.copy()
    for hit in result["templates"]:
        x, y, w, h = hit["rect"]
        cv2.rectangle(image, (x, y), (x + w, y + h), (0, 255, 0), 2)
    for hit in result["ocr"]:
        x, y, w, h = hit["rect"]
        cv2.rectangle(image, (x, y), (x + w, y + h), (255, 200, 0), 1)
    label = f"{result['primary']} conf={result['confidence']:.2f} known={result['known']}"
    cv2.putText(image, label, (24, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
    save_png(path, image)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="真实窗口截图与模板验证，默认不点击")
    parser.add_argument("--template", default="real/sign_in/btn_sign")
    parser.add_argument("--rect", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                        help="1920×1080 逻辑坐标中的搜索区域")
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--config", default=None)
    parser.add_argument("--image", default="", help="离线截图，只识别、不连接游戏")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--click", action="store_true", help="显式允许发送一次真实点击")
    mode.add_argument("--key", metavar="KEY", help="显式允许发送一次真实按键，例如 esc")
    mode.add_argument("--scroll", type=int, metavar="NOTCHES", help="显式允许发送一次滚轮，正数向下")
    parser.add_argument("--scroll-at", nargs=2, type=int, metavar=("X", "Y"),
                        help="滚轮发送前的逻辑坐标位置")
    mode.add_argument("--capture-only", action="store_true", help="只保存截图，无需模板且不创建输入控制器")
    mode.add_argument("--perceive", action="store_true", help="只读运行模板、OCR、UINet 与场景融合")
    parser.add_argument("--background", action="store_true", help="只读后台截图，不要求游戏在前台")
    parser.add_argument("--nn-device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--wait", type=float, default=5.0)
    parser.add_argument("--after-delay", type=float, default=1.0)
    postcondition = parser.add_mutually_exclusive_group()
    postcondition.add_argument("--expect-template", help="动作后必须唯一命中该模板")
    postcondition.add_argument("--expect-absent", help="动作后不得命中该模板")
    parser.add_argument("--expect-rect", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                        help="动作后校验区域；默认使用期望模板的登记区域")
    parser.add_argument("--out", default="data/real_verify")
    args = parser.parse_args(argv)
    input_requested = args.click or bool(args.key) or args.scroll is not None
    if args.image and input_requested:
        parser.error("--image 不允许与 --click、--key 或 --scroll 同时使用")
    if args.image and args.background:
        parser.error("--image 不允许与 --background 同时使用")
    if args.background and input_requested:
        parser.error("--background 不允许与 --click、--key 或 --scroll 同时使用")
    if args.key and (args.capture_only or args.perceive or args.rect):
        parser.error("--key 不能与 --capture-only、--perceive 或 --rect 同时使用")
    if args.key and not re.fullmatch(r"[A-Za-z0-9_]+", args.key):
        parser.error("按键名只能包含字母、数字和下划线")
    if args.scroll is not None:
        if args.capture_only or args.perceive or args.rect:
            parser.error("--scroll 不能与 --capture-only、--perceive 或 --rect 同时使用")
        if args.scroll_at is None:
            parser.error("--scroll 必须同时提供 --scroll-at X Y")
        if args.scroll == 0 or abs(args.scroll) > 20:
            parser.error("滚轮格数必须位于 [-20,20] 且不为 0")
        x, y = args.scroll_at
        if not (0 <= x < 1920 and 0 <= y < 1080):
            parser.error("滚轮位置必须位于 1920×1080 逻辑坐标范围内")
    elif args.scroll_at is not None:
        parser.error("--scroll-at 只能与 --scroll 同时使用")
    if args.perceive and args.rect:
        parser.error("--perceive 使用全屏模板，不允许同时指定 --rect")
    if any(not math.isfinite(v) or v < 0 for v in (args.wait, args.after_delay)):
        parser.error("等待时间必须为非负有限数")
    if not args.capture_only and not args.perceive and not args.key and args.scroll is None \
            and not re.fullmatch(r"real/[A-Za-z0-9_]+/[A-Za-z0-9_]+", args.template):
        parser.error("模板必须使用 real/界面ID/名称 格式")
    expect_template = args.expect_template or args.expect_absent
    if expect_template or args.expect_rect:
        if not input_requested or args.image or args.capture_only or args.perceive or args.background:
            parser.error("动作后校验只能用于真实窗口的 --click、--key 或 --scroll 模式")
        if expect_template and not re.fullmatch(r"real/[A-Za-z0-9_]+/[A-Za-z0-9_]+", expect_template):
            parser.error("期望模板必须使用 real/界面ID/名称 格式")
    if (args.key or args.scroll is not None) and not expect_template:
        parser.error("--key 或 --scroll 必须同时提供 --expect-template 或 --expect-absent")

    directory = resolve(args.out) / str(time.time_ns())
    directory.mkdir(parents=True, exist_ok=False)
    capture = controller = guard = hotkey = None
    stopped = threading.Event()
    report = {
        "template": None if args.capture_only or args.perceive or args.key or args.scroll is not None
        else args.template,
        "capture_only": args.capture_only,
        "perceive": args.perceive,
        "background": args.background,
        "capture_ok": False,
        "match_ok": False,
        "click_requested": args.click,
        "click_attempted": False,
        "click_ok": False,
        "key_requested": args.key,
        "key_attempted": False,
        "key_ok": False,
        "scroll_requested": args.scroll,
        "scroll_at": args.scroll_at,
        "scroll_attempted": False,
        "scroll_ok": False,
        "output": str(directory),
    }
    try:
        store = asset = expect_asset = None
        expect_region = None
        if args.perceive:
            store = AssetStore(root=resolve(args.assets_root), namespaces=("real",))
            store.load_index(force=True)
        elif not args.capture_only:
            store = AssetStore(root=resolve(args.assets_root), namespaces=("real",))
            if args.key or args.scroll is not None:
                store.load_index(force=True)
            else:
                asset = store.get(args.template)
                if asset.screen_id != args.template.split("/")[1]:
                    raise ValueError("模板登记界面与模板ID不一致")
                if args.click and asset.kind != "button":
                    raise ValueError("点击目标必须登记为 button")
                if not math.isfinite(asset.threshold) or not 0 < asset.threshold <= 1:
                    raise ValueError("模板阈值必须位于 (0, 1]")
        region = Rect(*args.rect) if args.rect else (asset.search_rect() if asset else Rect.full())
        if (region.x < 0 or region.y < 0 or region.w <= 0 or region.h <= 0
                or region.x2 > 1920 or region.y2 > 1080):
            raise ValueError("区域必须位于 1920×1080 逻辑坐标范围内")
        if expect_template:
            expect_asset = store.get(expect_template)
            if not math.isfinite(expect_asset.threshold) or not 0 < expect_asset.threshold <= 1:
                raise ValueError("期望模板阈值必须位于 (0, 1]")
            expect_region = Rect(*args.expect_rect) if args.expect_rect else expect_asset.search_rect()
            if (expect_region.x < 0 or expect_region.y < 0 or expect_region.w <= 0
                    or expect_region.h <= 0 or expect_region.x2 > 1920 or expect_region.y2 > 1080):
                raise ValueError("期望区域必须位于 1920×1080 逻辑坐标范围内")

        if args.image:
            image = cv2.imdecode(np.fromfile(str(resolve(args.image)), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError("无法读取输入截图")
            frame = Frame(image=image, seq=1, source="verification-file")
            origin, client, hwnd = (0, 0), None, None
        else:
            from astralpilot.action.guard import HumanPresenceGuard
            from astralpilot.action.hotkey import HotkeyListener
            from astralpilot.capture.window import WindowCapture, is_foreground, is_iconic, is_occluded

            cfg = Config.load(args.config)
            capture = WindowCapture(
                title_keywords=cfg.get("game.window_title_keywords"),
                class_name=cfg.get("game.window_class", "UnityWndClass"),
                background=args.background,
                backend="printwindow" if args.background else "auto",
            )
            capture.open()
            hwnd = capture.hwnd
            if not hwnd:
                raise RuntimeError("未取得游戏窗口句柄")
            if not args.background:
                hotkey = HotkeyListener(on_stop=stopped.set, on_pause=lambda on: stopped.set() if on else None)
                if not hotkey.start():
                    raise RuntimeError("取消热键启动失败")
                if input_requested:
                    guard = HumanPresenceGuard(grace_seconds=0.5, require_foreground=True)
                    guard.bind_target(hwnd)
                    if not guard.start():
                        raise RuntimeError("控制守卫启动失败")
                print(f"{args.wait:.1f} 秒内切回游戏；F12 或 F11 取消。")
                if stopped.wait(args.wait):
                    raise RuntimeError("用户取消")
                if not is_foreground(hwnd) or is_iconic(hwnd) or is_occluded(hwnd):
                    raise RuntimeError("游戏必须在前台、未最小化且未被遮挡")
            image = capture.grab()
            if capture.hwnd != hwnd:
                raise RuntimeError("截图期间游戏窗口已变化")
            frame = Frame(image=image, seq=1, source="real-verification")
            origin = capture.client_origin
            client = tuple(capture.window.client)
            report["hwnd"] = hwnd

        save_png(directory / "before.png", frame.image)
        save_png(directory / "region.png", region.crop(frame.logical))
        report.update({"capture_ok": True, "width": frame.width, "height": frame.height,
                       "region": list(region.as_tuple())})
        if args.perceive:
            result = run_real_perception(frame, args.assets_root, args.nn_device)
            report["perception"] = result
            save_perception_png(directory / "perception.png", frame, result)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.capture_only:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        matcher = TemplateMatcher(store, MatcherConfig(scales=(1.0,), use_pyramid=False))
        if not args.key and args.scroll is None:
            hits = matcher.nms(matcher.match_one(frame, args.template, region=region))
            if len(hits) != 1:
                raise RuntimeError(f"需要唯一命中，实际命中数量：{len(hits)}")
            hit = hits[0]
            lx, ly = hit.rect.center
            rx, ry = frame.to_real(lx, ly)
            report.update({"match_ok": True, "score": float(hit.score), "threshold": float(asset.threshold),
                           "logical_xy": [lx, ly], "client_xy": [rx, ry],
                           "screen_xy": [origin[0] + rx, origin[1] + ry],
                           "region": list(region.as_tuple())})
            annotated = frame.logical.copy()
            cv2.rectangle(annotated, (hit.rect.x, hit.rect.y), (hit.rect.x2, hit.rect.y2), (0, 255, 0), 2)
            cv2.circle(annotated, (lx, ly), 5, (0, 0, 255), -1)
            save_png(directory / "matched.png", annotated)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if not args.click:
                return 0

        from astralpilot.action.win32ctl import Win32Controller
        from astralpilot.capture.window import is_foreground, is_iconic, is_occluded

        if frame.width * 1080 != frame.height * 1920:
            raise RuntimeError("单次输入验证要求客户区为 16:9")
        if not capture.refresh_window():
            raise RuntimeError("无法刷新游戏窗口")
        if capture.hwnd != hwnd or tuple(capture.window.client) != client:
            raise RuntimeError("窗口位置或大小已变化，拒绝使用旧坐标")
        if stopped.is_set() or not is_foreground(hwnd) or is_iconic(hwnd) or is_occluded(hwnd):
            raise RuntimeError("用户取消或游戏窗口状态已变化")
        allowed, reason = guard.can_act()
        if not allowed:
            raise RuntimeError(f"控制守卫拒绝输入：{reason}")
        controller = Win32Controller(humanize=True, jitter_px=0, require_foreground=True)
        controller.target_hwnd = hwnd
        controller.open()
        controller.bind_frame(frame, origin=origin)
        if stopped.is_set():
            raise RuntimeError("用户取消")
        if args.click:
            report["click_attempted"] = True
            result = controller.send(Action.click(lx, ly, reason="真实模式单次点击验证"))
            report["click_ok"] = bool(result.ok and result.delivered)
            input_ok = report["click_ok"]
        elif args.key:
            report["key_attempted"] = True
            result = controller.send(Action.press(args.key, reason="真实模式单次按键验证"))
            report["key_ok"] = bool(result.ok and result.delivered)
            input_ok = report["key_ok"]
        else:
            sx, sy = controller.to_device(*args.scroll_at)
            controller.move_to(sx, sy, precise=True)
            report["scroll_attempted"] = True
            result = controller.send(
                Action(ActionKind.SCROLL, amount=args.scroll, reason="真实模式单次滚轮验证")
            )
            report["scroll_ok"] = bool(result.ok and result.delivered)
            input_ok = report["scroll_ok"]
        report["input_error"] = result.error
        stopped.wait(args.after_delay)
        after_image = capture.grab()
        save_png(directory / "after.png", after_image)
        report["after_size"] = [int(after_image.shape[1]), int(after_image.shape[0])]
        if not input_ok:
            raise RuntimeError(f"输入发送失败：{result.error}")
        if expect_template:
            after_frame = Frame(image=after_image, seq=2, source="real-verification-after")
            hits = matcher.nms(matcher.match_one(after_frame, expect_template, region=expect_region))
            expected_present = bool(args.expect_template)
            passed = len(hits) == 1 if expected_present else not hits
            report["postcondition"] = {
                "template": expect_template,
                "mode": "present" if expected_present else "absent",
                "region": list(expect_region.as_tuple()),
                "hit_count": len(hits),
                "best_score": round(float(hits[0].score), 5) if hits else None,
                "passed": passed,
            }
            report["action_verified"] = passed
            if not passed:
                action_name = "点击" if args.click else ("按键" if args.key else "滚动")
                raise RuntimeError(
                    f"{action_name}后校验失败：{expect_template} 命中 {len(hits)} 次，"
                    f"期望 {'唯一命中' if expected_present else '无命中'}"
                )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        report["error"] = "用户中断"
        return 130
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        print(report["error"], file=sys.stderr)
        return 1
    finally:
        for resource, method in ((hotkey, "stop"), (controller, "close"), (guard, "stop"), (capture, "close")):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception as exc:
                    report.setdefault("cleanup_errors", []).append(f"{method}: {exc}")
        (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
