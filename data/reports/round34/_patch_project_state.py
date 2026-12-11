from pathlib import Path
p = Path(r'D:/xiix/PROJECT_STATE.md')
b = p.read_bytes()
assert b.count(b'\r\n') == b.count(b'\n'), 'mixed line endings'
text = b.decode('utf-8')
anchor = '## 2026-12-13 round33 状态（最新）'
assert text.count(anchor) == 1
new_block = (
'## 2026-12-14 round34 状态（最新）\r\n'
'\r\n'
'- 本轮：**G33 未知场景拒识加固 + G34 账本证据绑定根因修复**（同一根因第二次出现 -> 封硬检查）。'
'  状态文件：`data/reports/round34/round34_state.json`；六节报告：`data/reports/round34/report.md`。\r\n'
'- **根因（两处「看起来在把关、实际没关」）**：\r\n'
'  1. 融合层 `state.py` 的 `nn_only_threshold` 闸门写在 `best.total <= 0` 分支里，而 NN 加权（1.15*p）'
'     必然把 total 抬过 `unknown_threshold`（0.45）-> **那道闸门数学上不可达**。实测：差分宇宙/乐园漫记模式选择页'
'     （模板 0 命中、OCR 语义 0 命中）被 NN 以 p=0.852 认成 **world**（known=true，置信 0.826）——'
'     这是一起**未知场景的误接纳**，直接违反硬线「未知场景必须判 unknown、拒识 >= 99%」。\r\n'
'  2. 轮次账本把**可变活文件** `scripts/capture_real_frame.py` 登记成不可变工件 -> round11/round12 合法修改它后'
'     必然哈希失配。**证据没坏，是绑错了东西**。\r\n'
'- **怎么改**：\r\n'
'  1. 融合层新增 `FusionConfig.reject_nn_only`（默认 True）：闸门提到真正生效的位置，按「整张界面图里有没有'
'     任何**未被排斥证据否决**的模板/OCR 证据」判定，没有就拒识（unknown / known=false / 置信 0）。'
'     排斥证据优先（避免抢走既有「被排斥证据否决」语义）。\r\n'
'  2. 账本侧改**绑定**而不是改**哈希**：objective_041 的字节从 git `774383b81b4e` 精确恢复成不可变快照'
'     （SHA-256 与登记值逐位一致），账本改引用快照、**登记哈希一字未改**；objective_034 的两处字节经'
'     round36 独立可恢复性判定确认不可恢复（git 全库 1680 blob x 8 变体 + 工作区 60313 文件 x 3 变体 + '
'     剥水印 16 变体 + NFC/NFKC 全未命中），按新增的 `legacy_unrecoverable` 策略降级为 gap，附逐路径证据。\r\n'
'  3. 封硬检查：`scripts/check_ledger_evidence_binding.py`（入库）+ `.qoder/skills/ledger-evidence-binding/SKILL.md`。\r\n'
'- **实测**：\r\n'
'  - 目标帧：world(known=true, conf 0.826) -> **unknown(known=false, conf 0.0)**，理由 `nn:0.852; 零外部证据(无模板/OCR命中):NN独断不采信->拒识`。\r\n'
'  - 206 帧 OCR 路径：199/206 (0.966019) -> 199/206 (0.966019)，**逐帧只有 1 帧判定变化，新增错误 0、修复错误 0**。\r\n'
'  - 快路径 206 帧：163/206 (0.791262) -> 163/206 (0.791262)；15 帧变化，其中 **4 帧原本 known=true 的误接纳**'
'    （se_03 / si_03 / so_03 / frame_34）现为拒识。\r\n'
'  - 轮次账本审计：failed(36/4/2, 3 errors) -> **partial(37/5/0, 0 errors)**；退出码仍 1（契约要求 status=passed）。\r\n'
'  - 硬检查：passed=true、live_source_drift=0、violations=0、unrecoverable_downgraded=2；**三路负对照成立**'
'    （活文件漂移 -> exit=1 抓到；无证据失配 -> exit=1 抓到；合法降级 -> exit=0 未误报）。\r\n'
'  - 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。\r\n'
'  - 全量回归：**2060 条 / 2052 通过 / 8 跳过 / 0 失败 / 0 错误 / 退出码 0**（round33 的 2042 + 本轮新增 18 条）。\r\n'
'- **口径提醒**：弱标签口径下 frame_34 仍算错（弱标签写的是 `login`）。该帧与 12 帧真实登录语料 OCR 词表**零交集**，'
'  实为差分宇宙/乐园漫记模式选择页 —— 属**域外场景**，正确行为就是拒识。round32 记的「真模型错 1 帧」现在从'
'  「自信认成 world」变成「正确拒识 unknown」。**弱标签 vs 人工复核口径的冻结仍待用户确认**。\r\n'
'- 已知限制：零证据闸门按「整张界面图是否有任何未被否决的模板/OCR 证据」判定（OCR 排斥组命中的帧仍走排斥分支）；'
'  拒识置信度给 0（证据不足所以拒识，不是「有把握地拒识」）；账本退出码仍为 1（objective_001~004 的历史 gap'
'  需要各自物化不可变快照才能清零）；206 帧与模板同属一个采集会话，不算跨会话泛化证据。\r\n'
'- 安全：只读 + 改识别判定与证据绑定，**未连游戏、未发送任何输入、未改评测集标签、未放宽任何授权门禁**；'
'  改动方向都是「更保守地拒识」与「证据绑定更严」。本轮未推 GitHub（推送属外部可见动作，待用户确认）。\r\n'
'- 下一轮候选：**G35** 差分宇宙模式页是否入界面图（11 个全语料唯一词，需更多真实帧） / **G36** objective_001~004 '
'  历史 gap 清零（同样物化不可变快照） / **F** 跨会话真实素材采集（需用户配合） / **G25** 拒绝历史环形上限。\r\n'
'\r\n'
)
text = text.replace(anchor, new_block + anchor, 1)
out = text.encode('utf-8')
assert out.count(b'\r\n') == out.count(b'\n'), 'mixed line endings after insert'
p.write_bytes(out)
print('PROJECT_STATE.md updated; CRLF', out.count(b'\r\n'), 'bytes', len(out))
