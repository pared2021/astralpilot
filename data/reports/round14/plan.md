# round14 方案：收口独立复核发现的 4 类问题（clean-clone 可复现性 + 过期佐证 + 空跑探针 + 数字口径）

## 1. 触发

round13 的独立 verifier 子代理给出 **VERDICT: PARTIAL**：G8 的核心结论（真实标题屏判成 login、
真实非登录帧不误判、产品配置 p50 19.81ms、合成任务链 4/4）被独立复现并成立，但发现：

| # | 严重度 | 发现 |
|---|---|---|
| 1 | 高 | 新增 `tests/test_real_login_anchor.py` **没有 skip 守卫** → clean clone（`assets/templates/real/`、`data/real_frames/` 被 .gitignore 排除）上必然 4 条失败；"全量回归 0 失败"在干净环境不成立 |
| 2 | 中 | "识别到标题屏 → 按 Enter 进游戏"**只在 mock 成立**：login 4 条出边全指向 mock 模板/文字「开始游戏」，真实标题屏是「点击进入」；规划器发出的 `key(enter)` intent 为空会被授权门判 `untagged_action` 拒绝 |
| 3 | 中 | 佐证存档 `screens_regenerated.yaml` **已过期**（生成于 3b 步加入之前），不能证明"login 节点与生成器输出一致" |
| 4 | 中 | `_probe_crops.py` 的错窗负对照 **glob 写错空跑**（`*/*.png` 匹配 0）→ `wrong_max` 全 null |
| 5 | 低 | 对外负对照分值偏乐观：0.358 出自 ROI(pad60) 口径；全帧最大 0.5488、live_session 0.6449 |
| 6 | 低 | `freeze_proposal_v2.json` 的 min_score 0.9997 与自有探针数据（0.9996 / 0.9939）不符 |
| 7 | 低 | 真实游戏内 esc_menu/设置类界面的"更新/设置/退出"图标误命中 **无真实样本可测**（真实帧只有 7 类） |
| 8 | 提示 | 既有漂移：`daily_training` / `mail` / `phone_menu` 3 个节点生成器复现不了（HEAD 即存在，非本轮引入） |

## 2. 本轮唯一功能

让 round13 的结论**在干净克隆里也站得住**：补 skip 守卫 + 修过期佐证 + 修空跑探针 + 统一对外数字口径。

## 3. 本轮不做

- 不改识别能力（不新增模板、不改融合口径）；
- 不动 map 的真实必需锚点阈值（实测 `real/map/title_real` 在真实 map 帧只有 0.8286 < 0.9，map 实际靠 OCR 语义组识别——只记录，不改）；
- 不连游戏、不发真实输入、不推 GitHub。

## 4. 改动清单

| 文件 | 改动 |
|---|---|
| `tests/test_real_login_anchor.py` | 加 skip 守卫（真实素材缺失即跳过）；错窗负对照拆成独立用例并要求真的找到帧 |
| `data/reports/round13/_probe_crops.py` | 修 glob（`*/*/frame.png`）并重跑，补错窗负对照分值 |
| `data/reports/round13/screens_regenerated.yaml` | 用含 3b 步的生成器重新生成（作废旧档） |
| `data/reports/round14/report.md` + `round14_state.json` | 六节报告与状态 |
| `data/reports/round13/{report.md,round13_state.json,freeze_proposal_v2.json}` | 修正数字口径并补 verifier 的三条限定 |

## 5. 验收清单

1. **clean clone 复现**：`git clone D:\xiix <临时目录>` → 跑全量 → 退出码 0（新增测试为 skip，不是 fail）；
2. 工作树全量回归退出码 0；
3. 新截图/新证据：错窗负对照有真实分值（非 null）；生成器产物与入库 login/map 节点逐字段一致；
4. 报告与状态里写明 verifier 的三条限定（尤其"Enter 进游戏仅 mock 成立"）。

## 6. 判据来源

- 独立复核：verifier 子代理报告（VERDICT: PARTIAL，9 条发现）；
- clean clone 对照：round12 克隆基线 21 条失败（本轮新增 4 条 → 修复后应回到 21 条且不含新测试）；
- 既有 skip 守卫范式：`tests/test_frozen_real_test_set.py`（素材缺失即 `pytest.skip`）。