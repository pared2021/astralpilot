"""在可见 GUI 中验证按画面来源导出已保存 human 标注；使用隔离夹具。"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402


def _process(app, count: int = 10) -> None:
    for _ in range(count):
        app.processEvents()
        time.sleep(0.02)


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证 GUI 已保存人工标注按来源导出")
    parser.add_argument("--out-dir", default="data/reports/iteration84_saved_label_export")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "experience.db").exists():
        out_dir = out_dir / f"run_{time.time_ns()}"
        out_dir.mkdir(parents=True, exist_ok=True)

    import cv2
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from astralpilot.gui.app import create_app
    from astralpilot.gui.context import GuiContext
    from astralpilot.gui.pages import labeling as labeling_module
    from astralpilot.memory.experience import ExperienceStore, LabelRecord
    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    images = {}
    for label in ("login", "world", "main_menu", "battle"):
        env.force_screen(label)
        images[label] = env.render()

    queue_dir = out_dir / "frames" / "unknown"
    queue_dir.mkdir(parents=True, exist_ok=True)
    fixtures = {
        "checklist_login.png": ("login", {
            "origin": "checklist_capture", "primary": "login", "candidate_labels": ["login"],
        }),
        "checklist_world.png": ("world", {
            "origin": "checklist_capture", "primary": "world", "candidate_labels": ["world"],
        }),
        "reject_battle.png": ("battle", {
            "primary": "battle", "candidate_labels": ["battle"], "gate": "识别门禁拒绝：fixture",
        }),
        "ordinary_menu.png": ("main_menu", None),
    }
    for name, (label, sidecar) in fixtures.items():
        if not cv2.imwrite(str(queue_dir / name), images[label]):
            raise RuntimeError(f"夹具写入失败：{name}")
        if sidecar is not None:
            (queue_dir / name).with_suffix(".json").write_text(
                json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
            )

    store = ExperienceStore(out_dir / "experience.db")
    label_ids = {}
    for name, (label, _sidecar) in fixtures.items():
        label_ids[name] = store.add_label(LabelRecord(
            frame_path=str(queue_dir / name), screen_id=label, labels=label,
            kind="human", teacher="gui", meta={"fixture": True},
        ))
    consumed_id = label_ids["reject_battle.png"]
    store.mark_labels_consumed([consumed_id])
    store.add_label(LabelRecord(
        frame_path=str(queue_dir / "ordinary_menu.png"), screen_id="main_menu",
        labels="main_menu", kind="pseudo", teacher="fixture",
    ))
    outside = out_dir / "outside_queue.png"
    if not cv2.imwrite(str(outside), images["world"]):
        raise RuntimeError("目录外夹具写入失败")
    store.add_label(LabelRecord(
        frame_path=str(outside), screen_id="world", labels="world", kind="human", teacher="gui",
    ))
    before = store.label_stats()

    ctx = GuiContext()
    ctx.store.close()
    ctx.store = store
    ctx.cfg.set("engine.frame_dump_dir", str(out_dir / "frames"))
    app, window = create_app(ctx)
    window.resize(1360, 900)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window.switch_to_index(4)
    page = window.labeling
    original_resolve = labeling_module.resolve

    def isolated_resolve(value):
        return out_dir / "exports" if value == "data/reports" else original_resolve(value)

    labeling_module.resolve = isolated_resolve
    cleanup_state = {"done": False}

    def cleanup() -> None:
        if cleanup_state["done"]:
            return
        cleanup_state["done"] = True
        labeling_module.resolve = original_resolve
        window.close()
        app.quit()
        app.processEvents()
        store.close()

    atexit.register(cleanup)
    _process(app)
    if page.thumbs.count() != 4:
        raise RuntimeError(f"待标注夹具数量异常：{page.thumbs.count()}")

    page.source_filter.setCurrentIndex(page.source_filter.findData("checklist"))
    page.hide_saved.setChecked(True)
    _process(app)
    if page.thumbs.count() != 0:
        raise RuntimeError("隐藏已保存夹具后列表不是空")
    QTest.mouseClick(page.btn_export_saved, Qt.LeftButton)
    _process(app)
    report = page.last_export_report
    if report is None:
        raise RuntimeError(f"点击导出后未生成报告：{page.export_hint.text()}")
    if report["written"] != 2:
        raise RuntimeError(f"清单来源导出条数异常：{report['written']}")
    expected_ids = {label_ids["checklist_login.png"], label_ids["checklist_world.png"]}
    if set(report["label_ids"]) != expected_ids:
        raise RuntimeError(f"清单来源导出 ID 异常：{report['label_ids']}")
    exported = Path(report["out"])
    records = _read_jsonl(exported)
    if {record["id"] for record in records} != expected_ids:
        raise RuntimeError("JSONL 内容与报告 ID 不一致")
    if any(record["kind"] != "human" for record in records):
        raise RuntimeError("JSONL 包含非 human 记录")
    for record in records:
        frame = Path(record["frame_path"])
        if frame.parent.resolve() != queue_dir.resolve() or not frame.name.startswith("checklist_"):
            raise RuntimeError(f"JSONL 包含其他来源画面：{frame}")
        if record["frame_sha256"] != hashlib.sha256(frame.read_bytes()).hexdigest():
            raise RuntimeError(f"画面 SHA-256 不匹配：{frame}")
    if report["out_sha256"] != hashlib.sha256(exported.read_bytes()).hexdigest():
        raise RuntimeError("导出文件 SHA-256 不匹配")
    if page.source_filter.currentData() != "checklist" or not page.hide_saved.isChecked():
        raise RuntimeError("导出操作修改了来源或隐藏筛选状态")
    if store.label_stats() != before:
        raise RuntimeError("导出操作修改了数据库标注状态")

    page.verticalScrollBar().setValue(0)
    window.raise_()
    window.activateWindow()
    _process(app)
    screenshot = out_dir / "saved_export_result.png"
    if not app.primaryScreen().grabWindow(window.winId()).save(str(screenshot)):
        raise RuntimeError("导出结果截图保存失败")

    page.source_filter.setCurrentIndex(page.source_filter.findData("all"))
    page.hide_saved.setChecked(False)
    _process(app)
    QTest.mouseClick(page.btn_export_saved, Qt.LeftButton)
    _process(app)
    all_report = page.last_export_report
    if all_report is None or all_report["written"] != 4:
        raise RuntimeError(f"全部来源导出条数异常：{all_report}")
    if consumed_id not in all_report["label_ids"]:
        raise RuntimeError("全部来源导出遗漏已消费 human 记录")
    all_records = _read_jsonl(Path(all_report["out"]))
    if any(record["kind"] != "human" for record in all_records):
        raise RuntimeError("全部来源导出包含 pseudo 或 rejected 记录")
    if any(Path(record["frame_path"]).resolve() == outside.resolve() for record in all_records):
        raise RuntimeError("全部来源导出包含待标注目录外画面")
    if store.label_stats() != before:
        raise RuntimeError("第二次导出修改了数据库标注状态")

    payload = {
        "checklist_written": report["written"],
        "checklist_label_ids": report["label_ids"],
        "checklist_export_path": str(exported),
        "checklist_export_bytes": exported.stat().st_size,
        "checklist_export_sha256": report["out_sha256"],
        "all_written": all_report["written"],
        "all_label_ids": all_report["label_ids"],
        "all_export_path": all_report["out"],
        "all_export_sha256": all_report["out_sha256"],
        "consumed_human_included": True,
        "pseudo_excluded": True,
        "outside_queue_excluded": True,
        "hide_saved_ignored": True,
        "filter_unchanged": True,
        "database_unchanged": True,
        "screenshot": str(screenshot),
        "screenshot_bytes": screenshot.stat().st_size,
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "note": "画面与标注均为隔离 mockgame 夹具，不计入真实游戏语料",
    }
    (out_dir / "saved_label_export_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
