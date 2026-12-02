# objective_032_github_sync_contract — GitHub 仓库生命周期与同步状态契约

【本轮任务】
假设：可以用本地 JSON 状态机、严格 schema/Git 现实探测和 handoff 绑定，fail-closed 地区分 `not_configured`、`pending`、`failed`、`synced`，且未获授权时绝不创建仓库或推送；最小功能是完成审计与交接中的 GitHub 状态门禁；材料为现有代码/测试、`gh auth status` 与 Git 状态、独立 Agent 的临时目录负对照。成功判据是 focused pytest 与 Ruff 通过、独立复审 `approved=true`、`not_configured` 保持 `blocked_by_authorization`、无仓库创建/提交/推送；失败判据是任一非法状态通过、敏感内容/误标报告被接受、LFS 仅凭自报、Git 探测失败被当作干净，或独立复审不批准。

【步骤1：编码实现】
- 技术选型：Python 标准库 JSON/SHA-256/path/subprocess 加 pytest；不新增依赖，不访问网络，不操作游戏。
- 最小基线：先以 schema 白名单和手工 Git/gh 探测建立状态映射，再补敏感路径、秘密内容、LFS、报告授权和 Git 失败负对照。
- 完整可运行代码：`scripts/audit_objective_completion.py`、`scripts/handoff.py`、`tests/test_objective_completion_audit.py`、`tests/test_handoff.py`；最终冻结于 `data/reports/objective_rounds/objective_032_github_sync_contract/snapshot_final_fix2/`，清单 SHA-256 为 `dff727c446dc764c6d9e6632da4e679d395dd737c43fe727c804c4d7ea0ac3f5`。
- 关键实现：`inspect_git_state` 记录 `dirty_state_known`/`probe_errors`；`_scan_github_secrets` 分块扫描所有文件；`_validate_large_file_lfs` 要求 `.gitattributes`、`git check-attr` 与 `git lfs ls-files --name-only` 三重证据；report/manifest 路径强制非代码授权；handoff 必须 `read_first=[github_sync.json, handoff.json]` 且 `sync_first=true`。
- 依赖及安装命令：不新增依赖；既有环境执行 `pip install -e .`。
- 复现命令：
```bash
pip install -e .
PYTHONIOENCODING=utf-8 python -m pytest -p no:cacheprovider tests/test_handoff.py tests/test_objective_completion_audit.py -q
PYTHONIOENCODING=utf-8 python -m ruff check --no-cache scripts/audit_objective_completion.py scripts/handoff.py tests/test_objective_completion_audit.py tests/test_handoff.py
PYTHONIOENCODING=utf-8 python scripts/audit_objective_completion.py --root "D:/xiix" --out "D:/xiix/data/reports/objective_completion_audit/report.json" --run-tests
PYTHONIOENCODING=utf-8 python scripts/handoff.py build --root "D:/xiix"
PYTHONIOENCODING=utf-8 python scripts/handoff.py verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke
```
- 预期：focused pytest 退出 0、Ruff 退出 0；当前 `github_sync.json` 映射为 `blocked_by_authorization`；最终完成审计仍为 `not_complete`；handoff 校验与只读 CLI 冒烟通过。
- 外部成功判据：独立 Agent 在临时目录验证合法 LFS 正对照通过、报告误标/秘密/LFS 自报/Git status 失败负对照拒绝，冻结清单 8/8 哈希匹配，结论 `approved=true`。
- 外部失败判据：任何上述篡改被接受、合法 LFS 被误拒、独立复审剩余 finding，或未授权创建仓库/提交/推送。

【步骤2：运行验证】
- 实测/observed：最终 focused pytest 原始日志 `focused_tests_fix3.log` 记录退出码 0；按进度符号 derived 为 `171 passed, 4 skipped`。Ruff 原始日志为 `All checks passed!`，退出码 0。
- observed：最终冻结清单 8 个文件在独立控制前、后及复审产物写入后均逐字节匹配；清单 SHA-256 为 `dff727c446dc764c6d9e6632da4e679d395dd737c43fe727c804c4d7ea0ac3f5`。
- 独立验证/observed：独立复审 `independent_review_fix2` 运行 5 项控制，`5/5` 达到预期，主命令退出码 0，wall `2151.488 ms`；合法 LFS 正对照被接受，R2 报告误标与 F1/F2/F4 负对照均被拒绝；结论 `approved=true`、剩余 finding 0。
- observed/derived：首轮独立复审发现 F1-F4 并拒绝；fix1 复审发现 R1/R2 并拒绝；fix2 复审全部关闭。原始失败与修复证据均保留。
- SHA-256：最终 `scripts/audit_objective_completion.py` 为 `1c6d1f5586bd2e3368fe476e6e71776bac81f47fb26f75febca365a6bc2a0849`；`tests/test_objective_completion_audit.py` 为 `b002995e09df071b73e9d828214051ba360120a9a700ea1e0ef255bff069ee06`；`independent_review_fix2/independent_review.json` 为 `1166172d1f99d00028c4fba4da9051671b317cd78c0fcc65ee4e39b6f0486b0c`；`verification.json` 为 `27e79870291bcd72de8fb8c021e031b09d5ff2ec4f7ac7a2a5b599b30a732093`。
- 输入/输出：输入为当前源码、测试、`github_sync.json`、`.gitignore`、`LICENSE`、目标 v2 与临时 fixture；输出为 fix2 快照、pytest/Ruff 日志、独立复审 JSON/MD、最终完成审计与 handoff（发布后生成并绑定）。
- 实测/observed：发布前最终全量回归为 `1715 passed, 8 skipped, 1 warning in 214.95s`；完成审计 wall `223733.255 ms`、退出码 1、状态 `not_complete`，阻塞项为 `runnable_round_delivery`、`real_independent_corpus`、`real_model_evaluation`、`real_task_closure`、`github_sync`。不可变证据为 `full_regression_final_pre_publication.log`（SHA-256 `79610d07b5b6634584dae25bce3d95498dbb67f2076273ae54b366ce033a67c8`）与 `completion_audit_final_pre_publication.json`（SHA-256 `ad80084082ff3feeecdb57211840b1d45a046293c4447a2e7293e0319177dbc8`）。
- 资源消耗：独立控制 wall 2151.488 ms；focused pytest 未单独采集 wall/峰值内存，标记 unverified；全量回归 pytest wall 214.95 s，完成审计 wall 223733.255 ms；峰值内存/CPU 未采集，标记 unverified。
- 安全：`model_trained=false`、`model_deployed=false`、`game_window_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent=false`；未创建 Git 仓库、未联网、未 commit/push。

【步骤3：结果自评】
- 功能跑通：GitHub 状态机、敏感内容/LFS/报告授权门禁与 handoff 恢复顺序已实现并独立验证。
- 稳定性：非法 schema、敏感路径、秘密内容、LFS 自报、报告误标、reparse point、Git 探测失败均有负对照；合法 LFS 有正对照。
- 可复用性：状态校验与 handoff 绑定可供后续每轮同步复用；当前仅完成契约，不含真实仓库操作。
- 错误闭环：handoff fixture 两处失败、大文件 fixture 覆盖错误、F1-F4、R1-R2 与 NC06 旧断言误报均有原始证据、根因、修复和重跑。
- 评分：8.7/10。工程契约通过独立验收；真实 GitHub/LFS、服务器状态与上传权限未验证，故不评更高。
- asserted/unverified：真实远端 HEAD、分支保护、认证/推送行为、真实 LFS 对象、全仓库/历史/二进制/图片隐私和第三方许可证未审计；本轮证据不支持真实同步已成功或总目标完成。

【步骤4：修正迭代】
- 首次未通过：handoff fixture 缺 `github_sync.details.status`，触发 `ValueError: 最终审计 github_sync 检查与 github_sync.json 不一致`；根因是 fixture 未声明状态，修正后重跑。
- 第二次未通过：handoff fixture 未创建 `tests/test_objective_completion_audit.py`，触发 `FileNotFoundError`；根因是新必需证据未入 fixture，修正后重跑。两轮完整原始栈未单独保留，已用 `handoff_fixture_failures_reconstructed.log` 明确标记为 conversation-derived、非 raw stack。
- 第三次未通过：大文件测试在 `_pending_file()` 截断后又写入 fixture，实际仅 8 字节，未进入 LFS 分支；根因是测试准备顺序覆盖样本，改为先建 metadata 再截断，重跑通过。
- 独立 F1-F4：分别为秘密扫描后缀白名单、LFS 自报、report 分类绕过、Git status 失败 fail-open；修复为全文件分块扫描、`.gitattributes`+`check-attr`+`ls-files --name-only`、报告路径强制归类、Git probe 错误显式 fail-closed，并新增回归。
- fix1 R1/R2：合法 LFS 输出格式误拒与 report 误标为 code；修复为 `--name-only` 和路径/分类一致性门禁，并新增正负对照。
- NC06 原 harness 只匹配旧错误字符串，实际已返回 5 条 LFS 拒绝错误；保留原 10/11 结果，另用 `nc06_corrected_check.json` 验证拒绝不变量。未淘汰方案。
- 证据发布工具首次因 round 文件缺少目录前缀触发 `FileNotFoundError`，随后因 manifest 与 ledger 更新顺序产生一次 hash mismatch；根因分别是路径拼接和哈希刷新顺序，修正后 ledger preflight `errors=[]`、objective_032 记录 passed。

【本轮最终结果】
- 本轮功能：通过独立验收，`approved=true`；可以进入下一模块，但仅限 GitHub 契约工程。
- 总目标：not_complete；不得据本轮宣称真实同步、真实模型能力或四类任务闭环完成。
- 保留/回退：保留初始快照、fix1/fix2 快照、全部失败日志、独立复审与负对照；无失败证据删除。
- 下一轮最小目标：等待用户确认 GitHub 账号/组织、仓库名、可见性、描述、许可证、默认分支和非代码产物上传范围；确认前保持 `not_configured`，不创建仓库、不提交、不推送。
- 距离总目标仍缺：`login`、`daily_training`、`sign_in` 真实独立语料，用户确认标签政策，真实模型评测，四类任务与 GUI 真实验证，真实任务闭环或权限阻塞记录，以及授权 GitHub 仓库配置和同步。
- GitHub 同步状态：`not_configured`；`gh` 已登录账号 `pared2021`，但 `D:/xiix` 不是 Git 仓库且无 remote；仓库创建与首次推送未获授权，commit SHA 为空。
