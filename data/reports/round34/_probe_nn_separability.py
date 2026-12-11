import json, statistics
from pathlib import Path
ROOT = Path(r"D:/xiix")
d = json.loads((ROOT/"data/reports/round32/eval_weak_206_after_confirm.json").read_text(encoding="utf-8"))
fr = d["frames"]

def nnblock(f): return f.get("nn") or {}

# 1) 两帧零证据帧的 NN 原始输出
zero = [f for f in fr if not (f.get("templates") or []) and float((f.get("sources") or {}).get("ocr") or 0) == 0 and not (f.get("sources") or {}).get("ocr_semantic")]
for f in zero:
    nb = nnblock(f)
    labs = nb.get("labels") or {}
    top = sorted(labs.items(), key=lambda kv: -kv[1])[:4]
    print("FRAME", Path(f["path"]).name, "| label=", f["label"], "| pred=", f["screen_id"], "| known=", f["known"])
    print("   nn.known=", nb.get("known"), " ood_score=", nb.get("ood_score"), " top=", [(k, round(v,4)) for k,v in top])
    if len(top) >= 2:
        print("   margin(top1-top2)=", round(top[0][1]-top[1][1], 4), " relmargin=", round((top[0][1]-top[1][1])/max(top[0][1],1e-9),4))
print()
# 2) 全语料 ood_score / margin 分布，用于看该帧是否可分
rows = []
for f in fr:
    nb = nnblock(f); labs = nb.get("labels") or {}
    if not labs: continue
    top = sorted(labs.items(), key=lambda kv: -kv[1])
    rows.append({
        "name": Path(f["path"]).name, "label": f["label"], "pred": f["screen_id"],
        "ood": nb.get("ood_score"), "known": nb.get("known"),
        "p1": top[0][1], "margin": (top[0][1]-top[1][1]) if len(top)>1 else 0.0,
        "zero_ev": (not (f.get("templates") or [])) and float((f.get("sources") or {}).get("ocr") or 0)==0 and not (f.get("sources") or {}).get("ocr_semantic"),
    })
oods = [r["ood"] for r in rows if isinstance(r["ood"], (int,float))]
print("ood_score 分布: n=",len(oods), "min=",round(min(oods),4), "p50=",round(statistics.median(oods),4), "p90=",round(sorted(oods)[int(len(oods)*0.9)],4), "max=",round(max(oods),4))
for r in sorted(rows, key=lambda r: -(r["ood"] or 0))[:8]:
    print("   high ood:", r["name"], "label=",r["label"],"pred=",r["pred"],"ood=",r["ood"],"known=",r["known"],"p1=",round(r["p1"],4),"zero_ev=",r["zero_ev"])
print()
mg = sorted(rows, key=lambda r: r["margin"])[:8]
for r in mg:
    print("   low margin:", r["name"], "label=",r["label"],"pred=",r["pred"],"margin=",round(r["margin"],4),"p1=",round(r["p1"],4),"zero_ev=",r["zero_ev"])
