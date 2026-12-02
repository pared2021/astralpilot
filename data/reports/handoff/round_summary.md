# 本轮受控交接报告

## 【本轮任务】

本轮假设：现有完成审计把“基础 GitHub 调研”误当成“版本演进与坑—修复链已完成”，真实语料发现器会误读研究产物 manifest，且项目缺少可恢复的机器交接与校验入口。

本轮最小功能：修复审计正确性问题，生成并校验 `handoff.json` 与 `HANDOFF.md`，保留完整原始目标、现状账本、证据哈希、安全边界、下一步和恢复方式；不开发新业务功能。

原始材料：当前源码/测试/配置、44 个语料 manifest/86 条记录、第 203 轮已采集的 4 仓库 GitHub raw 证据、现有模型/数据集/GUI 报告。未采集或伪造新的真实游戏材料。

成功判据：完整 pytest 通过；最终审计诚实返回 `not_complete`；交接校验通过；只读 CLI 冒烟退出码为 0、OOD 工件可用、不误报游戏窗口、不写 SQLite；所有交付证据具有 SHA-256。

失败判据：测试失败、证据哈希不匹配、审计误报完成、冒烟仍出现 OOD/窗口/数据库写入问题、或把 mock/fixture 当作真实能力。

独立验证：冻结期望的回归/篡改测试，以及两个未参与实现的独立 Agent 复读交接、重跑校验并核对阻塞项；首轮发现的三项问题均已修复并由最终独立报告确认。

## 【步骤1：编码实现】

技术选型：Python 标准库完成 JSON、SHA-256、源码树绑定和 subprocess 校验；复用现有 pytest/ruff，不新增依赖。

最小基线：先修复审计误判，再实现一个交接生成/校验脚本，最后用现有 `python -m astralpilot.cli info` 作为只读冒烟。

主要交付：

- `scripts/audit_objective_completion.py:166`：新增 `peer_evolution_pitfalls` 独立检查，避免基础调研掩盖演进证据缺失。
- `scripts/audit_objective_completion.py:459`：仅跳过明确的 `artifacts` 研究 manifest；损坏的语料 manifest 仍纳入并 fail-closed。
- `scripts/audit_objective_completion.py:946`：全量 pytest 后刷新研究审计检查，避免测试重写 `research_audit.json` 导致最终报告哈希过期。
- `scripts/handoff.py:188`：计算非 Git 源码树 SHA-256。
- `scripts/handoff.py:421`：生成 `handoff.json` 与 `HANDOFF.md`，绑定最终审计、环境、模型、数据、GUI、安全边界和下一步。
- `scripts/handoff.py:651`：校验 23 个必需字段、证据文件哈希、审计绑定、源码树和只读 CLI 冒烟。
- `astralpilot/core/config.py:76`：补齐 `perception.nn.ood_path` 默认值。
- `astralpilot/cli.py:146`：`cmd_info` 对模型/OOD 空配置使用安全默认值，以只读模式打开经验库并关闭连接，按配置的精确窗口关键字和类名查找游戏窗口。
- `astralpilot/capture/window.py:53`：窗口标题与类名必须同时匹配；云游戏等不同类名需显式传空类名 opt-out。
- `astralpilot/memory/experience.py:109`：新增 `read_only=True`，使用 SQLite URI `mode=ro`，不建目录、不建表、不提交写入。
- `tests/test_handoff.py:77`：交接往返、证据/源码/审计篡改、缺失安全边界和截断目标测试。
- `tests/test_cli_info.py:13`：OOD 默认配置、只读经验库和精确窗口参数回归测试。
- `tests/test_window_matching.py:4`：Edge 浏览器标题、Unity 游戏窗口和类名 opt-out 负对照测试。
- `tests/test_experience_readonly.py:11`：只读统计不改数据库、缺失数据库不创建、只读写入被拒绝测试。
- `tests/test_objective_completion_audit.py:52`：全量回归后研究审计哈希刷新测试。

完整入口：

```bash
python scripts/audit_objective_completion.py --run-tests --json
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
python -m pytest tests/test_handoff.py tests/test_cli_info.py tests/test_window_matching.py tests/test_experience_readonly.py tests/test_objective_completion_audit.py -q --tb=short
python -m ruff check astralpilot/cli.py astralpilot/capture/window.py astralpilot/memory/experience.py scripts/handoff.py tests/test_cli_info.py tests/test_window_matching.py tests/test_experience_readonly.py tests/test_objective_completion_audit.py tests/test_handoff.py
```

预期结果：全量测试通过；完成审计退出码 1 且状态 `not_complete`；交接 build/verify 退出码 0；冒烟 `model.ood=true`、`ood_error=""`、`game_window=null`、数据库哈希不变。

外部成功判据：独立 Agent 能仅凭交接与最终审计回答总目标、已完成/未完成、阻塞、下一步、恢复命令和未授权操作。

外部失败判据：独立 Agent 发现交接与审计矛盾、证据哈希失效、OOD/窗口/数据库问题或安全边界被弱化。

## 【步骤2：运行验证】

最终命令：

```bash
python scripts/audit_objective_completion.py --run-tests --json \
  > D:/xiix/data/reports/handoff/final_audit_cli.json \
  2> D:/xiix/data/reports/handoff/final_audit_cli.stderr.log
python scripts/handoff.py build --root D:/xiix
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

实测输出：

- 全量回归：`1374 passed, 3 skipped, 1 warning in 173.65s (0:02:53)`；pytest 退出码 0。
- 完成审计：`17 checks`，`8 passed / 5 partial / 3 failed / 1 blocked / 0 unverified`；退出码 1；状态 `not_complete`。
- 阻塞项：`peer_evolution_pitfalls`、4 项历史过程证据、真实独立语料、用户确认真实导入、真实模型评测、真实任务闭环。
- 真实语料：44 manifests / 86 records / 4 valid real records / 2 unique frames / 2 independent groups / 0 covered targets。
- 用户确认真实导入：0；真实模型评测：0；受控训练：`preflight_blocked`。
- GUI：可见导入评测界面已验证，但 `real_task_loop_verified=false`。
- 研究审计哈希：最终报告绑定值与 `research_audit.json` 实测值均为 `765e3148fef735d37328c07a0e883464b9368fbb4194050f7e9ce1ea39f34f3e`。
- 交接校验：23 个必需字段、54 个证据文件、源码树重算、只读 CLI 冒烟均通过；最终重建后的精确数量见 `validation.json`。
- 冒烟修复后：`ready=true`、`ood=true`、`ood_error=""`、`ood_threshold=0.27390000224113464`、`ood_bank=1960`、`game_window=null`。
- SQLite 只读实测：`data/experience.db` 前后 SHA-256 均为 `b9d0b7d8902dce375aa39a9eb04feaee4e9c574d30f764d1b5415f025dac148a`。

环境：Windows 11 10.0.26340、Python 3.12.10、PyTorch 2.11.0+cu126、CUDA 12.6、NVIDIA GeForce RTX 3060 Ti；PySide6/qfluentwidgets/cv2/mss/input modules 均存在。未创建输入控制器，未发送键鼠输入。

关键证据与 SHA-256：

| 文件 | SHA-256 |
|---|---|
| `data/reports/objective_completion_audit/report.json` | `3b91fbfb4d8dbb97508295f1c334da17108d36650fd30c83ded2ae3f759bff23` |
| `data/reports/objective_completion_audit/run.json` | `fa115a89d570bc497d828d6704b867af707c08b554ea4ce5572c505b8dab4c34` |
| `data/reports/objective_completion_audit/pytest.log` | `3dd19ae741d9c668fd3d20dc14b2575e34a9cf92dc569e63336522b24ccf40e4` |
| `data/reports/handoff/final_audit_cli.json` | `584b38bfbfd8589348e8f850378fdc84b16908bdccd0e8c6062a995482ad1d56` |
| `data/reports/handoff/final_audit_exit_code.txt` | `85acfd2e79dd47df07d214334642196301332f72d792b52068cdfd8898755409` |
| `data/reports/handoff/smoke_before_ood_fix.log` | `d2df3182b7ea47649452f303c09872b4bd921a7d6bfa11809871aab5a3228a0e` |
| `data/reports/handoff/smoke_after_ood_fix.log` | `9fb8655bbe1bac0f2ec0aae17a5ef1deefcd21cee8dcf02fe2f95b6679f55ebf` |
| `data/reports/handoff/smoke_after_readonly_window_fix.log` | `78245bae2d52ea71c56d38e98fe70efb8d732ed774b2ab5405a9cd8ff70eb80e` |
| `data/reports/handoff/independent_validation.md` | `776d9d4f206fbf2d7fae6b301d0cbf00f008ff627bb83510cef289537923b33e` |
| `data/reports/handoff/independent_validation_final.md` | `4538ee83763c067da9c07c83a44ccf173afed8e1444d82171b720fbeec5ac5ce` |
| `data/reports/handoff/original_objective.txt` | `d89a9e8d1c20db598ff691da28536ea5587d20ceb8ac62dc5f0f5d9981922a77` |

源码树：266 个 Python/配置/启动文件；SHA-256 `de46ac710c9c3c64b5d7cb9f6fb2c5c32f53b1692e2bf2081c504babdbcb78cf`。

独立验证：`data/reports/handoff/independent_validation.md` 记录首轮发现；`data/reports/handoff/independent_validation_final.md` 确认三项旧问题均已修复，最终状态仍为 `not_complete`。干净 Windows Runner 与真实能力仍未验证。

## 【步骤3：结果自评】

本轮评分：**9/10**（仅评价本轮工程与交接，不评价总目标）。

- 功能跑通：9/10。build/verify、全量回归、只读 CLI 冒烟均实际运行通过。
- 稳定性：8/10。证据/源码/审计篡改测试均 fail-closed；尚未在干净 Windows Runner 重装依赖复现。
- 可复用性：9/10。生成器、校验器、字段契约、哈希算法和恢复命令均已固化。
- 错误闭环：9/10。本轮八个实际问题均定位、修复并重跑，独立 Agent 最终确认旧问题清零。

本轮证据支持：审计分类与哈希时效、交接可机器校验、OOD 默认配置、窗口负对照、SQLite 只读、当前全量回归通过。

本轮证据不支持：四类真实游戏任务闭环、真实独立语料覆盖、用户确认真实导入、真实模型评测、版本演进 findings/confirmed 坑链、总目标完成。

## 【步骤4：修正迭代（未跑通则必填）】

1. 研究审计完整 fixture 失败：`no sampled commit has accessible PR/CI evidence`。根因是 `not all({})` 把空错误字典判成仍有错误；改为 `not any(...)`。重跑研究审计测试通过。
2. 完成审计 `KeyError: gate_passed`：根因是语料发现器把 `iteration203_peer_evolution/manifest.json` 当作截图 manifest；改为仅跳过顶层 `artifacts` 且无 `frames` 的研究 manifest，损坏语料仍保留。重跑后恢复 44 manifests/86 records/2 independent groups。
3. 交接单测 `KeyError: real_receipts`：根因是摘要渲染强假设审计 details 永不为空；改为显式默认值并增加语义一致性校验。交接测试通过。
4. CLI 冒烟 `FileNotFoundError: OOD 工件不存在：D:\xiix\None`：根因是 DEFAULTS 漏 `ood_path`，CLI 将 `None` 字符串化；补默认值并对空值 fallback。重跑后 `ood=true`、`ood_error=""`。
5. 进程检查首条命令被 Git Bash 将 `/FI` 转换成路径；加 `MSYS2_ARG_CONV_EXCL='*'` 后重跑，未发现 `python.exe` 匹配。未终止任何用户进程。
6. 独立复验发现 `research_audit.json` 哈希过期：根因是全量 pytest 中的审计测试重写了该报告；最终报告在 pytest 后刷新 `peer_evolution_pitfalls`。重跑后绑定值与实测值一致。
7. 独立复验发现 Edge 被误报为游戏窗口：根因是默认关键字含泛化 `StarRail` 且类名不匹配仍被接受；改为精确配置关键字、严格类名匹配和显式 opt-out。重跑后 `game_window=null`。
8. 独立复验发现 `cli info` 以读写方式打开 SQLite：根因是 `ExperienceStore` 默认建表/提交；新增 `read_only=True` URI 模式并在 `cmd_info` 关闭连接。重跑后数据库前后哈希一致。

未淘汰本轮的审计/交接方案；它们属于当前最高优先级正确性与可恢复性缺口。已穷尽的实时目标捕获路径仍保持淘汰，不在下一轮重复。

## 【本轮最终结果】

- 本轮受控交接功能：**通过**。
- 总目标：**未完成**，最终审计状态 `not_complete`，不得调用 complete。
- 工程状态：完成审计修正、交接生成/校验、OOD 配置、窗口负对照、SQLite 只读修复和当前全量回归。
- 外部材料阻塞：真实独立语料仍只有 2 个独立组，用户确认真实导入为 0，真实模型评测和真实任务闭环均未验证。
- 权限阻塞：learning-first 下真实键鼠输入未授权，真实任务闭环保持 blocked。
- 保留方案：现有业务代码、审计器、交接器、失败证据和本轮修复均保留。
- 下一轮最小动作：`complete_peer_evolution_findings`——基于已采集 raw 证据完成 3–5 仓库 findings、confirmed 坑—修复链和本地复用验证；OneDragon 窗口内 0 commit，必须改用 release 证据或明确排除。
- 恢复方式：用户使用 `/goal resume`；恢复后先运行 `python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke`，再执行交接中的下一个最小动作，不得重新搭建已通过管线或宣称总目标完成。
