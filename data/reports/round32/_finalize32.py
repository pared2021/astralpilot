import json
from pathlib import Path

p = Path('data/reports/round32/round32_state.json')
d = json.loads(p.read_text(encoding='utf-8'))
d['measured_results']['full_regression'] = {
    'tests': 2037, 'passed': 2029, 'skipped': 8, 'failed': 0, 'errors': 0,
    'seconds': 409.18, 'exit_code': 0,
    'log': 'data/reports/round32/full_regression.log',
    'note': 'round31 的 2030 + 本轮新增 7 条确认框护栏测试',
}
d['github_sync']['status'] = 'pending_user_confirmation'
d['github_sync']['local_commits_ahead'] = 49
d['github_sync']['note'] = (
    '本轮已本地提交；推送属外部可见动作，尚未取得用户确认。'
    '继承的未提交文件（HANDOFF.md / handoff.json / github_sync.json / '
    'data/reports/handoff/validation.json / data/reports/objective_completion_audit/* / '
    'data/reports/round08|09/*）按规则保留未动、未提交。'
)
p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

# 报告里补上回归数字
r = Path('data/reports/round32/report.md')
t = r.read_text(encoding='utf-8')
t = t.replace(
    '- **全量回归**：见状态文件。',
    '- **全量回归**：**2037 条 / 0 失败 / 0 错误 / 8 跳过 / 退出码 0**'
    '（round31 的 2030 + 本轮新增 7 条确认框护栏测试）。'
)
r.write_text(t, encoding='utf-8')
print('state + report updated')
print('regression:', d['measured_results']['full_regression']['tests'],
      'failed', d['measured_results']['full_regression']['failed'])
