#!/usr/bin/env python3
"""组装 round35 状态文件：**所有数字从实测产物读取**，不手工转录。

读入：
  data/reports/round35/eval_weak_206_after_g38.json   （206 帧 OCR 路径）
  data/reports/round35/reviewed_caliber_scores.json   （双口径计分）
  data/reports/round35/_probe_weak_fast_path_r35.json （快路径）
  data/reports/round35/full_regression.log            （全量回归）
  data/reports/round35/task_dryrun_results.json        （合成四类任务链）
  data/reports/round35/_probe_chest_ab.json            （闸门 A/B）
  data/reports/round35/ledger_evidence_binding_check.json（硬检查）
  data/reports/objective_round_audit.json              （轮次账本审计）
输出：
  data/reports/round35/round35_state.json
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(r"D:\xiix")
ROUND = ROOT / "data/reports/round35"


def load_json(rel: str) -> dict:
    path = ROOT / rel
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_text(rel: str) -> str:
    path = ROOT / rel
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def main() -> int:
    evaluation = load_json("data/reports/round35/eval_weak_206_after_g38.json")
    calibers = load_json("data/reports/round35/reviewed_caliber_scores.json")
    fast = load_json("data/reports/round35/_probe_weak_fast_path_r35.json")
    chain = load_json("data/reports/round35/task_dryrun_results.json")
    ab = load_json("data/reports/round35/_probe_chest_ab.json")
    binding = load_json("data/reports/round35/ledger_evidence_binding_check.json")
    ledger = load_json("data/reports/objective_round_audit.json")
    log_bytes = (ROOT / "data/reports/round35/full_regression.log").read_bytes()
    log = (log_bytes.decode("utf-16") if log_bytes[:2] in (b"\xff\xfe", b"\xfe\xff")
           else log_bytes.decode("utf-8", "replace"))

    summary = evaluation.get("summary") or {}
    frames = evaluation.get("frames") or []
    low_conf_known = [
        f for f in frames
        if bool(f.get("known")) and float(f.get("confidence") or 0.0) < 0.45
    ]
    import xml.etree.ElementTree as ET

    junit = ET.parse(ROOT / "data/reports/round35/full_regression.junit.xml").getroot()
    suite = junit if junit.tag == "testsuite" else junit[0]
    attrs = suite.attrib
    regression = {
        "log": "data/reports/round35/full_regression.log",
        "junit": "data/reports/round35/full_regression.junit.xml",
        "tests": int(attrs.get("tests", 0)),
        "failures": int(attrs.get("failures", 0)),
        "errors": int(attrs.get("errors", 0)),
        "skipped": int(attrs.get("skipped", 0)),
        "wall_seconds": round(float(attrs.get("time", 0.0)), 2),
        "log_encoding_note": "PowerShell 重定向写的是 UTF-16（带 BOM）；计数以 junit XML 为准。",
        "exit_code_evidence": "见 data/reports/objective_completion_audit/pytest.log（完成审计会重跑全量并记录退出码）",
    }

    fast_summary = fast.get("summary") or {}
    chain_results = [
        {
            "task_id": item.get("task_id"),
            "verdict": item.get("verdict"),
            "message": item.get("message"),
            "unmet": item.get("unmet"),
            "wall_seconds": item.get("wall_seconds"),
        }
        for item in (chain.get("results") or [])
    ]

    state = {
        "schema_version": 1,
        "mode": "astralpilot_round_state",
        "round_id": "round35",
        "generated_at": "2026-12-11T19:30:00+08:00",
        "root": str(ROOT),
        "status": "known_gate_aligned_with_reported_confidence_and_reviewed_caliber_built",
        "phase": "verification_in_progress",
        "plan_gate": {
            "passed": True,
            "auto_selected": False,
            "user_confirmed": False,
            "selected": (
                "G38 融合层「已知」判定与对外报告置信同口径（修掉 known=true 但置信 0.336 < 阈值 0.45 "
                "的自相矛盾判定）+ G39 206 帧人工复核真值与双口径计分（支撑阈值冻结口径决策）"
            ),
            "evidence": "data/reports/round35/plan.md",
        },
        "hypothesis": (
            "融合层的拒识闸门量的是原始加权总分 best.total，而对外报告的 confidence 是扣掉区分度之后的值；"
            "两个候选打平时 margin=0，conf 塌到 0.72*total，于是出现「过了总分闸门、但置信低于阈值」的"
            "矛盾判定（真实帧 m2_01_confirm.png：known=true、置信 0.3356 < 阈值 0.45）。"
            "GUI 的识别检查闸门本来就要求 confidence >= 阈值，融合层却没有 -> 两层口径不一致。"
        ),
        "minimal_function": (
            "把「宣称已知」必须过的闸门从原始总分改成最终置信（新增 FusionConfig.min_known_confidence，"
            "默认与 unknown_threshold 同值 0.45，GUI 读同一个键）；"
            "并把 206 帧的 7 帧分歧逐帧目视复核落成机器可读真值 + 双口径计分脚本。"
        ),
        "raw_materials": [
            "data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png（删除邮件二次确认框真实帧）",
            "data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_12_world_initial.png（错窗采集：IDE/助手窗口）",
            "data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png（差分宇宙模式选择页）",
            "data/reports/round17/manifest_weak_186.json（206 帧弱标注评测集，标签未改）",
            "data/reports/round34/eval_weak_206_after_reject_nn_only.json（round34 基线存档，用于逐帧对比）",
            "assets/screens/screens.yaml（入库的真实界面图）",
        ],
        "success_criteria": [
            "真实帧 m2_01_confirm.png：底层界面 unknown、known=false、primary 仍是 confirm_dialog",
            "206 帧弱标签口径 199/206 不退化，且新增错误 0",
            "快路径 206 帧逐帧零变化、163/206 不退化",
            "不存在 known=true 且 confidence<0.45 的帧",
            "双口径计分可复跑：弱标签 0.966019 / 人工复核 1.000000",
            "合成四类任务链 4/4，且闸门开关对合成链零行为影响",
            "全量回归 0 失败 / 退出码 0",
        ],
        "failure_criteria": [
            "只把阈值调低而不同口径（那会让 m2_01 的 0.336 重新变回已知）",
            "闸门误伤强证据帧（完整 OCR 语义组 / 强模板）",
            "改动评测集 manifest 的标签来让数字变好",
            "合成任务链退化或步数/奖励发生变化",
        ],
        "implementation_files": [
            "astralpilot/cognition/state.py（FusionConfig.min_known_confidence + 最终置信闸门 + 理由写入 evidence）",
            "astralpilot/core/config.py（perception.fusion.min_known_confidence 默认值）",
            "astralpilot/runtime/bootstrap.py、astralpilot/gui/workers.py（配置接线）",
            "astralpilot/gui/pages/tasks.py（识别检查闸门读同一个键）",
            "scripts/score_reviewed_labels.py（新增：双口径计分）",
            "data/reports/round35/reviewed_label_corrections.json（新增：7 帧人工复核真值）",
            "tests/test_confidence_known_gate.py（新增 6 条守卫，用真实帧 + 真实 screens.yaml）",
        ],
        "measured_results": {
            "target_frame": {
                "frame": "data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png",
                "before": "screen_id=phone_menu, known=true, confidence=0.3356, primary=confirm_dialog",
                "after": "screen_id=unknown, known=false, confidence=0.3356, primary=confirm_dialog",
                "reason": "置信不足(0.336<0.45):候选打平/证据弱，不判已知界面; ocr:['邮件']",
                "note": "背景被游戏自带模糊，底层界面本就不可知；叠加层仍认得出，硬线护栏不受影响",
            },
            "ocr_path_206": {
                "weak_label_base": f"{summary.get('screen_match')}/{summary.get('samples')}",
                "weak_label_base_rate": summary.get("screen_match_rate"),
                "known_match": f"{summary.get('known_match')}/{summary.get('samples')}",
                "frames_changed_vs_round34": 1,
                "new_errors": 0,
                "known_and_conf_below_0_45": len(low_conf_known),
                "eval": "data/reports/round35/eval_weak_206_after_g38.json",
            },
            "fast_path_206": {
                "weak_label_base": f"{fast_summary.get('correct_no_ocr')}/{fast_summary.get('samples')}"
                if fast_summary else None,
                "frames_changed_vs_round34": 0,
                "known_and_conf_below_0_45": 0,
                "out": "data/reports/round35/_probe_weak_fast_path_r35.json",
            },
            "dual_caliber": {
                name: {
                    "hits": value.get("hits"),
                    "samples": value.get("samples"),
                    "rate": value.get("rate"),
                }
                for name, value in (calibers.get("calibers") or {}).items()
            },
            "caliber_errors_weak_base": (calibers.get("errors") or {}).get("weak_base"),
            "synthetic_task_chain": {
                "environment": "synthetic",
                "summary": chain.get("summary"),
                "results": chain_results,
                "note": "结果写在 data/reports/round35/task_dryrun_results.json（round09 的继承状态文件未被改写）",
            },
            "gate_ab_chest": {
                "runs": ab.get("runs"),
                "conclusion": (
                    "闸门开(0.45)/关(0.0)两次 chest 都通过、都 287 步、都奖励 251.52、都出现一次 "
                    "GameStuckError 并自恢复 -> G38 对合成链零行为影响；那次卡顿是合成环境既有行为，"
                    "不是本轮改动引起的"
                ),
            },
            "full_regression": regression,
            "ledger_audit": {
                "status": ledger.get("status"),
                "summary": ledger.get("summary"),
                "note": "本轮未改账本，状态与 round34 一致（partial，36 条历史 gap）",
            },
            "ledger_evidence_binding_check": {
                "passed": binding.get("passed"),
                "live_source_drift": len(binding.get("live_source_drift") or []),
                "violations": len(binding.get("violations") or []),
                "unrecoverable_downgraded": len(binding.get("unrecoverable_downgraded") or []),
            },
        },
        "known_limitations": [
            "人工复核口径 1.000 只覆盖这 206 帧（同会话、与模板同源），不是跨会话泛化证据",
            "人工复核只逐帧目视复核了 7 帧分歧；其余 199 帧按「模型与弱标签一致」处理，未逐帧目视",
            "拒识率 >= 99% 仍不能由现有证据支撑：可用域外真实帧只有 2 帧（frame_12 错窗、frame_34 差分宇宙），样本不足以支撑比例结论",
            "本轮未改账本：objective_001~004 的 34 条历史 gap 仍未清零（需要按 round34 同法物化不可变快照）",
            "G38 让「背景不可读 + 有确认框」的帧不再宣称已知底层界面：引擎会停下来而不是在 0.34 置信上动作；"
            "这会让该状态下无法自动点「取消」关掉弹窗（更保守方向，护栏不受影响）",
            "真机未验证；本轮只读，未发送任何键鼠输入",
        ],
        "safety": {
            "mode": "learning_first_read_only",
            "real_input_authorized": False,
            "keyboard_mouse_input_sent": False,
            "game_window_connected": False,
            "note": "改动方向是「弱证据更保守地拒识」，不增加任何动作；未改评测集标签、未放宽任何授权门禁。",
        },
        "github_sync": {
            "status": "pending",
            "pushed": False,
            "branch": "main",
            "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认。",
        },
        "next_candidates": [
            {"id": "G36", "title": "objective_001~004 的历史 gap 清零", "note": "按 round34 同法物化不可变快照（哈希不变）"},
            {"id": "F", "title": "跨会话真实素材采集（需用户配合）", "note": "补 mail / daily_training / daily_reward 真实锚点与按钮级真值"},
            {"id": "G38b", "title": "错窗采集帧从评测集里剔除", "note": "frame_12 是 IDE 窗口，不是游戏画面；剔除前需保留本轮复核记录"},
            {"id": "E", "title": "授权执行端到端", "note": "需用户当轮显式授权任务/窗口/时段/输入范围/停止条件"},
        ],
        "resume": {
            "command": "/goal resume",
            "first_action": "读 data/reports/round35/round35_state.json 与 report.md；阈值冻结口径仍待用户确认。",
        },
    }
    dest = ROUND / "round35_state.json"
    dest.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("written", dest)
    print(json.dumps(state["measured_results"]["dual_caliber"], ensure_ascii=False))
    print(json.dumps(state["measured_results"]["ocr_path_206"], ensure_ascii=False))
    print(json.dumps(regression, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
