# 实时输入解锁与 map 独立样本采集轮

【本轮任务】

本轮假设：用户授权电脑控制后，输入被阻的根因是进程完整性而非反作弊绝对屏蔽；提升权限后项目可自主导航并只读采集真实独立样本，推进 real_independent_corpus。材料为磁盘同类项目源码（StarRailAssistant SRACore）、游戏窗口、感知模型与语料审计；成功判据是提升后输入语义生效、采集到 known=True 且 pHash 独立的真实目标帧并准入、覆盖审计量化提升、全量回归通过；失败判据是输入仍无效、降低准入门槛或伪造覆盖。独立验证采用同类项目方法对照、感知门、pHash 独立组、视检与完成审计重算。

【步骤1：编码实现】

技术选型：复用同类项目 pyautogui/SendInput 扫描码方法 + 项目 capture_real_target 感知准入 + audit_real_coverage 独立组审计；不新增依赖。
最小基线：先验证提升后单键（F）语义生效，再闭环采集 map 独立组，不直接堆全流程。

- 落地 peer 的 SendInput 结构（union 含 mouse+key，sizeof=40），修正先前 sizeof=32 导致 error 87 的结构 bug。
- 诊断根因：本进程中等完整性（IsUserAnAdmin=0），星铁 HoYoKProtect 反作弊过滤非提升进程注入输入；以 UAC 提升（Start-Process -Verb RunAs）后输入生效（F 打开差分宇宙实测）。
- 闭环采集脚本：感知导航到大世界→按 M 开地图→切换楼层只读截帧→感知门（known=True/conf≥0.45）+pHash 独立组筛选。
- 准入 4 个独立 map 帧到 data/real_frames/map_live_20261130/manifest.json（source_kind=window_capture，sha256，16:9，视检确认）。
- 更新 tests/test_objective_completion_audit.py 当前状态断言 targets_independent_covered 0→1（门槛仍 8/8，未弱化）。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest tests/test_objective_completion_audit.py::test_current_real_corpus_and_imports_are_recomputed -q
python scripts/audit_objective_completion.py --root "D:/xiix" --out "D:/xiix/data/reports/objective_completion_audit/report.json" --run-tests
```

预期：提升后输入语义生效；map 帧 known=True/0.892 且独立；覆盖 0/8→1/8；全量回归通过。
外部成功判据：F 键打开差分宇宙（语义后置条件）；map 独立组准入；targets_independent_covered≥1；1565 passed。
外部失败判据：输入仍被忽略、known=False 帧被准入、pHash 阈值被降低、覆盖伪造。

【步骤2：运行验证】

实测结果：

- 输入根因：中等完整性 SendInput 被接受（ret 1）但游戏忽略；UAC 提升后 is_admin=1，F 扫描码打开「差分宇宙·乐园漫记」（frame_34 视检确认），输入语义生效。
- map 采集：8 帧 screen=map、known=True、conf 0.892；与已有 map 组 pHash dist 24–30；筛出 4 个独立新组（mapscan_00/01/02/03）。
- 视检 mapscan_00：真实匹诺康尼导航地图（晖长石号船图、2/1/-1 层、区域列表、缩放条），map 标签正确。
- 准入后语料审计：valid_real_records 16→20，real_unique_frames 8→12，real_independent_groups 3→7，targets_independent_covered 0→1（map 覆盖），证据 corpus_after_map_admission.json。
- 当前状态测试因准入过期失败（断言 0/8）→更新为 1/8 并加 map 不在缺失列表断言；聚焦测试退出 0，Ruff 通过。
- 全量完成审计：1565 passed、7 skipped、221.06s；not_complete（13 passed/1 partial/2 failed/1 blocked）；报告 SHA-256 `57293e18a07ea914a2235fc122902eead5222fd849eb0bcab175025b2a5f484a`；源码树 `ed109f0cfbe4d86761cd2f4ce91edeced60e5aba84094a0377fa367278ec314c`。

输入、输出与 SHA-256：

- 修改后 tests/test_objective_completion_audit.py 见快照；map manifest 与 4 帧 sha256 见 elevated_smart_map.json。
- 环境：Windows 11 26340、Python 3.12.10、RTX 3060 Ti；提升进程 is_admin=1。

独立验证：同类项目方法对照（pyautogui/SendInput 扫描码）；感知门 known=True/conf≥0.45；pHash 独立组>5；人工视检地图画面；完成审计从原始 manifest 重算覆盖。

【步骤3：结果自评】

评分：**8.5/10**，仅评价实时输入解锁与 map 独立采集。

- 功能跑通：9/10。提升后输入生效，map 独立组准入，覆盖 0→1/8。
- 稳定性：8/10。闭环感知导航避免菜单态混乱；准入门槛未弱化。
- 可复用性：8.5/10。提升+闭环采集方法可复用于其他目标。
- 错误闭环：8.5/10。结构 bug（error 87）、完整性根因、测试过期均定位修复并重跑。

证据支持：输入屏障根因（完整性）与提升解法；map 真实独立覆盖 1/8；全量回归通过。
证据不支持：其余 7 目标覆盖、真实模型阈值评测、真实任务闭环或总目标完成。world 大厅帧模型 known=False（泛化缺口），mail 布局恒定单组。

【步骤4：修正迭代】

1. **失败现象。** 中等完整性 SendInput 被游戏忽略；先前 INPUT 结构 sizeof=32 报 error 87。
2. **根因。** 结构 union 缺 mouse 成员致尺寸错误；星铁反作弊过滤非提升进程注入输入。
3. **修正。** 补全 union（sizeof=40）；UAC 提升运行输入脚本；闭环感知导航。
4. **二次运行。** F 打开差分宇宙；map 8 帧 known=True/0.892，4 独立组准入；覆盖 1/8；全量 1565 passed。
5. **测试过期。** 准入改变当前状态致断言失败→更新断言到实测 1/8（门槛不变）。

未淘汰输入方案；保留全部失败帧与诊断证据，不删除。

【本轮最终结果】

- 本轮功能：**通过**；实时输入解锁，map 真实独立覆盖达成 1/8。
- 总目标：**未完成**（not_complete）；仍缺 7 目标独立覆盖、真实模型评测、真实任务闭环。
- 下一最小动作：继续采集其他可识别目标的独立组（world 需模型泛化或他处场景；mail 需不同布局），或经用户确认导入更多真实批次。
- 安全边界：提升经用户 UAC 批准；只读采集为主，导航输入有界；未绕过反作弊（标准 SendInput+提升，同类项目方法）；未领取/删除邮件等不可逆操作。