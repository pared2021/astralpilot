from pathlib import Path

p = Path('PROJECT_STATE.md')
raw = p.read_bytes()
crlf = raw.count(b'\r\n') > 0
text = raw.decode('utf-8')
lines = text.splitlines()
print('before: lines', len(lines), 'crlf', crlf)

marker = '## 2026-12-13 round28'
idx = next(i for i, l in enumerate(lines) if l.startswith(marker))
tail = lines[idx:]
print('tail starts at line', idx + 1, '->', tail[0])

head_lines = [
    '# AstralPilot / Marvis 当前执行状态',
    '',
    '',
    '## 2026-12-13 round30 状态（最新）',
    '',
    '- 本轮：**G27 位置受限的 OCR 语义组**（+ 顺带 G28 评测集标签噪声审计）。状态文件：`data/reports/round30/round30_state.json`；六节报告：`data/reports/round30/report.md`。',
    '- **改什么**：界面图新增 `ocr_scoped_groups` —— OCR 语义组可以要求「文本必须出现在该界面登记的 `ocr_regions` 内」。travel_stories 挂上 `[["旅情事记"]]`。融合层新增 `_text_in_regions()`：文本须完整相等、分数达标、命中框中心落在区域内。',
    '- **为什么**：travel_stories 的标题模板裁的是左上角**轮播活动横幅美术**（30 帧里 10 帧模板分只有 0.15~0.73，阈值 0.9 不过）-> 这 10 帧模板证据为空 -> NN 猜 world -> 整屏误判。改用「文字 + 位置」这条语义正确的证据。',
    '- **实测**：OCR 路径 206 帧 **189/206 (0.9175) -> 199/206 (0.9660)**；travel_stories **20/30 -> 30/30**；其它 8 个界面**逐项不退化**；无 OCR 快路径 163/206 持平（位置受限组按设计需要 OCR）；合成四类任务链 4/4；全量回归 **2024 条 / 0 失败 / 退出码 0**。',
    '- **判别力实测**：标题区 ROI(20,20,700,120) 上 OCR 在 **30/30** 旅情事记帧读到「旅情事记」，**0/176** 其它帧读到。整屏 OCR 不行（手机菜单帧里也有同名按钮 x=1299，会串台）——这正是要「位置约束」的原因。',
    '- **顺带查清标签噪声（G28）**：206 帧里 7 个错例逐帧目视复核后，**6 帧是弱标签错**（4 帧其实是委托页、1 帧是桌面截图、1 帧是删除弹窗），只有 1 帧是纯模型错。阈值冻结口径必须写明这条限定。',
    '- 已知限制：无 OCR 快路径 travel_stories 仍 20/30（纯模板路线缺「不随活动变的 UI 骨架」）；委托页(assign) 4 帧模型确实认不出（下一轮 G29）；206 帧与模板同属一个采集会话，不算跨会话泛化证据；真机未验证。',
    '- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。',
    '- 下一轮候选：**G29 委托页(assign)补真实锚点** / **F 跨会话真实素材采集（需用户配合）** / **G14 阈值冻结口径定档**。',
    '',
    '## 2026-12-13 round29 状态',
    '',
    '- 本轮：**G26 给缺锚点的界面补真实锚点——先量判别力，再决定接不接**。状态文件：`data/reports/round29/round29_state.json`；六节报告：`data/reports/round29/report.md`。',
    '- **改什么**：新增候选锚点探针（裁候选 -> 全域 288 帧 ROI 口径量判别力 -> 窗口 >= 0.05 才接）。接上 esc_menu「设置」标题锚点；当众否掉 dialog「Enter」（窗口仅 0.0005，接进去会把世界帧判成对话），证据写进守卫测试。',
    '- **实测**：无 OCR 快路径 206 帧 148 -> 163（esc_menu 0/15 -> 15/15）；OCR 路径 174/206 -> 189/206 (0.9175)；合成四类任务链 4/4；全量回归 2017 条 / 0 失败。',
    '- **冻结提案**：`data/reports/round13/freeze_proposal_v2.json` 已按 206 帧重出（OCR 0.9175 / 快路径 0.7913）。**注：round30 的新基线（OCR 0.9660）与标签噪声审计需据此再更新一次。**',
    '- 已知限制：dialog 仍认不出（0/26，无排他锚点）；真实素材按 .gitignore 只在本地；真机未验证。',
    '- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。',
    '',
]

new_lines = head_lines + tail
out = '\r\n'.join(new_lines) + '\r\n' if crlf else '\n'.join(new_lines) + '\n'
p.write_bytes(out.encode('utf-8'))

chk = p.read_bytes()
print('after: bytes', len(chk), 'LF', chk.count(b'\n'), 'CRLF', chk.count(b'\r\n'))
t2 = chk.decode('utf-8')
print('lines', len(t2.splitlines()))
print('head:', t2.splitlines()[3])
print('round28 kept:', any(l.startswith('## 2026-12-13 round28') for l in t2.splitlines()))
print('last line:', t2.splitlines()[-1][:60])