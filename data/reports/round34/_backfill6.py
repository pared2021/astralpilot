from pathlib import Path
rp = Path(r'D:/xiix/data/reports/round34/report.md')
t = rp.read_text(encoding='utf-8')
old1 = '- 全量回归：**2060 条 / 2052 通过 / 8 跳过 / 0 失败 / 0 错误，退出码 0**（round33 的 2042 + 本轮新增 18 条：零证据拒识 7 + 审计策略 7 + 硬检查 4）。日志见 data/reports/round34/full_regression.log（tests/passed/skipped/failed/exit_code 见'
new1 = ('- 全量回归（用修正后的出货代码重跑）：**2057 条 / 2049 通过 / 8 跳过 / 0 失败 / 0 错误，退出码 0**'
        '（round33 的 2042 + 本轮净增 15 条：守卫改用真实界面图后 7->4 条净减 3，另加审计策略 7 条 + 硬检查 4 条）。'
        '日志见 data/reports/round34/full_regression.log（tests/passed/skipped/failed/exit_code 见')
assert t.count(old1) == 1, t.count(old1)
t = t.replace(old1, new1)
old2 = '- 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。'
new2 = ('- 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。\n'
        '- 修正后的出货代码复测：206 帧 OCR 路径与快路径均已用当前代码重跑，结果与上表数字**完全一致**（数字不再只是存档）。')
assert t.count(old2) == 1, t.count(old2)
t = t.replace(old2, new2)
rp.write_text(t, encoding='utf-8')
print('report final numbers updated')
