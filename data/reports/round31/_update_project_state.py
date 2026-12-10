from pathlib import Path

p = Path('PROJECT_STATE.md')
raw = p.read_bytes()
crlf = raw.count(b'\r\n') > 0
text = raw.decode('utf-8')
lines = text.splitlines()
print('before: lines', len(lines), 'crlf', crlf)

idx = next(i for i, l in enumerate(lines) if l.startswith('## 2026-12-13 round30'))
tail = lines[idx:]

head = [
    '# AstralPilot / Marvis 当前执行状态',
    '',
    '',
    '## 2026-12-13 round31 状态（最新）',
    '',
    '- 本轮：**G29 委托页(assign)补真实锚点 + 位置受限 OCR 组**。状态文件：`data/reports/round31/round31_state.json`；六节报告：`data/reports/round31/report.md`。',
    '- **改什么**：assign 节点挂上真实标题锚点 `real/assign/title_real`（裁 [100,45,70,42]）+ 位置受限 OCR 语义组 `[["委托"]]`；生成器新增 `OCR_SCOPED_GROUPS` 配置块。',
    '- **为什么**：round30 标签审计查出的**真模型错** —— 206 帧里 4 帧画面确实是委托页，模型却判 main_menu。根因：assign 节点**只有 mock 锚点**，且关键词写的是「派遣委托/派遣」而真实该页标题是**「委托」**（版本文案差异）。',
    '- **判别力实测**：模板正样本 0.997~1.0（4/4）、负样本最高 0.511、窗口 **0.486**；标题区 ROI OCR **4/4** 读到「委托」、**0/202** 其它帧读到。',
    '- **实测**：**真模型错 6 帧 -> 2 帧**。人工复核标签口径下 OCR 路径 top-1 **0.9709 -> 0.9903**、快路径 **0.7961 -> 0.8155**；按弱标签口径仍是 0.966（这 4 帧弱标签写的是 phone_menu，改标签=改分母，口径须由用户定）。其它界面逐项不退化；合成四类任务链 4/4；全量回归 **2030 条 / 0 失败 / 退出码 0**。',
    '- **本轮教训**：同一个数字（0.966）在真修好 4 帧之后**仍然不变** —— 只看一个口径会骗人。冻结提案已同时写出两个口径（弱标签 0.966 / 人工复核 0.990）。',
    '- 已知限制：剩余 2 帧真模型错（活动登录页、删除确认弹窗）；无 OCR 快路径 travel_stories 仍 20/30、dialog 仍 0/26；206 帧与模板同属一个采集会话，不算跨会话泛化证据；真机未验证。',
    '- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。',
    '- 下一轮候选：**G30 登录活动页补锚点** / **G31 删除确认弹窗** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。',
    '',
]

new_lines = head + tail
out = '\r\n'.join(new_lines) + '\r\n' if crlf else '\n'.join(new_lines) + '\n'
p.write_bytes(out.encode('utf-8'))
chk = p.read_bytes()
print('after: bytes', len(chk), 'LF', chk.count(b'\n'), 'CRLF', chk.count(b'\r\n'))
t2 = chk.decode('utf-8')
print('lines', len(t2.splitlines()))
print('round30 kept:', any(l.startswith('## 2026-12-13 round30') for l in t2.splitlines()))
print('last line:', t2.splitlines()[-1][:50])