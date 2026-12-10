import json
from pathlib import Path

audit = json.loads(Path('data/reports/round30/label_audit.json').read_text(encoding='utf-8'))
new_eval = json.loads(Path('data/reports/round31/eval_weak_206_after_assign.json').read_text(encoding='utf-8'))
old_eval = json.loads(Path('data/reports/round30/eval_weak_206_after_scoped.json').read_text(encoding='utf-8'))
old_by = {f['path']: f for f in old_eval['frames']}
new_by = {f['path']: f for f in new_eval['frames']}

for row in audit['rows']:
    path = None
    for p in new_by:
        if p.endswith(row['frame']):
            path = p
            break
    if path is None:
        continue
    row['predicted_before_round31'] = old_by[path]['screen_id']
    row['predicted_after_round31'] = new_by[path]['screen_id']
    rv = row.get('manual_review')
    if rv:
        row['still_wrong_after_relabel'] = bool(row['predicted_after_round31'] != rv['true_screen'])

still = [r for r in audit['rows'] if r.get('still_wrong_after_relabel')]
fixed = [r for r in audit['rows'] if r.get('label_is_wrong') and not r.get('still_wrong_after_relabel')]
audit['manual_review_summary']['still_wrong_after_relabel'] = len(still)
audit['manual_review_summary']['correct_only_because_label_was_wrong'] = [r['frame'] for r in fixed]
audit['manual_review_summary']['fixed_by_round31_g29'] = [r['frame'] for r in audit['rows']
    if r.get('predicted_before_round31') != r.get('predicted_after_round31')]

def corrected(doc):
    fr = doc['frames']
    true_map = {r['frame']: r['manual_review']['true_screen'] for r in audit['rows'] if r.get('manual_review')}
    ok_lab = sum(1 for f in fr if f['label'] == f['screen_id'])
    ok_true = 0
    for f in fr:
        name = Path(f['path']).name
        truth = true_map.get(name, f['label'])
        if f['screen_id'] == truth:
            ok_true += 1
    return ok_lab, ok_true, len(fr)

for tag, doc in (('before_round31', old_eval), ('after_round31', new_eval)):
    a, b, n = corrected(doc)
    print(f'{tag}: weak {a}/{n} = {a/n:.6f} | reviewed {b}/{n} = {b/n:.6f}')
    audit[f'top1_{tag}'] = {'weak': round(a/n, 6), 'reviewed': round(b/n, 6),
                            'weak_correct': a, 'reviewed_correct': b, 'frames': n}

audit['top1_after_manual_relabel'] = audit['top1_after_round31']['reviewed']
audit['true_model_errors'] = {
    'frames': audit['top1_after_round31']['frames'],
    'correct': audit['top1_after_round31']['reviewed_correct'],
    'rate': audit['top1_after_round31']['reviewed'],
    'error_frames': [r['frame'] for r in still],
    'note': 'round31(G29) 给委托页补了真实锚点+位置受限 OCR 组后，真模型错从 6 帧降到 2 帧',
}
Path('data/reports/round31/label_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
print()
print('still wrong:', [r['frame'] for r in still])
print('fixed by round31:', audit['manual_review_summary']['fixed_by_round31_g29'])