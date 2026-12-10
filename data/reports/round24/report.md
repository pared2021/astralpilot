# round24 六节报告（2026-12-13）：第一屏订阅拒绝事件（G20）

【本轮任务】

- 轮次：`round24`；方向：**G20 —— 给拒绝事件接上第一个默认消费者**。
- 本轮唯一功能：第一屏订阅 `Ev.CONTROL_REFUSED`，收到就把「安全拒绝」行更新成次数 + 原因，并写一条审计；
  工作台的 `BusBridge` 也加上同一事件的映射。
- 假设：拒绝事件（round23）已经有了，只差消费者；按仓库既有范式"事件回调只 emit Qt Signal、
  控件更新回主线程"接上即可，不用改引擎或任务层。
- 原始材料：`astralpilot/core/logger.py` 的事件总线、`astralpilot/gui/bridge.py` 的桥接范式、
  round22 的「安全拒绝」行。
- 成功判据：发布事件 → 第一屏行更新；关窗后不再收到；合成任务链仍 4/4；全量回归退出码 0。
- 失败判据：跨线程直接改控件（会崩）；退订遗漏（关窗后仍回调）。
- 独立验证机制：单测（发布 → 行更新）+ 聚焦回归 + 合成任务链 + 全量回归。

【步骤 1：实现】

```text
astralpilot/gui/first_screen.py
  FirstScreenWindow 增加 controlRefused = Signal(dict)（跨线程 → 主线程）
  构造时订阅 GLOBAL_BUS 的 Ev.CONTROL_REFUSED；回调只 emit Signal（不碰控件）
  新增 _on_control_refused(data)：更新「安全拒绝」行 + write_audit("control_refused")
  closeEvent 里退订（避免关窗后仍回调）

astralpilot/gui/bridge.py
  BusBridge 增加 control_refused 信号与 Ev.CONTROL_REFUSED 映射（工作台也能收到）

tests/test_refusal_visibility.py：新增 1 条（发布事件 → 第一屏行更新）
```

- 依赖：**新增运行时依赖 0 个**。

【步骤 2：运行验证】

- **新测试通过**：发布 `Ev.CONTROL_REFUSED` → 第一屏「安全拒绝」行显示 "3 次" 与原因文本。
- **聚焦回归**：`test_refusal_visibility` + `test_control_refusal_event` → **7 passed**。
- **合成环境四类任务链**：见状态文件。
- **全量回归**：见状态文件。

【步骤 3：结果自评】

- 达成了：拒绝可见性这条链**闭环了** —— 拒绝（round21）→ 计数（round22）→ 事件（round23）→ 第一屏（round24）。
  真实执行路径上的"没动作"现在也能进第一屏与审计。
- 没达成 / 风险：
  1. **工作台（十页签）只是加了事件映射**，还没有页面消费它并展示 —— 第一屏已经是产品主界面，工作台是次要；
  2. 计数仍是**进程级全局**（多任务并行会互相干扰；本项目单任务串行可接受）；
  3. 真机未验证（需当轮授权）；真实按钮类模板还没进正式库 → 真机上暂时不会产生拒绝。
- 自评：本轮是接线收尾；自 round21 起，连续四轮围绕"硬线相关的拒绝如何可见"逐步补齐。

【步骤 4：问题与修复】

1. **跨线程直接 emit 了 Event 对象**：`Signal(dict)` 不能接收 Event → 报
   "Cannot copy-convert Event to C++"。修法：回调里先 `dict(event.data)` 再 emit（与 BusBridge 同一范式）。
2. **退订必须有**：第一屏关闭后总线仍在，回调若继续发信号会打到已销毁的窗口 → closeEvent 里退订。

- 本轮最终结果：状态 **refusal_loop_closed**（拒绝 → 计数 → 事件 → 第一屏，闭环）。
- 安全口径不变：只读，**0 次真实键鼠输入**，未连游戏，未推 GitHub。
- 下一轮候选：
  - **F 跨会话真实素材采集**（需用户配合）：补按钮类真实模板与 rect 登记 → 真机上真的会拒绝、这条链才有实战数据；
  - **G21 工作台也展示拒绝**（把 BusBridge 的事件接到某个页面）；
  - **G14 阈值冻结口径定档**。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round24/round24_state.json`。