import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
old = json.loads((ROOT/"data/reports/round32/_probe_weak_fast_path_r32.json").read_text(encoding="utf-8"))
new = json.loads((ROOT/"data/reports/round34/_probe_weak_fast_path_r34.json").read_text(encoding="utf-8"))
def tot(d): return sum(v["correct_no_ocr"] for v in d["by_label"].values())
print("OLD fast path:", tot(old), "/", len(old["frames"]), " rate=", round(tot(old)/len(old["frames"]),6))
print("NEW fast path:", tot(new), "/", len(new["frames"]), " rate=", round(tot(new)/len(new["frames"]),6))
oldp = {r["name"]: r for r in old["frames"]}
newp = {r["name"]: r for r in new["frames"]}
diffs = [(n, oldp[n].get("label"), oldp[n].get("screen_id"), oldp[n].get("known"), newp[n].get("screen_id"), newp[n].get("known"))
         for n in newp if n in oldp and (oldp[n].get("screen_id") != newp[n].get("screen_id") or oldp[n].get("known") != newp[n].get("known"))]
print("逐帧变化:", len(diffs))
for d in diffs:
    print("  ", d[0], "label=", d[1], "|", d[2], "(known", d[3], ") ->", d[4], "(known", d[5], ")")
print()
print("NEW by_label:", json.dumps(new["by_label"], ensure_ascii=False, indent=1)[:1200])
