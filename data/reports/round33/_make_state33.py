import json
from pathlib import Path

state = {
    'schema_version': 1,
    'mode': 'astralpilot_round_state',
    'round_id': 'round33',
    'generated_at': '2026-12-13T23:20:00+08:00',
    'root': 'D:\\xiix',
    'status': 'irreversible_click_guard_all_paths',
    'phase': 'complete_local_commit_only',
    'plan_gate': {
        'passed': True,
        'auto_selected': False,
        'user_confirmed': False,
        'selected': 'G32 不可逆点击护栏的全路径化（同一根因第二次出现 -> 封硬检查）',
        'evidence': 'data/reports/round33/plan.md',
    },
    'hypothesis': 'round32 只在 find_control 加护栏，但同一条硬线还有 advance_dialog 与 planner 两条路径能产生点击；逐条加必然漏，必须在所有点击的汇聚点（controller.send 之前）兜底。',
    'minimal_function': '新增 safe_click_target() 统一入口 + Engine._guard_irreversible_click() 下发总闸；确认框里所有路径都点取消。',
    'raw_materials': [
        'data/reports/objective_rounds/objective_011_final_handoff/live_session/m2_01_confirm.png（删除邮件二次确认框真实帧）',
        'data/reports/round32/label_audit.json（round32 后剩 1 帧真模型错 + 6 帧标签噪声）',
        'astralpilot/tasks/*.py 与 astralpilot/cognition/planner.py 的点击构造点全量清点（10 处）',
    ],
    'success_criteria': [
        '三条路径（close_overlay / advance_dialog / planner 关叠加层）在确认框里都点取消',
        '篡改测试：按钮左右互换仍点取消（不靠布局巧合）',
        '总闸：拦确认、放过取消、放过普通结算弹窗的确认',
        '静态守卫测试：下发通道必须过总闸，只允许一条下发通道',
        '合成四类任务链 4/4',
        '全量回归 0 失败 / 退出码 0',
    ],
    'failure_criteria': [
        '只补其中一条路径（治标而非封根因）',
        '护栏做成「任何含确认字的按钮都不点」（会把正常结算弹窗卡死）',
    ],
    'implementation_files': [
        'astralpilot/tasks/common.py（safe_click_target / advance_dialog 接入）',
        'astralpilot/cognition/planner.py（_guard_confirm_click）',
        'astralpilot/runtime/engine.py（_guard_irreversible_click 下发总闸）',
        'assets/screens/screens.yaml + scripts/build_screen_graph.py（关闭边改名 close_btn_cancel_real）',
        'tests/test_irreversible_click_guard.py（新增 5 条）',
        'data/reports/round33/',
    ],
    'measured_results': {
        'paths_on_real_frame': {
            'frame': 'm2_01_confirm.png（删除邮件二次确认框）',
            'A_close_overlay': '取消',
            'B_advance_dialog': '取消',
            'C_planner_overlay_close': '取消 (770, 672)',
            'before_round33': {
                'A': '取消（round32 已覆盖）',
                'B': '取消 —— 但那是 x 排序在前的**布局巧合**，换按钮顺序就会点确认',
                'C': '盲点 CLICK (1795,135)「未找到关闭按钮，尝试右上角」',
            },
        },
        'tamper_test': {
            'setup': '把确认/取消左右互换（确认在左 x=742，取消在右 x=1159）',
            'advance_dialog': '取消',
            'close_overlay': '取消',
            'conclusion': '护栏不依赖布局巧合',
        },
        'dispatch_guard': {
            'want_confirm_on_dialog': '被拦 -> 改为 WAIT，拒绝计数 +1，发 CONTROL_REFUSED 事件',
            'want_cancel_on_dialog': '不拦',
            'want_confirm_on_plain_reward_popup': '不拦（负对照成立）',
            'location': 'astralpilot/runtime/engine.py::Engine._guard_irreversible_click（controller.send 之前）',
        },
        'negative_controls_real_frames': {
            'm2_00_mail.png（邮件列表页）': 'close_overlay 仍点「全部领取」，行为未变',
            'dp_04_popup.png / dr_popup_100.png（真实奖励弹窗）': '无「确认+取消」并存 -> 护栏不触发',
            'dv_03_daily_a.png / hs_03_base.png（真实实训页）': '同上，不触发',
        },
        'static_guard_tests': {
            'new': '5 条（tests/test_irreversible_click_guard.py）全通过',
            'related_existing': '93 条（护栏/拒绝/消歧/运行时/界面图一致性/接线）全通过',
        },
        'synthetic_task_chain': {
            'environment': 'synthetic',
            'daily': '11/11', 'main_story': '5/5', 'chest': '3/3', 'farming': '3/3',
            'passed': 4, 'unmet_total': 0,
        },
        'recognition_unchanged': {
            'note': '本轮改的是护栏与按钮选择，**不改动识别率数字**（top-1 口径与 round32 相同）',
            'ocr_path_weak': '199/206 (0.966019)',
            'ocr_path_reviewed': '204/206 (0.990291)',
            'no_ocr_fast_path_weak': '163/206 (0.791262)',
            'no_ocr_fast_path_reviewed': '169/206 (0.820388)',
        },
    },
    'known_limitations': [
        '确认框仍是 overlay 不是 primary（primary 是底下界面）；改归属影响面大',
        '总闸依赖 OCR 读到「确认」「取消」两个按钮文本：若某版本确认框按钮文案不同则护栏不触发（保守方向的漏判，非误伤）',
        '只覆盖删除邮件这一类实例；其它不可逆确认框（消耗体力、购买）未采到真实帧',
        '剩余 1 帧真模型错（活动登录页）本轮未动 —— 根因已查清：活动登录页无标准登录锚点 -> 触发 login 节点「必需锚点缺失」否决；且活动页文案（乐园漫记/开始游戏）与标准登录页（点击进入）零重叠',
        '206 帧与模板同属一个采集会话 -> 不算跨会话泛化证据',
        '真机未验证（需当轮授权）',
        '阈值冻结口径仍待用户确认',
    ],
    'safety': {
        'mode': 'learning_first_read_only',
        'real_input_authorized': False,
        'keyboard_mouse_input_sent': False,
        'game_window_connected': False,
        'note': '本轮只读 + 改点击下发前的护栏与按钮选择（安全加固）：未连游戏、未发送任何输入、未改评测集标签、未放宽任何门禁。',
    },
    'github_sync': {
        'status': 'pending',
        'pushed': False,
        'branch': 'main',
        'reason_not_pushed': '推送属外部可见动作，尚未取得用户确认；本地提交已就绪。',
    },
    'next_candidates': [
        {'id': 'G30', 'title': '登录活动页补锚点', 'note': '剩 1 帧真模型错；根因已查清：活动登录页无标准锚点 -> login 节点「必需锚点缺失」否决；活动页与标准登录页文案零重叠，需单独证据'},
        {'id': 'G32', 'title': '确认框作为 primary', 'note': '确认框目前是 overlay，primary 是底下界面；改归属影响面大需评估'},
        {'id': 'F', 'title': '跨会话真实素材采集（需用户配合）', 'note': '补 mail / daily_training / daily_reward 真实锚点，并独立复测按钮召回'},
        {'id': 'G25', 'title': '拒绝历史环形上限', 'note': 'ctx.ambiguity_events 长期运行无上限'},
    ],
    'resume': {
        'command': '/goal resume',
        'first_action': '读 data/reports/round33/round33_state.json；先确认阈值口径，再选 G30 / G32 / F。',
    },
}
Path('data/reports/round33/round33_state.json').write_text(
    json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
print('written', Path('data/reports/round33/round33_state.json').stat().st_size, 'bytes')
