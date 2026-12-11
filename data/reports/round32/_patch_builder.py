from pathlib import Path

p = Path('scripts/build_screen_graph.py')
s = p.read_text(encoding='utf-8')

anchor = '        ' + chr(34) + 'task_menu' + chr(34) + ': {'
print('anchor count:', s.count(anchor))
assert s.count(anchor) == 1

Q = chr(34)
block_lines = [
    '        # 二次确认框（硬线相关）：画面上同时有「确认」与「取消」两个按钮时，',
    '        # 它是**不可逆操作**的最后一道关（例：删除邮件确认框）。',
    '        # 识别成独立界面，任务层才能明确地「点取消」而不是误点确认。',
    '        ' + Q + 'confirm_dialog' + Q + ': {',
    '            ' + Q + 'cn_name' + Q + ': ' + Q + '二次确认框' + Q + ',',
    '            ' + Q + 'anchors' + Q + ': {',
    '                ' + Q + 'real/confirm_dialog/title_real' + Q + ': 1.0,',
    '                ' + Q + 'real/confirm_dialog/btn_cancel_real' + Q + ': 1.0,',
    '            },',
    '            ' + Q + 'keywords' + Q + ': [' + Q + '提示' + Q + ', ' + Q + '确定要删除' + Q + ', ' + Q + '确认' + Q + ', ' + Q + '取消' + Q + '],',
    '            # 位置受限：取消/确认两个键都必须落在弹窗按钮区。',
    '            ' + Q + 'ocr_scoped_groups' + Q + ': [[' + Q + '取消' + Q + ', ' + Q + '确认' + Q + ']],',
    '            ' + Q + 'min_anchors' + Q + ': 1,',
    '            ' + Q + 'overlay' + Q + ': True,',
    '            ' + Q + 'dismiss' + Q + ': True,',
    '            ' + Q + 'actionable' + Q + ': True,',
    '            ' + Q + 'tags' + Q + ': [' + Q + 'confirm_dialog' + Q + '],',
    '            ' + Q + 'edges' + Q + ': {',
    '                ' + Q + 'click_btn_cancel_real' + Q + ': {',
    '                    ' + Q + 'target' + Q + ': ' + Q + 'mail' + Q + ',',
    '                    ' + Q + 'kind' + Q + ': ' + Q + 'click_template' + Q + ',',
    '                    ' + Q + 'template_id' + Q + ': ' + Q + 'real/confirm_dialog/btn_cancel_real' + Q + ',',
    '                    ' + Q + 'cost' + Q + ': 0.4,',
    '                },',
    '            },',
    '            ' + Q + 'ocr_regions' + Q + ': [[700, 630, 560, 90]],',
    '            ' + Q + 'needs_ocr' + Q + ': True,',
    '            ' + Q + 'meta' + Q + ': {' + Q + 'real_only' + Q + ': True, ' + Q + 'capture_only' + Q + ': True, ' + Q + 'entry_verified' + Q + ': False},',
    '            ' + Q + 'exclude_templates' + Q + ': [],',
    '        },',
]
block = '\n'.join(block_lines) + '\n'
s = s.replace(anchor, block + anchor)
p.write_text(s, encoding='utf-8')
import ast
ast.parse(p.read_text(encoding='utf-8'))
print('patched + syntax OK')