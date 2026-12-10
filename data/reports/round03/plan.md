# round03 方案（Plan 闸门记录）

> 说明：Plan 闸门通过方式 —— 2026-12-10 18:38 用 ask_user 向用户征询本轮方向，
> 60 秒内未获答复，系统按"超时自动选择"机制选中了推荐项 **B 第一屏外壳 + 补 round02 门禁残留**
> 以及"跑一次独立复审"。**这不是用户的确认**，用户可随时改。若用户改选，状态文件
> `round03_state.json` 的 `plan_gate.auto_selected` 字段已如实记录。

## 一句话登记

- 假设：把"成品定义"里点名的第一屏（四入口 + 状态/截图 + 三按钮）真正做出来并接到
  `start_astralpilot.bat` 启动链上，同时把 round02 复审指出的门禁残留修到可复核，
  能让总目标从"有骨架"变成"人能亲手打开、看见、点"。
- 最小功能：第一屏窗口（只读观察）+ 授权门禁加固（令牌化 / 禁止影子化 / 审计链运行时自检 /
  交付前窗口重验 / 释放不卡键 / 任务绑定 / 可执行停止条件）。
- 原始材料：`astralpilot/action/{base,win32ctl,mock,authorization}.py`、
  `astralpilot/gui/{app,context,utils}.py`、`astralpilot/cli.py`、
  `astralpilot/capture/window.py`、`astralpilot/runtime/{bootstrap,engine}.py`、
  `data/reports/round02/independent_review_final.json`。
- 成功判据：
  1. `start_astralpilot.bat` 起可见窗口，第一眼就是左四入口 / 右状态+最近识别截图 / 底三按钮；
  2. 三个按钮各有响应；急停实测 < 1000 ms；
  3. 未授权时"授权执行"只提示不授权，dry-run 全程 0 次真实键鼠输入；
  4. 游戏窗口不存在/最小化时状态显示失败，不假装成功；
  5. round02 复审的 13 项失败场景在当前树上逐条复测（自写控制脚本，不照抄复审结论）；
  6. 全量回归退出码 0；独立复审给出结论。
- 失败判据：任一按钮无响应；急停 >= 1 秒；出现"已授权"假象；控制脚本仍有产品可达绕过；
  全量回归非 0；独立复审发现产品可达绕过。
- 独立验证机制：① 自写控制脚本 `data/reports/round03/gate_control.py`（12 个场景，终端调用全部替换为记录器）；
  ② 未参与实现的 verifier 子 Agent 独立复审；③ headless GUI 行为测试 `tests/test_first_screen.py`。

## 界面草图（文字版）

```text
+---------------------------------------------------------------------------+
| 任务入口        | 当前状态                                                 |
| [每日任务]      |  当前任务   每日任务                                      |
|  主线推进       |  运行模式   dry-run（只读观察，不发送键鼠输入）           |
|  宝箱开启       |  授权状态   未授权（真实输入已禁用）                      |
|  锄大地         |  目标界面   daily_training / reward_popup / mail         |
|                 |  画面来源   真实游戏窗口「崩坏：星穹铁道」hwnd=1234       |
| 判定口径说明    |  识别场景   daily_training                                |
| (黄色安全提示)  |  可信度     0.912                                         |
|                 |  识别耗时   118.4 ms                                      |
|                 |  状态       观察中（dry-run）                             |
|                 |  急停       —                                             |
|                 +---------------------------------------------------+
|                 | 最近一次识别截图                                        |
|                 | +---------------------------------------------------+    |
|                 | |            [最近一帧画面缩略图]                  |    |
|                 | +---------------------------------------------------+    |
|                 | 18:45:14 · 真实游戏窗口 · 场景 daily_training · ...       |
+---------------------------------------------------------------------------+
| [开始（dry-run）] [授权执行] [急停]                          [完整工作台]  |
+---------------------------------------------------------------------------+
```

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/gui/first_screen.py` | 第一屏窗口、只读观察线程、识别编排、审计留痕、急停 | 新增 |
| `astralpilot/gui/app.py` | 抽出 `prepare_qapplication()`，第一屏与工作台共用字体/暗色 | 改动 |
| `astralpilot/cli.py` | `gui` 默认起第一屏，`--workspace` 起原工作台 | 改动 |
| `astralpilot/action/base.py` | 门禁状态令牌化、只读 property、禁止子类影子化、直连授权作用域、任务上下文 | 改动 |
| `astralpilot/action/authorization.py` | 任务绑定、可执行停止条件、审计链运行时自检 | 改动 |
| `astralpilot/action/win32ctl.py` | 交付前窗口重验、释放模式方向约束、先释放后审计、intent 传递 | 改动 |
| `astralpilot/action/mock.py` | 合成后端显式登记 | 改动 |
| `astralpilot/runtime/engine.py` | 运行时把任务 id 交给控制器（授权任务绑定） | 改动 |
| `tests/test_first_screen.py` | 第一屏 headless 行为测试（7 条） | 新增 |
| `tests/test_authorization_gate.py` | round03 门禁闭环回归（新增 12 条） | 改动 |
| `scripts/capture_first_screen.py` | 第一屏可视证据抓取（离屏 PNG） | 新增 |

## 依赖清单

**不新增任何运行时依赖**。第一屏只用已有的 PySide6 + numpy + opencv；
门禁加固只用标准库。新增依赖数 = 0（上限 5）。

## 本轮验收清单（我能亲手执行）

1. `start_astralpilot.bat` → 弹出第一屏窗口（左四入口 / 右状态+截图 / 底三按钮）。
2. 点「开始（dry-run）」→ 右侧显示最近一次识别截图与场景判断；游戏没开时显示失败原因。
3. 点「授权执行」→ 弹出"未授权"说明，不产生授权。
4. 点「急停」→ 1 秒内停住，界面报出实测耗时。
5. `python -m pytest tests/test_first_screen.py` → 7 passed。
6. `python data/reports/round03/gate_control.py` → 12 个场景全 PASS。
7. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不做真实键鼠执行闭环（未获当轮授权；授权门禁保持 fail-closed）。
- 不做 OCR/模板基线的阈值冻结（留给下一轮 candidate C）。
- 不改十页签工作台的既有功能（只在第一屏加一个入口按钮）。
- 不推 GitHub（本轮方向来自自动选择，推送属外部可见动作，留给用户确认）。
