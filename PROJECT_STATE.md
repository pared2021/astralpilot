# AstralPilot / Marvis 当前执行状态


## 2026-12-11 round35 状态（最新）

- 本轮：**G38 已知判定与对外报告置信同口径 + G39 人工复核口径落地**。状态文件：`data/reports/round35/round35_state.json`；六节报告：`data/reports/round35/report.md`。
- **根因（两层口径不一致）**：融合层的拒识闸门量的是**原始加权总分** best.total，而对外报告的
  confidence 是**扣掉区分度之后**的值。两个候选打平时 margin=0，conf 塌到 0.72*total，于是出现
  「过了总分闸门、但置信低于阈值」的矛盾判定。实测真实帧 `m2_01_confirm.png`（删除邮件二次确认框，
  背景被游戏自带模糊）被判成 `phone_menu / known=true / 置信 0.3356 < 阈值 0.45`。
  GUI 的识别检查闸门本来就要求 confidence ≥ 阈值（该帧会判不通过），融合层却宣称「已知」——
  两层各判各的，而且引擎会拿这张 0.34 置信的猜测继续规划动作。
- **怎么改**：①`FusionConfig.min_known_confidence`（默认与 unknown_threshold 同值 0.45），
  闸门改到**最终置信**上（强证据豁免）；②`perception.fusion.min_known_confidence` 进配置，
  `bootstrap.py`/`gui/workers.py` 接线，GUI 识别检查改读同一个键；
  ③理由必须写进 `best.evidence`（`estimate()` 收尾会用它覆盖 `est.reason`，本轮实测踩到）。
- **实测**：目标帧 `phone_menu/known=true/0.3356` -> **`unknown/known=false/0.3356`**，
  `primary` 仍是 `confirm_dialog`（护栏不受影响），理由 `置信不足(0.336<0.45):候选打平/证据弱`；
  206 帧 OCR 路径弱标签 **199/206 = 0.966019 不变**（逐帧只 1 帧变化、新增错误 0）；
  快路径**逐帧零变化** 163/206；**known=true 且置信 < 0.45 的帧归零**；
  双口径计分（新增 `scripts/score_reviewed_labels.py`）：弱标签·底层 0.966019 / 人工复核·底层 **1.000000**
  （改前 205/206）；合成四类任务链 **4/4**（unmet=0，写在 round35 目录，未改 round09 继承文件）。
- **负对照（关键）**：合成链 chest 阶段出现过一次 GameStuckError，**没有靠猜下结论**——
  跑闸门 A/B（开 0.45 / 关 0.0）：两次都是 287 步、奖励 251.52、都出现同样一次卡死并自恢复
  -> 与本轮改动**无关**，是合成环境既有行为。
- **G39（供阈值冻结决策）**：7 帧分歧逐帧目视复核后落成机器可读真值
  （`data/reports/round35/reviewed_label_corrections.json`）：4 帧其实是委托页、
  1 帧是**错窗采集**（画面是 IDE/助手窗口）、1 帧是差分宇宙模式选择页（域外）、
  1 帧是删除确认弹窗（背景模糊，底层不可知）。**评测集 manifest 标签零改动**（复核真值是叠加层）。
- **已知限制**：人工复核只逐帧复核了 7 帧分歧，其余 199 帧按「模型与弱标签一致」处理；
  206 帧与模板同属一个采集会话，不是跨会话泛化证据；域外真实帧只有 2 帧，拒识率 ≥ 99% 仍不可支撑；
  背景不可读且有确认框的状态现在会停下来问人（更保守，不再自动点「取消」）；
  账本 objective_001~004 的 34 条历史 gap 仍未清零；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub，未改评测集标签；改动方向是**弱证据更保守**。
- 下一轮候选：**G36** objective_001~004 历史 gap 清零（按 round34 同法物化不可变快照、哈希不变）/
  **G38b** 剔除错窗采集帧（需保留复核记录）/ **F** 跨会话真实素材采集（需用户配合）/ **E** 授权执行端到端。

## 2026-12-14 round34 状态（最新）

- 本轮：**G33 未知场景拒识加固 + G34 账本证据绑定根因修复**（同一根因第二次出现 -> 封硬检查）。  状态文件：`data/reports/round34/round34_state.json`；六节报告：`data/reports/round34/report.md`。
- **根因（两处「看起来在把关、实际没关」）**：
  1. 融合层 `state.py` 的 `nn_only_threshold` 闸门写在 `best.total <= 0` 分支里，而 NN 加权（1.15*p）     必然把 total 抬过 `unknown_threshold`（0.45）-> **那道闸门数学上不可达**。实测：差分宇宙/乐园漫记模式选择页     （模板 0 命中、OCR 语义 0 命中）被 NN 以 p=0.852 认成 **world**（known=true，置信 0.826）——     这是一起**未知场景的误接纳**，直接违反硬线「未知场景必须判 unknown、拒识 >= 99%」。
  2. 轮次账本把**可变活文件** `scripts/capture_real_frame.py` 登记成不可变工件 -> round11/round12 合法修改它后     必然哈希失配。**证据没坏，是绑错了东西**。
- **怎么改**：
  1. 融合层新增 `FusionConfig.reject_nn_only`（默认 True）：闸门提到真正生效的位置，按「整张界面图里有没有     任何**未被排斥证据否决**的模板/OCR 证据」判定，没有就拒识（unknown / known=false / 置信 0）。     排斥证据优先（避免抢走既有「被排斥证据否决」语义）。
  2. 账本侧改**绑定**而不是改**哈希**：objective_041 的字节从 git `774383b81b4e` 精确恢复成不可变快照     （SHA-256 与登记值逐位一致），账本改引用快照、**登记哈希一字未改**；objective_034 的两处字节经     round36 独立可恢复性判定确认不可恢复（git 全库 1680 blob x 8 变体 + 工作区 60313 文件 x 3 变体 +      剥水印 16 变体 + NFC/NFKC 全未命中），按新增的 `legacy_unrecoverable` 策略降级为 gap，附逐路径证据。
  3. 封硬检查：`scripts/check_ledger_evidence_binding.py`（入库）+ `.qoder/skills/ledger-evidence-binding/SKILL.md`。
- **实测**：
  - 目标帧：world(known=true, conf 0.826) -> **unknown(known=false, conf 0.0)**，理由 `nn:0.852; 零外部证据(无模板/OCR命中):NN独断不采信->拒识`。
  - 206 帧 OCR 路径：199/206 (0.966019) -> 199/206 (0.966019)，**逐帧只有 1 帧判定变化，新增错误 0、修复错误 0**。
  - 快路径 206 帧：163/206 (0.791262) -> 163/206 (0.791262)；15 帧变化，其中 **4 帧原本 known=true 的误接纳**    （se_03 / si_03 / so_03 / frame_34）现为拒识。
  - 轮次账本审计：failed(36/4/2, 3 errors) -> **partial(37/5/0, 0 errors)**；退出码仍 1（契约要求 status=passed）。
  - 硬检查：passed=true、live_source_drift=0、violations=0、unrecoverable_downgraded=2；**三路负对照成立**    （活文件漂移 -> exit=1 抓到；无证据失配 -> exit=1 抓到；合法降级 -> exit=0 未误报）。
  - 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。
  - 全量回归（修正后出货代码重跑）：**2057 条 / 2049 通过 / 8 跳过 / 0 失败 / 0 错误 / 退出码 0**
    （round33 的 2042 + 本轮净增 15 条）。
  - **独立复核证伪过一次**：为修语义回归加的“否决优先”判据 any(b.veto) 把“必需锚点缺失”（结构性否决）也当外部证据，
    而真实 screens.yaml 有 8 个界面带 required_anchors、几乎每帧都产生它 -> 零证据闸门在真实图上永不触发。
    修正：ScoreBreakdown 新增 exclusion_veto 区分“排斥证据否决”与“结构性否决”；守卫测试改用真实界面图（第一版用自造图，
    结构上测不到该失效，所以 2060 条全绿与“真实行为已坏”能并存）。修正后用出货代码重跑，两条路径数字与存档完全一致。
- **口径提醒**：弱标签口径下 frame_34 仍算错（弱标签写的是 `login`）。该帧与 12 帧真实登录语料 OCR 词表**零交集**，  实为差分宇宙/乐园漫记模式选择页 —— 属**域外场景**，正确行为就是拒识。round32 记的「真模型错 1 帧」现在从  「自信认成 world」变成「正确拒识 unknown」。**弱标签 vs 人工复核口径的冻结仍待用户确认**。
- 已知限制：零证据闸门按「整张界面图是否有任何未被否决的模板/OCR 证据」判定（OCR 排斥组命中的帧仍走排斥分支）；  拒识置信度给 0（证据不足所以拒识，不是「有把握地拒识」）；账本退出码仍为 1（objective_001~004 的历史 gap  需要各自物化不可变快照才能清零）；206 帧与模板同属一个采集会话，不算跨会话泛化证据。
- 安全：只读 + 改识别判定与证据绑定，**未连游戏、未发送任何输入、未改评测集标签、未放宽任何授权门禁**；  改动方向都是「更保守地拒识」与「证据绑定更严」。本轮未推 GitHub（推送属外部可见动作，待用户确认）。
- 下一轮候选：**G35** 差分宇宙模式页是否入界面图（11 个全语料唯一词，需更多真实帧） / **G36** objective_001~004   历史 gap 清零（同样物化不可变快照） / **F** 跨会话真实素材采集（需用户配合） / **G25** 拒绝历史环形上限。

## 2026-12-13 round33 状态（最新）

- 本轮：**G32 不可逆点击护栏的全路径化**（铁律 5.5：同一根因第二次出现必须封成硬检查）。状态文件：`data/reports/round33/round33_state.json`；六节报告：`data/reports/round33/report.md`。
- **起因（自查翻车）**：round32 的护栏只加在 `find_control`，但同一条硬线还有两条路径能产生点击 —— `advance_dialog`（直接从 OCR 文本构造 click_rect）与 `planner._detect_overlay`（关叠加层时按边名找关闭点）。实测：路径 B 这次恰好点「取消」但那是**布局巧合**；路径 C 退化成**盲点右上角** CLICK(1795,135)。
- **改什么（双层护栏）**：①选择层：新增 `safe_click_target()` 统一入口，`advance_dialog` 与 planner 的叠加层关闭都改走它，确认框里改点「取消」；confirm_dialog 关闭边改名 `close_btn_cancel_real` 让 planner 能命中。②下发层：新增 `Engine._guard_irreversible_click()`，在 `controller.send` **之前**统一检查，点击落在确认框的「确认」按钮上就阻断该次真实输入 —— 这里是**所有点击的汇聚点**，新增任何调用路径都不可能绕过。
- **实测**：真实帧 m2_01_confirm.png 上三条路径**全部点取消**（close_overlay / advance_dialog / planner 关叠加层）；**篡改测试**（确认/取消左右互换）仍点取消 -> 护栏不靠布局巧合；总闸三态：拦确认（改 WAIT + 拒绝计数 +1 + 发 CONTROL_REFUSED 事件）、放过取消、放过普通结算弹窗的确认。
- **负对照**：普通邮件列表页 close_overlay 仍点「全部领取」；真实奖励弹窗帧（dp_04_popup / dr_popup_100 / dv_03_daily_a / hs_03_base）均无「确认+取消」并存 -> 护栏不误伤结算弹窗。
- **静态守卫**：新增 `tests/test_irreversible_click_guard.py` 5 条，把「下发通道被旁路」钉死；既有相关测试 93 条全通过；合成四类任务链 4/4；全量回归见状态文件。
- **识别率不变**：本轮改的是护栏与按钮选择，top-1 口径与 round32 相同（弱标签 0.966 / 人工复核 0.990，快路径 0.791 / 0.820）。
- 已知限制：确认框仍是 overlay 不是 primary；总闸依赖 OCR 读到「确认」「取消」两个按钮文案（不同文案则不触发，属保守方向漏判）；只覆盖删除邮件这一类实例；剩余 1 帧真模型错（活动登录页）未动 —— 根因已查清（活动登录页无标准登录锚点 -> 触发 login 节点「必需锚点缺失」否决，且活动页与标准登录页文案零重叠）；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。本轮改的是**点击下发前的护栏**，属安全加固，未放宽任何门禁。
- 下一轮候选：**G30 登录活动页补锚点**（剩 1 帧真错）/ **G32 确认框作为 primary** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。

## 2026-12-13 round32 状态（最新）

- 本轮：**G31 二次确认框识别 + 「绝不点确认」硬线护栏**。状态文件：`data/reports/round32/round32_state.json`；六节报告：`data/reports/round32/report.md`。
- **改什么**：①界面图新增 `confirm_dialog` 节点（overlay，真实标题/取消键锚点 + 位置受限 OCR 组 `[["取消","确认"]]`）；②任务层 `find_control` 在检测到「同时有确认与取消」时**拒绝点确认**（复用既有拒绝通道计数），`close_overlay` 改点「取消」。
- **为什么（硬线）**：裸跑真实帧 `m2_01_confirm.png`（删除邮件二次确认框）实测：改前 `close_overlay()` 语义定位到 **(1187,671) =「确认」按钮 -> 会确认删除邮件**；改后落到 (770,672) =「取消」。授权门禁管的是「有没有被授权执行」，**管不了「点的是哪个按钮」**，所以护栏必须落在任务层的按钮选择上。
- **判据排他性（实测）**：全语料里「同时出现确认与取消」的帧**只有 1 帧**（就是这一帧）；「有确认、无取消」的帧 **0 帧** -> 负对照成立，普通结算弹窗照常能点确认，护栏未一刀切。
- **识别结果**：该帧 overlay 里出现 `confirm_dialog` (0.85)，改前 overlays 为空；primary 仍是底下界面（确认框是 overlay）。
- **top-1 口径不变**：弱标签 0.966 / 人工复核 0.990（OCR 路径），快路径 0.791 / 0.820 —— **这轮的价值是堵住不可逆误触发，不是刷识别率**。
- **其它**：合成四类任务链 4/4；全量回归见状态文件；新增守卫测试 7 条 + 既有拒绝相关测试 36 条全通过。
- 已知限制：确认框是 overlay 不是 primary（改归属影响面大，留待下一轮）；护栏依赖「同时有两个按钮」，只有确认键的确认框不触发（保守方向的漏判，非误伤）；其它不可逆确认框（消耗体力/购买）未采到真实帧；剩余 1 帧真模型错（活动登录页）未动；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。本轮改的是**任务层按钮选择逻辑**（安全加固），未放宽任何门禁。
- 下一轮候选：**G32 确认框作为 primary** / **G30 登录活动页补锚点** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。

## 2026-12-13 round31 状态（最新）

- 本轮：**G29 委托页(assign)补真实锚点 + 位置受限 OCR 组**。状态文件：`data/reports/round31/round31_state.json`；六节报告：`data/reports/round31/report.md`。
- **改什么**：assign 节点挂上真实标题锚点 `real/assign/title_real`（裁 [100,45,70,42]）+ 位置受限 OCR 语义组 `[["委托"]]`；生成器新增 `OCR_SCOPED_GROUPS` 配置块。
- **为什么**：round30 标签审计查出的**真模型错** —— 206 帧里 4 帧画面确实是委托页，模型却判 main_menu。根因：assign 节点**只有 mock 锚点**，且关键词写的是「派遣委托/派遣」而真实该页标题是**「委托」**（版本文案差异）。
- **判别力实测**：模板正样本 0.997~1.0（4/4）、负样本最高 0.511、窗口 **0.486**；标题区 ROI OCR **4/4** 读到「委托」、**0/202** 其它帧读到。
- **实测**：**真模型错 6 帧 -> 2 帧**。人工复核标签口径下 OCR 路径 top-1 **0.9709 -> 0.9903**、快路径 **0.7961 -> 0.8155**；按弱标签口径仍是 0.966（这 4 帧弱标签写的是 phone_menu，改标签=改分母，口径须由用户定）。其它界面逐项不退化；合成四类任务链 4/4；全量回归 **2030 条 / 0 失败 / 退出码 0**。
- **本轮教训**：同一个数字（0.966）在真修好 4 帧之后**仍然不变** —— 只看一个口径会骗人。冻结提案已同时写出两个口径（弱标签 0.966 / 人工复核 0.990）。
- 已知限制：剩余 2 帧真模型错（活动登录页、删除确认弹窗）；无 OCR 快路径 travel_stories 仍 20/30、dialog 仍 0/26；206 帧与模板同属一个采集会话，不算跨会话泛化证据；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G30 登录活动页补锚点** / **G31 删除确认弹窗** / **F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限**。

## 2026-12-13 round30 状态（最新）

- 本轮：**G27 位置受限的 OCR 语义组**（+ 顺带 G28 评测集标签噪声审计）。状态文件：`data/reports/round30/round30_state.json`；六节报告：`data/reports/round30/report.md`。
- **改什么**：界面图新增 `ocr_scoped_groups` —— OCR 语义组可以要求「文本必须出现在该界面登记的 `ocr_regions` 内」。travel_stories 挂上 `[["旅情事记"]]`。融合层新增 `_text_in_regions()`：文本须完整相等、分数达标、命中框中心落在区域内。
- **为什么**：travel_stories 的标题模板裁的是左上角**轮播活动横幅美术**（30 帧里 10 帧模板分只有 0.15~0.73，阈值 0.9 不过）-> 这 10 帧模板证据为空 -> NN 猜 world -> 整屏误判。改用「文字 + 位置」这条语义正确的证据。
- **实测**：OCR 路径 206 帧 **189/206 (0.9175) -> 199/206 (0.9660)**；travel_stories **20/30 -> 30/30**；其它 8 个界面**逐项不退化**；无 OCR 快路径 163/206 持平（位置受限组按设计需要 OCR）；合成四类任务链 4/4；全量回归 **2024 条 / 0 失败 / 退出码 0**。
- **判别力实测**：标题区 ROI(20,20,700,120) 上 OCR 在 **30/30** 旅情事记帧读到「旅情事记」，**0/176** 其它帧读到。整屏 OCR 不行（手机菜单帧里也有同名按钮 x=1299，会串台）——这正是要「位置约束」的原因。
- **顺带查清标签噪声（G28）**：206 帧里 7 个错例逐帧目视复核后，**6 帧是弱标签错**（4 帧其实是委托页、1 帧是桌面截图、1 帧是删除弹窗），只有 1 帧是纯模型错。阈值冻结口径必须写明这条限定。
- 已知限制：无 OCR 快路径 travel_stories 仍 20/30（纯模板路线缺「不随活动变的 UI 骨架」）；委托页(assign) 4 帧模型确实认不出（下一轮 G29）；206 帧与模板同属一个采集会话，不算跨会话泛化证据；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G29 委托页(assign)补真实锚点** / **F 跨会话真实素材采集（需用户配合）** / **G14 阈值冻结口径定档**。

## 2026-12-13 round29 状态

- 本轮：**G26 给缺锚点的界面补真实锚点——先量判别力，再决定接不接**。状态文件：`data/reports/round29/round29_state.json`；六节报告：`data/reports/round29/report.md`。
- **改什么**：新增候选锚点探针（裁候选 -> 全域 288 帧 ROI 口径量判别力 -> 窗口 >= 0.05 才接）。接上 esc_menu「设置」标题锚点；当众否掉 dialog「Enter」（窗口仅 0.0005，接进去会把世界帧判成对话），证据写进守卫测试。
- **实测**：无 OCR 快路径 206 帧 148 -> 163（esc_menu 0/15 -> 15/15）；OCR 路径 174/206 -> 189/206 (0.9175)；合成四类任务链 4/4；全量回归 2017 条 / 0 失败。
- **冻结提案**：`data/reports/round13/freeze_proposal_v2.json` 已按 206 帧重出（OCR 0.9175 / 快路径 0.7913）。**注：round30 的新基线（OCR 0.9660）与标签噪声审计需据此再更新一次。**
- 已知限制：dialog 仍认不出（0/26，无排他锚点）；真实素材按 .gitignore 只在本地；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。

## 2026-12-13 round28 状态（最新）

- 本轮：**G24 拒绝历史累计 + 可聚合统计**。状态文件：`data/reports/round28/round28_state.json`；六节报告：`data/reports/round28/report.md`。
- **改什么**：每次拒绝都进 `ctx.ambiguity_events` 历史；新增 `summarize_ambiguity_events()`（total / by_keyword / candidate_count_histogram / max_candidates，只用结构化字段、不解析人话）；引擎 metrics 与 dry-run 结果都带上历史与聚合。
- **为什么**：结构化字段的价值在于能被聚合；只存最后一次等于放弃聚合能力。
- **实测**：12 条拒绝相关测试通过（新增：两次拒绝 → 历史 2 条、by_keyword={"前往": 2}、直方图 {"2": 2}）；合成四类任务链 4/4；全量回归见状态文件。
- **过程真 bug**：runtime 直接 import 任务层会形成循环依赖 → 引擎侧改用薄封装按需 import（聚合逻辑仍只有一份）。
- 已知限制：历史无上限（长时间运行建议加环形上限）；真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G25 拒绝历史环形上限** / **G14 阈值冻结口径定档**。

## 2026-12-13 round27 状态（最新）

- 本轮：**G23 拒绝原因结构化**（人话 + 字段并存）。状态文件：`data/reports/round27/round27_state.json`；六节报告：`data/reports/round27/report.md`。
- **改什么**：每次拒绝记一份结构化明细（keywords / candidate_count / candidate_rects / expected_rects / matched_count / reason），随事件、审计、metrics 三处一起传；人话原因仍保留（用户看得懂）。
- **为什么**：只有一句人话时，"哪类控件最容易触发拒绝""候选数分布""期望位置缺失率"都没法统计；现在可以按字段聚合。
- **实测**：11 条拒绝相关测试通过（含结构化字段断言）；合成四类任务链 4/4；全量回归见状态文件。
- 已知限制：只记**最后一次**拒绝的明细（不是全部历史）；真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G24 拒绝历史累计** / **G14 阈值冻结口径定档**。

## 2026-12-13 round26 状态（最新）

- 本轮：**G22 拒绝计数从"进程级全局"改成"每任务"**。状态文件：`data/reports/round26/round26_state.json`；六节报告：`data/reports/round26/report.md`。
- **为什么要改**：第一屏的 dry-run 与工作台的任务**可能在同一进程各跑各的任务**；用进程级全局时，A 任务的一次拒绝会显示在 B 任务的界面上 —— 计数语义错、会误导对硬线的判断。
- **改法**：计数挂到 `TaskContext`（`ambiguity_refusals` / `ambiguity_last_reason`）；引擎按 ctx 增量发事件；任务结束把次数写进 progress.metrics；第一屏 / dry-run / 工作台都读同一份"本任务"的数。旧全局（`AMBIGUOUS_REFUSALS` 等）已删除，全仓检索残留 0。
- **实测**：11 条相关测试通过（含新增"两任务各拒一次互不污染"）；合成四类任务链 4/4；全量回归见状态文件。
- 已知限制：真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝；计数是任务内累计；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G23 拒绝原因结构化** / **G14 阈值冻结口径定档**。

## 2026-12-13 round25 状态（最新）

- 本轮：**G21 工作台也展示「安全拒绝」**。状态文件：`data/reports/round25/round25_state.json`；六节报告：`data/reports/round25/report.md`。
- **改什么**：工作台首页（Dashboard）状态卡片新增第 10 行「安全拒绝」，并订阅 `bridge.control_refused`；收到事件更新次数、原因进 tooltip。
- **意义**：拒绝事件现在有**两个消费者**（第一屏 + 工作台首页）+ 审计事件；不再只活在日志里。
- **实测**：新增 1 条测试（发布事件 → 首页行更新）；首页测试一起跑 4 passed；合成四类任务链 4/4；全量回归见状态文件。
- 已知限制：计数仍是进程级全局；真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G22 拒绝计数做成每任务** / **G14 阈值冻结口径定档**。

## 2026-12-13 round24 状态（最新）

- 本轮：**G20 第一屏订阅拒绝事件**——拒绝可见性闭环。状态文件：`data/reports/round24/round24_state.json`；六节报告：`data/reports/round24/report.md`。
- **闭环链**：round21 拒绝（find_control 返回 None + 计数）→ round22 计数显示到第一屏 → round23 运行时事件 `Ev.CONTROL_REFUSED` → **round24 第一屏订阅事件**。
- **改什么**：第一屏新增 `controlRefused = Signal(dict)`（跨线程 → Qt Signal → 主线程更新），构造时订阅 `GLOBAL_BUS`，收到就更新「安全拒绝」行并写 `control_refused` 审计；关窗退订。`BusBridge` 同步加 `control_refused` 映射（工作台也能收到）。
- **实测**：新增 1 条测试（发布事件 → 第一屏行更新）；聚焦回归 7 passed；合成四类任务链 4/4；全量回归见状态文件。
- **过程真 bug**：跨线程直接 emit 了 Event 对象（`Signal(dict)` 不能转换）→ 回调里先 `dict(event.data)` 再 emit。
- 已知限制：工作台只加了事件映射、还没有页面消费；计数仍是进程级全局；真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G21 工作台也展示拒绝** / **G14 阈值冻结口径定档**。

## 2026-12-13 round23 状态（最新）

- 本轮：**G19 把「歧义拒绝」接进真实执行路径**。状态文件：`data/reports/round23/round23_state.json`；六节报告：`data/reports/round23/report.md`。
- **改什么**：引擎在决策阶段前后比较拒绝次数；增长就发布 `Ev.CONTROL_REFUSED` 事件（次数、原因、界面、任务、level），没有增长就不发（不制造噪音）。事件名登记在 `astralpilot/core/logger.py`。
- **为什么**：round22 只让 dry-run/观察路径看得见拒绝；真实执行路径（授权后真机）里的"没点"仍只进日志 → 现在三条路径都可被 GUI/审计/日志订阅。
- **实测**：3 条新测试通过（发布且字段齐全 / 无拒绝不发 / 事件名登记）；合成四类任务链与全量回归见状态文件。
- **过程中的两个真 bug**：① 编辑锚点凭记忆写错导致方法没插进去（先读精确行再插入）；② 一度把发布逻辑内联在 step() 里 → 抽成 `_publish_control_refusal()` 才好单测。
- 已知限制：事件**还没有默认消费者**（第一屏直接读计数、没订阅事件）→ 真实执行路径的拒绝还没显示到第一屏（下一步 G20）；计数仍是进程级全局；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G20 第一屏订阅拒绝事件** / **F 跨会话真实素材采集（需用户配合）** / **G14 阈值冻结口径定档**。

## 2026-12-13 round22 状态（最新）

- 本轮：**G18 把「歧义拒绝」暴露到第一屏与审计**。状态文件：`data/reports/round22/round22_state.json`；六节报告：`data/reports/round22/report.md`。
- **改什么**：第一屏「当前状态」新增第 12 行 **「安全拒绝」**（次数 + 最近一次原因，默认"0 次（同名控件歧义，未点击）"）；dry-run 结果与审计带 `ambiguity_refusals` / `ambiguity_last_reason`；计数**每轮开始时清零**（是"本轮"的数，不是历史累计）。
- **证据**：`data/reports/round22/first_screen_refusals.png` 里能看到该行；3 条新测试通过；聚焦回归 15 passed；全量回归见状态文件。
- **过程中的两个真 bug**：① 计数被自己清零（reset 放在读取之后 → 永远是 0）→ 移到任务开始处并加断言；② 测试里窗口构造方式错了（`create_first_screen()` 返回的是 QApplication）→ 按仓库范式用 `FirstScreenWindow(...)`。
- 已知限制：只统计 dry-run/观察路径（真实执行路径的拒绝仍在日志里）；计数是进程级全局（单任务串行可接受）；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G19 真实执行路径的拒绝事件** / **G14 阈值冻结口径定档**。

## 2026-12-13 round21 状态（最新）

- 本轮：**G17 歧义即拦——不可逆动作的最后一道闸**。状态文件：`data/reports/round21/round21_state.json`；六节报告：`data/reports/round21/report.md`。
- **改什么**：`find_control` 在"知道这个控件该长在哪（素材索引登记了 rect）、但没有一个候选落在那儿"时，**不再取第一个**，而是**拒绝点击**（返回 None）+ warning 日志 + 可观测计数 `AMBIGUOUS_REFUSALS`。
- **三级策略**：① 能消歧 -> 按期望位置点；② 知道该在哪却没在那儿 -> **拒绝**；③ 没有任何期望位置（真实按钮类模板还没登记 rect）-> 保持旧行为取第一个，**不硬拦**（否则真机会大面积点不到按钮）。
- **实测**：3 条新测试通过；合成四类任务链 **4/4、0 条未达成**且更快（daily 40.77s / main_story 13.43s / chest 51.07s / farming 69.95s）→ 拒绝逻辑没有把任务卡死；全量回归见状态文件。
- 已知限制：真实按钮类模板 round18/19 刻意只作评测资产、还没进正式库 → 真机上这道闸暂时不触发（等 F 补素材并登记 rect）；无期望位置时仍取第一个（靠任务层 intent 与授权门兜底）；跨界面同形仍靠模板层消歧；真实环境未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G18 拒绝计数暴露到第一屏/审计** / **G14 阈值冻结口径定档**。

## 2026-12-13 round20 状态（最新）

- 本轮：**G16 动作层位置约束——同名控件按"期望位置"消歧**。状态文件：`data/reports/round20/round20_state.json`；六节报告：`data/reports/round20/report.md`。
- **为什么做**：round19 量化出同界面上有多个同形同名按钮（每日实训页 3 个「前往」），而 `find_control` 只取第一个文本命中 / 分数最高的模板命中 → **可能点错实例**，直接关系硬线「不可逆操作误触发 = 0」。
- **怎么改**：新增 `_expected_rects()`（从素材索引取"语义词命中 + 登记了 rect"的模板期望位置，±8px 容差）；模板路排序键加"是否偏离期望位置"；OCR 路收集全部同名候选再按期望位置消歧；**调用方给的 region 仍是最高优先级**。
- **实测**：4 条新测试通过（同名消歧 / 单候选不变 / 模板路优先位置 / region 不被绕过）；合成四类任务链 **4/4、0 条未达成**且**明显更快**（daily 85.04s→44.93s、main_story 26.29s→13.61s、chest 105.05s→58.38s）→ 此前有步数浪费在"点错实例→没反应→重试"上；全量回归见状态文件。
- 已知限制：期望位置先验依赖素材索引的 rect 登记（真实按钮类模板还没进正式库）；无法消歧时仍取第一个（"歧义即拦"留给下轮）；跨界面同形仍需模板层消歧；真实环境未验证（需当轮授权）。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G17 不可逆动作硬拦** / **F 跨会话真实素材采集（需用户配合）** / **G14 阈值冻结口径定档**。

## 2026-12-13 round19 状态（最新）

- 本轮：**G15 按钮召回口径澄清 + 多状态模板检测器**。状态文件：`data/reports/round19/round19_state.json`；六节报告：`data/reports/round19/report.md`。
- **根因**：round18 的 0.9184 偏低不是"裁得小"——加上下文（ctx20）召回没变（9/29），ctx40 直接失效；真值里同一位置被拆成两个条目（29 帧 / 9 帧）→ **同一按钮有启用/禁用两种状态**，纯像素单模板跨不了状态。
- **修法**：检测器升级为**每按钮最多 3 个状态模板**（从真值帧里挑像素差异最大的源帧各裁一个，任一命中即命中）→ **按钮召回 0.9184 → 1.0（245/245），跨界面误命中仍为 0**。
- **口径澄清（重要）**：模板检测器（纯像素，与真值信号独立）**能当证据**；OCR 检测器（产品实际点按钮走的 text_btn_* 语义边）虽然也是 1.0，但**与真值同源**（真值就是 OCR 建的），**不能当泛化证据**。
- **诚实限定**：多状态模板是从真值帧里挑的 → 1.0 是**检测器上限**，跨会话表现仍需 F 的新素材复测；同界面同形按钮仍会互相匹配（2 处），点击层需按动作 rect 约束（`pick_click_target` 的 `region` 参数）。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话采集（需用户配合）** / **G16 动作层位置约束** / **G14 阈值冻结口径定档**。

## 2026-12-13 round18 状态（最新）

- 本轮：**G10 关键按钮召回从"不可测"变成"可测"**。状态文件：`data/reports/round18/round18_state.json`；六节报告：`data/reports/round18/report.md`。
- 新增：`scripts/build_button_gt.py`（按钮级真值构建器）+ `scripts/evaluate_button_recall.py`（召回评测器）+ 3 条守卫测试。
- **实测**：206 帧语料挖出 **23 个按钮真值**（6 个界面）；15 个可测 → **245 个按钮实例正样本、命中 225 → 按钮级召回 0.9184**；**跨界面误命中 0**；同界面同形副本 1 个。
- **最低项及其根因**：daily_training 某个"前往"实例 9/29（min 0.2139）——同页多个同形"前往"按钮 + 启用/禁用两种状态 → 当前按钮检测是**文字级**而非实例级。
- **过程修正**：第一版评测器把按钮模板直接登记进正式素材库（会变成 round17 刚清零的孤儿、且是真实游戏截图）→ 改为只落 round18 目录 + 清理脚本复原索引（孤儿审计回到 0）。
- **四个阈值第一次同时有实测数字**：top-1 **0.845**（206 帧 OCR 路径；纯模板快路径 0.718）/ 关键按钮召回 **0.9184** / NN 拒识 **0.909** / 单帧 p50 **19.81ms** → 可以定档了（等用户确认）。
- 已知限制：真值与检测器都是弱监督/文字级，且与模板同会话 → 不是跨会话泛化证据；按钮模板刻意未接进正式库。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G15 按钮实例级识别** / **F 跨会话真实素材采集（需用户配合）** / **G14 阈值冻结口径定档**。

## 2026-12-13 round17 状态（最新）

- 本轮：**G13 评测集扩容到 206 帧 + 孤儿模板清零 + 强证据门槛按真实尺度标定**。状态文件：`data/reports/round17/round17_state.json`；六节报告：`data/reports/round17/report.md`；方案：`data/reports/round17/plan.md`。
- **最重要的发现**：27 个真实模板里 **14 个是"孤儿"**（索引里有、界面图上从没挂上；travel_stories 甚至没有节点）——录了、标了、却没进过识别链。这是快路径认不出真实画面的主因。
- **修完**：14 → **0 孤儿**；新增 travel_stories 节点与 phone_menu→travel_stories 真实点击边；强证据门槛参数化 `FusionConfig.strong_template_score`（0.85 → **0.80**，旧值是 mock 时代定的，真实模板在自有画面上只打 0.80~0.83 会被 NN 的 unknown 翻掉）；3 个未被索引引用的 PNG 移入 `assets/templates/_quarantine/`（不再每帧白匹配）。
- **评测集扩容**：29 帧（7 界面）→ **206 帧（9 界面）**，标签由 OCR 关键词**弱监督**自动生成（标题区优先，derived 非人工，已抽检）。
- **实测**：纯模板快路径（产品 200ms 预算路径）**24/186 = 12.9% → 148/206 = 71.8%**（map 1/22→22/22、phone_menu 0/47→47/47）；OCR 路径 **0.715 → 0.8447（206 帧）**；合成四类任务链仍 **4/4、0 条未达成**（界面图 28 节点 / 678 条可达路径）；全量回归见状态文件。
- **必须写明的限定**：206 帧标签是弱监督 derived、且与模板同属一个采集会话 → **不是跨会话泛化证据**；esc_menu 0/15、dialog 纯模板 0/26 仍无真实锚点（属 F）；**29 帧上的 top-1=1.0 是小样本乐观值，不能作为阈值冻结依据**（冻结提案已按 206 帧重出：0.845 / 0.718）。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合，优先 esc_menu/dialog/travel_stories）** / **G14 阈值按 206 帧基线定档** / **G10 按钮级召回评测器**。

## 2026-12-12 round16 状态（最新）

- 本轮：**G12 从真实帧的界面标题文字自动裁出真实锚点**。状态文件：`data/reports/round16/round16_state.json`；六节报告：`data/reports/round16/report.md`；方案：`data/reports/round16/plan.md`。
- **新工具（把素材缺口变成一条命令）**：`scripts/cut_real_title_anchor.py`——给一张真实帧 + 一个界面标题词 → 自动定位像素 → 裁剪 → 登记进索引与阈值（F 阶段从此不是手工工艺）。
- **补齐三个"零真实锚点"界面**：mail「邮箱」[101,39,45,26]、daily_training「每日实训」[101,63,103,34]、daily_reward「获得物品」[909,159,101,31]。
  判别力（288 张真实语料、运行时 ROI 口径）：自有帧 0.9993~1.0，**带标签异屏最高 0.5288 / 0.3524 / 0.358**（阈值 0.9 之下余量 ≥0.37）。
- **实测**：无 OCR 快路径 29 帧 **22/29 → 29/29**；OCR 路径 v2 干净集 top-1 **0.875 → 1.0（16/16）**、污染集对照 **0.931 → 1.0（29/29）**；合成四类任务链仍 **4/4、0 条未达成**；新增 4 条标题锚点守卫测试；全量回归见状态文件。
- **必须写明的限定**：① top-1 = 1.0 建立在**同会话**帧上（模板裁自各自会话），**不是跨会话泛化证据**；② 无标签语料里 32/11/2 帧命中 ≥0.9（多为同屏副本，但无标签 = 未验证）；③ daily_training 页签在 daily_reward 弹窗背后可见 → 两界面可同时命中；④ 真实素材按 .gitignore 留在本地，干净克隆里这三个锚点不存在（退回 unknown，不崩）。
- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub；工具明确拒绝含账号信息的文字（UID）。
- 下一轮候选：**F 跨会话真实素材采集（需用户配合）** / **G11 清理 4 张重复 PNG + world 排他锚点** / **G10 按钮级召回评测器**。

## 2026-12-12 round15 状态（最新）

- 本轮：**G9 真实模板阈值按实测标定**（让已验证的真实锚点在无 OCR 快路径下真正生效）。状态文件：`data/reports/round15/round15_state.json`；六节报告：`data/reports/round15/report.md`；方案：`data/reports/round15/plan.md`。
- **关键口径纠正**：判别力必须按**运行时 ROI 口径**（只在登记 rect ± search_pad 内搜，与 match_many 一致）算，不能用全帧最大分。round13 报的负对照 0.358/0.5488 是全帧口径 → **低估了真实余量**（map 模板全帧负样本 0.7997，ROI 口径只有 0.3894）。
- **修掉真缺陷**：`real/map/title_real` 阈值 0.9 高于实测正样本最高分 0.8286 → 真实 map 帧一帧都命不中（模板形同虚设）。按 (negative_max, hit_min] 窗口标定到 **0.80**（正样本余量 +0.0121、负样本余量 +0.4106），并新增 `tests/test_real_template_thresholds.py`（3 条守卫测试）防止再被改虚。
- **实测**：无 OCR 快路径 29 张真实帧 **19/29 → 22/29**（map 1/4 → 4/4）；OCR 路径不退化（v2 干净集 top-1 0.875、全量 29 帧 0.931034 均不变）；合成四类任务链仍 **4/4、0 条未达成**；全量回归见状态文件。
- **被实测否掉的一条路**：`23 个标题 ROI 一帧要 ~20 秒`（每次 OCR 调用约 870ms 固定开销，成本由调用次数决定）→ **多 ROI OCR 兜底不可行**，无真实锚点的界面只能靠 F 补素材。
- **仍未解决**：mail / daily_training / daily_reward 零真实锚点（快路径 0 命中）；world 缺排他锚点（phone 图标在 85 帧命中 ROI，是 world/guide/daily 共用 HUD，阈值不能再降）；索引里 4 个带时间戳的垃圾模板条目待清理。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G11 清理垃圾条目 + world 排他锚点** / **G10 按钮级召回评测器** / **F 跨会话真实素材采集（需用户配合）**。

## 2026-12-10 round14 状态（最新）

- 本轮：**收口 round13 独立复核的 9 条发现**（能力未变，证据口径收口）。状态文件：`data/reports/round14/round14_state.json`；六节报告：`data/reports/round14/report.md`；方案：`data/reports/round14/plan.md`。
- 触发：round13 的独立 verifier 子代理给出 **VERDICT: PARTIAL**——核心结论（真实标题屏判成 login、真实非登录帧 0 误判、产品配置 p50 19.81ms、合成任务链 4/4）被独立复现并成立，但发现 9 条问题。
- 已修 5 条：① 新测试补 **skip 守卫**（真实素材按 .gitignore 不入库，干净克隆里 fail → skip）；② 错窗负对照拆成独立用例并要求真的找到帧；③ `_probe_crops.py` 的错窗 glob 修好并重跑（0.161 / 0.2463，此前**空跑**）；④ `screens_regenerated.yaml` 用现版生成器重生成（旧档过期），login/map 与生成器**逐字段一致**；⑤ 负对照分值补全三档口径（全帧最保守 0.5488、live_session 0.6449、阈值 0.9 下余量 0.2551），冻结提案 min_score 0.9997 → **0.9939**。
- 实测：工作树全量回归 **1984 条 / 0 失败 / 退出码 0**；**干净克隆**里新增测试 6 passed + 6 skipped + 0 failed（round13 时 4 failed），全量失败集合只剩 8 个**既有**测试文件（依赖 gitignore 素材，round12 基线克隆同样红）。
- **必须写明的三条限定**（已写进冻结提案与报告）：login 11/11 只是同会话近重复的功能证据；**「识别到标题屏 → 按 Enter 进游戏」只在 mock 成立**（真实标题屏是「点击进入」，且历史实测 Enter/点击都被反作弊拦下，需用户手点）；**「全量回归 0 失败」只在工作树成立**。
- 已知限制：干净克隆全量仍红（既有缺陷）；`real/map/title_real` 阈值 0.9 太高（实测 0.8286）→ map 的真实必需锚点目前是惰性的；真实游戏内 esc_menu 同款图标误命中**无样本可测**。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**G9 真实渲染否决的其余界面 + map 真实锚点生效** / **G10 按钮级召回评测器** / **F 跨会话真实素材采集（需用户配合）**。

## 2026-12-10 round13 状态（最新）

- 本轮：**真实标题屏（登录界面）真实锚点 G8 + 真实渲染否决口径修复**。状态文件：`data/reports/round13/round13_state.json`；六节报告：`data/reports/round13/report.md`；方案：`data/reports/round13/plan.md`。
- **根因不是模型，是两处口径**：① 界面图 `login` 节点只有 mock 锚点（真实画面必然落 unknown/world）；② 必需锚点按 AND 判定，真实帧缺 mock 锚点 → 被 `veto:必需锚点缺失` 一票否决（模板命中 1.000 端到端仍判 unknown）。
- 修法：新增真实模板 `real/login/icon_update_real`、`real/login/icon_logout_real`（裁自真实窗口帧，经负对照筛选：非登录真实帧最高分 0.358）；融合层新增 `_required_anchors_satisfied()`——必需锚点**按命名空间分组**（组内 AND、组间 OR，单命名空间节点行为不变）；login/map 的必需集合补上真实锚点。
- **实测**：v2 干净集（16 帧，已排除模板来源帧）场景 top-1 **17.6% → 87.5%**，登录类 **11/11**；污染集对照 29 帧 51.7% → 93.1%；产品配置单帧延迟 p50 **19.81ms** / p90 25.63ms（预算 200ms）；合成环境四类任务链仍 **4/4、0 条未达成**；全量回归 **1983 条 / 0 失败 / 退出码 0**。
- **必须写明的限定**：12 张登录帧互为近重复（dHash ≤8 的对数 57/66），11/11 是**功能证据不是泛化证据**；按钮级召回仍不可测；NN 仍拒识标题屏（靠模板证据兜住）；daily_reward 与 chest_reward 语义重叠未解。
- 新增可复用工具：`scripts/cut_real_template.py`（从真实帧裁模板并登记索引）；新增测试 11 条（登录锚点 7 + 命名空间语义 4）。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub（真实模板素材按既有 .gitignore 策略留在本地，不入库）。
- 阈值冻结口径更新为 `data/reports/round13/freeze_proposal_v2.json`（待用户确认）。
- 下一轮候选：**F 真实素材采集（需用户配合，跨会话）** / **G9 真实渲染否决的其余界面（mail / sign_in / chest_reward / popup / network_error / story_complete / battle_victory）** / **G10 按钮级召回评测器**。

## 2026-12-10 round12 状态（最新）

- 本轮：**帧级来源元数据（G5）**。状态文件：`data/reports/round12/round12_state.json`；六节报告：`data/reports/round12/report.md`；方案：`data/reports/round12/plan.md`。
- 语料每帧现在**自证来源**：`source_kind` / `window_title` / `backend` / `sha256` / **`cross_checked`（本帧是否做过 mss↔PrintWindow 交叉校验）** / **`regrabbed`（是否因不一致而重抓过）** / `input_controller_created` / `keyboard_mouse_input_sent`。
- 实现：`astralpilot/capture/window.py` 暴露每帧的交叉校验状态；`scripts/capture_real_frame.py` 的 `save_capture()` 记录这两个字段；新增 `test_manifest_records_cross_check_provenance`。
- 回归：`tests/test_capture_contamination_guard.py` 5 条全过；全量回归见状态文件。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实素材采集（需用户配合）** / **D 四类任务接线** / **G6 标注环节元数据**。

## 2026-12-10 round11 状态（最新）

- 本轮：**采集防污染（G4）**。状态文件：`data/reports/round11/round11_state.json`；六节报告：`data/reports/round11/report.md`；方案：`data/reports/round11/plan.md`。
- 修掉三处让"错窗帧"能进语料的缺口：① `WindowCapture` 的交叉校验在**采集路径上从未执行**（`capture_window` 用默认 `verify_every=0`）→ 已显式开启；② 交叉校验发现不一致时只切换后续帧后端、**本帧仍返回那张错窗的 mss 图** → 改为本帧立刻用 PrintWindow 重抓；③ 入库闸门内联在循环里无法单测 → 抽成 `target_observed()`（认出目标 + 是已知界面 + 置信度达标，三条件缺一不可）。
- 回归：`tests/test_capture_contamination_guard.py` 4 条全过，其中一条**直接用仓库里那张真实错窗帧**（IDE 桌面）做端到端闸门测试（当前管线判 unknown/known=false → 闸门判定未采集）。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实素材采集（需用户配合）** / **G5 帧级来源元数据** / **E 授权执行端到端（需用户当轮授权）**。

## 2026-12-10 round10 状态（最新）

- 本轮：**真实素材彻底盘点 + 抓错窗口取证 + 置信度封顶**。状态文件：`data/reports/round10/round10_state.json`；六节报告：`data/reports/round10/report.md`；方案：`data/reports/round10/plan.md`。
- 盘点结论：仓库里 16,470 张"帧"绝大多数是 **mockgame 合成渲染**（frames/pseudo 13,700、frames/unknown 610、dataset 2,160）；真实画面候选只有 58 张，带标签 29 张（干净 17 / 污染 12），真实模板 25 张。未进训练且未进冻结集的 11 张候选里逐张目视后：**3 张是 mock 负样本、4 张是抓错窗口的桌面截图，真正可用只有 4 张**（world_live 的 attempt 帧，无标签）。
- **抓错窗口取证**：`data/real_captures/20261130_missing_targets_*/target_capture_report.json` 写着窗口是《崩坏：星穹铁道》(hwnd 5180558)，像素却是我自己的 IDE 桌面；当前管线对这类帧判 unknown/known=false（拒识正确）。
- **修掉一个真 bug**：融合层早退分支直接返回 `best.total`（三路加权之和，可 >1）→ 当前树上实测置信度 **1.0422**；界面会显示不可能的数，采集闸门 `--min-confidence` 对 >1 恒真、形同虚设。已统一封顶到 [0,1]，并新增 `tests/test_confidence_bounds.py`（2 条）。
- **F 的工作量已量化**：干净且有标签的真实帧至今只有 **17 张**；要支撑 95% top-1 与"关键按钮召回"，需按缺口清单补带标签真实帧（25 界面 × 建议 5 帧），且采集要带窗口校验。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实素材采集（需用户配合）** / **G4 采集窗口校验** / **E 授权执行端到端（需用户当轮授权）**。

## 2026-12-10 round09 状态（最新）

- 本轮：**D3 定位并修掉两个"未通过"的真因 → 四类任务链 4/4 通过**。状态文件：`data/reports/round09/round09_state.json`；六节报告：`data/reports/round09/report.md`；方案：`data/reports/round09/plan.md`。
- 三处对照（任务指标 / 环境真值 / 世界剩余）定位到两个层级：
  - **锄大地**：任务上报 `kills=5`，但环境真值 `enemies_killed=6`（目标 6，**实际已达成**）→ 是**上报指标少 1**（谓词用 max(本地,环境进度)，上报只用本地计数），不是探索缺口。已修为同口径。
  - **宝箱**：真开 10 个、清单 12 个、任务单次上限 `max_chests_per_run=10` → 是**契约错配**（上限比清单小），任务按自己的契约已收工。已改为**完成条件以清单为准**，上限降级为安全阀，配置默认改 0。
- 复测（合成环境，步数上限 800）：**daily 通过（11/11）· main_story 通过（5/5）· chest 通过（12/12 与清单一致）· farming 通过（击杀 6/6、采集 9/8）**——round07 是 2/4、4 条未达成项，现在 **4/4、0 条未达成**。
- 结论只对**合成环境**成立（真实分布与打断开销不同）；识别指标（top-1/关键按钮召回/拒识/延迟）**未变**，仍受 round04 的本体缺口所限。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实素材采集（需用户配合）** / **E 授权执行端到端（需用户当轮授权）** / **G2' 拒识原因入审计结构化字段**。

## 2026-12-10 round08 状态（最新）

- 本轮：**步数预算归因（D2）+ 真实素材缺口一键化（F 前置）**。状态文件：`data/reports/round08/round08_state.json`；六节报告：`data/reports/round08/report.md`；方案：`data/reports/round08/plan.md`。
- **D2 结论（合成环境）**：宝箱 150→400 步从 6/12 提升到 10/12，**400→800 无收益**（卡在 10/12）；锄大地 150→400 步救回采集条件、击杀 4→5，**400→800 无收益**（卡在 5/6）→ 两个任务都不是单纯预算不够，存在**探索/逻辑上限**，下一步该改探索策略而不是加步数。
- **F 前置**：新增 `astralpilot/perception/capture_plan.py` + `scripts/plan_real_capture.py` + 第一屏左栏「采集计划（缺哪些真实素材）」按钮。实测：**27 个界面里 25 个缺真实素材**（只有 4 个界面在界面图里有 real 锚点；真实模板 25 张 vs 合成 140 张；已采集真实帧 29 帧）；优先级 P0-任务链 / P1-评测集 / P2-其它。生成的清单**能被既有采集脚本的 schema 校验读入**（契约测试）。
- 用户现在只需跑两条命令（只读截图、不操作游戏）：`scripts/plan_real_capture.py` 会打印完整清单与命令。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实素材采集（需用户配合）** / **D3 探索逻辑定位** / **G2' 拒识原因入审计结构化字段**。

## 2026-12-10 round07 状态（最新）

- 本轮：**四类任务接线**（第一屏「开始（dry-run）」跑任务链 + 逐条后置条件判定）。状态文件：`data/reports/round07/round07_state.json`；六节报告：`data/reports/round07/report.md`；方案：`data/reports/round07/plan.md`。
- 新增 `astralpilot/gui/task_dryrun.py`：按目标提示词 §1 口径逐条判定后置条件（布尔 + 数值 + 差额）；第一屏新增「任务判定」「后置条件」两行状态与 `dry_run_task` 审计（标注 environment=synthetic、real_input=false）；实时观察挪到左栏「观察实时窗口（只读）」，底栏仍恰好三按钮。
- **首次实测判定（合成环境，0 次真实输入）**：**每日任务 通过**（5/5 条件：签到/邮件/派遣/重派/实训奖励，49 步 40.7s）；**主线推进 通过**（对话 36 步、战斗 3 次、章节 4，87 步 12.4s）；**宝箱开启 未通过**（150 步用尽，未开启 6 个：清单 12 / 本次 6）；**锄大地 未通过**（150 步用尽，击杀 4/目标 6、采集 3/目标 8）。合计 4 任务 2 通过、未达成项 4 条。
- 结论只对**合成环境**成立（验证任务链逻辑与判定口径），不是真实游戏结果；宝箱/锄大地是"预算用尽"还是"逻辑缺陷"待 F 的真实语料再判。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实模板与按钮级语料采集（需用户配合）** / **D2 步数预算与探索效率** / **G2' 拒识原因入审计结构化字段**。

## 2026-12-10 round06 状态（最新）

- 本轮：**第一屏证据化**（导入真实截图 → 识别结论 + 模板命中框 + 拒识原因 + sha256 + 审计）。状态文件：`data/reports/round06/round06_state.json`；六节报告：`data/reports/round06/report.md`；方案：`data/reports/round06/plan.md`。
- 动机：目标提示词 §2 验收第 3 条"喂真实截图，识别结果与帧的对应关系可复核"此前**未满足**——第一屏只能看实时窗口。
- 交付：左栏新增「导入截图（离线识别）」；识别器输出六组证据字段（模板命中/OCR 文本/NN top1+OOD+拒识原因/结论句）；帧上画命中框与 ASCII 结论条；审计写 `imported_frame`（含 sha256、结论、拒识原因、命中列表、real_input=false）；底栏仍恰好三按钮。
- 实测（真实标题屏帧 `login_live_20261129/frame_00_initial.png`）：`unknown（拒识）· 可信度 0.883 · 耗时 766.3 ms`，拒识原因"模型自己判为 unknown 类，OOD 陌生度 0.817 超阈值，模板与文字证据均不足"，模板命中 0 个。可视证据：`data/reports/round06/first_screen_import.png`。
- 修掉一个真 bug：审计字段名 `path` 与 `write_audit` 位置参数撞名 → TypeError（导入审计写不进去、坏文件状态不更新），改为 `image_path`。
- 已知限制：导入只识别不驱动任务（任务链属候选 D）；第一屏（Torch 后端）与 round04 评测（ONNX 后端）同帧 OOD 分数不可直接比较。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**D 四类任务接线** / **F 真实模板与按钮级语料采集（需用户配合）** / **G2' 拒识原因入审计结构化字段**。

## 2026-12-10 round05 状态（最新）

- 本轮：**G OOD 拒识修复**（round04 候选里唯一不依赖用户材料的一条）。状态文件：`data/reports/round05/round05_state.json`；六节报告：`data/reports/round05/report.md`；方案：`data/reports/round05/plan.md`。
- 根因（三条，都实测）：① `uinet_ood.npz` 里存的 threshold 是 **0.72**（默认值），与配置注释声称的标定值 0.2863 不一致，门禁实际从未按标定值工作；② **OOD 分数在真实帧上没有可分性**——标题屏 0.461~0.474 与 daily_training 0.472~0.477 重叠，阈值 ≤0.45 能 100% 拒识但支持集接受率掉到 0%（假指标）；③ **被丢掉的信号**：NN 的 top-1 在 11/12 帧真实标题屏上就是 `unknown`（置信 0.74~0.81），但 `known` 只看 OOD 分数与 top_prob，这个信号没接上。
- 修复：推理层"top-1 == 拒识类 ⇒ known=False"，可配置（`perception.nn.reject_on_unknown_class` / `unknown_class`）、可关；新增 `tests/test_unknown_class_rejection.py` 4 条（含真实标题屏集成检查）。
- 同集前后对照：NN 开集拒识 **0% → 91.67%**；支持集接受率 **60% → 60%（零误拒代价）**；融合层 top-1 与 unknown 率均不退化。
- 仍未达标：拒识 91.67% < 99%（剩余 1/12 帧 NN 判成 world），**阈值仍不能冻结**（口径待用户确认）。
- 安全口径不变：只读离线评测，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实模板与按钮级语料采集（需用户开着游戏配合，同时把真实帧喂进 OOD 库）** / **D 四类任务接线** / **G2 拒识证据链**。

## 2026-12-10 round04 状态（最新）

- 本轮：**C 模板/OCR 基线实测**（round03 收尾给出的候选）。状态文件：`data/reports/round04/round04_state.json`；六节报告：`data/reports/round04/report.md`；方案：`data/reports/round04/plan.md`；冻结建议：`data/reports/round04/freeze_proposal.json`。
- 结论：**基线测出来了，但目标提示词 §1 的建议阈值现在不能冻结**。
- 冻结测试集：真实标注帧 **29 帧 / 7 会话**，按「会话 + 精确 sha256 + 感知近重复(dHash ≤ 8)」切成
  **干净 17 帧**（login 12、daily_training 3、daily_reward 2）/ **污染 12 帧**（map/world/mail/main_menu 进过训练）。
- 四个阈值实测（干净集）：top-1 **17.6%**（污染集对照 51.7%，污染帧 12/12 全对 → 差距来自训练记忆）；
  关键按钮召回 **不可测**（26 界面 123 锚点里只有 8 个 real/，干净集三界面一个都没有）；
  拒识 **NN 层 0%**（12 帧未见界面全判 known）、ECE 0.547；延迟 **产品配置 p50 19.97ms / p90 21.17ms 达标**
  （评测模式每帧强制 OCR 时 p50 1622ms，超预算 8 倍；不跑 OCR 时 top-1 = 0%）。
- 根因：①真实模板几乎为空（76.9% 界面锚点是 mock 合成模板，真实匹配器只加载 real 命名空间）；
  ②OCR 是当前唯一可用证据但关键词召回仅 29.4% 且每帧 1.6s；③NN 只记住训练帧（干净集 top-1 0%、开集拒识 0%）；
  ④拒识"看起来对"其实是证据缺失而非 OOD 能力。
- 安全口径不变：只读离线评测，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 下一轮候选：**F 真实模板与按钮级语料采集（需用户开着游戏配合）** / **G OOD 拒识修复（不依赖用户材料）** /
  **D 四类任务接线**。阈值冻结口径待用户确认。

## 2026-12-10 round03 状态（最新）

- 本轮：**第一屏 GUI + round02 门禁残留加固**。方向来自 2026-12-10 18:38 的 ask_user **超时自动选择**（非用户确认，用户可随时改选）；未据此做任何不可逆或对外可见动作（**未推送 GitHub**）。
- 状态文件：`data/reports/round03/round03_state.json`；六节报告：`data/reports/round03/report.md`；方案：`data/reports/round03/plan.md`。
- **交付了第一屏**（成品定义的第一眼画面）：新文件 `astralpilot/gui/first_screen.py`——单窗口，左侧四类任务入口（每日/主线/宝箱/锄大地），右侧「当前状态 + 最近一次识别截图」，底部**恰好三个**按钮（开始（dry-run）/ 授权执行 / 急停）。接线：`astralpilot/cli.py` 的 `gui` 默认起第一屏（`--workspace` 起原十页签工作台），`start_astralpilot.bat` → `python -m astralpilot.launcher` → `cli gui` → 第一屏。可视证据：`data/reports/round03/first_screen_demo.png` 与 `first_screen_no_window.png`。
- **发现并修掉一个更严重的问题**：round02 复审写盘（02:37）之后，门禁四个文件在 02:38 又被改过，导致 `Controller.__init__` 直接抛 AttributeError——**所有控制器都无法实例化**（20 条既有测试红）。本轮先修这个，再谈其它。
- 门禁加固（对 round02 复审的失败项逐条复测，不照抄复审结论——复审记录的 SHA-256 与当前树已不一致）：门禁状态令牌化 + 移入模块私有存储（外部只能读不能写）、子类创建期拒绝影子化门禁属性**与执行点方法**、交付前重验窗口标题+句柄、审计链运行时逐次校验（含判定后交付前的复检）、释放模式只允许 key-up/mouse-up、close() 先物理释放后写审计、授权绑定任务、停止条件必须至少一条可执行、已授权直连入口可用。
- 独立复审（verifier 子 Agent，只读）抓到并已修复 5 条真问题：子类可覆写执行点绕过门禁 / 外部可改写门禁状态 / 判定后审计被删仍会交付 / 底栏是 4 个按钮 / 无线程时急停不回报耗时。修复后由自写控制脚本（`data/reports/round03/gate_control.py`，15 场景全 PASS）与回归测试复验。
- 证据：`tests/test_first_screen.py` 9 条通过；门禁+生命周期+第一屏聚焦回归 113 条通过；全量回归 1942 项 / 0 失败 / 8 跳过 / 306.9s / 退出码 0；改动文件 ruff 全过。
- 安全口径未变：`mode=learning_first_read_only`，`real_input_authorized=false`，本轮未发送任何真实键鼠输入。
- 下一轮候选：**C 模板/OCR 基线实测**（真实帧冻结测试集，实测 top-1/召回/拒识/延迟，供你冻结阈值）/ **D 四类任务接线**（第一屏从只读观察升级为 dry-run 跑完整任务链并判定后置条件）/ **E 授权执行端到端**（需你当轮显式授权）。等待用户选择。

## 2026-12-09 round02 状态（最新）

- 本轮：授权执行门禁（用户在 round01 选定 A）。状态文件：`data/reports/round02/round02_state.json`；六节报告：`data/reports/round02/report.md`。
- 结论：**实现已运行，结果未独立验证**。默认拒绝、不可逆 intent 门禁、审计哈希链、急停（实测 0.1029s）、窗口标题+句柄绑定、intent→动作类型绑定、底层方法直连门禁均已落地；31 条门禁测试通过，全量回归 1911 passed / 8 skipped / 退出码 0，改动文件 ruff 通过。
- 独立复审：第一次发现 B1–B5；第二次因 403 额度耗尽失败；第三次确认 B1–B4 关闭但发现 B5 与新风险，已逐条修复。**修复后的最终状态尚未独立复审批准**。
- 已封 Skill：`.qoder/skills/authorization-gate-hardening/`，硬检查脚本实测 `passed=true`（14 项，`.qoder/` 仅本地生效）。
- GitHub：**未推送**（最终独立复证未完成，按第 10 节只留本地）；待同步状态记录在 `round02_state.json`。
- 下一轮候选：A3 再跑一次独立复审（可能消耗 credits，需用户确认）/ B 第一屏外壳 / C 模板+OCR 基线实测。等待用户选择。

## 2026-12-09 新目标接管（round01）

- 权威指令已变更为 2026-12-09 的目标提示词（产品导向：GUI 第一屏四入口 + 三按钮、四类任务、模板/OCR 基线先行）。与本文件下方 2026-12-03 快照冲突时，以新提示词与 `AGENTS.md` 为准。
- 本轮状态：`data/reports/round01/round01_state.json`；方案：`data/reports/round01/plan.md`；账本：`data/reports/round01/status_ledger.md`；六节报告：`data/reports/round01/report.md`。
- 常驻规则：`AGENTS.md`、`.qoder/rules/safety-boundary.md`、`.qoder/rules/github-sync.md`（本轮补建；`.qoder/` 被 `.gitignore` 忽略，只在本地生效）。
- round01 结论：**未完成，停在 Plan 闸门**（未写业务代码、未跑测试、未提交、未推送）。
- 关键缺口（observed）：第一屏不是四入口布局；无“授权执行”按钮；无“急停”按钮（仅 F12 热键）；授权门禁实现缺失；真实键鼠闭环未授权（`real_input_authorized=false`）。
- 下一轮候选：A 授权执行门禁（推荐）/ B 第一屏外壳 / C 模板+OCR 基线实测。等待用户选择。
- 继承的未提交状态文件不得覆盖、不得删除、不得顺手提交（清单见 `data/reports/round01/status_ledger.md` 第 4 节）。

---

- 更新时间：2026-12-03T17:22:46Z
- 执行软件：Marvis
- 项目：AstralPilot（星穹领航）
- 根目录：D:\xiix
- 权威执行指令：MARVIS_PROMPT.md
- 启动消息：MARVIS_STARTUP.md
- 最终成果验收标准：ACCEPTANCE.md
- 当前总目标状态：not_complete

## 启动顺序

1. 读取 MARVIS_PROMPT.md。
2. 读取 MARVIS_STARTUP.md。
3. 读取本文件、ACCEPTANCE.md、github_sync.json、handoff.json。
4. 当前 MARVIS_PROMPT.md 与历史 handoff 内嵌 objective 冲突时，以 MARVIS_PROMPT.md 为准。
5. github_sync.json 为 not_configured 时，先执行只读 GitHub 预检并请求用户确认仓库配置；确认前不得创建仓库、初始化 Git、提交、推送或开始新业务功能。

## 当前审计

- 最终审计：data/reports/objective_completion_audit/report.json
- 最终成果验收：ACCEPTANCE.md
- 状态：not_complete
- 检查总数：18
- 通过：11
- 失败：6
- 阻塞：1
- 全量回归：通过（2026-12-03 17:07Z 复测：1731 passed、8 skipped，退出码 0，用时 254.64s）。审计器 `run_full_regression` 现固定 `--basetemp`，绕开本机 `%TEMP%\pytest-of-Administrator\pytest-current` 符号链接无法删除导致的 `PermissionError: [WinError 5]` 假失败。
- 目标内轮次账本：34 轮，29 通过 / 4 部分 / 1 失败（`objective_034_independent_reverify`），`rounds_failed` 仍为 1；生命周期状态文件 `github_sync.json` 与 `.gitignore` 的内容哈希漂移按豁免处理并写入 `state_artifact_drift` 公开披露。
- 当前环境启动冒烟：CLI info、GUI launcher check、offscreen mock GUI smoke 均退出码 0；`scripts/handoff.py verify --run-smoke` 的冒烟入口 `python -m astralpilot.cli info` 退出码 0
- 最终验收报告：已生成 `data/reports/final_acceptance/report.json` 与 `data/reports/final_acceptance/summary.md`（2026-12-01，结论仍为 not_complete）；两份报告已纳入 Git 版本控制，但不得据此宣称验收完成。
- 阻塞项：
  - runnable_round_delivery
  - measured_error_closure
  - six_section_reports
  - path_elimination
  - real_independent_corpus
  - real_model_evaluation
  - real_task_closure

## 已知证据完整性问题

- objective_034_independent_reverify 的轮次报告和 regression_gate_blocked.md 在账本登记后被追加 AIGC 元数据，导致实时轮次审计失败关闭。
- 不得通过修改哈希、删除失败证据或把失败改成通过来掩盖该问题。
- 对应测试已更新为严格检查该已知失败必须被报告。
- `objective_032_github_sync_contract` 曾把可变生命周期状态文件 `github_sync.json` 的 SHA-256 钉为必需证据，任何 `not_configured -> synced` 合规迁移都会造成哈希漂移并把 `rounds_failed` 抬高。2026-12-03 起 `scripts/audit_objective_rounds.py` 用 `LIFECYCLE_STATE_ARTIFACTS` 只豁免“哈希相等”这一条：文件必须存在、必须保留首次登记的哈希值，漂移写入 `state_artifact_drift` 公开披露；代码、测试、日志与轮次报告的哈希绑定不变。历史记录未改写。
- 同一轮 `objective_032_github_sync_contract` 也把 `.gitignore` 钉为必需证据（登记哈希 `48829fc7f2dd…`）。忽略规则本身要随仓库卫生决策演进（2026-12-03 用户决定把本地运行产物移出 git 可见状态），因此 `LIFECYCLE_STATE_ARTIFACTS` 扩到精确固定集合 `{github_sync.json, .gitignore}`，豁免语义与上面完全一致，不做通配、不放宽其它证据；当前披露的两条漂移见 `data/reports/objective_round_audit.json` 的 `state_artifact_drift`（`github_sync.json` 83f4b422156e→、`.gitignore` 48829fc7f2dd→）。新增 5 个测试锁定该语义。
- `.gitignore` 原先的 `*token*` / `*password*` / `*passwd*` / `*secret*` / `*credential*` / `id_rsa*` 是无锚定子串通配，`git check-ignore -v --no-index` 证明它们会命中 `astralpilot/learning/token_budget.py`、`tests/test_credentials.py` 这类源码文件名（当前 608 个受控文件恰好都不命中，所以没有既存损害，但新加的同名源码会被静默吞掉）。2026-12-03 收改成“只可能是凭据”的规则：目录名规则（`secrets/`、`.ssh/`）、完整文件名（`id_rsa`、`id_rsa.*`、`credentials.json`）、后缀规则（`*.token`、`*.credentials.json`、`*.pem`）。改后抽查：源码类文件名全部不再命中，凭据类路径（含嵌套目录）全部仍被忽略，608 个受控文件命中数 0，`git status --porcelain` 未跟踪条目 0。

## GitHub 状态

- 状态：synced（详见 `github_sync.json`）
- GitHub CLI：已登录 `pared2021`；keyring 令牌可用，`gh auth git-credential` 正常返回凭据。2026-12-02 本机 DNS 变更期间 `api.github.com` 被解析到 web 节点，`gh auth status` 一度误报令牌无效。
- 当前目录：是 Git 仓库，分支 `main`，初始提交 `16ee467`，同步账本提交 `8ff5d33`，审计器修复 `457ad24`，本轮 `b5edb2a`（忽略规则锚定化 + `.gitignore` 豁免 + 测试）、`33a9a28`（状态文档与首轮证据）、`b78f346`（33a9a28 时点的最终审计与交接证据）；`main == origin/main`，608 个受控 blob（`git ls-files` 数量本轮未变）。已推送的最新提交以 `github_sync.json.last_successful_commit_sha` 为准。
- remote：`origin` -> `https://github.com/pared2021/astralpilot.git`，已设置上游跟踪 `origin/main`
- 仓库：`https://github.com/pared2021/astralpilot`，public，默认分支 `main`，许可证 MIT
- 是否已获创建/推送授权：是；用户 2026-12-02 在会话中明确确认新建公共仓库并推送，记录在 `github_sync.json.authorization`
- 已推送内容：仅已提交的受控文件（608 个）。约 20.4 GB 本地日志/数据集/模型备份/pytest 缓存一律保留在磁盘上，只通过 `.gitignore` 移出 git 可见状态，不删除、不移动、不 `git clean`、不入库。
- 预检证据：`data/reports/handoff/github_preflight_20261202.log`
- 下一动作：无（`github_sync` 已于 2026-12-03 转 passed：`validate_github_sync_state` 实时复核错误列表为空，`unexpected dirty files after sync` 随未跟踪产物被 `.gitignore` 覆盖并提交后消失）

## 交接验证状态

- handoff 构建：`python scripts/handoff.py build` 首次退出码 0（2026-12-03 17:12Z，`status: built`，178 个证据文件，源码树 SHA-256 `9f20f9d6d39e980fc32bb108ee976c6cc2f30a12b1b1a90978426cb74eab0dde`），`handoff.json` 与 `HANDOFF.md` 不再是 2026-12-01 旧快照。此前的两道门槛都已解除：`scripts/handoff.py:393` 的“最终审计未包含已通过的全量回归”随 `full_regression` 转 passed 解除；`scripts/handoff.py:615` 的 `load_github_sync_state` 抛 `unexpected dirty files after sync` 随忽略规则入库解除。
- handoff 校验（提交内状态实测，2026-12-03 17:20Z）：`python scripts/handoff.py verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke` 退出码 1，只剩 **1 条**错误 `objective round audit failed on recomputation`（`objective_034_independent_reverify` 既有证据漂移，未修，不得改写历史）；24 个必需字段、178 个证据文件哈希、源码树哈希、冒烟入口 `python -m astralpilot.cli info`（退出码 0）全部通过。此前的 15 条错误（旧快照哈希不匹配、`github sync revalidation failed` 等）已随本轮忽略规则与豁免消除。
- 推送之后的 `verify`（工作区状态实测）：把 `github_sync.json` 更新为刚推送的提交并补 `HANDOFF.md` 说明后，`verify` 报 5 条 = 上面 1 条 + `evidence hash mismatch: HANDOFF.md` + `evidence hash mismatch: github_sync.json` + `handoff github_sync state mismatch` + `process Git state mismatch`。这 4 条是状态文件自引用滞后（提交无法包含自身哈希，账本只能在 push 后改写）造成的既有设计限制，不是新增缺陷；同一时刻 `validate_github_sync_state(..., verify_files=True, verify_git=True)` 返回空错误列表，脏文件只有 `HANDOFF.md` 与 `github_sync.json`，都在 `GITHUB_ALLOWED_DIRTY_FILES` 内，因此审计的 `github_sync` 项仍为 passed。
- 运营启动：使用本 PROJECT_STATE.md；总目标仍为 not_complete，不得据此宣称验收完成。
- 完成状态：继续保持 not_complete/blocked（真实语料、真实评测、真实任务闭环仍未证明）。

## 下一最小动作

- 忽略规则与生命周期豁免契约（已闭合，2026-12-03）：`github_sync` 与 `full_regression` 均为 passed；`tests/test_audit_objective_rounds.py::test_project_objective_round_ledger_is_valid` 通过，`rounds_failed == 1`；生命周期豁免用例由 4 个增至 9 个（`github_sync.json` 与 `.gitignore` 各自的漂移豁免且披露、文件缺失仍失败关闭、缺少登记哈希仍失败关闭，加精确固定集合断言与普通证据漂移仍拒绝）。
- 第 34 轮遗留的全量回归执行顺序依赖（76 个 ERROR）：2026-12-03 两次全量运行（17:07Z 审计内嵌 1731 passed / 8 skipped，以及此前的独立运行）均未复现，按“未复现但保留观察”处理，不删除历史失败证据。

1. 由用户确认 `loading`、`login`、`story_complete` 三个标签采用 add_class / map_to / exclude（objective_031 审计已完成，政策仍 pending_user_confirmation），这是 `HANDOFF.md` 记录的下一个最小动作。
2. 采集 `daily_training` 与 `sign_in` 目标的真实截图批次，推进 F-11 真实语料与 F-12 真实模型评测。
3. 复核 `objective_034_independent_reverify` 的证据哈希漂移，按只追加规则记录处置结论，不改写历史证据。
4. 若后续再改 `.gitignore` 或 `github_sync.json`，无需动 `objective_rounds.jsonl`：豁免已覆盖哈希漂移，但每次仍要确认 `state_artifact_drift` 披露条目与事实一致。

## 不得重复

- 不重做已完成的同类项目研究和版本踩坑复盘。
- 不重复搭建真实截图 intake、评测、数据集构建、preflight 和受控训练入口。
- 不用 fixture/mock 填充真实独立覆盖。
- 不在 learning-first 下发送真实键鼠输入。
- 不覆盖失败证据、历史报告或用户未提交工作。
- 不要把 `github_sync.json`、`.gitignore` 这类生命周期状态文件的内容哈希重新钉成必需证据；也不要用 `*token*` 这类无锚定子串通配写忽略规则（会静默吞掉源码文件名）。豁免只覆盖“哈希相等”，文件缺失或未登记哈希仍失败关闭。
- 不要为了清理 `git status` 而删除、移动或 `git clean` 本地产物；忽略只改变 git 可见性，处置方式由用户决定。
