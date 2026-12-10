import cv2, json
from pathlib import Path
base = Path(r'data/reports/objective_rounds/objective_011_final_handoff/live_session')
names = ['se_02','se_03','se_04','se_05','se_tmp','event_00','current_state2','current_state_probe','si_03','so_03','so_tmp']
for n in names:
    p = base / (n + '.png')
    im = cv2.imread(str(p))
    if im is None:
        print(n, 'MISSING'); continue
    print(n, im.shape, p.stat().st_size)

import yaml
idx = yaml.safe_load(Path('assets/templates/real/index.yaml').read_text(encoding='utf-8'))
for t in idx['templates']:
    if 'travel_stories' in t['template_id']:
        print(json.dumps(t, ensure_ascii=False))