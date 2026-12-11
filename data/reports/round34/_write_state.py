import json
from pathlib import Path
ROOT = Path(r"D:/xiix")
r34 = ROOT/"data/reports/round34"

state = {
  "schema_version": 1,
  "mode": "astralpilot_round_state",
  "round_id": "round34",
  "generated_at": "2026-12-14T00:40:00+08:00",
  "root": "D:\\xiix",
  "status": "unknown_scene_rejection_hardened_and_ledger_evidence_rebound",
  "phase": "complete_local_commit_only",
  "plan_gate": {
    "passed": True,
    "auto_selected": False,
    "user_confirmed": False,
    "selected": "G33 未知场景拒识加固（零外部证据不得被 NN 独断接受）+ G34 账本证据绑定根因修复（同一根因第二次出现 -> 封硬检查）",
    "evidence": "data/reports/round34/plan.md"
  },
  "hypothesis": "融合层的 nn_only_threshold 闸门写在 best.total<=0 分支里，而 NN 加权(1.15*p)必然把 total 抬过 unknown_threshold，所以那道闸门数学上不可达 —— 零外部证据的帧只要 NN 自信就会被接受成已知界面；同时轮次账本把可变活文件登记成不可变工件，导致任何后续合法修改都变成哈希失配。",
  "minimal_function": "在融合层把「零外部证据」闸门提到真正生效的位置（NN 独断不采信 -> 拒识）；把账本的两处历史漂移按「可恢复->物化不可变快照、哈希不变」与「不可恢复->有独立证据的降级」分别修掉。",
  "raw_materials": [
    "data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png（差分宇宙/乐园漫记模式选择页真实帧）",
    "data/reports/round17/manifest_weak_186.json（206 帧弱标注评测集）",
    "data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json（round36 独立可恢复性判定，已入库）",
    "git commit 774383b81b4e（objective_041 登记字节的原始出处）"
  ],
  "success_criteria": [
    "零外部证据帧（模板 0 命中 + OCR 语义 0 命中）必须判 unknown，known=false",
    "206 帧 OCR 路径 top-1 不退化（>=199/206），且不新增任何错误帧",
    "快路径 top-1 不退化（163/206），误接纳帧改为拒识",
    "轮次账本审计从 failed 收敛为 partial：0 error，两处漂移以 gap 形式仍然可见",
    "硬检查三路负对照成立（能抓到活文件绑定漂移 / 无证据覆盖的失配；不误报合法降级）",
    "合成四类任务链 4/4",
    "全量回归 0 失败 / 退出码 0"
  ],
  "failure_criteria": [
    "只降低 nn_only_threshold 而不修闸门位置（闸门仍不可达）",
    "用改写账本哈希的方式让审计变绿",
    "闸门把有模板/OCR 证据的正常帧一起拒识（误伤）"
  ],
  "implementation_files": [
    "astralpilot/cognition/state.py（FusionConfig.reject_nn_only + 零外部证据闸门 + 排斥证据优先）",
    "scripts/audit_objective_rounds.py（legacy_unrecoverable 策略 + 逐路径证据核对 + 报告哈希降级）",
    "scripts/check_ledger_evidence_binding.py（新增硬检查，入库）",
    "data/reports/objective_rounds.jsonl（objective_041 改引用不可变快照；objective_034 降级并附证据）",
    "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py（新增快照）",
    "tests/test_nn_only_rejection.py、tests/test_audit_unrecoverable_policy.py、tests/test_check_ledger_evidence_binding.py（新增 18 条）",
    ".qoder/skills/ledger-evidence-binding/SKILL.md（新增硬检查 Skill）"
  ],
  "measured_results": {
    "root_cause_fusion": {
      "dead_gate": "state.py::_finalize 的 nn_only_threshold 闸门只写在 best.total<=0 分支；NN 加权 1.15*p 使 total 必然>0 -> 闸门不可达",
      "evidence": "206 帧里仅 2 帧零外部证据；其中 frame_34 被 NN p=0.852 认成 world（known=true，置信 0.826）",
      "fix": "闸门提到 estimate() 里按「整张界面图是否有任何未被否决的模板/OCR 证据」判定；排斥证据否决优先（避免抢走既有语义）"
    },
    "root_cause_ledger": {
      "binding_error": "账本把可变活文件 scripts/capture_real_frame.py 登记成不可变工件；round11/round12 合法修改它后必然失配",
      "precedent": "round06 已用同一手法修过 objective_005（artifact_reference_note + 引用不可变快照，哈希不变）",
      "objective_041": {
        "registered_sha256": "9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034",
        "recovered_from": "git commit 774383b81b4e（字节逐位一致，12800 字节）",
        "new_binding": "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py",
        "hash_unchanged": True
      },
      "objective_034": {
        "unrecoverable_paths": [
          "data/reports/handoff/round_summary_independent_reverify.md",
          "data/reports/objective_rounds/objective_034_independent_reverify/regression_gate_blocked.md"
        ],
        "cause": "文件被外部工具改写，当前字节带 AIGC 溯源水印头，且正文有改动",
        "recovery_attempts": "git 全库 1680 个 blob x 8 变体 + 工作区 60313 文件 x 3 变体 + 剥水印 x 16 空白/编码变体 + NFC/NFKC，全部未命中",
        "independent_evidence": "round36 evidence_recoverability.json 逐路径判定 unrecoverable（已入库）",
        "policy": "legacy_unrecoverable：失配降级为 gap，登记哈希一字不改，附 legacy_reason + 逐路径证据"
      }
    },
    "recognition": {
      "ocr_path_weak_before": "199/206 (0.966019)",
      "ocr_path_weak_after": "199/206 (0.966019)",
      "frames_changed": 1,
      "new_errors": 0,
      "fixed_errors": 0,
      "changed_frame": "frame_34_after_elevated_f.png: world(known=true, conf 0.826) -> unknown(known=false, conf 0.0)",
      "reason": "nn:0.852; 零外部证据(无模板/OCR命中):NN独断不采信->拒识",
      "fast_path_before": "163/206 (0.791262)",
      "fast_path_after": "163/206 (0.791262)",
      "fast_path_changed": 15,
      "false_accepts_removed": "快路径里 4 帧原本 known=true 的误接纳（se_03/si_03/so_03/frame_34）现为拒识；另 11 帧判定文案由 world 变 unknown",
      "human_review_caliber_note": "round32 记录的真模型错仅 frame_34 一帧（弱标签写成 login，实为差分宇宙/乐园漫记模式选择页，与 12 帧真实登录语料 OCR 词表零交集）；本轮它从「自信认成 world」变为「正确拒识 unknown」",
      "label_noise_caveat": "弱标签口径下该帧仍算错（弱标签写的是 login）；口径仍待用户冻结"
    },
    "ledger_audit": {
      "before": {"status": "failed", "passed": 36, "partial": 4, "failed_rounds": 2, "errors": 3},
      "after": {"status": "partial", "passed": 37, "partial": 5, "failed_rounds": 0, "errors": 0},
      "gaps_after": 36,
      "gap_breakdown": {"objective_001": 10, "objective_002": 8, "objective_003": 10, "objective_004": 6, "objective_034": 2},
      "note": "objective_001~004 的 gap 是该轮早于逐文件工件哈希契约的历史遗留（哈希字段本就为 null）；objective_034 的 2 条是本轮的有证据降级",
      "exit_code": 1,
      "exit_code_reason": "契约要求 status=passed 才返回 0；仍有 gap 故为 1（与 round33 相同）"
    },
    "hard_check": {
      "script": "scripts/check_ledger_evidence_binding.py",
      "result": "passed=true，live_source_drift=0，violations=0，unrecoverable_downgraded=2",
      "negative_controls": {
        "C1_活文件绑定漂移": "exit=1，live_source_drift=1 -> 抓到了",
        "C2_证据未覆盖的失配": "exit=1，violations>=1 -> 抓到了",
        "C3_合法降级": "exit=0，violations=0，downgraded=2 -> 未误报"
      }
    },
    "synthetic_task_chain": {"environment": "synthetic", "passed": 4, "unmet_total": 0,
      "detail": "daily 11/11、main_story 5/5、chest 3/3、farming 3/3"},
    "full_regression": {"log": "data/reports/round34/full_regression.log"}
  },
  "known_limitations": [
    "零证据闸门按「整张界面图是否有任何未被否决的模板/OCR 证据」判定；若某界面恰好只有 OCR 排斥组命中（无正向证据），仍走排斥分支给出「被排斥证据否决」，不会被零证据闸门抢走（已由既有测试锁定）",
    "拒识置信度给 0（证据不足所以拒识，不是「有把握地拒识」）",
    "弱标签口径下 frame_34 仍算错（弱标签写的是 login）；弱标签 vs 人工复核口径的冻结仍待用户确认",
    "206 帧与模板同属一个采集会话 -> 不算跨会话泛化证据",
    "账本审计退出码仍为 1（仍有 gap）；objective_001~004 的历史 gap 需要各自的不可变快照才能清零",
    "本轮只读 + 改识别判定与证据绑定：未连游戏、未发送任何输入、未改评测集标签、未放宽任何授权门禁"
  ],
  "safety": {
    "mode": "learning_first_read_only",
    "real_input_authorized": False,
    "keyboard_mouse_input_sent": False,
    "game_window_connected": False,
    "note": "本轮改动是「更保守地拒识」+「证据绑定更严」，方向都是减少动作而不是增加动作。"
  },
  "github_sync": {
    "status": "pending",
    "pushed": False,
    "branch": "main",
    "reason_not_pushed": "推送属外部可见动作，尚未取得用户确认；本地提交已就绪。"
  },
  "next_candidates": [
    {"id": "G35", "title": "差分宇宙模式页是否要入界面图", "note": "该屏有 11 个全语料唯一词（差分宇宙/乐园漫记/月下奇谭…），可做独立节点；需更多真实帧才能定锚点"},
    {"id": "G36", "title": "objective_001~004 的历史 gap 清零", "note": "为那四轮物化不可变快照（与本轮 objective_041 同法），账本审计才可能到 passed"},
    {"id": "F", "title": "跨会话真实素材采集（需用户配合）", "note": "补 mail / daily_training / daily_reward 真实锚点与按钮级真值"},
    {"id": "G25", "title": "拒绝历史环形上限", "note": "ctx.ambiguity_events 长期运行无上限"}
  ],
  "resume": {
    "command": "/goal resume",
    "first_action": "读 data/reports/round34/round34_state.json；先确认阈值冻结口径，再选 G35 / G36 / F。"
  }
}
(r34/"round34_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("state written", (r34/"round34_state.json").stat().st_size)
