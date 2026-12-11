from pathlib import Path
ROOT = Path(r"D:/xiix")
r34 = ROOT/"data/reports/round34"
BT = chr(96)*3
report = """# round34 六节报告（2026-12-14）：未知场景拒识加固 + 账本证据绑定根因修复

【本轮任务】

- 轮次：round34；方向：**G33 未知场景拒识加固**（零外部证据不得被 NN 独断接受）
  ＋ **G34 轮次账本证据绑定根因修复**（同一根因第二次出现 -> 封硬检查）。
- 假设：融合层那道 nn_only_threshold 闸门写在 best.total <= 0 分支里，而 NN 加权（1.15*p）
  必然把 total 抬过 unknown_threshold（0.45），**所以那道闸门数学上不可达** —— 零外部证据的帧
  只要 NN 自信就会被接受成已知界面。同时轮次账本把**可变活文件**登记成不可变工件，导致任何
  后续合法修改都变成哈希失配（证据没坏，是绑错了东西）。
- 本轮唯一要消除的不确定性：**这两处「看起来在把关、实际没关」的闸门是否真的在生效**。
- 原始材料：
  - data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png
    （差分宇宙/乐园漫记模式选择页真实帧）；
  - data/reports/round17/manifest_weak_186.json（206 帧弱标注评测集）；
  - data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json
    （round36 的独立可恢复性判定，已入库）；
  - git commit 774383b81b4e（objective_041 登记字节的原始出处）。
- 成功判据：零外部证据帧必须判 unknown；206 帧 OCR 路径与快路径 top-1 均不退化、不新增错误帧；
  账本审计从 failed 收敛为 partial（0 error，两处漂移以 gap 形式仍可见）；硬检查三路负对照成立；
  合成四类任务链 4/4；全量回归 0 失败 / 退出码 0。
- 失败判据：只调低 nn_only_threshold 而不修闸门位置（仍不可达）；用改写账本哈希的方式让审计变绿；
  闸门把有模板/OCR 证据的正常帧一起拒识。
- 独立验证机制：**真实帧裸跑 + 206 帧双路径评测 + 负对照 + 篡改/证据缺失负对照 + 静态守卫 + 全量回归**。

【步骤1：编码实现】

技术选型：融合层加闸门（不改 NN，不改阈值数值语义）；账本侧改**绑定**而不是改**哈希**。

最小基线：融合层零证据闸门（FusionConfig.reject_nn_only，默认 True，可用 False 做对照）。

依赖：不新增依赖。

命令：

""" + BT + """bash
python scripts/evaluate_real_samples.py --manifest data/reports/round17/manifest_weak_186.json \
  --out data/reports/round34/eval_weak_206_after_reject_nn_only.json
python scripts/measure_real_fast_path.py --manifest data/reports/round17/manifest_weak_186.json \
  --out data/reports/round34/_probe_weak_fast_path_r34.json --skip-template-matrix --no-ocr
python scripts/audit_objective_rounds.py
python scripts/check_ledger_evidence_binding.py --root D:/xiix \
  --out data/reports/round34/ledger_evidence_binding_check.json
python -m pytest -q --basetemp=C:/Users/Administrator/AppData/Local/Temp/r34_full2 -p no:cacheprovider
""" + BT + """

预期：零证据帧拒识；top-1 不退化；账本 0 error；硬检查 passed=true；回归 0 失败。

外部成功判据：真实帧上 frame_34 由 world(known=true) 变 unknown(known=false)，理由可追溯。

外部失败判据：任何新增错误帧；任何有外部证据的帧被误拒识；账本审计仍报 error。

实现要点：

1. astralpilot/cognition/state.py
   - 新增 FusionConfig.reject_nn_only: bool = True。
   - 闸门放在 estimate()：先看**整张界面图**里有没有任何**未被排斥证据否决**的界面的
     模板命中 / OCR 关键词 / OCR 语义组；没有就拒识（screen_id=unknown, known=false, 置信 0）。
   - **排斥证据否决优先**：若已有界面被排斥证据否决，走既有「被排斥证据否决」分支，
     理由不被零证据闸门抢走（既有测试 test_vetoed_nn_candidate_cannot_return_through_fallback 锁定）。
   - 理由写进 best.evidence，避免收尾被 best.evidence 覆盖后丢失「为什么不动手」。
2. scripts/audit_objective_rounds.py
   - 新增哈希策略 legacy_unrecoverable：**登记哈希有值、但登记字节已不可获得**时降级为 gap，
     前提是独立证据文件**逐路径**确认该路径不可恢复；证据缺失/不含该路径/无理由 -> 照旧报 error。
   - 报告哈希与工件哈希共用同一套口径。
3. data/reports/objective_rounds.jsonl
   - objective_041：工件引用从活路径改为**不可变快照**，**登记哈希一字不改**（与 round06 修
     objective_005 的手法一致）。
   - objective_034：策略改 legacy_unrecoverable，附 legacy_reason + 指向 round36 的
     逐路径可恢复性判定证据。
4. scripts/check_ledger_evidence_binding.py（新增、入库）：账本证据绑定硬检查。
5. .qoder/skills/ledger-evidence-binding/SKILL.md（新增）：硬检查 Skill（触发条件/硬规则/检查命令/拦截记录格式）。

【步骤2：运行验证】

实测（全部为 observed，附 SHA-256 见 data/reports/round34/evidence_hashes.json）：

A. 融合层根因与修复效果
- 根因（observed）：state.py::_finalize 的 nn_only_threshold 闸门位于 best.total <= 0 分支；
  NN 加权 1.15*p 使 total 必然 > 0，闸门不可达。
- 206 帧里仅 2 帧零外部证据。其中 frame_34_after_elevated_f.png 被 NN 以 p=0.852 认成
  **world**（known=true，置信 0.826）—— 这是一起**未知场景的误接纳**，直接违反硬线
  「未知场景必须判 unknown、拒识 >= 99%」。
- 修复后同一帧：world(known=true, conf 0.826) -> **unknown(known=false, conf 0.0)**，
  理由 nn:0.852; 零外部证据(无模板/OCR命中):NN独断不采信->拒识。
- OCR 路径 206 帧：199/206 (0.966019) -> 199/206 (0.966019)，**逐帧只有 1 帧判定变化，
  新增错误 0、修复错误 0**。
- 快路径 206 帧：163/206 (0.791262) -> 163/206 (0.791262)；15 帧变化，其中 **4 帧原本
  known=true 的误接纳**（se_03 / si_03 / so_03 / frame_34）现为拒识，另 11 帧理由由 world 变 unknown。
- 口径说明：弱标签口径下该帧仍算错（弱标签写的是 login）；round32 记录的真模型错仅此一帧，
  按人工复核（该帧与 12 帧真实登录语料 OCR 词表**零交集**，是模式选择页而非登录页），
  它现在**从「自信认成 world」变为「正确拒识 unknown」**。口径冻结仍待用户确认。

B. 账本证据绑定根因
- 根因（observed）：账本把**可变活文件** scripts/capture_real_frame.py 登记成不可变工件；
  round11/round12 合法修改它（capture-guard + corpus-provenance）后必然失配。
- objective_041（可恢复）：登记哈希 9f2095c0a863218d8027830d570c7562723ad0e14f723d67c0f4fd142ad7e034
  在 git commit 774383b81b4e **逐位存在**（12800 字节，SHA-256 精确匹配）。已物化为
  data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py，
  账本改引用该快照，**登记哈希一字未改**。
- objective_034（不可恢复）：报告与门禁日志的当前字节带 AIGC 溯源水印头且正文有改动。
  穷举范围：git 全库 1680 个 blob x 8 变体、工作区 60313 个文件 x 3 变体、剥水印后 16 种
  空白/编码变体、NFC/NFKC 归一化 —— **全部未命中登记哈希**；round36 的独立判定
  （evidence_recoverability.json，已入库）逐路径确认为 unrecoverable。据此按
  legacy_unrecoverable 降级为 gap，**不改写任何历史哈希**。
- 账本审计：failed(36 passed / 4 partial / 2 failed / 3 errors) -> **partial(37 / 5 / 0 / 0 errors)**；
  36 条 gap 分布：objective_001 10、002 8、003 10、004 6（前四轮是历史遗留：哈希字段本就为 null）、
  objective_034 2（本轮有证据降级）。退出码仍为 1（契约要求 status=passed 才返回 0；仍有 gap）。

C. 硬检查与负对照
- scripts/check_ledger_evidence_binding.py：passed=true，live_source_drift=0，violations=0，
  unrecoverable_downgraded=2。
- 三路负对照（证明检查器本身有效，不是只会说通过）：
  C1 活文件绑定漂移 -> exit=1，live_source_drift=1（抓到了）；
  C2 证据未覆盖的失配 -> exit=1，violations>=1（抓到了）；
  C3 合法降级 -> exit=0，violations=0（未误报）。

D. 其它
- 合成四类任务链：daily 11/11、main_story 5/5、chest 3/3、farming 3/3，**4/4**，unmet=0。
- 全量回归：见 data/reports/round34/full_regression.log（tests/passed/skipped/failed/exit_code 见
  data/reports/round34/evidence_hashes.json）。

【步骤3：结果自评】

功能跑通：零证据拒识与账本绑定两条线都达成，206 帧双路径无退化。

稳定性：闸门用配置开关 reject_nn_only 保留对照能力；账本侧两种情形分别有机制
（可恢复->快照、不可恢复->有证据降级），不依赖人工判断。

可复用性：scripts/check_ledger_evidence_binding.py 入库，任何轮次登记工件后都能跑；
Skill 文档给出触发条件与硬规则。

错误闭环：本轮发现并修掉 3 条回归（既有测试断言因本轮改动而失效：账本测试的 rounds_failed == 2、
完成审计过程检查的 status == failed、以及**语义回归** —— 零证据闸门抢走了「被排斥证据否决」的理由）。
语义回归那一条是真问题，已改为「排斥证据优先」，并由既有测试锁定。

评分：8.5/10

【步骤4：修正迭代】

根因（两处「看起来在把关、实际没关」）：

1. 融合层：闸门位置错误 —— 判据挂在 best.total <= 0 上，而 NN 加权让 total 必然 > 0。
   修正：判据改为「整张界面图里有没有任何未被否决的模板/OCR 证据」，与 NN 概率无关。
2. 账本层：证据绑在**可变活文件**上 —— 只要后续合法修改就必然失配。
   修正：可恢复的物化成不可变快照（哈希不变），不可恢复的走有独立证据的降级并留 gap 痕迹。

本轮未淘汰的方案：降低 nn_only_threshold 数值（治标，闸门仍不可达）；
在账本里直接改写哈希让审计变绿（伪造证据链，违反铁律 5.4）。

已知限制：见 round34_state.json 的 known_limitations。

【本轮最终结果】

本轮：G33 + G34 完成，本地提交，未推送（推送待用户确认）。

总目标：**未完成**。本轮只推进了拒识硬线与证据链两项；四类真实任务闭环、真实键鼠执行、
跨会话真实素材（F）与按钮级真值仍未达成，阈值冻结口径仍待用户确认。
"""
(r34/"report.md").write_text(report, encoding="utf-8")
print("report written", (r34/"report.md").stat().st_size)
