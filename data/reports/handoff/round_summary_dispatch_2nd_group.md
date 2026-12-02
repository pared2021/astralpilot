# objective_022_dispatch_2nd_group — 委托收取解锁 daily_reward 第二独立组（5/8）

【本轮任务】
唯一要验证的功能：经授权 bounded 领取，用不同奖励来源（委托收取）产生 daily_reward 第二独立 pHash 组，使覆盖 4/8→5/8。
不确定性：不同奖励来源弹窗是否视觉独立（dist>5）。

【步骤1：编码实现】
- 技术选型：复用 UAC 提升 SendInput + _perceive + audit_real_coverage 分组；不新增模块。
- 最小基线：状态感知导航 phone→委托→领取奖励→采结算弹窗→准入 daily_reward manifest 第二帧。
- 依赖：不新增依赖（已有 pyautogui/mss/opencv/pytest）。
- 命令：
```
pip install -e .  # 已安装，不新增依赖
python elevated_dispatch_reward.py  # UAC 提升
python scripts/audit_objective_completion.py --root D:/xiix --out D:/xiix/data/reports/objective_completion_audit/report.json --run-tests
```
- 预期：委托收取弹窗与 100 档位弹窗 pHash dist>5；daily_reward 达 2 独立组；覆盖 5/8。
- 外部成功判据：dist>5；audit_real_coverage targets_independent_covered=5；daily_reward 不在 missing。
- 外部失败判据：dist≤5、或虚报覆盖、或 source_kind 非 window_capture。

【步骤2：运行验证】
- 过程：授权→导航委托→领取奖励（委托奖励已满）→采弹窗→准入第二帧→覆盖审计。
- 实测：is_admin=1；委托弹窗 OCR『获得物品/信用点 30000/旅情见闻/稀薄以太/醒目残翎/思维枝』；100 档位 vs 委托弹窗 pHash dist=30（>5，独立）。
- 原始日志：live_session/elevated_dispatch_reward.json；data/reports/objective_completion_audit/pytest.log。
- SHA-256：dp_04_popup.png 绑定 manifest；perceptual_hash=13866647280286649615（100 档位=9312172064574322323）。
- 独立验证：audit_real_coverage 独立重算 XOR bit_count，covered 4→5、groups 15→16、frames 24→25、missing=[login,daily_training,sign_in]。
- 真实结果：daily_reward 覆盖达成（2 独立组）；daily_training 领取后仍 dist 2（1 组）。

【步骤3：结果自评】
- 功能跑通：不同奖励来源弹窗产生独立组，覆盖 5/8 实测达成。
- 稳定性：状态感知导航 + UAC 提升稳定。
- 可复用性：『不同奖励来源→独立组』方法可复用于其余恒定布局目标。
- 错误闭环：daily_training 领取后仍 dist 2→如实保留 1 组，不虚报。
- 评分：9/10。
- 证据支持：5/8 覆盖、dist 30、委托弹窗帧有日志/哈希/pHash 支持；login/daily_training/sign_in 第二组与 8/8 尚未实证。

【步骤4：修正迭代】
- 未通过判据：覆盖仍 5/8（缺 login/daily_training/sign_in 第二独立组）。
- 根因：daily_training 恒定布局 dist 2-4；login 需登出；sign_in 无活动。
- 修改位置：tests/test_objective_completion_audit.py（断言 4→5、daily_reward 不在 missing）；scripts/handoff.py NEXT_ACTION.why（5/8、16 组、25 帧）。
- 复验：覆盖审计 covered=5；全量回归与 handoff verify 待重跑。

【本轮最终结果】
- 本轮功能通过：是（daily_reward 第二独立组，5/8）。
- 总目标：not_complete（5/8，缺 login/daily_training/sign_in 第二独立组 + 真实评测 + 真实闭环）。
- 下一步：提供 login/daily_training/sign_in 视觉独立第二组真实截图，或授权登出 login/等待签到活动·每日刷新。
- 恢复：/goal resume，首动作＝next_minimal_action。