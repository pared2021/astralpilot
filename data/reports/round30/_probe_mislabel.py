import json
from pathlib import Path
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
corpus = json.loads(Path('data/reports/round17/corpus_titles.json').read_text(encoding='utf-8'))
by_sha = {r['sha256']: r for r in corpus}
names = ['dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png',
         'frame_12_world_initial.png','frame_34_after_elevated_f.png','m2_01_confirm.png']
for f in man['frames']:
    n = Path(f['path']).name
    if n not in names: continue
    r = by_sha.get(f['sha256'])
    ts = sorted({t['text'] for t in (r['texts'] if r else [])})
    print('==', f['label'], n, '(weak evidence', f['label_evidence']['keyword_hits'], ')')
    print('   top OCR texts:', ts[:14])