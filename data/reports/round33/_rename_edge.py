from pathlib import Path

Q = chr(34)
edits = [
    ('scripts/build_screen_graph.py',
     '                ' + Q + 'click_btn_cancel_real' + Q + ': {',
     '                ' + Q + 'close_btn_cancel_real' + Q + ': {'),
    ('assets/screens/screens.yaml',
     '      click_btn_cancel_real:',
     '      close_btn_cancel_real:'),
]
for rel, old, new in edits:
    p = Path(rel)
    s = p.read_text(encoding='utf-8')
    n = s.count(old)
    print(rel, 'occurrences:', n)
    assert n == 1, (rel, n)
    p.write_text(s.replace(old, new), encoding='utf-8')
    print('  renamed ->', new.strip())

import yaml
d = yaml.safe_load(Path('assets/screens/screens.yaml').read_text(encoding='utf-8'))['screens']
print('confirm_dialog edges:', list(d['confirm_dialog']['edges']))
