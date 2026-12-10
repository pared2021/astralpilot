"""round14：把独立复核的修正写回 round13 状态文件。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TARGET = ROOT / "data" / "reports" / "round13" / "round13_state.json"


def main() -> int:
    data = json.loads(TARGET.read_text(encoding="utf-8"))
    measured = data["measured_results"]
    measured["template_level"]["min_score"] = 0.9939
    measured["template_level"]["min_score_per_template"] = {
        "real/login/icon_update_real": 0.9996,
        "real/login/icon_logout_real": 0.9939,
    }
    measured["template_level"]["negative_control_full_frame_conservative"] = 0.5488
    measured["template_level"]["negative_control_live_session_frames"] = 0.6449
    measured["template_level"]["negative_control_wrong_window_desktop"] = {
        "real/login/icon_update_real": 0.161,
        "real/login/icon_logout_real": 0.2463,
    }
    measured["template_level"]["threshold"] = 0.9
    measured["template_level"]["margin_under_conservative_measure"] = 0.2551
    data["independent_review"] = {
        "reviewer": "verifier 子代理（独立复核）",
        "verdict": "PARTIAL",
        "confirmed": [
            "真实标题屏 12/12 判成 login（独立复现）",
            "真实非登录帧 0 误判（33 张）",
            "模板匹配耗时无回归（Δmedian 1.6ms，噪声内）",
            "生成器确定性一致（沙箱两次运行 sha256 相同）",
            "工作树全量回归 exit 0 / 1983 条",
        ],
        "findings_fixed_in_round14": [
            "新增测试无 skip 守卫 → clean clone 4 条失败（已补守卫，clone 内变 skip）",
            "screens_regenerated.yaml 过期（已用现版生成器重生成）",
            "_probe_crops.py 错窗 glob 空跑（已修并重跑，分值 0.161/0.2463）",
            "负对照分值口径偏乐观（已补全帧 0.5488 与 live_session 0.6449）",
            "freeze_proposal min_score 与探针数据不符（0.9997 → 0.9939）",
        ],
        "open_findings": [
            "『识别到标题屏 → 按 Enter 进游戏』仅 mock 成立（已写进已知限制）",
            "真实游戏内 esc_menu/设置类界面的同款图标误命中无真实样本可测（真实帧只有 7 类）",
            "daily_training / mail / phone_menu 三个节点生成器复现不了（既有漂移，非本轮引入）",
            "map 的真实必需锚点实际惰性：real/map/title_real 在真实 map 帧只打 0.8286 < 0.9，map 实为 OCR 语义组识别",
        ],
    }
    limits = data["known_limitations"]
    if not any("Enter 进游戏仅 mock 成立" in item for item in limits):
        limits.insert(0, "『识别到标题屏 → 按 Enter 进游戏』仅 mock 成立：login 出边全指向 mock 模板或文字『开始游戏』，真实标题屏是『点击进入』；规划器的 key(enter) intent 为空会被授权门判 untagged_action 拒绝")
    if not any("clean clone" in item for item in limits):
        limits.insert(1, "『全量回归 0 失败』只在工作树成立：真实素材按 .gitignore 不入库，依赖它们的用例在干净克隆里必须是 skip（round14 已补守卫）")
    TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "limits": len(limits)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())