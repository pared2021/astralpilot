# objective_023_daily_training_fusion_veto — 修复 daily_training 真实帧融合 veto

【本轮任务】
唯一要验证的功能：真实 daily_training 帧能否从 `guide_page` 正确映射到 `daily_training`。
假设：specific label 的 OCR 语义组已存在，但真实页面被错误 veto；消除该 veto 后融合 known-match 应从 70.6% 升至 ≥80%。

【步骤1：编码实现】
- 技术选型：数据驱动 ScreenGraph YAML，最小修改，不新增依赖。
- 最小基线：保留预写 `test_daily_training_semantic_fusion.py` 的正/负对照；只修 `assets/screens/screens.yaml` 的 daily_training 节点。
- 根因：`exclude_keywords` 含合法任务文本「派遣委托」；`ocr_exclude_groups` 含真实页面标题「星际和平指南」，导致 semantic 证据评分前被 hard veto。
- 修改：移除这两项错误 veto；保留 `每日实训+活跃度/领取奖励/前往` 三组 OCR 语义；新增真实标题+派遣任务回归测试。
- 依赖：不新增依赖；安装与入口验证命令为 `pip install -e .`。
- 完整配置产物：`data/reports/objective_rounds/objective_023_daily_training_fusion_veto/snapshot_final/assets/screens/screens.yaml`（SHA-256 见 `snapshot_manifest.json`）；Python 入口未改，完整调用如下。
```python
from pathlib import Path

import numpy as np

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.types import Frame, OcrHit, Perception, Rect


def main() -> str:
    graph = ScreenGraph.from_yaml([Path("assets/screens/screens.yaml")])
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[
            OcrHit("星际和平指南", Rect(20, 20, 200, 40), 0.99),
            OcrHit("每日实训", Rect(20, 80, 200, 40), 0.98),
            OcrHit("活跃度", Rect(20, 140, 200, 40), 0.97),
        ],
    )
    estimate = StateEstimator(graph, FusionConfig(unknown_threshold=0.45)).estimate(perception)
    assert estimate.screen_id == "daily_training" and estimate.known is True
    return estimate.screen_id


if __name__ == "__main__":
    print(main())
```
- 自动化测试与冻结真实帧评测命令：
```
pip install -e .
python -m pytest tests/test_guide_page_capture.py tests/test_daily_training_semantic_fusion.py -q
python scripts/evaluate_real_samples.py --manifest "D:/xiix/data/real_frames/map_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/world_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/main_menu_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/mail_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/daily_training_live_20261130/manifest.json" --manifest "D:/xiix/data/real_frames/daily_reward_live_20261130/manifest.json" --out "D:/xiix/data/reports/objective_real_evaluation/evaluation_5of8_after_contract_refresh.json" --min-known-rate 0.8
```
- 预期：入口打印 `daily_training`；真实 daily_training 3/3 映射正确，融合 known-match ≥80%，负对照不误报。
- 外部成功判据：真实 17 帧融合 known_match≥0.8，daily_training 3/3 映射正确，负对照不误报。
- 外部失败判据：仍映射 guide_page、known_match<0.8、或负对照回归。

【步骤2：运行验证】
- 过程：冻结 17 真实帧→基线评测→定位 breakdown veto→修 YAML→聚焦测试→同冻结集复评。
- 实测：聚焦测试 53 passed；新增回归测试通过；复评 0 errors，fusion screen_match/known_match **15/17=88.235%**，gate 0.8 **passed**（exit 0）；daily_training 3/3→daily_training。
- 对照：基线 fusion 12/17=70.588%，gate failed；NN 两组均 6/17=35.294%（模型缺口未被本轮改变）。
- 原始日志：基线 `evaluation_5of8.json`、修复后 `evaluation_5of8_after_dt_veto_fix.json/.log`、契约刷新复评 `evaluation_5of8_after_contract_refresh.json/.log` 均保留；聚焦日志 `focused_contract_fix.log`，入口日志 `semantic_entry_contract_fix.log`，Ruff 日志 `ruff_contract_fix.log`。
- 实测刷新：聚焦正负对照 27 passed；文档化入口退出码 0 并打印 `daily_training`；Ruff exit 0；17 帧复评 0 errors、fusion 15/17=88.235%、daily_training 3/3、mean_wall_ms=2134.96；NN 仍 6/17=35.294%，未被本轮改变。
- SHA-256：刷新评测 JSON `b343bd86bd3ba4a0e36b1e3a1f13c9556e8226cc1916f22d1291e59d1aa8886a`，评测日志 `46e78b958d3712bb31a5fd6bae78a31142297f80f5bd48b1d4ea4796a3be5209`，聚焦日志 `18395083f2cb1e70edeb9bfc9b39da059cb217359d0fe9eaea01cc89e8d751d4`，入口日志 `01b0859acf4e1357c0085a4329e5d851b783d9e6ee46a374e4eee9efa9ac3df7`；YAML/测试快照哈希见轮次 manifest。
- 独立验证：预写负对照（partial/low-score/substring/phone-menu/task-text）+ 冻结真实帧复评 + 直接查看三张原始帧（均显示“星际和平指南／每日实训”、活跃度、任务卡和“前往”）；不依赖实现者自述。最终全量回归由 `scripts/audit_objective_completion.py --run-tests` 执行，原始结果写入 `data/reports/objective_completion_audit/pytest.log`。

【步骤3：结果自评】
- 功能跑通：真实 daily_training 映射修正，融合门禁通过。
- 稳定性：聚焦 53 测试通过，负对照保留。
- 可复用性：错误 veto 定位方法可复用于其他语义节点。
- 错误闭环：baseline 失败→breakdown 定位 hard veto→最小 YAML 修复→冻结集复验。
- 评分：9/10。
- 证据支持：融合 88.2% 与 daily_training 3/3 有冻结真实帧/日志支持；不支持 NN 35.3% 已改善或 8/8 已完成。

【步骤4：修正迭代】
- 未通过判据：首轮仅加 semantic groups 后仍 guide_page（70.6%）。
- 根因：hard veto 在语义评分前触发（派遣委托/星际和平指南）。
- 修改位置：assets/screens/screens.yaml daily_training exclude_keywords/ocr_exclude_groups；tests/test_daily_training_semantic_fusion.py 新增回归。
- 二次验证：同冻结集 15/17、gate passed；首轮全量审计出现 1 个旧契约回归（`test_guide_page_wins_when_all_training_terms_are_present` 仍期望 guide_page）。根因是该测试把真实 daily_training 全态（标题+每日实训+活跃度）旧标为 guide_page；已更新为 daily_training，并保留 guide_page 部分态/负对照。聚焦 27 测试通过；旧失败日志保存为 `data/reports/objective_completion_audit/pytest_pre_contract_refresh.log`，最终全量回归结果以刷新后的 completion audit 为准。

【本轮最终结果】
- 本轮功能通过：是（daily_training 融合 veto 修复）。
- 总目标：not_complete（覆盖 5/8；NN 真实评测仍 35.3%；login/sign_in 缺第二独立组；真实闭环缺失）。
- 下一步：独立组 train/holdout 微调 NN map/mail/daily_training/daily_reward；外部材料解锁 login/sign_in/daily_training 第二组。
- 恢复：/goal resume，首动作＝更新后的 handoff next_minimal_action。