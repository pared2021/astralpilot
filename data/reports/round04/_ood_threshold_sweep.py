"""用冻结评测输出扫描 OOD 阈值：开集拒识率 vs 支持集接受率，并给出可冻结的阈值。

数据来源（已冻结、可复跑）：
- data/reports/round04/eval_clean.json（干净集 17 帧）
- data/reports/round04/eval_full.json（全量集 29 帧）

每个帧带 nn.ood_score / nn.known / nn.labels。
"支持集"= 标签在 NN 的 21 类标签集内；"开集"= 标签不在（真实标题屏）。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROUND = ROOT / "data/reports/round04"


def load(name: str) -> list[dict]:
    report = json.loads((ROUND / name).read_text(encoding="utf-8"))
    return report["frames"]


def rows(frames: list[dict]) -> list[dict]:
    out = []
    for frame in frames:
        nn = frame.get("nn") or {}
        labels = nn.get("labels") or {}
        top = max(labels.items(), key=lambda kv: kv[1]) if labels else ("", 0.0)
        out.append({
            "label": frame.get("label"),
            "screen_id": frame.get("screen_id"),
            "ood_score": float(nn.get("ood_score") or 0.0),
            "top1": top[0],
            "top1_prob": float(top[1]),
            "known_now": bool(nn.get("known")),
            "split": frame.get("split") or "",
        })
    return out


def main() -> int:
    clean = rows(load("eval_clean.json"))
    full = rows(load("eval_full.json"))
    model_labels = set()
    for row in full:
        model_labels.add(row["top1"])
    # 支持集/开集判定用**人工标签**是否在 NN 标签集内
    nn_label_set = {
        "assign", "battle", "battle_victory", "chest_reward", "cutscene", "daily_reward",
        "daily_training", "dialog", "esc_menu", "interact_prompt", "mail", "main_menu",
        "map", "network_error", "phone_menu", "popup", "reward_popup", "sign_in",
        "stamina_farm", "unknown", "world",
    }

    def analyze(rows_in: list[dict], name: str) -> dict:
        supported = [r for r in rows_in if r["label"] in nn_label_set]
        open_set = [r for r in rows_in if r["label"] not in nn_label_set]
        curve = []
        for threshold in [round(0.20 + 0.01 * i, 2) for i in range(0, 56)]:
            reject = sum(1 for r in open_set if r["ood_score"] >= threshold)
            accept = sum(1 for r in supported if r["ood_score"] < threshold)
            curve.append({
                "threshold": threshold,
                "open_set_rejected": reject,
                "open_set_total": len(open_set),
                "open_set_rejection_rate": round(reject / len(open_set), 4) if open_set else None,
                "supported_accepted": accept,
                "supported_total": len(supported),
                "supported_acceptance_rate": round(accept / len(supported), 4) if supported else None,
            })
        best = max(
            [c for c in curve if c["open_set_total"] and c["supported_total"]],
            key=lambda c: (c["open_set_rejection_rate"], c["supported_acceptance_rate"]),
            default=None,
        )
        return {
            "split": name,
            "supported_frames": len(supported),
            "open_set_frames": len(open_set),
            "supported_ood_scores": sorted(round(r["ood_score"], 4) for r in supported),
            "open_set_ood_scores": sorted(round(r["ood_score"], 4) for r in open_set),
            "current_threshold_in_artifact": 0.72,
            "current_known_flag_open_set_accepted": sum(1 for r in open_set if r["known_now"]),
            "curve": curve,
            "best_by_open_set_then_accept": best,
        }

    out = {
        "note": "阈值扫描基于已冻结评测输出；支持集判定=人工标签在 NN 21 类标签集内",
        "clean": analyze(clean, "clean"),
        "full": analyze(full, "full"),
    }
    (ROUND / "ood_threshold_sweep.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "clean": {k: v for k, v in out["clean"].items() if k != "curve"},
        "full": {k: v for k, v in out["full"].items() if k != "curve"},
        "curve_clean": [
            c for c in out["clean"]["curve"]
            if c["threshold"] in (0.30, 0.35, 0.38, 0.40, 0.41, 0.42, 0.45, 0.50, 0.60, 0.72)
        ],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
