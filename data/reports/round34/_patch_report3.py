from pathlib import Path
p = Path(r'D:/xiix/data/reports/round34/report.md')
t = p.read_text(encoding='utf-8')

old = '''- 快路径 206 帧：163/206 (0.791262) -> 163/206 (0.791262)；15 帧变化，其中 **4 帧原本
  known=true 的误接纳**（se_03 / si_03 / so_03 / frame_34）现为拒识，另 11 帧理由由 world 变 unknown。'''
new = '''- 快路径 206 帧：163/206 (0.791262) -> 163/206 (0.791262)；**16 帧变化**，其中 **4 帧原本
  known=true 的误接纳**（se_03 / si_03 / so_03 / frame_34）现为拒识，另 12 帧理由由 world 变 unknown。
  （16 是修正后的数字：独立复核发现第一版比对脚本按 basename 建字典，而语料里 frame.png 重名 4 次，
  字典覆盖导致漏计 1 帧；已改为按完整 path/name + 下标对齐并显式报告重名数。）'''
assert t.count(old) == 1, t.count(old)
t = t.replace(old, new)

marker = '【步骤3：结果自评】'
ins = '''【独立复核与修正（round34 的关键过程）】

独立 verifier 子代理（未参与实现）复核 7 条主张，**判定 FAIL**：C1 被证伪。

- 证伪内容：为修语义回归加的「否决优先」判据 `any(b.veto)` 把「必需锚点缺失」也当成外部证据；
  而真实 screens.yaml 里有 8 个界面带 required_anchors，**几乎每帧都产生该否决** ->
  零证据闸门在真实图上永不触发，目标帧仍被接受为 world/known=true/conf 0.826。
- 为什么会漏：全量回归 2060 条全绿，因为第一版守卫测试用**自造 3 节点图**（无 required_anchors），
  结构上产生不了「必需锚点缺失」，于是闸门必触发、测试必过 —— 守卫测不到真实失效。
- 修正：`ScoreBreakdown` 新增 `exclusion_veto` 字段，区分**排斥证据否决**（排斥词/排斥锚点/OCR 排斥组）
  与**结构性否决**（必需锚点缺失）；闸门只认 `exclusion_veto`。
- 守卫加固：`tests/test_nn_only_rejection.py` 改用**真实** `assets/screens/screens.yaml`，
  并新增一条「结构性否决不得当成外部证据」的回归。
- 复核同时纠正：快路径变化帧数 15 -> 16；证据哈希清单路径前缀不一致与过期；
  硬检查器未实现自己声明的 R3（legacy_reason 必填）；仓库根目录被检查器输出污染。
- 修正后用**当前出货代码**重跑：206 帧 OCR 路径与快路径结果与上述数字**完全一致**
  （199/206 不变、仅 1 帧变化；快路径 163/206 不变、16 帧变化、4 帧 known=true->false、新增错误 0）。

'''
assert t.count(marker) == 1
t = t.replace(marker, ins + marker)
p.write_text(t, encoding='utf-8')
print('report updated with independent review + corrected numbers')
