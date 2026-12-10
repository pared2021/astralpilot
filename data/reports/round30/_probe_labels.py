import json
from pathlib import Path
man = json.loads(Path('data/reports/round17/manifest_weak_186.json').read_text(encoding='utf-8'))
targets = {'dp_02_assign.png','frame_45_map_tab2.png','frame_46_map_tab3.png','frame_47_map_zoom.png','frame_12_world_initial.png','frame_34_after_elevated_f.png','m2_01_confirm.png'}
for f in man['frames']:
    if Path(f['path']).name in targets:
        print(f['label'], '|', Path(f['path']).name, '|', json.dumps(f['label_evidence'], ensure_ascii=False))