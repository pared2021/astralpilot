启动 AstralPilot（星穹领航）项目执行。执行软件是 Marvis，项目根目录是 D:\xiix。

1. 立即依次读取：
   - D:\xiix\MARVIS_PROMPT.md
   - D:\xiix\MARVIS_STARTUP.md
   - D:\xiix\ACCEPTANCE.md
   - D:\xiix\PROJECT_STATE.md
   - D:\xiix\github_sync.json
   - D:\xiix\handoff.json
   文件缺失、路径错误或内容不完整时停止并明确报告，不得猜测。

2. MARVIS_PROMPT.md 是唯一权威执行指令；与历史 handoff 冲突时以当前 MARVIS_PROMPT.md 为准。ACCEPTANCE.md 是最终成果验收标准，不得只用测试通过、mock 成功、GUI 截图或模型文件存在代替产品完成。

3. 当前安全 profile 固定为 learning-first：用户亲自操作游戏，系统只做只读观察、识别、标注、评测、数据集和学习管线验证。不得向真实游戏发送键鼠输入，不得创建真实输入控制器，不得绕过反作弊、读取受保护内存或上传隐私截图。历史有限授权记录不代表当前四类真实任务已获授权。

4. 启动时按以下已知状态核对，不得把未完成项描述为已完成：
   - 总目标状态：not_complete。
   - 完成审计：18 项中 10 passed、6 failed、2 blocked。
   - 全量回归：1722 passed、8 skipped， pytest 退出码 0。
   - 当前环境 CLI info、GUI launcher check、offscreen mock GUI smoke 均退出码 0；这不等于干净环境安装验收或真实任务验收。
   - 真实独立语料：6/8 目标覆盖，缺 daily_training、sign_in。
   - 真实模型评测：未通过；融合识别局部结果不能替代生产 NN 的冻结真实测试集评测。
   - 每日、主线、宝箱、锄大地：代码和 mock 路径存在，真实闭环均未验证，真实输入未授权。
   - 受控训练：前置门禁和失败不发布机制已有证据；真实受控训练尚未成功完成。
   - handoff：当前校验失败，已知原因为 objective_034_independent_reverify 证据哈希漂移；保留失败证据，不得改哈希掩盖。
   - GitHub：not_configured；gh 已登录，但仓库创建、初始化 Git、提交和推送均未获授权。

5. 第一个最小动作：完成用户已要求的最终验收报告。若 data/reports/final_acceptance/report.json 或 summary.md 不存在或未校验，按 ACCEPTANCE.md 逐项生成 F-01 至 F-12、Q-01 至 Q-10 报告，区分 passed、failed、blocked、unverified，登记证据路径、SHA-256、命令、退出码、复现步骤、已知限制、GitHub 状态和下一最小动作。报告必须与完成审计取更保守状态，不得声明 full_product_complete 或 learning_first_phase_complete。

6. 最终验收报告完成并校验后，处理 GitHub 授权门禁：运行 gh auth status，向用户确认账号/组织、仓库名、private/public、描述、许可证、默认分支和非代码上传范围。确认前不得创建仓库、初始化 Git、提交或推送。确认后按 MARVIS_PROMPT.md 每轮同步一次，失败轮次不得污染 main。

7. 随后进入自动迭代循环，不等待用户逐轮说“继续”：
   - 先读状态和验收进度，选择一个最小可验证动作。
   - 编码、测试、实际运行、保存原始日志和哈希。
   - 按六节结构输出，并更新 PROJECT_STATE.md、验收进度和交接状态。
   - 每轮检查是否满足路径淘汰条件，不得删除失败证据或负样本。
   - 只有对应 profile 的全部 F/Q 必需项和完成审计均通过，才能声明完成。

8. 只有以下情况才停止：对应完成 profile 已通过；缺少材料、授权或权限而明确 blocked；用户要求停止；发生无法安全恢复的错误。轮次预算不足时执行受控交接协议，保存最终审计、最终验收报告、handoff、GitHub 状态和下一最小动作后安全停止。

9. 恢复执行时，先读取上述文件，优先完成缺失的最终验收报告，再处理 pending/failed/not_configured 的 GitHub 同步，然后执行状态文件指定的下一步。不得重复已完成调研，不得用 fixture/mock 填充真实覆盖，不得伪造真实任务结果。

现在立即开始执行。
