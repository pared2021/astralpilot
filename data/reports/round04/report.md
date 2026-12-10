# round04 六节报告（2026-12-10）：模板/OCR 基线实测

【本轮任务】

- 轮次：`round04`；方向：round03 收尾给出的候选 **C 模板/OCR 基线实测**（目标提示词 §1 要求的"第一轮基线实测"，
  四个统计阈值此前一个实测数字都没有）。
- 本轮唯一功能：在**冻结、无泄漏**的真实帧集合上测出四个统计阈值的实测值，并给出可冻结/不可冻结的结论。
- 假设：真实帧标注语料与训练语料重叠，是此前"识别看起来不错"的根源；
  把帧按"是否进过训练"切开，就能得到诚实的基线与可执行的修复顺序。
- 原始材料：`data/real_frames/*/manifest.json`（7 会话 29 帧真实标注帧）、
  `data/real_jsonl/*.jsonl`（人类标注）、
  `data/jsonl_*/images` 与 `data/dataset/images`（训练语料，**图片文件名即 sha256**）、
  `assets/screens/screens.yaml`（26 个界面的锚点/关键词）、
  `scripts/evaluate_real_samples.py`（既有离线评测器）、`assets/models/uinet*`。
- 成功判据：① 冻结集可复跑构建、逐帧标明污染；② 四个阈值各有实测数字；③ 未达标项有可验证根因；
  ④ 给出冻结建议。
- 失败判据：只用污染集数字 / 用 mock 或 fixture 冒充真实 / 用训练帧自证 / 延迟数字来自与产品不同的配置而不说明。
- 独立验证机制：同一评测器跑**干净集与污染集**互相对照；**产品配置**与**评测配置**两条延迟路径互相对照；
  冻结清单带 sha256 落盘可重跑。
- 本轮不做：不训练/不发布模型；不采集新真实帧与真实模板（需用户配合）；
  不改界面图；不推 GitHub。

【步骤1：编码实现】

- 新增 `scripts/build_frozen_real_test_set.py`：冻结测试集构建器（只读）。
  划分规则：**按会话** + **精确 sha256** 与训练语料比对 + **感知近重复**（dHash 汉明距离 ≤ 8，
  复用 `astralpilot/perception/image_hash.py` 的算法）。输出干净集/全量集两个 manifest，
  可直接喂给既有评测器。
- 新增 6 个报告脚本（只读分析）：清单清点、两分片汇总、延迟逐帧归因、阈值汇总与归因、
  runner 配置延迟对照、**产品真实配置延迟**（用 `bootstrap.build_perception` 的真实配置）。
- 依赖：**新增运行时依赖 0 个**。
- 十倍目标（只写不执行）：见 `data/reports/round04/plan.md`——把识别从"每帧全屏 OCR"改成
  "先便宜后昂贵、只在必要时才花钱"的证据流水线，结论从分数变成带出处的证据包。

【步骤2：运行验证】

命令（可复跑）：

```bash
python scripts/build_frozen_real_test_set.py --out data/reports/round04/frozen_test_set.json \
  --clean-manifest data/reports/round04/manifest_clean.json --full-manifest data/reports/round04/manifest_full.json
python scripts/evaluate_real_samples.py --manifest data/reports/round04/manifest_clean.json --out data/reports/round04/eval_clean.json
python scripts/evaluate_real_samples.py --manifest data/reports/round04/manifest_full.json  --out data/reports/round04/eval_full.json
python data/reports/round04/_baseline_analysis.py
python data/reports/round04/_bootstrap_policy_latency.py
```

**冻结测试集（observed）**：真实标注帧共 **29 帧 / 7 个会话**（1920x1080，全部 `window_capture` 来源）。
按划分规则：

| 分片 | 帧数 | 标签分布 |
|---|---|---|
| 干净（从未进训练、且无近重复） | **17** | login 12、daily_training 3、daily_reward 2 |
| 污染（进过训练语料） | 12 | map 4、world 4、mail 2、main_menu 2 |

**四个阈值的实测值（observed，干净集为主）**：

| 指标 | 建议阈值 | 干净集实测 | 污染集对照 | 判定 |
|---|---|---|---|---|
| 场景判断 top-1 | ≥ 95% | **17.6%**（3/17） | 51.7%（15/29，其中污染帧 12/12 全对） | ❌ 未达标 |
| 关键按钮/锚点召回 | ≥ 99% | **不可测**（分母为 0） | — | ⚠️ 阻塞：缺真实锚点与按钮级标注 |
| 未知场景拒识 | ≥ 99% | **NN 层 0%**（12 个未见界面全被接受）；融合层 64.7% 判 unknown | — | ❌ 未达标 |
| 单帧识别+判断 | ≤ 200 ms | **产品配置 p50 19.97 ms / p90 21.17 ms**（首帧预热 1222.77 ms）；评测强制 OCR 时 p50 **1622 ms** | — | ✅ 产品路径达标（前提是"不强制 OCR"写进口径） |

补充实测：OCR 关键词召回 **29.4%**（5/17）；NN 在支持集上 top-1 **0%**（0/5）；NN 校准 ECE **0.547**（严重过自信）；
产品配置下**不跑 OCR** 时 top-1 **0%**（0/17，daily_training 被判成 main_menu）。

逐标签（干净集）：daily_training 3/3 对（靠 OCR 关键词）；daily_reward 0/2（被判 chest_reward）；
login 0/12（11 帧 unknown、1 帧 world）。

**目视复核修正了口径（重要）**：我逐帧看了干净集样本——那 12 帧"login"**全部是游戏的真实标题/启动屏**
（右侧公告/更新/设置/登出/退出，底部"点击进入"），而界面图的 `login` 节点描述的是**另一个 mock 登录页**
（关键词"星穹铁道"/"开始游戏"、锚点 `mock/login/btn_start`）→ 这些画面在本体里**根本没有对应节点**；
那 2 帧"daily_reward"的像素是通用"获得物品 + 点击空白处关闭"弹窗，与 `chest_reward`/`reward_popup` 语义重叠，
系统答 chest_reward **对像素可能是对的**，错的是标签与本体没区分开。
按"标签是否与图定义自洽"（该帧 OCR 文本里出现该标签的关键词）重新分层：

| 分层 | 帧数 | top-1 | 含义 |
|---|---|---|---|
| 干净集整体 | 17 | 17.6% | 被 12 帧"类别缺失"严重拖累 |
| **标签与图定义自洽** | **5**（daily_training 3 + daily_reward 2） | **60%**（3/5） | 这才是当前真实识别能力 |
| 标签与本体不符 | 12（login→真实标题屏） | 0%（系统判 unknown，安全） | 不是识别错，是**图里没这个类别** |

所以真正的第一瓶颈不是算法，是**语料/本体**：26 个界面里 20 个（76.9%）的锚点是 mock 合成模板，
真实标题屏这类真实高频画面没有节点、没有真实锚点。

【步骤3：结果自评】

**结论：目标提示词 §1 的建议阈值现在不能冻结**——实测显示当前实现离它差一个数量级，
且"关键按钮召回"这一项在现有语料上**根本无法测量**（分母为 0）。
硬说"已达 95%"就是拿污染集的 51.7% 甚至训练记忆当泛化能力，那正是本轮要避免的事。

**根因（全部有实测支撑，不是猜测）**：

- **R0 本体/语料缺口（第一瓶颈）**：界面图由 mock 合成环境生成，26 个界面里 **20 个（76.9%）锚点是
  `mock/` 合成模板**；真实高频画面（如标题屏）在图里**没有节点**；干净集 17 帧里 **12 帧（70%）
  的类别在本体里不存在**——标签与像素对不上，指标本身不可信。
- **R1 真实模板几乎为空**：123 个锚点只有 **8 个是 `real/`**（4 个界面有）；
  真实匹配器只加载 `real` 命名空间（`RealPerceptionRunner: namespaces=("real",)`）
  → 模板匹配这条路对真实画面**基本无效**。干净集涉及的三个界面**一个 real 锚点都没有**，
  连"模板分"都是 0（逐帧证据：daily_training 三帧的 `sources.template = 0`，判对全靠 OCR 关键词）。
- **R2 OCR 是当前唯一可用证据，但很贵且不准**：关键词召回 29.4%；每帧全屏 OCR 约 **1.6 s**（占总耗时 96%），
  是 200 ms 预算的 8 倍。评测脚本 `need_ocr=True` 把这条路径每帧强制跑满。
- **R3 NN 只记住训练帧**：干净集 top-1 = 0%、**开集拒识 = 0%**（把 12 帧未见界面全判成 known）、
  ECE 0.547。NN 标签集 21 个里**没有 login**，所以 login 帧对它就是"没见过的界面"，它却照样自信接受。
- **R4 拒识"看起来对"其实是证据缺失**：融合层把 11/12 login 判成 unknown，靠的是 R1+R2（没证据可用），
  而不是 OOD 能力；一旦补上真实锚点，这 11 帧会变成**误拒**，阈值会掉到 99% 以下。

**本轮结论**：冻结**测量协议 + 冻结测试集 + 实测基线**，不冻结建议阈值；
给出三档过渡阈值（当前基线 / 一轮可达的过渡目标 / 目标提示词的目标值），等用户确认。

【步骤4：修正迭代】

本轮没有改产品代码——基线的作用就是先说清楚差距，改代码要等用户确认冻结口径与优先级。
过程中自查修正了两处**测量口径错误**（都留了证据）：

1. 第一版"产品策略延迟"用了 `RealPerceptionRunner`，但它的 `PerceptionConfig(force_ocr_every=1)`
   等于每帧强制全屏 OCR，**不代表产品** → 改用 `bootstrap.build_perception` 的真实配置重测，
   p50 从 1582 ms 降到 **19.97 ms**。
2. 第一版清单清点把 `data/real_jsonl` 当作训练语料索引，报出"全部泄漏"；
   实际训练语料是 `data/jsonl_*/images` 与 `data/dataset/images`（图片名即 sha256），
   按真实语料重算后得到干净 17 / 污染 12。


### 4.3 独立复审（第二轮，verifier 子 Agent）的新发现与处置

复审在 **round03 修复后的树**上又抓到 3 类新问题（复审自建探针，全部终端调用替换为记录器、0 次真实输入）：

| 复审发现 | 实测 | 处置 |
|---|---|---|
| H7：子类可覆写 `_authorize`（授权判定钩子） | `ok=True`、3 次 SendInput → 门禁被架空 | `_authorize` 纳入门禁保留名，子类创建期直接拒绝 |
| C14b：子类可覆写 `_audit_chain_intinct`（我新加的交付前审计复检） | 同上，审计复检被架空 | `_audit_chain_intact` / `_record_delivery` / `_safe_record_delivery` / `_state_store` 一并纳入保留名 |
| H6c/H6d/S2：门禁状态放在**控制器模块**的私有存储里，而 Python 的"模块私有"可被 import 后改写 | 改写状态后 `in_authorized=True`、输入照发 | **把门禁的权威状态迁到策略模块** `astralpilot/action/authorization.py`（每线程一份 WeakKeyDictionary）；控制器只能查询、不能决定 |

第三条是本轮最重要的结构性修正：**判定权与状态必须同源**。迁移后，
控制器侧的任何改写（实例 `__dict__`、只读视图属性）都不再能打开门禁——
新增回归 `test_controller_side_forgery_cannot_open_the_gate` 与控制脚本场景
`controller_side_forgery_is_useless`（控制脚本 18/18 PASS）。

**复审的最终报告未产出（如实记录）**：该复审子 Agent 产出了探针结果后长时间无进展（最后写入 19:35，
探针结果我已直接读取并据此修复），未能给出最终 verdict。因此**本轮修复后的树没有被独立 Agent 复审过**——
Q-10 在这一层仍是 unverified，下一轮应补一次（探针脚本可直接复用：
`C:\Users\Administrator\AppData\Local\Temp\round04_review\gate_probe*.py`）。

**残余风险（未修，是设计取舍，需要你知道）**：`authorization._GATE_TOKEN` 与
`authorization._EXECUTION_STORE` 仍属模块级私有——拿到它们就能伪造授权态或直接进入授权执行态。
Python 进程内无法真正做到私有。本轮的处理是把这类用法降级为"**必然留痕**"
（进入门禁态必写 `gate_state` 审计），而真正的信任边界是"用户授权文件 + 审计哈希链 + 产品代码里没有任何授权入口"。
同进程敌意代码不在本项目的防护目标内（它本来就能直接调 SendInput）。

【本轮最终结果】

- 状态：**baseline_measured_thresholds_not_frozen**（基线测出来了，阈值待用户确认冻结）。
- 安全口径不变：`mode=learning_first_read_only`，本轮**只读**评测，0 次真实键鼠输入，未连游戏。
- 已知限制：
  1. 干净集只有 17 帧 / 3 个标签，且其中 12 帧的类别在界面图里不存在；
     **样本量与本体一致性都不足以支撑任何"泛化能力"结论**，只能作为"当前做不到"的存在性证据；
  2. `data/frames/unknown`（586 帧）是被系统自己判 unknown 后落盘的，用它测拒识是**自我循环**，本轮没用；
  3. 关键按钮召回需要按钮级标注 + 真实模板，现有语料两者皆无 → **该指标阻塞**；
  4. 首帧 1.2 s 是 NN 预热，不是稳态延迟；稳态 p50 20 ms；
  5. 第二轮独立复审跑在**本轮修复前**的树上；它的发现已修并由回归+控制脚本复验，
     但**修复后的状态还没跑第三轮独立复审**。
- 下一轮候选：
  - **F 真实模板与按钮级语料采集**（**需要用户开着游戏配合**）：仓库已有
    `scripts/capture_real_checklist.py` / `capture_real_target.py` / 第一屏的只读观察；
    目标有三件：①给真实标题屏等**缺失类别补界面图节点**（含真实锚点与关键词）；
    ②把 login / daily_reward / daily_training 等界面的 `real/` 锚点补齐；
    ③补按钮级标注，让"关键按钮召回"从"不可测"变成可测；
  - **G OOD 拒识修复**（不依赖用户材料）：NN 开集拒识 0%、ECE 0.547 → 校准 `ood_threshold`、
    修正"未见界面也判 known"，把拒识从 0% 拉到可用；
  - **D 四类任务接线**：第一屏「开始」从只读观察升级为 dry-run 跑完整任务链并判定后置条件。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round04/round04_state.json` 与
  `data/reports/round04/freeze_proposal.json`，先确认阈值口径，再选 F/G/D。
- 本轮提交（本地，未推送）：`613f954` 基线实测 → `e5539a9` 冻结集修复与口径修正 →
  `01ddaa9` 门禁权威状态迁移 → `c919d4a` 最终证据。
- 最终全量回归（最终代码树）：**tests=1947 failures=0 errors=0 skipped=8（1939 passed），
  345.0s，退出码 0**（`data/reports/round04/full_regression.junit.xml`）。
