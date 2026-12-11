import json
from pathlib import Path

audit = json.loads(Path('data/reports/round31/label_audit.json').read_text(encoding='utf-8'))
new_eval = json.loads(Path('data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
old_eval = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
old_by = {f['path']: f for f in old_eval['frames']}
new_by = {f['path']: f for f in new_eval['frames']}

for row in audit['rows']:
    path = next((p for p in new_by if p.endswith(row['frame'])), None)
    if path is None:
        continue
    row['predicted_before_round32'] = old_by[path]['screen_id']
    row['predicted_after_round32'] = new_by[path]['screen_id']
    row['overlays_after_round32'] = new_by[path].get('sources', {}).get('overlays')
    rv = row.get('manual_review')
    if rv:
        row['still_wrong_after_relabel'] = bool(row['predicted_after_round32'] != rv['true_screen'])

still = [r for r in audit['rows'] if r.get('still_wrong_after_relabel')]
audit['manual_review_summary']['still_wrong_after_relabel'] = len(still)
audit['manual_review_summary']['fixed_by_round32_g31'] = [
    r['frame'] for r in audit['rows']
    if r.get('predicted_before_round32') != r.get('predicted_after_round32')]
audit['manual_review_summary']['overlay_detected_round32'] = [
    r['frame'] for r in audit['rows'] if r.get('overlays_after_round32')]

def corrected(doc):
    fr = doc['frames']
    true_map = {r['frame']: r['manual_review']['true_screen'] for r in audit['rows'] if r.get('manual_review')}
    ok_lab = sum(1 for f in fr if f['label'] == f['screen_id'])
    ok_true = 0
    for f in fr:
        truth = true_map.get(Path(f['path']).name, f['label'])
        if f['screen_id'] == truth:
            ok_true += 1
    return ok_lab, ok_true, len(fr)

for tag, doc in (('before_round32', old_eval), ('after_round32', new_eval)):
    a, b, n = corrected(doc)
    print(f'{tag}: weak {a}/{n} = {a/n:.6f} | reviewed {b}/{n} = {b/n:.6f}')
    audit[f'top1_{tag}'] = {'weak': round(a/n, 6), 'reviewed': round(b/n, 6),
                            'weak_correct': a, 'reviewed_correct': b, 'frames': n}

audit['top1_after_manual_relabel'] = audit['top1_after_round32']['reviewed']
audit['true_model_errors'] = {
    'frames': audit['top1_after_round32']['frames'],
    'correct': audit['top1_after_round32']['reviewed_correct'],
    'rate': audit['top1_after_round32']['reviewed'],
    'error_frames': [r['frame'] for r in still],
    'note': ('round32(G31) 把删除确认框识别成 overlay 并加了「绝不点确认」硬线护栏；'
             'top-1 数字不变（确认框是 overlay，primary 仍是底下界面），'
             '但**不可逆误触发风险被堵住**：真实帧裸跑显示 close_overlay 从点「确认」改为点「取消」'),
}
Path('data/reports/round32/label_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
print()
print('still wrong:', [r['frame'] for r in still])
print('changed by round32:', audit['manual_review_summary']['fixed_by_round32_g31'])
print('overlay detected:', audit['manual_review_summary']['overlay_detected_round32'])