# 恢复命令 Shell 可移植性修正轮

【本轮任务】

本轮假设：交接摘要中的恢复命令在 Git Bash 下会因未加引号的 Windows 反斜杠路径被改写，导致新会话无法按交接恢复；最小功能是让生成器输出动态项目路径、双引号和正斜杠命令，并在 Git Bash 与 CMD 实际执行。材料为现有 `scripts/handoff.py`、`tests/test_handoff.py`、`HANDOFF.md`、`handoff.json` 和已保存的失败日志；不新增真实游戏材料、不连接游戏、不发送输入。成功判据是冻结负例仍失败、修正命令在两种 shell 退出 0、聚焦测试与 Ruff 通过；失败判据是任一 shell 路径被改写或校验失败。独立验证采用预先保存的未加引号负对照、两种真实 shell 和不可变快照哈希。

【步骤1：编码实现】

技术选型：使用 Python 标准库 `Path.as_posix()` 与现有 handoff 生成器，不引入新运行时依赖；最小基线是保留命令语义，只修正路径序列化。

- `scripts/handoff.py` 的 `NEXT_ACTION.command` 改用 `D:/xiix/...`，并给审计命令的 `--root`、`--out` 加双引号。
- `scripts/handoff.py` 的 `recovery.verify_command` 不再硬编码 `D:\xiix`，改为根据实际 `root` 与 `output` 生成：
  ```python
  f'python "{(root / "scripts/handoff.py").as_posix()}" verify '
  f'--root "{root.as_posix()}" --handoff "{output.as_posix()}" --run-smoke'
  ```
- `tests/test_handoff.py` 新增 `test_recovery_commands_are_shell_portable`，使用含空格的临时项目根，断言命令无反斜杠、`shlex.split` 参数完整、摘要包含同一命令、下一动作命令也已引用根路径。
- 不新增依赖，不改变游戏连接、输入控制器或学习管线行为。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest -q tests/test_handoff.py
python -m ruff check scripts/handoff.py tests/test_handoff.py
python -c "import json; print(json.load(open('handoff.json', encoding='utf-8'))['recovery']['verify_command'])"
```

预期：生成的命令形如 `python "D:/xiix/scripts/handoff.py" verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke`，在 Git Bash 与 CMD 均通过。

外部成功判据：未加引号负对照退出 1 且记录 `D:\xiix\xiixhandoff.json`；修正命令在 Git Bash、CMD 均退出 0，23 个必需字段、128 个证据文件和源码树重算通过；23 项聚焦测试与 Ruff 退出 0。  
外部失败判据：命令仍含反斜杠、硬编码错误根目录、shell 拆分路径、校验退出非 0 或新增测试未覆盖含空格路径。

【步骤2：运行验证】

实测结果：

- 负对照命令（故意不加引号）退出 1，完整日志 `data/reports/objective_rounds/objective_007_recovery_shell/unquoted_path_failure.log`；根因路径被 shell 改写为 `D:\xiix\xiixhandoff.json`。
- 修正后 Git Bash 实际执行退出 0，`wall_ms=5812.208`，日志 `git_bash_verify.log`。
- 修正后 CMD 实际执行退出 0，`wall_ms=3585.353`，日志 `cmd_verify.log`。
- 两种 shell 均验证 23 个必需字段、128 个证据文件、源码树重算和 CLI 冒烟。
- 聚焦 pytest：23 passed，日志 `focused_pytest.log`；Ruff：All checks passed，日志 `ruff.log`。
- 编辑期间启动的参考全量回归退出 0：1538 passed、7 skipped、1 warning、223.78s，日志 `full_pytest_baseline.log`；该次运行与代码编辑重叠，不作为冻结源码的最终全量证据。最终全量由完成审计 `--run-tests` 在账本与快照冻结后执行。

输入、输出与 SHA-256：

- 修改前 `scripts/handoff.py`：`60e499c56dfc4ab8d71f21c8dd53d36da5e8f2f83985edb82733e1ed20732d6a`。
- 修改后 `scripts/handoff.py`：`03fa1e8187dec6521cd88b17dc8a0bbf8d08bf92621713f76efe0678e939cf01`。
- 修改后 `tests/test_handoff.py`：`691311900b22cfa67e82a65861248be7419bce28c23703810de7d9ccc1cf5f63`。
- 快照清单：`data/reports/objective_rounds/objective_007_recovery_shell/snapshot_manifest.json`，逐文件哈希与上述一致。
- 环境：Windows 11 10.0.26340、Python 3.12.10、Git Bash；完整基线哈希见 `baseline_hashes.json`。

独立验证：未加引号负对照、Git Bash 与 CMD 是不同执行入口；冻结快照用于防止后续修改重写本轮身份。独立审计 Agent 的审查范围不替代本轮的 shell 实测，若其发现新问题将另立下一轮。

【步骤3：结果自评】

评分：**9.0/10**，仅评价恢复命令可移植性修正。

- 功能跑通：9/10。聚焦测试、Ruff、Git Bash 与 CMD 实测均通过。
- 稳定性：9/10。覆盖含空格项目根和路径负对照；最终冻结源码全量仍由完成审计复验。
- 可复用性：9.5/10。后续根目录或输出路径变化会动态写入恢复命令。
- 错误闭环：9/10。失败日志、根因、修改位置、二次运行和快照均保留。

证据支持：交接恢复命令不再被 Git Bash 吃掉反斜杠，CMD 同样可执行，生成器使用实际根/输出路径。  
证据不支持：真实截图导入、真实模型评测、真实游戏任务闭环或总目标完成。

【步骤4：修正迭代（未跑通则必填）】

1. **失败现象。** 首次执行交接文档中的命令退出 1；`root` 变成 `D:\xiix\xiix`，`handoff_path` 变成 `D:\xiix\xiixhandoff.json`。
2. **根因。** Git Bash 在未加引号的单词中把 `\x` 当作转义并删除反斜杠；生成器又硬编码了 Windows 路径。
3. **修正。** `scripts/handoff.py` 改用 `Path.as_posix()`、实际 `root/output` 和双引号；下一动作命令同步改为正斜杠并引用审计根/输出；新增含空格根目录的解析回归。
4. **二次运行。** 聚焦 23 passed、Ruff 通过；Git Bash 与 CMD 的实际恢复校验均退出 0。
5. **参考回归限制。** `full_pytest_baseline.log` 在编辑期间运行，虽退出 0，但不冒充冻结源码最终回归；最终结果以完成审计原始日志为准。

未淘汰现有 handoff 方案；保留负对照与两份 shell 日志，不删除失败证据。

【本轮最终结果】

- 本轮功能：**通过**；恢复命令已在 Git Bash 与 CMD 实际执行通过。
- 总目标：**未完成**，仍为 `not_complete`；真实独立语料、用户确认真实导入、真实模型评测和真实任务闭环缺口不变。
- 保留：动态正斜杠命令、含空格路径回归、失败负例、双 shell 日志和不可变快照。
- 下一最小动作：仍是 `preflight_and_import_user_real_batches`；当前用户真实截图目录与导入目录不存在，需用户亲自提供符合数据契约的独立真实批次。
- 恢复方式：`/goal resume` 后先执行 handoff 中新的 `verify_command`，不得重做本轮修正或把工程通过当作总目标完成。
