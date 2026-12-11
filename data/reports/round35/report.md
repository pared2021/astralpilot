# round35 报告：G38 已知判定与对外报告置信同口径 + G39 人工复核口径落地

## 【本轮任务】

本轮假设：融合层的「拒识闸门」量的是**原始加权总分** best.total，而对外报告的 confidence 是
**扣掉区分度之后**的值；两个候选打平时 margin=0，confidence 塌到 0.72×total，于是出现
「过了总分闸门、但置信低于阈值」的矛盾判定。实测真实帧 m2_01_confirm.png（删除邮件二次确认框，
背景被游戏自带模糊）被判成 phone_menu / known=true / 置信 0.3356 < 阈值 0.45。
GUI 的识别检查闸门本来就要求 confidence ≥ 阈值（那一帧会判不通过），融合层却宣称「已知」——
**两层口径不一致**，而且引擎会拿这张 0.34 置信的猜测继续规划动作。

本轮最小功能：
1. **G38**：把「宣称已知」必须过的闸门从原始总分改成**最终置信**（新增
   `FusionConfig.min_known_confidence`，默认与 unknown_threshold 同值 0.45；GUI 识别检查读同一个键）；
2. **G39**（配套产出证据，不产功能）：把 206 帧里 7 帧分歧**逐帧目视复核**落成机器可读的人工复核真值，
   并给出可复跑的双口径计分脚本，让「阈值冻结用哪套口径」这个待用户决策的问题有逐帧可核的依据。

原始材料：真实帧 `m2_01_confirm.png` / `frame_12_world_initial.png` / `frame_34_after_elevated_f.png` /
4 帧委托页、206 帧弱标注评测集 `data/reports/round17/manifest_weak_186.json`（**标签未做任何改动**）、
入库的真实界面图 `assets/screens/screens.yaml`、round34 的评测存档。

成功判据：目标帧底层界面判 unknown 且 primary 仍是 confirm_dialog；206 帧弱标签口径 199/206 不退化、
新增错误 0；快路径逐帧零变化；不存在 known=true 且置信 < 0.45 的帧；双口径计分可复跑；
合成四类任务链 4/4 且闸门开关对合成链零行为影响；全量回归 0 失败。

失败判据：只调低阈值而不同口径（会让 m2_01 重新变回已知）；闸门误伤强证据帧；改动评测集标签来让数字变好；
合成任务链退化。

独立验证机制：独立 verifier 子代理按 `data/reports/round35/verify_brief.json` 的 C1~C9 逐条复测，
必须用**当前出货代码**重跑数字，不许引用本轮存档；本轮自带的负对照包括：
合成链闸门 A/B（开/关）、强 OCR 语义组负对照、守卫测试用真实数据、评测集 manifest 零改动。

## 【步骤1：编码实现】

技术选型：Python 标准库 + 仓库既有依赖，**不新增任何运行时依赖**。

### 改什么

1. `astralpilot/cognition/state.py`
   - `FusionConfig` 新增 `min_known_confidence: float = 0.45`（注释写明根因与口径）；
   - `_finalize` 情况 4：算完最终置信（含区分度调整）后补一道闸门——
     `known and conf < min_known_confidence and not strong` -> 返回
     `screen_id=unknown, known=false`，置信保留实测值（0.3356），理由写明「候选打平/证据弱」；
   - 理由必须写进 `best.evidence`：`estimate()` 收尾会用 `best.evidence` 覆盖 `est.reason`，
     不写进去 GUI/日志就看不到「为什么不动手」（这是本轮实测踩到的第一个坑，见步骤 4）。
2. `astralpilot/core/config.py`：新增 `perception.fusion.min_known_confidence = 0.45`；
   `astralpilot/runtime/bootstrap.py` 与 `astralpilot/gui/workers.py`：把配置接进 `FusionConfig`，
   引擎与 GUI 共用同一个数。
3. `astralpilot/gui/pages/tasks.py`：识别检查闸门改读 `perception.fusion.min_known_confidence`
   （原来读 `unknown_threshold`，而融合层根本不读它）。
4. `scripts/score_reviewed_labels.py`（新增）：按「弱标签 / 人工复核」× 「底层界面 / 主界面」
   四套口径给评测结果打分，并校验每帧哈希、列出每套口径的错例。
5. `data/reports/round35/reviewed_label_corrections.json`（新增）：7 帧人工复核真值，
   每条带理由、验证方式、verdict 类型。
6. `tests/test_confidence_known_gate.py`（新增 6 条）：守卫测试**用真实帧 + 入库的真实 screens.yaml**，
   不用自造夹具。
7. `data/reports/round13/freeze_proposal_v2.json`：更新到 G38/G39 的实测口径（status 仍是
   `awaiting_user_confirmation`，**阈值本身不替用户冻结**）。

完整入口：

```bash
# 目标帧裸跑（真实帧上的拒识）
python scripts/evaluate_real_samples.py --manifest data/reports/round35/_probe_mini_m2.json --out data/reports/round35/_probe_m2_after.json
# 206 帧 OCR 路径
python scripts/evaluate_real_samples.py --manifest data/reports/round17/manifest_weak_186.json --out data/reports/round35/eval_weak_206_after_g38.json
# 快路径（无 OCR）
python scripts/measure_real_fast_path.py --manifest data/reports/round17/manifest_weak_186.json --out data/reports/round35/_probe_weak_fast_path_r35.json --skip-template-matrix --no-ocr
# 双口径计分
python scripts/score_reviewed_labels.py --eval data/reports/round35/eval_weak_206_after_g38.json --out data/reports/round35/reviewed_caliber_scores.json
# 合成四类任务链（结果写 round35，勿改 round09 的继承文件）
python data/reports/round35/_probe_run_task_dryruns.py
# 闸门 A/B（合成链零行为影响）
python data/reports/round35/_probe_chest_ab.py chest
# 延迟 A/B
python data/reports/round35/_probe_latency_g38.py
# 守卫测试
python -m pytest tests/test_confidence_known_gate.py -q
```

预期结果：目标帧 screen_id=unknown、known=false、primary=confirm_dialog；
206 帧弱标签 199/206；快路径逐帧零变化；人工复核口径 206/206；
合成链 4/4；全量回归 0 失败。

外部成功判据：独立 verifier 用当前代码复测 C1~C9 全部通过。
外部失败判据：任一主张被证伪（尤其 C2 掉分、C5 复核真值与画面对不上、C7 守卫用自造数据）。

## 【步骤2：运行验证】

实测输出（全部来自本轮产物，证据见 `evidence_hashes.json`）：

- **目标帧 `m2_01_confirm.png`**：
  改前 `screen_id=phone_menu, known=true, confidence=0.3356, primary=confirm_dialog`；
  改后 `screen_id=unknown, known=false, confidence=0.3356, primary=confirm_dialog`，
  理由 `置信不足(0.336<0.45):候选打平/证据弱，不判已知界面; ocr:['邮件']`。
  叠加层仍认得出 -> round32/33 的「绝不点确认」护栏不受影响。
- **206 帧 OCR 路径**：弱标签底层口径 **199/206 = 0.966019**（与 round34 相同）；
  **逐帧只有 1 帧判定变化**（就是上面那帧），**新增错误 0**；known_match 199/206；
  **known=true 且置信 < 0.45 的帧：0**。
- **快路径 206 帧**：**逐帧零变化**，163/206 = 0.791262；known 且置信 < 0.45 的帧：0。
- **双口径计分**（脚本 `scripts/score_reviewed_labels.py` 可复跑）：
  弱标签·底层 199/206 = 0.966019；弱标签·主界面 199/206 = 0.966019；
  **人工复核·底层 206/206 = 1.000000**（G38 前为 205/206 = 0.995146）；
  **人工复核·主界面 206/206 = 1.000000**。
- **合成四类任务链**：**4/4**（daily 11/11、main_story 5/5、chest 3/3、farming 3/3，unmet=0），
  结果写在 `data/reports/round35/task_dryrun_results.json`（round09 的继承状态文件**未被改写**）。
- **闸门 A/B（负对照）**：chest 在闸门开(0.45)/关(0.0)下
  **都通过、都 287 步、都奖励 251.52、都出现一次 GameStuckError 并自恢复**
  -> G38 对合成链**零行为影响**；那次卡顿是合成环境既有行为，不是本轮改动引起的。
- **守卫测试**：`tests/test_confidence_known_gate.py` 6 条全通过（含真实帧用例与负对照）。
- **GitHub 同步（已获用户授权并完成）**：推送 `97b4eee..4df13e2 main -> main`，**56 个提交**，
  退出码 0；推送后 `git rev-parse HEAD` 与 `refs/remotes/origin/main` 均为 `4df13e2`。
  第一次尝试失败：全局 git 配置把 github.com 指向 `http://127.0.0.1:7897`，该端口当时未监听
  （`Failed to connect ... over proxy 127.0.0.1`）；绕过代理直连被重置
  （`Recv failure: Connection was reset`）。**没有盲目重试**，而是先定位代理端口状态，
  确认代理恢复后再推，**未改动用户的全局 git 配置**。
  `github_sync.json` 随之迁移到 `status=synced`（含 pushed_range、退出码与可核验锚点）。
- **推送内容自查**：无模型权重/数据集/压缩包（`assets/models`、`data/real_frames`、
  `assets/templates/real` 均按 .gitignore 不入库）；最大入库文件 2.03MB（评测 JSON），
  远低于 10MB 的 Git LFS 门槛；**42 张入库图片经 OCR 全扫，0 处账号 UID**
  （`data/reports/round35/_probe_image_uid_scan.py`）。
  **需要如实记下的既有暴露**：账号 UID 字符串（174052567）在**本次推送之前**就已存在于
  origin/main 基线的 `handoff.json` 等文本产物中；本轮新增的同类出现在评测产物的 OCR 明细里
  （评测 JSON、`corpus_titles.json`）。因「不得强推/重写共享历史」，未做追溯清理；
  真实帧原图本身**不在仓库里**。

- **全量回归**：**2063 条 / 0 失败 / 0 错误 / 8 跳过 / 401.21s**（计数取自 junit XML：data/reports/round35/full_regression.junit.xml；round34 的 2057 条 + 本轮净增 6 条守卫测试）。注：PowerShell 重定向写出的 .log 是 UTF-16，且后台 shell 收尾截断了最后一行，所以计数以 junit 为准；完整退出码证据见完成审计重跑全量后的 data/reports/objective_completion_audit/pytest.log。
- **轮次账本审计**：status=partial，37 passed / 5 partial / 0 failed / 0 errors（本轮未改账本，
  与 round34 一致；36 条 gap 仍是 objective_001~004 的 34 条历史遗留 + objective_034 的 2 条）。
- **账本证据绑定硬检查**：passed=true、live_source_drift=0、violations=0、unrecoverable_downgraded=2。- **完成审计（刷新后）**：状态 `not_complete`；18 项里 passed 12 / partial 3 / failed 2 / blocked 1 / unverified 0。
  - `github_sync`：**passed**（用户已授权并完成推送：97b4eee..306460c）。
  - `full_regression`：**passed**（2055 passed, 8 skipped, 5 warnings in 474.76s (0:07:54)，退出码 0）。
  - 仍未过的三项：`real_independent_corpus`（需 F 真实素材）、`real_model_evaluation`（依赖前者）、`real_task_closure`（blocked，需当轮授权）。

- **延迟 A/B**：**同口径 A/B 对照**（16 帧 round13 v2 干净集，产品真实策略、不强制 OCR，与 round34 同一口径）：闸门开 p50 **25.10ms** / p90 28.28ms / max 549.57ms；闸门关 p50 **24.77ms** / p90 28.04ms；**p50 差值 +0.33ms**（同机同帧噪声范围内）-> **无延迟回退**。本轮改动是纯判定分支（无 IO、无模型调用），且该 16 帧在闸门开/关下**行为完全一致**（changed_frames 为空）。200ms 预算：p50 25.10ms 达标。

环境：Windows 11 10.0.26340、Python 3.12.10；未连游戏、未发送任何键鼠输入。

关键证据与 SHA-256：见 `evidence_hashes.json`（本轮产物 + 改动源码 + 上游对照证据，
清单自身不列入以免自指；核对命令 `python data/reports/round35/_probe_hash_list.py --check`）。

## 【步骤3：结果自评】

本轮评分：**8.5/10**（只评价本轮工程与证据，不评价总目标）。

- 功能跑通：9/10。目标帧行为、206 帧两条路径、双口径计分、合成链、回归全部实测跑通。
- 稳定性：8/10。合成链与 206 帧结果**逐帧可复现**；但「背景不可读 + 有确认框」的状态现在会停下来
  而不是自动点「取消」，这是更保守但功能上更弱的方向（见已知限制）。
- 可复用性：8/10。双口径计分脚本 + 复核真值文件可复跑；但人工复核只覆盖 7 帧分歧，
  一致帧未逐帧目视，跨会话泛化仍缺素材。
- 错误闭环：9/10。本轮真实踩到并修掉两个坑（reason 被 evidence 覆盖、闸门口径错位），
  并用 A/B 证明合成链那次 GameStuckError 与本轮改动无关。

本轮证据支持：融合层「已知」与对外报告置信同口径；真实帧上不再出现「known=true 但置信 0.336」；
弱标签口径不掉分且逐帧只 1 帧变化；人工复核口径 206/206；合成链 4/4 且与闸门开关无关；
评测集标签零改动；守卫测试用真实数据。

本轮证据不支持：跨会话泛化；拒识率 ≥ 99%（域外真实帧只有 2 帧，样本不足）；
真机闭环；按钮级召回（仍无按钮级真值）；总目标完成。

## 【步骤4：修正迭代（未跑通则必填）】

1. **理由被 evidence 覆盖**：闸门首次实现后，目标帧输出里 `reason` 仍是旧文案
   `ocr:['邮件']`，看不出「为什么不判已知」。根因：`estimate()` 收尾处
   `est.reason = "; ".join(best.evidence[:6])` 会覆盖 `_finalize` 里设的 reason。
   改法：把闸门说明 `insert(0, ...)` 写进 `best.evidence`（插到最前，避免被 `[:6]` 截掉），
   重跑后理由变为 `置信不足(0.336<0.45):候选打平/证据弱，不判已知界面; ocr:['邮件']`。
2. **合成链 chest 阶段出现 GameStuckError**：第一反应是本轮闸门把某帧判成 unknown 导致
   「不动作 -> 画面不变 -> 卡死」。**没有靠猜下结论**，而是跑闸门 A/B（开 0.45 / 关 0.0）：
   两次都是 287 步、奖励 251.52、都出现一次同样的 GameStuckError 并自恢复
   -> 与本轮改动**无关**，是合成环境既有行为。教训与 round34 一致：
   「看起来像回归」要先做对照再下结论。
3. **闸门阈值与 unknown_threshold 的关系**：没有把 `min_known_confidence` 独立调低去迁就某一帧
   （那会让 m2_01 的 0.336 重新变回已知，正是要修的问题），而是保持两者同值 0.45，
   并用「强证据豁免」避免误伤完整 OCR 语义组。
4. **首次实现时没注意 reason 覆盖、也没预期到合成链可能受影响**：两处都是靠**实际跑**发现的，
   不是靠读代码推断出来的；下一次涉及 `_finalize` 返回值的改动，仍要先把 evidence 写入路径看清楚。

5. **推送第一次失败**：不是代码问题，是本地代理 127.0.0.1:7897 未监听。**没有反复重试**，
   而是先做端口探测与直连对照（直连被重置 -> 确认必须走代理），等代理恢复后一次推成功。
   顺带发现账号 UID 已存在于既有公开历史里，遂补做「入库图片 OCR 全扫」并把结论写进
   `github_sync.json` 的 `push_privacy_scan`，而不是当作没看见。

未淘汰本轮的方案：G38 与 G39 都是「更保守地拒识 + 更可复算的口径」，方向与硬线一致。
已淘汰的路径：靠调低阈值来「让指标好看」。

## 【本轮最终结果】

- 本轮功能 **G38**（已知判定与对外报告置信同口径）：**通过**。
- 本轮配套 **G39**（人工复核真值 + 双口径计分）：**通过**。
- 总目标：**未完成**。最终审计状态仍为 `not_complete`，不得调用 complete。
- 口径现状（供阈值冻结决策）：206 帧弱标签 OCR 0.966019 / 快路径 0.791262；
  人工复核 OCR 1.000000 / 快路径 0.791262（复核真值与错例逐条可核）。
- 已知限制：人工复核只逐帧复核了 7 帧分歧；206 帧与模板同属一个采集会话（不是跨会话泛化证据）；
  域外真实帧只有 2 帧，拒识率 ≥ 99% 仍不能由现有证据支撑；
  背景不可读且有确认框的状态现在会停下来问人（更保守，不再自动点「取消」）；
  账本 objective_001~004 的 34 条历史 gap 仍未清零；真机未验证。
- 安全：只读，0 次真实键鼠输入，未连游戏；改动方向是**弱证据更保守**，
  未放宽任何授权门禁，未改评测集标签。GitHub 已按用户授权推送（56 个提交，退出码 0）。
- 用户决定（2026-12-11）：①阈值口径**暂不冻结**，等跨会话真实素材（F）补齐再定
  （提案 status 已改为 deferred_by_user_awaiting_cross_session_corpus）；
  ②GitHub 推送**已授权并完成**（97b4eee..4df13e2，56 个提交）。
  仍待用户配合：③F 跨会话真实素材采集（开着游戏采 mail / daily_training / daily_reward
  真实锚点与按钮级真值）；④E 授权执行端到端（任务/窗口/时段/输入范围/停止条件）。
- 下一轮最小动作：**G36** objective_001~004 历史 gap 清零（按 round34 同法物化不可变快照、哈希不变）；
  或 **G38b** 把错窗采集帧从评测集里剔除（需保留本轮复核记录）；或等用户回 F/E。
- 恢复方式：`/goal resume`；恢复后先读 `data/reports/round35/round35_state.json` 与本报告，
  再执行下一轮动作，不得重新搭建已通过管线或宣称总目标完成。
