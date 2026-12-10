"""比较：启用"unknown 类即拒识"前后，冻结集上的拒识与准确率变化。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROUND = ROOT / "data/reports/round04"
NN_LABELS = {
    "assign", "battle", "battle_victory", "chest_reward", "cutscene", "daily_reward",
    "daily_training", "dialog", "esc_menu", "interact_prompt", "mail", "main_menu",
    "map", "network_error", "phone_menu", "popup", "reward_popup", "sign_in",
    "stamina_farm", "unknown", "world",
}


def summarize(name: str) -> dict:
    report = json.loads((ROUND / name).read_text(encoding="utf-8"))
    frames = report["frames"]
    supported = [f for f in frames if f["label"] in NN_LABELS]
    open_set = [f for f in frames if f["label"] not in NN_LABELS]
    nn_reject_open = sum(1 for f in open_set if not (f.get("nn") or {}).get("known"))
    nn_reject_supported = sum(1 for f in supported if not (f.get("nn") or {}).get("known"))
    fusion_unknown = sum(1 for f in frames if str(f.get("screen_id")) in {"", "unknown"})
    top1 = sum(1 for f in frames if str(f.get("screen_id")) == str(f.get("label")))
    return {
        "file": name,
        "samples": len(frames),
        "screen_top1": top1,
        "screen_top1_rate": round(top1 / len(frames), 6),
        "nn_open_set_frames": len(open_set),
        "nn_open_set_rejected": nn_reject_open,
        "nn_open_set_rejection_rate": round(nn_reject_open / len(open_set), 6) if open_set else None,
        "nn_supported_frames": len(supported),
        "nn_supported_rejected": nn_reject_supported,
        "nn_supported_acceptance_rate": round((len(supported) - nn_reject_supported) / len(supported), 6) if supported else None,
        "fusion_unknown_count": fusion_unknown,
        "fusion_unknown_rate": round(fusion_unknown / len(frames), 6),
    }


out = {
    "before": summarize("eval_clean.json"),
    "after": summarize("eval_clean_after_ood.json"),
}
out["delta"] = {
    "nn_open_set_rejection_rate": round(
        (out["after"]["nn_open_set_rejection_rate"] or 0) - (out["before"]["nn_open_set_rejection_rate"] or 0), 6),
    "screen_top1_rate": round(out["after"]["screen_top1_rate"] - out["before"]["screen_top1_rate"], 6),
}
(ROUND / "ood_fix_comparison.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=2))
