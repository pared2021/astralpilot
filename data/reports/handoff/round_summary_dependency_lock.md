# 依赖锁文件与不可变账本引用修正轮

【本轮任务】

本轮假设：项目已修改 NN/OpenCV 依赖下限，但缺少锁文件，且历史轮次 code/test 工件引用可变共享文件，后续修改会导致历史哈希失配；最小功能是生成 `uv.lock`、增加依赖下限回归测试，并把历史 code/test 工件改为不可变快照引用。材料为 `pyproject.toml`、现有安装环境、`uv` 解析结果、失败全量日志和既有快照；不新增真实游戏材料、不连接游戏、不发送输入。成功判据是锁文件新鲜度/导出/Python 3.12 dry-run 均通过、下限测试通过、全量回归退出 0、历史账本恢复 partial；失败判据是锁文件缺失、下限回退或历史工件仍指向可变文件。独立验证采用 `uv` 工具链、冻结快照哈希和 pytest 负例。

【步骤1：编码实现】

技术选型：使用已有 `uv 0.12.2` 生成标准锁文件，不引入新运行时依赖；最小基线是保留现有 `pyproject.toml` 范围，只锁定解析结果。

- 新增 `uv.lock`，解析 427 个包，覆盖项目及全部 optional extras。
- `tests/test_cli_knn.py` 新增 `test_dependency_lock_preserves_nn_floors`，断言锁文件存在且 Torch>=2.6、torchvision>=0.21、OpenCV>=4.8,<5。
- 第 5 轮账本的 14 个 code/test 工件改引用 `snapshot_round17` 不可变副本，原 SHA-256 不变；修改前账本备份为 `data/reports/objective_rounds_before_round6_immutable_refs.jsonl`。
- 不新增依赖，不改变当前 Python 安装环境。

依赖及安装命令：

```bash
python -m pip install -e .
uv lock --python 3.12
uv sync --locked --extra all --python 3.12
```

复现命令：

```bash
uv lock --check
uv export --locked --extra all --format requirements-txt --output-file data/reports/objective_nn_real_pilot/requirements_all_export.txt
uv sync --dry-run --locked --extra all --python 3.12
python -m pytest -q tests/test_cli_knn.py::test_dependency_lock_preserves_nn_floors tests/test_cli_knn.py::test_nn_dependency_floor_excludes_vulnerable_torch
python -m ruff check tests/test_cli_knn.py
python scripts/audit_objective_rounds.py
```

预期：锁文件可重复解析、全量依赖可导出、Python 3.12 dry-run 成功；依赖下限测试通过；账本保持 5 轮、1 passed/4 partial，不因共享文件变化 failed。

外部成功判据：`uv lock --check`、export、dry-run 退出 0；pytest/Ruff 退出 0；全量回归退出 0；独立快照哈希复验通过。  
外部失败判据：锁文件漂移、解析失败、版本下限回退、历史账本 failed 或全量回归失败。

【步骤2：运行验证】

实测结果：

- `uv lock --python 3.12`：解析 427 个包，8.56s，退出码 0。
- `uv lock --check`：退出码 0；`uv export --locked --extra all`：退出码 0；`uv sync --dry-run --locked --extra all --python 3.12`：退出码 0，使用 CPython 3.12.10。
- 依赖下限聚焦测试：2 passed；Ruff：All checks passed。
- 首次全量回归 `full_pytest_final8`：1545 collected、1536 passed、7 skipped、2 failed；失败均为账本状态 failed，根因是第 5 轮引用了已变更的可变 `tests/test_cli_knn.py`。
- 修正为不可变快照引用后，两个失败用例复跑 2 passed；`audit_objective_rounds.py` 恢复 `partial`，5 轮中 1 passed/4 partial。
- 修正后全量回归 `full_pytest_final9`：1545 collected、1538 passed、7 skipped、0 failed，退出码 0，耗时 195.162s。
- 本轮快照：`data/reports/objective_rounds/objective_006_dependency_lock/snapshot_manifest.json`，SHA-256 `31a9480d4065f84a056dc537b53014eee016f31a49f9bc0a27ac7326a93cd78f`，3 个文件逐件复验通过。

关键日志：`data/reports/objective_nn_real_pilot/uv_lock_round6.log`、`uv_lock_check_round6.log`、`uv_export_round6.log`、`uv_sync_dry_run_py312_round6.log`、`pytest_lock_round6.log`、`full_pytest_final8.log`、`pytest_ledger_round6_fix.log`。

独立验证：`uv` 锁定解析与 dry-run、pytest 冻结下限断言、快照 SHA-256 复验；未执行全新 `.venv` 实装，干净 Runner 实装仍 unverified。

【步骤3：结果自评】

评分：**9.2/10**，仅评价依赖锁定与账本引用修正。

- 功能跑通：9/10。锁文件、导出、dry-run、下限测试和账本恢复均通过。
- 稳定性：9/10。首次全量回归暴露共享文件引用问题，已修正；最终 1545 项全量回归通过。
- 可复用性：9.5/10。后续依赖变更可沿 `uv.lock` 与冻结快照复现。
- 错误闭环：9.5/10。失败日志、账本备份、根因、修正位置和二次运行均保留。

证据支持：依赖可锁定、版本下限有测试、历史 code/test 证据不再随工作树变化而失配。  
证据不支持：干净环境实装、真实游戏数据、真实模型泛化、真实任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. **全量回归 2 项失败。** 完整日志 `full_pytest_final8.log`：`test_project_objective_round_ledger_is_valid` 与 `test_process_requirements_use_objective_round_ledger` 期望 partial，实际 failed。
2. **根因。** 第 5 轮账本把 `tests/test_cli_knn.py` 等共享文件作为历史工件；本轮新增锁测试改变了文件哈希，历史引用失配。
3. **修正。** 备份账本后，将第 5 轮 14 个 code/test 工件路径改为 `snapshot_round17` 内不可变副本，哈希不变并新增 `artifact_reference_note`。
4. **二次运行。** 两个失败用例 2 passed；轮次审计恢复 partial（1 passed/4 partial）。最终全量回归 `full_pytest_final9` 1545 collected、1538 passed、7 skipped、0 failed、退出码 0、195.162s。
5. **解释器偏差。** 首次 dry-run 默认使用 CPython 3.13.14；显式加 `--python 3.12` 后使用项目目标 CPython 3.12.10，退出码 0。

未淘汰 `uv.lock` 或快照引用方案；干净环境实装保持未验证，不用 dry-run 冒充实装。

【本轮最终结果】

- 本轮功能：**通过**；锁文件、下限测试、账本修复和最终 1545 项全量回归均通过。
- 总目标：**未完成**，仍为 `not_complete`；真实独立语料、用户确认真实导入、真实模型评测和真实任务闭环缺口不变。
- 保留：`uv.lock`、下限测试、不可变快照引用和失败备份。
- 下一最小动作：仍为 `preflight_and_import_user_real_batches`；当前 `data/user_provided_real` 与 `data/user_screenshot_imports` 均不存在，外部材料阻塞。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行下一最小动作；不得重做依赖锁定或已通过的审计闭包。
