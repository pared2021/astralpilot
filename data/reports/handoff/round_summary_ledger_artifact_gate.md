# 轮次账本工件角色与日志语义门禁轮

【本轮任务】

本轮假设：轮次审计器只检查工件角色白名单、文件存在和哈希，可能接受“日志冒充 test”与“哈希匹配的 FAILED 日志”；最小功能是强制 test 工件为 `tests/` 下 Python 源、拒绝跨角色重复路径，并检查文本日志的失败语义。材料为现有审计器、测试、7 轮账本和独立 Agent 的临时目录负例；不新增真实游戏材料、不连接游戏、不发送输入。成功判据是独立负例修复前被接受、修复后被拒绝，原有正常与预期失败日志仍通过；失败判据是角色冒充、失败日志或空日志仍判 passed。独立验证由未参与实现的审查 Agent 提供负例，冻结 pytest 和项目账本重跑复核。

【步骤1：编码实现】

技术选型：使用 Python 标准库 `pathlib` 与正则，不新增依赖；最小基线是保留现有哈希和六节报告门，只增加工件语义检查。

- `scripts/audit_objective_rounds.py` 新增 `FAILURE_LOG_PATTERNS`、`_has_failure_marker()`、`_validate_log_artifact()`。
- test 工件必须是 `tests/` 目录下的 `.py` 文件；规范化路径跨角色重复即拒绝。
- `.log`/`.txt` 日志拒绝空内容、明确 `FAILED`、非零 failed/error 计数、Traceback、顶层 `status=failed`/`passed=false` 和非零退出码。
- `expected_failure=true` 只用于预先声明的失败负对照，且日志必须包含失败证据；非布尔值拒绝。
- 不为嵌套历史记录或 `errors=0` 误报失败；既有真实失败日志只添加元数据标记，不修改日志字节。

核心校验代码：

```python
def _has_failure_marker(text: str) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in FAILURE_LOG_PATTERNS)


def _validate_log_artifact(path: Path, artifact: dict[str, Any]) -> list[str]:
    if path.suffix.lower() not in LOG_SUFFIXES:
        return []
    expected_failure = artifact.get("expected_failure", False)
    if type(expected_failure) is not bool:
        return ["log artifact expected_failure must be boolean"]
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"log artifact is not valid UTF-8: {exc}"]
    if not text.strip():
        return ["log artifact is empty"]
    has_failure = _has_failure_marker(text)
    if expected_failure:
        return [] if has_failure else ["expected_failure log lacks explicit failure evidence"]
    return ["log artifact contains explicit failure evidence"] if has_failure else []
```

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python -m pytest -q tests/test_audit_objective_rounds.py
python -m ruff check scripts/audit_objective_rounds.py tests/test_audit_objective_rounds.py
python scripts/audit_objective_rounds.py
```

预期：新增负例被拒绝，正常轮次保持 passed；项目历史缺口仍为 partial，不被语义门改写。

外部成功判据：29 项聚焦测试与 Ruff 退出 0；项目账本 7 轮、3 passed、4 partial、0 failed；独立负例在修复前 4 项失败、修复后通过。  
外部失败判据：日志可充当 test、重复路径被接受、失败/空日志被判 passed，或正常历史日志被误拒绝。

【步骤2：运行验证】

实测结果：

- 独立审查修复前负例：4 failed，日志 `data/reports/objective_rounds/objective_008_ledger_artifact_gate/pre_fix_pytest.log`。
- 首轮实现后发现兼容误判：单行 JSON 预期失败未识别、`errors=0` 误报、项目历史失败日志未声明；日志 `focused_pytest.log`。
- 收紧顶层 JSON 正则、排除 `errors=0`，并仅为 `full_pytest_final8.log` 与 `unquoted_path_failure.log` 添加 `expected_failure=true`；修改前账本备份为 `data/reports/objective_rounds_before_round8_semantic_marks.jsonl`。
- 最终聚焦回归：**29 passed**，日志 `focused_pytest_final.log`。
- Ruff：All checks passed，日志 `ruff_final.log`。
- 项目账本审计：**7 轮、3 passed、4 partial、0 failed、errors=[]**，日志 `project_round_audit.log`；退出码 1 仅因历史 legacy partial。
- 独立审查记录：`data/reports/objective_rounds/objective_008_ledger_artifact_gate/independent_review.md`。

输入、输出与 SHA-256：

- 修改后 `scripts/audit_objective_rounds.py`：`5d2207ed23c5dbb3ed47a04d8816cf7c1165231cfb18055eb4ba50ca3bfe832c`。
- 修改后 `tests/test_audit_objective_rounds.py`：`68e0700aea8fddfb81b8e5fb15293964148b33dea6fe6c301cfb2eb2d6779c90`。
- 快照清单：`data/reports/objective_rounds/objective_008_ledger_artifact_gate/snapshot_manifest.json`，两个文件逐件复验一致。
- 环境：Windows 11 10.0.26340、Python 3.12.10；无新增依赖。

独立验证：独立 Agent 在实现前给出两个可复现误放行；本地冻结负例先失败后通过；项目账本重跑确认历史 partial 未被改善或伪造。

【步骤3：结果自评】

评分：**9.0/10**，仅评价轮次账本工件语义门禁。

- 功能跑通：9/10。两类误放行与空日志均被拒绝，预期失败通道可用。
- 稳定性：9/10。增加嵌套历史、`errors=0`、布尔类型回归，项目账本无错误。
- 可复用性：9.5/10。后续轮次必须提供真实 test 源与可判读日志。
- 错误闭环：9/10。独立审查、修复前失败、兼容性误判、修正和二次运行均保留。

证据支持：轮次审计器不再接受日志冒充 test、跨角色重复路径、显式失败日志和空日志。  
证据不支持：历史快照缺失被补全、真实语料覆盖、真实模型评测、真实任务闭环或总目标完成。

【步骤4：修正迭代】

1. **独立审查失败现象。** 日志冒充 test、同一路径承担 test/log、FAILED 日志配匹配哈希均可判 passed。
2. **根因。** 旧审计器只验证角色白名单、文件存在和 SHA-256，不检查路径语义、角色唯一性或日志内容。
3. **修正。** 新增 test 路径约束、规范化路径去重和文本日志失败语义；显式预期失败用元数据声明。
4. **首轮兼容性失败。** 单行 JSON 未匹配、`files=14 errors=0` 被误判、既有真实失败日志未声明。
5. **二次修正。** 顶层 JSON 正则允许单行对象但排除深层缩进历史；error 计数排除 `=0`；两份真实失败日志标记 `expected_failure=true`，保留原始字节和账本备份。
6. **二次运行。** 29 passed、Ruff 通过、项目账本 partial 且 errors 为空。

未淘汰语义门禁方案；失败日志和误判日志均保留，不删除失败证据。

【本轮最终结果】

- 本轮功能：**通过**；轮次工件角色与日志语义误放行已关闭。
- 总目标：**未完成**，最终完成审计仍需在冻结源码上重跑；真实独立语料、用户确认真实导入、真实模型评测和真实任务闭环缺口不变。
- 保留：语义门禁、8 项新增回归、独立审查、修复前失败、账本备份和不可变快照。
- 下一最小动作：在冻结源码上运行最终完成审计与全量回归，然后重建并校验 handoff；外部材料到位前不启动真实导入。
- 恢复方式：`/goal resume` 后先校验 handoff，再执行最终审计；不得重做本轮语义门禁或把历史 partial 伪写为 passed。
