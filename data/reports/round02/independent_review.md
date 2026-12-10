# round02 独立复核：授权执行门禁

- 复核人：`independent_agent`（未编写被审代码）
- 时间：2026-12-09T17:36:05+00:00
- 结论：**approved = false**

## 一句话结论

`send()` 这条产品路径上的门禁是真的、默认拒绝、fail-closed；但存在**产品路径可达**的未过门禁真实输入（`release_all()`/`close()`），以及若干"一次方法调用即可绕过"的潜在缺口，且 `stop_conditions` / `task` 声明了却从不执行，审计链查不出尾部截断与整文件删除。

## 我自己跑出来的（observed）

控制脚本在仓库外 `C:\Users\Administrator\AppData\Local\Temp\independent02_control` 运行，
`_execute` / `_send` / `_key_event` / `_post` 全部换成记录器，**未发送任何真实键鼠输入**。

| 场景 | 观察结果 |
| --- | --- |
| 无授权 `send()` | `ok=false, delivered=false, error="AuthorizationDenied: no_authorization_grant"`，`_execute` 0 次、`_send` 0 次 |
| 无授权直接 `move_to()` | 抛 `AuthorizationDeniedError`，`_send` 0 次 |
| 有授权但 `allow_irreversible=False` | `navigate` 通过；`claim_reward` → `irreversible_not_authorized`；未知 intent `mystery_action` → `irreversible_not_authorized` |
| 未打标签（`intent=""`） | 即使 `allow_irreversible=True` 也 → `untagged_action` |
| 窗口不符 / 窗口未知 / 时段过期 | `window_mismatch` / `window_unknown` / `outside_authorized_window` |
| 完整授权 | `claim_reward` 通过；未打标签与未列入白名单仍然拒绝 |
| 审计链 | 篡改前 `(True,"22 条记录")`；改第 2 行一个字段 → `(False,"第 2 行内容哈希不匹配")`；还原 → `(True,"22 条记录")` |
| 急停延迟（in-flight `Action.wait_for(5.0)`） | **0.1013 s**（< 1 s），线程已退出，结果 `ControllerCancelledError`，`gate.stopped=true` |
| 审计写入失败 | `input_attempt` 写失败 → 动作被完全拦下（`_execute` 0 次）；`input_result` 写失败 → 该动作**已经下发**（`ok=true, delivered=true`），门禁进入急停，下一次被拒 |
| 跨进程 | 新建 gate / `set_gate(None)` 均无授权（授权只在内存，不从审计日志重放） |

## 发现的绕过

| # | 位置 | 产品路径可达 | 严重度 | 说明 |
| --- | --- | --- | --- | --- |
| B1 | `astralpilot/action/win32ctl.py:381`（`release_all` → `close`:141-160） | **是** | medium | 无授权下 `release_all()` 直接调 `_key_event('w', up=True)` / `_send(mouse_up)`，无门禁、无审计。被 `runtime/engine.py:154,167,182,302` 与 `runtime/bootstrap.py:210` 调用 |
| B2 | `astralpilot/action/win32ctl.py:293`（`_execute`） | 否 | medium | 无授权直接调 `_execute`：KEY→`_key_event` 按下+抬起；TEXT→`_send` 10 次；SCROLL→1 次；MOVE→1 次，全部无异常。CLICK 只是碰巧被 `move_to` 拦住 |
| B3 | `astralpilot/action/win32ctl.py:462`（`_post`）/ `:466`（`_execute`） | 否 | medium | `BackgroundController` 没有任何被门禁保护的公开底层方法；无授权下 `_execute(CLICK)` 发出 3 条 `PostMessage` |
| B4 | `astralpilot/action/base.py:33,134,138` + `win32ctl.py:213` | 否 | medium | `_in_authorized_execute` 是共享实例属性。授权 `send()` 执行期间，另一线程直接 `move_to(intent='claim_reward')`（不在白名单且不可逆）**未抛异常且到达 `_send`** |
| B5 | `astralpilot/action/base.py:30` | 否 | low | `requires_authorization` 是普通实例属性；改成 `False` 后无授权也能 `ok=true` 执行。产品代码未使用（仅 `mock.py:23`） |

## 其他发现

- **F1** `grant.stop_conditions` 只校验"非空"，`evaluate()` 从不读取 → 停止条件形同虚设（实测 `ALWAYS_TRUE_STOP_CONDITION` 仍放行）。
- **F2** `grant.task` 只记录、从不比对。
- **F3** 审计链**查不出**尾部截断（删最后一行仍 `(True,"21 条记录")`）与整文件删除（`(True,"empty")`）；内容篡改与中间删除能查出。
- **F4** 门禁会继续往已篡改的审计文件追加，不重验链。
- **F5** 审计在**下发之后**写且无 `fsync`；下发与写审计之间崩溃会丢记录。
- **F6** `astralpilot/` 与 `scripts/` 中**没有任何** `get_gate()/grant()/load_grant_file()` 调用，也没有任何 `Action.intent` 赋值，`Action.click/press/...` 工厂不接受 `intent`，GUI 无"授权执行"接线 → 出厂运行时真实输入 100% 被拒（安全），但"授权执行"功能**并未实现**。
- **F7** `scripts/capture_real_mail_batch.py:828`、`scripts/verify_real_mode.py:358,348,353,360` 未同步更新，现在硬失败（安全方向，但属未记录的回归）。
- **F8** 默认审计路径 `data/logs/authorization_audit.jsonl` 是相对路径；实现者自己的测试已往 `D:\xiix\data\logs\authorization_audit.jsonl` 写入 8 条记录。

## 聚焦测试

```
PYTHONIOENCODING=utf-8 python -m pytest tests/test_authorization_gate.py \
  --basetemp=C:/Users/Administrator/AppData/Local/Temp/independent02_basetemp
```
退出码 **0**，**19 passed**（0.21 s）。

## 未验证（unverified）

- `tests/test_runtime_lifecycle.py`（实现者改动过）**未跑**：它会写仓库内默认审计路径 `D:\xiix\data\logs\authorization_audit.jsonl`，违反本次只读约束。
- 全量测试套件：按要求未跑。
- 真实 `SendInput` / UIPI / 游戏实际接收行为：无法在不发送真实输入的前提下验证。
- `DirectInputController` 的 pydirectinput 分支：只读代码，未运行。

## 约束遵守

- 仓库内只新增 `data/reports/round02/independent_review.json` 与 `independent_review.md`。
- 未执行任何 `git add/commit/push/checkout/restore/stash/clean/reset`。
- 未发送任何真实键鼠输入；复核前后 `git status --short` 一致。
