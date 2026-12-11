from pathlib import Path
p = Path(r'D:/xiix/PROJECT_STATE.md')
b = p.read_bytes()
crlf = b.count(b'\r\n')
lf = b.count(b'\n')
print('CRLF', crlf, 'LF', lf, 'lone', lf-crlf)
print('size', len(b))
head = b[:120].decode('utf-8', 'replace')
print('head repr:', repr(head[:100]))
