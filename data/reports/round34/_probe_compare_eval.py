import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
old = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
new = json.loads((ROOT/"data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
print("OLD (round32):", json.dumps({k:old["summary"][k] for k in ("samples","screen_match","screen_match_rate","known_match","known_match_rate")}, ensure_ascii=False))
print("NEW (round34):", json.dumps({k:new["summary"][k] for k in ("samples","screen_match","screen_match_rate","known_match","known_match_rate")}, ensure_ascii=False))
print()
oldp = {f["path"].split("\\")[-1]: f for f in old["frames"]}
newp = {f["path"].split("\\")[-1]: f for f in new["frames"]}
diffs = []
for name, nf in newp.items():
    of = oldp.get(name)
    if not of: continue
    if of.get("screen_id") != nf.get("screen_id") or of.get("known") != nf.get("known"):
        diffs.append((name, of.get("label"), of.get("screen_id"), of.get("known"), nf.get("screen_id"), nf.get("known"), nf.get("reason")))
print("逐帧判定变化:", len(diffs))
for d in diffs:
    print("  ", d[0], "| label=", d[1], "|", d[2], "(known", d[3], ") ->", d[4], "(known", d[5], ")")
    print("      reason:", d[6])
print()
# 新旧错误集合对比
old_err = {f["path"].split("\\")[-1] for f in old["frames"] if f.get("screen_id") != f.get("label")}
new_err = {f["path"].split("\\")[-1] for f in new["frames"] if f.get("screen_id") != f.get("label")}
print("旧错误帧:", len(old_err), sorted(old_err))
print("新错误帧:", len(new_err), sorted(new_err))
print("新增错误:", sorted(new_err - old_err))
print("修复错误:", sorted(old_err - new_err))
