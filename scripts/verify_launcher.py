"""验证 Windows 一键启动：环境自检 + 实际 GUI 窗口出现后关闭。"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _find_window(title: str) -> int:
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _param):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title in buffer.value:
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(callback, 0)
    return found[0] if found else 0


def _window_size(hwnd: int) -> list[int]:
    rect = ctypes.wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return [rect.right - rect.left, rect.bottom - rect.top]


def _terminate_tree(process: subprocess.Popen) -> None:
    try:
        parent = psutil.Process(process.pid)
        children = parent.children(recursive=True)
        for child in children:
            child.terminate()
        parent.terminate()
    except psutil.Error:
        process.terminate()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证 AstralPilot Windows 一键启动")
    parser.add_argument("--out-dir", default="data/reports/iteration69_launcher")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    batch = ROOT / "start_astralpilot.bat"
    comspec = os.environ.get("COMSPEC", "cmd.exe")

    check = subprocess.run(
        [comspec, "/c", str(batch), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    check_log = check.stdout + check.stderr
    (out_dir / "launcher_check.log").write_text(check_log, encoding="utf-8")
    print(check_log, end="")
    if check.returncode != 0 or "AstralPilot launcher check: PASS" not in check_log:
        raise RuntimeError("启动器环境自检失败")

    process = subprocess.Popen(
        [comspec, "/c", str(batch)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    hwnd = 0
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            hwnd = _find_window("星穹领航 AstralPilot")
            if hwnd:
                break
            if process.poll() is not None:
                output = process.stdout.read() if process.stdout else ""
                raise RuntimeError(f"启动器提前退出：{output}")
            time.sleep(0.1)
        if not hwnd:
            raise TimeoutError("60 秒内未出现 AstralPilot 窗口")
        size = _window_size(hwnd)
        if size[0] < 1000 or size[1] < 700:
            raise RuntimeError(f"GUI 窗口尺寸异常：{size}")
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        process.wait(timeout=20)
    finally:
        if process.poll() is None:
            _terminate_tree(process)
            process.wait(timeout=10)

    report = {
        "check_returncode": check.returncode,
        "window_title": "星穹领航 AstralPilot",
        "window_size": size,
        "gui_returncode": process.returncode,
        "batch": str(batch),
    }
    (out_dir / "launcher_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if process.returncode == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
