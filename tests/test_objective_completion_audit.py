"""总目标完成审计器测试。"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from scripts import audit_objective_completion as auditor
from scripts import evaluate_real_samples as real_evaluator
from scripts import evaluate_user_screenshot_imports as import_evaluator
from scripts import import_user_screenshots as screenshot_importer
from scripts import research_peer_evolution as research


def test_checklist_covers_original_objective(tmp_path: Path) -> None:
    report = auditor.audit_objective(
        Path(__file__).resolve().parents[1],
        out_path=tmp_path / "audit.json",
        run_tests=False,
    )

    assert set(auditor.REQUIRED_CHECK_IDS) <= {item["id"] for item in report["checklist"]}
    assert "peer_evolution_pitfalls" in auditor.REQUIRED_CHECK_IDS
    assert report["status"] == "not_complete"
    assert report["complete"] is False
    assert auditor.completion_exit_code(report) == 1


def test_current_real_corpus_and_imports_are_recomputed(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    report = auditor.audit_objective(root, out_path=tmp_path / "audit.json", run_tests=False)
    checks = {item["id"]: item for item in report["checklist"]}

    corpus = checks["real_independent_corpus"]
    imports = checks["human_confirmed_imports"]
    assert corpus["status"] == "failed"
    assert corpus["details"]["gate_passed"] is False
    assert corpus["details"]["targets_independent_covered"] == 6
    assert set(corpus["details"]["independent_missing_targets"]) == {
        "daily_training",
        "sign_in",
    }
    assert "login" not in corpus["details"]["independent_missing_targets"]
    assert "map" not in corpus["details"]["independent_missing_targets"]
    assert "world" not in corpus["details"]["independent_missing_targets"]
    assert "main_menu" not in corpus["details"]["independent_missing_targets"]
    assert "mail" not in corpus["details"]["independent_missing_targets"]
    assert "daily_reward" not in corpus["details"]["independent_missing_targets"]
    assert imports["status"] == "passed"
    assert imports["details"]["real_receipts"] == 2
    assert imports["details"]["real_user_screenshot_batches"] == 2


def test_process_requirements_use_objective_round_ledger() -> None:
    root = Path(__file__).resolve().parents[1]

    checks = {item["id"]: item for item in auditor.audit_process_requirements(root)}

    assert set(auditor.PROCESS_CHECK_IDS) <= set(checks)
    # round34：账本审计从 failed 收敛为 partial（0 error、仍有 gap）：
    #   - objective_041 的活文件绑定改成不可变快照（哈希不变）；
    #   - objective_034 的两处字节经独立可恢复性判定确认不可恢复，按 legacy_unrecoverable 降级为 gap。
    # 过程检查必须跟着反映这个状态：**不能再有 error**，且 gap 必须仍然可见。
    assert all(
        checks[check_id]["details"]["round_audit_status"] == "partial"
        for check_id in auditor.PROCESS_CHECK_IDS
    )
    assert all(
        checks[check_id]["details"]["errors"] == []
        for check_id in auditor.PROCESS_CHECK_IDS
    )
    # 降级后的 gap 必须仍然可见（不得被当成"全部通过"）。
    assert all(
        any("objective_034_independent_reverify" in gap for gap in checks[check_id]["details"]["gaps"])
        for check_id in auditor.PROCESS_CHECK_IDS
    )
    assert checks["six_section_reports"]["details"]["scope"] == "rounds_started_after_objective_registration"
    assert checks["six_section_reports"]["details"]["historical_iteration_summaries_excluded"] == 56
    assert checks["path_elimination"]["details"]["not_applicable"] is False
    # round34：账本不再有 failed 轮 -> 淘汰路径要求已被满足（所有适用路径都有淘汰记录）。
    assert checks["path_elimination"]["details"]["all_applicable_paths_proven"] is True
    assert checks["path_elimination"]["status"] == "passed"
    assert checks["path_elimination"]["details"]["records_required"] == 1


def test_process_requirements_fail_closed_without_ledger(tmp_path: Path) -> None:
    checks = {item["id"]: item for item in auditor.audit_process_requirements(tmp_path)}

    assert all(checks[check_id]["status"] == "failed" for check_id in auditor.PROCESS_CHECK_IDS)
    assert all(checks[check_id]["details"]["errors"] for check_id in auditor.PROCESS_CHECK_IDS)


def test_process_requirements_do_not_rewrite_round_audit() -> None:
    root = Path(__file__).resolve().parents[1]
    report_path = root / "data/reports/objective_round_audit.json"
    before = auditor._sha256(report_path)

    auditor.audit_process_requirements(root)

    assert auditor._sha256(report_path) == before


def test_process_requirements_reject_invalid_ledger(tmp_path: Path, monkeypatch) -> None:
    from scripts import audit_objective_rounds

    monkeypatch.setattr(audit_objective_rounds, "audit_objective_rounds", lambda *args, **kwargs: {
        "passed": False,
        "status": "failed",
        "ledger_ok": True,
        "scope": "rounds_started_after_objective_registration",
        "summary": {"rounds_total": 1},
        "rounds": [{
            "round_id": "tampered",
            "report_path": str(tmp_path / "report.md"),
            "delivery_ok": True,
            "closure_ok": True,
            "sections_present": True,
        }],
        "path_elimination": [{"round_id": "tampered", "required": False, "passed": True}],
        "historical_iterations": {"count": 56},
        "errors": ["objective hash mismatch"],
        "gaps": [],
    })

    checks = {item["id"]: item for item in auditor.audit_process_requirements(tmp_path)}

    assert all(checks[check_id]["status"] == "failed" for check_id in auditor.PROCESS_CHECK_IDS)
    assert all(checks[check_id]["details"]["round_audit_passed"] is False for check_id in auditor.PROCESS_CHECK_IDS)
    assert all(checks[check_id]["details"]["round_audit_status"] == "failed" for check_id in auditor.PROCESS_CHECK_IDS)


def test_preview_audit_does_not_overwrite_formal_run_metadata(tmp_path: Path, capsys) -> None:
    audit_dir = tmp_path / "data/reports/objective_completion_audit"
    audit_dir.mkdir(parents=True)
    formal_run = audit_dir / "run.json"
    formal_run.write_text("formal sentinel\n", encoding="utf-8")
    preview = audit_dir / "report.preview.json"

    exit_code = auditor.main(["--root", str(tmp_path), "--out", str(preview)])
    capsys.readouterr()

    assert exit_code == 1
    assert formal_run.read_text(encoding="utf-8") == "formal sentinel\n"
    assert (audit_dir / "run.report.preview.json").is_file()


def test_report_is_written_with_hashes(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "audit.json"

    report = auditor.audit_objective(root, out_path=out, run_tests=False)

    assert out.is_file()
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "not_complete"
    assert report["report_path"] == str(out.resolve())
    assert len(report["checklist_sha256"]) == 64


def test_peer_audit_hash_is_refreshed_after_full_regression(tmp_path: Path, monkeypatch) -> None:
    root = Path(__file__).resolve().parents[1]
    production_research = root / "data/reports/iteration203_peer_evolution/research_audit.json"
    production_hash = auditor._sha256(production_research)
    research_path = tmp_path / "research_audit.json"
    research_path.write_text('{"status": "passed", "refreshed": false}\n', encoding="utf-8")

    def fake_peer_audit(_root: Path) -> dict:
        return auditor._check(
            "peer_evolution_pitfalls",
            "peer evolution",
            "passed",
            [auditor._evidence(tmp_path, research_path)],
        )

    def fake_regression(_root: Path, _log_path: Path) -> dict:
        research_path.write_text('{"status": "passed", "refreshed": true}\n', encoding="utf-8")
        return auditor._check("full_regression", "full regression", "passed", [])

    monkeypatch.setattr(auditor, "audit_peer_evolution", fake_peer_audit)
    monkeypatch.setattr(auditor, "run_full_regression", fake_regression)
    report = auditor.audit_objective(root, out_path=tmp_path / "audit.json", run_tests=True)
    check = next(item for item in report["checklist"] if item["id"] == "peer_evolution_pitfalls")
    bound = next(item for item in check["evidence"] if item["path"].endswith("research_audit.json"))

    assert bound["sha256"] == auditor._sha256(research_path)
    assert json.loads(research_path.read_text(encoding="utf-8"))["refreshed"] is True
    assert auditor._sha256(production_research) == production_hash


def test_peer_audit_rejects_stale_frozen_report(tmp_path: Path, monkeypatch) -> None:
    research_dir = tmp_path / "data/reports/iteration203_peer_evolution"
    research_dir.mkdir(parents=True)
    (research_dir / "evidence.json").write_text("{}\n", encoding="utf-8")
    (research_dir / "research_audit.json").write_text(json.dumps({
        "status": "passed",
        "checklist_sha256": "stale",
    }), encoding="utf-8")
    monkeypatch.setattr(research, "audit_research", lambda *args, **kwargs: {
        "status": "passed",
        "checklist_sha256": "current",
    })

    result = auditor.audit_peer_evolution(tmp_path)

    assert result["status"] == "partial"
    assert result["details"]["reason"] == "frozen research audit does not match recomputed read-only audit"


def test_research_requires_three_recent_active_projects(tmp_path: Path) -> None:
    evidence_path = tmp_path / "data/reports/iteration70_peer_gui/source_evidence.json"
    evidence_path.parent.mkdir(parents=True)
    now = datetime.now(timezone.utc).isoformat()
    evidence = {}
    for index in range(3):
        evidence[f"owner/project{index}"] = {
            "archived": False,
            "pushed_at": now,
            "head_sha": f"{index + 1}" * 40,
            "files": {"main.py": {"excerpts": [{"line": 1, "code": "QThread"}]}},
        }
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    docs = tmp_path / "docs/RESEARCH.md"
    docs.parent.mkdir(parents=True)
    docs.write_text(
        "# 调研\nproject0 project1 project2\n本项目复用 screens.json 与 ScreenInfo.goto_list。\n",
        encoding="utf-8",
    )

    result = auditor.audit_research(tmp_path)

    assert result["status"] == "passed"
    assert result["details"]["valid_active_projects"] == 3


def test_research_rejects_archived_project(tmp_path: Path) -> None:
    evidence_path = tmp_path / "data/reports/iteration70_peer_gui/source_evidence.json"
    evidence_path.parent.mkdir(parents=True)
    now = datetime.now(timezone.utc).isoformat()
    evidence = {
        f"owner/project{index}": {
            "archived": index == 0,
            "pushed_at": now,
            "head_sha": f"{index + 1}" * 40,
            "files": {"main.py": {"excerpts": [{"line": 1, "code": "QThread"}]}},
        }
        for index in range(3)
    }
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    docs = tmp_path / "docs/RESEARCH.md"
    docs.parent.mkdir(parents=True)
    docs.write_text("project0 project1 project2 本项目", encoding="utf-8")

    result = auditor.audit_research(tmp_path)

    assert result["status"] == "failed"
    assert result["details"]["valid_active_projects"] == 2


def test_peer_evolution_missing_evidence_fails_separately(tmp_path: Path) -> None:
    result = auditor.audit_peer_evolution(tmp_path)

    assert result["id"] == "peer_evolution_pitfalls"
    assert result["status"] == "failed"
    assert result["blocking"] is True


def test_missing_import_root_fails_closed(tmp_path: Path) -> None:
    result = auditor.audit_real_imports(tmp_path)

    assert result["status"] == "failed"
    assert result["details"]["real_receipts"] == 0
    assert result["details"]["receipts_seen"] == 0


def test_artifact_manifest_is_not_a_real_corpus_manifest(tmp_path: Path) -> None:
    path = tmp_path / "data/reports/peer/manifest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "schema_version": 1,
        "mode": "peer_evolution_artifact_manifest",
        "artifacts": [],
    }), encoding="utf-8")

    assert auditor._discover_real_manifests(tmp_path) == []


def test_snapshot_manifest_is_not_a_real_corpus_manifest(tmp_path: Path) -> None:
    path = tmp_path / "data/reports/objective_rounds/round/failed_external_anchor/manifest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "schema_version": 1,
        "round_id": "round",
        "files": [],
    }), encoding="utf-8")

    assert auditor._discover_real_manifests(tmp_path) == []


def test_corrupt_corpus_manifest_is_not_silently_skipped(tmp_path: Path) -> None:
    path = tmp_path / "data/reports/corrupt/manifest.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken", encoding="utf-8")

    assert path.resolve() in auditor._discover_real_manifests(tmp_path)


def test_missing_safety_field_fails_closed(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/iteration201_gui_import_evaluation/visible_gui_report.json"
    report_path.parent.mkdir(parents=True)
    report = {field: False for field in auditor.SAFETY_FALSE_FIELDS}
    report.pop("keyboard_mouse_input_sent")
    report_path.write_text(json.dumps(report), encoding="utf-8")
    script = tmp_path / "scripts/verify_gui_candidate_evaluation_threshold_visible.py"
    script.parent.mkdir(parents=True)
    script.write_text("pass\n", encoding="utf-8")

    result = auditor.audit_safety(tmp_path)

    assert result["status"] == "failed"


def test_completion_exit_code_requires_every_check_passed() -> None:
    passed = {
        "status": "complete",
        "complete": True,
        "checklist": [{"id": check_id, "status": "passed"} for check_id in auditor.REQUIRED_CHECK_IDS],
    }
    incomplete = {
        "status": "not_complete",
        "complete": False,
        "checklist": [*passed["checklist"], {"id": "extra", "status": "failed"}],
    }

    assert auditor.completion_exit_code(passed) == 0
    assert auditor.completion_exit_code(incomplete) == 1


def _make_user_import(
    root: Path,
    monkeypatch,
    *,
    fixture: bool = False,
    batch_name: str = "",
    seed: int = 0,
    real_preflight_factory=None,
) -> Path:
    checklist = root / "assets/real_capture_checklist.example.json"
    checklist.parent.mkdir(parents=True, exist_ok=True)
    checklist.write_text(json.dumps({
        "schema_version": 1,
        "screens": [{"label": "mail", "note": "邮件"}],
    }), encoding="utf-8")
    image = root / f"mail_{seed}.png"
    canvas = np.full((1080, 1920, 3), 20, dtype=np.uint8)
    offset = seed * 180
    cv2.rectangle(canvas, (80 + offset, 100), (500 + offset, 500), (40, 120, 220), -1)
    cv2.circle(canvas, (1500 - offset, 750), 100 + seed * 5, (220, 80, 40), -1)
    assert cv2.imwrite(str(image), canvas)
    monkeypatch.setattr(screenshot_importer, "IMPORT_LOCK", root / "import.lock")
    batch = root / "data/user_screenshot_imports/mail"
    if batch_name:
        batch = batch / batch_name
    result = screenshot_importer.import_user_screenshots(
        [image],
        label="mail",
        provenance="test-only audit fixture" if fixture else "用户手动提供邮件截图",
        checklist_path=checklist,
        preflight_report_path=None if fixture else real_preflight_factory([image], "mail", checklist),
        fixture=fixture,
        corpus_dir=batch / "corpus",
        jsonl_path=batch / "labels.jsonl",
        dataset_dir=batch / "dataset",
        out_report_path=batch / "import_report.json",
    )
    return Path(result["jsonl_path"])


def test_user_screenshot_corpus_is_discovered(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    _make_user_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)

    result = auditor.audit_real_corpus(tmp_path)

    assert result["details"]["manifests"] == 1
    assert result["details"]["valid_real_records"] == 1
    assert result["details"]["real_unique_frames"] == 1
    assert result["details"]["real_independent_groups"] == 1
    assert result["details"]["gate_passed"] is False


def test_user_screenshot_import_is_counted_after_revalidation(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    _make_user_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)

    result = auditor.audit_real_imports(tmp_path)

    assert result["status"] == "passed"
    assert result["details"]["real_receipts"] == 1
    assert result["details"]["real_user_screenshot_batches"] == 1
    assert result["details"]["errors"] == []


def test_nested_user_screenshot_batch_is_discovered(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    _make_user_import(tmp_path, monkeypatch, batch_name="batch_002", real_preflight_factory=real_preflight_factory)

    corpus = auditor.audit_real_corpus(tmp_path)
    imports = auditor.audit_real_imports(tmp_path)

    assert corpus["details"]["manifests"] == 1
    assert corpus["details"]["real_independent_groups"] == 1
    assert imports["status"] == "passed"
    assert imports["details"]["real_user_screenshot_batches"] == 1


def test_fixture_user_screenshot_import_is_excluded(tmp_path: Path, monkeypatch) -> None:
    _make_user_import(tmp_path, monkeypatch, fixture=True)

    corpus = auditor.audit_real_corpus(tmp_path)
    imports = auditor.audit_real_imports(tmp_path)

    assert corpus["details"]["valid_real_records"] == 0
    assert corpus["details"]["real_independent_groups"] == 0
    assert imports["status"] == "failed"
    assert imports["details"]["real_receipts"] == 0
    assert imports["details"]["excluded"]


def _make_passing_user_evaluation(
    tmp_path: Path,
    monkeypatch,
    real_preflight_factory,
    *,
    include_fixture: bool = False,
) -> dict:
    _make_user_import(tmp_path, monkeypatch, batch_name="batch_001", seed=1, real_preflight_factory=real_preflight_factory)
    _make_user_import(tmp_path, monkeypatch, batch_name="batch_002", seed=2, real_preflight_factory=real_preflight_factory)
    if include_fixture:
        _make_user_import(tmp_path, monkeypatch, batch_name="fixture_batch", seed=3, fixture=True)
    production_model = tmp_path / "assets/models/uinet.pt"
    production_ood = tmp_path / "assets/models/uinet_ood.npz"
    production_model.parent.mkdir(parents=True, exist_ok=True)
    import torch

    from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor
    from astralpilot.perception.uinet.model import (
        PilotNet,
        PilotNetConfig,
        embedding_head_sha256,
        save_checkpoint,
    )
    from astralpilot.perception.uinet.ood import OodDetector

    model_cfg = PilotNetConfig(num_labels=1, labels=["mail"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        model.cls_head.bias.fill_(10.0)
    save_checkpoint(production_model, model, model_cfg)
    detector = OodDetector(["mail"])
    detector.source_checkpoint_sha256 = hashlib.sha256(production_model.read_bytes()).hexdigest()
    detector.embedding_head_sha256 = embedding_head_sha256(model)
    detector.bank = np.zeros((1, 4), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, model.feat_dim), dtype=np.float32)
    detector.save(production_ood)

    class PassingRunner:
        def __init__(self, assets_root, nn_device):
            self.assets_root = assets_root
            self.nn_device = nn_device
            self.nn = UiNetPredictor(InferConfig(
                model_path=str(production_model),
                onnx_path=str(tmp_path / "assets/models/uinet.onnx"),
                ood_path=str(production_ood),
                backend="torch",
                device="cpu",
                prefer_onnx=False,
            ))

        def perceive(self, frame):
            prediction = self.nn.predict(frame.image)
            return {
                "screen_id": "mail",
                "primary": "mail",
                "known": True,
                "confidence": 0.99,
                "reason": "template:mail",
                "sources": {"template": 1.0},
                "candidates": [["mail", 0.99]],
                "templates": [],
                "ocr": [],
                "nn": {
                    "labels": prediction.labels,
                    "known": bool(prediction.known),
                    "ood_score": round(float(prediction.ood_score), 5),
                    "model_version": prediction.model_version,
                },
                "model": self.nn.info(),
                "elapsed_ms": {"total": 1.0},
                "wall_ms": 1.0,
                "engine": {"nn_ready": True},
            }

    return import_evaluator.evaluate_user_imports(
        tmp_path / "data/user_screenshot_imports",
        out_path=tmp_path / "data/reports/user_screenshot_evaluation.json",
        min_known_rate=1.0,
        runner_factory=PassingRunner,
    )


def test_two_user_batches_can_unlock_real_model_evaluation(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    report = _make_passing_user_evaluation(tmp_path, monkeypatch, real_preflight_factory)
    corpus = auditor.audit_real_corpus(tmp_path)
    imports = auditor.audit_real_imports(tmp_path)
    assert corpus["status"] == "passed"
    assert imports["status"] == "passed"
    assert report["real_evaluation_passed"] is True

    model = auditor.audit_real_model_evaluation(tmp_path, corpus, imports)

    assert model["status"] == "passed"
    assert model["details"]["passing_real_evaluations"]


def test_mixed_real_and_fixture_batches_require_complete_exclusion(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    report = _make_passing_user_evaluation(tmp_path, monkeypatch, real_preflight_factory, include_fixture=True)
    evaluation = tmp_path / "data/reports/user_screenshot_evaluation.json"

    model = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
    )

    assert report["batches_seen"] == 3
    assert len(report["batches"]) == 2
    assert model["details"]["passing_real_evaluations"]

    report["excluded"] = [item for item in report["excluded"] if item.get("reason") != "fixture"]
    evaluation.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tampered = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
    )
    assert tampered["details"]["passing_real_evaluations"] == []


@pytest.mark.parametrize("case", [
    "wrong_mode",
    "offline_mode",
    "missing_safety_field",
    "unsafe_input",
    "load_errors",
    "frame_error",
    "error_count",
    "missing_batch_hash",
    "forged_summary",
    "threshold_failure",
    "malformed_counts",
    "fixture_engine",
    "fixture_model",
    "missing_model",
    "missing_production_model",
    "missing_imported_frame",
    "omitted_batch",
    "forged_nn_summary",
    "forged_nn_prediction",
    "huge_threshold",
    "missing_model_identity",
    "forged_model_hash",
    "model_version_mismatch",
    "replaced_production_model",
    "replaced_production_ood",
    "missing_production_ood",
    "noncanonical_import_root",
    "model_replaced_after_load",
    "ood_replaced_after_load",
])
def test_real_model_evaluation_rejects_invalid_passing_reports(
    tmp_path: Path,
    monkeypatch,
    real_preflight_factory,
    case: str,
) -> None:
    report = _make_passing_user_evaluation(tmp_path, monkeypatch, real_preflight_factory)
    if case == "wrong_mode":
        report["mode"] = "other"
    elif case == "offline_mode":
        report["mode"] = "offline_real_sample_evaluation"
    elif case == "missing_safety_field":
        report.pop("corpus_created")
    elif case == "unsafe_input":
        report["keyboard_mouse_input_sent"] = True
    elif case == "load_errors":
        report["errors"] = [{"report": "bad"}]
    elif case == "frame_error":
        report["frames"][0]["error"] = "bad frame"
    elif case == "error_count":
        report["error_count"] = 1
    elif case == "missing_batch_hash":
        report["batches"][0].pop("report_sha256")
    elif case == "forged_summary":
        report["frames"][0]["screen_id"] = "dialog"
    elif case == "threshold_failure":
        report["frames"][0]["screen_id"] = "dialog"
        report["summary"]["screen_match"] -= 1
        report["summary"]["known_match"] -= 1
        report["summary"]["known_match_rate"] = round(
            report["summary"]["known_match"] / report["real_samples"], 6,
        )
    elif case == "malformed_counts":
        report["real_samples"] = "bad"
        report["nn_summary"] = {"samples": "bad"}
    elif case == "fixture_engine":
        report["frames"][0]["engine"] = "fixture"
    elif case == "fixture_model":
        report["frames"][0]["model"]["fixture"] = True
    elif case == "missing_model":
        report["frames"][0].pop("model")
    elif case == "missing_production_model":
        (tmp_path / "assets/models/uinet.pt").unlink()
    elif case == "missing_imported_frame":
        report["frames"].pop()
        report["real_samples"] = len(report["frames"])
        report["samples_loaded"] = len(report["frames"])
        report["summary"] = real_evaluator.summarize(report["frames"])
        report["real_summary"] = report["summary"]
        report["nn_summary"] = real_evaluator.summarize_nn(report["frames"])
    elif case == "omitted_batch":
        report["batches"].pop()
        report["batches_seen"] = len(report["batches"])
    elif case == "forged_nn_summary":
        report["nn_summary"]["supported_top1_accuracy"] = 0.5
        report["nn_summary"]["supported_known_match_rate"] = 0.5
    elif case == "forged_nn_prediction":
        report["frames"][0]["nn"]["labels"] = {"dialog": 0.9, "mail": 0.1}
        report["nn_summary"] = real_evaluator.summarize_nn(report["frames"])
    elif case == "huge_threshold":
        report["min_known_rate"] = 10 ** 400
    elif case == "missing_model_identity":
        report["frames"][0]["model"].pop("artifact_sha256")
    elif case == "forged_model_hash":
        report["frames"][0]["model"]["artifact_sha256"] = "0" * 64
    elif case == "model_version_mismatch":
        report["frames"][0]["nn"]["model_version"] = "onnx:uinet"
    elif case == "replaced_production_model":
        (tmp_path / "assets/models/uinet.pt").write_bytes(b"replacement checkpoint")
    elif case == "replaced_production_ood":
        (tmp_path / "assets/models/uinet_ood.npz").write_bytes(b"replacement ood")
    elif case == "missing_production_ood":
        (tmp_path / "assets/models/uinet_ood.npz").unlink()
    elif case == "noncanonical_import_root":
        alternate = tmp_path / "data/alternate_imports"
        alternate.mkdir(parents=True)
        report["import_root"] = str(alternate)
    elif case in {"model_replaced_after_load", "ood_replaced_after_load"}:
        original_check = auditor._production_artifacts_unchanged
        checks = 0

        def check_then_replace(root, actual_info):
            nonlocal checks
            result = original_check(root, actual_info)
            checks += 1
            if checks == 1:
                target = tmp_path / "assets/models" / (
                    "uinet.pt" if case == "model_replaced_after_load" else "uinet_ood.npz"
                )
                target.write_bytes(b"replaced after initial hash check")
            return result

        monkeypatch.setattr(auditor, "_production_artifacts_unchanged", check_then_replace)
    evaluation = tmp_path / "data/reports/user_screenshot_evaluation.json"
    evaluation.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    model = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
    )

    assert model["status"] == "failed"
    assert model["details"]["passing_real_evaluations"] == []


def test_production_artifact_rejects_outside_path(tmp_path: Path) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    production_model = model_root / "uinet.pt"
    production_ood = model_root / "uinet_ood.npz"
    production_model.write_bytes(b"production model")
    production_ood.write_bytes(b"production ood")
    outside = tmp_path / "outside/uinet.pt"
    outside.parent.mkdir()
    outside.write_bytes(b"outside model")
    info = {
        "artifact": str(outside),
        "artifact_sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
        "ood_artifact": str(production_ood),
        "ood_sha256": hashlib.sha256(production_ood.read_bytes()).hexdigest(),
        "labels_artifact": str(production_model),
        "labels_artifact_sha256": hashlib.sha256(production_model.read_bytes()).hexdigest(),
    }

    assert auditor._safe_production_artifact(tmp_path, "uinet.pt") == production_model.resolve()
    assert auditor._production_artifacts_unchanged(tmp_path, info) is False


def test_production_artifact_rejects_symlink(tmp_path: Path) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    outside = tmp_path / "outside.pt"
    outside.write_bytes(b"outside model")
    link = model_root / "uinet.pt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("current Windows account cannot create symlinks")

    assert auditor._safe_production_artifact(tmp_path, "uinet.pt") is None


def test_production_artifact_rejects_hardlink(tmp_path: Path) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    source = tmp_path / "source.pt"
    source.write_bytes(b"hardlinked model")
    target = model_root / "uinet.pt"
    try:
        os.link(source, target)
    except OSError:
        pytest.skip("current filesystem cannot create hardlinks")

    assert auditor._safe_production_artifact(tmp_path, "uinet.pt") is None


def test_trusted_production_hash_anchor_rejects_mutation(tmp_path: Path, monkeypatch) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    (model_root / "uinet.pt").write_bytes(b"untrusted replacement")
    monkeypatch.setattr(auditor, "ROOT", tmp_path)
    monkeypatch.setitem(auditor.TRUSTED_PRODUCTION_SHA256, "uinet.pt", "0" * 64)

    assert auditor._trusted_production_hashes_match(tmp_path, ("uinet.pt",)) is False


def test_snapshot_artifact_rejects_replacement_before_same_handle_read(tmp_path: Path, monkeypatch) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    model_path = model_root / "uinet.pt"
    model_path.write_bytes(b"trusted snapshot")
    trusted_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
    monkeypatch.setattr(auditor, "ROOT", tmp_path)
    monkeypatch.setitem(auditor.TRUSTED_PRODUCTION_SHA256, "uinet.pt", trusted_hash)
    original_safe = auditor._safe_production_artifact
    checks = 0

    def safe_then_replace(root, name):
        nonlocal checks
        result = original_safe(root, name)
        if name == "uinet.pt" and result is not None:
            checks += 1
            if checks == 2:
                result.write_bytes(b"replacement before snapshot read")
        return result

    monkeypatch.setattr(auditor, "_safe_production_artifact", safe_then_replace)
    current = auditor._safe_production_artifact(tmp_path, "uinet.pt")
    assert current == model_path.resolve()

    assert auditor._snapshot_production_artifact(tmp_path, "uinet.pt", current) is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX advisory lock policy")
def test_posix_production_audit_fails_closed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(auditor, "ROOT", tmp_path)

    result = auditor.audit_real_model_evaluation(tmp_path, {"status": "passed"}, {"status": "passed"})

    assert result["status"] == "failed"
    assert "POSIX" in result["details"]["artifact_lock_error"]


def test_model_evaluation_requires_context_lock_token(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        auditor,
        "_audit_real_model_evaluation_unlocked",
        lambda _root, _corpus, _imports, _candidates: auditor._check("real_model_evaluation", "real_model_evaluation", "passed", []),
    )

    result = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
        lock_token=object(),
        candidates=[],
    )

    assert result["status"] == "failed"
    assert "无效锁令牌" in result["details"]["artifact_lock_error"]


def test_model_evaluation_uses_frozen_candidate_set(tmp_path: Path, monkeypatch) -> None:
    reports = tmp_path / "data/reports"
    reports.mkdir(parents=True)
    first = reports / "evaluation_first.json"
    first.write_text('{"samples": 1}', encoding="utf-8")
    seen: list[Path] = []

    def unlocked(_root, _corpus, _imports, candidates):
        (reports / "evaluation_added_after_lock.json").write_text('{"samples": 2}', encoding="utf-8")
        seen.extend(candidates)
        return auditor._check("real_model_evaluation", "real_model_evaluation", "passed", [])

    monkeypatch.setattr(auditor, "_audit_real_model_evaluation_unlocked", unlocked)

    result = auditor.audit_real_model_evaluation(tmp_path, {"status": "passed"}, {"status": "passed"})

    assert result["status"] == "failed"
    assert "评测后发生变化" in result["details"]["artifact_lock_error"]
    assert seen == [first.resolve()]


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_completion_lock_token_is_bound_to_root_and_candidates(tmp_path: Path, monkeypatch) -> None:
    reports = tmp_path / "data/reports"
    reports.mkdir(parents=True)
    first = reports / "evaluation_first.json"
    first.write_text('{"samples": 1}', encoding="utf-8")
    monkeypatch.setattr(
        auditor,
        "_audit_real_model_evaluation_unlocked",
        lambda _root, _corpus, _imports, _candidates: auditor._check("real_model_evaluation", "real_model_evaluation", "passed", []),
    )
    other_root = tmp_path / "other_root"
    other_root.mkdir()

    with auditor._completion_evidence_locks(tmp_path, [], []) as token:
        result = auditor.audit_real_model_evaluation(
            other_root,
            {"status": "passed"},
            {"status": "passed"},
            lock_token=token,
            candidates=[first],
        )

    assert result["status"] == "failed"
    assert "无效锁令牌" in result["details"]["artifact_lock_error"]


def test_completion_evidence_lock_covers_recursive_jsonl_and_dataset(tmp_path: Path) -> None:
    reports = tmp_path / "data/reports"
    reports.mkdir(parents=True)
    report_path = reports / "evaluation.json"
    frame_path = tmp_path / "data/frame.png"
    frame_path.write_bytes(b"frame")
    jsonl_path = tmp_path / "data/labels.jsonl"
    jsonl_path.write_text('{"label": "world"}\n', encoding="utf-8")
    dataset_file = tmp_path / "data/dataset/images/world.png"
    dataset_file.parent.mkdir(parents=True)
    dataset_file.write_bytes(b"dataset")
    nested_manifest = tmp_path / "data/nested/manifest.json"
    nested_manifest.parent.mkdir(parents=True)
    nested_jsonl = tmp_path / "data/nested/labels.jsonl"
    nested_jsonl.write_text(json.dumps({"frame_path": str(frame_path)}) + "\n", encoding="utf-8")
    nested_manifest.write_text(json.dumps({"jsonl_path": str(nested_jsonl)}), encoding="utf-8")
    report_path.write_text(json.dumps({
        "frames": [{"path": str(frame_path), "sha256": hashlib.sha256(frame_path.read_bytes()).hexdigest()}],
        "jsonl_path": str(jsonl_path),
        "jsonl_sha256": hashlib.sha256(jsonl_path.read_bytes()).hexdigest(),
        "dataset_path": str(dataset_file.parent),
        "manifest_path": str(nested_manifest),
    }), encoding="utf-8")
    check = auditor._check("sample", "sample", "passed", [{
        "path": str(report_path), "exists": True, "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
    }])

    with auditor._completion_evidence_locks(tmp_path, [check], []) as token:
        assert isinstance(token, object)
        for path in (report_path, frame_path, jsonl_path, dataset_file, nested_manifest, nested_jsonl):
            with pytest.raises(PermissionError):
                path.write_bytes(b"replacement")


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_completion_evidence_lock_covers_queue_and_decisions(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    jsonl_path = tmp_path / "data/import/labels.jsonl"
    jsonl_path.parent.mkdir(parents=True)
    queue_path = tmp_path / "data/review/queue_manifest.json"
    queue_path.parent.mkdir(parents=True)
    queue_path.write_text('{"candidates": []}', encoding="utf-8")
    decisions_path = tmp_path / "data/review/decisions.jsonl"
    decisions_path.write_text(json.dumps({
        "decision": "accept",
        "queue_manifest": str(queue_path),
        "queue_manifest_sha256": hashlib.sha256(queue_path.read_bytes()).hexdigest(),
    }) + "\n", encoding="utf-8")
    jsonl_path.write_text(json.dumps({
        "label": "world",
        "meta": {"decisions_path": str(decisions_path)},
        "queue_manifest": str(queue_path),
        "queue_manifest_sha256": hashlib.sha256(queue_path.read_bytes()).hexdigest(),
    }) + "\n", encoding="utf-8")
    report_path.write_text(json.dumps({"jsonl_path": str(jsonl_path)}), encoding="utf-8")

    with auditor._completion_evidence_locks(tmp_path, [], []):
        with pytest.raises(PermissionError):
            queue_path.write_text('{"candidates": ["changed"]}', encoding="utf-8")
        with pytest.raises(PermissionError):
            decisions_path.write_text('{"decision": "reject"}\n', encoding="utf-8")


def test_frame_sha_does_not_bind_import_report_hash(tmp_path: Path) -> None:
    report_path = tmp_path / "data/import_report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text('{"imported": 1}', encoding="utf-8")
    report_hash = hashlib.sha256(report_path.read_bytes()).hexdigest()
    frame_path = tmp_path / "data/frame.png"
    frame_path.write_bytes(b"frame")
    frame_hash = hashlib.sha256(frame_path.read_bytes()).hexdigest()
    evaluation_path = tmp_path / "data/evaluation.json"
    evaluation_path.write_text(json.dumps({
        "batches": [{"report": str(report_path), "report_sha256": report_hash}],
        "frames": [{"path": str(frame_path), "sha256": frame_hash, "report": str(report_path)}],
    }), encoding="utf-8")

    paths, expected = auditor._referenced_evidence_paths(tmp_path, [evaluation_path])

    assert report_path.resolve() in paths
    assert expected[report_path.resolve()] == report_hash
    assert expected[frame_path.resolve()] == frame_hash


def test_completion_evidence_lock_rejects_wrong_queue_manifest_hash(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    queue_path = tmp_path / "data/review/queue_manifest.json"
    queue_path.parent.mkdir(parents=True)
    queue_path.write_text('{"candidates": []}', encoding="utf-8")
    report_path.write_text(json.dumps({
        "queue_manifest": str(queue_path),
        "queue_manifest_sha256": "0" * 64,
    }), encoding="utf-8")

    with pytest.raises(auditor._EvidenceIntegrityError, match="哈希不一致"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


def test_completion_evidence_lock_rejects_dataset_nested_external_reference(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    dataset = tmp_path / "data/dataset"
    dataset.mkdir(parents=True)
    nested = dataset / "nested.json"
    outside = tmp_path.parent / f"{tmp_path.name}_dataset_outside.png"
    outside.write_bytes(b"outside")
    nested.write_text(json.dumps({"frame_path": str(outside)}), encoding="utf-8")
    report_path.write_text(json.dumps({"dataset_path": str(dataset)}), encoding="utf-8")

    with pytest.raises(auditor._EvidenceIntegrityError, match="越出项目根"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


def test_completion_evidence_lock_rejects_parent_junction(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    frame = target / "frame.png"
    frame.write_bytes(b"frame")
    link = tmp_path / "linked"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("current Windows account cannot create symlinks")
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({"frames": [{"path": str(link / "frame.png")}]}), encoding="utf-8")

    with pytest.raises(auditor._EvidenceIntegrityError, match="重解析点"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


def test_completion_evidence_lock_rejects_root_external_reference(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    outside = tmp_path.parent / f"{tmp_path.name}_outside.png"
    outside.write_bytes(b"outside")
    report_path.write_text(json.dumps({"frames": [{"path": str(outside)}]}), encoding="utf-8")

    with pytest.raises(auditor._EvidenceIntegrityError, match="越出项目根"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


def test_completion_evidence_lock_rejects_candidate_drift(tmp_path: Path, monkeypatch) -> None:
    reports = tmp_path / "data/reports"
    reports.mkdir(parents=True)
    first = reports / "evaluation_first.json"
    first.write_text('{"samples": 1}', encoding="utf-8")
    original_locked = auditor._locked_files

    @auditor.contextmanager
    def add_candidate_before_lock(_paths):
        (reports / "evaluation_second.json").write_text('{"samples": 2}', encoding="utf-8")
        with original_locked(_paths):
            yield

    monkeypatch.setattr(auditor, "_locked_files", add_candidate_before_lock)

    with pytest.raises(auditor._EvidenceIntegrityError, match="候选集合"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_completion_evidence_lock_covers_report_and_referenced_frame(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    frame_path = tmp_path / "data/frame.png"
    frame_path.write_bytes(b"frame")
    frame_hash = hashlib.sha256(frame_path.read_bytes()).hexdigest()
    report_path.write_text(json.dumps({"frames": [{"path": str(frame_path), "sha256": frame_hash}]}), encoding="utf-8")
    check = auditor._check("sample", "sample", "passed", [{
        "path": str(report_path), "exists": True, "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
    }])

    with auditor._completion_evidence_locks(tmp_path, [check], []):
        with pytest.raises(PermissionError):
            report_path.write_text("replacement", encoding="utf-8")
        with pytest.raises(PermissionError):
            frame_path.write_bytes(b"replacement")

    frame_path.write_bytes(b"released")
    assert frame_path.read_bytes() == b"released"


def test_completion_evidence_lock_rejects_tampered_referenced_frame(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/evaluation.json"
    report_path.parent.mkdir(parents=True)
    frame_path = tmp_path / "data/frame.png"
    frame_path.write_bytes(b"frame")
    report_path.write_text(json.dumps({"frames": [{"path": str(frame_path), "sha256": "0" * 64}]}), encoding="utf-8")

    with pytest.raises(auditor._EvidenceIntegrityError, match="哈希不一致"):
        with auditor._completion_evidence_locks(tmp_path, [], []):
            pass


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_windows_artifact_lock_denies_write_and_delete(tmp_path: Path) -> None:
    path = tmp_path / "locked.pt"
    path.write_bytes(b"trusted")

    with auditor._locked_files([path]):
        with pytest.raises(PermissionError):
            path.write_bytes(b"replacement")
        with pytest.raises(PermissionError):
            path.unlink()
        replacement = path.with_name("replacement.pt")
        replacement.write_bytes(b"replacement")
        with pytest.raises(PermissionError):
            os.replace(path, replacement)

    path.write_bytes(b"released")
    assert path.read_bytes() == b"released"


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_final_acceptance_window_denies_model_replacement(tmp_path: Path, monkeypatch) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    model_path = model_root / "uinet.pt"
    model_path.write_bytes(b"model")
    report_path = tmp_path / "data/reports/evaluation_final_window.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text('{"real_samples": 1}', encoding="utf-8")

    def validate_then_replace(_root, _report):
        model_path.write_bytes(b"replacement after final validation")
        return True

    monkeypatch.setattr(auditor, "_valid_real_model_evaluation_report", validate_then_replace)

    result = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
    )

    assert result["status"] == "failed"
    assert result["details"]["passing_real_evaluations"] == []
    assert "artifact_lock_error" in result["details"]


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write sharing semantics")
def test_completion_report_write_occurs_under_artifact_lock(tmp_path: Path, monkeypatch) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    model_path = model_root / "uinet.pt"
    model_path.write_bytes(b"model")
    for check_id, function_name in (
        ("github_research", "audit_research"),
        ("peer_evolution_pitfalls", "audit_peer_evolution"),
        ("four_task_implementation", "audit_four_tasks"),
        ("four_task_mock_e2e", "audit_four_task_mock_e2e"),
        ("visual_neural_network", "audit_model"),
        ("interactive_gui", "audit_gui"),
        ("core_loop_mock", "audit_core_loop"),
        ("real_independent_corpus", "audit_real_corpus"),
        ("human_confirmed_imports", "audit_real_imports"),
        ("learning_first_safety", "audit_safety"),
        ("real_task_closure", "audit_real_task_closure"),
    ):
        monkeypatch.setattr(
            auditor,
            function_name,
            lambda _root, check_id=check_id: auditor._check(check_id, check_id, "passed", []),
        )
    monkeypatch.setattr(
        auditor,
        "audit_real_model_evaluation",
        lambda _root, _corpus, _imports, **_kwargs: auditor._check("real_model_evaluation", "real_model_evaluation", "passed", []),
    )
    monkeypatch.setattr(auditor, "audit_process_requirements", lambda _root: [
        auditor._check(check_id, check_id, "passed", []) for check_id in auditor.PROCESS_CHECK_IDS
    ])
    original_write = auditor._write_completion_report

    def write_under_lock(output, report):
        with pytest.raises(PermissionError):
            model_path.write_bytes(b"replacement during report write")
        original_write(output, report)

    monkeypatch.setattr(auditor, "_write_completion_report", write_under_lock)
    output = tmp_path / "data/reports/evaluation_output.json"
    output.parent.mkdir(parents=True)
    output.write_text('{"old": true}', encoding="utf-8")

    auditor.audit_objective(tmp_path, out_path=output, run_tests=False)

    assert output.is_file()
    assert model_path.read_bytes() == b"model"

    def fail_write(_output, _report):
        raise OSError("disk full")

    monkeypatch.setattr(auditor, "_write_completion_report", fail_write)
    with pytest.raises(OSError, match="disk full"):
        auditor.audit_objective(tmp_path, out_path=output, run_tests=False)


def test_evaluation_report_replacement_after_validation_is_rejected(tmp_path: Path, monkeypatch) -> None:
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    (model_root / "uinet.pt").write_bytes(b"model")
    report_path = tmp_path / "data/reports/evaluation_replacement.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text('{"real_samples": 1}', encoding="utf-8")

    def validate_then_replace(_root, _report):
        report_path.write_text('{"real_samples": 2}', encoding="utf-8")
        return True

    monkeypatch.setattr(auditor, "_valid_real_model_evaluation_report", validate_then_replace)

    result = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "passed"},
        {"status": "passed"},
    )

    assert result["details"]["passing_real_evaluations"] == []


def test_production_snapshot_loader_uses_bytes_without_temp_models(tmp_path: Path, monkeypatch) -> None:
    from astralpilot.perception.uinet import infer
    from astralpilot.perception.uinet.model import (
        PilotNet,
        PilotNetConfig,
        embedding_head_sha256,
        save_checkpoint,
    )
    from astralpilot.perception.uinet.ood import OodDetector

    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    model_path = model_root / "uinet.pt"
    ood_path = model_root / "uinet_ood.npz"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    save_checkpoint(model_path, model, model_cfg)
    detector = OodDetector(["world"])
    detector.source_checkpoint_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()
    detector.embedding_head_sha256 = embedding_head_sha256(model)
    detector.bank = np.zeros((1, 4), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, model.feat_dim), dtype=np.float32)
    detector.save(ood_path)
    captured = {}

    class RecordingPredictor:
        def __init__(self, cfg):
            self.cfg = cfg
            captured["cfg"] = cfg

        def info(self):
            return {
                "ready": True,
                "ood": True,
                "checkpoint_aligned": True,
                "embedding_dim": 4,
                "backend": "torch",
                "embedding_head_sha256": "a" * 64,
                "artifact_sha256": hashlib.sha256(self.cfg.model_bytes).hexdigest(),
                "ood_sha256": hashlib.sha256(self.cfg.ood_bytes).hexdigest(),
                "labels_artifact_sha256": hashlib.sha256(self.cfg.model_bytes).hexdigest(),
            }

    monkeypatch.setattr(infer, "UiNetPredictor", RecordingPredictor)
    loaded = auditor._load_production_predictor(tmp_path, "torch")

    assert loaded is not None
    cfg = captured["cfg"]
    assert cfg.model_bytes == model_path.read_bytes()
    assert cfg.ood_bytes == ood_path.read_bytes()
    assert cfg.onnx_bytes is None
    assert Path(cfg.model_path) == model_path.resolve()
    assert Path(cfg.ood_path) == ood_path.resolve()
    assert not list(tmp_path.rglob("astralpilot-audit-model-*"))


def test_production_snapshot_loader_rejects_replacement_during_load(tmp_path: Path, monkeypatch) -> None:
    from astralpilot.perception.uinet.infer import UiNetPredictor
    from astralpilot.perception.uinet.model import (
        PilotNet,
        PilotNetConfig,
        embedding_head_sha256,
        save_checkpoint,
    )
    from astralpilot.perception.uinet.ood import OodDetector

    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    model_path = model_root / "uinet.pt"
    ood_path = model_root / "uinet_ood.npz"
    model_cfg = PilotNetConfig(num_labels=1, labels=["world"], base_channels=4, embed_dim=4)
    model = PilotNet(model_cfg)
    save_checkpoint(model_path, model, model_cfg)
    detector = OodDetector(["world"])
    detector.source_checkpoint_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()
    detector.embedding_head_sha256 = embedding_head_sha256(model)
    detector.bank = np.zeros((1, 4), dtype=np.float32)
    detector.bank_labels = np.array([0], dtype=np.int64)
    detector.features = np.zeros((1, model.feat_dim), dtype=np.float32)
    detector.save(ood_path)
    original_info = UiNetPredictor.info

    def info_then_replace(predictor):
        info = original_info(predictor)
        model_path.write_bytes(b"replaced during snapshot load")
        return info

    monkeypatch.setattr(UiNetPredictor, "info", info_then_replace)

    assert auditor._load_production_predictor(tmp_path, "torch") is None


def test_production_root_anchors_match_split_and_load_both_backends() -> None:
    root = Path(__file__).resolve().parents[1]
    split = json.loads(
        (
            root
            / "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json"
        ).read_text(encoding="utf-8")
    )
    baseline = split["production_baseline"]
    approval = json.loads((root / auditor.PRODUCTION_APPROVAL_MANIFEST).read_text(encoding="utf-8"))
    assert approval["split_manifest"]["sha256"] == hashlib.sha256(
        (root / approval["split_manifest"]["path"]).read_bytes()
    ).hexdigest()
    assert set(approval["artifacts"]) == set(auditor.TRUSTED_PRODUCTION_SHA256)
    for name, expected_hash in auditor.TRUSTED_PRODUCTION_SHA256.items():
        assert approval["artifacts"][name] == {
            "path": f"assets/models/{name}",
            "sha256": expected_hash,
        }
    assert baseline["model_sha256"] == auditor.TRUSTED_PRODUCTION_SHA256["uinet.pt"]
    assert baseline["ood_sha256"] == auditor.TRUSTED_PRODUCTION_SHA256["uinet_ood.npz"]
    assert auditor._production_approval_manifest_matches(root) is True
    assert auditor._trusted_production_hashes_match(root, tuple(auditor.TRUSTED_PRODUCTION_SHA256))

    for backend in ("torch", "onnx"):
        loaded = auditor._load_production_predictor(root, backend)
        assert loaded is not None, backend
        predictor, info = loaded
        assert predictor.info()["ready"] is True
        assert info["backend"] == backend
        assert info["checkpoint_aligned"] is True
        assert info["embedding_head_sha256"] == auditor.TRUSTED_EMBEDDING_HEAD_SHA256
        assert info["ood_sha256"] == auditor.TRUSTED_PRODUCTION_SHA256["uinet_ood.npz"]
        expected_model = "uinet.onnx" if backend == "onnx" else "uinet.pt"
        assert info["artifact_sha256"] == auditor.TRUSTED_PRODUCTION_SHA256[expected_model]


def test_production_approval_manifest_rejects_missing_or_mismatched_binding(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[1]
    assert auditor._production_approval_manifest_matches(root) is True

    monkeypatch.setattr(auditor, "PRODUCTION_APPROVAL_MANIFEST", "data/reports/missing-approval.json")
    assert auditor._production_approval_manifest_matches(root) is False

    monkeypatch.setattr(
        auditor,
        "PRODUCTION_APPROVAL_MANIFEST",
        "data/reports/objective_rounds/objective_025_map_blind_baseline/production_approval_manifest.json",
    )
    monkeypatch.setitem(auditor.TRUSTED_PRODUCTION_SHA256, "uinet.onnx", "0" * 64)
    assert auditor._production_approval_manifest_matches(root) is False


@pytest.mark.parametrize("backend", ["torch", "onnx"])
@pytest.mark.parametrize("manifest_case", ["missing", "mismatched_onnx_hash", "mismatched_split_hash"])
def test_production_load_rejects_missing_or_mismatched_approval(
    tmp_path: Path, monkeypatch, backend: str, manifest_case: str
) -> None:
    root = Path(__file__).resolve().parents[1]
    approval_path = root / auditor.PRODUCTION_APPROVAL_MANIFEST
    bad_manifest = tmp_path / f"{manifest_case}.json"
    if manifest_case != "missing":
        payload = json.loads(approval_path.read_text(encoding="utf-8"))
        if manifest_case == "mismatched_onnx_hash":
            payload["artifacts"]["uinet.onnx"]["sha256"] = "0" * 64
        else:
            payload["split_manifest"]["sha256"] = "0" * 64
        bad_manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(auditor, "PRODUCTION_APPROVAL_MANIFEST", str(bad_manifest))

    assert auditor._production_approval_manifest_matches(root) is False
    assert auditor._load_production_predictor(root, backend) is None


def test_real_model_evaluation_rejects_bad_approval_before_production_load(
    tmp_path: Path, monkeypatch, real_preflight_factory
) -> None:
    report = _make_passing_user_evaluation(tmp_path, monkeypatch, real_preflight_factory)
    monkeypatch.setattr(auditor, "ROOT", tmp_path)
    monkeypatch.setattr(auditor, "PRODUCTION_APPROVAL_MANIFEST", "data/reports/missing-approval.json")
    snapshot_calls = []
    original_snapshot = auditor._snapshot_production_artifact

    def record_snapshot(*args, **kwargs):
        snapshot_calls.append((args, kwargs))
        return original_snapshot(*args, **kwargs)

    monkeypatch.setattr(auditor, "_snapshot_production_artifact", record_snapshot)
    assert auditor._valid_real_model_evaluation_report(tmp_path, report) is False
    assert snapshot_calls == []


@pytest.mark.parametrize("backend", ["torch", "onnx"])
def test_production_load_rejects_approval_replaced_during_load(
    tmp_path: Path, monkeypatch, backend: str
) -> None:
    from astralpilot.perception.uinet.infer import UiNetPredictor

    root = Path(__file__).resolve().parents[1]
    approval_path = root / auditor.PRODUCTION_APPROVAL_MANIFEST
    temp_manifest = tmp_path / "approval.json"
    temp_manifest.write_bytes(approval_path.read_bytes())
    monkeypatch.setattr(auditor, "PRODUCTION_APPROVAL_MANIFEST", str(temp_manifest))
    original_ensure_loaded = UiNetPredictor.ensure_loaded

    def replace_then_load(predictor):
        temp_manifest.write_text('{"schema_version": 1, "round_id": "objective_025_map_blind_baseline"}', encoding="utf-8")
        return original_ensure_loaded(predictor)

    monkeypatch.setattr(UiNetPredictor, "ensure_loaded", replace_then_load)
    assert auditor._load_production_predictor(root, backend) is None


@pytest.mark.parametrize("backend", ["torch", "onnx"])
def test_production_bytes_survive_real_artifact_replacement_during_load(
    tmp_path: Path, monkeypatch, backend: str
) -> None:
    import torch

    from astralpilot.perception.uinet.infer import UiNetPredictor
    from astralpilot.perception.uinet.model import load_checkpoint
    from astralpilot.perception.uinet.ood import OodDetector

    production_root = Path(__file__).resolve().parents[1]
    source_root = production_root / "assets/models"
    model_root = tmp_path / "assets/models"
    model_root.mkdir(parents=True)
    originals = {
        name: (source_root / name).read_bytes()
        for name in ("uinet.pt", "uinet.onnx", "uinet_ood.npz")
    }
    paths = {name: model_root / name for name in originals}
    for name, payload in originals.items():
        paths[name].write_bytes(payload)
        monkeypatch.setitem(auditor.TRUSTED_PRODUCTION_SHA256, name, hashlib.sha256(payload).hexdigest())

    original_ensure_loaded = UiNetPredictor.ensure_loaded

    def replace_then_load(predictor):
        try:
            for name, path in paths.items():
                path.write_bytes(b"replaced while ensure_loaded was running: " + name.encode())
            return original_ensure_loaded(predictor)
        finally:
            for name, path in paths.items():
                path.write_bytes(originals[name])

    monkeypatch.setattr(UiNetPredictor, "ensure_loaded", replace_then_load)
    loaded = auditor._load_production_predictor(tmp_path, backend)
    assert loaded is not None
    predictor, info = loaded
    expected_name = "uinet.onnx" if backend == "onnx" else "uinet.pt"
    assert info["artifact_sha256"] == hashlib.sha256(originals[expected_name]).hexdigest()
    assert info["ood_sha256"] == hashlib.sha256(originals["uinet_ood.npz"]).hexdigest()
    assert predictor._ood is not None
    expected_ood = OodDetector.load(originals["uinet_ood.npz"])
    for field in ("bank", "bank_labels", "features", "_class_mean", "_shared_prec"):
        np.testing.assert_array_equal(getattr(predictor._ood, field), getattr(expected_ood, field))
    assert predictor._ood.labels == expected_ood.labels
    assert predictor._ood.source_checkpoint_sha256 == expected_ood.source_checkpoint_sha256
    assert predictor._ood.embedding_head_sha256 == expected_ood.embedding_head_sha256
    assert predictor._ood.temperature == expected_ood.temperature
    assert predictor._ood._knn_q == expected_ood._knn_q
    assert predictor._ood._maha_q == expected_ood._maha_q
    assert predictor._ood.calibration == expected_ood.calibration
    expected_model, _, _ = load_checkpoint(originals["uinet.pt"], device="cpu")
    expected_model.eval()
    if backend == "torch":
        assert predictor._torch_model is not None
        assert torch.equal(predictor._torch_model.cls_head.bias, expected_model.cls_head.bias)
        assert torch.equal(predictor._torch_model.cls_head.weight, expected_model.cls_head.weight)
    else:
        assert predictor._sess is not None
        probe = np.linspace(
            -1.0,
            1.0,
            3 * predictor.cfg.input_h * predictor.cfg.input_w,
            dtype=np.float32,
        ).reshape(1, 3, predictor.cfg.input_h, predictor.cfg.input_w)
        with torch.no_grad():
            expected_logits, expected_embedding = expected_model(torch.from_numpy(probe))
        actual_logits, actual_embedding = predictor._sess.run(
            None,
            {predictor._sess.get_inputs()[0].name: probe},
        )
        np.testing.assert_allclose(actual_logits, expected_logits.numpy(), rtol=1e-5, atol=1e-5)
        np.testing.assert_allclose(actual_embedding, expected_embedding.numpy(), rtol=1e-5, atol=1e-5)


def _nn_pilot_frames() -> list[dict]:
    labels = ["world", "map", "dialog", "interact_prompt", "phone_menu", "unknown"]
    return [
        {
            "label": "world",
            "nn": {"labels": {"dialog": 0.41012}, "known": False, "ood_score": 0.5848},
            "model": {"ready": True, "backend": "onnx", "num_labels": len(labels), "labels": labels},
        },
        {
            "label": "map",
            "nn": {"labels": {"unknown": 0.91101}, "known": False, "ood_score": 0.2484},
            "model": {"ready": True, "backend": "onnx", "num_labels": len(labels), "labels": labels},
        },
        {
            "label": "dialog",
            "nn": {"labels": {"interact_prompt": 0.44062}, "known": False, "ood_score": 0.5734},
            "model": {"ready": True, "backend": "onnx", "num_labels": len(labels), "labels": labels},
        },
        {
            "label": "light_cone_detail",
            "nn": {"labels": {"phone_menu": 0.25734}, "known": False, "ood_score": 0.6286},
            "model": {"ready": True, "backend": "onnx", "num_labels": len(labels), "labels": labels},
        },
    ]


def test_real_nn_pilot_is_reported_without_passing_independent_gate(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/real_nn_pilot_evaluation.json"
    report_path.parent.mkdir(parents=True)
    frames = _nn_pilot_frames()
    nn_summary = real_evaluator.summarize_nn(frames)
    report_path.write_text(json.dumps({
        "schema_version": 1,
        "mode": "offline_real_sample_evaluation",
        "error_count": 0,
        "gate_passed": None,
        "frames": frames,
        **{field: False for field in auditor.SAFETY_FALSE_FIELDS},
        "nn_summary": nn_summary,
    }), encoding="utf-8")

    check = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "failed"},
        {"status": "failed"},
    )

    assert check["status"] == "failed"
    assert check["details"]["passing_real_evaluations"] == []
    assert check["details"]["real_nn_pilot_evaluations"][0]["supported_top1_accuracy"] == 0.0
    assert check["details"]["real_nn_pilot_evaluations"][0]["threshold_gate_passed"] is None
    assert check["details"]["real_nn_pilot_evaluations"][0]["nn_summary_recomputed"] is True


def test_forged_real_nn_pilot_summary_is_not_counted(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/forged_real_nn_pilot_evaluation.json"
    report_path.parent.mkdir(parents=True)
    frames = _nn_pilot_frames()
    nn_summary = real_evaluator.summarize_nn(frames)
    nn_summary["supported_top1_accuracy"] = 1.0
    report_path.write_text(json.dumps({
        "schema_version": 1,
        "mode": "offline_real_sample_evaluation",
        "error_count": 0,
        "gate_passed": True,
        "frames": frames,
        **{field: False for field in auditor.SAFETY_FALSE_FIELDS},
        "nn_summary": nn_summary,
    }), encoding="utf-8")

    check = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "failed"},
        {"status": "failed"},
    )

    assert check["details"]["real_nn_pilot_evaluations"] == []


def test_unsafe_real_nn_pilot_is_not_counted(tmp_path: Path) -> None:
    report_path = tmp_path / "data/reports/unsafe_real_nn_pilot_evaluation.json"
    report_path.parent.mkdir(parents=True)
    report = {
        "schema_version": 1,
        "mode": "offline_real_sample_evaluation",
        "error_count": 0,
        "nn_summary": {"samples": 4},
        **{field: False for field in auditor.SAFETY_FALSE_FIELDS},
    }
    report["keyboard_mouse_input_sent"] = True
    report_path.write_text(json.dumps(report), encoding="utf-8")

    check = auditor.audit_real_model_evaluation(
        tmp_path,
        {"status": "failed"},
        {"status": "failed"},
    )

    assert check["status"] == "failed"
    assert check["details"]["real_nn_pilot_evaluations"] == []


def test_tampered_preflight_report_fails_import_audit(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    _make_user_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    report_path = tmp_path / "data/user_screenshot_imports/mail/import_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    preflight_path = Path(report["preflight_report"]["path"])
    preflight_report = json.loads(preflight_path.read_text(encoding="utf-8"))
    preflight_report["ready_for_real_import"] = False
    preflight_path.write_text(json.dumps(preflight_report, ensure_ascii=False, indent=2), encoding="utf-8")

    result = auditor.audit_real_imports(tmp_path)

    assert result["status"] == "failed"
    assert result["details"]["real_receipts"] == 0
    assert result["details"]["errors"]


def test_tampered_user_screenshot_jsonl_fails_closed(tmp_path: Path, monkeypatch, real_preflight_factory) -> None:
    jsonl = _make_user_import(tmp_path, monkeypatch, real_preflight_factory=real_preflight_factory)
    record = json.loads(jsonl.read_text(encoding="utf-8"))
    record["labels"] = ["sign_in"]
    jsonl.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    result = auditor.audit_real_imports(tmp_path)

    assert result["status"] == "failed"
    assert result["details"]["real_receipts"] == 0
    assert result["details"]["errors"]


def _github_sync_state(
    root: Path,
    *,
    status: str = "not_configured",
    pending_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    log_path = root / "data/reports/handoff/github_preflight_test.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("fixture preflight\n", encoding="utf-8")
    configured = status != "not_configured"
    commit = "a" * 40 if status == "synced" else None
    return {
        "schema_version": 1,
        "mode": "astralpilot_github_sync",
        "status": status,
        "repository_url": "https://github.com/example/astralpilot" if configured else None,
        "owner": "example" if configured else None,
        "repo": "astralpilot" if configured else None,
        "visibility": "private" if configured else None,
        "remote": "origin" if configured else None,
        "branch": "main" if configured else None,
        "last_successful_commit_sha": commit,
        "pending_files": pending_files or [],
        "failure_reason": (
            "fixture failure" if status == "failed"
            else "fixture: repository creation not authorized" if status == "not_configured"
            else None
        ),
        "recovery_requires_sync": status != "synced",
        "updated_at": "2026-11-30T00:00:00Z",
        "authorization": {
            "user_confirmed": configured,
            "confirmed_at": "2026-11-30T00:00:00Z" if configured else None,
            "account": "example" if configured else None,
            "repository_name": "astralpilot" if configured else None,
            "visibility": "private" if configured else None,
            "description": "fixture" if configured else None,
            "license": "MIT" if configured else None,
            "default_branch": "main" if configured else None,
            "non_code_upload_allowed": False,
            "confirmation_evidence": "fixture confirmation" if configured else None,
        },
        "preflight": {
            "checked_at": "2026-11-30T00:00:00Z",
            "gh_available": True,
            "gh_authenticated": True,
            "gh_account": "example",
            "git_repository": configured,
            "git_remote_present": configured,
            "gitignore_exists": True,
            "license_exists": True,
            "log_path": "data/reports/handoff/github_preflight_test.log",
            "log_sha256": hashlib.sha256(log_path.read_bytes()).hexdigest(),
        },
        "last_push": {
            "pushed_at": "2026-11-30T00:00:00Z",
            "commit_sha": commit,
            "branch": "main",
            "remote": "origin",
            "result": "success",
            "exit_code": 0,
        } if status == "synced" else None,
        "failure_history": [{"round_id": "fixture", "at": "2026-11-30T00:00:00Z", "reason": "fixture failure"}] if status == "failed" else [],
        "consecutive_failure_count": 1 if status == "failed" else 0,
        "auto_sync_paused": False,
    }


def _pending_file(root: Path, relative: str, *, category: str = "code") -> dict[str, Any]:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fixture\n")
    return {
        "path": relative,
        "category": category,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "privacy_reviewed": True,
        "contains_account_info": False,
        "upload_authorized": True,
        "license_cleared": True,
        "lfs_required": False,
        "lfs_tracked": False,
        "large_file_approval_evidence": None,
    }


def test_github_sync_not_configured_is_blocked_not_passed(tmp_path: Path, monkeypatch) -> None:
    state = _github_sync_state(tmp_path)
    (tmp_path / "github_sync.json").write_text(json.dumps(state), encoding="utf-8")
    observed = {
        "checked_at": "2026-11-30T00:00:00Z",
        "gh_available": True,
        "gh_authenticated": True,
        "gh_account": "example",
        "git_repository": False,
        "git_remote_present": False,
        "gitignore_exists": True,
        "license_exists": True,
    }
    monkeypatch.setattr(auditor, "inspect_github_preflight", lambda _root: observed)

    check = auditor.audit_github_sync(tmp_path)

    assert check["status"] == "blocked_by_authorization"
    assert check["details"]["errors"] == []


@pytest.mark.parametrize("status", ["pending", "failed"])
def test_github_sync_unfinished_states_fail(tmp_path: Path, monkeypatch, status: str) -> None:
    pending = [_pending_file(tmp_path, "scripts/example.py")] if status == "pending" else []
    state = _github_sync_state(tmp_path, status=status, pending_files=pending)
    (tmp_path / "github_sync.json").write_text(json.dumps(state), encoding="utf-8")
    observed = {
        "checked_at": "2026-11-30T00:00:00Z",
        "gh_available": True,
        "gh_authenticated": True,
        "gh_account": "example",
        "git_repository": True,
        "git_remote_present": True,
        "gitignore_exists": True,
        "license_exists": True,
    }
    monkeypatch.setattr(auditor, "inspect_github_preflight", lambda _root: observed)
    monkeypatch.setattr(auditor, "inspect_git_state", lambda _root: {
        "is_repository": True,
        "branch": "main",
        "head": None,
        "remotes": {"origin": "https://github.com/example/astralpilot.git"},
        "dirty_files": [],
        "dirty_state_known": True,
        "probe_errors": [],
        "status": {"returncode": 0, "stdout": "", "stderr": ""},
    })

    check = auditor.audit_github_sync(tmp_path)

    assert check["status"] == "failed"
    assert check["details"]["status"] == status


@pytest.mark.parametrize("case", [
    "missing_field", "bool_schema", "bad_status", "bad_owner", "bad_url", "bad_branch",
    "bad_commit", "unconfirmed_config", "bad_recovery", "pending_without_files",
    "failed_without_history", "repeated_failure_not_paused", "synced_with_pending",
    "synced_without_push", "synced_bad_push_identity", "preflight_log_hash",
])
def test_github_sync_state_rejects_tampering(tmp_path: Path, case: str) -> None:
    status = "synced" if case.startswith("synced") else "failed" if case.startswith("failed") or case == "repeated_failure_not_paused" else "pending"
    state = _github_sync_state(tmp_path, status=status, pending_files=[_pending_file(tmp_path, "scripts/example.py")])
    if case == "missing_field":
        state.pop("remote")
    elif case == "bool_schema":
        state["schema_version"] = True
    elif case == "bad_status":
        state["status"] = "complete"
    elif case == "bad_owner":
        state["owner"] = "../example"
    elif case == "bad_url":
        state["repository_url"] = "https://github.com/other/astralpilot"
    elif case == "bad_branch":
        state["branch"] = "main..evil"
    elif case == "bad_commit":
        state["last_successful_commit_sha"] = "not-a-sha"
    elif case == "unconfirmed_config":
        state["authorization"]["user_confirmed"] = False
    elif case == "bad_recovery":
        state["recovery_requires_sync"] = False
    elif case == "pending_without_files":
        state["pending_files"] = []
    elif case == "failed_without_history":
        state["failure_history"] = []
    elif case == "repeated_failure_not_paused":
        state["consecutive_failure_count"] = 2
    elif case == "synced_with_pending":
        state["pending_files"] = [_pending_file(tmp_path, "scripts/example.py")]
    elif case == "synced_without_push":
        state["last_push"] = None
    elif case == "synced_bad_push_identity":
        state["last_push"]["branch"] = "other"
    elif case == "preflight_log_hash":
        state["preflight"]["log_sha256"] = "0" * 64

    errors = auditor.validate_github_sync_state(state, root=tmp_path, verify_files=True)

    assert errors, case


@pytest.mark.parametrize("relative", [
    ".env", ".env.local", "id_rsa", "credentials.json", "secret_token.txt",
    ".venv/lib/python.py", "__pycache__/example.pyc", "build/output.txt",
    "scripts/example.tmp", "scripts/example.pyc", "../escape.py", "/absolute.py",
    "scripts\\windows.py", "scripts/example.py",
])
def test_github_pending_files_reject_sensitive_or_unsafe_paths(tmp_path: Path, relative: str) -> None:
    authorization = {"non_code_upload_allowed": False}
    if relative == "scripts/example.py":
        item = _pending_file(tmp_path, relative)
        item["sha256"] = "0" * 64
    else:
        item = {
            "path": relative,
            "category": "code",
            "bytes": 0,
            "sha256": "0" * 64,
            "privacy_reviewed": True,
            "contains_account_info": False,
            "upload_authorized": True,
            "license_cleared": True,
            "lfs_required": False,
            "lfs_tracked": False,
            "large_file_approval_evidence": None,
        }

    errors = auditor.validate_github_pending_files(tmp_path, [item], authorization)

    assert errors, relative


@pytest.mark.parametrize("suffix,category", [
    (".pt", "model"), (".csv", "dataset"), (".png", "screenshot"), (".mp4", "video"),
    (".md", "report"), (".json", "manifest"),
])
def test_github_pending_files_require_non_code_upload_authorization(tmp_path: Path, suffix: str, category: str) -> None:
    item = _pending_file(tmp_path, f"data/example{suffix}", category=category)

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": False})

    assert any("non-code upload not authorized" in error for error in errors)


def test_github_report_path_cannot_be_mislabeled_as_code(tmp_path: Path) -> None:
    item = _pending_file(tmp_path, "data/reports/private_report.json", category="code")

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": False})

    assert any("category mislabels report/manifest path" in error for error in errors), errors
    assert any("non-code upload not authorized" in error for error in errors), errors


def test_github_pending_file_requires_privacy_and_license_review(tmp_path: Path) -> None:
    item = _pending_file(tmp_path, "data/report.json", category="report")
    item["privacy_reviewed"] = False
    item["license_cleared"] = False
    item["contains_account_info"] = True

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": True})

    assert any("privacy review" in error for error in errors)
    assert any("account info" in error for error in errors)
    assert any("license" in error for error in errors)


def test_github_pending_file_rejects_secret_content(tmp_path: Path) -> None:
    item = _pending_file(tmp_path, "scripts/example.py")
    (tmp_path / "scripts/example.py").write_text("token = 'ghp_" + "A" * 36 + "'\n", encoding="utf-8")
    item["bytes"] = (tmp_path / "scripts/example.py").stat().st_size
    item["sha256"] = hashlib.sha256((tmp_path / "scripts/example.py").read_bytes()).hexdigest()

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": False})

    assert any("secret pattern" in error for error in errors)


@pytest.mark.parametrize("relative,content", [
    ("config/example.ini", "[auth]\ntoken = ghp_" + "A" * 36 + "\n"),
    ("config/example.cfg", "password = 'dummy-password'\n"),
    ("scripts/example.sh", "export API_KEY='dummy-api-key-value'\n"),
    ("scripts/example.py", "password = 'dummy-password'\n"),
])
def test_github_pending_files_scan_all_text_suffixes(tmp_path: Path, relative: str, content: str) -> None:
    item = _pending_file(tmp_path, relative)
    (tmp_path / relative).write_text(content, encoding="utf-8")
    item["bytes"] = (tmp_path / relative).stat().st_size
    item["sha256"] = hashlib.sha256((tmp_path / relative).read_bytes()).hexdigest()

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": False})

    assert any("secret pattern" in error for error in errors), errors


def test_github_large_file_requires_lfs_and_approval(tmp_path: Path) -> None:
    path = tmp_path / "data/large.bin"
    path.parent.mkdir(parents=True)
    with path.open("wb") as handle:
        handle.truncate(auditor.GITHUB_LARGE_FILE_BYTES + 1)
    item = _pending_file(tmp_path, "data/large.bin", category="other")
    with path.open("wb") as handle:
        handle.truncate(auditor.GITHUB_LARGE_FILE_BYTES + 1)
    item["bytes"] = path.stat().st_size
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": True})

    assert any("large file requires confirmed Git LFS" in error for error in errors), errors
    assert any("approval evidence" in error for error in errors), errors


def test_github_large_file_rejects_self_attested_lfs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(auditor, "GITHUB_LARGE_FILE_BYTES", 1024)
    path = tmp_path / "data/large.bin"
    path.parent.mkdir(parents=True)
    item = _pending_file(tmp_path, "data/large.bin", category="other")
    path.write_bytes(b"x" * 1025)
    item.update({
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "lfs_required": True,
        "lfs_tracked": True,
        "large_file_approval_evidence": "fixture approval",
    })

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": True})

    assert any("Git LFS verification requires a Git repository" in error for error in errors), errors
    assert any("requires .gitattributes" in error for error in errors), errors
    assert any("placeholder" in error for error in errors), errors


def test_github_large_file_accepts_verified_lfs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(auditor, "GITHUB_LARGE_FILE_BYTES", 1024)
    relative = "data/large.bin"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    (tmp_path / ".gitattributes").write_text("*.bin filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
    item = _pending_file(tmp_path, relative, category="other")
    path.write_bytes(b"x" * 1025)
    item.update({
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "lfs_required": True,
        "lfs_tracked": True,
        "large_file_approval_evidence": "user approved 2026-11-30; LFS verified",
    })
    monkeypatch.setattr(auditor, "inspect_git_state", lambda _root: {
        "is_repository": True,
        "branch": "main",
        "head": "a" * 40,
        "remotes": {"origin": "https://github.com/example/astralpilot.git"},
        "dirty_files": [],
        "dirty_state_known": True,
        "probe_errors": [],
        "status": {"returncode": 0, "stdout": "", "stderr": ""},
    })

    def fake_git(_root: Path, *args: str) -> dict[str, Any]:
        if args[0] == "check-attr":
            return {
                "returncode": 0,
                "stdout": (
                    f"{relative}: filter: lfs\n{relative}: diff: lfs\n"
                    f"{relative}: merge: lfs\n{relative}: text: unset\n"
                ),
                "stderr": "",
            }
        if args[:3] == ("lfs", "ls-files", "--name-only"):
            return {"returncode": 0, "stdout": f"{relative}\n", "stderr": ""}
        return {"returncode": 1, "stdout": "", "stderr": "unexpected fixture command"}

    monkeypatch.setattr(auditor, "_run_git", fake_git)

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": True})

    assert errors == []


def test_github_pending_file_rejects_symlink_chain(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    (target / "example.py").write_text("pass\n", encoding="utf-8")
    link = tmp_path / "linked"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("current Windows account cannot create symlinks")
    item = _pending_file(tmp_path, "real/example.py")
    item["path"] = "linked/example.py"

    errors = auditor.validate_github_pending_files(tmp_path, [item], {"non_code_upload_allowed": False})

    assert any("reparse or symlink" in error for error in errors)


def test_github_synced_state_requires_matching_git_reality(tmp_path: Path, monkeypatch) -> None:
    state = _github_sync_state(tmp_path, status="synced")
    monkeypatch.setattr(auditor, "inspect_git_state", lambda _root: {
        "is_repository": True,
        "branch": "main",
        "head": "b" * 40,
        "remotes": {"origin": "https://github.com/example/astralpilot.git"},
        "dirty_files": [],
        "dirty_state_known": True,
        "probe_errors": [],
        "status": {"returncode": 0, "stdout": "", "stderr": ""},
    })
    monkeypatch.setattr(auditor, "_run_git", lambda _root, *args: {"returncode": 0, "stdout": "a" * 40, "stderr": ""})

    errors = auditor.validate_github_sync_state(state, root=tmp_path, verify_files=True, verify_git=True)

    assert "Git HEAD mismatch" in errors


def test_github_synced_state_accepts_matching_git_reality(tmp_path: Path, monkeypatch) -> None:
    state = _github_sync_state(tmp_path, status="synced")
    monkeypatch.setattr(auditor, "inspect_git_state", lambda _root: {
        "is_repository": True,
        "branch": "main",
        "head": "a" * 40,
        "remotes": {"origin": "git@github.com:example/astralpilot.git"},
        "dirty_files": [],
        "dirty_state_known": True,
        "probe_errors": [],
        "status": {"returncode": 0, "stdout": "", "stderr": ""},
    })
    monkeypatch.setattr(auditor, "_run_git", lambda _root, *args: {"returncode": 0, "stdout": "a" * 40, "stderr": ""})

    errors = auditor.validate_github_sync_state(state, root=tmp_path, verify_files=True, verify_git=True)

    assert errors == []


def test_github_synced_state_rejects_failed_status_probe(tmp_path: Path, monkeypatch) -> None:
    state = _github_sync_state(tmp_path, status="synced")
    monkeypatch.setattr(auditor, "inspect_git_state", lambda _root: {
        "is_repository": True,
        "branch": "main",
        "head": "a" * 40,
        "remotes": {"origin": "https://github.com/example/astralpilot.git"},
        "dirty_files": [],
        "dirty_state_known": False,
        "probe_errors": ["git status --porcelain failed: fixture"],
        "status": {"returncode": 1, "stdout": "", "stderr": "fixture"},
    })
    monkeypatch.setattr(auditor, "_run_git", lambda _root, *args: {"returncode": 0, "stdout": "a" * 40, "stderr": ""})

    errors = auditor.validate_github_sync_state(state, root=tmp_path, verify_files=True, verify_git=True)

    assert "Git status probe failed" in errors
    assert any("Git probe failed" in error for error in errors)
