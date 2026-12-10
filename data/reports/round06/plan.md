# round06 方案（Plan 闸门记录）

## 方向来源

round05 收尾后的候选里，**G2 拒识证据链**与**§2 验收第 3 条**（"喂一段真人录屏或真实截图，
识别结果与帧的对应关系可复核"）指向同一件事：第一屏目前只能看**实时窗口**，
不能喂截图、也不画命中框、不说清"为什么拒识"。这条验收项目前是**未满足**的，
且它不需要用户材料（磁盘上已有真实帧），所以本轮做它。

## 一句话登记

- 假设：把"导入截图 → 识别 → 命中框 → 结论与拒识原因 → 审计"这条链路接到第一屏上，
  就能让"识别结果与帧的对应关系"从口头说明变成**可复核的证据**（截图 + sha256 + 审计行）。
- 最小功能：左栏加"导入截图（离线识别）"；识别器输出证据字段；帧上画模板命中框与结论条；
  审计写 imported_frame 事件。
- 原始材料：`astralpilot/gui/first_screen.py`、`astralpilot/core/types.py`（LOGICAL_W/H）、
  `scripts/capture_first_screen.py`、真实帧 `data/real_frames/login_live_20261129/frame_00_initial.png`。
- 成功判据：
  1. 导入一张真实帧 → 界面给出识别场景、可信度、**拒识原因**、模板命中数、sha256；
  2. 模板命中框**画在帧上**（帧-结果对应关系肉眼可复核）；
  3. 审计日志有 imported_frame 事件（含 sha256、结论、拒识原因、命中列表）；
  4. 读不出来的文件 → 显示失败，不假装成功；
  5. 导入全程 0 次真实键鼠输入；
  6. 底栏仍然**恰好三个**按钮（导入入口放左栏）。
- 失败判据：导入后只有结论没有证据；框画错位置（坐标没按逻辑分辨率换算）；
  审计缺字段；底栏按钮数变了；导入触发任何输入。
- 独立验证机制：headless 行为测试（4 条新 + 9 条既有）；离屏抓图作为可视证据；
  全量回归。

## 模块清单

| 模块 | 职责 | 新增/改动 |
|---|---|---|
| `astralpilot/gui/first_screen.py` | 识别器输出证据；`draw_evidence` 画框；导入入口与审计 | 改动 |
| `scripts/capture_first_screen.py` | `--import` 抓"真实帧 + 命中框 + 结论"的可视证据 | 改动 |
| `tests/test_first_screen_import.py` | 导入链路 4 条行为测试 | 新增 |

## 依赖清单

**不新增任何运行时依赖**（只用已���的 numpy/opencv/PySide6）。

## 本轮验收清单

1. `python -m pytest tests/test_first_screen_import.py tests/test_first_screen.py -q` → 13 passed；
2. `python scripts/capture_first_screen.py --import data/real_frames/login_live_20261129/frame_00_initial.png --out data/reports/round06/first_screen_import.png`
   → 生成带命中框与结论的第一屏截图；
3. `python -m pytest -q` → 退出码 0。

## 本轮明确不做

- 不做真实键鼠执行（未授权）；不改界面图与模型；不推 GitHub。
- 不做四类任务的 dry-run 任务链（下一轮候选 D）。
