"""仅用临时报告和 mock 子进程验证回归入口，绝不执行游戏/E2E。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from scripts import regression_test as regression

TASKS = ("daily", "main_story", "chest", "farming")


def _argument(command, name):
    return command[command.index(name) + 1]


def _document(use_nn):
    return {"results": [
        {
            "task": task, "mode": "mock", "use_nn": use_nn,
            "status": "success", "success": True, "steps": 10 + index,
            "recognition": {"screen_accuracy": 0.5, "unknown_rate": 0.25},
            "timing": {"nn_ready": use_nn, "avg_nn_ms": 10.0 if use_nn else 0.0},
            "wall_seconds": 1.25 + index,
        }
        for index, task in enumerate(TASKS)
    ]}


@pytest.fixture(autouse=True)
def fake_e2e(monkeypatch, tmp_path):
    """所有测试预先替换 subprocess.run；任何输出必须位于 pytest 临时目录。"""
    state = SimpleNamespace(returncode=0, report="valid", mutate=None)

    def run(command, **kwargs):
        reports = Path(_argument(command, "--out"))
        assert reports.is_relative_to(tmp_path)
        assert reports.is_dir()
        assert "--real" not in command
        assert kwargs["stdout"].encoding.lower() == "utf-8"
        kwargs["stdout"].write("合成回归控制台\n")
        if state.report != "missing":
            path = reports / "e2e_mock.json"
            if state.report == "broken":
                path.write_text("{not json", encoding="utf-8")
            elif state.report == "bad-encoding":
                path.write_bytes(b"\xff\xfe\xff")
            else:
                document = _document("--nn" in command)
                if state.mutate:
                    state.mutate(document)
                path.write_text(json.dumps(document), encoding="utf-8")
                if state.report == "multiple":
                    (reports / "e2e_other.json").write_text(json.dumps(document), encoding="utf-8")
        return subprocess.CompletedProcess(command, state.returncode)

    state.run = Mock(side_effect=run)
    monkeypatch.setattr(regression.subprocess, "run", state.run)
    return state


def _invoke(tmp_path, *args):
    out = tmp_path / "回归 output"
    returncode = regression.main(["--out", str(out), *args])
    summaries = list(out.glob("*/summary.json"))
    assert len(summaries) == 1
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert Path(summary["run_dir"]) == summaries[0].parent
    return returncode, summary


@pytest.mark.parametrize("both,names", [(False, ("baseline",)), (True, ("baseline", "nn"))])
def test_modes_commands_isolation_and_summary(tmp_path, fake_e2e, capsys, both, names):
    flags = ["--both"] if both else []
    returncode, summary = _invoke(tmp_path, *flags, "--seed", "17", "--max-steps", "89")

    assert returncode == 0
    assert summary["passed"] is True
    assert summary["seed"] == 17 and summary["max_steps"] == 89
    assert tuple(summary["runs"]) == names
    assert fake_e2e.run.call_count == len(names)
    mode_dirs = []
    for name, call in zip(names, fake_e2e.run.call_args_list):
        command, = call.args
        assert command[:2] == [sys.executable, str(regression.ROOT / "scripts" / "run_e2e.py")]
        assert _argument(command, "--task") == "all"
        assert _argument(command, "--seed") == "17"
        assert _argument(command, "--max-steps") == "89"
        assert _argument(command, "--tag") == name
        assert ("--nn" in command) is (name == "nn")
        assert "--real" not in command
        assert call.kwargs["cwd"] == regression.ROOT
        assert call.kwargs["stderr"] == subprocess.STDOUT
        assert call.kwargs["shell"] is False and call.kwargs["check"] is False
        assert call.kwargs["text"] is True and call.kwargs["encoding"] == "utf-8"
        assert call.kwargs["env"]["PYTHONUTF8"] == "1"
        assert call.kwargs["env"]["PYTHONIOENCODING"] == "utf-8"

        run = summary["runs"][name]
        mode_dir = Path(summary["run_dir"]) / name
        mode_dirs.append(mode_dir)
        assert {path.name for path in mode_dir.iterdir()} == {"reports", "db", "frames", "logs"}
        assert _argument(command, "--db") == run["db"]
        assert _argument(command, "--out") == run["report_dir"]
        assert Path(run["db"]).parent == mode_dir / "db"
        assert Path(run["frames"]) == mode_dir / "frames"
        assert Path(run["logs"]) == mode_dir / "logs"
        assert Path(run["report"]).parent == mode_dir / "reports"
        assert Path(run["console"]) == mode_dir / "logs" / "console.log"
        assert Path(run["console"]).read_text(encoding="utf-8") == "合成回归控制台\n"
        for key in ("db", "frames", "logs", "report", "console", "report_dir"):
            assert Path(run[key]).is_absolute()
            assert Path(run[key]).is_relative_to(mode_dir)
        overrides = {}
        for index, arg in enumerate(command):
            if arg == "--set":
                key, value = command[index + 1].split("=", 1)
                overrides[key] = yaml.safe_load(value)
        assert overrides == {
            "capture.backend": "synthetic", "action.backend": "mock",
            "engine.frame_dump_dir": run["frames"],
            "app.log_file": str(mode_dir / "logs" / "astralpilot.log"),
        }
        assert run["passed"] is True and run["success_rate"] == 1.0
        assert run["returncode"] == 0 and run["errors"] == []
        assert run["use_nn"] is (name == "nn")
        assert tuple(run["tasks"]) == TASKS
        for index, task in enumerate(TASKS):
            assert run["tasks"][task] == {
                "status": "success", "success": True, "steps": 10 + index,
                "success_rate": 1.0, "screen_accuracy": 0.5,
                "unknown_rate": 0.25, "wall_seconds": 1.25 + index,
            }
    assert len(set(mode_dirs)) == len(names)
    output = capsys.readouterr().out
    for task in TASKS:
        assert f"baseline/{task}" in output
    for label in ("steps=", "success_rate=", "screen_accuracy=", "unknown_rate=", "wall_seconds=",
                  "passed=", "returncode=", "report=", "summary="):
        assert label in output


@pytest.mark.parametrize("timing", [None, {}, {"nn_ready": False, "avg_nn_ms": 10},
                                    {"nn_ready": True, "avg_nn_ms": 0}])
def test_nn_fallback_cannot_pass(tmp_path, fake_e2e, timing):
    def mutate(document):
        if document["results"][0]["use_nn"]:
            document["results"][0]["timing"] = timing
    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path, "--both")
    assert returncode == 1
    assert summary["runs"]["baseline"]["passed"]
    assert not summary["runs"]["nn"]["passed"]


def test_defaults_and_unique_runs_even_with_same_clock(tmp_path, monkeypatch, fake_e2e):
    monkeypatch.setattr(regression, "ROOT", tmp_path)
    monkeypatch.setattr(regression.time, "time_ns", lambda: 123456789)
    assert regression.main([]) == 0
    assert regression.main([]) == 0
    summaries = list((tmp_path / "data" / "regression").glob("run_123456789_*/summary.json"))
    assert len(summaries) == 2
    for path in summaries:
        summary = json.loads(path.read_text(encoding="utf-8"))
        assert summary["seed"] == 0 and summary["max_steps"] == 600
        assert tuple(summary["runs"]) == ("baseline",)
    assert fake_e2e.run.call_count == 2
    assert len({_argument(call.args[0], "--db") for call in fake_e2e.run.call_args_list}) == 2


@pytest.mark.parametrize("value", [
    r"D:\space dir\frames", "D:/space dir/frames", "D:/colon: space/frames",
    "D:/a # b/it's a path", 'D:/a "quote"/中文',
])
def test_set_paths_roundtrip_through_yaml(value):
    key, encoded = regression._set_arg("engine.frame_dump_dir", value).split("=", 1)
    assert key == "engine.frame_dump_dir"
    assert yaml.safe_load(encoded) == value


@pytest.mark.parametrize("args", [["--max-steps", "0"], ["--max-steps", "-1"],
                                  ["--max-steps", "1.5"], ["--real"]])
def test_invalid_cli_never_spawns(tmp_path, fake_e2e, args):
    with pytest.raises(SystemExit) as exc:
        regression.main(["--out", str(tmp_path / "out"), *args])
    assert exc.value.code == 2
    fake_e2e.run.assert_not_called()
    assert not (tmp_path / "out").exists()


def test_failed_task_fails_and_both_modes_still_run(tmp_path, fake_e2e):
    def fail_baseline(document):
        row = document["results"][0]
        if not row["use_nn"]:
            # status success 但目标未达成时，E2E 的 success=False 才是最终口径。
            row["success"] = False

    fake_e2e.mutate = fail_baseline
    returncode, summary = _invoke(tmp_path, "--both")
    assert returncode == 1 and summary["passed"] is False
    baseline = summary["runs"]["baseline"]
    assert baseline["passed"] is False and baseline["returncode"] == 0
    assert baseline["success_rate"] == 0.75
    assert baseline["tasks"]["daily"]["success_rate"] == 0.0
    assert "daily" in baseline["errors"][0]
    assert summary["runs"]["nn"]["passed"] is True
    assert fake_e2e.run.call_count == 2


def test_subprocess_failure_overrides_successful_report(tmp_path, fake_e2e):
    fake_e2e.returncode = 7
    returncode, summary = _invoke(tmp_path)
    run = summary["runs"]["baseline"]
    assert returncode == 1 and summary["passed"] is False
    assert run["returncode"] == 7 and run["passed"] is False
    assert run["success_rate"] == 1.0 and Path(run["report"]).exists()


def test_spawn_failure_is_recorded_in_summary_and_log(tmp_path, fake_e2e):
    fake_e2e.run.side_effect = OSError("mock launch failure")
    returncode, summary = _invoke(tmp_path, "--both")
    assert returncode == 1 and summary["passed"] is False
    assert fake_e2e.run.call_count == 2
    for run in summary["runs"].values():
        assert run["returncode"] is None and run["report"] is None
        assert run["success_rate"] is None and run["passed"] is False
        assert "mock launch failure" in Path(run["console"]).read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", ["missing", "broken", "bad-encoding", "multiple"])
def test_missing_corrupt_or_ambiguous_report_fails(tmp_path, fake_e2e, kind):
    fake_e2e.report = kind
    returncode, summary = _invoke(tmp_path)
    run = summary["runs"]["baseline"]
    assert returncode == 1 and summary["passed"] is False
    assert run["passed"] is False and run["success_rate"] is None
    assert run["returncode"] == 0 and run["errors"] and run["tasks"] == {}
    assert (run["report"] is None) is (kind in ("missing", "multiple"))


@pytest.mark.parametrize("mutation", [
    lambda doc: doc.pop("results"),
    lambda doc: doc.update(results=[]),
    lambda doc: doc.update(results={}),
    lambda doc: doc["results"].pop(),
    lambda doc: doc["results"].append(doc["results"][0]),
    lambda doc: doc["results"].__setitem__(0, None),
    lambda doc: doc["results"][0].update(task="main_story"),
    lambda doc: doc["results"][0].update(task="unexpected"),
    lambda doc: doc["results"][0].update(task=[]),
    lambda doc: doc["results"][0].update(mode="real"),
    lambda doc: doc["results"][0].pop("mode"),
    lambda doc: doc["results"][0].update(use_nn=True),
    lambda doc: doc["results"][0].update(use_nn=0),
    lambda doc: doc["results"][0].pop("use_nn"),
    lambda doc: doc["results"][0].pop("success"),
    lambda doc: doc["results"][0].update(success="true"),
    lambda doc: doc["results"][0].update(success=1),
    lambda doc: doc["results"][0].pop("status"),
    lambda doc: doc["results"][0].update(status="failed"),
    lambda doc: doc["results"][0].pop("recognition"),
    lambda doc: doc["results"][0].update(recognition=[]),
], ids=["missing-results", "empty-results", "wrong-results-type", "missing-task", "extra-task",
        "wrong-row-type", "duplicate-task", "unexpected-task", "wrong-task-type", "real-mode", "missing-mode",
        "wrong-nn", "numeric-nn", "missing-nn", "missing-success", "string-success", "numeric-success",
        "missing-status", "contradicting-status", "missing-recognition", "wrong-recognition-type"])
def test_invalid_report_structure_cannot_pass(tmp_path, fake_e2e, mutation):
    fake_e2e.mutate = mutation
    returncode, summary = _invoke(tmp_path)
    run = summary["runs"]["baseline"]
    assert returncode == 1 and summary["passed"] is False
    assert run["passed"] is False and run["success_rate"] is None
    assert run["tasks"] == {} and run["errors"]


@pytest.mark.parametrize("field", ["steps", "screen_accuracy", "unknown_rate", "wall_seconds"])
@pytest.mark.parametrize("value", [None, True, "0.5", -1, float("nan"), float("inf"), -float("inf")])
def test_invalid_metrics_cannot_pass(tmp_path, fake_e2e, field, value):
    def mutate(document):
        row = document["results"][0]
        target = row["recognition"] if field in ("screen_accuracy", "unknown_rate") else row
        if value is None:
            target.pop(field)
        else:
            target[field] = value

    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path)
    run = summary["runs"]["baseline"]
    assert returncode == 1 and summary["passed"] is False
    assert run["passed"] is False and run["success_rate"] is None
    assert run["errors"] and run["tasks"] == {}


@pytest.mark.parametrize("field,value", [("steps", 1.5), ("screen_accuracy", 1.01), ("unknown_rate", 1.01)])
def test_invalid_metric_domains_fail(tmp_path, fake_e2e, field, value):
    def mutate(document):
        row = document["results"][0]
        (row if field == "steps" else row["recognition"])[field] = value

    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path)
    assert returncode == 1 and summary["passed"] is False


def test_metrics_do_not_add_quality_or_performance_thresholds(tmp_path, fake_e2e):
    def mutate(document):
        for row in document["results"]:
            row.update(steps=100000, wall_seconds=1000000)
            row["recognition"].update(screen_accuracy=0, unknown_rate=1)

    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path)
    assert returncode == 0 and summary["passed"] is True


def _to_baseline(document):
    for row in document["results"]:
        row["steps"] = regression.BASELINE_STEPS[row["task"]]
        row["recognition"]["screen_accuracy"] = regression.BASELINE_SCREEN_ACCURACY
        row["recognition"]["unknown_rate"] = regression.BASELINE_UNKNOWN_RATE


def test_lock_baseline_passes_on_historical_numbers(tmp_path, fake_e2e):
    fake_e2e.mutate = _to_baseline
    returncode, summary = _invoke(tmp_path, "--both", "--lock-baseline")
    assert returncode == 0 and summary["passed"] is True
    assert summary["lock_baseline"] is True
    for name in ("baseline", "nn"):
        run = summary["runs"][name]
        assert run["passed"] is True and run["errors"] == []
        for task in TASKS:
            assert run["tasks"][task]["steps"] == regression.BASELINE_STEPS[task]
            assert run["tasks"][task]["screen_accuracy"] == 1.0


@pytest.mark.parametrize("field,value", [
    ("steps", regression.BASELINE_STEPS["daily"] + 1),
    ("screen_accuracy", 0.99),
    ("unknown_rate", 0.01),
])
def test_lock_baseline_rejects_drift(tmp_path, fake_e2e, field, value):
    def mutate(document):
        _to_baseline(document)
        row = document["results"][0]
        (row if field == "steps" else row["recognition"])[field] = value

    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path, "--lock-baseline")
    assert returncode == 1 and summary["passed"] is False
    run = summary["runs"]["baseline"]
    assert run["passed"] is False
    assert any("baseline" in err for err in run["errors"])


def test_lock_baseline_off_by_default_allows_drift(tmp_path, fake_e2e):
    def mutate(document):
        _to_baseline(document)
        document["results"][0]["steps"] += 5

    fake_e2e.mutate = mutate
    returncode, summary = _invoke(tmp_path)
    assert returncode == 0 and summary["passed"] is True
    assert summary["lock_baseline"] is False
