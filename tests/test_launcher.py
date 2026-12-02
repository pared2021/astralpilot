from __future__ import annotations

from pathlib import Path

from astralpilot import launcher

ROOT = Path(__file__).resolve().parents[1]


def test_launcher_reports_missing_modules(monkeypatch) -> None:
    monkeypatch.setattr(
        launcher.importlib.util,
        "find_spec",
        lambda name: None if name == "PySide6" else object(),
    )

    problems = launcher.environment_problems()

    assert problems == ["缺少依赖：PySide6"]


def test_launcher_check_passes_without_starting_gui(monkeypatch, capsys) -> None:
    monkeypatch.setattr(launcher, "environment_problems", lambda: [])

    assert launcher.main(["--check"]) == 0

    output = capsys.readouterr().out
    assert "AstralPilot launcher check: PASS" in output


def test_batch_launcher_uses_project_directory_and_python_fallback() -> None:
    content = (ROOT / "start_astralpilot.bat").read_text(encoding="utf-8")

    assert 'cd /d "%~dp0"' in content
    assert 'set "PYTHON=py -3"' in content
    assert 'if errorlevel 1 set "PYTHON=python"' in content
    assert "%PYTHON% -m astralpilot.launcher %*" in content
    assert "pause" in content
