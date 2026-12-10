import json
from pathlib import Path

p = Path('data/reports/round30/round30_state.json')
d = json.loads(p.read_text(encoding='utf-8'))
d['github_sync']['status'] = 'pending_user_confirmation'
d['github_sync']['local_commits_ahead'] = 46
d['github_sync']['commit'] = 'f4a774d'
d['github_sync']['note'] = ('本轮已本地提交 f4a774d；推送属外部可见动作，尚未取得用户确认，'
                            '继承的未提交文件（HANDOFF.md / handoff.json / github_sync.json / '
                            'data/reports/handoff/validation.json / data/reports/objective_completion_audit/*）'
                            '按规则保留未动、未提交。')
d['measured_results']['full_regression']['targeted_retest'] = '29 条（scoped 组 + 语义组 + 界面图一致性 + esc_menu 锚点 + 命名空间）全通过'
p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
print('state updated')
print(json.dumps(d['github_sync'], ensure_ascii=False, indent=1))