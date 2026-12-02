# AstralPilot 受控交接摘要

- 生成时间（UTC）：2026-12-02T16:46:58.926256+00:00（本节为 2026-12-03 手工更正，`scripts/handoff.py build` 仍被 GitHub 同步脏文件门槛阻塞）
- 项目：`D:\xiix`
- 最终审计：**not_complete**；退出码 `1`
- 审计摘要：`{"blocked": 1, "checks_total": 18, "failed": 7, "partial": 0, "passed": 10, "unverified": 0}`
- 源码树 SHA-256：`b50a6defaf258d09d2d93edce58473ae47ac068fa40ec4f06dfed1aab6952b25`
- 完整原始目标：`handoff.json.objective` 与 `MARVIS_PROMPT.md`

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
| 完整测试套件实际运行通过 | passed | 2026-12-03 全量回归退出码 0：1726 通过 / 8 跳过（`data/reports/objective_completion_audit/pytest.log`）。此前的两条假失败已修：`objective_032` 对 `github_sync.json` 的哈希绑定改为生命周期状态文件豁免（轮次账本 `rounds_failed` 回到 1），以及审计器 `run_full_regression` 固定 `--basetemp` 绕开 `%TEMP%\pytest-of-Administrator\pytest-current` 无法删除造成的 `PermissionError: [WinError 5]`。 |
| GitHub 仓库已按授权创建，且本轮同步状态已记录 | failed | 仓库 https://github.com/pared2021/astralpilot（public、main、MIT）已创建并推送 16ee467，本轮同步账本提交 8ff5d33 已推送且 `main == origin/main`；github_sync.json 记录 authorization、preflight、last_push，`gh api` 复核远端 main=8ff5d33 且 608 个 blob；仍判 failed 的原因是 763 条未跟踪产物触发 `unexpected dirty files after sync`，见下一节。 |

## 模型、数据与 GUI

- 生产模型文件存在：`True`
- 模型指标范围：`synthetic_validation`
- 真实独立组：`20`；真实唯一帧：`38`
- 用户确认真实导入：`2`
- GUI 可见验证模式：`real_desktop_gui_import_evaluation`；真实任务闭环：`False`

## GitHub 同步

- 状态：**synced**
- 仓库：`https://github.com/pared2021/astralpilot`（public，默认分支 `main`，许可证 MIT）
- 分支：`main`；remote：`origin` -> `https://github.com/pared2021/astralpilot.git`（上游跟踪已设置）
- 初始提交：`16ee467bfa2466413587f883b4fe7ca4e66e9c7c`；最后成功 commit：`8ff5d33c565ec797ee751afe9e9adf67e41700e3`（本轮同步状态账本，2026-12-02T16:22:51Z push 退出码 0）
- 待同步文件数：`0`
- 失败原因：`无`
- 恢复需先处理同步：`False`
- 审计状态：`github_sync` 为 **failed**；非 dirty 的剩余错误项：无（DNS 修复后 gh 探测已一致）；`unexpected dirty files after sync`（763 个未跟踪产物目录/文件，约 20.4 GB 日志、数据集、模型备份与缓存）。2026-12-02 DNS 修复后 `gh auth status` 退出码 0，`preflight mismatch: gh_authenticated` 已消除。
- 哈希绑定说明：`objective_rounds.jsonl` 中 `objective_032_github_sync_contract`（result=passed）曾把可变状态文件 `github_sync.json` 的 SHA-256（`83f4b422156e…`，not_configured 版本）登记为必需证据；第十二节要求同步后改写该文件，因此任何合规的 not_configured→synced 迁移都会让该轮证据哈希漂移、`rounds_failed` 由 1 变 2，全量回归的账本契约测试随之失败。2026-12-03 按用户选定的方案 B 处理：`scripts/audit_objective_rounds.py` 新增 `LIFECYCLE_STATE_ARTIFACTS = {"github_sync.json"}`，只对这类生命周期状态文件豁免“哈希相等”一条，文件必须存在且保留首次登记的 `sha256`，漂移写入 `state_artifact_drift` 字段公开披露；代码、测试、日志与轮次报告的哈希绑定不变，`objective_rounds.jsonl` 的历史记录未改写。当前轮次账本：34 轮 / 29 通过 / 4 部分 / 1 失败，唯一失败仍是 `objective_034_independent_reverify` 的既有证据漂移。
- 推送后自检：`validate_github_sync_state`（含实时 git 探测与 preflight 日志哈希）在本地只剩 `unexpected dirty files after sync` 一条错误（763 条未跟踪产物），其余 synced 条件全部通过；处置未跟踪产物即可转 passed。
- 更正说明：本节为 2026-12-03 手工更正，自动重建仍不可用但阻塞点已移动：`python scripts/handoff.py build` 退出码 2，停在 `load_github_sync_state` 抛出的 `unexpected dirty files after sync`（`scripts/handoff.py:615`），原先 `ValueError: 最终审计未包含已通过的全量回归`（`scripts/handoff.py:393`）已随 `full_regression` 转 passed 而解除；`python scripts/handoff.py verify --run-smoke` 退出码 1，报 15 条错误（`source tree hash mismatch`、9 条 `evidence hash mismatch`、2 条 `handoff final audit report/run hash mismatch`、`github sync revalidation failed`、`process Git state mismatch`、`objective round audit failed on recomputation`）：前几条是 `handoff.json` 仍是 2026-12-01 旧快照所致，`github sync revalidation failed` 是未跟踪产物所致，`objective round audit failed on recomputation` 是 `objective_034_independent_reverify` 的既有证据漂移（未修）；同一命令里的冒烟入口 `python -m astralpilot.cli info` 通过（退出码 0，见 `data/reports/handoff/smoke.log`）。事实依据见 `data/reports/handoff/github_preflight_20261202.log` 与 `data/reports/handoff/validation.json`。

## 安全边界

- 模式：**learning_first_read_only**
- 真实键鼠输入授权：**False**
- 用户亲自操作游戏；系统仅只读观察、识别、标注、评测和学习管线验证。
- 禁止绕过反作弊、读取/修改受保护内存、窃取凭据、隐藏操作或未经授权上传账号截图。

## 下一个最小动作

### 处置未跟踪产物并重跑审计与交接生成

github_sync.json 已为 `synced`，仓库与首次推送已完成；剩余阻塞是本地未跟踪产物让工作树不干净，`scripts/handoff.py` 与审计的 `github_sync` 项都会因此失败。

输入：
- `git status --porcelain` 的未跟踪条目（2026-12-02 为 763 条，日志、数据集、模型备份、pytest 缓存）。
- `github_sync.json` 的 `preflight` 与 `last_push`。

步骤：
1. 请用户决定处置方式：为这些目录补 `.gitignore` 规则，或删除/迁移本地产物；不得自行提交大文件。
2. 处置后重跑 `python scripts/audit_objective_completion.py --run-tests`，确认 `github_sync` 通过。`full_regression` 与目标内轮次账本契约已于 2026-12-03 转绿（生命周期状态文件哈希豁免 + 审计器固定 `--basetemp`），无需再为该两项做决策。
3. 重跑 `python scripts/handoff.py build` 与 `python scripts/handoff.py verify --run-smoke`，用生成结果替换本节手工更正内容。
4. 推送新的同步状态提交，并把 `last_successful_commit_sha` 更新为最新已推送提交。

```bash
git status --porcelain | wc -l
```

预期输出：显示剩余未跟踪条目数量；处置后该数字应只包含 `GITHUB_ALLOWED_DIRTY_FILES` 允许的文件。

通过判据：
- `validate_github_sync_state` 返回空错误列表
- 审计 `github_sync` 为 passed
- `scripts/handoff.py build` 与 `verify --run-smoke` 退出码 0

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
- 不要把 `github_sync.json` 等生命周期状态文件的内容哈希重新钉成必需证据；该类文件必须随状态迁移改写，绑定哈希会让每一次合规同步必然造成证据漂移。豁免只覆盖“哈希相等”，文件缺失或未登记哈希仍会失败关闭。
- 不要为了消除 `unexpected dirty files after sync` 擅自提交、忽略或删除未跟踪产物；处置方式由用户决定。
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

- Git：`repository_main_ahead_none`（分支 `main`，remote `origin`，本地与 `origin/main` 同步）
- 本会话后台进程：`[]`
- 未完成写入：`[]`
- 用户工作覆盖：`False`
