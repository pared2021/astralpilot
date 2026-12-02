from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, Rect  # noqa: E402


def read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"需要 YAML 映射：{path}")
    return data


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            yaml.safe_dump(data, stream, allow_unicode=True, sort_keys=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def validate_region(region: Rect) -> None:
    if (region.x < 0 or region.y < 0 or region.w < 8 or region.h < 8
            or region.x2 > 1920 or region.y2 > 1080):
        raise ValueError("模板区域必须在 1920×1080 逻辑画面内且至少为 8×8")


def save_template(image: np.ndarray, region: Rect, root: Path, screen_id: str, name: str,
                  label: str, text: str, threshold: float, kind: str = "button") -> dict:
    for value in (screen_id, name):
        if not re.fullmatch(r"[A-Za-z0-9_]+", value):
            raise ValueError("screen/name 只能包含字母、数字和下划线")
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("阈值必须位于 (0, 1]")
    if kind not in ("button", "icon", "title", "text"):
        raise ValueError("未知模板类型")
    validate_region(region)
    frame = Frame(image=image)
    crop = region.crop(frame.logical)
    root = root.resolve()
    index_path = root / "real" / "index.yaml"
    threshold_path = root / "thresholds.yaml"
    index = read_yaml(index_path)
    entries = index.get("templates", [])
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise ValueError("real/index.yaml 的 templates 必须为条目列表")
    thresholds = read_yaml(threshold_path)
    table = thresholds.setdefault("thresholds", {})
    if not isinstance(table, dict):
        raise ValueError("thresholds.yaml 的 thresholds 必须为映射")

    directory = root / "real" / screen_id
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.resolve().is_relative_to(root):
        raise ValueError("模板目录越界")
    path = directory / f"{name}_{time.time_ns()}.png"
    ok, encoded = cv2.imencode(".png", crop)
    if not ok:
        raise RuntimeError("模板编码失败")
    with path.open("xb") as stream:
        stream.write(encoded.tobytes())

    template_id = f"real/{screen_id}/{name}"
    entry = {
        "template_id": template_id, "screen_id": screen_id,
        "rect": list(region.as_tuple()), "kind": kind, "label": label, "text": text,
        "threshold": threshold, "search": 30, "path": str(path),
    }
    index["templates"] = [item for item in entries if item.get("template_id") != template_id] + [entry]
    table[template_id] = threshold
    old_thresholds = read_yaml(threshold_path)
    threshold_existed = threshold_path.exists()
    try:
        write_yaml(threshold_path, thresholds)
        try:
            write_yaml(index_path, index)
        except BaseException:
            if threshold_existed:
                write_yaml(threshold_path, old_thresholds)
            else:
                threshold_path.unlink(missing_ok=True)
            raise
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return entry


def select_region(image: np.ndarray, stopped: threading.Event) -> Rect | None:
    window = "Capture template"
    start = end = None
    dragging = False

    def on_mouse(event, x, y, flags, param):
        nonlocal start, end, dragging
        point = (max(0, min(x, image.shape[1] - 1)), max(0, min(y, image.shape[0] - 1)))
        if event == cv2.EVENT_LBUTTONDOWN:
            start = end = point
            dragging = True
        elif event == cv2.EVENT_MOUSEMOVE and dragging:
            end = point
        elif event == cv2.EVENT_LBUTTONUP and dragging:
            end = point
            dragging = False

    cv2.namedWindow(window, cv2.WINDOW_NORMAL)
    try:
        cv2.resizeWindow(window, 960, 540)
        cv2.setMouseCallback(window, on_mouse)
        while not stopped.is_set():
            preview = image.copy()
            if start is not None and end is not None:
                cv2.rectangle(preview, start, end, (0, 255, 0), 2)
            cv2.imshow(window, preview)
            key = cv2.waitKeyEx(50)
            if key in (0x7B0000, 65481):
                stopped.set()
            if stopped.is_set() or key == 27 or cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                return None
            if key in (10, 13, 32) and not dragging and start is not None and end is not None:
                x0, x1 = sorted((start[0], end[0]))
                y0, y1 = sorted((start[1], end[1]))
                region = Rect(x0, y0, x1 - x0, y1 - y0)
                if region.w >= 8 and region.h >= 8:
                    return region
        return None
    finally:
        cv2.destroyWindow(window)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="F8 采集游戏模板，F12 退出；不发送游戏输入")
    parser.add_argument("--screen", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--text", default="")
    parser.add_argument("--kind", choices=("button", "icon", "title", "text"), default="button")
    parser.add_argument("--rect", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                        help="1920×1080 逻辑坐标；省略时框选区域")
    parser.add_argument("--image", help="从已有截图采集模板；必须同时指定 --rect，不连接游戏窗口")
    parser.add_argument("--threshold", type=float, default=0.92, help="初始阈值，不代表实测标定")
    parser.add_argument("--root", default="assets/templates")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    for value in (args.screen, args.name):
        if not re.fullmatch(r"[A-Za-z0-9_]+", value):
            parser.error("screen/name 只能包含字母、数字和下划线")
    if not math.isfinite(args.threshold) or not 0 < args.threshold <= 1:
        parser.error("threshold 必须位于 (0, 1]")
    if args.image and not args.rect:
        parser.error("--image 必须同时指定 --rect")
    if args.rect:
        try:
            validate_region(Rect(*args.rect))
        except ValueError as exc:
            parser.error(str(exc))

    if args.image:
        path = resolve(args.image)
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            print(f"无法解码截图: {path}", file=sys.stderr)
            return 1
        entry = save_template(
            image=image,
            region=Rect(*args.rect),
            root=resolve(args.root),
            screen_id=args.screen,
            name=args.name,
            label=args.label,
            text=args.text,
            threshold=args.threshold,
            kind=args.kind,
        )
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        print("已保存 1 次采样")
        return 0

    from pynput import keyboard
    from astralpilot.capture.window import WindowCapture, is_foreground, is_iconic, is_occluded

    requested = threading.Event()
    stopped = threading.Event()

    def on_release(key):
        if key == keyboard.Key.f8:
            requested.set()
        elif key == keyboard.Key.f12:
            stopped.set()
            requested.set()

    capture = WindowCapture(backend="auto")
    listener = keyboard.Listener(on_release=on_release)
    count = 0
    try:
        capture.open()
        hwnd = capture.hwnd
        if not hwnd:
            raise RuntimeError("未找到游戏窗口")
        listener.start()
        listener.wait()
        print("切回游戏：F8 采集，F12 退出；框选后按 Enter，Esc 取消框选。")
        while not stopped.is_set():
            if not requested.wait(0.1):
                continue
            requested.clear()
            if stopped.is_set():
                break
            if not is_foreground(hwnd) or is_iconic(hwnd) or is_occluded(hwnd):
                print("跳过：游戏未在前台、已最小化或被遮挡。")
                continue
            image = capture.grab()
            if capture.hwnd != hwnd:
                raise RuntimeError("游戏窗口发生变化，请重新启动采集")
            frame = Frame(image=image)
            if args.rect:
                region = Rect(*args.rect)
            else:
                region = select_region(frame.logical, stopped)
                if region is None:
                    continue
            if stopped.is_set():
                break
            entry = save_template(image=image, region=region, root=resolve(args.root), screen_id=args.screen,
                                  name=args.name, label=args.label, text=args.text, threshold=args.threshold,
                                  kind=args.kind)
            count += 1
            print(json.dumps(entry, ensure_ascii=False, indent=2))
            if args.once:
                break
        print(f"已保存 {count} 次采样")
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            listener.stop()
        finally:
            capture.close()


if __name__ == "__main__":
    raise SystemExit(main())
