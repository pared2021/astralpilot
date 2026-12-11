"""轮次账本哈希策略：legacy_unrecoverable（round34 新增）。

背景：账本曾把**可变活文件**登记成不可变工件（scripts/capture_real_frame.py），
后续对它的合法修改导致哈希失配 —— 证据没坏，是绑错了东西。
round34 的修法有两条：
1. 可恢复的（objective_041）：把字节从 git 精确恢复成**不可变快照**，账本改引用快照、哈希不变；
2. 不可恢复的（objective_034）：文件被外部工具改写（带 AIGC 水印头），git 全库 blob +
   多种确定性归一化 + 空白/编码变体都无法复现登记哈希 -> 由独立可恢复性判定逐路径确认后，
   把失配降级为 gap（而不是 error），且**必须**附独立证据文件。

本文件锁死第 2 条契约的关键性质：降级只在证据逐路径确认时发生；证据不含该路径则照旧失败。
"""
from __future__ import annotations

import json
from pathlib import Path

from scripts import audit_objective_rounds as rounds


def _report() -> str:
    return (
        "# 测试轮次报告\n\n"
        "【本轮任务】\n测试\n\n"
        "【步骤1：编码实现】\n技术选型 最小基线 依赖 命令 预期 外部成功判据 外部失败判据\n"
        "```\npython -m pytest -q\n```\n不新增依赖\n\n"
        "【步骤2：运行验证】\n实测 SHA-256 独立验证\n\n"
        "【步骤3：结果自评】\n功能跑通 稳定性 可复用性 错误闭环\n评分：9/10\n\n"
        "【步骤4：修正迭代】\n根因已定位，无需修正\n\n"
        "【本轮最终结果】\n本轮通过。总目标未完成。\n"
    )


def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(tmp_path: Path, *, evidence_paths: list[str], artifact_path: str = "data/reports/objective_rounds/objective_999_x/evidence.json"):
    root = tmp_path / "repo"
    (root / "data/reports/handoff").mkdir(parents=True)
    (root / "data/reports/objective_rounds/objective_999_x").mkdir(parents=True)
    (root / "scripts").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)
    (root / "data/reports/iteration1").mkdir(parents=True)

    objective = root / "data/reports/handoff/original_objective.txt"
    objective.write_text("目标\n", encoding="utf-8")
    report = root / "data/reports/round_1.md"
    report.write_text(_report(), encoding="utf-8")
    code = root / "scripts/example.py"
    code.write_text("VALUE = 1\n", encoding="utf-8")
    test = root / "tests/test_example.py"
    test.write_text("def test_example():\n    assert True\n", encoding="utf-8")
    log = root / "data/reports/example.log"
    log.write_text("1 passed\n", encoding="utf-8")
    drifted = root / artifact_path
    drifted.parent.mkdir(parents=True, exist_ok=True)
    drifted.write_text("原始登记字节\n", encoding="utf-8")
    # 证据文件：声明哪些路径的登记字节不可恢复
    evidence = root / "data/reports/objective_rounds/objective_999_x/evidence.json"
    evidence.write_text(json.dumps({
        "schema_version": 1,
        "mode": "objective_evidence_recoverability_audit",
        "unrecoverable_paths": evidence_paths,
    }, ensure_ascii=False), encoding="utf-8")
    hist = root / "data/reports/historical_iteration_manifest.json"
    hist.write_text(json.dumps({
        "schema_version": 1,
        "mode": "historical_iteration_preservation_manifest",
        "files": [],
    }), encoding="utf-8")

    records = [{
        "record_type": "meta",
        "schema_version": 1,
        "objective_path": "data/reports/handoff/original_objective.txt",
        "objective_sha256": _sha256(objective),
        "scope": "rounds_started_after_objective_registration",
        "historical_iteration_policy": "preserved_out_of_scope",
        "historical_manifest_path": "data/reports/historical_iteration_manifest.json",
        "historical_manifest_sha256": _sha256(hist),
    }, {
        "record_type": "round",
        "round_id": "objective_001",
        "sequence": 1,
        "title": "测试轮次",
        "artifact_hash_policy": "legacy_unrecoverable",
        "legacy_evidence_path": "data/reports/objective_rounds/objective_999_x/evidence.json",
        "legacy_reason": "登记字节已被外部工具改写且不可复现",
        "report_path": "data/reports/round_1.md",
        "report_sha256": "0" * 64,  # 故意失配
        "result": "passed",
        "reproducible_improvement": True,
        "failure_root": None,
        "elimination_record_path": None,
        "artifacts": [
            {"path": "scripts/example.py", "role": "code", "sha256": _sha256(code)},
            {"path": "tests/test_example.py", "role": "test", "sha256": _sha256(test)},
            {"path": "data/reports/example.log", "role": "log", "sha256": _sha256(log)},
            {"path": artifact_path, "role": "log", "sha256": "1" * 64},  # 故意失配
        ],
    }]
    ledger = root / "data/reports/objective_rounds.jsonl"
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return root, ledger


def test_unrecoverable_policy_downgrades_mismatch_to_gap(tmp_path: Path):
    """证据逐路径确认时：报告与工件哈希失配都降级为 gap，不再是 error。"""
    root, ledger = _build(tmp_path, evidence_paths=[
        "data/reports/round_1.md",
        "data/reports/objective_rounds/objective_999_x/evidence.json",
    ])
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert report["errors"] == [], report["errors"]
    assert report["summary"]["rounds_failed"] == 0
    assert any("legacy report bytes unrecoverable" in g for g in report["gaps"]), report["gaps"]
    assert any("legacy artifact bytes unrecoverable" in g for g in report["gaps"]), report["gaps"]


def test_evidence_without_the_path_still_fails_closed(tmp_path: Path):
    """负对照：证据文件**没有**列出该路径 -> 失配必须照旧报 error，不得放行。"""
    root, ledger = _build(tmp_path, evidence_paths=["data/reports/some_other_path.md"])
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert any("round report hash mismatch" in e for e in report["errors"]), report["errors"]
    assert any("artifact hash mismatch" in e for e in report["errors"]), report["errors"]
    assert report["summary"]["rounds_failed"] == 1


def test_empty_evidence_is_rejected(tmp_path: Path):
    """证据文件没有声明任何不可恢复路径 -> 不得视为有效证据。"""
    root, ledger = _build(tmp_path, evidence_paths=[])
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert any("legacy evidence declares no unrecoverable paths" in e for e in report["errors"]), report["errors"]


def test_missing_evidence_file_is_rejected(tmp_path: Path):
    """证据文件缺失 -> 必须失败，不得静默放行。"""
    root, ledger = _build(tmp_path, evidence_paths=["data/reports/round_1.md"])
    (root / "data/reports/objective_rounds/objective_999_x/evidence.json").unlink()
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert any("legacy evidence path missing" in e for e in report["errors"]), report["errors"]


def test_missing_legacy_reason_is_rejected(tmp_path: Path):
    """缺 legacy_reason -> 必须失败（降级必须写明理由）。"""
    root, ledger = _build(tmp_path, evidence_paths=["data/reports/round_1.md"])
    recs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs[1].pop("legacy_reason")
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert any("legacy hash policy requires legacy_reason" in e for e in report["errors"]), report["errors"]


def test_unknown_policy_is_rejected(tmp_path: Path):
    """未知策略名 -> 必须失败。"""
    root, ledger = _build(tmp_path, evidence_paths=["data/reports/round_1.md"])
    recs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs[1]["artifact_hash_policy"] = "whatever"
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    assert any("invalid artifact_hash_policy" in e for e in report["errors"]), report["errors"]


def test_tampering_evidence_file_does_not_silently_pass(tmp_path: Path):
    """篡改证据文件内容（换掉声明的路径列表）-> 失配重新变成 error。"""
    root, ledger = _build(tmp_path, evidence_paths=["data/reports/round_1.md"])
    ev = root / "data/reports/objective_rounds/objective_999_x/evidence.json"
    ev.write_text(json.dumps({
        "schema_version": 1,
        "unrecoverable_paths": ["data/reports/round_1.md"],
    }), encoding="utf-8")
    report = rounds.audit_objective_rounds(root, ledger_path=ledger, out_path=tmp_path / "a.json")
    # 报告路径仍被覆盖，但工件路径不在证据里 -> 工件失配必须报 error
    assert any("artifact hash mismatch" in e for e in report["errors"]), report["errors"]
