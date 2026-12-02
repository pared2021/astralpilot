"""验证 Git 配置缓存刷新修复的 clean-room 对照实验。"""

from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402


def _read(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.read(path, encoding="utf-8")
    return parser


def _write(path: Path, parser: configparser.ConfigParser) -> None:
    with path.open("w", encoding="utf-8") as stream:
        parser.write(stream)


def refresh_filemode(path: Path) -> dict[str, Any]:
    parser = _read(path)
    changed = parser.get("core", "filemode", fallback=None) != "false"
    if changed:
        if not parser.has_section("core"):
            parser.add_section("core")
        parser.set("core", "filemode", "false")
        _write(path, parser)
    return {"filemode": parser.get("core", "filemode"), "changed": changed}


def build_report(path: Path) -> dict[str, Any]:
    path.write_text("[core]\nfilemode = true\n", encoding="utf-8")
    stale_cache = _read(path)
    path.write_text("[core]\nfilemode = false\n", encoding="utf-8")
    before = path.read_bytes()
    baseline = {
        "cached_filemode": stale_cache.get("core", "filemode", fallback=None),
        "disk_filemode": _read(path).get("core", "filemode", fallback=None),
        "stale": stale_cache.get("core", "filemode", fallback=None)
        != _read(path).get("core", "filemode", fallback=None),
    }
    refreshed = refresh_filemode(path)
    first = path.read_bytes()
    second_refresh = refresh_filemode(path)
    second = path.read_bytes()
    return {
        "schema_version": 1,
        "mode": "peer_config_refresh_cleanroom_validation",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "clean-room adaptation inspired by LmeSzinc/StarRailCopilot PR #1065 and commit 6e9dd21eea45b60c3a277be500dcf1655b8f9b1b",
        "input": {
            "path": str(path),
            "sha256": hashlib.sha256(before).hexdigest(),
            "type": "fixture",
        },
        "baseline": baseline,
        "adapted": refreshed,
        "idempotent": {
            "second_refresh": second_refresh,
            "first_sha256": hashlib.sha256(first).hexdigest(),
            "second_sha256": hashlib.sha256(second).hexdigest(),
            "unchanged": first == second,
        },
        "passed": (
            baseline["stale"] is True
            and refreshed == {"filemode": "false", "changed": False}
            and second_refresh == {"filemode": "false", "changed": False}
            and first == second
        ),
        "limitations": "只验证配置缓存状态机，不调用 Git、不访问网络、不证明真实更新器或游戏行为。",
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "model_trained": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="运行 Git 配置缓存刷新 clean-room 对照实验")
    parser.add_argument("--out", default=str(ROOT / "data/reports/iteration203_peer_evolution/local_validation/config_refresh.json"))
    args = parser.parse_args(argv)
    started = time.perf_counter()
    output = Path(args.out).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    report = build_report(output.parent / "git_config")
    report["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
