#!/usr/bin/env python3
"""把推送结果、隐私核查结论与用户决定写进 round35 的报告与状态文件。

Markdown 反引号用 @@ 占位，运行时换成真正的反引号。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"D:\xiix")
ROUND = ROOT / "data/reports/round35"

PUSH_BLOCK = """
- **GitHub 同步（已获用户授权并完成）**：推送 @@97b4eee..4df13e2 main -> main@@，**56 个提交**，
  退出码 0；推送后 @@git rev-parse HEAD@@ 与 @@refs/remotes/origin/main@@ 均为 @@4df13e2@@。
  第一次尝试失败：全局 git 配置把 github.com 指向 @@http://127.0.0.1:7897@@，该端口当时未监听
  （@@Failed to connect ... over proxy 127.0.0.1@@）；绕过代理直连被重置
  （@@Recv failure: Connection was reset@@）。**没有盲目重试**，而是先定位代理端口状态，
  确认代理恢复后再推，**未改动用户的全局 git 配置**。
  @@github_sync.json@@ 随之迁移到 @@status=synced@@（含 pushed_range、退出码与可核验锚点）。
- **推送内容自查**：无模型权重/数据集/压缩包（@@assets/models@@、@@data/real_frames@@、
  @@assets/templates/real@@ 均按 .gitignore 不入库）；最大入库文件 2.03MB（评测 JSON），
  远低于 10MB 的 Git LFS 门槛；**42 张入库图片经 OCR 全扫，0 处账号 UID**
  （@@data/reports/round35/_probe_image_uid_scan.py@@）。
  **需要如实记下的既有暴露**：账号 UID 字符串（174052567）在**本次推送之前**就已存在于
  origin/main 基线的 @@handoff.json@@ 等文本产物中；本轮新增的同类出现在评测产物的 OCR 明细里
  （评测 JSON、@@corpus_titles.json@@）。因「不得强推/重写共享历史」，未做追溯清理；
  真实帧原图本身**不在仓库里**。
"""

CORRECTION_BLOCK = """
5. **推送第一次失败**：不是代码问题，是本地代理 127.0.0.1:7897 未监听。**没有反复重试**，
   而是先做端口探测与直连对照（直连被重置 -> 确认必须走代理），等代理恢复后一次推成功。
   顺带发现账号 UID 已存在于既有公开历史里，遂补做「入库图片 OCR 全扫」并把结论写进
   @@github_sync.json@@ 的 @@push_privacy_scan@@，而不是当作没看见。
"""

state_path = ROUND / "round35_state.json"
state = json.loads(state_path.read_text(encoding="utf-8"))
state["measured_results"]["github_sync"] = {
    "status": "synced",
    "pushed_range": "97b4eee..4df13e2",
    "commits_pushed": 56,
    "push_exit_code": 0,
    "head_equals_remote_ref": True,
    "first_attempt_failure": (
        "本地代理 127.0.0.1:7897 未监听（Failed to connect over proxy）；"
        "绕过代理直连被重置（Recv failure: Connection was reset）；代理恢复后推送成功"
    ),
    "global_git_config_untouched": True,
    "state_file": "github_sync.json",
}
state["measured_results"]["push_privacy_scan"] = {
    "scanned_images": 42,
    "image_uid_hits": 0,
    "largest_pushed_file_mb": 2.03,
    "lfs_threshold_mb": 10,
    "model_weights_or_datasets_pushed": False,
    "uid_exposure_note": (
        "UID 字符串在本次推送之前已存在于 origin/main 基线（handoff.json 等）；"
        "本轮新增同类出现在评测产物的 OCR 明细里；入库图片 0 处；真实帧原图未入库；"
        "因禁止改写共享历史，未做追溯清理"
    ),
}
state["user_decisions"]["github_push"]["result"] = (
    "已推送：97b4eee..4df13e2，56 个提交，退出码 0；github_sync 迁移到 synced"
)
state["known_limitations"].append(
    "账号 UID 字符串在本次推送之前已存在于 origin/main 基线（handoff.json 等文本产物），"
    "本轮推送又带入同类内容（评测产物的 OCR 明细）；42 张入库图片 OCR 全扫 0 处 UID，"
    "真实帧原图未入库；因禁止强推/重写共享历史，未做追溯清理 —— "
    "**下一轮建议：给评测产物的 OCR 明细加脱敏（UID:<redacted>）**，避免继续扩散"
)
state["known_limitations"].append(
    "推送依赖用户本机代理（127.0.0.1:7897）；代理未运行时直连 github.com 会被重置，"
    "推送不可完成（round35 实测两次失败路径）"
)
state["next_candidates"].insert(0, {
    "id": "G39b",
    "title": "评测产物 OCR 明细脱敏（UID:<redacted>）",
    "note": "阻止账号 UID 继续随评测 JSON 扩散；需同步处理既有产物的哈希链（证据清单会变）",
})
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

report_path = ROUND / "report.md"
text = report_path.read_text(encoding="utf-8")
text = text.replace("@@", chr(96))
anchor = "\n- **全量回归**："
if text.count(anchor) != 1:
    raise SystemExit("report anchor not found")
text = text.replace(anchor, PUSH_BLOCK.replace("@@", chr(96)) + anchor)
anchor2 = "\n未淘汰本轮的方案："
if text.count(anchor2) != 1:
    raise SystemExit("correction anchor not found")
text = text.replace(anchor2, CORRECTION_BLOCK.replace("@@", chr(96)) + anchor2)

old = ("- 安全：只读，0 次真实键鼠输入，未连游戏，未推 GitHub；改动方向是**弱证据更保守**，\n"
       "  未放宽任何授权门禁，未改评测集标签。\n")
new = ("- 安全：只读，0 次真实键鼠输入，未连游戏；改动方向是**弱证据更保守**，\n"
       "  未放宽任何授权门禁，未改评测集标签。GitHub 已按用户授权推送（56 个提交，退出码 0）。\n")
if text.count(old) != 1:
    raise SystemExit("safety anchor not found")
text = text.replace(old, new)

old2 = ("- 待用户决策：①阈值冻结口径（弱标签 0.966019 还是人工复核 1.000000，提案见\n"
        "  @@data/reports/round13/freeze_proposal_v2.json@@）；②GitHub 推送确认（本地待推送提交）；\n"
        "  ③F 跨会话真实素材采集配合；④E 授权执行端到端（任务/窗口/时段/输入范围/停止条件）。\n").replace("@@", chr(96))
new2 = ("- 用户决定（2026-12-11）：①阈值口径**暂不冻结**，等跨会话真实素材（F）补齐再定\n"
        "  （提案 status 已改为 deferred_by_user_awaiting_cross_session_corpus）；\n"
        "  ②GitHub 推送**已授权并完成**（97b4eee..4df13e2，56 个提交）。\n"
        "  仍待用户配合：③F 跨会话真实素材采集（开着游戏采 mail / daily_training / daily_reward\n"
        "  真实锚点与按钮级真值）；④E 授权执行端到端（任务/窗口/时段/输入范围/停止条件）。\n")
if text.count(old2) != 1:
    raise SystemExit("decision anchor not found")
text = text.replace(old2, new2)
report_path.write_text(text, encoding="utf-8")
print("report + state updated")
