from pathlib import Path
p = Path(r'D:/xiix/data/reports/round34/report.md')
t = p.read_text(encoding='utf-8')
old = 'D. 其它'
new = ('D. 独立验证汇总\n'
'       - 真实帧裸跑：单帧评测脚本直接跑 frame_34（_probe_mini_manifest.json），确认判定与理由；\n'
'       - 双路径全量评测：206 帧 OCR 路径 + 无 OCR 快路径，前后逐帧对比（新增错误 0）。\n'
'       - 负对照三路（C1 活文件漂移 / C2 无证据失配 / C3 合法降级）：证明检查器本身有效。\n'
'       - 篡改式负对照：_probe_negctl_binding_check2.py 把账本里的绑定改坏，检查器必须失败。\n'
'       - 静态守卫：tests/test_nn_only_rejection.py（7 条）、tests/test_audit_unrecoverable_policy.py（7 条）、\n'
'         tests/test_check_ledger_evidence_binding.py（4 条）。\n'
'       - 既有语义回归锁定：OCR 排斥组命中的帧仍给出「被排斥证据否决」理由（既有测试）。\n'
'       - 合成四类任务链：synthetic 环境 dry-run 4/4，unmet=0。\n'
'       - 全量回归：pytest 全量，退出码 0。\n'
'\n'
'E. 其它')
assert t.count(old) == 1, t.count(old)
p.write_text(t.replace(old, new), encoding='utf-8')
print('patched')
