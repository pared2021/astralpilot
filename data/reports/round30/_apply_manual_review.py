import json
from pathlib import Path

REVIEW = {
    'dp_02_assign.png':        {'true_screen': 'assign',   'note': '画面是「委托」页（专属材料/经验材料/合成材料/进行中的委托/委托奖励已满）'},
    'frame_45_map_tab2.png':   {'true_screen': 'assign',   'note': '画面是「委托」页，与 dp_02_assign 同界面'},
    'frame_46_map_tab3.png':   {'true_screen': 'assign',   'note': '画面是「委托」页（材料列表已滚动）'},
    'frame_47_map_zoom.png':   {'true_screen': 'assign',   'note': '画面是「委托」页（材料列表已滚动）'},
    'frame_12_world_initial.png': {'true_screen': 'unknown', 'note': '画面是桌面上的编辑器窗口截图，根本不是游戏画面；判 unknown 是正确行为（未知界面拒识）'},
    'frame_34_after_elevated_f.png': {'true_screen': 'login', 'note': '画面是活动登录页（乐园漫记/差分宇宙/开始游戏），属于登录界面族；弱标签 login 判对，模型判 world 是真错'},
    'm2_01_confirm.png':       {'true_screen': 'popup',    'note': '画面是「确定要删除邮件吗？」确认弹窗（提示/取消/确认），是覆盖层不是 mail 列表页'},
}

audit = json.loads(Path('data/reports/round30/label_audit.json').read_text(encoding='utf-8'))

for row in audit['rows']:
    rv = REVIEW.get(row['frame'])
    row['manual_review'] = rv
    row['label_is_wrong'] = bool(rv and rv['true_screen'] != row['label'])
    row['still_wrong_after_relabel'] = bool(rv and row['predicted'] != rv['true_screen'])

label_errors = [r for r in audit['rows'] if r['label_is_wrong']]
still_wrong = [r for r in audit['rows'] if r['still_wrong_after_relabel']]
fixed_by_relabel = [r for r in audit['rows'] if r['label_is_wrong'] and not r['still_wrong_after_relabel']]

audit['manual_review_nature'] = 'observed（本人逐帧目视复核，截图路径见 rows[].frame）'
audit['manual_review_summary'] = {
    'reviewed': len(audit['rows']),
    'label_wrong': len(label_errors),
    'still_wrong_after_relabel': len(still_wrong),
    'correct_only_because_label_was_wrong': [r['frame'] for r in fixed_by_relabel],
}
audit['top1_after_manual_relabel'] = round((audit['correct'] + len(fixed_by_relabel)) / audit['samples'], 6)
audit['true_model_errors'] = {
    'frames': audit['samples'],
    'correct': audit['correct'] + len(fixed_by_relabel),
    'rate': round((audit['correct'] + len(fixed_by_relabel)) / audit['samples'], 6),
    'error_frames': [r['frame'] for r in still_wrong],
    'note': '人工复核后仍判错的帧数 %d' % len(still_wrong),
}
Path('data/reports/round30/label_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
print('label_wrong:', len(label_errors), [r['frame'] for r in label_errors])
print('still wrong after relabel:', len(still_wrong), [r['frame'] for r in still_wrong])
print('fixed by relabel:', len(fixed_by_relabel), [r['frame'] for r in fixed_by_relabel])
print('top1 as labeled   :', audit['top1_as_labeled'])
print('top1 after relabel:', audit['top1_after_manual_relabel'])