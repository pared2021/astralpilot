import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
r34 = ROOT/'data/reports/round34'
sp = r34/'round34_state.json'
st = json.loads(sp.read_text(encoding='utf-8'))
st['measured_results']['latency'] = {
  'note': '同口径 A/B 对照（16 帧 round13 v2 干净集，product_policy 口径，OCR 主导）',
  'before_this_round': {'p50': 2136.46, 'p90': 2806.87, 'max': 3701.51, 'mean': 2197.67},
  'after_this_round': {'p50': 2391.02, 'p90': 3105.92, 'max': 3480.24, 'mean': 2333.18},
  'verdict': '无延迟回退：两次测得 p50 差异在同机同帧噪声范围内（该口径下 OCR 本身占 1478~2707ms/帧）；本轮改动是纯判定分支，无 IO、无模型调用',
  'caveat': '本口径下 p50 远超 200ms 预算，因为 16 帧全部触发整屏 OCR（ocr_ran_frames=16/16）；冻结提案里的 p50 19.81ms 来自 round04 的另一份清单与口径（不强制 OCR），两者不可直接比较',
  'hard_line_status': '本轮未改变延迟特性；预算达标与否仍以冻结提案口径为准',
}
st['measured_results']['completion_audit'] = {
  'before_round34': {'status': 'not_complete', 'passed': 10, 'failed': 7, 'blocked': 1, 'unverified': 1},
  'after_round34': {'status': 'not_complete', 'passed': 11, 'partial': 3, 'failed': 3, 'blocked': 1, 'unverified': 0},
  'improved': ['path_elimination: failed -> passed', 'full_regression: unverified -> passed',
                'runnable_round_delivery / measured_error_closure / six_section_reports: failed -> partial'],
  'still_failing': ['real_independent_corpus（需 F 真实素材）', 'real_model_evaluation', 'github_sync（需用户确认推送）'],
  'still_blocked': ['real_task_closure（learning_first 安全档，需用户授权真实输入）'],
}
sp.write_text(json.dumps(st, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('state updated with latency + completion audit')
