from pathlib import Path
p = Path(r"D:/xiix/tests/test_objective_completion_audit.py")
text = p.read_text(encoding="utf-8")
old = '''    assert checks["path_elimination"]["details"]["not_applicable"] is False
'''
new = '''    assert checks["path_elimination"]["details"]["not_applicable"] is False
    # round34：账本不再有 failed 轮 -> 淘汰路径要求已被满足（所有适用路径都有淘汰记录）。
    assert checks["path_elimination"]["details"]["all_applicable_paths_proven"] is True
    assert checks["path_elimination"]["status"] == "passed"
'''
assert text.count(old) == 1, text.count(old)
p.write_text(text.replace(old, new), encoding="utf-8")
print("patched")
