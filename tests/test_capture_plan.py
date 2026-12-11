"""采集计划的契约测试。

关键契约：**生成的清单必须能被既有采集脚本直接消费**
（scripts/capture_real_checklist.load_checklist 的 schema 校验），
否则"一键采集"就是空话。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6", reason="GUI extra is not installed")

from astralpilot.perception.capture_plan import build_plan, render_plan_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_plan_reports_real_asset_gaps() -> None:
    plan = build_plan(ROOT)
    summary = plan["summary"]
    assert summary["screens_total"] > 0
    assert summary["screens_needing_capture"] >= 0
    assert summary["real_template_files_total"] >= 0
    # 界面图里的 real 锚点数量必须与磁盘上的真实模板对得上（不多不少地都是个事实）
    rows = {row["screen_id"]: row for row in plan["rows"]}
    for screen_id, row in rows.items():
        assert row["real_template_count"] == len(row["real_template_files"])
        if row["real_anchors"]:
            assert not row["needs_capture"] or row["captured_frames"] < 5


def test_generated_checklist_is_consumable_by_capture_tool(tmp_path) -> None:
    """生成的清单必须通过既有采集脚本的 schema 校验。"""
    from scripts.capture_real_checklist import load_checklist

    plan = build_plan(ROOT)
    path = tmp_path / "checklist.json"
    path.write_text(json.dumps(plan["checklist"], ensure_ascii=False), encoding="utf-8")
    screens = load_checklist(path)
    assert screens, "采集清单不能为空"
    labels = {item["label"] for item in screens}
    expected = {row["screen_id"] for row in plan["rows"] if row["needs_capture"]}
    assert labels == expected


def test_render_plan_text_mentions_counts() -> None:
    plan = build_plan(ROOT)
    text = render_plan_text(plan, limit=5)
    assert "界面总数" in text
    assert str(plan["summary"]["screens_total"]) in text


def test_gui_button_writes_plan_and_audit(qapp, tmp_path, monkeypatch) -> None:
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    from astralpilot.gui import first_screen as fs
    from astralpilot.gui.app import _register_cjk_fonts

    app = QApplication.instance() or QApplication([])
    _register_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei", 10))
    monkeypatch.setattr(fs.QMessageBox, "information", staticmethod(lambda *a, **k: None))

    win = fs.FirstScreenWindow(source=fs.WindowObservationSource(),
                               recognizer=fs.SceneRecognizer(),
                               audit_path=tmp_path / "audit.jsonl")
    # 输出到临时目录：不许把产物写进仓库（否则每次回归都会弄脏工作树）
    repo_plan = Path("data/reports/round08/real_capture_plan.json")
    before = repo_plan.read_bytes() if repo_plan.is_file() else None
    win.on_capture_plan(out_dir=tmp_path)
    after = repo_plan.read_bytes() if repo_plan.is_file() else None
    assert before == after, "采集计划不得改写仓库里的已入库产物"
    app.processEvents()
    assert "缺真实素材" in win.lb_state.text()
    assert (tmp_path / "real_capture_plan.json").is_file()
    assert (tmp_path / "real_capture_checklist.generated.json").is_file()
    events = [json.loads(line) for line
              in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(event["event"] == "capture_plan" for event in events)
    win.close()
