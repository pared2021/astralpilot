"""ExperienceStore 只读模式回归测试。"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from astralpilot.memory.experience import ExperienceStore, LabelRecord


def test_read_only_stats_do_not_modify_database(tmp_path: Path) -> None:
    path = tmp_path / "experience.db"
    writer = ExperienceStore(path)
    writer.add_label(LabelRecord(
        frame_path=str(tmp_path / "frame.png"),
        screen_id="world",
        labels="world",
        kind="human",
    ))
    writer.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    reader = ExperienceStore(path, read_only=True)
    try:
        assert reader.stats()["label_rows"] == 1
        assert reader.label_stats()["total"] == 1
        with pytest.raises(sqlite3.OperationalError):
            reader.add_label(LabelRecord(
                frame_path=str(tmp_path / "other.png"),
                screen_id="world",
                labels="world",
                kind="human",
            ))
    finally:
        reader.close()

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_read_only_missing_database_is_not_created(tmp_path: Path) -> None:
    path = tmp_path / "missing" / "experience.db"

    with pytest.raises(sqlite3.OperationalError):
        ExperienceStore(path, read_only=True)

    assert not path.exists()
    assert not path.parent.exists()
