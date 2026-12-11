from pathlib import Path

p = Path('PROJECT_STATE.md')
raw = p.read_bytes()
crlf = raw.count(b'\r\n') > 0
text = raw.decode('utf-8')
lines = text.splitlines()
print('before: lines', len(lines), 'crlf', crlf)

idx = next(i for i, l in enumerate(lines) if l.startswith('## 2026-12-13 round31'))
tail = lines[idx:]

head = [
    '# AstralPilot / Marvis 当前执行状态',
    '',
    '',
    '## 2026-12-13 round32 状态（最新）',
    '',
    '- 本轮：**G31 二次确认框识别 + 「绝不点确认」硬线护栏**。状态文件：`data/reports/round32/round32_state.json`；六节报告：`data/reports/round32/report.md`。',
    '- **改什么**：①界面图新增 `confirm_dialog` 节点（overlay，真实标题/取消键锚点 + 位置受限 OCR 组 `[["取消","确认"]]`）；②任务层 `find_control` 在检测到「同时有确认与取消」时**拒绝点确认**（复用既有拒绝通道计数），`close_overlay` 改点「取消」。',
    '- **为什么（硬线）**：裸跑真实帧 `m2_01_confirm.png`（删除邮件二次确认框）实测：改前 `close_overlay()` 语义定位到 **(1187,671) =「确认」按钮 -> 会确认删除邮件**；改后落到 (770,672) =「取消」。授权门禁管的是「有没有被授权执行」，**管不了「点的是哪个按钮」**，所以护栏必须落在任务层的按钮选择上。',
    '- **判据排他性（实测）**：全语料里「同时出现确认与取消」的帧**只有 1 帧**（就是这一帧）；「有确认、无取消」的帧 **0 帧** -> 负对照成立，普通结算弹窗照常能点确认，护栏未一刀切。',
    '- **识别结果**：该帧 overlay 里出现 `confirm_dialog` (0.85)，改前 overlays 为空；primary 仍是底下界面（确认框是 overlay）。',
    '- **top-1 口径不变**：弱标签 0.966 / 人工复核 0.990（OCR 路径），快路径 0.791 / 0.820 —— **这轮的价值是堵住不可逆误触发，不是刷识别率**。',
    '- **其它**：合成四类任务链 4/4；全量回归见状态文件；新增守卫测试 7 条 + 既有拒绝相关测试 36 条全通过。',
    '- 已知限制：确认框是 overlay 不是 primary（改归属影响面大，留待下一轮）；护栏依赖「同时有两个按钮」，只有确认键的确认框不触发（保守方向的漏判，非误伤）；其它不可逆确认框（消耗体力/购买）未采到真实帧；剩余 1 帧真模型错（活动登录页）未动；真机未验证。',
    '- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。本轮改的是**任务层按钮选择逻辑**（安全加固），未放宽任何门禁。',
    '- 下一轮候选：**G32 确认框作为 primary** / **G30 登录活动页补锚点** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。',
    '',
]

new_lines = head + tail
out = '\r\n'.join(new_lines) + '\r\n' if crlf else '\n'.join(new_lines) + '\n'
p.write_bytes(out.encode('utf-8'))
chk = p.read_bytes()
t2 = chk.decode('utf-8')
print('after: bytes', len(chk), 'LF', chk.count(b'\n'), 'CRLF', chk.count(b'\r\n'))
print('lines', len(t2.splitlines()))
print('round31 kept:', any(l.startswith('## 2026-12-13 round31') for l in t2.splitlines()))
