# 目标内轮次证据账本与审计范围修正报告

【本轮任务】

本轮假设：完成审计把目标注册前的 56 个历史 `iteration*/summary.json` 误当作“每轮契约”的全量证据，导致四项流程检查被人为固定为 partial；若改为目标内 JSONL 账本，逐份校验六节报告、代码/测试/日志、评分、错误闭环和路径淘汰触发，就能得到可复核且 fail-closed 的过程审计。最小功能是新增账本校验器并修正完成审计范围；材料为现有源码、三份目标内轮次报告、测试和日志，未采集新真实游戏材料。成功判据是四项流程检查通过、历史 56 个迭代保留为范围外证据、负对照与篡改测试拒绝、全量回归通过且总目标仍 not_complete；失败判据是缺账本、哈希篡改、路径穿越、连续失败未淘汰或范围缩小被误判通过。独立验证采用冻结负对照、篡改测试和独立代码审查 Agent。

【步骤1：编码实现】

技术选型：Python 标准库实现 JSONL、SHA-256、路径和章节校验；复用 pytest/Ruff，不新增依赖。最小基线是先验证现有报告与日志，再让完成审计只读调用账本校验器。

- `scripts/audit_objective_rounds.py`：解析目标内 JSONL 账本，绑定原始目标、报告和日志哈希，校验六节结构、可运行交付、实测/评分/错误闭环、路径安全和连续失败/无提升淘汰记录。
- `data/reports/objective_rounds.jsonl`：记录目标注册后的轮次；历史 iteration 不删除、不替代目标内证据。
- `data/reports/historical_iteration_manifest.json`：冻结 56 个目标注册前 iteration summary 的路径和 SHA-256，删除或篡改即 fail-closed。
- `scripts/audit_objective_completion.py`：四项流程检查改为读取目标内账本；账本或报告哈希无效时整体 fail-closed。
- `scripts/handoff.py`：绑定账本、审计器、审计报告和测试，并更新阻塞指引与“不应重复”清单。
- `tests/test_audit_objective_rounds.py`：正例、缺章节、缺日志、路径穿越、无效评分、重复序号、报告篡改、连续同根因失败、连续无提升和淘汰记录负对照。
- `tests/test_objective_completion_audit.py`：范围映射、缺账本、无效账本和只读不复写审计报告测试。
- `tests/test_handoff.py`：交接夹具补齐新增必需证据。

命令：

```bash
python -m pip install -e .
python scripts/audit_objective_rounds.py --root D:/xiix --ledger D:/xiix/data/reports/objective_rounds.jsonl --out D:/xiix/data/reports/objective_round_audit.json
python -m pytest tests/test_audit_objective_rounds.py tests/test_objective_completion_audit.py tests/test_handoff.py -q --tb=short
python -m ruff check scripts/audit_objective_rounds.py scripts/audit_objective_completion.py scripts/handoff.py tests/test_audit_objective_rounds.py tests/test_objective_completion_audit.py tests/test_handoff.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：账本中每轮报告、代码、测试和日志均可复核；缺证据或篡改返回非零；四项流程检查仅在目标内账本完整时通过；最终完成审计仍因真实语料、确认真实导入、真实模型评测和权限阻塞而 not_complete。

外部成功判据：独立审查确认没有缩减总目标、没有删除历史证据、报告/日志/目标哈希和路径门禁均 fail-closed，完成审计的 17 项映射与原始目标一致。
外部失败判据：范围修正被用于掩盖历史或当前缺口、账本总体失败但流程检查仍通过、handoff 未绑定新证据，或把控制材料测试当作真实游戏能力。

【步骤2：运行验证】

实测结果：

- 账本、完成审计和 handoff 聚焦回归：60 项通过。
- 最终全量回归：`1439 passed, 4 skipped, 1 warning in 154.33s (0:02:34)`，退出码 0。
- Ruff：`All checks passed!`，退出码 0。
- 范围修正后的只读完成审计预览：17 项中 `11 passed / 1 partial / 3 failed / 1 blocked / 1 unverified`；未运行全量测试时 `full_regression=unverified`，未把此前绿色测试冒充本次证明。
- 目标内账本审计：4 轮中 `1 passed / 3 partial / 0 failed`；3 个 partial 仅来自旧三轮缺少当时逐文件工件快照，未伪造历史哈希。56 个历史 iteration 冻结清单复验通过。
- 正式完成审计：17 项中 `12 passed / 1 partial / 3 failed / 1 blocked / 0 unverified`，退出码 1，状态 `not_complete`；唯一流程 partial 为旧三轮逐文件历史哈希缺口。最新正式审计报告与运行元数据哈希见 `data/reports/objective_completion_audit/run.json`。
- 原始日志：`data/reports/handoff/round_ledger_pytest.log`、`round_ledger_ruff.log`。
- 最终 `--run-tests` 完成审计与 handoff 校验结果将在本报告定稿前补入，并以最终报告文件为准。

关键证据 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `data/reports/handoff/round_ledger_pytest.log` | `3f7d52277b5452df42e8f7f2c96dc08164dc3b5c762d287f78c1702934d03d32` |
| `data/reports/handoff/round_ledger_ruff.log` | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `data/reports/objective_completion_audit/report.json` | 见 `data/reports/objective_completion_audit/run.json` |
| `data/reports/objective_rounds.jsonl` | 本轮追加后以最终审计报告为准 |
| `data/reports/objective_round_audit.json` | 本轮追加后以最终审计报告为准 |

独立验证：冻结负对照和语义篡改测试已通过；独立代码审查 Agent 首轮发现 6 项问题，修复后 60 项聚焦回归和 Ruff 通过，结论见 `data/reports/handoff/independent_validation_round_ledger.md`。干净 Windows Runner 与真实游戏能力仍未独立验证。

【步骤3：结果自评】

本轮评分：**8.5/10**，仅评价目标内轮次账本与审计范围修正。

- 功能跑通：9/10。账本校验、完成审计映射、负对照和全量回归实际通过。
- 稳定性：9/10。报告/日志/目标哈希、路径穿越、缺账本和无效账本均 fail-closed；尚未在干净 Runner 重装依赖。
- 可复用性：9/10。后续轮次可按同一 JSONL 契约追加，避免再次误用历史 iteration。
- 错误闭环：8.5/10。初稿问题与独立审查 6 项问题均已定位、修复并重跑；旧三轮逐文件历史哈希无法恢复，保持 partial。

证据支持：目标内过程契约可机器校验、历史证据范围透明、完成审计不再固定 partial、当前全量回归通过。证据不支持：任何真实游戏批次已导入、真实模型评测、四类真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. 初版生产账本测试失败：`AssertionError: assert 'failed' == 'passed'`。根因是第 3 轮报告缺少显式“外部成功/失败判据”和“实测/独立验证”字段；补齐原有证据的明确契约并更新报告哈希，14 项账本测试通过。
2. Ruff 报 `F401: pytest imported but unused`；删除未使用导入后复跑通过。
3. 复审发现报告哈希篡改虽使账本总体失败，但四项流程子检查可能仍通过；新增 `report_hash_ok` 和 `ledger_ok` 联动，篡改与无效账本负对照均拒绝。
4. 初稿 `delivery_ok` 表达式过宽，会把无关错误混入交付判断；改为按交付、闭环和章节错误分类，保持每项检查语义独立。
5. 全量 pytest 曾重写其他审计报告；本轮完成审计调用账本校验器时使用 `write_report=False`，新增只读哈希不变测试。
6. 独立审查发现账本总体失败仍可能被子项绕过、坏字段绕过淘汰、preview 覆盖正式元数据、handoff 未重算账本、历史文件只计数、代码测试无哈希；分别增加总体状态门禁、严格字段校验、独立 run 文件名、handoff 重算、56 文件冻结清单和全工件哈希。
7. 旧三轮没有当时逐文件快照，新增 `legacy_unverified` 策略将其标为 partial；当前轮所有工件强制哈希。未用当前文件哈希冒充历史证据。
8. 强化后首次全量回归出现 2 个失败：账本把正在写入的全量 pytest 日志当作不可变工件，运行时哈希必然变化。移除该自引用日志绑定，保留日志本体和报告哈希；二次全量回归 1439 passed。
9. 首次正式 handoff 校验发现账本证据角色被后续审计证据覆盖；改为 `setdefault` 保留首个显式角色，并新增必需角色断言。修复后 60 项聚焦回归和 Ruff 通过。

未淘汰账本方案；它直接修复审计范围错误。真实材料缺失仍采用等待用户提供独立批次的替代路径，不用 fixture/mock 填补。

【本轮最终结果】

- 本轮目标内账本与审计范围修正：工程实现、负对照和聚焦回归通过；旧三轮逐文件历史证据保持 partial。
- 总目标：仍未完成，真实独立语料、用户确认真实导入、真实模型评测和真实任务闭环缺口不变。
- 保留：目标内账本、范围修正、负对照、历史迭代和全部失败证据。
- 下一轮最小动作：`preflight_and_import_user_real_batches`，用户提供两个独立 session 的真实截图批次后执行现有预检与导入。
- 恢复方式：`/goal resume` 后先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，再执行 `next_minimal_action`。
