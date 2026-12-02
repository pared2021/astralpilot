# objective_021_daily_reward_capture — 授权 bounded 领取采 daily_reward 与真实帧准入

【本轮任务】
唯一要验证的功能：经用户授权 bounded 领取，采集 daily_reward 结算弹窗真实帧，并把 daily_training/daily_reward 真实帧准入语料。
不确定性：daily_reward 是否可达、领取弹窗是否被模型识别、恒定布局能否产生独立组。

【步骤1：编码实现】
- 技术选型：复用 scripts/capture_real_target._perceive + UAC 提升 SendInput（pyautogui）+ audit_real_coverage 准入；不新增模块。
- 最小基线：状态感知导航 phone→指南→每日实训→点击 100 活跃度礼盒→采集结算弹窗→准入 manifest。
- 依赖：不新增依赖（已有 pyautogui/mss/opencv/pytest）。
- 命令：
```
pip install -e .  # 已安装，不新增依赖
python elevated_daily_reward.py  # UAC 提升运行
python scripts/audit_objective_completion.py --root D:/xiix --out D:/xiix/data/reports/objective_completion_audit/report.json --run-tests
```
- 预期：领取 100 档位成功，弹窗『获得物品』被采集；daily_training/daily_reward 各准入 1 独立组。
- 外部成功判据：claimed_tiers 含 100；准入后 real_unique_frames 增加、real_independent_groups 增加；覆盖审计仍如实报告 4/8（缺第二组）。
- 外部失败判据：领取未触发弹窗、或准入帧 source_kind 非 window_capture、或虚报覆盖达标。

【步骤2：运行验证】
- 过程：授权→UAC 提升导航→领取 100 档位→采集弹窗→准入 daily_training(3 帧)/daily_reward(1 帧)→覆盖审计。
- 实测：is_admin=1，claimed_tiers=['100']；弹窗 screen=chest_reward（误判，known=False conf 0.553），OCR『获得物品/星琼/信用点/点击空白处关闭』；daily_training 3 帧 pHash dist 2-4（1 组）。
- 原始日志：live_session/elevated_daily_reward.json；data/reports/objective_completion_audit/pytest.log。
- SHA-256：dr_popup_100.png=34bfcad55df1fcf4…；准入 manifest 绑定逐帧 sha256 与 perceptual_hash。
- 独立验证：audit_real_coverage 独立重算 XOR bit_count≤5 分组，准入后 valid_real_records 28→32、unique_frames 20→24、independent_groups 13→15、covered 仍 4/8。
- 真实结果：daily_reward 可达（需授权领取），恒定布局仅 1 组；第二组需不同档位/内容再次领取。

【步骤3：结果自评】
- 功能跑通：授权领取采集成功，真实帧准入，覆盖审计如实 4/8。
- 稳定性：状态感知导航复用，UAC 提升输入稳定（is_admin=1）。
- 可复用性：daily_reward 采集脚本与准入 manifest 可供恢复会话复用。
- 错误闭环：发现 daily_reward 误判 chest_reward、恒定布局 1 组→如实记录瓶颈，不虚报覆盖。
- 评分：8/10。
- 证据支持：daily_reward 可达与 1 组有领取日志/弹窗帧/pHash 支持；第二独立组与 8/8 尚未实证。

【步骤4：修正迭代】
- 未通过判据：覆盖仍 4/8（daily_training/daily_reward 各仅 1 组，缺第二独立组）。
- 根因：恒定布局 pHash dist≤4＜阈值 5；第二组需不同内容（不同档位领取/每日刷新）。
- 修改位置：scripts/handoff.py NEXT_ACTION.why（同步 15 组/24 帧与 daily_training/daily_reward 可达实测）。
- 复验：覆盖审计 independent_groups=15、covered=4/8；handoff verify 待重跑。

【本轮最终结果】
- 本轮功能通过：是（授权采集 + 真实帧准入）。
- 总目标：not_complete（4/8，缺 login/daily_training/daily_reward/sign_in 第二独立组 + 真实评测 + 真实闭环）。
- 下一步：用户提供剩余目标视觉独立第二组真实截图，或授权再次领取不同档位 daily_reward/登出 login/等待签到活动。
- 恢复：/goal resume，首动作＝next_minimal_action。