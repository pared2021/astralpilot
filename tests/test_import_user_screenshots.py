"""用户提供的真实截图批量导入测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import import_user_screenshots as importer
from scripts import preflight_user_screenshot_batch as preflight


@pytest.fixture(autouse=True)
def isolated_import_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(importer, "IMPORT_LOCK", tmp_path / "import.lock")


def _image(seed: int, width: int = 1365, height: int = 768) -> np.ndarray:
    image = np.full((height, width, 3), 20, dtype=np.uint8)
    cv2.rectangle(image, (30 + seed * 20, 40), (260 + seed * 20, 300), (40, 120, 220), -1)
    cv2.putText(image, f"MAIL-{seed}", (50, 500), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (230, 230, 230), 2)
    return image


def _save(root: Path, name: str, seed: int, width: int = 1365, height: int = 768) -> Path:
    path = root / name
    assert cv2.imwrite(str(path), _image(seed, width, height))
    return path


def _preflight(tmp_path: Path, images: list[Path], label: str) -> Path:
    manifest_path = tmp_path / f"batch_manifest_{label}_{len(list(tmp_path.glob('batch_manifest_*.json')))}.json"
    manifest = {
        "schema_version": 1,
        "mode": "user_screenshot_batch",
        "batch_id": manifest_path.stem,
        "session_id": f"session-{label}",
        "material_type": "real",
        "capture_type": "screenshot",
        "collected_at": "2026-11-28T10:00:00Z",
        "game_version": "4.0.3",
        "environment": {
            "windows_version": "10.0.26340",
            "dpi": 96,
            "hdr": False,
            "window_mode": "borderless",
            "resolution": [1920, 1080],
            "fps": None,
        },
        "source": {"collector": "user-a", "method": "manual_screenshot", "task_intent": label},
        "license": "user-provided-local-only",
        "privacy": "contains_account_info",
        "upload_allowed": False,
        "user_attested_real": True,
        "annotators": ["user-a", "user-b"],
        "disagreements": [],
        "frames": [
            {
                "path": image.name,
                "label": label,
                "captured_at": "2026-11-28T10:00:01Z",
                "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                "annotations": [
                    {"annotator": "user-a", "label": label},
                    {"annotator": "user-b", "label": label},
                ],
            }
            for image in images
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path = tmp_path / f"preflight_{label}_{len(list(tmp_path.glob('preflight_*.json')))}.json"
    report = preflight.preflight_user_screenshot_batch(
        manifest_path,
        checklist_path=Path(__file__).resolve().parents[1] / "assets/real_capture_checklist.example.json",
        registry_root=tmp_path,
        import_root=tmp_path / "imports",
    )
    assert report["ready_for_real_import"] is True, report["errors"]
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def _paths(tmp_path: Path, images: list[Path] | None = None, label: str = "mail") -> dict[str, Path]:
    return {
        "corpus_dir": tmp_path / "corpus",
        "jsonl_path": tmp_path / "mail.jsonl",
        "dataset_dir": tmp_path / "dataset",
        "out_report_path": tmp_path / "import_report.json",
        "preflight_report_path": _preflight(tmp_path, images, label) if images else None,
    }


def test_user_screenshots_are_normalized_and_imported(tmp_path: Path) -> None:
    first = _save(tmp_path, "mail_a.png", 1)
    second = _save(tmp_path, "mail_b.png", 2, 1920, 1080)

    result = importer.import_user_screenshots(
        [first, second],
        label="mail",
        provenance="用户手动提供两张邮件界面截图",
        **_paths(tmp_path, [first, second], "mail"),
    )

    assert result["imported"] == 2
    assert result["fixture"] is False
    assert result["dataset"]["dataset_check"]["loadable"] is True
    records = [
        json.loads(line)
        for line in Path(result["jsonl_path"]).read_text(encoding="utf-8").splitlines()
    ]
    assert [record["meta"]["transform"]["type"] for record in records] == ["resize", "none"]
    assert all(record["meta"]["user_attested_real"] is True for record in records)
    assert all(record["meta"]["fixture"] is False for record in records)
    assert records[0]["meta"]["source_sha256"] == hashlib.sha256(first.read_bytes()).hexdigest()
    manifest = json.loads((tmp_path / "corpus/manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["frames"]) == 2
    assert all(frame["source_kind"] == "offline_image" for frame in manifest["frames"])
    assert result["input_controller_created"] is False
    assert result["keyboard_mouse_input_sent"] is False
    assert result["preflight_report"]["path"].endswith(".json")
    assert all(record["meta"]["preflight_report_sha256"] == result["preflight_report"]["sha256"] for record in records)


def test_fixture_import_is_structured_and_excluded_from_real_coverage(tmp_path: Path) -> None:
    image = _save(tmp_path, "fixture_mail.png", 3)
    checklist = tmp_path / "checklist.json"
    checklist.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": "mail", "note": "邮件"}],
    }), encoding="utf-8")

    result = importer.import_user_screenshots(
        [image],
        label="mail",
        provenance="test-only fixture",
        checklist_path=checklist,
        fixture=True,
        **_paths(tmp_path),
    )

    assert result["fixture"] is True
    record = json.loads((tmp_path / "mail.jsonl").read_text(encoding="utf-8"))
    assert record["meta"]["fixture"] is True
    assert record["meta"]["source_kind"] == "fixture"
    manifest = json.loads((tmp_path / "corpus/manifest.json").read_text(encoding="utf-8"))
    assert manifest["frames"][0]["source_kind"] == "fixture"

    from scripts.audit_real_coverage import audit_manifest_coverage
    audit = audit_manifest_coverage([tmp_path / "corpus"], checklist)
    assert audit["real_unique_frames"] == 0
    assert audit["fixture_unique_frames"] == 1


def test_real_import_requires_provenance(tmp_path: Path) -> None:
    image = _save(tmp_path, "mail.png", 4)
    with pytest.raises(ValueError, match="来源声明"):
        importer.import_user_screenshots(
            [image], label="mail", provenance="", **_paths(tmp_path, [image], "mail"),
        )
    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_label_must_be_registered(tmp_path: Path) -> None:
    image = _save(tmp_path, "mail.png", 5)
    with pytest.raises(ValueError, match="白名单"):
        importer.import_user_screenshots(
            [image], label="not_registered", provenance="用户提供", **_paths(tmp_path, [image], "mail"),
        )


def test_existing_capture_label_conflict_is_rejected_before_publish(tmp_path: Path) -> None:
    image = _save(tmp_path, "mail.png", 6)
    importer.import_user_screenshots(
        [image], label="mail", provenance="用户提供邮件截图", **_paths(tmp_path, [image], "mail"),
    )
    manifest_before = (tmp_path / "corpus/manifest.json").read_bytes()
    second_paths = {
        "corpus_dir": tmp_path / "corpus",
        "jsonl_path": tmp_path / "second.jsonl",
        "dataset_dir": tmp_path / "second_dataset",
        "out_report_path": tmp_path / "second_report.json",
        "preflight_report_path": _preflight(tmp_path, [image], "sign_in"),
    }

    with pytest.raises(ValueError, match="标签或来源不同"):
        importer.import_user_screenshots(
            [image], label="sign_in", provenance="用户提供签到截图", **second_paths,
        )

    assert (tmp_path / "corpus/manifest.json").read_bytes() == manifest_before
    assert not (tmp_path / "second.jsonl").exists()
    assert not (tmp_path / "second_dataset").exists()


def test_failure_after_capture_rolls_back_manifest_and_files(tmp_path: Path, monkeypatch) -> None:
    image = _save(tmp_path, "mail.png", 7)

    def fail_import(*args, **kwargs):
        raise RuntimeError("dataset publication failed")

    monkeypatch.setattr(importer, "import_labels_jsonl", fail_import)
    with pytest.raises(RuntimeError, match="dataset publication failed"):
        importer.import_user_screenshots(
            [image], label="mail", provenance="用户提供邮件截图", **_paths(tmp_path, [image], "mail"),
        )

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "mail.jsonl").exists()
    assert not (tmp_path / "dataset").exists()
    assert not (tmp_path / "import_report.json").exists()


def test_real_import_requires_preflight_report(tmp_path: Path) -> None:
    image = _save(tmp_path, "mail.png", 9)
    paths = _paths(tmp_path)
    paths.pop("preflight_report_path")

    with pytest.raises(ValueError, match="批次预检报告"):
        importer.import_user_screenshots(
            [image], label="mail", provenance="用户提供邮件截图", **paths,
        )

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_tampered_preflight_report_is_rejected_before_publish(tmp_path: Path) -> None:
    image = _save(tmp_path, "mail.png", 10)
    paths = _paths(tmp_path, [image], "mail")
    report_path = Path(paths["preflight_report_path"])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["ready_for_real_import"] = False
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    with pytest.raises(ValueError, match="预检报告"):
        importer.import_user_screenshots(
            [image], label="mail", provenance="用户提供邮件截图", **paths,
        )

    assert not (tmp_path / "corpus").exists()
    assert not (tmp_path / "dataset").exists()


def test_cli_requires_explicit_real_attestation(tmp_path: Path, capsys) -> None:
    image = _save(tmp_path, "mail.png", 8)
    paths = _paths(tmp_path)
    code = importer.main([
        "--image", str(image),
        "--label", "mail",
        "--provenance", "用户提供邮件截图",
        "--corpus-dir", str(paths["corpus_dir"]),
        "--jsonl", str(paths["jsonl_path"]),
        "--dataset-dir", str(paths["dataset_dir"]),
        "--out-report", str(paths["out_report_path"]),
    ])

    assert code == 1
    assert "user-provided-real" in capsys.readouterr().out
