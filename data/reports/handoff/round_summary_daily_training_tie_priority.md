# objective_024_daily_training_tie_priority — 消除每日实训并列顺序依赖

【本轮任务】
假设：`guide_page` 与 `daily_training` 在“星际和平指南+每日实训+活跃度/领取奖励/前往”三词同分时，识别结果不应依赖 YAML 节点顺序。最小功能是为 ScreenNode 增加数据驱动 `tie_priority`，让融合主排序与诊断候选排序使用同一确定性规则；材料为第 23 轮独立复核、修改前快照、现有正负对照与冻结 17 张真实帧。成功判据是节点顺序互换后仍为 `daily_training`、三种完整态变体通过、真实融合不退化且全量回归通过；失败判据是顺序仍影响结果、非并列场景改变或负对照被削弱；独立验证由未参与实现的 Agent 复跑测试并复评真实帧。

【步骤1：编码实现】
- 技术选型：在现有 ScreenGraph YAML 契约中增加整数优先级，只在总分并列时生效；不新增依赖。
- 最小基线：保留原有 OCR semantic groups、hard veto 与 0.45 拒识阈值，仅把隐式稳定排序改为显式 `(-total, -tie_priority)`；同分且同优先级时仍保留原插入顺序。
- 根因：`StateEstimator` 原排序键只有 `-total`，Python 稳定排序在同分时保留 YAML/字典插入顺序；独立复核测得两组均为 0.85，`daily_training` 靠节点顺序胜出。
- 修改：`astralpilot/cognition/screens.py` 新增并解析、序列化 `tie_priority`；`astralpilot/cognition/state.py` 主排序与 `top_candidates` 使用同一优先级；`assets/screens/screens.yaml` 为 `daily_training` 设置 `tie_priority: 10`；`tests/test_daily_training_semantic_fusion.py` 增加顺序交换、三态变体与 round-trip 断言。
- 完整代码产物：修改前文件在 `data/reports/objective_rounds/objective_024_daily_training_tie_priority/pre_change/`；最终完整文件将冻结到同轮 `snapshot_final/`，SHA-256 见最终 manifest。
- 依赖及安装命令：不新增依赖；环境校验使用 `pip install -e .`。
- 复现命令：
```
pip install -e .
python -m pytest tests/test_daily_training_semantic_fusion.py tests/test_guide_page_capture.py tests/test_ocr_semantic_fusion.py -q -o addopts=''
python -m pytest tests/test_core.py tests/test_regression_script.py -q -o addopts=''
python -m ruff check astralpilot/cognition/screens.py astralpilot/cognition/state.py tests/test_daily_training_semantic_fusion.py
python scripts/evaluate_real_samples.py --manifest "D:/xiix/data/real_frames/map_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/world_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/main_menu_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/mail_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/daily_training_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/daily_reward_live_20261130/manifest.json" --out "D:/xiix/data/reports/objective_rounds/objective_024_daily_training_tie_priority/independent_real_eval.json" --min-known-rate 0.8
```
- 预期：两种节点顺序均返回 `daily_training`，候选顺序稳定；默认优先级 0 保持非并列旧行为；17 帧融合 known-match 保持 ≥0.8。
- 外部成功判据：顺序交换负对照通过、40 项聚焦测试通过、真实 17 帧融合 ≥0.8、全量 pytest exit 0、独立 Agent 无高风险发现。
- 外部失败判据：任一顺序返回 `guide_page`、非并列场景回归、真实融合 <0.8、全量测试失败或独立复核发现新根因。

【步骤2：运行验证】
- 实测：聚焦测试 `40 passed in 3.83s`；核心图/回归 `102 passed in 3.66s`；首次其余界面族回归 `1 failed, 57 passed`；修正稳定排序后，语义/核心联合回归 `200 passed in 9.42s`；Ruff `All checks passed!`。
- 对照：修改前快照保留；第 23 轮旧实现靠节点顺序，独立 Agent 测得三词同分 0.85/0.85。首次联合回归失败日志 `other_semantic_regression.log` 保留，修复后日志为 `regression_after_stable_sort_fix.log`。
- 原始日志：`data/reports/objective_rounds/objective_024_daily_training_tie_priority/focused_tests_counted.log`、`core_regression.log`、`other_semantic_regression.log`、`regression_after_stable_sort_fix.log`、`ruff_after_stable_sort_fix.log` 及对应 exit code 文件。首次失败日志原始 GBK 字节保留，UTF-8 审计副本为 `other_semantic_regression_utf8.log`。
- SHA-256：当前 `screens.py=936949ec3eab0d1bfa446ad9d1342b093fe7f584ff441c2c616d903cf858b7c9`，`state.py=09aeb6046be31b229795b74dabed8467a5cf41e3225ac933cef9b2a545dde304`，`screens.yaml=ebc7edf283ab6e9ae2d6a8ac30c9ad83814e8bf8109febbada41fc3f85c77929`，测试 `86ec8af499ecff6de5433df99a2381f79aade9a6ebe45756a94f3e066544807e`；最终以 snapshot manifest 为准。
- 独立验证：独立 Agent 复跑相关回归并生成 `independent_real_eval.json`；17 帧 0 errors，fusion 15/17=88.235%，daily_training 3/3，NN 6/17=35.294%，gate passed。SHA-256=`055ab1d3a85078df1d96cebe5a45de08fc80edcfed07e928ba01d9b02e7c2231`。代码复核确认默认优先级 0 保持旧序、6 个非并列场景新旧一致、YAML round-trip 保留 10、负对照未削弱，无阻断发现。最终全量回归结果写入 `data/reports/objective_completion_audit/pytest.log`。

【步骤3：结果自评】
- 功能跑通：显式并列优先级、三态变体、顺序交换与 round-trip 均已由本地测试覆盖。
- 稳定性：聚焦 40 项与核心 102 项通过；默认优先级 0 保持旧排序语义。
- 可复用性：优先级是 ScreenNode 通用字段，可复用于其他同分界面族，不含 `daily_training` 硬编码分支。
- 错误闭环：独立复核发现顺序依赖→定位稳定排序根因→数据字段修复→负对照复验。
- 评分：9/10（功能与独立真实帧复评已通过；全量回归结果以本次 completion audit 为准）。
- 证据支持：并列结果不再依赖节点顺序、三态 OCR 变体与序列化 round-trip。证据不支持：真实 guide_page 帧验证、NN 35.3% 改善、8/8 语料或真实任务闭环。

【步骤4：修正迭代】
- 未通过判据：第 23 轮独立复核指出三词同分时 `daily_training` 依靠 YAML 节点顺序胜出，真实 `guide_page` 帧仍缺。
- 根因：融合排序只使用总分，稳定排序在同分时保留插入顺序；`top_candidates` 也未显式体现优先级。
- 修改位置：`astralpilot/cognition/screens.py`、`astralpilot/cognition/state.py`、`assets/screens/screens.yaml`、`tests/test_daily_training_semantic_fusion.py`。
- 二次失败：其余界面族回归出现 `test_top_candidates_include_veto_evidence` KeyError；首次实现加入的 `screen_id` 第三键重排多个 0 分 veto 候选，使 `main_menu` 掉出诊断前 8 名。
- 二次根因：全局确定性 tie-break 改变了默认优先级界面的历史稳定排序，超出本轮最小范围。
- 二次修正：移除 `screen_id` 第三键，只按 `(-total, -tie_priority)` 排序；Python 稳定排序在同分同优先级时保留原插入顺序。
- 三次验证：语义/核心联合回归 `200 passed in 9.42s`，Ruff 通过；失败日志 `other_semantic_regression.log` 与修复日志 `regression_after_stable_sort_fix.log` 均保留。独立真实帧复评 17 帧 0 errors、fusion 15/17、daily_training 3/3、NN 6/17、gate passed。
- 四次修正：轮次审计首次拒绝失败日志，原因是终端捕获含 GBK 中文字节；保留原始日志并生成 `other_semantic_regression_utf8.log`，账本改绑 UTF-8 副本。重跑后轮次审计 20 passed/4 historical partial/0 failed，审计器测试 29 passed。
- 路径决策：保留数据驱动 tie-break；不采用按 YAML 重排、写死界面 ID 或全局字母序的替代方案。最终全量回归由本次 completion audit 执行。

【本轮最终结果】
- 本轮功能：本地实现、独立代码复核与真实帧复评已通过；最终全量回归由本次 completion audit 执行并以其报告为准。
- 总目标：not_complete；真实语料仍 5/8，NN 真实评测仍 35.3%，真实任务闭环缺权限/材料。
- 保留/回退：保留第 23 轮 veto 修复与本轮显式优先级；若独立复评发现回归，回退到 `pre_change` 快照。
- 下一轮最小目标：使用当前生产模型未见的真实 map 帧做盲测，验证 pretrained 微调+合成回放+OOD 绑定能否修复 map NN 0/4 且不遗忘 world/main_menu。
- 恢复：/goal resume 后先读取本报告与最终 completion audit，再执行下一轮预声明的 train/holdout 划分。
