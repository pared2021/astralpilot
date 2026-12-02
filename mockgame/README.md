# mockgame — 合成星穹铁道环境（Mock HSR）

AstralPilot 的"健身房"：用 OpenCV/NumPy 纯软件渲染的迷你游戏模拟器。接受与真实控制器
完全相同的 `astralpilot.core.types.Action`（逻辑坐标 1920x1080），渲染 BGR 帧，维护
界面状态机 / 大世界 / 战斗 / 每日任务进度，输出多标签界面真值与稀疏进度奖励。

## 快速上手

```python
from mockgame import MockHSREnv
from astralpilot.core.types import Action

env = MockHSREnv(seed=0, scenario="sandbox")     # 1920x1080 BGR
obs = env.reset()
obs = env.step(Action.click(960, 665))           # 点击「开始游戏」
obs = env.step(Action.wait(1.0))                 # 虚拟时钟推进，加载自动结束
print(obs.info["screen_id"], obs.info["screen_labels"], obs.reward)
obs = env.step(Action.hold_move(["w"], 1.0))     # 大世界前进 6 米
obs = env.step(Action.turn(dx=120))              # 右转 19.2 度
```

## 核心语义

- **界面**：24 个 `screen_id`（见 `screens.py` 的 `SCREEN_IDS`），锚点/关键词/界面图全部数据驱动。
  `popup`、`network_error` 是可叠加层；叠加时 `env.screen_id` 按 popup > network_error > 底层取值，
  `env.screen_labels` 为多标签 dict（`world` 靠近可交互物时同时激活 `interact_prompt`）。
- **时间**：虚拟时钟 `env.elapsed`；每个 step 基础推进 0.1s，WAIT/HOLD_MOVE 按其时长推进；
  loading(0.8~2s)、cutscene(3s)、开箱动画(0.5s)、自动战斗回合(0.6~1.2s) 均按时钟自动结束，绝不 sleep。
- **大世界**：240x240 米，12 像素/米，地形随玩家滚动；小地图圆心 (160,160) 半径 130，
  朝向扇形严格按 heading（0=北/上，顺时针）旋转，顶部有指南针条，可用于视觉里程计校验。
- **移动**：`HOLD_MOVE(['w'],t)` 前进 `6*t` 米（t≤3）；a/d 平移、s 后退不改朝向；`MOVE(dx)` 转 `dx*0.16` 度。
- **scenario**：`sandbox` / `daily` / `main_story` / `chest`(12 宝箱) / `farming`(8 敌+10 采+6 箱) /
  `stress`(popup_prob=0.15, network_error_prob=0.05, fps_overlay, ui_shift=6)。
- **扰动**：`env.set_perturbation(brightness/contrast/gamma/noise_sigma/blur/jpeg_quality/
  ui_shift_px/scale_jitter/popup_prob/network_error_prob/fps_overlay)`，全部受 seed 控制可复现。
- **确定性**：相同 seed + 相同 Action 序列 → 逐像素相同帧序列（内部使用 `random.Random(seed)`）。

## reward 表（稀疏、真实进度信号）

| 事件 | 奖励 | 事件 | 奖励 |
|---|---|---|---|
| 开宝箱 | +5 | 章节完成 | +20 |
| 击杀敌人 | +3 | 体力刷本完成 | +4 |
| 采集 | +1 | 主线对话推进 | +0.5/节点 |
| 实训任务完成 | +2/条 | 领取实训奖励 | +6 |
| 邮件一键领取 | +3 | 派遣领取 / 签到 | +2 / +2 |
| 无效动作 | -0.2 | 同一界面卡死 >20 步 | -0.5/步 |
| popup 未关闭继续操作 | -0.1 | | |

## 配套工具

```bash
python -m mockgame.selftest          # 全部自检 + 六条 scenario 黄金路径（退出码 0=全过）
python -m mockgame.assets_export     # 导出锚点模板到 assets/templates/ + index.yaml
python -m mockgame.dataset_export 40 # 导出训练集（每类 N 张，含扰动/多标签/unknown 拒识类）
```

注意：dataset_export 默认 per_class=120（24 类共 2880 张 PNG，噪声扰动帧不可压缩，约 4~5GB），
按需调小 per_class。

## 模块结构

| 文件 | 职责 |
|---|---|
| `env.py` | MockHSREnv：状态机、step/reset、奖励、叠加层、force_screen |
| `env_actions.py` | 动作分发 mixin：点击/按键/移动命中测试、对话树、战斗推进、奖励常量 |
| `env_render.py` | 渲染 mixin：锚点布局（扰动偏移）、逻辑帧渲染、扰动后处理 |
| `screens.py` | 24 界面的 AnchorSpec/ScreenSpec/AnchorInstance 声明（数据驱动） |
| `world.py` | Chest/Enemy/Harvest/Npc/WorldState 与 scenario 生成、导航查询 |
| `dialogs.py` | 对话树（主线 3 章 + NPC 闲聊） |
| `renderer_world.py` | 地形缓存、大世界视图、小地图、指南针 |
| `renderer_ui.py` | 其余界面渲染 |
| `draw.py` | PIL 中文文本（缓存）、图元 |
| `assets_export.py` / `dataset_export.py` / `selftest.py` | 素材/数据集/自检 |

已知局限：`force_screen()` 仅供自检与数据集导出使用；主线任务点位置固定不随章节变化；
战斗无失败分支（队伍 HP 不会归零）；地图界面传送点为固定屏幕坐标而非真实世界投影。
