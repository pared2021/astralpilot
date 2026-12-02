# objective_033_login_corpus_import — 历史真实登录帧只读导入与独立语料补齐

【本轮任务】
假设：现有 12 张登录帧是真实游戏画面，只因缺少合规 corpus manifest 未被完成审计接受；最小功能是以只读方式复制并生成带来源、SHA-256、pHash、历史输入证据、隐私与上传限制的 `login` manifest。材料为 `objective_011_final_handoff/live_session` 的 `login_input_barrier.json`、12 张 PNG 与 `enter_game_report*.json`。成功判据是 12 帧逐字节一致、focused pytest/Ruff 通过、独立 Agent 批准、真实语料审计确认 login 达到至少两个独立组且缺失目标降为 `daily_training`/`sign_in`；失败判据是哈希/画面/路径/覆盖/负对照任一失败，或历史输入证据被隐藏。

【步骤1：编码实现】
- 技术选型：Python 标准库 + OpenCV + 项目既有 pHash/manifest 原子写入；不新增依赖，不连接游戏，不发送键鼠输入。
- 最小基线：直接字节复制 + SHA-256/PNG/16:9 校验 + 既有 `audit_real_corpus` 复算，不训练模型、不引入新识别算法。
- 完整可运行代码：`scripts/import_historical_real_frames.py`、`tests/test_import_historical_real_frames.py` 与更新后的 `tests/test_objective_completion_audit.py`；最终冻结快照见本轮 `snapshot_manifest.json`，SHA-256 为 `a4c2daafc220fbbcabbc236ae6a8039b952b137aa238f5cb40e0ed9fd4992fa9`。
- 关键实现：拒绝路径穿越/输出覆盖/来源目录写入；校验真实窗口标题、游戏版本、login 场景；扫描历史 `enter_game_report*.json` 并验证 6 帧已记录哈希；其余 6 帧明确标记为仅当前重算哈希；记录 `captured_at_basis=source_file_mtime_utc`，未记录的 Windows/DPI/HDR/窗口模式保持 unknown；`upload_allowed=false`。
- 依赖及安装命令：不新增依赖；既有环境执行 `pip install -e .`。
- 复现命令：
```bash
pip install -e .
PYTHONIOENCODING=utf-8 python -m pytest -p no:cacheprovider tests/test_import_historical_real_frames.py -q
PYTHONIOENCODING=utf-8 python -m ruff check --no-cache scripts/import_historical_real_frames.py tests/test_import_historical_real_frames.py
PYTHONIOENCODING=utf-8 python scripts/import_historical_real_frames.py --source-report "D:/xiix/data/reports/objective_rounds/objective_011_final_handoff/live_session/login_input_barrier.json" --source-dir "D:/xiix/data/reports/objective_rounds/objective_011_final_handoff/live_session" --out-dir "D:/xiix/data/real_frames/login_live_20261129" --out-report "D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/import_report.json" --label login --session-label login_live_20261129 --expected-window-title "崩坏：星穹铁道" --expected-game-version "CNPRODWin4.7.0"
```
- 预期：导入 12 帧，6 帧带历史来源哈希；manifest 生成；审计 `targets_independent_covered` 从 5 增至 6。
- 外部成功判据：独立 Agent 抽查真实登录画面、重算全部哈希、重跑测试/Ruff/语料审计，并在临时目录完成帧篡改与路径/哈希负对照，结论 `approved=true`。
- 外部失败判据：任何篡改被接受、合法帧被误拒、来源/复制哈希不一致、login 未形成至少两个独立组，或独立复审剩余 finding。

【步骤2：运行验证】
- 实测/observed：focused pytest 日志 `pytest.log` 为 `6 passed`，退出码 0；Ruff 日志 `ruff.log` 为 `All checks passed!`，退出码 0。
- 实测/observed：真实导入日志 `import.log` 与 `import_report.json` 记录 `frames_imported=12`、`frames_with_recorded_source_hash=6`，wall `495.319 ms`；manifest SHA-256 为 `9285a8eaf8001fc14e508c61a031349aeb35dabde11e2b76039200a2613a9d02`。
- observed/derived：`corpus_audit.json` 记录 manifests `64→65`、records `4279→4291`、valid real records `33→45`、unique frames `25→37`、independent groups `16→19`、targets `5/8→6/8`；缺失目标由 `login/daily_training/sign_in` 降为 `daily_training/sign_in`。该审计退出码 1 是总语料门禁仍失败，不是导入器失败。
- 独立验证/observed：首轮独立 Agent 确认正式 12 帧逐字节/SHA-256/pHash/尺寸/时间元数据全部通过，login 为 3 个独立组；但发现阻断项 F-01（`out_report` 与复制帧碰撞会覆盖 PNG），结论 `approved=false`（证据：`objective_033_login_corpus_import/independent_review.json`，原样保留）。
- 独立验证/observed（objective_034 补做）：F-01 修复后的独立复审由未参与实现的独立 Agent 在临时目录重做，结论 `approved=true`（证据：`objective_034_independent_reverify/independent_review_fix.json`）。NC-01 精确碰撞、NC-06 Windows 大小写变体、PROBE-08 `nested/../` 归一化碰撞均抛 `ValueError: 导入报告路径不能覆盖 corpus 帧` 且 corpus 未创建、帧字节未变；6 项必修负对照 6/6 被拒绝；独立重算 30 项哈希全部一致；focused pytest 7 passed、Ruff 通过。未拒绝项 PROBE-07（无历史 SHA-256 记录的帧被替换后仍被接受）已在复审中披露为非阻断限制。
- SHA-256（修复前原始快照 `snapshot_final`）：`scripts/import_historical_real_frames.py` 为 `773e6bf673fbb9a8ae6cf6134e79063e1488024fb52fbd2d53228648684fb61c`；`tests/test_import_historical_real_frames.py` 为 `ea486df9f96091ed6774f39a78bff1f02718b0f1241f6baf933fa1f98c59fdf9`；`tests/test_objective_completion_audit.py` 为 `9611236184554dd78f04cb441b2c5140ed099987dca1f306c2d45e44c12cef1c`；来源报告 `login_input_barrier.json` 为 `e565778b7c00136b7287f3f8ae4059eabe93da1a2c351eba8ba092c57f80dd3c`。
- SHA-256（F-01 修复后当前实际文件，objective_034 复核）：`scripts/import_historical_real_frames.py` 为 `bb80212a7c968f145206aefe8696238cac05e2e144e32cd526795ccb5018b9bd`（12553 B）；`tests/test_import_historical_real_frames.py` 为 `275680cd67ad7380bb43a58f718f0da3dcc49a0be248cd63cba8caa2f6ca20a9`（6027 B）；`tests/test_objective_completion_audit.py` 仍为 `9611236184554dd78f04cb441b2c5140ed099987dca1f306c2d45e44c12cef1c`（未变）。
- 记录修正说明：本节原始版本把修复前 `snapshot_final` 的两个哈希当作修复后哈希登记（`773e6bf6…`、`ea486df9…`），与修复后实际文件不符；该错误由 objective_034 交接审计发现，现按实测哈希更正并同时保留两个版本。原始文本备份：`round_summary_login_corpus_import.pre_034.md`，SHA-256 为 `ea8bd9c2c1118d75142540243477d7f824de8916ae80ce46e1ecd5d9c1c585f9`。
- 输入/输出：输入为历史来源报告、12 张 PNG、6 份含哈希的 enter 报告；输出为 `data/real_frames/login_live_20261129/`、导入报告、测试/Ruff/语料审计日志与独立复审产物。
- 资源消耗：导入 wall 495.319 ms；语料审计 wall 1597.995 ms；focused pytest 与独立复审的峰值内存/CPU 未采集，标记 unverified。首次全量回归退出码 1、1 failed（旧覆盖数断言）；修正后 focused 审计测试 `1 passed`，最终全量回归结果发布前更新。
- 安全：本轮 `game_window_connected=false`、`input_controller_created=false`、`keyboard_mouse_input_sent=false`、`model_trained=false`。历史来源报告确实记录过 synthetic input 尝试并已在 manifest 的 `historical_input_evidence` 中披露；本轮只复用画面，不把该历史行为当作执行能力证据。

【步骤3：结果自评】
- 功能跑通：12 帧已导入，login 独立覆盖经真实审计确认。
- 稳定性：路径穿越、输出覆盖、来源目录写入、冲突哈希、非 PNG/非 16:9 均有自动化负对照；F-01 修复后由 objective_034 独立复审在临时目录重做，6 项必修负对照全部被拒绝，含大小写变体与 `nested/../` 归一化变体。
- 可复用性：导入器适用于带真实窗口来源报告的历史帧，但当前只对 login 场景做严格校验。
- 错误闭环：首次实现即通过 focused pytest/Ruff；语料总门禁仍因缺 `daily_training` 第二独立组与 `sign_in` 真实画面而失败，根因是外部材料缺失，不是代码错误。
- 评分：8.5/10。登录语料补齐有可复现证据；真实模型评测、四任务闭环与 GitHub 同步未在本轮验证，不评更高。
- asserted/unverified：其余 6 帧没有历史报告内哈希，只有当前重算值；历史 Windows/DPI/HDR/窗口模式未记录；本轮证据不支持模型识别能力、真实任务执行或总目标完成。

【步骤4：修正迭代】
- 首次全量回归未通过：`tests/test_objective_completion_audit.py::test_current_real_corpus_and_imports_are_recomputed` 仍硬编码 `targets_independent_covered == 5`，与登录语料补齐后的真实审计 6 不一致；根因是测试期望未随真实材料更新，不是导入器错误。
- 修正：将该断言更新为 6，并精确断言缺失目标集合为 `{daily_training, sign_in}`；原始失败日志 `full_regression_initial.log` 保留，修正后全量回归曾通过，但该通过不覆盖随后发现的 F-01。
- 独立复审 F-01：`out_report=corpus/frame_00.png` 未被拒绝，导入器返回 `imported` 后 JSON 覆盖 PNG，manifest 哈希随之失配；根因是输出报告只检查 manifest/已存在/来源目录，未检查与帧目标碰撞。修复为写入前对全部 `output_root/frame_name` 做解析路径相等拒绝，并新增 `test_rejects_report_frame_path_collision`；importer 测试 `7 passed`、Ruff 通过，独立复审与最终全量回归结果发布前更新。
- 保留的失败证据：首轮 `independent_review.json`（`approved=false`）、`independent_negative_controls.json`（F-01 passed=false）、`full_regression_initial.log` 与 `corpus_audit.log/json` 均原样保留；不得改写为 passed。
- 路径淘汰：不淘汰只读导入方案；缺失的 `daily_training` 第二独立组与 `sign_in` 不能由现有材料补齐，下一轮改为等待用户提供真实截图或明确授权用户手动操作后的采集材料。

【本轮最终结果】
- 本轮功能：已实现并运行；独立验收结果发布前更新。
- 总目标：not_complete；不得据本轮宣称真实模型评测、四类任务闭环或 GitHub 同步完成。
- 保留/回退：保留来源帧、来源报告、导入帧、manifest、全部日志与负对照；无失败证据删除。
- 下一轮最小目标：获取 `daily_training` 第二个独立组与 `sign_in` 真实截图；若用户暂不提供，则保持 blocked，不用 synthetic/fixture 冒充。
- 距离总目标仍缺：`daily_training`/`sign_in` 真实独立语料、通过门禁的真实模型评测、四类真实任务结果或明确权限阻塞、授权 GitHub 仓库配置与同步，以及既有早期轮次哈希缺口。
- GitHub 同步状态：`not_configured`；`gh` 已登录 `pared2021`，但 `D:/xiix` 不是 Git 仓库且无 remote；未创建仓库、未 commit、未 push，commit SHA 为空。
