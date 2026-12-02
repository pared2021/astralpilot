# 同类项目版本演进与受控交接轮报告

【本轮任务】

本轮假设：已有完成审计已能把“基础 GitHub 调研”与“版本演进”分开，但后者的 findings、confirmed 坑—修复链、本地复用实测和交接绑定尚未完成；只要补齐这些项目材料，研究项即可从 partial 转为 passed，而不需要伪造真实游戏能力。

本轮最小功能：完成 3–5 个活跃同类项目的固定窗口演进研究，记录可复用实现、坑—修复链、许可证边界和本地实测，并把研究证据与新的下一步写入可机器校验的交接产物。

原始材料：`data/reports/iteration203_peer_evolution/evidence.json`、4 仓库 raw 快照、现有源码/测试/模型/数据集/GUI 报告；控制材料仅用于 clean-room 状态机、配置刷新和 postcondition 回归，不计真实游戏能力。

成功判据：研究审计 11/11 通过；至少 3 个活跃仓库有固定 head、确定性 20 commit 样本和 confirmed 坑链；至少 3 个本地复用点有实际运行结果；全量 pytest 通过；最终审计仍诚实返回 `not_complete`；交接校验与只读 CLI 冒烟通过。

失败判据：把零 commit 仓库伪装成有演进证据、把 commit message 当根因证明、直接复制 GPL/AGPL 代码、把 fixture/mock 当真实能力、证据哈希失配，或交接仍要求重复已完成研究。

独立验证：冻结期望的研究审计/篡改测试、负对照与故障注入、独立 Agent 对 findings 和审计映射的复核；真实游戏能力没有独立验证条件，保持 unverified/blocked。

【步骤1：编码实现】

技术选型：沿用 Python 标准库、pytest、Ruff 和现有 clean-room 脚本，不新增依赖；GPL/AGPL 项目只借鉴接口与修复思路，不直接复制代码。

最小基线：先修复研究审计对空错误字典的误判，再补零 commit 排除、findings 和本地验证，最后更新交接的下一步与校验规则。

主要交付：

- `scripts/research_peer_evolution.py:436`：研究审计入口；`:602` 将 `not all(errors.values())` 修正为 `not any(...)`，空错误字典不再被误判为不可访问。
- `scripts/research_peer_evolution.py:30`：默认 exclusions 路径；只允许零 eligible commit 仓库排除，并绑定排除证据哈希。
- `data/reports/iteration203_peer_evolution/findings/march7th_assistant.json`：Loop/Docker 失败调度 confirmed 坑链，issue #1366、commit `9026d76b...`、Windows CI 与调度测试互相绑定。
- `data/reports/iteration203_peer_evolution/findings/star_rail_copilot.json`：Git `core.fileMode` 陈旧缓存 confirmed 坑链，PR #1065 与 commit `6e9dd21e...`；上游缺回归测试，本项目补 clean-room 测试。
- `data/reports/iteration203_peer_evolution/findings/star_rail_assistant.json`：非拉丁键盘布局 F/D 输入 confirmed 坑链，PR #262、物理扫描码修复和画面后置验证测试。
- `data/reports/iteration203_peer_evolution/exclusions.json`：OneDragon 在固定 90 天窗口 eligible commits=0，30 个 release 全部早于窗口，明确排除而非伪造演进。
- `scripts/validate_peer_scheduling.py`、`scripts/validate_peer_config_refresh.py`：两个 clean-room 最小实验，含基线、负对照和幂等检查。
- `docs/RESEARCH.md:261`：新增固定窗口、3 张坑—修复链表、直接复用/思路借鉴/不推荐结论和本地验证边界；明确不采用规避检测技术。
- `scripts/handoff.py:105`：下一步改为 `import_user_attested_real_batch`；`:425` 生成研究状态和证据绑定；`:689` 校验研究状态、审计哈希和“不得重复已完成研究”。
- `tests/test_handoff.py:229`：研究已完成但下一步仍指向旧研究任务时必须 fail-closed。

完整命令：

```bash
python scripts/research_peer_evolution.py audit --root D:/xiix --evidence D:/xiix/data/reports/iteration203_peer_evolution/evidence.json --findings D:/xiix/data/reports/iteration203_peer_evolution/findings --exclusions D:/xiix/data/reports/iteration203_peer_evolution/exclusions.json --out D:/xiix/data/reports/iteration203_peer_evolution/research_audit.json
python scripts/validate_peer_scheduling.py
python scripts/validate_peer_config_refresh.py
python -m pytest tests/test_real_mode_tools.py -k postcondition -q
python -m pytest tests/test_handoff.py tests/test_research_peer_evolution.py tests/test_peer_scheduling_validation.py tests/test_peer_config_refresh.py -q
python -m ruff check scripts/handoff.py tests/test_handoff.py scripts/research_peer_evolution.py scripts/validate_peer_scheduling.py scripts/validate_peer_config_refresh.py tests/test_research_peer_evolution.py tests/test_peer_scheduling_validation.py tests/test_peer_config_refresh.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests --json
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期结果：研究审计 `11/11 passed`，3 个活跃演进仓库、1 个透明排除、3 条 confirmed 坑链、3 个 observed 本地验证；全量测试通过；完成审计因真实语料/导入/模型评测缺失而退出码 1；交接 build/verify 与冒烟退出码 0。

外部成功判据：独立 Agent 仅凭 findings、raw 证据和审计报告可复核每条 confirmed 链；只凭 handoff 与最终审计可回答总目标、缺口、下一步和未授权操作。

外部失败判据：研究审计通过但 findings/raw/license 无法绑定，或交接把研究项标为缺失、继续重复旧任务。

【步骤2：运行验证】

研究审计实测：`status=passed`，`checks_total=11`，`passed=11`，`failed=0`，`repositories=4`，`active_repositories=3`，`excluded_repositories=[OneDragon-Anything/StarRailOneDragon]`，`confirmed=3`，`observed_local_validations=3`，`wall_ms=130.434`。

本地复用实测：

- 调度：朴素策略完成 2 轮后退出 1 次；适配策略完成 3 轮、等待 1 次、退出 0 次；单次失败与等待失败负对照均 fail-closed。
- 配置刷新：陈旧缓存 `true`、磁盘 `false` 被识别，刷新后 `false`；二次刷新字节/SHA-256 不变。
- 输入后置条件：`6 passed, 95 deselected`；覆盖 present/absent 成功和缺失后置条件失败。

聚焦回归：41 项通过，退出码 0；研究审计前后 SHA-256 均为 `f454d8205880f793bf1ba9df22243ab6ecdba70adabeb1f206e804b16fc1f2cf`；Ruff `All checks passed!`。

最终全量回归：`1390 passed, 3 skipped, 1 warning in 173.93s (0:02:53)`，pytest 退出码 0；唯一 warning 为既有 ONNX Runtime `CUDAExecutionProvider` 不可用提示。

最终完成审计：17 项，`9 passed / 4 partial / 3 failed / 1 blocked / 0 unverified`；退出码 1，状态 `not_complete`。研究项已 passed；真实独立语料、用户确认真实导入、真实模型评测仍 failed；真实任务闭环 `blocked_by_learning_first`。最终交接校验通过：23 个必需字段、78 个证据文件、源码树重算和只读 CLI 冒烟均通过，冒烟退出码 0。

关键证据 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `data/reports/iteration203_peer_evolution/research_audit.json` | `f454d8205880f793bf1ba9df22243ab6ecdba70adabeb1f206e804b16fc1f2cf` |
| `data/reports/iteration203_peer_evolution/audit.log` | `3269757ad003ece64ecaef04f9d462df84b5547db43bd72a8b85b58c867f8076` |
| `data/reports/iteration203_peer_evolution/exclusions.json` | `cfb0f73e11e2f9a186443f95ff28ede9da617e95c6aae20ba1463772eccd9314` |
| `data/reports/iteration203_peer_evolution/local_validation/scheduling.json` | `7c27200a6c541aa42fc13d902930b9a67b4ddbd9faed44860ee3a8c0e10f92d3` |
| `data/reports/iteration203_peer_evolution/local_validation/config_refresh.json` | `336363d7ca64e51825b0cffc065bb74e903bf8207d8166166f870c56d21770c1` |
| `data/reports/iteration203_peer_evolution/local_validation/sra_postcondition.log` | `bc904fd67272e0057fcedfd7dd9a766a4200744b49f14a193dad682954f6dfcd` |
| `data/reports/objective_completion_audit/report.json` | `c2433b8a37ea2149b095f9d9a9d2c3208471c226d2e40ac0a7539d6ffd59989a` |
| `data/reports/objective_completion_audit/run.json` | `c2e600bbd200bc38a6733bb52ce0931b0d8ac27429099b9642a6e5300ce61bc8` |
| `data/reports/objective_completion_audit/pytest.log` | `6e61dada03f5ef6a7e317b68919e3002252aaf591845e83692e32d209e408727` |
| `data/reports/handoff/focused_pytest.log` | `3833adcbec29e6fc3ba05401d9ffa921159c26e2b47365a157b6aa9c189f0be2` |
| `data/reports/handoff/ruff.log` | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |

环境：Windows 11 10.0.26340、Python 3.12.10、PyTorch 2.11.0+cu126、CUDA 12.6、NVIDIA GeForce RTX 3060 Ti。未连接真实游戏、未创建输入控制器、未发送键鼠、未训练新模型、未导入用户确认真实截图。

独立验证结果：研究审计与 handoff 的冻结/篡改测试通过；两个独立 Agent 均复跑交接校验与 21 项聚焦测试，确认研究审计 11/11、3 条 confirmed 坑链、3 个本地验证、OneDragon 排除和 handoff 三个关键字段一致。首个 Agent 指出迭代日志仍保留预最终哈希；进一步定位发现完成审计会写回研究报告，已改为只读重算并比对冻结 checklist 哈希。最终 41 项聚焦回归和 1390 项全量回归均未再改变研究审计 `f454...`。干净 Windows Runner 未运行，真实能力独立验证仍 unverified。

【步骤3：结果自评】

本轮评分：**9.0/10**，仅评价版本演进研究与交接工程，不评价总目标。

- 功能跑通：9.5/10。研究审计、3 个本地实验、32 项聚焦回归、1388 项全量回归均实际通过。
- 稳定性：9/10。零 commit 排除、空错误字典、证据哈希和陈旧下一步均有 fail-closed 测试；尚未在干净 Runner 重装依赖。
- 可复用性：9/10。findings、exclusions、审计器、clean-room 脚本和交接字段可重复使用。
- 错误闭环：9/10。本轮实际问题均有根因、修改位置和重跑结果；真实数据缺口不能靠工程修复消除。

本轮证据支持：3 个活跃仓库的固定窗口演进、3 条 confirmed 坑链、3 个控制材料/状态机本地验证、许可证边界、研究审计 passed、当前全量回归通过、交接可机器校验。

本轮证据不支持：真实游戏截图/录屏的新增覆盖、用户确认真实导入、真实模型逐类指标/校准/OOD、真实键盘布局与游戏后置状态、四类真实任务闭环、总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. 研究审计误报 `no sampled commit has accessible PR/CI evidence`：根因是 `not all({})` 把空错误字典当作不可访问；改为 `not any(...)`，研究审计测试通过。
2. OneDragon 无法满足窗口内演进：根因是 90 天内 eligible commits=0 且 release 全部早于窗口；改为显式 exclusion，只允许零 commit 仓库排除，禁止用 pushed_at 或固定 head 冒充演进。
3. 完成审计曾把研究 `manifest.json` 当截图语料：根因是未区分顶层 `artifacts` 与 `frames`；仅跳过明确研究 manifest，损坏语料仍 fail-closed。
4. 全量 pytest 会重写 `research_audit.json`，导致完成审计哈希过期：完成审计在 pytest 后刷新研究检查，最终绑定值与实测值一致。
5. 交接仍指向已完成的 `complete_peer_evolution_findings`：根因是下一步和 findings_status 硬编码；改为从最终审计推导研究状态，并新增“已完成研究不得重复”校验。
6. 下一步命令初稿误用了不存在的 `audit_real_coverage.py --root` 参数：在运行前核对 parser，改为现有 `import_user_screenshots.py --user-provided-real` 后接完成审计；未执行错误命令。
7. 研究测试编辑曾误删 parametrize 装饰器，导致 `FileExistsError`/未定义 `field`；恢复装饰器和函数签名后 13 项研究测试通过。
8. 全量 pytest 反复重写生产 `research_audit.json`：根因是完成审计调用研究审计时默认写报告；改为 `write_report=False` 只读重算并比对冻结 checklist 哈希，新增只读与陈旧冻结报告测试。41 项聚焦和 1390 项全量回归后研究哈希均保持 `f454...`。

未淘汰研究审计、零 commit 排除或交接方案；它们已有可复现证据。未验证的颜色核、`locate_first`、日志流和生产调度器接入保持“思路借鉴/未实测”，不宣称有效。

【本轮最终结果】

- 本轮版本演进研究与交接更新：**通过**。
- 总目标：**未完成**。最终审计已完成，状态 `not_complete`，退出码 1；不得调用 complete。
- 已完成：3 个活跃演进仓库、1 个透明排除、3 条 confirmed 坑链、3 个本地复用验证、研究文档、交接状态/证据/下一步更新。
- 未完成：真实独立语料仍只有 2 个 pHash 独立组、8 个目标覆盖 0 个；用户确认真实导入 0；真实模型评测 0；四类真实任务闭环未验证。
- 权限阻塞：learning-first 下真实键鼠输入未授权，真实任务闭环保持 blocked。
- 保留：现有业务代码、失败证据、研究 raw/findings/exclusions、clean-room 脚本、审计器和交接修复。
- 下一轮最小动作：`import_user_attested_real_batch`。用户亲自操作游戏并提供至少两个独立批次的未处理截图及来源/环境/标签/许可确认；先验证 receipt、JSONL、manifest、SHA-256 和 pHash 独立组，再重跑覆盖审计。
- 恢复方式：用户使用 `/goal resume`；恢复后先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，再执行交接中的下一个最小动作。不得重做已完成研究、用 fixture/mock 填补真实覆盖或宣称总目标完成。
