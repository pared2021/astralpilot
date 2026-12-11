# round34 计划（G33 未知场景拒识加固 + G34 账本证据绑定根因修复）

## 现状账本

已有能力：
- 融合层三路证据融合（模板 / OCR / NN）与弱证据兜底。
- 轮次账本 + 审计器（scripts/audit_objective_rounds.py）逐轮校验报告六段式与工件哈希。

缺失能力：
- **零外部证据的帧没有任何拦截**：NN 自信就能被接受成已知界面。
- **账本把可变活文件登记成不可变工件**：后续合法修改必然造成哈希失配。
- 账本审计契约没有「登记字节确实不可恢复」这一档，只能要么 error、要么没有依据地放行。

证据：
- data/reports/round32/eval_weak_206_after_confirm.json（round32 基线 199/206）。
- data/reports/objective_round_audit.json（round33 基线：failed / 3 errors）。
- data/reports/objective_rounds/objective_036_evidence_recoverability/evidence_recoverability.json。

当前阻塞：
- 拒识硬线「未知场景必须判 unknown、拒识 >= 99%」当前 NN 层拒识 ~0.909，融合层无独立闸门。
- 账本审计 exit code 1，使完成审计的 4 个过程检查（runnable_round_delivery / measured_error_closure /
  six_section_reports / path_elimination）全部 failed。

## 界面草图（本轮不改 GUI）

本轮不触碰 GUI。第一屏形态不变：左侧四类任务入口，右侧当前状态与最近一次识别截图，底部三按钮。
唯一会被本轮间接影响的地方：右侧「当前状态」在零证据帧上会显示 unknown（拒识）而不是误报的世界大世界。

## 模块清单

- astralpilot/cognition/state.py：融合层零外部证据闸门（新增配置项 + 闸门 + 排斥证据优先）。
- scripts/audit_objective_rounds.py：新增 legacy_unrecoverable 哈希策略（逐路径证据核对）。
- scripts/check_ledger_evidence_binding.py（新增）：账本证据绑定硬检查。
- data/reports/objective_rounds.jsonl：objective_041 改引用不可变快照；objective_034 降级并附证据。
- data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py（新增快照）。
- tests/test_nn_only_rejection.py、tests/test_audit_unrecoverable_policy.py、
  tests/test_check_ledger_evidence_binding.py（新增 18 条，含负对照）。
- .qoder/skills/ledger-evidence-binding/SKILL.md（新增硬检查 Skill）。

## 依赖清单

不新增运行时依赖。全部用既有 stdlib（hashlib / json / subprocess）。

## 验收清单

1. 零外部证据帧判 unknown、known=false、理由可追溯。
2. 206 帧 OCR 路径 top-1 不退化（>= 199/206），新增错误 0。
3. 快路径 top-1 不退化（163/206），误接纳帧转拒识。
4. 账本审计 0 error；两处漂移以 gap 形式仍可见；objective_041 哈希逐位不变。
5. 硬检查通过，且三路负对照成立（能抓到活文件漂移 / 无证据失配；不误报合法降级）。
6. 合成四类任务链 4/4。
7. 全量回归 0 失败 / 退出码 0。
8. 既有语义不被破坏：OCR 排斥组命中的帧仍给出「被排斥证据否决」理由。

## 失败判据

- 只调低 nn_only_threshold 而不修闸门位置（闸门仍不可达）。
- 在账本里直接改写哈希让审计变绿（伪造证据链）。
- 闸门把有模板/OCR 证据的正常帧一起拒识（误伤）。
