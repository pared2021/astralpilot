import json
from pathlib import Path

audit = json.loads(Path('data/reports/round31/label_audit.json').read_text(encoding='utf-8'))
state = {
    'schema_version': 1,
    'mode': 'astralpilot_round_state',
    'round_id': 'round31',
    'generated_at': '2026-12-13T21:30:00+08:00',
    'root': 'D:\\xiix',
    'status': 'assign_real_anchor',
    'phase': 'complete_local_commit_only',
    'plan_gate': {
        'passed': True,
        'auto_selected': False,
        'user_confirmed': False,
        'selected': 'G29 委托页(assign)补真实锚点 + 位置受限 OCR 组',
        'evidence': 'data/reports/round31/plan.md',
    },
    'hypothesis': 'assign 节点只有 mock 锚点、关键词写「派遣」而真实标题是「委托」-> 委托页在真实画面上恒判 main_menu；补真实标题锚点 + 位置受限 OCR 组可修复。',
    'minimal_function': '给 assign 节点挂 real/assign/title_real 真实标题锚点 + 位置受限 OCR 语义组 ["委托"]。',
    'raw_materials': [
        'data/reports/round17/manifest_weak_186.json（206 帧弱标注集）',
        'data/reports/objective_rounds/objective_011_final_handoff/live_session（288 张真实语料）',
        'data/reports/round30/label_audit.json（round30 的标签噪声审计结论）',
    ],
    'success_criteria': [
        '4 帧委托页由判 main_menu 改为判 assign（按真实界面口径）',
        '其它界面逐项不退化',
        '位置约束负对照成立',
        '合成四类任务链 4/4',
        '全量回归 0 失败 / 退出码 0',
    ],
    'failure_criteria': [
        '只凭看起来排他就接',
        '把标签错算成模型修复（或反过来）',
        '位置约束写成画面任意位置',
    ],
    'implementation_files': [
        'assets/screens/screens.yaml',
        'scripts/build_screen_graph.py',
        'assets/templates/real/assign/（本地素材）',
        'tests/test_assign_real_anchor.py',
        'data/reports/round31/',
    ],
    'measured_results': {
        'ocr_path_206_frames': {
            'weak_label': '199/206 (0.966019) —— 与 round30 持平（这 4 帧弱标签写的是 phone_menu）',
            'manual_review_label': '204/206 (0.990291) —— round30 为 200/206 (0.970874)',
            'true_model_errors': '6 帧 -> 2 帧',
            'prediction_changes': '4 处，全部是委托页 main_menu -> assign',
            'no_regression': '其它 8 个界面与 round30 逐项一致',
            'evidence': 'data/reports/round31/eval_weak_206_after_assign.json',
        },
        'no_ocr_fast_path_206_frames': {
            'weak_label': '163/206 (0.791262) 持平',
            'manual_review_label': '164/206 (0.796117) -> 168/206 (0.815534)',
            'note': '模板证据单独就能判对委托页 —— 说明两条保险各自有效',
        },
        'anchor_discriminability': {
            'template': '正样本 0.997~1.0（4/4）、负样本最高 0.511、窗口 0.486',
            'scoped_ocr': '标题区 ROI 上 4/4 读到「委托」、0/202 其它帧读到',
        },
        'synthetic_task_chain': {
            'environment': 'synthetic',
            'daily': '11/11', 'main_story': '5/5', 'chest': '3/3', 'farming': '3/3',
            'passed': 4, 'unmet_total': 0,
        },
        'full_regression': {
            'tests': 2030, 'passed': 2022, 'skipped': 8, 'failed': 0, 'errors': 0,
            'seconds': 396.77, 'exit_code': 0,
            'log': 'data/reports/round31/full_regression.log',
            'note': 'round30 的 2024 + 本轮新增 6 条委托页守卫测试',
        },
        'label_noise_audit': {
            'reviewed_errors': audit['errors'],
            'label_wrong': audit['manual_review_summary']['label_wrong'],
            'still_wrong_after_relabel': audit['manual_review_summary']['still_wrong_after_relabel'],
            'top1_as_labeled': audit['top1_as_labeled'],
            'top1_after_manual_relabel': audit['top1_after_manual_relabel'],
            'true_model_error_frames': audit['true_model_errors']['error_frames'],
            'evidence': 'data/reports/round31/label_audit.json',
        },
    },
    'known_limitations': [
        '按弱标签口径 top-1 仍是 0.966 —— 这 4 帧的弱标签写的是 phone_menu，冻结口径必须由用户定',
        '剩余 2 帧真模型错：活动登录页判 world、删除确认弹窗判 world（下一轮 G30/G31）',
        '无 OCR 快路径 travel_stories 仍 20/30、dialog 仍 0/26（本轮未动）',
        '206 帧与模板同属一个采集会话 -> 不算跨会话泛化证据',
        '真实素材按 .gitignore 只在本地；干净克隆缺这些锚点',
        '真机未验证（需当轮授权）',
        '阈值冻结口径仍待用户确认（freeze_proposal_v2.json 已含两个口径）',
    ],
    'safety': {
        'mode': 'learning_first_read_only',
        'real_input_authorized': False,
        'keyboard_mouse_input_sent': False,
        'game_window_connected': False,
        'note': '本轮只读 + 裁剪本地素材 + 接线：未连游戏、未发送任何输入、未改评测集标签。',
    },
    'github_sync': {
        'status': 'pending',
        'pushed': False,
        'branch': 'main',
        'reason_not_pushed': '推送属外部可见动作，尚未取得用户确认；本地提交已就绪。',
    },
    'next_candidates': [
        {'id': 'G30', 'title': '登录活动页补锚点', 'note': 'frame_34_after_elevated_f：活动登录页（乐园漫记/开始游戏）判 world，真模型错'},
        {'id': 'G31', 'title': '删除确认弹窗(popup)', 'note': 'm2_01_confirm：「确定要删除邮件吗？」弹窗判 world，真模型错'},
        {'id': 'F', 'title': '跨会话真实素材采集（需用户配合）', 'note': '补 mail / daily_training / daily_reward 真实锚点，并独立复测按钮召回'},
        {'id': 'G25', 'title': '拒绝历史环形上限', 'note': 'ctx.ambiguity_events 长期运行无上限'},
    ],
    'resume': {
        'command': '/goal resume',
        'first_action': '读 data/reports/round31/round31_state.json；先确认阈值口径（弱标签 vs 人工复核），再选 G30/G31/F。',
    },
}
Path('data/reports/round31/round31_state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
print('written', Path('data/reports/round31/round31_state.json').stat().st_size, 'bytes')