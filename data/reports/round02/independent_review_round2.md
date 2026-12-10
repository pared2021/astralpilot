# round02 独立复审（第二次）

- 复核人：`independent_agent`（未编写被审代码）
- 时间：2026-12-09T17:59:34Z
- 前次复审：`data/reports/round02/independent_review.json`
- 结论：**approved = false**

## 一句话结论

B1–B4 对前次报告的具体绕过已闭合；**B5 未闭合**：真实控制器仍可设 `_synthetic=True` 关闭主 `send()` 门禁。另有多个未过门禁的底层真实输入入口、输入范围未绑定实际动作、审计失败 fail-open、飞行中不重验授权/急停、窗口只绑标题不绑句柄等缺口。当前产品因没有授权入口且动作未标 `intent` 而保持 fail-closed，但这不等于门禁已加固完成。

## B1–B5 复核

| 项 | 结论 | 证据 |
| --- | --- | --- |
| B1 `release_all`/`close` | **闭合** | 无授权时仅产生 `key-up`/`mouse-up`，并写入一条 `event=release`；审计失败调用 `emergency_stop("audit_write_failed")`。按项目硬规则，安全释放可无授权但必须审计，因此“允许但审计”可接受。 |
| B2 `Win32Controller._execute` | **闭合（仅该方法）** | 无授权：`AuthorizationDeniedError: no_authorization_grant`，0 次终端调用；有 `navigate` 授权：TEXT `AB` 产生 4 次记录器调用，并有 `direct_call_attempt` 审计。 |
| B3 `BackgroundController._execute` | **闭合（仅该方法）** | 无授权：拒绝，0 次 `_post`；有授权：KEY 产生 2 次 `_post`，并有 `direct_call_attempt` 审计。 |
| B4 跨线程借用标志 | **闭合** | 另一线程处于授权 `send()` 内时，主线程直接 `move_to(intent='claim_reward')` 被拒（`intent_not_authorized`），0 次终端调用。同线程主动伪造标志仍可绕过，见下。 |
| B5 `requires_authorization=False` | **未闭合** | 赋 `False` 确实抛 `AttributeError`；但赋 `_synthetic=True` 成功，`requires_authorization` 变 `False`，无授权 `send(TEXT 'AB')` 返回 `ok=true`、产生 4 次终端调用、0 条审计。 |

## 新增/残留绕过

| 位置 | 产品路径可达 | 严重度 | 说明 |
| --- | --- | --- | --- |
| `astralpilot/action/base.py:30-35` | 否（当前产品未赋值） | medium | `_synthetic` 仍是可写类/实例属性，可关闭真实后端主门禁。 |
| `astralpilot/action/base.py:38-44` | 否（当前产品未赋值） | medium | `_in_authorized_execute` setter 可被同线程主动伪造；实测无授权直接 `_execute(TEXT)` 到 4 次终端调用、无审计。 |
| `astralpilot/action/win32ctl.py:173-177` | 否（直接调用时） | medium | `_send` 直达 `user32.SendInput`，无门禁、无审计；有/无授权均直接记录 1 次调用。 |
| `astralpilot/action/win32ctl.py:270-285` | 否（直接调用时） | medium | `_key_event` 直达 `_send`；无授权 `_key_event('w')` 到达 1 次终端调用、无审计。 |
| `astralpilot/action/win32ctl.py:287-300` | 否（直接调用时） | medium | `_type_text` 无门禁；无授权 `_type_text('AB')` 到达 4 次终端调用、无审计。 |
| `astralpilot/action/win32ctl.py:421-431` | 否（直接调用时） | medium | `DirectInputController._key_event` 直达 `pydirectinput.keyDown/keyUp`；用假模块实测无授权 `keyDown=1`、无审计。 |
| `astralpilot/action/win32ctl.py:481-483` | 否（直接调用时） | medium | `BackgroundController._post` 直达 `PostMessageW`；无授权直接 `_post` 为 1 次调用、0 条审计。 |
| `astralpilot/action/authorization.py:340-355` | 否（当前产品未标 intent） | high | 授权只看 `Action.intent` 标签，不看 `ActionKind`/键鼠/文本载荷。仅允许 `navigate` 的授权实测放行 `TEXT 'AB'`，审计还明确记录 `kind=TEXT, allowed=true`。 |
| `astralpilot/action/authorization.py:209` | 否（当前产品未加载授权文件） | high | `bool("false") == True`；授权文件写 `"allow_irreversible": "false"` 仍放行 `claim_reward`。 |
| `astralpilot/action/authorization.py:190-192` | 否（当前产品无 grant 入口） | high | `grant()` 先激活授权再写审计；一次性审计失败后授权仍 active，下一次 `evaluate('navigate')` 允许。 |
| `astralpilot/action/authorization.py:226-228` | 否（当前产品无 clear_stop 入口） | high | `clear_stop()` 先解除急停再写审计；一次性审计失败后 `stopped=False`，下一次动作允许。 |
| `astralpilot/action/base.py:146-150` + `win32ctl.py:303-312` | 否（当前 engine stop 走 controller event） | high | 授权 `TEXT 'ABCDE'` 在并发 `revoke()` 或 `gate.request_stop()` 后仍完成全部 10 次终端调用；飞行中不重验授权、时段、窗口或 gate stop。 |
| `astralpilot/action/authorization.py:251-254` | **是** | medium | 授权只比较窗口标题，`AuthorizationGrant` 没有 HWND。`require_foreground=false` 是受支持配置；多事件动作期间也不重验前台窗口，同标题/焦点切换窗口可能收到输入。 |
| `astralpilot/action/authorization.py:231-261` | 否（当前产品无 grant 入口） | medium | `grant.task` 与 `grant.stop_conditions` 从不参与判定；前次问题仍在。 |

补充：`_click_at()` 无授权时被 `move_to()` 的空 intent 顺带拦住，不是独立门禁；`_mouse_input()`/`_abs_coords()` 只构造/换算数据，本身不发送输入。`RecordingController.send/close/release_all` 都委托给内层控制器，未发现包装层绕过；engine/bootstrap/GUI 未发现直接调用上述底层终端方法。

## 聚焦测试

```bash
PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider" \
python -m pytest tests/test_authorization_gate.py \
  --basetemp=C:/Users/Administrator/AppData/Local/Temp/independent02c_basetemp
```

退出码 **0**，**24 passed in 0.23s**。额外环境变量仅用于禁止仓库内 `__pycache__`/`.pytest_cache` 写入。

## 自写控制脚本

脚本与结果均在仓库外：

- `C:\Users\Administrator\AppData\Local\Temp\independent02c_control\control.py`
- `C:\Users\Administrator\AppData\Local\Temp\independent02c_control\control_results.json`

运行退出码 **0**。所有终端输入均替换为记录器，并额外 patch 了 `user32.SendInput`、`PostMessageW`、`SetCursorPos` 和假 `pydirectinput`；后挡计数器均为 **0**，未发送真实键鼠输入。

主要观察：

- 直接 `_execute`：无授权拒绝/0 调用；有授权 TEXT `AB` 为 4 调用。
- `move_to`：无授权拒绝/0 调用；有授权为 1 调用。
- `_send`/`_key_event`/`_type_text`：无授权也别为 1/1/4 调用，均无审计。
- `requires_authorization=False`：抛 `AttributeError`；`_synthetic=True`：无授权 `send()` 成功、4 调用、无审计。
- 同线程伪造 `_in_authorized_execute=True`：无授权 `_execute(TEXT)` 为 4 调用、无审计。
- 跨线程直接调用：被拒、0 调用。
- `release_all()`：1 次 `key-up` + 1 次 `mouse-up`，1 条 `release` 审计。
- `BackgroundController._execute`：无授权拒绝；有授权 KEY 为 2 次 `_post`；直接 `_post` 无授权仍为 1 次、无审计。
- `verify_audit(min_entries=2)`：截断为 1 条时失败；`min_entries=1` 时整文件删除失败；`min_entries=0` 时缺失文件仍为 `(True, "empty")`。
- 其他 fail-open/边界实测见 JSON：字符串 `"false"` 放行不可逆动作、grant/clear_stop 审计失败后状态已改变、并发 revoke/gate stop 不中止飞行中 TEXT。

## 前次未解决项

- `task` 与 `stop_conditions` 仍只记录、不执行。
- 产品仍无授权入口，`astralpilot/` 与 `scripts/` 中没有 `Action.intent` 赋值；当前真实 `send()` 因未打标签全部拒绝。这是 fail-closed，但“授权执行”功能尚不能端到端使用。
- 审计仍在动作交付后写且无 `fsync`；`min_entries` 需要调用方提供外部已知正数，否则无法发现尾部截断/整文件删除。
- 若 release 审计与 emergency-stop 审计同时写失败，`close()` 会在物理释放循环前抛异常，可能留下卡键风险。

## 未验证（unverified）

- 真实 `SendInput`/UIPI/游戏实际接收；未发送任何真实输入。
- 真实 `pydirectinput` 分支；控制脚本使用假模块。
- 可见 GUI 的授权/急停行为；当前 GUI 未接授权门禁。
- 实际同标题窗口与焦点切换攻击；仅源码路径确认。
- 全量测试套件；按要求未运行。

## 证据 SHA-256

```text
358e1a583f87949f4254a1714f0b21a7bb9f768aa50bce5d1b692db76792dca4  astralpilot/action/authorization.py
ba7c686a3ac2414e31d2a2c5f9d4abcdde666b72d8027faf09ea37191679f080  astralpilot/action/base.py
155583ade613265c54c5f0ecd6c341488382abd4b9e81f1816c25ee5e0eb0b12  astralpilot/action/win32ctl.py
9e4672ed57b9368a2eebfad79c291e7a5239968354170acfa8c507993745bde0  astralpilot/action/mock.py
34e78d878c96c5e9b0cf6c314be59a7a5d3517f6a5ca4cbf688c046daaf00a1d  astralpilot/core/types.py
f7551b7c47d294ce1c06e5f905169ca479c24f5e645c42b8e4e693c82e8c970d  tests/test_authorization_gate.py
c6c2b1644cce7fcd7d8b46eab3c783d46c6fb1ad50de764fd288b3c60d72a6a6  control.py
b2cdd364b9ff3b984850aa4360721113e4946865bfe089ea150d8a7d109455fb  control_results.json
```

## 约束遵守

仓库内只写 `data/reports/round02/independent_review_round2.json` 与 `independent_review_round2.md`；未执行 `git add/commit/push/checkout/restore/stash/clean/reset`，未跑全量测试，未发送真实键鼠输入。
