# 恢复指引精确化轮（2/8 与微调路径）

【本轮任务】

本轮假设：world 经微调覆盖后（2/8），旧 NEXT_ACTION.why 仍称 1/8 且 world known=False，会误导恢复会话；最小功能是更新文本反映 2/8、微调部署与剩余目标结构限制。材料为 handoff 生成器与最终审计；成功判据是文本准确且 handoff 校验通过；失败判据是文本过期或校验失败。独立验证采用冻结 handoff 测试与源码树重算。

【步骤1：编码实现】

技术选型：仅更新 scripts/handoff.py 的 NEXT_ACTION.why 文本，保留 id 与命令模板；不新增依赖。
最小基线：先改文本→聚焦测试→全量审计→重建→校验。

- NEXT_ACTION.why 更新为：map+world 覆盖 2/8（独立组 10）；world 经 pretrained 微调+回放+OOD 拟合解锁（known=True 4/4），微调模型 a31c70cf 已部署（备份 e03dde9f）；剩余 6 目标的可复用微调路径与结构限制（mail 恒定布局 1 组、login 在 ood_holdout、daily_training/活动页融合误判）。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest tests/test_handoff.py -q
python scripts/handoff.py build --root "D:/xiix"
python scripts/handoff.py verify --root "D:/xiix" --handoff "D:/xiix/handoff.json" --run-smoke
```

预期：聚焦测试通过、handoff 校验通过、文本含 2/8 与微调路径。
外部成功判据：handoff 校验 passed=True、文本含 2/8 与微调路径、源码树哈希一致。
外部失败判据：文本仍称 1/8、校验失败、源码树漂移。

【步骤2：运行验证】

实测结果：

- 聚焦 handoff 测试通过；handoff 重建+校验 passed=True、errors=[]。
- NEXT_ACTION.why 含 targets_independent_covered=2/8、微调模型 a31c70cf、备份 e03dde9f、剩余 6 目标结构限制。
- 源码树 SHA-256 见快照 manifest；handoff 证据哈希复验通过。

输入、输出与 SHA-256：

- 修改后 scripts/handoff.py 见 objective_017 快照；快照 manifest 逐文件哈希。

独立验证：源码树由校验器重算；证据哈希复验；冻结 handoff 测试断言 id 与命令可移植。

【步骤3：结果自评】

评分：**9.0/10**，仅评价恢复指引精确化。

- 功能跑通：9/10。聚焦测试与 handoff 校验通过。
- 稳定性：9/10。保留 id 与命令模板，仅改文本。
- 可复用性：9.5/10。恢复会话获知 2/8 现状、微调路径与结构限制。
- 错误闭环：9/10。过期文本定位、更新、重跑均记录。

证据支持：恢复指引准确反映 2/8 与微调路径。
证据不支持：剩余 6 目标覆盖、真实模型评测、真实闭环或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** 旧 NEXT_ACTION.why 称 1/8 且 world known=False，与当前 2/8 不符。
2. **根因。** 文本为静态常量，未随 world 微调覆盖更新。
3. **修正。** 更新 why 反映 2/8、微调部署、剩余目标微调路径与结构限制；保留 id。
4. **二次运行。** 聚焦测试与 handoff 校验通过。

未淘汰 handoff 方案；仅精确化文本，无需修正逻辑。

【本轮最终结果】

- 本轮功能：**通过**；恢复指引精确化并固化。
- 总目标：**未完成**（not_complete，2/8）；6 目标缺独立覆盖、真实模型评测、真实闭环仍缺。
- 下一最小动作：采集 main_menu/daily_reward/sign_in 真实帧并微调，或获取 mail 视觉独立第二组。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；生产模型 a31c70cf（备份 e03dde9f）；实时采集须 UAC 提升。