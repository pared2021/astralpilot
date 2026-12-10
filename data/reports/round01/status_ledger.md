# round01 现状账本（2026-12-09）

分级：observed = 原始文件/日志/探针直接证明；derived = 按明确方法计算；asserted = 尚无证据；unverified = 没跑过。

## 1. 已有能力（有证据）

| 能力 | 证据 | 级别 |
|---|---|---|
| 一条命令启动链路存在 | `start_astralpilot.bat` → `python -m astralpilot.launcher` → `astralpilot.cli gui`；`python -m astralpilot.launcher --check` 退出码 0，日志 `data/reports/round01/launcher_check.log` | observed |
| GUI 能构造出窗口 | 探针 `data/reports/round01/probe_first_screen.py` 退出码 0；`probe_first_screen.json`：`window_title=星穹领航 AstralPilot`、`window_visible_offscreen=true`、`window_size=[1360,860]` | observed（offscreen，**非可见桌面窗口**） |
| 四类任务在代码里存在 | `astralpilot/tasks/{daily,mainstory,chest,farming}.py`；探针读出 `TASK_IDS=['daily','main_story','chest','farming']`、`TASK_NAMES={每日任务,主线推进,宝箱开启,锄大地}` | observed |
| 首页有画面预览与状态字段 | `astralpilot/gui/pages/dashboard.py` 有 `preview` 控件与 `lb_primary/lb_conf/lb_known/lb_overlays/lb_source/lb_action/lb_reason` | observed |
| 任务页有开始/暂停/继续/停止/连续试运行 | `astralpilot/gui/pages/tasks.py:257-264`；探针枚举到按钮文本含“停止” | observed |
| 引擎有 F12 急停热键 | `astralpilot/runtime/engine.py:562` `safety.emergency_stop_hotkey` 默认 `f12`，`on_stop=self.request_stop` | observed |
| 人类在场守卫存在 | `astralpilot/action/guard.py`（前台检测、物理输入让出、锁屏让出） | observed |
| 截图/识别/融合/模板/OCR 模块存在 | `astralpilot/perception/{matcher,ocr,fusion,assets,color_calib,image_hash,phone_menu,task_menu,uinet}` | observed |
| 真实语料与模型产物存在 | `handoff.json.datasets`：20 独立组 / 38 唯一帧 / 46 有效记录 / 6-of-8 目标覆盖，缺 `daily_training`、`sign_in`；`assets/models/uinet.pt` 等存在 | observed（读自 handoff 快照） |
| GitHub 仓库已建并同步 | `github_sync.json`：`status=synced`，`last_successful_commit_sha=97b4eee…`，`last_push.result=success` | observed |

## 2. 缺失能力（对照目标提示词第 1 节成品定义）

| 缺口 | 证据 | 级别 |
|---|---|---|
| 第一眼画面不是单窗口四入口布局 | 探针：导航是 10 个页签（首页/任务/画面识别/AI 模型/待标注/运行记录/设置/日志/目标采集/候选复核），四类任务只在“任务”页作为参数卡出现 | observed |
| 没有“授权执行”按钮 | 探针 `required_buttons_found={开始:true, 授权执行:false, 急停:false}` | observed |
| 没有“急停”按钮（只有 F12 热键） | 同上 | observed |
| 授权门禁实现缺失 | 全仓库检索 `授权|authoriz|allow_real_input|real_input` 仅命中 `astralpilot/gui/workers.py:1204` 的一处字段名 `"real_input_conversion": "Frame.to_real"`，无门禁实现；`guard.py` 是在场守卫，不是授权门禁 | observed |
| 真实键鼠闭环未验证 | `handoff.json.safety_boundary`：`real_input_authorized=false`、`keyboard_mouse_input_sent=false`；`gui_validation.real_task_loop_verified=false` | observed |
| 模板/OCR 基线的实测数字（第一版禁用 NN）尚未在本轮产出 | 现有真实评测数字来自 NN/融合（历史快照：融合 15/17=88.235%、NN 6/17=35.294%，来源为旧记忆，**本轮未复算**） | asserted / unverified |
| 统计阈值未冻结 | 目标提示词第 1 节明确“第一轮基线实测后由我确认冻结” | observed（规则） |
| 可见桌面窗口启动未验证 | 本轮只在 offscreen 下构造窗口；无人值守，不在用户桌面弹窗 | unverified（需用户亲手验） |
| 常驻规则文件缺失 | `AGENTS.md` 与 `.qoder/rules/*` 此前不存在；本轮已补建 | observed（已修复） |

## 3. 当前阻塞

1. **Plan 闸门**：目标提示词第 4 节要求用户确认前不写业务代码；本轮停在闸门。
2. **判据未定死**：阈值需基线实测后由用户冻结；5.2 规定判据没定死不写代码。
3. **真实输入授权缺失**：四类任务的真实闭环在 learning-first 下只能标 blocked。
4. **真实语料缺口**：`daily_training` 第二独立组、`sign_in` 真实帧缺失（`handoff.json.datasets.missing_targets`）。
5. **可见窗口验证需用户在场**：产品验收第 1、2 条必须用户亲手执行。

## 4. 继承的未提交状态（不得覆盖、不得删除）

`git status --short`（2026-12-09）：

```
 M HANDOFF.md
 M data/reports/handoff/validation.json
 M data/reports/objective_completion_audit/pytest.log
 M data/reports/objective_completion_audit/report.json
 M data/reports/objective_completion_audit/run.json
 M github_sync.json
 M handoff.json
?? data/reports/objective_completion_audit/cli.log
```

来源：上一目标（审计链/交接）的状态文件与一次完成审计输出。本轮不提交、不推送、不删除。

## 5. 本轮新增文件

- `AGENTS.md`
- `.qoder/rules/safety-boundary.md`
- `.qoder/rules/github-sync.md`
- `data/reports/round01/launcher_check.log`
- `data/reports/round01/probe_first_screen.py`
- `data/reports/round01/probe_first_screen.json`
- `data/reports/round01/probe_first_screen.log`
- `data/reports/round01/status_ledger.md`（本文件）
- `data/reports/round01/plan.md`
- `data/reports/round01/report.md`
- `data/reports/round01/round01_state.json`
