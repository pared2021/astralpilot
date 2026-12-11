from pathlib import Path

p = Path('assets/screens/screens.yaml')
raw = p.read_bytes()
crlf = raw.count(b'\r\n') > 0
text = raw.decode('utf-8')
lines = text.splitlines()

# 找到 task_menu 节点的起始行，在它前面插入 confirm_dialog 节点
idx = next(i for i, l in enumerate(lines) if l == '  task_menu:')
print('task_menu at line', idx + 1)

Q = chr(34)
block = [
    '  confirm_dialog:',
    '    cn_name: 二次确认框',
    '    anchors:',
    '      real/confirm_dialog/title_real: 1.0',
    '      real/confirm_dialog/btn_cancel_real: 1.0',
    '    keywords:',
    '    - 提示',
    '    - 确定要删除',
    '    - 确认',
    '    - 取消',
    '    ocr_scoped_groups:',
    '    - - 取消',
    '      - 确认',
    '    min_anchors: 1',
    '    overlay: true',
    '    dismiss: true',
    '    actionable: true',
    '    tags:',
    '    - confirm_dialog',
    '    edges:',
    '      click_btn_cancel_real:',
    '        target: mail',
    '        kind: click_template',
    '        template_id: real/confirm_dialog/btn_cancel_real',
    '        cost: 0.4',
    '    ocr_regions:',
    '    - - 700',
    '      - 630',
    '      - 560',
    '      - 90',
    '    needs_ocr: true',
    '    meta:',
    '      real_only: true',
    '      capture_only: true',
    '      entry_verified: false',
    '    exclude_templates: []',
]

new_lines = lines[:idx] + block + lines[idx:]
out = '\r\n'.join(new_lines) + '\r\n' if crlf else '\n'.join(new_lines) + '\n'
p.write_bytes(out.encode('utf-8'))

import yaml
chk = yaml.safe_load(p.read_text(encoding='utf-8'))['screens']
print('nodes now:', len(chk))
print('confirm_dialog present:', 'confirm_dialog' in chk)
print('scoped:', chk['confirm_dialog']['ocr_scoped_groups'])
print('travel_stories scoped kept:', chk['travel_stories']['ocr_scoped_groups'])
print('assign scoped kept:', chk['assign'].get('ocr_scoped_groups'))
d = p.read_bytes()
print('CRLF preserved:', d.count(13) == d.count(10), d.count(10))