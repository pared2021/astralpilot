# round08 六节报告（2026-12-10）：步数预算归因（D2）+ 真实素材缺口一键化（F 前置）

【本轮任务】

- 轮次：`round08`；方向：round07 收尾候选 **D2 步数预算与探索效率**，
  并把 **F 真实模板采集**的前置工作做掉（"该采哪些界面"自动算，不让用户猜）。
- 本轮唯一功能：① 判定宝箱/锄大地是"预算不够"还是"逻辑上限"；
  ② 把真实素材缺口变成一条命令 + 第一屏一键可见。
- 假设：把步数预算当**变量**扫一遍，就能把"未通过"拆成"预算问题"与"逻辑问题"；
  而"该补哪些真实素材"可以从界面图 + 素材库 + 已采集清单里自动算出来。
- 原始材料：`astralpilot/tasks/{chest,farming}.py`、`astralpilot/gui/task_dryrun.py`、
  `assets/screens/*.yaml`、`assets/templates/real/`、`data/real_frames/*/manifest.json`、
  `scripts/capture_real_checklist.py`、`scripts/import_historical_real_frames.py`。
- 成功判据：① 给出可判读的归因结论；② 逐界面缺口清单；③ 清单能被既有采集脚本读；
  ④ 第一屏一键给出缺口与命令；⑤ 全程 0 次真实键鼠输入。
- 失败判据：只给"未通过"不给归因；清单采集脚本读不了；跳过 schema 校验。
- 独立验证机制：预算探针三档对照；清单 schema 契约测试；第一屏按钮 headless 测试；全量回归。
- 本轮明确不做：不采集真实素材（需用户配合）；不改任务实现（只归因，不盲调参数）；
  不改阈值、不推 GitHub。

【步骤1：编码实现】

- 技术选型：新增 `astralpilot/perception/capture_plan.py`（缺口分析库），
  `scripts/plan_real_capture.py`（CLI 入口），第一屏加一个左栏按钮；
  **不新增运行时依赖**（只用已有的 PyYAML + 标准库）。
- 主要改动：

```text
astralpilot/perception/capture_plan.py（新增）
  - build_plan(): 逐界面给出 real 锚点数 / 真实帧数 / 缺口原因 / 优先级
    （P0-任务链 > P1-评测集 > P2-其它）
  - 生成 checklist（schema_version 1 + screens[label/note]），
    可直接被 scripts/capture_real_checklist.py 消费
  - render_plan_text(): GUI 与 CLI 共用的人读摘要
scripts/plan_real_capture.py（新增）  # 打印缺口摘要 + 用户要跑的两条命令
astralpilot/gui/first_screen.py      # 左栏「采集计划（缺哪些真实素材）」按钮
tests/test_capture_plan.py            # 契约测试：清单必须通过既有采集脚本的 schema 校验
data/reports/round08/_budget_probe.py # 预算敏感性探针（150/400/800 三档）
```

- 十倍目标（只写不执行）：见 `data/reports/round08/plan.md`——让"补语料"变成**可计算的缺口**，
  "识别不准"的根因（模型不行 vs 素材不够）永远有答案。

【步骤2：运行验证】

### 2.1 D2：步数预算归因（observed，合成环境，0 次真实输入）

| 任务 | 预算 150 | 预算 400 | 预算 800 | 归因 |
|---|---|---|---|---|
| 宝箱开启 | 未通过：开启 **6/12** | 未通过：开启 **10/12** | 未通过：开启 **10/12** | 预算能救回 4 个；**400 之后无收益，卡在 10/12** |
| 锄大地 | 未通过：击杀 **4/6**、采集 **3/8** | 未通过：击杀 **5/6**（采集已达成） | 未通过：击杀 **5/6** | 预算能救回采集条件 + 1 个击杀；**400 之后无收益，卡在 5/6** |

**结论**：两个任务都不是"单纯预算不够"。把预算从 150 提到 400 能救回一部分
（宝箱 6→10、锄大地采集条件达成且击杀 4→5），但**继续加预算毫无收益**，
说明各自存在一个**探索/逻辑上限**（宝箱还有 2 个到不了、锄大地还差 1 个敌人）。
下一步该改的是**探索策略与任务逻辑**，不是盲目加步数——这在 round07 是看不出来的。

### 2.2 真实素材缺口（observed，只读）

```text
界面总数 27｜缺真实素材 25｜有 real 锚点的界面 4｜真实模板 25 张｜已采集真实帧 29 帧
P0-任务链 assign（派遣）      real锚点=0 真实帧=0 ｜界面图里没有 real 锚点（只有 mock 合成锚点）
P0-任务链 battle（战斗）      real锚点=1 真实帧=0 ｜真实帧不足
P0-任务链 battle_victory      real锚点=0 真实帧=0
P0-任务链 chest_reward        real锚点=0 真实帧=0
P0-任务链 daily_reward        real锚点=0 真实帧=2
P0-任务链 daily_training      real锚点=0 真实帧=3
P0-任务链 dialog / cutscene / loading / mail / main_menu / phone_menu / popup /
             reward_popup / sign_in / story_complete / task_menu …
P1-评测集 login（登录界面）    real锚点=0 真实帧=12 ｜界面图里没有 real 锚点
P2-其它 esc_menu / guide_page / light_cone_detail / network_error / stamina_farm / unknown
```

这与 round04 的测量**互相印证**：27 个界面里只有 4 个在界面图里有 real 锚点，
真实命名空间只有 25 张模板（合成 140 张），而干净评测集里 12 帧（真实标题屏）
**在界面图里根本没有对应节点**——所以"关键按钮召回"这一项至今**不可测**。

用户现在只需要跑**两条命令**（脚本会逐项提示切换画面，只读截图、不操作游戏）：

```bash
python scripts/capture_real_checklist.py --checklist data/reports/round08/real_capture_checklist.generated.json \
  --out-dir data/real_frames/round08_capture
python scripts/import_historical_real_frames.py --source-report <采集报告> \
  --source-dir data/real_frames/round08_capture --out-dir data/real_frames/round08_capture \
  --out-report data/reports/round08/import_report.json --label <界面> --session-label round08_capture
```

第一屏左栏新增「采集计划（缺哪些真实素材）」按钮：点一下就给出缺口摘要与上面两条命令
（只读分析，不连游戏）。契约测试保证生成的清单**能被既有采集脚本的 schema 校验读入**。

【步骤3：结果自评】

- 达成的：把 round07 的两个"未通过"变成了**可执行的归因**——不是预算问题（400 之后无收益），
  是探索/逻辑上限；同时把"补语料"从"用户自己想办法"变成"一条命令 + 一份自动生成的清单"。
- 没达成的：真实素材仍然没采（需用户配合）；宝箱的 2 个、锄大地的 1 个为什么到不了，
  本轮只给了现象（预算无关），没定位到具体策略代码。
- 自评：本轮是**测量与铺路**，不是修缺陷；但它把两件事的"下一步"从猜测变成了具体动作。

【步骤4：修正迭代】

本轮的自查与修正：

1. **第一版规划器把 `data/real_jsonl` 当训练语料索引**（round04 已犯过同类错），
   导致"全部泄漏"的错误结论 → 本轮索引只认**真实训练目录**（`data/jsonl_*/images`、
   `data/dataset/images`）与**已采集清单**（`data/real_frames/*/manifest.json`）。
2. **清单必须可被消费**：加了契约测试，用既有采集脚本的 `load_checklist()` 校验生成的清单
   （label 合法、不重复、schema_version 正确）——否则"一键采集"只是纸面话。
3. **优先级分层**：把"任务链依赖的界面"（P0）、"冻结评测集用到的界面"（P1，如真实标题屏）
   与其它（P2）分开，用户先补 P0/P1 就能得到最大收益。

【本轮最终结果】

- 状态：**budget_attributed_and_capture_gap_planned**（未通过的原因已归因；补语料已一键化）。
- 安全口径不变：只读，0 次真实键鼠输入，未连游戏，未推 GitHub。
- 已知限制：
  1. D2 结论只在**合成环境**成立（真实环境的宝箱分布/敌人分布不同，预算曲线会不同）；
  2. 缺口计划覆盖 25 个界面，一次采完不现实（采集脚本按 Enter 逐项确认，可分次增量）；
  3. "补了 real 锚点之后 top-1 能到多少"仍需真实语料才能测（这是 F 的产出）；
  4. 阈值冻结口径仍待用户确认。
- 下一轮候选：
  - **F 真实素材采集**（**需要用户开着游戏配合**：按生成的清单采集 + 导入，
    这是 top-1 与"关键按钮召回"两项指标的唯一前提）；
  - **D3 探索逻辑定位**：定位宝箱剩下 2 个、锄大地最后 1 个到不了的具体原因
    （探索策略 / 小地图识别 / 目标筛选）；
  - **G2' 拒识原因入审计结构化字段**。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round08/round08_state.json`。
