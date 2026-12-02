from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest

pytest.importorskip("PySide6", reason="GUI extra is not installed")
pytest.importorskip("qfluentwidgets", reason="GUI extra is not installed")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from astralpilot.gui.app import _register_cjk_fonts  # noqa: E402
from astralpilot.gui.bridge import BusBridge  # noqa: E402
from astralpilot.gui.pages.experience import ExperiencePage  # noqa: E402
from astralpilot.memory.experience import ExperienceStore, LabelRecord  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    yield app
    app.quit()
    app.processEvents()


@pytest.fixture
def experience_page(qapp, tmp_path):
    store = ExperienceStore(tmp_path / "experience.db")
    ctx = SimpleNamespace(
        store=store,
        engine=None,
        graph=SimpleNamespace(ids=lambda: ["battle", "phone_menu", "main_menu"]),
    )
    page = ExperiencePage(ctx, BusBridge())
    page.resize(1100, 900)
    page.show()
    qapp.processEvents()
    yield page, store, tmp_path, qapp
    page.close()
    page.deleteLater()
    store.close()
    qapp.processEvents()


def _add_label(store: ExperienceStore, root: Path, screen_id: str, kind: str,
               meta: dict | None = None, valid_frame: bool = False) -> int:
    frame = root / f"{kind}_{screen_id}_{store.label_stats()['total']}.png"
    if valid_frame:
        image = np.full((90, 160, 3), (20, 40, 60), dtype=np.uint8)
        assert cv2.imwrite(str(frame), image)
    else:
        frame.write_bytes(b"label frame")
    return store.add_label(LabelRecord(
        frame_path=str(frame),
        screen_id=screen_id,
        labels=screen_id,
        kind=kind,
        teacher="gui" if kind == "human" else "template",
        confidence=1.0 if kind == "human" else 0.91,
        meta=meta,
    ))


def _table_texts(page: ExperiencePage) -> list[list[str]]:
    return [
        [page.pending_table.item(r, c).text() for c in range(page.pending_table.columnCount())]
        for r in range(page.pending_table.rowCount())
    ]


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_pending_table_excludes_rejected_and_consumed_and_shows_evidence(experience_page) -> None:
    page, store, root, _ = experience_page
    human = _add_label(store, root, "battle", "human", {
        "rejection": {"nn": {"known": False, "ood_score": 0.4862}},
    })
    _add_label(store, root, "phone_menu", "pseudo")
    _add_label(store, root, "battle", "rejected", {
        "rejection": {"nn": {"known": False, "ood_score": 0.9}},
    })
    consumed = _add_label(store, root, "main_menu", "human")
    store.mark_labels_consumed([consumed])

    page.refresh()

    rows = _table_texts(page)
    assert len(rows) == 2
    assert "待处理 2 条（共 2 条）" in page.pending_summary.text()
    battle = next(row for row in rows if row[2] == "battle")
    assert battle[0] == str(human)
    assert battle[1] == "人工"
    assert battle[3] == "battle"
    assert battle[4] == "1.000"
    assert battle[5] == "AI 熟悉=False / 陌生度=0.4862"
    assert all(row[2] != "main_menu" for row in rows)

    page.pending_screen_combo.setCurrentText("main_menu")
    assert _table_texts(page) == []
    assert "待处理 0 条" in page.pending_summary.text()


def test_pending_filters_combine_and_survive_refresh(experience_page) -> None:
    page, store, root, _ = experience_page
    _add_label(store, root, "battle", "human")
    _add_label(store, root, "phone_menu", "pseudo")
    page.refresh()

    page.pending_kind_combo.setCurrentIndex(page.pending_kind_combo.findData("human"))
    assert [row[2] for row in _table_texts(page)] == ["battle"]

    page.pending_screen_combo.setCurrentText("phone_menu")
    assert _table_texts(page) == []
    assert "待处理 0 条" in page.pending_summary.text()

    page.pending_kind_combo.setCurrentIndex(page.pending_kind_combo.findData("all"))
    assert [row[2] for row in _table_texts(page)] == ["phone_menu"]

    page.refresh()
    assert page.pending_kind_combo.currentText() == "全部来源"
    assert page.pending_kind_combo.currentData() == "all"
    assert page.pending_screen_combo.currentText() == "phone_menu"
    assert [row[2] for row in _table_texts(page)] == ["phone_menu"]


def test_pending_table_reports_malformed_meta_without_hiding_label(experience_page) -> None:
    page, store, root, _ = experience_page
    label_id = _add_label(store, root, "battle", "human")
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE labels SET meta=? WHERE id=?", ("{broken", label_id))

    page.refresh()

    rows = _table_texts(page)
    assert len(rows) == 1
    assert rows[0][2] == "battle"
    assert "证据读取失败" in rows[0][5]
    assert "JSONDecodeError" in rows[0][5]

    page.pending_table.selectRow(0)
    assert "证据读取失败" in page.detail_meta.toPlainText()


def test_selected_label_detail_shows_frame_and_full_metadata(experience_page) -> None:
    page, store, root, _ = experience_page
    meta = {
        "rejection": {
            "source_sha256": "abc123",
            "nn": {"known": False, "ood_score": 0.4862},
            "gate": "识别门禁拒绝",
        },
    }
    _add_label(store, root, "battle", "human", meta, valid_frame=True)
    page.refresh()

    page.pending_table.selectRow(0)

    pixmap = page.detail_preview.pixmap()
    assert pixmap is not None and not pixmap.isNull()
    assert "human_battle" in page.detail_path.text()
    assert json.loads(page.detail_meta.toPlainText()) == meta


def test_selected_label_missing_frame_is_visible_and_keeps_metadata(experience_page) -> None:
    page, store, root, _ = experience_page
    meta = {"rejection": {"nn": {"known": False, "ood_score": 0.7}}}
    _add_label(store, root, "battle", "human", meta)
    page.refresh()

    page.pending_table.selectRow(0)

    assert "图片读取失败" in page.detail_preview.text()
    assert json.loads(page.detail_meta.toPlainText()) == meta


def test_filtering_clears_selected_label_detail(experience_page) -> None:
    page, store, root, _ = experience_page
    _add_label(store, root, "battle", "human", valid_frame=True)
    page.refresh()
    page.pending_table.selectRow(0)
    assert page.detail_preview.pixmap() is not None

    page.pending_screen_combo.setCurrentText("main_menu")

    assert page.pending_table.rowCount() == 0
    assert page.detail_preview.text() == "选择左侧标注以预览"
    pixmap = page.detail_preview.pixmap()
    assert pixmap is None or pixmap.isNull()
    assert page.detail_path.text() == "画面文件：—"


def test_export_pending_jsonl_respects_filters_and_preserves_hashes(experience_page) -> None:
    page, store, root, _ = experience_page
    meta = {"rejection": {"nn": {"known": False, "ood_score": 0.4862}}}
    human = _add_label(store, root, "battle", "human", meta, valid_frame=True)
    _add_label(store, root, "phone_menu", "pseudo", valid_frame=True)
    _add_label(store, root, "battle", "rejected", valid_frame=True)
    consumed = _add_label(store, root, "main_menu", "human", valid_frame=True)
    store.mark_labels_consumed([consumed])
    page.refresh()
    page.pending_kind_combo.setCurrentIndex(page.pending_kind_combo.findData("human"))
    page.pending_screen_combo.setCurrentText("battle")
    out = root / "export" / "labels.jsonl"

    report = page._export_pending(out)

    assert report is not None
    assert report["written"] == 1
    assert report["label_ids"] == [human]
    assert report["missing_frames"] == []
    assert report["consumed"] is False
    records = _read_jsonl(out)
    assert len(records) == 1
    record = records[0]
    assert record["id"] == human
    assert record["kind"] == "human"
    assert record["screen_id"] == "battle"
    assert record["labels"] == ["battle"]
    assert record["meta"] == meta
    frame = Path(record["frame_path"])
    assert record["frame_sha256"] == hashlib.sha256(frame.read_bytes()).hexdigest()
    assert report["out_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert store.label_stats()["pending"] == 2
    assert "已导出 1 条" in page.export_hint.text()


def test_export_pending_jsonl_reports_missing_frame_without_consuming(experience_page) -> None:
    page, store, root, _ = experience_page
    label_id = _add_label(store, root, "battle", "human")
    Path(store.pending_labels()[0]["frame_path"]).unlink()
    page.refresh()
    out = root / "missing.jsonl"

    report = page._export_pending(out)

    assert report is not None
    assert report["written"] == 0
    assert report["label_ids"] == []
    assert report["missing_frames"][0]["id"] == label_id
    assert out.read_text(encoding="utf-8") == ""
    assert store.label_stats()["pending"] == 1
    assert "缺失 1 条" in page.export_hint.text()


def test_export_pending_jsonl_preserves_malformed_meta_error(experience_page) -> None:
    page, store, root, _ = experience_page
    label_id = _add_label(store, root, "battle", "human", valid_frame=True)
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE labels SET meta=? WHERE id=?", ("{broken", label_id))
    page.refresh()
    out = root / "malformed.jsonl"

    report = page._export_pending(out)

    assert report is not None and report["written"] == 1
    record = _read_jsonl(out)[0]
    assert "JSONDecodeError" in record["meta"]["_parse_error"]
    assert store.label_stats()["pending"] == 1


def test_pending_table_database_failure_is_visible(experience_page, monkeypatch) -> None:
    page, store, _, _ = experience_page
    monkeypatch.setattr(
        store,
        "pending_labels",
        Mock(side_effect=RuntimeError("database unavailable")),
    )

    page.refresh()

    assert page.pending_table.rowCount() == 0
    assert "待处理标注读取失败" in page.pending_summary.text()
    assert "database unavailable" in page.pending_summary.text()
