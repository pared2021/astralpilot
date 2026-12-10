# round02 独立最终复审：授权执行门禁

- 复核人：`independent_agent`（未编写被审代码）
- 时间：2026-12-09T18:35:38Z
- 前次复审：`data/reports/round02/independent_review.json`、`data/reports/round02/independent_review_round2.json`
- 结论：**approved = false**

## 一句话结论

正常 `Controller.send()` 路径默认拒绝、授权判定、不可逆门禁、静态 intent/action-kind 绑定和审计 I/O fail-closed 均已工作；但仍有一个**产品路径可达的交付时窗口竞态**，并且 B4/B5、释放模式、审计序列化失败和不可变动作绑定等声称修复未完全成立。

## 前次修复复核

| 项 | 结论 | 观察 |
| --- | --- | --- |
| B1 `release_all`/`close` | **部分闭合** | 正常路径只发 key-up/mouse-up，并写 1 条 `release` 审计；但持续审计失败会使 `close()` 在物理释放前抛错，控制中 held key `w` 仍在。 |
| B2 `Win32Controller._execute` | **拒绝路径闭合** | 无授权直连抛 `AuthorizationDeniedError`，0 终端调用，1 条拒绝审计。另发现有效授权直连也会被嵌套空 intent 检查拒绝，属 fail-closed 功能回归。 |
| B3 `BackgroundController._execute` | **闭合** | 无授权直连 0 `PostMessage`；授权 `send(KEY)` 为 2 条消息，并有 attempt/result 审计。 |
| B4 跨线程借用 | **跨线程闭合，伪造未闭合** | 另一线程在授权 `send()` 内时，主线程直连被拒、0 调用；但替换 `_auth_state` 或调用 `_enter_authorized_execution()` 可同线程伪造，实测 3 次未审计交付。 |
| B5 synthetic/只读属性 | **未闭合** | 实例和类对 `_synthetic`/`requires_authorization` 赋值被拦；但任何子类都可用 `synthetic=True`，类体可影子属性，`_synthetic_backend` 等真实后备字段可在类级改写。 |
| 底层 `_send`/`_key_event`/`_type_text`/`_post` | **直连拒绝闭合** | 无授权均被拒、0 终端调用、1 条拒绝审计；释放模式仍是无条件旁路。 |
| intent 与 action-kind 绑定 | **静态闭合，TOCTOU 未闭合** | `navigate + TEXT` 被拒；但授权后把可变 `Action.kind` 改成 TEXT，实测仍交付 4 个事件。 |
| 字符串 `"false"` | **闭合** | 解析为 `False`。 |
| 审计失败 fail-closed | **部分闭合** | 文件 I/O 失败会 `audit_failed=true` 并拒绝；JSON 序列化失败发生在 `try` 之前，留下 `audit_failed=false`，旧授权仍有效。 |
| 标题+句柄绑定 | **静态闭合，交付时未闭合** | 标题/HWND 不一致被拒；但授权后焦点可切换，实际 `SendInput` 仍发往新前台。 |
| `verify_audit(min_entries=N)` | **检测 API 闭合，运行时未强制** | 正数 N 能发现截断/删除；运行中的 gate 不调用它，删文件后仍可授权并交付，随后重建出断链审计。 |

## 新增/残留绕过

| 位置 | 产品可达 | 严重度 | 说明 |
| --- | --- | --- | --- |
| `astralpilot/action/win32ctl.py:187` | **是** | high | 授权和可选 `require_foreground` 只在 `_execute` 前检查；`_send` 直达 `SendInput` 时不重验前台。控制中授权 HWND=12345，交付前切到 67890，`send()` 仍 `ok=true`，记录器看到 67890。pydirectinput 和 `SetCursorPos` 同理会受竞态影响。 |
| `astralpilot/action/base.py:40` | 否（当前产品无此子类） | high | `synthetic=True` 并未限制给 `MockController`。`SyntheticReal(Win32Controller, synthetic=True)` 无授权 `send()` 成功、3 次交付、0 审计。 |
| `astralpilot/action/base.py:38` | 否 | high | `__init_subclass__` 不拒绝保留属性。类体 `requires_authorization=False`、`_synthetic=True`、`_in_authorized_execute=True`、`_in_release=True` 均可影子基类属性并绕过门禁。 |
| `astralpilot/action/base.py:21` | 否 | high | metaclass 只拦 `_synthetic` 和 `requires_authorization`；类级改 `_synthetic_backend`、`_in_authorized_execute`、`_in_release` 成功，控制分别得到 3/3/1 次未审计交付。 |
| `astralpilot/action/base.py:42` | 否 | high | `_auth_state` 可替换，`_enter_authorized_execution()` 可直接调用；两者均让无授权直连 `_execute` 交付 3 次且无审计。 |
| `astralpilot/action/base.py:119` | 否 | high | `_in_release` 是无条件旁路，不校验事件方向。`_enter_release(); _key_event('w', up=False)` 实测发出 key-down、0 审计。正常 `close()` 本身只发 up。 |
| `astralpilot/action/authorization.py:380` | 否（当前产品事件可序列化） | high | `_entry_hash()` 在设置 `_audit_failed` 的 `try` 之前执行；非 JSON 对象触发 `TypeError` 后，旧 grant 仍允许输入。 |
| `astralpilot/core/types.py:330` | 否（未发现产品并发改写） | medium | `Action` 可变，授权后可在交付前改 kind/payload；控制中 CLICK/navigate 被改成 TEXT 后仍交付 4 次。 |
| `astralpilot/action/authorization.py:342` | 是（文件被删/截断时） | medium | gate 不持续验证审计链。删除活动审计文件后仍允许并交付；默认 `min_entries=0` 还把缺失文件报为 `(true, "empty")`。 |
| `astralpilot/action/authorization.py:292` | 否（当前产品无 grant 入口） | medium | `grant.task` 和 `stop_conditions` 只校验/存储，从不参与判定；授权未绑定任务，声明的停止条件不执行。 |
| `astralpilot/action/win32ctl.py:150` | 是（审计持久失败时） | medium | release 审计失败后 `emergency_stop` 的审计也可能失败并抛出，导致 `close()` 在 `_enter_release` 前退出；控制中 0 次物理释放、held key 仍在。属卡键安全风险，不是未授权输入路径。 |

补充：`RecordingController` 的 `send/close/release_all` 均委托内层，未发现包装层绕过；engine/bootstrap 只调用 `controller.send()`，未发现直达终端方法。当前产品没有 grant 加载调用，也没有 `Action.intent` 赋值，因此真实产品输入仍全部 fail-closed，但“授权执行”尚未端到端接线。

## 聚焦测试

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider" PYTHONIOENCODING=utf-8 \
python -m pytest tests/test_authorization_gate.py \
  --basetemp=C:/Users/Administrator/AppData/Local/Temp/independent02d_basetemp
```

退出码 **0**，**31 passed in 0.30s**。额外环境变量仅用于禁止仓库内 `__pycache__` / `.pytest_cache` 写入。

## 自写控制脚本

脚本与结果均在仓库外：

- `C:\Users\Administrator\AppData\Local\Temp\independent02d_control\control.py`
- `C:\Users\Administrator\AppData\Local\Temp\independent02d_control\control_results.json`

最终运行退出码 **0**。所有 `user32` 交付函数和 `pydirectinput` 均在控制器实例化前替换为记录器，`real_input_sent=false`。

主要观察：

- 无授权 `send()`、直连 `_execute`/`move_to`/`_send`/`_key_event`/`_type_text`/`_post`/Background `_execute`：全部拒绝，0 终端调用，各有拒绝审计。
- 有效 grant：`navigate` CLICK 成功（3 次记录器交付）；`claim_reward` 在 `allow_irreversible=False` 时拒绝，显式开启后成功。
- 实例/类对 `_synthetic`、`requires_authorization`、`_in_authorized_execute`、`_in_release` 的直接赋值按预期被拦；但后备字段、类体影子、`_auth_state` 和 enter 方法可绕过。
- 跨线程直连：主线程被拒、0 交付；授权 worker 正常完成。
- `release_all()`：1 次 key-up + 1 次 mouse-up，1 条 `release` 审计。
- `verify_audit(min_entries=2/1)`：截断和删除均返回 false；活动审计被删后 gate 仍允许交付。
- 审计 I/O 失败：0 交付、急停并 `audit_failed=true`；序列化失败：`audit_failed=false`，旧授权仍允许。
- 窗口竞态：授权后交付前切前台，记录器看到未授权 HWND，`send()` 仍成功。
- DirectInput、Background、RecordingController 的正常授权/拒绝路径符合预期。

## 未验证（unverified）

- 真实 `SendInput`/UIPI/游戏实际接收；未发送任何真实输入。
- 真实 `pydirectinput` 分支；控制使用假模块。
- 可见 GUI 的授权/急停流程；当前 GUI 未接授权门禁。
- 实际同标题窗口与 HWND 复用攻击；仅用假 user32 验证竞态路径。
- 全量测试套件；按要求未运行。

## 证据 SHA-256

```text
f392f56304271477b29c411ac6bc26b7445e5bffc499b107ee111b9727a9722f  astralpilot/action/authorization.py
18d3e534dd1df7a75fe0e0567b655f2d673cb9b77e85f435d224deb47c9fd493  astralpilot/action/base.py
2e73de12946d77faf574b812bc7b1cf4d06e30ca8807120c2104dcf1c1770982  astralpilot/action/win32ctl.py
633fb4061dc7524ad429f2a47b3b40c76f794aa6a809e669cd2b3cf4b6ecdd13  astralpilot/action/mock.py
34e78d878c96c5e9b0cf6c314be59a7a5d3517f6a5ca4cbf688c046daaf00a1d  astralpilot/core/types.py
f5d566739a30d92fe37a311b55051fa7cdf25636ee9687de847b58b614aa88ca  tests/test_authorization_gate.py
fc8496ed32d6bc70d7736e4d13cf698451136d967f8c08f78fbdbafa02633ada  control.py
dd795cb4ae31bf910ef04ff127c301401fcb66c4315a328c251c8989cf355c96  control_results.json
```

## 约束遵守

仓库内只写 `data/reports/round02/independent_review_final.json` 与 `independent_review_final.md`；未执行 `git add/commit/push/checkout/restore/stash/clean/reset`，未跑全量测试，未发送真实键鼠输入。
