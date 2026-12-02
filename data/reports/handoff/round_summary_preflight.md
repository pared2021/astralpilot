# 真实截图批次结构化预检与交接报告

【本轮任务】

本轮假设：现有真实导入只校验标签、来源字符串和图片可解码，无法证明环境、版本、许可、独立标注和批次边界；最小功能是新增只读批次预检，并把预检哈希绑定到真实导入报告、JSONL 和完成审计。材料为现有导入器、审计器、测试与合成控制图片；未获得新真实游戏材料。成功判据是有效真实批次生成逐标签导入计划、缺失/篡改/fixture/mock/路径穿越/分歧/账号上传被拒绝、受影响测试与全量回归通过、总目标仍 not_complete；失败判据是旁路报告未被审计或 fixture 被计为真实。独立验证采用冻结正例、负对照和篡改测试。

【步骤1：编码实现】

技术选型：Python 标准库 + OpenCV + 现有 pHash/清单/导入器，不新增依赖。最小基线是保留现有单标签导入事务，只在真实入口前加结构化预检绑定。

- `scripts/preflight_user_screenshot_batch.py`：只读校验 batch/session、real 类型、游戏/Windows/DPI/HDR/窗口模式、来源、许可、上传策略、两名标注者、一致标签、相对路径、符号链接、SHA-256、图片解码和 pHash 分组，输出逐标签导入计划。
- `scripts/import_user_screenshots.py`：真实导入必须提供 `--preflight-report`；校验路径/标签/原始哈希，写入报告和 JSONL 的 batch/session/preflight 哈希；fixture 路径保持独立。
- `scripts/audit_objective_completion.py`：复验预检报告哈希、ready 状态、batch/session、逐帧标签和原始哈希；预检被篡改时真实导入计数归零。
- `assets/real_batch_manifest.example.json`：明确 `example_only=true` 的模板，不能直接导入。
- `tests/test_preflight_user_screenshot_batch.py` 与导入/数据集/评测/训练/完成审计测试共同覆盖正例和负对照。
- `scripts/handoff.py`：下一步改为 `preflight_and_import_user_real_batches`，绑定预检脚本、模板、测试和日志，禁止恢复后重复搭建已通过管线。

命令：

```bash
python scripts/preflight_user_screenshot_batch.py --manifest <batch_manifest.json> --out <preflight_report.json>
python scripts/import_user_screenshots.py --image <frame.png> --label <label> --provenance <user statement> --user-provided-real --preflight-report <preflight_report.json> --corpus-dir <corpus> --jsonl <labels.jsonl> --dataset-dir <dataset> --out-report <import_report.json>
python -m pytest tests/test_preflight_user_screenshot_batch.py tests/test_import_user_screenshots.py tests/test_build_user_screenshot_dataset.py tests/test_evaluate_user_screenshot_imports.py tests/test_preflight_user_screenshot_training.py tests/test_objective_completion_audit.py -q
python -m ruff check scripts/preflight_user_screenshot_batch.py scripts/import_user_screenshots.py scripts/audit_objective_completion.py tests/conftest.py tests/test_preflight_user_screenshot_batch.py tests/test_import_user_screenshots.py tests/test_build_user_screenshot_dataset.py tests/test_evaluate_user_screenshot_imports.py tests/test_preflight_user_screenshot_training.py tests/test_objective_completion_audit.py
python scripts/audit_objective_completion.py --root D:/xiix --run-tests --json
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

预期：有效真实批次 ready 并生成计划；example_only、fixture/mock、缺失环境、路径穿越、符号链接、坏图、哈希篡改、标注分歧、未解决分歧、重复 batch、账号信息上传和缺失/篡改预检均 fail-closed。

外部成功判据：用户确认的真实批次在控制材料等价路径上生成导入计划，缺报告、ready=false、路径/哈希/标签篡改和 fixture/mock 均被拒绝，受影响测试与全量回归通过。
外部失败判据：任何旁路报告未被审计、fixture 被计为真实、导入或完成审计接受篡改，或把控制材料测试写成真实游戏能力。

【步骤2：运行验证】

实测结果：

- 预检器单文件：15 项，14 passed、1 skipped（Windows 符号链接权限）。
- 受影响集成：60 项，59 passed、1 skipped；唯一 warning 为既有 ONNX Runtime CUDA provider 提示。
- 最终全量回归：`1407 passed, 4 skipped, 1 warning in 159.99s (0:02:39)`，pytest 退出码 0。
- 最终完成审计：17 项，`9 passed / 4 partial / 3 failed / 1 blocked / 0 unverified`；退出码 1，状态 `not_complete`。
- 正例：两名标注者一致的 real 批次生成 mail/sign_in 两个导入计划，pHash 分组可复核，未创建语料。
- 负对照：synthetic/fixture/mock、缺 DPI、路径穿越、SHA-256 不符、标注分歧、未解决分歧、账号上传、重复 batch、坏图、example_only 均被拒绝。
- 导入绑定：真实导入写出 preflight/batch/session 元数据；缺报告或 ready=false 在发布前拒绝；审计能复验并拒绝篡改。
- 原始日志：`data/reports/handoff/preflight_pytest.log`、`preflight_integration_pytest.log`、`preflight_integration_ruff.log`、`data/reports/objective_completion_audit/pytest.log`。
- 最终交接校验结果以 `data/reports/handoff/validation.json` 为准。
- 独立验证：冻结正例、负对照和 `ready_for_real_import=false` 语义篡改测试；真实用户批次与干净 Runner 仍未独立验证。

关键证据 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `data/reports/objective_completion_audit/report.json` | `c2783311c65982feb68f4673025e87e87a8dc709a1c51f6d454ff0957c68fddc` |
| `data/reports/objective_completion_audit/run.json` | `9fbc6eb7a6adf2263d18b6aa9a0c7badadea997c641a4e586807765deb8d6c5b` |
| `data/reports/objective_completion_audit/pytest.log` | `fc3e0317ab3f3459f18c8abe95c4d721787ba0f6d42a50fd0da1c39824654354` |
| `data/reports/iteration203_peer_evolution/research_audit.json` | `f454d8205880f793bf1ba9df22243ab6ecdba70adabeb1f206e804b16fc1f2cf` |

【步骤3：结果自评】

本轮评分：**8.8/10**，仅评价结构化预检与导入绑定。

- 功能跑通：9/10。正例、逐标签计划、导入绑定和审计复验均通过。
- 稳定性：8.8/10。60 项受影响测试覆盖主要负对照；符号链接测试因权限跳过，真实批次仍未提供。
- 可复用性：9/10。沿用现有导入事务、清单、pHash 和审计入口，无新依赖。
- 错误闭环：9/10。Ruff 未使用导入、测试模板缺清单、哈希负对照语义不足和 handoff 夹具缺文件均已定位、修复并重跑。

证据支持：控制材料下的结构化契约、路径/哈希/标注/许可门禁、导入与审计绑定。证据不支持：任何真实游戏批次已满足契约、真实覆盖增加、真实模型评测或真实任务闭环。

【步骤4：修正迭代（未跑通则必填）】

1. 初版预检与导入分离，存在“报告存在但未被审计引用”的旁路风险；改为真实导入强制预检并在 JSONL/报告/审计三处绑定。
2. Ruff 发现 `tests/conftest.py` 未使用的 `shutil` 导入；删除后复跑通过。
3. example_only 模板测试初稿缺少清单文件，会在到达 example_only 检查前抛 FileNotFoundError；改用项目真实清单模板后复跑通过。
4. 哈希篡改负对照初稿只增加空白，JSON 仍可解析且导入时会重算哈希；改为语义篡改 `ready_for_real_import=false`，确保 fail-closed。
5. 全量审计首次发现 8 个 handoff 测试失败：`FileNotFoundError: 必需证据不存在 ... preflight_user_screenshot_batch.py`。根因是临时隔离夹具未随必需证据清单更新；补齐脚本、模板和测试占位文件，并把下一步 ID 断言更新为 `preflight_and_import_user_real_batches`。8 项 handoff 测试和 Ruff 复跑通过，最终全量 1407 passed。

未淘汰结构化预检方案；未接入 GUI 批量选择，真实材料未到位前不宣称覆盖率提升。

【本轮最终结果】

- 本轮结构化预检与导入绑定：**通过**。
- 总目标：**未完成**；最终审计状态 `not_complete`，退出码 1，不得调用 complete。
- 工程已完成：只读预检、导入/JSONL/审计绑定、模板、负对照测试、全量回归和交接更新。
- 外部材料阻塞：`data/user_provided_real` 仍无用户真实批次；当前真实独立组、确认真实导入和真实模型评测不因本轮增加。
- 权限阻塞：learning-first 下真实键鼠未授权，真实任务闭环保持 blocked。
- 下一轮最小动作：`preflight_and_import_user_real_batches`。用户按模板提供两个独立 session 的真实截图批次及标注/许可确认，先预检，再按生成计划导入并重跑覆盖审计。
- 恢复方式：`/goal resume` 后先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，再执行 `next_minimal_action`；不得重做已完成预检管线或用 fixture/mock 填充真实覆盖。
