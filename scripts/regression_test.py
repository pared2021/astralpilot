"""运行隔离的合成环境回归；默认 baseline，--both 同时评测 NN。"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

TASKS = ("daily", "main_story", "chest", "farming")

# 合成环境基准（seed=0）。daily=50 来自 bugfix5 完成判定修复（实训达标后新增 1 步确认等待，
# 环境真值与旧 49 步基准完全一致）：data/reports/e2e_baseline_all_bugfix5finalbase_1795064868.json；
# 其余沿用 data/reports/e2e_baseline_all_r20base_1794766255.json。
# 仅在 --lock-baseline 时强制；默认门禁保持"只校验结构/成功、不加质量阈值"的既有约定。
BASELINE_STEPS = {"daily": 50, "main_story": 87, "chest": 356, "farming": 365}
BASELINE_SCREEN_ACCURACY = 1.0
BASELINE_UNKNOWN_RATE = 0.0


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _set_arg(key: str, value: Any) -> str:
    # JSON 字符串也是合法 YAML：保护 Windows 反斜杠、空格、冒号和引号。
    return f"{key}={json.dumps(value, ensure_ascii=False)}"


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON value: {value}")


def _metric(value: Any, name: str, *, rate: bool = False) -> int | float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a number")
    if (isinstance(value, float) and not math.isfinite(value)) or value < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    if rate and value > 1:
        raise ValueError(f"{name} must be in [0, 1]")
    return value


def _read_tasks(report: Path, use_nn: bool) -> dict[str, dict[str, Any]]:
    data = json.loads(report.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or len(results) != len(TASKS):
        raise ValueError("results must contain exactly four tasks")

    tasks: dict[str, dict[str, Any]] = {}
    for row in results:
        if not isinstance(row, dict):
            raise ValueError("each result must be an object")
        task = row.get("task")
        if not isinstance(task, str) or task not in TASKS or task in tasks:
            raise ValueError(f"unexpected or duplicate task: {task!r}")
        if row.get("mode") != "mock":
            raise ValueError(f"{task}: mode must be mock")
        if row.get("use_nn") is not use_nn:
            raise ValueError(f"{task}: incorrect use_nn")
        if use_nn:
            timing = row.get("timing")
            if not isinstance(timing, dict) or timing.get("nn_ready") is not True:
                raise ValueError(f"{task}: neural network did not load")
            if _metric(timing.get("avg_nn_ms"), f"{task}.avg_nn_ms") <= 0:
                raise ValueError(f"{task}: neural network did not execute")
        success, status = row.get("success"), row.get("status")
        if type(success) is not bool or not isinstance(status, str) or not status.strip():
            raise ValueError(f"{task}: success must be boolean and status must be non-empty")
        if success and status != "success":
            raise ValueError(f"{task}: success contradicts status")
        steps = row.get("steps")
        if type(steps) is not int or steps < 0:
            raise ValueError(f"{task}: steps must be a non-negative integer")
        rec = row.get("recognition")
        if not isinstance(rec, dict):
            raise ValueError(f"{task}: recognition must be an object")
        tasks[task] = {
            "status": status,
            "success": success,
            "steps": steps,
            "success_rate": float(success),
            "screen_accuracy": _metric(rec.get("screen_accuracy"), f"{task}.screen_accuracy", rate=True),
            "unknown_rate": _metric(rec.get("unknown_rate"), f"{task}.unknown_rate", rate=True),
            "wall_seconds": _metric(row.get("wall_seconds"), f"{task}.wall_seconds"),
        }
    return {task: tasks[task] for task in TASKS}


def _run_mode(run_dir: Path, name: str, seed: int, max_steps: int,
              assert_baseline: bool = False) -> dict[str, Any]:
    mode_dir = run_dir / name
    reports, db_dir, frames, logs = (mode_dir / part for part in ("reports", "db", "frames", "logs"))
    for directory in (reports, db_dir, frames, logs):
        directory.mkdir(parents=True)
    db = db_dir / "experience.db"
    console = logs / "console.log"
    use_nn = name == "nn"
    command = [
        sys.executable, str(ROOT / "scripts" / "run_e2e.py"),
        "--task", "all", "--seed", str(seed), "--max-steps", str(max_steps),
        "--db", str(db), "--out", str(reports), "--tag", name,
    ]
    if use_nn:
        command.append("--nn")
    # 不接受任意额外 CLI 参数，也绝不添加 --real；双重锁定合成捕获与 mock 输入。
    for key, value in {
        "capture.backend": "synthetic",
        "action.backend": "mock",
        "engine.frame_dump_dir": str(frames),
        "app.log_file": str(logs / "astralpilot.log"),
    }.items():
        command.extend(("--set", _set_arg(key, value)))

    result: dict[str, Any] = {
        "use_nn": use_nn,
        "passed": False,
        "success_rate": None,
        "returncode": None,
        "report": None,
        "report_dir": str(reports),
        "db": str(db),
        "frames": str(frames),
        "logs": str(logs),
        "console": str(console),
        "tasks": {},
        "errors": [],
    }
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    with console.open("w", encoding="utf-8") as stream:
        try:
            process = subprocess.run(
                command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", check=False, shell=False,
            )
            result["returncode"] = process.returncode
            if process.returncode != 0:
                result["errors"].append(f"subprocess exited with {process.returncode}")
        except OSError as exc:
            message = f"subprocess could not start: {exc}"
            result["errors"].append(message)
            stream.write(message + "\n")

    candidates = sorted(reports.glob("e2e*.json"))
    if len(candidates) != 1:
        result["errors"].append(f"expected one e2e*.json report, found {len(candidates)}")
    else:
        result["report"] = str(candidates[0])
        try:
            result["tasks"] = _read_tasks(candidates[0], use_nn)
        except (OSError, ValueError) as exc:
            result["errors"].append(f"invalid report: {exc}")
        else:
            tasks = result["tasks"]
            result["success_rate"] = sum(task["success"] for task in tasks.values()) / len(TASKS)
            failed = [name for name, task in tasks.items() if not task["success"]]
            if failed:
                result["errors"].append("failed tasks: " + ", ".join(failed))
            if assert_baseline:
                for task, metrics in tasks.items():
                    want = BASELINE_STEPS[task]
                    if metrics["steps"] != want:
                        result["errors"].append(
                            f"{task}: steps {metrics['steps']} != baseline {want}")
                    if metrics["screen_accuracy"] != BASELINE_SCREEN_ACCURACY:
                        result["errors"].append(
                            f"{task}: screen_accuracy {metrics['screen_accuracy']} "
                            f"!= baseline {BASELINE_SCREEN_ACCURACY}")
                    if metrics["unknown_rate"] != BASELINE_UNKNOWN_RATE:
                        result["errors"].append(
                            f"{task}: unknown_rate {metrics['unknown_rate']} "
                            f"!= baseline {BASELINE_UNKNOWN_RATE}")
            result["passed"] = not result["errors"]

    for task, metrics in result["tasks"].items():
        print(f"[{name}/{task}] " + " ".join(
            f"{key}={metrics[key]}" for key in
            ("steps", "success_rate", "screen_accuracy", "unknown_rate", "wall_seconds")
        ))
    print(f"[{name}] passed={result['passed']} success_rate={result['success_rate']} "
          f"returncode={result['returncode']} report={result['report']}")
    for error in result["errors"]:
        print(f"[{name}] {error}")
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="run baseline and NN (default: baseline only)")
    parser.add_argument("--lock-baseline", action="store_true",
                        help="锁定合成基准：步数 50/87/356/365 且 screen_accuracy=1.0、unknown_rate=0")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-steps", type=_positive_int, default=600)
    parser.add_argument("--out", type=Path, default=Path("data/regression"))
    args = parser.parse_args(argv)
    out = args.out if args.out.is_absolute() else ROOT / args.out
    try:
        out = out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        # 纳秒时间戳便于追溯；随机后缀及原子创建同时防止并发/时钟重复覆盖。
        run_dir = Path(tempfile.mkdtemp(prefix=f"run_{time.time_ns()}_", dir=out))
        runs = {
            name: _run_mode(run_dir, name, args.seed, args.max_steps, args.lock_baseline)
            for name in (("baseline", "nn") if args.both else ("baseline",))
        }
        passed = all(run["passed"] for run in runs.values())
        summary = {
            "run_dir": str(run_dir),
            "seed": args.seed,
            "max_steps": args.max_steps,
            "lock_baseline": args.lock_baseline,
            "passed": passed,
            "runs": runs,
        }
        summary_path = run_dir / "summary.json"
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        print(f"summary={summary_path} passed={passed}")
        return 0 if passed else 1
    except OSError as exc:
        print(f"regression output error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
