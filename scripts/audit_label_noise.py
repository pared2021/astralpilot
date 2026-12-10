"""round30：把 206 帧弱标注评测集里的**标签噪声**与**真模型错误**分开。

为什么必须分开（实测发现）：
弱监督标签是"OCR 文本命中界面关键词且唯一胜出"推出来的，会把
**别的界面**误标成本界面。实测 17 个 OCR 路径错例里：
- 4 帧弱标 phone_menu，画面其实是**委托(assign)**页 -> 标签错；
- 1 帧弱标 task_menu，画面其实是**桌面截图**（不是游戏）-> 标签错；
- 1 帧弱标 login，画面是**活动登录页**（乐园漫记/开始游戏）-> 标签错；
- 1 帧弱标 mail，画面是**删除确认弹窗** -> 标签错；
把这些算成"模型错"会低估识别率，也会让阈值冻结定在一个虚高的分母上。

本脚本只做**审计**：逐帧列出错例 + 该帧的 OCR 文本证据，供人工判读；
它不改评测集、不改模型，只产出 data/reports/round30/label_audit.json。
标注等级一律 derived（弱监督派生），不冒充人工标注。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MANIFEST = ROOT / "data/reports/round17/manifest_weak_186.json"
CORPUS = ROOT / "data/reports/round17/corpus_titles.json"
EVAL = ROOT / "data/reports/round30/eval_weak_206_after_scoped.json"
OUT = ROOT / "data/reports/round30/label_audit.json"


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    by_sha = {r["sha256"]: r for r in corpus}
    eval_doc = json.loads(EVAL.read_text(encoding="utf-8"))

    rows = []
    for f in eval_doc["frames"]:
        if f["label"] == f.get("screen_id"):
            continue
        r = by_sha.get(f["sha256"], {})
        texts = sorted({t["text"] for t in r.get("texts", [])})
        rows.append({
            "label": f["label"],
            "predicted": f.get("screen_id"),
            "confidence": f.get("confidence"),
            "reason": f.get("reason"),
            "frame": Path(f["path"]).name,
            "weak_evidence": None,
            "ocr_texts_sample": texts[:16],
        })
    weak_by_name = {Path(f["path"]).name: f.get("label_evidence") for f in manifest["frames"]}
    for row in rows:
        row["weak_evidence"] = weak_by_name.get(row["frame"])

    # 按"画面里有没有别的界面自己的关键词"做**候选**判读线索（derived，不做最终结论）
    other_hints = {
        "assign": ["委托", "专属材料", "变更委托", "进行中的委托"],
        "popup": ["确定要删除邮件吗", "提示", "取消", "确认"],
        "login": ["开始游戏", "乐园漫记", "差分宇宙", "月下奇谭"],
        "desktop": ["文件", "编辑", "视图", "搜索", "本地", "pared2021"],
    }
    for row in rows:
        blob = " ".join(row["ocr_texts_sample"])
        row["label_noise_candidates"] = [
            k for k, kws in other_hints.items()
            if sum(1 for kw in kws if kw in blob) >= 2
        ]

    total = len(eval_doc["frames"])
    correct = sum(1 for f in eval_doc["frames"] if f["label"] == f.get("screen_id"))
    noisy = [r for r in rows if r["label_noise_candidates"]]
    out = {
        "schema_version": 1,
        "mode": "label_audit_of_weak_eval_set",
        "label_nature": "derived（弱监督派生的候选线索，非人工标注结论）",
        "eval_file": str(EVAL.relative_to(ROOT)),
        "samples": total,
        "correct": correct,
        "errors": len(rows),
        "errors_with_label_noise_candidates": len(noisy),
        "top1_as_labeled": round(correct / total, 6),
        "top1_excluding_label_noise_candidates": round((correct + len(noisy)) / total, 6),
        "caveats": [
            "label_noise_candidates 只是**候选线索**，必须人工目视复核后才能改标签；本脚本不自动改标签。",
            "改标签会改变评测集分母，阈值冻结必须以复核后的口径为准。",
        ],
        "rows": rows,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, ensure_ascii=False, indent=2))
    for r in rows:
        print(f"  {r['label']:>14} -> {str(r['predicted']):>12}  noise={r['label_noise_candidates']}  {r['frame']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())