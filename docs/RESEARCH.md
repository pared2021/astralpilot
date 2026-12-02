# 同类项目调研报告

> 初次调研：2026-11-05；GUI 补充调研：2026-11-24。方法：`gh api` 实读源码（目录树 + 关键文件）+ README + issue 标题，
> 而非只看介绍页。所有结论附文件路径证据。star 数与最后推送时间为各次调研当日数据。

## 0. 结论先行

1. **现有 5 个活跃项目全部只用「模板匹配 + OCR + 硬编码规则」做决策，没有一个用神经网络做界面判断。**
   神经网络在这些项目里只承担极窄的专用检测（如 M7A 用 YOLO 检测差分宇宙的门/事件图标），
   不承担"我在哪个界面"的通用判断。→ 本项目的差异化空间真实存在。
2. **「主线剧情推进」「大世界自由开宝箱」「视觉自主锄大地」三项，调研对象均未实现。**
   M7A 的 issue 里有用户请求全宝箱收集但未做；锄大地/模拟宇宙一律靠**录制路线回放**或**子进程外包第三方仓库**。
   → 这正是需求里点名的功能，也是技术上真正的空白。
3. 工程上最值得抄的五件事：数据驱动界面图、统一逻辑坐标、语义化异常分级、素材元数据管线、后台截图+后台输入组合。
   GUI 补充调研进一步得到六条共识：运行/配置/观察分层、执行控件常驻、设置表单驱动、日志有界节流、暂停/停止协作化、异常必须导向人工处置。
4. 合规上：所有项目的免责声明都只转移风险、不构成抗辩；米哈游《公平运营声明》明确把"脚本"列为禁止项。
   技术手段（只截图+用户态输入、不碰内存、不加载驱动）只能降低被检测概率，不能改变违反用户协议的事实。

## 1. 项目清单（按活跃度与质量筛选）

| 项目 | star | 最后推送 | 语言 | 定位 |
|---|---|---|---|---|
| moesnow/March7thAssistant (M7A) | 12.3k | 调研当日 | Python | PC 客户端直控，功能最全 |
| OneDragon-Anything/ZenlessZoneZero-OneDragon | 7.8k | 调研当日 | Python | 同厂绝区零版，架构最工程化 |
| LmeSzinc/StarRailCopilot (SRC) | 4.2k | 2026-10-30 | Python | 基于 Alas 框架，走 ADB/模拟器 |
| CHNZYX/Auto_Simulated_Universe (ASU) | 3.8k | 2026-08-14 | Python | 模拟宇宙专用 |
| OneDragon-Anything/StarRailOneDragon | 1.5k | 2026-09-23 | Python | 星穹铁道版一条龙 |
| syfoud/Simulated_Scepter | 810 | 调研当日 | Python | ASU 同源但工程化更好 |
| Shasnow/StarRailAssistant (SRA) | 878 | 2026-11-04 | Python+C# | 三端架构最现代 |

## 2. 架构对比

### March7thAssistant
- 入口 `main.py` → `run_main_actions()`；子任务字典 `sub_tasks`。
- 核心抽象 `module/screen/screen.py` 的 `Screen` 单例：从 `assets/config/screens.json` 加载**界面图**
  （节点=界面，边=动作，动作是字符串形式的 Python 代码，运行时 eval）。另有新式 `module/workflow/` YAML 编排。
- 截图 `module/automation/screenshot.py`：前台 mss；后台 `PrintWindow(flag=3)` + `SendMessage WM_PAINT`；
  分辨率 >1920 统一 resize 到 1920x1080 并维护 `screenshot_scale_factor`。
- 输入四后端：`local_input`(pyautogui) / `background_input`+`windows_input`(SendMessage/PostMessage，
  含 `MouseProtection` 低级鼠标钩子防用户冲突) / `cdp_input`(云游戏 CDP)。
- OCR：RapidOCR，多后端自动降级 DirectML→OpenVINO→CPU；注释记录了 OpenVINO 内存泄漏需定时重建。
- 深度学习：`automation.py::_get_yolo_session` 跑 onnx YOLO，仅用于差分宇宙 door/event 与跳过按钮检测。
- GUI：PySide6 + PySide6-Fluent-Widgets；另有对 AI Agent 友好的 CLI（`--status --json`）。

### OneDragon（ZZZ / StarRail）
- 两套图取代旧 ScreenNode：
  - 操作图 `one_dragon/base/operation/operation_node.py`：`OperationNode`(cn/op/retry/timeout) +
    `OperationEdge`（按 success+status 字符串选边，`ignore_status` 边兜底）。
  - 画面图 `base/screen/screen_info.py`：`ScreenInfo/ScreenArea`(rect/text/template_id/goto_list)，
    `screen_loader.py` 用 **Floyd 算最短路**；识别不到画面返回 STATUS_SCREEN_UNKNOWN 重试。
- 大世界移动 `operation/world_patrol_run_route.py`：**录制路线 + 实时视觉定位混合**。
  定位 = 小地图裁剪后与大地图做模板匹配（`cal_pos_utils.py`，在上次位置+移速估算的 Rect 内搜索），
  朝向由 `mini_map_wrapper.py::view_angle`（扇形 mask 几何）得出；转向用 `AngleTurnCompensator` **在线学习**比例。
  脱困是分层状态机：停走→6 方向组合键→回溯上一路点→重启路线→跳过。
- 神经网络 `one_dragon/yolo/yolov8_onnx_det.py`：ONNXRuntime YOLOv8，用于闪避黄光分类、空洞事件、
  "可交互/可攻击"检测（`lost_void_detector.py` 直接拿检测框中心去点击）。
  训练数据 = 游戏智库素材 + 运行时自动截图 + 手动补充，Label Studio 半自动标注。
- GUI：PySide6 + qfluentwidgets；后台任务用 QThread + Qt Signal + 事件总线。

### StarRailCopilot
- 基于 Alas：`module/alas.py::loop()` 按配置时间调度；任务内是 `wait→appear→click` 状态机；
  `tasks/base/page.py::Page.link(button, destination)` 页面链接图。
- 截图走 ADB/DroidCast/scrcpy/nemu_ipc（模拟器），`module/daemon/benchmark.py` 内置测速。
- 素材管线最工程化：`dev_tools/button_extract.py` 从 png 目录生成含 `area/search/color/button`
  四元组元数据的 Python 代码；多语言 `ButtonWrapper`。
- 异常体系 `module/exception.py`：`GameStuckError/GamePageUnknownError/GameTooManyClickError/RequestHumanTakeover`，
  调度器据此分级兜底（重启游戏→重启模拟器→等人接管）。
- **地图路由** `tasks/map/`：小地图旋转遍历 + matchTemplate 预测位置/朝向，`RouteModel` 录制路线自动走图战斗。

### Auto_Simulated_Universe / Simulated_Scepter
- ASU：界面判断 = `utils/simul/utils.py::check()` 对 `imgs/*.jpg` 卡阈值 matchTemplate；
  走位 = 小地图二值化后在预录 8192×8192 大地图上暴力枚举重合；选祝福 = OCR 文本查 `actions/bless.csv`。
  **人写死的 `actions/default.json`（trigger→actions DSL）就是"界面状态→动作"规则表**——本项目要用神经网络替换的对象。
- Scepter：模块化插件框架；`tool/onnxocr/device.py` 用 DXGI/DXCore 按 LUID 显式选卡（双显卡机器 ORT 误用核显的解法）；
  `native/countdown/`(Rust) 把地图建成 DAG 用蒙特卡洛期望+DP 求上限——**是搜索/规划而非学习，但证明了"可验证的规划器优于黑箱网络"**。

### StarRailAssistant
- Python 3.12 内核 + C#/.NET Avalonia 桌面端 + Vue WebUI + litestar OpenAPI/MCP 服务；
  `scripts/model_gen.py` 从 C# 模型反向生成 Pydantic 保证三端字段一致。
- `operators/` 抽象 Local(截图键鼠) vs Browser(selenium 云游戏)；`Region.sub_region` 用相对比例坐标，天然分辨率无关。
- 任务声明式：`tasks/config/*.toml` + `@task(order=1)` 装饰器；多进程 `thread/task_process.py`。

## 3. 功能矩阵（✓=自研实现，△=外包/录制，✗=无）

| 功能 | M7A | SRC | OneDragon | ASU/Scepter | 本项目目标 |
|---|---|---|---|---|---|
| 每日实训/签到/邮件/派遣 | ✓ | ✓ | ✓ | ✗ | ✓ |
| 体力刷本 | ✓ | ✓ | ✓ | △ | ✓ |
| 模拟宇宙/差分宇宙 | △(ASU) | ✓ | ✓ | ✓ | — |
| **锄大地（大世界巡逻）** | △(Fhoe-Rail) | △(录制路线) | △(录制路线) | ✗ | **✓ 视觉伺服** |
| **大世界开宝箱** | ✗ | ✗ | ✗ | ✗ | **✓ 小地图探测+伺服** |
| **主线剧情推进** | ✗ | ✗ | ✗ | ✗ | **✓ 对话/过场/战斗链** |
| 自动战斗 | 开关+检测 | ✓ | ✓ | 游戏自带 | 开关+检测 |
| 神经网络做界面判断 | ✗ | ✗ | 仅专用检测 | ✗ | **✓ 多标签分类+OOD 拒识** |
| 自我改进闭环 | ✗ | ✗ | 仅转向比例在线学习 | ✗ | **✓ 伪标签+主动学习+Q 策略** |

## 4. 值得直接借鉴的 8 个设计

1. **数据驱动界面图 + Floyd 最短路**（OneDragon `ScreenInfo.goto_list`、M7A `screens.json`）：加界面不改代码。
   本项目进一步把 M7A 的"字符串 eval 动作"换成类型安全的 `ActionSpec`。
2. **统一 1920×1080 逻辑坐标 + scale_factor + 比例 ROI**（M7A）：一次解决多分辨率。
3. **语义化异常分级兜底**（SRC `exception.py`）：卡死→回退→重启→人工接管。
4. **PrintWindow(PW_RENDERFULLCONTENT) 后台截图**（M7A）：游戏被遮挡仍能拿到自己的画面。
   本项目加了**遮挡感知逐帧后端选择**与 mss/PrintWindow 交叉校验。
5. **素材元数据管线**（SRC `button_extract`、OneDragon `template_id/raw.png+mask.png`）。
   本项目进一步做**自动判别力审计**：跨界面实测每个锚点，IDF 降权 + 自动派生排斥锚点。
6. **OCR 结果缓存 + ROI 限定 + 按界面触发**（M7A/Scepter/OneDragon `OcrService` 按 image_id 缓存）：
   整屏 OCR 实测 1000ms+，ROI OCR 几十 ms，必须按预算触发。
7. **低级鼠标钩子防用户冲突**（M7A `MouseProtection`）。本项目升级为**注入标志位判别**
   （`LLMHF_INJECTED`/`LLKHF_INJECTED`），能精确区分真人与机器人自己的输入。
8. **转向比例在线学习**（OneDragon `AngleTurnCompensator`）。本项目 `TurnCalibrator` 同思路。

### 4.1 补充调研（2026-11-07）：真实游戏小地图的朝向约定

起因：轮次 13 把合成环境小地图改成"随朝向旋转（heading-up）"并注明"与真实游戏一致"，
但这个判断当时没有源码证据。用 `gh api` 实读两个独立项目的源码核实：

| 证据 | 文件 | 说明 |
|---|---|---|
| OneDragon StarRail | `src/one_dragon/utils/mini_map_angle_utils.py::calculate` | 注释："计算小地图上角色的朝向角度……需要小地图上有一个扇形的视野区域"；极坐标展开后用梯度找扇形左右边界。**扇形角度可变 ⇒ 扇形在小地图上旋转** |
| ASU（模拟宇宙） | `utils/simul/utils.py::get_now_direc` | 把玩家箭头模板旋转 0~359° 逐一 `matchTemplate`，取最高分角度作为朝向。**箭头在小地图上旋转** |
| OneDragon 定位 | `cal_pos_utils.py`（见 §2） | 小地图裁剪后**不做旋转**直接与大地图模板匹配 ⇒ 小地图与大地图同为北向 |

**结论：真实《崩坏：星穹铁道》小地图北向固定（north-up），玩家箭头与视野扇形随朝向旋转。**
轮次 13 的"heading-up 与真实游戏一致"是错误判断。

**代码现状核实（轮次 19 补记，纠正本文早先的失实表述）**：本文曾写"修正见轮次 15：合成环境默认改回
north-up"——该修改**从未落地**（ITERATION_LOG 轮次 15 实为 NN 融合修复）。实际代码状态：
`mockgame/renderer_world.py::render_minimap` 仍为 heading-up（实体点随 heading 旋转、扇形固定朝上），
`mockgame/selftest.py::check_minimap_heading` 亦按 heading-up 断言；Navigator 的相对方位伺服与 heading-up
自洽，但 `_estimate_heading` 的扇形质心航向估计在 heading-up 下恒≈0 且玩家颜色阈值与 alpha 叠加后的
扇形颜色不匹配（V≈171 < 200）→ 恒 None → TurnCalibrator samples=0（轮次 17/19 实测证据）。
→ 轮次 20 计划：mock 增加 north-up 开关（默认开，与真实游戏证据对齐）、Navigator 在线判别两种约定
并做方位换算、校准改双源观测（north-up 用扇形航向差 / heading-up 用静态目标方位差），heading-up 保留为鲁棒性对照。

### 4.2 补充调研（2026-11-24）：GUI 如何实现、为什么这样设计

调研对象不是只看“有没有 GUI”，而是实读入口、导航、设置、日志、任务控制和线程桥接源码。
以下 4 个项目均通过 GitHub API 确认未归档且近期有推送：

| 项目 | star | 最后推送 | GUI 技术 |
|---|---:|---|---|
| moesnow/March7thAssistant | 12,962 | 2026-11-23 | PySide6 + PySide6-Fluent-Widgets |
| OneDragon-Anything/StarRailOneDragon | 1,547 | 2026-11-24 | PySide6 + qfluentwidgets |
| LmeSzinc/StarRailCopilot | 4,210 | 2026-11-20 | Python/PyWebIO + Electron |
| Shasnow/StarRailAssistant | 902 | 2026-11-24 | C#/Avalonia + Vue + Litestar |

证据抓取脚本：`scripts/research_peer_gui.py`；原始元数据与代码片段：
`data/reports/iteration70_peer_gui/source_evidence.json`。

#### March7thAssistant：启动、执行、观察分离

- **界面实现**：`app/main_window.py::MainWindow.initNavigation()` 用 Fluent 侧边栏组织首页、帮助、抽卡记录、工具、工作流；日志和设置放在底部。
  首页 `app/home_interface.py::HomeInterface.refreshBackendTasks()` 动态生成任务卡，卡片只发“启动任务”意图，实际执行交给任务运行时。
- **执行与日志**：`app/log_interface.py` 用独立 `QProcess` 启动任务，`MergedChannels` 合并 stdout/stderr；GUI 通过 `_onReadyRead()` 收日志，并提供停止、暂停/继续、定时任务和游戏内日志浮层。
- **配置**：`app/setting_interface.py` 使用 `SettingPivot + QStackedWidget` 分组设置；`app/card/*` 把开关、下拉框等控件绑定到 `cfg.set_value()`。
  `module/config/config.py` 合并示例 YAML 与用户配置，保存采用临时文件 + `os.replace()`，并有损坏配置备份/恢复；`ConfigWatcher` 监听外部修改并防抖重载。
- **为什么这样设计（推断）**：侧边栏把“现在要运行什么”和“运行中看什么/以后怎么配”分开，降低误操作；独立进程让自动化崩溃不冻结 GUI；日志页相当于控制台，适合长时间无人值守任务。
- **风险**：设置卡在每次滑块变化时立即写盘，配合 fsync/原子替换可能频繁 I/O；日志/设置模块职责较多；暂停依赖运行时到达安全检查点。

#### StarRailOneDragon：嵌套导航 + 常驻运行面板

- **界面实现**：`src/sr_od/gui/sr_full_app.py::AppWindow.create_sub_interface()` 提供仪表盘、游戏助手、OneDragon、锄大地、模拟宇宙等页；`MainAppWindowBase` 支持子页返回。
  `src/one_dragon_qt/widgets/pivot_navi_interface.py` 用 Pivot + `QStackedWidget` 管理二级页面，并提供页面显示/隐藏生命周期。
- **执行界面**：`src/sr_od/gui/interface/one_dragon/sr_one_dragon_interface.py` 的运行区采用左右分栏：左侧任务队列，右侧状态、开始/暂停/停止和日志常驻。
- **线程与事件**：`src/one_dragon_qt/view/app_run_interface.py::AppRunner` 是 `QThread`；`ApplicationRunContext` 用 START/RUNNING/PAUSE/STOP 状态机驱动。
  `ContextEventBus.dispatch_event()` 把事件回调提交到线程池，Qt Signal 再桥接 UI。
- **日志**：`src/one_dragon_qt/widgets/log_display_card.py` 每 100ms 批量取日志，限制显示块数，用户滚动时暂停自动跟随，停止滚动后恢复。
- **为什么这样设计（推断）**：自动化模式多，嵌套导航避免侧边栏爆炸；运行队列与控件不分离，用户改任务顺序或停止时不需要跳页；批量日志更新避免每条记录都触发 Qt 重绘。
- **风险**：事件总线回调在线程池执行，若直接更新控件会产生 Qt 线程风险；配置直写文件不如原子写稳健；长阻塞操作会延迟暂停/停止。

#### StarRailCopilot / Alas：多实例 + schema 驱动设置

- **界面实现**：`gui.py` 启动 Uvicorn/PyWebIO，Electron 通过 iframe 嵌入 Python GUI。
  `module/webui/app.py::AlasGUI` 是“实例侧栏 → 总览 → 任务组”结构；`module/config/argument/menu.json` 和 `task.yaml` 声明菜单，`Frame._show()` 提供统一页面骨架。
- **设置**：`module/webui/widgets.py` 按 schema 自动选择控件；`args.json` 提供默认值、选项、帮助和校验。修改进入 `modified_config_queue`，后台批量校验、更新依赖字段并保存 `config/<name>.json`；`ConfigWatcher` 用 mtime 检测外部变化。
- **执行与日志**：`module/webui/process_manager.py` 为每个配置启动独立 `multiprocessing.Process`，通过 manager queue 传输 Rich 日志并限制 400 条；人工接管通过 `RequestHumanTakeover` 保存截图/日志后退出。
- **为什么这样设计（推断）**：多实例允许不同账号/任务配置并行；schema 表单让“配置项定义”和“控件实现”解耦，新增参数不必手写一套 UI；进程隔离避免单个任务拖垮整个服务。
- **风险**：停止使用 `Process.kill()` 较 abrupt；没有通用暂停；Electron 22 且关闭 sandbox 已显老化；PyWebIO/jQuery DOM 耦合较深。

#### StarRailAssistant：桌面 MVVM + Web 远程端

- **界面实现**：`SRAFrontend/SRAFrontend.Desktop/App.axaml.cs` 注册 Home/Task/Extension/Console/Settings 等 ViewModel；`MainWindow.axaml` 使用 `SukiSideMenu` 和 Ctrl+Shift+P 命令面板。
  Vue 路由另有 Home/Settings/Logs/About/Login，定位为更薄的浏览器远程控制端。
- **配置**：桌面使用强类型 C# 模型，`ConfigService.Save()` 序列化 JSON；`SettingsService` 对设置做 800ms 防抖保存。Vue 端用 OpenAPI schema 递归生成表单，跟踪脏区块并在切换配置前拦截未保存修改。
- **执行与日志**：Python `Runner` 有 idle/running/completed/failed/stopped 和 `RuntimeInfo.progress`；`StatusCard.vue` 显示百分比；`SRACore/services/log_stream.py` 用 `asyncio.Queue` 把线程日志推送给 SSE 订阅者。
- **为什么这样设计（推断）**：保留 Python 自动化核心，桌面端用 MVVM 提供原生体验，Web 端复用同一 API 做远程访问；强类型配置和显式运行时状态减少前后端字段漂移。
- **风险**：Avalonia 与 Vue 两套行为可能漂移；当前提交的桌面页面宿主/ViewLocator 似乎不完整，需要构建验证；远程后端仍有未实现方法；配置直写不是原子写。

#### 跨项目共识 → AstralPilot 的 GUI 设计结论

| 设计问题 | 同类项目共识 | AstralPilot 现状 | 下一步 |
|---|---|---|---|
| 信息架构 | 运行、配置、观察、高级工具分层 | 已有八页中文导航 | 保持分层；任务页补“常驻运行状态” |
| 任务控制 | 开始/暂停/停止靠近任务列表 | 控制栏在任务参数上方 | 改为“左任务队列 + 右运行状态/日志”分栏 |
| 设置 | schema/adapter 绑定、批量保存、脏状态 | 中文设置页，但编辑即写 cfg | 增加脏状态、批量保存和未保存离开提示 |
| 日志 | 有界缓冲、100ms 级批量更新、用户滚动时暂停跟随 | 已有中文级别和警告筛选 | 增加自动滚动暂停和日志导出 |
| 异常恢复 | 截图 + 日志 + 明确人工接管 | 真实模式有预检/识别门禁 | 增加“错误恢复卡”：原因、截图、建议动作、重试/接管 |
| 线程模型 | 进程隔离或严格 Qt Signal 桥接 | QThread + Signal/EventBus | 继续保持控件只在主线程更新，避免线程池直接碰 UI |
| 暂停/停止 | 协作式检查点，先释放输入再确认 | 已有动作前停止钩子 | 保持并补充暂停状态原因和最近安全检查点 |

**优先级建议**：P0 先做“错误恢复卡 + 任务页常驻运行状态”，因为它们直接降低真实自动化失败后的处置成本；
P1 做“设置脏状态/批量保存”和“日志自动滚动暂停/导出”；P2 再考虑命令面板、游戏内浮层和多实例配置。

## 5. 它们的 4 个明显短板（本项目的机会）

1. **大世界智能是空的**：锄大地/开箱全靠录制路线回放或外包，换分辨率/版本/被打断即失效。
   → 本项目用**闭环视觉伺服**（小地图光点探测→转向对准→前进→交互，每帧重观测）。
2. **主线推进没人做**：对话轮数不定、中途插过场与战斗、选项分支。
   → 本项目用"有选项选偏好/首个、无选项点空白推进 + 过场跳过 + 自动战斗 + 章节号 OCR 确认"。
3. **无学习能力**：卡住只会固定动作循环；失败不重试（OneDragon 注释明言"未实现重试"）。
   → 本项目：经验回放 + 伪标签自训练 + 主动学习队列 + 界面图上的表格型 Q-learning + 回归门禁。
4. **工程脆弱**：阈值/坐标硬编码散落调用处；模板一遇版本更新全线崩。
   → 本项目：声明式界面图 + 自动素材审计 + 状态无关关键词 + 二次感知复核。

## 6. 神经网络选型结论（含否决理由）

- **UI 状态分类**：自包含残差 CNN（PilotNet），不用 torchvision 预训练（ImageNet 权重需联网，破坏可复现）；
  多标签 sigmoid+BCE（popup/断线可叠加）；额外 L2 归一化 embedding 头专供 OOD。
  否决 ViT：归纳偏置弱，几百张/类喂不饱。
- **开集拒识**：Deep kNN + Mahalanobis + 温度标定 max-sigmoid 三票融合，阈值用留出类按目标 FPR 自动标定。
  这是"自我判断能力"的关键：没见过的新界面必须拒识并进人工标注队列，而不是硬猜后乱点。
- **目标检测**：暂不引入全局检测器。星铁 UI 元素位置基本固定，ROI+小分类器更便宜；
  大世界目标用**小地图颜色光点探测**（HSV）而非检测模型。否决 ultralytics YOLO：AGPL-3.0 覆盖训练出的权重。
- **GUI grounding 大模型**（OmniParser/UGround/SeeClick/CogAgent/UI-TARS）：在线全部否决
  （OmniParser v2 官方数据 A100 0.6s/帧、4090 0.8s/帧，进不了 150ms 预算；7B VLM 在 8GB 3060Ti 上装不下）。
  正确用途是**离线当标注员**。
- **OCR**：RapidOCR(ONNX, Apache-2.0)，不选 PaddleOCR 运行时（重依赖）与 TrOCR（中文预训练弱）。
  收益更大的是预处理与 ROI，而非换模型。
- **不做在线 RL 学策略**：无可靠奖励信号、样本极少、封号代价不可逆。
  值得抄的是 Voyager/Cradle 的"经验固化为可检索可版本化条目"，本项目落到 SQLite 的 Q 表 + 标注队列。

## 7. 合规与风控（事实性总结）

- 三个项目文案几乎逐字相同："仅通过现有用户界面与游戏交互""不修改任何游戏文件""仅供学习交流"，
  并都直接引用米哈游[《崩坏：星穹铁道》公平运营声明](https://sr.mihoyo.com/news/111246)：
  "严禁使用外挂、加速器、**脚本**或其他破坏游戏公平性的第三方工具……永久封禁游戏账号"。
- **免责声明只转移风险，不构成合规抗辩。**
- 技术风险排序：内存读写/DLL 注入/内核驱动（高，mhyprot2 有进程/句柄回调）>
  驱动级输入（高）> PostMessage 后台消息、多开、毫秒级规律节律（中）>
  纯截图 + 用户态 SendInput（低，API 层与人工不可区分；残留风险在行为统计层，用随机延时/贝塞尔轨迹/拟人作息缓解）。
- 本项目设计边界：**只截图 + 用户态系统级输入；不读写游戏内存、不注入、不加载驱动**；
  另加人类在场守卫（真人操作立即让出）与游戏非前台不发送输入。

## 8. 来源

- 源码：`gh api repos/<owner>/<repo>/git/trees/<branch>?recursive=1`、`contents/<path>` 实读
- [March7thAssistant main @ 07496b4](https://github.com/moesnow/March7thAssistant/tree/07496b452e73fd9d47c3be3de706c787645231db)
- [StarRailOneDragon main @ 1ffd7e0](https://github.com/OneDragon-Anything/StarRailOneDragon/tree/1ffd7e082c38bcdb559d2c0a194191ae21514ef0)
- [StarRailCopilot @ 562d941](https://github.com/LmeSzinc/StarRailCopilot/tree/562d94138ab9943138bf1b3ed9de470773e418ca)
- [StarRailAssistant @ 1d172e0](https://github.com/Shasnow/StarRailAssistant/tree/1d172e0232732787172247b2ef0242d800a3da94)
- [MaaXYZ/MaaNeuralNetworkCookbook](https://github.com/MaaXYZ/MaaNeuralNetworkCookbook)（分类/检测训练配方）
- [Ultralytics License](https://www.ultralytics.com/license)、[Roboflow: Why AGPL-3.0 Is a Risk](https://roboflow.com/blog/why-agpl-3-0-is-a-risk-for-computer-vision-teams)
- [OmniParser v2 model catalog（延迟数据）](https://ai.azure.com/catalog/models/microsoft-omniparser-v2-0)
- [RapidOCR 集成 PP-OCRv6 记录](https://rapidai.github.io/RapidOCRDocs/main/blog/2026-06-18/rapidocr-%E9%9B%86%E6%88%90-pp-ocrv6-rec-%E6%A8%A1%E5%9E%8B%E8%AE%B0%E5%BD%95/)
- [Out-of-Distribution Detection with Deep Nearest Neighbors](https://arxiv.org/html/2204.06507v3)、
  [Mahalanobis OOD](http://papers.neurips.cc/paper/7947-a-simple-unified-framework-for-detecting-out-of-distribution-samples-and-adversarial-attacks.pdf)
- [Voyager](https://voyager.minedojo.org/)、[OS-Genesis](https://github.com/OS-Copilot/OS-Genesis)
- [米哈游公平运营声明](https://sr.mihoyo.com/news/111246)、[NVD CVE-2020-36603 (mhyprot2.sys)](https://nvd.nist.gov/vuln/detail/CVE-2020-36603)

## 9. 固定窗口版本演进与坑—修复链（2026-11-28）

> 安全补充：第 7 节是早期风险讨论，不构成本项目“拟人化、规避检测”的实现授权。AstralPilot 当前采用 learning-first：真实键鼠默认禁用，不实现绕过反作弊、隐藏真实操作或规避行为统计的技术。

### 9.1 观察窗口与判定口径

- 固定窗口：`2026-08-30T00:00:00Z` 至 `2026-11-28T23:59:59Z`，随机种子 `20261128`。
- 抽样方法：按各仓库默认分支在该窗口内的 eligible commit SHA 排序，使用 `random.Random(seed).sample` 抽取 20 个，再按提交时间排序展示。
- 每个仓库固定 head：
  - `moesnow/March7thAssistant`：`d33349b73169650c503b611eb5c1a1ac3d52199b`，GPL-3.0。
  - `LmeSzinc/StarRailCopilot`：`562d94138ab9943138bf1b3ed9de470773e418ca`，GPL-3.0。
  - `Shasnow/StarRailAssistant`：`02b18b4b5f7298a4783566e327f58cb0a36f8509`，AGPL-3.0。
- `OneDragon-Anything/StarRailOneDragon` 在该窗口内 eligible commits 为 0，30 个 release 全部早于窗口，因此明确排除“版本演进”统计；固定 head 源码摘录不冒充演进证据。
- `confirmed` 只用于有 issue/PR/CI/代码差分至少两类证据、能指出根因和修复的链条；仅有 commit message 的推测不纳入。
- 本窗口只有 3 个仓库满足窗口内演进证据，达到“3–5 个活跃项目”的下限；1 个仓库被透明排除，不以仓库总数替代有效证据数。

### 9.2 March7thAssistant：Loop/Docker 失败调度

| 观察对象 | 踩坑或失败现象 | 暴露渠道 | 根因 | 修复方式 | 新增测试 | 是否复发 | 对本项目的启示 |
|---|---|---|---|---|---|---|---|
| `main.py::run_main_actions` 失败分支 | Loop/Docker 下子任务失败后退出，容器重启重复初始化；issue #1366 报告 52 次 PID1 初始化 | issue #1366、commit `9026d76b6b672ffce939a196ef09c2b5e7dde368`、Windows CI job 133037676131 | 失败分支绕过 `after_finish_is_loop` 和 `continue` | 非 GUI 且 Loop 时统一收尾、等待并继续；单次/GUI 保持失败退出 | `tests/test_tasks/test_scheduled_loop.py` 覆盖 startup/finished/failed/zero_duration | 同一故障窗口内报告 52 次初始化；不是修复后回归 | 常驻调度器不能把进程退出和容器重启当调度；失败收尾、等待和锁释放需单独测试 |

本地 clean-room 验证：`scripts/validate_peer_scheduling.py` 对比朴素失败即退出与有界等待续跑。实测朴素策略完成 2 轮后退出 1 次；适配策略完成 3 轮、等待 1 次、退出 0 次；单次运行失败与等待失败负对照均 fail-closed。证据：`data/reports/iteration203_peer_evolution/local_validation/scheduling.json`、`scheduling.log`、`tests/test_peer_scheduling_validation.py`。这证明独立状态机行为，不证明生产调度器或真实游戏任务。

### 9.3 StarRailCopilot：Git 配置缓存与 fileMode 误判

| 观察对象 | 踩坑或失败现象 | 暴露渠道 | 根因 | 修复方式 | 新增测试 | 是否复发 | 对本项目的启示 |
|---|---|---|---|---|---|---|---|
| `deploy/Windows/git.py::GitManager.git_repository_init` 更新判定 | 内容未变仍被判本地修改，阻止更新 | PR #1065、commit `6e9dd21eea45b60c3a277be500dcf1655b8f9b1b` 差分 | `git init` 后沿用旧配置缓存，未强制 `core.fileMode=false` | 清空并重读 `.git/config`，仅非 false 时写 local 配置 | 上游未提供回归测试；本项目补 clean-room 幂等与陈旧缓存测试 | 20 个采样提交内仅 1 次明确暴露 | 初始化/更新器要刷新配置；不能把文件权限差异当内容冲突 |

本地 clean-room 验证：`scripts/validate_peer_config_refresh.py` 构造“缓存 true、磁盘 false”的陈旧状态，识别 stale 后刷新为 false；第二次刷新 SHA-256 不变。证据：`data/reports/iteration203_peer_evolution/local_validation/config_refresh.json`、`config_refresh.log`、`tests/test_peer_config_refresh.py`。输入是 fixture，不调用真实 Git，不证明真实更新器。

### 9.4 StarRailAssistant：输入 API 成功不等于游戏生效

| 观察对象 | 踩坑或失败现象 | 暴露渠道 | 根因 | 修复方式 | 新增测试 | 是否复发 | 对本项目的启示 |
|---|---|---|---|---|---|---|---|
| CurrencyWarsPlus 商店 F/D 输入 | API 返回成功但游戏无响应，购买/刷新不推进 | PR #262 讨论、commit `f9c59008503b81b5a005dff84d3e61e80aaf929d`、`tests/test_cw_shop_input_reliability.py` | 非拉丁键盘布局下逻辑键映射可返回 -1；OS 接受不等于游戏后置状态改变 | 使用物理扫描码，增加焦点/停止门禁、50ms 保持、`finally` 释放，并用画面状态确认 | `test_experience_purchase_uses_layout_independent_input_and_confirms_game_progress` | 20 个采样提交内修复后未见复发；样本不能推断总体频率 | 输入发送和 `action_verified` 必须分离；真实输入默认禁用，启用前须明确授权并验证后置状态 |

本地验证只运行现有 postcondition 测试：`python -m pytest tests/test_real_mode_tools.py -k postcondition -q`，结果 `6 passed, 95 deselected`。覆盖 present/absent 成功条件与缺失后置条件失败。证据：`data/reports/iteration203_peer_evolution/local_validation/sra_postcondition.log`。测试使用 fixture，不证明真实键盘布局、真实游戏焦点或真实付费结果。

### 9.5 研究结论与本地验证边界

| 类别 | 结论 | 落地方式 |
|---|---|---|
| 可直接复用 | 无 | 三个项目分别为 GPL-3.0/AGPL-3.0，与本项目 MIT 许可证兼容性未论证；不直接复制代码 |
| 值得 clean-room 改写并已实测 | Loop 失败等待续跑、fileMode 配置刷新、输入后置状态门禁 | 前两者已有独立脚本和负对照；后者运行现有 postcondition 测试，但仍是 fixture |
| 只能借鉴思路、尚未实测有效 | 集中运行路径、颜色距离缓冲复用、`locate_first`、日志流广播 | 未接入生产路径，不宣称性能或可靠性提升 |
| 不推荐 | 直接复制 copyleft 代码；未做等价性/性能基准就采用硬件阈值优化；以 API 成功代替画面后置验证 | 保留 OpenCV/NumPy 参考路径和真实输入禁用门禁 |
| 需补测试 | 调度失败等待、配置刷新幂等、键盘布局/焦点/停止/释放、跨线程日志退订与关闭、首匹配差分与 uint8 边界 | 已有前三类控制材料测试；真实键盘与生产调度仍 blocked |

审计产物：`data/reports/iteration203_peer_evolution/research_audit.json` 的 11 项检查全部通过，绑定 3 份 findings、1 份 exclusions 和 3 个 observed 本地验证；`audit.log` 记录退出状态。该通过只说明研究证据结构完整，不等于总目标完成。

