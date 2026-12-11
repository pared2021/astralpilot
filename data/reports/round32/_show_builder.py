from pathlib import Path
s = Path('scripts/build_screen_graph.py').read_text(encoding='utf-8').splitlines()
for k in range(336, 400):
    print('%d: %s' % (k+1, s[k]))