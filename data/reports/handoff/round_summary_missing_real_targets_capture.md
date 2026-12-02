# objective_029_missing_real_targets_capture — 缺失真实目标只读采集

【本轮任务】
假设：游戏窗口存在且未最小化时，现有只读采集脚本能直接取得 login、daily_training、sign_in 之一；最小功能是对当前画面执行一次有界只读捕获；材料为正在运行的游戏窗口、现有 `capture_real_target.py` 与最终审计的 5/8 覆盖缺口。成功判据是命中目标、生成 `window_capture` 语料 manifest 且输入禁用字段为 false；失败判据是拍到非游戏画面、未命中、窗口不可用或任何输入/激活行为；独立验证由原帧人工核对、窗口状态日志与 SHA-256 审计完成。

【步骤1：编码实现】
- 技术选型：复用现有 Win32 只读窗口采集、OCR/NN 语义匹配与排他语料 manifest，不新增依赖。
- 最小基线：先读取窗口可见性、最小化与前台状态，再分别请求前台和后端捕获；不激活窗口、不创建输入控制器、不发送键鼠输入。
- 完整可运行代码：`scripts/capture_real_target.py`、`scripts/capture_real_frame.py` 与 `scripts/handoff.py`；未修改采集算法。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```bash
pip install -e .
python scripts/capture_real_target.py --label login daily_training sign_in --out-dir "data/real_captures/20261130_missing_targets_current" --max-attempts 3 --interval-seconds 2 --static-frame-limit 2 --foreground
python scripts/capture_real_target.py --label login daily_training sign_in --out-dir "data/real_captures/20261130_missing_targets_background" --max-attempts 1 --interval-seconds 0 --static-frame-limit 1 --background
python -m pytest tests/test_handoff.py -q -p no:cacheprovider
python -m ruff check --no-cache scripts/handoff.py tests/test_handoff.py
```
- 预期：游戏在前台且画面命中时退出 0 并生成语料；否则退出 1、保留原帧与 `stop_reason`，不生成语料。
- 外部成功判据：原帧必须显示游戏目标界面，manifest 标签/来源/SHA-256/尺寸一致，且 `input_controller_created=false`、`keyboard_mouse_input_sent=false`。
- 外部失败判据：把桌面、遮挡画面或未确认帧计入真实游戏语料，或为了获取画面自动激活/操作游戏。

【步骤2：运行验证】
- 前台请求：连接 `崩坏：星穹铁道` / `UnityWndClass` / 1920×1080 / hwnd 5180558，3 次尝试均 `screen_id=unknown`、`semantic_match=false`，`captured=false`、`stop_reason=attempt_limit`，退出码 1，实测 50.102 秒。
- 后端请求：1 次尝试同样未命中，退出码 1，实测 17.938 秒；未生成 `corpus/manifest.json`。
- 原帧核对：两次采集的 PNG 均显示 Windows 桌面与 Qoder 项目界面，不是游戏画面；因此未作为真实游戏语料。
- 窗口状态：`is_window_visible=true`、`is_iconic=false`、`is_foreground=false`，前台窗口 hwnd 为 462354；游戏窗口存在但不在前台。
- 根因判断：当前环境下后台 PrintWindow 也未取得游戏内容；继续重跑同一路径不会产生有效游戏帧，必须由用户亲自置前并导航。
- SHA-256：采集审计 `capture_audit.json` 为 `e32cd116b60300881152af307ed3e5eb4fd5be04b6f457713f3c938b5cc206fe`；首帧 `b2145efae75cf82a08a6e3a06f170bbc335520779102a607ab34acdfe19d58eb`；后台帧 `6367d4313fee93f3c50d3ff4b1ee8b4e3168e7e66aa08e3ddbb7113a769596f8`。
- 安全：两次运行均 `input_controller_created=false`、`keyboard_mouse_input_sent=false`；未激活窗口、未连接受保护内存、未上传截图。
- 交接回归：24 项 handoff 测试通过，Ruff `All checks passed!`；下一动作已加入 `blocked_by_window_visibility` 前置条件。
- 独立验证：原帧人工核对与窗口状态日志一致；真实目标语料仍未采集，本轮不判定采集通过。

【步骤3：结果自评】
- 功能跑通：采集脚本能连接窗口、保存原帧并 fail-closed 拒绝桌面帧，但未取得真实游戏目标。
- 稳定性：前台与后台两种请求均未误报成功，未生成错误语料 manifest。
- 可复用性：窗口状态审计、原始帧和失败报告可作为后续复跑基线。
- 错误闭环：已区分“窗口存在”与“窗口内容可捕获”，并把下一步限制为用户亲自置前；未绕过 learning-first。
- 评分：5.0/10。安全与失败闭环有效，真实采集目标未达成。
- 证据支持：当前窗口不在前台，现有后台通道在该环境未取得游戏内容。证据不支持：login/daily_training/sign_in 已覆盖、真实模型评测通过或总目标完成。

【步骤4：修正迭代】
- 未通过判据：两次采集均 `captured=false`，原帧为桌面。
- 根因：游戏窗口 visible 且非最小化但非前台；后台 PrintWindow 返回的也不是游戏内容。
- 修正：不自动激活窗口、不发送输入；更新 handoff，要求用户先把游戏切到前台并导航到目标，再使用新目录重跑。
- 二次验证：24 项 handoff 测试与 Ruff 通过；真实采集需用户完成窗口置前后才能复验，当前标记 blocked_by_window_visibility。

【本轮最终结果】
- 本轮功能：未通过真实采集目标；安全拒绝与证据记录通过。
- 总目标：not_complete；真实独立语料仍为 5/8，真实模型评测和真实任务闭环仍未完成。
- 保留/回退：保留两次采集的原始帧、报告、窗口状态与审计；不得把桌面帧导入真实语料。
- 下一轮最小目标：用户亲自将游戏窗口置前并进入 login、daily_training、sign_in 之一，系统再用只读脚本采集并核对原帧。
- 恢复：`/goal resume` 后先读取 `capture_audit.json`，不要重复当前失败路径；不得自动激活游戏或发送键鼠输入。
