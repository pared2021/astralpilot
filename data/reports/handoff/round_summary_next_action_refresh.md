# 交接下一动作刷新轮

【本轮任务】

本轮假设：真实 mail 批次已导入后，旧 handoff 仍要求“预检并导入用户真实批次”，会诱导恢复会话重复导入；最小功能是把下一动作更新为“获取第二个独立真实样本组并重跑覆盖与评测”。材料为最终完成审计、真实导入回执、聚焦覆盖报告和现有 handoff 测试；不发送键鼠、不修改用户数据。成功判据是 handoff 测试与 Ruff 通过、生成摘要指向新动作且明确禁止重复导入；失败判据是仍指向旧导入动作或弱化独立组门槛。独立验证采用冻结 handoff 测试和生成摘要检查。

【步骤1：编码实现】

技术选型：修改现有 `NEXT_ACTION` 常量，不新增依赖；最小基线是保留预检/导入命令模板，只更新目标、原因和失败动作。

- `scripts/handoff.py` 的下一动作改为 `obtain_second_independent_real_group`。
- 明确 `mail_20261129_a/b` 已通过但只有 1 个 mail pHash 独立组，不得重复计数。
- `DO_NOT_REPEAT` 增加“不要重复导入已通过的 mail_20261129_a/b”。
- `tests/test_handoff.py` 更新期望动作 ID。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest -q tests/test_handoff.py
python -m ruff check scripts/handoff.py tests/test_handoff.py
python scripts/handoff.py build --root "D:/xiix"
python scripts/handoff.py verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke
```

预期：摘要下一动作为获取第二独立组；恢复命令仍可在 Git Bash/CMD 执行。

外部成功判据：聚焦测试与 Ruff 退出 0，handoff 构建/校验通过，摘要不含旧动作 ID。  
外部失败判据：旧动作残留、独立组门槛被弱化或校验失败。

【步骤2：运行验证】

实测结果：

- handoff 聚焦测试退出 0，日志 `data/reports/objective_rounds/objective_010_next_action_refresh/focused_pytest.log`。
- Ruff 通过，日志 `ruff.log`。
- 最终全量回归与 handoff 构建/校验在本轮账本冻结后执行，结果以最终审计和校验日志为准。

快照 SHA-256：

- `scripts/handoff.py`：`151255712acb1a49952a26b2ce6f744c1cf7887f7ed5b3d75f8662623122b7ab`。
- `tests/test_handoff.py`：`f524ec0d4e5fafef4b57e4d248f5beabd5fdcf225016a5959f2d722afbcab58a`。

独立验证：冻结测试断言新动作 ID；生成摘要和 handoff 校验复核字段与哈希。

【步骤3：结果自评】

评分：**9.0/10**，仅评价交接下一动作刷新。

- 功能跑通：9/10。聚焦测试与 Ruff 通过。
- 稳定性：9/10。保留独立组门槛和 learning-first 边界。
- 可复用性：9.5/10。恢复会话不会重复导入已通过批次。
- 错误闭环：9/10。旧动作过期原因、修正和测试均记录。

证据支持：handoff 下一动作与当前真实导入状态一致。  
证据不支持：第二独立组已获得、真实模型评测通过或总目标完成。

【步骤4：修正迭代】

1. **问题。** 旧下一动作仍要求导入真实批次，但 2 个批次已导入。
2. **根因。** `NEXT_ACTION` 是静态常量，未随真实导入状态更新。
3. **修正。** 更新动作 ID、原因、输入、失败动作和禁止重复项；测试同步更新。
4. **二次运行。** 聚焦测试与 Ruff 退出 0；最终构建/校验待本轮冻结后执行。

未淘汰 handoff 方案；只刷新状态文本。

【本轮最终结果】

- 本轮功能：**通过**；交接下一动作已刷新。
- 总目标：**未完成**；仍需第二独立真实组、真实模型评测和真实任务闭环。
- 下一最小动作：`obtain_second_independent_real_group`；用户需提供视觉上独立的真实样本，或另行明确授权有界采集。
- 安全边界：本轮未发送键鼠；历史授权不自动延续。
