"""用户真实截图批次只读预检测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import preflight_user_screenshot_batch as preflight


def _image(seed: int, width: int = 1365, height: int = 768) -> np.ndarray:
    image = np.full((height, width, 3), 20, dtype=np.uint8)
    cv2.rectangle(image, (30 + seed * 20, 40), (260 + seed * 20, 300), (40, 120, 220), -1)
    cv2.putText(image, f"MAIL-{seed}", (50, 500), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (230, 230, 230), 2)
    return image


def _save(root: Path, name: str, seed: int) -> Path:
    path = root / name
    assert cv2.imwrite(str(path), _image(seed))
    return path


def _checklist(root: Path) -> Path:
    path = root / "checklist.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "screens": [
            {"label": "mail", "note": "邮件"},
            {"label": "sign_in", "note": "签到"},
        ],
    }), encoding="utf-8")
    return path


def _batch(tmp_path: Path, *, material_type: str = "real") -> tuple[Path, Path, Path]:
    batch = tmp_path / "registry" / "batch-a"
    batch.mkdir(parents=True)
    first = _save(batch, "mail_a.png", 1)
    second = _save(batch, "sign_in_a.png", 2)
    manifest = {
        "schema_version": 1,
        "mode": "user_screenshot_batch",
        "batch_id": "batch-a",
        "session_id": "session-a",
        "material_type": material_type,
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
        "source": {
            "collector": "user-a",
            "method": "manual_screenshot",
            "task_intent": "mail_and_sign_in",
        },
        "license": "user-provided-local-only",
        "privacy": "contains_account_info",
        "upload_allowed": False,
        "user_attested_real": True,
        "annotators": ["user-a", "user-b"],
        "disagreements": [],
        "frames": [
            {
                "path": first.name,
                "label": "mail",
                "captured_at": "2026-11-28T10:00:01Z",
                "sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
                "annotations": [
                    {"annotator": "user-a", "label": "mail"},
                    {"annotator": "user-b", "label": "mail"},
                ],
            },
            {
                "path": second.name,
                "label": "sign_in",
                "captured_at": "2026-11-28T10:00:02Z",
                "sha256": hashlib.sha256(second.read_bytes()).hexdigest(),
                "annotations": [
                    {"annotator": "user-a", "label": "sign_in"},
                    {"annotator": "user-b", "label": "sign_in"},
                ],
            },
        ],
    }
    path = batch / "batch_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path, _checklist(tmp_path), tmp_path / "imports"


def _run(manifest: Path, checklist: Path, imports: Path) -> dict:
    return preflight.preflight_user_screenshot_batch(
        manifest,
        checklist_path=checklist,
        registry_root=manifest.parent.parent,
        import_root=imports,
    )


def _rewrite(manifest: Path, mutate) -> None:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    mutate(data)
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_valid_real_batch_produces_read_only_import_plan(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is True
    assert report["frames_valid"] == 2
    assert report["phash_group_count"] == 2
    assert [item["label"] for item in report["import_plan"]] == ["mail", "sign_in"]
    assert all("--user-provided-real" in item["command"] for item in report["import_plan"])
    assert report["coverage_ready"] is False
    assert report["corpus_created"] is False
    assert report["game_window_connected"] is False
    assert not imports.exists()


@pytest.mark.parametrize("material_type", ["synthetic", "fixture", "mock"])
def test_non_real_material_is_rejected(tmp_path: Path, material_type: str) -> None:
    manifest, checklist, imports = _batch(tmp_path, material_type=material_type)

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("material_type=real" in error for error in report["errors"])
    assert report["import_plan"] == []


def test_missing_environment_contract_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data["environment"].pop("dpi"))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("dpi" in error for error in report["errors"])


def test_path_traversal_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data["frames"][0].update(path="../outside.png"))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("相对路径" in error or "越出" in error for error in report["errors"])


def test_source_hash_mismatch_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data["frames"][0].update(sha256="0" * 64))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("sha256" in error for error in report["errors"])


def test_annotation_disagreement_is_recorded_and_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data["frames"][0]["annotations"][1].update(label="sign_in"))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert report["computed_disagreements"][0]["resolved"] is False
    assert any("标注不一致" in error for error in report["errors"])


def test_unresolved_disagreement_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data["disagreements"].append({
        "frame": "mail_a.png",
        "labels": ["mail", "sign_in"],
        "resolved": False,
    }))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("未解决" in error for error in report["errors"])


def test_account_info_upload_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    _rewrite(manifest, lambda data: data.update(upload_allowed=True))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("不允许上传" in error for error in report["errors"])


def test_duplicate_batch_id_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    other = manifest.parent.parent / "batch-b"
    other.mkdir()
    (other / "batch_manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "mode": "user_screenshot_batch",
        "batch_id": "batch-a",
    }), encoding="utf-8")

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("batch_id" in error and "重复" in error for error in report["errors"])


def test_corrupt_image_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    (manifest.parent / "mail_a.png").write_bytes(b"not an image")

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("无法解码" in error for error in report["errors"])


def test_symlink_frame_is_rejected(tmp_path: Path) -> None:
    manifest, checklist, imports = _batch(tmp_path)
    target = tmp_path / "outside.png"
    target.write_bytes((manifest.parent / "mail_a.png").read_bytes())
    link = manifest.parent / "linked.png"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("当前 Windows 权限不允许创建符号链接")
    _rewrite(manifest, lambda data: data["frames"][0].update(path=link.name))

    report = _run(manifest, checklist, imports)

    assert report["ready_for_real_import"] is False
    assert any("符号链接" in error for error in report["errors"])


def test_example_manifest_cannot_be_imported(tmp_path: Path) -> None:
    template = Path(__file__).resolve().parents[1] / "assets/real_batch_manifest.example.json"
    checklist = Path(__file__).resolve().parents[1] / "assets/real_capture_checklist.example.json"

    report = _run(template, checklist, tmp_path / "imports")

    assert report["ready_for_real_import"] is False
    assert any("example_only" in error for error in report["errors"])
    assert report["import_plan"] == []


def test_cli_writes_failure_report_and_returns_one(tmp_path: Path, capsys) -> None:
    manifest, checklist, imports = _batch(tmp_path, material_type="fixture")
    output = tmp_path / "preflight.json"

    code = preflight.main([
        "--manifest", str(manifest),
        "--checklist", str(checklist),
        "--registry-root", str(manifest.parent.parent),
        "--import-root", str(imports),
        "--out", str(output),
    ])

    assert code == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["ready_for_real_import"] is False
    assert report["errors"]
    assert "ready_for_real_import" in capsys.readouterr().out
