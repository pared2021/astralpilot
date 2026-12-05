from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import audit_real_coverage, capture_real_frame


def _write_checklist(path: Path, labels: list[str]) -> None:
    path.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": label, "note": f"画面 {label}"} for label in labels],
    }, ensure_ascii=False), encoding="utf-8")


def _image(value: int) -> np.ndarray:
    return np.full((1080, 1920, 3), value, dtype=np.uint8)


def _save(corpus: Path, label: str, value: int, source_kind: str) -> dict:
    return capture_real_frame.save_capture(
        _image(value), corpus, label, source_kind=source_kind,
    )


def _pattern(seed: int) -> np.ndarray:
    image = np.full((1080, 1920, 3), 18, dtype=np.uint8)
    offset = (seed * 137) % 700
    cv2.rectangle(image, (80 + offset, 90), (520 + offset, 480), (40 + seed % 80, 120, 220), -1)
    cv2.circle(image, (1500 - offset, 700), 90 + seed * 3, (220, 60 + seed * 7 % 120, 40), -1)
    cv2.putText(image, f"UI-{seed}", (110, 900), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (230, 230, 230), 3)
    return image


def _save_image(corpus: Path, label: str, image: np.ndarray) -> dict:
    return capture_real_frame.save_capture(
        image, corpus, label, source_kind="offline_image",
    )


def _write_gui_report(path: Path, results: list[dict], preflight_checked: bool = True) -> None:
    path.write_text(json.dumps({
        "schema_version": 1,
        "results": results,
        "preflight_checked": preflight_checked,
        "preflight": {
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        } if preflight_checked else None,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }), encoding="utf-8")


def test_checklist_report_counts_only_confirmed_real_records(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login", "world"])
    corpus = tmp_path / "corpus"
    login = _save(corpus, "login", 10, "window_capture")
    world = _save(corpus, "world", 20, "offline_image")
    _save(corpus, "login", 15, "fixture")
    gui_report = tmp_path / "checklist_report.json"
    _write_gui_report(gui_report, [
        {"label": "login", "status": "captured", "path": login["path"],
         "sha256": login["sha256"], "source_kind": "window_capture", "confirmed": True},
        {"label": "world", "status": "captured", "path": world["path"],
         "sha256": world["sha256"], "source_kind": "offline_image", "confirmed": False},
    ])

    report = audit_real_coverage.audit_manifest_coverage(
        [corpus], checklist, checklist_reports=[gui_report],
    )

    assert report["confirmed_gui_records"] == 1
    assert report["unconfirmed_gui_records"] == 1
    assert report["filtered_unconfirmed_manifest_records"] == 1
    assert report["valid_real_records"] == 1
    assert report["real_unique_frames"] == 1
    assert report["targets_covered"] == 1
    assert report["missing_targets"] == ["world"]
    assert report["checklist_reports"] == [str(gui_report.resolve())]
    assert report["fixture_unique_frames"] == 1
    assert report["confirmed_gui_unique_frames"] == 1
    assert report["unconfirmed_gui_unique_frames"] == 1
    targets = {target["label"]: target for target in report["targets"]}
    assert targets["login"]["fixture_unique_frames"] == 1
    assert targets["login"]["confirmed_gui_frames"] == 1
    assert targets["login"]["unconfirmed_gui_frames"] == 0
    assert targets["world"]["fixture_unique_frames"] == 0
    assert targets["world"]["confirmed_gui_frames"] == 0
    assert targets["world"]["unconfirmed_gui_frames"] == 1
    assert report["error_count"] == 0


def test_checklist_report_requires_preflight_and_manifest_match(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    corpus = tmp_path / "corpus"
    login = _save(corpus, "login", 10, "window_capture")
    no_preflight = tmp_path / "no_preflight.json"
    _write_gui_report(no_preflight, [{
        "label": "login", "status": "captured", "path": login["path"],
        "sha256": login["sha256"], "source_kind": "window_capture", "confirmed": True,
    }], preflight_checked=False)

    report = audit_real_coverage.audit_manifest_coverage(
        [corpus], checklist, checklist_reports=[no_preflight],
    )
    assert report["real_unique_frames"] == 0
    assert report["error_count"] == 1
    assert "缺少通过的采集前检查" in report["errors"][0]["error"]

    missing = tmp_path / "missing.json"
    _write_gui_report(missing, [{
        "label": "login", "status": "captured", "path": str(tmp_path / "missing.png"),
        "sha256": "1" * 64, "source_kind": "window_capture", "confirmed": True,
    }])
    report = audit_real_coverage.audit_manifest_coverage(
        [corpus], checklist, checklist_reports=[missing],
    )
    assert report["real_unique_frames"] == 0
    assert report["error_count"] == 1
    assert "未在 manifest 中找到匹配记录" in report["errors"][0]["error"]


def test_cli_accepts_checklist_report_filter(tmp_path, capsys) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    corpus = tmp_path / "corpus"
    login = _save(corpus, "login", 10, "window_capture")
    gui_report = tmp_path / "checklist_report.json"
    _write_gui_report(gui_report, [{
        "label": "login", "status": "captured", "path": login["path"],
        "sha256": login["sha256"], "source_kind": "window_capture", "confirmed": True,
    }])
    out = tmp_path / "coverage.json"

    code = audit_real_coverage.main([
        "--manifest", str(corpus),
        "--checklist", str(checklist),
        "--checklist-report", str(gui_report),
        "--out", str(out),
    ])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert report["confirmed_gui_records"] == 1
    assert report["targets_covered"] == 1
    assert report["gate"]["passed"] is True
    assert "REPORT" in capsys.readouterr().out


def test_cli_accumulates_repeated_manifest_options(tmp_path, capsys) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login", "world"])
    first = tmp_path / "first"
    second = tmp_path / "second"
    _save(first, "login", 10, "window_capture")
    _save(second, "world", 20, "offline_image")
    out = tmp_path / "coverage.json"

    code = audit_real_coverage.main([
        "--manifest", str(first),
        "--manifest", str(second),
        "--checklist", str(checklist),
        "--out", str(out),
    ])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert report["manifests"] == [
        str((first / "manifest.json").resolve()),
        str((second / "manifest.json").resolve()),
    ]
    assert report["records_seen"] == 2
    assert report["valid_real_records"] == 2
    assert report["targets_covered"] == 2
    assert report["gate"]["passed"] is True
    assert "REPORT" in capsys.readouterr().out


def test_coverage_counts_real_unique_frames_and_excludes_fixture(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login", "world", "mail"])
    corpus = tmp_path / "corpus"
    _save(corpus, "login", 10, "offline_image")
    _save(corpus, "world", 20, "window_capture")
    _save(corpus, "mail", 30, "fixture")
    _save(corpus, "battle", 40, "offline_image")

    report = audit_real_coverage.audit_manifest_coverage([corpus], checklist)

    assert report["records_seen"] == 4
    assert report["valid_real_records"] == 2
    assert report["real_unique_frames"] == 2
    assert report["real_non_battle_unique_frames"] == 2
    assert report["window_capture_records"] == 1
    assert report["offline_image_records"] == 1
    assert report["excluded"] == {"fixture": 1, "unsupported_source": 0, "unknown_label": 1}
    assert report["targets_covered"] == 2
    assert report["targets_missing"] == 1
    assert report["missing_targets"] == ["mail"]
    assert [target["label"] for target in report["targets"]] == ["login", "world", "mail"]
    assert report["targets"][0]["source_kinds"] == ["offline_image"]
    assert report["targets"][1]["source_kinds"] == ["window_capture"]
    assert report["gate"]["passed"] is False
    assert report["real_non_battle_samples_added"] == 0
    assert report["game_window_connected"] is False
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent_to_game"] is False


def test_duplicate_real_records_count_once_and_can_pass(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    first = tmp_path / "first"
    second = tmp_path / "second"
    _save(first, "login", 10, "offline_image")
    _save(second, "login", 10, "offline_image")

    report = audit_real_coverage.audit_manifest_coverage([first, second], checklist)

    assert report["records_seen"] == 2
    assert report["valid_real_records"] == 2
    assert report["real_unique_frames"] == 1
    assert report["duplicate_records"] == 1
    assert report["targets"][0]["real_unique_frames"] == 1
    assert report["gate"]["passed"] is True


def test_hash_mismatch_missing_and_invalid_aspect_ratio_fail_gate(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login", "world", "map"])
    corpus = tmp_path / "corpus"
    login = _save(corpus, "login", 10, "offline_image")
    world = _save(corpus, "world", 20, "offline_image")
    Path(login["path"]).write_bytes(b"changed")
    Path(world["path"]).unlink()

    invalid = corpus / "map_invalid.png"
    image = np.zeros((768, 1024, 3), dtype=np.uint8)
    assert cv2.imwrite(str(invalid), image)
    manifest_path = corpus / capture_real_frame.MANIFEST_NAME
    manifest = capture_real_frame.load_manifest(manifest_path)
    manifest["frames"].append({
        "path": str(invalid.resolve()),
        "label": "map",
        "source_kind": "offline_image",
        "sha256": hashlib.sha256(invalid.read_bytes()).hexdigest(),
        "width": 1024,
        "height": 768,
    })
    capture_real_frame.write_manifest(manifest_path, manifest)

    report = audit_real_coverage.audit_manifest_coverage([corpus], checklist)

    assert report["error_count"] == 3
    assert report["real_unique_frames"] == 0
    assert report["targets_covered"] == 0
    assert report["gate"]["passed"] is False
    messages = "\n".join(item["error"] for item in report["errors"])
    assert "SHA-256 与 manifest 不一致" in messages
    assert "画面文件不存在" in messages
    assert "截图必须为 16:9" in messages


def test_cross_label_hash_conflict_is_excluded_from_both_targets(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login", "world"])
    first = tmp_path / "first"
    second = tmp_path / "second"
    _save(first, "login", 10, "offline_image")
    _save(second, "world", 10, "offline_image")

    report = audit_real_coverage.audit_manifest_coverage([first, second], checklist)

    assert report["real_unique_frames"] == 0
    assert report["targets_covered"] == 0
    assert report["missing_targets"] == ["login", "world"]
    assert len(report["conflicts"]) == 1
    assert report["conflicts"][0]["labels"] == ["login", "world"]
    assert report["gate"]["passed"] is False


def test_cli_writes_report_and_returns_gate_status(tmp_path, capsys) -> None:
    checklist = tmp_path / "checklist.json"
    labels = ["login", "main_menu", "world", "map", "daily_training", "mail"]
    _write_checklist(checklist, labels)
    corpus = tmp_path / "corpus"
    for index, label in enumerate(labels, start=10):
        _save(corpus, label, index, "offline_image")
    out = tmp_path / "coverage.json"

    code = audit_real_coverage.main([
        "--manifest", str(corpus),
        "--checklist", str(checklist),
        "--out", str(out),
    ])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 0
    assert report["targets_total"] == 6
    assert report["targets_covered"] == 6
    assert report["targets_missing"] == 0
    assert report["gate"]["passed"] is True
    assert "REPORT" in capsys.readouterr().out

    code = audit_real_coverage.main([
        "--manifest", str(corpus),
        "--checklist", str(checklist),
        "--min-per-target", "2",
        "--out", str(tmp_path / "coverage_strict.json"),
    ])
    assert code == 1


@pytest.mark.parametrize("value", [0, -1, True])
def test_min_per_target_must_be_positive_integer(tmp_path, value) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    with pytest.raises(ValueError, match="正整数"):
        audit_real_coverage.audit_manifest_coverage([tmp_path], checklist, min_per_target=value)


def test_near_duplicate_frames_count_as_one_independent_group(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    corpus = tmp_path / "corpus"
    base = _pattern(3)
    for index in range(6):
        near = cv2.convertScaleAbs(base, alpha=0.98 + index * 0.002, beta=index)
        noise = np.random.RandomState(index).normal(0, 1.5, near.shape)
        near = np.clip(near.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        _save_image(corpus, "login", near)

    report = audit_real_coverage.audit_manifest_coverage(
        [corpus], checklist, min_per_target=6, min_independent_groups=2,
    )

    target = report["targets"][0]
    assert target["real_unique_frames"] == 6
    assert target["real_independent_groups"] == 1
    assert target["independent_group_sizes"] == [6]
    assert target["independent_covered"] is False
    assert report["independent_missing_targets"] == ["login"]
    assert report["gate"]["passed"] is False


def test_distinct_structured_frames_form_independent_groups(tmp_path) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    corpus = tmp_path / "corpus"
    _save_image(corpus, "login", _pattern(2))
    _save_image(corpus, "login", _pattern(11))

    report = audit_real_coverage.audit_manifest_coverage(
        [corpus], checklist, min_independent_groups=2,
    )

    target = report["targets"][0]
    assert target["real_unique_frames"] == 2
    assert target["real_independent_groups"] == 2
    assert target["independent_group_sizes"] == [1, 1]
    assert target["independent_covered"] is True
    assert report["gate"]["passed"] is True


@pytest.mark.parametrize("value", [0, -1, True])
def test_min_independent_groups_must_be_positive_integer(tmp_path, value) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    with pytest.raises(ValueError, match="正整数"):
        audit_real_coverage.audit_manifest_coverage(
            [tmp_path], checklist, min_independent_groups=value,
        )


def test_cli_forwards_independent_group_gate(tmp_path, capsys) -> None:
    checklist = tmp_path / "checklist.json"
    _write_checklist(checklist, ["login"])
    corpus = tmp_path / "corpus"
    base = _pattern(5)
    for index in range(3):
        _save_image(corpus, "login", cv2.convertScaleAbs(base, alpha=0.99, beta=index))
    out = tmp_path / "coverage.json"

    code = audit_real_coverage.main([
        "--manifest", str(corpus),
        "--checklist", str(checklist),
        "--min-independent-groups", "2",
        "--out", str(out),
    ])

    report = json.loads(out.read_text(encoding="utf-8"))
    assert code == 1
    assert report["targets"][0]["real_independent_groups"] == 1
    assert report["gate"]["min_independent_groups"] == 2
    assert report["gate"]["passed"] is False
    assert "REPORT" in capsys.readouterr().out


def test_save_capture_disambiguates_identical_timestamps(tmp_path, monkeypatch) -> None:
    class _FrozenDatetime:
        @staticmethod
        def now(tz=None):
            return datetime(2026, 12, 5, 1, 45, 15, 997225, tzinfo=timezone.utc)

    monkeypatch.setattr(capture_real_frame, "datetime", _FrozenDatetime)

    first = capture_real_frame.save_capture(
        _pattern(1), tmp_path, "login", source_kind="offline_image",
    )
    second = capture_real_frame.save_capture(
        _pattern(2), tmp_path, "login", source_kind="offline_image",
    )

    assert first["written"] is True
    assert second["written"] is True
    assert first["path"] != second["path"]
    assert Path(second["path"]).is_file()
    assert Path(second["path"]).name.endswith("_1.png")
