# objective_020_handoff_consistency — 交接一致性修正（4/8 现状对齐）

【本轮任务】
唯一要验证的功能：handoff.json 的 next_minimal_action.why / inputs / do_not_repeat 与当前实测覆盖（4/8）一致。
不确定性：交接文本是否仍停留在 2/8 旧状态，导致恢复会话误判剩余目标与部署模型。

【步骤1：编码实现】
- 技术选型：复用 scripts/handoff.py 的 NEXT_ACTION/DO_NOT_REPEAT 常量与 build/verify 入口；不新增模块。
- 最小基线：仅修正三处与实测不符的事实文本（why 2/8→4/8、inputs 邮件独立→剩余 4 目标独立、do_not_repeat mail 1 组→已覆盖 4 目标）。
- 依赖：不新增依赖（标准库 + 已有 pytest）。
- 命令：
```
pip install -e .  # 已安装，不新增依赖
python -m pytest tests/test_handoff.py -q
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```
- 预期：test_handoff 全过；build 生成 handoff.json/HANDOFF.md；verify passed=true，smoke exit 0。
- 外部成功判据：verify.required_fields_checked=23、evidence_files_verified≥155、source_tree_recomputed=true、smoke.exit_code=0，且 next_minimal_action.why 含 "4/8" 与 "66ad47ee"。
- 外部失败判据：verify passed=false 或 why 仍含 "2/8"。

【步骤2：运行验证】
- 过程：编辑常量→test_handoff→snapshot→追加 objective_020 轮次→全量审计→build→verify。
- 实测：tests/test_handoff.py 23 passed（exit 0）；handoff verify passed=true，smoke（astralpilot.cli info）exit 0。
- 原始日志：data/reports/objective_completion_audit/pytest.log；data/reports/handoff/smoke.log；final_audit_cli.json。
- SHA-256：源码与测试快照哈希见 snapshot_manifest.json；handoff.json code_version 绑定源码树；report_sha256 见轮次账本。
- 独立验证：handoff verify 独立重算 23 必需字段、155 证据文件哈希与源码树（source_tree_recomputed=true），不依赖 build 自述。
- 真实结果：覆盖 4/8（map/world/main_menu/mail），部署模型 66ad47ee，完成审计 not_complete。
- 验证方式：机器校验 + 全量 pytest；独立验证与实测一致。

【步骤3：结果自评】
- 功能跑通：交接文本与实测一致，verify passed。
- 稳定性：常量修正不影响 build/verify 逻辑，test_handoff 23 passed。
- 可复用性：恢复会话读 why 即知 4/8 现状与剩余 4 目标结构性瓶颈。
- 错误闭环：发现 stale why→修正→重审计→重校验。
- 评分：8/10。
- 证据支持：4/8 覆盖、66ad47ee 部署、not_complete 有审计与哈希支持；剩余 4 目标解锁尚未实证。

【步骤4：修正迭代】
- 未通过判据：无（本轮修正本身即修复交接 stale 文本）。
- 根因：objective_016/018/019 推进覆盖后未同步 NEXT_ACTION.why。
- 修改位置：scripts/handoff.py NEXT_ACTION.why/inputs[1]、DO_NOT_REPEAT[5]。
- 复验：test_handoff 23 passed + handoff verify passed。

【本轮最终结果】
- 本轮功能通过：是（交接一致性修正）。
- 总目标：not_complete（4/8，缺 login/daily_training/daily_reward/sign_in 第二独立组 + 真实评测 + 真实闭环）。
- 下一步：用户提供剩余目标视觉独立第二组真实截图，按 preflight/import 准入后重跑覆盖与评测。
- 恢复：/goal resume，首动作＝next_minimal_action。