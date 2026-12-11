"""目标内轮次证据账本的确定性校验与负对照测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts import audit_objective_rounds as rounds


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _report(*, score: str = "9/10") -> str:
    return f"""# 测试轮次报告

【本轮任务】
本轮假设：账本能拒绝缺章节和坏数据；最小功能是验证报告结构；成功判据是校验通过；失败判据是缺证据。
原始材料：项目代码、测试和日志；不新增依赖。

【步骤1：编码实现】
技术选型：Python 标准库。最小基线：JSONL 与 SHA-256。
依赖：不新增依赖。
命令：
```bash
python -m pytest tests/test_audit_objective_rounds.py -q
```
预期：正例通过，负例拒绝。
外部成功判据：冻结测试通过。
外部失败判据：篡改报告或缺失日志仍通过。

【步骤2：运行验证】
实测：12 passed；耗时 0.10s；SHA-256 已绑定。
独立验证：冻结负对照与篡改测试。

【步骤3：结果自评】
本轮评分：**{score}**。
功能跑通：9/10。稳定性：9/10。可复用性：9/10。错误闭环：9/10。
证据支持：账本校验。证据不支持：真实游戏能力。

【步骤4：修正迭代（未跑通电必填）】
根因：初稿缺少哈希复验；修复后重跑通过。未淘汰本方案。

【本轮最终结果】
本轮功能通过。总目标未完成，真实材料仍阻塞。
"""


def _make_root(root: Path, *, count: int = 1, historical: bool = False) -> tuple[Path, list[dict]]:
    if historical:
        historical_path = root / "data/reports/iteration999/summary.json"
        historical_path.parent.mkdir(parents=True)
        historical_path.write_text("{}\n", encoding="utf-8")
    objective = root / "data/reports/handoff/original_objective.txt"
    objective.parent.mkdir(parents=True)
    objective.write_text("完整目标：每日、主线、宝箱、锄大地、神经网络、GUI、截图到键鼠。\n", encoding="utf-8")
    code = root / "scripts/example.py"
    code.parent.mkdir(parents=True, exist_ok=True)
    code.write_text("VALUE = 1\n", encoding="utf-8")
    test = root / "tests/test_example.py"
    test.parent.mkdir(parents=True, exist_ok=True)
    test.write_text("def test_example():\n    assert True\n", encoding="utf-8")
    log = root / "data/reports/example.log"
    log.write_text("1 passed\n", encoding="utf-8")
    historical_files = [
        {"path": path.relative_to(root).as_posix(), "sha256": _sha256(path)}
        for path in sorted((root / "data/reports").glob("iteration*/summary.json"))
    ]
    historical_manifest = root / "data/reports/historical_iteration_manifest.json"
    historical_manifest.write_text(json.dumps({
        "schema_version": 1,
        "mode": "historical_iteration_preservation_manifest",
        "files": historical_files,
    }), encoding="utf-8")
    records: list[dict] = [{
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": "data/reports/handoff/original_objective.txt",
        "objective_sha256": _sha256(objective),
        "scope": "rounds_started_after_objective_registration",
        "historical_iteration_policy": "preserved_out_of_scope",
        "historical_manifest_path": "data/reports/historical_iteration_manifest.json",
        "historical_manifest_sha256": _sha256(historical_manifest),
    }]
    for sequence in range(1, count + 1):
        report = root / f"data/reports/round_{sequence}.md"
        report.write_text(_report(), encoding="utf-8")
        records.append({
            "record_type": "round",
            "round_id": f"objective_{sequence:03d}",
            "sequence": sequence,
            "title": f"测试轮次 {sequence}",
            "artifact_hash_policy": "required",
            "report_path": report.relative_to(root).as_posix(),
            "report_sha256": _sha256(report),
            "result": "passed",
            "reproducible_improvement": True,
            "failure_root": None,
            "elimination_record_path": None,
            "artifacts": [
                {"path": "scripts/example.py", "role": "code", "sha256": _sha256(code)},
                {"path": "tests/test_example.py", "role": "test", "sha256": _sha256(test)},
                {"path": "data/reports/example.log", "role": "log", "sha256": _sha256(log)},
            ],
        })
    ledger = root / "data/reports/objective_rounds.jsonl"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")
    return ledger, records


def _audit(root: Path, ledger: Path, tmp_path: Path) -> dict:
    return rounds.audit_objective_rounds(
        root,
        ledger_path=ledger,
        out_path=tmp_path / "round_audit.json",
    )


def test_valid_round_passes(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path)

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"
    assert report["summary"]["rounds_passed"] == 1
    assert report["rounds"][0]["delivery_ok"] is True
    assert report["rounds"][0]["closure_ok"] is True


def _lifecycle_root(
    tmp_path: Path, name: str = "github_sync.json", initial: str = '{"status": "not_configured"}\n'
) -> tuple[Path, list[dict]]:
    """Fixture root whose round also binds a mutable lifecycle state file (github_sync.json / .gitignore)."""
    ledger, records = _make_root(tmp_path)
    state = tmp_path / name
    state.write_text(initial, encoding="utf-8")
    records[1]["artifacts"].append({"path": name, "role": "log", "sha256": _sha256(state)})
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")
    return ledger, records


def _state_item(report: dict, suffix: str) -> dict:
    return next(item for item in report["rounds"][0]["artifacts"] if item["path"].endswith(suffix))


def test_lifecycle_state_artifact_drift_is_exempted_and_disclosed(tmp_path: Path) -> None:
    ledger, records = _lifecycle_root(tmp_path)
    (tmp_path / "github_sync.json").write_text('{"status": "synced"}\n', encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)
    round_result = report["rounds"][0]
    state_item = next(item for item in round_result["artifacts"] if item["path"].endswith("github_sync.json"))

    assert report["status"] == "passed"
    assert round_result["status"] == "passed"
    assert not any("artifact hash mismatch" in error for error in report["errors"])
    assert state_item["exists"] is True
    assert state_item["hash_verified"] is False
    assert state_item["hash_drift_exempt"] is True
    assert state_item["registered_sha256"] == records[1]["artifacts"][3]["sha256"]
    assert state_item["sha256"] != state_item["registered_sha256"]
    assert report["state_artifact_drift"]
    assert any("github_sync.json" in entry for entry in report["state_artifact_drift"])
    assert round_result["state_artifact_drift"]


def test_lifecycle_state_artifact_missing_still_fails_closed(tmp_path: Path) -> None:
    ledger, _ = _lifecycle_root(tmp_path)
    (tmp_path / "github_sync.json").unlink()

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact missing: github_sync.json" in error for error in report["errors"])


def test_lifecycle_state_artifact_requires_registered_hash(tmp_path: Path) -> None:
    ledger, records = _lifecycle_root(tmp_path)
    records[1]["artifacts"][3].pop("sha256")
    (tmp_path / "github_sync.json").write_text('{"status": "synced"}\n', encoding="utf-8")
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash missing: github_sync.json" in error for error in report["errors"])


def test_non_lifecycle_artifact_drift_is_still_rejected(tmp_path: Path) -> None:
    ledger, _ = _lifecycle_root(tmp_path)
    (tmp_path / "data/reports/example.log").write_text("tampered\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any(
        "artifact hash mismatch: data/reports/example.log" in error for error in report["errors"]
    )


def test_gitignore_state_artifact_drift_is_exempted_and_disclosed(tmp_path: Path) -> None:
    ledger, records = _lifecycle_root(tmp_path, ".gitignore", "*.tmp\n")
    (tmp_path / ".gitignore").write_text("*.tmp\n/data/frames/\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)
    round_result = report["rounds"][0]
    state_item = _state_item(report, ".gitignore")

    assert report["status"] == "passed"
    assert round_result["status"] == "passed"
    assert not any("artifact hash mismatch" in error for error in report["errors"])
    assert state_item["exists"] is True
    assert state_item["hash_verified"] is False
    assert state_item["hash_drift_exempt"] is True
    assert state_item["registered_sha256"] == records[1]["artifacts"][3]["sha256"]
    assert state_item["sha256"] != state_item["registered_sha256"]
    assert any(".gitignore" in entry for entry in report["state_artifact_drift"])
    assert any(".gitignore" in entry for entry in round_result["state_artifact_drift"])


def test_gitignore_state_artifact_missing_still_fails_closed(tmp_path: Path) -> None:
    ledger, _ = _lifecycle_root(tmp_path, ".gitignore", "*.tmp\n")
    (tmp_path / ".gitignore").unlink()

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact missing: .gitignore" in error for error in report["errors"])


def test_gitignore_state_artifact_requires_registered_hash(tmp_path: Path) -> None:
    ledger, records = _lifecycle_root(tmp_path, ".gitignore", "*.tmp\n")
    records[1]["artifacts"][3].pop("sha256")
    (tmp_path / ".gitignore").write_text("*.tmp\n/data/frames/\n", encoding="utf-8")
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash missing: .gitignore" in error for error in report["errors"])


def test_lifecycle_exemption_set_is_exact_without_wildcards(tmp_path: Path) -> None:
    assert rounds.LIFECYCLE_STATE_ARTIFACTS == frozenset({"github_sync.json", ".gitignore"})

    ledger, records = _make_root(tmp_path)
    lookalike = tmp_path / ".gitignore.local"
    lookalike.write_text("*.tmp\n", encoding="utf-8")
    records[1]["artifacts"].append({"path": ".gitignore.local", "role": "log", "sha256": _sha256(lookalike)})
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")
    lookalike.write_text("*.tmp\n/secrets/\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash mismatch: .gitignore.local" in error for error in report["errors"])


def test_test_source_artifact_drift_is_still_rejected(tmp_path: Path) -> None:
    ledger, _ = _lifecycle_root(tmp_path)
    (tmp_path / "tests/test_example.py").write_text("def test_example() -> None:\n    assert True\n\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash mismatch: tests/test_example.py" in error for error in report["errors"])


def test_log_artifact_cannot_satisfy_test_role(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    records[1]["artifacts"][1] = {
        "path": "data/reports/example.log",
        "role": "test",
        "sha256": _sha256(tmp_path / "data/reports/example.log"),
    }
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("test artifact must be" in error for error in report["errors"])


def test_duplicate_artifact_path_roles_are_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    records[1]["artifacts"][1]["path"] = "data/reports/example.log"
    records[1]["artifacts"][1]["sha256"] = _sha256(tmp_path / "data/reports/example.log")
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("duplicate artifact path" in error for error in report["errors"])


def test_failed_log_with_matching_hash_is_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    log_path = tmp_path / "data/reports/example.log"
    log_path.write_text("FAILED tests/test_example.py::test_example - 1 failed\n", encoding="utf-8")
    records[1]["artifacts"][2]["sha256"] = _sha256(log_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("explicit failure evidence" in error for error in report["errors"])


def test_expected_failure_log_is_allowed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    log_path = tmp_path / "data/reports/example.log"
    log_path.write_text('{"status": "failed", "passed": false}\n', encoding="utf-8")
    records[1]["artifacts"][2]["sha256"] = _sha256(log_path)
    records[1]["artifacts"][2]["expected_failure"] = True
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"


def test_empty_log_is_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    log_path = tmp_path / "data/reports/example.log"
    log_path.write_text(" \n", encoding="utf-8")
    records[1]["artifacts"][2]["sha256"] = _sha256(log_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("log artifact is empty" in error for error in report["errors"])


def test_nested_historical_failure_is_not_current_failure(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    log_path = tmp_path / "data/reports/example.log"
    log_path.write_text(json.dumps({"status": "passed", "history": [{"status": "failed"}]}) + "\n", encoding="utf-8")
    records[1]["artifacts"][2]["sha256"] = _sha256(log_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"


def test_zero_errors_is_not_failure(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    log_path = tmp_path / "data/reports/example.log"
    log_path.write_text("files=14 errors=0 manifest_sha256=abc\n", encoding="utf-8")
    records[1]["artifacts"][2]["sha256"] = _sha256(log_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"


def test_expected_failure_flag_must_be_boolean(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    records[1]["artifacts"][2]["expected_failure"] = "true"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("expected_failure must be boolean" in error for error in report["errors"])


def test_historical_iteration_is_preserved_but_excluded(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path, historical=True)

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"
    assert report["summary"]["historical_iteration_summaries_excluded"] == 1
    assert report["historical_iterations"]["scope"] == "preserved_out_of_scope"
    assert report["historical_iterations"]["verified"] is True


def test_deleted_historical_iteration_fails_closed(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path, historical=True)
    (tmp_path / "data/reports/iteration999/summary.json").unlink()

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("historical" in error for error in report["errors"])


def test_tampered_historical_iteration_fails_closed(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path, historical=True)
    (tmp_path / "data/reports/iteration999/summary.json").write_text("tampered\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("historical" in error for error in report["errors"])


def test_tampered_report_hash_fails_closed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    report_path = tmp_path / records[1]["report_path"]
    report_path.write_text(report_path.read_text(encoding="utf-8") + "\n篡改\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert report["rounds"][0]["report_hash_ok"] is False
    assert report["rounds"][0]["delivery_ok"] is False
    assert report["rounds"][0]["closure_ok"] is False
    assert any("report hash mismatch" in error for error in report["errors"])


def test_missing_section_fails_closed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    report_path = tmp_path / records[1]["report_path"]
    text = report_path.read_text(encoding="utf-8").replace("【步骤3：结果自评】", "自评")
    report_path.write_text(text, encoding="utf-8")
    records[1]["report_sha256"] = _sha256(report_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("missing or empty sections" in error for error in report["errors"])


def test_missing_log_fails_closed(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path)
    (tmp_path / "data/reports/example.log").unlink()

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact missing" in error for error in report["errors"])


def test_path_traversal_fails_closed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    records[1]["artifacts"][0]["path"] = "../outside.py"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("证据路径必须是根目录内相对路径" in error for error in report["errors"])


def test_invalid_score_fails_closed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    report_path = tmp_path / records[1]["report_path"]
    report_path.write_text(_report(score="11/10"), encoding="utf-8")
    records[1]["report_sha256"] = _sha256(report_path)
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("valid score" in error for error in report["errors"])


def test_duplicate_sequence_fails_closed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path, count=2)
    records[2]["sequence"] = 1
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("contiguous" in error for error in report["errors"])


def test_consecutive_same_root_failure_requires_elimination(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path, count=2)
    for record in records[1:]:
        record["result"] = "failed"
        record["reproducible_improvement"] = False
        record["failure_root"] = "same-root"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert report["path_elimination"][1]["required"] is True
    assert any("requires elimination record" in error for error in report["errors"])


def test_valid_elimination_record_satisfies_trigger(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path, count=2)
    elimination = tmp_path / "data/reports/elimination.md"
    elimination.write_text("淘汰同一根因方案；替代方案采用确定性校验。\n", encoding="utf-8")
    for record in records[1:]:
        record["result"] = "failed"
        record["reproducible_improvement"] = False
        record["failure_root"] = "same-root"
    records[2]["elimination_record_path"] = "data/reports/elimination.md"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "passed"
    assert report["path_elimination"][1]["required"] is True
    assert report["path_elimination"][1]["passed"] is True


def test_consecutive_no_improvement_requires_elimination(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path, count=2)
    for record in records[1:]:
        record["reproducible_improvement"] = False
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert report["path_elimination"][1]["required"] is True


def test_elimination_record_without_trigger_is_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    elimination = tmp_path / "data/reports/elimination.md"
    elimination.write_text("淘汰方案；替代方案。\n", encoding="utf-8")
    records[1]["elimination_record_path"] = "data/reports/elimination.md"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("without consecutive trigger" in error for error in report["errors"])


def test_project_objective_round_ledger_is_valid(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]

    report = rounds.audit_objective_rounds(root, out_path=tmp_path / "project_round_audit.json")

    assert report["status"] == "partial"
    assert report["summary"]["rounds_total"] >= 4
    assert report["summary"]["rounds_partial"] >= 3
    # round34 收敛：两处历史漂移都不再是 error，但**必须仍然可见**（不得被掩盖）：
    # 1) objective_041_clean_clone_verification：round11 合法修改了 scripts/capture_real_frame.py，
    #    而该文件是 round041 登记的证据 → 根因是"把可变活文件登记成不可变工件"。
    #    修法：字节从 git 精确恢复成不可变快照（SHA-256 与登记值逐位一致），账本改引用快照、哈希不变。
    # 2) objective_034_independent_reverify：文件被外部工具改写（带 AIGC 水印头），
    #    git 全库 blob + 多种确定性归一化 + 空白/编码变体均无法复现登记哈希 →
    #    按 legacy_unrecoverable 降级为 gap，附独立可恢复性判定证据。
    assert report["summary"]["rounds_failed"] == 0
    assert report["errors"] == []
    assert report["summary"]["historical_iteration_summaries_excluded"] == 56
    assert report["historical_iterations"]["verified"] is True
    # 降级必须留下可见痕迹：objective_034 的两处不可恢复仍在 gaps 里
    assert any("objective_034_independent_reverify" in gap for gap in report["gaps"])
    assert any("legacy report bytes unrecoverable" in gap for gap in report["gaps"])
    assert any("legacy artifact bytes unrecoverable" in gap for gap in report["gaps"])
    # objective_041 的修复：工件指向不可变快照，登记哈希保持不变
    round41 = next(item for item in report["rounds"] if item["round_id"] == "objective_041_clean_clone_verification")
    capture = next(a for a in round41["artifacts"] if "capture_real_frame.py" in a["path"])
    assert "snapshot_final" in capture["path"], capture
    assert capture["hash_verified"] is True, capture


def test_missing_improvement_flag_is_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path, count=2)
    for record in records[1:]:
        record.pop("reproducible_improvement")
        record["result"] = "unknown"
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("reproducible_improvement must be boolean" in error for error in report["errors"])
    assert any("result must be passed or failed" in error for error in report["errors"])


def test_unknown_record_type_is_rejected(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    records.append({"record_type": "rounds", "sequence": 2})
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("unknown ledger record_type" in error for error in report["errors"])


def test_code_hash_mismatch_is_rejected(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path)
    (tmp_path / "scripts/example.py").write_text("VALUE = 2\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash mismatch" in error for error in report["errors"])


def test_legacy_missing_hash_is_partial_not_passed(tmp_path: Path) -> None:
    ledger, records = _make_root(tmp_path)
    record = records[1]
    record["artifact_hash_policy"] = "legacy_unverified"
    record["legacy_evidence_path"] = record["report_path"]
    record["legacy_reason"] = "测试历史快照缺失"
    record["artifacts"][0].pop("sha256")
    record["artifacts"][1].pop("sha256")
    ledger.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "partial"
    assert report["passed"] is False
    assert report["rounds"][0]["status"] == "partial"
    assert report["gaps"]


def test_log_hash_tamper_is_rejected(tmp_path: Path) -> None:
    ledger, _ = _make_root(tmp_path)
    (tmp_path / "data/reports/example.log").write_text("tampered\n", encoding="utf-8")

    report = _audit(tmp_path, ledger, tmp_path)

    assert report["status"] == "failed"
    assert any("artifact hash mismatch" in error for error in report["errors"])


def test_exit_code_requires_passed_status() -> None:
    assert rounds.audit_exit_code({"status": "passed", "passed": True}) == 0
    assert rounds.audit_exit_code({"status": "failed", "passed": False}) == 1
    assert rounds.audit_exit_code({"status": "passed", "passed": False}) == 1
