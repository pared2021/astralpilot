【本轮任务】

- 轮次：`objective_042_handoff_validation_isolation`（sequence 42）。
- 本轮唯一验证功能：把 `scripts/handoff.py::verify_handoff()` 的写入目标与被校验的 `root` 绑定，并对跨根写入 fail-closed。
- 假设：修复前 `verify_handoff` 的 `out_path`/`handoff_path` 默认值取模块级常量（`<repo>/handoff.json` 与 `<repo>/data/reports/handoff/validation.json`），完全忽略 `root` 参数；因此任何以临时 `root` 调用它的测试都会静默覆盖仓库内已登记的交接证据文件。
- 要消除的不确定性：运行测试套件是否会破坏仓库内的交接证据（该破坏已实际发生一次）。
- 原始材料（observed）：
  - 工作树中的 `data/reports/handoff/validation.json`：`root` 字段为 `C:\Users\Administrator\AppData\Local\Temp\astralpilot_pytest_basetemp\test_custom_audit_name_uses_ma0`，`status=passed`、`smoke=not_run`，SHA-256 `cdd6da5a9a61773d8abebe974994a8c84a6793c1d3e1487bb0a064e749d02dd9`；而 `git show HEAD:data/reports/handoff/validation.json` 的 `root` 为 `D:\xiix`。即仓库证据已被测试产物覆盖。
  - `git show HEAD:scripts/handoff.py` 中 `verify_handoff` 的签名为 `handoff_path: str | Path = DEFAULT_HANDOFF`、`out_path: str | Path = DEFAULT_VALIDATION`，函数体直接 `_write_json(output, report)`。
  - 污染调用点：`tests/test_handoff.py:302` 的 `handoff.verify_handoff(tmp_path, handoff_path=tmp_path / "handoff.json")` 未传 `out_path`。
- 成功判据与失败判据：见 `data/reports/objective_rounds/objective_042_handoff_validation_isolation/round_contract.json`（登记时点晚于编码，已在该文件中如实标注为本轮流程瑕疵）。
- 独立验证：由未参与实现的独立 Agent 复跑聚焦测试、自写控制脚本并比对仓库文件哈希。

【步骤1：编码实现】

- 技术选型及理由：只改 `scripts/handoff.py::verify_handoff` 的默认值解析与写入守卫，不新增模块、不改 CLI 参数、不改报告字段语义；守卫只在“输出位于项目根内但不在被校验 root 内”时拒绝，避免误伤 `scripts/audit_clean_clone_verification.py` 把 `--out` 指向 root 之外 scratch 目录的合法用法。
- 最小基线：修复前行为由工作树被污染的 `validation.json` 与 `git show HEAD:scripts/handoff.py` 的默认参数直接证明（observed），不需要另建基线模型或对照实验。
- 依赖：不新增依赖，无需 `pip install`；沿用现有 Python 3.12.10、pytest、ruff。
- 完整改动（`git diff -- scripts/handoff.py` 实测输出）：

```diff
@@ -881,15 +881,24 @@ def build_handoff(
 def verify_handoff(
     root: str | Path = ROOT,
     *,
-    handoff_path: str | Path = DEFAULT_HANDOFF,
-    out_path: str | Path = DEFAULT_VALIDATION,
+    handoff_path: str | Path | None = None,
+    out_path: str | Path | None = None,
     run_smoke: bool = False,
 ) -> dict[str, Any]:
     started = time.perf_counter()
     root = Path(root).resolve()
-    handoff_file = Path(handoff_path).resolve()
-    output = Path(out_path).resolve()
+    handoff_file = Path(handoff_path).resolve() if handoff_path is not None else (root / "handoff.json").resolve()
+    output = (
+        Path(out_path).resolve()
+        if out_path is not None
+        else (root / "data/reports/handoff/validation.json").resolve()
+    )
     errors: list[str] = []
+    output_writable = True
+    project_root = ROOT.resolve()
+    if output.is_relative_to(project_root) and not output.is_relative_to(root):
+        errors.append(f"validation output escapes verified root: {output}")
+        output_writable = False
@@ -1210,9 +1219,12 @@ def verify_handoff(
         "source_tree_recomputed": True,
         "smoke": smoke,
         "errors": errors,
+        "output_path": str(output),
+        "output_written": output_writable,
         "wall_ms": round((time.perf_counter() - started) * 1000, 3),
     }
-    _write_json(output, report)
+    if output_writable:
+        _write_json(output, report)
     return report
```

- 新增回归测试（`tests/test_handoff.py` 末尾两条）：`test_verify_default_output_stays_inside_verified_root`（默认输出必须落在被校验 root 内，且仓库 `DEFAULT_VALIDATION` 字节不变）与 `test_verify_rejects_output_inside_other_project_root`（显式指向仓库文件必须 `passed=False`、`output_written=False`、错误含 `escapes verified root`，且仓库文件字节不变）。
- 命令（示例参数）：

```bash
python -m pytest tests/test_handoff.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp_042
python -m ruff check scripts/handoff.py tests/test_handoff.py
python -m pytest --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp_042_full2
python scripts/handoff.py verify --root D:/xiix --handoff D:/xiix/handoff.json --run-smoke
```

- 预期结果：聚焦测试全部通过；ruff 无告警；全量回归退出码 0；`verify_handoff(temp_root)` 的输出落在 `temp_root/data/reports/handoff/validation.json`；跨根写入被拒绝且不落盘。
- 外部成功判据（不依赖实现者自证）：仓库 `data/reports/handoff/validation.json` 的 SHA-256 在测试运行前后保持一致；显式跨根写入被拒绝；root 之外的 scratch 输出仍被允许；独立 Agent 无阻塞发现。
- 外部失败判据：任一测试失败或全量回归非 0；仓库证据文件哈希变化；`scripts/audit_clean_clone_verification.py` 的 scratch 输出被误拒；独立验证给出阻塞发现。

【步骤2：运行验证】

- 运行命令与退出码（原始日志均在 `data/reports/objective_rounds/objective_042_handoff_validation_isolation/`）：
  - `python -m pytest tests/test_handoff.py -q`（系统默认临时目录）：27 项全部通过，但 pytest 在清理 `C:\Users\Administrator\AppData\Local\Temp\pytest-of-Administrator\pytest-current` 时抛 `PermissionError: [WinError 5]`，进程退出码 1 → `focused_pytest.log`（登记为 `expected_failure` 日志）。
  - `python -m pytest tests/test_handoff.py -q --basetemp=…042`：27 项通过，退出码 0 → `focused_pytest_basetemp.log`。
  - 带计时的聚焦复跑：退出码 0，实测 `wall_seconds=7.554` → `focused_pytest_timing.log`。
  - `python -m ruff check scripts/handoff.py tests/test_handoff.py`：`All checks passed!`，退出码 0 → `ruff.log`。
  - 全量回归（带计时）：`1880 passed, 8 skipped, 1 warning in 314.34s`，`exit_code=0`，实测 `wall_seconds=317.406`，`collected=1888 / failed=0 / errors=0` → `full_regression_final.log`；另有一次未计时的全量回归 `full_regression.log`（退出码 0）。
- 输入/输出产物与 SHA-256（实测）：
  - `scripts/handoff.py` = `8fd7fc145cca6c0bace5b02f95d645d908204d7f15b3cb34e1d6810d532b80b5`
  - `tests/test_handoff.py` = `62f9e4deb03ad6347c4a28c9be395b5ae98c4fa08abdda2effe3b366e5b16ba0`
  - `data/reports/handoff/validation.json`（运行前）= `cdd6da5a9a61773d8abebe974994a8c84a6793c1d3e1487bb0a064e749d02dd9`；三次测试运行后仍为同一值（`pre_state.txt`、`post_state.txt`、`full_regression_pre_hash.txt`、`full_regression_final.log`）。
  - 轮次证据哈希见本轮账本条目的 `artifacts` 字段。
- 独立验证（未参与实现的 Agent，结果 `approved=true`，`blocking_findings=[]`）：
  - `independent_review.json`（SHA-256 `4d8e906c13e2bc83cec592cd24fe6f95921b70fb165e3fafaa4e9939991249f8`）与 `independent_review.md`（`eda40c8697e4d66aaa604eab8f31abbbfb3738eb04d1bd78f8bdc3c92c4c4fb8`）。
  - 独立复跑聚焦测试两次（各自独立 basetemp）：27 collected / 27 passed，退出码 0，`git status --porcelain` 前后一致。
  - 自写控制脚本（位于仓库之外）：控制 a（不传 `out_path`）输出落在 `<temp_root>/data/reports/handoff/validation.json` 且仓库哈希不变；控制 b（显式指向仓库文件）`passed=False`、`output_written=False`、错误为 `validation output escapes verified root: D:\xiix\data\reports\handoff\validation.json`，仓库哈希不变；控制 c/d（输出在 root 与仓库之外的 scratch）仍允许写入，守卫不误伤；控制 e（`root=D:\xiix`）默认解析回 `DEFAULT_VALIDATION`。
  - 独立确认根因：`git show HEAD:scripts/handoff.py` 的默认值忽略 `root`，且无条件 `_write_json`。
- 独立验证标记为 `unverified` 的部分：未端到端运行 `scripts/audit_clean_clone_verification.py`（兼容性由代码阅读与控制 c/d 支撑）；独立 Agent 未复跑全量回归（全量回归由实现者运行，退出码 0）。
- 独立验证提出的非阻塞发现（保留，不删）：仓库 `data/reports/handoff/validation.json` 仍是污染产物，尚未重建；`build_handoff()` 仍存在同类隐患（默认值忽略 `root`）；CLI `verify --out` 默认仍是仓库常量（`--root <其他>` 现在 fail-closed 而非静默写入）；守卫只保护导入模块自身的项目根。

【步骤3：结果自评】

- 评分：8.5/10。
- 功能跑通：9/10。修复、两条回归测试、聚焦与全量回归、ruff、独立验证全部实测通过；扣分点是本轮未在本轮内重建被污染的仓库证据文件。
- 稳定性：8/10。三次测试运行后仓库证据哈希一致，控制 a/b/c/d/e 全部符合预期；扣分点是首次聚焦运行受系统临时目录清理权限影响（`pytest-current` `PermissionError`），需要 `--basetemp` 才能得到干净退出码。
- 可复用性：8/10。改动集中在 `verify_handoff` 的默认值解析与写入门禁，未改 CLI 参数与报告语义，`scripts/audit_clean_clone_verification.py` 的 scratch 用法不受影响；扣分点是 `build_handoff()` 的同类隐患未在本轮处理。
- 错误闭环：8.5/10。缺陷由工作树证据直接暴露，根因由 `git show HEAD` 独立确认，修复有回归测试与负对照；扣分点是本轮契约登记晚于编码（已在 `round_contract.json` 标注）。
- 本次运行实际出现的问题：pytest 清理系统临时目录 `pytest-current` 抛 `PermissionError`（非测试失败）；`pyproject.toml` 的 `addopts` 已含 `-q`，额外再传 `-q` 会吞掉汇总行，已用带计时的复跑补齐计数。
- 本轮证据支持什么：测试运行不再覆盖仓库内的交接证据；跨根写入被 fail-closed 拒绝；root 之外的合法 scratch 输出未被误拒。
- 本轮证据不支持什么：不支持“仓库交接证据已恢复正确”——`data/reports/handoff/validation.json` 在本轮结束时仍是污染产物，需在本轮收尾用真实 `handoff.py verify` 重建；不支持 `build_handoff()` 已安全；不构成任何总目标能力（真实语料、真实模型评测、真实任务闭环）的进展。

【步骤4：修正迭代】

- 未通过判据与完整报错：首次聚焦运行为 `PermissionError: [WinError 5] 拒绝访问。: 'C:\Users\Administrator\AppData\Local\Temp\pytest-of-Administrator\pytest-current'`，堆栈位于 `_pytest/pathlib.py::cleanup_numbered_dir` → `cleanup_dead_symlinks` → `left_dir.unlink()`，进程退出码 1。
- 根因：pytest 退出时清理系统临时根目录下的 `pytest-current` 符号链接，被 Windows 拒绝；测试本身 27 项全部通过（进度行 `...........................  [100%]`）。这不是代码缺陷，而是环境约束。
- 修改与具体位置：未修改仓库代码；改为在运行命令中显式指定 `--basetemp`（`tests/test_handoff.py` 聚焦运行与全量回归均使用独立 basetemp），并保留首次失败日志 `focused_pytest.log`（账本中登记 `expected_failure: true`）。
- 二次运行与独立验证结果：`--basetemp` 复跑退出码 0（27/27）；全量回归退出码 0（1880 passed / 8 skipped / 0 failed）；独立 Agent 另行复跑聚焦测试两次并自写控制脚本，`approved=true`。
- 路径淘汰：无。`--basetemp` 方案保留为后续轮次运行测试的默认做法；未淘汰任何实现路径。

【本轮最终结果】

- 本轮功能是否通过：通过。最小功能（`verify_handoff` 写入隔离 + 跨根 fail-closed + 2 条回归测试）已落盘并实测。
- 证据是否足以进入下一模块：足以支持“测试运行不再污染仓库交接证据”这一结论，并足以支撑下一轮处置 `build_handoff()` 同类隐患与重建真实 `validation.json`；不足以支持任何总目标能力推进。
- 保留、回退或淘汰方案：保留本轮代码与测试；不回退；不淘汰。
- 下一轮最小验证目标：把同一隔离契约扩展到 `build_handoff()` 的 `audit_path`/`objective_path`/`out_path`/`summary_path` 默认值（当前仍忽略 `root`），并重建仓库内被污染的 `data/reports/handoff/validation.json` 为真实校验结果。
- 距离总目标仍缺少的材料、能力或权限：真实独立语料 `daily_training` 第二独立组与 `sign_in`（无真实帧）；四类真实任务闭环所需的真实键鼠输入授权（learning-first 下仍为 `real_input_authorized=false`）；`loading`/`login`/`story_complete` 三个标签政策的用户确认；真实模型评测在语料门禁未通过前无法进行；完成审计中 6 项 failed 与 1 项 blocked 仍未消除。
- 本轮 GitHub 同步状态：本轮按第十二节执行一次同步；实际结果以 `github_sync.json` 为准（提交前本文件无法预知 commit SHA）。
- 总目标状态：not_complete。
