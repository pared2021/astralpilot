# 架构设计

执行范式：**拍一张 → 认一认 → 想一想 → 按一下**，外加一条贯穿始终的**自我迭代回路**。

```
┌────────────────────────────────────────────────────────────────────────┐
│                              runtime/engine                            │
│   循环: grab → perceive → estimate → decide → send → reward → learn    │
└───┬──────────┬──────────────┬─────────────┬──────────────┬─────────────┘
    │          │              │             │              │
 capture   perception      cognition      action        memory/learning
 拍一张     认一认           想一想         按一下         自我迭代
```

## 1. capture（拍一张）

`CaptureSource` 抽象 + `FrameProducer`（限频/序号/统计）。实现：

- `WindowCapture`：真实游戏窗口。**遮挡感知的逐帧后端选择**（借鉴并强化 M7A）：
  最小化→拒绝；前台且未遮挡→`mss`（3~8ms）；后台或被遮挡→`PrintWindow(PW_RENDERFULLCONTENT)`
  （抓窗口自身内容，与遮挡无关）。每 N 帧做 mss/PrintWindow 交叉校验，防"静默拍错窗口"。
  DPI 感知、客户区原点导出（供输入坐标换算）。
- `FileReplayCapture`：回放录制帧，离线调试识别层。
- `SyntheticCapture`：桥接 `mockgame`，让整套引擎在无游戏时可端到端验证与训练。

`Frame` 统一持有**真实像素**与懒加载的 **1920×1080 逻辑视图**；所有识别在逻辑空间进行，
真实坐标 = 逻辑 × `frame.scale`。合成环境在抓帧时把**环境真值**写入 `Frame.meta['truth']`，
供评测对齐（决策层读不到它，避免作弊）。

## 2. perception（认一认）

三路证据，按预算调度（`PerceptionEngine`）：

- **模板匹配** `TemplateMatcher`：图像金字塔粗匹配→候选区精修→NMS；
  零方差模板自动改 `TM_SQDIFF_NORMED`（CCOEFF 对零方差模板返回值无意义）；
  超大模板不参与界面判别；SIFT 特征匹配作版本更新兜底；HSV 颜色匹配供小地图光点探测。
- **OCR** `OcrEngine`：RapidOCR(ONNX)；整屏 OCR 1000ms+ 而 ROI OCR 几十 ms，
  因此**只在登记了 ROI 的界面跑 ROI**，整屏 OCR 仅作低频兜底；结果按帧缓存。
- **神经网络** `UiNetPredictor`：PilotNet（自包含残差 CNN，2M 参数）双头——
  多标签界面分类（sigmoid+BCE，popup/断线可叠加）+ L2 归一化 embedding。
  **开集拒识** `OodDetector`：Deep kNN + Mahalanobis + 温度标定三票融合，
  阈值用**留出类**按目标 FPR 自动标定；拒识时引擎不执行任何动作，落盘进人工标注队列。
  后端 Torch+CUDA（P50 8.1ms）；ONNX 作为可移植后备（CPU 192ms，已实测对比淘汰为主路径）。

`AssetStore` 管理素材与 metadata（template_id / screen_id / rect / kind / label / text / threshold），
`assets/templates/<ns>/index.yaml` 为登记处；`scripts/build_screen_graph.py` 内含**自动判别力审计**：
跨界面实测每个锚点 → IDF 软降权 + 硬剔除(>3 界面) + 自动派生 `exclude_templates`。

## 3. cognition（想一想）

- `ScreenGraph`：数据驱动界面图（`assets/screens/screens.yaml`，由 specs+审计自动生成；真实界面节点由生成器显式补充）。
  节点含锚点权重/关键词/OCR 语义组与排斥组/排斥词/排斥锚点/OCR ROI/overlay/actionable；
  边为类型安全的 `ActionSpec`（click_template/click_ratio/key/wait/click_point + cost + passive）。
  **Floyd-Warshall 全源最短路**；`passive` 边（对话结束、战斗胜利、加载完成）有代价下限 3.0，
  防止被当成廉价捷径规划出语义荒谬的路径。
- `StateEstimator`：三路证据加权融合 + 一致性奖励 + 强证据直通 + 排斥否决 + 叠加层单列；
  输出 `ScreenEstimate`（`screen_id`=底层界面，`primary`=叠加层优先的主界面，与游戏语义及真值口径一致）。
- `Planner`：决策优先级 = 叠加层关闭 → 未知界面脱困阶梯（Q 值排序）→ 任务领域处理器 →
  界面图寻路（被动跳执行"推进动作"）→ 可用边（Q 策略 ε-贪心）→ 等待。
- `Navigator`：**闭环视觉伺服**做大世界移动（不录路线）：小地图 HSV 光点探测
  （宝箱黄/敌人红/采集绿/NPC 蓝/传送青）→ 转到目标位于正上方 → 按距离比例前进 → 交互；
  `TurnCalibrator` 在线学习"鼠标位移→实际转角"。被打断（遇敌）后自愈，因为目标是"当前最近的光点"
  而非"路线第 N 个路点"。无目标时**前沿探索**：航位推算积分自己发出的指令（转角用校准值、
  位移用速度×时长），碰撞用整帧帧差检测（地形随位置滚动，撞边界时帧差恰为 0）；
  覆盖标记用"格心距 ≤ 小地图半径−格半对角线"的圆盘，保证已覆盖格内任意点都曾可见；
  `explore()` 走向最近的未覆盖前沿格，朝同一格连撞 3 次判不可达换目标。
  曾因无记忆螺旋探索漂到世界边缘沿边界震荡 ~100 步（chest 9/10 判负），此机制根治。
- `RewardEstimator`：真实运行时无 oracle，奖励从可观测进度信号推断
  （OCR 计数正向变化 / 界面推进 / 点击后画面变化 / 卡死 / 重复动作 / 未知界面）。

## 4. action（按一下）

`Controller` 抽象：逻辑坐标 → 设备坐标（含拟人化抖动）。实现：

- `Win32Controller`：`SendInput`；键盘发**扫描码**（DirectX/Unity 忽略虚拟键码）；
  鼠标绝对归一化坐标（多屏稳）；视角转动用相对位移；贝塞尔轨迹。
- `DirectInputController`：键盘走 pydirectinput（部分游戏更兼容）。
- `BackgroundController`：`PostMessage`（仅菜单类操作；Unity 对后台鼠标消息支持差，明确报错而非静默失效）。
- `MockController`：驱动合成环境，并把环境反馈（reward/真值）作为**评测参照**暴露给引擎。
- `HotkeyListener`：F12 急停 / F11 暂停（独立线程，主循环卡死也能触发）。
- `HumanPresenceGuard`：**绝不和人抢控制权**。低级钩子读 `LLMHF_INJECTED`/`LLKHF_INJECTED`
  区分真人与机器人输入；真人活动→释放按键+grace 期让出；游戏非前台/会话锁定→不发送。

## 5. memory / learning（自我迭代）

`ExperienceStore`（SQLite）四张表 + 版本表：

- `experience`：每步 (state, action, reward, next_state) 四元组；
- `labels`：伪标签（teacher=模板≥0.95 / OCR 关键词唯一命中）与人工标注，供增量训练；
- `qvalues`：界面图上的表格型 Q-learning（TD(0)），学"哪个脱困动作/哪条边回报高"；
- `runs` / `model_versions`：每次运行与每次模型迭代的指标快照，用于"哪条路径更优"的对比。

`SelfImprover` 一轮迭代 = 导出标注 → 合并数据集 → 重训 → **回归门禁**
（新模型闭集 acc 与开集 AUROC 不得劣于旧模型，否则自动回滚备份）→ 记录版本。
另有 kNN 库在线扩充（新确认样本并入 OOD 流形，无需重训）。

## 6. runtime / tasks / gui

- `Engine`：单步闭环 + 子目标驱动 + 安全看门狗（卡死/同界面点击上限/运行时长/急停/让出）。
  **二次感知**：估计置信不足时强制 OCR 复核再估计（应对"同一界面多视觉状态"）。
- `Task`：`subgoals()` 声明目标 + `handle_screen()` 领域处理器 + `parse_progress()` 进度解析
  （OCR/事件双通道，不依赖环境真值）。四个任务：daily / main_story / chest / farming。
- `gui`：PySide6 + qfluentwidgets；只订阅 EventBus，长任务在 QThread（见 `astralpilot/gui/`）。

## 7. mockgame（合成环境）

24 界面状态机 + 2D 大世界（玩家位姿/宝箱/敌人/采集/NPC/传送点）+ 对话树（含 3 章主线链）+
战斗/结算/弹窗/断线扰动 + 小地图几何（朝向扇形随 heading 旋转）。
接受与真实控制器**完全相同**的 `Action`；渲染 <10ms/帧；同 seed 逐像素可复现；
提供 `force_screen`、黄金路径自检、模板导出、数据集导出。
它是"无游戏也能验证/训练"的基础，也是 e2e 评分的真值来源。

## 8. 关键设计决策记录

| 决策 | 选择 | 否决的备选 | 理由（实测） |
|---|---|---|---|
| 推理后端 | Torch+CUDA | ONNX+CPU | 8.1ms vs 192ms |
| backbone | 自包含 CNN | torchvision 预训练 / ViT | 预训练需联网破坏可复现；ViT 小数据喂不饱 |
| 大世界移动 | 视觉伺服 | 录制路线回放 | 路线换分辨率/被打断即失效（同类项目短板） |
| 界面判断 | 模板+OCR+NN 融合 | 纯规则表 | 规则表遇状态变体即崩（实测 assign 领取后模板全失效） |
| 未知界面 | 拒识+标注队列 | 硬猜最高分 | 硬猜会乱点；拒识代价只是暂停 |
| 被动转移 | 高代价边+推进动作 | 普通边 / 丢弃 | 普通边产生荒谬捷径；丢弃导致图断连卡死 |
| 策略学习 | 表格 Q-learning | 深度 RL | 无可靠奖励信号、样本极少、封号代价不可逆 |
