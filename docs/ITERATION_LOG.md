# 迭代日志（做 → 评 → 调）

> 记录方式约定：每轮给出 **动作 / 预期 / 实际 / 评分 / 调整**。
> 评分维度固定为：**正确性**（是否达成目标、指标数值）、**可复现性**（同 seed 重跑是否一致）、
> **代价**（步数、墙钟、单帧耗时、磁盘/显存）、**稳健性**（扰动/状态变体/分辨率下是否退化）。
> **失败与较差路径一律保留**，注明根因，便于对比收敛。
> 所有数字均来自本机真实运行（RTX 3060 Ti / Python 3.12 / Win11），命令见各轮"复现"。

---

## 轮次 0：基线建立

- **动作**：调研 7 个活跃同类项目（见 `docs/RESEARCH.md`）；确定架构分层
  capture / perception / cognition / action / memory / runtime / gui + 合成环境 mockgame。
- **预期**：找到可借鉴设计与技术空白。
- **实际**：确认 5 个项目均无神经网络决策、均无主线推进/自由开箱/视觉锄大地；
  确认本机已有 torch+cu126、opencv、RapidOCR、PySide6+qfluentwidgets，无需联网装依赖。
- **评分**：正确性=高（结论均有源码路径证据）；代价=3 个并行调研代理约 50 分钟。
- **调整**：把"合成环境可端到端验证"列为第一优先级——没有它，后续所有验证都无从谈起。

## 轮次 1：神经网络链路自检（不依赖游戏）

- **动作**：实现 PilotNet（残差 CNN，多标签头 + L2 embedding 头）、数据集/增强、训练、
  OOD（Deep kNN + Mahalanobis + 温度标定）、ONNX 导出、推理运行时；写 `scripts/smoke_uinet.py`
  用合成几何图案数据集自检。复现：`python scripts/smoke_uinet.py`
- **预期**：训练收敛、开集拒识有效、ONNX 与 torch 一致、GPU 推理 <60ms。
- **实际（首轮，失败）**：
  1. `TypeError: only 0-dimensional arrays can be converted to Python scalars` ——
     11 点插值 AP 写法把数组强转标量。根因：`np.interp` 返回数组。
  2. `UserWarning: Converting a tensor with requires_grad=True to a scalar` —— 温度标定对带梯度张量取 `.item()`。
  3. 加载 checkpoint 时 `size mismatch for cls_head.weight: [7,288] vs [24,288]` ——
     **根因：`save_checkpoint` 里 `**extra` 把 TrainConfig 覆盖写进了 `config` 键**，模型配置丢失，
     `num_labels` 回落默认 24。这是本轮最严重的 bug。
  4. ONNX 导出失败 `No module named 'onnxscript'`（torch≥2.9 默认 dynamo 导出器）。
- **调整**：AP 改 PR 曲线下面积并补 (0,1) 起点；温度取 `.detach()`；
  `save_checkpoint` 保留键不可被 extra 覆盖 + `load_checkpoint` 从权重形状反推结构；
  ONNX 显式 `dynamo=False` 回退 TorchScript 导出器。
- **实际（修复后）**：闭集 val acc=1.000、macro-F1(top1)=1.000、mAP=1.000；
  开集（留出 cls5）**AUROC=1.000、FPR95=0.000**，in 均值 0.079 vs out 均值 0.728；
  留出类被正确拒识（ood=0.723 > 阈值 0.420）、纯噪声/伪造网页被正确归类为 `unknown`（game_frame=False）；
  ONNX 与 torch top1 一致；**CUDA 推理 P50=8.11ms / P95=9.84ms**（预算 150ms）。
- **路径对比（保留）**：
  | 路径 | 单帧推理 | 结论 |
  |---|---|---|
  | ONNX + CPU EP | 192.0ms | 淘汰（慢 24 倍） |
  | Torch + CUDA | 8.1ms | **采用** |
- **评分**：正确性=高；可复现性=高（seed 固定）；代价=训练 56s/6 epoch（小数据）。
- **教训**：OOD 阈值**不能**用配置默认值无条件覆盖标定值——曾因此把标定出的 0.41 覆盖成 0.72，
  导致留出类无法拒识。已改为 `ood_threshold=None` 表示"用标定值"。

## 轮次 2：界面图连通性

- **动作**：手写 24 界面 YAML + Floyd 全源最短路；跑连通性检查。复现：`python scripts/build_screen_graph.py`
- **预期**：任意两界面可达。
- **实际（失败）**：`dialog` 无法到达 `world`、`battle`/`loading` 是孤岛（252 组不可达对）。
  根因：游戏里存在大量**被动转移**（对话结束回世界、战斗胜利、加载完成），
  它们不是"点某个控件"造成的，界面图里若没有边就会断连。
- **调整**：引入 `passive: true` 边。
- **实际（第二轮，新失败）**：被动边被 Floyd 当成廉价捷径，规划出
  `world > interact_prompt > reward_popup > sign_in` 去签到——语义荒谬。
  根因：被动边代表"会自然发生"，不代表"我能主动选择到达"。
- **调整**：`ScreenGraph.PASSIVE_COST_FLOOR = 3.0`（被动边最低代价），
  并让规划器走被动跳时执行该界面的"推进动作"（自环边/wait）而非找不存在的控件。
- **实际（第三轮，新失败）**：specs 用 `'*'` 表示"点击后落点取决于上下文"（战斗胜利点空白、过场跳过），
  生成器把这些边整条丢弃 → `battle_victory` 只剩被动边 → 规划器在胜利界面干等卡死。
- **调整**：`click_*` 的 `'*'` 落成主动边（默认落点 world，真实落点由识别层观测后重规划）；
  `auto` 类落成自环等待边。
- **结果**：20 个可导航界面两两可达；关键路径语义正确
  （`world>phone_menu>sign_in` cost 2.0、`battle>battle_victory>world` cost 4.0）。
- **评分**：正确性=高；代价=3 次返工，但每次都由校验脚本的硬数据触发，非主观判断。

## 轮次 3：识别层（模板匹配）

- **动作**：金字塔模板匹配 + OCR 封装 + 素材库；写 `scripts/diagnose_perception.py` 逐界面量化。
- **实际（诊断数据）**：
  1. `cutscene/bar_black_top`（1920×130 纯黑条）在**所有**界面 score=1.000。
     根因：`TM_CCOEFF_NORMED` 分母含模板方差，零方差时返回值无意义。
  2. mail/assign/sign_in/daily_training 的 `title`、`btn_back` 互相 score=1.000（共用面板骨架，像素完全相同）。
  3. 全库 140 模板匹配 582~948ms/帧。
- **调整**：
  - 零方差模板自动改用 `TM_SQDIFF_NORMED`（score=1-sqdiff）；
  - 面积 >5% 帧的模板不参与批量界面判别；
  - 新增**自动素材判别力审计**：跨界面实测每个锚点，IDF 软降权 + 硬剔除(>3 界面) + 自动派生排斥锚点。
- **实际（审计第一版，过度剪枝）**：硬剪枝把 `world` 的锚点清空（world/main_menu/interact_prompt 共享 HUD）。
  根因：共享骨架的界面族里，"公共锚点互相命中"是语义事实，硬剪枝等于删掉整个界面。
- **调整**：改为 IDF 软降权（下限 0.15）+ `exclude_templates`（用对方独有锚点反证）+ 只硬剔除 >3 界面者。
  审计结果：硬剔除 14、软降权 28、零方差 2。
- **评分**：正确性=中→高；代价=匹配耗时仍 ~550ms/帧（全库），收窄候选后 ~200ms。
- **保留的较差路径**：纯硬剪枝（清空 world）；ORB 特征匹配兜底（1.12x 缩放下失效，改 SIFT 后通过）。

## 轮次 4：端到端（合成环境）——模板+OCR 基线路径

- **动作**：`scripts/run_e2e.py` 让机器人真玩合成环境，量化四维度。复现：`python scripts/run_e2e.py --task daily`
- **实际（第 1 次）**：崩溃 `AttributeError: 'AssetStore' object has no attribute 'start_run'` ——
  装配层把 AssetStore 传给了 Engine 的 ExperienceStore 位置参数。调整：字段改名 `experience` 消除歧义。
- **实际（第 2 次）**：崩溃 `TypeError: Object of type function is not JSON serializable` ——
  **根因（严重）**：`Action.key()` / `Action.wait()` 两个 staticmethod 与同名字段冲突，
  类体内后定义的方法覆盖了字段默认值，每个 Action 实例的 `a.key`/`a.wait` 变成函数对象。
  调整：工厂方法改名 `press()` / `wait_for()`，并加参数化回归测试断言"任何字段不得是 callable"。
- **实际（第 3 次）**：识别准确率 8%，界面分布 23/25 步是 `cutscene`。
  根因：轮次 3 的零方差黑条误检（当时尚未修）。修复后重跑。
- **实际（第 4 次）**：未知率 72%。根因（死锁）：界面被判 unknown 后，模板候选集用 unknown 的邻居收窄 →
  空集 → 永远认不出任何界面。调整：候选集为空回退全库 + 上一步 unknown 时搜索半径 +2。
- **实际（第 5 次）**：未知率 57%，`assign→unknown`。离线诊断保存的未知帧后发现：
  帧是**点击领取之后**的派遣面板（按钮变"已领取/已派遣"、槽位"派遣中"），
  而模板只覆盖导出时的领取前状态——**同一界面的多视觉状态**问题。
  且公共骨架的退化匹配(score=1.0)掩盖了"其实没认出"，使基于模板分数的歧义判据失效、OCR 未被触发。
- **调整**：① 引擎加**二次感知**：估计置信度 < 0.55 或 unknown 时强制 OCR 复核再估计；
  ② 关键词改用状态无关文字（面板标题 + 领取后状态词）。
- **实际（第 6 次）**：**未知率 0%**，识别准确率 57.6%，仍败于 `assign→mail`
  （领取后派遣面板无模板命中，mail 的列表项模板在其上误命中，OCR 互斥关键词未覆盖该 ROI）。
- **评分**：正确性=**不达标**（daily 目标 1/4）；稳健性=中（状态变体是硬伤）；代价=2.1s/步（OCR 触发率 97%）。
- **结论与切换**：模板+OCR 路径在"状态变体界面"上**连续两轮无明显改善**（57.1% → 57.6%），
  按既定规则切换到备选路径：**神经网络路径**（整帧语义，天然对状态变体鲁棒）。
  两条路径的对照数据保留在 `data/reports/e2e_baseline_daily_*.json`。

## 轮次 5：神经网络路径（进行中）

- **动作**：从合成环境导出 2160 帧 / 24 类 / 271 多标签帧数据集（1920×1080，含亮度/噪声/JPEG/位移/遮挡扰动）；
  训练 PilotNet（25 epoch，自动留出 15% 类做开集评测）。复现：
  `python -m mockgame.dataset_export` 等价于 `astralpilot dataset`；`astralpilot train`。
- **预期**：闭集 acc ≥ 0.95、开集 AUROC ≥ 0.9；e2e 识别准确率显著高于基线路径；单帧 NN ≤ 15ms。
- **实际**：训练中（checkpoint 持续更新）。完成后回填指标并跑 `--nn` 对照。
- **待办**：若 NN 路径仍败于状态变体，则补"状态变体数据集"（对同一界面执行领取/签到等动作后再采样）。

## 轮次 6：颜色通道序（用户指出的历史坑）

- **用户反馈**：以往多次截图"颜色与实际游戏相反但结果却正确"。
- **动作**：全链路审查 BGR/RGB。发现 `WindowCapture._grab_printwindow` 里
  `arr[:, :, :3][:, :, ::-1]` 把 GetDIBits 的 B,G,R,A 内存序**又翻了一次**变成 RGB。
  隐蔽性解释：模板匹配走灰度、NN 训练与推理两端一致地错 → 识别结果看似正常，
  只有依赖色相的功能（小地图黄点找宝箱/红点找敌人/HSV 过滤）静默失效。
- **调整**：抽成纯函数 `dib32_to_bgr`（不再翻转）+ `looks_like_channel_swap` 检测器 +
  `scripts/check_capture.py`（色卡自校验 + 游戏开着时 mss/PrintWindow 交叉校验 + 存 PNG 供人工核对）+
  回归测试 `tests/test_capture_color.py`（含"通道翻转后必须检不到黄点"的反证用例）。
- **实际**：色卡 6 项全过；真实游戏窗口（UnityWndClass, 1920×1080）抓到战斗画面，
  人工（代理视觉）核对红色外套为红、蓝色能量环为蓝 → 通道序正确；
  mss 与 PrintWindow 交叉校验"通道顺序一致"。
- **评分**：正确性=高（有真实画面佐证）；稳健性=高（反证用例锁死）。

## 轮次 7：人类在场守卫（用户要求"不能抢"）

- **用户反馈**：必须识别游戏是否在前台、是否有人在操作，不能抢控制权。
- **动作**：`HumanPresenceGuard`：低级钩子 WH_MOUSE_LL/WH_KEYBOARD_LL 读注入标志位
  （`LLMHF_INJECTED`/`LLKHF_INJECTED`）区分真人与机器人自己的输入；
  真人活动 → 释放所有按住键 + grace 期内让出；游戏非前台/会话锁定 → 不发送输入；
  让出的步骤不计入卡死判定、不进 Q 学习。
- **为什么不用 pynput 监听**：低级钩子会同时看到注入事件，无法区分人与机器人；标志位是唯一可靠判据。
- **实际**：7 项单测通过（注入事件被忽略、物理事件触发让出、静默期后恢复、非前台让出、禁用时放行）。
- **评分**：正确性=高；代价=一个守护线程。

## 轮次 8：识别层"状态变体"与"共享骨架"两大陷阱

- **动作**：e2e 基线（模板+OCR）跑 daily；用 `diagnose_state.py` / 保存的未知帧离线复盘。
- **实际（逐次失败与根因）**：
  1. 未知率 72%：界面被判 unknown 后模板候选集用 unknown 的邻居收窄→空集→**死锁**。修：候选集空回退全库 + unknown 时搜索半径 +2。
  2. 未知率 57%：派遣面板**领取后**按钮变"已领取/已派遣"、槽位变"派遣中"，导出模板（领取前状态）全部失效；
     而公共骨架的退化匹配 score=1.0 掩盖了证据不足，OCR 未触发。修：**二次感知**（置信<0.55 或 unknown 时强制 OCR 复核）。
  3. 未知率 18%：复核仍沿用"上一估计界面"的 OCR ROI，读到空白区域。修：复核一律整屏 OCR。
  4. `assign→mail`：mail 的列表项模板在派遣面板误命中且模板证据"很强"。修：面板族标记 `needs_ocr`
     （审计自动派生：凡锚点跨界面命中者），每帧读标题 ROI；并给面板族加互斥关键词（派遣委托/派遣中/已派遣…）。
- **结果**：daily 识别准确率 8% → 25% → 39% → 57% → 62% → 81.5% → **98~100%**，未知率 72% → **0%**。
- **评分**：正确性=高（e2e 真值对齐）；代价=OCR 触发率从 100% 降到 5%（needs_ocr 只读小 ROI）。
- **保留的较差路径**：基于"模板最高分<0.9"的歧义判据（被退化匹配欺骗，失效）；
  硬剪枝审计（清空 world，失效）；仅靠按钮文字关键词（状态变体下失效）。

## 轮次 9：任务逻辑（每日实训的真实语义）

- **实际（失败 1）**：`'sign' ⊂ 'assign'` 子串碰撞，"打开签到"点成派遣图标。修：关键词只用中文全词 + 源码扫描回归测试。
- **实际（失败 2）**：sign_in 卡 34 步——`find_control` 按分数排序，标题模板"每日签到"与按钮"签到"同分，
  点到标题（无反应）。修：控件类型优先级 button>icon>text>title。
- **实际（失败 3）**：mail 领取后卡 31 步——返回边依赖被审计剪枝的 `btn_back` 模板，规划器"无可用动作"死等。
  修：为 back/close/confirm/continue 类按钮**额外生成与模板无关的比例坐标边**；任务侧把"找不到领取按钮"判为已完成并返回。
- **实际（失败 4，关键）**：合成环境实测「前往」是 loading 往返**空跳**，不会带你去做实训活动；
  活跃度 500 只能靠真实完成 战斗/宝箱/采集/传送/派遣。修：每日任务新增"完成实训活动"子目标，
  **委托内嵌的锄大地处理器**在世界里做活动（组合优于复制），完成后回面板领奖。
- **结果**：daily 目标达成 25% → 50% → 75%（签到/邮件/派遣达成；实训奖励取决于活动子目标预算）。

## 轮次 10：截图颜色通道序（用户指出的历史坑）与人类在场守卫（用户要求）

- **用户反馈 1**："之前的很多次获取截图都犯过颜色与实际相反但结果却正确的错误"。
- **实际**：`_grab_printwindow` 对 GetDIBits 的 B,G,R,A 内存序多做一次 `[::-1]` → 变成 RGB。
  隐蔽原因：模板匹配走灰度、NN 训练/推理两端一致地错 → 识别看似正常，只有色相逻辑静默失效。
- **调整**：纯函数 `dib32_to_bgr` + `looks_like_channel_swap` + `scripts/check_capture.py`
  （色卡自校验 / 游戏开着时 mss 与 PrintWindow 交叉校验 / 存 PNG 供人工核对）+ 反证回归测试
  （通道翻转后小地图黄点必须检不到）。真实游戏帧人工核对：红外套为红、蓝环为蓝 → 通道序正确。
- **用户反馈 2**："要识别游戏是否在前台、有没有人在操作，不能抢"。
- **调整**：`HumanPresenceGuard`：低级钩子读 `LLMHF_INJECTED`/`LLKHF_INJECTED` 区分真人与注入输入；
  真人活动→释放按键+grace 让出；游戏非前台/会话锁定→不发送；让出步骤不计卡死、不进 Q 学习。7 项单测通过。
- **另修**：后台/遮挡截图（M7A 的关键设计）——遮挡感知逐帧后端选择 + 最小化拒绝 + 每 N 帧交叉校验。

## 轮次 11：GUI 与工程化

- **动作**：PySide6+qfluentwidgets 七页签 GUI（仪表盘/任务/模型/标注队列/经验/设置/日志），
  事件总线跨线程桥接；offscreen 截图与 7 页签+5 步合成冒烟均通过（退出码 0，截图非空白、中文正常）。
- **实际修复**：offscreen 下中文字体缺失→加载 msyh.ttc；Mica 透明→offscreen 关闭；
  原生 QTableWidget 不走主题→换 qfluentwidgets TableWidget 等 6 项。
- **CLI**：`astralpilot {run,train,iterate,dataset,graph,selftest,diagnose,check-capture,gui,info}`。

## 轮次 12：四任务全量跑批暴露的两个结构性错误（识别准确率一度"虚高"）

- **动作**：第一次跑 `run_e2e --task all`（四个任务全量），而不是只跑 daily。
- **实际（失败 1，三个任务同时 0%）**：main_story / chest / farming 全部卡在
  `main_menu ↔ esc_menu` 震荡（各 18 帧），子目标"进入大世界"永不达成。
  根因有两层：
  1. 三个任务处理器都硬编码 `main_menu → press("esc")`，把**枢纽界面**当成了游戏内暂停菜单；
     实际 ESC 只会打开 esc_menu。
  2. 界面图把 mock 的 `'*'`（回到打开它的界面）一律落成 `world`，于是"在 esc_menu 按 ESC 回大世界"
     这条边是假的——真实落点是 main_menu，计划与观测长期不一致，配合 (1) 就成了死循环。
- **调整 1**：抽出 `tasks/common.enter_world()`（点「开始探索」，找不到就交回界面图寻路），三处统一调用。
- **调整 2**：生成器新增 `expand_star_back()`——`'*'` 返回边按"回到打开它的界面"展开成多条具体边
  （代价 +0.5：高于普通主动边所以不会被当捷径，低于 `PASSIVE_COST_FLOOR` 所以真需要返回时仍可规划）。
- **回归测试**：`tests/test_graph_conformance.py`（mock 真实转移必须在图里 / 返回边必须指向父界面 /
  任务层不得在 main_menu 按 ESC / 进大世界必须是 1 跳主动边）+ `tests/test_import_order.py`
  （顺带修掉一个潜在 ImportError：`tasks.base` 实导入 `cognition.navigator` 触发
  `cognition/__init__→planner→tasks.base` 循环，只有"任务层优先导入"的新入口才会踩到）。
- **实际（失败 2，修好死循环后才暴露）**：三个任务第一次真正走进大世界，识别准确率从 97~100%
  **暴跌到 9.6~15%**（daily 有 188 帧被判成 battle）。此前的高准确率是**假象**——机器人根本没到过 world。
  用 `scripts/diagnose_world.py` 把"认一认"从行为循环里剥出来单测，拿到硬证据：
  world 帧上 5 个锚点全是 1.000，却输给 battle 的**单个** `bar_enemy_hp=0.798`
  （`battle=0.559 vs world=0.459`）。
- **根因**：阈值口径不一致——判别力审计用固定 0.88 实测，运行时却按 kind 拍的逐模板阈值
  （icon 0.75 / text 0.68）接受匹配。落在 0.75~0.88 之间的跨界面误命中对审计**完全不可见**，
  于是既不降权也不进排斥表，运行时却真实参与打分。
- **调整 3（首选路径：标定而非剪枝）**：审计改用 0.60 探测阈值实测每个模板在每个界面帧上的最高分，
  再把阈值标定到"外来界面最高分 + 0.03"与"自家界面最低分 − 0.02"之间，写入
  `assets/templates/thresholds.yaml`（独立文件，重新导出素材不会丢），AssetStore 加载时套用。
  21 条标定成功；39 个模板"阈值分不开"→ 仍走 IDF 软降权/硬剔除（23 剔除、16 降权）。
- **调整 4**：排斥锚点的否决必须"强命中"（`fusion.exclude_min_score=0.90`）。
  弱误命中不足以推翻本界面的强锚点证据；审计也只把**强命中且唯一**的锚点当排斥锚点。
- **结果**：`diagnose_world` 6 个界面误判 1 → **0**；world 判定 conf 0.611，battle 1.000，map 1.000。
- **保留的较差路径**：
  1. 把审计阈值直接对齐运行时 0.82 → 硬剔除暴涨到 36 个（含 battle 的 bar_enemy_hp/skill1/skill2），
     重演轮次 8 的"过度剪枝清空界面"，**放弃**；标定阈值能在不丢锚点的前提下消除误命中。
  2. 只改聚合公式（top-2 → 多锚点累加）来"以多打少"：治标不治本，误命中仍会污染 Q 学习的状态键，**未采用**。
- **评分**：正确性=高（有 diagnose 的逐帧证据 + e2e 真值对齐）；可复现=高（审计与标定全自动、写入版本可控的 yaml）；
  代价=审计一次多花约 2 分钟（140 模板 × 23 帧 × 探测阈值 0.60）。

## 轮次 5 补：UINet 重训（分层抽样修复后）的真实成绩

- **动作**：修掉"验证集缺类导致导出分裂、按类分块"的问题（crc32 分层抽样，每类 11~14 张验证），
  20 epoch / batch 48 / 8 workers，CUDA，3785s。
- **实际**：闭集 val acc **0.9025**、f1_macro **0.986**、mAP **0.9988**（train acc 0.897，无过拟合）；
  开集（holdout = loading/login/story_complete 三类完全不给训练）AUROC **1.000**、FPR95 **0.000**、TPR95 0.943；
  OOD 温度 0.5、阈值 0.3919（在 236 in / 35 out 上标定），kNN bank 1890×384。
- **短板（如实记录）**：`interact_prompt` 逐类 acc 0.0 —— 它是 world 上的叠加层，
  网络倾向只报底层界面；融合层用 `primary`（叠加层优先）+ 模板证据补这一路，不依赖 NN 单独判定叠加层。
  其次 popup 0.55、world 0.76。参数量 7.79M。
- **保留的较差路径**：ONNX CPU 推理（P50 高于 Torch CUDA 的 8.1ms），仅作为无 GPU 环境的降级选项。

## 轮次 13：第一次真正在大世界里闭环（5 个连续暴露的错误 + 3.7 倍提速）

修掉轮次 12 的死循环后，机器人第一次走进 world——于是"锄大地/开箱/主线"这三条真正难的功能
在同一轮里连续暴露 5 个错误。每个都用逐帧证据定位，不做猜测。

- **失败 1（环境保真度）**：小地图**不随朝向旋转**（只有朝向扇形转），于是"从圆心量到的点角度"
  是绝对方位角，转向后误差不变 → chest 在 world 里原地转圈 **261 帧、开 0 个宝箱**，
  每步都是同一条 `转向目标 误差-108.4° -> -480px`。
  修：小地图按 heading 旋转（画面正上方 = 当前朝向，与真实游戏一致），扇形固定朝上；
  **并且把扇形画在实体点之前**——否则"对准即丢失目标"（目标点正好落在扇形里被盖住）。
  `mockgame.selftest` 的小地图几何检查改为断言"点角度 == 相对方位角(bearing_to − heading)"，
  5 个朝向下 Δ≤0.8°；参照物用敌人红点 BGR(70,70,235)（小地图里独一份，正是 Navigator 找敌人的颜色）。
- **失败 2（规划器语义）**：`interact_prompt`（按 F 交互的提示）被登记为叠加层，
  规划器第 1 优先级就是"关掉叠加层"，找不到 close 边就**盲点右上角 (1795,135)**，
  连点 56 次、每步 −0.70，任务处理器根本没机会运行。
  修：`ScreenNode.dismiss` 标志（叠加层"是不是该被关掉"），规划器跳过 `dismiss=False` 的层；
  生成器把 interact_prompt 标为不可盲关。它有 overlay 身份（`primary` 口径需要）但不是遮挡。
- **失败 3（审计与动作耦合）**：判别力审计把跨界面误命中的锚点从 `anchors` 剪掉，
  但候选模板集只由锚点构成 → **同一个模板往往正是该界面的可点控件**。
  `phone_menu/icon_sign` 被剪后，daily"打开签到"再也点不到，目标达成从 3/4 掉到 1/4。
  修：`candidate_templates()` 同时纳入出边模板；新增回归测试
  "每条出边的模板必须出现在本界面候选集里"。
- **失败 4（单帧审计的盲区）**：转过视角的 world 帧上 `map/warp4=0.817` 误命中（小地图传送点
  长得像地图图标），map=0.572 > world=0.519 → world 被判成 map；hint 又按上一帧收窄候选集，
  于是**连续 122 帧锁死在 map**、反复点地图返回键。
  修：审计改为**多状态变体实测**（world 4 帧 / interact_prompt 3 / main_menu 2，逐次改 heading 与位置）；
  把"只在自己界面出现且全变体命中"的标题锚点自动升级为 `required_anchors`（8 个界面：
  login/map/sign_in/popup/reward_popup/daily_reward/battle_victory/story_complete）；
  自家变体命中率 <60% 的判为**动态区域**并撤销锚点资格（`world/bar_compass` 随朝向滚动）。
  修完：8 个转向+走位变体帧误判 0，`diagnose_world` 6 界面误判 0。
- **失败 5（视觉伺服的收尾）**：到达目标后只会按 F。游戏不告诉你还差多远，
  差 1m 就永久空转——farming 连续 130 步 `harvest 已到达`、奖励 −0.2/−0.7、**0 采集 0 击杀**。
  修：到达后**按 F 与小幅前压交替**；敌人靠"贴上去"触发战斗所以只前压不按 F；
  每种目标各自计数（共用一个计数器会被"另一种目标不存在"清零，这正是它一直停在第 1 次的原因）。
  修完 60 步内：2 击杀（自动战斗 → 胜利 → 继续巡逻）+ 1 采集。
- **提速 3.7×**：帧早已归一化到逻辑 1920×1080，逐模板再做 5 档缩放搜索是重复劳动。
  `scales=[1.0]` 后 **931.5ms/步 → 251.5ms/步**（模板 869→161ms），四个任务识别准确率仍 100%。
- **度量口径修正（含我自己犯的错）**：e2e 的识别准确率原先拿 `primary`（叠加层优先）去比
  `truth.screen_id`，把"判对了叠加层"记成误识（main_story 假低到 11.6%）。
  我的第一版修正是个**恒真表达式**（准确率恒 100%，等于把指标废了），
  第二版才改对：`screen_id == truth or screen_id in truth_labels`。
- **任务配额**：`max_chapters` 99→3（合成环境剧情深度；曾导致通关后仍排"推进第4章"，
  目标已 100% 达成却报 failed）；farming 增加 `target_kills/target_harvests` 配额，
  计数取"视觉看到的"与"进度记录的"较大值（结算弹窗一闪而过会漏计）。
- **结果（4 任务全量，seed=0，1920×1080，模板+OCR 路径）**：

  | 任务 | 目标达成 | 步数 | 识别准确率 | 每步耗时 | 奖励 |
  |---|---|---|---|---|---|
  | main_story | **100%**（3 章全通：36 对话 / 28 战斗 / 3 过场 / 3 结算） | 267 | 100% | 215.5ms | +165.4 |
  | farming | **100%**（6 击杀 / 9 采集，配额 6/8） | 407 | 100% | 221.0ms | +363.2 |
  | chest | 9/10 宝箱，子目标 3/3、状态 success | 323 | 100% | 228.4ms | +264.8 |
  | daily | 3/4（签到/邮件/派遣达成；实训奖励差活动配额） | 282 | 100% | 251.5ms | +157.8 |

- **保留的较差路径**：单帧审计（漏掉动态误命中，本轮主因）；把审计阈值直接对齐运行时 0.82
  （硬剔除暴涨到 36 个、含 battle 的 skill1/skill2，重演轮次 8 的过度剪枝，放弃）；
  只改聚合公式"以多打少"（治标不治本，误命中仍会污染 Q 学习的状态键，未采用）；
  无条件套用"动态区域撤销锚点"规则（误杀 14 个静态锚点，含 dialog/box_main；
  改为只对真渲染了多变体的界面生效）。

## 轮次 14：两个"差一点"缺口的根因攻坚（chest 9/10 → 12/12，daily 3/4 → 4/4）

轮次 13 结束时 chest 差 1 个宝箱、daily 差实训奖励。本轮新增
`scripts/diagnose_task.py`（在 e2e 相同装配下逐步记录环境真值：玩家坐标/朝向、
剩余宝箱距离与可见性、活动计数、子目标与决策理由），用逐帧证据代替猜测。

- **chest 失败 1（环境保真度：双宝箱静默同开）**：诊断日志 #213/#214 两次点「开启宝箱」，
  chest_9 与 chest_5 同时在交互半径内——mockgame 的 `_do_interact` 立即置 `opened=True`
  并写 `_pending_chest`，动画 0.5s 内第二次交互**覆盖** pending：物理开了 10 个箱、
  结算与计数只触发 1 次（e2e 判 9/10）。真实游戏开箱动画期间角色锁定，不可能连开两个。
  修：`_do_interact` 在 `_pending_chest` 非空时返回无效动作。
- **chest 失败 2（探索无空间记忆）**：第 9 箱开完后剩余宝箱 32.7m 外——恰好越过
  小地图 30m 可见半径。旧探索是"走 0.8s + 转 32°"的反应式螺旋，没有任何覆盖记忆，
  机器人漂到世界边缘 x=238 后，前进被坐标钳制、转向反复，**沿边界震荡 ~100 步**
  直到 260 步探索预算耗尽（诊断日志末尾 60 步全是同一位置 ±76° 摆头）。
  修：Navigator 增加**航位推算 + 覆盖格 + 前沿探索**：
  - 里程计积分自己发出的指令（转角用在线校准的 px_per_deg，位移用速度×时长）；
  - **碰撞检测用整帧帧差**（地形随位置滚动；小地图帧差不行——空区域平移不改变小地图），
    指令前进 >1m 而帧差≈0 = 撞墙，不积分并把前方格标 blocked；
  - 覆盖标记用"格心距 ≤ r_eff = 小地图半径 − 格半对角线"的圆盘（cell 12m → r_eff 21.5m），
    保证标为已覆盖的格子里任意点都曾可见；
  - `explore()` 改为走向最近的未覆盖前沿格；朝同一前沿格连撞 3 次判不可达换目标。
- **中间态失败（第一版前沿探索仍漂到边缘）**：第一版覆盖标记是"踩到过格子即 visited"
  （cell 24m）。斜穿格角时格内远端距路径可达 34m > 30m——**藏着最后宝箱的格子被错标
  已覆盖**，前沿只剩外部未探索区，机器人再次走向世界边缘（实测 chest=10/12 但仍漂到
  x=238）。改为覆盖圆盘判据后：chest **12/12 全开**、326 步、e2e 判 PASS，
  末段位置回到出生区 (59,52)——前沿探索确实把机器人带了回去。
- **daily 根因 1（轮次 13 的结论是错的）**：当时记录"面板「前往」是 loading 往返空跳，
  必须先在世界里把活动做完"。本轮逐帧诊断推翻：世界活动（杀敌/开箱/采集/传送）跑满
  260 步 `daily_training_points` 恒为 0——**活跃度只来自面板逐条点「前往」（每条 +100）**，
  loading 往返结束时 env 给该条目记分。黄金路径 55 步拿 500 分正是这个路线。
  修：daily 实训阶段重写为 打开面板 → 逐条点「前往」×5 → 点「领取奖励」。
- **daily 根因 2（自欺标记）**：旧代码"点了领取按钮"就 `mark(daily_reward_claimed)`——
  按钮因活跃度不足禁用时点了无效，但子目标已判达成，e2e 3/4 假成功、状态 success。
  修：**只在观察到 daily_reward 界面或面板「已领取」状态时标记**（证据驱动，不信"点击已发出"）。
- **daily 根因 3（模板导出状态错）**：`assets_export` 用 `tasks_done=2` 渲染实训面板，
  btn_goto1/2 的模板图是灰色「已完成」钮，在新面板上永远匹配不中。改 `tasks_done=0`
  导出全「前往」态，重导出 141 模板并重跑界面图审计。
- **daily 加固**：完成态按钮没有模板素材，"无「前往」可点"的判定加 `_goto_clicks` 计数
  兜底（曾实测处理器返回 None 时策略层接管、差点把机器人带回 phone_menu）。
- **结果**：
  - chest e2e：PASS，`chests_opened=12(需10)`，326 步，识别准确率 100%；
  - daily e2e：PASS 4/4，**49 步（旧路线 282 步且失败，5.8× 步数削减）**，识别准确率 100%；
  - 新增回归：`tests/test_chest_and_odometry.py`（开箱锁/里程计积分/碰撞冻结/撞墙记账/覆盖圆盘，5 项）、
    `tests/test_daily_flow.py`（只信 env 真值的全流程集成，3 项）；全套 **60 项全过**；
  - mockgame 黄金路径 6 scenario 重跑仍全通关（开箱锁不影响脚本化路径）。
- **保留的较差路径**：
  1. 世界活动换活跃度（daily 旧路线）：合成环境语义不支持，260 步 0 分，**放弃**；
  2. "踩格即覆盖"标记：斜穿格角产生 34m 假覆盖，前沿探索失效，**放弃**，改覆盖圆盘；
  3. 调大探索预算硬顶（260→520）：不治本，螺旋仍可能永不回头，且真实游戏里等于双倍时间成本，**未采用**；
  4. 点击即标记完成（daily 旧实现）：产生"假成功"，比失败更危险（掩盖问题），**永久禁止**，已写进 daily.py 文档串。
- **评分**：正确性=高（两处修复都有逐帧真值证据 + e2e 环境真值判 PASS）；
  可复现=高（seed=0 确定性复跑一致；修复固化为 8 项新回归测试）；
  代价=诊断脚本一次性 ~300 行；前沿探索每步多 ~1ms 计算（160×90 帧差 + 格集合运算），可忽略。

## 轮次 15：神经网络融合"自我确认污染"（--nn 一度 0/4）

- **动作**：首次让 `--nn` 真正加载模型跑 seed=0 全任务（此前旧"NN"报告 `nn_ready=False`，
  模型加载失败静默回退成基线，故旧 NN 成绩是假象）。复现：`python scripts/run_e2e.py --task all --nn`
- **预期**：NN 路径不低于基线。
- **实际（失败）**：**0/4**（daily 75%/acc17%、main_story 0%、chest 6/10、farming 卡 battle 512 步）。
  误识集中在 `loading→network_error`、`login→unknown`、`world→interact_prompt`。
- **根因（两层自我确认）**：
  1. `fusion.perceive` 把 NN top 标签并入模板候选集 → NN 猜错时注入错误界面模板，
     这些模板误命中后又与 NN"互证"（三路一致率虚高 93.9% 而 acc 仅 59.7%）；
  2. 生产模型把 loading/login/story_complete 留作 OOD **未训练**，NN 在这些帧上自信猜错，
     而 `state.estimate` 的 NN 权重 1.15 最高、可推翻强模板+OCR。
- **调整**：① 候选集不再并入 NN 标签；② 强模板/OCR 保护——存在 template≥0.85 的候选时，
  NN 票只加给该候选，其余候选 NN 票清零（NN 辅助而非主导）。
- **实际（修复后）**：4/4 通过，但 acc 仍低（chest/farming ~27%）→ 暴露轮次 16 的叠加层幻觉。
- **保留的较差路径**：让 NN 主导融合（0/4）；用 NN 收窄模板候选（自我确认污染）。
- **评分**：正确性=0/4→4/4；代价=两次 e2e 全量；可复现=高（seed 固定）。
- 报告：`data/reports/e2e_nn_all_1794054704.json`（0/4）、`e2e_nn_all_1794055057.json`（4/4 低 acc）。

## 轮次 16：叠加层不得被 NN 单独"召唤"（acc 27% → 100%）

- **实际（失败）**：轮次 15 后 chest/farming acc ~27%，界面分布 `interact_prompt=261/242`、
  `network_error=7`——普通 world/loading 帧被 NN 幻觉出的叠加层抢占 primary。
  根因：world 锚点被 IDF 降权后 template<0.85 触发不了强保护，NN 自由投票召唤叠加层。
- **调整**：叠加层（overlay）进入 overlays 列表必须有**模板或 OCR 佐证**（>0.05），
  NN 单独不能召唤叠加层；真实叠加层（有模板命中）仍正常报告。
- **实际（修复后）**：**4/4 通过且识别准确率全部 100%**：daily 49 / main_story 87 /
  chest 327（12/12 箱）/ farming 306（6杀8采），NN≈10.8ms 真实参与，三路一致率 98.4%。
  与基线步数/准确率完全对齐。
- **路径对比（回答"哪条路径更优"）**：seed=0 下基线与 NN 均 4/4、acc 100%；
  NN 每帧多 ~11ms 推理，换来**开集拒识 + 对状态变体/未见画面的泛化**（基线无此能力）。
  纯菜单流程基线更便宜；需要自我判断/拒识时 NN 路径更优。两者现都正确。
- **回归锁**：`tests/test_nn_fusion_guard.py` 6 项（NN 不推翻强证据 / 不单独召唤叠加层 /
  真实叠加层仍报告 / 模板弱时 NN 仍辅助 / 转向校准收敛 / scan 接线校准）。
- 报告：`data/reports/e2e_nn_all_1794055356.json`。

## 轮次 17：seed=1 chest 漏箱归因（航位推算漂移）与已知局限

- **动作**：复跑 `run_e2e --task chest --seed 1`（基线）+ `diagnose_task --task chest --seed 1` 逐帧真值。
- **实际**：seed=1 稳定复现 **9/10 失败**（识别准确率 99.7%，故非识别问题）。轨迹末段
  `30m内=0、最近宝箱距离 63.7m→125.7m 单调增大`，真值位置一路走到世界角落 (238,219)，
  而里程计自估仅 (139,99.6) → **航位推算漂移 ~100m**，覆盖图与真实世界脱同步，
  前沿耗尽退化为螺旋后越走越远不回头。
- **根因**：`TurnCalibrator.observe` 全代码无调用点（samples=0），px_per_deg 默认 6.4 而环境
  实际 6.25（TURN_RATE=0.16°/px），70 次转向累积航向漂移 → 位置漂移。
- **调整（尝试）**：在 `scan()` 接线在线转向校准（观测航向差反馈 observe）。单测通过。
- **实际（尝试后，无改善）**：seed=1 仍 9/10，且校准 samples 仍=0——合成环境小地图玩家扇形
  是 alpha 叠加在深色底上，低于 player 颜色阈值（V≥200），`_estimate_heading` 恒返回 None，
  校准无法触发。可靠航向/全局重定位属较大 feature，超出本轮核心交付。
- **结论（按规则4 切换/记录）**：seed=1 记为**已知局限**（README 已注明），保留较差路径：
  ① 调大探索预算（轮次14 已否决，不治本）；② 仅接线转向校准（因航向检不到而不触发，无改善）。
  默认 seed=0 基线与 NN 均 4/4、acc 100%、可复现。
- 报告：`e2e_baseline_chest_1794054740.json`、`e2e_baseline_chest_1794055246.json`；轨迹 `data/_task_trace.log`。

## 轮次 18：seed=1 漏箱闭环（预算记账根因）+ 全量回归 + 真实游戏截图人工确认

- **任务**：把轮次 17 的"已知局限"验证闭环；双路径全量回归；真实游戏截图链路人工确认。
- **步骤 1（修 stale 测试）**：动作=修正前沿代价加入 α 后未同步的旧单测，并新增 α=1 回归测试与
  预算余量测试。预期=全绿；实际=**68 项通过**。
- **步骤 2（根因再归因）**：动作=复跑 chest 5 种子。预期=α 修复后 5/5；实际=**2/5**，且失败种子
  **12 箱全开却 status=failed**（`e2e_baseline_chest_verify_current_1794763558.json`）→ 根因不是漂移而是
  **预算记账口径**：子目标 max_steps=260+60=320 计"全部步"，explore 预算 260 只计 world 步；
  seed=1 打断 ~70 步使 320 上限先触顶。修正=+200 余量（chest.py）+ config engine 默认对齐 600/600/900。
  实际=**5/5**，开箱=[12,12,12,11,12]，步数=[326,465,333,332,321]
  （`e2e_baseline_chest_fix_budget_1794763980.json`）。
- **步骤 3（死钩子）**：发现 engine 从不调用 `task.on_finish` → 四任务 metrics 全部丢失；补生命周期调用。
  实际=NN 回归报告出现 navigator/chests 指标与新增 frontier 字段。
- **步骤 4（全量回归）**：baseline 与 NN 各 **4/4**、acc 全 100%；NN 三路一致率 51.0–98.4%（真实参与），
  NN 开销 15.5–33.2ms/帧（`e2e_baseline_all_regress_base_1794764146.json` / `e2e_nn_all_regress_nn_1794764249.json`）。
- **步骤 5（真实游戏人工确认）**：check_capture 对 live StarRail.exe（UnityWndClass 1920×1080）通过；
  WARN"蓝>红"经 `data/_capture_check.png` 人工确认=登录界面列车星云本就蓝紫调，中文"点击进入"/版本号清晰
  → 通道序正确。**未发送任何输入**。
- **步骤 6（GUI）**：headless smoke 7 页 + QThread worker 通过；`data/gui_preview.png` 人工确认
  （Fluent 暗色：仪表盘/任务/模型/标注队列/经验/设置/日志）。
- **评（四维度）**：正确性 chest 5/5 + 双路径 4/4；可复现性=单 run 确定但**重复实验未跑**（轮次 19 暴露）；
  代价=seed=1 465 步 vs 全箱后仅需 ~200 步 → 早停假设；感知 acc 100% / 未知 0%。
- **保留的较差/被否决路径**：① α=0 纯贪心前沿（seed=1 射线远征漏箱）；② +60 打断余量（上限先于预算触顶，2/5）；
  ③ **前沿耗尽早停**：被证据否决——seed=0 终局 visited=93/400、frontier=[4,3] 未耗尽却已 12/12 开箱，
  条件永不触发；且 chests_total 对决策层不可见（防作弊），不存在安全早停信号。预算仍为唯一停止条件。
- **交接**：repeat18（5 种子×2）**9/10** → 轮次 19 攻坚可复现性。

## 轮次 19：可复现性闭环（repeat18 9/10 → repeat19 10/10 且同种子一致）

- **步骤 1（归因）**：repeat18 失败 run（seed=2 rep1，481 步）逐 run 指标：dialog=234 帧、policy=240、
  loop_repeat −161.6。根因二：① chest/farming 无 dialog/cutscene 分支 → 落给 Q 策略空转；
  ② `engine.seed` 配置键不存在 → `random.Random(None)` 用 OS 熵 → 每次探索不同。
  预期：补齐分支+固定种子后同种子步数一致；实际：见步骤 3。
  （曾假设"共享经验库串扰"，读 run_e2e.py:285 证伪：multi 模式早已按 run 隔离 DB。）
- **步骤 2（修改）**：common.py 新增 advance_dialog/skip_cutscene；chest/farming/mainstory 统一接入；
  config 默认 `engine.seed=0`；新增 tests/test_dialog_interrupts.py。pytest 70 项全过、selftest 全过。
- **步骤 3（验证）**：repeat19（chest 5 种子×2，jobs4）：**10/10 通过、可复现性"一致"**，
  steps=[353,353,360,360,365,365,359,359,357,357]、开箱=[12,12,12,12,12,12,11,11,12,12]，
  acc 99.9%、427ms/步（`e2e_baseline_chest_repeat19_1794765549.json`）。
- **评分**：正确性 10/10（repeat18 9/10）；可复现性 同种子×2 全一致（repeat18 3 种子不一致）；
  代价 平均 358.8 步 vs 343.8（+4%，dialog 确定性推进换掉随机空转，值得）；感知 acc 99.9% 持平。
- **保留的较差路径**：repeat18 的"Q 策略兜底 dialog"（不可复现、烧步数）；"共享 DB 串扰"假设（证伪）。

## 轮次 20：小地图双约定 + 转向校准双源观测（samples 0 → 26–43）

- **步骤 1（归因）**：真实游戏小地图为 north-up（RESEARCH §4.1 源码证据：实体点=绝对方位、扇形随 heading 转），
  但合成渲染器与 selftest 都按 heading-up 写死；且玩家扇形颜色阈值 `((0,0,200),(179,60,255))` 与实际混合色
  HSV≈(32,95,171) 不匹配（V≈171<200）→ heading 恒 None → 校准 samples=0。
  预期：双约定 + 在线判别 + 双源观测后，两种约定都能触发校准；实际：见步骤 3。
- **步骤 2（修改）**：`env.minimap_north_up` 默认 True；`render_minimap` 按约定旋转扇形/实体点；
  Navigator 新增 `convention` 在线判别（扇形转角 vs 距离匹配静态点方位漂移）并在 north 时把绝对方位换算相对；
  TurnCalibrator 双源观测（north 用扇形 heading 增量、heading 用 −Δbearing）；玩家颜色阈值改 `((20,60,140),(45,140,215))`；
  新增只读颜色采样 `perception/color_calib.py` + `scripts/calibrate_colors.py`（不发送任何输入）；
  selftest 双约定循环；新增 `test_minimap_conventions`(3)/`test_color_calib`(3)。**pytest 76 全过、selftest 全过**。
- **步骤 3（验证）**：
  - north-up 默认：base **4/4** + nn **4/4**，screen_acc 全 1.0、unknown 0；chest conv=north samples=43 ppd6.33、farming samples=40 ppd6.20。
  - heading-up 对照：chest **5/5**，conv=heading 全部在线判别成功，samples 26–36（**>0，双源校准生效**），ppd6.13–6.30（`e2e_baseline_chest_r20head_1794767246.json`）。
  - 可复现性 repeat20（north-up chest 5×2）：**10/10、同种子×2 一致**，
    steps=[356,356,366,366,362,362,350,350,342,342]、开箱=[12,12,13,13,13,13,11,11,12,12]（`e2e_baseline_chest_repeat20_1794767162.json`）。
- **评分**：正确性 north-up 双路径 4/4 + heading-up 5/5 + repeat20 10/10；可复现性 同种子×2 全一致；
  校准 samples 0 → 26–43（两约定均触发）；代价 76 测试 + 只读采样工具，无新增运行期开销。
- **保留的较差路径**：① 单一 heading-up 假设（与真实游戏不符，弃）；② 旧玩家颜色阈值（V<200 永不命中→samples=0，修正）；
  ③ 测试把 BGR 阈值套到 HSV 通道的 bug（连通域 + diff=0 证伪"邻居点/主线标记重叠"假设后定位，修）。

## 轮次 21：回归门禁基线漂移闭环（daily 49→50 归因 + 重锁基线）

- **步骤 1（归因）**：`scripts/regression_test.py --both --lock-baseline` 首跑判失败：
  `daily: steps 50 != baseline 49`（`data/_regression_lock21.log`，双路径同漂移）。
  对照实验排除经验库影响：dbgA 共享库 / dbgA 全新库 / dbgB 三次 daily 均 50 步且环境真值全达标
  （`data/_dbg21/e2e_baseline_daily_dbg*.json`）。逐报告对比定位：r20base（49 步）→ bugfix5final（50 步），
  `daily_training` 屏帧数 8→9，其余界面分布一致；两份报告 truth_progress 完全相同
  （11/11 子目标、500 活跃度、签到/邮件 5/派遣领取+重派/实训奖励全达标）。
  根因：11-19 完成判定修复在 `astralpilot/tasks/daily.py:181` 新增「实训活跃度已确认达标」确认等待步
  （不再在生成点击动作时即标记完成），+1 步是正确性修复的确定代价，非回归。
- **步骤 2（修改）**：`scripts/regression_test.py:25` `BASELINE_STEPS["daily"] 49→50`，
  注释改引 bugfix5final 报告（`e2e_baseline_all_bugfix5finalbase_1795064868.json`）；
  `--lock-baseline` 帮助文本同步；README 基准表 daily 49→50 并注明归因。
  测试无需改动（`tests/test_regression_script.py` 全部动态引用 `regression.BASELINE_STEPS`）。
- **步骤 3（验证）**：
  - `python -m pytest tests -q`：**369 项全过**（含回归脚本 24 项：隔离/报告校验/漂移拒绝/默认放行）。
  - `python scripts/regression_test.py --both --lock-baseline`：**passed=True**，
    baseline 与 nn 均 4/4、steps=50/87/356/365、screen_acc=1.0、unknown=0.0
    （`data/regression/run_1795288869780601900_2jtlw0gu/summary.json`；
    daily wall 59.22s/55.64s，chest 86.06s/89.0s，farming 94.11s/94.32s）。
- **评分**：功能跑通（门禁双路径通过）；稳定（5 次独立 daily 运行均 50 步：bugfix5×2、dbg×3、lock×2）；
  可复用（基线常量化、测试动态引用）；报错闭环（漂移→归因→重锁→复跑通过）。
- **保留的较差路径**：直接回退 daily.py 修复以凑旧 49 步（牺牲正确性保数字，弃）；
  把 50 步归因于经验库污染（dbgA 全新库对照证伪，弃）。

## 轮次 22：自我训练首次真实闭环（81 伪标签，2160+81→2241）

- **步骤 1（基线/缺陷）**：验收前两库 `model_versions=0`、无 iteration 产物，自我训练从未真实执行；
  `iterate --dry-run` 实测 pending=81、阈值=40、experience_rows=393、q_rows=106。首次合并只得到 81 张，
  根因是导出 CSV 的 `images/xxx.png` 被再次拼到 `images/` 下，2160 张基础图全部复制失败且异常被静默跳过。
- **步骤 2（修改）**：`astralpilot/learning/selfimprove.py:121` 同时接受导出器前缀与旧裸文件名，
  保留 `is_relative_to(images)` 越界保护；失败计数写入 `base_copy_failed` 并告警；
  `tests/test_selfimprove.py:291` 新增前缀布局/遍历越界测试。修复后合并集实测 **2241 张=2160 base+81 pseudo**。
- **步骤 3（真实训练）**：`python -m astralpilot.cli iterate --force --epochs 10`，GPU 训练 5275.92s，
  `accepted=true`、`rolled_back=false`；train=1958、val=283（21 类，3 类留作开集），实际闭集 train/val=1714/246。
  val acc **0.92373→0.93902**、loss **0.10635→0.09360**、mAP **0.98361→0.99029**；
  macro-F1 **0.97624→0.97334**（下降 0.00290）；开集 AUROC **1.0→1.0**、FPR95 **0.0→0.0**，
  OOD bank **1890→1960**、阈值 **0.2863→0.2739**。原始报告：`data/_iterate22.log`。
- **步骤 4（事务/产物验收）**：`model_versions=1`（版本 `20261122-050318`，dataset_size=2241，
  val_f1=0.97334）；81 条标注全部 consumed、pending=0；`uinet.pt/uinet_best.pt/uinet.onnx/uinet_ood.npz/train_report.json`
  均存在且哈希相对备份全部变化；回滚备份保留。`iterate --dry-run` 复跑确认 ready=false。
- **步骤 5（新模型回归）**：`python scripts/regression_test.py --both --lock-baseline` **passed=True**；
  baseline/nn 均 4/4、steps=50/87/356/365、screen_acc=1.0、unknown=0.0；
  NN wall=42.60/13.71/76.77/77.35s。报告：`data/reports/regression_post_iteration22/run_1795488193384376500_q3mk81es/summary.json`。
- **步骤 6（数据污染审计）**：2241 张全部可解码、2104 个唯一 SHA256；实际 `UiDataset` 划分存在
  **10 个重复哈希组、13/246 验证行**跨 train/val。泄漏子集 13 张 top1 全对；去重后 233 张，
  新模型 acc **0.93562** vs 旧模型 **0.92704**（+0.00858）、top1 macro-F1 **0.91861 vs 0.90642**、
  macro-F1 **0.97300 vs 0.97054**、mAP **0.99029 vs 0.98861**，提升仍成立但验收指标确有泄漏。
  证据：`data/reports/iteration22_dedup_eval.json`。
- **报错闭环**：① `sqlite3.OperationalError: no such table: pseudo_labels`——验收脚本误猜表名，改查实际 `labels` 表后通过；
  ② 接受原因 `f1=None`——读取键名与训练报告不一致，改兼容 `f1_macro/f1_macro_top1`（`selfimprove.py:283`）并补两项测试；
  ③ 新测试 `acc=0.93902 < 0.94` 被回归门禁正确拒绝——测试数据改为可通过门禁的 0.97，未削弱门禁；
  ④ 审计脚本 `cv::findDecoder ... can't open/read file`——裸文件名路径拼错，按 `images/` 回退后 2241/2241 解码；
  ⑤ 审计脚本 Windows 路径 `unicodeescape ... truncated \xXX escape`——改用 `Path` 后复评成功。
- **验证**：`python -m pytest tests/test_selfimprove.py -q` **76 项通过**；`python -m pytest tests -q` **373 项通过**。
- **评分（满分 10）**：**9.0**。功能跑通（10）：真实训练/接受/落库/回归全通过；稳定（8）：373 测试+双路径 8/8，
  但真实自训练只完成 1 轮且发现数据泄漏；可复用（9）：CLI、事务回滚、前缀/越界/F1 回归测试齐备；
  报错闭环（9）：5 个实测错误均定位并复跑，数据泄漏已单列下一轮而非掩盖。
- **保留的较差路径**：只训练 81 张（基础图路径双拼，弃）；回退 daily 正确性修复凑旧步数（弃）；
  把含重复样本的 val acc 当无污染结论（弃）。下一轮只修**按内容哈希分组的 train/val 划分**并重训。

## 轮次 28：模型对比报告绑定检查点身份

- **动作**：`scripts/compare_uinet.py::load_model()` 在每次公平对比时记录检查点 SHA256、字节数、mtime、epoch 与内嵌验证指标；`tests/test_compare_uinet.py` 验证元数据可识别检查点替换。复现：`python -m pytest tests/test_compare_uinet.py -q`。
- **根因**：旧报告 `iteration23_compare_interim.json` 写入于 11:13:11，而候选检查点随后在 12:10:32 和本轮继续更新；报告只有路径和指标，无法发现其对应的是过期模型。
- **实际**：修复后 Ruff 通过；元数据测试 `2 passed in 2.66s`；全量回归 `398 passed in 80.18s`。当前候选检查点 epoch=11、SHA256=`fee57edf1c963daac02e86132686521c28702e91c566cb3ac91498d65a366225`，同一内容分组验证集 train=1649、val=311、跨 split 重复=0。
- **闭集对比**：候选 loss `0.087578→0.078575`、macro-F1 `0.972972→0.976737`、micro-F1 `0.967922→0.973352`、mAP `0.990291→0.998602`；但 acc `0.951768→0.945338`、top1 macro-F1 `0.920399→0.911566`。报告：`data/reports/iteration23_compare_epoch11_current.json`。
- **评分（满分 10）**：**9.0**。功能跑通（10）：报告可自动绑定检查点；稳定（9）：398 项回归通过且两次真实对比均落盘；可复用（9）：所有后续 old/new 比较自动获得身份信息；报错闭环（10）：过期报告根因已定位，新增 F401 已删除并复跑通过。
- **现存问题**：轮次 23 仍在训练，`uinet.pt/uinet.onnx/uinet_ood.npz/train_report.json` 尚未生成，故本轮 `open_set=null`，不部署候选模型。

## 轮次 29：真实截图语料去重审计与非 battle 门禁

- **动作**：新增 `scripts/audit_real_corpus.py`，按 SHA256 去重真实截图，复用 `verify_real_mode.run_real_perception()` 的模板/OCR/UINet 只读感知，将唯一帧分为 battle、non_battle_candidate、unknown，并输出非 battle 候选数量门禁；新增 `tests/test_real_corpus_audit.py`。复现：`python -m scripts.audit_real_corpus --data data/reports --pattern 'iteration2[45]*/**/before.png' --min-non-battle 1 --nn-device cpu --out data/reports/iteration29_real_corpus_audit.json`。
- **实际**：现有 5 份真实截图 SHA256 完全相同；审计得到 files_seen=5、unique_frames=1、duplicate_frames=4、battle=1、non_battle_candidate=0、unknown=0，门禁 `passed=false`，总墙钟 5072.637ms。唯一帧由 `real/battle/wave_counter` 以 score=1.0 判为 battle；UINet 对该真实帧输出 `known=false`、ood_score=0.4862，说明当前模型仍缺少真实战斗适配。报告：`data/reports/iteration29_real_corpus_audit.json`。
- **成功路径**：`--min-non-battle 0` 复跑门禁 `passed=true`、退出码 0、墙钟 4916.188ms，证明 CLI 成功/失败退出语义均有效。报告：`data/reports/iteration29_real_corpus_audit_relaxed.json`。
- **外部阻塞**：尝试 `verify_real_mode --capture-only --background` 新采帧时得到 `GameWindowNotFoundError: 未找到游戏窗口`；根因是游戏当前未运行，不是代码异常。本轮没有连接游戏或创建输入控制器。
- **报错闭环**：① 测试把模块当函数调用，`TypeError: 'module' object is not callable`，改为 `audit_real_corpus.audit_corpus()` 后通过；② 非法宽高比测试误用 1280×720（本身是 16:9），改为 1024×768 后通过；③ 游戏窗口缺失改为离线语料审计路径，未尝试输入或绕过前台/窗口检查。
- **验证**：Ruff `All checks passed!`；聚焦测试 `3 passed in 1.32s`；全量回归 `401 passed in 87.93s`。
- **评分（满分 10）**：**9.0**。功能跑通（10）：去重、分类、门禁和报告均真实执行；稳定（9）：401 项回归通过；可复用（9）：目录/文件输入、SHA256 分组、只读感知均可复用；报错闭环（9）：两项测试错误已修复复跑，游戏缺失作为外部阻塞明确记录。
- **现存问题**：真实语料仍只有 1 个唯一 battle 帧，非 battle 负样本为 0；不能据此宣称真实模板误报率或 NN 真实场景泛化。

## 轮次 30：模型页迭代按钮离线交互与失败恢复

- **动作**：在 `tests/test_gui_task_controls.py` 增加 `FakeModelInfoWorker`、`FakeIterationWorker` 和 `model_page` fixture，完全替换真实模型加载与训练后端；新增按钮级测试，覆盖点击迭代、按钮禁用、重复点击拦截、worker 失败信号、错误文本显示和按钮恢复。
- **实际**：聚焦 GUI 测试 `4 passed in 2.31s`；带截图复跑 `4 passed in 3.13s`。测试断言 `ctx.improver.run_iteration` 从未调用。截图 `data/reports/iteration30_model_gui_failure.png` 为 1100×900 RGBA、56558 字节，视觉确认显示“迭代失败 / RuntimeError: simulated iteration failure”且“执行一轮自我迭代”按钮恢复可用。
- **全量验证**：`CUDA_VISIBLE_DEVICES="" python -m pytest -q --tb=short` 退出码 0；原始进度日志统计 `passed_items=402`、`percent_lines=6`。日志只有既有 ONNX Runtime 警告：请求的 `CUDAExecutionProvider` 不在当前可用 provider 列表，实际使用 CPU 路径，无测试失败。
- **评分（满分 10）**：**9.5**。功能跑通（10）：点击、拦截、失败提示和恢复均真实执行；稳定（9）：聚焦测试两次通过且 402 项全量回归通过；可复用（9）：假 worker 与 fixture 可用于后续模型页成功/失败路径测试；报错闭环（10）：首次 Edit 因 `old_string` 末尾换行未匹配而失败，改为单行替换后 Ruff 与测试均复跑通过。
- **现存问题**：本轮只验证 worker 失败路径，尚未验证成功报告渲染；没有启动真实训练或连接游戏。轮次 23 训练仍在运行，最终模型 artifacts 与开集对比仍未完成。

## 轮次 31：模型页迭代成功报告渲染与恢复

- **动作**：在 `tests/test_gui_task_controls.py` 新增成功路径测试，复用轮次 30 的假 worker 与 `model_page` fixture；点击迭代后发送固定成功报告，验证“已接受”状态、训练/标注/数据量/耗时文本、四项 previous/current 指标格式化、模型信息 worker 重启和按钮恢复。
- **实际**：聚焦 GUI 测试 `5 passed in 2.33s`；单测截图复跑 `1 passed in 1.95s`。测试断言真实 `run_iteration` 从未调用。截图 `data/reports/iteration31_model_gui_success.png` 为 1100×900 RGBA、73417 字节，视觉确认显示“已接受”、reason 和 4 行指标表。报告中的数值是 UI 测试夹具，不是模型性能结论。
- **全量验证**：`CUDA_VISIBLE_DEVICES="" python -m pytest -o addopts='--tb=short'` 收集 403 项，退出码 0，结果 `403 passed, 2 warnings in 81.97s`。两条警告均为两个测试中的既有 `CUDAExecutionProvider` 不可用提示，CPU 路径正常。原始日志：`data/reports/iteration31_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：成功状态、指标表、worker 刷新和按钮恢复均真实执行；稳定（9）：聚焦测试与 403 项全量回归通过；可复用（9）：同一 fixture 已覆盖失败和成功两条路径；报错闭环（10）：本轮首次运行即通过，无未解决运行错误。
- **现存问题**：成功报告使用合成夹具，尚未用真实训练报告驱动 GUI；轮次 23 后台训练已被停止（仅有 `Killed` 信号，无 Python traceback），最终模型 artifacts 与开集对比未完成。

## 轮次 32：现有 GUI 可见启动与主窗口截图

- **动作**：按用户确认的新顺序，停止把训练作为功能交付前置条件，直接启动现有 `scripts/run_gui.py`；使用 `--mock --scenario daily`，不连接真实游戏、不创建输入控制器、不发送键鼠输入。
- **实际**：Windows 窗口列表返回唯一标题 `星穹领航 AstralPilot` 的 Python 进程窗口；Computer Use 截取到 1214×768 的真实桌面窗口画面。GUI 自带截图入口另保存 1360×860 主窗口图 `data/reports/iteration32_gui_main.png`，视觉确认包含仪表盘、任务、模型、标注队列、经验、设置导航和 mock 游戏预览。
- **启动日志**：`data/reports/iteration32_gui_launch.log` 记录 `[gui] 合成环境就绪：scenario=daily` 和 `UINet 就绪 backend=torch device=cuda labels=21 ood=yes`。截图为 RGBA、59617 字节；日志为 648 字节。启动后再次枚举窗口，目标窗口仍存在。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实 Windows 主窗口已显示并截图；稳定（9）：窗口保持运行且mock环境/模型加载成功；可复用（10）：现有 CLI 入口可直接重复启动；报错闭环（10）：无运行错误，只有既有 `pynvml` 弃用警告和 QFluentWidgets 提示。
- **现存问题**：本轮只验证启动与主界面可见，尚未从 GUI 实际跑四类任务；真实游戏输入仍未验证且未发送。

## 轮次 33：GUI daily 实测失败定位与 AssetStore 修复

- **动作**：从可见 mock GUI 的任务页执行 daily。首次运行在“领取邮件”卡死，35 步、奖励 11.20；仪表盘显示重复动作 `click(1077,304)`，而邮件按钮模板中心为 `(1600,918)`。
- **根因**：`astralpilot/gui/workers.py` 把 `GuiContext.store`（`ExperienceStore`）传给 `build_task`，任务期望的是 `AssetStore`。模板元数据读取失败后 `find_control` 回退 OCR，误点邮件正文“活动奖励，请及时领取”所在的 `(1077,304)`，形成空转。
- **修复**：`workers.py:45` 改为传入 `stack["store"]`；`tests/test_gui_task_controls.py:326` 新增回归测试，断言 worker 传给任务的是 AssetStore 而非 ExperienceStore。
- **二次实测**：重启 GUI 后 daily 完整成功：50 步、11/11 子目标、reward_total=70.40、oracle_reward=22.80、unknown_rate=0.0；邮件、派遣、实训均达成。原始日志：`data/reports/iteration33_gui_daily_success.log`，结构化结果：`data/reports/iteration33_gui_daily_success.json`。
- **验证**：Ruff `All checks passed!`；聚焦 GUI 测试 `6 passed in 2.23s`；CPU 全量回归 `404 passed, 2 warnings in 76.43s`，日志：`data/reports/iteration33_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：daily 从 GUI 真实成功；稳定（9）：单次修复后完整成功且 404 项回归通过；可复用（9）：worker 依赖注入错误被回归测试覆盖；报错闭环（10）：失败日志、错误坐标、根因、代码修正和二次运行均闭环。
- **现存问题**：目前只从 GUI 验证 daily，main_story/chest/farming 尚未逐项实测；真实游戏仍未连接、未发送输入。

## 轮次 34：GUI main_story 实测与剧本选择修复

- **动作**：从可见 mock GUI 执行主线推进。发现 `--scenario main_story` 启动后任务页仍硬编码显示 `daily`，无法直观确认当前剧本。
- **修复**：`astralpilot/gui/pages/tasks.py:104` 改为 `setCurrentText(str(getattr(self.ctx, "scenario", "daily")))`；`tests/test_gui_task_controls.py:356` 新增 `main_story` 上下文回归测试。
- **报错闭环**：首次修改误写局部 `ctx`，Ruff 报 `F821 Undefined name ctx`，GUI 测试出现 `NameError`；改为 `self.ctx` 后 Ruff 通过，聚焦测试 `7 passed in 2.16s`。
- **二次实测**：重启 `python scripts/run_gui.py --mock --scenario main_story`，任务页确认显示 `main_story`；仅勾选主线推进后运行成功：87 步、5/5 子目标、reward_total=66.80、oracle_reward=63.20、unknown_rate=0.0。日志：`data/reports/iteration34_gui_main_story_success.log`，结构化结果：`data/reports/iteration34_gui_main_story_success.json`。
- **全量验证**：CPU 全量回归 `405 passed, 2 warnings in 73.81s`，日志：`data/reports/iteration34_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：main_story 从 GUI 一次成功；稳定（9）：405 项回归通过；可复用（9）：启动参数与任务页剧本选择建立一致性；报错闭环（10）：硬编码问题和 NameError 均有修复复跑证据。
- **现存问题**：chest/farming 尚未从 GUI 逐项实测；真实游戏仍未连接、未发送输入。

## 轮次 35：GUI chest 宝箱任务实测

- **动作**：使用 `python scripts/run_gui.py --mock --scenario chest` 启动可见 GUI，只勾选宝箱开启并以 400 步上限运行。本轮没有修改产品代码。
- **实际**：任务成功，356 步、3/3 子目标、reward_total=285.84、oracle_reward=119.20、unknown_rate=0.0；未触达 400 步上限。日志：`data/reports/iteration35_gui_chest_success.log`，结构化结果：`data/reports/iteration35_gui_chest_success.json`。
- **卡死警告闭环**：探索阶段出现一次 `GameStuckError（第 1 次）`。`engine.py:623-630` 对不足 3 次的卡死执行 `navigator.reset_explore()`、清空同界面点击计数并继续；随后子目标达成并任务成功，没有未处理异常。
- **验证**：宝箱/里程计专项回归 `8 passed in 0.27s`；本轮无代码变更，未重复运行 405 项全量回归。
- **评分（满分 10）**：**9.0**。功能跑通（10）：chest 从 GUI 完整成功；稳定（8）：出现一次可恢复卡死警告；可复用（9）：现有 GUI/CLI 入口直接复用；报错闭环（9）：警告与自动恢复路径均有日志和代码证据。
- **现存问题**：farming 尚未从 GUI 实测；chest 本次出现一次可恢复卡死，后续需观察是否重复；真实游戏仍未连接、未发送输入。

## 轮次 36：GUI farming 锄大地任务实测

- **动作**：使用 `python scripts/run_gui.py --mock --scenario farming` 启动可见 GUI，只勾选锄大地并以 400 步上限运行。本轮没有修改产品代码。
- **实际**：任务成功，365 步、3/3 子目标、reward_total=334.40、oracle_reward=39.40、unknown_rate=0.0；未触达 400 步上限，日志没有卡死或失败警告。日志：`data/reports/iteration36_gui_farming_success.log`，结构化结果：`data/reports/iteration36_gui_farming_success.json`。
- **验证**：导航与对话专项回归 `5 passed in 0.88s`；本轮无代码变更，未重复运行 405 项全量回归。
- **评分（满分 10）**：**9.5**。功能跑通（10）：farming 从 GUI 完整成功；稳定（9）：单次 365 步运行无警告且低于步数上限；可复用（9）：现有 GUI/CLI 入口直接复用；报错闭环（10）：本轮没有运行错误。
- **现存问题**：四类 mock 任务已逐项从 GUI 跑通，但只各有一次成功样本；真实游戏仍未连接、未发送输入，真实场景泛化与输入安全性未验证。

## 轮次 37：GUI 离线截图识别诊断

- **动作**：新增“识别诊断”页和 `OfflinePerceptionWorker`，选择本地 16:9 图片后运行模板、OCR、UINet 与 StateEstimator 融合，显示主界面、置信度、known、耗时、原因、候选、证据、模板表和 OCR 表；不创建 capture/controller，不连接游戏。
- **实现**：`astralpilot/gui/pages/diagnostic.py` 提供文件选择、预览、worker 生命周期和结果渲染；`astralpilot/gui/workers.py` 构建只读感知栈并输出结构化字典；`app.py` 注册第八个页签并在关闭时等待 worker；`tests/test_gui_diagnostic.py` 覆盖未选图、成功渲染和失败恢复。
- **真实图片实测**：选择 `iteration24_real_perception_offline/.../before.png`，GUI 显示 `primary=battle`、`confidence=1.000`、`known=是`、`wall_ms=3585.57`，模板 `real/battle/wave_counter=1.0000`，OCR 包含“敌方行动中 / 8434 / 583.1万 / 2286.7万 / 幸运”，UINet `known=False、OOD=0.8362`。结构化报告：`data/reports/iteration37_offline_diagnostic.json`。
- **冒烟盲点修正**：首次八页冒烟中 5 步 daily 实际 `failed`，脚本却因任务页回到“空闲”输出“全部通过”。现在 EngineWorker 保存 `progress`，TasksPage 保存 `last_progress`，冒烟输出真实 `5 步任务状态=failed`，并明确“5 步任务不要求完成”。
- **验证**：Ruff `All checks passed!`；GUI 聚焦测试 `10 passed in 2.28s`；八页冒烟页签 0–7 全部切换、history=27、仪表盘 27 行；CPU 全量回归 `408 passed, 2 warnings in 74.26s`，日志：`data/reports/iteration37_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实图片在 GUI 完成识别；稳定（9）：408 项回归与八页冒烟通过；可复用（9）：任意 16:9 图片可复用同一只读 worker；报错闭环（10）：冒烟误报已定位并修复复跑。
- **现存问题**：诊断页只用一张真实 battle 截图验证，尚缺真实非 battle 图片；UINet 对该帧仍 known=False/OOD=0.8362，真实场景泛化未建立。

## 轮次 38：真实非战斗截图采集外部阻塞

- **动作**：尝试 `python -m scripts.verify_real_mode --capture-only --background --out data/reports/iteration38_real_capture`，目标只读采集一帧真实游戏截图。
- **实际**：得到 `GameWindowNotFoundError: 未找到游戏窗口（关键字=['崩坏：星穹铁道', 'Honkai: Star Rail']）`。报告 `data/reports/iteration38_real_capture/1795501391945800000/report.json` 记录 `capture_ok=false`、`click_requested=false`、`click_attempted=false`、`click_ok=false`。
- **复现**：使用独立 `WindowCapture(background=True, backend='printwindow')` 完整代码再次运行，仍在 `capture.open()` 阶段得到同一异常；`input_controller_created=false`、`game_window_connected=false`，确认是外部窗口缺失而非脚本参数问题。
- **处理**：没有绕过窗口检查、没有创建输入控制器、没有发送键鼠输入。真实非战斗采集保持待办，待游戏启动后重试。
- **评分**：本轮功能未跑通，不给功能分；错误闭环已完成，根因为真实游戏当前未运行。

## 轮次 39：诊断页模板/OCR 矩形标注与 PNG 保存

- **动作**：在识别诊断页增加模板绿色矩形、OCR 橙色矩形和主界面文字叠加；新增“保存标注图”按钮，识别成功后启用，可保存完整分辨率 PNG。
- **实现**：`diagnostic.py:_draw_annotated()` 使用 QPainter 在原图副本上绘制模板/OCR 矩形；`_save_annotated()` 通过文件对话框保存 PNG；新截图或新识别会重置旧标注状态。`tests/test_gui_diagnostic.py` 增加标注图非空、按钮启用和实际保存文件断言。
- **真实图片实测**：GUI 加载真实 battle 截图并识别后，预览显示 `real/battle/wave_counter` 与多处 OCR 矩形；点击保存后生成 `data/reports/iteration39_annotated_battle.png`，1920×1080 RGB、3348452 字节，视觉检查矩形叠加正确。
- **验证**：Ruff `All checks passed!`；GUI 聚焦测试 `10 passed in 3.05s`；CPU 全量回归 `408 passed, 2 warnings in 74.82s`，日志：`data/reports/iteration39_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实图片标注预览与 PNG 保存成功；稳定（9）：408 项回归通过；可复用（9）：任意诊断结果可复用绘制与保存；报错闭环（10）：本轮没有运行错误。
- **现存问题**：标注图只验证一张真实 battle 截图；真实非 battle 截图仍缺失。

## 轮次 40：诊断页真实游戏只读截图入口

- **动作**：新增“从游戏截图”按钮和 `GameCaptureWorker`，使用 `WindowCapture(background=True, backend="printwindow")` 捕获一帧，保存 PNG 与 JSON 元数据，然后自动启动离线识别；不创建输入控制器。
- **实现**：`workers.py:GameCaptureWorker` 负责窗口检查、16:9 校验、PNG/JSON 落盘和资源关闭；`diagnostic.py:_capture_game()` 管理按钮与 worker 生命周期；`app.py` 关闭窗口时等待 capture worker。新增成功与失败两条 GUI 测试。
- **失败路径实测**：真实游戏当前未运行，GUI 显示 `截图失败：GameWindowNotFoundError: 未找到游戏窗口（关键字=['崩坏：星穹铁道', 'Honkai: Star Rail']）`，按钮恢复可用且未启动识别 worker。截图：`data/reports/iteration40_game_capture_failure.png`。
- **成功路径实测**：假 capture worker 返回真实 battle 图片后，页面自动创建 `OfflinePerceptionWorker` 并进入“识别中…”，证明捕获→保存→识别链路已接通；真实窗口成功捕获仍待游戏启动。
- **验证**：Ruff `All checks passed!`；GUI 聚焦测试 `12 passed in 3.31s`；CPU 全量回归 `410 passed, 2 warnings in 88.01s`，日志：`data/reports/iteration40_full_pytest.log`。
- **评分（满分 10）**：**9.0**。功能跑通（9）：成功/失败路径均通过，真实窗口成功捕获受外部阻塞；稳定（9）：410 项回归通过；可复用（9）：捕获 worker 可独立复用；报错闭环（10）：窗口缺失错误可见且恢复，Edit 歧义匹配已用唯一上下文修复。
- **现存问题**：真实游戏窗口仍不存在，尚未采集真实非战斗帧；没有发送任何键鼠输入。

## 轮次 41：诊断页任务决策预览（DRY-RUN，无输入）

- **动作**：为“识别诊断”页增加 daily/main_story/chest/farming 选择器，在截图识别融合后调用对应任务处理器，显示子目标、下一步 Action、原因和明确的“未发送键鼠输入”标识。
- **实现**：`workers.py:OfflinePerceptionWorker` 接收 `task_id`；新增 `_decision_preview()`，只构建 `TaskContext` 并调用 `parse_progress`、`subgoals`、`is_complete`、`handle_screen`，不创建 capture/controller。`diagnostic.py` 增加任务下拉框、DRY-RUN 结果标签与对应生命周期测试；`tests/test_gui_diagnostic.py` 断言任务上下文、解析进度、动作描述以及 `dry_run=true/input_sent=false`。
- **真实帧实测**：对 `iteration24_real_perception_offline/.../before.png` 运行完整离线识别与决策预览，主界面均为 `battle`；daily 返回 `noop（当前界面需要通用规划器）`，main_story 返回 `wait(0.80s)（等待自动战斗推进）`。两项均 `input_controller_created=false`、`game_window_connected=false`、`dry_run=true`、`input_sent=false`。报告：`data/reports/iteration41_decision_preview.json`。
- **可见 GUI 实测**：Windows GUI 实际显示 `DRY-RUN main_story｜回到大世界`、`Action: wait(0.80s)`、`原因: 等待自动战斗推进`、`未发送键鼠输入`。截图：`data/reports/iteration41_decision_gui.png`；启动日志：`data/reports/iteration41_gui_decision_launch.log`。
- **验证**：Ruff `All checks passed!`；GUI 聚焦测试 `13 passed in 3.15s`；截图测试 `1 passed in 3.43s`；CPU 全量回归 `411 passed, 2 warnings in 72.66s`，退出码 0。两条警告仍为既有 `CUDAExecutionProvider` 不可用提示；完整原始日志：`data/reports/iteration41_full_pytest.log`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实帧决策预览和 Windows GUI 显示均成功；稳定（9）：13 项聚焦测试与 411 项回归通过；可复用（9）：四类任务复用同一预览入口；报错闭环（10）：本轮没有未解决运行错误。
- **现存问题**：决策预览不执行动作、不验证动作后的画面反馈；真实非 battle 帧仍缺失，四类真实游戏任务与输入链路未验证、未发送输入。

## 轮次 42：诊断页 JSON 报告导出

- **动作**：在“识别诊断”页新增“保存诊断报告”按钮，将当前截图身份、融合结果、模板/OCR/UINet 证据、耗时和 DRY-RUN 决策保存为可复查 JSON；不创建输入控制器、不发送键鼠输入。
- **实现**：`diagnostic.py:_save_report()` 写入 `schema_version=1`、UTC 导出时间、`mode=offline_dry_run`、截图路径/尺寸/SHA-256 和完整 `result`；选图、新截图和重新识别时清空旧结果并禁用导出，避免保存过期报告。`scripts/verify_diagnostic_report.py` 提供可见 GUI 的重复验证入口。
- **真实帧实测**：通过 GUI 选择真实 battle 截图并运行 `main_story` 预览后点击导出，生成 `data/reports/iteration42_diagnostic_report.json`（10141 字节）。报告记录 `primary=battle`、`action=wait(0.80s)`、`dry_run=true`、`input_sent=false`、`input_controller_created=false`、`game_window_connected=false`，截图 SHA-256 为 `bbf95f99be04184553a63eac2c61130bf6a8c787cffbec980715331af060049d`。
- **可见 GUI 实测**：Windows 屏幕捕获到 1360×900 诊断页，视觉确认“保存诊断报告”按钮、融合结果、DRY-RUN 决策和“诊断报告已保存”状态。截图：`data/reports/iteration42_diagnostic_report_gui.png`；完整日志：`data/reports/iteration42_gui_export.log`。
- **报错闭环**：首次批量编辑把 `btn_save_report.setEnabled(False)` 插到按钮创建前，7 个 fixture 报 `AttributeError`；删除提前调用后恢复。无结果测试最初点击禁用按钮，Qt 不发送信号，改为直接调用守卫函数。多页面测试虽全部通过但解释器退出 127，定位为页面未显式销毁，加入 `deleteLater()` 后退出码恢复 0。验证脚本最初误切索引 7 的日志页且 `QWidget.grab()` 抓到 100×30 隐藏页；改为索引 2、`QScreen.grabWindow(window.winId())` 并增加尺寸门禁后取得完整有效截图。
- **验证**：Ruff `All checks passed!`；GUI 聚焦测试 `8 passed`，原始日志 `data/reports/iteration42_focused_pytest.log`；CPU 全量回归 `413 passed, 2 warnings in 72.96s`，退出码 0，日志 `data/reports/iteration42_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.0**。功能跑通（10）：真实帧经 GUI 识别并导出有效 JSON；稳定（8）：413 项回归通过，但本轮出现并修复了按钮初始化、测试交互、Qt 退出和截图脚本四类问题；可复用（9）：任意已识别截图可导出，验证脚本可重复运行；报错闭环（10）：每类错误均有根因、修正和复跑证据。
- **现存问题**：本轮只实测一张真实 battle 截图，真实非 battle 帧仍缺失；真实游戏输入未验证、未发送。

## 轮次 43：真实模式执行前明确风险确认

- **动作**：在任务页真实模式启动前增加模态确认框，明确第三方自动化可能导致不可逆封号，说明不读内存、不注入 DLL、不加载内核驱动；确认按钮为“我已知晓风险，允许发送输入”，取消按钮为“取消，不发送输入”，默认焦点和默认按钮均为取消。
- **实现**：`tasks.py:_confirm_real_execution()` 创建 Fluent `MessageBox`，只有 `QDialog.Accepted` 才返回 True；`_start()` 在创建 `EngineWorker` 前检查该结果，取消时显示“已取消真实模式执行；未创建引擎或输入控制器”并立即返回。mock 模式不弹窗。
- **回归实测**：`tests/test_gui_task_controls.py` 新增三条测试，覆盖真实模式取消不创建 worker、确认后仅创建假 worker、确认框风险文案/按钮/默认取消；原 mock 启动测试增加“不得调用真实输入确认”断言。聚焦结果 `10 passed in 3.27s`。
- **可见 GUI 实测**：`scripts/verify_real_mode_guard.py` 显示真实 Fluent 确认框后自动拒绝，生成 `data/reports/iteration43_real_mode_guard/report.json`：`cancel_default=true`、`engine_worker_created=false`、`engine_stack_created=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。确认框截图 `confirmation_dialog.png` 为 1360×900、37825 字节；取消后的任务页截图 `cancelled_task_page.png` 为 1360×900、61520 字节。
- **验证脚本报错闭环**：首次直接驱动原生模态 `exec()` 两次超时，QTimer/顶层窗口查找均未结束循环，按路径切换规则改为显示真实确认框的非模态验证子类，截图后调用 `reject()`。首次 `QScreen.grabWindow()` 得到全黑弹窗，改用 `self.grab()`；`windowTitle()` 为空，改读 Fluent 内部 `titleLabel.text()`。API  introspection 的 `ValueError: no signature found for builtin` 通过读取安装包源码解决；一次 Edit 零匹配通过精确上下文修正。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `416 passed, 2 warnings in 74.23s`，退出码 0，日志 `data/reports/iteration43_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.0**。功能跑通（10）：取消路径真实 GUI 可见且未创建引擎/控制器；稳定（8）：416 项回归通过，但原生模态自动驱动超时，改用非模态验证；可复用（9）：同一门禁覆盖四类真实任务每次启动；报错闭环（10）：超时、黑图、空标题和工具错误均有修正复跑。
- **现存问题**：确认后的真实执行链只用假 worker 验证，没有连接真实游戏或发送输入；原生模态框的人工点击路径尚未做端到端实测。

## 轮次 44：真实模式只读预检门禁

- **动作**：任务页真实模式新增“只读预检”按钮，后台定位游戏窗口、捕获一帧并校验 16:9；预检成功前禁止弹出输入确认或创建 `EngineWorker`，每次真实运行消费一次预检结果，下次运行必须重新预检。
- **实现**：`workers.py:RealModePreflightWorker` 使用 `WindowCapture(background=True, backend="printwindow")`，输出窗口标题/类名/句柄、尺寸、后端、耗时及 `input_controller_created=false`、`keyboard_mouse_input_sent=false`。`tasks.py:_run_preflight()` 管理 worker 和状态；`_start()` 增加“请先完成只读预检”门禁；`app.py` 关闭窗口时等待预检 worker。
- **回归实测**：任务页聚焦测试 `15 passed in 3.56s`，覆盖未预检禁止确认、预检成功允许确认、窗口缺失失败可见且阻止启动、worker 成功报告、非 16:9 拒绝、资源关闭和无输入标志。
- **可见 GUI 实测**：`scripts/verify_real_mode_preflight.py --expect auto` 点击真实“只读预检”，当前游戏未运行，得到 `GameWindowNotFoundError: 未找到游戏窗口（关键字=['崩坏：星穹铁道', 'Honkai: Star Rail']）`；报告 `actual_outcome=failure`、`preflight_ok=false`、`engine_worker_created=false`、`engine_stack_created=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。截图 `data/reports/iteration44_real_mode_preflight/preflight_failure.png` 为 1360×900、66602 字节，视觉确认显示失败原因。
- **报错闭环**：非 16:9 测试最初使用 1600×900，该尺寸本身就是 16:9，worker 正确放行导致断言失败；根因是测试数据错误，改为 1600×1000 后复跑通过。一次 Edit 零匹配由精确上下文修正。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `421 passed, 2 warnings in 82.55s`，退出码 0，日志 `data/reports/iteration44_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。轮次 43 确认门禁脚本复跑仍为取消、无 worker、无控制器、无输入。
- **评分（满分 10）**：**9.0**。功能跑通（9）：成功/失败路径均通过，真实窗口成功预检受外部阻塞；稳定（9）：421 项回归通过；可复用（9）：四类真实任务共用同一预检；报错闭环（9）：测试尺寸错误和 Edit 匹配错误均已修复复跑。
- **现存问题**：真实游戏当前未运行，尚未实测真实窗口成功预检；没有发送任何键鼠输入。

## 轮次 45：预检截图保存与 GUI 预览

- **动作**：真实模式只读预检成功后，将捕获帧保存为 PNG，并在风险确认前显示 480×270 预览；新预检、模式切换和失败都会清空旧预览，截图文件不可读时降级为预检失败。
- **实现**：`workers.py:RealModePreflightWorker` 使用 `cv2.imencode` 写入 `data/reports/real_mode_preflight/preflight_<ns>.png`，报告新增 `path`。`tasks.py:preflight_preview` 使用 `QPixmap.scaled` 显示帧；`_on_preflight_done()` 先校验图片可读，再设置 `_preflight_ok=True`。
- **回归实测**：任务页聚焦测试 `16 passed in 3.07s`，覆盖成功预览、失败清空旧预览、不可读预览阻止启动、PNG 实际落盘、非 16:9 拒绝和无输入标志。
- **可见 GUI 夹具实测**：`verify_real_mode_preflight.py --expect success --fixture-image ...` 使用既有真实 battle 截图作为明确标记的捕获夹具，输出 `capture_source=fixture:...`、`real_game_connected=false`、`preview_rendered=true`、`preflight_ok=true`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。GUI 截图 `data/reports/iteration45_preflight_preview/preflight_success.png` 为 1360×900、309304 字节；预览图 `preflight_preview.png` 为 480×270、250143 字节，视觉确认显示完整战斗帧。
- **真实窗口缺失复测**：不带夹具运行 `--expect failure`，仍返回 `GameWindowNotFoundError`，`preview_rendered=false`、`preflight_ok=false`，未创建 worker/引擎栈/控制器，未发送输入。日志：`data/reports/iteration45_real_missing.log`。
- **报错闭环**：失败清空测试最初断言 `pixmap() is None`，Qt 实际返回 null `QPixmap`；根因是断言语义错误，改为 `pixmap().isNull()` 后复跑通过。Edit 的零匹配/歧义匹配通过精确上下文修复。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `422 passed, 2 warnings in 73.69s`，退出码 0，日志 `data/reports/iteration45_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.5**。功能跑通（10）：夹具预检→PNG→GUI 预览完整可见；稳定（9）：422 项回归通过；可复用（9）：任意 16:9 预检帧均可保存和预览；报错闭环（10）：预览清空语义和 Edit 匹配问题均已修复复跑。
- **现存问题**：真实游戏当前未运行，GUI 预览成功路径只用明确标记的本地夹具验证；没有发送任何键鼠输入。

## 轮次 46：预检帧一键送入离线识别诊断

- **动作**：真实模式预检成功后新增“送入识别诊断”按钮，将预检 PNG 交给现有诊断页，自动运行模板、OCR、UINet 和 StateEstimator 融合，并使用当前勾选的第一个任务生成 DRY-RUN 决策。
- **实现**：`diagnostic.py:load_image()` 统一图片载入与重置；`analyze_image(path, task_id)` 设置任务并启动 `OfflinePerceptionWorker`。`tasks.py:_send_preflight_to_diagnostic()` 切换诊断页并转发预检路径；worker 运行中拒绝替换输入，避免旧识别结果写到新图。
- **回归实测**：任务页+诊断页聚焦测试 `28 passed in 4.31s`，覆盖直接分析、缺失文件、运行中拒绝重载、预检转发、失败禁用和无任务 worker 创建。
- **可见 GUI 夹具实测**：`verify_real_mode_preflight.py --send-to-diagnostic` 使用明确标记的 battle 截图夹具完成“预检→PNG→诊断”链路。报告 `capture_source=fixture:...`、`real_game_connected=false`、`primary=battle`、`confidence=1.0`、`known=true`、`wall_ms=3148.77ms`、决策 `noop`、`dry_run=true`、`input_sent=false`、`controller_created=false`。截图 `data/reports/iteration46_preflight_diagnostic/diagnostic_result.png` 为 1360×900、512917 字节，视觉确认显示模板 `real/battle/wave_counter=1.0000`、OCR 文本和 DRY-RUN 决策。
- **报错闭环**：转发测试最初期望 `Path`，实际报告路径为字符串，断言失败；根因是测试类型假设，改为字符串后复跑通过。代码审查发现运行中重载可能造成结果/图片错配，增加拒绝重载保护和回归测试。Edit 零匹配通过精确上下文修复。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `426 passed, 2 warnings in 75.12s`，退出码 0，日志 `data/reports/iteration46_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.5**。功能跑通（10）：夹具完整链路在可见 GUI 中完成识别与决策预览；稳定（9）：426 项回归通过；可复用（9）：四类预检任务可复用同一诊断入口；报错闭环（10）：路径类型错误、并发错配风险和 Edit 匹配问题均有修正与测试。
- **现存问题**：真实游戏当前未运行，完整链路只用明确标记夹具验证；没有发送任何键鼠输入。

## 轮次 47：诊断结果回写与真实输入拒识门禁

- **动作**：预检帧的诊断结果通过 Qt Signal 回写任务页；真实模式必须 `known=true`、主界面非 `unknown` 且置信度达到 `perception.fusion.unknown_threshold`，才能进入风险确认。未知、低置信度、诊断失败、结果路径不匹配或未运行诊断均禁止创建真实 worker。
- **实现**：`diagnostic.py` 新增 `preflight_analysis_done/failed` Signal，只有 `analyze_image(..., notify_preflight=True)` 才回写；`app.py` 连接诊断页与任务页；`tasks.py:_on_preflight_diagnostic_done()` 校验当前预检路径并使用配置阈值 0.45 判定，`_start()` 增加识别门禁。
- **回归实测**：任务页+诊断页聚焦测试 `33 passed in 5.65s`，覆盖未运行诊断阻止确认、未知界面拒绝、低置信度拒绝、已知界面通过、过期路径拒绝、诊断失败阻止和 Signal 回写。
- **可见 GUI 夹具实测**：`verify_real_mode_preflight.py --send-to-diagnostic` 完成预检→诊断→回写，报告 `primary=battle`、`known=true`、`confidence=1.0`、`wall_ms=3278.25ms`、`diagnostic_gate.passed=true`、标签 `识别门禁通过：battle｜置信度=1.000｜阈值=0.450`。截图 `data/reports/iteration47_diagnostic_gate/diagnostic_gate.png` 为 1360×900、311281 字节，视觉确认任务页显示门禁通过。
- **确认框回归**：`verify_real_mode_guard.py` 复跑仍为默认取消、`engine_worker_created=false`、`engine_stack_created=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮产品代码首次聚焦运行即通过；一次 Edit 零匹配由精确上下文修正。证据校验命令首次未设置 UTF-8 导致中文标签乱码，使用 `PYTHONIOENCODING=utf-8` 复跑输出正确标签。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `431 passed, 2 warnings in 77.26s`，退出码 0，日志 `data/reports/iteration47_full_pytest.log`；最终文案调整后聚焦回归再次 `33 passed in 5.65s`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.5**。功能跑通（10）：已知界面通过、未知/低置信度/失败/过期结果均拒绝；稳定（9）：431 项回归及确认框复跑通过；可复用（9）：四类真实任务共用同一门禁；报错闭环（10）：工具匹配与编码输出问题均已修复复跑。
- **现存问题**：真实游戏当前未运行，门禁成功路径只用明确标记夹具验证；没有发送任何键鼠输入。

## 轮次 48：NN/OOD 证据面板与 fail-closed 门禁

- **动作**：任务页新增 NN/OOD 证据面板，显示模型版本、NN `known`、OOD 分数和 top 3 标签；同时将真实输入门禁收紧为融合 `known=true`、NN 证据存在且 NN `known=true`、主界面非 unknown、置信度达到融合阈值。
- **实现**：`tasks.py:nn_evidence_label` 在诊断回写后格式化 `result["nn"]` 与 `result["model"]`；`_on_preflight_diagnostic_done()` 计算 `nn_known` 并纳入 `passed`，拒绝标签明确显示 `nn_known`。新预检、模式切换、失败和消费结果都会重置证据。
- **回归实测**：任务页+诊断页聚焦测试 `34 passed in 5.81s`，覆盖 NN 证据显示、无 NN 证据拒绝、融合已知但 NN 未知拒绝、已知 NN 通过、过期路径拒绝和确认框回归。
- **实测发现与修正**：首次同一真实 battle 夹具运行显示融合 `primary=battle/confidence=1.0/known=true`，但 NN `known=false/OOD=0.4862/top=unknown=0.680`，旧门禁错误放行。面板暴露该不一致后，门禁改为 fail-closed；同一夹具二次运行得到 `diagnostic_gate.passed=false`、`识别门禁拒绝：known=True｜nn_known=False｜界面=battle｜置信度=1.000｜阈值=0.450`，未创建控制器、未发送输入。
- **可见 GUI 证据**：`data/reports/iteration48_nn_evidence_reject/diagnostic_gate.png` 为 1360×900、314231 字节，视觉确认显示拒绝原因和 `NN/OOD：model=onnx:uinet｜known=False｜OOD=0.4862｜top=unknown=0.680, phone_menu=0.618, network_error=0.344`。日志：`data/reports/iteration48_gui_nn_reject.log`。
- **确认框回归**：NN 已知的测试路径仍显示默认取消确认框，`engine_worker_created=false`、`engine_stack_created=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `432 passed, 2 warnings in 76.57s`，退出码 0，日志 `data/reports/iteration48_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.5**。功能跑通（10）：NN/OOD 证据可见且 NN 未知正确拒绝；稳定（9）：432 项回归及确认框复跑通过；可复用（9）：四类任务共用同一面板与门禁；报错闭环（10）：实测暴露的放行问题已修正并用同一帧复跑拒绝。
- **现存问题**：当前 NN 对真实 battle 夹具仍判未知，真实输入门禁会安全拒绝；需要后续标注/训练适配，但没有重启长训练；真实游戏当前未运行，未发送任何键鼠输入。

## 轮次 49：NN 拒识帧加入人工标注队列

- **动作**：真实模式门禁拒绝后新增“加入标注队列”按钮，把预检 PNG 复制到 `unknown_frames_dir`，写入 JSON sidecar（来源 SHA-256、候选标签、NN/OOD、模型、门禁原因），并插入 `kind=rejected` 的 LabelRecord；不启动训练、不发送输入。
- **实现**：`tasks.py:_enqueue_rejected_frame()` 按图片 SHA-256 生成确定性文件名，会话内去重；数据库或文件失败显示完整错误并保留按钮。`experience.py:label_stats()` 将 pending 统计限定为 `pseudo/human`，`rejected` 只计入总量和来源统计，不能直接触发训练就绪。
- **回归实测**：聚焦测试 `37 passed in 5.28s`，覆盖成功复制、sidecar 字段、候选标签、DB 记录、切换标注页、重复点击去重、数据库失败恢复，以及 rejected 不计入 pending/export。
- **可见 GUI 实测**：`verify_real_mode_preflight.py --enqueue-rejection` 使用隔离 SQLite 和隔离队列完成“预检→NN 拒绝→入队→标注页”链路。报告 `label_id=1`、`total=1`、`pending=0`、`per_kind={'rejected':1}`，候选标签为 `unknown/phone_menu/network_error/dialog/main_menu`，源 SHA-256 与预检帧一致。截图 `data/reports/iteration49_rejected_labeling/labeling_queue.png` 为 1360×900、52750 字节，视觉确认标注页显示 1 张缩略图。
- **报错闭环**：首次 Ruff/测试发现遗漏 `Path` 导入，`NameError: name 'Path' is not defined`；补导入后 36 项通过。随后 Ruff 发现 `experience.py` 未使用的 `asdict` 导入，移除后通过。隔离复跑发现固定 SQLite 文件名会累积记录，改为每次 `labels_<time_ns>.db`，最终报告恢复 `total=1/pending=0`。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `435 passed, 2 warnings in 75.96s`，退出码 0，日志 `data/reports/iteration49_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.0**。功能跑通（10）：拒识帧在可见 GUI 中成功入队；稳定（9）：435 项回归通过，本轮修复了导入和隔离累积问题；可复用（9）：任意门禁拒绝帧可复用；报错闭环（10）：NameError、Ruff 和证据累积均有根因、修正与复跑。
- **现存问题**：候选标签只是 NN 建议，必须人工确认后才能形成 human 标注；真实游戏当前未运行，没有发送任何键鼠输入。

## 轮次 50：标注页拒识证据与候选预填

- **动作**：标注页选中拒识帧时读取同名 JSON sidecar，显示 primary、融合置信度、NN known、OOD、模型版本、候选标签和门禁原因；若 primary 是有效非 unknown 界面则自动选中，否则从候选标签中选择首个有效非 unknown 项。
- **实现**：`labeling.py:_on_select()` 在图片预览后加载 sidecar；无 sidecar 时显示“普通未知帧”，JSON/IO/类型错误显示完整短错误且不阻断图片预览。`refresh()` 重置当前帧、大图和证据状态，避免复用旧选择。
- **回归实测**：聚焦测试 `39 passed in 5.59s`，新增 `tests/test_gui_labeling.py` 覆盖有效 sidecar 显示与 battle 预填、无 sidecar、损坏 sidecar 不阻断预览。
- **可见 GUI 实测**：隔离链路完成“预检→NN 拒绝→入队→选中帧”，报告 `selected_screen=battle`，证据为 `primary=battle｜置信度=1.0｜NN known=False｜OOD=0.4862｜model=onnx:uinet`，候选 `unknown/phone_menu/network_error/dialog/main_menu`，`pending=0`、`input_sent=false`。截图 `data/reports/iteration50_labeling_evidence/labeling_queue.png` 为 1360×900、208002 字节，视觉确认大图、证据、battle 下拉框和保存按钮。
- **验证**：Ruff `All checks passed!`；CPU 全量回归 `438 passed, 2 warnings in 75.53s`，退出码 0，日志 `data/reports/iteration50_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **评分（满分 10）**：**9.5**。功能跑通（10）：有效证据显示和候选预填在可见 GUI 中成功；稳定（9）：438 项回归通过；可复用（9）：普通未知帧与拒识帧共用选择流程；报错闭环（10）：本轮没有未解决运行错误。
- **现存问题**：本轮只验证证据查看与预填，尚未实际保存一条 human 标注并验证 pending 从 0 变 1；真实游戏当前未运行，没有发送任何键鼠输入。

## 轮次 51：人工标注保存与拒识证据持久化

- **动作**：标注页新增人工标注保存闭环，将 `human` 记录与同名 sidecar 的完整拒识证据一起写入 SQLite；同一帧在当前会话内只允许保存一次，保存后保持当前帧预览和“已保存”禁用状态，不启动训练、不创建输入控制器。
- **实现**：`labeling.py:_save()` 构造 `LabelRecord(kind="human", teacher="gui", confidence=1.0)`，把 sidecar 写入 `meta["rejection"]`；`_saved_frames` 在选中和保存时去重，数据库异常保持按钮可重试。`verify_real_mode_preflight.py --save-human-label` 增加数据库、预览、按钮状态和 pending 变化断言。
- **回归实测**：Ruff `All checks passed!`；标注页+任务页+诊断页聚焦测试 `41 passed in 7.08s`，新增覆盖拒识元数据随 human 记录持久化、重复保存只写一次、保存后保持当前预览以及数据库失败可重试。
- **可见 GUI 实测**：本地真实 battle 截图夹具完成“只读预检→NN 拒绝→入队→人工保存”。预检 `78.01ms`、诊断 `3240.84ms`；报告 `screen_id=battle/kind=human/pending=1/total=2`，`save_button_enabled=false`、`preview_rendered=true`，`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。截图 `data/reports/iteration51_human_label_fixed/labeling_saved.png` 为 1360×900、209534 字节，视觉确认保存后仍显示 battle 大图、OOD=0.4862 证据和灰色“已保存”按钮。
- **数据库实测**：隔离库包含 `id=1/kind=rejected` 与 `id=2/kind=human` 两条未消费记录；human 的 `meta.rejection.nn.ood_score=0.4862`，两条记录的来源 SHA-256 一致。核验摘要：`data/reports/iteration51_database_verification.json`；完整 GUI 日志：`data/reports/iteration51_human_label_fixed_run.log`。
- **报错闭环**：首次 Ruff 报 `F821 Undefined name Any`（`labeling.py:180` 的 `meta: dict[str, Any]`），根因是新增类型注解未导入 `Any`；补充 `from typing import Any` 后 Ruff 通过。首次可见截图还暴露保存成功后 `refresh()` 把按钮恢复为可点击，根因是刷新重置了选择与按钮状态；修正为刷新后重新选中已保存帧，新增断言并在同一夹具二次运行得到 `save_button_enabled=false`、`preview_rendered=true`。
- **验证**：本轮修改文件 Ruff `All checks passed!`（`data/reports/iteration51_scoped_ruff.log`）；CPU 全量回归 `440 passed, 2 warnings in 80.17s`，退出码 0，日志 `data/reports/iteration51_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning，未影响功能结果。
- **评分（满分 10）**：**9.5**。功能跑通（10）：human 标注、证据持久化、pending 0→1 和去重均实测通过；稳定（9）：440 项回归与可见 GUI 复跑通过；可复用（9）：普通未知帧和拒识帧共用保存流程；报错闭环（10）：Any 导入错误和保存后按钮状态问题均有根因、修正与复跑证据。
- **现存问题**：本轮使用已保存的真实 battle 截图夹具，不是当前实时游戏；保存的 human 标注尚未被训练消费；未创建控制器、未发送任何真实游戏键鼠输入。额外全仓 Ruff 检查发现 134 条既有 lint 债务，完整日志 `data/reports/iteration51_repo_ruff_existing_errors.log`，本轮三个修改文件均无命中；未在本轮擅自改动无关模块。

## 轮次 52：经验页待消费标注列表与筛选

- **动作**：经验页新增“待消费标注”表格，显示 ID、来源、界面、标签、置信度、拒识证据和时间；支持按 `human/pseudo` 来源与界面筛选，不触发训练、不修改标注状态、不发送游戏输入。
- **实现**：`experience.py:_refresh_pending()` 读取 `pending_labels(kinds=("human","pseudo"))`，因此 `rejected` 与已消费记录不会进入列表；`_render_pending()` 组合来源/界面过滤，`_pending_evidence()` 从 human 元数据提取 `NN known/OOD`。界面筛选项取“待消费界面 ∪ ScreenGraph 已知界面”，允许选择当前零记录的界面；JSON 损坏和数据库读取失败都显示在页面上。
- **回归实测**：Ruff `All checks passed!`；新增 `tests/test_gui_experience.py` 4 项测试，覆盖 rejected/consumed 排除、拒识证据、组合筛选与刷新保持、损坏 meta、数据库失败，`4 passed in 2.76s`；GUI 聚焦回归 `45 passed in 6.26s`。
- **可见 GUI 实测**：隔离链路完成“预检→NN 拒绝→入队→human 保存→经验页”。报告表格行为 `2, human, battle, battle, 1.000, NN known=False / OOD=0.4862, 18:56:37`，汇总 `待消费 1 条（库内待消费 1 条）`；human 筛选 1 行，phone_menu 筛选 0 行；`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。截图 `data/reports/iteration52_experience_labels_fixed/experience_pending_labels.png` 为 1360×900、49476 字节，视觉确认列表、筛选框和证据列。
- **报错闭环**：首次可见运行在 `verify_real_mode_preflight.py:277` 抛出 `RuntimeError: 界面筛选未排除 battle 标注`。根因是界面下拉框只包含当前待消费记录的界面，纯 battle 队列中 `setCurrentText("phone_menu")` 不会改变选择；改为已知界面与待消费界面并集后复跑通过。随后新增回归断言误把已有 pseudo 的 phone_menu 当成零记录界面，测试报 `AssertionError`；改为已消费的 main_menu 后 `4 passed`。完整首次错误日志 `data/reports/iteration52_gui_run.log`，修正日志 `data/reports/iteration52_gui_fixed_run.log`。
- **验证**：CPU 全量回归 `444 passed, 2 warnings in 76.77s`，退出码 0，日志 `data/reports/iteration52_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：刚保存的 battle human 标注及拒识证据在可见经验页成功显示；稳定（9）：444 项回归通过，筛选零结果和异常路径有测试；可复用（9）：human/pseudo 共用表格与筛选；报错闭环（10）：可见筛选缺陷与测试目标错误均有根因、修正和复跑。
- **现存问题**：列表当前为只读，尚未提供单条详情预览、导出或消费操作；本轮使用真实 battle 截图夹具而非实时游戏；未创建控制器、未发送任何真实游戏键鼠输入。

## 轮次 53：经验页单条标注帧与拒识元数据预览

- **动作**：经验页待消费标注表格新增只读详情面板；选中行后显示对应帧、完整 `meta` JSON 和来源路径，筛选变化时清空旧详情，不修改标注、不启动训练、不发送输入。
- **实现**：`experience.py:_render_pending()` 维护当前可见行映射，`_on_pending_selected()` 选中后调用 `_show_pending_detail()`；`imread_unicode()` 支持中文路径，`bgr_to_qimage()` 生成缩放预览，`QPlainTextEdit` 显示完整 JSON。缺失帧显示“帧读取失败或文件不存在”，损坏 meta 显示解析错误，窗口缩放时重新缩放当前帧。
- **回归实测**：Ruff `All checks passed!`；经验页测试 `7 passed in 2.27s`，新增覆盖有效帧与完整元数据、缺失帧仍保留元数据、筛选清空详情、损坏 meta 详情提示；GUI 聚焦回归 `48 passed in 7.31s`。
- **可见 GUI 实测**：隔离链路完成“预检→NN 拒绝→入队→human 保存→经验页选中”。详情报告 `selected_id=2`、`preview_rendered=true`、`preview_size=[419,236]`、`ood_score=0.4862`，来源 SHA-256 与拒识 sidecar 一致；`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。截图 `data/reports/iteration53_experience_detail/experience_label_detail.png` 为 1360×900、261686 字节，视觉确认左侧 battle 帧、右侧完整拒识 JSON 和来源路径。
- **报错闭环**：首次测试在筛选清空详情后断言 `pixmap() is None`，实际 Qt 返回 `QPixmap(null)`，报 `AssertionError`。根因是测试把“空 QPixmap 对象”误认为“无对象”；改为 `pixmap is None or pixmap.isNull()` 后 `7 passed`，产品代码无需变更。
- **验证**：CPU 全量回归 `447 passed, 2 warnings in 77.72s`，退出码 0，日志 `data/reports/iteration53_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：选中帧、完整 JSON 和路径在可见 GUI 中成功显示；稳定（9）：447 项回归通过，缺失帧、损坏 meta 和筛选清空有测试；可复用（9）：human/pseudo 共用详情映射与预览；报错闭环（10）：QPixmap 空对象断言问题已定位、修正并复跑。
- **现存问题**：详情面板仍为只读，尚未提供导出、删除或标记已消费；本轮使用真实 battle 截图夹具而非实时游戏；未创建控制器、未发送任何真实游戏键鼠输入。

## 轮次 54：待消费标注 JSONL 只读导出与哈希核验

- **动作**：经验页新增“导出当前筛选 JSONL”按钮，按当前 `human/pseudo` 与界面筛选导出待消费标注；每条记录包含 ID、来源、界面、标签、teacher、置信度、时间、帧绝对路径、帧 SHA-256 和完整 meta，不复制图片、不消费标签、不启动训练。
- **实现**：`ExperienceStore.export_pending_labels_jsonl()` 直接查询 `pending_labels()`，跳过缺失帧并返回详细 missing 列表，损坏 JSON meta 以 `_parse_error` 保留；先写 `.tmp` 再原子替换目标文件，返回输出文件 SHA-256 与 `consumed=False`。GUI `_export_pending()` 将当前筛选传入存储层并显示成功/缺失数量。
- **回归实测**：Ruff `All checks passed!`；经验页测试 `10 passed in 3.26s`，新增覆盖筛选导出、帧/输出哈希、rejected/consumed 排除、缺失帧不消费、损坏 meta 保留；GUI+自训练聚焦回归 `128 passed in 12.84s`。
- **可见 GUI 实测**：隔离链路导出 `pending_labels.jsonl`，`written=1`、`label_ids=[2]`、`missing_frames=[]`、`consumed=false`、导出后 `pending=1`；帧 SHA-256 与拒识 sidecar 来源哈希均为 `bbf95f99be04184553a63eac2c61130bf6a8c787cffbec980715331af060049d`，输出 SHA-256 为 `cc319b89db8048da5d119268a5edf33e29d6e2dddf02fca675446d2cbea57557`。截图 `data/reports/iteration54_experience_export_fixed/experience_export.png` 为 1360×900、266391 字节；JSONL 为 2075 字节。
- **报错闭环**：首次缺失帧测试预期 `written=0`，实际 `written=1`；根因是测试夹具仍创建了占位文件，删除该文件后复跑通过。首次可见脚本输出顶层 `report` 变成导出报告，根因是局部变量 `report` 覆盖预检报告；改名为 `export_report` 并新增顶层 report 字段守卫后复跑，`report.backend=printwindow` 与 `experience_export` 同时保留。
- **验证**：CPU 全量回归 `450 passed, 2 warnings in 77.89s`，退出码 0，日志 `data/reports/iteration54_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：筛选 JSONL、帧哈希、输出哈希和 pending 不变均实测通过；稳定（9）：450 项回归通过，缺失帧/损坏 meta/变量覆盖有测试或守卫；可复用（9）：存储层导出可供 GUI 和后续脚本复用；报错闭环（10）：夹具错误与 report 覆盖均有根因、修正和复跑证据。
- **现存问题**：JSONL 当前只导出元数据，不复制图片；尚未提供独立 schema 校验 CLI 或消费操作；本轮使用真实 battle 截图夹具而非实时游戏；未创建控制器、未发送任何真实游戏键鼠输入。

## 轮次 55：GUI mock 单步感知-动作闭环

- **动作**：任务页新增“单步执行 (mock)”按钮，只在合成环境执行一次 `Engine.step()`，显示执行前后帧、界面/步数、任务/子目标、动作、识别置信度、耗时和 mock 输入次数；真实模式禁用，worker 本身也拒绝非 mock。
- **实现**：`MockStepWorker` 在 QThread 中校验 `MockController + SyntheticCapture`，构建任务上下文与首个子目标，保存前后 PNG，调用现有引擎闭环；临时提高伪标签置信阈并关闭未知帧转储，前后核对标签数量，不启动训练。GUI 完成后加载前后预览，失败信息可见且可重试；关闭窗口等待 step worker 退出。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `27 passed in 4.32s`，覆盖 mock-only 按钮、真实 worker 拒绝、前后预览、失败重试；GUI/运行时聚焦回归 `72 passed in 7.18s`。
- **可见 GUI 实测**：daily 完成 `login#0 -> loading#1`，动作 `click(960,665)`、`ok=true`、识别 `login/1.000`、耗时 `714.36ms`、MockController 输入 1 次、伪标签 0；main_story/chest/farming 顺序复跑分别为 `703.75ms/706.24ms/726.79ms`，同样成功且标签 0。daily 截图 `data/reports/iteration55_mock_step_fixed/mock_step_success.png` 为 1360×900、51773 字节，视觉确认执行前登录界面与执行后加载界面。
- **报错闭环**：首次测试发现按钮在 worker 启动前刷新，单步开始后仍可点击；调整为先 `start()` 再刷新。新增 `out_dir` 后假 worker 构造签名未同步，报 `TypeError: unexpected keyword argument 'out_dir'`；补齐后通过。首次可见数据库审计发现仍生成 1 条伪标签，根因是第 0 步对任何正间隔取模都为 0；改为临时 `pseudo_label_min_conf=2.0` 并前后计数，复跑 `label_count_before=0/label_count_after=0`。
- **验证**：CPU 全量回归 `453 passed, 2 warnings in 78.27s`，退出码 0，日志 `data/reports/iteration55_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：四类 mock 任务均完成一次截图→识别→决策→MockController 输入；稳定（9）：453 项回归通过，按钮/失败/伪标签副作用有测试或脚本守卫；可复用（9）：复用现有 Engine.step 与任务体系；报错闭环（10）：按钮状态、替身签名和伪标签副作用均有根因、修正与复跑。
- **现存问题**：当前只验证每个任务从 login 到 loading 的第一步，尚未逐步展示后续界面识别证据；未连接真实游戏、未创建真实控制器、未发送真实游戏键鼠输入。

## 轮次 56：mock 单步感知证据面板

- **动作**：任务页单步结果新增只读“感知证据（模板 / OCR / NN / 融合）”面板，显示本步实际命中的模板 ID/分数/坐标、OCR 文本/分数/坐标、NN 标签/OOD/known/模型版本、融合界面/置信度/来源/候选/原因和耗时；不读取环境真值。
- **实现**：`MockStepWorker` 从 `TaskContext.perception/estimate` 序列化前 10 个模板、前 20 个 OCR、NN 标签与融合结果，随单步报告返回；GUI 用只读 `QPlainTextEdit` 显示完整 JSON，执行开始清空旧证据，失败显示无证据。验证脚本额外滚动到页面底部保存 `mock_step_evidence.png`。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `27 passed in 4.39s`，覆盖只读面板及模板/OCR/NN/融合字段解析；GUI/运行时聚焦回归 `72 passed in 7.24s`。
- **可见 GUI 实测**：daily 单步 `login#0 -> loading#1`、动作 `click(960,665)`、`ok=true`、耗时 `720.01ms`。证据为 3 个模板命中，top=`mock/login/title score=1.0`；OCR 0 条（该步未触发 OCR）；NN 6 个标签、`known=false/OOD=0.5691/model=onnx:uinet`；融合 `login/confidence=1.0/known=true`，来源 `template=1.4275`、`nn=0.0`、`ocr=0.0`。证据特写 `data/reports/iteration56_mock_step_evidence_final/mock_step_evidence.png` 为 1360×900、51050 字节，视觉确认 JSON 内容可见。
- **实测发现**：NN 对合成 login 帧判为未知，但三个模板均为 1.0，融合因此正确判 login；面板把这一分歧直接暴露出来。mock 单步按模板证据执行成功，真实模式门禁仍要求 NN `known=true`，不会因模板命中而绕过拒识。
- **报错闭环**：首次证据截图只显示面板标题，内容在首屏下方；`ensureWidgetVisible()` 未产生滚动。验证脚本改为设置纵向滚动条到最大值后复跑，证据 JSON 可见。产品页面保留手动滚动，不强制改变用户视口。
- **验证**：CPU 全量回归 `453 passed, 2 warnings in 79.08s`，退出码 0，日志 `data/reports/iteration56_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实模板/NN/融合证据在可见 GUI 与 JSON 报告中一致；稳定（9）：453 项回归通过；可复用（9）：任意 mock 单步复用同一序列化结构；报错闭环（10）：证据截图不可见问题已定位并复跑。
- **现存问题**：面板展示原始 JSON，尚未提供 NN/融合分歧的结构化提示；login 不在当前 NN 标签集中，NN 仍拒识但模板融合可用；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 57：连续 N 步 mock 执行与逐步历史

- **动作**：任务页新增 1..50 步“连续单步 (mock)”控制，复用同一任务上下文循环调用 `Engine.step()`，自动推进子目标，并显示每一步前后界面/环境步数、子目标、动作、识别、ok、NN known/OOD；真实模式禁用。
- **实现**：`MockStepWorker(steps=N)` 在伪标签禁用期间循环执行，逐步构造感知证据；子目标 screen/predicate 达成后调用 `on_subgoal_done` 并切换下一个子目标，任务完成或无子目标时提前停止。报告包含 `steps_requested/steps_executed/stop_reason/history`，GUI 新增步数输入和只读历史表，列宽按内容调整。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `28 passed in 4.75s`，新增步数传递与多行历史渲染；GUI/运行时聚焦回归 `73 passed in 7.69s`。
- **可见 GUI 实测**：daily 连续 10 步 `login#0 -> mail#10`，`steps_executed=10/10`、`stop_reason=requested_steps`、MockController 输入 10 次、伪标签 0；子目标依次为“回到主界面→打开签到→完成签到→打开邮件”。main_story 10 步到 `dialog#10`（回到大世界→推进第1章），chest 10 步到 `world#10`（进入大世界→探测并开启宝箱），farming 10 步到 `world#10`（进入大世界→巡逻锄大地）。daily 历史截图 `data/reports/iteration57_mock_steps_10/mock_step_history.png` 为 1360×900、57018 字节，视觉确认逐步表格和证据面板。
- **实测过程**：首次 3 步运行正确得到 `login#0 -> loading#3`，加载动画每次等待 0.5s；延长到 10 步后验证真实子目标切换，而非用猜测步数宣称推进。
- **报错闭环**：首次历史表因等宽列显示截断，改为前 7 列 `ResizeToContents`、末列拉伸；10 步复跑后 `login#0 -> loading#1`、`loading#3 -> main_menu#4` 等转移文本完整可见。
- **验证**：CPU 全量回归 `454 passed, 2 warnings in 79.48s`，退出码 0，日志 `data/reports/iteration57_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：四类任务均连续执行 10 步并自动切换子目标；稳定（9）：454 项回归通过，状态链和输入次数有脚本断言；可复用（9）：任意任务复用同一循环；报错闭环（10）：历史列截断已修正并复跑。
- **现存问题**：连续单步运行中尚无单独的中止按钮，最多执行 50 步；历史当前只保留在本次报告/表格，尚未持久化到数据库；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 58：连续 mock 单步安全中止

- **动作**：连续单步新增线程安全停止请求、逐步进度信号和 GUI 停止按钮；停止后保留已完成历史、恢复按钮状态，并在引擎发送动作前检查停止事件，避免停止请求到达后继续执行新动作。
- **实现**：`MockStepWorker` 使用 `threading.Event`，`request_stop()` 只设置事件；循环在步骤边界检查，并临时把 `Engine._stop_hook` 绑定到该事件，`Engine.step()` 在动作前 `_check_safety()` 触发 `SafetyAbortError` 时停止且不记录该步。`step_done` 逐步更新 GUI 历史，`done` 返回 `stop_reason=user_stopped`；普通任务 worker 完成后也统一刷新停止按钮状态。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `29 passed in 5.65s`，覆盖停止按钮启用、停止请求只作用于 mock worker、实时历史、停止后历史保留、按钮恢复和普通任务按钮状态；GUI/运行时聚焦回归 `74 passed in 7.77s`。
- **可见 GUI 实测**：请求 10 步，在第 3 步后点击停止；报告 `steps_executed=3/10`、`stop_reason=user_stopped`、`mock_input_count=3`、`login#0 -> loading#3`，三条历史全部 `ok=true`、伪标签 0，状态“mock 连续单步已停止”。历史截图 `data/reports/iteration58_mock_stop_after_3_fixed/mock_step_history.png` 为 1360×900、53678 字节。
- **报错闭环 1**：普通任务结束后停止按钮仍启用，根因是 `bus idle` 先于 worker `finished` 到达，刷新时 worker 仍显示运行；在 `_on_worker_done()` 末尾再次刷新后，两项既有回归通过。
- **报错闭环 2**：首次可见停止请求期望 3 步，实际执行 4 步并抛 `RuntimeError: 连续单步停止结果异常`，随后异常路径未关闭 Qt/引擎资源导致进程 `Segmentation fault`、退出码 139。根因是 GUI 进度信号排队期间第 4 步已进入感知流程，且脚本缺少异常清理。修正为引擎动作前停止钩子、捕获 `SafetyAbortError`、验证脚本 `atexit` 统一停止 worker/关闭窗口与栈；faulthandler 复跑恰好 3 步且正常退出。
- **验证**：CPU 全量回归 `455 passed, 2 warnings in 82.22s`，退出码 0，日志 `data/reports/iteration58_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：可见停止恰好保留 3 步、3 次 mock 输入；稳定（9）：455 项回归通过，动作前停止与异常清理有验证；可复用（9）：任意 mock 任务复用同一停止机制；报错闭环（10）：按钮状态、4 步竞态和段错误均有根因、修正与复跑。
- **现存问题**：若停止请求恰好在 `controller.send()` 执行中到达，当前已发送动作无法撤回；逐步历史仍未持久化；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 59：mock 连续单步历史 JSON 持久化

- **动作**：每次连续 mock 单步结束后自动写入独立 JSON 历史文件，包含 run_id、完整逐步记录、感知证据、前后状态、停止原因和 MockController 输入次数；GUI 显示文件路径与 SHA-256，验证脚本在独立进程中重新读取并比对。
- **实现**：`save_mock_step_history()` 先写 `.tmp` 再原子替换目标文件，返回路径和文件 SHA-256；`MockStepWorker` 在 `done` 信号前保存报告并附加 `history_path/history_sha256`。GUI 新增历史文件标签，执行开始显示“正在保存”，失败显示“未保存”。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `31 passed in 5.04s`，新增原子写入、内容可读、SHA-256、临时文件清理、写失败异常和 GUI 路径显示；GUI/运行时聚焦回归 `76 passed in 7.90s`。
- **可见 GUI 实测**：请求 10 步、第 3 步后停止，生成 `mock_step_run_1795522778830114500.json`，文件 17518 字节，SHA-256 `e549464e0b8cff00baf517135e38622cb0adab22b1e743b7e8be03927407904d`；独立 Python 进程读取到相同 3 步历史、`stop_reason=user_stopped`、伪标签 0。截图 `data/reports/iteration59_mock_history/mock_step_history.png` 为 1360×900、55958 字节，视觉确认历史路径、哈希和表格。
- **报错闭环**：本轮运行与测试无未解决错误；写失败路径由测试构造非目录目标验证，异常直接返回 GUI failed，不留下 `.tmp`。
- **验证**：CPU 全量回归 `457 passed, 2 warnings in 81.97s`，退出码 0，日志 `data/reports/iteration59_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：历史自动落盘且独立进程可读；稳定（9）：457 项回归通过，原子写入和失败路径有测试；可复用（9）：任意 mock 任务/步数复用同一保存函数；报错闭环（10）：无未解决运行错误，写失败可感知。
- **现存问题**：GUI 目前只显示最近一次历史路径，尚无历史文件列表/加载浏览；JSON 不嵌入自身哈希，哈希由运行报告携带；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 60：mock 单步历史文件浏览器与只读回放

- **动作**：任务页新增历史文件浏览器，列出 `mock_step_run_*.json`，选择后只读加载到现有逐步表格、证据面板和前后帧预览；不创建 worker、不执行动作、不改变标注库。
- **实现**：`load_mock_step_history()` 校验 JSON、`mode=mock` 和 `history` 列表并返回 SHA-256；`TasksPage._refresh_history_files()` 按修改时间倒序扫描最近 100 个文件，`_load_history_file()` 加载报告、恢复预览/表格/证据并显示“历史回放/只读”。损坏 JSON、非 mock 文件和缺失字段均在页面显示错误。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `34 passed in 5.65s`，新增加载校验/哈希、浏览器列表与加载、加载不执行 worker/输入、损坏文件提示；GUI/运行时聚焦回归 `79 passed in 8.69s`。
- **可见 GUI 实测**：连续 10 步请求在第 3 步停止后，浏览器列出并加载 `mock_step_run_1795523466503185600.json`，恢复 3 行历史，状态“已加载…（只读）”，摘要“历史回放：login#0 -> loading#3”，未创建 worker、未发送输入、伪标签 0。截图 `data/reports/iteration60_history_browser/mock_step_history_browser.png` 为 1360×900、58933 字节，视觉确认文件下拉框、加载按钮、3 行记录和只读状态。
- **报错闭环**：本轮运行与测试无未解决错误；损坏文件由测试构造 `{broken`，GUI 正确显示 `JSONDecodeError`，未崩溃。
- **验证**：CPU 全量回归 `460 passed, 2 warnings in 81.36s`，退出码 0，日志 `data/reports/iteration60_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：持久化历史在可见 GUI 中成功列出并只读回放；稳定（9）：460 项回归通过，损坏文件与无执行路径有测试；可复用（9）：任意 mock 历史文件共用加载器；报错闭环（10）：无未解决运行错误。
- **现存问题**：浏览器当前一次加载整个 run，尚未支持按表格行选择查看单步证据/状态；历史文件无删除/归档管理；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 61：历史逐行选择与单步证据详情

- **动作**：历史表格新增行选择联动，加载后默认显示第 1 步，点击任意行切换该步前后状态、子目标、动作、识别结果、NN known/OOD 和完整感知证据；全程只读。
- **实现**：`_render_step_history(select_first=True)` 使用 Fluent `TableWidget.setCurrentCell()` 选中首行并直接调用 `_show_history_item()`；`itemSelectionChanged` 连接 `_on_history_row_selected()`，按 `_step_history_items` 当前行更新摘要与证据 JSON。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `35 passed in 6.55s`，新增默认首步、切换第二步、证据 `frame_seq` 同步及不创建 worker/输入；GUI/运行时聚焦回归 `80 passed in 8.25s`。
- **可见 GUI 实测**：加载 3 步历史后选择第 2 步，摘要为 `loading#1 -> loading#2｜子目标=回到主界面｜动作=wait(0.50s)｜ok=True｜识别=loading/1.000｜NN known=False｜OOD=0.494｜只读`，证据 `frame_seq=2`，表格第 2 行高亮。截图 `data/reports/iteration61_history_detail_fixed/mock_step_history_detail.png` 为 1360×900、75566 字节。
- **报错闭环**：首次测试显示加载后仍为整段摘要，诊断得到 `AttributeError: 'TableWidget' object has no attribute 'setCurrentRow'`；Fluent 表格 API 与 Qt 基类不同，改用 `setCurrentCell()` 并直接显示首条数据。测试夹具曾因 history 证据缺少 `fusion` 报 `KeyError`，补齐夹具后通过。首次详情截图滚动到页面顶部未拍到摘要，改为滚动到 `step_summary` 实际坐标后复拍成功。
- **验证**：CPU 全量回归 `461 passed, 2 warnings in 79.65s`，退出码 0，日志 `data/reports/iteration61_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：逐行摘要和证据同步切换；稳定（9）：461 项回归通过；可复用（9）：任意历史 run 复用同一选择逻辑；报错闭环（10）：Fluent API、夹具缺失和截图滚动均有根因、修正与复跑。
- **现存问题**：当前只保存 run 首尾帧，单步详情没有对应图像；历史文件仍无删除/归档；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 62：单步识别帧持久化与详情图像回放

- **动作**：连续 mock 单步为每个识别帧保存 PNG，并在历史 JSON 中记录 `frame_path/frame_sha256`；历史详情显示选中步画面、下一帧画面和单步帧路径，旧历史缺少帧字段时明确提示且仍可读。
- **实现**：`MockStepWorker` 在 `Engine.step()` 后取 `task_ctx.perception.frame.image`，通过既有 `save_frame()` 写入 `step_XX_<run_id>.png` 并计算 SHA-256；`_show_history_item()` 使用当前项和下一项帧更新两个预览，缺失时显示占位文本。
- **回归实测**：Ruff `All checks passed!`；任务页测试 `36 passed in 5.62s`，新增单步帧路径/哈希、前后预览和旧历史无帧兼容；GUI/运行时聚焦回归 `81 passed in 9.32s`。
- **可见 GUI 实测**：3 步运行生成 3 张 PNG，选择第 2 步后左侧显示 0% 加载帧、右侧显示 37% 加载帧；`step_frame_count=3`、选中帧 SHA-256 `eb93831d…a2a5`、`before_preview_rendered=true`、`after_preview_rendered=true`。截图 `data/reports/iteration62_step_frames/mock_step_history_detail.png` 为 1360×900、65153 字节。
- **报错闭环**：首次 Ruff 报 `F821 Undefined name root`（验证脚本统计单步帧时误用变量名），根因是脚本目录变量为 `out_dir`；改为 `out_dir.glob("step_*.png")` 后 Ruff 通过，36 项测试与可见流程复跑成功。
- **验证**：CPU 全量回归 `462 passed, 2 warnings in 80.03s`，退出码 0，日志 `data/reports/iteration62_full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示；GUI 运行另有既有 `pynvml` 弃用 FutureWarning。
- **评分（满分 10）**：**9.5**。功能跑通（10）：3 张单步帧落盘并在详情回放；稳定（9）：462 项回归通过；可复用（9）：任意步数/任务复用同一帧保存逻辑；报错闭环（10）：`root` 未定义已修正并复跑。
- **现存问题**：历史回放仍是手动选行，尚无自动播放/速度控制；帧文件无自动清理策略；未连接真实游戏、未发送真实游戏键鼠输入。

## 轮次 63：核心 GUI 文案简化且保持后台契约

- **动作**：只改任务页、画面识别页、运行记录页及导航的显示文案，把 `mock/real`、预检、门禁、NN/OOD、待消费、Q 值等术语改为“练习/游戏模式、运行前检查、识别检查、AI 判断/陌生度、待处理、操作经验”；任务参数标签同步中文化。后台配置键、任务 ID、报告 schema 和安全判断条件不变。
- **实现**：`context.py` 增加场景中文名；`tasks.py` 使用中文标签映射并通过 `currentData()` 读取原场景 ID；`diagnostic.py` 任务下拉框显示中文、`currentData()` 传给 worker；`experience.py` 来源下拉框显示“全部来源/人工/自动”，筛选与导出仍使用 `all/human/pseudo`。Fluent ComboBox 通过 `setItemData()+findData()+setCurrentIndex()` 绑定和选择 ID。
- **回归实测**：三个 GUI 测试文件 `58 passed`；CPU 全量回归 `462 passed, 2 warnings in 78.93s`，退出码 0，日志 `data/reports/iteration63_full_pytest_summary.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：任务页连续试运行 3 步，历史 JSON 记录 3 步且状态为“运行记录已打开（未执行动作）”，`wall_ms=1067.77ms`、`real_game_connected=false`、`keyboard_mouse_input_sent_to_game=false`；截图 `data/reports/iteration63_plain_gui/mock_step_history_detail.png`。识别页对既有真实截图夹具完成离线识别，`primary=battle`、`wall_ms=3366.98ms`、`dry_run=true`、`input_sent=false`，截图 `data/reports/iteration63_plain_gui/diagnostic_result.png`。隔离标注链路得到“识别检查未通过”、人工标注 1 条、运行记录汇总“待处理 1 条（共 1 条）”，导出 1 条且 `consumed=false`，截图 `data/reports/iteration63_plain_gui/label_flow/experience_pending_labels.png`。
- **报错闭环**：首次聚焦运行在 `tasks.py:128` 抛出 `AttributeError: 'ComboBox' object has no attribute 'setCurrentData'. Did you mean: 'currentData'?`，诊断页同类错误导致 46 个 setup error；根因是当前 QFluentWidgets 的 `addItem(text, data)` 忽略第二参数且没有 `setCurrentData`。改为显式 `setItemData()` 后复跑剩 3 个旧文案断言，更新后剩 1 个旧截图失败文案，再更新后 `58 passed`。首次完整错误日志：`data/reports/iteration63_gui_initial_failure.log`。最终复用输出目录复跑任务页时又触发 `RuntimeError: 单步帧数量异常：6`，根因是脚本把上一轮 3 张旧帧计入本轮；改为只统计当前历史记录引用的帧路径后，同目录复跑得到 3 步、`wall_ms=1067.77ms`、退出码 0。
- **验证**：本轮修改文件 Ruff `All checks passed!`；可见脚本 `verify_mock_step.py`、`verify_diagnostic_report.py`、`verify_real_mode_preflight.py` 均退出码 0。
- **评分（满分 10）**：**9.5**。功能跑通（10）：三个页面及后台 ID 链路实测通过；稳定（9.5）：58 项聚焦与 462 项全量回归通过；可复用（9.5）：中文显示与原始 ID 分离，报告格式不变；报错闭环（10）：ComboBox API 错误有完整栈、根因、修正和复跑。
- **现存问题**：高级识别详情仍保留 `labels/model/screen_id` 等原始字段，便于排查但不够通俗；真实游戏当前未运行，真实输入未验证、未发送。

## 轮次 64：待标注页文案简化并保持原 ID 保存

- **动作**：把“标注队列/未知界面帧/拒识证据/NN known/OOD/model/门禁”等显示术语改为“待标注/需要确认的画面/识别详情/AI 熟悉/陌生度/模型/检查结果”；界面下拉框显示中文名称，保存时仍写原 `screen_id`。
- **实现**：`labeling.py:_screen_name()` 从 `ScreenNode.cn_name` 读取中文名；下拉框通过 `setItemData()+findData()+currentData()` 绑定原 ID；额外提示列表把 ID 存入 `Qt.UserRole`；证据展示只改文案，`meta["rejection"]` 和 sidecar JSON 字段不变。
- **回归实测**：待标注页 `6 passed`；CPU 全量回归 `463 passed, 2 warnings in 81.54s`，退出码 0，日志 `data/reports/iteration64_full_pytest.log`。新增测试验证显示“战斗”但保存 `screen_id=battle`。
- **可见 GUI 实测**：隔离链路完成“预检→识别检查拒绝→加入待标注→人工保存”。报告 `selected_screen=战斗`、`screen_id=battle`、`pending=1`、`save_button_enabled=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。截图 `data/reports/iteration64_plain_labeling/labeling_queue.png` 和 `labeling_saved.png` 均为 1360×900，视觉确认中文界面名、识别详情和保存状态。
- **报错闭环**：本轮首次聚焦测试和可见 GUI 流程均通过，没有未解决运行错误。
- **验证**：本轮修改文件 Ruff `All checks passed!`；可见脚本 `verify_real_mode_preflight.py` 退出码 0。
- **评分（满分 10）**：**9.5**。功能跑通（10）：中文显示与原 ID 保存均实测通过；稳定（9.5）：463 项全量回归通过；可复用（9.5）：所有 ScreenGraph 界面复用同一中文名映射；报错闭环（10）：本轮无运行错误。
- **现存问题**：证据栏仍显示模型版本原字符串，保存提示仍包含原界面 ID；真实游戏当前未运行，真实输入未验证、未发送。

## 轮次 65：AI 模型页文案简化且不触发训练

- **动作**：把“自我迭代、回归门禁、previous/current、val_acc/auroc/fpr95、backend/device/OOD”等显示术语改为“模型更新、质量检查、更新前/更新后、准确率/分辨力/误判率、运行方式/设备/陌生画面检测”。
- **实现**：`model.py:METRIC_LABELS` 只改表格显示名，原始 `METRIC_ROWS` 键和报告路径不变，并给指标单元格加原始键 tooltip；`workers.py` 的更新提示改为“模型更新进行中”。模型信息、数据集统计、版本历史和更新结果均改为中文说明。
- **回归实测**：模型页聚焦测试 `4 passed`；CPU 全量回归 `465 passed, 2 warnings in 90.16s`，退出码 0，日志 `data/reports/iteration65_full_pytest.log`。新增静态中文标签和模型信息中文说明测试。
- **可见 GUI 实测**：启动 1360×900 主窗口并打开 AI 模型页，真实读取当前模型信息；截图 `data/reports/iteration65_plain_model/model_page.png` 显示“训练数据与待办、当前模型、模型更新、更新前/更新后”。脚本明确输出 `training_started=false`，没有点击更新按钮或调用训练。
- **报错闭环**：本轮首次聚焦测试和可见 GUI 流程均通过，没有未解决运行错误。
- **验证**：本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：中文模型页真实加载并通过；稳定（9.5）：465 项全量回归通过；可复用（9.5）：原始指标键继续用于报告和 tooltip；报错闭环（10）：本轮无运行错误。
- **现存问题**：运行方式、设备等值仍保留 `onnx/cuda` 等原字符串，更新原因也可能是英文诊断文本；本轮未执行真实训练。

## 轮次 66：设置页文案简化且保持配置契约

- **动作**：把“截图后端、PrintWindow、FPS、守卫、日志级别”等术语改为“画面捕获、捕获方式、每秒最多截图、安全保护、日志详细程度”；捕获方式和日志级别显示中文，保存仍写原值。
- **实现**：`settings.py` 增加 `CAPTURE_BACKEND_NAMES`、`LOG_LEVEL_NAMES` 和 `GUARD_REASON_NAMES`；下拉框通过 `setItemData()+findData()+currentData()` 绑定原值；安全状态报告改为“保护/等待/要求前台/检测到人工/游戏前台/让出次数”。配置键、默认值和保存路径不变。
- **回归实测**：设置页 `3 passed`；CPU 全量回归 `468 passed, 2 warnings in 78.05s`，退出码 0，日志 `data/reports/iteration66_full_pytest.log`。新增中文显示与原值保存、配置落盘、安全状态中文说明测试。
- **可见 GUI 实测**：启动 1360×900 主窗口并打开设置页，真实显示“自动选择/常规信息”，对应数据仍为 `auto/INFO`；截图 `data/reports/iteration66_plain_settings/settings_page.png`。脚本明确输出 `config_saved=false`，没有修改真实配置文件。
- **报错闭环**：首次 Ruff 报 `F401: pathlib.Path imported but unused`，根因是测试直接使用 `tmp_path`，删除未使用导入后 Ruff 与 3 项测试复跑通过。
- **验证**：本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：中文设置页真实加载并通过；稳定（9.5）：468 项全量回归通过；可复用（9.5）：所有选项复用中文名映射，配置契约不变；报错闭环（10）：未使用导入错误已定位、修正并复跑。
- **现存问题**：设置页只展示常用项，高级配置仍需编辑 YAML；可见运行未保存真实配置，真实游戏输入未验证、未发送。

## 轮次 67：首页快速开始与快捷入口

- **动作**：首页新增“快速开始”卡片和“去练习/识别一张画面/打开设置”三个按钮；仪表盘列名改为“当前界面/识别成功/操作依据/运行记录”，预览提示使用中文练习场景名。
- **实现**：`dashboard.py` 新增三个跳转方法，分别调用主窗口 `switch_to_index(1/2/6)`；“去练习”同时把任务页切回练习模式。原有实时预览、状态卡、证据条、候选列表和步骤表保持不变。
- **回归实测**：首页 `3 passed`；CPU 全量回归 `471 passed, 2 warnings in 81.31s`，退出码 0，日志 `data/reports/iteration67_full_pytest.log`。新增指引文案、快捷跳转和识别状态中文测试。
- **可见 GUI 实测**：合成练习环境启动 1360×900 首页，截图 `data/reports/iteration67_home_guide/homepage.png`；实际点击三个按钮后分别进入任务、画面识别、设置页，脚本输出 `shortcuts=tasks,diagnostic,settings PASS`、`real_game_connected=false`。
- **报错闭环**：首次 Ruff 报 9 条 `E702 Multiple statements on one line`，根因是原状态标签创建与赋值使用分号写在同一行；拆成独立语句后 Ruff 和 3 项首页测试复跑通过。
- **验证**：本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：首页指引和三个快捷入口实测通过；稳定（9.5）：471 项全量回归通过；可复用（9.5）：复用主窗口页签索引，不新增路由；报错闭环（10）：E702 已定位、修正并复跑。
- **现存问题**：状态卡中的界面 ID 仍显示 `login/world` 等原值；首次运行指引尚未持久化“已阅读”状态；真实游戏输入未验证、未发送。

## 轮次 68：日志页中文级别与警告筛选

- **动作**：日志页新增“只看警告和错误”开关和显示计数，级别显示改为“调试/信息/警告/错误/严重错误/提醒”，清空按钮改为“清空显示”。
- **实现**：`logpage.py` 使用 `_records` 保存原始级别、文本和时间；`_render_records()` 按开关重绘，`FILTER_LEVELS` 保留 WARNING/WARN/ERROR/CRITICAL/ALERT；颜色和 HTML 转义保持不变，清空同时清空记录与视图。
- **回归实测**：日志页 `4 passed`；CPU 全量回归 `475 passed, 2 warnings in 80.16s`，退出码 0，日志 `data/reports/iteration68_full_pytest.log`。新增中文级别、筛选重绘、warn 映射和清空测试。
- **可见 GUI 实测**：写入 4 条样本日志后开启筛选，截图 `data/reports/iteration68_readable_logs/log_page_filtered.png` 显示“警告/错误”两条；脚本输出 `visible=显示 2 条 stored=4`、`filter=PASS`。
- **报错闭环**：本轮首次聚焦测试和可见 GUI 流程均通过，没有未解决运行错误。
- **验证**：本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：中文级别和筛选实测通过；稳定（9.5）：475 项全量回归通过；可复用（9.5）：所有日志入口共用同一记录与渲染逻辑；报错闭环（10）：本轮无运行错误。
- **现存问题**：日志页尚无搜索和文件导出；筛选只影响当前视图，不修改原始记录；真实游戏输入未验证、未发送。

## 轮次 70：同类项目 GUI 实现与设计原因补充调研

- **动作**：按用户补充要求，不只调研功能逻辑，还实读 M7A、OneDragon、SRC、SRA 的 GUI 入口、导航、设置、日志、任务控制、线程桥接和异常恢复源码，并解释为什么这样设计。
- **实现**：新增 `scripts/research_peer_gui.py`，通过 `gh api` 抓取 4 个仓库元数据和 26 个关键文件，提取含 GUI/QThread/QProcess/Signal/config/log/pause/stop/progress 等关键词的代码片段；输出 `data/reports/iteration70_peer_gui/source_evidence.json`。`RESEARCH.md §4.2` 增加逐项目实现、设计原因、风险和 AstralPilot 对照表。
- **回归实测**：研究脚本与暂停中的启动器模块聚焦测试 `6 passed`；CPU 全量回归 `481 passed, 2 warnings in 99.69s`，退出码 0，日志 `data/reports/iteration70_full_pytest.log`。
- **真实源码证据**：M7A `app/main_window.py::initNavigation`、`app/log_interface.py` 的 QProcess、`module/config/config.py` 的原子替换；OneDragon `AppRunner(QThread)`、`LogDisplayCard.update_frequency=100`、`ContextEventBus` 线程池；SRC `AlasGUI`、`modified_config_queue`、独立 `multiprocessing.Process`；SRA `SukiSideMenu`、`StatusCard.vue` 百分比进度、`ConfigService.Save()`、`asyncio.Queue` 日志流。
- **设计结论**：P0 做“错误恢复卡 + 任务页常驻运行状态”，P1 做“设置脏状态/批量保存 + 日志自动滚动暂停/导出”，P2 再做命令面板、浮层和多实例配置。
- **报错闭环**：精确抽查时首次出现 `UnicodeDecodeError: 'gbk' codec can't decode byte 0x80`，根因是 Windows 子进程默认 GBK 解码 GitHub JSON；改为显式 `encoding='utf-8', errors='replace'` 后复跑成功。
- **评分（满分 10）**：**9.5**。功能跑通（10）：4 个活跃仓库、26 个文件真实抓取并核实；稳定（9.5）：481 项全量回归通过；可复用（9.5）：研究脚本可重复刷新证据；报错闭环（10）：GBK 解码错误已定位、修正并复跑。
- **现存问题**：部分“为什么这样设计”属于基于源码结构的推断，报告已明确标注；SRA 当前提交的桌面页面宿主完整性仍需构建验证；本轮未实施新的 GUI 功能，启动器任务保持暂停。

## 轮次 71：任务失败恢复卡与练习模式安全重试

- **动作**：任务页新增失败恢复卡，显示完整失败原因、当前只读画面和建议动作；练习模式可保留原任务设置直接重试，游戏模式禁用一键重试并要求重新预检/识别检查，“人工处理”只发停止请求，不创建新输入。
- **借鉴落地**：参考 StarRailCopilot `module/webui/process_manager.py` 的 `RequestHumanTakeover`（失败后保存证据并退出自动执行）、SRA `Runner` 的 failed 状态与 `StatusCard.vue` 的常驻状态卡、M7A `app/log_interface.py` 的停止/继续控制；本项目将“原因 + 画面 + 建议 + 重试/人工处理”集中在 `astralpilot/gui/pages/tasks.py` 的恢复卡，真实模式安全门禁不变。
- **实现**：`_show_recovery()` 统一接管任务返回 failed、EngineWorker 异常和 MockStepWorker 异常；`_on_engine(idle)` 保留恢复卡失败原因，避免空闲事件覆盖；`_retry_recovery()` 仅允许 mock，按来源重跑任务或连续试运行；`_take_over()` 请求停止并释放控制，不启动任务。新增 `scripts/verify_task_recovery.py` 作为可见 GUI 复现入口。
- **回归实测**：Ruff `All checks passed!`；任务页聚焦 `41 passed in 7.46s`；CPU 全量回归 `484 passed, 2 warnings in 87.26s`，退出码 0，日志 `data/reports/iteration71_task_recovery/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：`sandbox/daily/max_steps=1` 两次真实 mock 运行均返回 `failed（1 步，奖励 0.12）子目标未达成：回到主界面`；恢复卡显示该原因和加载画面，点击“重新练习”创建新 worker 并隐藏旧卡，第二次失败后卡片恢复，点击“收起”后隐藏。报告 `controller_backend=mock`、`capture_backend=synthetic:sandbox`、`real_game_connected=false`、`keyboard_mouse_input_sent_to_game=false`；截图 `data/reports/iteration71_task_recovery/task_recovery_card.png`（51995 字节）已视觉确认原因、画面、重新练习和人工处理按钮均可见。
- **报错闭环**：聚焦测试首次得到 `AssertionError: assert '已停止：需要处理' == '失败：子目标未达成：每日签到'`，根因是 `Ev.TASK(failed)` 后到的 `Ev.ENGINE(idle)` 覆盖状态；改为 idle 时读取恢复卡原因，复跑 `41 passed`。可见脚本首次得到 `NameError: name 'Qt' is not defined`，根因是验证脚本漏导入 `Qt`；补齐 `from PySide6.QtCore import QPoint, Qt` 后 Ruff 与可见流程复跑成功。
- **评分（满分 10）**：**9.5**。功能跑通（10）：任务/异常/试运行失败均显示恢复卡，mock 重试与收起实测通过；稳定（9.5）：484 项全量回归通过，真实模式重试被禁用；可复用（9.5）：三类失败共用同一恢复卡，验证脚本支持四类任务和六种练习场景；报错闭环（10）：状态覆盖与漏导入均有根因、修正和复跑。
- **现存问题**：恢复卡显示的是失败后的当前只读画面，不是故障瞬间的历史帧；未连接真实游戏、未发送真实游戏键鼠输入。下一轮可推进 P1 的设置页未保存提示与批量保存。

## 轮次 72：设置页草稿状态、撤销修改与统一保存

- **动作**：设置页编辑先进入草稿，显示“有未保存的修改”；点击“保存设置”一次性写入全部设置，点击“撤销修改”恢复上次保存值；保存失败时保留界面草稿并恢复内存配置，避免部分应用。
- **借鉴落地**：参考 StarRailCopilot `module/webui/widgets.py` 与 `modified_config_queue` 的“修改进入队列、后台统一校验保存”，以及 SRA `SettingsService.Save()` 的脏状态/防抖保存思路；本项目采用更直观的显式“保存/撤销”，不在每次控件变化时写盘，配置键和默认值不变。
- **实现**：`settings.py:_collect_values()` 汇总 7 个可编辑项，`_mark_dirty()` 比较草稿与上次保存快照，`_revert()` 无写盘恢复控件和内存配置，`_save()` 成功后才应用日志级别并清除脏状态，失败时回滚内存配置但保留草稿。新增 `scripts/verify_settings_draft.py` 作为可见 GUI 复现入口。
- **回归实测**：Ruff `All checks passed!`；设置页聚焦 `7 passed in 2.07s`；CPU 全量回归 `488 passed, 2 warnings in 82.20s`，退出码 0，日志 `data/reports/iteration72_settings_draft/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：隔离配置文件初始不存在；修改捕获方式、FPS、等待时间和日志级别后显示未保存提示，内存配置与磁盘均未变化；撤销后全部恢复且文件仍不存在；再次修改并点击保存后生成 3053 字节 YAML，独立 `Config.load()` 读到 `mss/24/3.5/ERROR`，脏状态清除。截图 `settings_initial.png`、`settings_dirty.png`、`settings_reverted.png`、`settings_saved.png` 已逐张视觉确认；报告 `real_game_connected=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮首次聚焦测试和可见 GUI 流程均通过，没有未解决运行错误；保存失败路径由单元测试注入 `OSError: disk full`，验证草稿保留、内存回滚、文件未生成。
- **评分（满分 10）**：**9.5**。功能跑通（10）：未保存、撤销、统一保存和失败回滚均实测通过；稳定（9.5）：488 项全量回归通过；可复用（9.5）：7 个设置项共用草稿快照和保存入口，验证脚本可重复运行；报错闭环（10）：无未解决运行错误，模拟保存失败有明确恢复行为。
- **现存问题**：尚未增加离开设置页前的未保存确认；可见验证使用隔离配置，未修改用户真实配置文件；未连接真实游戏、未发送真实游戏键鼠输入。下一轮可推进 P1 的日志页自动滚动暂停与导出。

## 轮次 73：日志页自动滚动暂停与恢复

- **动作**：日志默认跟随最新；用户向上滚动后暂停自动跟随，新日志继续收集但不改变回看位置；滚动到底部或点击“回到最新”恢复跟随，也可用开关关闭自动滚动。
- **借鉴落地**：参考 StarRailOneDragon `src/one_dragon_qt/widgets/log_display_card.py` 的“用户滚动时暂停自动跟随、停止滚动后恢复”，以及 SRA `SRACore/services/log_stream.py` 的持续日志流；本项目直接在 `LogPage` 中保存滚动位置并重建视图，保持现有 2000 条上限和警告筛选。
- **实现**：`_render_records()` 在跟随状态下移动到滚动条底部，在暂停状态下恢复原位置；`_on_scroll_changed()` 区分用户回看与回到底部；`_on_auto_follow_changed()` 和 `_go_latest()` 恢复跟随。新增 `scripts/verify_log_follow.py` 作为可见 GUI 复现入口。
- **回归实测**：Ruff `All checks passed!`；日志页聚焦 `8 passed in 3.01s`；CPU 全量回归 `492 passed, 2 warnings in 82.00s`，退出码 0，日志 `data/reports/iteration73_log_follow/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：写入 120 条练习日志后自动位于底部；向上滚动到 0 后状态变为“已暂停，正在回看”，再写入 20 条日志，滚动值仍为 0、计数变为 140；点击“回到最新”恢复到底部，关闭开关后新增日志不跟随，重新打开后回到最新。三张截图 `log_following.png`、`log_paused.png`、`log_resumed.png` 已逐张视觉确认；报告 `real_game_connected=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮首次聚焦测试和可见 GUI 流程均通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：自动跟随、回看暂停、按钮恢复和开关关闭均实测通过；稳定（9.5）：492 项全量回归通过；可复用（9.5）：所有日志来源共用同一滚动策略，验证脚本可重复运行；报错闭环（10）：无未解决运行错误。
- **现存问题**：日志导出尚未实现；未连接真实游戏、未发送真实游戏键鼠输入。下一轮单独实现日志页当前筛选结果的只读导出。

## 轮次 74：日志页当前筛选结果只读导出

- **动作**：日志页新增“导出日志”，按当前“只看警告和错误”筛选生成 UTF-8 文本，保留完整原文，不截断为界面显示的 400 字；导出不清空记录、不改变筛选和滚动位置。
- **借鉴落地**：参考 M7A `app/log_interface.py` 的 `QProcess + MergedChannels` 日志收集/展示分离，以及 StarRailCopilot `module/webui/process_manager.py` 的队列日志与人工处置证据；本项目直接导出 `LogPage._records` 中的原始记录，并用临时文件原子替换目标文件。
- **实现**：`_export_logs()` 过滤当前记录、显式 UTF-8 字节写入 `.tmp` 后 `replace()`，返回路径、条数、字节数和 SHA-256；空筛选不写文件，异常显示完整类型并清理临时文件。新增 `scripts/verify_log_export.py` 作为可见 GUI 复现入口。
- **回归实测**：Ruff `All checks passed!`；日志页聚焦 `13 passed in 3.93s`；CPU 全量回归 `497 passed, 2 warnings in 82.02s`，退出码 0，日志 `data/reports/iteration74_log_export/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：写入 30 条练习日志并开启警告筛选，点击“导出日志”生成 11 条、454 字节文件；独立读取确认不含 `[INFO]`，SHA-256 为 `42c989fa172952049bf7133148c9b629e12aac6674b73301769e3e2c518334c2`；页面记录、视图和筛选状态均未变化。截图 `data/reports/iteration74_log_export/log_export_result.png` 已视觉确认导出按钮、路径、条数和校验值。
- **报错闭环**：聚焦测试首次得到 `AssertionError: assert '第一行\n第二行' in '...第一行\r\n第二行\r\n'`，根因是 Windows `Path.write_text()` 文本模式自动转换换行；改为 `tmp.write_bytes(text.encode("utf-8"))` 后复跑 `13 passed`，可见导出哈希同步通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：筛选导出、完整文本、哈希和只读状态均实测通过；稳定（9.5）：497 项全量回归通过；可复用（9.5）：所有日志来源和筛选状态共用同一导出函数，验证脚本可重复运行；报错闭环（10）：CRLF 换行问题有完整报错、根因、修正和复跑。
- **现存问题**：导出使用默认目录和自动文件名，尚未提供文件对话框；未连接真实游戏、未发送真实游戏键鼠输入。下一轮回到核心缺口，先核查真实游戏只读采集/标注链路，补足未验证的非战斗负样本采集闭环。

## 轮次 75：完整游戏画面只读单帧采集与 manifest

- **动作**：新增 `scripts/capture_real_frame.py`，采集一张完整 16:9 游戏画面，写入 PNG 和 `manifest.json`，记录标签、说明、来源、尺寸、后端、窗口标题和 SHA-256；重复画面复用原文件，不创建输入控制器。
- **借鉴落地**：截图复用 `astralpilot/capture/window.py` 的只读 `WindowCapture`（该实现已借鉴 M7A/OneDragon 的 PrintWindow/BitBlt 思路）；manifest 原子写入参考 M7A `module/config/config.py` 的临时文件 + `os.replace()` 模式。
- **实现**：`save_capture()` 统一处理窗口截图和离线图片，`capture_window()` 只实例化 `WindowCapture` 并保证 `close()`，`load_manifest()/write_manifest()` 校验和原子保存；`--image` 模式完全不打开游戏窗口，`--source-kind fixture` 明确区分测试夹具。新增 `scripts/verify_real_frame_capture.py` 串联导入、去重、哈希和语料审计。
- **回归实测**：Ruff `All checks passed!`；采集器聚焦 `8 passed in 0.20s`；CPU 全量回归 `505 passed, 2 warnings in 82.76s`，退出码 0，日志 `data/reports/iteration75_real_frame_capture/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **实际运行**：既有真实 battle 截图离线导入后 SHA-256 为 `bbf95f99…049d`，重复导入返回 `duplicate=true/written=false` 且只保留一个文件；mockgame world 夹具以 `source_kind=fixture` 写入第二个文件，manifest 共 2 帧且哈希全部通过；离线审计得到 `battle=1/non_battle_candidate=1/unknown=0`、门禁通过，但报告明确 `real_non_battle_samples_added=0`。
- **报错闭环**：聚焦测试首次得到 `AssertionError: assert None`，根因是测试把 `numpy.ndarray.tofile()` 的无返回值当作失败；改用 `cv2.imwrite()` 后复跑 `8 passed`。生产采集代码未出现运行异常。
- **评分（满分 10）**：**9.0**。功能跑通（9）：离线导入、窗口采集测试替身、去重、manifest 和审计均通过，但真实窗口现场采集未运行；稳定（9.5）：505 项全量回归通过，损坏 manifest 和写失败有测试；可复用（9.5）：窗口/离线/夹具共用同一保存函数；报错闭环（10）：夹具返回值误用已定位、修正和复跑。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场采集尚未验证；当前只支持单帧，尚未接入 GUI 批量采集。下一轮可补“非战斗采集清单 + 批量只读模式”，但必须继续区分真实样本与 fixture。

## 轮次 76：非战斗采集清单与只读批量模式

- **动作**：新增清单驱动的批量只读采集器，示例清单包含登录、主菜单、大世界、大地图、每日实训、邮件 6 个非战斗画面；实时模式每项提示用户手动切换画面后按 Enter，只调用 `WindowCapture`，不自动导航、不发送键鼠输入。
- **借鉴落地**：复用轮次 75 的 `capture_real_frame.save_capture()/capture_window()`；清单报告原子写入沿用 M7A `module/config/config.py` 的临时文件 + `os.replace()` 模式。
- **实现**：`load_checklist()` 校验 schema、label 和重复项；`run_checklist()` 逐项采集，单项失败记录 error 并继续，汇总 captured/duplicates/errors；离线 `--image-dir` 模式强制标记 `source_kind=fixture`。新增 `scripts/verify_real_checklist.py` 生成 6 张 mock 夹具、联系表、manifest 和审计报告。
- **回归实测**：Ruff `All checks passed!`；清单聚焦 `6 passed in 0.31s`；CPU 全量回归 `511 passed, 2 warnings in 83.99s`，退出码 0，日志 `data/reports/iteration76_real_checklist/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **实际运行**：6 张 mockgame 夹具全部采集成功，`captured=6/duplicates=0/errors=0`，manifest 6 帧且全部为 fixture；离线审计 `battle=0/non_battle_candidate=5/unknown=1`，门禁通过；联系表已逐张视觉确认。报告明确 `real_non_battle_samples_added=0`、`game_window_connected=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：首次 Ruff 报 `F401: cv2 imported but unused` 和 `F401: numpy imported but unused`，根因是清单脚本只调用采集器、未直接使用图像库；删除两个导入后 Ruff 与 6 项测试复跑通过。
- **评分（满分 10）**：**9.0**。功能跑通（9）：离线清单、去重、错误继续和窗口采集替身通过，真实窗口现场批量采集未运行；稳定（9.5）：511 项全量回归通过；可复用（9.5）：任意 JSON 清单和单帧采集器复用；报错闭环（10）：未使用导入已定位、修正和复跑。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场批量采集未验证；当前需要用户在终端手动切画面。下一轮可把清单采集接入 GUI 的待标注页，显示当前项、完成数和跳过操作，仍不自动切换游戏画面。

## 轮次 77：待标注页 GUI 清单采集控制

- **动作**：待标注页新增“非战斗画面采集清单”卡片，显示当前项、进度和“开始采集/采集当前画面/跳过这一项/停止采集”；采集在 `ChecklistCaptureWorker(QThread)` 中执行，只调用 `WindowCapture`，不创建输入控制器。
- **借鉴落地**：参考 M7A `app/home_interface.py` 的任务卡入口和 StarRailOneDragon `src/sr_od/gui/interface/one_dragon/sr_one_dragon_interface.py` 的常驻运行控制区；本项目把清单进度与采集控制放在待标注页顶部，保留原标注队列不变。
- **实现**：`labeling.py` 加载默认 6 项清单，维护 index/results/active 状态；worker 成功或失败通过 Qt Signal 回主线程，失败可重试或跳过；停止/完成时原子写入 `checklist_report.json`，统计 captured/duplicates/skipped/errors。新增 `scripts/verify_gui_checklist_capture.py` 做可见 GUI 验证。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `10 passed in 3.18s`；CPU 全量回归 `515 passed, 2 warnings in 82.89s`，退出码 0，日志 `data/reports/iteration77_gui_checklist/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：启动 1360×900 Windows 窗口并打开待标注页，清单显示 6 项；实际点击开始、采集、跳过、再采集、停止，得到 `captured=2/skipped=1/errors=0/current_index=3`，报告包含两条 fixture 路径和 SHA-256。开始与采集后截图已逐张视觉确认当前项、进度条和按钮状态；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.0**。功能跑通（9）：可见 GUI 开始/采集/跳过/停止/报告通过，但真实窗口现场采集未运行；稳定（9.5）：515 项全量回归通过，失败重试和停止报告有测试；可复用（9.5）：清单卡片复用 CLI 采集器和 worker；报错闭环（10）：无未解决运行错误。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证；卡片尚未显示最近采集画面，用户切错界面时只能靠文件名判断。下一轮增加“最近采集画面”预览，仍不自动切换游戏画面。

## 轮次 78：清单采集最近画面预览

- **动作**：待标注页清单卡片新增最近采集画面预览，采集或重复复用后立即显示 PNG、文件名和 SHA-256 前 12 位；开始新清单时清空，跳过或失败时保留上一张有效画面。
- **实现**：复用 `imread_unicode()` 解码中文路径、`bgr_to_qimage()` 转换和 `QPixmap.scaled()` 保持 16:9；`_set_checklist_preview()` 统一处理占位、正常图片和缺失文件。新增测试覆盖初始占位、采集后渲染、哈希显示和缺图提示。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `11 passed in 3.01s`；CPU 全量回归 `516 passed, 2 warnings in 94.44s`，退出码 0，日志 `data/reports/iteration78_capture_preview/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：开始截图显示“尚未采集画面”；首次采集后预览渲染 login 夹具，标签为 `最近采集：login_...png｜校验=a9e799bf276f`；跳过一项并再次采集后预览更新为 world 夹具，当前 3/6。两张截图已逐张视觉确认；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：首次 Ruff 报 `F821: Undefined name QLabel`，随后 11 项测试全部 setup error，完整错误为 `NameError: name 'QLabel' is not defined`（`labeling.py:131`）；根因是新增预览控件漏导入 Qt 标签类。补充 `from PySide6.QtWidgets import QLabel` 后 Ruff 通过，11 项测试和可见 GUI 流程复跑成功。
- **评分（满分 10）**：**9.0**。功能跑通（9）：占位、采集预览、重复预览和缺图提示通过，真实窗口画面未验证；稳定（9.5）：516 项全量回归通过；可复用（9.5）：复用项目现有 Unicode 图片解码和缩放显示；报错闭环（10）：QLabel 漏导入有完整报错、根因、修正和复跑。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证；采集后自动进入下一项，若预览发现画面不对，目前不能一键回退重采。下一轮增加“画面不对，重新采集”操作。

## 轮次 79：清单采集回退重采与可逆作废

- **动作**：清单卡片新增“画面不对，重新采集”，回退上一项并清空预览；新采集画面在重采前移到 `discarded/` 并从 manifest 移除，不直接删除；重复画面只移除当前 duplicate 结果，不破坏原文件。
- **实现**：`capture_real_frame.discard_capture()` 先按路径定位唯一记录，再校验文件哈希、manifest 哈希和调用哈希，移动到 discarded 后原子更新 manifest；写 manifest 失败时自动移回原文件。GUI 记录 `discarded` 列表并写入清单报告。
- **回归实测**：Ruff `All checks passed!`；采集器与待标注页聚焦 `25 passed in 3.73s`；CPU 全量回归 `522 passed, 2 warnings in 83.61s`，退出码 0，日志 `data/reports/iteration79_capture_retake/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：首次采集 login 后点击重新采集，清单从 2/6 回到 1/6，旧文件移入 `corpus/discarded/`，manifest 移除该记录；再次采集 login、跳过 main_menu、采集 world 后停止，报告 `captured=2/skipped=1/errors=0/discarded=1`。回退和最终截图已逐张视觉确认；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：聚焦测试首次得到 `AssertionError: Regex pattern did not match. Expected '哈希不匹配' / Actual 'manifest 中未找到唯一待作废画面'`，根因是作废函数先按路径+调用哈希查记录，错误哈希提前变成“未找到”；改为先按路径定位，再校验文件/manifest/调用哈希，复跑 `25 passed`，可见流程通过。
- **评分（满分 10）**：**9.0**。功能跑通（9）：回退、重采、可逆作废、重复保护和失败回滚通过，真实窗口未验证；稳定（9.5）：522 项全量回归通过；可复用（9.5）：作废函数可供 CLI/GUI 共用；报错闭环（10）：哈希校验顺序问题有完整报错、根因、修正和复跑。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证；discarded 文件只保留，尚无恢复入口。下一轮将清单采集结果一键加入待标注页，生成 sidecar 和待处理标签。

## 轮次 80：清单采集结果加入待标注队列

- **动作**：清单停止或完成后新增“加入待标注”，把已采集画面复制到 `data/frames/unknown/`，生成带来源、标签、SHA-256 和清单报告路径的 sidecar，并写入 `kind=rejected` 记录；不提前生成 human 标注，不计入可训练 pending。
- **实现**：`_enqueue_checklist_results()` 只处理 captured 结果，按 SHA-256 去重，重复点击不重复写库；数据库失败时显示已完成数量与错误，剩余画面可重试；刷新缩略图并更新按钮状态。验证脚本改用隔离 `ExperienceStore` 和隔离 `engine.frame_dump_dir`，不修改用户真实数据库或帧目录。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `16 passed in 4.13s`；CPU 全量回归 `524 passed, 2 warnings in 83.44s`，退出码 0，日志 `data/reports/iteration80_checklist_enqueue/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：回退重采后保留 login/world 两条 captured，点击加入待标注生成 2 张 PNG 和 2 个 sidecar；数据库 `total=2/per_kind.rejected=2/pending=0`，缩略图列表显示 2 张。截图已视觉确认“已加入 2 张待标注”和两张缩略图；sidecar `origin=checklist_capture`、`primary=login`、`source_sha256` 与源文件一致；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.0**。功能跑通（9）：入队、sidecar、去重、失败重试和 pending=0 通过，真实窗口未验证；稳定（9.5）：524 项全量回归通过；可复用（9.5）：复用既有 rejected 队列和 LabelRecord；报错闭环（10）：无未解决运行错误。
- **现存问题**：真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证；待标注页尚无来源筛选，队列增大后不易区分清单采集与拒识画面。下一轮增加待标注来源筛选。

## 轮次 81：待标注画面来源筛选

- **动作**：待标注页新增“画面来源”下拉框，支持“全部来源/清单采集/识别拒绝/普通画面”；筛选只影响缩略图列表，不修改文件、数据库或标注状态。
- **实现**：`_frame_source()` 优先读取 sidecar：`origin=checklist_capture` 归为清单采集，`reject_*.png` 或带 `gate` 的 sidecar 归为识别拒绝，其余为普通画面；损坏 sidecar 安全归为普通画面。`refresh()` 统计各来源数量并显示“当前/总数”。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `18 passed in 5.94s`；CPU 全量回归 `526 passed, 2 warnings in 84.84s`，退出码 0，日志 `data/reports/iteration81_source_filter/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：在隔离目录构造 2 张清单、1 张拒识、1 张普通夹具，四种筛选实测数量为 `checklist=2/rejected=1/ordinary=1/all=4`；截图显示“画面来源：清单采集”和“待标注 2/4 张”，列表只保留两张清单画面。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：四类来源和空结果均实测通过；稳定（9.5）：526 项全量回归通过；可复用（9.5）：所有待标注文件共用同一分类函数；报错闭环（10）：无未解决运行错误。
- **现存问题**：来源分类依赖 sidecar/文件名，损坏 sidecar 会归入普通画面；真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证。下一轮增加“隐藏已保存画面”过滤，减少重复确认。

## 轮次 82：隐藏已保存画面

- **动作**：待标注页新增“隐藏已保存”开关；保存人工标注后，可立即从缩略图列表隐藏该画面，关闭开关恢复显示；不删除文件、不修改数据库记录。
- **实现**：`refresh()` 在来源筛选后检查 `_saved_frames`，统计隐藏数量并显示“已隐藏 N”；`_save()` 成功写入 human 记录后加入当前会话已保存集合，刷新时自动应用过滤。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `18 passed in 4.66s`；CPU 全量回归 `526 passed, 2 warnings in 84.71s`，退出码 0，日志 `data/reports/iteration82_hide_saved/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：4 张夹具中保存 1 张 human 标注后，打开“隐藏已保存”，列表从 4 张变为 3 张，统计显示“已隐藏 1”；关闭开关恢复 4 张。数据库 `human=1/pending=1`，文件和 sidecar 均保留。截图已视觉确认开关、3/4 统计和剩余缩略图；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：首次 Ruff 报 `F821: Undefined name SwitchButton`，随后 18 项测试全部 setup error，完整错误为 `NameError: name 'SwitchButton' is not defined`；根因是新增开关漏导入 Qt 控件类。补充 `SwitchButton` 导入后 Ruff 通过，18 项测试和可见 GUI 流程复跑成功。
- **评分（满分 10）**：**9.5**。功能跑通（10）：保存后隐藏、关闭恢复、统计和 pending=1 均通过；稳定（9.5）：526 项全量回归通过；可复用（9.5）：与来源筛选共用刷新管线；报错闭环（10）：漏导入有完整报错、根因、修正和复跑。
- **现存问题**：已保存集合仅保留在当前会话，程序重启后需重新保存才能隐藏；真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证。下一轮从数据库恢复已保存画面列表，使隐藏过滤跨重启有效。

## 轮次 83：从数据库恢复已保存画面

- **动作**：待标注页启动时从 SQLite 读取全部 `kind=human` 的 frame_path，恢复“已保存”状态；程序重启后打开“隐藏已保存”仍能过滤同一张画面。
- **实现**：`ExperienceStore.human_frame_paths()` 返回 human 标签路径集合；`LabelingPage._load_saved_frames()` 在初始化时规范化路径并加载，数据库不可用时保留当前会话状态。保存后仍即时更新集合。
- **回归实测**：Ruff `All checks passed!`；核心与待标注页聚焦 `38 passed in 5.05s`；CPU 全量回归 `528 passed, 2 warnings in 83.92s`，退出码 0，日志 `data/reports/iteration83_saved_persistence/run_1795549952701127100/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：保存 1 张 human 标注后关闭主窗口，重新打开 `ExperienceStore` 并创建新窗口；新页面 `_saved_frames` 恢复 1 条，打开隐藏开关后仍显示 3/4 张。重启截图已视觉确认“已隐藏 1”和剩余三张缩略图；`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：首次可见重启测试得到 `RuntimeError: 重启后隐藏已保存画面数量异常：4`，根因是 `AstralWindow.closeEvent()` 调用 `ctx.shutdown()` 关闭数据库，脚本却复用已关闭 store；改为重启前重新打开 `ExperienceStore` 后通过。
- **报错闭环 2**：复跑时得到 `RuntimeError: 首次采集未推进清单`，根因是脚本复用同一输出目录，旧 manifest 使新采集变成 duplicate；改为检测到已有 `experience.db` 时自动进入时间戳子目录，复跑通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：数据库重启恢复和 GUI 跨窗口隐藏通过；稳定（9.5）：528 项全量回归通过；可复用（9.5）：查询方法可供其他页面复用；报错闭环（10）：两个验证脚本问题均有完整报错、根因、修正和复跑。
- **现存问题**：数据库不可用时恢复为空集合，只保留当前会话状态；真实游戏非战斗负样本仍为 0；真实窗口现场采集未验证。下一轮增加按当前来源条件导出已保存 human 标注的 JSONL。

## 轮次 84：按画面来源导出已保存人工标注

- **动作**：待标注页新增“导出已保存标注”，按当前“画面来源”筛选只读导出 `kind=human` JSONL；包含已消费记录，不受“隐藏已保存”开关影响，只导出当前待标注目录内画面。
- **实现**：`ExperienceStore.human_labels()` 查询全部 human 记录；`export_human_labels_jsonl()` 按规范化路径筛选并复用原子 JSONL 写入器，输出帧 SHA-256、文件 SHA-256、缺失帧和 `consumed=false`。GUI 按钮使用无参 lambda，避免 `clicked(bool)` 覆盖输出路径；结果分三行显示，完整路径与哈希放入悬浮提示。
- **回归实测**：Ruff `All checks passed!`；核心、待标注页和运行记录页聚焦 `53 passed in 6.24s`；CPU 全量回归 `533 passed, 2 warnings in 85.23s`，退出码 0，日志 `data/reports/iteration84_saved_label_export/run_1795551189805915500/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：隔离目录放置 2 张清单、1 张拒识、1 张普通 mockgame 夹具；清单来源导出 2 条，全部来源导出 4 条。已消费 human 包含、pseudo 排除、目录外 human 排除、隐藏开关不影响导出、筛选和数据库状态不变均通过；JSONL 逐条哈希核验通过，截图已视觉确认三行结果完整显示。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：首次可见脚本报 `TypeError: PySide6.QtTest.QTest.mouseClick called with wrong argument types`，根因是第二个参数传了整数 `1` 而不是 `Qt.MouseButton`；改为 `Qt.LeftButton`。同次 Ruff 报 `F401: numpy imported but unused`，删除未使用导入后 Ruff 通过。
- **报错闭环 2**：第二次运行报 `RuntimeError: 点击导出后未生成报告：导出失败：TypeError: argument should be a str or an os.PathLike object ... not 'bool'`，根因是 `clicked(bool)` 直接把布尔值传给 `_export_saved(out_path)`；按钮改为 `lambda: self._export_saved()`，并补真实点击回归测试。
- **截图修正**：前两次截图出现长路径/SHA 截断，改为摘要、JSONL 提示、SHA 前缀三行显示；最终截图 `data/reports/iteration84_saved_label_export/run_1795551189805915500/saved_export_result.png` 已视觉确认完整。
- **评分（满分 10）**：**9.5**。功能跑通（10）：来源筛选、已消费包含、非 human 排除、路径筛选、缺失帧和哈希均通过；稳定（9.5）：533 项全量回归和可见 GUI 通过；可复用（9.5）：存储层导出接口与 GUI 解耦，原子写入器复用；报错闭环（10）：信号类型、鼠标参数、未使用导入和截图截断均已定位、修正和复跑。
- **现存问题**：来源分类仍依赖 sidecar/文件名；导出只覆盖当前待标注目录；真实游戏非战斗负样本仍为 0，真实窗口现场采集未验证。下一轮实现真实非战斗语料覆盖审计，输出六个清单目标的真实帧数量与缺口。

## 轮次 85：六个非战斗目标的真实语料覆盖审计

- **动作**：新增 `scripts/audit_real_coverage.py`，按采集清单逐个统计真实唯一帧；只接受 `window_capture/offline_image`，明确排除 `fixture`、非清单标签和损坏记录，并输出每个目标的覆盖数、来源类型、路径、SHA-256 与缺口。
- **实现**：`discover_manifests()` 支持 manifest 文件或语料目录；`audit_manifest_coverage()` 校验文件存在、SHA-256、16:9 解码，按标签+哈希去重；同一哈希跨标签冲突时从所有目标剔除；报告原子写入并返回门禁退出码。测试位于 `tests/test_real_coverage_audit.py`。
- **回归实测**：Ruff `All checks passed!`；覆盖审计、感知审计和清单采集聚焦 `17 passed in 0.93s`；CPU 全量回归 `541 passed, 2 warnings in 86.29s`，退出码 0，日志 `data/reports/iteration85_real_coverage/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **当前语料实测**：审计 `iteration75_real_frame_capture/corpus` 与 `iteration76_real_checklist/corpus` 共 8 条记录，排除 7 条 fixture 和 1 条非清单 battle，真实非战斗唯一帧 `0`，六目标覆盖 `0/6`，缺口为 `login/main_menu/world/map/daily_training/mail`，门禁 `passed=false`，退出码 1。报告：`data/reports/iteration85_real_coverage/current_corpus_coverage.json`。
- **安全证据**：报告明确 `real_non_battle_samples_added=0`、`game_window_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`；本轮未连接真实游戏、未创建输入控制器。
- **报错闭环 1**：首次 Ruff 报 `F401: scripts.capture_real_checklist imported but unused`，根因是测试直接写清单 JSON、未调用清单模块；删除导入后 Ruff 通过。
- **报错闭环 2**：首次实际审计命令包含不存在的 `data/real_frames`，完整错误为 `FileNotFoundError: 输入路径不存在: D:\xiix\data\real_frames`；根因是命令输入路径不存在，不是审计逻辑异常；改用当前两份真实/夹具 manifest 后成功生成报告。
- **评分（满分 10）**：**9.0**。功能跑通（10）：六目标统计、fixture 排除、去重、冲突、损坏帧和 CLI 退出码均通过；稳定（9.5）：541 项全量回归通过；可复用（9.5）：复用 manifest/清单加载与原子报告写入；报错闭环（10）：未使用导入和错误输入路径均已定位、修正和复跑。
- **现存问题**：真实窗口现场采集仍未验证，六个目标真实覆盖均为 0；审计信任 manifest 的 `source_kind`，不能独立证明离线图片的游戏来源。下一轮实现“真实采集前置检查 + 单目标只读采集”的可见 GUI 入口，仍不发送输入。

## 轮次 86：清单采集前检查与单目标只读采集门禁

- **动作**：待标注页非战斗采集清单新增“检查游戏窗口”；检查通过前“开始采集”禁用，检查通过后才能开始并逐项只读采集。采集失败会使检查失效，要求重新检查；清单结束后检查状态作废，证据写入报告。
- **实现**：复用 `RealModePreflightWorker`，新增可选隔离输出目录和截图 SHA-256；`LabelingPage` 维护 `preflight_worker/preflight_report/_preflight_ok`，门禁开始、采集和重试，结束时把 `preflight_checked/preflight` 写入清单报告。主窗口关闭等待清单预检和采集 worker 退出。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `24 passed in 5.66s`；CPU 全量回归 `543 passed, 2 warnings in 85.97s`，退出码 0，日志 `data/reports/iteration86_checklist_preflight/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：使用 mockgame 夹具替换窗口捕获，检查前开始按钮禁用；点击检查后显示 1920x1080、14.35ms、未发送输入，开始按钮启用；随后完成 login/world 两张采集、跳过 main_menu、回退重采和入队流程。报告 `captured=2/skipped=1/errors=0/preflight_checked=true`，预检 SHA-256 为 `a9e799bf276f…`。三张截图已视觉确认检查通过、清单 1/6 与 4/6 状态。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：检查前禁用、检查成功启用、采集失败失效、重新检查、结束作废和报告证据均通过；稳定（9.5）：543 项全量回归和可见 GUI 通过；可复用（9.5）：复用既有只读预检 worker 与清单状态机；报错闭环（10）：本轮 Ruff、聚焦测试和可见流程均首次通过，无未解决运行错误。
- **现存问题**：可见流程使用 mockgame 夹具，真实游戏窗口现场检查/采集仍未验证；六个目标真实覆盖仍为 0/6；未发送任何真实游戏输入。下一轮实现“单目标采集结果确认与覆盖审计联动”，把 GUI 采集报告直接纳入六目标覆盖统计。

## 轮次 87：单目标采集确认与 GUI 报告覆盖审计联动

- **动作**：清单采集后不再自动推进，停留在“请确认画面，或重新采集”；点击“确认这张画面”后才进入下一项。未确认画面可重采或停止，但不能加入待标注，也不能计入覆盖审计。
- **实现**：每条采集结果新增 `confirmed/confirmed_at/manifest_label`；`LabelingPage._pending_checklist_result()` 统一门禁确认、重采、跳过、预检和继续采集；报告新增 `confirmed/unconfirmed`。`audit_real_coverage` 新增 `--checklist-report`，只白名单统计 `confirmed=true` 且预检通过的记录，并检测报告与 manifest 断链。
- **回归实测**：Ruff `All checks passed!`；待标注页与覆盖审计聚焦 `36 passed in 8.78s`；CPU 全量回归 `547 passed, 2 warnings in 94.69s`，退出码 0，日志 `data/reports/iteration87_capture_confirmation/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：夹具流程完成 login/world 两张采集，均点击确认后才推进；待确认截图显示“已采集 3/6（请确认画面，或重新采集）”，确认后截图显示“当前 4/6”。报告 `captured=2/confirmed=2/unconfirmed=0/skipped=1/errors=0`；覆盖审计读取 `confirmed_gui_records=2`，同时排除 2 张 fixture，真实非战斗唯一帧仍为 0。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：首次聚焦测试出现 23 个 setup error，完整首错为 `TypeError: 'PySide6.QtWidgets.QWidget.setEnabled' called with wrong argument types: PySide6.QtWidgets.QWidget.setEnabled(NoneType)`；根因是把待确认结果对象直接传给 Qt 布尔参数，改为 `pending_result is not None` 后恢复。
- **报错闭环 2**：复跑后 `test_checklist_enqueue_failure_is_visible_and_retryable` 失败，实际提示“没有可加入的已采集画面”；根因是该测试仍按旧流程在确认前停止，补 `page._confirm_checklist_current()` 后通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：确认前停留、确认后推进、未确认排除、报告白名单、预检门禁和断链检测均通过；稳定（9.5）：547 项全量回归和可见 GUI 通过；可复用（9.5）：确认状态写入既有 JSON，审计器可消费任意 GUI 清单报告；报错闭环（10）：Qt 类型错误和旧测试流程均已定位、修正和复跑。
- **现存问题**：可见流程仍为 mockgame 夹具，真实窗口确认/采集未验证；六目标真实覆盖仍为 0/6；重复画面跨标签不一致由审计拒绝，但 GUI 仍允许人工确认后报告。下一轮实现“覆盖审计 GUI 摘要”，在待标注页直接显示六目标真实/夹具/已确认数量。

## 轮次 88：覆盖审计 GUI 摘要

- **动作**：待标注页新增“刷新覆盖摘要”，采集停止后可直接查看六个非战斗目标的真实、夹具、已确认和缺口数量；无 manifest 时显示零状态，审计失败显示完整短错误。
- **实现**：`audit_real_coverage` 每个目标新增 `fixture_unique_frames/confirmed_gui_frames/unconfirmed_gui_frames`，全局增加对应唯一帧汇总；`CoverageAuditWorker` 后台读取采集目录和 GUI 报告，`LabelingPage` 渲染汇总行与六行中文目标明细，主窗口关闭等待审计 worker 退出。
- **回归实测**：Ruff `All checks passed!`；覆盖审计与待标注页聚焦 `39 passed in 6.84s`；CPU 全量回归 `550 passed, 2 warnings in 86.54s`，退出码 0，日志 `data/reports/iteration88_coverage_summary/run_1795553763417661900/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：夹具采集 login/world 各 1 张并确认后，点击“刷新覆盖摘要”显示“真实覆盖 0/6｜夹具 2｜已确认 2｜错误 0”，六行明细分别显示登录与大世界夹具 1/已确认 1、其余目标全 0；截图已视觉确认摘要和采集预览同时可见。审计报告 `confirmed_gui_unique_frames=2/fixture_unique_frames=2/real_non_battle_unique_frames=0`。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：首次可见脚本报 `RuntimeError: 覆盖摘要缺少目标：login`，根因是 GUI 按设计显示中文备注而脚本仍检查英文 ID；改为核对“登录界面/主菜单/大世界非战斗画面/大地图/每日实训/邮件列表”后复跑通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：零状态、六行渲染、逐目标计数、失败提示和真实/夹具分离均通过；稳定（9.5）：550 项全量回归和可见 GUI 通过；可复用（9.5）：审计字段同时服务 CLI 与 GUI，worker 不接触控件；报错闭环（10）：中文目标校验错误已定位、修正和复跑。
- **现存问题**：摘要需手动刷新，采集结束不会自动更新；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“采集结束后自动刷新覆盖摘要”，保持真实/夹具/已确认分离。

## 轮次 89：采集结束自动刷新覆盖摘要

- **动作**：清单报告成功写入后自动启动覆盖审计，无需再点击“刷新覆盖摘要”；报告保存失败时不启动审计，无 manifest 时显示零状态。
- **实现**：`LabelingPage._finish_checklist()` 在 `write_report()` 成功后调用 `_run_coverage_audit()`；可见验证脚本不再手动点击按钮，而是断言停止后自动创建 worker 并等待完成。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `30 passed in 6.55s`；CPU 全量回归 `552 passed, 2 warnings in 89.59s`，退出码 0，日志 `data/reports/iteration89_auto_coverage_refresh/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：停止采集后自动显示“真实覆盖 0/6｜夹具 2｜已确认 2｜错误 0”和六行目标明细；报告 `coverage_auto_refreshed=true`，截图已视觉确认摘要与采集预览同时可见。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：新增自动刷新测试首次失败为 `AssertionError: WindowsPath(...) != 'C:\\...'`，根因是测试直接比较 `Path` 与字符串；改为 `Path(worker.report_path) == expected_path` 后复跑通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：自动启动、报告路径传递、失败不刷新和无 manifest 零状态均通过；稳定（9.5）：552 项全量回归和可见 GUI 通过；可复用（9.5）：复用既有后台审计 worker；报错闭环（10）：路径类型比较错误已定位、修正和复跑。
- **现存问题**：可见流程仍为 mockgame 夹具，真实覆盖 0/6；自动刷新结果不跨重启保留；未发送真实游戏输入。下一轮实现“覆盖摘要 JSON 导出”，便于留存每次采集后的审计证据。

## 轮次 90：覆盖摘要 JSON 导出

- **动作**：覆盖审计成功后新增“导出覆盖摘要”，把当前 JSON 审计报告原子写入采集目录，并显示覆盖目标数、字节数和 SHA-256；未审计、审计中或新清单采集期间禁止导出。
- **实现**：`LabelingPage._export_coverage_summary()` 复用 `capture_real_checklist.write_report()` 的临时文件原子替换，默认输出 `coverage_summary_<时间戳>.json`；重新审计、审计失败和开始新清单时清除旧 `coverage_report/last_coverage_export_report`，worker 回调只接受当前 sender，避免延迟信号串轮。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `37 passed in 7.83s`；CPU 全量回归 `559 passed, 2 warnings in 87.80s`，退出码 0，日志 `data/reports/iteration90_coverage_export/run_1795555303257431100/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：停止采集并自动审计后点击导出，生成 3318 字节 JSON，内容与当前审计报告完全一致，SHA-256 `1180c5457b63…` 核验通过；截图已视觉确认“清单采集已停止”、六行摘要和“已导出 0/6 个目标”同时可见。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：首次可见脚本报 `NameError: name 'hashlib' is not defined`，Ruff 同时报 `F821 Undefined name hashlib`；根因是新增导出哈希校验漏导入标准库，补 `import hashlib` 后 Ruff 与完整 GUI 流程通过。
- **截图修正**：首轮截图显示审计完成把“清单采集已停止/报告路径”覆盖成“未开始”；根因是 `_on_coverage_done()` 调用完整 `_update_checklist_ui()`，改为只更新摘要与导出按钮状态，并补测试断言报告状态保留。
- **防串轮修正**：新增重新审计清除旧导出证据、采集期间禁止导出、审计期间禁止开始新清单、旧 worker 回调忽略等保护；对应 4 项聚焦测试通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：原子写入、精确内容、字节数、SHA-256、默认路径、失败重试和状态保护均通过；稳定（9.5）：559 项全量回归和可见 GUI 通过；可复用（9.5）：复用原子报告写入器，导出接口可传任意输出路径；报错闭环（10）：漏导入、状态覆盖和串轮风险均已定位、修正和复跑。
- **现存问题**：导出文件不跨重启自动列出；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“覆盖摘要导出历史”，在待标注页列出并回读本次采集目录的 JSON 证据。

## 轮次 91：覆盖摘要导出历史

- **动作**：待标注页新增“覆盖摘要导出历史”，列出当前采集目录的 `coverage_summary_*.json`，按最新优先排序；点击记录可回读六行摘要、文件名和完整 SHA-256，不修改当前审计报告或导出状态。
- **实现**：`_refresh_coverage_history()` 在页面初始化、每次导出后扫描并渲染历史；`_on_coverage_history_selected()` 只读解析 JSON，校验 `schema_version=1`、`targets` 列表及目标元素类型；损坏记录仍在列表显示“读取失败”，点击后给出短错误。摘要格式由 `_coverage_summary_lines()` 与当前审计共用。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `39 passed in 8.37s`；CPU 全量回归 `561 passed, 2 warnings in 92.28s`，退出码 0，日志 `data/reports/iteration91_coverage_history/run_1795556400163619600/full_pytest.log`。两条 warning 仍为既有 `CUDAExecutionProvider` 不可用提示。
- **可见 GUI 实测**：连续导出两份内容相同的摘要，历史列表显示 2 条且最新记录置顶；点击最新记录后回读内容与当前审计报告一致，SHA-256 `d4ad5068ddff…` 核验通过。截图已视觉确认两条文件名、字节数、哈希前缀和七行回读摘要。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：历史回读测试首次得到 `assert None == {...}`，根因是测试夹具缺少真实报告必有的 `schema_version=1`，被历史读取契约正确拒绝；补齐字段后复跑通过。
- **报错闭环 2**：可见脚本报 `RuntimeError: 第二次覆盖摘要导出未生成新证据`，根因是脚本错误要求相同内容的第二次导出必须产生不同 SHA-256；改为校验输出路径不同，相同内容哈希保持一致是正确行为。
- **报错闭环 3**：可见报告出现 `coverage_history_count=0`，根因是脚本在 GUI 重启后读取了新页面的默认目录；改为重启前冻结历史计数，复跑得到 `coverage_history_count=2`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：历史扫描、最新排序、点击回读、完整哈希、损坏 JSON 提示和状态隔离均通过；稳定（9.5）：561 项全量回归和可见 GUI 通过；可复用（9.5）：摘要渲染与当前审计共用，历史接口独立；报错闭环（10）：测试契约、哈希假设和重启计数均已定位、修正和复跑。
- **现存问题**：历史仅覆盖当前采集目录，不提供删除或重命名；损坏记录会占用列表项；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“采集会话进度持久化”，让清单位置、确认结果和 discarded 记录在重启后恢复。

## 轮次 92：采集会话进度持久化

- **动作**：待标注页将进行中的非战斗采集清单原子保存到 `checklist_session.json`，记录当前索引、确认/跳过/待确认结果、discarded 记录和已加入待标注的哈希；重启后恢复同一采集目录的进度，但旧预检许可一律失效，必须重新检查游戏窗口。
- **实现**：`LabelingPage._save_checklist_session()` 复用 `capture_real_checklist.write_report()` 的临时文件原子替换；`_load_checklist_session()` 校验 schema、目录、索引范围、结果状态、确认布尔值和索引一致性，损坏文件只显示短错误不崩溃。开始、采集完成、确认、跳过、失败、重采、停止和结束均自动保存。恢复后仍为待确认状态时允许重新预检，确认按钮在预检成功前保持禁用。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `42 passed in 9.99s`；完整回归 `564 passed in 90.27s`，退出码 0，日志 `data/reports/iteration92_checklist_session/full_pytest.log`。
- **可见 GUI 实测**：实际走完“采集→重采废弃→确认→跳过→采集后待确认→关闭并重启→恢复→重新预检→确认推进”。报告为 `session_active=true`、`restored_index=2`、`resumed_index=3`、`restored_statuses=["captured","skipped","captured"]`、`discarded_restored=1`、`preflight_required_after_restart=true`、`resume_after_preflight=true`、`pending_preview_preserved=true`。四张截图已逐张检查：重启前为 3/6 待确认，重启后显示“未检查”且采集/确认禁用，重新预检后仍显示待确认大世界帧，确认后为 4/6。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **修正闭环 1**：实现期间发现恢复出的待确认画面会与“重新预检”形成死锁；根因是预检按钮在有待确认结果时被禁用，而确认按钮又要求预检成功。改为 `_preflight_ok=false` 时始终允许重新预检，预检成功后才启用确认；聚焦测试与可见重启流程均通过。
- **修正闭环 2**：截图检查发现重新预检成功会用检查画面替换待确认采集帧；根因是 `_on_checklist_preflight_done()` 无条件覆盖预览。改为存在待确认结果时重新加载该结果，预检失败也保留同一预览；测试新增失败/成功两条断言，可见报告 `pending_preview_preserved=true`，截图确认显示大世界帧。
- **评分（满分 10）**：**9.5**。功能跑通（10）：原子保存、进度恢复、 discarded 恢复、损坏文件拒绝、重新预检门禁和待确认预览保持均通过；稳定（9.5）：42 项聚焦与 564 项完整回归通过，四张截图一致；可复用（9.5）：会话文件和原子写入器独立于具体清单，恢复契约集中校验；报错闭环（10）：死锁和预览替换根因均已定位、修正并复跑。
- **现存问题**：会话只恢复当前采集目录，不提供历史会话列表；恢复不重新校验 discarded 文件是否仍存在；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“恢复会话文件完整性校验”，对丢失或哈希不符的采集/ discarded 文件给出明确恢复错误。

## 轮次 93：恢复会话文件完整性校验

- **动作**：恢复 `checklist_session.json` 前，校验所有已采集/去重画面和 discarded 画面仍存在、位于当前采集目录且 SHA-256 与会话记录一致；任何缺失、篡改或越目录路径都拒绝恢复，GUI 显示具体短错误。
- **实现**：新增 `capture_real_frame.verify_capture_file()`，统一处理空路径、目录边界、文件存在性和可选哈希校验；`LabelingPage._load_checklist_session()` 对 captured/duplicate 结果要求完整哈希，对 moved_to_discarded 校验 discarded 文件，对 duplicate_result_removed 校验原文件；新生成的去重 discarded 记录补写 SHA-256。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `58 passed in 10.26s`；完整回归 `569 passed in 105.55s`，退出码 0，日志 `data/reports/iteration93_session_integrity/full_pytest.log`。
- **可见 GUI 实测**：先走通重启恢复并确认到 4/6，再对隔离夹具的 discarded PNG 追加字节并重启；GUI 未恢复会话，显示 `进度读取失败：ValueError: login 作废画面 SHA-256 不匹配`。报告为 `integrity_rejected=true`、`resumed_index=3`、`discarded_restored=1`，截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：聚焦测试首次得到 `FileNotFoundError: ...\\corpus\\checklist_session.json`；根因是越目录用例只创建外部帧，未创建用于写会话的 `corpus` 目录。测试夹具补 `corpus.mkdir(parents=True, exist_ok=True)` 后复跑 `58 passed`。
- **报错闭环 2**：首次可见报告在篡改后显示 `resumed_index=0`、`restored_statuses=[]`、`discarded_restored=0`；根因是报告在第三次重启后读取了拒绝恢复的新页面。改为篡改前冻结成功指标，复跑得到 `resumed_index=3`、状态列表和 discarded=1。
- **评分（满分 10）**：**9.5**。功能跑通（10）：缺失、篡改、越目录、discarded 缺失/篡改均拒绝恢复；稳定（9.5）：58 项聚焦、569 项完整回归和可见篡改流程通过；可复用（9.5）：校验函数独立于 GUI，可复用于其他采集记录；报错闭环（10）：夹具目录和报告状态两处根因均已修正并复跑。
- **现存问题**：校验只发生在页面加载时，不监控运行中文件被外部改写；损坏会话不会自动隔离或修复；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“损坏会话隔离”，在拒绝恢复后保留原文件并要求明确新建会话。

## 轮次 94：损坏会话隔离

- **动作**：`checklist_session.json` 无法解析、契约非法或引用文件完整性失败时，把原会话文件改名为带纳秒时间戳的 `checklist_session.corrupt-*.json`，保留原始字节；GUI 提示隔离文件名，用户重新预检后点击“开始采集”才新建会话。
- **实现**：新增 `_quarantine_checklist_session()`，使用 `Path.replace()` 原子改名；隔离成功清除阻塞标记，隔离失败设置 `_checklist_session_blocked=True`，禁用开始按钮并在 `_start_checklist()` 内再次拦截，防止原文件被覆盖。测试覆盖原字节保留、新建后隔离文件不变和隔离失败禁止新建。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `59 passed in 10.55s`；完整回归 `570 passed in 122.16s`，退出码 0，日志 `data/reports/iteration94_session_quarantine/full_pytest.log`。
- **可见 GUI 实测**：篡改 discarded 帧后重启，GUI 显示 SHA-256 错误并生成 `checklist_session.corrupt-1795558687299201600.json`；校验隔离文件字节与原会话完全一致。点击“检查游戏窗口”通过后再点击“开始采集”，新会话从 1/6 开始，隔离文件保持不变。报告 `quarantine_preserved_bytes=true`、`new_session_started=true`，两张截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：首次可见脚本报 `RuntimeError: 隔离后未允许明确新建会话`；根因是脚本漏点击“检查游戏窗口”，却等待不存在的预检 worker。补 `QTest.mouseClick(page.btn_checklist_preflight, Qt.LeftButton)` 后复跑，预检 14.38ms，新会话创建成功。
- **评分（满分 10）**：**9.5**。功能跑通（10）：损坏文件隔离、原字节保留、明确新建和隔离失败防覆盖均通过；稳定（9.5）：59 项聚焦、570 项完整回归和可见流程通过；可复用（9.5）：隔离方法独立，时间戳命名避免覆盖；报错闭环（10）：可见脚本漏操作已定位、修正并复跑。
- **现存问题**：GUI 不列出历史隔离文件，也不提供删除；隔离只处理加载失败，不处理运行中文件被改写；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“确认前完整性复验”，在人工确认采集帧前再次检查路径与 SHA-256。

## 轮次 95：确认前完整性复验

- **动作**：点击“确认这张画面”时重新校验待确认帧的采集目录边界、文件存在性和 SHA-256；缺失或篡改时不推进清单、不写确认时间，并显示可重采的错误状态。
- **实现**：`_confirm_checklist_current()` 调用 `verify_capture_file()`；失败结果写入 `integrity_error`，确认按钮禁用但重采可用。`discard_capture()` 新增显式 `allow_integrity_failure` 参数，仅在 GUI 已确认完整性失败时允许把篡改帧移入 discarded 或移除缺失帧的 manifest 记录，并记录实际哈希、预期哈希、`hash_mismatch/missing`；会话恢复支持 `integrity_failed_discarded` 记录。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `63 passed in 11.16s`；完整回归 `574 passed in 90.71s`，退出码 0，日志 `data/reports/iteration95_confirm_integrity/full_pytest.log`。
- **可见 GUI 实测**：重启恢复并预检后篡改待确认大世界帧，点击确认显示 `画面完整性校验失败：ValueError: world 待确认画面 SHA-256 不匹配`，进度保持 3/6；点击重采后生成 `integrity_failed_discarded`，重新采集并确认推进到 4/6。报告 `confirm_integrity_rejected=true`、`invalid_pending_retaken=true`、`discarded_restored=1`，截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：聚焦测试首次得到 `assert '完整性校验失败' in '已采集 1/6…'`；根因是 `_update_checklist_ui()` 用通用待确认文案覆盖错误。改为 `integrity_error` 存在时显示专用错误状态，复跑 `63 passed`。
- **报错闭环 2**：首次可见报告出现 `discarded_restored=2`；根因是报告在重采后读取页面状态。改为重启验证后立即冻结计数，复跑为 1。
- **评分（满分 10）**：**9.5**。功能跑通（10）：篡改/缺失拒绝确认、错误状态、安全重采和 manifest 清理均通过；稳定（9.5）：63 项聚焦、574 项完整回归和可见流程通过；可复用（9.5）：完整性失败作废是显式参数，默认严格校验不变；报错闭环（10）：状态覆盖和报告计数均已修正并复跑。
- **现存问题**：只在点击确认时复验，不持续监控文件；GUI 不展示 actual/expected 哈希详情；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“入队前完整性复验”，防止确认后文件被改写并复制进待标注。

## 轮次 96：入队前完整性复验

- **动作**：停止采集后点击“加入待标注”时，先整体校验全部已确认候选帧的采集目录边界、文件存在性和 SHA-256；任一失败则整批不复制、不写数据库、不标记 queued，并显示具体原因。
- **实现**：`_enqueue_checklist_results()` 在创建队列目录前调用 `verify_capture_file()`，生成 `validated=[(item, source)]`；全部通过后才进入原有复制、sidecar 和 LabelRecord 流程。失败时保持按钮可重试，不产生部分入队。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `65 passed in 12.31s`；完整回归 `576 passed in 90.88s`，退出码 0，日志 `data/reports/iteration96_enqueue_integrity/full_pytest.log`。
- **可见 GUI 实测**：两帧候选第二帧被追加字节后点击入队，GUI 显示 `入队前完整性校验失败：ValueError: world 待入队画面 SHA-256 不匹配；未加入任何画面`，队列文件和数据库记录均为 0；恢复原字节后再次点击，成功入队 2 张并生成 sidecar。报告 `enqueue_integrity_rejected=true`、`enqueued=2`，两张截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：聚焦测试首次报 `AttributeError: 'NoneType' object has no attribute 'finish'`；根因是新测试漏调用 `_start_checklist()`。补开始采集后复跑。
- **报错闭环 2**：第二轮测试期望入队错误，但提示被覆盖为“还有 2 张…”。根因是失败分支先写错误再调用 `_update_checklist_ui()`；改为先刷新再写错误，复跑 `65 passed`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：篡改/缺失整批拒绝、零复制、零数据库写入、恢复后成功入队均通过；稳定（9.5）：65 项聚焦、576 项完整回归和可见流程通过；可复用（9.5）：统一复用文件校验契约，默认入队路径不变；报错闭环（10）：夹具漏步骤和提示覆盖均已修正并复跑。
- **现存问题**：校验与复制之间仍存在极小时间窗，不是同一份字节的原子操作；GUI 不列出所有失败候选；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“入队复制原子化”，校验时读取字节并原子写入队列，消除校验/复制竞态。

## 轮次 97：入队复制原子化

- **动作**：入队校验时一次性读取并通过 SHA-256 验证字节，后续复制不再重新打开源文件；队列 PNG 和 sidecar JSON 都通过同目录临时文件原子替换，确保写入内容就是校验时那份字节。
- **实现**：新增 `read_verified_capture()` 返回 `(Path, bytes)`，`verify_capture_file()` 复用它；新增 `atomic_write_bytes()`，临时文件写入后 `replace()`，失败时清理 `.tmp`。`_enqueue_checklist_results()` 保存 `(item, source, data)`，PNG 与 sidecar 均调用原子写入，不再使用 `shutil.copyfile`。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `68 passed in 12.20s`；完整回归 `579 passed in 96.40s`，退出码 0，日志 `data/reports/iteration97_atomic_enqueue/full_pytest.log`。
- **可见 GUI 实测**：成功入队阶段 monkeypatch 校验函数，在返回固定字节后立即篡改源文件；GUI 仍成功入队 2 张，逐个核对队列 PNG 的 SHA-256 均等于原会话记录，且队列目录无 `.tmp` 残留。报告 `atomic_copy_verified=true`、`post_validation_tamper=true`、`enqueued=2`，截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见竞态流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：固定字节、原子替换、旧文件替换、失败清理和校验后篡改竞态均通过；稳定（9.5）：68 项聚焦、579 项完整回归和可见流程通过；可复用（9.5）：读取校验与原子写入函数独立于 GUI；报错闭环（10）：无未解决错误。
- **现存问题**：PNG、sidecar 和数据库记录不是单一事务，sidecar 或数据库失败时可能留下已写入 PNG；GUI 不展示原子写入失败详情；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“入队失败回滚”，清理本批次已写入但未成功登记的 PNG/sidecar。

## 轮次 98：入队失败回滚

- **动作**：入队当前项写入 PNG/sidecar 后若数据库登记失败，或 sidecar 写入失败，则恢复该目标文件的旧内容；旧文件不存在则删除新文件，已成功登记的前序项保留。
- **实现**：`_enqueue_checklist_results()` 在每项写入前快照目标 PNG/sidecar 字节，以 `current_registered` 标记数据库是否成功；异常处理中仅回滚未登记当前项，使用原子写入恢复旧字节或 `unlink(missing_ok=True)` 清理新文件。回滚失败不覆盖原始错误，GUI 同时显示两者。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `70 passed in 19.90s`；完整回归 `581 passed in 114.24s`，退出码 0，日志 `data/reports/iteration98_enqueue_rollback/full_pytest.log`。
- **可见 GUI 实测**：注入一次 `RuntimeError: fixture database unavailable`，GUI 显示“已加入 0 张…当前项已回滚”，队列 PNG 和数据库记录均为 0；恢复数据库后重试成功入队 2 张。报告 `enqueue_rollback_verified=true`、`enqueued=2`，回滚与成功截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见回滚/重试流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：数据库失败清理、sidecar 失败清理、旧文件恢复、前序成功项保留和重试均通过；稳定（9.5）：70 项聚焦、581 项完整回归和可见流程通过；可复用（9.5）：回滚复用原子写入，快照逻辑局限于入队边界；报错闭环（10）：无未解决错误。
- **现存问题**：只回滚当前项，不提供整批数据库事务；数据库内部“写入后抛错”的极端情况无法从外部判断；GUI 不导出回滚报告；可见流程仍为 mockgame 夹具，真实覆盖 0/6；未发送真实游戏输入。下一轮实现“真实窗口只读预检验收”，在不发送输入的前提下记录真实窗口存在/缺失与 16:9 校验证据。

## 轮次 99：真实窗口只读预检验收

- **动作**：新增独立 CLI `scripts/verify_real_preflight.py`，只读查找真实游戏窗口、记录前台/最小化/遮挡状态、PrintWindow 抓帧、校验 16:9 并保存 PNG/SHA-256/JSON；不创建输入控制器，不发送键鼠输入。
- **实现**：`run_preflight()` 复用 `find_game_window/WindowCapture/is_foreground/is_iconic/is_occluded`，先写 `real_preflight_report.json` 再返回退出码：0=窗口与截图通过，1=窗口存在但截图/比例失败，2=窗口不存在。报告始终包含 `input_controller_created=false`、`keyboard_mouse_input_sent=false`。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `55 passed in 1.61s`；完整回归 `584 passed in 96.76s`，退出码 0，日志 `data/reports/iteration99_real_preflight/full_pytest.log`。
- **真实环境实测**：当前游戏未启动，脚本退出码 2，`window_found=false`、`capture_succeeded=false`、`error_type=GameWindowNotFoundError`、`elapsed_ms=1.6`，JSON 与终端日志一致。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环 1**：聚焦测试首次报 `NameError: name 'window' is not defined`；根因是测试夹具类体不能引用同名局部变量。改为 `__init__` 中 `self.window=window`，复跑 `55 passed`。
- **报错闭环 2**：首次真实运行已正确输出窗口缺失，但 `tee` 在脚本创建输出目录前打开，报 `No such file or directory`，导致日志未保存。目录创建后重跑，退出码 2，JSON 与 `real_preflight.log` 均落盘。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：缺失、16:9 成功、比例失败和真实缺失路径均通过；稳定（9.5）：55 项聚焦、584 项完整回归通过；可复用（9.5）：独立 CLI 与 JSON 契约可复用于 GUI/CI；报错闭环（10）：类体作用域和日志目录竞态已修正。真实窗口存在时的成功抓帧本轮未运行，故不给出该路径性能结论。
- **现存问题**：当前没有真实窗口存在时的现场成功证据；脚本不等待窗口出现，不自动重试；尚未接入 GUI 任务页。下一轮实现“只读预检等待与重试”，支持限定时间内轮询窗口并保留每次失败证据。

## 轮次 100：只读预检等待与重试

- **动作**：`verify_real_preflight.py` 新增 `--wait-seconds/--interval-seconds`，在限定时间内轮询真实窗口；每次失败立即原子更新 JSON，窗口出现后继续原有 16:9 抓帧验收。
- **实现**：`run_preflight()` 校验等待/间隔为非负/正有限数，以 `time.monotonic()` 控制截止时间；`attempts` 记录每次时间、窗口状态、异常和耗时。轮询异常也记录并继续，最终失败保留全部尝试；输入控制器与键鼠输入标志始终为 false。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `61 passed in 1.61s`；完整回归 `590 passed in 98.05s`，退出码 0，日志 `data/reports/iteration100_preflight_wait/full_pytest.log`。
- **真实环境实测**：游戏仍未启动，执行 `--wait-seconds 0.25 --interval-seconds 0.1`，退出码 2，共 4 次尝试，`elapsed_ms=255.78`，最终 `GameWindowNotFoundError`；JSON 与终端日志一致。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：聚焦测试首次报 `assert [0.1, 0.1, 0.04999999999999999] == [0.1, 0.1, 0.05]`；根因是浮点余额的严格比较。改用 `pytest.approx`，复跑 `61 passed`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：等待后出现、超时 4 次尝试、非法参数和真实缺失轮询均通过；稳定（9.5）：61 项聚焦、590 项完整回归通过；可复用（9.5）：等待参数与 attempt 契约独立于 GUI；报错闭环（10）：浮点断言根因已修正并复跑。
- **现存问题**：只对“查找窗口”阶段重试，窗口出现后的抓帧/比例失败不重试；未接入 GUI；真实窗口存在时的成功抓帧仍未验证。下一轮实现“只读抓帧重试”，对窗口已找到但抓帧失败的情况限定次数重试并记录每次错误。

## 轮次 101：只读抓帧重试

- **动作**：真实窗口已找到但 PrintWindow 抓帧、16:9 校验或 PNG 编码失败时，按 `--capture-attempts` 限定总次数重建捕获器重试；每次失败立即写 JSON，成功后清除旧错误。
- **实现**：`run_preflight()` 新增正整数 `capture_attempt_limit`，报告新增 `capture_attempts` 列表，记录每次成功/错误、宽高、后端和耗时；每次尝试独立 `WindowCapture` 并在 `finally` 关闭，失败间隔复用 `interval_seconds`。输入控制器与键鼠输入标志始终为 false。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `66 passed in 1.77s`；完整回归 `595 passed in 92.36s`，退出码 0，日志 `data/reports/iteration101_capture_retry/full_pytest.log`。
- **真实环境实测**：游戏仍未启动，执行 `--wait-seconds 0.1 --interval-seconds 0.05 --capture-attempts 3`，退出码 2，窗口轮询 4 次、`capture_attempts=[]`、`elapsed_ms=100.88`，最终 `GameWindowNotFoundError`。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和真实缺失路径均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：第二次抓帧成功、两次耗尽、非法次数和真实缺失路径均通过；稳定（9.5）：66 项聚焦、595 项完整回归通过；可复用（9.5）：抓帧尝试契约独立于窗口轮询；报错闭环（10）：无未解决错误。
- **现存问题**：真实窗口存在时的抓帧重试未现场验证；固定间隔无退避；报告尚未接入 GUI。下一轮实现“GUI 只读预检报告查看”，在待标注页显示最近 JSON 的窗口/抓帧尝试与错误，不发送输入。

## 轮次 102：GUI 只读预检报告查看

- **动作**：待标注页新增“读取只读预检报告”，扫描 `data/reports` 下最新 `real_preflight_report.json`，显示窗口/抓帧状态、尝试次数、总耗时、错误和 SHA-256；点击只读文件，不触发捕获或输入。
- **实现**：`_read_latest_preflight_report()` 按 mtime 排序，校验 schema、`attempts/capture_attempts` 列表，并拒绝 `input_controller_created/keyboard_mouse_input_sent` 非 false 的报告；损坏 JSON、缺目录和输入证据分别显示短错误。可见脚本写入 `source_kind=fixture` 报告并实际点击按钮。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `59 passed in 13.46s`；完整回归 `599 passed in 92.18s`，退出码 0，日志 `data/reports/iteration102_gui_preflight_report/full_pytest.log`。
- **可见 GUI 实测**：fixture 报告包含窗口尝试 2、抓帧尝试 2；GUI 显示“窗口=已找到｜抓帧=成功”、总耗时 12.34ms、未创建输入控制器、未发送键鼠输入和完整 SHA-256。报告 `preflight_report_viewed=true`，截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：最新报告、损坏 JSON、缺目录、输入证据拒绝和可见点击均通过；稳定（9.5）：59 项聚焦、599 项完整回归通过；可复用（9.5）：读取器与 CLI JSON 契约解耦；报错闭环（10）：无未解决错误。
- **现存问题**：每次点击递归扫描全部 reports；只显示最新一份，不提供历史选择；可见报告为 fixture，真实窗口成功报告仍未验证。下一轮实现“只读预检报告历史”，列出最近报告并允许点击回读。

## 轮次 103：只读预检报告历史

- **动作**：待标注页将“读取只读预检报告”升级为“刷新只读预检历史”，按 mtime 最新优先列出最多 20 份 `real_preflight_report.json`；点击任意记录回读同一摘要，默认仍选最新一份。
- **实现**：新增 `_refresh_preflight_report_history()` 与 `_on_preflight_history_selected()`，列表项保存完整路径；读取器继续校验 schema、attempt 列表和只读输入标志。损坏记录仍列出，点击时显示错误；扫描失败单独提示。
- **回归实测**：Ruff `All checks passed!`；待标注页聚焦 `59 passed in 13.80s`；完整回归 `599 passed in 92.03s`，退出码 0，日志 `data/reports/iteration103_preflight_history/full_pytest.log`。
- **可见 GUI 实测**：创建两份不同时间的 fixture，历史列表显示 6 条，最新报告置顶；点击第二条后显示“窗口=未找到｜抓帧=失败”、总耗时 99.99ms 和 fixture 错误。报告 `preflight_history_count=6`、`preflight_history_selected_path` 指向旧记录，两张截图已检查。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：最新置顶、旧记录回读、损坏记录列出、缺目录和输入证据拒绝均通过；稳定（9.5）：59 项聚焦、599 项完整回归通过；可复用（9.5）：列表与读取器分离，最多 20 条避免界面膨胀；报错闭环（10）：无未解决错误。
- **现存问题**：仍递归扫描全部 reports 后截断；不提供删除/重命名；真实窗口成功报告仍未验证。下一轮实现“GUI 只读预检等待/重试”，让页面按钮使用与 CLI 相同的窗口等待和抓帧重试契约。

## 轮次 104：GUI 只读预检等待/重试

- **动作**：待标注页“检查游戏窗口”改为通过 QThread 调用与 CLI 相同的 `run_preflight()`，支持窗口等待、抓帧重试和统一 JSON 报告；新增配置 `game.preflight_wait_seconds=5.0`、`preflight_interval_seconds=0.5`、`preflight_capture_attempts=3`。
- **实现**：`RealModePreflightWorker` 移除重复抓帧逻辑，透传等待/间隔/次数并调用共享函数；退出码 0 发 `done`，非 0 发 `failed` 且保留 JSON。待标注页从配置读取参数，worker 测试与页面参数透传测试均通过。
- **回归实测**：Ruff `All checks passed!`；GUI 聚焦回归 `102 passed in 18.28s`；完整回归 `601 passed in 93.05s`，退出码 0，日志 `data/reports/iteration104_gui_preflight_retry/full_pytest.log`。
- **可见 GUI 实测**：fixture 窗口首次即出现、PrintWindow 首次抓帧成功；报告包含 `wait_seconds=5.0`、`interval_seconds=0.5`、`capture_attempt_limit=3`、窗口尝试 1、抓帧尝试 1、总耗时 13.6ms，GUI 显示“检查通过…1920x1080…未发送输入”。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 GUI 流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：共享函数、配置透传、worker 成功/失败、页面按钮和报告字段均通过；稳定（9.5）：102 项聚焦、601 项完整回归通过；可复用（9.5）：CLI 与 GUI 共用单一预检实现；报错闭环（10）：无未解决错误。
- **现存问题**：任务页仍使用 worker 默认参数，尚未读取新配置；CLI 默认值仍为 0 秒/1 次；真实窗口存在时的现场成功仍未验证。下一轮实现“任务页预检配置透传”，让任务页与待标注页使用相同等待/重试参数。

## 轮次 105：任务页预检配置透传

- **动作**：任务页“运行前检查”读取与待标注页相同的 `game.preflight_wait_seconds/interval_seconds/capture_attempts`，传给 `RealModePreflightWorker`，不再使用 worker 默认 0 秒/1 次。
- **实现**：`TasksPage._run_preflight()` 显式透传三项配置；fake worker 与新增测试验证 1.5 秒、0.2 秒、3 次参数。可见脚本 patch 共享预检函数并在成功后核对报告字段与配置一致。
- **回归实测**：Ruff `All checks passed!`；GUI 聚焦回归 `103 passed in 18.32s`；完整回归 `602 passed in 93.62s`，退出码 0，日志 `data/reports/iteration105_task_preflight_config/full_pytest.log`。
- **可见 GUI 实测**：本地 battle 截图作为明确 fixture，任务页预检成功；报告 `wait_seconds=5.0`、`interval_seconds=0.5`、`capture_attempt_limit=3`、总耗时 77.62ms，状态“运行前检查通过，请识别这张画面”。`real_game_connected=false`、`engine_worker_created=false`、`engine_stack_created=false`、`controller_created=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和可见任务页流程均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：任务页参数透传、共享 worker、成功报告和可见按钮均通过；稳定（9.5）：103 项聚焦、602 项完整回归通过；可复用（9.5）：两页共用同一配置与 worker；报错闭环（10）：无未解决错误。
- **现存问题**：设置页尚未提供三项预检参数控件；CLI 默认值仍与 GUI 不同；真实窗口现场成功仍未验证。下一轮实现“设置页预检参数编辑”，支持等待时间、轮询间隔和抓帧次数的草稿保存/回滚。

## 轮次 106：设置页预检参数编辑

- **动作**：设置页新增“只读预检”卡片，提供等待窗口最长时间、两次检查间隔、抓帧失败最多次数三个控件；修改进入现有草稿，保存前不写内存/磁盘，撤销恢复，保存失败回滚内存。
- **实现**：`_build_preflight()` 创建 `DoubleSpinBox/SpinBox` 并设置范围；三项值加入 `_collect_values/_load_values`，复用 `_mark_dirty/_save/_revert`。新增测试覆盖草稿、撤销、保存和 `disk full` 回滚；可见脚本实际修改为 2.5 秒/0.2 秒/4 次并独立 `Config.load()` 核验。
- **回归实测**：Ruff `All checks passed!`；设置页聚焦 `8 passed in 3.05s`；完整回归 `603 passed in 93.02s`，退出码 0，日志 `data/reports/iteration106_preflight_settings/full_pytest.log`。
- **可见 GUI 实测**：截图显示“只读预检”卡片三项值 2.5/0.2/4；保存后隔离 YAML 的 `game.preflight_wait_seconds=2.5`、`preflight_interval_seconds=0.2`、`preflight_capture_attempts=4`，文件 3152 字节，脏状态清除。`real_game_connected=false`、`keyboard_mouse_input_sent_to_game=false`。
- **报错闭环**：本轮运行时首次通过；两次 Edit 零匹配/歧义匹配由读取完整上下文后修正，未进入运行步骤。
- **评分（满分 10）**：**9.5**。功能跑通（10）：控件显示、草稿、撤销、保存、失败回滚和 YAML 核验均通过；稳定（9.5）：8 项聚焦、603 项完整回归通过；可复用（9.5）：完全复用现有设置草稿机制；报错闭环（10）：无未解决运行错误。
- **现存问题**：控件范围固定，未提供跨字段语义校验；CLI 默认值仍与 GUI 不同；真实窗口现场成功仍未验证。下一轮实现“CLI 预检默认值对齐”，让独立脚本默认使用配置中的 5.0 秒/0.5 秒/3 次。

## 轮次 107：CLI 预检默认值对齐

- **动作**：`verify_real_preflight.py` 默认通过 `Config.load()` 读取 `game.preflight_wait_seconds/interval_seconds/capture_attempts`，未显式传参时使用配置值；新增 `--config` 指定配置文件，三个原参数仍可覆盖。
- **实现**：CLI 参数默认改为 `None`，解析后加载配置并仅在未覆盖时取值，再传给共享 `run_preflight()`；测试分别验证配置默认 1.5/0.2/2 与显式 0.25/0.05/4。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `68 passed in 3.15s`；完整回归 `605 passed in 97.98s`，退出码 0，日志 `data/reports/iteration107_cli_preflight_defaults/full_pytest.log`。
- **真实环境实测**：当前无 `config/config.yaml`，使用内置默认 5.0 秒/0.5 秒/3 次；游戏未启动，退出码 2，窗口轮询 11 次、`capture_attempts=[]`、总耗时 4992.8ms，最终 `GameWindowNotFoundError`。`real_game_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent=false`。
- **报错闭环**：本轮 Ruff、聚焦测试和真实默认运行均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：配置读取、默认值、显式覆盖、真实缺失路径均通过；稳定（9.5）：68 项聚焦、605 项完整回归通过；可复用（9.5）：CLI 与 GUI 共用配置键；报错闭环（10）：无未解决错误。
- **现存问题**：直接调用 `run_preflight()` 仍保留 0 秒/1 次函数默认；项目未附实际配置文件；真实窗口现场成功仍未验证。下一轮实现“真实模式截图→识别→DRY-RUN 决策验收”，把只读预检帧送入现有感知/决策链并禁止输入。

## 轮次 108：真实模式截图→识别→DRY-RUN 决策验收

- **动作**：新增 `scripts/verify_real_perception_loop.py`，只读捕获或加载 fixture 帧后，直接复用 GUI `OfflinePerceptionWorker` 运行模板/OCR/UINet/融合和任务 DRY-RUN 决策，保存标注图与 JSON；任何非 `dry_run=true/input_sent=false` 决策都拒绝。
- **实现**：真实模式调用共享 `run_preflight()`，失败则不创建感知 worker；fixture 模式明确标记 `capture_source=fixture/real_game_connected=false`。报告所有退出路径均包含 `input_controller_created=false`、`keyboard_mouse_input_sent=false`、`dry_run=true`、`input_sent=false`。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `71 passed in 3.50s`；完整回归 `608 passed in 95.82s`，退出码 0，日志 `data/reports/iteration108_real_perception_loop/full_pytest.log`。
- **fixture 实测**：真实 battle 截图识别 `primary=battle`、融合 `known=true/confidence=1.0`、模板 `real/battle/wave_counter=1.0`，OCR 2741.52ms、模板 294.03ms、NN 506.63ms、总 3542.44ms；决策 `noop/dry_run=true/input_sent=false`。NN 单独 `known=false/OOD=0.8362`，未覆盖模板融合结果。标注图已检查。
- **真实缺失实测**：游戏未启动，等待 0.1 秒、轮询 4 次后退出码 2，`GameWindowNotFoundError`，未进入感知 worker，所有输入标志为 false。
- **报错闭环**：首次聚焦测试报 `KeyError: 'input_sent'`；根因是异常分支只写错误字段，未保留顶层安全标志。改为基础报告始终包含 `dry_run/input_sent`，复跑 `71 passed`。
- **评分（满分 10）**：**9.5**。功能跑通（10）：fixture 感知/决策、真实缺失短路、非 DRY-RUN 拒绝和无输入标志均通过；稳定（9.5）：71 项聚焦、608 项完整回归通过；可复用（9.5）：直接复用 GUI worker，不复制感知逻辑；报错闭环（10）：安全字段缺失已修正并复跑。
- **现存问题**：真实窗口存在时的完整闭环仍未现场验证；当前 fixture 决策为 `noop`，未证明可执行动作；NN 单独拒绝但模板融合通过。下一轮实现“四任务 DRY-RUN 决策对照”，对同一帧输出 daily/main_story/chest/farming 的决策差异且禁止输入。

## 轮次 109：四任务 DRY-RUN 决策对照

- **动作**：`OfflinePerceptionWorker` 新增 `task_id="all"`，同一帧只运行一次模板/OCR/UINet/融合，再对 daily/main_story/chest/farming 分别生成决策映射；CLI `--task all` 输出四任务对照。
- **实现**：新增 `OFFLINE_TASK_IDS`，worker 在 all 模式调用 `_decision_preview()` 四次并返回 `decisions`，单任务模式保持 `decision`；脚本校验四个任务齐全且每个 `dry_run=true/input_sent=false`，不创建输入控制器。
- **回归实测**：Ruff `All checks passed!`；聚焦回归 `115 passed in 8.52s`；完整回归 `609 passed in 97.66s`，退出码 0，日志 `data/reports/iteration109_task_decision_compare/full_pytest.log`。
- **fixture 实测**：同一 battle 帧感知一次，`primary=battle/confidence=1.0`、总耗时 3563.2ms；daily 返回 `noop`，main_story/chest/farming 均返回 `wait(0.8s)`，子目标分别“回到大世界/进入大世界”，四个决策全部禁止输入。
- **报错闭环**：本轮 Ruff、聚焦测试和可见 fixture 对照均首次通过，没有未解决运行错误。
- **评分（满分 10）**：**9.5**。功能跑通（10）：单次感知、四决策映射、完整性校验、禁止输入均通过；稳定（9.5）：115 项聚焦、609 项完整回归通过；可复用（9.5）：worker 同时支持单任务与 all 模式；报错闭环（10）：无未解决错误。
- **现存问题**：只在 battle 单帧验证，未覆盖登录/大世界/地图等场景；真实窗口存在时仍未验证；wait/noop 未证明真实可执行。下一轮实现“多界面四任务决策对照”，对 login/world/map/daily_training/mail 等明确 fixture 输出决策矩阵。

## 轮次 110：真实窗口截图与 OCR 误判闭环

- **动作**：切换到真实游戏只读迭代；现场定位 `UnityWndClass` 游戏窗口并截图，随后运行实时模板/OCR/UINet/四任务 DRY-RUN。真实活动页 OCR「前往装备」命中 `daily_training` 的泛化关键词「前往」，被误判为每日实训；删除该泛化关键词并补充正反回归。
- **实现**：`assets/screens/screens.yaml` 的 `daily_training.keywords` 仅保留「每日实训/活跃度/领取奖励」；`tests/test_daily_flow.py` 新增活动页「前往装备」不得判为实训、实训专属文字仍应命中的两条测试。
- **真实截图实测**：窗口 `崩坏：星穹铁道`，客户端 1920×1080，`backend=printwindow`；首次抓帧 189.4ms，SHA-256 `24dbe4ad7abf2b4281990a90aa2371aaa44536a1c9bc9ac34960072819124ffb`，全程 `input_controller_created=false/keyboard_mouse_input_sent=false`。
- **误判实测**：修复前活动页 `primary=daily_training`、`reason=ocr:['前往']`、四任务全部 `noop`；新增回归稳定复现为 `1 failed, 1 passed`。
- **修复实测**：两条 OCR 规则测试 `2 passed, 30 deselected in 2.40s`；同一真实活动页截图回放变为 `primary=unknown/confidence=0.6916`，不再误判实训；随后实时大世界交互画面为 `primary=unknown/confidence=0.4353`，OCR 读到「朝露公馆/货币战争/丹恒·饮月/花火/知更鸟」。
- **回归实测**：完整测试 `611 passed in 116.83s`；本轮修改的 Python 文件 Ruff `All checks passed!`。全仓 Ruff 仍有 124 条既有 lint 债务，与轮次 51 已记录的全仓问题同类，本轮未改动无关模块。
- **报错闭环**：完整 pytest 通过；全仓 Ruff 失败已用修改文件级检查定位为本轮无关的既有债务，未冒充全仓通过。
- **评分（满分 10）**：**9.5**。功能跑通（10）：真实窗口截图、实时只读感知、误判修复均完成；稳定（9.5）：611 项完整回归通过；可复用（9.5）：泛词移除与正反测试可防回归；报错闭环（9）：OCR 误判完整复现并修复，全仓既有 lint 债务仍存在。
- **现存问题**：大世界「货币战争」交互点仍未识别，四任务仍只能 `noop`；未发送任何真实输入；六目标真实语料覆盖仍为 0/6。下一轮聚焦真实大世界交互点识别，用本轮保存的真实帧补充可验证的识别证据。

## 轮次 111–115：用户授权的 5 轮真实电脑操作

- **动作**：在用户恢复目标后，使用 computer-use 直接操作真实游戏，按 5 轮上限执行低风险、可回退模块，不修改项目代码。
- **轮次 111**：F 打开「货币战争·入画奇航」，Esc 返回大世界，2/2 次成功；未点击开始。
- **轮次 112**：大世界直接点击未稳定命中 UI；改用 M 打开地图后，鼠标点击关闭成功。首次误点观察到角色战技动画，战技点变化未测量。
- **轮次 113**：地图楼层 1→2→1→关闭成功；首次坐标偏上，网格定位后修正为 `(45,630)/(45,680)`。
- **轮次 114**：滚轮和加减按钮未改变缩放滑块；拖动滑块 `(520,700)→(620,700)` 后缩放生效，反向恢复成功。
- **轮次 115**：地图拖拽平移、反向恢复和关闭成功；平移前后地图区域平均像素差 14.2875，恢复后视觉位置一致。
- **汇总证据**：`data/reports/computer_use_5_rounds_summary/session_summary.json`；真实键盘、UI 鼠标点击、UI 鼠标拖动已验证，鼠标滚轮效果未验证；未进入关卡，未完成四任务闭环，六目标真实覆盖仍为 0/6。

## 轮次 116：真实 computer-use 截图比例容差

- **动作**：5 轮电脑操作额度用完后停止控制游戏，改用轮次 115 保存的真实地图截图回放 AstralPilot 感知。
- **报错**：`ValueError: 夹具图片必须为 16:9，实际为 1365x768`；computer-use 截图比例为 1.77734375，与 16:9 的相对误差约 0.0244%，旧代码要求绝对误差 `1e-6`。
- **实现**：`scripts/verify_real_perception_loop.py`、`astralpilot/gui/workers.py` 的图片/截图检查统一改为相对误差不超过 `1e-3`（0.1%）；`tests/test_real_mode_tools.py` 增加 1365×768 接受、1024×768 拒绝参数化回归。
- **二次报错**：脚本预检通过后，worker 内部第二处严格检查仍拒绝同一图片；定位并修复 `OfflinePerceptionWorker` 与 GUI 截图 worker。
- **修复实测**：真实地图截图成功进入感知，`primary=unknown/confidence=1.0501/known=false`、总耗时 4226.33ms，四任务均为 `noop`，保持 `input_sent=false`。OCR 已读出「导航/星轨航图/朝露公馆/1层/2层」等文字；矩形数值属于 1920×1080 逻辑空间，并非真实像素越界，轮次 117 已补充显式坐标契约。
- **回归实测**：聚焦测试 `3 passed, 71 deselected in 2.39s`；完整回归 `613 passed in 118.20s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**8.5**。功能跑通（9）：两处比例校验修复并完成真实截图回放；稳定（9）：613 项回归通过；可复用（9）：容差规则覆盖脚本和 GUI worker；报错闭环（8）：两处比例错误均修复，但地图识别仍未完成。
- **现存问题**：真实地图仍拒识；报告初始未标明 OCR 逻辑坐标空间；四任务仍为 `noop`；真实任务闭环和 0/6 语料覆盖未改变。

## 轮次 117：识别坐标契约与逻辑边界校验

- **动作**：核查轮次 116 的“OCR 越界”疑问；确认 `Frame.logical` 按设计统一为 1920×1080，OCR/模板/决策矩形均使用逻辑坐标，真实输入时再通过 `Frame.to_real` 转换。
- **实现**：`OfflinePerceptionWorker` 结果与 `verify_real_perception_loop.py` 顶层报告新增 `coordinate_contract`，记录 `logical_size`、`capture_size`、`rect_fields` 和转换方法；脚本新增模板/OCR 矩形逻辑边界校验，越界直接失败。
- **真实回放实测**：1365×768 地图截图产生 18 条 OCR，`max_x2=1768`、`max_y2=1064`，全部位于 1920×1080 逻辑范围；`primary=unknown/confidence=1.0501`、总耗时 4040.44ms，四任务仍为 `noop`，`input_sent=false`。
- **回归实测**：聚焦测试 `4 passed, 71 deselected in 3.61s`；完整回归 `614 passed in 114.88s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：坐标契约、边界校验、真实回放均完成；稳定（9）：614 项回归通过；可复用（9）：GUI worker 与 CLI 报告共享同一契约；报错闭环（9）：确认并非坐标 bug，改为显式契约和防越界校验。
- **现存问题**：真实地图仍拒识；四任务仍为 `noop`；真实任务闭环和 0/6 语料覆盖未改变。下一轮聚焦真实地图场景识别，不再调整 OCR 坐标缩放。

## 轮次 118：真实地图标题模板与场景识别

- **动作**：使用轮次 115 保存的真实地图截图补充 `real/map/title_real` 模板，并将真实标题「星轨航图」加入地图 OCR 关键词；同时移除 `map.required_anchors` 对 mock 模板的硬依赖，增加右侧标题 ROI。
- **实现**：`assets/screens/screens.yaml` 的 `map.anchors` 新增 `real/map/title_real: 1.0`，关键词新增「星轨航图」，OCR ROI 新增 `[1400,100,500,120]`；`tests/test_world_recognition.py` 增加真实地图正例和大世界地点/交互文本负例。
- **模板实测**：从 1365×768 真实截图按逻辑区域 `[1500,110,400,100]` 采集，模板 SHA-256 `219dab092b074f767d41d7372b1cf882e3d95a2548ba220c12ebed9ed552f6d8`，初始阈值 0.90。
- **失败复现**：仅加 OCR 关键词时，地图候选分数 0.4671，但仍被 NN `unknown=1.0501` 压住；新增回归稳定得到 `1 failed, 1 passed`。
- **修复实测**：真实地图回放 `primary=map/confidence=1.0/known=true`，原因 `tpl:title_real=1.000*1.00; ocr:['星轨航图']; agree:2路互证`，总耗时 5299.64ms；大世界负向回放 `primary=world`，模板命中为空，未误判为地图。
- **回归实测**：聚焦测试 `2 passed, 2 deselected in 2.44s`；完整回归 `616 passed in 159.24s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：真实地图识别与大世界负例均通过；稳定（9）：616 项回归通过；可复用（9）：真实模板+OCR 双证据可跨分辨率复用；报错闭环（9）：mock 必需锚点与 NN 压分问题均通过真实模板路径解决。
- **现存问题**：只有一个真实地图标题模板，尚未覆盖地图变体；四任务在地图场景仍为 `noop`；真实任务闭环和 0/6 语料覆盖未改变。下一轮验证真实地图模板在不同截图/缩放条件下的一致性，并补充地图变体负例。

## 轮次 119：真实地图模板多截图/多尺度一致性

- **动作**：新增 `scripts/verify_real_map_template.py`，对同一真实标题模板执行多截图、多分辨率正例和负例验证，输出每次分数、矩形、耗时和汇总。
- **实现**：验证器复用 `AssetStore` 与 `TemplateMatcher`，支持 `--positive-image/--negative-image/--scales/--min-score`；`tests/test_real_map_template_verifier.py` 使用合成模板验证正例命中、负例拒绝和禁止输入标志。
- **真实正例**：9 张地图截图 × 3 档缩放 = 27 次，覆盖楼层切换、地图缩放、地图平移和恢复状态。
- **真实负例**：3 张非地图截图 × 3 档缩放 = 9 次，覆盖大世界、活动页和另一大世界时刻。
- **实测结果**：`positive_passed=27/27`、`negative_passed=9/9`；最低正例分数 0.979383，最高负例分数 0.555470，阈值 0.90；平均单次匹配 687.857ms，`all_passed=true`。
- **报错闭环**：合成测试首次因 `save_template` 收到元组而非 `Rect` 报 `AttributeError`；改为 `Rect(1500,110,400,100)` 后 `1 passed in 3.40s`。
- **回归实测**：完整测试 `617 passed in 155.64s`；新增脚本与测试 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实多变体正负例全部通过；稳定（9.5）：27+9 次匹配和 617 项回归通过；可复用（9.5）：验证器可接受任意正负图片和缩放列表；报错闭环（9）：测试参数错误已修复。
- **现存问题**：匹配平均耗时约 687.857ms，尚未做性能优化；模板仍只覆盖匹诺康尼朝露公馆标题；四任务与真实输入闭环未完成。下一轮把该验证器接入 GUI/诊断入口，或先补充其他区域地图标题模板。

## 轮次 120：GUI 地图模板验证入口

- **动作**：把轮次 119 的真实地图模板验证器接入「画面识别」诊断页，提供正负截图选择、后台验证、结果表、汇总和报告保存。
- **实现**：新增 `RealMapTemplateWorker`；`DiagnosticPage` 新增地图模板验证卡片与四个明文按钮，验证报告写入 `data/reports/gui_map_template_checks/`，保存报告带 `offline_template_verification` 模式和禁止输入标志。
- **GUI 实测**：真实 Windows 平台运行测试并保存卡片截图；可见「选择地图正例/选择非地图负例/验证地图模板/保存验证报告」按钮，汇总显示 `地图正例 2/2｜非地图负例 1/1｜最低正例 0.979383｜最高负例 0.555470｜平均耗时 687.857ms`，结果表两行均显示“通过”。
- **回归实测**：聚焦 GUI 测试 `4 passed, 12 deselected in 2.62s`；可见 Windows 单测 `1 passed in 3.20s`；完整回归 `621 passed in 130.04s`；本轮修改文件 Ruff `All checks passed!`。
- **截图证据**：`data/reports/iteration120_gui_map_template/map_template_card.png`，SHA-256 `4dda9d9f44b2e35725b316d6502441d182510a3b55d415c5d0a3a8f1d1e758d2`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：选择、后台验证、汇总、表格、保存均通过；稳定（9）：621 项回归和可见 Windows 测试通过；可复用（9）：复用现有验证器与 worker 模式；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：GUI 当前使用验证器默认三档缩放，尚未提供阈值/缩放编辑；结果表长列表未做虚拟化；真实任务闭环和 0/6 语料覆盖未改变。下一轮补充 GUI 验证参数编辑与失败项筛选。

## 轮次 121：GUI 地图验证阈值与缩放参数

- **动作**：在地图模板验证卡片增加通过阈值和缩放比例输入，并将参数传入后台 worker；非法缩放比例在创建 worker 前直接提示。
- **实现**：`DiagnosticPage` 新增 `QDoubleSpinBox`（0~1，默认 0.90）和 `QLineEdit`（默认 `0.75,1.0,1.25`）；`RealMapTemplateWorker` 新增 `min_score/scales/template_id` 参数；验证器缩放解析函数改为公开 `parse_scales` 供 GUI 复用。
- **参数实测**：默认 worker 收到 `min_score=0.90/scales=[0.75,1.0,1.25]`；自定义 `0.95/0.5,1.5` 正确传入；输入 `0.5,abc` 时提示格式错误且不创建 worker。
- **可见 GUI 实测**：真实 Windows 卡片截图显示“通过阈值 0.90”和“缩放比例 0.75,1.0,1.25”，结果表与汇总正常；截图 SHA-256 `519a4b973092bbf40a42d081b1fd3f587dd2174d2a82536a22fe0f638291359f`。
- **回归实测**：聚焦 GUI 测试 `6 passed, 12 deselected in 2.76s`；可见 Windows 单测 `1 passed in 3.33s`；完整回归 `623 passed in 133.74s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：默认、自定义、非法参数三条路径均通过；稳定（9）：623 项回归和可见 Windows 测试通过；可复用（9）：GUI 与 CLI 共用 `parse_scales`；报错闭环（9）：非法输入在 worker 启动前闭环。
- **现存问题**：尚未提供模板 ID 选择；失败项筛选仍未实现；真实任务闭环和 0/6 语料覆盖未改变。下一轮实现结果表失败项筛选与计数。

## 轮次 122：GUI 地图验证失败项筛选

- **动作**：为地图模板验证结果表增加“只看未通过”复选框和结果计数，筛选只影响显示，不修改完整报告。
- **实现**：`DiagnosticPage` 保存完整 `map_result_rows`，新增 `_render_map_results()` 按 `passed` 过滤；计数标签显示总数、未通过数和当前显示数；重新验证时清空旧行。
- **筛选实测**：2 行结果含 1 行未通过时，默认显示 2 行；勾选后仅显示“非地图/未通过”1 行，计数为“共 2 项｜未通过 1 项｜当前显示 1 项”；取消勾选恢复 2 行，完整报告仍保留 2 条。
- **可见 GUI 实测**：真实 Windows 卡片截图显示复选框勾选、失败行和计数；SHA-256 `9bac3fa4bb33dd70981893359925fa405ab40e36733adbb853db624e9703a974`。
- **回归实测**：聚焦 GUI 测试 `7 passed, 12 deselected in 2.87s`；可见 Windows 单测 `1 passed in 3.09s`；完整回归 `624 passed in 126.48s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：筛选、计数、恢复和完整报告保留均通过；稳定（9）：624 项回归及可见 Windows 测试通过；可复用（9）：渲染函数可复用于任意结果行；报错闭环（9）：本轮无未解决错误。
- **现存问题**：尚未提供模板 ID 选择；筛选仅支持通过/未通过二元状态；真实任务闭环和 0/6 语料覆盖未改变。下一轮补充模板 ID 选择或验证历史记录。

## 轮次 123：地图场景四任务动作预览

- **动作**：利用轮次 118–122 的真实地图识别与 GUI 诊断基础，让 daily/main_story/chest/farming 在地图场景从 `noop` 变为可执行的 `key(esc)` 关闭地图预览。
- **实现**：`OfflinePerceptionWorker._decision_preview` 在任务未完成且 `screen_id=map` 时生成 `Action.press("esc","关闭地图")`，来源标记 `navigation`，继续保持 `dry_run=true/input_sent=false`。
- **真实回放实测**：同一真实地图帧 `primary=map/confidence=1.0`，四任务全部 `describe=key(esc)`、`source=navigation`，未发送输入；总耗时 4776.31ms。
- **报错闭环**：新增四任务测试首次仅因中文原因字符串的终端编码比较失败，结构化动作断言均通过；移除 locale-sensitive 文本断言后 `4 passed, 19 deselected in 2.19s`。
- **回归实测**：完整测试 `628 passed in 127.33s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：四任务地图动作和真实回放均通过；稳定（9）：628 项回归通过；可复用（9）：地图导航动作位于共享决策预览入口；报错闭环（8.5）：编码比较问题已修复。
- **现存问题**：动作仍是 DRY-RUN，AstralPilot 自身未向真实游戏发送 Esc；关闭地图后的任务链尚未验证；真实任务闭环和 0/6 语料覆盖未改变。下一轮验证地图关闭后的下一步动作预览。

## 轮次 124：真实大世界地点标牌识别

- **动作**：检查已保存真实大世界帧，试图补充交互提示模板；确认这些帧不含 F 交互提示后，改用真实场景内「货币战争」标牌作为大世界地点锚点，不伪造交互样本。
- **实现**：从 1365×768 真实截图按逻辑区域 `[1180,550,220,100]` 采集 `real/world/poi_currency_wars`，加入 `world.anchors`，权重 1.0；`tests/test_world_recognition.py` 增加锚点注册回归。
- **模板实测**：模板 SHA-256 `6f1fdeeaafb499f26e455e75e153458cfbe66060a65b944d39c420ff2c5d6166`，阈值 0.90；真实世界回放命中 1.000，融合原因 `tpl:poi_currency_wars=1.000*1.00; nn:0.398; agree:2路互证`。
- **正负实测**：世界帧 `primary=world/confidence=1.0/known=true`；地图负例仍 `primary=map/confidence=1.0`，世界候选为 0，无误报；两次回放均保持 `input_sent=false`。
- **报错闭环**：首次导出交互区域时目录不存在，`cv2.imwrite` 静默失败；创建目录并检查 `write_ok=True` 后重新导出，确认保存帧无 F 提示后调整方案。
- **回归实测**：聚焦测试 `1 passed, 4 deselected in 2.08s`；完整回归 `629 passed in 139.12s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9）：真实世界地点识别和地图负例通过；稳定（9）：629 项回归通过；可复用（9）：真实 POI 模板可跨分辨率复用；报错闭环（8.5）：静默写失败已修复并调整样本方案。
- **现存问题**：真实 F 交互提示仍无可用样本；四任务在世界场景仍含 `noop/turn/key(f)` 退化预览；AstralPilot 自身真实输入和任务闭环未验证。下一轮获取或确认真实交互提示样本，再补充 `interact_prompt` 识别。

## 轮次 125：恢复真实 F 提示并识别交互叠加层

- **动作**：从第 111 轮会话记录恢复真实 computer-use 截图及按 F 前后帧，避免重新控制游戏；通过坐标网格和前后差分定位 F 提示，采集 `real/interact_prompt/btn_currency_wars` 模板。
- **实现**：`interact_prompt.anchors` 新增真实模板，权重 1.0；`OfflinePerceptionWorker._decision_preview` 改用 `estimate.primary` 作为任务上下文，使叠加层不再被底层 `world` 忽略；新增叠加层决策与锚点注册测试。
- **样本实测**：恢复图为 683×384 的真实截图（宿主缩放版），SHA-256 `9a595969ae027c0706ab84336646f8bac900e8a4e994ff1f4bbf13335c73075f`；模板 SHA-256 `eef27e42e99f55a5eced95e5b8f5385099cef209c73cc60f2f97dab707e1f75d`，阈值 0.90。
- **正例实测**：真实 F 提示帧 `primary=interact_prompt`、`screen_id=world`、交互模板得分 1.000、叠加层得分 1.5983；总耗时 4731.08ms，保持 `input_sent=false`。
- **负例实测**：无 F 提示的大世界帧 `primary=world`、`overlays=[]`、交互候选 0，未误报；总耗时 4284.78ms。
- **决策实测**：上下文已接收 `primary=interact_prompt`，但现有任务处理器没有“货币战争”语义，四任务仍为 `noop/turn/key(f)`；没有为了产生动作而盲目交互。
- **报错闭环**：恢复图是调色板 PNG，直接画红网格报 `ValueError: cannot allocate more than 256 colors`；转换为 RGB 后重画成功。早期按 1365×768 坐标裁剪失败，确认实际为 683×384 后改用网格与前后差分定位。
- **回归实测**：决策聚焦测试 `5 passed, 19 deselected in 2.39s`；锚点测试 `1 passed, 5 deselected in 2.16s`；完整回归 `631 passed in 137.37s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：真实交互提示正例、无提示负例、叠加层上下文均通过；稳定（9）：631 项回归通过；可复用（9）：真实模板和 primary 上下文可复用于其他交互；报错闭环（9）：调色板与坐标错误均已修复。
- **现存问题**：货币战争与四任务语义尚未映射，交互提示暂未产生任务动作；模板来自一张缩放真实截图，尚未覆盖其他交互；AstralPilot 自身真实输入和任务闭环未验证。下一轮为交互提示增加任务语义映射，避免盲目 F。

## 轮次 126：交互提示任务语义门禁

- **动作**：为 `interact_prompt` 增加任务关键词语义门禁；真实「货币战争」不含四任务所需语义时返回 `noop`，相关交互继续交给任务处理器。
- **实现**：`OfflinePerceptionWorker` 新增 `INTERACTION_TASK_KEYWORDS`、`_interaction_text()` 和 `_interaction_guard()`；从真实模板 label/text、OCR 文本提取语义，任务无关时生成 navigation 来源的禁止输入决策。
- **真实回放实测**：同一真实 F 提示帧 `primary=interact_prompt`，daily/main_story/chest/farming 全部 `action.kind=noop`、`source=navigation`，不再对货币战争盲按 F；总耗时 4148.88ms，`input_sent=false`。
- **报错闭环 1**：真实回放报 `AttributeError: 'TemplateHit' object has no attribute 'get'`；根因是内部使用数据类而测试使用字典，修改为同时支持 `dict.get` 与属性读取。
- **报错闭环 2**：完整回归报 `AttributeError: 'object' object has no attribute 'templates'`；旧测试传入空对象，修改为 `getattr(perception, "templates", [])` 和 `getattr(perception, "texts", [])`。
- **回归实测**：语义聚焦测试 `6 passed, 23 deselected in 2.41s`；完整回归 `636 passed in 134.10s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：无关交互四任务均被阻断，相关交互仍进入处理器；稳定（9）：636 项回归通过；可复用（9）：语义表可扩展到其他 POI；报错闭环（8.5）：两处类型/空对象错误均已修复。
- **现存问题**：目前只映射“货币战争”无关场景，尚无相关交互的真实动作闭环；AstralPilot 自身真实输入仍未验证。按用户新要求，后续最多 20 轮真实控制将以项目自主运行入口为主，人工 computer-use 仅用于监督和纠偏。

## 轮次 127：项目自主真实点击与动作后校验

- **动作**：让 AstralPilot 自身完成一次真实 UI 点击，并把“点击后界面是否变化”纳入脚本硬校验；人工 computer-use 只用于打开测试界面和诊断，不代替项目执行被测点击。
- **实现**：`scripts/verify_real_mode.py` 在真实点击前使用 NMS 去重，使用 `Win32Controller(humanize=True, jitter_px=0, require_foreground=True)`；新增 `--expect-template` / `--expect-absent` / `--expect-rect`，点击后重新截图并校验唯一命中或无命中，输出 `postcondition` 与 `action_verified`。新增 3 个后校验测试和 3 个不安全参数测试。
- **失败路径 1**：旧手机模板逻辑区域为 `[20,20,60,60]`，中心 `(50,50)` 落在图标上方；项目与人工点击都无效。坐标网格实测图标中心约 `(55,65)`，重新采集为 `[25,35,60,60]`，离线唯一命中分数 1.000。
- **失败路径 2**：修正中心后项目点击已送达但大世界仍无变化；实测 `GetCursorPos` 恒为 `(960,540)`，`SetCursorPos(100,100)` 返回 1 后光标仍在中心，确认当前大世界鼠标被游戏锁定。按路径切换规则，不再重复大世界 HUD 点击，改在已解除锁定的手机菜单内验证项目输入。
- **真实成功实测**：项目识别 `real/phone_menu/btn_close_real`，唯一命中分数 `0.9757233262062073`，点击 `(1860,50)`，`click_attempted=true`、`click_ok=true`；后截图重新匹配 `real/world/btn_phone_real`，`hit_count=1`、`best_score=0.99819`、`passed=true`、`action_verified=true`。前后截图分别为手机菜单和大世界。证据：`data/reports/iteration127_project_autonomous_click/phone_close_verified/1795596097893049200/`。
- **回归实测**：`tests/test_real_mode_tools.py` 82 项通过；完整回归 643 项通过（127.34s）；本轮修改文件 Ruff `All checks passed!`。全仓 Ruff 另报告 124 个既有问题，均不在本轮修改文件，未混入本模块修复。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：项目自身真实点击并自动验证状态变化；稳定（9）：643 项回归通过；可复用（9）：后校验参数可用于其他单步动作；报错闭环（8.5）：模板中心与鼠标锁定均已定位，但大世界 HUD 点击仍受当前游戏输入状态限制。
- **现存问题**：手机菜单由人工诊断打开；大世界鼠标锁定下的 HUD 点击尚未跑通；四任务真实闭环与六目标真实语料覆盖仍未完成。下一轮优先实现项目自主打开可交互 UI，并把单步动作预算与语义后校验接入任务运行时。

## 轮次 128：项目自主按键打开/关闭可交互 UI

- **动作**：让 AstralPilot 自身从大世界发送一次 `Esc` 打开手机菜单，再发送一次 `Esc` 关闭；两个方向都必须通过截图后校验，人工 computer-use 只负责切换窗口焦点。
- **实现**：`scripts/verify_real_mode.py` 新增 `--key KEY`，与 `--click` 互斥；按键模式强制要求 `--expect-template` 或 `--expect-absent`，复用前台/遮挡/急停/人类在场守卫，发送 `Action.press` 后重新截图并输出 `key_ok`、`postcondition`、`action_verified`。按键模式不匹配前置模板，报告 `template=null`。
- **真实打开实测**：`key_requested=esc`、`key_attempted=true`、`key_ok=true`；手机菜单关闭按钮 `hit_count=1`、`best_score=0.97337`、`passed=true`、`action_verified=true`。前后截图从大世界变为手机菜单。清理报告字段后复测证据：`data/reports/iteration128_project_autonomous_key/open_phone_fixed/1795600471709061200/`（首次证据保留在 `open_phone/1795598898608183300/`）。
- **真实关闭实测**：再次由项目发送 `Esc`，`key_ok=true`；大世界手机图标 `hit_count=1`、`best_score=0.99768`、`passed=true`、`action_verified=true`。证据：`data/reports/iteration128_project_autonomous_key/close_phone/1795599241375162800/`。
- **报错闭环 1**：首次只读捕获报 `RuntimeError: 游戏必须在前台、未最小化且未被遮挡`；根因是终端在前台。切换到游戏焦点后以 `--wait 4` 重跑，`capture_ok=true`，未发送输入。
- **报错闭环 2**：诊断调用出现 `Error: MCP Call tool parameter validation failed: An unexpected parameter yield_time_ms was provided`；根因是调用 JSON 参数格式错误，修正参数结构后重跑成功。
- **修正后复测**：清理按键报告中的默认模板字段，改为 `template=null`；再次真实按键关闭手机菜单并通过后校验，确认修改生效。
- **回归实测**：`tests/test_real_mode_tools.py` 90 项通过（6.94s）；完整回归 `651 passed in 136.25s`；本轮修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：项目自主开/关 UI 均成功；稳定（9.5）：651 项回归通过；可复用（9）：单键+后校验可用于其他界面；报错闭环（9）：前台门禁与调用参数错误均修复并复测。
- **现存问题**：验证仍在脚本层，尚未接入四任务运行时；`Esc` 的语义依赖当前游戏场景；尚未识别手机菜单内的真实签到入口。下一轮采集并识别真实签到入口，再由项目完成一次菜单内点击和后校验。

## 轮次 129：真实手机菜单活动入口点击与语义后校验

- **动作**：在真实手机菜单中识别“旅行轶事”入口，由 AstralPilot 自身点击，并用活动页标题确认导航成功；同时验证 `Esc` 返回手机菜单。
- **实现**：新增真实模板 `real/phone_menu/btn_travel_stories_real`（button，中心 `(1345,505)`）和 `real/travel_stories/title_real`（title，中心 `(200,65)`）；新增资产注册回归测试，锁定类型、中心和文件存在性。
- **入口模板实测**：手机菜单离线唯一命中分数 `1.000`；真实点击时分数 `0.9874392151832581`，`click_attempted=true`、`click_ok=true`。
- **页面模板实测**：活动页标题唯一命中 `0.9999999403953552`；手机菜单负例命中 `0`。语义点击后标题分数 `0.99518`、`hit_count=1`、`passed=true`、`action_verified=true`。
- **返回实测**：项目发送 `Esc` 后重新命中手机菜单入口，分数 `0.98743`、`action_verified=true`。
- **真实截图证据**：`data/reports/iteration129_project_signin_entry/project_click_semantic/1795601916807610500/`，前后分别为手机菜单和“旅行轶事·活动札记”页面。
- **报错闭环**：标题采集命令因中文文本含空格未加引号报 `error: unrecognized arguments: 活动札记`；改为 `--text "旅行轶事 活动札记"` 后重跑成功。负例脚本返回 `RuntimeError: 需要唯一命中，实际命中数量：0` 是预期结果，证明标题不误命中手机菜单。
- **回归实测**：`tests/test_real_mode_tools.py` 91 项通过（5.32s）；完整回归 `652 passed in 129.02s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实入口点击、页面标题后校验、返回均成功；稳定（9.5）：652 项回归通过；可复用（9）：入口/标题模板可用于活动页导航；报错闭环（9）：引号错误已修复并复测。
- **现存问题**：截图证明“旅行轶事”是活动页，不是签到页；`travel_stories` 尚未加入界面图；真实签到/每日实训入口和四任务闭环仍未完成。下一轮返回手机菜单，识别并验证真实“任务”入口，再定位每日实训，不把活动页冒充签到页。

## 轮次 130：真实手机菜单任务入口点击与语义后校验

- **动作**：在真实手机菜单中识别“任务”入口，由 AstralPilot 自身点击，并用“任务/全部任务”页标题确认进入；验证 `Esc` 返回手机菜单。
- **实现**：新增真实模板 `real/phone_menu/btn_tasks_real`（button，中心 `(1635,875)`）和 `real/task_menu/title_real`（title，中心 `(150,65)`）；新增资产注册回归测试，锁定类型、中心和文件存在性。
- **入口模板实测**：手机菜单离线唯一命中分数 `1.000`；真实点击时分数 `0.9840627908706665`，`click_attempted=true`、`click_ok=true`。
- **页面模板实测**：任务页标题唯一命中 `0.9999999403953552`；手机菜单负例命中 `0`。语义点击后标题分数 `0.99703`、`hit_count=1`、`passed=true`、`action_verified=true`。
- **返回实测**：项目发送 `Esc` 后重新命中手机菜单任务按钮，分数 `0.98406`、`action_verified=true`。
- **真实截图证据**：`data/reports/iteration130_project_task_entry/project_click_semantic/1795603940726715300/`，前后分别为手机菜单和真实任务页。
- **回归实测**：`tests/test_real_mode_tools.py` 92 项通过（7.08s）；完整回归 `653 passed in 125.86s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实任务入口点击、标题后校验、返回均成功；稳定（9.5）：653 项回归通过；可复用（9）：入口/标题模板可用于任务页导航；报错闭环（9.5）：负例 0 命中为预期结果，无未解决功能错误。
- **现存问题**：仅验证进入任务页，尚未定位每日实训具体条目；`task_menu` 尚未加入界面图；四任务真实闭环和六目标真实语料覆盖仍未完成。下一轮在真实任务页中定位每日实训/开拓任务条目，先做只读识别，不直接点击领取或追踪。

## 轮次 131：真实任务页分类切换

- **动作**：在真实任务页点击第二个分类图标，并用第一分类选中态消失作为自动后校验；确认切换后的实际界面名称。
- **实现**：新增 `real/task_menu/tab_02_real`（button，中心 `(880,50)`）和 `real/task_menu/tab_01_selected_real`（icon，中心 `(780,50)`）；任务资产回归测试扩展为锁定两个分类模板的类型、中心和文件存在性。
- **模板实测**：第二分类离线唯一命中 `1.000`；第一分类选中态离线唯一命中 `0.9999998211860657`。
- **真实切换实测**：项目点击 `(880,50)`，`click_attempted=true`、`click_ok=true`；后截图第一分类选中态 `hit_count=0`、`passed=true`、`action_verified=true`。
- **实际界面确认**：切换后左上角标题为“任务/开拓任务”，列表只剩开拓任务，说明第二分类是“开拓任务”，不是每日实训。证据：`data/reports/iteration131_project_daily_training/switch_tab02/1795605635197040400/`。
- **回归实测**：`tests/test_real_mode_tools.py` 92 项通过（6.98s）；完整回归 `653 passed in 126.03s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：分类切换和后校验成功；稳定（9.5）：653 项回归通过；可复用（9）：分类模板可用于继续定位其他页签；报错闭环（9.5）：无未解决错误，但第二分类不是每日实训，需继续验证下一分类。
- **现存问题**：尚未找到每日实训；只验证一个分类切换，未遍历其余分类；四任务真实闭环未完成。下一轮保持项目自主控制，验证第三分类切换及实际页面名称。

## 轮次 132：真实任务页第三分类切换

- **动作**：在真实任务页点击第三分类图标，并用第二分类选中态消失作为自动后校验；确认切换后的实际页面名称和内容。
- **实现**：新增 `real/task_menu/tab_03_real`（button，中心 `(980,50)`）和 `real/task_menu/tab_02_selected_real`（icon，中心 `(880,52)`）；任务资产回归测试扩展为锁定第三分类与第二分类选中态。
- **模板实测**：第三分类离线唯一命中 `1.000`；第二分类选中态离线唯一命中 `0.9999998807907104`。
- **真实切换实测**：项目点击 `(980,50)`，`click_attempted=true`、`click_ok=true`；后截图第二分类选中态 `hit_count=0`、`passed=true`、`action_verified=true`。
- **实际界面确认**：切换后标题为“任务/开拓续闻”，页面显示“暂无任务”，说明第三分类是“开拓续闻”，不是每日实训。证据：`data/reports/iteration132_project_daily_training/switch_tab03/1795607249070857600/`。
- **回归实测**：`tests/test_real_mode_tools.py` 92 项通过（6.38s）；完整回归 `653 passed in 124.15s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：第三分类切换和后校验成功；稳定（9.5）：653 项回归通过；可复用（9）：分类模板可继续用于后续页签；报错闭环（9.5）：无未解决错误，但第三分类不是每日实训。
- **现存问题**：尚未找到每日实训；第四、第五分类未验证；四任务真实闭环未完成。下一轮验证第四分类切换及实际页面名称。

## 轮次 133：真实任务页第四分类切换

- **动作**：在真实任务页点击第四分类图标，并用第三分类选中态消失作为自动后校验；确认切换后的实际页面名称和内容。
- **实现**：新增 `real/task_menu/tab_04_real`（button，中心 `(1080,50)`）和 `real/task_menu/tab_03_selected_real`（icon，中心 `(980,52)`）；任务资产回归测试扩展为锁定第四分类与第三分类选中态。
- **模板实测**：第四分类离线唯一命中 `1.000`；第三分类选中态离线唯一命中 `0.9999998211860657`。
- **真实切换实测**：项目点击 `(1080,50)`，`click_attempted=true`、`click_ok=true`；后截图第三分类选中态 `hit_count=0`、`passed=true`、`action_verified=true`。
- **实际界面确认**：切换后标题为“任务/同行任务”，页面显示“暂无任务”，说明第四分类是“同行任务”，不是每日实训。证据：`data/reports/iteration133_project_daily_training/switch_tab04/1795608909815003600/`。
- **回归实测**：`tests/test_real_mode_tools.py` 92 项通过（6.46s）；完整回归 `653 passed in 125.85s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：第四分类切换和后校验成功；稳定（9.5）：653 项回归通过；可复用（9）：分类模板可继续用于最后页签；报错闭环（9.5）：无未解决错误，但第四分类不是每日实训。
- **现存问题**：尚未找到每日实训；第五分类未验证；四任务真实闭环未完成。下一轮验证第五分类切换及实际页面名称。

## 轮次 134：真实任务页第五分类切换与分类遍历结论

- **动作**：在真实任务页点击第五分类图标，并用第四分类选中态消失作为自动后校验；确认第五分类实际名称和内容。
- **实现**：新增 `real/task_menu/tab_05_real`（button，中心 `(1180,50)`）和 `real/task_menu/tab_04_selected_real`（icon，中心 `(1080,52)`）；任务资产回归测试扩展为锁定第五分类与第四分类选中态。
- **模板实测**：第五分类离线唯一命中 `0.9999999403953552`；第四分类选中态离线唯一命中 `1.000`。
- **真实切换实测**：项目点击 `(1180,50)`，`click_attempted=true`、`click_ok=true`；后截图第四分类选中态 `hit_count=0`、`passed=true`、`action_verified=true`。
- **实际界面确认**：切换后标题为“任务/冒险任务”，列表显示“黄金与机械”“寻人记”等条目，说明第五分类是“冒险任务”，不是每日实训。证据：`data/reports/iteration134_project_daily_training/switch_tab05/1795610516340747400/`。
- **分类遍历结论**：任务页第一分类为“全部任务”，第二至第五分类已逐项实测为“开拓任务”“开拓续闻”“同行任务”“冒险任务”；五个分类均未直接显示“每日实训”。停止继续盲点分类，下一轮转向“全部任务”列表滚动查找。
- **回归实测**：`tests/test_real_mode_tools.py` 92 项通过（6.52s）；完整回归 `653 passed in 124.85s`；修改文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.1**。功能跑通（9.5）：第五分类切换和后校验成功；稳定（9.5）：653 项回归通过；可复用（9）：五分类模板已完整锁定；报错闭环（9.5）：无未解决错误，但分类遍历未找到每日实训，已明确切换搜索路径。
- **现存问题**：五个任务分类均未直接显示每日实训；“全部任务”列表可能需滚动；四任务真实闭环未完成。下一轮实现并验证项目自主滚动任务列表，检查是否出现每日实训条目。

## 轮次 135：项目自主滚轮输入与任务列表路径淘汰

- **动作**：为 `scripts/verify_real_mode.py` 增加单次滚轮模式，必须同时提供逻辑坐标与动作后模板校验；在真实任务页验证滚动能否找到每日实训。
- **实现**：新增 `--scroll NOTCHES`、`--scroll-at X Y`，复用前台/遮挡/急停/人类在场守卫；`Win32Controller.move_to(..., precise=True)` 优先使用 `SetCursorPos`，失败时回退原轨迹。新增滚轮成功、守卫拦截、缺坐标、零格数、越界、缺后校验、离线图片冲突测试。
- **报错闭环 1**：聚焦测试报 `TypeError: cannot unpack non-iterable Mock object`；根因是 mock 的 `to_device` 未返回坐标元组，改为 `(440,650)` 后 `99 passed in 6.36s`。
- **报错闭环 2**：Node REPL 报 `ReferenceError: computer is not defined`；重新初始化 SDK 后恢复。两次后台真实滚动在输入前报 `RuntimeError: 游戏必须在前台、未最小化且未被遮挡`；根因是焦点竞争，改为前台直接运行后捕获成功。
- **失败实测**：普通鼠标轨迹把光标留在 `(1919,0)`，滚轮虽返回成功但后校验失败；精确光标确实到达 `(350,600)`，`scroll_attempted=true`、`scroll_ok=true`，但任务列表仍不变，`item_main_story_real` 后校验 `hit_count=1/best_score=0.99985/passed=false/action_verified=false`。人工滚动同样无可见变化，截图未发现可用滚动条。
- **路径切换**：停止任务列表滚动。实读 `E:\March7thAssistant\assets\config\screens.json`，`id=guide2` 对应“星际和平指南-每日实训”，证明应进入手机菜单“指南”，而不是继续猜任务分类。
- **回归实测**：本轮最终全量 `660 passed in 125.07s`；修改文件 Ruff `All checks passed!`。证据：`data/reports/iteration135_project_task_scroll/scroll_down_precise/1795613519068189700/report.json`。
- **评分（满分 10）**：**8.8**。功能跑通（8.5）：滚轮发送、守卫、精确光标和后校验均实现；稳定（9）：660 项回归通过；可复用（9）：输入模式可复用于其他滚动场景；报错闭环（9）：mock、SDK、焦点与坐标问题均修复并复测，但该 UI 滚动路径实测无效。
- **现存问题**：真实任务列表在测试位置不响应滚轮；每日实训尚未定位到具体页面；四任务真实闭环与六目标真实语料覆盖未完成。下一轮返回手机菜单并识别“指南”入口。

## 轮次 136：GUI 可用性实测与任务总步数预算修复

- **动作**：应用户提问，实测当前 GUI 是否能启动、练习功能是否正常，并修复启动冒烟发现的“最多运行步数”未按整任务累计的问题。
- **环境实测**：`python -m astralpilot.launcher --check` 输出 `Python=3.12.10`、`工作目录=D:\xiix`、`AstralPilot launcher check: PASS`。正常 Windows GUI 生成 `data/reports/gui_status_20261126.png`，尺寸 1360×860；视觉检查确认中文、首页预览和 8 个导航页正常。
- **首次冒烟失败**：`python scripts/run_gui.py --offscreen --mock --smoke` 切换完全部 8 页，但设置 5 步后实际执行 27 步，退出码 1；关键输出为 `history 步数=27`、`任务页状态=失败：子目标未达成：完成实训条目`、`[smoke][FAIL] EngineWorker 失败`。
- **根因**：`Engine.run_task(max_steps=5)` 把 5 传给每个子目标，每个子目标都重新获得 5 步预算；GUI 文案“最多运行步数”实际没有形成任务总上限。
- **修复**：`run_task` 在子目标循环前检查 `state.steps >= max_steps`，向当前子目标传递 `max_steps - state.steps`；`_run_subgoal` 用 `budget_end = state.steps + max_steps` 防止异常重试越过总预算。最后一预算步达成任务仍允许成功。冒烟脚本把“达到 5 步上限”识别为预期停止，其他失败仍返回非零。
- **报错闭环**：修复后 Ruff 报 4 个 `F401`（`field`、`Navigator`、`ActionKind`、`Experience` 未使用）；删除导入后 `All checks passed!`。
- **二次运行**：GUI 冒烟输出 `history 步数=5`、`任务页状态=失败：达到任务步数上限：5`、`仪表盘步骤表行数=5`、`冒烟检查全部通过（5 步任务不要求完成）`，退出码 0。新增跨子目标预算与最后一步成功测试；相关测试 `95 passed in 68.50s`。
- **全量回归**：`662 passed in 120.43s (0:02:00)`。
- **四任务最新实测**：`python scripts/run_e2e.py --task all --repeat 1` 返回 4/4 通过：daily 50 步、main_story 87 步、chest 356 步、farming 365 步；四任务识别准确率均 100.0%（合成环境、模板+OCR、NN 关闭）。chest 出现一次 `GameStuckError` 后自动恢复并成功。报告：`data/reports/e2e_baseline_all_1795624338.json`。
- **覆盖审计报错闭环**：首次使用不存在的 `data/real_frames` 报 `FileNotFoundError: 输入路径不存在: D:\xiix\data\real_frames`；定位现有 manifest 后修正。重复 `--manifest` 只保留最后一组，改为一次传两个路径，最终审计 8 条记录、排除 7 fixture+1 非清单 battle、真实非战斗唯一帧 0、覆盖 0/6、`gate.passed=false`，报告 `data/reports/real_coverage_20261126.json`。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：GUI 正常启动、5 步冒烟和四任务合成闭环通过；稳定（9.5）：662 项回归与最新 4/4 e2e 通过；可复用（9.5）：总预算修复位于共享 Engine，GUI/CLI 同时受益；报错闭环（9.5）：步数、Ruff、审计路径与参数问题均修复并复跑。
- **现存问题**：真实游戏四任务闭环仍未完成；滚轮路径已淘汰，下一入口为“星际和平指南”；真实非战斗语料仍 0/6；`pynvml` 弃用 warning 仍存在但不影响运行。

## 轮次 137：JSONL 人工标注导入 UINet 数据集

- **任务**：只补学习链路的一个缺口：把 GUI/经验库已导出的 JSONL 标注校验、去重并转成 `UiDataset` 可读取的数据集；不训练、不连接游戏、不发送输入。
- **编码**：新增 `astralpilot/learning/jsonl_dataset.py`，入口 `python -m astralpilot.learning.jsonl_dataset`；校验输入/画面 SHA-256、JSON/标签/元数据、图片可解码性，默认排除 `meta.fixture=true`，拒绝同帧标签或来源冲突，按内容哈希去重，临时目录写完再原子发布；`--check` 实际实例化 `UiDataset` 并读取首张张量。新增 `tests/test_jsonl_dataset.py` 12 项测试。
- **首次实测**：`python -m pytest tests/test_jsonl_dataset.py -q` 为 `11 passed`；真实战斗 JSONL 导入退出码 0，`imported=1`、`loadable=true`、张量 `[3,256,448]`、标签 `battle`、`wall_ms=2221.343`。
- **报错闭环**：读取重定向文件 `import_stdout.json` 报 `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xbd in position 1032: invalid start byte`；诊断确认 `sys.stdout.encoding=gbk`，根因是新模块入口未调用项目已有 `ensure_utf8_stdio()`。在 `main()` 入口补调用并新增子进程重定向 UTF-8 回归测试。
- **二次实测**：`12 passed`；重新导入退出码 0，UTF-8 报告 `imported=1`、`wall_ms=2406.428`，中文 `provenance_note` 正常；三份同帧导出合并实测 `records_seen=3/imported=1/duplicates=2`，CSV 与图片各 1 份，`wall_ms=2162.004`。
- **失败路径实测**：故意把 `frame_sha256` 改为全零，CLI 退出码 1，输出 `LabelImportError: ... expected=000... actual=bbf95f...`；`invalid_hash_dataset` 不存在，临时目录为 0，证明失败不发布半成品。
- **回归与静态检查**：`python -m ruff check astralpilot/learning/jsonl_dataset.py tests/test_jsonl_dataset.py` 为 `All checks passed!`；全量 `python -m pytest -o addopts='' -q` 为 `674 passed in 158.87s`。证据目录 `data/reports/iteration137_jsonl_dataset/`。
- **评分（满分 10）**：**9.5**。功能跑通（9.5）：真实 JSONL 导入、去重、`UiDataset` 读取和失败路径均通过；稳定（9.5）：674 项回归通过且原子发布；可复用（9）：独立模块/CLI，可接 GUI 与训练流程；报错闭环（10）：GBK 编码问题已定位、修复并重跑。
- **现存问题**：本轮只导入 1 个真实 battle 唯一帧，真实非战斗仍 0/6；尚未把 JSONL 数据集接入重训命令；`pynvml` FutureWarning 仍存在但不影响结果。下一轮优先把该导入器接入现有训练/迭代入口，再用用户操作游戏产生的真实非战斗标注验证。

## 轮次 138：JSONL 标注接入 train 训练命令

- **任务**：只补一个学习链路缺口：`astralpilot.cli train` 先校验/导入 JSONL，再把导入目录与基础数据集一起传给 UINet 训练器；不操作游戏。
- **编码**：`cli.py::cmd_train` 新增 `--jsonl/--jsonl-out/--allow-jsonl-fixtures`，导入失败返回 1 且不启动训练，参数缺失返回 2；原无 JSONL 命令保持原样。导入报告使用 `flush=True`，避免被子进程输出缓冲挤到后面。新增 `tests/test_cli_train_jsonl.py` 8 项测试。
- **首次实测**：48 张合成基础图 + 1 张真实 battle JSONL，1 轮 CPU 训练退出码 0；合并数据集 49 张（train 39/val 10），产出 `uinet.pt/uinet_best.pt/uinet.onnx/uinet_ood.npz/train_report.json`，训练报告 `seconds=12.5`。
- **报错闭环 1**：stdout 首个 JSON 是训练结果，`jsonl_import` 位置在 524，根因是父进程 print 未刷新；改为 `flush=True` 后重跑，`jsonl_import` 位于 5，训练结果位于 1247。
- **报错闭环 2**：stderr 出现 `<frozen runpy>:128: RuntimeWarning: 'astralpilot.perception.uinet.train' found in sys.modules ... unpredictable behaviour`；根因是 `uinet/__init__.py` 启动即导入 train。改为 `__getattr__` 懒加载并缓存三个导出，重跑后该警告消失。
- **报错闭环 3**：懒加载首次兼容核验输出 `TrainConfig True False`，根因是导入子模块后包属性 `train` 先被设成模块；`__getattr__` 改为一次缓存 `TrainConfig/evaluate/train`，复测输出 `TrainConfig True True`，点号导入仍为 module。
- **二次训练实测**：最终源码重新跑同一命令，退出码 0；导入 1 张、合并 49 张、`seconds=11.3`、5 个模型文件齐全，checkpoint SHA-256 `65a1203b087f50205a46a43fdf12a039c497ad34239fd3cf0b6e251428015870`。
- **失败路径实测**：坏 JSONL 经真实 `train` CLI 返回 1，输出 `LabelImportError: 画面哈希不符`；`invalid_imported=false`、`invalid_models=false`、临时目录 0。
- **回归与静态检查**：Ruff `All checks passed!`；相关测试 97 项通过；全量 `682 passed in 126.97s`。证据目录 `data/reports/iteration138_jsonl_train/`，汇总 `round138_summary.json`。
- **评分（满分 10）**：**9.1**。功能跑通（9）：JSONL→合并数据集→CPU 训练→5 个模型文件真实完成；稳定（9.5）：682 项回归通过且坏输入不启动训练；可复用（9）：旧 train 命令不变，新参数可接 GUI/经验库导出；报错闭环（9.5）：输出顺序、runpy 警告、懒加载兼容问题均修复并复跑。
- **现存问题**：这是 48+1 张、1 轮的集成冒烟，`val_acc=0.0`，不能据此评价模型质量；真实非战斗仍 0/6；`pynvml` FutureWarning 仍存在；JSONL 尚未接入 `iterate` 门禁。下一轮优先导入/标注真实非战斗帧，把覆盖从 0/6 推到至少 1/6。

## 轮次 139：既有 capture-only 真实帧导入并覆盖 world 语料

- **任务**：只补一个学习数据缺口：把项目此前 `capture_only=true` 的真实 1920×1080 大世界帧导入语料 manifest、JSONL 人工标注和 UINet 数据集；不连接游戏、不发送输入。
- **编码**：新增 `scripts/import_project_capture_frame.py`，要求来源报告 `capture_only=true/capture_ok=true/click_requested=false/click_attempted=false`，校验 `output/before.png` 路径、尺寸和严格 16:9；保存 `window_capture` manifest，生成含来源图/报告 SHA-256 的 human JSONL，再调用第 137 轮导入器发布数据集。新增 `tests/test_import_project_capture_frame.py` 4 项测试。
- **首次实测**：真实 `world` 帧导入退出码 0，`imported=1`、`UiDataset.loadable=true`、源图/语料/数据集 SHA-256 均为 `7ebb43b553bd5081f12caa2201031fa6acc257dd9503b09abe8c9a2a3186ac29`。
- **报错闭环**：首轮测试 `...F`，`test_non_16_9_capture_is_rejected_without_dataset` 报 `Failed: DID NOT RAISE ValueError`；根因是测试误用 1280×720，且导入器原先允许 0.1% 宽高比误差而覆盖审计要求 `1e-6`。测试改为 1365×768，导入器新增 `abs(width/height-16/9)>1e-6` 严格校验。
- **二次实测**：`4 passed`；最终源码重新发布 `corpus_final/dataset_final`，退出码 0，`wall_ms=2118.963`，数据集张量 `[3,256,448]`、标签 `world`。
- **覆盖审计**：合并旧 fixture manifest 与最终 world manifest，`records_seen=9`、`valid_real_records=1`、`real_non_battle_unique_frames=1`、`targets_covered=1`、`targets_missing=5`、`errors=0`；`world.covered=true`，总门禁仍 `passed=false`，CLI 退出码 1 符合预期。
- **感知回放**：对同一真实帧运行只读感知，`screen_id=world/primary=world/known=true/confidence=0.9677`；报告明确 `capture_source=fixture/real_game_connected=false`，因为这是既有帧回放，不是新实时窗口连接；`input_controller_created=false/keyboard_mouse_input_sent=false`。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `686 passed in 164.63s`。证据目录 `data/reports/iteration139_real_world_sample/`，汇总 `round139_summary.json`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实帧→manifest→JSONL→数据集→覆盖审计全部完成；稳定（9.5）：686 项回归通过，点击/路径/尺寸失败均拒绝发布；可复用（9）：专用 CLI 可导入后续 capture-only 帧；报错闭环（9）：宽高比测试与容差不一致已修复并复跑。
- **现存问题**：真实非战斗覆盖仅 1/6，仍缺 login/main_menu/map/daily_training/mail；只有 1 张 world 帧，不能证明跨场景泛化；`pynvml` FutureWarning 仍存在。下一轮优先再导入一张不同场景的真实 map 或 login 帧，把覆盖推进到 2/6。

## 轮次 140：已验证真实地图截图归一化导入并覆盖 map 语料

- **任务**：只补一个学习数据缺口：把第 112 轮 computer-use 报告中已有 SHA-256 的真实地图截图归一化到 1920×1080，导入语料/JSONL/UINet 数据集，将真实非战斗覆盖从 1/6 推到 2/6；不连接游戏、不发送输入。
- **编码**：新增 `scripts/import_verified_real_screenshot.py`，要求 `real_game_connected=true`，按 `screenshot-index` 校验路径、SHA-256、字节数和尺寸；1365×768 使用 Lanczos4 缩放为 1920×1080，JSONL 保留原始哈希、报告哈希和 transform；发布为 `offline_image` manifest 与训练数据集。新增 `tests/test_import_verified_real_screenshot.py` 4 项测试。
- **首次实测**：真实地图导入退出码 0，`transform.type=resize/from=[1365,768]/to=[1920,1080]`，`imported=1`、`UiDataset.loadable=true`、`wall_ms=2050.588`。
- **报错闭环**：Ruff 首次报 `F401 numpy imported but unused`；根因是缩放只用 `cv2.resize`，删除 `import numpy as np` 后 `All checks passed!`，4 项测试通过。
- **二次实测**：最终源码重新发布 `corpus_final/dataset_final`，退出码 0，`wall_ms=2121.55`；归一化图 SHA-256 `2f8dfec4ca0bd3736f008a3a02783d11ed03de5254cc4e8e947cbd0ddd61cebf`，数据集张量 `[3,256,448]`、标签 `map`。
- **覆盖审计**：合并 world/map/旧 fixture manifest，`records_seen=10`、`valid_real_records=2`、`real_non_battle_unique_frames=2`、`targets_covered=2`、`targets_missing=4`、`errors=0`；覆盖标签 `world/map`，总门禁仍 `passed=false`，CLI 退出码 1 符合预期。
- **感知回放**：归一化地图帧 `screen_id=map/primary=map/known=true/confidence=1.0`；四任务 DRY-RUN 均为关闭地图 `Esc`，`input_sent=false`。报告明确 `capture_source=fixture/real_game_connected=false`，表示既有帧回放而非新实时连接。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `690 passed in 127.30s`。证据目录 `data/reports/iteration140_real_map_sample/`，汇总 `round140_summary.json`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：来源校验→归一化→manifest/JSONL/数据集→2/6 覆盖完成；稳定（9.5）：690 项回归通过，哈希/连接状态失败均拒绝；可复用（9）：可处理后续 computer-use 真实截图；报错闭环（9）：未用导入已删除并复跑。
- **现存问题**：真实非战斗覆盖仅 2/6，仍缺 login/main_menu/daily_training/mail；map 只有 1 张归一化帧，不能证明跨地图泛化；`pynvml` FutureWarning 仍存在。下一轮优先导入一张真实 login 或 main_menu 帧，目标 3/6。

## 轮次 141：有界只读目标捕获与 main_menu 误标拒绝

- **任务**：寻找真实 `login/main_menu` 样本；归档目标帧均为 fixture，当前实时画面起初为背包光锥。改为实现有界只读目标捕获器，由用户操作游戏，助手只截图和识别。
- **编码**：新增 `scripts/capture_real_target.py`，按 `max_attempts/interval_seconds` 捕获完整帧，运行模板/OCR/UINet 融合；只有 `screen_id==label && known==true && confidence>=perception.fusion.unknown_threshold` 才写入 `window_capture` manifest。相同帧连续出现提前停止，失败保留 JSON 报告。新增 `tests/test_capture_real_target.py` 8 项测试。
- **首次真实误判**：捕获器把“背包·光锥”判为 `main_menu`，报告 `known=false/confidence=0.3645` 却仍发布语料；视觉检查确认不是主菜单。误标目录移入 `rejected_misclassified/` 并保留拒绝报告，不计入真实覆盖。
- **报错闭环 1**：Ruff 报 `F401 traceback imported but unused` 和测试 `F401 cv2 imported but unused`；删除未用导入后 `All checks passed!`。
- **报错闭环 2**：静止帧测试报 `Expected 'mock' to not have been called. Called 1 times: call(0)`；根因是零间隔仍调用 `sleep(0)`，改为仅在 `interval_seconds>0` 时休眠，8 项测试通过。
- **报错闭环 3**：真实误标根因是只检查 `screen_id`；新增 `known` 与置信度门禁。4 次复测标签为 main_menu/dialog/main_menu/battle，全部 `known=false`，`captured=false/stop_reason=attempt_limit/corpus_exists=false`。
- **最终确认**：再跑 6 次只读捕获，标签为 phone_menu/battle/main_menu/battle/battle/battle，全部 `known=false`，最高置信度 0.5330 仍未达到 0.45 且已知态不通过；未发布语料。
- **覆盖审计**：排除误标样本后重新审计，`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`；覆盖仍为 world/map，总门禁 `passed=false`，CLI 退出码 1 符合预期。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `698 passed in 128.38s`。证据目录 `data/reports/iteration141_real_main_menu_sample/`，汇总 `round141_summary.json`。
- **评分（满分 10）**：**8.9**。功能跑通（9）：有界捕获、感知、门禁、失败报告和拒绝证据均完成；稳定（9.5）：698 项回归通过，零间隔/静止帧/上限/感知失败均覆盖；可复用（9）：可用于 login/main_menu/daily_training/mail；报错闭环（9.5）：误标、lint、休眠预期均修复并复跑，但本轮未增加真实样本。
- **现存问题**：真实非战斗覆盖仍 2/6；当前感知器对真实背包/战斗/菜单场景 `known=false`，目标捕获需用户停在目标界面且识别门禁通过；`pynvml` FutureWarning 仍存在。下一轮优先提升真实菜单场景的模板/OCR证据，或导入用户确认的 main_menu 帧。

## 轮次 142：目标捕获增加 OCR 语义关键词门禁

- **任务**：在 `known+置信度` 门禁之外增加 OCR 语义验证，避免“背包·光锥”等页面因 `screen_id=main_menu` 被误收录。
- **编码**：`capture_real_target.py` 新增 `TARGET_KEYWORD_GROUPS` 与 `_semantic_match()`；`main_menu` 接受“开始探索/副本挑战/进行中：/手机+地图”等语义组，`login/daily_training/mail` 各有独立规则；支持 `--keyword` 自定义。每次尝试记录 `ocr_texts/semantic_match/matched_keywords`，只有三项门禁全部通过才发布 manifest。测试扩展到 10 项。
- **OCR 证据**：真实背包帧 50 条 OCR，`semantic_match=false`；真实 map/world 同样不匹配；mock main_menu 命中“开始探索/副本挑战/进行中：/手机+地图”，mock login 命中“开始游戏”。证据：`data/reports/iteration142_target_semantics/semantic_report.json`。
- **真实复测**：4 次捕获标签为 battle/phone_menu/dialog/dialog，全部 `known=false`，置信度 0.4909/0.3689/0.4089/0.5269，全部 `semantic_match=false`；`captured=false/stop_reason=attempt_limit/corpus_exists=false`。
- **覆盖审计**：重新审计 world/map/旧 fixture，`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`；覆盖仍为 world/map，总门禁 `passed=false`，CLI 退出码 1 符合预期。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `700 passed in 126.53s`。证据目录 `data/reports/iteration142_target_semantics/`，汇总 `round142_summary.json`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：语义组、自定义关键词、真实负例和 mock 正例均验证；稳定（9.5）：700 项回归通过，高置信度但无语义也拒绝；可复用（9）：四类目标规则集中管理；报错闭环（9）：终端中文乱码通过 UTF-8 文件复核，未影响代码或结果。
- **现存问题**：真实非战斗覆盖仍 2/6；真实 main_menu 尚未出现且当前识别器 `known=false`；关键词规则需随真实界面变体补充；`pynvml` FutureWarning 仍存在。下一轮优先导入用户确认的 main_menu 帧，或转向 daily_training/mail 的真实页面证据。

## 轮次 143：多目标只读捕获与 daily_training/mail 等待

- **任务**：当前真实画面仍是背包光锥，不能作为目标样本；停止重复 main_menu 路径，将有界只读捕获扩展为同时等待 `daily_training/mail`。
- **编码**：`capture_real_target.py::capture_target` 接受 `str | Sequence[str]`，新增 `_normalize_labels()`；CLI `--label` 支持多个值。每次尝试按实际 `screen_id` 选择对应关键词规则，记录 `target_labels/semantic_matches/matched_target`，只有任一目标通过 known+置信度+语义门禁才发布对应标签 manifest。新增多目标命中、关键词不串用、标签规范化测试，总计 13 项。
- **当前帧实测**：只读捕获 1920×1080，视觉检查为“背包·光锥”，未导入任何目标语料。
- **真实多目标复测**：6 次采样标签为 phone_menu/dialog/phone_menu/battle/battle/main_menu，全部 `known=false`；置信度 0.3882/0.3813/0.3901/0.5440/0.4860/0.3694；`daily_training/mail` 语义匹配全部 false，`captured=false/stop_reason=attempt_limit/corpus_exists=false`。
- **覆盖审计**：重新审计 world/map/旧 fixture，`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`；覆盖仍为 world/map，总门禁 `passed=false`，CLI 退出码 1 符合预期。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `703 passed in 125.18s`。证据目录 `data/reports/iteration143_real_target_sample/`，汇总 `round143_summary.json`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：多目标规范化、第二目标命中、语义隔离和真实等待均验证；稳定（9.5）：703 项回归通过；可复用（9）：一次等待多个缺失目标，减少重复会话；报错闭环（9）：无阻断性报错，真实目标未出现被如实记录。
- **现存问题**：真实非战斗覆盖仍 2/6；用户尚未切到 daily_training/mail，当前实时感知对真实光锥/菜单场景仍 `known=false`；`pynvml` FutureWarning 仍存在。下一轮继续多目标只读等待，或导入用户确认的目标帧。

## 轮次 144：完整 OCR 语义组融合与叠加层子串误判修复

- **任务**：解决真实 `phone_menu` 因 NN 拒识、模板弱而始终 `known=false` 的问题；只增加数据驱动的完整 OCR 语义组，不训练新模型。
- **编码**：`ScreenNode` 新增 `ocr_semantic_groups` 并支持 YAML 解析/序列化；`phone_menu` 配置“指南+导航+任务 / 短信+跃迁+角色 / 商店+好友+委托”三组。`StateEstimator` 仅在整组完整 OCR 文本且每条分数≥0.90 时授予 `ocr_semantic=true`，允许覆盖 NN 的 `known=false`；诊断输出增加 `ocr_semantic`。新增 9 项语义融合测试（含 YAML 往返）。
- **真实帧实测**：`phone_menu` 从 `unknown/known=false/confidence=0.8537` 变为 `phone_menu/known=true/confidence=0.892/ocr_semantic=true`；背包光锥仍 `main_menu/known=false/confidence=0.3645/ocr_semantic=false`；real map/world 保持 `known=true`。
- **报错闭环 1**：首批 4 个负例测试失败，旧融合逻辑在 NN `known=false` 但 top1=0.74 时仍返回 `known=True`；先把拒识条件扩到 template<0.85，随后 NN e2e 出现步数回归 50/87/356/365→85/105/356/370，恢复原阈值，仅让完整 OCR 语义组覆盖拒识。
- **报错闭环 2**：NN e2e daily 仍偶发 `screen_accuracy=0.98`，第 49 步 `daily_training→interact_prompt`。失败经验记录显示 `ocr_semantic=false`、`ocr=0.8335`、`nn=0.993`；根因是叠加层使用子串匹配，实训文案“开启1个宝箱/采集1份材料”命中“开启宝箱/采集”。叠加层 OCR 改为完整归一化文本匹配，并增加正反测试。
- **二次实测**：聚焦测试 `16 passed`；NN 四任务 `4/4`，steps=50/87/356/365，四任务 screen_accuracy=100%；基线四任务同为 `4/4`、steps=50/87/356/365、screen_accuracy=100%。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `712 passed in 128.23s`。证据：`data/reports/iteration144_ocr_fusion_summary.json`、`data/reports/e2e_nn_all_nn_all_exact_ocr_1795637741.json`、`data/reports/e2e_baseline_all_baseline_exact_ocr_1795638163.json`。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实 phone_menu 可信识别且背包安全拒绝；稳定（9.5）：712 项回归、基线/NN 双 4/4；可复用（9）：YAML 数据驱动，可扩展其他菜单；报错闭环（9.5）：拒识阈值回归与 OCR 子串串扰均定位、修复并复测。
- **现存问题**：真实非战斗覆盖仍 2/6；phone_menu 不属于六目标清单，不能据此增加覆盖；真实 main_menu/login/daily_training/mail 仍缺；`pynvml` FutureWarning 仍存在。下一轮优先采集/导入真实 mail 或 daily_training 帧。

## 轮次 145：目标捕获报告到训练集的受控导入

- **任务**：补齐 `capture_real_target.py` 成功报告到 manifest、human JSONL、UINet 数据集的最后一段链路；只导入有完整只读证据的目标帧。
- **编码**：新增 `scripts/import_target_capture_report.py`。发布前校验 `schema_version/mode/captured/stop_reason`、无输入行为、真实窗口标题、目标标签、capture 路径必须位于报告 `corpus/`、SHA-256、manifest 唯一记录、标签/来源一致、严格 16:9，以及至少一个 `screen_id=label + known=true + confidence>=阈值 + semantic_match=true + matched_keywords` 的 attempt。通过后复制到统一语料、写 human JSONL 并调用 `import_labels_jsonl(..., check_dataset=True)`。
- **测试**：新增 9 项，覆盖成功发布、未捕获拒绝、输入行为拒绝、标签不匹配、哈希篡改、manifest 标签篡改、语义证据缺失、非严格 16:9、CLI 退出码 1。
- **真实只读复测**：当前游戏两帧均识别为 `battle/known=false`，置信度 0.5371/0.4927，`daily_training/mail` 语义均不命中，`captured=false/stop_reason=attempt_limit`；未发送输入。
- **导入负例**：同一真实报告进入导入器后抛出 `ValueError: 目标捕获报告未记录 captured=true`，CLI 退出码 1；`rejected_corpus/rejected_mail.jsonl/rejected_dataset` 均未生成。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，覆盖保持 2/6。
- **回归与静态检查**：聚焦 `9 passed in 3.68s`；Ruff `All checks passed!`；全量 `721 passed in 128.45s`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：成功路径发布三份产物，真实失败报告安全拒绝；稳定（9.5）：721 项回归通过；可复用（9）：四类目标共用同一报告契约；报错闭环（9）：测试正则与未用导入已修复并复跑。
- **现存问题**：当前真实画面是光锥详情，不是 mail/daily_training；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先让用户切到目标页后直接执行“捕获→导入”，或继续补目标界面的完整 OCR 语义组。

## 轮次 146：mail 完整 OCR 语义组

- **任务**：让真实 `mail` 在模板弱且 NN 拒识时，仍可由完整 OCR 语义组确认；不训练新模型。
- **编码**：`assets/screens/screens.yaml` 的 `mail` 新增五组完整语义：`邮件+一键领取`、`邮件+全部领取`、`邮件+已领取`、`邮件+帕姆`、`邮件+系统`。继续复用第 144 轮融合逻辑，未修改算法。
- **测试**：新增 `tests/test_mail_semantic_fusion.py`，11 项覆盖五组正例、部分组、低分、子串、手机菜单邮件图标负例、派遣一键领取负例、YAML 往返。
- **mock 实测**：六帧离线诊断前后均为 6/6、unknown=0；mail 候选分由 3.1068 提升到 3.2482，置信度保持 0.96，OCR 命中 `邮件/帕姆/帕姆/返回/补偿发放通知`。
- **NN e2e**：daily `PASS`，50 步，目标达成 4/4，识别准确率 100.0%，未知率 0.0%，与第 144 轮基线一致。
- **真实负例**：两帧分别为光锥详情和背包，均 `screen_id=battle/known=false`，置信度 0.4848/0.4730，`mail semantic=false`，未发布语料、未发送输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **回归与静态检查**：聚焦 `11 passed in 0.92s`；Ruff `All checks passed!`；全量 `732 passed in 126.64s`。
- **评分（满分 10）**：**9.1**。功能跑通（9.5）：五组语义正例和 NN 拒识覆盖通过；稳定（9.5）：732 项回归、六帧诊断、NN daily 均通过；可复用（9）：继续使用 YAML 数据驱动；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：没有真实 mail 正例，尚不能证明真实页面 OCR 文本与配置完全一致；覆盖仍 2/6；当前真实画面不是 mail；`pynvml` FutureWarning 仍存在。下一轮优先采集真实 mail 正例，或为 daily_training 补同类语义组。

## 轮次 147：daily_training 完整 OCR 语义组

- **任务**：让真实 `daily_training` 在模板弱且 NN 拒识时，可由完整 OCR 语义组确认；不训练新模型。
- **编码**：`assets/screens/screens.yaml` 的 `daily_training` 新增五组语义：`每日实训+活跃度`、`每日实训+领取奖励`、`每日实训+前往`、`星际和平指南+每日实训`、`星际和平指南+活跃度`。
- **OCR 实测**：mock daily 完整 OCR 包含 `每日实训=0.99959`、`活跃度=0.99928`、`领取奖励=0.99620`、多个 `前往=0.99984~0.99987`；首次导出因 Windows stdout GBK 出现乱码，调用 `ensure_utf8_stdio()` 后重新导出为合法 UTF-8 JSON。
- **受控对照**：使用同一份真实 mock OCR、清空模板并强制 NN `known=false`；无语义组时 `unknown/known=false/confidence=0.851`，有语义组时 `daily_training/known=true/confidence=0.738/ocr_semantic=true`。
- **测试**：新增 `tests/test_daily_training_semantic_fusion.py`，11 项覆盖五组正例、部分组、低分、子串、手机菜单入口、交互任务文案和 YAML 往返。
- **mock 诊断**：六帧仍 6/6、unknown=0；daily 候选分 3.5892→3.5893，说明强模板场景本就已识别，新增语义组主要覆盖 NN 拒识路径。
- **NN e2e**：daily `PASS`，50 步，目标达成 4/4，识别准确率 100.0%，未知率 0.0%。
- **真实负例**：两帧分别为 `phone_menu/known=false/confidence=0.3867` 和 `battle/known=false/confidence=0.5474`，daily 语义均不命中，未发布语料、未发送输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **回归与静态检查**：聚焦 `11 passed in 2.11s`；Ruff `All checks passed!`；全量 `743 passed in 130.68s`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：受控 NN 拒识对照由 unknown 转为 daily_training；稳定（9.5）：743 项回归、六帧诊断、NN daily 均通过；可复用（9）：继续使用 YAML 数据驱动；报错闭环（9）：OCR 导出编码错误已定位并复跑。
- **现存问题**：没有真实 daily_training 正例，尚不能验证真实页面 OCR 文本；覆盖仍 2/6；真实四任务闭环未完成；`pynvml` FutureWarning 仍存在。下一轮优先采集真实 mail/daily_training 正例，或为 login/main_menu 补同类语义组。

## 轮次 148：main_menu 完整 OCR 语义组

- **任务**：让真实 `main_menu` 在模板弱且 NN 拒识时，可由完整 OCR 语义组确认；不训练新模型。
- **编码**：`assets/screens/screens.yaml` 的 `main_menu` 新增四组语义：`开始探索+副本挑战`、`开始探索+手机+地图`、`星穹铁道+开始探索`、`主线已全部完成+开始探索`。
- **OCR 实测**：mock main_menu 完整 OCR 包含 `开始探索=0.99965`、`副本挑战=0.99912`、`手机=0.99995`、`地图=0.99995`、`星穹铁道=0.99466`、`进行中：第1章=0.99967`。
- **受控对照**：同一份真实 mock OCR、清空模板并强制 NN `known=false`；无语义组时 `unknown/known=false/confidence=0.874`，有语义组时 `main_menu/known=true/confidence=0.738/ocr_semantic=true`。
- **测试**：新增 `tests/test_main_menu_semantic_fusion.py`，10 项覆盖四组正例、部分组、低分、子串、world 手机地图负例、login 标题负例和 YAML 往返。
- **mock 诊断**：六帧仍 6/6、unknown=0；main_menu 候选分 3.1015→3.1016，说明强模板场景本就已识别，新增语义组主要覆盖 NN 拒识路径。
- **NN e2e**：daily `PASS`，50 步，目标达成 4/4，识别准确率 100.0%，未知率 0.0%。
- **真实负例**：两帧均 `battle/known=false`，置信度 0.4759/0.4830，main_menu 语义均不命中，未发布语料、未发送输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **回归与静态检查**：聚焦 `10 passed in 2.29s`；Ruff `All checks passed!`；全量 `753 passed in 129.65s`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：受控 NN 拒识对照由 unknown 转为 main_menu；稳定（9.5）：753 项回归、六帧诊断、NN daily 均通过；可复用（9）：继续使用 YAML 数据驱动；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：没有真实 main_menu 正例，尚不能验证真实页面 OCR 文本；覆盖仍 2/6；真实四任务闭环未完成；`pynvml` FutureWarning 仍存在。下一轮优先采集真实 mail/daily_training/main_menu 正例，或为 login 补同类语义组。

## 轮次 149：login 完整 OCR 语义组与 required-anchor 语义旁路

- **任务**：让真实 `login` 在模板弱且 NN 拒识时，可由完整 OCR 语义组确认；不训练新模型。
- **编码**：`assets/screens/screens.yaml` 的 `login` 新增三组语义：`星穹铁道+开始游戏`、`星穹铁道+登录`、`开始游戏+登录`。`StateEstimator` 将 required-anchor 否决延后到 OCR 语义组判定之后：完整语义组可满足强证据门禁，普通关键词仍不能绕过。
- **OCR 实测**：mock login 完整 OCR 包含 `开始游戏=0.99911`、`星穹铁道=0.99090`、`v3.7.0-mock=0.99801`、`HONKAI : STAR RAIL — MOCK=0.93776`。
- **受控对照**：同一份真实 mock OCR、清空模板并强制 NN `known=false`；无语义组时 `unknown/known=false/confidence=0.897`，有语义组时 `login/known=true/confidence=0.892/ocr_semantic=true`。
- **报错闭环**：首批 login 正例 3 项失败，`est.explain('login')` 显示 `veto=true/evidence=['veto:必需锚点缺失']`；根因是 `required_anchors=['mock/login/title']` 在 OCR 语义组执行前直接 `continue`。将否决移动到语义组之后，并新增“无完整语义组时仍 veto”的安全回归。旧 main_menu 负例随后因 login 正确识别而失败，更新为 `screen_id=login/known=true/main_menu not in labels`。
- **测试**：`tests/test_login_semantic_fusion.py` 9 项通过；五组语义相关测试合计 `50 passed in 4.56s`。
- **mock 诊断**：六帧仍 6/6、unknown=0；login 候选分 2.2558→2.3975，置信度保持 1.00。
- **NN e2e**：daily `PASS`，50 步，目标达成 4/4，识别准确率 100.0%，未知率 0.0%。
- **真实负例**：两帧均 `battle/known=false`，置信度 0.4854/0.4816，login 语义均不命中，未发布语料、未发送输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **回归与静态检查**：聚焦 `9 passed in 0.71s`；Ruff `All checks passed!`；全量 `762 passed in 128.44s`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：受控 NN 拒识对照由 unknown 转为 login；稳定（9.5）：762 项回归、六帧诊断、NN daily 均通过；可复用（9）：完整语义组可作为 required-anchor 的等价强证据；报错闭环（10）：锚点否决顺序与旧负例断言均已定位、修复并复跑。
- **现存问题**：没有真实 login 正例，尚不能验证真实登录页 OCR 文本；覆盖仍 2/6；真实四任务闭环未完成；`pynvml` FutureWarning 仍存在。下一轮优先采集真实 mail/daily_training/main_menu/login 正例，或实现 GUI 目标采集入口。

## 轮次 150：GUI 单目标只读采集与训练集导入

- **任务**：把已有 CLI 目标捕获/导入链路做成最小可视 GUI 页面，用户自行切换游戏界面，助手只截图识别与发布训练样本。
- **编码**：新增 `astralpilot/gui/pages/target_capture.py` 和 `TargetCaptureWorker/TargetImportWorker`。页面支持 login/main_menu/daily_training/mail、尝试次数、间隔、后台截图、采集目录、最近帧预览、known/confidence/semantic 结果和独立导入按钮；导入固定发布到 `data/real_frames`、`data/real_<label>.jsonl`、`data/dataset_real_<label>`，非空数据集拒绝覆盖。
- **主窗口**：新增第九个页签“目标采集”，索引 8，保留原 0–7 索引；`closeEvent` 增加两个 worker 等待，`run_gui.py` 冒烟循环改为 9 页。
- **GUI 测试**：新增 `tests/test_gui_target_capture.py`，10 项覆盖目标列表、参数传递、忙碌状态、采集成功/未命中/异常、预览、导入路径、导入成功/失败、非空数据集保护和目标切换重置。
- **可见实测**：`scripts/verify_gui_target_capture.py` 使用 mock 结果渲染页面，主窗口截图 1360×860 显示中文安全说明、采集参数、邮件预览、采集结果和发布路径；报告 `capture_state=是/screen_id=mail/semantic=True/imported=true`，未创建输入控制器、未发送键鼠输入。
- **GUI 冒烟**：九页切换全部完成，索引 8 为 `targetCapturePage`；mock 5 步任务正常停在预算上限，仪表盘收到 5 行。
- **报错闭环 1**：首次 GUI 测试 4 项失败，qfluentwidgets `ComboBox.addItem(text, label)` 把第二参数解释为 icon，导致 `itemData=None`；改为 `addItem(text)` 后显式 `setItemData(index,label)`。worker 启动前刷新控件导致忙碌态未生效，改为 `start()` 后刷新。安全说明断言读取了副标题而非主标题，改为 `safety_title`。
- **报错闭环 2**：首次截图验证命令因 shell 重定向目录不存在退出 1；先创建 `data/reports/iteration150_gui_target_capture/` 后原样复跑通过。
- **回归与静态检查**：聚焦 `10 passed in 2.80s`；Ruff `All checks passed!`；全量 `772 passed in 132.94s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：采集→结果→导入 GUI 状态链可见；稳定（9.5）：10 项 GUI 测试、九页冒烟、772 项回归通过；可复用（9）：四目标共用页面和 worker；报错闭环（9.5）：ComboBox API、忙碌态、断言目标和重定向目录均已修复复测。
- **现存问题**：GUI 验证使用 mock 结果，尚未用真实目标正例走完整页面链路；采集 worker 无中途取消；导入发布非事务，失败可能留下 corpus/JSONL；真实覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先用真实 mail/daily_training 正例验证 GUI 全链路，或补采集取消与导入回滚。

## 轮次 151：有界只读目标采集取消

- **任务**：给目标采集增加可中途取消的安全控制，避免用户关闭页面或改变主意后仍继续尝试。
- **编码**：`capture_target()` 新增可选 `stop_event`，在每次尝试前检查，并在等待间隔使用 `Event.wait()` 实现可中断等待；取消报告写入 `cancelled=true/stop_reason=cancelled`，不发布 corpus。`TargetCaptureWorker` 暴露 `request_stop()`；GUI 新增“停止采集”按钮，仅在采集期间启用；主窗口关闭时先请求停止再等待 worker。
- **测试**：新增预取消、等待中取消、GUI 停止按钮、取消结果不启用导入等 4 项；`tests/test_capture_real_target.py + tests/test_gui_target_capture.py` 合计 `27 passed in 3.33s`。
- **真实取消实测**：使用真实游戏窗口和 GUI 同一个 `TargetCaptureWorker`，8 秒后请求停止；`attempt_count=1/max_attempts=5/cancelled=true/stop_reason=cancelled/corpus_exists=false/wall_seconds=8.149`，未创建输入控制器、未发送键鼠输入。
- **GUI 回归**：目标页截图刷新，九页 offscreen 冒烟通过，索引 8 仍为 `targetCapturePage`。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `776 passed in 130.86s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实窗口中途取消按预期停止；稳定（9.5）：27 项聚焦、九页冒烟、776 项回归通过；可复用（9）：CLI 与 GUI 共用 stop_event 契约；报错闭环（9.5）：本轮无未解决运行错误。
- **现存问题**：取消只作用于尝试边界，单次 OCR/感知耗时不能被强制中断；导入发布仍非事务；真实覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先实现导入失败回滚，或用真实目标正例验证 GUI 全链路。

## 轮次 152：目标报告导入事务回滚

- **任务**：消除目标报告导入跨 corpus、JSONL、dataset、out report 的部分发布风险。
- **编码**：`import_target_capture_report.py` 在写入前检查数据集必须不存在或为空；发布前快照 manifest、JSONL、out report 与目录存在状态。`save_capture`、JSONL、数据集或报告任一步失败都会回滚：恢复 manifest 原字节、仅删除 `capture.written=true` 的新图、恢复 JSONL/out report、删除新数据集或恢复原有空目录。回滚自身失败会通过异常 note 保留完整错误。
- **测试**：新增 6 项：非空数据集提前拒绝、数据集失败恢复已有 corpus/JSONL/报告、失败删除新路径、out report 失败回滚数据集、重复 capture 保留、空数据集目录恢复；连同原 9 项共 `15 passed in 4.55s`。
- **报错闭环**：首次全量回归命令因 shell 重定向目录 `data/reports/iteration152_import_rollback/` 不存在退出 1；先创建目录后原样复跑通过。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `782 passed in 131.37s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：六条失败路径均按预期恢复；稳定（9.5）：15 项聚焦、782 项回归通过；可复用（9）：快照/回滚逻辑集中于导入器；报错闭环（9.5）：测试夹具哈希冲突预先修正，重定向目录错误已复跑。
- **现存问题**：回滚依赖本地文件系统可写；进程硬终止或断电仍可能留下部分状态；真实覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先用真实目标正例验证 GUI 全链路，或增加导入预检报告。

## 轮次 153：目标导入只读预检

- **任务**：在发布前提供纯只读预检，提前暴露非空数据集、路径冲突、重复 capture 和标签冲突。
- **编码**：新增 `preflight_target_import()`，复用 `_load_target_report/_validate_capture`，检查 corpus/manifest、dataset、JSONL、out report 路径类型与父目录，检测同哈希 capture 是否可复用；返回 `passed/errors/corpus.duplicate_capture/would_write_capture/dataset.ready`。CLI 新增 `--preflight-only`，只打印 JSON 并按 `passed` 返回 0/1。
- **测试**：新增 7 项：通过且无发布、非空数据集拒绝、同标签重复 capture、异标签重复 capture、未捕获报告、发布路径冲突、CLI 只读退出码；连同回滚/原测试共 `22 passed in 4.85s`。
- **真实帧核验**：单帧只读捕获当前画面为 `phone_menu/known=true/confidence=0.4497`，四目标语义均未命中，`captured=false`，未发布语料。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `789 passed in 154.11s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：预检覆盖通过、拒绝、重复与冲突路径；稳定（9.5）：22 项聚焦、789 项回归通过；可复用（9）：CLI 与后续 GUI 可共用；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：预检尚未接入 GUI；真实目标正例仍缺失；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先把预检结果接入 GUI 导入按钮，或继续等待真实目标正例。

## 轮次 154：GUI 导入前只读预检门禁

- **任务**：把第 153 轮只读预检接入目标采集页，避免用户在未校验路径/数据集/重复 capture 时直接导入。
- **编码**：新增 `TargetImportPreflightWorker`；页面新增“只读预检”按钮、`preflight_result/preflight_label` 和忙碌态。采集成功后只启用预检；`preflight.passed=true` 后才启用导入。预检失败或异常保留采集报告、显示错误并允许重试；目标切换/重新采集会清空预检状态。主窗口关闭等待预检 worker。
- **测试**：`tests/test_gui_target_capture.py` 扩展到 17 项，新增预检参数传递、忙碌态、通过后启用导入、失败/异常保持禁用、未预检禁止导入、非空数据集预检阻断、目标切换重置。
- **可见实测**：`verify_gui_target_capture.py` 模拟“采集成功→预检通过→导入完成”，截图显示“只读预检 / 校验并导入训练集”和“预检：通过｜将写入新 capture｜未写发布物”；未连接真实游戏、未发送输入。
- **GUI 冒烟**：九页切换通过，索引 8 仍为 `targetCapturePage`，mock 5 步预算停止正常。
- **回归与静态检查**：聚焦 `17 passed in 5.98s`；Ruff `All checks passed!`；全量 `794 passed in 143.07s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：GUI 预检门禁与结果展示完整；稳定（9.5）：17 项 GUI 测试、九页冒烟、794 项回归通过；可复用（9）：CLI/GUI 共用同一预检函数；报错闭环（9）：一次编辑重复匹配已拆分处理，运行时测试一次通过。
- **现存问题**：GUI 验证仍使用 mock 结果；真实目标正例缺失；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先用真实目标正例跑 GUI 全链路，或增加预检报告保存/复制。

## 轮次 155：目标采集 NN/OOD 证据传播与展示

- **任务**：让目标采集报告和 GUI 同时保留 NN 证据，便于判断融合结果是否与神经网络一致。
- **编码**：`capture_real_target.py` 的 attempt 新增 `reason/sources/candidates/nn/model/timing`；GUI 增加 NN known、OOD、model 三行和 NN Top labels/融合来源详情。格式化兼容数值、布尔和列表字段，缺失 NN 时显示 `—`。
- **测试**：脚本测试断言 `nn.known/ood_score/sources.nn/model.ready` 写入报告；GUI 测试断言 `True/0.1200/test:model/mail=0.930/nn=0.800`，并覆盖缺失 NN 安全回退；相关聚焦 `32 passed in 5.21s`。
- **真实证据**：单帧只读捕获报告含 `screen_id=main_menu/known=false/confidence=0.3809/reason=nn:0.444`，`nn.known=false/model_version=torch:uinet/ood_score=0.9221/timing.nn=502.56ms`；未捕获目标、未发送输入。
- **可见实测**：目标页截图显示 NN已知=True、OOD=0.1200、模型=test:model、NN Top 与融合来源；报告 `input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **GUI 冒烟**：九页切换通过，mock 5 步预算停止正常。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `794 passed in 131.62s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：真实报告与 GUI 均显示 NN 证据；稳定（9.5）：32 项聚焦、九页冒烟、794 项回归通过；可复用（9）：任意目标共用证据结构；报错闭环（9）：提前兼容 sources 非数值字段，运行时测试一次通过。
- **现存问题**：真实目标正例仍缺失；覆盖仍 2/6；真实四任务闭环未完成；`pynvml` FutureWarning 仍存在。下一轮优先用真实目标正例验证完整 GUI 链路，或把 NN 证据加入标注/训练导出。

## 轮次 156：离线感知任务进度与子目标快照

- **任务**：为后续真实只读任务观察器提供统一进度数据，不执行动作、不读取游戏内存。
- **编码**：`OfflinePerceptionWorker._task_snapshot()` 构建 `TaskContext`，调用真实任务 `parse_progress/subgoals/is_complete`，输出 `task_id/screen_id/known/progress/complete/subgoals/required_completed/required_total`；单任务结果写入 `task_snapshot`，`task_id=all` 写入四任务 `task_snapshots`。
- **测试**：新增 `tests/test_offline_task_snapshot.py` 4 项，覆盖 daily_training 500 分与已领取、mail 已领取、unknown 不解析进度、四任务映射；`4 passed in 2.12s`。
- **真实帧实测**：对第 155 轮真实帧运行完整离线感知，`task_snapshot.task_id=daily/screen_id=main_menu/known=false/progress={}/complete=false/required_completed=1/required_total=10`；仅“回到主界面”因界面匹配完成，其余子目标未完成。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `798 passed in 134.67s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.1**。功能跑通（9.5）：真实任务解析逻辑已输出结构化快照；稳定（9.5）：4 项聚焦、798 项回归通过；可复用（9）：四任务共用快照结构；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：快照仍是单帧结果，尚未跨帧累积或验证真实任务完成；真实覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮实现有界只读观察器，跨帧累积进度并在任务完成/上限/取消时输出报告。

## 轮次 157：有界只读任务观察器

- **任务**：把单帧任务快照变成跨帧观察结果，为真实四任务闭环提供只读验收路径。
- **编码**：新增 `scripts/observe_real_task.py`。`_merge_snapshot()` 对布尔进度做 OR、数值进度取 max、子目标 done 单调保持；`observe_fixture_frames()` 与 `observe_real_task()` 共用 `_process_frame()` 和报告契约。支持尝试前/等待中取消、attempt limit、完成提前停止、错误报告；全程不创建输入控制器。
- **测试**：新增 `tests/test_observe_real_task.py` 7 项，覆盖单调聚合、完成停止、上限、预取消、等待取消、缺快照错误、CLI fixture 模式；`7 passed in 3.41s`。
- **报错闭环**：首次 CLI 测试使用伪 PNG 字节却走真实 OCR，报告 `stop_reason=error`；根因是测试夹具不是可解码图像。改为 monkeypatch `_perceive_image` 专注验证 CLI 契约，并删除未使用变量后复跑通过。
- **真实单帧实测**：真实窗口捕获 1920×1080 一帧，感知 `screen_id=main_menu/known=false/confidence=0.3799`；观察报告 `complete=false/stop_reason=attempt_limit/required_completed=1/required_total=10/progress={}`，`input_controller_created=false/keyboard_mouse_input_sent=false`。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `805 passed in 133.16s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：跨帧聚合、真实窗口、完成/上限/取消路径均实现；稳定（9.5）：7 项聚焦、805 项回归通过；可复用（9）：四任务共用观察器；报错闭环（9.5）：CLI 夹具错误已定位修复并复跑。
- **现存问题**：真实任务尚未跨多帧完成；观察器尚未接入 GUI；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先把观察器接入 GUI，或扩展真实多帧观察验证。

## 轮次 158：GUI 只读任务观察器

- **任务**：把第 157 轮观察器接入现有“目标采集”页，让用户可在 GUI 启动/停止只读观察并查看进度。
- **编码**：新增 `TaskObserverWorker`；页面新增任务选择、最多观察次数、间隔、后台截图、报告目录、开始/停止、忙碌互斥、完成度/当前界面/必需子目标/停止原因与进度摘要。主窗口关闭时请求停止并等待 worker。
- **测试**：`tests/test_gui_target_capture.py` 扩展到 23 项，新增参数传递、忙碌互斥、停止请求、完成/未完成渲染、异常恢复；`23 passed in 4.40s`。
- **可见实测**：mock 状态截图显示“只读任务观察（不发送键鼠输入）”卡片、1/10 子目标、attempt_limit 与未发送输入状态。
- **真实 GUI 实测**：offscreen GUI 连接真实窗口观察 1 帧，`worker_created=true/frame_count=1/screen_id=battle/known=false/complete=false/required_completed=0/required_total=10/stop_reason=attempt_limit`，`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **GUI 冒烟**：九页切换通过，mock 5 步预算停止正常。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `811 passed in 133.97s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：GUI 观察全链路与真实单帧验证通过；稳定（9.5）：23 项 GUI 测试、九页冒烟、811 项回归通过；可复用（9）：四任务共用页面与 worker；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：真实任务尚未跨多帧完成；覆盖仍 2/6；真实四任务闭环未完成；`pynvml` FutureWarning 仍存在。下一轮优先真实多帧观察验证，或补充观察报告导出/历史。

## 轮次 159：真实 GUI 三帧只读观察

- **任务**：验证 GUI 观察器在真实窗口跨多帧运行，记录帧哈希、识别变化、聚合进度和停止原因。
- **编码**：`verify_gui_task_observer.py` 新增 `--out-dir/--task/--max-attempts/--interval-seconds` 参数与边界校验；报告新增 `frame_hashes/observation_report`，保留默认单帧行为。
- **测试**：新增 `tests/test_gui_task_observer_script.py` 4 项，覆盖默认参数、自定义三帧参数、非法次数和负间隔；`4 passed in 0.04s`。
- **真实实测**：GUI 连接真实窗口观察 3 帧，SHA-256 分别为 `7c4223dd...`、`6dacb6d3...`、`a72fc356...`；识别为 `unknown/known=false/confidence=0.3511`、`dialog/known=false/confidence=0.4198`、`phone_menu/known=false/confidence=0.3929`；聚合 `progress={}/complete=false/required_completed=0/required_total=10/stop_reason=attempt_limit`。
- **安全证据**：`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`；观察报告和 GUI 截图均保存。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `815 passed in 135.07s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：真实 GUI 三帧观察与报告生成通过；稳定（9.5）：4 项参数测试、815 项回归通过；可复用（9）：四任务与任意帧数可复现；报错闭环（9）：本轮无未解决运行错误。
- **现存问题**：三帧均未形成任务进度，真实任务闭环仍未完成；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先延长真实多帧观察或补充报告历史/导出。

## 轮次 160：只读观察子目标 fail-closed 门禁

- **任务**：避免融合 `known=false` 时仅凭 screen_id 文本匹配把界面型子目标标记完成。
- **编码**：`OfflinePerceptionWorker._task_snapshot()` 与 `_decision_preview()` 的界面型子目标完成条件统一改为 `ctx.known and ctx.screen_id == subgoal.screen_id`；谓词型进度仍由任务自身解析。
- **测试**：新增未知 main_menu 不计完成、已知 main_menu 计完成 2 项；快照与诊断聚焦合计 `35 passed in 4.50s`。
- **真实复测**：GUI 真实窗口三帧为 phone_menu/known=true、battle/known=false、battle/known=false；聚合 `required_completed=0/required_total=10/complete=false/stop_reason=attempt_limit`，未因未知帧或已知非目标页误报进度。
- **安全证据**：`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **回归与静态检查**：Ruff `All checks passed!`；全量 `817 passed in 135.60s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：未知帧进度误报已消除；稳定（9.5）：35 项聚焦、817 项回归通过；可复用（9）：快照与 DRY-RUN 共用门禁；报错闭环（9.5）：重复代码匹配已拆分处理，运行时无错误。
- **现存问题**：真实任务进度仍为 0/10，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮优先延长真实多帧观察，或增加观察报告历史/导出。

## 轮次 161：只读观察诊断时间线

- **任务**：为只读任务观察报告新增逐帧 OCR/NN/OOD/DRY-RUN 诊断，以及屏幕、进度、子目标和重复帧变化时间线。
- **编码**：`scripts/observe_real_task.py` 在每帧写入 `diagnostics` 与 `timeline`；屏幕变化比较相邻帧，进度变化记录观察值并同时保留单调 `aggregate_value`，子目标完成按聚合历史去重；GUI 验证脚本输出时间线与事件计数。
- **边界修正**：进度事件最初与历史聚合比较，会导致连续相同的较低进度重复记事件；改为比较相邻观察帧，新增三帧 200→100→100 回归，只记录两次变化，聚合仍为 200。
- **测试**：最终聚焦 `28 passed in 4.22s`；Ruff `All checks passed!`；全量 `823 passed in 137.00s`。
- **真实复测**：最终 GUI 八帧序列为 dialog/phone_menu/battle/battle/main_menu/battle/main_menu/unknown，全部 `known=false`；7 个屏幕事件、0 个进度/子目标/重复帧事件，聚合 `required_completed=0/required_total=10/complete=false/stop_reason=attempt_limit`。
- **安全证据**：八帧决策均为 `dry_run=true/input_sent=false`，报告 `input_controller_created=false/keyboard_mouse_input_sent=false`。
- **拒识证据**：第 5/7 帧虽估计为 main_menu，但 OCR 为背包/光锥/强化/详情/分解，`ocr_semantic=false/template=0`，NN main_menu 分数 0.45266/0.43508、OOD 0.9188/0.9255，保持未知，未误报完成。
- **审计命令错误闭环**：重复 `--manifest` 起初只保留最后一组，错误输出显示 0/6；根因是 argparse 默认 store 覆盖。改为 `action="extend"` 并新增重复参数测试；原命令复跑读取 4 个 manifest，恢复 2/6，且与单参数多值结果 `same_results=true`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，门槛仍未通过。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：最终真实八帧诊断与时间线落盘；稳定（9.5）：28 项聚焦、823 项回归通过；可复用（9）：fixture/真实窗口/GUI 验证共用；报错闭环（9.5）：审计参数与重复进度事件均已修复并复测。
- **现存问题**：真实任务进度仍 0/10，覆盖仍 2/6；main_menu 背包覆盖层仍会进入候选但被安全拒绝；`pynvml` FutureWarning 仍存在。下一轮用第 5/7 帧增加 main_menu 背包覆盖层负例门禁，不放宽 known/NN 阈值。

## 轮次 162：main_menu 背包覆盖层负例门禁

- **任务**：防止背包/光锥覆盖层被 `main_menu` 正例语义或 NN 兜底误判为可操作主界面。
- **编码**：`ScreenNode` 新增 `ocr_exclude_groups` 并支持 YAML 解析/序列化；`StateEstimator` 在模板/OCR/NN 评分前检查完整高置信排斥组；`main_menu/stamina_farm` 配置背包+光锥、背包+强化+详情、背包+分解三组负例。
- **NN 否决保护**：`_finalize()` 接收被否决标签集合，NN top 候选若在 veto 集合中直接返回 unknown，不再通过 `nn_only_threshold` 兜底返回。
- **受控实测**：同一进程关闭/恢复排斥组，正例 `开始探索+副本挑战`、覆盖层 `背包+光锥+强化+详情+分解`、NN `main_menu=0.99/known=true`：关闭时 `main_menu/known=true/conf=0.9382`，恢复后 `unknown/known=false/conf=0.0`，证据为 `veto:OCR排斥组['背包', '光锥']`。
- **真实回放**：第 161 轮真实第 5/7 帧离线回放，OCR 均包含背包/光锥/强化/详情/分解；结果分别为 `phone_menu/known=false/conf=0.3761` 与 `phone_menu/known=false/conf=0.3571`，未进入 main_menu，决策保持 DRY-RUN 且未发送输入。
- **错误闭环**：首轮聚焦 4 失败，3 项因 `stamina_farm` 的宽泛“挑战”子串抢到候选，1 项因空 best.evidence 覆盖 veto reason；为 stamina_farm 增加同样排斥组，并改为仅在 best.evidence 非空时覆盖 reason。首轮错误见 `data/reports/iteration162_main_menu_overlay_veto/initial_failure.log`，复跑 `26 passed in 1.41s`。
- **边界测试**：完整高置信负例组否决；部分组、0.89 低分组、`背包栏` 子串不否决；正例语义组仍正常识别；YAML 往返保留正负组。
- **认知回归**：NN 融合守卫、login/mail/daily_training/main_menu/OCR 语义合计 `64 passed in 5.31s`。
- **四任务双路径**：`regression_test.py --both --lock-baseline` 通过；baseline 与 NN 均为 daily 50、main_story 87、chest 356、farming 365，`screen_accuracy=1.0/unknown_rate=0.0`。
- **静态检查**：本轮修改文件 Ruff 全部通过；仓库级 Ruff 仍有 120 项历史 lint 债务，完整输出见 `data/reports/iteration162_main_menu_overlay_veto/repo_ruff_existing.log`，不在本轮范围内扩改。
- **全量回归**：`830 passed in 153.48s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：受控误判已消除、真实两帧保持未知；稳定（9.5）：26 项聚焦、64 项认知回归、830 项全量及四任务双路径通过；可复用（9）：YAML 驱动的通用 OCR 排斥组；报错闭环（9.5）：候选抢占与 reason 覆盖均已修复并复测。
- **现存问题**：真实覆盖仍 2/6，真实四任务闭环仍未验证；仓库级历史 lint 债务与 `pynvml` FutureWarning 仍存在。下一轮把 veto 明细接入 GUI 诊断，并继续寻找真实 main_menu 正例。

## 轮次 163：GUI 显示 veto 明细

- **任务**：把 OCR 排斥组与 NN 否决证据从感知层传播到 GUI，让用户能直接看到某候选为何被拒绝。
- **编码**：`StateEstimator.top_candidates()` 增加 evidence；`OfflinePerceptionWorker` 输出 Top 8 `state_candidates` 与全部 `vetoed`；目标捕获报告保留同字段；画面识别页和目标采集页新增“否决明细”。
- **格式化**：`format_vetoes()` 将 `screen_id + evidence` 合并为单行短文本；旧报告缺少 `vetoed` 时从 `state_candidates` 回退提取。
- **真实回放**：第 161 轮真实第 5/7 帧用当前代码重放，均保持 `phone_menu/known=false`，各产生 9 条 veto；其中 main_menu/stamina_farm 均为 `OCR排斥组['背包', '光锥']`，其余为必需锚点缺失。
- **GUI 实测**：两个真实报告在画面识别页和目标采集页均显示全部 veto 文本；`scripts/verify_gui_veto_evidence.py` 保存页面/窗口截图与 JSON，标签断言通过。
- **安全证据**：`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`，GUI 验证不连接真实游戏。
- **测试**：最终聚焦 `188 passed in 11.80s`；覆盖 worker 传播、全部 veto、捕获报告、两个 GUI 标签、旧报告回退、脚本参数和同目录复测。
- **错误闭环**：同目录复测首次因 `perception.png` 排他创建失败；改为时间戳标注文件名并新增复测回归，旧标注保留、二次运行成功。
- **静态检查**：本轮修改文件 Ruff `All checks passed!`。
- **全量回归**：`835 passed in 138.77s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：两个 GUI 页面显示真实报告全部 veto；稳定（9.5）：188 项聚焦、835 项全量通过；可复用（9）：worker/报告/GUI/验证脚本共用字段；报错闭环（9.5）：同目录复测冲突已修复并回归。
- **现存问题**：真实覆盖仍 2/6，真实四任务闭环未验证；`pynvml` FutureWarning 与仓库级历史 lint 债务仍存在。下一轮继续用户操作下的真实目标正例捕获。

## 轮次 164：目标采集静态帧宽限

- **任务**：避免用户尚未切换到目标界面时，第二张相同帧就提前结束只读采集。
- **编码**：`capture_target()` 新增 `static_frame_limit=3`；连续相同帧计数写入报告与每个 attempt；达到宽限才返回 `static_frame`。CLI 增加 `--static-frame-limit`，GUI 增加 1–10 的“静态帧宽限”控件，worker 原样传递。
- **边界**：`static_frame_limit=1` 保留旧行为；0 或负数拒绝；目标帧出现会重置重复计数并优先捕获；取消与 attempt_limit 逻辑不变。
- **迟到目标实测**：3 张相同 world 帧后第 4 张 main_menu 到达，`captured=true/stop_reason=target_observed/attempts=4/duplicate_frames=0`，manifest 正常生成。
- **真实窗口**：main_menu 目标采集 6 帧均为 `unknown/known=false`，哈希均不同，`duplicate_frames=0`，按设计走满 `attempt_limit`；未创建输入控制器、未发送键鼠输入。
- **GUI 实测**：静态帧宽限控件显示范围 1–10、当前值 5，安全说明包含“连续相同帧达到宽限后才停止”，截图保存成功。
- **错误闭环**：首轮 1 个旧测试仍假设第二帧停止，得到 `attempt_limit != static_frame`；显式设置 `static_frame_limit=1` 隔离旧语义，复跑 `42 passed in 5.74s`。
- **静态检查**：本轮修改文件 Ruff `All checks passed!`。
- **全量回归**：`839 passed in 166.90s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：迟到目标与宽限停止均通过；稳定（9）：42 项聚焦、839 项全量通过，但真实六帧仍 unknown；可复用（9）：API/CLI/GUI 同参数；报错闭环（9）：旧测试语义已显式隔离并复跑。
- **现存问题**：真实目标仍未捕获，覆盖仍 2/6；真实帧持续 unknown，需用户操作到目标界面后再验证；`pynvml` FutureWarning 仍存在。下一轮增加采集过程中的尝试/重复帧实时反馈。

## 轮次 165：目标采集实时进度反馈

- **任务**：把每次只读采集的尝试次数、当前识别和重复帧状态实时反馈到 GUI。
- **编码**：`capture_target()` 增加 `progress_callback`，每次报告落盘后发送 attempt/max、screen_id、known、confidence、semantic_match、duplicate_frames、static_frame_limit、target_observed 和当前帧路径；`TargetCaptureWorker` 通过 Qt `progress` Signal 转发；目标采集页更新确定进度条、状态文本和当前帧预览。
- **回调实测**：3 张相同 world 帧后第 4 张 main_menu 到达，回调序列为 1→4，重复计数 0→1→2→0，最后 `target_observed=true`，四个路径均存在。
- **GUI 单测**：模拟第 2/4 次事件后进度条值 2、上限 4，状态包含 `2/4` 与 `重复帧=1/3`，预览非空。
- **真实 GUI**：四帧均 `unknown/known=false`，第一次事件即显示 `只读采集 1/4｜界面=unknown｜known=False｜置信度=0.3591｜重复帧=0/3`，采集中截图保存成功；最终 `attempt_limit`，未发布语料。
- **安全证据**：`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **错误闭环**：新增回调测试漏导入 `Path`，首轮 `NameError`；补 `from pathlib import Path` 后复跑 `47 passed in 7.45s`。
- **静态检查**：本轮修改文件 Ruff `All checks passed!`。
- **全量回归**：`844 passed in 147.30s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实 GUI 首次事件即显示 1/4；稳定（9.5）：47 项聚焦、844 项全量通过；可复用（9）：API 回调、worker Signal、GUI 与验证脚本贯通；报错闭环（9）：漏导入已修复并复跑。
- **现存问题**：真实目标仍未捕获，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮将实时进度事件写入观察报告，支持采集后回放。

## 轮次 166：采集进度持久化与报告回放

- **任务**：把实时采集进度事件写入正式报告，并增加可执行只读回放入口。
- **编码**：`capture_target()` 初始化 `progress_events`，每次 attempt 将事件 append 后原子写报告，再调用 GUI 回调；新增 `scripts/replay_capture_report.py`，校验事件连续性、attempt 对应关系、字段类型、置信度范围和绝对帧路径，并按顺序输出事件与汇总。
- **持久化实测**：回调触发时磁盘报告已包含当前事件；四次回调后内存与磁盘 `progress_events` 完全一致。
- **真实 GUI**：四帧均 `unknown/known=false`，置信度依次为 0.3697/0.3394/0.3463/0.3723；正式采集报告保存 4 个事件，最终 `attempt_limit`，未发布语料。
- **真实回放**：事件 1→4 顺序输出，`event_count=4/attempt_count=4/sequence_valid=true/all_frames_exist=true/missing_frames=[]/passed=true`。
- **安全证据**：采集与回放均 `input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **错误闭环**：回放 CLI 测试误把多行缩进汇总 JSON 当单行解析，首轮 `1 failed, 33 passed`；改为解析前两行事件并合并剩余行后 `34 passed in 4.57s`。覆盖审计首次漏传 `--manifest/--out`，补齐既有真实 manifest 后正常生成报告；退出码 1 是 2/6 安全门禁未通过。
- **静态检查**：本轮修改 Python 文件 Ruff `All checks passed!`。
- **全量回归**：`855 passed in 152.62s`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实 4 事件持久化并回放通过；稳定（9.5）：34 项聚焦、855 项全量通过；可复用（9）：API、CLI、报告与测试贯通；报错闭环（9）：测试解析和审计参数错误均已修复并复跑。
- **现存问题**：真实目标仍未捕获，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮改为审计既有真实截图工件，寻找 login/main_menu/daily_training/mail 候选帧，避免重复等待未知实时画面。

## 轮次 167：历史真实截图缺失目标候选审计

- **任务**：只读审计既有真实截图工件，定位 login/main_menu/daily_training/mail 候选帧，避免重复等待未知实时画面。
- **编码**：新增 `scripts/audit_missing_target_frames.py`，复用 `run_real_perception` 与目标语义门禁；发现阶段排除 fixture/mock/数据集、GUI 页面/窗口、标注/匹配/裁剪图，只接受不小于 960×540 的 16:9 全帧；按 SHA-256 去重后逐帧运行模板/OCR/UINet/场景融合，输出 strong/semantic_only/rejected 分类和候选路径。
- **库存实测**：主批次 22 个历史真实目录在尺寸过滤前移后发现 167 个合格文件，SHA-256 去重后 122 帧，重复 45 帧；早期补充批次另有 47 个合格文件、36 个唯一帧。
- **测试**：新增发现过滤、去重、强候选、语义候选、坏帧隔离、参数拒绝和 CLI 报告测试；聚焦回归 `31 passed in 4.99s`，全量回归 `862 passed in 201.40s`。
- **真实审计**：主批次 122 帧、补充批次 36 帧全部审计成功，`invalid_frames=0`；合计 158 个唯一帧，四个目标均 `strong=0/semantic_only=0/rejected=158`，历史工件中没有可导入候选。
- **耗时**：主批次 870.91 秒（与补充批次并发），补充批次 316.85 秒（CPU）；首轮无并发基线为 687.19 秒，确认逐帧重复初始化是主要性能问题。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6，未发布新语料。
- **错误闭环**：首轮测试错误假设去重代表帧一定是 `before.png`，实际排序后 `after.png` 可成为代表帧；改为按图像内容判断后通过。Ruff 先后报告两个未用测试变量，均已删除并复跑 `All checks passed!`。首次真实审计把 `top_right.png` 440×160 裁剪图记为 invalid；已将分辨率与 16:9 过滤前移到发现阶段，复测 31 项通过后重跑真实审计。
- **安全证据**：审计器不连接游戏、不创建输入控制器、不发送键鼠输入，也不写语料或数据集。
- **静态检查**：本轮修改 Python 文件 Ruff `All checks passed!`。
- **评分（满分 10）**：**9.1**。功能跑通（9.5）：158 个唯一真实帧全部完成审计并给出明确负结果；稳定（9.5）：31 项聚焦、862 项全量通过，两批 invalid 均为 0；可复用（9）：发现、去重、语义门禁、报告和 CLI 已贯通；报错闭环（8.5）：代表帧假设、Ruff 未用变量、裁剪图 invalid 和等待进程 NoSuchProcess 均已定位并复验。
- **现存问题**：历史真实工件中没有 login/main_menu/daily_training/mail 候选，覆盖仍 2/6；逐帧重复初始化导致主批次耗时 870.91 秒；`pynvml` FutureWarning 仍存在。下一轮复用 AssetStore/ScreenGraph/TemplateMatcher/OcrEngine/UiNetPredictor/StateEstimator，对同一批 122 帧做性能与结果一致性对照。

## 轮次 168：可复用真实感知运行器与同帧对照

- **任务**：复用真实感知引擎和状态估计器，减少逐帧重复初始化，并用真实帧验证输出一致性与耗时变化。
- **编码**：`verify_real_mode.py` 新增 `RealPerceptionRunner`，构造一次 AssetStore/ScreenGraph/TemplateMatcher/OcrEngine/UiNetPredictor/StateEstimator；原 `run_real_perception` 保持单帧兼容。审计器新增 `--reuse-engine`，报告新增逐帧 `frames` 与 `reuse_engine`；新增 `benchmark_reusable_perception.py` 同帧对照脚本。
- **122 帧真实审计**：`frames_audited=122/invalid_frames=0`，四目标仍全部 rejected；总耗时从首轮 687.19 秒降到 408.81 秒，提速 1.68 倍，墙钟减少 40.51%。
- **12 帧逐帧对照**：baseline 70.79 秒，reuse 37.10 秒，提速 1.91 倍，墙钟减少 47.59%；`primary/screen_id/known/confidence/reason/sources/candidates/ocr` 零差异，`mismatch_count=0/passed=true`。
- **报告字段实测**：3 帧复用审计确认 `frames` 列表持久化，`frames_audited=3/invalid_frames=0/reuse_engine=true`。
- **测试**：聚焦 `118 passed in 7.70s`，全量 `870 passed in 136.99s`，Ruff `All checks passed!`。
- **错误闭环**：重构首次遗漏 `frame` 参数和 `Any` 导入，补齐后通过；新测试插入位置带入前测断言，删除后通过；真实审计首次因运行器签名不匹配产生 122 个 TypeError，增加三参数到单参数适配后通过；Ruff `E731` 改为局部函数；对照脚本因报告缺少 `frames` 触发 KeyError，补字段并用独立 12 帧对照脚本完成逐帧验证。
- **安全证据**：真实审计与对照均 `input_controller_created=false/keyboard_mouse_input_sent_to_game=false`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：122 帧真实审计和 12 帧零差异对照通过；稳定（9.5）：118 项聚焦、870 项全量通过；可复用（9）：单函数、批次 runner、审计 CLI 和 benchmark CLI 贯通；报错闭环（8.5）：参数/导入/测试插入/签名/lint/报告字段错误均已修复并复验。
- **现存问题**：历史真实工件仍无缺失目标候选，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮把复用引擎接入 GUI 离线诊断或实时只读观察，验证端到端延迟与结果一致性。

## 轮次 169：只读任务观察器跨帧复用感知组件

- **任务**：让 GUI/CLI 多帧只读任务观察器跨帧复用重组件，同时保持每帧引擎与状态估计独立，避免跨帧状态改变结果。
- **编码**：`OfflinePerceptionWorker` 新增 `shared_state`，首批构建 AssetStore/ScreenGraph/matcher/OCR/NN，后续帧用新 `PerceptionEngine/StateEstimator` 包装同一批重组件；每帧清空 OCR cache 与 last_run。`observe_real_task` 新增 `--reuse-engine` 与报告字段，GUI `TaskObserverWorker` 默认启用。
- **6 帧真实历史序列对照**：baseline 39.74 秒，reuse 29.12 秒，提速 1.36 倍，墙钟减少 26.73%；逐帧识别/快照、aggregate、timeline 全部一致。
- **GUI 真实窗口**：三帧观察 `reuse_engine=true/real_game_connected=true/frame_count=3/stop_reason=attempt_limit/required_completed=0/10`，截图保存成功，未发送输入。
- **测试**：聚焦 `142 passed in 7.93s`，全量 `871 passed in 139.68s`，Ruff `All checks passed!`。
- **错误闭环**：两次编辑匹配错误（空替换、同片段两处）分别通过取消空替换和 `allow_multiple=true` 精确修复；本轮无运行时报错。
- **安全证据**：历史序列对照与 GUI 真实观察均 `input_controller_created=false/keyboard_mouse_input_sent=false`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：6 帧零差异与 GUI 三帧真实观察通过；稳定（9.5）：142 项聚焦、871 项全量通过；可复用（9）：worker/CLI/GUI 共用 shared_state；报错闭环（9.5）：编辑匹配问题即时修复，无运行错误残留。
- **现存问题**：真实任务进度仍 0/10，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮把同样的跨帧重组件复用接入目标采集多帧链路，并做同帧结果与耗时对照。

## 轮次 170：目标采集多帧复用感知组件

- **任务**：把跨帧重组件复用接入目标采集，保持每帧引擎/估计器独立，并与基线做同帧结果和耗时对照。
- **编码**：`capture_target` 新增 `reuse_engine` 和报告字段，CLI 增加 `--reuse-engine`；`_perceive` 将 `shared_state` 传给 `OfflinePerceptionWorker`；GUI `TargetCaptureWorker` 默认启用，采集验证报告输出 `reuse_engine`。
- **6 帧真实历史序列对照**：baseline 40.52 秒，reuse 29.43 秒，提速 1.38 倍，墙钟减少 27.37%；`screen_id/primary/known/confidence/reason/sources/candidates/state_candidates/vetoed/nn/ocr` 零差异。
- **GUI 真实窗口采集**：四帧均 `dialog/known=false`，`reuse_engine=true/final_attempts=4/stop_reason=attempt_limit/captured=false`，采集中截图保存成功，未发布语料。
- **测试**：聚焦 `59 passed in 6.58s`，全量 `872 passed in 139.39s`，Ruff `All checks passed!`。
- **错误闭环**：README 单行命令匹配未命中，按实际换行上下文补充 `--reuse-engine`；本轮无运行时报错。
- **安全证据**：真实序列对照与 GUI 采集均 `input_controller_created=false/keyboard_mouse_input_sent=false`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：6 帧零差异与 GUI 四帧真实采集通过；稳定（9.5）：59 项聚焦、872 项全量通过；可复用（9）：采集 API/CLI/GUI 共用 shared_state；报错闭环（9.5）：文档匹配问题已修复，无运行错误残留。
- **现存问题**：真实目标仍未捕获，覆盖仍 2/6；当前真实 dialog 帧仍 `known=false`，阻塞任务进度；`pynvml` FutureWarning 仍存在。下一轮分析真实 dialog 帧的模板/OCR/NN 证据，定位 unknown 根因并做可验证修正。

## 轮次 171：真实光锥详情界面识别

- **任务**：定位第 170 轮真实帧被标为 dialog/unknown 的根因，并在不放宽全局阈值的前提下补齐识别。
- **诊断证据**：真实帧视觉为“光锥详情·各就其位”，OCR 以 0.89059–0.99946 置信度读到“光锥详情/详情/叠影/消耗材料/自动置入”；模板证据为 0，NN `known=false/ood=0.8733`，ScreenGraph 没有 light_cone_detail 节点。
- **编码**：新增 `assets/screens/real_light_cone_detail.yaml`，配置三组完整 OCR 语义、背包/光锥数量排斥组、标题/右侧 ROI 和关闭边；运行时 ScreenGraph 增至 25 节点。
- **真实回放**：`dialog/known=false/conf=0.4317` 变为 `light_cone_detail/known=true/conf=0.7381`，`ocr_semantic=true/ocr=1.0`，NN 仍保持拒识。
- **GUI 真实观察**：单帧报告 `screen_id=light_cone_detail/known=true/confidence=0.7381/reuse_engine=true`，任务仍正确保持 `complete=false/required_completed=0/10`，未发送输入。
- **测试**：聚焦 `63 passed in 6.01s`，全量 `880 passed in 158.53s`，Ruff `All checks passed!`。
- **错误闭环**：两次诊断/图检查 stdout 未设置 UTF-8 导致中文乱码，JSON 本身有效；补 `ensure_utf8_stdio()` 后日志正常。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实帧 unknown→known 且 GUI 一致；稳定（9.5）：63 项聚焦、880 项全量通过；可复用（9）：独立 real YAML 节点与语义组/排斥组；报错闭环（9）：编码问题已修复并复验。
- **现存问题**：光锥详情已被识别但不是任务界面，真实任务仍 0/10；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮只做当前界面的只读任务建议：识别 light_cone_detail 时提示返回手机/背包，不执行点击。

## 轮次 172：光锥详情只读任务建议

- **任务**：在 GUI 只读任务观察中，对 light_cone_detail 显示手动返回手机/背包的建议，不执行点击。
- **编码**：`observe_real_task` 新增 `_task_suggestion`，仅对 `light_cone_detail/known=true` 返回 `return_to_task` 建议；每帧 `suggestion` 与 `diagnostics.suggestion` 持久化。目标采集页新增建议标签，验证脚本汇总 `task_suggestion`。
- **真实 GUI**：`screen_id=light_cone_detail/known=true/confidence=0.7381`，建议文本“当前为光锥详情，请手动返回手机或背包后继续任务。”，`input_sent=false`，任务保持 0/10。
- **测试**：聚焦 `45 passed in 6.23s`，全量 `884 passed in 138.50s`，Ruff `All checks passed!`。
- **错误闭环**：本轮无运行时报错；长条件表达式在 Ruff 前主动格式化。
- **安全证据**：建议生成、报告和 GUI 均不创建输入控制器、不发送键鼠输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实 GUI 显示正确建议；稳定（9.5）：45 项聚焦、884 项全量通过；可复用（9）：建议由观察器统一生成并持久化；报错闭环（9.5）：无运行错误残留。
- **现存问题**：建议不会自动执行，真实任务仍 0/10；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮把建议出现/消失加入观察时间线，支持多帧回放。

## 轮次 173：任务建议时间线事件

- **任务**：记录只读任务建议的出现、消失和变化，支持多帧回放并避免连续重复事件。
- **编码**：`_append_timeline` 比较相邻帧 `suggestion`，生成 `suggestion_raised/suggestion_cleared/suggestion_changed`，字段包含 from_kind、to_kind、message、input_sent。
- **真实历史序列**：光锥详情→任务界面两帧识别为 `light_cone_detail→main_menu`，时间线依次记录 raised 和 cleared，`input_sent=false`。
- **真实 GUI**：两帧均为光锥详情，只记录一次 `suggestion_raised`，`timeline_event_counts.suggestion_raised=1`，无重复建议事件。
- **测试**：聚焦 `22 passed in 3.90s`，全量 `886 passed in 139.96s`，Ruff `All checks passed!`。
- **错误闭环**：本轮无运行时报错。
- **安全证据**：时间线事件只描述建议，不创建输入控制器、不发送键鼠输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实序列 raised→cleared 与 GUI 单次 raised 均通过；稳定（9.5）：22 项聚焦、886 项全量通过；可复用（9）：通用相邻帧建议比较；报错闭环（9.5）：无运行错误残留。
- **现存问题**：建议仍不自动执行，真实任务 0/10；覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮在 GUI 摘要中显示建议事件计数，便于不回读 JSON 也能确认。

## 轮次 174：GUI 建议事件计数摘要

- **任务**：在目标采集页观察摘要中显示建议出现、消失和变化次数，避免用户回读 JSON。
- **编码**：观察摘要新增“建议事件”行，按 timeline 统计 `suggestion_raised/suggestion_cleared/suggestion_changed`；GUI 验证脚本输出 `gui_suggestion_counts`。
- **真实 GUI**：两帧光锥详情观察显示 `出现1｜消失0｜变化0`，与 `timeline_event_counts.suggestion_raised=1` 一致。
- **测试**：聚焦 `31 passed in 6.23s`，全量 `887 passed in 138.11s`，Ruff `All checks passed!`。
- **错误闭环**：本轮无运行时报错。
- **安全证据**：计数只读自 timeline，不创建输入控制器、不发送键鼠输入。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实 GUI 计数与时间线一致；稳定（9.5）：31 项聚焦、887 项全量通过；可复用（9）：通用 timeline 计数；报错闭环（9.5）：无运行错误残留。
- **现存问题**：真实任务仍 0/10，覆盖仍 2/6；`pynvml` FutureWarning 仍存在。下一轮在 GUI 中显示建议事件明细（attempt/kind/message），支持直接回放。

## 轮次 175：GUI 建议事件明细

- **任务**：在目标采集页显示建议事件的 attempt、kind、message，并限制明细长度，避免长列表无限撑高页面。
- **编码**：`astralpilot/gui/pages/target_capture.py` 新增 `observer_suggestion_events_label`、新观察重置、按时间线过滤 `suggestion_*` 并显示前 6 条；超过 6 条追加 `…共 N 条`，单条消息截断为 120 字符。`scripts/verify_gui_task_observer.py` 输出 `gui_suggestion_events/gui_suggestion_events_visible`，截图前滚动到明细并验证中心点位于 viewport。
- **测试**：`tests/test_gui_target_capture.py` 覆盖空状态、四种建议事件明细和 8 条事件只显示前 6 条；聚焦 `32 passed in 5.19s`，Ruff `All checks passed!`；全量 `python -m pytest -o addopts='' -q` 得到 `888 passed in 142.92s (0:02:22)`。
- **真实 GUI**：两帧均为 `light_cone_detail/known=true/confidence=0.7381`，显示 `建议明细：#1 suggestion_raised：当前为光锥详情，请手动返回手机或背包后继续任务。`；`gui_suggestion_events_visible=true`，截图 `data/reports/iteration175_gui_suggestion_details/real_gui/main_window.png`，SHA-256 `086f61348487bb4f11820a0d880a87e93870a9bb5ea9ca7039a5cbeaea34b377`。
- **错误闭环**：① 误运行不存在的 `scripts/audit_real_corpus_coverage.py`，完整错误为 `FileNotFoundError: ... 'D:\\xiix\\scripts\\audit_real_corpus_coverage.py'`，改用现有 `scripts/audit_real_coverage.py` 后审计成功；② 首次 GUI 报告字段已更新但截图仍停在页面顶部，根因是明细在滚动区外，新增 `ensureWidgetVisible` 与可见性退出门禁后复跑 `visible=true`；③ 首次 `python -m pytest -q` 与配置中的 `-q` 叠加为双 quiet，退出码 0 但不输出总数，改用 `-o addopts='' -q` 后得到完整汇总。
- **安全证据**：明细只读自 timeline；`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`；真实任务仍 `complete=false/required_completed=0/10`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0/gate.passed=false`，保持 2/6。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实 GUI 明细与时间线一致且可见；稳定（9.5）：32 项聚焦、888 项全量通过；可复用（9）：通用时间线格式化与有界显示；报错闭环（9）：截图可见性和双 quiet 汇总问题均已修复并复跑。
- **现存问题**：真实任务仍 0/10，真实非战斗覆盖仍 2/6，`pynvml` FutureWarning 仍存在；真实序列只有 1 条建议，超过 6 条的截断目前由单元测试验证。按用户要求，本轮结束后停止推进并手动暂停目标。

## 轮次 176：任务感知只读下一步建议

- **任务**：只读观察器根据每日任务已聚合的子目标进度，提示用户手动执行下一步，不发送键鼠输入。
- **编码**：`scripts/observe_real_task.py._task_suggestion()` 增加 `aggregate` 参数，优先读取单调聚合进度；为返回主界面、签到、邮件、派遣、每日实训等 10 个必需子目标映射只读建议，未知帧、已完成任务和非 daily 任务不生成建议。`_process_frame()` 在合并快照后调用建议逻辑，现有 GUI 标签、计数和时间线直接复用。
- **测试**：覆盖 10 种子目标、首个未完成必需子目标、可选子目标跳过、完成/非 daily/未知帧拒识、跨帧 `open_mail→claim_mail` 和建议时间线；聚焦 `63 passed in 6.59s`，Ruff `All checks passed!`；全量 `902 passed in 142.27s (0:02:22)`。
- **真实帧**：离线回放已入库的真实 world/map 帧，两帧均 `known=true` 并生成 `return_to_main_menu/请手动返回游戏主界面后继续观察。`；`suggestion_count=2`，证据 `data/reports/iteration176_task_aware_suggestions/real_frame_suggestions.json`。
- **真实 GUI**：当前两帧仍为光锥详情，保留 `return_to_task` 特例，`gui_suggestion_events_visible=true`，未发送输入；截图 SHA-256 `0de266b412f55f64e9054ca51403ca8309659777a91c4381c712ec4fc98f01c5`。
- **错误闭环**：① 首轮 3 项失败，根因是旧夹具未把“回到主界面”标为完成，且旧时间线断言未包含新增建议事件；修正夹具和事件预期后 `63 passed`。② 真实帧日志首次出现中文编码截断，根因是独立验证命令未调用 `ensure_utf8_stdio()`；补上后复跑，日志与 JSON 均显示完整中文建议。
- **安全证据**：建议只读自聚合快照；`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`；真实任务仍 `complete=false/required_completed=0/10`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0/gate.passed=false`，保持 2/6。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：真实 world/map 与 GUI 特例均通过；稳定（9.5）：63 项聚焦、902 项全量通过；可复用（9）：通用聚合子目标映射；报错闭环（9）：旧夹具与编码问题均已修复复跑。
- **现存问题**：真实任务仍 0/10，覆盖仍 2/6；除返回主界面和光锥详情外，其余建议仅有单元/合成序列证据；`pynvml` FutureWarning 仍存在。下一轮扩展到主线推进的只读下一步建议。

## 轮次 177：主线推进只读下一步建议

- **任务**：把任务感知只读建议扩展到 `main_story`，根据聚合进度提示手动进入大世界或推进第 N 章。
- **编码**：`_task_suggestion()` 将支持任务从 daily 扩展到 daily/main_story；主线分支识别“回到大世界”和动态“推进第N章”，可选“主线收尾”不生成建议，未知/完成/非支持任务仍拒识。
- **测试**：新增动态章节、首个未完成子目标、可选收尾、必需子目标全完成和跨帧建议变化测试；聚焦 `69 passed in 5.35s`，Ruff `All checks passed!`；全量 `908 passed in 152.35s (0:02:32)`。
- **真实帧**：真实 map→world 序列中，map 产生 `enter_world`，world 满足“回到大世界”后产生 `advance_story_chapter/请手动推进第1章后继续观察。`；转换记录为 `suggestion_changed`，证据 `data/reports/iteration177_main_story_suggestions/real_frame_suggestions.json`。
- **真实 GUI**：主线观察两帧仍为光锥详情，显示 0/4 并保留 `return_to_task` 特例，`gui_suggestion_events_visible=true`，未发送输入；截图 SHA-256 `13f863d0c0f4711cb4f6547a2ac79bf6b89f1ed9f837d320ee1125ed48668354`。
- **错误闭环**：本轮聚焦测试、Ruff、真实帧、GUI 和全量回归均一次通过，无运行时报错需要修正。
- **安全证据**：建议只读自聚合快照；`input_controller_created=false/keyboard_mouse_input_sent_to_game=false`；真实任务仍 `complete=false/required_completed=0/4`。
- **覆盖审计**：`valid_real_records=2/real_non_battle_unique_frames=2/targets_covered=2/targets_missing=4/errors=0/gate.passed=false`，保持 2/6。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：真实 map→world 建议转换正确；稳定（9.5）：69 项聚焦、908 项全量通过；可复用（9）：动态章节映射复用聚合框架；报错闭环（10）：本轮无运行错误。
- **现存问题**：真实主线仍 0/4，覆盖仍 2/6；第2/3章建议只有单元证据；`pynvml` FutureWarning 仍存在。下一轮先按用户要求进行项目级方向审计，再决定功能迭代。

## 轮次 178：真实控制器前台守卫接线

- **任务**：修复默认真实控制器未接收 `require_foreground`、未绑定游戏窗口句柄的安全断线。
- **编码**：`build_controller()` 将 `safety.require_foreground` 传入 Win32/DirectInput 控制器；`build_stack()` 在真实 capture 打开后把 `capture.hwnd` 绑定到 `controller.target_hwnd`，再创建守卫和引擎。合成与后台控制器路径不变。
- **失败测试**：新增 4 项安全契约测试，首轮 `3 failed, 21 passed`；失败分别为 target_hwnd 未绑定和 require_foreground 未传递。
- **修复后测试**：安全聚焦 `156 passed in 6.71s`，Ruff `All checks passed!`；全量 `912 passed in 139.70s (0:02:19)`。
- **行为验证**：默认配置探针输出 `require_foreground= True`；受控非前台测试在 `_send` 前抛出 `PermissionError: 游戏窗口不在前台`。
- **错误闭环**：根因是 `action/__init__.py` 的 common 参数漏传安全配置，以及 `bootstrap.py` 未在 capture.open 后绑定窗口；两处修复后复跑通过。
- **安全证据**：本轮只运行 mock/受控测试，未连接真实游戏、未创建真实输入会话、未发送键鼠输入。
- **覆盖审计**：真实非战斗覆盖保持 2/6，`gate.passed=false`，安全修复不改变语料口径。
- **评分（满分 10）**：**9.5**。功能跑通（9.5）：配置和句柄均按契约传递；稳定（9.5）：156 项聚焦、912 项全量通过；可复用（9）：默认栈集中接线；报错闭环（10）：失败测试先复现再修复。
- **现存问题**：chest/farming 完成语义、farming 奖励弹窗重复计数、真实覆盖 2/6 和四任务真实闭环仍未解决。下一轮修正完成语义。

## 轮次 179：chest/farming 完成语义与奖励计数

- **任务**：预算耗尽不再伪装成任务成功；farming 奖励弹窗重复帧只计一次；chest 默认有界目标与评测口径统一。
- **编码**：chest 子目标只按实际开箱数判定，探索预算耗尽抛 `TaskTimeoutError`，默认 `max_chests_per_run=10`，无 `chests_total` 时按配置目标完成；farming 子目标与 `is_complete` 只认正配额，时间/体力耗尽抛 `TaskTimeoutError`，采集计数移到 `parse_progress` 并用 `_counted_harvest` 去重。
- **失败测试**：首轮 `4 failed`，复现预算被当成功和采集不计数；随后 dialog 回归暴露未启动任务 `_t0=0` 被误判超时，`1 failed, 15 passed`。
- **修正后测试**：聚焦 `18 passed in 0.35s`，Ruff `All checks passed!`；全量 `920 passed in 138.77s (0:02:18)`。
- **合成 e2e**：chest 首次因默认目标 200 与评测目标 10 不一致，在 470 步预算耗尽后失败；统一目标后复跑 `success/254 步/10 箱`。farming `success/365 步/6 击杀/9 采集`。两条均为模板+OCR、NN 关闭、seed=0。
- **错误闭环**：chest 完整异常为 `TaskTimeoutError: 探索预算耗尽：已开启 12/? 个宝箱`；根因是旧逻辑靠预算结束掩盖 200/10 目标不一致。统一默认目标并复跑通过。farming `_t0=0` 回归通过启动状态判断修复。
- **安全证据**：只运行合成环境和单元测试，未连接真实游戏、未发送键鼠输入。
- **覆盖审计**：真实非战斗覆盖保持 2/6，`gate.passed=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：预算与配额语义分离，chest/farming e2e 均通过；稳定（9.5）：18 项聚焦、920 项全量通过；可复用（9）：统一完成/超时/去重模式；报错闭环（9.5）：失败测试、e2e 目标不一致和 `_t0` 回归均修复复跑。
- **现存问题**：真实覆盖仍 2/6，四任务真实闭环未验证；`pynvml` FutureWarning 仍存在。下一阶段转向真实语料采集与标注，不再扩展合成任务规则。

## 轮次 180：真实观察帧导入器

- **任务**：把只读任务观察报告中的真实帧安全导入 corpus、JSONL 和 UINet 数据集，不把 fixture 或未知帧当真实样本。
- **编码**：新增 `scripts/import_real_observation_frame.py`，校验报告模式、`capture_source=real_window`、`real_game_connected=true`、无输入证据、逐帧路径/SHA-256、`known=true`、标签一致和严格 16:9；发布时保留来源报告哈希、观察 attempt/confidence 和 `verified_read_only_observation` teacher。
- **测试**：覆盖成功发布、报告模式/来源/输入拒绝、标签不一致、未知帧和哈希篡改；聚焦 `13 passed in 4.96s`，Ruff `All checks passed!`；全量 `929 passed in 182.95s (0:03:02)`。
- **真实导入**：第 177 轮 `frame_001.png` 以 `light_cone_detail` 导入，`imported=1/loadable=true/train_items=1/val_items=0`，来源 SHA-256 `e4676697...` 与报告一致。
- **模型边界**：部署模型 21 类中不存在 `light_cone_detail`，本轮未训练、未更新权重；新增样本标记为 `extended_real_corpus`，不自动计入六目标覆盖。
- **错误闭环**：本轮测试、真实导入、Ruff 和全量回归均一次通过，无运行时报错。
- **安全证据**：只处理既有真实观察报告，`real_game_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false`。
- **覆盖审计**：六目标仍为 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.0）：真实样本已导入且可加载，但模型标签尚未适配；稳定（9.5）：13 项聚焦、929 项全量通过；可复用（9.5）：通用观察报告导入入口；报错闭环（10）：无运行错误。
- **现存问题**：真实覆盖仍 2/6、四任务真实闭环未验证、`light_cone_detail` 尚未进入部署模型。下一轮由用户手动切换到缺失目标界面，再走只读采集/确认/导入。

## 轮次 181：真实拒绝帧人工复核队列

- **任务**：目标捕获未命中时，把真实拒绝帧结构化保存到待人工复核队列，不自动标标签、不写 corpus/dataset、不计覆盖。
- **编码**：新增 `scripts/queue_real_target_rejections.py`，校验 `read_only_target_capture`、无输入证据、逐帧路径/SHA-256；按 SHA-256 跨报告去重复制帧，记录 OCR、NN、候选、语义匹配、目标标签和来源报告哈希，状态固定为 `pending_review`。
- **测试**：覆盖成功入队、报告内去重、跨次运行去重、哈希篡改、输入行为和错误报告模式；聚焦 `5 passed in 0.12s`，Ruff `All checks passed!`；全量 `934 passed in 230.77s (0:03:50)`。
- **真实探测**：当前窗口两帧分别为 `interact_prompt/known=false/conf=0.3684` 和 `unknown/known=false/conf=0.3465`，四个缺失目标 semantic_match 均为 false，`captured=false/stop_reason=attempt_limit`。
- **真实入队**：两张帧进入 `review_queue`，`added=2/pending_review=2/coverage_counted=false/dataset_imported=false`，来源报告 SHA-256 `a0b2f4f4...`。
- **错误闭环**：目标捕获退出码 1 是未命中目标的预期负例，不是运行异常；复核队列测试和真实入队均一次通过。
- **安全证据**：探测与入队均未创建输入控制器、未发送键鼠输入；队列不发布训练数据。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.3**。功能跑通（9.0）：真实拒绝帧已可复核，但尚未人工标注；稳定（9.5）：5 项聚焦、934 项全量通过；可复用（9.5）：通用目标捕获报告入口；报错闭环（10）：无运行错误。
- **现存问题**：待复核帧尚无人工标签，六目标覆盖仍 2/6，四任务真实闭环未验证。下一轮先人工复核这两帧，再决定是否导入扩展语料。

## 轮次 182：拒绝帧人工复核落盘

- **任务**：提供显式人工复核入口，按 SHA-256 给待复核真实帧写入标签和复核人，不自动发布语料/数据集。
- **编码**：新增 `scripts/review_real_target_rejection.py`，校验清单模式、标签格式、复核人非空和目标帧存在；`pending_review` 才允许更新，已 reviewed 的同标签幂等，不同标签拒绝覆盖；原子写回 `review_manifest.json`。
- **测试**：覆盖成功复核、非法标签、未知 SHA、已复核冲突、同标签幂等和证据字段保留；聚焦 `5 passed in 0.08s`，Ruff `All checks passed!`；全量 `939 passed in 223.60s (0:03:43)`。
- **真实队列副本验证**：复制第 181 轮清单后，以 `label=dialog/reviewer=test_harness` 落盘成功，状态 `reviewed`、`dataset_imported=false`；原始清单 SHA-256 校验 `OK`，两条记录仍为 `pending_review`。
- **错误闭环**：测试、真实副本复核、Ruff 和全量回归均一次通过，无运行时报错。
- **安全证据**：复核只改清单元数据，不创建输入控制器、不发送键鼠输入、不写 corpus/dataset、不计覆盖。
- **覆盖审计**：六目标仍 2/6，`gate.passed=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.0）：复核落盘可用，但真实队列尚未人工确认；稳定（9.5）：5 项聚焦、939 项全量通过；可复用（9.5）：通用清单复核入口；报错闭环（10）：无运行错误。
- **现存问题**：原始两张帧仍待人工复核，六目标覆盖仍 2/6，四任务真实闭环未验证。下一轮实现 reviewed 帧的安全导入入口。

## 轮次 183：已复核拒绝帧安全导入

- **任务**：只允许 `reviewed + human_label + reviewer` 的真实拒绝帧发布 corpus/JSONL/UINet dataset，pending_review 不得导入。
- **编码**：新增 `scripts/import_reviewed_target_rejection.py`，校验清单模式、复核状态、标签、复核人、无输入证据、帧 SHA-256 和严格 16:9；非空数据集拒绝覆盖；发布后回写 `dataset_imported/import_report/imported_at`，重复导入幂等。
- **测试**：覆盖成功发布、pending 拒绝、哈希篡改、输入行为、非法标签、重复导入和非空数据集保护；聚焦 `7 passed in 3.05s`，Ruff `All checks passed!`；全量 `946 passed in 242.76s (0:04:02)`。
- **真实队列副本导入**：第 182 轮测试复核的 `dialog` 帧成功导入，`imported=1/loadable=true/labels=[dialog]`，来源 SHA-256 `1c3141b2...` 与报告一致；原始待复核清单 SHA-256 校验 `OK`，两条记录仍 pending_review。
- **数据集口径**：`labels.csv` 的 split 是导出元数据；UiDataset 实际使用分层划分，因此单样本报告为 `train_items=0/val_items=1`，不是导入失败。
- **错误闭环**：测试、真实副本导入、Ruff 和全量回归均一次通过，无运行时报错。
- **安全证据**：导入只处理既有真实帧和复核元数据，未连接游戏、未创建输入控制器、未发送键鼠输入；`coverage_scope=extended_real_corpus`。
- **覆盖审计**：六目标仍 2/6，`gate.passed=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.0）：真实帧已可导入，但复核来自测试副本而非真实人工确认；稳定（9.5）：7 项聚焦、946 项全量通过；可复用（9.5）：通用复核清单导入入口；报错闭环（10）：无运行错误。
- **现存问题**：原始两张帧仍待人工复核，扩展样本尚未进入部署模型，六目标覆盖仍 2/6，四任务真实闭环未验证。下一轮为复核队列增加标签建议，仍需人工确认。

## 轮次 184：复核帧标签建议

- **任务**：根据复核队列已保存的 OCR/NN 证据生成 `proposed_label/proposal_reason`，仅供人工复核参考，不自动写入 `human_label`、不导入、不计覆盖。
- **编码**：新增 `scripts/suggest_target_rejection_labels.py`，用完整 OCR 关键词组合识别 dialog/interact_prompt 及七个常见界面，记录命中词和可选 NN Top 佐证；只处理 `pending_review`，原子写回清单并输出独立报告。
- **测试**：覆盖 dialog/interact_prompt、完整界面语义、无证据、已复核跳过、单 SHA 选择和人工字段保护；聚焦 `12 passed in 0.09s`，Ruff `All checks passed!`；全量 `958 passed in 209.88s (0:03:29)`。
- **真实队列副本**：两张真实帧均得到 `proposed_label=dialog`，理由均为 `ocr:enter/ocr:旁听/ocr:与同伴们商讨对策`；`selected=2/proposed=2`，两条仍为 `pending_review/human_label=null`。原始清单 SHA-256 校验 `OK`。
- **错误闭环**：测试、真实副本建议、Ruff 和全量回归均一次通过。覆盖报告在工具预览中显示乱码，但 UTF-8 解码与 U+FFFD 计数均为 0，确认是显示问题而非文件损坏，无需改源码。
- **安全证据**：未连接游戏、未创建输入控制器、未发送键鼠输入、未训练模型、未发布 corpus/dataset；`coverage_counted=false/dataset_imported=false`。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.0）：真实两帧均生成可解释建议，但仍需人工确认；稳定（9.5）：12 项聚焦、958 项全量通过；可复用（9.5）：通用清单入口且支持单帧选择；报错闭环（10）：无运行错误，显示乱码经字节级检查排除。
- **现存问题**：原始两张帧仍待人工复核，扩展样本尚未进入部署模型，六目标覆盖仍 2/6，四任务真实闭环未验证。下一轮把已存在的真实 `task_menu` 模板接入 ScreenGraph/DailyTask，并只验证只读导航语义。

## 轮次 185：真实任务菜单接入 ScreenGraph/DailyTask

- **任务**：把已验证的真实 `task_menu` 模板接入界面图和每日任务入口，只读确认“手机菜单→任务页→返回”，不添加未验证的每日实训跳转。
- **编码**：`scripts/build_screen_graph.py` 新增 `task_menu` 真实节点、`phone_menu.click_btn_tasks_real` 主动边和 `task_menu.key_esc` 返回边；`DailyTask` 在实训子目标下优先使用原训练入口，缺失时打开真实任务菜单，进入任务页后返回 WAIT 并提示人工操作。生成器同时纳入既有 OCR 语义/排斥组和真实锚点，避免重建时丢失手工增强。
- **测试**：新增节点/入口/返回/无未验证边/模板识别/OCR 语义/任务决策/生成器保护测试；聚焦 `112 passed in 72.67s`，扩展聚焦 `117 passed/1 failed`，修复后相关 `14 passed in 13.54s`，Ruff `All checks passed!`；全量 `966 passed in 176.99s (0:02:56)`。
- **真实回放**：第 130 轮前后帧离线回放为 `phone_menu/known=true/conf=0.892` 与 `task_menu/known=true/conf=1.0`；任务按钮分数 `0.98406`、任务页标题分数 `0.99703`，OCR 命中“任务/全部任务”。未连接游戏、未创建输入控制器、未发送键鼠输入。
- **错误闭环 1**：首批聚焦测试 2 失败，一个是测试夹具只有 OCR 坐标却断言模板中心，另一个是单独“前往”把活动页误判为每日实训；补真实入口 TemplateHit，移除泛关键词“前往”但保留完整语义组 `每日实训+前往`，复跑通过。
- **错误闭环 2**：生成器把带时间戳的真实模板按无后缀路径检查，产生缺失警告；改为通过 AssetStore 索引解析路径，最终日志 `全部锚点模板文件齐全`。
- **错误闭环 3**：真实回放发现重建图丢失既有 OCR 语义组，手机菜单退化为 unknown；将语义/排斥组纳入生成源并加回归测试，复跑恢复 `phone_menu/known=true`。
- **错误闭环 4**：首次全量 `3 failed, 963 passed`，失败为真实 world/interact_prompt/map 锚点和“星轨航图”关键词丢失；新增 `REAL_ANCHORS` 与 map 关键词，并让 mock 判别力审计跳过 `real/` 锚点，避免真实锚点被误判为动态区域。
- **错误闭环 5**：真实锚点恢复后，地图 OCR 单标题仍被自动 required-anchor 否决；为 map 增加 `星轨航图+传送`、`星轨航图+导航` 两组完整语义，保留 required-anchor 对普通弱证据的拒绝。
- **安全证据**：`task_menu` 没有 `daily_training` 直达边；DailyTask 在该页只返回 WAIT。回放报告 `input_controller_created=false/keyboard_mouse_input_sent_to_game=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.2**。功能跑通（9.0）：真实任务页已接入并可识别，但每日实训入口仍未验证；稳定（9.5）：966 项全量通过；可复用（9.5）：生成器、只读回放脚本和回归测试可复用；报错闭环（9.5）：五类实测回归均定位、修复并复跑。
- **现存问题**：任务页当前分类、每日实训真实入口和四任务真实闭环仍未验证。下一轮使用已有分类选中态模板做只读分类识别，不点击、不把分类识别当作实训入口。

## 轮次 186：真实任务页分类只读识别

- **任务**：使用已有真实模板和标题 OCR，只读识别任务页当前分类；低置信、多分类歧义或缺少任务页标题时拒绝猜测。
- **编码**：新增 `astralpilot/perception/task_menu.py`，前四类使用 `tab_01_selected_real` 至 `tab_04_selected_real`，第五类“冒险任务”使用精确标题 OCR；要求任务页标题“任务”达到阈值。新增 `scripts/verify_task_menu_categories.py`，支持重复 `--frame name=path` 并输出逐帧分数、来源、哈希和安全标志。
- **测试**：覆盖五类正例、低模板分、低标题分、多选中态歧义、冒险任务缺少任务页标题、无证据、非法阈值和无输入标志；聚焦 `12 passed in 0.06s`，Ruff `All checks passed!`；全量 `978 passed in 201.37s (0:03:21)`。
- **真实回放**：五张历史真实帧全部命中预期分类：全部任务 `0.98179`、开拓任务 `0.98581`、开拓续闻 `0.98304`、同行任务 `0.98246`、冒险任务 `0.99508`；前四类来源为 selected 模板，冒险任务来源为标题 OCR。
- **错误闭环**：本轮测试、真实回放、Ruff 均一次通过，没有运行时报错。
- **安全证据**：未连接游戏、未创建输入控制器、未发送键鼠输入、未训练模型、未计覆盖、未导入数据集。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.5**。功能跑通（9.5）：五类真实帧全部识别正确且 fail-closed；稳定（9.5）：12 项聚焦、978 项全量通过；可复用（9.5）：分类器与验证脚本可复用；报错闭环（10）：本轮无运行错误。
- **现存问题**：分类识别尚未接入只读任务观察报告；每日实训真实入口和四任务真实闭环仍未验证。下一轮把分类结果接入观察报告，不增加点击动作。

## 轮次 187：任务页分类接入只读观察报告

- **任务**：把任务页当前分类、置信度、来源和证据写入逐帧观察报告，并记录分类变化；不改变任务进度、不增加点击动作。
- **编码**：`classify_task_menu` 支持直接消费观察器的模板/OCR 字典；`observe_real_task.py` 在 task_menu 已知帧写入 `task_menu_category`，标题 OCR 限定在左上角 ROI，避免列表内容中的分类词干扰；时间线新增 observed/changed/cleared 事件。任务页图节点加入四个 selected 锚点和五组分类语义，移除只匹配“全部任务”的 required-anchor。
- **测试**：覆盖五类写入、其他/未知帧不写分类、分类变化时间线、列表 OCR 干扰、歧义拒绝和图生成器分类识别；聚焦 `67 passed in 3.37s`，Ruff `All checks passed!`；全量 `988 passed in 150.49s (0:02:30)`。
- **真实回放**：五张历史真实帧在完整观察报告中依次为 `all_tasks/exploration/continuation/companion/adventure`，置信度 `0.98179/0.98581/0.98304/0.98246/0.99859`；前四类来源 selected 模板，冒险任务来源标题 OCR。时间线记录 1 次 observed 和 4 次 changed。
- **错误闭环 1**：首次真实观察只有首帧 task_menu known，且首帧分类因“全部任务”与列表“冒险任务”同时命中而 unknown；根因是整屏 OCR 未限定标题区域。修复为标题 ROI 过滤，复测五帧分类全对。
- **错误闭环 2**：其他四类未被感知为 task_menu；根因是 `real/task_menu/title_real` 模板包含“全部任务”，required-anchor 否决了其他分类。修复为 selected 模板锚点+五组 OCR 语义、移除 required-anchor，重新生成图后五帧全部 known。
- **错误闭环 3**：首次全量 `1 failed, 987 passed`，失败为旧测试仍断言 required-anchor 存在；代码已按真实分类语义移除该约束。更新测试为 `required_anchors == []`，聚焦复跑 67 项通过。
- **安全证据**：观察报告 `input_controller_created=false/keyboard_mouse_input_sent=false`，分类事件 `input_sent=false`；未连接真实游戏、未训练模型、未计覆盖、未导入数据集。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：真实五帧分类全部进入观察报告和时间线；稳定（9.5）：67 项聚焦、988 项全量通过；可复用（9.5）：分类器与观察器解耦；报错闭环（9.0）：三处实测问题均修复复跑。
- **现存问题**：每日实训真实入口和四任务真实闭环仍未验证。下一轮只读定位手机菜单“指南”入口，不点击、不把定位结果当作已进入每日实训。

## 轮次 188：手机菜单“指南”入口只读定位

- **任务**：从真实手机菜单帧定位“指南”入口的中心、矩形和 OCR 证据；低置信、语义组不完整或多候选时拒绝，不点击、不计入语料覆盖。
- **编码**：新增 `astralpilot/perception/phone_menu.py::locate_guide_entry`，要求“指南+导航+任务”三项目均达到 `min_ocr_score=0.90`，兼容 `Perception` 与观察器字典；中心采用半入舍入。新增 `scripts/verify_phone_guide_entry.py`，对固定手机菜单 ROI 运行 RapidOCR、原子写 JSON，并保留图片 SHA-256 与无输入标志。
- **依赖与入口**：复用项目现有 `numpy/opencv-python/rapidocr-onnxruntime`，无新增包；入口为 `python scripts/verify_phone_guide_entry.py --image <真实帧> --out-report <报告.json>`。测试入口为 `python -m pytest -o addopts='' -q tests/test_phone_menu_guide.py`。
- **真实回放**：第 130 轮手机菜单帧识别出“指南”矩形 `[1320,784,44,25]`、中心 `(1342,797)`、置信度 `0.99992`；上下文为“指南 0.99992 / 导航 0.99975 / 任务 0.99755”。报告 `passed=true`，未连接真实游戏。
- **测试**：9 项聚焦测试覆盖真实坐标、低置信、上下文缺失、多候选、其他已知界面、unknown 完整语义、`Perception` 对象、无输入/无覆盖标志和非法阈值；最终 `9 passed in 0.04s`，Ruff `All checks passed!`；全量 `997 passed in 146.65s (0:02:26)`。
- **错误闭环**：首次聚焦测试 `2 failed, 7 passed`，期望中心 `(1343,797)`、实际 `(1342,797)`；根因是 Python 银行家舍入把 `1342.5` 变为 `1342`。将中心计算改为 `int(x + w / 2 + 0.5)` 与 `int(y + h / 2 + 0.5)`，复跑 9 项全过，真实帧坐标同步为 `(1342,797)`。初始日志为 GBK，保留原文件并生成 UTF-8 副本。工件校验器曾误要求 result 子对象包含顶层安全字段，按各层契约修正后 51 项校验全过。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`。退出码 1 是缺失真实目标帧的设计门禁，不是脚本异常；本轮定位结果 `coverage_counted=false`，未伪造覆盖提升。
- **安全证据**：`real_game_connected=false/input_controller_created=false/keyboard_mouse_input_sent_to_game=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.5**。功能跑通（9.5）：真实帧返回唯一入口和完整证据；稳定（9.5）：9 项聚焦、997 项全量与 Ruff 通过；可复用（9.5）：定位器支持两类输入且验证脚本可参数化；报错闭环（10）：舍入错误已修复并复跑。
- **现存问题**：尚未进入“星际和平指南”页，未定位其内部每日实训入口；六目标真实覆盖仍 2/6，四任务真实闭环均未验证。下一轮先只读审计历史真实帧中是否存在指南页候选，不新增点击动作。

## 轮次 189：历史真实帧指南页候选 OCR-only 审计

- **任务**：复用第 167 轮历史真实全帧批次，只读查找“星际和平指南”页候选；不重跑模板/NN/融合，不连接游戏、不发送输入、不计覆盖。
- **编码**：新增 `scripts/audit_guide_page_frames.py`，支持从历史审计报告的 `inputs` 读取根路径，复用既有全帧发现/解码和 SHA-256 去重；RapidOCR 单引擎跨帧复用，逐帧保存文本、分数、矩形、哈希和分类。`strong` 要求“星际和平指南”与“每日实训/活跃度/领取奖励”同时达到阈值；仅标题或“每日实训+辅助词”为 `semantic_only`；普通手机菜单“指南+每日实训”拒绝。
- **依赖与入口**：复用现有 `numpy/opencv-python/rapidocr-onnxruntime`，无新增包；入口为 `python scripts/audit_guide_page_frames.py --source-report <历史报告.json> --out <报告.json>`，可重复 `--source-report`，也可用 `--root`。
- **批次盘点**：两份第 167 轮报告共 37 个根路径，发现 214 个文件、158 个唯一帧、56 个重复帧，与历史审计批次一致。
- **测试**：13 项聚焦覆盖强候选、仅标题、无标题 daily 组合、手机菜单拒绝、低分拒绝、SHA 去重、逐帧 OCR 保留、坏帧隔离、来源报告、CLI、完整异常安全标志和非法参数；相关历史审计回归共 21 项通过，Ruff `All checks passed!`；全量 `1010 passed in 209.37s (0:03:29)`。
- **真实审计**：158 帧全部执行 OCR，`invalid_frames=0`，`strong=0/semantic_only=0/rejected=158`，候选 0，耗时 `486310.484ms`。`audit_passed=true` 表示审计完成，`gate.passed=false` 表示没有强候选，二者没有混用。
- **错误闭环 1**：首次聚焦测试在收集阶段报 `SyntaxError: unterminated string literal`，位置为测试第 122 行 `second = tmp_path /second"`；补全引号并清理未用导入/冗余断言后，12 项测试通过。
- **错误闭环 2**：独立审查发现 CLI 异常 JSON 缺少连接、训练、覆盖、导入 4 个安全标志；补齐 6 项并新增异常输出测试，最终 13 项聚焦通过。空 OCR 但 OCR 调用计数确实增加时仍按无候选处理，不把正常空结果误判为运行失败。
- **错误闭环 3**：最终工件校验先误用连接字段名触发 `KeyError: game_window_connected`，随后发现 README 缺少第 189 轮实测结论；按报告/摘要各自契约修正校验器并补齐 README 后，63 项工件校验全过。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`；本轮候选审计 `coverage_counted=false`。
- **安全证据**：`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent_to_game=false/model_trained=false/coverage_counted=false/dataset_imported=false`；158 帧逐帧路径/哈希/OCR 结构校验 5359 项通过。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：158 帧审计完成并明确无候选；稳定（9.5）：13 项聚焦、21 项相关、1010 项全量通过；可复用（9.5）：来源报告输入、逐帧 OCR 证据和 SHA 去重可复用；报错闭环（9.0）：语法错误和审查发现的安全标志缺口均修复复跑。
- **现存问题**：历史真实工件中没有指南页候选，仍需用户手动切换到指南页后做严格只读捕获；六目标真实覆盖和四任务真实闭环仍未完成。下一轮实现指南页严格语义只读捕获，不自动点击。

## 轮次 190：指南页严格语义只读捕获

- **任务**：新增 `guide_page` 只读捕获目标；用户手动打开“星际和平指南”，标题与“每日实训/活跃度/领取奖励”任一主词必须同帧、逐条 OCR 且分数均达到 0.90，才允许保存。普通手机菜单、任务页、低分或跨条拼接拒绝。
- **编码**：`capture_real_target.py` 新增 `guide_page` 严格语义匹配，`custom_keywords` 不能绕过；捕获报告保留完整 OCR 分数/矩形。`build_screen_graph.py` 新增无主动动作的 `guide_page` 节点，OCR 语义组驱动融合；`phone_menu↔guide_page` 仅保留 `manual_only` 被动 WAIT 边，节点 `actionable=false`。新增 `verify_guide_page_capture.py` 离线回放门禁。
- **依赖与入口**：无新增包；捕获入口为 `python scripts/capture_real_target.py --label guide_page --out-dir <目录> --max-attempts 6 --interval-seconds 2`；验证入口为 `python scripts/verify_guide_page_capture.py --image <真实帧> --out-report <报告.json> --expect reject|capture`。
- **测试**：覆盖强语义、标题不足、实训词不足、手机菜单拒绝、低 OCR 分、跨条拼接、自定义关键词绕过、其他 screen_id、图节点无主动动作、manual_only 标签、OCR 融合、daily_training 否决和验证器期望；指南捕获 17 项、daily 语义 9 项、相关图/捕获回归 31 项通过，Ruff `All checks passed!`；全量 `1025 passed in 163.52s (0:02:43)`。
- **真实负例**：第 130 轮手机菜单帧回放为 `phone_menu/known=true/conf=0.7382/semantic_match=false/would_capture=false`；任务页帧为 `task_menu/known=true/conf=1.0/semantic_match=false/would_capture=false`。均未创建输入控制器、未发送键鼠、未计覆盖。
- **合成正例**：明确标记 `fixture=true` 的中文指南页图片经真实 RapidOCR＋融合后为 `guide_page/known=true/conf=0.892/semantic_match=true/would_capture=true`；只证明功能链路，不计真实语料覆盖。
- **错误闭环 1**：首次图生成退出 1，日志显示 `guide_page` 无可达边；根因是只观察节点没有边。加入 `manual_only` 被动 WAIT 双向转移后重新生成，关键业务路径保持通过。
- **错误闭环 2**：独立审查指出语义匹配未校验 OCR 分数且可跨文本拼接；新增逐条精确匹配和 0.90 门禁，并补低分/跨条测试。标题＋任一主词是本轮明确契约，不改为四词同时 AND。
- **错误闭环 3**：审查发现被动边生成丢 `tags`；在生成器复制 `tags` 并新增 `phone_menu.manual_open_guide` 标签测试。
- **错误闭环 4**：完整聚焦测试中指南页 OCR 组被判为 `daily_training`；根因是 daily_training 也配置了“星际和平指南＋每日实训/活跃度”，同分时先匹配。将这两组从 daily_training 移至 guide_page，并更新 YAML 往返测试后重新生成图。
- **错误闭环 5**：复核及合成正例均发现标题与“每日实训＋活跃度”同时出现时 daily_training 仍因自身组合同分；为 daily_training 增加高置信“星际和平指南”OCR 否决组，指南页保持不可主动动作。最终合成正例复跑为 guide_page/would_capture=true。
- **覆盖审计**：六目标仍 2/6，`login/main_menu/daily_training/mail` 缺失，`gate.passed=false`；`guide_page` 不属于六目标，本轮 `coverage_counted=false`。
- **安全证据**：报告和验证器均为 `real_game_connected=false/input_controller_created=false/keyboard_mouse_input_sent_to_game=false/model_trained=false/coverage_counted=false/dataset_imported=false`；合成正例明确 `fixture=true` 且不计真实覆盖。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：严格语义、真实负例和合成正例均符合预期；稳定（9.5）：17 项指南、9 项 daily、31 项相关和 1025 项全量通过；可复用（9.5）：捕获器、图节点和离线验证器可复用；报错闭环（8.5）：连通性、分数/拼接、tags、语义冲突和否决问题均修复复跑，但本轮改动轮次较多。
- **现存问题**：尚无真实指南页正例，需用户手动打开后捕获；六目标真实覆盖和四任务真实闭环仍未完成。下一轮把 `guide_page` 接入 GUI 目标采集页，保持只读捕获。

## 轮次 191：GUI 目标采集页接入 guide_page

- **任务**：把第 190 轮严格只读捕获的 `guide_page` 接入现有 GUI 目标采集页；用户手动切换游戏界面，助手只截图、识别、保存证据，不发送键鼠输入。
- **编码**：`target_capture.py` 下拉框新增“星际和平指南”，采集路径区明确“语料导入：禁用（guide_page 不计六目标覆盖）”，采集成功后预检/导入按钮保持禁用，两个导入入口再次 fail-closed。新增 `select_target()` 供启动脚本复用；`run_gui.py` 新增 `--target`，选择目标时自动打开目标采集页。
- **依赖与入口**：无新增包；可见复现入口为 `python scripts/run_gui.py --mock --target guide_page`；offscreen 验证入口为 `python scripts/verify_gui_guide_page_capture.py`；测试入口为 `python -m pytest -o addopts='' -q tests/test_gui_target_capture.py`。
- **测试与静态检查**：GUI 聚焦 `30 passed in 7.00s`，Ruff `All checks passed!`；全量 `1028 passed in 147.68s (0:02:27)`，日志 `data/reports/iteration191_gui_guide_page_capture/full_pytest.log`。
- **可见 Windows 实测**：`--target guide_page` 启动后，系统可访问性树确认目标采集页打开、下拉框显示“星际和平指南”、预检/导入按钮均 disabled、路径区显示“不计六目标覆盖”；截图 `visible_guide_selected_os.png` 已视觉确认。报告 `visible_gui_report.json` 记录 `input_controller_created=false/keyboard_mouse_input_sent_to_game=false/coverage_counted=false/dataset_imported=false`。
- **offscreen 实测**：注入合成成功采集后 `selected_target=guide_page/semantic=true/preflight_enabled=false/import_enabled=false`，页面与主窗口截图均保存；该合成帧不计真实覆盖。
- **错误闭环 1**：Windows 自动化对 Qt 弹出菜单的多次点击/键盘操作未提交选择；改用项目自身可复现的 `--target guide_page` 启动参数，并用系统可访问性树验证实际控件状态，不向游戏发送输入。
- **错误闭环 2**：`python scripts/run_gui.py --help` 首次中文输出乱码；根因是 `argparse` 在 `ensure_utf8_stdio()` 之前执行。将 stdio 初始化移到参数解析前，复跑帮助输出中文正常。
- **错误闭环 3**：首次覆盖审计使用不存在的 `data/real_frames`，完整错误为 `FileNotFoundError: 输入路径不存在: D:\xiix\data\real_frames`；改用现有四个 manifest 后审计成功，`records_seen=10/valid_real_records=2/targets_covered=2/targets_missing=4/errors=0`，`gate.passed=false`，退出码 1 为预期 fail-closed 门禁。
- **覆盖审计**：`world/map` 已覆盖，`login/main_menu/daily_training/mail` 仍缺失；`guide_page` 不属于六目标，本轮 `coverage_counted=false`。报告 `data/reports/iteration191_gui_guide_page_capture/real_coverage.json`。
- **安全证据**：可见与 offscreen 报告均未创建输入控制器、未发送真实键鼠、未训练模型、未导入数据集、未计覆盖。
- **评分（满分 10）**：**9.1**。功能跑通（9.5）：GUI 目标、安全提示、导入禁用和启动预选均实测通过；稳定（9.5）：30 项聚焦、1028 项全量、Ruff 和两类 GUI 验证通过；可复用（9）：`select_target` 与 `--target` 可复现任意目标；报错闭环（8.5）：菜单自动化、中文编码和审计路径问题均已修复复跑，但可见选择路径经过一次替代方案切换。
- **现存问题**：尚无真实指南页正例，需用户手动打开后捕获；六目标真实覆盖仍 2/6；四任务真实闭环和部署模型真实泛化仍未完成。下一轮应优先采集真实指南页正例并验证严格门禁，不自动点击游戏。

## 轮次 192：真实指南页采集窗口缺失 fail-closed 报告

- **任务**：执行真实 `guide_page` 只读采集，并把“游戏窗口未启动”这一外部前置错误转成明确、可机器判断的报告契约。
- **编码**：`capture_real_target.py` 初始化 `game_window_connected=false`，`capture.open()` 成功后置为 `true`；捕获 `GameWindowNotFoundError` 时写入 `stop_reason=window_not_found` 与 `next_action=请先启动《崩坏：星穹铁道》`，其他异常写入 `stop_reason=error`。不改变严格 OCR 语义门禁，不创建输入控制器。
- **依赖与入口**：无新增依赖；入口为 `python scripts/capture_real_target.py --label guide_page --out-dir <目录> --max-attempts 3 --interval-seconds 1 --reuse-engine`。
- **首次真实实测**：Windows 当前窗口列表没有《崩坏：星穹铁道》；捕获退出码 1，报告 `captured=false/attempts=[]/error_type=GameWindowNotFoundError`，错误为 `未找到游戏窗口（关键字=None）。请先启动《崩坏：星穹铁道》。`
- **修正后真实实测**：同一命令复跑，报告新增 `game_window_connected=false/stop_reason=window_not_found/next_action=请先启动《崩坏：星穹铁道》，再重新运行只读采集。`；仍为零帧、零语料、零输入。
- **测试与静态检查**：新增窗口缺失、成功连接和普通感知异常测试；捕获聚焦 `23 passed in 3.04s`，相关回归 `70 passed in 9.17s`，Ruff `All checks passed!`；全量 `1029 passed in 152.40s (0:02:32)`。
- **覆盖与安全**：未生成 corpus/dataset，六目标真实覆盖保持 2/6；`input_controller_created=false/keyboard_mouse_input_sent=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**8.9**。功能跑通（9）：窗口缺失被明确拒绝并给出下一步；稳定（9.5）：23 项聚焦、70 项相关、1029 项全量通过；可复用（9）：所有真实目标捕获共用连接状态与错误契约；报错闭环（8.5）：外部游戏未启动无法在本轮消除，但报告根因、动作和复跑结果已闭环。
- **现存问题**：游戏窗口未启动，真实指南页正例仍未采集；六目标覆盖和四任务真实闭环仍未完成。下一轮需用户先启动游戏并手动打开指南页，再执行同一只读采集命令。

## 轮次 193：真实样本逐标签评测与真实界面图接线修正

- **任务**：新增离线真实语料评测器，对现有 world/map/light_cone_detail/dialog 真实帧运行模板、OCR、UINet 与融合，输出逐帧预测、known、置信度、耗时和逐标签汇总。
- **编码**：新增 `scripts/evaluate_real_samples.py`，校验 manifest、SHA-256、严格 16:9，排除 fixture/重复/跨标签冲突；复用 `RealPerceptionRunner`，支持可选 `--min-known-rate` 门禁，报告原子写入。新增 `tests/test_evaluate_real_samples.py` 5 项测试。
- **首轮真实实测**：4 帧全部加载，`screen_match=2/known_match=2`；world/map 正确，light_cone_detail→dialog，dialog→interact_prompt。逐帧证据保存在 `report_before_graph_fix.json`。
- **根因与修正**：`RealPerceptionRunner` 只加载 `assets/screens/screens.yaml`，漏掉第 171 轮 `real_light_cone_detail.yaml`；改为加载 `assets/screens/*.yaml`，并在真实感知测试中断言该文件被加载。
- **二次真实实测**：同一四帧复跑 `screen_match=3/known_match=3`；world/map/light_cone_detail 正确，dialog 仍为 interact_prompt。后续第 194 轮复核 JSON 确认 dialog OCR 文本正常，此前“乱码”是终端打印编码误判；真正根因是 dialog 节点缺少 OCR 语义组。
- **测试与静态检查**：评测聚焦 `5 passed in 2.18s`，相关回归 `14 passed, 100 deselected in 3.02s`，Ruff `All checks passed!`；全量 `1034 passed in 147.49s (0:02:27)`。
- **错误闭环 1**：首轮聚焦测试 `AssertionError: runner should not be constructed`；根因是无效帧验证前就构造感知 runner。改为首张有效帧通过后再延迟构造，复跑 5 项通过。
- **错误闭环 2**：Ruff `F401 pytest imported but unused`；删除未使用导入后 `All checks passed!`。
- **覆盖与安全**：评测不写 corpus/dataset，六目标真实覆盖保持 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：四帧评测与逐标签报告完整；稳定（9.5）：5 项聚焦、14 项相关、1034 项全量通过；可复用（9.5）：通用 manifest 评测与可选门禁；报错闭环（8.5）：两项测试/静态错误和真实图接线问题均修复复跑，但 dialog OCR 乱码仍未解决。
- **现存问题**：真实 dialog 帧仍误判为 interact_prompt；每标签仅 1 帧，不能据此声称泛化能力。下一轮优先做 dialog 帧 OCR 预处理/语义鲁棒性单项验证，并先排除终端编码显示造成的误判。

## 轮次 194：dialog OCR 变体验证与语义组接线修正

- **任务**：对真实 dialog 帧做有界 OCR 变体验证，定位 `interact_prompt` 误判根因并修复，不降低全局阈值。
- **编码**：新增 `scripts/verify_dialog_ocr_variants.py`，比较 16 个全屏/ROI/`none/auto/binarize`/2x 放大变体；逐项保存 OCR 文本、分数、矩形、语义组和耗时。新增 `tests/test_dialog_ocr_variants.py` 7 项测试。
- **变体实测**：16/16 变体运行成功，3 个变体语义命中；最佳 `full_binarize` 命中“我如何遇到你的父亲+与同伴们商讨对策”和 `Enter+旁听`，14 条文本，耗时 2385.18ms。ROI 变体均未命中。
- **误判纠正**：直接读取 JSON 确认 OCR 文本一直是正常中文；此前“OCR 乱码”来自终端打印编码，不是模型输出。真正根因是 `dialog` 节点没有 `ocr_semantic_groups`。
- **生产修正**：`build_screen_graph.py` 为 dialog 增加 `[Enter,旁听]` 与 `[自动,加速]` 两组，重新生成 `screens.yaml`；图仍为 26 节点、153 边、47 被动边、602 可达路径，强连通校验通过。
- **二次真实评测**：同一四帧从 `known_match=3/4` 提升到 `4/4`；world/map/light_cone_detail/dialog 全部正确，dialog `known=true/confidence=0.892`，平均置信度 0.87245，平均耗时 2635.23ms。
- **测试与静态检查**：聚焦 `7 passed in 3.90s`，相关 `25 passed in 2.79s`，Ruff `All checks passed!`；全量 `1041 passed in 151.54s (0:02:31)`。
- **错误闭环 1**：Ruff `F401 unittest.mock.Mock imported but unused`；删除未使用导入后复跑通过。
- **错误闭环 2**：第 193 轮“dialog OCR 乱码”结论被 JSON 原文推翻；根因是终端编码显示误判加 dialog 语义组缺失。已修正文档并补齐生产语义组，四帧复跑 4/4。
- **覆盖与安全**：不写 corpus/dataset，六目标真实覆盖保持 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.3**。功能跑通（9.5）：16 变体验证、语义组接线和四帧 4/4 均通过；稳定（9.5）：7 项聚焦、25 项相关、1041 项全量通过；可复用（9.5）：变体验证器和通用语义组可复用；报错闭环（9）：未使用导入、误判结论和真实功能缺口均修复复跑。
- **现存问题**：每标签仅 1 张真实帧，不能声称泛化；真实指南页正例仍未采集；四任务真实闭环未完成。下一轮需用户启动游戏并手动打开真实指南页后执行只读采集。

## 轮次 195：dialog/light_cone_detail 历史真实候选只读审计

- **任务**：在现有历史真实截图中只读挖出更多 dialog 与 light_cone_detail 正例候选，不自动导入、不连接游戏、不发送键鼠输入。
- **编码**：新增 `scripts/audit_dialog_lightcone_frames.py`，复用 SHA-256 去重、严格 16:9 帧校验、`RealPerceptionRunner` 和原子报告；逐条 OCR 语义组满足才进入 strong，融合已知且标签一致才计强候选。新增 `tests/test_audit_dialog_lightcone_frames.py` 6 项测试。
- **真实审计实测**：214 文件、158 唯一帧、56 重复、158 帧审计、0 坏帧；dialog strong=14/semantic_only=0/rejected=144，light_cone_detail strong=20/semantic_only=0/rejected=138；`wall_ms=465649.75`。
- **候选视觉检查**：生成并逐图查看 `dialog_candidates.jpg` 与 `light_cone_detail_candidates.jpg`；14 张均为对话场景，20 张均为光锥详情页，未发现邻近界面冒充。该检查由助手完成，不等于用户人工确认，也不等于语料导入。
- **测试与静态检查**：聚焦 `6 passed in 3.93s`，相关 `28 passed in 2.77s`，Ruff `All checks passed!`；全量 `1047 passed in 147.14s (0:02:27)`。
- **错误闭环 1**：CLI 聚焦测试 `KeyError: 'input_controller_created'`；根因是 mock 审计结果缺少安全字段。CLI 发布边界改为强制重写安全字段，复跑 6 项通过。
- **错误闭环 2**：Ruff `F401 pathlib.Path imported but unused`；删除未使用导入后 `All checks passed!`。
- **工件校验闭环**：校验器首跑把字符串列表 `source_reports` 当作对象，报 `TypeError: string indices must be integers`；改为从摘要读取来源报告哈希后复跑。二次仅 `report:mode` 断言失败，根因是期望值写成 `read_only_dialog_lightcone_candidate_audit`，实际为 `read_only_dialog_lightcone_frame_audit`；修正后 `passed=true/checks=203/failed_checks=0`；补充校验器自身与校验报告哈希检查后，最终 `passed=true/checks=205/failed_checks=0`。
- **覆盖与安全**：候选仅写入报告与联系表，不写 corpus/dataset，六目标真实覆盖保持 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.4**。功能跑通（9.5）：158 帧审计和 34 个强候选均有原始证据；稳定（9.5）：0 坏帧，6/28/1047 项回归通过；可复用（9.5）：通用帧发现、OCR 证据与 fail-closed 分类可复用；报错闭环（9）：测试与静态错误均修复复跑。
- **现存问题**：候选尚未人工逐条确认或导入；审计 `465649.75ms` 说明离线历史挖掘成本较高；真实指南页正例、四任务真实闭环与模型标签适配仍未完成。下一轮只做候选人工复核/导入模块，不自动把候选当作已确认语料。

## 轮次 196：审计强候选不可变人工复核队列

- **任务**：把第 195 轮 34 个 strong 候选发布为待人工复核队列，保留原图、SHA-256、OCR/融合证据和 `pending_review` 状态；不写语料、不连接游戏、不发送输入。
- **编码**：新增 `scripts/queue_audited_candidates.py` 与 `tests/test_queue_audited_candidates.py`。只接受固定白名单语义组、有限置信度、严格 16:9、顶层/逐帧融合一致、逐条 OCR 分数与 `[x,y,w,h]` 矩形；复制临时文件后复验哈希和尺寸再原子落盘。
- **并发与不可变性**：首次发布使用跨进程文件锁；发布后清单不可变，重复运行只读去重，新增候选必须使用新 `out-dir`，从根上避免队列生成器覆盖后续人工复核。
- **真实队列实测**：`queued=34/pending_review=34`，dialog 14、light_cone_detail 20；`reviewed=0/human_label=null`，34 个副本哈希全部匹配且均为 1920×1080；首轮 `wall_ms=3045.409`。二次运行 `queued=0/duplicates=34/pending_review=34`、`wall_ms=255.008`，清单 SHA-256 前后均为 `99c494578b72b578b8fbdaeb59b869039c9028815dba368070cbb6009d4a810f`。
- **测试与静态检查**：聚焦 `19 passed in 0.70s`，相关 `42 passed in 3.29s`，Ruff `All checks passed!`；全量 `1066 passed in 157.31s (0:02:37)`；工件校验 `passed=true/checks=428/failed_checks=0`。
- **错误闭环 1**：首轮聚焦测试匹配“输入行为”但实际异常为“非只读行为或缺少安全证据”，`1 failed, 7 passed`；改用稳定字段名 `keyboard_mouse_input_sent` 后通过。
- **错误闭环 2**：加固后二次加载测试发现新记录漏写 `game_window_connected=false`，`13 passed, 1 failed`；补齐安全字段后 14 项通过。
- **错误闭环 3**：真实运行把 OCR `[x,y,w,h]` 误当 `[x1,y1,x2,y2]`，报 `ValueError: 候选 OCR 矩形无效`；读取原始 JSON 确认格式后修正边界计算，真实队列复跑成功。
- **错误闭环 4**：独立复审指出已发布清单可能被并发复核覆盖；改为首次发布后不可变，新增候选拒绝写入原目录，真实复跑清单字节不变。
- **错误闭环 5**：后置哈希比较命令漏 `import json`，报 `NameError`；补齐导入后确认 `manifest_unchanged=true`。
- **覆盖与安全**：未创建 corpus/dataset，六目标真实覆盖保持 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.2**。功能跑通（9.5）：34 条真实候选全部入队且哈希/尺寸/证据完整；稳定（9.5）：19/42/1066 项回归通过，真实复跑字节不变；可复用（9）：固定语义组、文件锁、不可变清单和副本复验可复用；报错闭环（8.5）：测试、安全字段、矩形格式、并发设计和探查命令错误均修复复跑，但本轮经历多轮边界修正。
- **现存问题**：34 条候选仍无用户人工标签或 reviewer；尚未实现独立复核产物和 controlled import；真实指南页正例、四任务真实闭环与模型标签适配仍未完成。下一轮只做审计候选人工复核落盘，不修改不可变队列。

## 轮次 197：审计候选独立人工复核落盘

- **任务**：读取第 196 轮不可变 `pending_review` 队列，把显式 `decision/label/reviewer` 写入独立复核产物；不修改原队列、不写语料、不连接游戏、不发送输入。
- **编码**：新增 `scripts/review_audited_candidate.py` 与 `tests/test_review_audited_candidate.py`。每队列固定写入 `data/review_decisions/<队列SHA256>.reviews.jsonl`，保存候选 OCR/NN/融合证据快照与 `decision_sha256`；加载时复验摘要、来源队列哈希、安全字段和候选快照。
- **发布安全**：使用跨进程文件锁、随机独占临时文件和原子替换；拒绝符号链接、冲突决定、非 pending 候选、帧哈希不符、队列解析快照不一致和提交前队列变化。
- **真实 test-only 实测**：对 dialog 候选 `ec22b7...` 写入 `accept/dialog/test-reviewer`，note 明确 `test-only validation; not user human confirmation`；首轮 `already_recorded=false/wall_ms=111.354`，次轮 `already_recorded=true`。固定文件仅 1 行，`decision_sha256=484518bac82b02c79b2496b674f8fd0451b290b6a76a5528c354c1ada102bd61`，原队列 SHA-256 前后均为 `99c494578b72b578b8fbdaeb59b869039c9028815dba368070cbb6009d4a810f`。
- **测试与静态检查**：聚焦 `20 passed in 0.50s`，相关 `51 passed in 3.49s`，Ruff `All checks passed!`；全量 `1086 passed in 154.66s (0:02:34)`；工件校验 `passed=true/checks=65/failed_checks=0`。
- **错误闭环 1**：首轮测试夹具使用占位 SHA-256，队列正确拒绝，`11 failed, 5 passed`；改为确定性 PNG 真实哈希后复跑。
- **错误闭环 2**：篡改帧被正确拒绝但测试匹配文本不一致，`15 passed, 1 failed`；改用实际异常关键词后通过。
- **错误闭环 3**：独立复审发现不同 `--out` 可产生冲突决定、固定临时名可跟随符号链接、`decision_sha256` 未验证；改为队列哈希固定路径、`mkstemp` 随机临时文件、拒符号链接和加载复验摘要。
- **错误闭环 4**：最终复审发现先哈希后解析存在竞态；改为同一字节快照计算哈希并解析，提交前逐字节比对，并新增解析快照/提交前变化测试。
- **覆盖与安全**：未创建 corpus/dataset，六目标真实覆盖保持 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/model_trained=false/coverage_counted=false/dataset_imported=false`。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：真实候选 test-only 决定落盘、摘要复验和原队列不变均通过；稳定（9.5）：20/51/1086 项回归通过；可复用（9）：固定路径、冲突拒绝、原子发布和快照校验可复用；报错闭环（8）：测试夹具、异常断言和多轮安全复审问题均修复复跑，但本轮边界修正较多。
- **现存问题**：唯一真实复核记录是 test-only，不是用户人工确认；34 条候选仍未受控导入；真实指南页正例、四任务真实闭环与模型标签适配仍未完成。下一轮只做已复核审计候选受控导入。

## 轮次 198：已复核审计候选事务导入

- **任务**：把显式 `accept/label/reviewer/decision_sha256` 的审计候选事务导入扩展 corpus/JSONL/UINet；test-only、未复核、冲突和篡改必须 fail-closed。
- **编码**：新增 `scripts/import_reviewed_audited_candidate.py` 与 `tests/test_import_reviewed_audited_candidate.py`。校验复核决定、队列字节快照、候选快照、原帧 SHA-256 和严格 16:9；使用全局导入锁、随机临时文件、原子替换和失败回滚；回执复验 capture/JSONL/dataset 哈希并支持幂等。
- **夹具成功实测**：临时队列与 `fixture-reviewer` 决定完成 corpus/JSONL/UINet 发布，`dataset.imported=1`、`UiDataset.dataset_check.loadable=true`；源队列与决定字节不变，第二次导入 `already_imported=true`。
- **真实 test-only 拒绝**：对第 197 轮真实 test-only 决定执行导入，退出码 1，异常为 `ValueError: test-only 复核决定不得导入真实语料`；`real_rejection/` 未创建，零 corpus/JSONL/dataset/回执。
- **测试与静态检查**：聚焦 `16 passed in 9.20s`，相关 `84 passed in 5.13s`，Ruff `All checks passed!`；全量 `1102 passed in 140.81s (0:02:20)`。
- **错误闭环 1**：首轮 `11 passed, 2 failed`；篡改帧测试匹配了错误中文短语，幂等测试把回执中的 dataset 报告对象误当路径字符串。改用实际异常关键词并新增 `dataset_path` 后通过。
- **错误闭环 2**：Ruff `F401 scripts.capture_real_checklist.write_report imported but unused`；删除未使用导入后通过。
- **错误闭环 3**：独立复审发现非空 JSONL 会被覆盖、回执不验产物哈希、`resolve()` 可能绕过符号链接检查且并发回滚可能影响他人目录；改为拒绝非空 JSONL、回执哈希复验、absolute+逐组件拒符号链接和全局导入锁，并新增对应测试。
- **复审状态**：最终独立复审调用被系统取消，未取得“无未解决高危问题”的独立结论；本轮不把取消当作审查通过，以 84 项相关、1102 项全量和工件校验作为当前证据。
- **覆盖与安全**：真实 test-only 决定零发布；夹具发布仅在 pytest 临时目录；未连接游戏、未创建输入控制器、未发送键鼠、未训练模型、未计六目标覆盖。
- **评分（满分 10）**：**8.8**。功能跑通（9.5）：夹具成功、回滚、幂等和真实 test-only 拒绝均通过；稳定（9.5）：16/84/1102 项回归通过；可复用（9）：决定/快照校验、事务发布和回执复验可复用；报错闭环（8）：测试、静态和三处复审问题已修复，但最终独立复审取消，安全确信度仍受限制。
- **现存问题**：唯一真实复核记录仍是 test-only，用户确认导入数为 0；34 条候选未导入生产语料；真实指南页正例、四任务真实闭环与模型标签适配仍未完成。下一轮接入 GUI 逐条复核与导入。

## 轮次 199：GUI 审计候选逐条复核与显式导入

- **任务**：在现有 GUI 中逐条展示审计候选原图、OCR/NN/融合证据和 `proposed_label`，要求用户显式输入 reviewer、标签与 accept/reject，再独立调用复核落盘和事务导入；不自动确认、不操作游戏。
- **编码**：新增 `astralpilot/gui/candidate_review.py`、`astralpilot/gui/pages/audited_candidates.py` 和三个 `AuditedCandidate*Worker`，主窗口注册第十页“候选复核”。加载时校验队列字节快照、逐帧 SHA-256、严格 16:9 和安全字段，并保存校验时 PNG 字节供预览，避免“看 B、导入 A”的路径重读竞态。
- **复核/导入门禁**：只允许 `dialog/light_cone_detail`；人工标签与建议不同必须填写备注。复核决定写到队列外固定 JSONL，accept 后才能第二次点击导入；test-only、reject、未复核和已冲突候选均禁用。导入 worker 统一补齐安全字段，页面复验 `dataset_imported=true`、未训练、未连接游戏、未发送输入、未计覆盖。
- **安全修正**：`review_audited_candidate.py` 增加逐组件符号链接拒绝，校验 manifest、REVIEW_ROOT、帧和决定路径；幂等返回补 `review_status`。`app.closeEvent` 在 worker 等待超时时忽略关闭，避免线程继续写入或退出崩溃。Fluent ComboBox 改为逐项 `setItemData`，保证 decision 值不是 `None`。
- **真实窗口实测**：启动 PySide6 真实 Windows 主窗口并切换到“候选复核”，加载第 196 轮 34 条候选；首条 `ec22b7...` 显示 test-only，`review_enabled=false/import_enabled=false`，原图、OCR、NN、sources 均已加载。源队列 SHA-256 保持 `99c494...810f`，复核决定字节不变，`forbidden_import` 未创建。截图见 `candidate_review_gui.png`、`candidate_review_form_gui.png`、`candidate_review_import_gui.png`。
- **测试与静态检查**：聚焦 `62 passed in 4.48s`，相关 `111 passed in 7.51s`，Ruff `All checks passed!`；全量 `1128 passed in 121.74s (0:02:01)`。
- **错误闭环 1**：首轮聚焦 `9 failed, 7 passed`。根因是 Fluent ComboBox 的 `addItem(text,userData)` 未保存 userData，导致 decision=None；改为 `setItemData`，并修正两处测试夹具解包和状态文案断言，复跑通过。
- **错误闭环 2**：二次聚焦 `4 failed, 12 passed`。根因是测试仍把 fixture 元组当页面对象，且状态刷新会用“已记录/已导入”覆盖过程文案；修正测试引用后 16 项通过。
- **错误闭环 3**：独立复审发现任意标签、预览路径重读、复核目录符号链接绕行、幂等状态缺失、关闭等待超时和 worker 完成竞态；逐项修复并新增标签、字节快照、符号链接、幂等状态与安全字段测试。二次复审进一步发现 `tasks.worker` 8 秒等待返回值被忽略且 `diagnostic.map_worker` 漏入统一等待清单；改为全部 worker 统一等待并在超时时 `event.ignore()`，新增两类关闭超时测试，最终三组聚焦 62 项通过。
- **错误闭环 4**：真实窗口验证脚本首次报 `ModuleNotFoundError: No module named 'astralpilot'`；根因是深层脚本直接执行时项目根目录不在 `sys.path`。导入前加入根路径后复跑成功。
- **工具限制**：Computer Use 窗口状态捕获等待超时并被取消，未取得可访问性树结论；改用项目脚本在真实 Windows 窗口中加载页面、读取控件状态并保存窗口截图，不把超时当作验证通过。
- **覆盖与安全**：未提交任何真实人工决定、未导入生产语料、未连接游戏、未创建输入控制器、未发送键鼠、未训练模型、未计六目标覆盖；真实覆盖仍 2/6。
- **评分（满分 10）**：**9.0**。功能跑通（9.5）：34 条候选加载、证据展示、test-only 禁用和源文件不变均实测；稳定（9）：62/111/1128 项回归与 Ruff 通过；可复用（9）：加载器、worker 和既有复核/导入 API 可复用；报错闭环（8.5）：ComboBox、测试夹具、脚本路径和六项复审问题均修复复跑，但 Computer Use 状态捕获超时，未获得系统可访问性树证据。
- **现存问题**：用户确认导入数仍为 0；34 条候选未进入生产语料，部署模型仍不支持两个扩展标签；六目标真实覆盖仍 2/6，四任务真实闭环未完成。下一轮需用户在 GUI 逐条确认候选，再做真实逐标签召回/OOD 评估。

## 轮次 200：已复核候选导入结果评测

- **任务**：新增已复核审计候选导入评测器，只消费显式 accept 且非 test-only 的事务回执；fixture 默认排除，零真实导入必须 fail-closed。
- **编码**：新增 `scripts/evaluate_reviewed_candidate_imports.py` 与 `tests/test_evaluate_reviewed_candidate_imports.py`。扫描 `import-root/imports/*/receipt.json`，从 JSONL meta 找到独立决定文件，复验 decision/queue/capture/JSONL/dataset 哈希；复用 `evaluate_samples/summarize` 逐帧运行真实感知，输出逐标签 screen/known 匹配、预测分布和描述性 OOD。
- **门禁**：坏回执、跨标签冲突、帧感知错误或可选 `min_known_rate` 不达标都使 `evaluation_passed=false`；`real_evaluation_passed` 仅在至少一条非 fixture 样本且评测通过时为 true，CLI 退出码只认该字段。test-only 永不进入样本；fixture 由导入器写入结构化 `meta.fixture/receipt.fixture`，只有 `--allow-fixtures` 才评测且 `coverage_counted=false`，不再依赖 reviewer/note 文本猜测。
- **夹具实测**：1920×1080 临时 accept 导入回执通过哈希复验和逐帧评测；`fixture_samples=1/real_samples=0/evaluation_passed=true`，screen/known 匹配率 1.0，OOD 均值 0.4；默认不带 `--allow-fixtures` 时该夹具被排除。
- **真实零导入实测**：默认 `data/reviewed_candidate_imports` 扫描到 0 回执、0 样本，报告 `status=no_user_confirmed_imports/evaluation_passed=false/real_evaluation_passed=false`，CLI 退出码 1；未连接游戏、未发送输入、未训练模型、未计覆盖。
- **测试与静态检查**：聚焦 `15 passed in 2.69s`，相关 `61 passed in 4.25s`，Ruff `All checks passed!`；全量 `1143 passed in 123.05s (0:02:03)`。
- **错误闭环 1**：Ruff 报 `F401 collections.Counter imported but unused`；删除未使用导入后通过。
- **错误闭环 2**：首轮聚焦 `7 passed, 2 failed`，帧评测报 `ValueError: 截图分辨率过小: 320x180`；根因是夹具分辨率低于现有 `read_frame` 门禁。改为 1920×1080 并同步 manifest 尺寸后 9 项通过。
- **错误闭环 3**：独立复审发现 fixture 仅靠 reviewer/note 文本判定、纯夹具 CLI 可返回 0、回执未完整复验队列/JSONL 链、capture 路径与 manifest 唯一性不足、冲突检测晚于 fixture 过滤。修复为结构化 fixture 标记、CLI 只认真实评测通过、完整队列/决定/标签/来源哈希复验、capture 目录与 manifest 唯一匹配、先冲突后过滤；新增对应回归后 15 项聚焦、61 项相关和 1143 项全量通过。
- **覆盖与安全**：夹具结果不计真实覆盖；真实目录零导入，六目标覆盖仍 2/6；`game_window_connected=false/input_controller_created=false/keyboard_mouse_input_sent=false/model_trained=false/coverage_counted=false/dataset_imported=false/corpus_created=false`。
- **评分（满分 10）**：**8.7**。功能跑通（9）：回执复验、夹具评测和真实零导入门禁均通过；稳定（9）：9/55/1137 项回归和 Ruff 通过；可复用（9）：复用既有真实感知与汇总接口；报错闭环（8.5）：未使用导入和夹具分辨率问题已修复复跑，但真实逐标签性能仍为 0 样本，不能给出真实准确率。
- **现存问题**：用户确认导入数仍为 0，无法产出真实 dialog/light_cone_detail 逐标签召回与 OOD；部署模型仍不支持两个扩展标签，六目标覆盖仍 2/6，四任务真实闭环未完成；独立复审发现的问题已修复，但未进行第二轮独立清洁复审。下一轮需用户先在 GUI 逐条确认候选，再运行同一评测器。

## 轮次 201：真实帧 NN 分层指标与 fail-closed 评测契约

- **任务**：把同一组四个冻结真实帧的融合结果与 NN 结果分开计量，输出逐类 precision/recall、混淆矩阵、top-label Brier、10-bin ECE 和 OOD 开集拒识；同时修复完成审计可接受 fixture、缺模型、漏评帧、极端数值和伪造 NN 摘要的问题。
- **编码**：扩展 `scripts/evaluate_real_samples.py` 的 `summarize_nn`，支持集只来自一致模型元数据；空 labels、NaN/Inf、越界概率、非法 known/OOD 记录 `prediction_error` 并排除分类、校准和 OOD 分母。`scripts/evaluate_user_screenshot_imports.py` 新增 `nn_summary/nn_evaluation_passed`，融合与 NN 阈值同时通过才允许真实评测通过。`scripts/audit_objective_completion.py` 要求生产模型存在、感知非 fixture、覆盖全部去重导入帧和批次，并从帧级数据重算融合与 NN 摘要。
- **真实 pilot**：`evaluation_hardened_final.json`；融合 4/4，NN 支持类别 top-1 0/3；混淆为 world→dialog、map→unknown、dialog→interact_prompt；Brier 0.397428、ECE 0.58725；unsupported light_cone_detail 开集拒识 1/1。4 帧均为有效 NN 输出，0 error；ONNX、PT 标签来源与 OOD 工件 SHA-256 已逐帧绑定，生产对齐探针与审计独立重放 4/4 通过。该结果只作为负基线，不代表泛化。
- **审计隔离**：`passing_real_evaluations=[]`；pilot 标记 `nn_summary_recomputed=true`、`independent_evaluation=false`。真实独立语料仍只有 2 个 pHash 组、8 个目标覆盖 0，用户确认真实导入为 0。
- **测试**：最终硬化聚焦 85 项通过；handoff 22 项通过；Ruff 通过。最终硬化复核与最新代码全量回归待回填。
- **独立复审**：第一轮发现 1 高 3 中，第二轮发现 1 高 2 中，第三轮发现 0 高 2 中，第四轮发现 0 高 2 中，第五轮发现 0 高 2 中，第六轮发现 0 高 3 中，均已修复并补负对照；最终硬化复核进行中。
- **安全**：未连接游戏、未创建输入控制器、未发送键鼠、未训练或部署模型、未创建语料、未计真实覆盖；保持 learning-first。
- **评分**：9.2/10。功能跑通 9，稳定性 9，可复用性 9，错误闭环 9.5；未给真实模型泛化、真实任务闭环或总目标完成打分。
- **下一步**：等待用户提供独立真实批次并明确确认导入，冻结测试集后运行融合与 NN 双阈值评测；不得重做本 pilot 管线或把 4 帧结果当作真实模型通过。

## 当前状态快照（截至本文件最后更新）

| 项 | 状态 |
|---|---|
| 单元测试 | **最终硬化前最近一次：1509 项收集，4 skipped、0 failed，退出码 0**（`python -m pytest -q`）；最终硬化后的全量回归待重跑 |
| 合成环境自检 | 24 界面×3 分辨率、黄金路径 6 scenario 全通关；小地图几何双约定（north-up/heading-up）均过 |
| UINet 自检 | smoke：闭集 acc 1.0 / 开集 AUROC 1.0 / CUDA P50 9.55ms（`python scripts/smoke_uinet.py`） |
| 已部署 UINet（轮次 22） | 2241 图训练；val acc 0.93902 / macro-F1 0.97334 / mAP 0.99029；开集 AUROC 1.0 / FPR95 0.0；`model_versions=1` |
| 界面图 | 26 节点、153 条边、47 条被动边、602 条可达路径；真实 task_menu 与不可主动动作的 guide_page 节点已接入（190 轮运行日志） |
| e2e 可复现性 | **repeat20 10/10、同种子×2 一致**（north-up chest 5 种子；`e2e_baseline_chest_repeat20_1794767162.json`） |
| e2e 基线（模板+OCR） | **4/4 通过、screen_acc 1.0**（daily 50/main_story 87/chest 254（10 箱）/farming 365；chest/farming 当前报告 `data/reports/iteration179_completion_semantics/`） |
| e2e 神经网络路径 | **4/4 通过、screen_acc 1.0**（轮次 22 新模型后重跑：daily 50/87/356/365；`run_1795488193384376500_q3mk81es/nn`） |
| 回归锁定门禁 | `regression_test.py --both --lock-baseline` **passed=True**（轮次 22；daily 49→50 归因于 bugfix5 完成判定修复，环境真值不变） |
| 自我训练闭环 | **首次真实完成并接受**；81 伪标签、2241 图、5275.92s、`model_versions=1`、pending=0（轮次 22） |
| JSONL 标注导入 | **已实现并实测**；SHA-256/图片/标签校验、fixture 默认排除、同帧去重与冲突拒绝、原子发布、`UiDataset --check`；真实 battle 1 张，三份同帧导出去重为 1 张（轮次 137，`data/reports/iteration137_jsonl_dataset/`） |
| JSONL → train | **已接通并实测**；48 张合成基础图 + 1 张真实 battle，合并 49 张，1 轮 CPU 训练产出 5 个模型文件；坏 JSONL 不启动训练（轮次 138，`data/reports/iteration138_jsonl_train/`） |
| capture-only 真实帧导入 | **已实现并实测**；真实 world 帧进入 manifest/JSONL/UINet 数据集，感知回放为 world（轮次 139，`data/reports/iteration139_real_world_sample/`） |
| 已验证真实截图归一化 | **已实现并实测**；1365×768 真实地图帧校验后缩放为 1920×1080，感知回放为 map（轮次 140，`data/reports/iteration140_real_map_sample/`） |
| 有界只读目标捕获 | **已实现并实测**；known+置信度门禁拒绝“背包光锥→main_menu”误标，6 次复测未发布语料（轮次 141，`data/reports/iteration141_real_main_menu_sample/`） |
| 目标 OCR 语义门禁 | **已实现并实测**；真实背包/地图/世界不匹配，mock main_menu/login 正例命中；4 次真实捕获全部拒绝（轮次 142，`data/reports/iteration142_target_semantics/`） |
| 多目标只读捕获 | **已实现并实测**；daily_training/mail 6 次真实采样全部 known=false 且语义不匹配，未发布语料，覆盖保持 2/6（轮次 143，`data/reports/iteration143_real_target_sample/`） |
| OCR 语义组融合 | **已实现并实测**；真实 phone_menu known=true/confidence=0.892，背包 known=false；修复实训文案子串误触发 interact_prompt，基线/NN 四任务均 4/4（轮次 144，`data/reports/iteration144_ocr_fusion_summary.json`） |
| 目标捕获报告导入 | **已实现并实测**；校验只读模式、manifest、SHA-256、严格 16:9 与语义证据后发布 JSONL/训练集；真实未捕获报告拒绝且无发布物，覆盖保持 2/6（轮次 145，`data/reports/iteration145_target_import/`） |
| mail OCR 语义组 | **已实现并实测**；五组完整语义可在 NN 拒识时提供强证据，mock mail 候选分 3.1068→3.2482，NN daily 50 步/100% 识别，真实光锥/背包负例不命中（轮次 146，`data/reports/iteration146_mail_semantics/`） |
| daily_training OCR 语义组 | **已实现并实测**；真实 mock OCR + 强制 NN 拒识对照由 unknown 变为 daily_training/known=true，NN daily 50 步/100% 识别，真实 phone_menu/battle 负例不命中（轮次 147，`data/reports/iteration147_daily_semantics/`） |
| main_menu OCR 语义组 | **已实现并实测**；真实 mock OCR + 强制 NN 拒识对照由 unknown 变为 main_menu/known=true，NN daily 50 步/100% 识别，真实 battle 负例不命中（轮次 148，`data/reports/iteration148_main_menu_semantics/`） |
| login OCR 语义组 | **已实现并实测**；完整语义组可在 required-anchor 缺失时提供强证据，普通关键词仍被否决；受控对照由 unknown 变为 login/known=true，NN daily 50 步/100% 识别（轮次 149，`data/reports/iteration149_login_semantics/`） |
| GUI 目标采集 | **已实现并实测**；第九页支持四目标只读采集、预览、融合结果和独立导入，10 项 GUI 测试、九页冒烟、截图与 772 项回归通过；未发送输入（轮次 150，`data/reports/iteration150_gui_target_capture/`） |
| 目标采集取消 | **已实现并实测**；stop_event 支持尝试前/等待中取消，GUI 停止与关闭窗口均请求停止；真实窗口 1 次尝试后取消且无 corpus（轮次 151，`data/reports/iteration151_capture_cancel/`） |
| 目标导入回滚 | **已实现并实测**；非空数据集提前拒绝，失败恢复 manifest/JSONL/报告并清理新 corpus/dataset，重复 capture 保留（轮次 152，`data/reports/iteration152_import_rollback/`） |
| 目标导入预检 | **已实现并实测**；只读报告数据集/路径/重复 capture/标签冲突，`--preflight-only` 不写发布物（轮次 153，`data/reports/iteration153_import_preflight/`） |
| GUI 导入预检门禁 | **已实现并实测**；采集后必须先只读预检，通过后才启用导入；17 项 GUI 测试、截图、九页冒烟与 794 项回归通过（轮次 154，`data/reports/iteration154_gui_import_preflight/`） |
| 目标采集 NN 证据 | **已实现并实测**；报告保留 nn/sources/reason/candidates/model/timing，GUI 显示 NN/OOD/model/Top labels；真实报告字段已验证（轮次 155，`data/reports/iteration155_nn_evidence/`） |
| 离线任务进度快照 | **已实现并实测**；task_snapshot/task_snapshots 输出 progress、子目标状态与完成度；真实帧 complete=false/required_completed=1/10（轮次 156，`data/reports/iteration156_task_snapshot/`） |
| 只读任务观察器 | **已实现并实测**；跨帧聚合 progress/子目标，支持 fixture/真实窗口、上限与取消；真实单帧 complete=false/required_completed=1/10（轮次 157，`data/reports/iteration157_task_observer/`） |
| GUI 任务观察器 | **已实现并实测**；目标采集页支持四任务参数、开始/停止、完成度与子目标摘要；真实 GUI 单帧 complete=false/0/10（轮次 158，`data/reports/iteration158_gui_task_observer/`） |
| GUI 多帧只读观察 | **已实现并实测**；验证脚本支持任意帧数/间隔，真实三帧哈希不同、聚合 0/10、未发送输入（轮次 159，`data/reports/iteration159_gui_multi_frame/`） |
| 观察子目标 fail-closed | **已实现并实测**；界面型子目标需 known=true 且 screen_id 匹配，真实未知帧不再误报完成（轮次 160，`data/reports/iteration160_fail_closed_observer/`） |
| 观察诊断时间线 | **已实现并实测**；逐帧保存 OCR/NN/OOD/DRY-RUN 摘要，时间线记录屏幕、进度、子目标与重复帧变化；最终真实八帧 7 个屏幕事件、0 个进度事件、全部 known=false（轮次 161，`data/reports/iteration161_observer_timeline/`） |
| main_menu 覆盖层否决 | **已实现并实测**；完整背包/光锥 OCR 排斥组否决 main_menu/stamina_farm，NN 兜底不能绕过；受控 case 由 main_menu/known=true 变为 unknown/known=false，真实第 5/7 帧回放保持未知（轮次 162，`data/reports/iteration162_main_menu_overlay_veto/`） |
| GUI veto 明细 | **已实现并实测**；worker/捕获报告传播 state_candidates 与 vetoed，画面识别和目标采集页显示排斥证据；真实第 5/7 帧均显示 main_menu OCR 排斥组（轮次 163，`data/reports/iteration163_gui_veto_evidence/`） |
| 目标采集静态帧宽限 | **已实现并实测**；API/CLI/GUI 支持 static_frame_limit，默认 3；迟到目标在 3 张相同帧后捕获，真实六帧 unknown 走满 attempt_limit（轮次 164，`data/reports/iteration164_target_static_grace/`） |
| 采集实时进度 | **已实现并实测**；回调经 Qt Signal 更新尝试次数、场景、known、置信度、重复帧和当前帧预览；真实 GUI 首次事件显示 1/4（轮次 165，`data/reports/iteration165_capture_live_progress/`） |
| 采集报告回放 | **已实现并实测**；progress_events 原子持久化，CLI 校验顺序、attempt 对应关系和帧路径；真实 4 事件全部回放且帧存在（轮次 166，`data/reports/iteration166_capture_report_replay/`） |
| 历史真实目标候选审计 | **已实现并实测**；排除 fixture/标注/裁剪后按 SHA-256 去重，158 个唯一真实帧全部审计，四目标均无 strong/semantic 候选，未发布语料（轮次 167，`data/reports/iteration167_missing_target_artifact_audit/`） |
| 可复用真实感知 | **已实现并实测**；RealPerceptionRunner 复用资产/图/模板/OCR/NN/状态估计器，122 帧审计提速 1.68 倍，12 帧同帧对照提速 1.91 倍且输出零差异（轮次 168，`data/reports/iteration168_reusable_perception/`） |
| 观察器跨帧复用 | **已实现并实测**；每帧新引擎/估计器但共享资产/模板/OCR/NN，6 帧真实序列提速 1.36 倍且输出一致，GUI 真实三帧确认 reuse_engine=true（轮次 169，`data/reports/iteration169_observer_engine_reuse/`） |
| 目标采集跨帧复用 | **已实现并实测**；capture API/CLI/GUI 共享重组件，6 帧真实序列提速 1.38 倍且采集感知字段零差异，GUI 真实四帧确认 reuse_engine=true（轮次 170，`data/reports/iteration170_target_capture_engine_reuse/`） |
| 真实光锥详情识别 | **已实现并实测**；独立 real YAML 节点+完整 OCR 语义组，使真实帧 unknown→light_cone_detail/known=true，GUI 观察一致（轮次 171，`data/reports/iteration171_real_light_cone_detail/`） |
| 只读任务建议 | **已实现并实测**；light_cone_detail 生成手动返回手机/背包建议，写入逐帧报告并在 GUI 显示，input_sent=false（轮次 172，`data/reports/iteration172_readonly_task_suggestion/`） |
| 建议时间线 | **已实现并实测**；相邻帧比较 suggestion，真实序列 raised→cleared，GUI 连续帧只记录一次 raised（轮次 173，`data/reports/iteration173_suggestion_timeline/`） |
| GUI 建议计数 | **已实现并实测**；摘要显示 raised/cleared/changed 计数，真实 GUI 两帧显示出现1/消失0/变化0（轮次 174，`data/reports/iteration174_gui_suggestion_counts/`） |
| GUI 建议明细 | **已实现并实测**；显示 attempt/kind/message，最多 6 条并标注总数；真实 GUI 显示 #1 suggestion_raised，visible=true（轮次 175，`data/reports/iteration175_gui_suggestion_details/`） |
| 任务感知只读建议 | **已实现并实测**；按 daily 聚合子目标提示手动下一步，真实 world/map 均提示返回主界面，光锥详情特例保持（轮次 176，`data/reports/iteration176_task_aware_suggestions/`） |
| 主线只读建议 | **已实现并实测**；真实 map→world 产生 enter_world→advance_story_chapter，GUI 主线观察 0/4（轮次 177，`data/reports/iteration177_main_story_suggestions/`） |
| 真实前台守卫接线 | **已实现并实测**；require_foreground 传入控制器，capture.open 后绑定 target_hwnd，非前台拒绝发送（轮次 178，`data/reports/iteration178_foreground_guard_wiring/`） |
| 完成语义修正 | **已实现并实测**；预算耗尽报 TaskTimeoutError，chest 默认 10 箱，farming 奖励按访问去重；chest 254/farming 365 步通过（轮次 179，`data/reports/iteration179_completion_semantics/`） |
| 真实观察帧导入 | **已实现并实测**；校验真实窗口/known/SHA-256/无输入，1 张 light_cone_detail 进入扩展语料与数据集，模型标签未适配（轮次 180，`data/reports/iteration180_real_observation_import/`） |
| 真实拒绝帧复核队列 | **已实现并实测**；2 张 unknown/interact_prompt 真实帧按 SHA-256 去重入队，保存 OCR/NN/语义证据，不自动标标签（轮次 181，`data/reports/iteration181_missing_target_probe/`） |
| 拒绝帧人工复核落盘 | **已实现并实测**；显式 label/reviewer 更新清单，已复核标签不可覆盖；真实队列副本验证 dialog 落盘且原清单未变（轮次 182，`data/reports/iteration182_rejection_review/`） |
| 已复核拒绝帧导入 | **已实现并实测**；强制 reviewed/human_label/reviewer/SHA-256/无输入，真实 dialog 帧进入扩展 corpus/JSONL/dataset（轮次 183，`data/reports/iteration183_reviewed_rejection_import/`） |
| 复核帧标签建议 | **已实现并实测**；OCR/NN 证据生成 proposed_label/proposal_reason，真实两帧均建议 dialog 且仍 pending_review/human_label=null，原清单未变（轮次 184，`data/reports/iteration184_rejection_label_suggestions/`） |
| 真实任务菜单接入 | **已实现并实测**；task_menu 节点、手机菜单任务入口和 Esc 返回边接入 ScreenGraph/DailyTask，真实前后帧识别为 phone_menu/task_menu，任务页保持 WAIT（轮次 185，`data/reports/iteration185_task_menu_integration/`） |
| 任务页分类只读识别 | **已实现并实测**；前四类 selected 模板与冒险任务标题 OCR 五帧全对，低置信/歧义拒绝，978 项全量通过（轮次 186，`data/reports/iteration186_task_menu_categories/`） |
| 分类接入观察报告 | **已实现并实测**；逐帧 task_menu_category 与 observed/changed/cleared 时间线，真实五帧五类全对，988 项全量通过（轮次 187，`data/reports/iteration187_task_menu_observer/`） |
| 手机菜单指南入口定位 | **已实现并实测**；完整 OCR 语义组、低置信/多候选拒绝，真实帧中心 `(1342,797)`、置信度 0.99992，9 项聚焦与 997 项全量通过；未点击、未计覆盖（轮次 188，`data/reports/iteration188_phone_guide_entry/`） |
| 历史指南页候选审计 | **已实现并实测**；OCR-only 扫描 158 个唯一真实帧，逐帧保存 OCR/分数/矩形/SHA-256，强候选 0、语义候选 0、坏帧 0，未发送输入、未计覆盖（轮次 189，`data/reports/iteration189_guide_page_audit/`） |
| 指南页严格只读捕获 | **已实现并实测**；guide_page 节点无主动动作，标题+任一实训主词逐条 OCR≥0.90 才捕获，真实手机菜单/任务页均拒绝，未发送输入、未计覆盖（轮次 190，`data/reports/iteration190_guide_page_capture/`） |
| GUI 指南页只读采集 | **已实现并实测**；目标采集页新增 guide_page，预检/导入按钮和语料路径均禁用，`--target guide_page` 可见窗口与 offscreen 验证通过，未发送输入、未计覆盖（轮次 191，`data/reports/iteration191_gui_guide_page_capture/`） |
| 真实捕获窗口缺失契约 | **已实现并实测**；游戏窗口未启动时报告 `game_window_connected=false/stop_reason=window_not_found/next_action`，成功连接后为 true，其他异常为 error；真实复跑零帧零语料，未发送输入（轮次 192，`data/reports/iteration192_real_guide_page_capture/`） |
| 真实样本逐标签评测 | **已实现并实测**；校验 manifest/SHA-256/16:9，输出逐帧与逐标签预测；修正 RealPerceptionRunner 漏加载真实界面 YAML 后，同一四帧从 2/4 提升到 3/4（轮次 193，`data/reports/iteration193_real_sample_evaluation/`） |
| dialog OCR 变体与语义组 | **已实现并实测**；16 个变体 3 个语义命中，确认 OCR 文本正常；补齐 dialog `Enter+旁听`/`自动+加速` 语义组后，同一四帧从 3/4 提升到 4/4（轮次 194，`data/reports/iteration194_dialog_ocr_variants/`） |
| dialog/光锥历史候选审计 | **已实现并实测**；214 文件去重为 158 帧，0 坏帧；dialog strong=14、light_cone_detail strong=20，联系表视觉检查通过，候选未导入且未计覆盖（轮次 195，`data/reports/iteration195_dialog_lightcone_audit/`） |
| 审计候选人工复核队列 | **已实现并实测**；34 个 strong 候选发布为不可变 `pending_review`（dialog 14/light_cone_detail 20），0 人工标签；副本哈希/尺寸/OCR/融合证据全通过，复跑 34 条去重且清单字节不变（轮次 196，`data/reports/iteration196_audited_candidate_review_queue/`） |
| 审计候选独立复核落盘 | **已实现并实测**；显式 decision/label/reviewer 写入队列哈希固定 JSONL，证据快照与 decision_sha256 可复验；真实 test-only 决定幂等，原 34 条队列哈希不变（轮次 197，`data/reports/iteration197_audited_candidate_review/`） |
| 已复核候选事务导入 | **已实现并实测**；夹具 corpus/JSONL/UINet 发布、回滚与幂等回执通过，真实 test-only 决定退出码 1 且零发布；源队列/决定不变（轮次 198，`data/reports/iteration198_reviewed_candidate_import/`） |
| GUI 候选复核与导入 | **已实现并实测**；第十页逐条显示 34 条候选原图/OCR/NN/融合证据，显式 reviewer/label/decision 后独立导入；test-only 禁用、标签/备注门禁、校验时字节快照、符号链接拒绝和关闭等待通过。真实窗口源队列/决定不变，零发布、零输入（轮次 199，`data/reports/iteration199_gui_candidate_review/`） |
| 已复核候选导入评测 | **已实现并实测**；回执/决定/队列/帧/JSONL/dataset 哈希复验，显式 accept 才评测，fixture/test-only 不计真实覆盖；夹具逐帧评测通过，真实默认目录 0 回执 fail-closed（轮次 200，`data/reports/iteration200_reviewed_import_evaluation/`） |
| 小地图约定/校准 | north-up 与 heading-up 均在线判别成功；转向校准 samples 26–43、ppd≈6.2–6.3（heading-up 对照 chest 5/5） |
| GUI | 可见 Windows 主窗口已启动；daily/main_story/chest/farming 四类 mock 任务均从 GUI 实测成功，任务页支持 mock 连续 N 步截图→识别→决策→MockController，显示前后帧、模板/OCR/NN/融合证据和逐步历史，并可在动作前安全停止，历史自动保存为带 SHA-256 的 JSON，并可在任务页列出、只读加载回放、按行查看单步详情及前后帧画面；“识别诊断”支持选图、只读截图、模板/OCR/UINet/融合、标注 PNG、DRY-RUN 决策和 JSON 报告；真实模式支持只读预检、截图预览、诊断回写、NN/OOD 门禁、拒识帧入队；标注页显示 sidecar 证据、预填候选主界面并保存带拒识元数据的 human 标注；运行记录页显示待处理标注列表、来源/界面筛选、拒识证据、单条帧/完整元数据预览和筛选 JSONL 导出（`data/reports/iteration42_diagnostic_report_gui.png`、`data/reports/iteration48_nn_evidence_reject/diagnostic_gate.png`、`data/reports/iteration50_labeling_evidence/labeling_queue.png`、`data/reports/iteration51_human_label_fixed/labeling_saved.png`、`data/reports/iteration52_experience_labels_fixed/experience_pending_labels.png`、`data/reports/iteration53_experience_detail/experience_label_detail.png`、`data/reports/iteration54_experience_export_fixed/experience_export.png`、`data/reports/iteration55_mock_step_fixed/mock_step_success.png`、`data/reports/iteration56_mock_step_evidence_final/mock_step_evidence.png`、`data/reports/iteration57_mock_steps_10/mock_step_history.png`、`data/reports/iteration58_mock_stop_after_3_fixed/mock_step_history.png`、`data/reports/iteration59_mock_history/mock_step_history.png`、`data/reports/iteration60_history_browser/mock_step_history_browser.png`、`data/reports/iteration61_history_detail_fixed/mock_step_history_detail.png`、`data/reports/iteration62_step_frames/mock_step_history_detail.png`、`data/reports/iteration71_task_recovery/task_recovery_card.png`、`data/reports/iteration72_settings_draft/settings_dirty.png`、`data/reports/iteration72_settings_draft/settings_saved.png`、`data/reports/iteration73_log_follow/log_paused.png`、`data/reports/iteration73_log_follow/log_resumed.png`、`data/reports/iteration74_log_export/log_export_result.png`、`data/reports/iteration75_real_frame_capture/corpus/manifest.json`、`data/reports/iteration76_real_checklist/checklist_contact_sheet.png`、`data/reports/iteration77_gui_checklist/checklist_after_capture.png`、`data/reports/iteration78_capture_preview/checklist_after_capture.png`、`data/reports/iteration79_capture_retake/checklist_retake.png`、`data/reports/iteration80_checklist_enqueue/checklist_enqueued.png`、`data/reports/iteration81_source_filter/checklist_source_filter.png`、`data/reports/iteration82_hide_saved/checklist_hide_saved.png`、`data/reports/iteration83_saved_persistence/run_1795549952701127100/checklist_hide_saved_restart.png`、`data/reports/iteration84_saved_label_export/run_1795551189805915500/saved_export_result.png`、`data/reports/iteration86_checklist_preflight/checklist_preflight.png`、`data/reports/iteration87_capture_confirmation/checklist_confirm_pending.png`、`data/reports/iteration88_coverage_summary/run_1795553763417661900/checklist_coverage_summary.png`、`data/reports/iteration89_auto_coverage_refresh/checklist_coverage_summary.png`、`data/reports/iteration90_coverage_export/run_1795555303257431100/checklist_coverage_export.png`、`data/reports/iteration91_coverage_history/run_1795556400163619600/checklist_coverage_history.png`、`data/reports/gui_status_20261126.png`；136 轮实测正常 Windows GUI 启动、8 页切换、5 步预算冒烟通过；任务失败恢复卡显示原因、当前只读画面和建议动作，练习模式可安全重试，游戏模式需重新检查，人工处理只发停止请求；设置页支持未保存提示、撤销修改和统一保存，保存失败保留草稿并回滚内存配置；日志页支持自动滚动、回看暂停、回到最新和按当前筛选只读导出并显示 SHA-256；新增完整画面只读单帧采集、SHA-256 去重、manifest、清单批量采集、待标注页 GUI 采集控制、最近画面预览、可逆回退重采、清单结果加入待标注、待标注来源筛选和隐藏已保存画面（已保存状态从数据库恢复并跨重启生效），待标注页可按当前来源只读导出已保存 human JSONL、包含已消费记录并显示 SHA-256；清单采集新增检查游戏窗口门禁，检查通过后才能开始，失败后需重新检查；每张采集画面须人工确认才推进，GUI 报告可按确认白名单接入覆盖审计；待标注页在采集结束后自动刷新六目标真实/夹具/已确认/缺口摘要，也可手动刷新；审计成功后可将当前摘要原子导出为 JSON 并显示 SHA-256；导出历史支持最新优先列表、点击回读摘要和完整哈希、损坏 JSON 提示，不创建输入控制器；进行中清单会原子保存会话进度，重启后恢复索引、确认/跳过/待确认结果和 discarded 记录，但必须重新预检，且待确认帧预览不会被预检截图替换；恢复前校验采集/去重/ discarded 文件存在、采集目录边界和 SHA-256，缺失或篡改时拒绝恢复；损坏原会话改名为 `checklist_session.corrupt-*.json` 保留，明确预检并开始后才新建，隔离失败则禁止新建；人工确认前再次校验待确认帧，篡改/缺失时拒绝推进并允许安全重采；入队前整体校验全部已确认候选，任一失败则整批不入队；通过后使用校验时固定字节原子写入 PNG/sidecar，当前项失败时回滚） |
| 已知局限 | 轮次 23 内容分组划分已实现且当前对比跨 split 重复=0，但后台重训已被停止、最终 artifacts 未生成；训练语料仍仅 1 个唯一 battle 帧/模板，本轮真实活动页与大世界截图尚未进入训练语料，非 battle 负样本为 0，当前 UINet 对真实战斗帧及本轮真实帧均 `known=false`；computer-use 真实键盘、UI 鼠标点击和拖动已部分验证，AstralPilot 自身真实菜单点击、按键开/关 UI、活动入口/任务入口点击与动作后校验已验证，任务闭环未验证；完整画面单帧/清单批量采集器、采集前检查门禁、单目标确认、自动覆盖摘要、摘要 JSON 导出、导出历史、会话进度持久化、恢复文件完整性校验、损坏会话隔离、确认前/入队前完整性复验、入队原子复制及失败回滚已实现，真实窗口只读截图与实时感知已验证，但清单现场采集仍未验证，六目标真实语料覆盖审计为 2/6（191 轮当前报告 `data/reports/iteration191_gui_guide_page_capture/real_coverage.json`），world/map 各有 1 张真实非战斗帧；恢复卡显示失败后的当前只读画面而非故障瞬间历史帧；合成默认 north-up 已对齐真实游戏约定 |
| 真实游戏 | 截图链路已验证（颜色正确、窗口可定位）；GUI 真实模式每次启动前先做窗口/16:9 只读预检、保存并预览捕获帧、送入模板/OCR/UINet 离线诊断；只有融合 `known=true`、NN `known=true` 且置信度达到融合阈值才要求明确风险确认，任务页显示模型/OOD/top 标签，默认取消；NN 拒绝帧可带候选标签入人工标注队列并保存 human 标注，rejected 不计训练 pending；本轮真实窗口预检与实时只读感知成功，活动页 OCR 误判已修复，真实地图已通过标题模板+OCR 识别，大世界交互点已有单一真实模板和语义门禁，但跨场景泛化与任务动作闭环未验证；真实 battle 夹具被 NN 安全拒绝；六目标真实非战斗覆盖审计为 2/6（`data/reports/iteration161_observer_timeline/coverage.json`）；只读验证脚本未发送输入，111–115 轮 computer-use 会话已发送真实键盘和 UI 鼠标输入；127 轮 `verify_real_mode.py --click` 已由项目自身关闭真实手机菜单并通过后校验，128 轮 `--key esc` 已由项目自身打开和关闭手机菜单并通过后校验，129 轮已由项目点击真实“旅行轶事”活动入口并通过页面标题后校验（不是签到页），130 轮已由项目点击真实“任务”入口并通过任务页标题后校验，131–134 轮已遍历五个任务分类；135 轮项目滚轮与精确光标已实现但任务列表滚动实测无效，已停止该路径；同类项目源码确认每日实训位于“星际和平指南”；188 轮已只读定位手机菜单“指南”中心 `(1342,797)`；189 轮审计 158 个历史唯一真实帧，指南页强候选和语义候选均为 0；190 轮实现严格语义只读捕获，191 轮接入 GUI 目标采集页并验证导入禁用，但尚无真实指南页正例，也未完成真实任务闭环。第 192 轮真实采集确认游戏窗口未启动并补齐窗口缺失报告契约；第 193 轮新增真实样本评测器并修正真实界面 YAML 加载，同一四帧从 2/4 提升到 3/4；第 194 轮确认 dialog OCR 文本正常，补齐 `Enter+旁听`/`自动+加速` 语义组后同一四帧提升到 4/4。下一轮需用户启动游戏、手动切换页面后采集真实指南页正例，不新增点击。136 轮 GUI 正常启动与 5 步冒烟通过，四任务最新合成 e2e 4/4 通过，当前真实非战斗语料审计 2/6（world/map 已覆盖，`data/reports/iteration189_guide_page_audit/coverage.json`） |

## 版本演进研究与受控交接轮（2026-11-28）

【本轮任务】

假设：基础 GitHub 调研与版本演进已拆分，但 findings、confirmed 坑—修复链、本地复用实测和交接绑定尚未完成。最小功能是补齐这些项目材料并把下一步切换到用户确认真实截图导入。材料为第 203 轮 raw/evidence、现有源码测试和 clean-room 控制材料；不采集或伪造新真实游戏材料。成功判据是研究审计 11/11、至少 3 个活跃仓库/3 条 confirmed 链/3 个本地验证、全量 pytest 通过、最终审计仍 not_complete、交接校验通过；失败判据包括伪造零 commit 演进、把 fixture 当真实能力、copyleft 直接复制或交接重复已完成研究。独立验证采用冻结期望、篡改/负对照测试和独立 Agent 复核。

【步骤1：编码实现】

技术选型：Python 标准库 + pytest/Ruff + 现有 clean-room 脚本，不新增依赖。最小基线是先修复空错误字典误判，再补零 commit 排除、findings、本地验证和交接校验。

- `scripts/research_peer_evolution.py:436` 研究审计；`:602` 修正 `not all` → `not any`。
- `data/reports/iteration203_peer_evolution/findings/` 写入 M7A、StarRailCopilot、StarRailAssistant 三份 findings；`exclusions.json` 明确排除窗口内零 commit 的 OneDragon。
- `scripts/validate_peer_scheduling.py`、`scripts/validate_peer_config_refresh.py` 实现基线、负对照和幂等实测。
- `docs/RESEARCH.md:261` 记录固定窗口、3 张坑—修复链表、许可证和复用边界。
- `scripts/handoff.py:105` 下一步改为 `import_user_attested_real_batch`；`:425` 绑定研究状态；`:689` 拒绝研究完成后重复旧任务。
- `tests/test_handoff.py:229` 新增陈旧下一步 fail-closed 测试。

命令：

```bash
python scripts/research_peer_evolution.py audit --root D:/xiix --evidence D:/xiix/data/reports/iteration203_peer_evolution/evidence.json --findings D:/xiix/data/reports/iteration203_peer_evolution/findings --exclusions D:/xiix/data/reports/iteration203_peer_evolution/exclusions.json --out D:/xiix/data/reports/iteration203_peer_evolution/research_audit.json
python scripts/validate_peer_scheduling.py
python scripts/validate_peer_config_refresh.py
python -m pytest tests/test_real_mode_tools.py -k postcondition -q
python -m pytest tests/test_handoff.py tests/test_research_peer_evolution.py tests/test_peer_scheduling_validation.py tests/test_peer_config_refresh.py -q
python -m ruff check scripts/handoff.py tests/test_handoff.py scripts/research_peer_evolution.py scripts/validate_peer_scheduling.py scripts/validate_peer_config_refresh.py tests/test_research_peer_evolution.py tests/test_peer_scheduling_validation.py tests/test_peer_config_refresh.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests --json
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：研究审计 11/11，3 活跃仓库、1 排除、3 confirmed 链、3 observed 本地验证；全量测试通过；完成审计因真实数据缺失退出 1；交接 build/verify 与冒烟退出 0。外部判据是独立 Agent 能仅凭 raw/findings/审计复核每条链，并仅凭 handoff/最终审计回答缺口和下一步。

【步骤2：运行验证】

- 研究审计：11/11 passed，4 repositories，3 active，1 excluded，confirmed=3，observed local validations=3，wall_ms=130.434。
- 调度实测：朴素 2 轮后退出 1 次；适配 3 轮、等待 1 次、退出 0；单次/等待失败负对照 fail-closed。
- 配置实测：陈旧 true/磁盘 false 被识别，刷新为 false；二次刷新 SHA-256 不变。
- postcondition：6 passed, 95 deselected。
- 聚焦回归：32 项通过；Ruff All checks passed。
- 最终全量：1388 passed, 3 skipped, 1 warning；pytest 退出码 0，实测耗时见 `data/reports/objective_completion_audit/pytest.log`。
- 最终完成审计：17 项，9 passed/4 partial/3 failed/1 blocked；退出码 1，not_complete。研究项 passed；真实语料、确认真实导入、真实模型评测 failed；真实任务 blocked_by_learning_first。
- 关键哈希：research_audit `f454d8205880f793bf1ba9df22243ab6ecdba70adabeb1f206e804b16fc1f2cf`；pytest/report/run 哈希见 `data/reports/objective_completion_audit/run.json`；完整表见 `data/reports/handoff/round_summary_peer_evolution.md`。
- 环境：Windows 11 10.0.26340、Python 3.12.10、PyTorch 2.11.0+cu126/CUDA 12.6/RTX 3060 Ti。未连接游戏、未创建输入控制器、未发送键鼠、未训练新模型、未导入用户确认真实截图。
- 独立验证：冻结/篡改测试通过；独立 Agent 复核并修正审计分类、manifest 误读和哈希时效。干净 Runner 与真实能力独立验证仍 unverified。

【步骤3：结果自评】

评分 9.0/10，仅评价本轮研究与交接工程。功能跑通 9.5：研究审计、3 个本地实验、32 项聚焦和 1388 项全量均通过；稳定 9：零 commit 排除、空错误字典、哈希和陈旧下一步有 fail-closed 测试，但未在干净 Runner 重装；可复用 9：findings/exclusions/审计器/脚本/字段已固化；错误闭环 9：实际问题有根因、位置和重跑，真实数据缺口不能工程修复。

证据支持：3 活跃仓库固定窗口演进、3 confirmed 坑链、3 控制材料本地验证、许可证边界、研究审计 passed、全量回归和机器交接。证据不支持：新增真实游戏覆盖、用户确认真实导入、真实模型指标/校准/OOD、真实键盘/游戏后置状态、四类真实任务闭环和总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. `not all({})` 误判外部证据不可访问，改为 `not any(...)`，研究测试通过。
2. OneDragon 窗口内零 commit，改为显式 exclusion；禁止用 pushed_at/固定 head 冒充演进。
3. 完成审计误读 Research manifest，仅跳过明确 artifacts 研究 manifest，损坏语料仍 fail-closed。
4. pytest 重写 research_audit 导致哈希过期，完成审计在 pytest 后刷新研究检查。
5. 交接硬编码旧下一步，改为从审计推导 findings_status，并拒绝重复已完成研究。
6. 下一步命令初稿参数不存在，运行前核对 parser，改为现有真实截图导入器 + 完成审计。
7. 研究测试误删 parametrize 装饰器，恢复后 13 项研究测试通过。
8. 全量 pytest 多次重写生产 `research_audit.json`，根因是完成审计默认调用会写报告的研究审计；改为 `write_report=False` 只读重算并比对冻结 checklist 哈希。41 项聚焦测试前后生产哈希一致，Ruff 通过。

未淘汰研究审计、排除或交接方案；未实测的颜色核、locate_first、日志流和生产调度接入保持“思路借鉴”。

【本轮最终结果】

本轮版本演进研究与交接更新通过；最终全量审计已完成，总目标未完成，状态 not_complete，不得调用 complete。已完成 3 活跃仓库、1 透明排除、3 confirmed 坑链、3 本地验证、研究文档和交接更新。未完成：真实独立语料仍 2 个 pHash 独立组、8 目标覆盖 0；用户确认真实导入 0；真实模型评测 0；四类真实任务闭环未验证。权限阻塞：learning-first 下真实键鼠未授权。保留全部业务代码、失败证据、raw/findings/exclusions、clean-room 脚本和修复。下一轮最小动作是 `import_user_attested_real_batch`：用户亲自提供至少两个独立批次的未处理截图及来源/环境/标签/许可确认，先验 receipt/JSONL/manifest/SHA-256/pHash 独立组，再重跑覆盖审计。恢复使用 `/goal resume`，先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，不得重做研究或用 fixture/mock 填补真实覆盖。

## 真实截图批次结构化预检轮（2026-11-28）

【本轮任务】

本轮假设：现有真实导入只校验标签、来源字符串和图片可解码，无法证明环境、版本、许可、独立标注和批次边界；最小功能是新增只读批次预检，并把预检哈希绑定到真实导入报告、JSONL 和完成审计。材料为现有导入器、审计器、测试与合成控制图片；未获得新真实游戏材料。成功判据是有效真实批次生成逐标签导入计划、缺失/篡改/fixture/mock/路径穿越/分歧/账号上传被拒绝、受影响测试与全量回归通过、总目标仍 not_complete；失败判据是旁路报告未被审计或 fixture 被计为真实。独立验证采用冻结正例、负对照和篡改测试。

【步骤1：编码实现】

技术选型：Python 标准库 + OpenCV + 现有 pHash/清单/导入器，不新增依赖。最小基线是保留现有单标签导入事务，只在真实入口前加结构化预检绑定。

- `scripts/preflight_user_screenshot_batch.py`：只读校验 batch/session、real 类型、游戏/Windows/DPI/HDR/窗口模式、来源、许可、上传策略、两名标注者、一致标签、相对路径、符号链接、SHA-256、图片解码和 pHash 分组，输出逐标签导入计划。
- `scripts/import_user_screenshots.py`：真实导入必须提供 `--preflight-report`；校验路径/标签/原始哈希，写入报告和 JSONL 的 batch/session/preflight 哈希；fixture 路径保持独立。
- `scripts/audit_objective_completion.py`：复验预检报告哈希、ready 状态、batch/session、逐帧标签和原始哈希；预检被篡改时真实导入计数归零。
- `assets/real_batch_manifest.example.json`：明确 `example_only=true` 的模板，不能直接导入。
- `tests/test_preflight_user_screenshot_batch.py` 与导入/数据集/评测/训练/完成审计测试共同覆盖正例和负对照。

命令：

```bash
python scripts/preflight_user_screenshot_batch.py --manifest <batch_manifest.json> --out <preflight_report.json>
python scripts/import_user_screenshots.py --image <frame.png> --label <label> --provenance <user statement> --user-provided-real --preflight-report <preflight_report.json> --corpus-dir <corpus> --jsonl <labels.jsonl> --dataset-dir <dataset> --out-report <import_report.json>
python -m pytest tests/test_preflight_user_screenshot_batch.py tests/test_import_user_screenshots.py tests/test_build_user_screenshot_dataset.py tests/test_evaluate_user_screenshot_imports.py tests/test_preflight_user_screenshot_training.py tests/test_objective_completion_audit.py -q
python -m ruff check scripts/preflight_user_screenshot_batch.py scripts/import_user_screenshots.py scripts/audit_objective_completion.py tests/conftest.py tests/test_preflight_user_screenshot_batch.py tests/test_import_user_screenshots.py tests/test_build_user_screenshot_dataset.py tests/test_evaluate_user_screenshot_imports.py tests/test_preflight_user_screenshot_training.py tests/test_objective_completion_audit.py
```

预期：有效真实批次 ready 并生成计划；example_only、fixture/mock、缺失环境、路径穿越、符号链接、坏图、哈希篡改、标注分歧、未解决分歧、重复 batch、账号信息上传和缺失/篡改预检均 fail-closed。

【步骤2：运行验证】

- 预检器单文件：14 项，13 passed、1 skipped（Windows 符号链接权限）。
- 受影响集成：60 项，59 passed、1 skipped；唯一 warning 为既有 ONNX Runtime CUDA provider 提示。
- Ruff：`All checks passed!`。
- 正例：两名标注者一致的 real 批次生成 mail/sign_in 两个导入计划，pHash 分组可复核，未创建语料。
- 负对照：synthetic/fixture/mock、缺 DPI、路径穿越、SHA-256 不符、标注分歧、未解决分歧、账号上传、重复 batch、坏图、example_only 均被拒绝。
- 导入绑定：真实导入写出 preflight/batch/session 元数据；缺报告或 ready=false 在发布前拒绝；审计能复验并拒绝篡改。
- 原始日志：`data/reports/handoff/preflight_pytest.log`、`preflight_integration_pytest.log`、`preflight_integration_ruff.log`。
- 最终全量回归与完成审计将在本报告写入后执行，结果以 `data/reports/objective_completion_audit/` 为准。

【步骤3：结果自评】

本轮评分：**8.8/10**，仅评价结构化预检与导入绑定。

- 功能跑通：9/10。正例、逐标签计划、导入绑定和审计复验均通过。
- 稳定性：8.8/10。60 项受影响测试覆盖主要负对照；符号链接测试因权限跳过，真实批次仍未提供。
- 可复用性：9/10。沿用现有导入事务、清单、pHash 和审计入口，无新依赖。
- 错误闭环：9/10。Ruff 未使用导入已修复；预检模板缺清单的测试问题已在运行前修正。

证据支持：控制材料下的结构化契约、路径/哈希/标注/许可门禁、导入与审计绑定。证据不支持：任何真实游戏批次已满足契约、真实覆盖增加、真实模型评测或真实任务闭环。

【步骤4：修正迭代（未跑通则必填）】

1. 初版预检与导入分离，存在“报告存在但未被审计引用”的旁路风险；改为真实导入强制预检并在 JSONL/报告/审计三处绑定。
2. Ruff 发现 `tests/conftest.py` 未使用的 `shutil` 导入；删除后复跑通过。
3. example_only 模板测试初稿缺少清单文件，会在到达 example_only 检查前抛 FileNotFoundError；改用项目真实清单模板后复跑通过。
4. 哈希篡改负对照初稿只增加空白，JSON 仍可解析且导入时会重算哈希；改为语义篡改 `ready_for_real_import=false`，确保 fail-closed。

未淘汰结构化预检方案；未接入 GUI 批量选择，真实材料未到位前不宣称覆盖率提升。

【本轮最终结果】

- 本轮结构化预检与导入绑定：**通过**。
- 总目标：**未完成**；最终全量审计后仍须保持 not_complete，直到真实语料、导入、模型评测和任务闭环具备证据。
- 工程已完成：只读预检、导入/JSONL/审计绑定、模板和负对照测试。
- 外部材料阻塞：`data/user_provided_real` 仍无用户真实批次；当前真实独立组、确认真实导入和真实模型评测不因本轮增加。
- 下一轮最小动作：用户按模板提供两个独立 session 的真实截图批次及标注/许可确认，先预检，再按生成计划导入并重跑覆盖审计。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行 `next_minimal_action`；不得重做已完成预检管线或用 fixture/mock 填充真实覆盖。

## 目标内轮次证据账本与审计范围修正轮（2026-11-28）

【本轮任务】

本轮假设：完成审计把目标注册前的 56 个历史 iteration 误当作本轮契约，导致四项流程检查固定 partial；最小功能是建立目标内 JSONL 账本，逐份验证六节报告、代码/测试/日志、评分、错误闭环和路径淘汰，并让完成审计与 handoff 只读重算。材料为现有源码、三份目标内报告、测试和日志；未采集新真实游戏材料。成功判据是坏数据与篡改 fail-closed、历史 56 文件保留、全量回归通过且总目标仍 not_complete；失败判据是范围缩小、子检查绕过总体失败或 handoff 无法恢复。独立验证采用冻结负对照、篡改测试和独立 Agent 审查。

【步骤1：编码实现】

技术选型：Python 标准库实现 JSONL、SHA-256、路径和章节校验；复用 pytest/Ruff，不新增依赖。最小基线是先验证现有报告与日志，再让完成审计只读调用账本校验器。

- `scripts/audit_objective_rounds.py`：严格校验 meta/round 字段、报告和日志哈希、六节结构、交付/评分/错误闭环、连续失败或无提升淘汰记录。
- `data/reports/objective_rounds.jsonl`：记录目标注册后的轮次；旧三轮缺少当时逐文件快照，使用 `legacy_unverified` 标为 partial，不伪造历史哈希。
- `data/reports/historical_iteration_manifest.json`：冻结 56 个目标注册前 iteration summary 的路径和 SHA-256。
- `scripts/audit_objective_completion.py`：四项流程检查改读目标内账本；总体 failed 时共同 fail-closed，partial 时按证据范围降级。
- `scripts/handoff.py`：强制五个轮次证据角色，重算账本并核对状态、哈希、轮次集合和历史数量；preview 使用独立 run 元数据。
- `tests/test_audit_objective_rounds.py`、`tests/test_objective_completion_audit.py`、`tests/test_handoff.py`：覆盖缺字段、未知记录、路径穿越、报告/日志/代码/历史篡改、连续失败、角色删除和语义重算。

命令：

```bash
python -m pip install -e .
python scripts/audit_objective_rounds.py --root D:/xiix --out D:/xiix/data/reports/objective_round_audit.json
python -m pytest tests/test_audit_objective_rounds.py tests/test_objective_completion_audit.py tests/test_handoff.py -q --tb=short
python -m ruff check scripts/audit_objective_rounds.py scripts/audit_objective_completion.py scripts/handoff.py tests/test_audit_objective_rounds.py tests/test_objective_completion_audit.py tests/test_handoff.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：账本总体失败时四项流程检查不得 passed；旧三轮历史哈希缺口保持 partial；当前轮全部工件哈希可复验；handoff 强制绑定账本、审计器、审计报告、测试和历史清单。

外部成功判据：独立审查确认没有缩减总目标、没有删除历史证据、坏数据无法绕过门禁，handoff 可由下一会话恢复。
外部失败判据：范围修正被用于掩盖缺口、报告/日志/历史文件篡改仍通过，或把控制材料测试当作真实游戏能力。

【步骤2：运行验证】

- 强化后的账本、完成审计和 handoff 聚焦回归：60 项通过。
- 最终全量回归：`1439 passed, 4 skipped, 1 warning`，退出码 0。
- Ruff：`All checks passed!`。
- 目标内账本：4 轮中 `1 passed / 3 partial / 0 failed`；partial 仅来自旧三轮逐文件历史快照缺失。
- 56 个历史 iteration 冻结清单复验通过。
- 正式完成审计：17 项中 `12 passed / 1 partial / 3 failed / 1 blocked / 0 unverified`，退出码 1，状态 `not_complete`。
- handoff 校验：23 个必需字段、96 份证据、源码树重算和只读 CLI 冒烟均通过。
- 原始日志：`data/reports/handoff/round_ledger_pytest.log`、`round_ledger_ruff.log`、`round_ledger_final_audit.json`、`round_ledger_verify.log`；完整报告见 `data/reports/handoff/round_summary_round_ledger.md`。

独立验证：独立 Agent 首轮发现 6 项问题，修复后聚焦回归和 Ruff 通过；结论见 `data/reports/handoff/independent_validation_round_ledger.md`。干净 Windows Runner 与真实游戏能力仍未独立验证。

【步骤3：结果自评】

本轮评分：**8.5/10**，仅评价目标内账本与审计范围修正。

- 功能跑通：9/10。账本、完成审计、handoff 和负对照实际通过。
- 稳定性：9/10。报告/日志/代码/历史哈希、路径和坏字段均 fail-closed；尚未在干净 Runner 重装依赖。
- 可复用性：9/10。后续轮次可按同一 JSONL 契约追加。
- 错误闭环：8.5/10。独立审查 6 项、自引用日志和证据角色覆盖问题均已修复；旧三轮历史哈希无法恢复，保持 partial。

证据支持：目标内过程契约可机器校验、历史范围透明、完成审计不再固定 partial、当前全量回归和 handoff 恢复通过。证据不支持：真实游戏批次、真实模型评测、四类真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. 初稿生产账本失败：旧预检报告缺少显式交付/实测契约；补齐原有证据表述并更新哈希。
2. Ruff 未使用导入和过宽的 `delivery_ok` 表达式已修正。
3. 独立审查发现总体失败可被子项绕过、坏字段绕过淘汰、preview 覆盖正式元数据、handoff 未重算、历史只计数、代码测试无哈希；分别增加总体门禁、严格字段、独立 run 文件名、handoff 重算、56 文件冻结清单和全工件哈希。
4. 旧三轮无当时逐文件快照，改为 `legacy_unverified` partial，不用当前哈希冒充历史。
5. 全量 pytest 自引用日志哈希导致 2 个失败；移除该日志绑定后二次全量通过。
6. handoff 证据角色被后续审计证据覆盖；改为 `setdefault` 保留首个显式角色，并新增角色断言。

未淘汰账本方案；它直接修复审计范围与恢复正确性。真实材料缺失仍等待用户提供独立批次，不用 fixture/mock 填补。

【本轮最终结果】

- 本轮目标内账本与审计范围修正：工程实现、负对照、全量回归和 handoff 校验通过；旧三轮逐文件历史证据保持 partial。
- 总目标：未完成，最终审计 `not_complete`，不得调用 complete。
- 工程已完成：目标内账本、严格字段/哈希门禁、历史冻结清单、完成审计范围修正、handoff 重算与恢复验证。
- 外部材料阻塞：真实独立语料仍 2 组、8 目标覆盖 0；用户确认真实导入 0；真实模型评测 0。
- 权限阻塞：learning-first 下真实键鼠未授权，真实任务闭环 blocked。
- 下一轮最小动作：`preflight_and_import_user_real_batches`。用户提供两个独立 session 的真实截图批次后执行现有预检与导入。
- 恢复方式：`/goal resume` 后先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，再执行 `next_minimal_action`；不得重做账本、研究或用 fixture/mock 填充真实覆盖。

## 模型工件快照、多探针对齐与 OOD 兼容性硬化轮（2026-11-28）

【本轮任务】

本轮假设：既有身份绑定仍可能被根外/链接工件、ONNX metadata labels 跳过 PT 对齐、单零探针条件图和 OOD embedding 维度错配绕过；最小功能是生产评测从不可变字节快照加载，并用 4 个固定探针同时验证 ONNX/PT logits 与 normalized embedding。材料为现有生产工件、4 个真实 manifest 和负对照夹具；不新增真实游戏材料、不训练、不连接游戏、不发送输入。成功判据是根外/链接/加载中替换/条件图/维度错配均被拒绝，双后端生产探针和 4 帧独立重放通过；失败判据是任何未对齐身份仍能进入真实评测。独立验证采用冻结负例、篡改测试、审计器重放和独立 Agent 复审。

【步骤1：编码实现】

技术选型：复用标准库、PyTorch、ONNX Runtime 与现有 OOD，不新增依赖；最小基线是字节快照加确定性探针。

- `astralpilot/perception/uinet/infer.py`：ONNX metadata labels 也绑定 PT；零、全一、ramp、固定随机 4 探针对比 logits/embedding；对齐成功后版本绑定 labels PT 哈希；OOD bank 非空且维度匹配模型 embedding。
- `astralpilot/perception/uinet/train.py`：拒绝 `epochs<1`；最优 checkpoint 经 `weights_only=True` loader；先保存最终 PT，再把 checkpoint/embedding head SHA-256 写入 OOD 与训练报告。
- `pyproject.toml`：NN 依赖下限升至 `torch>=2.6`、`torchvision>=0.21`，排除 Torch 2.1–2.5.1 的 weights_only CVE-2025-32434。
- `scripts/audit_objective_completion.py`：拒绝根外/链接/junction/硬链接工件；同句柄 `fstat/read` 快照并立即核对真实根信任锚；Windows 只读共享句柄锁在审计全程拒绝写入/删除，POSIX 使用 `flock`；加载前后复验；帧 bytes 与报告扫描前后复验哈希。
- `tests/test_cli_knn.py`、`tests/test_objective_completion_audit.py`：新增条件图、OOD 维度/head、根外工件、symlink、加载中替换、零轮次 pickle、真实训练 OOD 绑定和快照读取前替换负例。
- `scripts/handoff.py`：切换当前 trusted pilot 与独立重放日志，保留旧硬化证据。

命令：

```bash
python -m pip install -e .
python -m pytest -q tests/test_cli_knn.py tests/test_objective_completion_audit.py tests/test_evaluate_user_screenshot_imports.py -k "not process_requirements_use_objective_round_ledger"
python -m ruff check astralpilot/perception/uinet/infer.py astralpilot/perception/uinet/train.py scripts/audit_objective_completion.py scripts/handoff.py tests/test_cli_knn.py tests/test_objective_completion_audit.py tests/test_handoff.py
python scripts/evaluate_real_samples.py --manifest data/reports/iteration139_real_world_sample/corpus_final/manifest.json --manifest data/reports/iteration140_real_map_sample/corpus_final/manifest.json --manifest data/reports/iteration180_real_observation_import/corpus/manifest.json --manifest data/reports/iteration183_reviewed_rejection_import/corpus/manifest.json --out data/reports/objective_nn_real_pilot/evaluation_trusted_final.json --assets-root assets/templates --nn-device auto
python -m pytest -q --junitxml=data/reports/objective_nn_real_pilot/full_pytest_final7.xml
python scripts/audit_objective_rounds.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：生产 ONNX/Torch 均 `checkpoint_aligned=true`、`embedding_dim=128`、`ood=true`；负例拒绝；真实模型评测仍因 NN 支持类别 0/3 失败。

【步骤2：运行验证】

- 可信绑定聚焦回归 103 passed、1 skipped、0 failed；Ruff 通过；handoff/账本聚焦 23 项通过。第九轮新增 4 项安全/绑定测试全部通过。
- 生产 ONNX/Torch 可信锚探针均通过；真实 pilot 融合 4/4、NN 支持类别 0/3、Brier 0.397428、ECE 0.58725、开集拒识 1/1。
- 独立可信绑定重放 4/4 identity 与 prediction 一致，工件哈希前后不变。
- 第九轮复审发现 1 高危/2 中危并已修复；首轮同句柄生产探针因 Windows ctime 误拒，修正后双后端退出码 0。
- 第十轮复审发现旧 Torch 支持环境高危与最终替换窗口中危；依赖下限升至 Torch 2.6，Windows 审计锁与最终窗口负例已通过，`pip install -e ".[nn]"`/`pip check` 均退出码 0。
- 第九轮后全量回归 1526 collected、1521 passed、5 skipped、0 failed；第十一轮 OpenCV 5.1 造成 1 个 pHash 夹具失败，限制 OpenCV<5 并重装 4.14 后恢复；第十二轮后 `full_pytest_final` 为 1532 collected、1526 passed、6 skipped。最终证据锁改动后的 `full_pytest_final2` 在约 14% 以 Windows `0xC0000000` 原生退出且无 Python 栈，隔离 core+daily 53 项与最终锁单测通过；faulthandler `full_pytest_final3` 为 1535 collected、1529 passed、6 skipped。第十三至十七轮复审问题全部修复后，最终 `full_pytest_final7` 为 1544 collected、1537 passed、7 skipped、0 failed、退出码 0、189.214s；round17 独立复核无高危/中危/低危。原生退出未复现但根因未确定。
- 原始日志位于 `data/reports/objective_nn_real_pilot/`，完整六节报告为 `data/reports/handoff/round_summary_nn_snapshot.md`。

【步骤3：结果自评】

本轮评分：**8.8/10（暂定）**，仅评价快照、训练/审计安全与 OOD 兼容性硬化。

- 功能跑通：9/10。双后端、4 探针、OOD 维度、真实 pilot、真实单轮训练绑定和独立重放已运行。
- 稳定性：8.5/10。负例覆盖主要绕过；symlink 测试因权限 skip。`full_pytest_final2` 原生退出未复现且根因未确定，不能据隔离通过宣称解决；最终回归与第十三轮复审待回填。
- 可复用性：9/10。后续真实批次沿用同一快照、身份比较和逐帧重放契约；新训练产物不再产生空绑定 OOD。
- 错误闭环：9/10。首轮聚焦失败、两次 pilot 命令错误、第九至十一轮复审问题、Windows ctime 误拒和 OpenCV 5 回归均已修正复跑并保留失败日志。

证据支持：规范工件路径、不可变快照、多探针 logits/embedding 对齐、OOD 维度校验和 4 帧负基线。证据不支持：NN 泛化、真实独立阈值评测、真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. 根外/链接工件可绕过：新增规范路径、symlink/junction 拒绝和逐件哈希复验。
2. metadata labels 跳过对齐、单探针可绕过：改为绑定 PT 并使用 4 探针比较 logits/embedding。
3. OOD 只比 labels：增加 bank 非空与 embedding 维度校验。
4. 哈希/加载/扫描竞态：改为字节快照、加载后复核、帧 bytes 与报告前后快照比较。
5. 首轮聚焦 5 项失败：根因是 Torch 审计误要求 ONNX、fake session 缺 embedding、账本第 4 轮共享文件已变化；分别修正，并将第 4 轮无历史快照的共享代码/测试哈希诚实标为 `legacy_unverified`。
6. pilot 两次命令错误：保留失败日志，改用 `evaluate_real_samples.py` 后成功。
7. 高危 pickle 反序列化：改为 `weights_only=True` 与 state_dict schema 校验，新增恶意 pickle 不执行负例。
8. 有限探针/同维异模型 OOD：增加固定 PT/ONNX/OOD/embedding head 信任锚与 OOD 来源/head 绑定。
9. Python 3.10 兼容：改用 `st_file_attributes` 与分块 SHA；硬链接与报告校验后替换也新增负例。
10. 快照重开竞态与 Windows ctime 误拒：改同句柄 `fstat/read` 并立即核对信任锚；移除不可靠 ctime 字段，新增读取前替换负例，双后端探针复跑通过。
11. 训练 checkpoint pickle/零轮次：拒绝 `epochs<1`，最优权重经安全 loader，新增恶意 pickle 不执行负例。
12. 新训练 OOD 空绑定：先保存最终 PT，再写来源 checkpoint/head SHA-256；真实单轮训练产物通过 predictor 加载。
13. 旧 Torch 支持环境与审计最终窗口：依赖下限升至 Torch 2.6；Windows 只读共享句柄锁拒绝审计期间写入/删除，新增锁语义、依赖下限和最终窗口负例。
14. POSIX 建议锁与报告落盘前解锁：生产根非 Windows 明确 failed；完成审计外层锁保持到原子 replace，新增 POSIX 失败关闭和报告落盘锁测试。
15. 运行时旧 Torch 风险与 OpenCV 5 回归：加载前执行 Torch>=2.6 门禁；OpenCV 固定 >=4.8,<5，重装 4.14 后 pHash 失败项恢复，失败日志保留。
16. POSIX 嵌套 flock 自冲突：模型审计新增 `lock_held` 直调 unlocked helper，新增嵌套锁绕过测试。
17. 最终证据覆盖不足：完成审计锁全部检查证据、评测报告、真实语料/导入回执及引用帧；仅验收帧做哈希复验，落盘前复验全部检查证据。
18. 报告写 OSError 误判锁失败：证据锁/哈希错误与报告写入错误分离，写入失败直接抛出；新增 disk full 负例。
19. 最终证据锁后的全量原生退出：`full_pytest_final2` 退出码 1073807364/`0xC0000000`，无 Python traceback；隔离 53 项通过但未复现，根因保持未确定，启用 faulthandler 全量复跑。
20. 第十三轮复审高危：评测候选集与锁集非同一快照；改为锁前冻结、锁后拒绝漂移，模型审计只消费冻结列表。
21. 第十三轮复审高危：证据图未闭包；贡献 manifest 入锁，递归解析 JSON/JSONL/dataset/report/receipt/preflight，根外/重解析点/硬链接/缺失/空文件 fail closed。
22. 第十三轮复审中危：布尔 `lock_held` 可伪造；改为 ContextVar 私有对象令牌。输出自锁与写入 OSError 误判通过排除 output/tmp 和分离 `yield` 异常关闭。
23. 第十三轮复审低危：Windows 原子替换负例缺失；新增 `os.replace` 拒绝断言。
24. 真实根兼容：历史 fixture manifest 不进入锁闭包；manifest 只接受 `manifest_sha256`，避免把帧哈希误绑到 manifest；预览 `lock_error=null`、8 pilot。
25. 第十四轮中危：令牌绑定根/模型/候选指纹，评测后复检候选漂移，逐级拒绝父级重解析点并递归 dataset JSON/JSONL。
26. 第十五轮中危：补齐 queue_manifest/decisions_path 路径引用与 decisions JSONL 递归。
27. 第十六轮中危：queue_manifest/decisions_path 补入 hash_keys，新增错误 queue 哈希与 decisions 内嵌 queue 负例；round17 独立复核无高危/中危/低危。

未淘汰快照、多探针或独立重放方案；NN 0/3 继续作为负证据保留，不得挑选有利帧。

【本轮最终结果】

- 本轮功能：**通过**；生产探针、真实 pilot、独立重放、聚焦负例、真实根预览和最终 1544 项全量回归均通过，round17 独立复核无高危/中危/低危。
- 总目标：**未完成**；真实独立语料仍 2 组、8 目标覆盖 0，用户确认真实导入 0，真实模型评测未通过。
- 工程已完成：不可变快照、规范工件路径、链接/硬链接拒绝、weights-only 加载与零轮次门禁、Torch 安全下限及运行时门禁、OpenCV 4.x 约束、固定信任锚、4 探针对齐、训练 OOD 来源/head 绑定、同句柄快照、Windows 审计锁至报告落盘、POSIX 生产失败关闭、帧/报告快照复验与负例。
- 外部材料阻塞：至少两个独立 session 的真实批次及用户确认导入。
- 权限阻塞：learning-first 下真实任务闭环未授权。
- 下一最小动作：`preflight_and_import_user_real_batches`。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行下一最小动作；不得重做本轮快照/对齐管线。

## 依赖锁文件与不可变账本引用修正轮（2026-11-29）

【本轮任务】

本轮假设：项目已修改依赖下限但缺少锁文件，且历史轮次 code/test 工件引用可变共享文件，后续变更会导致历史哈希失配；最小功能是生成 `uv.lock`、增加版本下限测试，并把历史 code/test 工件改为不可变快照引用。材料为 `pyproject.toml`、现有环境、`uv` 解析结果、失败全量日志和既有快照；不新增真实游戏材料、不连接游戏、不发送输入。成功判据是锁文件检查/导出/Python 3.12 dry-run、下限测试、全量回归和账本审计通过；失败判据是锁文件缺失、下限回退或历史账本 failed。独立验证采用 `uv` 工具链、冻结快照哈希和 pytest。

【步骤1：编码实现】

技术选型：使用已有 `uv 0.12.2` 生成锁文件，不新增运行时依赖；最小基线是保留现有依赖范围，只锁定解析结果。

- 新增 `uv.lock`，解析 427 个包，覆盖项目及全部 optional extras。
- `tests/test_cli_knn.py` 新增 `test_dependency_lock_preserves_nn_floors`，断言 Torch>=2.6、torchvision>=0.21、OpenCV>=4.8,<5。
- 第 5 轮账本 14 个 code/test 工件改引用 `snapshot_round17` 不可变副本，原 SHA-256 不变；修改前账本备份为 `data/reports/objective_rounds_before_round6_immutable_refs.jsonl`。
- 不新增依赖，不改变当前 Python 安装环境。

命令：

```bash
python -m pip install -e .
uv lock --python 3.12
uv sync --locked --extra all --python 3.12
uv lock --check
uv export --locked --extra all --format requirements-txt --output-file data/reports/objective_nn_real_pilot/requirements_all_export.txt
uv sync --dry-run --locked --extra all --python 3.12
python -m pytest -q tests/test_cli_knn.py::test_dependency_lock_preserves_nn_floors tests/test_cli_knn.py::test_nn_dependency_floor_excludes_vulnerable_torch
python -m ruff check tests/test_cli_knn.py
python scripts/audit_objective_rounds.py
```

预期：锁文件可重复解析、全量依赖可导出、Python 3.12 dry-run 成功；下限测试通过；账本保持 6 轮、2 passed/4 partial，不因共享文件变化 failed。

外部成功判据：`uv lock --check`、export、dry-run 退出 0；pytest/Ruff 退出 0；全量回归退出 0；独立快照哈希复验通过。  
外部失败判据：锁文件漂移、解析失败、版本下限回退、历史账本 failed 或全量回归失败。

【步骤2：运行验证】

- `uv lock --python 3.12`：解析 427 个包，8.56s，退出码 0。
- `uv lock --check`、`uv export --locked --extra all`、`uv sync --dry-run --locked --extra all --python 3.12` 均退出码 0；dry-run 使用 CPython 3.12.10。
- 依赖下限聚焦测试 2 passed；Ruff All checks passed。
- 首次全量 `full_pytest_final8`：1545 collected、1536 passed、7 skipped、2 failed；失败均为账本状态 failed，根因是第 5 轮引用已变更的可变 `tests/test_cli_knn.py`。
- 修正为不可变快照引用后，两个失败用例 2 passed；轮次审计恢复 partial。
- 最终全量 `full_pytest_final9`：1545 collected、1538 passed、7 skipped、0 failed，退出码 0，195.162s。
- 最终完成审计：12 passed/1 partial/3 failed/1 blocked，`full_regression=passed`，`real_model_evaluation.lock_error=null`，8 pilot；状态 `not_complete`。
- 本轮快照 manifest SHA-256 `31a9480d4065f84a056dc537b53014eee016f31a49f9bc0a27ac7326a93cd78f`，3 文件复验通过。

关键日志：`data/reports/objective_nn_real_pilot/uv_lock_round6.log`、`uv_lock_check_round6.log`、`uv_export_round6.log`、`uv_sync_dry_run_py312_round6.log`、`pytest_lock_round6.log`、`full_pytest_final8.log`、`pytest_ledger_round6_fix.log`、`full_pytest_final9.log`。完整六节报告：`data/reports/handoff/round_summary_dependency_lock.md`。

独立验证：`uv` 锁定解析与 dry-run、pytest 冻结下限断言、快照 SHA-256 复验；未执行全新 `.venv` 实装，干净 Runner 实装仍 unverified。

【步骤3：结果自评】

评分：**9.2/10**，仅评价依赖锁定与账本引用修正。

- 功能跑通：9/10。锁文件、导出、dry-run、下限测试和账本恢复均通过。
- 稳定性：9/10。首次全量暴露共享文件引用问题，已修正；最终 1545 项全量通过。
- 可复用性：9.5/10。后续依赖变更可沿 `uv.lock` 与冻结快照复现。
- 错误闭环：9.5/10。失败日志、账本备份、根因、修正位置和二次运行均保留。

证据支持：依赖可锁定、版本下限有测试、历史 code/test 证据不再随工作树变化而失配。  
证据不支持：干净环境实装、真实游戏数据、真实模型泛化、真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. **全量回归 2 项失败。** 完整日志 `full_pytest_final8.log`：`test_project_objective_round_ledger_is_valid` 与 `test_process_requirements_use_objective_round_ledger` 期望 partial，实际 failed。
2. **根因。** 第 5 轮账本把 `tests/test_cli_knn.py` 等共享文件作为历史工件；本轮新增锁测试改变了文件哈希，历史引用失配。
3. **修正。** 备份账本后，将第 5 轮 14 个 code/test 工件路径改为 `snapshot_round17` 内不可变副本，哈希不变并新增 `artifact_reference_note`。
4. **二次运行。** 两个失败用例 2 passed；轮次审计恢复 partial（2 passed/4 partial）。最终全量 1545 collected、1538 passed、7 skipped、0 failed。
5. **解释器偏差。** 首次 dry-run 默认使用 CPython 3.13.14；显式加 `--python 3.12` 后使用项目目标 CPython 3.12.10，退出码 0。

未淘汰 `uv.lock` 或快照引用方案；干净环境实装保持未验证，不用 dry-run 冒充实装。

【本轮最终结果】

- 本轮功能：**通过**；锁文件、下限测试、账本修复和最终 1545 项全量回归均通过。
- 总目标：**未完成**，仍为 `not_complete`；真实独立语料、用户确认真实导入、真实模型评测和真实任务闭环缺口不变。
- 保留：`uv.lock`、下限测试、不可变快照引用和失败备份。
- 下一最小动作：仍为 `preflight_and_import_user_real_batches`；当前 `data/user_provided_real` 与 `data/user_screenshot_imports` 均不存在，外部材料阻塞。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行下一最小动作；不得重做依赖锁定或已通过的审计闭包。

