"""Windows 一键启动与环境自检。"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

REQUIRED_MODULES = (
    "numpy", "cv2", "mss", "PIL", "yaml", "psutil",
    "win32api", "pydirectinput", "pynput",
    "PySide6", "qfluentwidgets",
    "torch", "torchvision", "onnx", "onnxruntime", "rapidocr_onnxruntime",
)


def environment_problems() -> list[str]:
    problems: list[str] = []
    if sys.version_info < (3, 10):
        problems.append(f"Python 版本过低：{sys.version.split()[0]}，需要 3.10 或更高")
    missing = [name for name in REQUIRED_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        problems.append("缺少依赖：" + ", ".join(missing))
    return problems


def print_check(problems: list[str]) -> None:
    if problems:
        for problem in problems:
            print(f"[失败] {problem}")
        print('请运行：python -m pip install -e ".[all]"')
        return
    print(f"Python={sys.version.split()[0]}")
    print(f"工作目录={ROOT}")
    print("AstralPilot launcher check: PASS")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="星穹领航一键启动")
    parser.add_argument("--check", action="store_true", help="只检查环境，不启动 GUI")
    args = parser.parse_args(argv)
    problems = environment_problems()
    print_check(problems)
    if problems:
        return 1
    if args.check:
        return 0

    from astralpilot.cli import main as cli_main

    return cli_main(["gui"])


if __name__ == "__main__":
    raise SystemExit(main())
