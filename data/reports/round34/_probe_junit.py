import xml.etree.ElementTree as ET
from pathlib import Path
p = Path(r'D:/xiix/data/reports/round34/full_regression.junit.xml')
root = ET.parse(p).getroot()
def collect(node):
    total = int(node.get('tests') or 0); fails = int(node.get('failures') or 0)
    errs = int(node.get('errors') or 0); skip = int(node.get('skipped') or 0)
    for child in node:
        ct, cf, ce, cs = collect(child)
        total += ct; fails += cf; errs += ce; skip += cs
    return total, fails, errs, skip
total, fails, errs, skip = collect(root)
print('tests', total, 'passed', total-fails-errs-skip, 'skipped', skip, 'failed', fails, 'errors', errs)
