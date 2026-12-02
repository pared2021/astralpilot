# mail 第二独立组采集与覆盖 4/8 轮

【本轮任务】

本轮假设：mail 恒定布局但不同邮件内容/状态可产生 pHash 独立第二组；导航到 mail 采集不同状态帧（删除确认弹窗可取消，可逆）可解锁 mail。材料为生产模型 66ad47ee、mail 屏、pHash 审计；成功判据是新 mail 帧 known=True 且 pHash dist>5 独立、覆盖提升；失败判据是 pHash 近重复则无新增。独立验证采用 pHash 距离、感知 known、覆盖审计重算。

【步骤1：编码实现】

技术选型：复用 elevated 导航（X 关闭+OCR）+ pHash 独立组审计；elevated_mail_2nd.py 导航 mail→删除确认（可取消）→采集变体。
最小基线：导航 mail→采集不同状态帧→pHash 独立性验证→准入→覆盖重算。

- elevated_mail_2nd.py：X 关闭→phone→mail→删除确认弹窗（escape 取消，可逆）→采集 m2_00/m2_02。
- 准入 m2_00+m2_02（pHash dist 6/8 >5 独立于已有 mail 组）至 data/real_frames/mail_live_20261130。

依赖及安装命令：

```bash
python -m pip install -e .
```

复现命令：

```bash
python scripts/evaluate_new_model_probe.py assets/models/uinet.pt
```

预期：新 mail 帧 known=True/conf 0.892，pHash dist>5；覆盖 4/8。
外部成功判据：mail 第二独立组（dist>5）；覆盖≥4。
外部失败判据：pHash dist≤5（近重复）则无新增。

【步骤2：运行验证】

实测结果：

- m2_00_mail：mail known=True conf 0.892，pHash dist 6（>5 独立于已有 mail 组 14224251379737628445）；m2_02 dist 8 独立；m2_00 vs m2_02 dist 2（同新组）。
- 删除确认点击落 world（m2_01，按钮定位偏移），escape 取消回 mail（可逆，未删除）。
- 准入 m2_00+m2_02 后覆盖：targets_covered 3→4（map+world+main_menu+mail），独立组 12→13，唯一帧 18→20，有效记录 26→28；缺失剩 4（login/daily_training/daily_reward/sign_in）。
- 当前状态测试断言更新 targets_covered=4、mail 不在缺失列表。

输入、输出与 SHA-256：

- mail manifest 与帧 sha256 见 data/real_frames/mail_live_20261130；探针 elevated_mail_2nd.json。

独立验证：pHash 距离>5 独立组；感知 known=True/conf 0.892；覆盖审计从原始 manifest 重算。

【步骤3：结果自评】

评分：**8.0/10**，仅评价 mail 第二独立组采集。

- 功能跑通：8.5/10。mail 第二独立组解锁（dist 6/8），覆盖 4/8。
- 稳定性：7.5/10。删除确认按钮定位偏移（落 world），但 escape 取消可逆。
- 可复用性：8/10。不同内容/状态帧产生 pHash 独立组的方法可复用于 daily_training。
- 错误闭环：8/10。删除确认偏移记录；可逆取消；测试断言更新。

证据支持：mail 经不同内容帧可获第二独立组（dist 6/8）；覆盖 4/8。
证据不支持：剩余 4 目标覆盖、真实模型评测、真实闭环或总目标完成。

【步骤4：修正迭代】

1. **失败现象。** 删除确认按钮点击落 world（定位偏移）。
2. **根因.** OCR 删除按钮定位偏移；但 escape 取消可逆，未删除邮件。
3. **修正.** 采集 m2_00/m2_02 mail 变体（不同内容），pHash dist 6/8 独立；准入。
4. **二次运行.** 覆盖 4/8；测试断言更新。

未淘汰方法；保留可逆操作证据。

【本轮最终结果】

- 本轮功能：**通过**；mail 第二独立组解锁，覆盖 4/8。
- 总目标：**未完成**（not_complete，4/8）；4 目标缺独立覆盖、真实模型评测、真实闭环。
- 下一最小动作：daily_training 不同内容帧第二组；login 调整 holdout；daily_reward 不可逆领取授权；sign_in 待签到事件。
- 恢复方式：/goal resume 后先跑 recovery.verify_command；生产模型 66ad47ee；实时采集须 UAC 提升；导航卡死用 X 关闭。