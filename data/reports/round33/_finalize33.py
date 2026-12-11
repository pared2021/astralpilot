import json
from pathlib import Path

# 状态文件补回归数字
p = Path('data/reports/round33/round33_state.json')
d = json.loads(p.read_text(encoding='utf-8'))
d['measured_results']['full_regression'] = {
    'tests': 2042, 'passed': 2034, 'skipped': 8, 'failed': 0, 'errors': 0,
    'seconds': 357.37, 'exit_code': 0,
    'log': 'data/reports/round33/full_regression.log',
    'note': 'round32 的 2037 + 本轮新增 5 条不可逆点击全路径守卫测试',
}
p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

# 报告补回归数字
r = Path('data/reports/round33/report.md')
t = r.read_text(encoding='utf-8')
t = t.replace(
    '- **全量回归**：见状态文件。',
    '- **全量回归**：**2042 条 / 0 失败 / 0 错误 / 8 跳过 / 退出码 0**'
    '（round32 的 2037 + 本轮新增 5 条不可逆点击全路径守卫测试）。'
)
r.write_text(t, encoding='utf-8')
print('state + report updated')
print('regression:', d['measured_results']['full_regression']['tests'],
      'failed', d['measured_results']['full_regression']['failed'])
