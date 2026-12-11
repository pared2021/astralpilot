# round33 方案（Plan 闸门）

> 无人值守（goal 模式自动推进）→ 方案写进状态文件。
> 本轮选题来自 round32 的**自检翻车**：同一根因（误点不可逆确认）在第二条路径上再次出现。

## 本轮选题：G32 把「绝不点确认」护栏从单点封成**全路径**硬检查

### 为什么必须做（铁律 5.5：同一根因第二次出现必须封成 Skill 硬检查）

round32 把护栏加在 `find_control`（语义关键词定位的总入口）。但裸跑复查发现：
**同一条硬线还有第二条路径没被护栏覆盖** ——

```text
路径 A（round32 已覆盖）：find_control -> click_control -> 关键词含「确认」-> 拒绝
路径 B（未覆盖）：advance_dialog 直接从 OCR 文本构造 Action.click_rect，不走 find_control
路径 C（未覆盖）：planner._detect_overlay 关叠加层时，边名没命中 close 过滤 -> 盲点右上角

实测证据（真实帧 m2_01_confirm.png）：
  - 路径 B：advance_dialog 这次恰好点了「取消」（x 排序在前），
    但那是**布局巧合**不是保证 —— 换个按钮顺序就会点到「确认」。
  - 路径 C：planner 给出的是 CLICK (1795,135)「未找到关闭按钮，尝试右上角」= **盲点**，
    不是点取消。根因：round32 的边名叫 click_btn_cancel_real，
    而 planner 的关闭边过滤条件是 name 含 close/关闭 或 tags 含 close -> **没命中**。
```

### 硬线口径

授权门禁管的是「有没有被授权执行」，管不了「授权执行时点的是哪个按钮」。
因此护栏必须覆盖**所有能产生点击的路径**，而不是某一个入口。

## 模块清单

| 模块 | 文件 | 改动 |
|---|---|---|
| 任务层护栏 | `astralpilot/tasks/common.py` | 护栏下沉：新增统一入口 `safe_click()`，所有任务层点击都过它 |
| 任务层护栏 | `astralpilot/tasks/common.py` | `advance_dialog` 的选项点击也过护栏 |
| 规划层护栏 | `astralpilot/cognition/planner.py` | 叠加层关闭动作过护栏 |
| 界面图 | `assets/screens/screens.yaml` + `scripts/build_screen_graph.py` | confirm_dialog 关闭边加 close 语义，让 planner 命中 |
| 硬检查 | `tests/test_confirm_dialog_guard.py` | 新增「所有点击路径都过护栏」的守卫测试 |
| 硬检查 | `tests/test_irreversible_click_guard.py`（新增） | 静态扫描：任务层/规划层不得出现未经护栏的 Action.click |

## 依赖清单

**新增运行时依赖 0 个。**

## 本轮验收清单

1. 路径 B：`advance_dialog` 在确认框里**不得**点「确认」（不论按钮左右顺序）；
2. 路径 C：planner 关 confirm_dialog 时**必须点「取消」**，不得盲点右上角；
3. 负对照：普通结算弹窗（只有确认键）行为不变；
4. 静态守卫测试：新增任何绕过护栏的 Action.click 都会让测试失败；
5. 合成四类任务链 4/4；全量回归 0 失败。

## 失败判据

- 只补路径 B 或只补路径 C（治标，不是封根因）；
- 护栏做成「任何含确认字的按钮都不点」（会把正常结算弹窗卡死）。
