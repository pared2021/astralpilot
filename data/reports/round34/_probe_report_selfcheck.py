import sys, re
from pathlib import Path
ROOT = Path(r'D:/xiix')
sys.path.insert(0, str(ROOT))
from scripts import audit_objective_rounds as rounds
text = (ROOT/'data/reports/round34/report.md').read_text(encoding='utf-8')
ok = True
for i, h in enumerate(rounds.HEADINGS):
    nxt = rounds.HEADINGS[i+1] if i+1 < len(rounds.HEADINGS) else None
    sec = rounds._section(text, h, nxt)
    good = bool(sec.strip())
    ok = ok and good
    print('  ', h, '->', '有内容' if good else '缺失')
print('全部齐备:', ok)
impl = rounds._section(text, '【步骤1：编码实现】', '【步骤2：运行验证】')
for token in ('技术选型','最小基线','依赖','命令','预期','外部成功判据','外部失败判据'):
    print('  步骤1 token', token, ':', token in impl)
print('  代码块:', '```' in impl)
ver = rounds._section(text, '【步骤2：运行验证】', '【步骤3：结果自评】')
for token in ('实测','SHA-256','独立验证'):
    print('  步骤2 token', token, ':', token in ver)
rev = rounds._section(text, '【步骤3：结果自评】', '【步骤4：修正迭代】')
for token in ('功能跑通','稳定性','可复用性','错误闭环'):
    print('  步骤3 token', token, ':', token in rev)
m = re.search(r'(\d+(?:\.\d+)?)\s*/\s*10', rev)
print('  评分:', m.group(1) if m else '缺失')
corr = rounds._section(text, '【步骤4：修正迭代】', '【本轮最终结果】')
print('  步骤4 含 根因或未淘汰:', ('根因' in corr) or ('未淘汰' in corr))
fin = rounds._section(text, '【本轮最终结果】')
print('  最终段 含 本轮与总目标:', ('本轮' in fin) and ('总目标' in fin))
