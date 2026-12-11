import json
from pathlib import Path

audit = json.loads(Path('data/reports/round32/label_audit.json').read_text(encoding='utf-8'))

state = {
    'schema_version': 1,
    'mode': 'astralpilot_round_state',
    'round_id': 'round32',
    'generated_at': '2026-12-13T22:50:00+08:00',
    'root': 'D:\\xiix',
    'status': 'confirm_dialog_guard',
    'phase': 'complete_local_commit_only',
    'plan_gate': {
        'passed': True,
        'auto_selected': False,
        'user_confirmed': False,
        'selected': 'G31 不可逆确认弹窗的识别与「绝不点确认」护栏',
        'evidence': 'data/reports/round32/plan.md',
    },
    'hypothesis': '删除确认框这帧不是「识别差一点」，而是认错会执行不可逆删除；护栏必须落在任务层的按钮选择（find_control）而不是靠授权门禁。',
    'minimal_function': '新增 confirm_dialog 界面节点（overlay + 真实锚点 + 位置受限 OCR 组）；任务层检测到「同时有确认与取消」时拒绝点确认，close_overlay 改点取消。',
    'raw_materials': [
        'data/reports/round17/manifest_weak_186.json（206 帧弱标注集）',
        'data/reports/objective_rounds/objective_011_final_handoff/live_session（288 张真实语料，含 m2_01_confirm.png 删除确认框）',
        'data/reports/round31/label_audit.json（round31 后剩 2 帧真模型错）',
    ],
    'success_criteria': [
        '确认框被识别成独立 overlay 界面',
        '确认框里任务层拒绝点「确认」，改点「取消」',
        '负对照：单个确认键的普通结算弹窗仍能点确认',
        '其它界面逐项不退化',
        '合成四类任务链 4/4',
        '全量回归 0 失败 / 退出码 0',
    ],
    'failure_criteria': [
        '把护栏做成一刀切（删掉 close_overlay 的「确认」会让结算弹窗点不掉、任务卡死）',
        '只改识别不改按钮选择（认对了界面照样会点确认）',
    ],
    'implementation_files': [
        'astralpilot/tasks/common.py',
        'assets/screens/screens.yaml',
        'scripts/build_screen_graph.py',
        'assets/templates/real/confirm_dialog/（本地素材）',
        'tests/test_confirm_dialog_guard.py',
        'data/reports/round32/',
    ],
    'measured_results': {
        'hard_line_guard': {
            'frame': 'm2_01_confirm.png（删除邮件二次确认框）',
            'before': 'close_overlay() -> (1187, 671) = 「确认」按钮 -> 会确认删除邮件',
            'after': 'close_overlay() -> (770, 672) = 「取消」按钮 -> 安全关闭',
            'end_to_end': '真实帧 + 真实界面图 + 真实任务层：primary=phone_menu，overlays=[confirm_dialog 0.85]，点击文本「取消」',
            'reason': '授权门禁管「有没有被授权执行」，管不了「点的是哪个按钮」——护栏必须在 find_control',
        },
        'criterion_exclusivity': {
            'frames_with_both_confirm_and_cancel': '1 / 285（仅本帧）',
            'frames_with_confirm_but_no_cancel': '0 / 285 -> 负对照成立，护栏未一刀切',
            'negative_control_real_frame': 'm2_00_mail.png 判为非确认框，close_overlay 行为不变（点「全部领取」），拒绝计数 0',
        },
        'recognition': {
            'before': '判成 phone_menu，overlays 为空',
            'after': 'overlays 含 confirm_dialog (0.85)；primary 仍是底下界面（确认框是 overlay）',
            'ocr_path_206_frames': {
                'weak_label': '199/206 (0.966019) —— 与 round31 持平',
                'manual_review_label': '204/206 (0.990291) —— 与 round31 持平',
                'note': '确认框是 overlay，primary 归属底下界面 -> top-1 数字不变；这轮的价值是堵住不可逆误触发，不是刷识别率',
            },
            'no_ocr_fast_path_206_frames': {
                'weak_label': '163/206 (0.791262)',
                'manual_review_label': '169/206 (0.820388) —— round31 为 168/206（模板单独认出了确认框）',
            },
        },
        'synthetic_task_chain': {
            'environment': 'synthetic',
            'daily': '11/11', 'main_story': '5/5', 'chest': '3/3', 'farming': '3/3',
            'passed': 4, 'unmet_total': 0,
        },
        'guard_tests': {
            'new': '7 条（tests/test_confirm_dialog_guard.py）全通过',
            'related_existing': '36 条（拒绝/消歧/锚点/接线）全通过',
        },
        'label_noise_audit': {
            'reviewed_errors': audit['errors'],
            'label_wrong': audit['manual_review_summary']['label_wrong'],
            'still_wrong_after_relabel': audit['manual_review_summary']['still_wrong_after_relabel'],
            'top1_as_labeled': audit['top1_as_labeled'],
            'top1_after_manual_relabel': audit['top1_after_manual_relabel'],
            'true_model_error_frames': audit['true_model_errors']['error_frames'],
            'evidence': 'data/reports/round32/label_audit.json',
        },
    },
    'known_limitations': [
        '确认框是 overlay 不是 primary：primary 仍是底下界面（改归属影响面大，留待 G32）',
        '护栏依赖「同时出现确认与取消」两个按钮：只有单个确认键的确认框不触发（保守方向的漏判，非误伤；实测本语料 0 帧，但跨版本未验证）',
        '只覆盖删除邮件这一类实例，其它不可逆确认框（消耗体力、购买）未采到真实帧',
        '剩余 1 帧真模型错（活动登录页 frame_34_after_elevated_f）本轮未动',
        '206 帧与模板同属一个采集会话 -> 不算跨会话泛化证据',
        '真实素材按 .gitignore 只在本地；干净克隆缺这些锚点',
        '真机未验证（需当轮授权）',
        '阈值冻结口径仍待用户确认（freeze_proposal_v2.json 已含硬线加固这条限定）',
    ],
    'safety': {
        'mode': 'learning_first_read_only',
        'real_input_authorized': False,
        'keyboard_mouse_input_sent': False,
        'game_window_connected': False,
        'note': '本轮只读 + 裁剪本地素材 + 改任务层按钮选择逻辑（安全加固）：未连游戏、未发送任何输入、未改评测集标签、未放宽任何门禁。',
    },
    'github_sync': {
        'status': 'pending',
        'pushed': False,
        'branch': 'main',
        'reason_not_pushed': '推送属外部可见动作，尚未取得用户确认；本地提交已就绪。',
    },
    'next_candidates': [
        {'id': 'G32', 'title': '确认框作为 primary', 'note': '确认框目前是 overlay，primary 仍是底下界面；改归属影响面大，需评估'},
        {'id': 'G30', 'title': '登录活动页补锚点', 'note': 'frame_34_after_elevated_f：活动登录页判 world，剩余 1 帧真模型错'},
        {'id': 'F', 'title': '跨会话真实素材采集（需用户配合）', 'note': '补 mail / daily_training / daily_reward 真实锚点，并独立复测按钮召回'},
        {'id': 'G25', 'title': '拒绝历史环形上限', 'note': 'ctx.ambiguity_events 长期运行无上限'},
    ],
    'resume': {
        'command': '/goal resume',
        'first_action': '读 data/reports/round32/round32_state.json；先确认阈值口径，再选 G32 / G30 / F。',
    },
}
Path('data/reports/round32/round32_state.json').write_text(
    json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
print('written', Path('data/reports/round32/round32_state.json').stat().st_size, 'bytes')
