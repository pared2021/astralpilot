import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
brief = {
 'round_id': 'round34',
 'claims': [
  {'id': 'C1', 'claim': '零外部证据帧（无模板命中 + 无OCR语义/关键词命中）被拒识为 unknown/known=false',
   'how_to_verify': 'python scripts/evaluate_real_samples.py --manifest data/reports/round34/_probe_mini_manifest.json --out <tmp>.json 后看 frames[0].screen_id / known / reason',
   'evidence': ['data/reports/round34/_probe_mini_eval_after.json']},
  {'id': 'C2', 'claim': '206 帧 OCR 路径 top-1 未退化（199/206），逐帧只有 1 帧变化，新增错误 0',
   'how_to_verify': '对比 data/reports/round32/eval_weak_206_after_confirm.json 与 data/reports/round34/eval_weak_206_after_reject_nn_only.json 的 frames 列表（按 path 比对 screen_id/known）',
   'evidence': ['data/reports/round32/eval_weak_206_after_confirm.json','data/reports/round34/eval_weak_206_after_reject_nn_only.json','data/reports/round34/_probe_compare_eval.py']},
  {'id': 'C3', 'claim': '快路径 163/206 未退化，4 帧误接纳转为拒识',
   'how_to_verify': '对比 data/reports/round32/_probe_weak_fast_path_r32.json 与 data/reports/round34/_probe_weak_fast_path_r34.json',
   'evidence': ['data/reports/round34/_probe_compare_fast.py']},
  {'id': 'C4', 'claim': 'objective_041 的工件绑定改为不可变快照，登记哈希一字未改',
   'how_to_verify': 'git diff data/reports/objective_rounds.jsonl 看 objective_041 那行：sha256 字段应完全不变，只改 path；再 sha256sum 快照文件应等于登记值 9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034',
   'evidence': ['data/reports/round34/_materialize_041_snapshot.py']},
  {'id': 'C5', 'claim': 'objective_034 的降级有独立逐路径证据，且不含该路径时审计必须仍然失败',
   'how_to_verify': 'python scripts/audit_objective_rounds.py 看 errors 是否为空、gaps 是否含 legacy report bytes unrecoverable；再跑 python -m pytest tests/test_audit_unrecoverable_policy.py -q',
   'evidence': ['tests/test_audit_unrecoverable_policy.py']},
  {'id': 'C6', 'claim': '硬检查能抓到违规（不是只会说通过）',
   'how_to_verify': 'python scripts/check_ledger_evidence_binding.py --root D:/xiix --out <tmp>.json 应 exit 0；再 python data/reports/round34/_probe_negctl_binding_check2.py 应打印三路负对照成立',
   'evidence': ['scripts/check_ledger_evidence_binding.py','data/reports/round34/_probe_negctl_binding_check2.py']},
  {'id': 'C7', 'claim': '全量回归 0 失败 / 退出码 0',
   'how_to_verify': 'data/reports/round34/full_regression.junit.xml 的 testsuite 汇总；或重跑 pytest',
   'evidence': ['data/reports/round34/full_regression.log']},
 ],
 'guardrails': [
   '本轮不得连游戏、不得发送任何键鼠输入（只读 + 改判定逻辑）。',
   '不得修改评测集标签（data/reports/round17/manifest_weak_186.json）。',
   '不得改写账本里任何已登记的 sha256 值。',
   '不要修改工作树已有文件（除非要验证某条主张），只读检查为主。',
 ],
 'known_limits': [
   '206 帧与模板同属一个采集会话，不算跨会话泛化证据。',
   '拒识样本只有 1 帧域外真实场景，不足以支撑比例结论。',
   '弱标签口径下 frame_34 仍算错（弱标签写的是 login）。',
 ],
}
(r34/'verify_brief.json').write_text(json.dumps(brief, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('verify_brief.json written')
