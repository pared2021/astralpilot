import json
from pathlib import Path

OUT = Path('data/reports/round30')
audit = json.loads((OUT/'label_audit.json').read_text(encoding='utf-8'))

state = {
    'schema_version': 1,
    'mode': 'astralpilot_round_state',
    'round_id': 'round30',
    'generated_at': '2026-12-13T18:40:00+08:00',
    'root': 'D:\\xiix',
    'status': 'scoped_ocr_semantic_groups',
    'phase': 'complete_local_commit_only',
    'plan_gate': {
        'passed': True,
        'auto_selected': False,
        'user_confirmed': False,
        'selected': 'G27 位置受限的 OCR 语义组（修 travel_stories 10 帧误判）',
        'evidence': 'data/reports/round30/plan.md',
    },
    'hypothesis': 'travel_stories 误判的根因是标题锚点裁到了轮播活动横幅；改用「标题文字 + 出现位置」这条语义正确的证据可修好且不牵连其它界面。',
    'minimal_function': '给界面图加 ocr_scoped_groups：OCR 语义组要求文本必须出现在该界面登记的 ocr_regions 内；travel_stories 挂 ["旅情事记"]。',
    'raw_materials': [
        'data/reports/round17/manifest_weak_186.json（206 帧弱标注集）',
        'data/reports/objective_rounds/objective_011_final_handoff/live_session（288 张真实语料）',
        'data/reports/round29/eval_weak_206_after_esc.json（round29 基线 189/206）',
    ],
    'success_criteria': [
        'travel_stories 20/30 -> 30/30',
        '总体 top-1 上升且其它 8 个界面逐项不退化',
        '位置约束负对照成立（同词在区域外不点亮）',
        '合成四类任务链 4/4',
        '全量回归 0 失败 / 退出码 0',
    ],
    'failure_criteria': [
        '只凭看起来排他就接',
        '把位置约束写成画面任意位置（会与手机菜单串台）',
        '把标签噪声算成模型修复',
    ],
    'implementation_files': [
        'astralpilot/cognition/screens.py',
        'astralpilot/cognition/state.py',
        'scripts/build_screen_graph.py',
        'assets/screens/screens.yaml',
        'scripts/audit_label_noise.py',
        'tests/test_scoped_ocr_groups.py',
        'data/reports/round30/',
    ],
    'measured_results': {
        'ocr_path_206_frames': {
            'before': '189/206 (0.917476)',
            'after': '199/206 (0.966019)',
            'travel_stories': '20/30 -> 30/30',
            'per_screen_after': {
                'daily_training': '35/35', 'dialog': '26/26', 'esc_menu': '15/15',
                'map': '22/22', 'phone_menu': '47/51', 'mail': '13/14',
                'task_menu': '11/12', 'login': '0/1',
            },
            'no_regression': '其它 8 个界面与 round29 逐项一致',
            'evidence': 'data/reports/round30/eval_weak_206_after_scoped.json',
        },
        'no_ocr_fast_path_206_frames': {
            'after': '163/206',
            'note': '与 round29 持平（位置受限组按设计需要 OCR）',
        },
        'scoped_ocr_separability': {
            'roi': [20, 20, 700, 120],
            'travel_frames_hit': '30/30',
            'other_frames_hit': '0/176',
            'note': '整屏 OCR 会串台：手机菜单帧里也有「旅情事记」按钮（x=1299）',
        },
        'synthetic_task_chain': {
            'environment': 'synthetic',
            'daily': '11/11', 'main_story': '5/5', 'chest': '3/3', 'farming': '3/3',
            'passed': 4, 'unmet_total': 0,
        },
        'full_regression': {
            'tests': 2024, 'passed': 2016, 'skipped': 8, 'failed': 0, 'errors': 0,
            'seconds': 334.81, 'exit_code': 0,
            'log': 'data/reports/round30/full_regression.log',
            'note': 'round29 的 2017 + 本轮新增 7 条 scoped 组测试',
        },
        'label_noise_audit': {
            'reviewed_errors': audit['errors'],
            'label_wrong': audit['manual_review_summary']['label_wrong'],
            'still_wrong_after_relabel': audit['manual_review_summary']['still_wrong_after_relabel'],
            'top1_as_labeled': audit['top1_as_labeled'],
            'top1_after_manual_relabel': audit['top1_after_manual_relabel'],
            'true_model_error_frames': audit['true_model_errors']['error_frames'],
            'nature': 'observed（本人逐帧目视复核 7 个错例）',
            'evidence': 'data/reports/round30/label_audit.json',
        },
    },
    'known_limitations': [
        '无 OCR 快路径 travel_stories 仍 20/30：纯模板路线要修好得靠不随活动变的 UI 骨架，本语料里暂时找不到',
        '委托页(assign) 4 帧模型确实认不出（判 main_menu）-> 下一轮真实缺口',
        '登录活动页 1 帧模型判 world（弱标签 login 是对的）-> 真模型错',
        '206 帧与模板同属一个采集会话 -> 不算跨会话泛化证据',
        '真实素材按 .gitignore 只在本地；干净克隆缺这些锚点',
        '真机未验证（需当轮授权）',
        '阈值冻结口径仍待用户确认（freeze_proposal_v2.json 需按本轮数字与标签噪声限定重出）',
    ],
    'safety': {
        'mode': 'learning_first_read_only',
        'real_input_authorized': False,
        'keyboard_mouse_input_sent': False,
        'game_window_connected': False,
        'note': '本轮只读 + 改识别逻辑 + 裁临时图：未连游戏、未发送任何输入、未改评测集标签。',
    },
    'github_sync': {
        'status': 'pending',
        'pushed': False,
        'branch': 'main',
        'reason_not_pushed': '推送属外部可见动作，尚未取得用户确认；本地提交已就绪。',
    },
    'next_candidates': [
        {'id': 'G29', 'title': '委托页(assign)补真实锚点', 'note': '4 帧真错：assign 节点当前没有真实锚点，委托页被判成 main_menu'},
        {'id': 'F', 'title': '跨会话真实素材采集（需用户配合）', 'note': '补 mail / daily_training / daily_reward 真实锚点，并独立复测按钮召回'},
        {'id': 'G14', 'title': '阈值冻结口径定档', 'note': '需按本轮 206 帧新基线（OCR 0.9660 / 快路径 0.7913）与标签噪声限定重出提案'},
    ],
    'resume': {
        'command': '/goal resume',
        'first_action': '读 data/reports/round30/round30_state.json；先确认阈值口径，再选 G29 / F。',
    },
}
(OUT/'round30_state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
print('written', (OUT/'round30_state.json').stat().st_size, 'bytes')
print(json.dumps(state['measured_results']['ocr_path_206_frames'], ensure_ascii=False, indent=1))