"""train CLI 的 JSONL 导入集成测试；不触发真实训练。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

from astralpilot import cli
from astralpilot.learning import jsonl_dataset


def test_train_without_jsonl_preserves_original_command(monkeypatch):
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main(["train", "--data", "base", "--epochs", "2", "--batch-size", "4",
                     "--workers", "0", "--out", "models", "--device", "cpu"]) == 0

    run.assert_called_once_with(
        "-m", "astralpilot.perception.uinet.train",
        "--data", "base", "--epochs", "2", "--batch-size", "4", "--workers", "0",
        "--out", "models", "--device", "cpu",
    )


def test_train_forwards_require_val_coverage(monkeypatch):
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main(["train", "--data", "base", "--require-val-coverage"]) == 0

    command = run.call_args.args
    assert command[:2] == ("-m", "astralpilot.perception.uinet.train")
    assert command[-1] == "--require-val-coverage"


def test_train_imports_jsonl_and_appends_dataset_root(monkeypatch, tmp_path, capsys):
    imported = tmp_path / "imported"
    report = {"out": str(imported), "imported": 1, "dataset_check": {"loadable": True}}
    importer = Mock(return_value=report)
    run = Mock(return_value=0)
    monkeypatch.setattr(jsonl_dataset, "import_labels_jsonl", importer)
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main([
        "train", "--data", "base", "--jsonl", "one.jsonl", "two.jsonl",
        "--jsonl-out", str(imported), "--allow-jsonl-fixtures",
        "--epochs", "1", "--batch-size", "8", "--workers", "0",
        "--out", "models", "--device", "cpu",
    ]) == 0

    importer.assert_called_once_with(
        ["one.jsonl", "two.jsonl"], str(imported), allow_fixtures=True, check_dataset=True,
    )
    run.assert_called_once_with(
        "-m", "astralpilot.perception.uinet.train",
        "--data", "base", str(imported), "--epochs", "1", "--batch-size", "8", "--workers", "0",
        "--out", "models", "--device", "cpu",
    )
    output = json.loads(capsys.readouterr().out)
    assert output["jsonl_import"] == report


def test_jsonl_import_report_is_flushed_before_training(monkeypatch, tmp_path):
    imported = tmp_path / "imported"
    monkeypatch.setattr(jsonl_dataset, "import_labels_jsonl", Mock(return_value={"out": str(imported)}))
    monkeypatch.setattr(cli, "_py", Mock(return_value=0))
    output = Mock()
    monkeypatch.setattr("builtins.print", output)

    assert cli.main(["train", "--jsonl", "labels.jsonl", "--jsonl-out", str(imported)]) == 0

    assert output.call_args.kwargs["flush"] is True


def test_uinet_train_module_entry_has_no_runpy_warning():
    result = subprocess.run(
        [sys.executable, "-m", "astralpilot.perception.uinet.train", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    stderr = result.stderr.decode("utf-8", errors="replace")
    assert "found in sys.modules" not in stderr
    assert "unpredictable behaviour" not in stderr


def test_uinet_lazy_exports_remain_callable_after_first_access():
    code = (
        "from astralpilot.perception import uinet; "
        "assert uinet.TrainConfig.__name__ == 'TrainConfig'; "
        "assert callable(uinet.evaluate); "
        "assert callable(uinet.train)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


def test_train_rejects_jsonl_without_output_before_import_or_training(monkeypatch, capsys):
    importer = Mock(side_effect=AssertionError("unexpected import"))
    run = Mock(side_effect=AssertionError("unexpected training"))
    monkeypatch.setattr(jsonl_dataset, "import_labels_jsonl", importer)
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main(["train", "--jsonl", "labels.jsonl"]) == 2

    assert json.loads(capsys.readouterr().out)["error"] == "ValueError"
    importer.assert_not_called()
    run.assert_not_called()


def test_train_rejects_jsonl_output_without_input(monkeypatch, capsys):
    run = Mock(side_effect=AssertionError("unexpected training"))
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main(["train", "--jsonl-out", "imported"]) == 2

    assert json.loads(capsys.readouterr().out)["error"] == "ValueError"
    run.assert_not_called()


def test_train_import_failure_does_not_start_training(monkeypatch, tmp_path, capsys):
    importer = Mock(side_effect=jsonl_dataset.LabelImportError("画面哈希不符"))
    run = Mock(side_effect=AssertionError("unexpected training"))
    monkeypatch.setattr(jsonl_dataset, "import_labels_jsonl", importer)
    monkeypatch.setattr(cli, "_py", run)

    assert cli.main(["train", "--jsonl", "labels.jsonl", "--jsonl-out", str(tmp_path / "imported")]) == 1

    error = json.loads(capsys.readouterr().out)
    assert error == {"error": "LabelImportError", "message": "画面哈希不符"}
    run.assert_not_called()
