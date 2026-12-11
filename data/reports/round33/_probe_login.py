import json
from pathlib import Path

d = json.loads(Path('data/reports/round32/eval_weak_206_after_confirm.json').read_text(encoding='utf-8'))
for f in d['frames']:
    if Path(f['path']).name == 'frame_34_after_elevated_f.png':
        print('label      :', f['label'])
        print('screen_id  :', f['screen_id'])
        print('confidence :', f['confidence'])
        print('reason     :', f['reason'])
        print('sources    :', json.dumps(f['sources'], ensure_ascii=False))
        print('templates  :', f.get('templates'))
        print('candidates :', f['candidates'][:6])
        print()
        print('OCR texts in eval record:')
        for t in f.get('ocr', [])[:30]:
            print('   ', t)
