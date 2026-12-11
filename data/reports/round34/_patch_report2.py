from pathlib import Path
p = Path(r'D:/xiix/data/reports/round34/report.md')
t = p.read_text(encoding='utf-8')
old = 'D. 独立验证汇总'
new = ('D. 延迟（硬线）与验收链实测\n'
'  - 延迟同口径 A/B 对照（16 帧 round13 v2 干净集，product_policy 口径，OCR 主导）：\n'
'    改前 p50 2136.46ms -> 改后 p50 2391.02ms，**差异在同机同帧噪声范围内 -> 无延迟回退**。\n'
'    本轮改动是纯判定分支，无 IO、无模型调用。注意：该口径下 16/16 帧触发整屏 OCR（OCR 占 1478~2707ms/帧），\n'
'    p50 远超 200ms 预算与本轮无关；冻结提案的 p50 19.81ms 来自 round04 的另一份清单与口径，不可直接比较。\n'
'  - 完成审计（`scripts/audit_objective_completion.py --run-tests`，18 项）：\n'
'    改前 passed 10 / failed 7 / blocked 1 / unverified 1 -> 改后 **passed 11 / partial 3 / failed 3 / blocked 1 / unverified 0**；\n'
'    `path_elimination` failed -> **passed**；`full_regression` unverified -> **passed**（本轮实际跑过）；\n'
'    `runnable_round_delivery` / `measured_error_closure` / `six_section_reports` failed -> partial（账本已无 error，但仍有 gap）；\n'
'    仍 failed 的三项是 `real_independent_corpus`（需 F 真实素材）、`real_model_evaluation`、`github_sync`（需用户确认推送）；\n'
'    `real_task_closure` 仍 blocked（learning_first 安全档，需用户授权真实输入）。\n'
'\n'
'E. 独立验证汇总')
assert t.count(old) == 1, t.count(old)
p.write_text(t.replace(old, new), encoding='utf-8')
print('report updated')
