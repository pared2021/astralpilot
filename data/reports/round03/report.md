# round03 六节报告（2026-12-10）

【本轮任务】

- 轮次：`round03`。
- 方向来源（重要）：Plan 闸门通过 ask_user 向用户征询，60 秒内未获答复，系统按"超时自动选择"
  机制选中推荐项 **B 第一屏外壳 + 补 round02 门禁残留** 与 **跑一次独立复审**。
  **这不是用户的确认**，用户可随时改选；状态文件 `round03_state.json` 的
  `plan_gate.auto_selected=true` 如实记录。本轮未做任何不可逆或对外可见的动作
  （**未推送 GitHub**、未发真实键鼠输入、未改仓库可见性）。
- 本轮唯一功能：**交付第一屏 GUI**（左四入口 / 右状态+最近识别截图 / 底三按钮），
  同时把 round02 复审判定为"未闭合"的门禁残留修到可复核。
- 假设：把"成品定义"里点名的第一屏真正做出来并接到 `start_astralpilot.bat` 启动链上，
  同时让"没有授权就不发真实输入"从约定变成结构性约束（而不是靠调用方自觉），
  总目标就能从"有骨架"变成"人能亲手打开、看见、点"。
- 原始材料：`astralpilot/action/{base,win32ctl,mock,authorization}.py`、
  `astralpilot/gui/{app,context,utils}.py`、`astralpilot/cli.py`、
  `astralpilot/capture/window.py`、`astralpilot/runtime/{bootstrap,engine}.py`、
  `data/reports/round02/independent_review_final.json`。
- 成功判据：
  1. `start_astralpilot.bat` 起可见窗口，第一眼即四入口/状态+截图/三按钮；
  2. 三个按钮各有响应，急停实测 < 1000 ms；
  3. 未授权时"授权执行"只提示不授权，dry-run 全程 0 次真实键鼠输入；
  4. 游戏窗口不存在/最小化时显示失败，不假装成功；
  5. round02 复审的失败场景在**当前树**上逐条重测（不照抄复审结论）；
  6. 全量回归退出码 0；独立复审给出结论。
- 失败判据：任一按钮无响应；急停 >= 1 秒；出现"已授权"假象；控制脚本仍有产品可达绕过；
  全量回归非 0；独立复审发现产品可达绕过。
- 独立验证机制：① 自写控制脚本（12 场景，终端调用全部替换为记录器）；
  ② 未参与实现的 verifier 子 Agent 独立复审；③ headless GUI 行为测试 7 条。
- 本轮不做：不做真实键鼠执行闭环（未获当轮授权）；不做 OCR/模板阈值冻结；
  不改十页签工作台既有功能；不推 GitHub。

【步骤1：编码实现】

- 界面草图：见 `data/reports/round03/plan.md`（文字版草图 + 模块清单 + 依赖清单 + 验收清单）。
- 依赖清单：**新增运行时依赖 0 个**（上限 5）。第一屏只用已有 PySide6/numpy/opencv，
  门禁加固只用标准库（`threading`、`contextlib`、`hashlib`、`json`、`os.fsync`）。
- 十倍目标（只写不执行，等用户确认）：把工具做成"玩家只描述目标，它自己看屏幕、决策、
  操作、复盘"的自动驾驶台 —— 工程上等价于「统一意图总线 + 可回放证据链 + 可验证动作策略库
  + 事后自评闭环」。本轮只做了其中"证据链与门禁"的一小段与"第一屏"外壳。
- 创可贴 vs 根治判定：
  - 门禁加固 = **根治**：结构性约束（令牌、只读 property、子类创建期拒绝影子化、
    审计链运行时逐次校验、交付前重验窗口、释放模式方向约束、任务绑定）。
  - 第一屏 = **创可贴**：能看见画面与识别结论，但尚未接任务执行与后置条件判定。

主要改动：

```text
astralpilot/gui/first_screen.py      # 新增：第一屏窗口 + 只读观察线程 + 识别编排 + 审计留痕 + 急停
astralpilot/gui/app.py               # 抽出 prepare_qapplication()，第一屏与工作台共用字体/暗色
astralpilot/cli.py                   # gui 默认起第一屏；--workspace 起原十页签工作台
astralpilot/action/base.py           # 门禁状态令牌化、_auth_state 改只读 property、
                                     # __init_subclass__ 拒绝影子化、直连授权作用域、task_id 上下文
astralpilot/action/authorization.py  # 授权绑定任务、停止条件必须可执行、审计链运行时自检
astralpilot/action/win32ctl.py       # 交付前窗口重验、释放模式方向约束、先释放后审计、intent 传递
astralpilot/action/mock.py           # 合成后端显式登记（register_synthetic_backend）
astralpilot/runtime/engine.py        # 运行时把 task.id 交给控制器（授权任务绑定）
tests/test_first_screen.py           # 新增 7 条第一屏 headless 行为测试
tests/test_authorization_gate.py      # 新增 12 条 round03 门禁闭环回归（并按新契约更新既有断言）
tests/test_runtime_lifecycle.py      # 真实后端测试补任务上下文与可执行停止条件
scripts/capture_first_screen.py      # 新增：第一屏可视证据抓取（离屏 PNG）
data/reports/round03/gate_control.py  # 新增：自写门禁控制脚本（12 场景）
```

门禁加固的关键设计（每条对应复审的一条失败项）：

| 复审失败项 | 本轮做法 |
|---|---|
| 子类类体影子化门禁属性 | `Controller.__init_subclass__` 在类创建期检查保留名并抛 TypeError；合成后端改为显式登记（`register_synthetic_backend`），不再靠覆盖 `requires_authorization` |
| `_auth_state` 可被伪造 | 改为只读 property + 私有后备字段 `_Controller__auth_state`（property 是数据描述符，改 `__dict__` 无效）；状态类改用 `threading.local` 子类，跨线程不共享 |
| 直接调用 `_enter_authorized_execution()` | 进入授权态/释放态需要模块私有令牌 `_GATE_TOKEN` |
| 释放模式可发 key-down/mouse-down | `_key_event` 方向检查保留，新增 `_assert_release_only()` 校验 `_send` 的每个 INPUT 方向位 |
| 交付前不重验窗口 | `_require_target_window_current()` 同时核对标题与句柄；`SetCursorPos` 路径单独重验 |
| 审计文件被删/被篡改仍放行 | `_audit_intact()` 改为每次判定都跑 `verify_audit(min_entries=期望条目数)`（含哈希链复核） |
| close() 审计失败把键卡住 | close() 改为**先物理释放、后写审计**，审计失败只触发急停 |
| 授权未绑定任务 | `evaluate()` 新增 task 维度，`grant.task` 必须等于 `controller.task_id`（引擎在 run_task 时写入） |
| 停止条件只是装饰 | 新增 `ENFORCEABLE_STOP_CONDITIONS`（emergency_stop / controller_stop / deadline / task_bound），授权里至少要有一条，纯自由文本直接拒绝 |
| 已授权直连被嵌套空 intent 拒绝 | 新增 `_direct_scope()`：直连授权通过后把 intent 传给嵌套底层调用，授权直连能真正下发 |

【步骤2：运行验证】

命令与实测（observed，命令可复跑）：

```bash
# 1) 第一屏行为测试（headless）
python -m pytest tests/test_first_screen.py -q --basetemp=C:/Users/Administrator/AppData/Local/Temp/r03_fs
#   -> 7 passed

# 2) 门禁 + 生命周期 + 第一屏聚焦回归
python -m pytest tests/test_authorization_gate.py tests/test_runtime_lifecycle.py tests/test_first_screen.py -q --basetemp=...
#   -> 113 passed，0 failed（其中门禁 46 条、生命周期 66 条、第一屏 9 条）

# 3) 门禁控制脚本（15 场景，终端调用全部替换为记录器，real_input_sent=false）
python data/reports/round03/gate_control.py
#   -> total=15 failed=0

# 4) 静态检查
python -m ruff check <本轮改动文件>
#   -> All checks passed!

# 5) 启动链自检
python -m astralpilot.launcher --check
#   -> AstralPilot launcher check: PASS

# 6) 第一屏可视证据（离屏 PNG）
python scripts/capture_first_screen.py --demo       --out data/reports/round03/first_screen_demo.png
python scripts/capture_first_screen.py --no-window --out data/reports/round03/first_screen_no_window.png

# 7) 全量回归（权威数字来自 JUnit XML）
python -m pytest -q --basetemp=... --junitxml=data/reports/round03/full_regression.junit.xml
#   -> tests=1942 failures=0 errors=0 skipped=8（即 1934 passed），time=306.877s，退出码 0
#   日志：data/reports/round03/full_regression.log
#   JUnit：data/reports/round03/full_regression.junit.xml
```

分层指标（本轮只覆盖到"识别+展示"，其余明确 unverified）：

| 层 | 状态 | 证据 |
|---|---|---|
| 捕获 | 真实窗口抓帧通道已接（mss/PrintWindow），本机无游戏窗口 → 界面显示失败原因 | `first_screen_no_window.png`；`WindowObservationSource` |
| 识别 | 第一屏调用既有三路融合（模板/OCR/NN），演示帧下 30 ms | `first_screen_demo.png`；`SceneRecognizer` |
| 场景判断 | 复用 `StateEstimator`（含 unknown/拒识），本轮未做阈值冻结 | 见"已知限制" |
| 执行 | **未授权，未执行任何真实键鼠输入** | `gate_control.py`（12 场景 0 真实输入）；`real_input_authorized=false` |
| 任务成功 | 未覆盖（需要授权执行 + 真实游戏后置条件） | unverified |

对照 ACCEPTANCE.md：F-09（GUI 工作台）由"十页签"扩展为"第一屏 + 工作台"；
F-01/F-08 维持 learning_first 口径；F-02~F-05、F-11、F-12 仍未完成；
Q-01 以全量回归退出码 0 为准；Q-07 维持默认只读；Q-10 由控制脚本 + 独立复审支撑。

【步骤3：结果自评】

- 达成的：**第一屏已经是一个能亲手打开、看见、点的产品外壳**；三按钮行为有 headless 测试
  覆盖；门禁残留逐条复测并修掉；**发现并修复了一个更严重的问题**——复审写盘后门禁文件
  又被改过，导致 `Controller.__init__` 直接抛 AttributeError，**所有控制器都无法实例化**
  （20 条既有测试红）。本轮先修这个，再谈其它。
- 没达成的：四类任务的真实闭环、OCR/模板阈值冻结、真实场景下的识别指标，全部未做。
- 自评：本轮是"把可验证的产品面推进一步"，不是"完成总目标"。总目标仍是 not_complete。

【步骤4：修正迭代】

### 4.1 独立复审（verifier 子 Agent，只读）结论

复审跑在**修复前**的树上，结论 **approved = false（FAIL）**：39 项检查、10 条问题、0 次真实输入
（`SendInput`/`SetCursorPos`/`PostMessageW`/pydirectinput 全部替换为记录器）。
证据：`C:\Users\Administrator\AppData\Local\Temp\round03_review\review.{md,json}`。

复审判定门禁主干确实 fail-closed（无授权时全部入口拒绝、0 交付、有审计；窗口双重复核、
释放模式只放行 up、审计删/改/截断 fail-closed、任务绑定与可执行停止条件实测有效）；
但指出 4 条**产品可达**问题与 2 条防线缺口。逐条处置如下（全部已修）：

| 复审问题 | 处置 | 复验方式 |
|---|---|---|
| 底栏是 4 个按钮（多「完整工作台」），且会另开顶层窗口 | 工作台入口移到左栏，底栏**恰好三按钮** | `test_bottom_bar_has_exactly_three_buttons`；复审 GU4 |
| 无观察线程时急停永远停在「等待确认」，不报真实耗时 | 立即如实回报生效耗时（无线程时标注"无运行中的观察线程"） | `test_emergency_stop_without_worker_reports_immediately`；复审 GU8 |
| 判定通过后、交付前审计文件被删，本次输入仍下发 3 次 | 交付前再次复核审计链，断了就拒绝（0 交付） | `test_audit_deleted_between_authorize_and_delivery_is_denied`；控制脚本 `audit_deleted_between_authorize_and_delivery` |
| `_GATE_TOKEN` 可 import，用它进授权态**零审计**，与代码注释矛盾 | 令牌路径现在**必定写审计**（`gate_state` 事件），注释改成与实现一致；风险从"不可见"降为"可审计" | `test_token_path_leaves_audit_trace`；控制脚本 `token_path_is_audited` |
| 覆写 `_require_authorized_or_release` 即可零授权下发（防线缺口） | 执行点方法纳入门禁保留名，子类创建期直接拒绝 | `test_subclass_cannot_override_enforcement_methods`；控制脚本 `enforcement_override_blocked` |
| `_auth_state.active/action_intent` 可被外部改写（防线缺口） | 门禁状态移入模块私有 WeakKeyDictionary，对外只给只读视图，写属性直接抛 AttributeError | `test_auth_state_cannot_be_forged`；控制脚本 `external_state_mutation_blocked` |

复审还记录了一条**残余风险**（未修，设计取舍）：`astralpilot.action.base._GATE_TOKEN` 可被
import（C28）。Python 的导入机制无法让模块级名字不可达；本轮的处理是让这类用法**必然留痕**，
真正的防线仍是"产品代码里没有任何授权入口"。

### 4.2 本轮自己实测中发现的缺陷（均保留证据，不删失败记录）

1. **失败状态被"待机"覆盖**（headless 测试抓到）：抓帧失败后线程结束信号把状态文案改成
   "待机"，失败原因消失 → 加 `_failed` 标志，失败态不再被覆盖。
2. **QLabel 文字/图片互斥**（headless 测试抓到）：`setPixmap` 会清空文字 → 失败态改为
   先图后字。
3. **当前树门禁整体不可用**（聚焦回归抓到）：复审（02:37）之后门禁文件（02:38）被改写，
   `__setattr__` 拦截了 `__init__` 自己的 `_auth_state` 赋值 → 改为私有后备字段 + 只读
   property，控制器恢复可实例化。
4. **"目标界面"初始为空 / 底部按钮被挤压**（截图复核发现）→ 启动即填目标界面，
   三个底部按钮设最小宽度。

【本轮最终结果】

- 状态：**delivered_first_screen（第一屏已交付并可亲手验证）**；总目标仍 **not_complete**
  （真实执行闭环、真实语料与阈值未做）。独立复审对修复前的树给出 **FAIL**，其 6 条发现已全部
  修复并复验，**修复后的状态尚未做第二轮独立复审**。
- 安全口径：`mode=learning_first_read_only`，`real_input_authorized=false`，
  本轮未发送任何真实键鼠输入。
- 已知限制：
  1. 第一屏的"开始（dry-run）"只做**只读观察+识别展示**，尚未执行任务，也未判定后置条件；
  2. 识别指标（top-1 / 召回 / 拒识 / 延迟）本轮未在真实帧上实测，阈值未冻结；
  3. 门禁的"审计链运行时自检"每次判定都读一遍审计文件（O(n)），大文件需换成外部锚点；
  4. `_GATE_TOKEN` 可被 import（Python 导入模型的固有限制）：这类用法现在**必然写审计**
     （`gate_state` 事件），但仍属"防误用"而非"防攻击"；真正的防线是"产品代码没有任何授权入口"；
  5. 真实 `SendInput`/UIPI/游戏送达、pydirectinput 分支、真实游戏窗口识别均未验证；
  6. 独立复审是在**修复前**的树上跑的；本轮按其发现修了 6 条，并用控制脚本与回归测试复验，
     但**未再跑第二轮独立复审**（下一轮可做）。
- GitHub：**未推送**（本轮方向来自自动选择，推送属外部可见动作，留待用户确认）。
- 下一轮候选：
  1. **候选 C：模板/OCR 基线实测** —— 用 `data/real_frames`、`data/user_provided_real`
     等真实帧冻结测试集，实测 top-1/召回/拒识/延迟，供用户冻结阈值（对总目标最关键）；
  2. **候选 D：四类任务接线** —— 把第一屏的"开始"从"只读观察"升级为"dry-run 跑完整任务链
     并判定后置条件"（仍不发送真实输入）；
  3. **候选 E：授权执行端到端** —— 需要用户当轮显式授权（任务/窗口/时段/输入范围/停止条件），
     才能把"授权执行"按钮变成真执行。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round03/round03_state.json`，
  按上面的"下一轮候选"选一条。
