from pathlib import Path
p = Path('PROJECT_STATE.md')
d = p.read_bytes()
print('bytes', len(d))
print('LF count', d.count(b'\n'), 'CRLF count', d.count(b'\r\n'))
print('has BOM', d[:3] == b'\xef\xbb\xbf')
try:
    t = d.decode('utf-8')
    print('utf-8 OK, chars', len(t))
except Exception as e:
    print('utf-8 FAIL', e)
    t = d.decode('utf-8', errors='replace')
lines = t.splitlines()
print('total lines', len(lines))
print('first 6 lines:')
for i, l in enumerate(lines[:6], 1):
    print(' ', i, repr(l[:90]))
print('last 3 lines:')
for i, l in enumerate(lines[-3:], len(lines)-2):
    print(' ', i, repr(l[:90]))