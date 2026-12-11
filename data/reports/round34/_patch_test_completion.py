from pathlib import Path
p = Path(r"D:/xiix/tests/test_objective_completion_audit.py")
text = p.read_text(encoding="utf-8")
old = '''def test_process_requirements_use_objective_round_ledger() -> None:
    root = Path(__file__).resolve().parents[1]

    checks = {item["id"]: item for item in auditor.audit_process_requirements(root)}

    assert set(auditor.PROCESS_CHECK_IDS) <= set(checks)
    assert all(checks[check_id]["status"] == "failed" for check_id in auditor.PROCESS_CHECK_IDS)
    assert all(
        checks[check_id]["details"]["round_audit_status"] == "failed"
        for check_id in auditor.PROCESS_CHECK_IDS
    )
    assert all(
        any("objective_034_independent_reverify" in error for error in checks[check_id]["details"]["errors"])
        for check_id in auditor.PROCESS_CHECK_IDS
    )
'''
new = '''def test_process_requirements_use_objective_round_ledger() -> None:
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
'''
assert text.count(old) == 1, text.count(old)
p.write_text(text.replace(old, new), encoding="utf-8")
print("patched")
