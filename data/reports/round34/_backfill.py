import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
sp = r34/'round34_state.json'
st = json.loads(sp.read_text(encoding='utf-8'))
st['measured_results']['full_regression'] = {
  'tests': 2060, 'passed': 2052, 'skipped': 8, 'failed': 0, 'errors': 0, 'exit_code': 0,
  'log': 'data/reports/round34/full_regression.log',
  'note': 'round33 的 2042 + 本轮新增 18 条（零证据拒识 7 + 审计策略 7 + 硬检查 4）',
}
st['measured_results']['completion_audit_process_checks'] = {
  'before': 'runnable_round_delivery / measured_error_closure / six_section_reports / path_elimination 全部 failed（轮次账本审计 failed 传导）',
  'after': '轮次账本审计 partial（0 error）-> 过程检查不再因账本 error 而 failed；降级后的 gap 仍可见',
}
st['measured_results']['report_selfcheck'] = {
  'six_sections_present': True, 'delivery_contract_tokens': True,
  'measured_tokens': True, 'score': 8.5, 'correction_section': True,
}
sp.write_text(json.dumps(st, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')

rp = r34/'report.md'
t = rp.read_text(encoding='utf-8')
old = '- 全量回归：见 data/reports/round34/full_regression.log（tests/passed/skipped/failed/exit_code 见'
new = ('- 全量回归：**2060 条 / 2052 通过 / 8 跳过 / 0 失败 / 0 错误，退出码 0**'

       '（round33 的 2042 + 本轮新增 18 条：零证据拒识 7 + 审计策略 7 + 硬检查 4）。'

       '日志见 data/reports/round34/full_regression.log（tests/passed/skipped/failed/exit_code 见')
assert t.count(old) == 1, t.count(old)
rp.write_text(t.replace(old, new), encoding='utf-8')
print('state + report updated')
