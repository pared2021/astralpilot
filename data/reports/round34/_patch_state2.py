from pathlib import Path
p = Path(r'D:/xiix/PROJECT_STATE.md')
b = p.read_bytes()
text = b.decode('utf-8')
old = "  - 全量回归：**2060 条 / 2052 通过 / 8 跳过 / 0 失败 / 0 错误 / 退出码 0**（round33 的 2042 + 本轮新增 18 条）。\r\n"
new = ("  - 全量回归（修正后出货代码重跑）：**2057 条 / 2049 通过 / 8 跳过 / 0 失败 / 0 错误 / 退出码 0**\r\n"
       "    （round33 的 2042 + 本轮净增 15 条）。\r\n"
       "  - **独立复核证伪过一次**：为修语义回归加的\u201c否决优先\u201d判据 any(b.veto) 把\u201c必需锚点缺失\u201d（结构性否决）也当外部证据，\r\n"
       "    而真实 screens.yaml 有 8 个界面带 required_anchors、几乎每帧都产生它 -> 零证据闸门在真实图上永不触发。\r\n"
       "    修正：ScoreBreakdown 新增 exclusion_veto 区分\u201c排斥证据否决\u201d与\u201c结构性否决\u201d；守卫测试改用真实界面图（第一版用自造图，\r\n"
       "    结构上测不到该失效，所以 2060 条全绿与\u201c真实行为已坏\u201d能并存）。修正后用出货代码重跑，两条路径数字与存档完全一致。\r\n")
assert text.count(old) == 1, text.count(old)
text = text.replace(old, new)
out = text.encode('utf-8')
assert out.count(b'\r\n') == out.count(b'\n')
p.write_bytes(out)
print('PROJECT_STATE updated; CRLF', out.count(b'\r\n'))
