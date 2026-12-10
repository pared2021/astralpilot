import json
from pathlib import Path
p = Path('data/reports/round31/round31_state.json')
d = json.loads(p.read_text(encoding='utf-8'))
d['github_sync']['status'] = 'pending_user_confirmation'
d['github_sync']['local_commits_ahead'] = 48
d['github_sync']['commit'] = 'dd7c532'
d['github_sync']['note'] = ('本轮已本地提交 dd7c532；推送属外部可见动作，尚未取得用户确认。'
                           '继承的未提交文件（HANDOFF.md / handoff.json / github_sync.json / '
                           'data/reports/handoff/validation.json / data/reports/objective_completion_audit/* / '
                           'data/reports/round08|09/*）按规则保留未动、未提交。')
d['measured_results']['full_regression']['targeted_retest'] = '17 条（wiring + 委托页守卫 + scoped 组）全通过'
d['measured_results']['clean_clone_note'] = ('新增测试 tests/test_assign_real_anchor.py 不依赖真实素材（用合成 TemplateHit），'
                                             '干净克隆里可运行；依赖真实素材的既有测试按 round14 建立的 skip 守卫处理。')
p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
print('state updated')