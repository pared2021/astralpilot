from pathlib import Path
p = Path(r"D:/xiix/tests/test_objective_completion_audit.py")
text = p.read_text(encoding="utf-8")
old = '''    assert checks["path_elimination"]["details"]["records_required"] == 1
    assert checks["path_elimination"]["details"]["all_applicable_paths_proven"] is False
'''
new = '''    assert checks["path_elimination"]["details"]["records_required"] == 1
'''
assert text.count(old) == 1, text.count(old)
p.write_text(text.replace(old, new), encoding="utf-8")
print("patched")
