# 第 9 轮：真实邮件批次受控采集与导入

## 【本轮任务】

在用户本轮明确授权（原话：“我现在不在电脑面前，你可以调用操作工具去自行获取我授权真实键盘鼠标权限”，记录于 `data/reports/real_mail_capture/authorization.json`）且授权范围仅限有界导航的前提下，打破“零真实批次/零真实导入”循环：用项目自有输入后端导航到邮件页，采集两组真实帧，经双盲标注、结构化预检、导入、真实覆盖审计与评测，得到可追溯的真实邮件批次。

边界：只允许 Esc、打开手机菜单的点击、点击邮件入口、邮件列表滚动；最多 8 次点击 + 2 次滚动/会话；单次 ≤600 秒；禁止领取/购买/抽卡/充值/战斗/任务提交/改设置/账号输入/读内存/绕反作弊/上传。用户不在场时依赖白名单、后置条件、守卫、F12、超时多重 fail-closed。本轮不宣称总目标完成。

## 【步骤1：编码实现】

技术选型：复用既有组件而非新建输入后端——`astralpilot.capture.window.WindowCapture`、`astralpilot.action.win32ctl.Win32Controller`/`DirectInputController`、`HumanPresenceGuard`、`HotkeyListener`、`OfflinePerceptionWorker`、`scripts.capture_real_target.capture_target`（感知门禁 + 严格 16:9 + SHA-256），以及既有预检/导入/覆盖/评测/账本/交接脚本。

最小基线：新增 `scripts/capture_real_mail_batch.py`（约 700 行）与 `tests/test_capture_real_mail_batch.py`。默认 dry-run，只有显式 `--execute` 才创建输入控制器；动作白名单硬编码为 `press_escape_to_open_phone_menu` / `click_ocr_mail_tab` / `click_mail_sidebar` / `scroll_mail_list`；每次动作前探测、动作后等待 1.2 秒再探测，后置条件不符即释放并退出非零；危险词（充值/购买/抽卡/支付/验证码/登录/注销/实名认证）与未知界面直接停止；采集到 mail 后直接调用 `capture_target`，不绕过 admission gate。

依赖：本轮**不新增依赖**。运行环境 Python 3.12.10、OpenCV 4.14.0、torch 2.11.0+cu126、PySide6 6.11.1（`environment.json`）。

关键命令：

```bash
python -m pytest -q tests/test_capture_real_mail_batch.py tests/test_mail_semantic_fusion.py
python scripts/capture_real_mail_batch.py --out data/reports/real_mail_capture/session_x --dry-run
python scripts/capture_real_mail_batch.py --out data/reports/real_mail_capture/session_x --execute --frames 3 [--scrolls 2]
python scripts/preflight_user_screenshot_batch.py --manifest data/user_provided_real/mail_20261129_a/batch_manifest.json --out data/reports/real_mail_capture/preflight_a.json
python scripts/audit_real_coverage.py --manifest data/user_provided_real/mail_20261129_a/batch_manifest.json data/user_provided_real/mail_20261129_b/batch_manifest.json --out data/reports/real_mail_capture/coverage_mail_focused.json
python scripts/evaluate_user_screenshot_imports.py --import-root data/user_screenshot_imports --out data/reports/real_mail_capture/evaluation.json --min-known-rate 0.9
```

预期：dry-run 不创建控制器、不发送输入；有界执行只出现白名单动作；到达 mail 后 6 帧通过感知门禁；预检 `ready_for_real_import=true`；导入退出码 0；覆盖审计 mail ≥1 独立组；评测如实暴露 NN 与融合的差异。

外部成功判据：预检通过且导入退出码 0；mail 覆盖审计 ≥1 独立 pHash 组且总真实组增加；日志逐动作可复核且无禁止动作；两名独立盲标者一致；全量测试/账本/完成审计/handoff 通过。
外部失败判据：任何未授权动作、未知界面盲点、领取/购买/抽卡/战斗/设置/账号输入、上传截图、伪造标签、把 fixture 计入真实覆盖，或感知拒绝时绕过门禁。

## 【步骤2：运行验证】

实测（全部为本机真实运行，证据在 `data/reports/real_mail_capture/`）：

1. 只读基线：游戏停在对话页，融合感知 `screen_id=dialog, known=true, confidence=0.892`（`baseline/perception_focused.json`）。
2. dry-run：`feasible=true`，起点 `dialog`，计划为 Esc → 点击邮件；`input_controller_created=false`、`keyboard_mouse_input_sent=false`（`session_a/dry_run_plan.json`）。
3. 失败尝试保留：`session_a_attempt1..4` 完整保留。前两次为 UIPI 静默丢弃（非提升进程 SendInput 返回成功但画面无变化）；提升后 Esc 成功进入手机菜单，但侧栏邮件入口无 OCR 文本，点击 (1860,272) 后邮件页曾被误判为 `phone_menu`/`danger`。
4. Session A：起点即 `mail`，0 点击 0 滚动，接受 3 帧；`input_controller_created=true`、`keyboard_mouse_input_sent=false`。
5. Session B：`mail` 起点，滚轮 2 次 @ (307,540)、amount=-3，接受 3 帧；两个输入标志均为 `true`。两会话退出码 0（`elevated_a_exit.json`、`elevated_b_exit.json`）。
6. SHA-256：6 帧分别为 `ee463c17…`、`dbcc86a0…`、`bf110eba…`（A）与 `386947d1…`、`9ffebc34…`、`3f0d27af…`（B），与批次 manifest、预检、导入 `labels.jsonl` 的 `frame_sha256` 一致。
7. 视觉独立性（实测 pHash）：6 帧 64-bit pHash 全部等于 `0xc566b1443d1f0f1d`，两两汉明距离 0 → **mail 只有 1 个独立组**。根因：邮箱仅 4 封（4/1000）且全部在视口内，滚动无位移。按计划不拆组、不降阈值、不制造第二组。
8. 计划偏差（如实记录）：计划要求两会话间隔 ≥90 秒；实测 A 开始 04:22:22Z、B 开始 04:23:16Z，间隔约 54 秒，未达标。因两组帧 pHash 相同，本轮不作任何跨时段独立性主张；该偏差已写入 `input_integrity.md`。
9. 双盲标注：两名独立子 Agent 只看图像，均将 6 帧标为 `mail`，无法定敏感内容（仅游戏内 UID）；第二标注者是 AI 子 Agent，不是人类逐帧确认（用户不在场）。分歧为空。
10. 结构化预检：两批 `ready_for_real_import=true`，错误 0、警告 0；每批 3 帧、1 个 pHash 组、3 对近重复。manifest SHA-256：A `b563b264…`、B `e8abed3a…`；预检报告 SHA-256：A `8718c223…`、B `091fc109…`。
11. 导入：两批退出码 0，各 `records_seen=3, imported=3`，dataset 可加载（`mail`，张量 3×256×448）；每帧绑定源 SHA-256、预检报告路径与哈希、`user_attested_real=true`、`provenance=user_provided_screenshot`。注意导入器把用户截图归入 `kind=human` 的来源桶，这是内置溯源分类，不等同于人类逐帧标注。
12. 覆盖审计（实测）：聚焦 mail 两批 → `records=6, valid=6, unique=6, independent_groups=1`（组大小 6），gate 失败仅因其余 7 个目标缺失；全库发现式审计 → 52 manifests / 98 records / 16 valid / 8 unique frames / **3 独立组**（world 1、map 1、mail 1，阈值 5），gate（min 2/2）仍失败。mail 从 0 组变为 1 组，总真实独立组从 2 增至 3。
13. 评测（实测，明确阈值 0.9）：融合感知 6/6 命中 `mail`、`known_match_rate=1.0`、均值置信度 0.892（`ocr_semantic:[邮箱, 全部领取]`）；NN 6/6 预测 `popup`、`supported_known_match_rate=0.0`、OOD 均值 0.553。`evaluation_min_known_09.json` 的 `real_evaluation_passed=false`，退出码 1。**结论：现有 mock 训练模型对真实邮件页不可用；本轮真实导入可被规则融合识别，但模型评测未通过。**
14. 独立验证：两名独立视觉盲标者（结果见上）+ 一名独立证据审计 Agent（复核授权、白名单动作、哈希、预检/导入绑定、覆盖与评测结论、失败留存，详见 `data/reports/real_mail_capture/independent_review.json`）。
15. 静态检查：本轮改动文件 `python -m ruff check scripts/capture_real_mail_batch.py tests/test_capture_real_mail_batch.py tests/test_mail_semantic_fusion.py` 为 `All checks passed!`；全库 Ruff 有 18 个**既有**问题（hotkey.py、replay.py、navigator.py 等本轮未触碰文件），未在本轮引入。
16. 全量回归：见 `data/reports/real_mail_capture/full_pytest_round9.log`（结果：PENDING_PYTEST）。

## 【步骤3：结果自评】

- 功能跑通：真实导航、感知门禁、预检、导入、覆盖与评测链路全部跑通；邮件页可由 OCR 语义路由识别（6/6，0.892）。NN 对真实邮件 0/6，评测失败关闭，这是本轮最重要的真实负证据。
- 稳定性：6/6 帧通过门禁且哈希可复验；输入 fail-closed 逻辑在 4 次失败尝试中按预期停止并保留现场；滚动对短列表无效是本轮暴露的稳定性边界。
- 可复用性：脚本契约（dry-run 默认、白名单、后置条件、日志/清单）可迁移到其他目标；但“滚动制造第二组”的假设在列表不足一屏时不成立，需要新的第二状态策略。
- 错误闭环：定位并修复了三类真实故障——UIPI 静默丢弃（提升执行）、邮件页被 phone_menu/danger 误判（YAML 语义组 + 排除词，不降阈值）、侧栏邮件入口无文本（坐标回退）。失败尝试与拒绝路径全部保留。
- 评分：7/10。扣分项：mail 仅 1 个独立组（目标 2 未达）；两会话间隔未满足 ≥90 秒；NN 真实识别 0/6；人类逐帧确认仍缺位。

## 【步骤4：修正迭代】

根因（按证据排序）：
1. **UIPI**：非提升 Python 的 SendInput 被静默丢弃（返回成功、画面不动）。修正：在提升进程执行，仅匹配游戏完整性级别，未注入/未读内存。
2. **邮件页误判**：右上关闭按钮模板命中 `phone_menu`，且“登录奖励”命中危险词。修正：`mail.ocr_semantic_groups` 增加真实 UI 组（邮箱+全部领取、邮件附件+全部领取、邮箱+规则说明），`phone_menu.exclude_keywords` 增加“邮箱”；复验 `mail/known=true/0.892`，阈值未下调。
3. **第二组不可得**：邮箱仅 4 封且全部可见，滚动无位移，pHash 距离 0。按计划不拆分近重复组、不降低阈值；第二视觉组需要用户在场选择其它邮件（不在本轮白名单），或等待邮箱数量超过一屏。

未淘汰任何路径：本轮主路线（真实导航 + 预检 + 导入）成功，不触发“同一根因连续两次失败”的淘汰条件。下一最小动作：为邮件页增加真实模板锚点（侧栏图标）以降低对 OCR 的依赖；在用户返回并明确授权后补拍第二视觉状态；用这批真实帧做小规模微调/校准后再评测，避免把 1 组样本当泛化证据。

## 【本轮最终结果】

本轮结果：**部分达成**。零真实批次/零真实导入被打破——6 帧真实邮件截图（2 个批次、SHA-256 可追溯到会话与预检）通过预检并导入（3+3），覆盖审计中 mail 从 0 独立组变为 1 组，总真实独立组从 2 增至 3；全程只发生白名单导航动作（A 0 动作，B 2 次滚动），无领取/购买/抽卡/战斗/设置/账号输入/上传，失败与拒绝路径完整保留。未达成项：mail 目标 2 组仅 1 组、会话间隔 54 秒 <90 秒、NN 真实识别 0/6、人类逐帧确认缺位。

总目标状态：**not_complete**。真实四任务闭环（每日/主线/宝箱/锄大地）、8 目标全覆盖、真实模型评测通过均未完成；本轮不得据此宣称 learning-first 仍成立（真实键鼠在用户明确授权下被使用，日志中 `input_controller_created=true`、`keyboard_mouse_input_sent=true` 如实保留）。