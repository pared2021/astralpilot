# AstralPilot 受控交接摘要

- 生成时间（UTC）：2026-12-03T17:21:34.200672+00:00
- 项目：`D:\xiix`
- 最终审计：**not_complete**；退出码 `1`
- 审计摘要：`{"blocked": 1, "checks_total": 18, "failed": 6, "partial": 0, "passed": 11, "unverified": 0}`
- 源码树 SHA-256：`9f20f9d6d39e980fc32bb108ee976c6cc2f30a12b1b1a90978426cb74eab0dde`
- 完整原始目标：`handoff.json.objective` 与 `data/reports/handoff/original_objective_v2.txt`

## 现状账本

| 能力/要求 | 状态 | 证据范围或阻塞 |
|---|---|---|
| 调研 3-5 个活跃同类项目并落地具体代码 | passed |  |
| 固定窗口追踪版本演进、issue/PR/CI、修复、回归测试与坑—修复链 | passed |  |
| 每轮提供可运行代码、依赖、入口与测试 | failed | 在目标内轮次账本补齐可运行代码、依赖、入口、测试和对应日志；不得用目标注册前的历史 iteration 替代。 |
| 每轮给出实测日志、评分与错误闭环 | failed | 在目标内轮次账本补齐实测、评分、根因、修复和重跑证据；无法恢复的证据保持未证明。 |
| 每轮输出固定六段式报告 | failed | 目标内每轮报告必须包含固定六节；历史缺失不得篡改为已证明。 |
| 连续两轮失败或无提升时淘汰备选技术路径 | failed | 目标内连续两轮同根因失败或连续无提升时，必须记录淘汰路径和替代方案。 |
| 实现每日、主线、宝箱、锄大地四类任务 | passed |  |
| 四任务具备可运行的合成端到端验证 | passed |  |
| 实现视觉识别神经网络与 OOD 拒识 | passed | synthetic_validation |
| 提供可交互 GUI 与可见窗口证据 | passed |  |
| 实现截图→识别→决策→输入模拟核心闭环 | passed | mock |
| 真实目标画面具备至少两个独立组 | failed | 由用户操作或明确证明来源的真实截图，按独立批次提供；每个目标至少两个 pHash 独立组。 |
| 具有用户显式确认并成功导入的真实候选或截图 | passed |  |
| 生产模型在真实独立样本上完成阈值评测 | failed | 先通过真实独立语料和用户确认导入，再冻结真实测试集并运行逐类指标、校准和 OOD 评测。 |
| 四任务在真实游戏完成闭环 | blocked_by_learning_first | 保持 learning-first；若要验证真实任务闭环，必须另行明确授权任务、窗口、时间、输入范围和停止条件。 |
| 保持 learning-first 只读边界，不发送真实键鼠输入 | passed |  |
| 完整测试套件实际运行通过 | passed |  |
| GitHub 仓库已按授权创建，且本轮同步状态已记录 | passed |  |

## 模型、数据与 GUI

- 生产模型文件存在：`True`
- 模型指标范围：`synthetic_validation`
- 真实独立组：`20`；真实唯一帧：`38`
- 用户确认真实导入：`2`
- GUI 可见验证模式：`real_desktop_gui_import_evaluation`；真实任务闭环：`False`

## GitHub 同步

- 状态：**synced**
- 仓库：`https://github.com/pared2021/astralpilot`
- 分支：`main`；remote：`origin`
- 最后成功 commit：`33a9a28f35cc3491bd29226460e54820b29ee872`
- 待同步文件数：`0`
- 失败原因：`None`
- 恢复需先处理同步：`False`
- 更正说明（2026-12-03 手工）：本节的 `33a9a28` 是 `scripts/handoff.py build` 当时的快照；构建之后又推送了证据提交 `b78f346`，`github_sync.json.last_successful_commit_sha` 已更新为 `b78f346b330a9082afecf6c82967bdac05adca49`，远端 `refs/heads/main` 实测一致。状态文件必须记录“已推送的提交”，而该提交自身无法包含自己的哈希，因此 `github_sync.json` 长期停留在 `GITHUB_ALLOWED_DIRTY_FILES` 允许脏文件清单内，这是设计限制而非同步失败。
- 本轮变化：`.gitignore` 提交 `b5edb2a` 之后 `validate_github_sync_state(..., verify_files=True, verify_git=True)` 返回空错误列表，`unexpected dirty files after sync` 消失；763 条本地运行产物只被忽略，未删除、未移动、未 `git clean`，`git ls-files` 仍为 608 个受控文件。忽略规则同时把 `*token*` / `*credential*` / `*password*` 这类无锚定子串通配收改成只可能是凭据的规则，源码文件名不再被误吞。

## 安全边界

- 模式：**learning_first_read_only**
- 真实键鼠输入授权：**False**
- 用户亲自操作游戏；系统仅只读观察、识别、标注、评测和学习管线验证。
- 禁止绕过反作弊、读取/修改受保护内存、窃取凭据、隐藏操作或未经授权上传账号截图。

## 下一个最小动作

### 确认 loading、login、story_complete 标签政策

objective_031 已完成真实审计：loading 82 帧/26 独立组，login 77 帧/2 独立组，story_complete 85 帧/21 独立组；政策仍为 pending_user_confirmation。下一步是用户确认 add_class/map_to/exclude，而不是重跑审计或直接训练。

输入：
- `data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json`
- `data/reports/objective_rounds/objective_031_map_label_policy/round_summary_map_label_policy.md`
- `assets/models/uinet.pt 的 21 类 labels 与 final2 冻结 split。`

步骤：
1. 阅读已冻结的标签审计报告，不重复运行 objective_031。
2. 由用户确认每个缺口标签采用 add_class、map_to 或 exclude，并记录确认证据。
3. 确认后再实现模型标签扩展或显式映射，并重跑训练输入预检与独立评测。

```bash
python -c "import json; from pathlib import Path; p=Path('data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json'); d=json.loads(p.read_text(encoding='utf-8')); print(json.dumps({'policy_status': d['policy_status'], 'user_confirmation_required': d['user_confirmation_required'], 'labels': d['labels']}, ensure_ascii=False, indent=2))"
```

预期输出：打印已冻结报告中的 policy_status、user_confirmation_required 和三个标签的候选政策；不修改报告、不训练、不部署。

通过判据：
- 输出与 label_policy_audit_final.json 一致
- 用户对三个标签逐一确认政策并留下证据
- 未确认前不得训练、部署或静默丢帧

## 不应重复的工作

- 不要重做第 22 轮自我迭代或重新启动已停止的候选训练。
- 不要重复 objective_025 的 map 盲帧基线、pHash 划分或探针信任链加固；直接复用冻结 split 与最终探针。
- 不要重复 objective_027 的 split-bound dry-run 或独立复审；复用 final2 门禁与拒绝证据，旧 train_plan.json 是修复前无效计划，不得用于训练。
- 不要重复 objective_028 的 duplicate-safe 物化、final2 dry-run 或独立复审；复用 final2 三根与最终报告，旧 objective_028_map_dataset 是修复前证据，不得用于训练。
- 不要重复 objective_030 的冻结 split 消费预检；复用 preflight_real_fix.json 的 244 行缺口清单，不得静默丢弃 loading/login/story_complete。
- 不要重复 objective_031 的 loading/login/story_complete 标签审计；复用 label_policy_audit_final.json 与独立复审，下一步仅由用户确认标签政策。
- 不要在 github_sync.json 为 not_configured 时创建仓库、初始化 Git、首次提交或推送；先完成用户确认。
- 不要修改原始 data/dataset 或 data/jsonl_finetune_prod 来消除冲突；只能生成新的 duplicate-safe 派生数据集。
- 不要重建截图 intake、真实评测、数据集构建、preflight 或受控训练入口；先修正审计暴露的具体问题。
- 不要再次进行已穷尽的实时目标画面等待；历史 214 个文件/158 个唯一真实帧的负结果已经保存。
- 不要重做已完成的同类项目版本演进：3 个活跃仓库、1 个零 commit 排除、3 条 confirmed 坑链和 3 个本地验证已有绑定证据。
- 不要重建真实截图批次结构化预检、导入/JSONL/审计绑定或 example_only 模板；先提供真实批次并按现有入口执行。
- 不要重复导入已覆盖的 map/world/main_menu/mail 批次（含 mail_20261129_a/b）；它们已计入 4/8 覆盖，不能靠重复计数达标。
- 不要重建目标内轮次 JSONL 账本、六节报告校验或路径淘汰触发器；先按现有账本追加新轮次证据。
- 不得把目标注册前的 56 个历史 iteration 当作本轮契约证据，也不得删除它们。
- 不得拆分近重复组、降低 pHash 阈值或用 fixture/mock 填充真实独立覆盖。
- 不得把单帧融合、mock E2E、可见 GUI 截图或绿色 pytest 当作真实任务闭环。
- 不要在 learning-first 下发送真实键鼠输入或使用 assistant computer-use 代替用户操作。
- 不要覆盖失败证据、历史报告或用户未提交工作。

## 恢复方式

1. 使用 `/goal resume` 或等效机制恢复目标。
2. 首先读取 `github_sync.json` 与 `handoff.json`；若同步状态为 pending/failed/not_configured，先处理同步授权或失败。
3. 第一个业务动作是 `next_minimal_action.id`，不要重新审计已完成模块。
4. 先运行交接校验：

```bash
python "D:/xiix/scripts/handoff.py" verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke
```

5. 校验通过后再执行下一个最小动作；最终审计当前为 `not_complete`，不得宣称总目标完成。

## 进程与文件状态

- Git：`git_repository`
- 本会话后台进程：`[]`
- 未完成写入：`[]`
- 用户工作覆盖：`False`
