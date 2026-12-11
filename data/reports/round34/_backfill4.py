import json
from pathlib import Path
ROOT = Path(r'D:/xiix')
sp = ROOT/'data/reports/round34/round34_state.json'
st = json.loads(sp.read_text(encoding='utf-8'))
rec = st['measured_results']['recognition']
rec['fast_path_changed'] = 16
rec['fast_path_changed_note'] = '独立复核修正：旧比对脚本按 basename 建字典，frame.png 在 206 帧里重名 4 次被覆盖漏计 1 帧；改为完整 path/name + 下标对齐后为 16'
rec['false_accepts_removed'] = '快路径 4 帧 known=true 的误接纳（se_03 / si_03 / so_03 / frame_34）现为拒识；另 12 帧判定文案由 world 变 unknown'
rec['fast_path_dupe_names'] = {'frame.png': 4}
rec['comparison_method'] = '按完整 path/name + 下标对齐，并显式统计重名数（basename 建字典会漏计）'
sp.write_text(json.dumps(st, ensure_ascii=False, indent=2)+chr(10), encoding='utf-8')
print('state fast-path numbers corrected')
