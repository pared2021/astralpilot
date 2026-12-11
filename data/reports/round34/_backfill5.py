import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
sp = ROOT/'data/reports/round34/round34_state.json'
st = json.loads(sp.read_text(encoding='utf-8'))
st['measured_results']['full_regression'] = {
  'tests': 2057, 'passed': 2049, 'skipped': 8, 'failed': 0, 'errors': 0, 'exit_code': 0,
  'log': 'data/reports/round34/full_regression.log',
  'note': '用修正后的出货代码重跑（round33 的 2042 + 本轮净增 15 条：守卫测试改用真实界面图后 7->4 条，净减 3；另加审计策略 7 条 + 硬检查 4 条）',
}
st['measured_results']['recognition']['verified_with_shipping_code'] = True
st['measured_results']['recognition']['shipping_code_rerun'] = {
  'ocr_path': '用修正后的代码重跑 206 帧：199/206 不变、仅 1 帧变化、新增错误 0（与存档一致）',
  'fast_path': '用修正后的代码重跑 206 帧：163/206 不变、16 帧变化、4 帧 known=true->false、新增错误 0（与存档一致）',
}
st['independent_review']['second_round'] = {
  'status': '因 Token Plan 用量上限中断（2056），但已确认 C1：真实帧用当前代码判 unknown',
  'not_reverified': ['C2~C8 需在有额度时复测（本轮已用修正后代码自行重跑 206 帧与快路径，数字与存档一致）'],
}
sp.write_text(json.dumps(st, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')

rp = ROOT/'data/reports/round34/report.md'
t = rp.read_text(encoding='utf-8')
old = '- 全量回归：**2060 条 / 2052 通过 / 8 跳过 / 0 失败 / 0 错误，退出码 0**'
new = '- 全量回归（用修正后的出货代码重跑）：**2057 条 / 2049 通过 / 8 跳过 / 0 失败 / 0 错误，退出码 0**'
assert t.count(old) == 1, t.count(old)
t = t.replace(old, new)
marker = '  - 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。'
add = ('  - 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。\n'
'  - 修正后的出货代码复测：206 帧 OCR 路径与快路径均已用当前代码重跑，结果与上表数字**完全一致**（数字不再只是存档）。')
assert t.count(marker) == 1, t.count(marker)
t = t.replace(marker, add)
rp.write_text(t, encoding='utf-8')
print('state + report final numbers updated')
