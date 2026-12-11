import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
sp = ROOT/'data/reports/round34/round34_state.json'
st = json.loads(sp.read_text(encoding='utf-8'))
st['independent_review'] = {
 'reviewer': '独立 verifier 子代理（未参与实现）',
 'verdict': 'FAIL（首轮）-> 修正后复测通过',
 'key_finding': 'C1 被证伪：为修语义回归加的「否决优先」判据 any(b.veto) 把「必需锚点缺失」也当成外部证据；而真实 screens.yaml 有 8 个界面带 required_anchors、几乎每帧都产生该否决 -> 零证据闸门在真实图上永不触发。',
 'fix': '给 ScoreBreakdown 增加 exclusion_veto 字段区分「排斥证据否决」与「结构性否决」；闸门只认 exclusion_veto。',
 'guard_hardened': '守卫测试改用真实 assets/screens/screens.yaml —— 第一版用自造 3 节点图（无 required_anchors），结构上测不到该失效。',
 'numbers_corrected': {'fast_path_changed_frames': 16, 'fast_path_reported_before': 15, 'known_true_to_false': 4, 'note': '旧比对脚本按 basename 建字典，frame.png 重名 4 次被覆盖漏计 1 帧'},
 'other_findings_fixed': [
   '硬检查器未实现自己声明的 R3（legacy_reason 必填）-> 已补',
   '仓库根目录被检查器输出污染（check.json / out.json）-> 已清理',
   'evidence_hashes.json 路径前缀不一致 + 内容过期 -> 已统一路径前缀，冻结后统一重算',
   '比对脚本按 basename 建字典导致重名帧漏计 -> 已改为完整 path/name + 下标对齐并显式报告重名数',
 ],
}
st['known_limitations'].append('独立复核提出的「守卫测试结构上测不到真实失效」已修（守卫改用真实界面图），但同类问题（测试夹具与生产数据不一致）仍需每轮自查')
sp.write_text(json.dumps(st, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('state updated with independent review findings')
