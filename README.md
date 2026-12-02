# 星穹领航 AstralPilot

《崩坏：星穹铁道》自动化助手（**不是游戏本体**）。执行范式：

> **拍一张**（截取游戏画面）→ **认一认**（找图 / 认字 / 神经网络）→ **想一想**（判断在哪个界面 + 规划）→ **按一下**（模拟鼠标键盘）

目标功能：**每日任务**（签到/邮件/派遣/每日实训与活跃度奖励）、**主线推进**（对话/过场/战斗/章节链）、
**宝箱开启**、**锄大地**（大世界巡逻清怪/采集/顺路开箱）。当前四类真实游戏闭环均未验证。

> ⚠️ **先读 [`docs/DISCLAIMER.md`](docs/DISCLAIMER.md)。**
> 米哈游《公平运营声明》明确禁止脚本类第三方工具，违者可能**永久封号**（不可逆）。
> 本项目默认只在**合成环境**里验证；当前处于 learning-first 只读阶段，不向真实游戏发送键鼠输入。
> 对真实游戏发送输入需要你明确知情并自行承担后果。

## 与同类项目的差异

调研了 7 个活跃同类项目（详见 [`docs/RESEARCH.md`](docs/RESEARCH.md)），除功能逻辑外还实读了 M7A、OneDragon、SRC、SRA 的 GUI 导航、设置、日志、线程与异常恢复源码，结论：

| 能力 | 同类项目 | 本项目 |
|---|---|---|
| 界面判断 | 模板匹配 + OCR + 硬编码规则 | 三路融合 + **神经网络多标签分类 + 开集拒识** |
| 锄大地/开箱 | 录制路线回放，或外包第三方 | **合成环境视觉伺服 + 里程计前沿探索**；真实世界导航/开箱尚未验证 |
| 主线推进 | 均未实现 | **合成环境对话/过场/战斗/章节链**；真实主线尚未验证 |
| 自我改进 | 无 | **手动触发的伪标签/重训/门禁代码**；自动持续迭代尚未形成闭环 |
| 验证手段 | 依赖真实游戏 | **合成环境可端到端跑通并量化评分**，无游戏也能开发/回归 |

## 快速开始

```bash
# 0) 依赖（本机已具备：numpy/opencv/mss/PySide6/qfluentwidgets/torch+cu126/RapidOCR/pywin32/pynput）
pip install -e ".[all]"

# 1) 全套自检（合成环境 + 单元测试 + 神经网络链路），应全绿
python -m astralpilot.cli selftest

# 2) 在合成环境跑四大任务（不碰真实游戏）
python -m astralpilot.cli run --task all

# 3) 生成界面图（含素材判别力审计）/ 导出训练集 / 训练神经网络
python -m astralpilot.cli graph
python -m astralpilot.cli dataset --per-class 90
python -m astralpilot.cli train --epochs 20

# 3a) 将 GUI/经验库导出的人工或伪标注 JSONL 校验后转为 UINet 数据集（不训练、不操作游戏）
python -m astralpilot.learning.jsonl_dataset --input path/to/labels.jsonl --out data/dataset_human --check
# 输出目录必须不存在或为空；默认排除 meta.fixture=true，确认是夹具后才加 --allow-fixtures

# 3b) 导入 JSONL 后与基础数据集一起训练；旧 train 命令行为不变
python -m astralpilot.cli train --data data/dataset --jsonl path/to/labels.jsonl \
  --jsonl-out data/dataset_human --epochs 20 --device cpu

# 3c) 把项目 capture-only 已保存真实帧导入语料/JSONL/训练数据集（不连接游戏）
python scripts/import_project_capture_frame.py \
  --image path/to/capture/before.png --source-report path/to/capture/report.json \
  --label world --corpus-dir data/real_frames --jsonl data/real_world.jsonl \
  --dataset-dir data/dataset_real_world --out-report data/real_world_import.json

# 3d) 导入 computer-use 报告中已验证的真实截图；非 1920x1080 会归一化并记录原始哈希
python scripts/import_verified_real_screenshot.py \
  --image path/to/map.png --source-report path/to/computer_use_report.json \
  --screenshot-index 0 --label map --corpus-dir data/real_frames \
  --jsonl data/real_map.jsonl --dataset-dir data/dataset_real_map \
  --out-report data/real_map_import.json

# 3d-2) 导入只读任务观察报告中的真实帧；校验 known、SHA-256 和无输入证据
python scripts/import_real_observation_frame.py \
  --report path/to/task_observation_report.json --attempt 1 --label light_cone_detail \
  --corpus-dir data/real_frames --jsonl data/real_light_cone_detail.jsonl \
  --dataset-dir data/dataset_real_light_cone_detail --out-report data/real_light_cone_detail_import.json

# 3e) 有界只读等待目标界面；known=true、置信度达标且 OCR 关键词命中才写入语料
python scripts/capture_real_target.py --label main_menu \
  --out-dir data/reports/main_menu_capture --max-attempts 6 \
  --interval-seconds 2 --static-frame-limit 3 --background --reuse-engine
# 自定义目标关键词（可重复）
python scripts/capture_real_target.py --label main_menu \
  --out-dir data/reports/main_menu_capture --keyword "开始探索" --background
# 同时等待多个目标，命中任一可信目标即保存
python scripts/capture_real_target.py --label daily_training mail \
  --out-dir data/reports/multi_target_capture --max-attempts 6 --background
# 未命中的真实帧进入待人工复核队列；不自动标标签、不写 corpus/dataset
python scripts/queue_real_target_rejections.py \
  --report data/reports/multi_target_capture/target_capture_report.json \
  --out-dir data/reports/multi_target_capture/review_queue
# 根据已保存 OCR/NN 证据生成 proposed_label/proposal_reason；不自动确认、不导入、不计覆盖
python scripts/suggest_target_rejection_labels.py \
  --manifest data/reports/multi_target_capture/review_queue/review_manifest.json \
  --out-report data/reports/multi_target_capture/review_queue/label_suggestions.json
# 人工确认标签后落盘；不自动导入 corpus/dataset
python scripts/review_real_target_rejection.py \
  --manifest data/reports/multi_target_capture/review_queue/review_manifest.json \
  --sha256 <frame-sha256> --label dialog --reviewer <your-name>
# 已复核帧可显式导入扩展语料/数据集；pending_review 会被拒绝
python scripts/import_reviewed_target_rejection.py \
  --manifest data/reports/multi_target_capture/review_queue/review_manifest.json \
  --sha256 <frame-sha256> --corpus-dir data/real_frames \
  --jsonl data/real_dialog.jsonl --dataset-dir data/dataset_real_dialog \
  --out-report data/real_dialog_import.json
# login/mail/daily_training/main_menu 已配置完整 OCR 语义组，可在 NN 拒识时提供强证据
# main_menu/stamina_farm 配置背包/光锥覆盖层 OCR 排斥组，完整高置信命中时否决且不允许 NN 兜底绕过
# captured=true 后，校验报告/manifest/哈希/语义证据并导入训练集；失败自动回滚
# 先只读预检，不写 corpus/JSONL/dataset/report
python scripts/import_target_capture_report.py --preflight-only \
  --source-report data/reports/multi_target_capture/target_capture_report.json \
  --label mail --corpus-dir data/real_frames --jsonl data/real_mail.jsonl \
  --dataset-dir data/dataset_real_mail --out-report data/real_mail_import.json
python scripts/import_target_capture_report.py \
  --source-report data/reports/multi_target_capture/target_capture_report.json \
  --label mail --corpus-dir data/real_frames --jsonl data/real_mail.jsonl \
  --dataset-dir data/dataset_real_mail --out-report data/real_mail_import.json

# GUI 新增“目标采集”页：选择目标→只读等待→预览/语义/NN证据→只读预检→导入
python scripts/verify_gui_target_capture.py   # offscreen mock 验证，不连接真实游戏
python scripts/run_gui.py --mock --target guide_page  # 可见 Windows GUI 直接打开目标采集页并预选“星际和平指南”；guide_page 禁止导入
python scripts/verify_target_capture_cancel.py --out-dir data/reports/cancel_check --cancel-after 8  # 真实窗口只读取消验证

# GUI 新增“候选复核”页：逐条查看原图/OCR/NN/融合证据，显式 reviewer/label/accept/reject
# 写入复核决定后还需第二次点击导入；test-only、reject、未复核候选均禁止发布
python data/reports/iteration199_gui_candidate_review/verify_gui.py --wait-seconds 0 --height 1100
python -m pytest -o addopts='' -q tests/test_gui_audited_candidates.py tests/test_review_audited_candidate.py tests/test_import_reviewed_audited_candidate.py
# 第199轮实测：62 focused / 111 related / 1128 full passed；Ruff All checks passed!

# 评测已复核候选导入：只接受显式 accept，fixture/test-only 不计真实覆盖；零真实导入退出码1
python scripts/evaluate_reviewed_candidate_imports.py \
  --import-root data/reviewed_candidate_imports \
  --out data/reports/reviewed_import_evaluation.json
# 第200轮实测：15 focused / 61 related / 1143 full passed；真实零导入退出码1

# 4) 带神经网络的端到端对照
python scripts/run_e2e.py --task all --nn --repeat 2

# 5) 图形界面（也可直接双击 start_astralpilot.bat）
python -m astralpilot.cli gui
python scripts/verify_mock_step.py --task daily --steps 10  # GUI 连续试运行 + 运行记录/识别详情；每步画面自动保存，可加 --stop-after 3 验证中止
python scripts/verify_task_recovery.py --scenario sandbox --task daily --max-steps 1  # 可见 GUI 失败恢复卡 + 练习重试（不连接真实游戏）
python scripts/verify_settings_draft.py                 # 可见 GUI 设置草稿 + 预检参数 + 撤销/保存（隔离配置）
python scripts/verify_log_follow.py                     # 可见 GUI 日志自动滚动 + 回看暂停 + 回到最新
python scripts/verify_log_export.py                     # 可见 GUI 按当前筛选导出日志 + SHA-256 核验
python scripts/verify_gui_checklist_capture.py          # 可见 GUI 采集确认 + 入队回滚 + 只读预检等待/重试（mock 夹具）
python scripts/verify_checklist_session.py              # 可见 GUI 会话恢复 + 确认前完整性 + 损坏隔离（mock 夹具）
python scripts/verify_saved_label_export.py            # 可见 GUI 按来源导出已保存 human 标注 + SHA-256（隔离夹具）

# 6) 真实游戏（会发送输入！请确认风险；游戏需在前台或可见）
python scripts/verify_real_preflight.py                  # 只读预检；默认读取配置中的等待/间隔/抓帧次数
python scripts/verify_real_perception_loop.py --task all # 同帧只读感知→四任务 DRY-RUN 决策与进度快照；不发送输入
python scripts/verify_gui_veto_evidence.py --perception-report data/reports/gui_veto/perception_report.json --out-dir data/reports/gui_veto/gui  # 在画面识别/目标采集页显示真实报告 veto 明细；不连接游戏、不发送输入
python scripts/observe_real_task.py --task daily --out-dir data/reports/daily_observation --max-attempts 20  # 跨帧只读观察；报告含逐帧OCR/NN诊断、屏幕/进度时间线和 task_menu 分类证据，进度变化按相邻帧比较且聚合取最大值，不发送输入
python scripts/verify_gui_task_observer.py --task daily --max-attempts 3 --interval-seconds 1  # GUI 真实窗口多帧只读观察；默认复用感知组件，unknown 不计子目标完成，不发送输入
python scripts/observe_real_task.py --task daily --max-attempts 6 --interval-seconds 1 --reuse-engine --out-dir data/reports/daily_observation  # CLI 多帧只读观察；复用重组件，GUI 按聚合进度显示手动下一步建议与 attempt/kind/message 明细（daily/main_story），不执行点击
python scripts/check_capture.py          # 只读校验：颜色/后台截图/窗口定位
python scripts/capture_real_frame.py --label world --note "主界面非战斗样本"  # 只读采集完整画面 + SHA-256 manifest，不发送输入
python scripts/capture_real_checklist.py  # 按非战斗清单逐项提示、只读批量采集；需你手动切画面
python scripts/replay_capture_report.py --report data/reports/gui_capture_progress/capture/target_capture_report.json --output data/reports/gui_capture_progress/replay.json  # 只读回放采集进度并校验帧路径；不发送输入
python scripts/verify_task_menu_readonly.py --before data/reports/iteration130_project_task_entry/project_click_semantic/1795603940726715300/before.png --after data/reports/iteration130_project_task_entry/project_click_semantic/1795603940726715300/after.png --out-report data/reports/task_menu_readonly.json  # 离线真实帧只读回放；验证任务入口模板和 task_menu 识别，不连接游戏、不发送输入
python scripts/verify_task_menu_categories.py --frame all_tasks=data/reports/iteration130_project_task_entry/project_click_semantic/1795603940726715300/after.png --frame exploration=data/reports/iteration131_project_daily_training/switch_tab02/1795605635197040400/after.png --frame continuation=data/reports/iteration132_project_daily_training/switch_tab03/1795607249070857600/after.png --frame companion=data/reports/iteration133_project_daily_training/switch_tab04/1795608909815003600/after.png --frame adventure=data/reports/iteration134_project_daily_training/switch_tab05/1795610516340747400/after.png --out-report data/reports/task_menu_categories.json  # 只读识别真实任务页五类；低置信/歧义拒绝，不发送输入
python scripts/verify_phone_guide_entry.py --image data/reports/iteration130_project_task_entry/project_click_semantic/1795603940726715300/before.png --out-report data/reports/phone_guide_entry.json  # 离线真实帧只读定位手机菜单“指南”；输出中心/证据，不点击、不计覆盖
python scripts/audit_guide_page_frames.py --source-report data/reports/iteration167_missing_target_artifact_audit/report.json --source-report data/reports/iteration167_missing_target_artifact_audit/supplement_report.json --out data/reports/guide_page_candidates.json  # OCR-only 审计历史真实全帧中的指南页候选；保留逐帧OCR/哈希，不连接游戏、不计覆盖
python scripts/capture_real_target.py --label guide_page --out-dir data/reports/guide_page_capture --max-attempts 6 --interval-seconds 2  # 用户手动打开指南页；标题+实训词同时命中才保存，不发送键鼠
python scripts/verify_guide_page_capture.py --image path/to/real_frame.png --out-report data/reports/guide_page_gate.json --expect reject  # 离线回放严格语义门禁；不连接游戏、不发送输入
python scripts/audit_missing_target_frames.py --root data/reports/iteration131_project_daily_training data/reports/iteration141_real_main_menu_sample --label login main_menu daily_training mail --max-frames 80 --reuse-engine --out data/reports/missing_target_audit.json  # 只读审计历史真实全帧；排除 fixture/标注/裁剪并去重，批次复用感知引擎
python scripts/benchmark_reusable_perception.py --root data/reports/iteration131_project_daily_training --max-frames 12 --out data/reports/reusable_perception_benchmark.json  # 同帧对照逐帧新建与复用引擎的输出和耗时
python scripts/evaluate_real_samples.py --manifest data/reports/iteration139_real_world_sample/corpus_final/manifest.json --manifest data/reports/iteration140_real_map_sample/corpus_final/manifest.json --manifest data/reports/iteration180_real_observation_import/corpus/manifest.json --manifest data/reports/iteration183_reviewed_rejection_import/corpus/manifest.json --out data/reports/real_sample_evaluation.json  # 离线评测真实帧；校验SHA-256/16:9，输出逐标签预测与耗时，不连接游戏、不发送输入
python scripts/verify_dialog_ocr_variants.py --image path/to/dialog.png --out-report data/reports/dialog_ocr_variants.json  # 有界比较全屏/ROI/二值化/放大；逐项OCR分数与语义命中，不连接游戏、不发送输入
python scripts/audit_dialog_lightcone_frames.py --source-report data/reports/iteration167_missing_target_artifact_audit/report.json --source-report data/reports/iteration167_missing_target_artifact_audit/supplement_report.json --out data/reports/dialog_lightcone_audit.json --reuse-engine  # 只读审计历史真实帧中的dialog/light_cone_detail候选；不导入、不计覆盖、不发送输入
python scripts/queue_audited_candidates.py --report data/reports/iteration195_dialog_lightcone_audit/report.json --out-dir data/reports/audited_candidate_review  # 强候选复制到待人工复核清单；首次发布后不可变，不写语料/数据集、不发送输入
python scripts/review_audited_candidate.py --manifest data/reports/iteration196_audited_candidate_review_queue/review/review_manifest.json --sha256 <候选SHA256> --decision accept --label dialog --reviewer <复核人>  # 显式复核写入 data/review_decisions/<队列哈希>.reviews.jsonl；不修改原队列、不写语料
python scripts/import_reviewed_audited_candidate.py --decisions data/review_decisions/<队列哈希>.reviews.jsonl --sha256 <候选SHA256> --corpus-dir data/reviewed_corpus --jsonl data/reviewed_corpus/labels.jsonl --dataset-dir data/reviewed_dataset --out-report data/reviewed_import_receipt.json  # 只导入显式已复核候选；test-only拒绝、事务回滚、不连接游戏
python -m scripts.audit_real_coverage --manifest data/real_frames --out data/reports/real_coverage.json  # 六目标真实语料覆盖；fixture 不计入
python -m scripts.audit_real_coverage --manifest data/real_frames --checklist-report data/real_frames/checklist/checklist_report.json --out data/reports/confirmed_coverage.json  # 只统计 GUI 已确认记录
python scripts/calibrate_colors.py --image 截图.png --interactive   # 只读：小地图颜色现场标定
python -m astralpilot.cli run --task daily --real
```

GUI 默认使用中文用户文案：首页提供“快速开始/去练习/识别一张画面/打开设置”；任务页显示“练习模式/游戏模式”，识别页显示“画面识别/操作预览（不会执行）”，待标注页显示“需要确认的画面/当前界面/识别详情”，AI 模型页显示“训练数据/模型更新/更新前/更新后”，设置页显示“画面捕获/安全保护/日志详细程度”，日志页支持“只看警告和错误”，运行记录页显示“待处理标注/操作经验”。下拉框和报告内部仍保留 `daily/main_story/chest/farming`、`human/pseudo`、`battle` 等原 ID，不影响后台逻辑和既有 JSON/JSONL 格式。任务失败时会显示“需要处理”卡片，包含原因、当前只读画面和建议动作；练习模式可点击“重新练习”，游戏模式必须重新完成运行前检查和识别检查，“人工处理”只请求停止自动操作。设置页修改后先显示“有未保存的修改”，可点击“撤销修改”恢复上次保存值，或点击“保存设置”统一写入；“只读预检”可编辑等待窗口时间、检查间隔和抓帧次数；保存失败会保留草稿并回滚内存配置。日志页默认自动滚动，向上回看时暂停跟随，新日志仍继续收集；滚动到底部或点击“回到最新”恢复跟随；点击“导出日志”按当前筛选生成 UTF-8 文件，并显示条数、路径和 SHA-256。待标注页与任务页“检查游戏窗口/运行前检查”使用与 CLI 相同的窗口等待/抓帧重试实现，并读取同一组等待时间、间隔和次数配置；只读预检历史可点击回读最近 20 份 JSON，不发送输入；非战斗画面采集清单必须先点击“检查游戏窗口”，检查通过后才能开始、采集当前画面、跳过或停止；程序只截图并写入 manifest，不自动操作游戏；采集失败会使检查失效并要求重新检查，清单报告会保存检查证据；采集后显示最近画面、文件名和哈希，必须点击“确认这张画面”才进入下一项；画面不对时可重新采集，旧画面会移到 discarded 并从 manifest 移除，不会直接删除；未确认画面不会加入待标注或覆盖审计；停止后可一键加入已确认画面，生成 sidecar 和 rejected 记录，不计入可训练 pending，仍需人工保存正式标注；采集结束后会自动刷新覆盖摘要，也可手动点击“刷新覆盖摘要”查看六个目标的真实、夹具、已确认和缺口数量；点击“导出覆盖摘要”可把当前审计报告原子写入采集目录，并显示字节数和 SHA-256；“覆盖摘要导出历史”会列出这些 JSON 证据，点击可回读摘要和完整哈希。进行中的采集清单会自动保存会话进度，重启后恢复当前索引、确认/跳过/待确认结果和 discarded 记录；旧预检许可不会复用，必须重新检查游戏窗口，重新预检时继续显示待确认采集帧；恢复前会校验采集与 discarded 文件存在、位于采集目录且 SHA-256 一致，缺失或篡改时拒绝恢复并显示原因；损坏原会话会改名为 `checklist_session.corrupt-*.json` 保留，重新预检后点击“开始采集”才新建会话，隔离失败则禁止新建以防覆盖；人工确认前会再次校验待确认帧，缺失或篡改时拒绝推进并允许安全重采；加入待标注前会整体校验全部已确认候选，任一失败则整批不入队；通过后使用校验时的固定字节原子写入队列 PNG 和 sidecar，避免校验/复制竞态；sidecar 或数据库失败时回滚当前项，恢复旧文件并保留已成功项。待标注页支持按“清单采集/识别拒绝/普通画面”筛选，并显示各类数量；保存人工标注后可一键隐藏已保存画面，关闭开关恢复显示；已保存状态会从数据库恢复，重启后仍可隐藏同一张画面；点击“导出已保存标注”可按当前画面来源只读导出 human JSONL，包含已消费记录，并显示条数、缺失数、文件和帧 SHA-256，不修改数据库或筛选状态。

## 目录结构

```
astralpilot/
  core/        数据契约(Frame/Rect/Action/Perception/ScreenEstimate/Experience)、配置、日志、异常、编码
  capture/     拍一张：WindowCapture(遮挡感知 mss/PrintWindow) / FileReplay / Synthetic
  perception/  认一认：TemplateMatcher / OcrEngine / AssetStore / uinet(模型+数据集+训练+OOD+推理) / fusion / phone_menu(指南入口只读定位) / color_calib(小地图颜色标定)
  cognition/   想一想：ScreenGraph(界面图+Floyd) / StateEstimator(三路融合) / Planner / Navigator(视觉伺服+前沿探索) / RewardEstimator
  action/      按一下：Win32/DirectInput/Background/Mock 控制器 + HotkeyListener + HumanPresenceGuard
  memory/      ExperienceStore(SQLite：经验/标签/Q 值/运行/模型版本)
  learning/    SelfImprover(伪标签→重训→回归门禁→回滚)
  tasks/       daily / main_story / chest / farming + 通用 Task 抽象
  runtime/     Engine(主循环) + bootstrap(装配)
  gui/         PySide6 + qfluentwidgets 界面
mockgame/      合成星穹铁道环境（24 界面状态机 + 大世界 + 对话树 + 扰动），可端到端验证与训练
assets/
  screens/     界面图 YAML（screens.yaml 自动生成；real_*.yaml 为真实界面补充）
  templates/   模板素材 + index.yaml（mock 命名空间由合成环境导出）
  models/      uinet.pt / uinet.onnx / uinet_ood.npz / train_report.json
scripts/       run_e2e / build_screen_graph / diagnose_state / diagnose_perception / diagnose_task / check_capture / smoke_uinet / calibrate_colors / audit_guide_page_frames / verify_guide_page_capture
tests/         单元 + 集成测试（1102 项）
docs/          RESEARCH / ITERATION_LOG / DISCLAIMER
```

## 安全设计（真实游戏）

- **只截图 + 用户态输入**：不读写游戏内存、不注入、不加载内核驱动、不用虚拟 HID；GUI 真实模式每次启动前先做窗口/16:9 只读预检、显示捕获帧并送入模板/OCR/UINet 离线诊断，只有融合 `known=true`、NN `known=true` 且置信度达到融合阈值才要求明确风险确认；任务页同时显示模型版本、OOD 和主要标签，默认选择取消。
- **人类在场守卫**：低级钩子读注入标志位区分真人与机器人；你一碰鼠标键盘，机器人立即释放按键并让出 2.5s；
  游戏不在前台 / 会话锁定时**不发送任何输入**。F12 急停、F11 暂停。
- **拟人化**：随机延迟、贝塞尔鼠标轨迹、像素抖动；可选随机休息窗口。
- **未知界面拒识**：神经网络判为"没见过"时不执行任何动作；GUI 可把拒识帧、候选标签与 OOD 证据加入人工标注队列，标注页显示 sidecar 证据、预填候选主界面并保存带拒识元数据的 `human` 标注；同一帧保存后保持“已保存”状态，运行记录页可查看、筛选待处理标注，选中行预览对应帧、完整拒识 JSON 和来源路径，并按当前筛选只读导出含 SHA-256 的 JSONL，`rejected` 记录不计入可训练 pending。JSONL 可用 `python -m astralpilot.learning.jsonl_dataset ... --check` 校验并转为 UINet 数据集：核对输入/画面 SHA-256、默认排除夹具、拒绝同帧标签冲突、原子发布，不创建输入控制器。
- **运行上限**：默认连续 6 小时自动停止。

## 验证与评分

所有结论以本机真实运行为准，命令与结果见 [`docs/ITERATION_LOG.md`](docs/ITERATION_LOG.md)：

```bash
python -m mockgame.selftest          # 合成环境：24 界面×3 分辨率、6 个 scenario 黄金路径全通关
python -m pytest tests               # 单元/集成：1102 项
python scripts/smoke_uinet.py        # 神经网络：闭集 acc / 开集 AUROC / 推理耗时 / ONNX 一致性
python scripts/run_e2e.py --task all # 端到端：正确性/可复现性/代价/感知质量 四维度评分
python scripts/diagnose_state.py     # 识别层逐界面诊断（真值 vs 估计 + 打分明细）
python scripts/diagnose_task.py --task chest  # 任务级逐帧诊断（环境真值：位置/宝箱/活动计数）
python scripts/regression_test.py --both --lock-baseline  # 隔离回归 + 锁定历史基准（步数/准确率）
```

### 基准成绩（合成环境，seed=0，模板+OCR 与 NN 双路径一致）

最新模板+OCR 复测来源：`data/reports/e2e_baseline_all_1795624338.json`（2026-11-26，seed=0，repeat=1）；神经网络历史对照来源：`e2e_nn_all_bugfix5finalnn_1795065078.json`。
daily 由 49 → 50 步：完成判定修复后实训达标新增 1 步确认等待（`astralpilot/tasks/daily.py`），环境真值与旧基准完全一致。

| 任务 | 步数 | 界面识别准确率 | 结果 |
|---|---|---|---|
| 每日任务 daily | 50 | 100% | 通过 |
| 主线推进 main_story | 87 | 100% | 通过 |
| 宝箱开启 chest | 254 | 100% | 通过（有界目标 10 箱） |
| 锄大地 farming | 365 | 100% | 通过 |

`scripts/regression_test.py --lock-baseline` 会把上表作为硬契约：任一步数或准确率漂移即判失败
（默认不开启，保持"只校验结构/成功"的既有门禁约定）。

## 已知局限

- 真实游戏只读预检可用 `scripts/verify_real_preflight.py` 默认读取配置中的等待/间隔/抓帧次数；`scripts/verify_real_perception_loop.py --task all` 可继续运行一次模板/OCR/UINet 并输出四任务 DRY-RUN 决策对照。已在真实 1920×1080 窗口完成截图与实时只读感知；活动页 OCR「前往装备」不再误判为每日实训；大世界交互点已有单一真实模板与语义门禁，但跨场景泛化和任务动作闭环仍未验证。只读验证脚本不创建输入控制器、不发送键鼠输入。另有 5 轮用户授权的 computer-use 真实操作会话，已验证键盘、UI 鼠标点击和拖动；`scripts/verify_real_mode.py --click` 已由项目自身完成真实菜单点击；`--key esc` 已由项目自身完成手机菜单打开和关闭；真实“旅行轶事”活动入口和“任务”入口均已由项目点击并分别用页面标题自动验证；项目已遍历任务页五个分类，实测为“全部任务”“开拓任务”“开拓续闻”“同行任务”“冒险任务”，均未直接显示每日实训；项目滚轮输入与精确光标定位已实现，但真实任务列表在 `(350,600)` 滚动后画面不变，人工滚动也无变化，因此停止该路径。同类项目 `E:\March7thAssistant\assets\config\screens.json` 的 `guide2` 明确指向“星际和平指南-每日实训”；第 188 轮已从真实手机菜单帧只读定位“指南”中心 `(1342,797)`；第 189 轮对 158 个历史唯一真实帧完成 OCR-only 审计，指南页强候选和语义候选均为 0；第 190 轮已实现 `guide_page` 严格只读捕获门禁，标题与任一实训主词逐条 OCR≥0.90 才保存，真实手机菜单/任务页负例均拒绝；第 191 轮已把 `guide_page` 接入 GUI 目标采集页并验证预检/导入禁用；第 192 轮真实采集因游戏窗口未启动而 fail-closed，并新增 `game_window_connected=false/stop_reason=window_not_found/next_action` 报告契约；第 193 轮新增真实样本逐标签评测器，并修正 `RealPerceptionRunner` 漏加载 `real_light_cone_detail.yaml` 的接线问题；第 194 轮验证发现此前“dialog OCR 乱码”是终端打印编码误判，JSON 中 OCR 文本正常，真正根因是 dialog 节点缺少 OCR 语义组。接入 `Enter+旁听` 与 `自动+加速` 后，同一四帧评测从 3/4 提升到 4/4；第 195 轮对同一历史 158 个唯一真实帧做新标签审计，找到 14 张 dialog 和 20 张 light_cone_detail 强候选，联系表已视觉检查；第 196 轮把 34 个强候选复制到 `pending_review` 清单，校验原图/副本 SHA-256、严格 16:9、逐条 OCR 与融合证据，清单首次发布后不可变，重复运行不改变清单字节；第 197 轮实现独立人工复核落盘，显式 `decision/label/reviewer` 写入队列哈希固定的 JSONL，保留候选证据快照并复验 `decision_sha256`，已用 test-only 决定验证原队列不变；第 198 轮实现已复核候选受控导入，校验决定/队列/快照/帧哈希后事务发布 corpus/JSONL/UINet，拒绝 test-only、非空 JSONL、符号链接和冲突回执。成功路径仅用临时夹具验证，真实 test-only 决定零发布拒绝，候选仍无用户人工确认、未导入生产语料。仍未取得真实指南页正例或完成真实任务闭环。当前真实非战斗语料审计为 2/6，`login/main_menu/daily_training/mail` 仍缺失（`data/reports/iteration191_gui_guide_page_capture/real_coverage.json`）。
- 真实游戏的模板素材需你在场时用 GUI 的采集/标注工具生成；完整画面语料可用 `scripts/capture_real_frame.py` 只读采集并写入带 SHA-256 的 manifest（本项目不附带任何游戏素材）；
- `scripts/verify_real_map_template.py` 可对多张真实地图截图执行多尺度正例验证，并检查大世界/活动页负例；当前 27/27 地图正例、9/9 非地图负例通过，最低正例分数 0.979383，最高负例分数 0.555470。GUI「画面识别」页已提供地图正负例选择、验证、结果表和报告保存入口。
  合成环境导出的模板只用于开发与回归。
- 神经网络当前在合成数据上训练；真实画面需通过"伪标签 + 人工标注队列"增量适配。
- 后台 `PostMessage` 输入对 Unity 的鼠标消息支持差，后台模式仅适合菜单类操作。
- 战斗策略依赖游戏自带自动战斗；本项目不做战斗 AI。
- **长程探索的航位推算漂移**：轮次 18 修复预算记账根因，chest 跨 5 种子单次 **5/5**（开箱 11–14/12+）；
  轮次 20 把合成小地图默认改为 **north-up**（对齐真实游戏，RESEARCH §4.1 源码证据），Navigator 在线判别约定
  （north-up/heading-up 均验证）、转向校准双源观测两约定都触发（samples 26–43、ppd≈6.2–6.3），
  repeat20（chest 5 种子×2）**10/10 且同种子一致**。真实画面颜色可用只读工具 `scripts/calibrate_colors.py` 现场标定。
  逐帧证据见 `docs/ITERATION_LOG.md` 轮次 17–20。

## 许可证

代码 MIT。不使用 AGPL 组件。游戏名称与素材版权归米哈游所有。
