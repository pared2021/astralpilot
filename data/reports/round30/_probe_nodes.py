import yaml, json
from pathlib import Path
s = yaml.safe_load(Path('assets/screens/screens.yaml').read_text(encoding='utf-8'))['screens']
for sid, n in s.items():
    print(sid, '| needs_ocr', n.get('needs_ocr'), '| regions', n.get('ocr_regions'), '| keywords', (n.get('keywords') or [])[:6], '| semgroups', (n.get('ocr_semantic_groups') or [])[:3])