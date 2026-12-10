# round14 六节报告（2026-12-10）：收口独立复核的 9 条发现

【本轮任务】

- 轮次：`round14`；方向：**把 round13 的结论修到"在干净克隆里也站得住"**（round13 的独立 verifier 给出 VERDICT: PARTIAL）。
- 本轮唯一功能：修掉独立复核指出的问题，**不改识别能力**。
- 假设：round13 的核心结论是对的，但支撑它的"证据与口径"有 5 处不严谨；只要把这些补齐，
  结论在工作树与干净克隆两个口径下就都成立。
- 原始材料：verifier 子代理报告（9 条发现）、`tests/test_real_login_anchor.py`、`data/reports/round13/*`、
  `scripts/build_screen_graph.py`。
- 成功判据：工作树全量回归退出码 0；**干净克隆里本轮新增的测试由 fail 变 skip**（不再引入新失败）；
  生成器产物与入库 login/map 节点逐字段一致；错窗负对照拿到真实分值；报告与冻结提案补齐三条限定。
- 失败判据：靠改哈希/改口径掩盖；让干净克隆仍然变红；把复核发现当成已修而未修。
- 独立验证机制：干净克隆实跑对照（round12 基线克隆 vs 本轮克隆）、生成器沙箱实跑一致性、负对照探针重跑。

【步骤 1：修什么】

```text
tests/test_real_login_anchor.py
  ① 加 skip 守卫：真实模板索引 / 真实登录帧缺失即 pytest.skip（范式同 tests/test_frozen_real_test_set.py）；
  ② 错窗负对照拆成独立用例 test_login_templates_do_not_fire_on_wrong_window_frames，
     并要求真的找到帧（原来混在主负对照里，空跑也不会暴露）；
  ③ 不依赖本地素材的"界面图接线"用例留在最前，任何克隆都能跑。
data/reports/round13/_probe_crops.py
  ④ 错窗负对照 glob 由 "*/*.png"（匹配 0，空跑）改成 "*/*/frame.png"，重跑后拿到真实分值。
data/reports/round13/screens_regenerated.yaml
  ⑤ 用含 3b 步的现版生成器重新生成（旧档是 3b 步之前产出的，已过期）。
data/reports/round13/{report.md,round13_state.json,freeze_proposal_v2.json}
  ⑥ 修正数字口径并追加独立复核要求写明的三条限定（原文保留，只追加）。
```

- 依赖：**新增运行时依赖 0 个**。

【步骤 2：运行验证】

- **工作树全量回归**：`python -m pytest -q ...` → **1984 条 / 0 失败 / 0 错误 / 8 跳过 / 431.9s / 退出码 0**
  （round13 是 1983 条；本轮 +1 条错窗负对照独立用例）。
- **干净克隆复现（本轮的决定性证据）**：
  `git clone D:\xiix <临时目录>` → 克隆里 `assets/templates/real/`、`data/real_frames/`、`data/real_captures/`
  **全部缺失**（.gitignore 第 105/124/125 行）→ 跑 `tests/test_real_login_anchor.py`：
  **6 passed + 6 skipped + 0 failed**（round13 时这里是 4 条 failed）。
  全量套件在克隆里的失败数：round12 基线克隆 **25** 条 vs round14 克隆 **25** 条（同一批 8 个**既有**测试文件，差异 0）；
  同一克隆内 A/B 切换测试文件版本：修前 **4 failed** → 修后 **2 passed + 6 skipped + 0 failed**；
  既有测试文件清单 = audit_objective_rounds / daily_flow /
  evaluate_new_model_probe / first_screen_import / objective_completion_audit / real_mode_tools /
  task_menu_integration / world_recognition），**不含本轮新增文件**。
- **生成器一致性（沙箱实跑 + 重新生成）**：现版生成器重跑后，入库 `screens.yaml` 的 `login`、`map` 两个节点
  与生成器输出**逐字段一致**（`login_identical: true`、`map_identical: true`，证据 `data/reports/round14/screens_regen_diff.json`）；
  仍有差异的只有 `daily_training` / `mail` / `phone_menu` 三个节点——**既有漂移，HEAD 即存在，非本轮引入**。
- **负对照重跑（错窗帧真的被扫到了）**：错窗桌面帧 4 张上，两个模板最高分 **0.161 / 0.2463**（阈值 0.9）。
- **对外口径统一为三档**：ROI(pad60) 0.311 / 0.358；**全帧（最保守）0.5488**；真实游戏内会话帧 0.6449 → 阈值 0.9 之下余量 **0.2551**。

【步骤 3：结果自评】

- 达成了：复核指出的 9 条里，**5 条已修**（clone 守卫、过期佐证、空跑探针、负对照口径、min_score 数字）；
  **3 条转为已写明的限定**（Enter 进游戏仅 mock 成立 / clean-clone 口径 / in-game 同款图标无样本可测）；
  **1 条既有漂移**如实记录（daily_training / mail / phone_menu，HEAD 即存在，本轮不追平以免混入无关改动）。
- 没达成的：**干净克隆的全量套件仍然是红的**（既有 8 个测试文件依赖被 gitignore 的素材，round12 基线同样红，
  属既有缺陷，未在本轮扩大范围去修）；**按钮级召回仍不可测**；**登录类仍是同会话近重复证据**。
- 自评：本轮不是能力推进，是**证据口径收口**——把"能跑"升级成"换个干净环境也说得清"。

【步骤 4：问题与修复 / 最终结果】

1. **round13 引入的 clean-clone 缺陷**：新测试无 skip 守卫 → 克隆里必红 4 条。
   修法：按 `tests/test_frozen_real_test_set.py` 的范式加守卫；复测 6 passed / 6 skipped / 0 failed。
2. **佐证过期**：`screens_regenerated.yaml` 生成于 3b 步之前，不能证明"与生成器一致"。
   修法：用现版生成器重生成 + 新增 `screens_regen_diff.json` 做逐字段核对。
3. **探针空跑**：`_probe_crops.py` 的错窗 glob 写错 → `wrong_max` 全 null（当时报告里"错窗帧无命中"其实是**没扫到**）。
   修法：改 glob + 重跑 + 拆成独立测试用例。
4. **口径偏乐观**：负对照只给了 ROI 口径的 0.358；全帧口径是 0.5488，live_session 0.6449。
   修法：三档口径全部写进冻结提案与报告，按最保守口径（余量 0.2551）陈述。

- 本轮最终结果：状态 **evidence_hardened**（结论口径收口，能力未变）。
- 安全口径不变：只读，**0 次真实键鼠输入**，未连游戏，未推 GitHub。
- 已知限制（本轮新增/确认）：
  1. 干净克隆全量套件仍红（既有 8 个测试文件依赖 gitignore 素材）→ 属既有缺陷，下一轮可做"把真实素材换成可入库的最小替身"；
  2. `real/map/title_real` 在真实 map 帧只打 0.8286 < 阈值 0.9 → map 的真实必需锚点目前**是惰性的**（map 实为 OCR 语义组识别）；
  3. 登录帧互为近重复 → 11/11 仍是功能证据；
  4. 真实游戏内 esc_menu/设置类界面的同款"更新/设置/退出"图标误命中**无真实样本可测**（真实帧只有 7 类）；
  5. 『全量回归 0 失败』只在工作树成立。
- 下一轮候选：
  - **G9 真实渲染否决的其余界面**（mail / sign_in / chest_reward / popup / network_error / story_complete / battle_victory）
    + 让 map 的真实锚点真正生效（阈值 0.9 → 0.82，需负对照复核）；
  - **G10 按钮级召回评测器**（让"关键按钮召回"可测）；
  - **F 跨会话真实素材采集**（需用户开着游戏配合）。
- 恢复方式：`/goal resume`；恢复后第一动作 = 读 `data/reports/round14/round14_state.json` 与
  `data/reports/round13/freeze_proposal_v2.json`（含三条必须写明的限定），先确认阈值口径。