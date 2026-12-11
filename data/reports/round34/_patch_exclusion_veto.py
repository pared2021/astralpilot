from pathlib import Path
p = Path(r'D:/xiix/astralpilot/cognition/state.py')
raw = p.read_bytes()
text = raw.decode('utf-8')
pairs = [
  ('                    b.veto = True\r\n                    b.evidence.append(f"veto:排斥词{hit_ex}")',
   '                    b.veto = True\r\n                    b.exclusion_veto = True\r\n                    b.evidence.append(f"veto:排斥词{hit_ex}")'),
  ('                    b.veto = True\r\n                    b.evidence.append(f"veto:排斥锚点{[x.split(\'/\')[-1] for x in hit_xt]}")',
   '                    b.veto = True\r\n                    b.exclusion_veto = True\r\n                    b.evidence.append(f"veto:排斥锚点{[x.split(\'/\')[-1] for x in hit_xt]}")'),
  ('                        b.veto = True\r\n                        b.evidence.append(f"veto:OCR排斥组{group}")',
   '                        b.veto = True\r\n                        b.exclusion_veto = True\r\n                        b.evidence.append(f"veto:OCR排斥组{group}")'),
]
for old, new in pairs:
    assert text.count(old) == 1, (text.count(old), old[:70])
    text = text.replace(old, new)
out = text.encode('utf-8')
assert out.count(b'\r\n') == out.count(b'\n'), 'mixed endings'
p.write_bytes(out)
print('marked 3 sites; CRLF', out.count(b'\r\n'))
