# 真实导入回执哈希绑定修正轮

【本轮任务】

本轮假设：完成审计的证据 walker 会把评测每帧记录中的 `sha256`（帧哈希）误绑到同记录的 `report`（导入回执路径），导致真实模型评测被“证据哈希冲突”阻塞；最小功能是让 `report/report_path` 只接受专用 `report_sha256`，并更新已过期的当前导入状态断言。材料为两个用户真实 mail 批次、导入回执、真实评测报告、授权文件和完成审计日志；本轮只读处理这些材料，不发送新键鼠输入。成功判据是负例修复前失败、修复后通过，真实导入 2 批仍通过且模型评测不再报哈希冲突；失败判据是帧哈希仍绑定回执或真实导入被误拒绝。独立验证采用冻结负例、当前完成审计重算和不可变快照。

【步骤1：编码实现】

技术选型：复用现有证据 walker，不新增依赖；最小基线是按键语义选择哈希字段，而不是放宽冲突检查。

- `scripts/audit_objective_completion.py` 将 `report_path` 与 `report` 的 digest 候选从 `("report_sha256", "sha256")` 改为 `("report_sha256",)`。
- `tests/test_objective_completion_audit.py` 新增 `test_frame_sha_does_not_bind_import_report_hash`：同一评测文档中批次用 `report_sha256` 绑定回执，帧记录用 `sha256` 绑定帧，二者不得冲突。
- 当前状态测试改为：真实导入 `passed`、`real_receipts=2`、`real_user_screenshot_batches=2`；真实独立覆盖仍 `failed`、`targets_independent_covered=0`。
- 不修改用户截图、导入回执、评测报告或授权文件。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest -q tests/test_objective_completion_audit.py
python -m ruff check scripts/audit_objective_completion.py tests/test_objective_completion_audit.py
python scripts/audit_objective_completion.py --root "D:/xiix" --out "D:/xiix/data/reports/objective_completion_audit/report.json" --run-tests
```

预期：回执哈希只由 `report_sha256` 绑定；真实导入通过；独立覆盖和真实模型阈值评测仍按原门槛失败。

外部成功判据：新增负例通过、完成审计聚焦套件退出 0、Ruff 退出 0、预览审计无 `artifact_lock_error`。  
外部失败判据：仍出现导入回执哈希冲突、真实导入被误判失败，或独立覆盖被放宽。

【步骤2：运行验证】

实测结果：

- 修复前负例退出 1，日志 `data/reports/objective_rounds/objective_009_report_hash_binding/pre_fix_pytest.log`。
- 修复后完成审计聚焦套件退出 0，日志 `focused_pytest.log`；Ruff 通过，日志 `ruff.log`。
- 预览完成审计：真实导入 `passed`，`real_receipts=2`、`real_user_screenshot_batches=2`；真实独立覆盖 `failed`，16 条有效真实记录、8 个唯一帧、3 个独立组、0/8 目标达标；真实模型评测不再报 `artifact_lock_error`，仍因覆盖与阈值未通过。
- 真实 mail 聚焦覆盖：6 个唯一帧但只有 1 个 pHash 独立组，不能算两个独立样本组。
- 最终全量回归由完成审计 `--run-tests` 在账本冻结后执行，结果以最终审计日志为准。

材料 SHA-256 见 `materials_hashes.json`，包括两个批次清单、两个导入回执、授权、评测和聚焦覆盖报告。代码快照：

- `scripts/audit_objective_completion.py`：`44c0c630dc2902129a20d1495aa4673bb2c2b258e351bea2d0b6800851876f67`。
- `tests/test_objective_completion_audit.py`：`f74c721940eca2c8a4700c575d57f778fc9207591a39b68fafe594c905e61bad`。

独立验证：冻结负例先失败后通过；完成审计从原始回执和评测报告重算导入与覆盖，不信任本轮自述。

【步骤3：结果自评】

评分：**9.0/10**，仅评价回执哈希绑定与当前状态断言修正。

- 功能跑通：9/10。负例、聚焦套件、Ruff 和预览审计均通过。
- 稳定性：9/10。未放宽独立覆盖或模型阈值；真实导入与覆盖结果分开。
- 可复用性：9.5/10。后续评测报告可安全同时引用回执和帧。
- 错误闭环：9/10。哈希冲突根因、负例、修正和预览结果均保留。

证据支持：导入回执哈希冲突已消除，2 个真实导入批次被审计接受。  
证据不支持：mail 达到两个独立组、真实模型阈值评测通过、真实任务闭环或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** 最终审计曾报 `证据哈希冲突：...mail_20261129_a/mail/import_report.json`；全量测试中当前导入状态断言失败。
2. **根因。** 每帧评测记录同时含 `report` 与帧 `sha256`，walker 把帧哈希当作回执哈希；当前状态测试仍假设导入为 0。
3. **修正。** `report/report_path` 只接受 `report_sha256`；新增帧/回执分离负例；当前状态断言改为 2 个真实导入通过、覆盖仍失败。
4. **二次运行。** 聚焦套件与 Ruff 退出 0；预览审计无哈希冲突，导入通过，覆盖仍 0/8。

未淘汰证据锁方案；冲突检查保留，只修正字段语义。

【本轮最终结果】

- 本轮功能：**通过**；真实导入回执哈希绑定错误已修复。
- 总目标：**未完成**；真实独立覆盖、真实模型评测和真实任务闭环仍未通过。
- 保留：专用回执哈希绑定、分离负例、当前导入状态断言、材料哈希和不可变快照。
- 下一最小动作：更新 handoff 的下一动作以反映“已有 2 个真实导入但 mail 只有 1 个独立组”，然后获取真正独立的第二组 mail 或其他目标样本；不得降低 pHash 阈值。
- 安全边界：本轮未发送新键鼠输入；历史授权仅用于已保存的有界采集，不自动延续。
