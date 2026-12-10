# round13 方案（G8 真实标题屏/登录界面支持）

## 1. 现状账本（observed）

- 冻结干净集 17 帧：daily_reward 2 / daily_training 3 / **login 12**；场景 top-1 = 17.6%（3/17）。
- 干净集里 12 帧是游戏真实标题屏（label=login，目视复核：右侧 公告/更新/设置/登出/退出 竖排按钮 + 底部「点击进入」+ 左下版本号）。
- `assets/screens/screens.yaml` 的 `login` 节点只有 mock 锚点（`mock/login/title` 等），真实画面必然落 unknown/world → **12/17 必然判错**。
- 现有真实模板 25 张，覆盖 world/map/interact_prompt/phone_menu/task_menu/travel_stories/battle，**没有 login**。
- 12 张 login 帧互为近重复（dHash 汉明 ≤8 的对数 57/66，最小 2）：它们是同一画面 + 视频背景，**不能互相充当泛化测试集**。

## 2. 本轮假设

真实标题屏判错不是模型问题，是**素材缺口**：界面图缺真实锚点。给 `login` 节点补真实模板锚点后，
真实标题屏应能从 unknown/world 变为 login；命中率只作**功能证据**，跨会话泛化仍属 F 的采集范围。

## 3. 本轮唯一最小功能

为 `login` 界面接入 **1~2 个真实模板锚点**（从真实标题屏帧裁剪，经负对照筛选），并在真实帧上实测命中。

## 4. 本轮不做

- 不做真实键鼠输入、不连游戏、不推 GitHub。
- 不改 round04 的冻结集与基线产物（v1 保留），另出 v2 口径并披露差异。
- 不上神经网络、不新增运行时依赖。

## 5. 界面草图（第一屏无结构改动）

第一屏仍为：左（四任务入口 + 观察/导入/采集计划）｜右（当前状态 + 最近识别截图 + 命中框）｜底（三按钮）。
本轮的唯一用户可见变化：导入/观察到真实标题屏时，右侧「当前状态」显示 **登录界面**（此前显示 unknown / 世界），
并在识别截图上画出真实锚点命中框。

## 6. 模块清单

| 模块 | 改动 |
|---|---|
| `assets/templates/real/login/*.png` + `assets/templates/real/index.yaml` | 新增真实模板与索引条目 |
| `assets/templates/thresholds.yaml` | 新增模板阈值 |
| `scripts/build_screen_graph.py`（REAL_ANCHORS） | login 节点登记真实锚点 |
| `assets/screens/screens.yaml` | 重新生成（登录节点多两个锚点） |
| `scripts/build_frozen_real_test_set.py` | 不改；另出 round13 的 v2 manifest |
| `tests/test_real_login_anchor.py` | 新增：素材存在 / 界面图接线 / held-out 命中 / 负对照不命中 |

## 7. 依赖清单

新增运行时依赖 **0 个**（全部用既有 opencv / numpy / pyyaml）。

## 8. 验收清单（本轮）

1. 模板文件 + index.yaml 条目 + screens.yaml 锚点三者齐全（脚本可校验）。
2. 真实标题屏帧上 TemplateMatcher 命中 ≥ 1 个 login 锚点（实测分数落盘）。
3. 负对照：非 login 真实帧（world/map/mail/main_menu 等 17 帧 + 错窗桌面帧）上不命中 login 锚点。
4. 重跑冻结集评测，login 类不再判 unknown/world；报告中明确披露「同会话近重复 → 功能证据而非泛化证据」。
5. 全量回归退出码 0（新增测试计入）。
6. 第一屏导入真实标题屏截图，右侧显示登录界面 + 命中框。

## 9. 判据来源

- 冻结评测：`data/reports/round04/frozen_test_set.json`、`scripts/evaluate_real_samples.py`（round04 口径不变）。
- 界面图：`scripts/build_screen_graph.py`（单一来源，不手工编辑 screens.yaml）。
- 素材入库：`scripts/capture_templates.py` 的 `save_template()`（含 index/thresholds 原子写）。
- 铁律 5.4：所有结论挂命令与实测数字，分级 observed / derived / asserted。