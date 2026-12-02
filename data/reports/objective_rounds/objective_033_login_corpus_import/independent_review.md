# 历史真实 login 帧导入独立验证报告

- 验证时间：2026-11-30T18:11:34.804410+00:00
- 范围：仅历史真实 login 帧导入；不连接游戏、不发送键鼠输入、不修改业务代码。
- 结论：`approved=false`
- 正式生成产物：`current_generated_artifacts_valid=true`
- 阻断原因：导入器的输出报告路径未与复制帧目标做碰撞校验，可覆盖 PNG 并损坏语料。

## 阻断发现

`out_report` 等于 `out_dir` 内某张复制帧路径时，导入器不会拒绝。临时负对照设置：

```text
out_report = <out_dir>/frame_00.png
```

导入器返回 `status=imported`，随后 `write_report` 用 JSON 覆盖 `frame_00.png`。manifest 仍记录原 PNG 的 SHA-256，后续审计检出：

```text
ValueError: 画面 SHA-256 与 manifest 不一致
```

对应实现位置：

- `D:/xiix/scripts/import_historical_real_frames.py:109-112`：仅拒绝 manifest、已存在报告和来源目录内报告。
- `D:/xiix/scripts/import_historical_real_frames.py:161-163`：写入复制帧。
- `D:/xiix/scripts/import_historical_real_frames.py:252`：最终写入导入报告，可能覆盖同名帧。

修复建议：写入前拒绝 `out_report` 与全部 `output_root/frame_name` 重合，并增加回归测试。修复前不建议批准。

## 通过的检查

### 路径穿越、覆盖与哈希

- `../outside.png` 被 `ValueError: 历史帧文件名非法` 拒绝，且未创建输出目录。
- 同一帧的两个冲突历史 SHA-256 被 `ValueError: 同一历史帧存在冲突哈希` 拒绝，且未创建输出目录。
- 非空输出目录、已存在导入报告、来源目录内输出均由实现和单测覆盖。
- 临时副本中翻转 `frame_00_initial.png` 一个字节后，审计只接受 11/12 条记录，并给出精确 SHA-256 不一致错误。

### 正式 12 帧完整性

- 12 张来源帧与 12 张复制帧逐字节一致。
- 12 张来源与复制文件 SHA-256 均匹配 manifest。
- 12 张均为可解码 PNG，尺寸均为 1920x1080，满足严格 16:9。
- 使用独立 pHash 实现重算，12 张均与 manifest 一致。
- `source_path` 全部解析到正确来源文件。
- `captured_at` 全部等于来源文件 mtime 的 UTC ISO-8601 值，且明确标注 `captured_at_basis=source_file_mtime_utc`。
- 6 张具有历史 SHA-256 的帧全部匹配；其余 6 张如实标记 `source_hash_recorded=false`。
- manifest 文件 SHA-256：`9285a8eaf8001fc14e508c61a031349aeb35dabde11e2b76039200a2613a9d02`，与 `import_report.json` 一致。

### 视觉抽查

按 `random.Random(33033).sample(..., 4)` 抽查以下 4 组来源/复制帧：

- `frame_03_before_enter2.png`
- `frame_08_after_direct.png`
- `frame_11_after_bg.png`
- `frame_06_after_enter3.png`

8 张图片均直接读取查看，全部为 HSR 登录/“点击进入”画面，右侧“登出”可见，未见账号、密码或个人凭据。

### 隐私、上传限制与历史输入证据

- 所有帧 `upload_allowed=false`。
- `privacy` 声明本地研究、无可见凭据；`license` 声明游戏图像权利归 HoYoverse。
- `historical_input_evidence` 如实保留来源报告中的历史输入 `true` 值及停止合成输入的安全决策。
- 导入器顶层 `input_controller_created`、`keyboard_mouse_input_sent`、`game_window_connected`、`model_trained`、`coverage_counted` 均为 `false`，没有把历史输入行为伪装成本次导入行为。

### 测试、静态检查与语料审计

- `python -m pytest tests/test_import_historical_real_frames.py -q`：退出码 0，6 项通过。
- `python -m ruff check scripts/import_historical_real_frames.py tests/test_import_historical_real_frames.py`：退出码 0，`All checks passed!`。
- `audit_real_corpus(Path('D:/xiix'))`：`targets_independent_covered=6`，`targets_total=8`，`independent_missing_targets=["daily_training", "sign_in"]`，总体 `gate_passed=false`。这符合本轮只补 login 语料的预期。
- login 单 manifest 审计：12/12 有效记录、0 错误、12 个唯一帧、3 个 pHash 独立组。

## 命令与退出码

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m pytest tests/test_import_historical_real_frames.py -q` | 0 | 6 项通过 |
| `python -m ruff check scripts/import_historical_real_frames.py tests/test_import_historical_real_frames.py` | 0 | 全部通过 |
| `audit_real_corpus(Path('D:/xiix'))` | 0 | 6/8 目标独立覆盖，缺失仅为 daily_training/sign_in |
| 临时目录篡改复制帧并审计 | 0 | 审计按预期拒绝篡改帧 |
| 临时目录路径穿越导入 | 0 | 导入器按预期拒绝 |
| 临时目录冲突历史哈希导入 | 0 | 导入器按预期拒绝 |
| 临时目录 out_report/帧路径碰撞导入 | 0 | 未拒绝，记录为阻断失败 |

测试和 Ruff 运行时设置了 `PYTHONDONTWRITEBYTECODE=1`，并分别关闭 pytest/Ruff 缓存，避免改动项目缓存目录。

## 证据文件

- `D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/independent_review.json`
- `D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/independent_review.md`
- `D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/independent_pytest.log`
- `D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/independent_ruff.log`
- `D:/xiix/data/reports/objective_rounds/objective_033_login_corpus_import/independent_negative_controls.json`
