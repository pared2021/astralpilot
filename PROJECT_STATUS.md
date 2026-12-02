# AstralPilot 项目现状梳理

- 核查日期：2026-11-19
- 项目目录：`D:\xiix`
- 项目名称：星穹领航 AstralPilot
- 项目版本：0.1.0

> 本文基于核查时实际存在的项目文件、源码、模型权重、数据库及运行报告整理。核查期间未修改源码、未重新训练、未运行游戏任务；仅检查运行环境并收集测试清单。历史运行结果与当前源码缺口分别列出。本文不包含新增技术方案、优化建议或未经确认的开发计划。

## 2026-11-26 当前实测更新

以下结果来自本轮实际运行，优先于下文 2026-11-19 历史快照：

## 2026-11-27 项目方向审计（优先于下文旧快照）

- **当前事实**：1143 项测试通过，但只证明源码与合成路径；四任务真实闭环均未验证。真实非战斗六目标覆盖仍为 2/6，daily 0/10、main_story 0/4；扩展语料已有 1 张真实 `light_cone_detail` 和 1 张测试复核的真实 `dialog` 样本，原始 2 张未知帧仍在待人工复核队列，现已有仅供人工参考的 `dialog` 标签建议。
- **模型事实**：部署模型为 21 类，训练集 2241 张、24 类标签，指标来自合成验证；`interact_prompt` 验证准确率 0，`world` 为 0.7179。`iteration_history.json` 只有 1 条 accepted 记录，未形成持续自动重训闭环。扩展真实样本已有 `light_cone_detail` 与测试复核 `dialog`，但两者尚未进入部署模型。
- **优先修正**：第 178 轮已修复默认真实控制器的 `require_foreground` 传递与 `target_hwnd` 绑定；第 179 轮已修复 chest/farming 预算耗尽误报成功和 farming 奖励重复计数。第 188 轮只读定位手机菜单“指南”入口，但尚未进入指南页或验证每日实训。剩余优先项仍是真实语料覆盖与真实任务闭环。
- **文档纠偏**：下文旧节中“CLI --real 未接线”“F11/F12 未接线”“只有合成模板”已过时；当前 CLI 真实模式与热键已接线，真实模板也已存在，但安全与业务闭环仍有缺口。
- **阶段方向**：停止继续堆叠 GUI 建议/展示，按 `correctness → safety → real data → real closed loop` 推进。完成语义和前台安全接线已完成；第 189 轮确认历史帧无指南页候选，第 190 轮实现严格只读捕获门禁，第 191 轮已把 `guide_page` 接入 GUI 目标采集页并禁用其语料导入；第 192 轮真实采集确认当前游戏窗口未启动，并补齐窗口缺失的 fail-closed 报告契约；第 193 轮新增真实样本逐标签评测器，并修正可复用感知运行器漏加载真实界面 YAML 的问题；第 194 轮确认“dialog OCR 乱码”是终端打印编码误判，真正根因是 dialog 节点缺少 OCR 语义组。接入 `Enter+旁听` 与 `自动+加速` 后，同一四帧评测从 3/4 提升到 4/4；第 195 轮对历史 158 个唯一真实帧做新标签审计，找到 14 张 dialog 和 20 张 light_cone_detail 强候选，联系表已视觉检查；第 196 轮生成 34 条 `pending_review` 候选清单，校验原图/副本哈希、严格 16:9、逐条 OCR 与融合证据，清单首次发布后不可变，重复运行字节不变；第 197 轮实现独立人工复核落盘，`decision/label/reviewer` 写入队列哈希固定的 JSONL，保留证据快照、复验决定摘要并拒绝冲突/符号链接/快照竞态；第 198 轮实现已复核候选受控导入，校验决定、队列、候选快照和原帧哈希后事务发布 corpus/JSONL/UINet，拒绝 test-only、非空 JSONL、符号链接与冲突回执。成功路径仅用临时夹具验证，真实 test-only 决定零发布拒绝。第 199 轮已接入 GUI 逐条候选复核与独立显式导入：真实窗口加载 34 条候选并显示原图/OCR/NN/融合证据，首条 test-only 决定保持复核/导入禁用；预览使用校验时字节快照，标签限制为 dialog/light_cone_detail，跨建议标签必须备注，复核目录拒绝符号链接，关闭时等待 worker 退出。下一步由用户在 GUI 逐条确认候选，再评估真实标签召回/OOD；用户启动游戏后仍可继续采集真实指南页正例。不发送真实输入、不训练模型、不把局部识别计作任务完成。
- **审计证据**：`data/reports/project_direction_audit_20261126/summary.json`。

- GUI 可正常启动：`python -m astralpilot.launcher --check` 通过；正常 Windows 窗口截图为 `data/reports/gui_status_20261126.png`（1360×860），中文和 10 个导航页显示正常；第 199 轮新增“候选复核”页，真实窗口截图见 `data/reports/iteration199_gui_candidate_review/candidate_review_gui.png`。
- 练习模式可用：`python scripts/run_gui.py --offscreen --mock --smoke` 完成 8 页切换和 5 步任务；修复总步数预算后严格停在 5 步。
- 四大任务最新合成端到端实测 4/4 通过：daily 50 步、main_story 87 步、chest 254 步（10 箱）、farming 365 步，识别准确率均为 100.0%（模板+OCR、NN 关闭、seed=0）。当前 chest/farming 报告位于 `data/reports/iteration179_completion_semantics/`。
- 全量回归 `1143 passed in 123.05s`。
- 真实游戏仍未完成四任务闭环；项目已验证真实菜单点击、按键开/关、活动/任务入口和五分类切换。任务列表滚动实测无效；第 188 轮已从真实手机菜单帧只读定位“指南”中心 `(1342,797)`。第 189 轮确认历史帧无指南页候选；第 190 轮新增 `guide_page` 严格只读捕获门禁，真实手机菜单和任务页负例均拒绝；第 191 轮已把 `guide_page` 接入 GUI 目标采集页，可见 Windows 窗口确认预选目标、预检/导入按钮和语料路径均禁用；第 192 轮真实只读采集返回 `GameWindowNotFoundError`，报告明确 `game_window_connected=false/stop_reason=window_not_found`，未产生帧或语料。
- 当前真实非战斗语料审计为 2/6：`world/map` 已覆盖，`login/main_menu/daily_training/mail` 仍缺失；报告：`data/reports/iteration191_gui_guide_page_capture/real_coverage.json`。
- 第 137 轮新增 JSONL 标注导入器：真实 battle JSONL 导入 1 张、三份同帧导出去重为 1 张，`UiDataset` 读取通过；证据：`data/reports/iteration137_jsonl_dataset/`。
- 第 138 轮把 JSONL 导入接入 `train`：48 张合成基础图 + 1 张真实 battle 标注实际完成 1 轮 CPU 训练，合并 49 张，产出 `uinet.pt/uinet_best.pt/uinet.onnx/uinet_ood.npz/train_report.json`；证据：`data/reports/iteration138_jsonl_train/`。
- 第 139 轮新增项目 capture-only 真实帧导入器：一张 1920×1080 `world` 帧进入 manifest、JSONL 和 UINet 数据集，感知回放识别为 `world`，覆盖从 0/6 推到 1/6；证据：`data/reports/iteration139_real_world_sample/`。
- 第 140 轮新增已验证真实截图归一化导入器：1365×768 真实地图帧校验来源 SHA-256 后缩放为 1920×1080，进入 manifest/JSONL/UINet 数据集，感知回放识别为 `map`，覆盖从 1/6 推到 2/6；证据：`data/reports/iteration140_real_map_sample/`。
- 第 141 轮新增有界只读目标捕获器：真实捕获曾把“背包·光锥”误判为 `main_menu`，视觉核验后拒绝；新增 `known=true` 与置信度门禁，6 次复测全部拒绝，未发布误标语料，覆盖保持 2/6；证据：`data/reports/iteration141_real_main_menu_sample/`。
- 第 142 轮给目标捕获增加 OCR 语义关键词门禁：真实背包/地图/世界均不匹配，mock main_menu/login 正例命中；4 次真实捕获全部 `known=false/semantic_match=false`，未发布语料，覆盖保持 2/6；证据：`data/reports/iteration142_target_semantics/`。
- 第 143 轮把目标捕获扩展为多标签等待：`daily_training/mail` 6 次真实采样全部 `known=false/semantic_match=false`，未发布语料，覆盖保持 2/6；证据：`data/reports/iteration143_real_target_sample/`。
- 第 144 轮给融合识别增加完整 OCR 语义组：真实 `phone_menu` 变为 `known=true/confidence=0.892`，背包仍 `known=false`；修复实训任务文案子串误触发 `interact_prompt` 的偶发回归，基线/NN 四任务均恢复 4/4、识别率 100%；证据：`data/reports/iteration144_ocr_fusion_summary.json`。
- 第 145 轮新增目标捕获报告导入器：成功报告必须通过只读模式、窗口、manifest、SHA-256、严格 16:9、known+置信度+语义命中门禁才发布 JSONL/训练集；9 项聚焦测试和 721 项全量回归通过。真实两帧均为 `battle/known=false`，导入器按 `captured=true` 门禁拒绝且未生成发布物，覆盖保持 2/6；证据：`data/reports/iteration145_target_import/`。
- 第 146 轮给 `mail` 增加完整 OCR 语义组：`邮件+一键领取/全部领取/已领取/帕姆/系统` 可在 NN 拒识时提供强证据；mock mail 候选分 3.1068→3.2482，六帧诊断仍 6/6，NN daily 保持 50 步、识别率 100%；真实光锥/背包两帧仍 `battle/known=false` 且 mail 语义不命中；证据：`data/reports/iteration146_mail_semantics/`。
- 第 147 轮给 `daily_training` 增加完整 OCR 语义组：`每日实训/星际和平指南` 与 `活跃度/领取奖励/前往/每日实训` 组合可在 NN 拒识时确认界面；真实 mock OCR + 强制 NN 拒识对照从 `unknown/known=false` 变为 `daily_training/known=true`，NN daily 保持 50 步、识别率 100%；真实 phone_menu/battle 负例不命中；证据：`data/reports/iteration147_daily_semantics/`。
- 第 148 轮给 `main_menu` 增加完整 OCR 语义组：`开始探索` 与 `副本挑战/手机地图/星穹铁道/主线已全部完成` 组合可在 NN 拒识时确认界面；受控对照从 `unknown/known=false` 变为 `main_menu/known=true`，六帧诊断仍 6/6，NN daily 保持 50 步、识别率 100%；真实 battle 负例不命中；证据：`data/reports/iteration148_main_menu_semantics/`。
- 第 149 轮给 `login` 增加完整 OCR 语义组，并修复 required-anchor 在 OCR 语义组前提前否决的问题；现在完整语义组可等价满足强证据门禁，普通关键词仍不能绕过。受控对照从 `unknown/known=false` 变为 `login/known=true`，login 候选分 2.2558→2.3975，NN daily 保持 50 步、识别率 100%；证据：`data/reports/iteration149_login_semantics/`。
- 第 150 轮新增 GUI「目标采集」页：可选择 login/main_menu/daily_training/mail，设置有界只读采集参数，显示最近帧与融合结果，captured=true 后独立执行校验导入；页面明确不发送键鼠输入。10 项 GUI 测试、九页 offscreen 冒烟、页面截图和 772 项全量回归通过；证据：`data/reports/iteration150_gui_target_capture/`。
- 第 151 轮给目标采集增加中途取消：`stop_event` 在尝试前和等待间隔处响应，GUI 停止按钮与关闭窗口都会请求停止；真实窗口 8 秒取消实测只完成 1 次尝试，`cancelled=true/stop_reason=cancelled/corpus_exists=false`。27 项聚焦、九页冒烟、776 项全量回归通过；证据：`data/reports/iteration151_capture_cancel/`。
- 第 152 轮给目标报告导入增加事务回滚：发布前拒绝非空数据集，失败时恢复 corpus manifest、删除本次新图、恢复 JSONL/报告、删除或复原数据集；重复 capture 不误删。15 项聚焦与 782 项全量回归通过；证据：`data/reports/iteration152_import_rollback/`。
- 第 153 轮新增目标导入只读预检：复用报告/capture 校验，提前报告非空数据集、路径冲突、重复 capture 与标签冲突；`--preflight-only` 不写任何发布物。当前真实帧为 phone_menu，未捕获缺失目标；22 项聚焦与 789 项全量回归通过；证据：`data/reports/iteration153_import_preflight/`。
- 第 154 轮把导入预检接入 GUI：新增“只读预检”按钮和结果区，采集成功后导入按钮保持禁用，只有 `preflight.passed=true` 才可导入；预检失败/异常显示错误并可重试。17 项 GUI 测试、截图、九页冒烟和 794 项全量回归通过；证据：`data/reports/iteration154_gui_import_preflight/`。
- 第 155 轮把 NN/OOD 证据接入目标采集链路：capture attempt 保留 `nn/sources/reason/candidates/model/timing`，GUI 显示 NN known、OOD、model、Top labels 和融合来源；真实报告已验证字段存在。32 项聚焦、截图、九页冒烟和 794 项全量回归通过；证据：`data/reports/iteration155_nn_evidence/`。
- 第 156 轮给离线感知增加任务进度快照：`task_snapshot/task_snapshots` 包含 progress、子目标 done、required_completed/total、complete；真实帧输出 `progress={}`、`complete=false`、`required_completed=1/10`。4 项聚焦与 798 项全量回归通过；证据：`data/reports/iteration156_task_snapshot/`。
- 第 157 轮新增有界只读任务观察器：跨帧单调累积 progress/子目标 done，支持 fixture 序列、真实窗口、attempt limit、interval 和 cancel；真实单帧报告 `complete=false/stop_reason=attempt_limit/required_completed=1/10`，未创建输入控制器、未发送键鼠输入。7 项聚焦与 805 项全量回归通过；证据：`data/reports/iteration157_task_observer/`。
- 第 158 轮把观察器接入“目标采集”页：新增任务/次数/间隔/目录、开始停止、完成度与子目标摘要；真实 GUI 单帧观察 `complete=false/stop_reason=attempt_limit/required_completed=0/10`，未创建输入控制器、未发送键鼠输入。23 项 GUI 聚焦、截图、九页冒烟和 811 项全量回归通过；证据：`data/reports/iteration158_gui_task_observer/`。
- 第 159 轮参数化 GUI 观察验证脚本并完成真实三帧观察：三帧哈希均不同，识别依次为 unknown/dialog/phone_menu，聚合 `complete=false/required_completed=0/10/stop_reason=attempt_limit`，未创建输入控制器、未发送键鼠输入。4 项参数测试与 815 项全量回归通过；证据：`data/reports/iteration159_gui_multi_frame/`。
- 第 160 轮修正只读观察 fail-closed 口径：界面型子目标必须 `known=true` 且 screen_id 匹配才算完成；真实三帧中 phone_menu 已知但其余未知，聚合保持 0/10，未误报进度。35 项聚焦与 817 项全量回归通过；证据：`data/reports/iteration160_fail_closed_observer/`。
- 第 161 轮为只读观察报告新增逐帧 OCR/NN/OOD/DRY-RUN 诊断和屏幕、进度、子目标、重复帧时间线；最终真实 GUI 八帧产生 7 个屏幕事件、0 个进度事件，全部 known=false，聚合保持 0/10；两次 main_menu 估计均对应背包/光锥覆盖层，未误报完成、未发送键鼠输入。同时修复覆盖审计重复 `--manifest` 只保留最后一组的问题，28 项聚焦通过，重复与单参数多值结果一致。证据：`data/reports/iteration161_observer_timeline/`。
- 第 162 轮为 `main_menu/stamina_farm` 增加完整高置信背包/光锥 OCR 排斥组，并禁止被否决的 NN 候选通过兜底返回；受控正例+覆盖层+NN=0.99 从 `main_menu/known=true/conf=0.9382` 变为 `unknown/known=false`。真实第 5/7 帧回放均保持未知且未发送输入；26 项聚焦、64 项认知回归、830 项全量回归通过，baseline/NN 四任务仍为 50/87/356/365 步、100% 识别。证据：`data/reports/iteration162_main_menu_overlay_veto/`。
- 第 163 轮把 `state_candidates/vetoed` 明细接入感知 worker、目标捕获报告、画面识别页和目标采集页；真实第 5/7 帧均显示全部 9 条否决，包含 `main_menu/stamina_farm: veto:OCR排斥组['背包', '光锥']`。修复同目录复测标注图冲突，188 项聚焦、835 项全量回归通过，两个 GUI 截图验证通过，未发送输入。证据：`data/reports/iteration163_gui_veto_evidence/`。
- 第 164 轮为目标采集增加可配置静态帧宽限（默认 3），API/CLI/GUI 统一传参；迟到目标测试在 3 张相同帧后成功捕获，真实窗口 6 帧均 unknown、走满 attempt_limit，未发送输入。42 项聚焦、839 项全量回归通过。证据：`data/reports/iteration164_target_static_grace/`。
- 第 165 轮为目标采集增加逐次实时进度回调：GUI 显示尝试次数、当前界面、known、置信度、重复帧计数并更新当前帧预览；真实 GUI 四帧均 unknown，第一次事件即显示 `1/4` 并保存采集中截图，未发送输入。47 项聚焦、844 项全量回归通过。证据：`data/reports/iteration165_capture_live_progress/`。
- 第 166 轮把采集进度事件持久化到正式报告，并新增只读回放 CLI：真实 GUI 4 个事件与磁盘报告完全一致，回放顺序 1→4、4 张帧全部存在；34 项聚焦、855 项全量回归通过，覆盖保持 2/6，未发送输入。证据：`data/reports/iteration166_capture_report_replay/`。
- 第 167 轮新增历史真实截图缺失目标审计器：两批共 158 个唯一帧全部审计成功，四个目标均无 strong/semantic 候选，确认现有历史工件无法补齐覆盖；31 项聚焦、862 项全量回归通过，未发送输入。证据：`data/reports/iteration167_missing_target_artifact_audit/`。
- 第 168 轮新增可复用真实感知运行器：122 帧审计耗时从 687.19 秒降到 408.81 秒，12 帧同帧对照提速 1.91 倍且识别输出零差异；118 项聚焦、870 项全量回归通过，覆盖保持 2/6，未发送输入。证据：`data/reports/iteration168_reusable_perception/`。
- 第 169 轮把跨帧重组件复用接入只读任务观察器：6 帧真实历史序列提速 1.36 倍且帧结果/聚合/时间线一致，GUI 真实窗口三帧观察确认 `reuse_engine=true`；142 项聚焦、871 项全量回归通过，未发送输入。证据：`data/reports/iteration169_observer_engine_reuse/`。
- 第 170 轮把跨帧重组件复用接入目标采集：6 帧真实序列提速 1.38 倍且采集感知字段零差异，GUI 真实四帧采集确认 `reuse_engine=true`；59 项聚焦、872 项全量回归通过，未发布语料、未发送输入。证据：`data/reports/iteration170_target_capture_engine_reuse/`。
- 第 171 轮补齐真实“光锥详情”识别：OCR 强语义节点使真实帧从 `dialog/known=false/conf=0.4317` 变为 `light_cone_detail/known=true/conf=0.7381`，GUI 观察一致；63 项聚焦、880 项全量回归通过，未发送输入。证据：`data/reports/iteration171_real_light_cone_detail/`。
- 第 172 轮加入光锥详情只读任务建议：观察报告和 GUI 提示“手动返回手机或背包后继续任务”，`input_sent=false`，任务仍 0/10；45 项聚焦、884 项全量回归通过。证据：`data/reports/iteration172_readonly_task_suggestion/`。
- 第 173 轮把建议变化加入观察时间线：真实“光锥详情→主界面”序列记录 raised→cleared，GUI 连续两帧只记录一次 raised；22 项聚焦、886 项全量回归通过，未发送输入。证据：`data/reports/iteration173_suggestion_timeline/`。
- 第 174 轮在 GUI 观察摘要中显示建议事件计数：真实两帧显示 `出现1｜消失0｜变化0`，与时间线一致；31 项聚焦、887 项全量回归通过。证据：`data/reports/iteration174_gui_suggestion_counts/`。
- 第 175 轮在 GUI 中显示建议事件明细：按 attempt/kind/message 展示，最多 6 条并标注总数；真实两帧显示 `#1 suggestion_raised`，验证脚本增加可见性门禁，32 项聚焦、888 项全量回归通过。证据：`data/reports/iteration175_gui_suggestion_details/`。
- 第 176 轮让只读观察器按每日任务的聚合子目标进度生成手动下一步建议：真实 world/map 帧均提示返回主界面，GUI 光锥详情特例保持不变，63 项聚焦、902 项全量回归通过。证据：`data/reports/iteration176_task_aware_suggestions/`。
- 第 177 轮扩展主线推进只读建议：真实 map→world 序列产生 `enter_world→advance_story_chapter`，GUI 主线观察显示 0/4 且保留光锥详情特例，69 项聚焦、908 项全量回归通过。证据：`data/reports/iteration177_main_story_suggestions/`。
- 第 178 轮修复默认真实控制器前台接线：`require_foreground` 传入 Win32/DirectInput 控制器，真实 capture 打开后绑定 `target_hwnd`；新增 4 项安全测试，156 项聚焦、912 项全量回归通过，未发送真实输入。证据：`data/reports/iteration178_foreground_guard_wiring/`。
- 第 179 轮修正 chest/farming 完成语义：预算耗尽改为 `TaskTimeoutError`，chest 默认有界目标统一为 10 箱，farming 奖励弹窗按访问去重；chest 254 步、farming 365 步合成 e2e 均通过，18 项聚焦、920 项全量回归通过。证据：`data/reports/iteration179_completion_semantics/`。
- 第 180 轮新增只读观察帧导入器：校验真实窗口、known、逐帧 SHA-256 和无输入证据，将 1 张真实 `light_cone_detail` 帧导入 corpus/JSONL/UINet 数据集；13 项聚焦、929 项全量回归通过。该标签尚未进入部署模型，六目标覆盖仍 2/6。证据：`data/reports/iteration180_real_observation_import/`。
- 第 181 轮新增真实拒绝帧复核队列：当前窗口两帧均为 unknown/interact_prompt，四个缺失目标未命中；按 SHA-256 去重入队并保存 OCR/NN/语义证据，`pending_review=2`，不自动标标签、不写 corpus/dataset。5 项聚焦、934 项全量回归通过，覆盖仍 2/6。证据：`data/reports/iteration181_missing_target_probe/`。
- 第 182 轮新增人工复核落盘 CLI：显式标签和复核人才能将 pending_review 改为 reviewed，已复核标签不可覆盖；在真实队列副本上验证 `dialog` 落盘，原始队列哈希未变。5 项聚焦、939 项全量回归通过，不写 corpus/dataset。证据：`data/reports/iteration182_rejection_review/`。
- 第 183 轮新增已复核拒绝帧导入器：强制 reviewed/human_label/reviewer、SHA-256 和无输入证据，pending_review 拒绝发布；真实队列副本中的 dialog 帧成功进入 corpus/JSONL/UINet 数据集，原队列未变。7 项聚焦、946 项全量回归通过，六目标覆盖仍 2/6。证据：`data/reports/iteration183_reviewed_rejection_import/`。
- 第 184 轮新增复核帧标签建议：基于已保存 OCR/NN 证据生成 `proposed_label/proposal_reason`，真实队列副本两张帧均建议 `dialog`，但仍为 `pending_review/human_label=null`，原清单哈希未变。12 项聚焦、958 项全量回归通过，未导入、未计覆盖、未发送输入。证据：`data/reports/iteration184_rejection_label_suggestions/`。
- 第 185 轮把真实 `task_menu` 接入 ScreenGraph/DailyTask：新增任务页节点、手机菜单任务入口和 Esc 返回边，未添加未验证的每日实训跳转；真实前后帧回放为 `phone_menu/known=true/conf=0.892` 与 `task_menu/known=true/conf=1.0`，任务页决策保持 WAIT 并提示人工操作。聚焦回归与 966 项全量回归通过，未发送输入、未计覆盖。证据：`data/reports/iteration185_task_menu_integration/`。
- 第 186 轮新增真实任务页分类只读识别：前四类使用 selected 模板，冒险任务使用精确标题 OCR；五张历史真实帧全部识别正确，低置信和歧义拒绝测试通过，978 项全量回归通过。未连接游戏、未发送输入、未计覆盖。证据：`data/reports/iteration186_task_menu_categories/`。
- 第 187 轮把任务页分类接入只读观察报告：逐帧写入分类/置信度/来源，时间线记录 observed/changed/cleared；修复标题 OCR 列表干扰和 required-anchor 只认“全部任务”的问题，真实五帧报告五类全对，988 项全量回归通过。未发送输入、未计覆盖。证据：`data/reports/iteration187_task_menu_observer/`。
- 第 188 轮新增手机菜单“指南”入口只读定位器：要求“指南+导航+任务”完整 OCR 语义组，低置信或多候选拒绝；真实帧定位中心 `(1342,797)`、置信度 `0.99992`，9 项聚焦、997 项全量回归和 Ruff 通过。未连接游戏、未点击、未计覆盖。证据：`data/reports/iteration188_phone_guide_entry/`。
- 第 189 轮新增历史真实帧指南页 OCR-only 审计器：复用第 167 轮 214 文件/158 唯一帧批次，保留逐帧 OCR、分数、矩形和 SHA-256；实测 `strong=0/semantic_only=0/rejected=158`、`invalid_frames=0`、耗时 `486310.484ms`，13 项聚焦、相关 21 项回归和 1010 项全量回归通过。未连接游戏、未发送输入、未计覆盖。证据：`data/reports/iteration189_guide_page_audit/`。
- 第 190 轮新增 `guide_page` 严格只读捕获：标题与任一实训主词逐条 OCR≥0.90 才捕获，低分、跨条拼接、其他界面和自定义关键词绕过均拒绝；真实手机菜单/任务页负例通过，合成正例 `guide_page/would_capture=true`，图节点无主动动作；17 项指南测试、9 项 daily 语义、31 项相关回归和 1025 项全量回归通过。未连接游戏、未发送输入、未计覆盖。证据：`data/reports/iteration190_guide_page_capture/`。
- 第 191 轮把 `guide_page` 接入 GUI 目标采集页：下拉框新增“星际和平指南”，采集成功后预检/导入按钮保持禁用，路径区明确“不计六目标覆盖”；新增 `--target guide_page` 可复现启动入口，并在解析参数前修正 Windows 中文帮助输出编码。30 项 GUI 聚焦、Ruff、offscreen 验证、可见 Windows 窗口语义/截图验证和 1028 项全量回归通过；未创建输入控制器、未发送真实键鼠、未计覆盖。证据：`data/reports/iteration191_gui_guide_page_capture/`。
- 第 192 轮执行真实 `guide_page` 只读采集：当前游戏窗口未启动，捕获器返回 `GameWindowNotFoundError`；新增 `game_window_connected/stop_reason/next_action` 报告契约，窗口缺失时明确 `false/window_not_found/请先启动游戏`，其他异常为 `error`，成功打开窗口后为 `true`。23 项捕获聚焦、70 项相关回归、Ruff 和 1029 项全量回归通过；未产生帧、未创建输入控制器、未发送键鼠、未计覆盖。证据：`data/reports/iteration192_real_guide_page_capture/`。
- 第 193 轮新增真实样本逐标签评测器：校验 manifest/SHA-256/严格 16:9，排除 fixture、重复和跨标签冲突，复用模板/OCR/UINet 融合并输出逐帧与逐标签汇总。首轮实测 2/4，发现 `RealPerceptionRunner` 漏加载 `real_light_cone_detail.yaml`；改为加载全部界面 YAML 后同一四帧复跑为 3/4。5 项评测聚焦、14 项相关回归、Ruff 和 1034 项全量回归通过；未连接游戏、未发送输入、未计覆盖。证据：`data/reports/iteration193_real_sample_evaluation/`。
- 第 194 轮新增真实 `dialog` OCR 有界变体验证器：16 个全屏/ROI/二值化/放大变体中 3 个语义命中，最佳 `full_binarize` 命中标题+副标题和 `Enter+旁听`。复核 JSON 确认 OCR 文本正常，此前“OCR 乱码”是终端打印编码误判；真正根因是 dialog 节点缺少 OCR 语义组。接入 `Enter+旁听` 与 `自动+加速` 后，同一四帧真实评测从 3/4 提升到 4/4，`dialog` 恢复 `known=true/confidence=0.892`。7 项聚焦、25 项相关回归、Ruff 和 1041 项全量回归通过；未连接游戏、未发送输入、未计覆盖。证据：`data/reports/iteration194_dialog_ocr_variants/`。
- 第 195 轮新增历史真实帧 `dialog/light_cone_detail` 候选审计器：复用第 167 轮 214 文件/158 唯一帧输入，按 SHA-256 去重，逐帧运行模板/OCR/UINet 融合并保存 OCR 分数、矩形、NN 与候选等级。实测 `dialog strong=14`、`light_cone_detail strong=20`、`semantic_only=0`、坏帧 0，耗时 465649.75ms；两张联系表已视觉检查，未发现邻近界面冒充。6 项聚焦、28 项相关回归、Ruff 和 1047 项全量回归通过；未连接游戏、未发送输入、未导入、未计覆盖。证据：`data/reports/iteration195_dialog_lightcone_audit/`。
- 第 196 轮新增审计候选人工复核队列：只接受 strong 候选，校验固定语义组、逐条 OCR 分数与 `[x,y,w,h]` 矩形、顶层/逐帧融合一致性、严格 16:9、原图/副本 SHA-256 和安全字段；首次发布 34 条 `pending_review`（dialog 14/light_cone_detail 20），二次运行 34 条全部去重且清单字节不变。清单发布后不可变，新增候选必须使用新目录；未写 corpus/dataset、未发送输入、未计覆盖。证据：`data/reports/iteration196_audited_candidate_review_queue/`。
- 第 197 轮新增审计候选独立人工复核落盘：显式 `decision/label/reviewer` 写入 `data/review_decisions/<队列哈希>.reviews.jsonl`，保存候选 OCR/NN/融合证据快照和 `decision_sha256`；拒绝冲突决定、符号链接、固定临时名竞态和队列快照竞态。真实候选的 test-only 决定复跑 `already_recorded=true`，原 34 条队列哈希不变；未写 corpus/dataset、未发送输入、未计覆盖。证据：`data/reports/iteration197_audited_candidate_review/`。
- 第 198 轮新增已复核审计候选受控导入：只接受显式 accept、有效 label/reviewer/decision_sha256 和一致候选快照，校验原帧 SHA-256/严格 16:9 后事务发布 corpus/JSONL/UINet；拒绝 test-only、非空 JSONL、符号链接、冲突回执，失败回滚并支持幂等回执。临时夹具成功导入且 UiDataset 可读取，真实 test-only 决定退出码 1 且零发布；未修改源队列/决定、未发送输入、未计覆盖。证据：`data/reports/iteration198_reviewed_candidate_import/`。
- 第 199 轮新增 GUI「候选复核」页：加载不可变队列后逐条显示原图、OCR/NN/融合证据与 proposed_label；用户必须显式输入 reviewer、标签和 accept/reject，写入决定后第二次点击才能导入。标签限制为 dialog/light_cone_detail，跨建议标签必须备注；预览使用加载时校验的字节快照，复核目录拒绝符号链接，worker 完成/关闭有明确状态与退出等待。62 项聚焦、111 项相关回归和 Ruff 通过；真实 Windows 窗口加载 34 条候选，首条 test-only 决定保持复核/导入禁用，源队列与决定哈希不变，未创建发布目录、未发送输入、未训练模型、未计覆盖。证据：`data/reports/iteration199_gui_candidate_review/`。
- 第 200 轮新增已复核候选导入评测器：扫描事务导入回执并复验决定、队列、capture、JSONL 与 dataset 哈希，只评测显式 accept；test-only 排除，fixture 由结构化 `meta.fixture/receipt.fixture` 标记并默认排除，`--allow-fixtures` 仍不计真实覆盖，CLI 只认真实评测通过。逐帧复用真实感知并输出逐标签 screen/known 匹配和描述性 OOD；坏回执、跨标签冲突和零真实导入均 fail-closed。15 项聚焦、61 项相关回归、1143 项全量回归和 Ruff 通过；真实默认目录 0 回执、0 样本、`evaluation_passed=false/real_evaluation_passed=false`，退出码 1。证据：`data/reports/iteration200_reviewed_import_evaluation/`。

## 1. 项目背景与核心目标

### 1.1 项目定位

星穹领航 AstralPilot 是《崩坏：星穹铁道》的自动化助手，不是游戏本体。

现有文档将其定位为计算机视觉、GUI Agent 和自我改进闭环的工程研究项目，主要使用自建合成环境开发与验证。

依据：[README.md](README.md)、[免责声明](docs/DISCLAIMER.md)。

### 1.2 已记录的核心目标

- 每日任务：签到、邮件领取、派遣、每日实训及奖励领取。
- 主线推进：对话、过场、战斗和章节推进。
- 宝箱开启：发现目标、移动接近、交互开箱。
- 锄大地：大世界巡逻、清怪、采集和顺路开箱。
- 界面识别同时使用模板、OCR 和本地神经网络。
- 保存运行经验、伪标签和未知画面，支持后续模型迭代。
- 在没有真实游戏的情况下完成自动化回归验证。

早期[调研报告](docs/RESEARCH.md)的目标矩阵还列有“体力刷本”，但当前注册的业务任务只有上述四类，不能将体力刷本列为已经完成的独立闭环。

### 1.3 目标效果

根据当前画面持续识别、决策和操作，而不是只回放固定按键路线。

**真实游戏上的完整目标目前没有验证完成。**

## 2. 已确定的技术方案

### 2.1 技术路线与运行环境

| 项目 | 核查结果 |
|---|---|
| 语言与平台 | Python，Windows 桌面程序 |
| 项目 Python 要求 | Python ≥3.10 |
| 当前解释器 | Python 3.12.10 |
| 当前 GPU | NVIDIA GeForce RTX 3060 Ti，8 GiB 显存 |
| 当前 CUDA 状态 | PyTorch 检查结果为可用 |
| GUI | PySide6 + Fluent Widgets |
| 配置 | YAML 与代码内置默认值 |
| 经验存储 | SQLite |
| 运行报告 | JSON |

输入输出边界为屏幕截图和用户态键鼠输入。项目文档明确不使用游戏内存读写、DLL 注入或内核驱动。

### 2.2 已实现的技术组成

| 环节 | 当前采用的实现 |
|---|---|
| 截图 | mss、Win32 PrintWindow、文件回放、合成环境截图 |
| 图像识别 | OpenCV 模板匹配、SIFT、HSV 颜色检测 |
| 文字识别 | RapidOCR、ONNX Runtime |
| 神经网络 | 自研 PilotNet 残差 CNN，多标签分类与特征输出 |
| 未知画面判定 | kNN、Mahalanobis、置信度标定 |
| 界面导航 | YAML 界面图、最短路径规划、任务处理器 |
| 大世界移动 | 小地图目标检测、视觉伺服、转向校准、航位推算、覆盖记忆与前沿探索 |
| 动作后端 | Win32 SendInput、pydirectinput、PostMessage、MockController |
| 经验与学习 | SQLite、表格 Q-learning、伪标签采集、人工标注、手动模型迭代 |
| 验证环境 | 自建 mockgame，包含界面、世界实体、对话、战斗和扰动 |

### 2.3 本地模型与部署方式

#### PilotNet

实际权重为 [assets/models/uinet.pt](assets/models/uinet.pt)，核查时已成功读取权重配置。

| 配置项 | 实际值 |
|---|---|
| 参数量 | 7,785,013 |
| 输入尺寸 | 448×256 |
| 分类输出 | 21 个标签 |
| embedding 输出 | 128 维 |
| 主干特征 | 384 维 |
| 数据来源 | 合成数据 |
| 加载方式 | Python 进程直接加载 |
| 默认推理路径 | 优先 PyTorch + CUDA |

PilotNet 不是外部下载的大语言模型或视觉语言大模型。

已有模型文件：

- [uinet.pt](assets/models/uinet.pt)：主权重。
- [uinet_best.pt](assets/models/uinet_best.pt)：最佳检查点。
- [uinet.onnx](assets/models/uinet.onnx)：ONNX 权重。
- [uinet_ood.npz](assets/models/uinet_ood.npz)：OOD 数据。
- [train_report.json](assets/models/train_report.json)：训练报告。

项目中的“24 类”指原始数据集范围。当前模型将 `loading`、`login`、`story_complete` 留作开集评测，因此实际分类头为 21 类。

#### OCR 模型

当前安装的 RapidOCR 包内已有：

- PP-OCRv4 中文检测模型。
- PP-OCRv4 中文识别模型。
- PP-OCR mobile v2.0 方向分类模型。

代码通过 `RapidOCR()` 加载包内默认配置，没有项目自定义 OCR 权重配置。

依据：[astralpilot/perception/ocr.py](astralpilot/perception/ocr.py)，第 70—93 行。

#### 大模型服务状态

在本项目核查范围内，未发现已部署的 Ollama、Qwen、Llama、UI-TARS 等大模型服务。

### 2.4 全部声明依赖

以下为 [pyproject.toml](pyproject.toml) 声明的直接依赖及核查时查到的本机版本，不包含整个 Python 环境中与本项目无关的软件包。

| 依赖 | 声明要求 | 本机状态 |
|---|---|---|
| numpy | ≥1.24 | 2.4.6 |
| opencv-python | ≥4.8 | 包元数据未查到；`cv2` 可正常导入，版本 4.13.0 |
| mss | ≥9.0 | 10.2.0 |
| Pillow | ≥10.0 | 12.3.0 |
| PyYAML | ≥6.0 | 6.0.3 |
| psutil | ≥5.9 | 7.2.2 |
| pywin32 | ≥306，Windows | 312 |
| pydirectinput | ≥1.0.4，Windows | 1.0.4 |
| pynput | ≥1.7，Windows | 1.8.2 |
| torch | ≥2.1，可选 NN 依赖 | 2.11.0+cu126 |
| torchvision | ≥0.16，可选 NN 依赖 | 0.26.0+cu126 |
| onnx | ≥1.15，可选 NN 依赖 | 1.22.0 |
| onnxruntime | ≥1.17，可选 NN 依赖 | 1.27.0 |
| rapidocr-onnxruntime | ≥1.3，可选 OCR 依赖 | 1.4.4 |
| PySide6 | ≥6.6，可选 GUI 依赖 | 6.11.1 |
| PySide6-Fluent-Widgets | ≥1.5，可选 GUI 依赖 | 1.11.2 |
| pytest | ≥7.4，开发依赖 | 9.1.0 |
| pytest-cov | ≥4.1，开发依赖 | 未安装 |
| ruff | ≥0.1，开发依赖 | 0.15.20 |
| setuptools | ≥68，构建依赖 | 81.0.0 |

### 2.5 整体运行逻辑

当前引擎运行顺序：

```text
获取画面
  → 模板 / OCR / 神经网络感知
  → 界面状态估计
  → 任务与导航决策
  → 执行动作
  → 记录反馈、更新 Q 值、保存经验及样本
```

置信度不足时会追加 OCR 复核。

模型重训目前通过 CLI 或 GUI 手动触发，不是每次运行自动完成。

主循环依据：[astralpilot/runtime/engine.py](astralpilot/runtime/engine.py)，第 185 行起。

## 3. 已完成的内容

### 3.1 已存在的功能模块

截图、感知、状态估计、界面规划、大世界导航、动作控制、经验存储、四类业务任务、引擎装配、GUI、模型训练及诊断脚本均已有实际代码，不是只有目录或接口。

合成环境已有：

- 24 个界面状态。
- 宝箱、敌人、采集物、NPC、传送点。
- 三章合成主线及对话树。
- 战斗、结算、弹窗、断线等状态。
- north-up、heading-up 两种小地图约定。
- 数据集导出、模板导出和黄金路径自检。

### 3.2 已有端到端成功记录

最新一轮全任务报告采用 `seed=0`、1920×1080、合成环境。

| 任务 | 模板＋OCR | 加入神经网络 | 环境实际结果 |
|---|---|---|---|
| 每日任务 | 成功，49 步 | 成功，49 步 | 签到、邮件、派遣、实训奖励达标 |
| 主线推进 | 成功，87 步 | 成功，87 步 | 合成主线完成 |
| 宝箱 | 成功，356 步 | 成功，356 步 | 开箱 12 个，验收要求 ≥10 |
| 锄大地 | 成功，365 步 | 成功，365 步 | 击杀 6、采集 9，要求为 6、8 |

这两份报告均记录界面识别准确率 100%、评测未知率 0%。

原始报告：

- [基线路径报告](data/reports/e2e_baseline_all_r20base_1794766255.json)。
- [神经网络路径报告](data/reports/e2e_nn_all_r20nn_1794766491.json)。

其他已有验证：

- north-up 宝箱任务，5 个种子各重复两次：10/10 成功，同种子步数一致。
- 按环境真值，五个种子分别开箱 12、12、12、11、12。
- heading-up 宝箱对照：5/5 成功。
- 转向校准在两种约定下均有非零采样记录。

对应报告：

- [重复实验报告](data/reports/e2e_baseline_chest_repeat20_1794767162.json)。
- [heading-up 报告](data/reports/e2e_baseline_chest_r20head_1794767246.json)。

### 3.3 测试与训练成果

- 本次实际收集到 76 项测试，分布于 13 个测试文件；没有执行测试。
- [迭代日志](docs/ITERATION_LOG.md)第 483 行起记录历史结果为“76 项全过”。
- 同一日志记录合成环境 24 界面×3 分辨率、6 个黄金场景通过。
- 当前已有 2,160 张合成训练图片。

当前正式模型[训练报告](assets/models/train_report.json)的成绩：

| 指标 | 当前报告数值 |
|---|---|
| 验证集准确率 | 92.373% |
| Macro-F1 | 0.97624 |
| mAP | 0.98361 |
| 开集 AUROC | 1.0 |
| FPR95 | 0.0 |
| 训练轮数 | 10 |
| 总耗时 | 4,612 秒 |

文档中的“smoke 准确率 1.0”是另一套自检数据结果，不能代替上述正式模型成绩。

### 3.4 经验积累

本次只读查询结果：

| 数据库 | 经验记录 | 伪标签 | Q 表记录 | 运行记录 | 模型版本记录 |
|---|---|---|---|---|---|
| [data/experience.db](data/experience.db) | 393 | 81 | 106 | 11 | 0 |
| [data/e2e_experience.db](data/e2e_experience.db) | 18,913 | 3,681 | 714 | 106 | 0 |

这证明经验、伪标签和策略数据已有落盘；不能据此认定模型自迭代已经成功完成。

### 3.5 真实游戏与 GUI

- 既有记录显示，已定位真实游戏窗口并取得 1920×1080 截图。
- 日志记录截图颜色经过人工核对；最近状态记录明确写着未发送任何真实游戏输入。
- GUI 已有仪表盘、任务、模型、标注队列、经验、设置、日志七页及渲染记录。
- GUI 的完整任务闭环不能认定全部通过，实际失败记录见下一节。

## 4. 当前卡点与未解决问题

### 4.1 真实游戏业务闭环尚未验证

当前模板目录只有合成素材，模型也在合成数据上训练。

已有真实游戏证据限于截图，没有四类任务在真实游戏成功完成的运行报告。

每日实训当前实现直接围绕合成环境的“前往→计分”流程运行，不能等同于已经适配真实实训活动。

### 4.2 真实模式入口和控制保护存在接线缺口

- CLI 接收 `--real`，但执行函数没有使用该字段；`--mock` 默认始终为真。因此文档中的 CLI `--real` 用法不会按预期切换真实模式。
- 默认装配先创建守卫，后打开截图源；此时窗口句柄尚未取得，守卫创建函数会返回 `None`。
- 热键监听类存在，但当前运行入口没有发现其实例化和启动调用，不能认定 F11/F12 已在默认运行链路中生效。
- 随机休息、夜间暂停存在配置项，但未发现执行调用。

依据：

- [astralpilot/cli.py](astralpilot/cli.py)，第 37—46、159—162 行。
- [astralpilot/runtime/bootstrap.py](astralpilot/runtime/bootstrap.py)，第 170—216 行。
- [astralpilot/capture/window.py](astralpilot/capture/window.py)，第 255—264 行。
- [astralpilot/action/hotkey.py](astralpilot/action/hotkey.py)。
- [astralpilot/core/config.py](astralpilot/core/config.py)，第 153—165 行。

### 4.3 GUI 任务流程尚有实际失败

[GUI 冒烟日志](data/_gui_smoke2.log)第 26 行明确记录：

```text
任务 daily 结束：failed（23 步，奖励 23.60）子目标未达成：完成实训条目
```

同一日志最后仍写“全部通过”，说明该冒烟结果主要证明页面、线程和展示工作，不证明每日任务完成。

当前源码还存在：

- GUI worker 将经验数据库对象传给任务的素材库参数。
- 构建引擎时重新加载配置，没有直接传入 GUI 内存中的配置对象。

依据：

- [astralpilot/gui/workers.py](astralpilot/gui/workers.py)，第 45 行。
- [astralpilot/gui/context.py](astralpilot/gui/context.py)，第 76—89 行。
- [astralpilot/tasks/common.py](astralpilot/tasks/common.py)，第 50—55 行。

### 4.4 自我训练不能认定已经闭环

虽然已有导出、重训、门禁、备份和回滚代码，但：

- 主循环没有自动触发重训。
- 已检查的两个主要经验库中，模型版本记录均为零。
- 核查时目录没有模型迭代历史产物或模型备份目录。
- 合并基础数据集时以“已出现类别数”生成图片名，多张图片会写入同名目标。
- 标签在导出阶段即被标为已消费，训练失败没有恢复该状态。
- kNN 扩充入口新建预测器后未加载模型，调用扩充函数会直接返回零。

依据：

- [astralpilot/learning/selfimprove.py](astralpilot/learning/selfimprove.py)，第 95—138、178—279 行。
- [astralpilot/memory/experience.py](astralpilot/memory/experience.py)，第 302—326 行。
- [astralpilot/perception/uinet/infer.py](astralpilot/perception/uinet/infer.py)，第 327—330 行。

### 4.5 完成判定和统计口径仍有差异

- 签到、邮件、派遣部分分支仍会在“生成点击动作”或“找不到按钮”时标记完成。
- 宝箱子目标允许探索预算耗尽后结束，并不保证全图宝箱清空。
- 重复实验中，部分任务内部记录为开箱 13 个，但环境真值为 12 个；本文采用环境真值。
- 合成环境反馈奖励会进入 Q 更新，不只是用于最终评测。因此合成与真实模式的学习反馈来源不完全相同。

依据：

- [astralpilot/tasks/daily.py](astralpilot/tasks/daily.py)，第 150—195 行。
- [astralpilot/tasks/chest.py](astralpilot/tasks/chest.py)，第 47—64 行。
- [重复实验报告](data/reports/e2e_baseline_chest_repeat20_1794767162.json)。
- [astralpilot/runtime/engine.py](astralpilot/runtime/engine.py)，第 267—290 行。

### 4.6 模型及性能方面的现有边界

正式训练报告中：

| 类别 | 单类准确率 |
|---|---|
| interact_prompt | 0 |
| popup | 约 54.55% |
| network_error | 约 63.64% |
| world | 约 73.53% |

目前的端到端成绩来自融合系统，不能理解为神经网络单独识别全部界面达到 100%。

最新单任务报告中：

| 路径 | 已记录的耗时范围 |
|---|---|
| 基线路径 | 约 178—313 ms/步 |
| 神经网络路径 | 约 202—295 ms/步 |
| 神经网络本身 | 平均约 15—27 ms/次 |

这些是既有测试运行数值，不是真实游戏实时性能保证。

后台 PostMessage 输入对 Unity 的鼠标消息支持有限；项目文档将其范围限定为菜单类操作。战斗策略依赖游戏自带自动战斗，项目没有独立战斗 AI。

### 4.7 截图和运行环境仍有警告记录

[截图校验日志](data/_capture_check2.log)包含：

```text
mss 抓取失败(mss 返回非法帧 shape=())，本帧降级 PrintWindow
```

随后校验通过，但不能据此认定 mss 与 PrintWindow 两条原生路径均独立正常。

历史运行日志还有 ONNX Runtime 缺少 `CUDAExecutionProvider` 的警告：

```text
Specified provider 'CUDAExecutionProvider' is not in available provider names.
Available providers: 'DmlExecutionProvider, CPUExecutionProvider'
```

本次导入 PyTorch 仍出现 `pynvml` 弃用警告，但 CUDA 检查成功。

### 4.8 历史报错与文档出入

迭代记录保存了以下历史报错，并记载已处理：

- `only 0-dimensional arrays can be converted to Python scalars`
- `size mismatch for cls_head.weight`
- `No module named 'onnxscript'`
- `'AssetStore' object has no attribute 'start_run'`
- `Object of type function is not JSON serializable`

这些不能当作当前仍在发生的报错。

此外，[架构文档](ARCHITECTURE.md)写的“2M 参数”、旧迭代中的模型成绩和部分开箱数字，与当前权重、训练报告或环境真值不一致；本文未沿用这些旧数值。

## 5. 现有文件与代码情况

### 5.1 目录结构

核查时项目位于 `D:\xiix`，不是 Git 仓库。

```text
D:\xiix
├─ README.md
├─ ARCHITECTURE.md
├─ pyproject.toml
├─ astralpilot/
│  ├─ cli.py
│  ├─ core/
│  ├─ capture/
│  ├─ perception/
│  │  └─ uinet/
│  ├─ cognition/
│  ├─ action/
│  ├─ memory/
│  ├─ learning/
│  ├─ tasks/
│  ├─ runtime/
│  └─ gui/
│     └─ pages/
├─ mockgame/
├─ assets/
│  ├─ screens/
│  ├─ templates/
│  └─ models/
├─ scripts/
├─ tests/
├─ docs/
├─ data/
└─ .pytest_cache/
```

本文为现状整理文件，写入发生在上述项目规模核查之后，不计入下面的源码统计。

### 5.2 文件规模

以下不计缓存文件，代码行数包含注释和空行。

| 范围 | 文件数量 | Python 行数 |
|---|---|---|
| 主程序 | 64 个 Python 文件 | 12,700 |
| 合成环境 | 13 个 Python 文件、1 份说明 | 4,100 |
| 工具脚本 | 10 个 Python 文件 | 2,199 |
| 测试 | 13 个测试文件、1 个共享夹具文件 | 1,469 |
| 合计 | 101 个 Python 文件 | 20,468 |

### 5.3 已存在的重要文件

#### 项目文档与入口

- [README.md](README.md)：项目说明。
- [ARCHITECTURE.md](ARCHITECTURE.md)：架构文档。
- [pyproject.toml](pyproject.toml)：包信息、依赖和工具配置。
- [docs/RESEARCH.md](docs/RESEARCH.md)：调研报告。
- [docs/ITERATION_LOG.md](docs/ITERATION_LOG.md)：迭代日志。
- [docs/DISCLAIMER.md](docs/DISCLAIMER.md)：免责声明。
- [astralpilot/cli.py](astralpilot/cli.py)：CLI 入口。
- [astralpilot/gui/app.py](astralpilot/gui/app.py)：GUI 入口。

#### 工具脚本

| 文件 | 用途 |
|---|---|
| [scripts/run_e2e.py](scripts/run_e2e.py) | 端到端运行与评测 |
| [scripts/smoke_uinet.py](scripts/smoke_uinet.py) | 模型自检 |
| [scripts/build_screen_graph.py](scripts/build_screen_graph.py) | 界面图生成与模板审计 |
| [scripts/diagnose_perception.py](scripts/diagnose_perception.py) | 感知诊断 |
| [scripts/diagnose_state.py](scripts/diagnose_state.py) | 状态诊断 |
| [scripts/diagnose_task.py](scripts/diagnose_task.py) | 任务诊断 |
| [scripts/diagnose_world.py](scripts/diagnose_world.py) | 世界识别诊断 |
| [scripts/check_capture.py](scripts/check_capture.py) | 截图检查 |
| [scripts/calibrate_colors.py](scripts/calibrate_colors.py) | 颜色标定 |
| [scripts/run_gui.py](scripts/run_gui.py) | GUI 启动 |

#### 素材与运行产物

| 位置 | 已存在的内容 |
|---|---|
| [assets/screens/screens.yaml](assets/screens/screens.yaml) | 24 节点界面图 |
| [assets/templates/index.yaml](assets/templates/index.yaml) | 模板索引，140 张模板 |
| [assets/templates/thresholds.yaml](assets/templates/thresholds.yaml) | 25 条标定阈值 |
| [assets/models/](assets/models/) | 5 个文件，合计约 97.7 MB |
| [data/dataset/](data/dataset/) | 2,160 张 PNG、2 个 CSV，约 3.90 GB |
| [data/frames/](data/frames/) | 9,886 张 PNG，约 3.14 GB |
| [data/reports/](data/reports/) | 59 个 JSON 报告 |
| [data/mock_preview/](data/mock_preview/) | 24 张合成界面预览图 |
| [data/](data/) | 经验数据库及分片、诊断日志、GUI 截图等 |

核查时没有项目级独立配置目录，配置加载器会使用代码内置默认值。没有看到打包后的 EXE 或安装包。

### 5.4 Demo 与代码完整度

已有可运行的合成环境 Demo，并有历史成功报告。现有入口包括：

```bash
python -m astralpilot.cli run --task all
python scripts/run_e2e.py --task all --nn
python -m astralpilot.cli gui
```

这些入口本次没有重新执行。

当前代码已覆盖合成环境的主要功能链路，但真实游戏适配、GUI 任务接线和自训练闭环仍存在上述缺口，不能称为完整交付状态。

## 6. 整体进度与下一步计划

### 6.1 当前整体进度

| 范围 | 可确认状态 |
|---|---|
| 项目基础架构 | 已实现 |
| 合成环境 | 已实现，有自检记录 |
| 四类任务的合成端到端流程 | 已有双路径成功报告 |
| 本地模型训练与权重部署 | 已完成，有权重和指标 |
| 经验、伪标签、Q 表积累 | 已落盘 |
| GUI | 页面与操作入口已有，任务闭环仍有失败记录 |
| 真实游戏截图 | 有验证记录及降级警告 |
| 真实游戏完整自动化 | 未验证完成 |
| 自动自训练与模型更新闭环 | 有代码，未证实成功跑通 |

没有既定完成度计算标准，无法据实给出“完成了百分之多少”。

### 6.2 已有记录中的后续内容

现有文档明确留下的后续事项是：

- 真实游戏模板与画面素材采集。
- 真实画面的标注和模型增量适配。

最近迭代记录到轮次 20 为止，小地图双约定和校准已有完成记录。没有发现新的轮次排期、明确优先级、负责人或交付日期。

上述当前代码缺口也没有找到已确认的修复计划，因此不将其表述为“接下来已经决定实施的方案”。

**总体状态：已有合成环境验证基础、模型及大量运行产物的自动化原型，尚不是已验证可在真实游戏完整运行的成品。**
