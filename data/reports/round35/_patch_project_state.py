#!/usr/bin/env python3
"""在 PROJECT_STATE.md 顶部插入 round35 段落（保持 CRLF，不动历史段落）。

注意：段落里的 Markdown 反引号用 @@ 占位，运行时再换成真正的反引号
（避免写文件的通道里出现转义事故）。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"D:\xiix")
TARGET = ROOT / "PROJECT_STATE.md"

SECTION = """## 2026-12-11 round35 状态（最新）

- 本轮：**G38 已知判定与对外报告置信同口径 + G39 人工复核口径落地**。状态文件：@@data/reports/round35/round35_state.json@@；六节报告：@@data/reports/round35/report.md@@。
- **根因（两层口径不一致）**：融合层的拒识闸门量的是**原始加权总分** best.total，而对外报告的
  confidence 是**扣掉区分度之后**的值。两个候选打平时 margin=0，conf 塌到 0.72*total，于是出现
  「过了总分闸门、但置信低于阈值」的矛盾判定。实测真实帧 @@m2_01_confirm.png@@（删除邮件二次确认框，
  背景被游戏自带模糊）被判成 @@phone_menu / known=true / 置信 0.3356 < 阈值 0.45@@。
  GUI 的识别检查闸门本来就要求 confidence ≥ 阈值（该帧会判不通过），融合层却宣称「已知」——
  两层各判各的，而且引擎会拿这张 0.34 置信的猜测继续规划动作。
- **怎么改**：①@@FusionConfig.min_known_confidence@@（默认与 unknown_threshold 同值 0.45），
  闸门改到**最终置信**上（强证据豁免）；②@@perception.fusion.min_known_confidence@@ 进配置，
  @@bootstrap.py@@/@@gui/workers.py@@ 接线，GUI 识别检查改读同一个键；
  ③理由必须写进 @@best.evidence@@（@@estimate()@@ 收尾会用它覆盖 @@est.reason@@，本轮实测踩到）。
- **实测**：目标帧 @@phone_menu/known=true/0.3356@@ -> **@@unknown/known=false/0.3356@@**，
  @@primary@@ 仍是 @@confirm_dialog@@（护栏不受影响），理由 @@置信不足(0.336<0.45):候选打平/证据弱@@；
  206 帧 OCR 路径弱标签 **199/206 = 0.966019 不变**（逐帧只 1 帧变化、新增错误 0）；
  快路径**逐帧零变化** 163/206；**known=true 且置信 < 0.45 的帧归零**；
  双口径计分（新增 @@scripts/score_reviewed_labels.py@@）：弱标签·底层 0.966019 / 人工复核·底层 **1.000000**
  （改前 205/206）；合成四类任务链 **4/4**（unmet=0，写在 round35 目录，未改 round09 继承文件）。
- **负对照（关键）**：合成链 chest 阶段出现过一次 GameStuckError，**没有靠猜下结论**——
  跑闸门 A/B（开 0.45 / 关 0.0）：两次都是 287 步、奖励 251.52、都出现同样一次卡死并自恢复
  -> 与本轮改动**无关**，是合成环境既有行为。
- **G39（供阈值冻结决策）**：7 帧分歧逐帧目视复核后落成机器可读真值
  （@@data/reports/round35/reviewed_label_corrections.json@@）：4 帧其实是委托页、
  1 帧是**错窗采集**（画面是 IDE/助手窗口）、1 帧是差分宇宙模式选择页（域外）、
  1 帧是删除确认弹窗（背景模糊，底层不可知）。**评测集 manifest 标签零改动**（复核真值是叠加层）。
- **已知限制**：人工复核只逐帧复核了 7 帧分歧，其余 199 帧按「模型与弱标签一致」处理；
  206 帧与模板同属一个采集会话，不是跨会话泛化证据；域外真实帧只有 2 帧，拒识率 ≥ 99% 仍不可支撑；
  背景不可读且有确认框的状态现在会停下来问人（更保守，不再自动点「取消」）；
  账本 objective_001~004 的 34 条历史 gap 仍未清零；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub，未改评测集标签；改动方向是**弱证据更保守**。
- 下一轮候选：**G36** objective_001~004 历史 gap 清零（按 round34 同法物化不可变快照、哈希不变）/
  **G38b** 剔除错窗采集帧（需保留复核记录）/ **F** 跨会话真实素材采集（需用户配合）/ **E** 授权执行端到端。

"""

SECTION = SECTION.replace("@@", chr(96))

data = TARGET.read_bytes()
anchor = "## 2026-12-14 round34 状态（最新）".encode("utf-8")
if data.count(anchor) != 1:
    raise SystemExit(f"anchor count={data.count(anchor)}")
section = SECTION.replace("\n", "\r\n").encode("utf-8")
data = data.replace(anchor, section + anchor)
TARGET.write_bytes(data)
after = TARGET.read_bytes()
print("crlf", after.count(b"\r\n"), "lf", after.count(b"\n"), "only_lf", after.count(b"\n") - after.count(b"\r\n"))
