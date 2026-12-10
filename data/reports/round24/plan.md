# round24 方案（G20）：第一屏订阅拒绝事件——真实执行路径的"没动作"也要显示出来

## 1. 现状（observed）

- round23 把拒绝做成了运行时事件 `Ev.CONTROL_REFUSED`，但**没有默认消费者**：
  第一屏显示的仍是"直接读计数"，真实执行路径（授权后真机）的拒绝还没进第一屏。
- 事件总线与 GUI 之间已有现成的桥（`gui/bridge.py` 的 `BusBridge`：事件 → Qt Signal → 主线程）。

## 2. 本轮唯一功能

**第一屏订阅 `Ev.CONTROL_REFUSED`，收到就把「安全拒绝」行更新成次数 + 原因**（并写一条审计）。

## 3. 本轮假设

拒绝事件已经有了，只差一个消费者；按仓库既有的"回调只 emit Signal、控件更新回主线程"范式接上即可，
不需要改引擎也不需要改任务层。

## 4. 本轮不做

- 不改门禁/授权口径；不连游戏、不发真实输入、不推 GitHub；
- 不做跨会话采集（F）；不把按钮模板接进正式库。

## 5. 模块清单

| 模块 | 改动 |
|---|---|
| `astralpilot/gui/first_screen.py` | 新增 `controlRefused = Signal(dict)`；构造时订阅 `GLOBAL_BUS` 的 `Ev.CONTROL_REFUSED`；关闭窗口时退订 |
| `astralpilot/gui/bridge.py` | `BusBridge` 增加 `control_refused` 信号与事件映射（工作台也能收到） |
| `tests/test_refusal_visibility.py` | 新增 1 条：发布事件 → 第一屏行更新 |
| `data/reports/round24/` | 方案、报告、状态、证据哈希 |

## 6. 依赖清单

新增运行时依赖 **0 个**。

## 7. 验收清单

1. 发布 `Ev.CONTROL_REFUSED` → 第一屏「安全拒绝」行显示次数与原因，并写审计；
2. 关闭窗口后不再收到事件（退订）；
3. 合成四类任务链仍 4/4；全量回归退出码 0。

## 8. 判据来源

- 硬线：目标提示词 §1「不可逆操作误触发 = 0」；
- round23 的事件定义与 `gui/bridge.py` 的既有范式；
- 铁律 5.4：结论挂命令、路径、实测数字。