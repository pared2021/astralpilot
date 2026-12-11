import json, yaml
from pathlib import Path

s = yaml.safe_load(Path('assets/screens/screens.yaml').read_text(encoding='utf-8'))['screens']
node = s['login']
print('login required_anchors :', node.get('required_anchors'))
print('login exclude_keywords  :', node.get('exclude_keywords'))
print('login exclude_templates:', node.get('exclude_templates'))
print('login overlay          :', node.get('overlay'))
print('login ocr_regions      :', node.get('ocr_regions'))
print()
print('融合里的否决逻辑: if anchors and not required_ok and not b.ocr_semantic -> veto')
print()
d = json.loads(Path('data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
for f in d['frames']:
    if Path(f['path']).name == 'frame_34_after_elevated_f.png':
        texts = [t['text'] for t in f.get('ocr', [])]
        print('本帧关键文本存在性:')
        for probe in ['星穹铁道', '登录', '开始游戏', '乐园漫记', '差分宇宙', '更新内容']:
            print('   ' + probe + ':', probe in texts)
