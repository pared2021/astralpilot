# 版本演进研究与交接独立验证报告

- 验证时间：2026-11-28 UTC
- 项目根：`D:\xiix`
- 验证者：两个未参与本轮实现的独立 Agent
- 安全边界：只读复核；未修改源码、未连接游戏、未创建输入控制器、未发送键鼠。

## 独立命令与结果

1. `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`
   - 两次均退出码 0，`status=passed`，`errors=[]`。
   - 23 个必需字段、78 个证据文件、源码树重算通过。
   - 只读 CLI 冒烟退出码 0。
2. `python -m pytest tests/test_handoff.py tests/test_research_peer_evolution.py -q`
   - 两次均退出码 0，21 项通过。
   - 后续只读隔离修复又新增 2 项测试；实现者聚焦回归共 41 项通过，生产研究审计前后哈希一致。
3. 最终全量回归：`1390 passed, 3 skipped, 1 warning in 173.93s`，pytest 退出码 0。
3. 独立读取 `handoff.json` 与 `research_audit.json`：
   - `research.findings_status=verified`
   - `next_minimal_action.id=import_user_attested_real_batch`
   - `final_audit.status=not_complete`，`exit_code=1`
   - 研究审计 `status=passed`，11/11，`confirmed=3`

## 研究证据复核

- 固定窗口 `2026-08-30T00:00:00Z` 至 `2026-11-28T23:59:59Z`，seed `20261128`。
- 三个活跃仓库 eligible commits 分别为 39/747/317，各确定性抽取 20 个。
- 3 条 confirmed 坑链与 3 个本地验证均能从 findings、raw 证据和审计报告对应。
- OneDragon 窗口内 eligible commits=0，30 个 release 均早于窗口，排除正确。
- `docs/RESEARCH.md` 第 9 节与 `docs/ITERATION_LOG.md` 末尾记录齐全。

## 发现与修正

- 首个 Agent 发现迭代日志仍记录预最终 `research_audit.json` 哈希前缀 `616807`；继续定位发现完成审计会写回生产研究报告，这是哈希反复变化的根因。
- 修正：`research_peer_evolution.audit_research(..., write_report=False)` 只读重算；完成审计比对冻结报告的 `status/checklist_sha256`；测试输出改到临时目录。
- 最终稳定值：`research_audit.json=f454d8205880f793bf1ba9df22243ab6ecdba70adabeb1f206e804b16fc1f2cf`，`pytest.log=6e61dada03f5ef6a7e317b68919e3002252aaf591845e83692e32d209e408727`。
- 修正后 handoff 已重建，最终版复验通过；未发现研究状态、下一步、安全边界或最终审计状态矛盾。

## 结论边界

本报告只证明研究证据结构、交接字段、哈希和聚焦回归的一致性。干净 Windows Runner 未运行；真实独立语料、用户确认真实导入、真实模型评测和四类真实任务闭环仍未验证，总目标不得标记 complete。
