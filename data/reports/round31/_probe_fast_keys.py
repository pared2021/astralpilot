import json
from pathlib import Path
TRUE = {
    'dp_02_assign.png': 'assign',
    'frame_45_map_tab2.png': 'assign',
    'frame_46_map_tab3.png': 'assign',
    'frame_47_map_zoom.png': 'assign',
    'frame_12_world_initial.png': 'unknown',
    'frame_34_after_elevated_f.png': 'login',
    'm2_01_confirm.png': 'popup',
}
d = json.loads(Path('data/reports/round31/_probe_weak_fast_path_r31.json').read_text(encoding='utf-8'))
fr = d['frames']
print('frame record keys:', list(fr[0].keys()))
print('sample:', json.dumps(fr[0], ensure_ascii=False)[:300])