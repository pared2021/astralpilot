from pathlib import Path

p = Path('PROJECT_STATE.md')
raw = p.read_bytes()
crlf = raw.count(b'\r\n') > 0
text = raw.decode('utf-8')
lines = text.splitlines()
print('before: lines', len(lines), 'crlf', crlf)

idx = next(i for i, l in enumerate(lines) if l.startswith('## 2026-12-13 round32'))
tail = lines[idx:]

head = [
    '# AstralPilot / Marvis 当前执行状态',
    '',
    '',
    '## 2026-12-13 round33 状态（最新）',
    '',
    '- 本轮：**G32 不可逆点击护栏的全路径化**（铁律 5.5：同一根因第二次出现必须封成硬检查）。状态文件：`data/reports/round33/round33_state.json`；六节报告：`data/reports/round33/report.md`。',
    '- **起因（自查翻车）**：round32 的护栏只加在 `find_control`，但同一条硬线还有两条路径能产生点击 —— `advance_dialog`（直接从 OCR 文本构造 click_rect）与 `planner._detect_overlay`（关叠加层时按边名找关闭点）。实测：路径 B 这次恰好点「取消」但那是**布局巧合**；路径 C 退化成**盲点右上角** CLICK(1795,135)。',
    '- **改什么（双层护栏）**：①选择层：新增 `safe_click_target()` 统一入口，`advance_dialog` 与 planner 的叠加层关闭都改走它，确认框里改点「取消」；confirm_dialog 关闭边改名 `close_btn_cancel_real` 让 planner 能命中。②下发层：新增 `Engine._guard_irreversible_click()`，在 `controller.send` **之前**统一检查，点击落在确认框的「确认」按钮上就阻断该次真实输入 —— 这里是**所有点击的汇聚点**，新增任何调用路径都不可能绕过。',
    '- **实测**：真实帧 m2_01_confirm.png 上三条路径**全部点取消**（close_overlay / advance_dialog / planner 关叠加层）；**篡改测试**（确认/取消左右互换）仍点取消 -> 护栏不靠布局巧合；总闸三态：拦确认（改 WAIT + 拒绝计数 +1 + 发 CONTROL_REFUSED 事件）、放过取消、放过普通结算弹窗的确认。',
    '- **负对照**：普通邮件列表页 close_overlay 仍点「全部领取」；真实奖励弹窗帧（dp_04_popup / dr_popup_100 / dv_03_daily_a / hs_03_base）均无「确认+取消」并存 -> 护栏不误伤结算弹窗。',
    '- **静态守卫**：新增 `tests/test_irreversible_click_guard.py` 5 条，把「下发通道被旁路」钉死；既有相关测试 93 条全通过；合成四类任务链 4/4；全量回归见状态文件。',
    '- **识别率不变**：本轮改的是护栏与按钮选择，top-1 口径与 round32 相同（弱标签 0.966 / 人工复核 0.990，快路径 0.791 / 0.820）。',
    '- 已知限制：确认框仍是 overlay 不是 primary；总闸依赖 OCR 读到「确认」「取消」两个按钮文案（不同文案则不触发，属保守方向漏判）；只覆盖删除邮件这一类实例；剩余 1 帧真模型错（活动登录页）未动 —— 根因已查清（活动登录页无标准登录锚点 -> 触发 login 节点「必需锚点缺失」否决，且活动页与标准登录页文案零重叠）；真机未验证。',
    '- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。本轮改的是**点击下发前的护栏**，属安全加固，未放宽任何门禁。',
    '- 下一轮候选：**G30 登录活动页补锚点**（剩 1 帧真错）/ **G32 确认框作为 primary** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。',
    '',
]

new_lines = head + tail
out = '\r\n'.join(new_lines) + '\r\n' if crlf else '\n'.join(new_lines) + '\n'
p.write_bytes(out.encode('utf-8'))
chk = p.read_bytes()
t2 = chk.decode('utf-8')
print('after: bytes', len(chk), 'LF', chk.count(b'\n'), 'CRLF', chk.count(b'\r\n'))
print('lines', len(t2.splitlines()))
print('round32 kept:', any(l.startswith('## 2026-12-13 round32') for l in t2.splitlines()))
