# round02 六节报告（2026-12-09，第三次复审后更新）

【本轮任务】

- 轮次：`round02`；用户在 round01 选定 **A 授权执行门禁**（`data/reports/round01/user_decision.json`），Plan 闸门已通过。
- 本轮唯一功能：让“没有显式授权就不发送真实键鼠输入”从约定变成可验证的系统行为，并覆盖不可逆操作、审计、急停与绕过防护。
- 假设：只要在控制器基类与真实后端底层入口 fail-closed 地拦截，就能堵住脚本直接构造控制器、直连 `move_to`/`_execute`/`_send` 等绕过路径。
- 原始材料：`astralpilot/action/{base,win32ctl,mock}.py`、`astralpilot/core/types.py`、`scripts/capture_real_mail_batch.py:828`、`scripts/verify_real_mode.py:358`。
- 成功判据：无授权全部拒绝；不可逆/未知 intent fail-closed；审计可检测篡改/截断/删除；急停 < 1 秒；全量回归退出码 0；独立验证无产品可达绕过。
- 失败判据：存在产品路径绕过、审计缺口、急停超时、回归失败或独立验证未通过。
- 独立验证机制：未参与实现的 Agent 审查 + 自写控制脚本。第一次与第三次复审已执行；第二次重试因额度耗尽未完成。

【步骤1：编码实现】

- 技术选型及理由：只使用标准库（`threading`、`hashlib`、`json`、`datetime`、`os.fsync`），不新增依赖；门禁放在 action 层，避免 runtime/action 循环导入。
- 最小基线：修复前真实后端无授权检查，脚本可直接构造 `Win32Controller` 并调用 `move_to`/`send`（round01 账本已记录）。
- 依赖：不新增依赖，无需 `pip install`。

主要改动：

```text
astralpilot/action/authorization.py   # 授权记录、门禁、审计哈希链、急停、进程级门禁
astralpilot/action/base.py            # Controller.send 门禁 + 只读 requires_authorization + 线程局部标志
astralpilot/action/win32ctl.py        # 窗口标题/句柄、_execute/move_to/_send/_key_event/_type_text/_post 门禁、release 审计
astralpilot/action/mock.py            # 仅合成后端 class keyword synthetic=True
astralpilot/core/types.py             # Action.intent（真实输入必须标注）
tests/test_authorization_gate.py      # 31 条门禁/审计/急停/绕过回归测试
tests/test_runtime_lifecycle.py       # 真实后端测试改为显式授权后走 send()
data/reports/round02/bare_run_authorization.py  # 用户可复跑的裸跑演示（不发送真实输入）
.qoder/skills/authorization-gate-hardening/     # 本轮封装的硬检查 Skill
```

运行命令：

```bash
python -m pytest tests/test_authorization_gate.py --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp_r02i
python -m pytest --basetemp=C:/Users/Administrator/AppData/Local/Temp/astralpilot_pytest_basetemp_r02_full7
python -m ruff check astralpilot/action/authorization.py astralpilot/action/base.py astralpilot/action/win32ctl.py astralpilot/action/mock.py astralpilot/core/types.py tests/test_authorization_gate.py tests/test_runtime_lifecycle.py
python data/reports/round02/bare_run_authorization.py
python .qoder/skills/authorization-gate-hardening/scripts/check_authorization_gate.py --root D:/xiix --out D:/xiix/data/reports/round02/authorization_gate_check.json
```

- 预期结果：无授权 `send`/`move_to`/`_execute`/底层方法全部拒绝；有效授权下可逆动作允许；不可逆动作需显式放行；审计链可验证；急停 < 1 秒。
- 外部成功判据：裸跑 JSON 与测试日志可复核；全量回归退出码 0；独立 Agent 无产品可达绕过。
- 外部失败判据：任一真实输入方法可在无授权时到达设备调用；审计可被篡改而不被发现；急停超过 1 秒。

【步骤2：运行验证】

- 裸跑（`python data/reports/round02/bare_run_authorization.py`，退出码 0）：
  - 无授权：`AuthorizationDenied: no_authorization_grant`，`executed_count=0`。
  - 不可逆：`AuthorizationDenied: irreversible_not_authorized`，底层未执行。
  - 显式放行后：`claim_reward_ok=true`。
  - 急停后：`AuthorizationDenied: emergency_stop_active`。
  - 直连 `move_to` 无授权：`AuthorizationDenied: no_authorization_grant`。
  - 急停实测 `0.1029s`，`within_one_second=true`。
  - 审计 16 条，`chain_ok=true`；篡改第 2 行后 `tampered_detected=true`（`第 2 行内容哈希不匹配`）。
- 聚焦测试：31 passed（`focused_pytest_round3_fix.log`）；生命周期+门禁联合复跑 90 passed（`targeted_fix3.log`）。
- 全量回归：`1911 passed, 8 skipped, 1 warning in 294.60s`，退出码 0（`full_regression_final.log`）。
- ruff：改动文件 `All checks passed!`，退出码 0（`ruff_final.log`）。全仓库 ruff 另有 10 条既存问题（`hotkey.py`、`capture/replay.py`、`cognition/navigator.py`、`tasks/base.py`），非本轮改动，未顺手修。
- Skill 硬检查：`authorization_gate_check.json` 的 `passed=true`，14 项检查全部通过。
- 证据 SHA-256：见 `data/reports/round02/evidence_hashes.json` 与 `manifest.json`（本轮最终刷新）。

独立验证结果：

1. **第一次独立复审（completed，approved=false）**：`independent_review.json` / `independent_review.md`。找到 B1–B5 五条绕过，其中 B1 产品可达。
2. **第二次独立复审（failed）**：`403 Daily allowance exhausted`，未产出结论。
3. **第三次独立复审（completed，approved=false）**：`independent_review_round2.json` / `independent_review_round2.md`。确认 B1–B4 已关闭，但 B5（`_synthetic` 可改）未关闭，并指出底层方法直连、线程标志可伪造、intent 未绑定动作、字符串 `"false"` 放行不可逆、审计失败 fail-open、窗口仅标题绑定等风险。
4. **第三次复审后的修正**：
   - `_synthetic` 改为 class keyword + 只读 property + metaclass 禁改；
   - `_in_authorized_execute` 改为无公开 setter 的线程局部状态；
   - `_send`/`_key_event`/`_type_text`/`_post` 增加直连门禁；
   - `allow_irreversible` 严格布尔解析；
   - 审计写入 fsync，失败置 `_audit_failed` 并拒绝后续输入；grant/clear_stop 先写审计再生效；
   - 授权绑定窗口标题 + 句柄；
   - intent 与动作类型绑定，未知 intent 直接 `intent_policy_missing`；
   - `verify_audit(min_entries=N)` 检测截断/删除。
5. **修正后独立复证：未执行**。用户在 A2 中确认的是“重试一次独立复审”，该次已执行并发现问题；再次重试可能继续消耗 credits，需用户当轮确认。因此当前结论仍是 **实现已运行，结果未独立验证**。

未验证（unverified）：真实 SendInput/UIPI/游戏送达；真实 pydirectinput；可见 GUI 行为；四类真实任务闭环。

【步骤3：结果自评】

- 评分：7.5/10。
- 功能跑通：8.5/10。门禁、审计、急停、31 条测试、裸跑、全量回归均实测通过；扣分点是真实设备输入未验证（安全边界禁止未授权发送）。
- 稳定性：7.5/10。全量回归 1911 passed；但最终状态尚未获得独立批准。
- 可复用性：8.5/10。门禁位于 action 层，脚本直接构造真实后端也会被拦；Skill 已封装硬检查并实测通过。
- 错误闭环：8.5/10。两轮独立复审的 B1–B5 与新风险已逐条修复并补测试；扣分点是修复后的独立复证需要额外 credits 确认。
- 本轮证据支持什么：默认拒绝、授权字段校验、不可逆/未知 intent fail-closed、审计篡改/截断/删除检测、急停 < 1 秒、合成后端不受影响、窗口句柄绑定、intent→动作类型绑定。
- 本轮证据不支持什么：不支持“加固已独立批准”；不支持真实输入可用；不支持 GUI 已有授权执行/急停按钮；不支持四类任务闭环。

【步骤4：修正迭代】

- 第一次复审未通过项：B1–B5（`independent_review.json`）。
- 第三次复审未通过项与新风险（`independent_review_round2.json`）：
  - B5：`_synthetic` 可被实例/类级别改写 → 只读 property + metaclass + class keyword。
  - `_send`/`_key_event`/`_type_text`/`_post` 直连 → 全部增加 `_require_authorized_or_release`。
  - 线程标志可伪造 → 删除 setter，仅 send() 内部 enter/exit。
  - intent 未绑定动作 → `INTENT_ALLOWED_KINDS` 策略。
  - 字符串 `"false"` 放行不可逆 → `_coerce_bool`。
  - grant/clear_stop 审计失败 fail-open → 先审计后状态迁移 + `_audit_failed`。
  - 窗口仅标题绑定 → 增加 `window_hwnd` 强制匹配。
  - 审计截断/删除 → `verify_audit(min_entries=N)`。
- 修正后运行：31 条门禁测试通过；全量回归 1911 passed / 8 skipped / 退出码 0；ruff 通过；Skill 硬检查通过。
- 二次独立复证：未执行（需用户确认 credits）。不伪造通过。
- 路径淘汰：无。保留当前方案；下一步优先补独立复证，再进入 GUI 接线。

【本轮最终结果】

- 本轮功能是否通过：**实现已运行，结果未独立验证**。不得标记独立通过。
- 证据是否足以进入下一模块：足以证明“默认拒绝 + 审计 + 急停 + 绕过防护”已落地；不足以证明安全面已完全闭合。
- 保留、回退或淘汰方案：保留授权门禁与 Skill；不回退；不淘汰。
- 下一轮最小验证目标：由用户选择 A3 再跑一次独立复审（可能消耗 credits）/ B 第一屏外壳 / C 模板+OCR 基线实测。
- 距离总目标仍缺少：最终独立复证；真实输入授权与设备验证；GUI 授权执行/急停按钮；任务动作 intent 标注；`task` 与 `stop_conditions` 的动作级强制执行；在途动作对撤销/急停的即时响应；真实语料与四类任务闭环。
- 本轮 GitHub 同步状态：**未推送**。原因：验收未通过（最终独立复证未完成），按第 10 节只留本地；产物保留在工作树，记录在 `round02_state.json`。
- 总目标状态：not_complete。
