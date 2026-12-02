"""Git 配置缓存刷新 clean-room 对照实验的回归测试。"""

from __future__ import annotations

from pathlib import Path

from scripts.validate_peer_config_refresh import build_report, refresh_filemode


def test_refresh_replaces_stale_cache_and_is_idempotent(tmp_path: Path) -> None:
    report = build_report(tmp_path / "git_config")

    assert report["passed"] is True
    assert report["baseline"]["stale"] is True
    assert report["adapted"] == {"filemode": "false", "changed": False}
    assert report["idempotent"]["unchanged"] is True


def test_refresh_writes_missing_filemode_once(tmp_path: Path) -> None:
    path = tmp_path / "git_config"
    path.write_text("[core]\nbare = false\n", encoding="utf-8")

    first = refresh_filemode(path)
    second = refresh_filemode(path)

    assert first == {"filemode": "false", "changed": True}
    assert second == {"filemode": "false", "changed": False}


def test_refresh_adds_missing_core_section(tmp_path: Path) -> None:
    path = tmp_path / "git_config"
    path.write_text("[user]\nname = test\n", encoding="utf-8")

    result = refresh_filemode(path)

    assert result == {"filemode": "false", "changed": True}
    assert "name = test" in path.read_text(encoding="utf-8")
