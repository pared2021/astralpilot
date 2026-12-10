# round06 六节报告（2026-12-10）：第一屏证据化（导入截图 + 命中框 + 拒识原因）

【本轮任务】

- 轮次：`round06`；方向：补齐目标提示词 §2 验收第 3 条——"喂一段真人录屏或真实截图，
  识别结果与帧的对应关系可复核"。这条验收项此前**未满足**：第一屏只能看实时窗口，
  不能喂截图、也不画命中框、更不说清"为什么拒识"。
- 本轮唯一功能：把"导入截图 → 识别 → 命中框 → 结论与拒识原因 → 审计"这条链路接进第一屏。
- 假设：只要把识别器的**证据**（模板命中、OCR 文本、NN top-1/OOD/拒识原因）暴露出来并画在帧上，
  "识别结果与帧的对应关系"就从口头说明变成可复核的证据（截图 + sha256 + 审计行）。
- 原始材料：`astralpilot/gui/first_screen.py`、`astralpilot/core/types.py`（LOGICAL_W/H）、
  `scripts/capture_first_screen.py`、真实帧 `data/real_frames/login_live_20261129/frame_00_initial.png`。
- 成功判据：导入真实帧后界面给出场景/可信度/拒识原因/命中数/sha256；命中框画在帧上；
  审计有 imported_frame；坏文件显示失败；0 次输入；底栏仍恰好三按钮。
- 失败判据：只有结论没有证据；框画错位置；审计缺字段；底栏按钮数变了；导入触发输入。
- 独立验证机制：headless 行为测试（新增 4 + 既有 9）；离屏抓图作可视证据；全量回归。
- 本轮不做：真实键鼠执行、界面图与模型改动、GitHub 推送、四类任务 dry-run 任务链（候选 D）。

【步骤1：编码实现】

- 技术选型：全部在 GUI 层与识别器输出层改动，**不动感知算法、不动模型**；
  命中框用 `cv2.rectangle` 直接画在原帧上（坐标按 `logical → 真实像素` 换算，
  因为模板命中框是 1920x1080 逻辑坐标）。
- 主要改动：

```text
astralpilot/gui/first_screen.py
  - SceneRecognizer.recognize(): 增加 templates / ocr_texts / nn(top1,prob,ood,known,rejected_by)
    / rejection_reason / decision_text 六组证据字段
  - _rejection_reason(): 说清"为什么拒识"（模型判 unknown 类 / OOD 超阈值 / 证据不足）
  - _describe_decision(): 一句话结论（判定什么 + 证据强度，或拒识原因）
  - draw_evidence(): 在帧上画模板命中框 + 分数 + ASCII 结论条
  - load_image(): 支持中文路径的读图（np.fromfile + imdecode）
  - FirstScreenWindow: 左栏加"导入截图（离线识别）"；import_frame() / _on_imported()；
    审计写 imported_frame（sha256 + 结论 + 拒识原因 + 命中列表 + real_input=false）
  - SingleFrameWorker: 单帧识别线程（不碰输入控制器）
scripts/capture_first_screen.py
  - 新增 --import：抓"真实帧 + 命中框 + 结论"的第一屏可视证据
tests/test_first_screen_import.py
  - 导入链路 4 条行为测试
```

- 依赖：**新增运行时依赖 0 个**。
- 十倍目标（只写不执行）：让每一次识别都产出一份**可回放的证据包**
  （帧 + sha256 + 命中框 + 各路分数 + 拒识原因 + 审计行），
  于是"界面为什么这么判"永远能被第三方独立复核，而不是只能相信界面上的一个词。

【步骤2：运行验证】

命令（可复跑）：

```bash
python -m pytest tests/test_first_screen_import.py tests/test_first_screen.py -q
python scripts/capture_first_screen.py \
  --import data/real_frames/login_live_20261129/frame_00_initial.png \
  --out data/reports/round06/first_screen_import.png
python -m pytest -q
```

实测结果（observed）：

- 导入一张**真实**标题屏帧后的界面状态：
  `画面来源=导入截图 frame_00_initial.png`、`识别场景=unknown（拒识）`、`可信度=0.883`、
  `识别耗时=766.3 ms`、`状态=已识别导入截图（离线，只读）`；
  说明行：`拒识（模型自己判为 unknown 类，OOD 陌生度 0.817 超阈值，模板与文字证据均不足）·
  模板命中 0 个 · NN top1 unknown(0.77) · OOD 0.8167 · sha256 d85b22c06f70`；
- 帧上画出 ASCII 结论条：`screen=unknown known=0 conf=0.883 hits=0 nn=unknown(0.77) ood=0.8167`；
- 审计写入 `imported_frame` 事件（sha256 / 结论 / 拒识原因 / 命中列表 / `real_input=false`）；
- 坏文件 → 状态显示"失败：无法读取图片：…"并写 `import_failed`；
- 底栏仍然**恰好三个**按钮（导入入口在左栏）；
- 导入全程 0 次真实键鼠输入（门禁无授权、审计无 input_attempt）。

【步骤3：结果自评】

- 达成的：目标提示词 §2 的第 3 条验收项从"未满足"变成"可亲手验证"——
  导入一张真实截图，就能看到识别结论、拒识原因、模板命中框与 sha256。
- 没达成的：框在这张帧上是 0 个（真实模板缺失，命中 0 属预期——这恰恰把
  round04 测到的"真实模板几乎为空"可视化出来了）；任务链还没接（候选 D）。
- 自评：本轮是**把测量能力交付给用户**，不是把识别能力变强；
  它让下一轮补模板（F）时能立刻看到"补了有没有用"。

【步骤4：修正迭代】

本轮测试抓到一个真 bug 并已修复：

- **审计字段名与位置参数撞名**：`write_audit(path, event, **fields)` 里我用了 `path=` 作为
  字段名（截图路径），与位置参数 `path`（审计文件路径）冲突 → `TypeError: got multiple values
  for argument 'path'`，导致导入链路的审计写不进去、坏文件的状态也不更新。
  改为 `image_path=`。**教训**：审计写入的字段名不能与函数位置参数同名。

另有一处口径修正：证据抓取脚本原来固定等待 N 秒就截图，导入识别要加载模型并跑 OCR，
固定等待会拍到"识别中"的半成品 → 改为"等到出结果或失败再截图"。

【本轮最终结果】

- 状态：**first_screen_evidence_ready**（第一屏可以喂真实截图并给出可复核的识别证据）。
- 安全口径不变：`mode=learning_first_read_only`，导入与观察全程只读，0 次真实键鼠输入，未推 GitHub。
- 已知限制：
  1. 导入的帧只做识别，**不会**驱动任何任务（任务链仍是候选 D）；
  2. 命中框只画模板命中，OCR 文本框没画（OCR 引擎不返回框坐标的完整集合）；
  3. 第一屏用的 OOD 分数（0.8167）与 round04 冻结评测（0.4666）不同，因为两者后端不同
     （第一屏走产品配置的 Torch 后端，评测器走 ONNX）——同一帧不同后端的分数不可直接比较，
     这一点已写进状态文件的已知限制；
  4. 阈值冻结口径仍待用户确认。
- 下一轮候选：
  - **D 四类任务接线**：第一屏「开始」从只读观察升级为 dry-run 跑完整任务链并判定后置条件；
  - **F 真实模板与按钮级语料采集**（需用户开着游戏配合；命中框能立刻看出补模板有没有用）；
  - **G2' 拒识证据链入审计**：把"是哪一路拒的"也写进 `first_screen_audit.jsonl` 的结构化字段。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round06/round06_state.json`。
