"""round14：按独立复核结论修正冻结提案 v2 的数字口径与限定。

修正三处：
1. template_level.min_score：0.9997 -> 0.9939（自有探针的 held-out 最小值：
   icon_update 0.9996 / icon_logout 0.9939）；
2. 负对照分值补全口径：ROI(pad60) / 全帧 / live_session / 错窗桌面帧；
3. 补独立复核要求写明的三条限定（含"按 Enter 进游戏仅 mock 成立"）。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TARGET = ROOT / "data" / "reports" / "round13" / "freeze_proposal_v2.json"


def main() -> int:
    data = json.loads(TARGET.read_text(encoding="utf-8"))
    data["revised_by"] = "round14（独立复核 VERDICT: PARTIAL 后的口径修正）"
    data["measured_baseline_clean_v2"]["template_level"] = {
        "held_out_login_frames": 11,
        "hit_rate": 1.0,
        "min_score_heldout": 0.9939,
        "min_score_per_template": {"real/login/icon_update_real": 0.9996,
                                    "real/login/icon_logout_real": 0.9939},
        "negative_control_roi_pad60": {"real/login/icon_update_real": 0.311,
                                       "real/login/icon_logout_real": 0.358},
        "negative_control_full_frame_conservative": 0.5488,
        "negative_control_live_session_frames": 0.6449,
        "negative_control_wrong_window_desktop": {"real/login/icon_update_real": 0.161,
                                                    "real/login/icon_logout_real": 0.2463},
        "threshold": 0.9,
        "margin_under_conservative_measure": 0.2551,
        "note": ("负对照分值给三档口径：ROI(pad60) 是运行时搜索区口径，0.5488 是全帧口径（最保守），"
                 "0.6449 来自真实游戏内会话帧；阈值 0.9 之下最保守余量 0.2551。"
                 "错窗桌面帧的分数是 round14 修好探针 glob 后重跑的（旧探针匹配 0 个文件，空跑）。"),
    }
    data["mandatory_caveats"] = [
        "login 11/11 是同会话近重复的功能证据，不是泛化证据：12 帧两两汉明 <=8 的对数 57/66、最小 2，"
        "held-out 帧相对裁剪来源帧汉明 4~10；跨会话泛化仍属 F 的采集范围。",
        "『识别到标题屏 -> 按 Enter 进游戏』目前只在 mock 成立：login 的 4 条出边全指向 mock 模板或"
        "文字『开始游戏』，真实标题屏是『点击进入』；规划器发出的 key(enter) intent 为空会被授权门判"
        "untagged_action 拒绝（fail-closed）；历史实测 Enter 与点击在登录界面都被反作弊拦下，需用户手点。",
        "『全量回归 0 失败』只在工作树成立：真实素材按 .gitignore 不入库，依赖它们的用例在干净克隆里"
        "必须是 skip 而不是 fail（round14 已补守卫；round13 曾有 4 条新增失败）。",
    ]
    TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "min_score": 0.9939,
                      "caveats": len(data["mandatory_caveats"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())