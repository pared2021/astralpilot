"""round14：清掉误追加的脚本残片，只保留干净的复核修正块。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TARGET = ROOT / "data" / "reports" / "round13" / "report.md"
MARKER = "\nimport json\nfrom pathlib import Path\n"

NOTE = """

---

## 【round14 独立复核修正（2026-12-10）】

独立 verifier 子代理对 round13 给出 **VERDICT: PARTIAL**：核心结论（真实标题屏判成 login、真实非登录帧 0 误判、
产品配置 p50 19.81ms、合成任务链 4/4）被独立复现并成立，但发现 9 条问题。修正如下：

1. **负对照分值口径**（原报告只给 ROI(pad60) 的 0.358，偏乐观）：三档口径——
   ROI(pad60) 0.311 / 0.358；**全帧（最保守）0.5488**；真实游戏内会话帧 0.6449；阈值 0.9 之下余量 **0.2551**。
   错窗桌面帧的分数此前**空跑**（探针 glob 写错，匹配 0 个文件），round14 修好后重跑：0.161 / 0.2463。
2. **held-out 最小分**：`freeze_proposal_v2.json` 原写 0.9997，实际自有探针为 icon_update 0.9996 / icon_logout 0.9939，
   已改为 **0.9939**。
3. **补三条必须写明的限定**：
   - login 11/11 是同会话近重复的功能证据，不是泛化证据；
   - **『识别到标题屏 → 按 Enter 进游戏』只在 mock 成立**（login 出边全指向 mock 模板/文字「开始游戏』，
     真实标题屏是『点击进入』；规划器的 key(enter) intent 为空会被授权门判 untagged_action 拒绝；
     历史实测 Enter 与点击在登录界面都被反作弊拦下，需用户手点）；
   - **『全量回归 0 失败』只在工作树成立**（真实素材按 .gitignore 不入库；round13 曾引入 4 条 clean-clone 失败，
     round14 已补 skip 守卫）。
4. **佐证存档过期**：`screens_regenerated.yaml` 原是 3b 步加入前生成的，round14 已用现版生成器重新生成。
5. **既有漂移（非本轮引入）**：`daily_training` / `mail` / `phone_menu` 三个节点生成器复现不了（HEAD 即存在），
   本轮仍只做 login/map 的最小增量。

---
"""


def main() -> int:
    text = TARGET.read_text(encoding="utf-8")
    if MARKER in text:
        text = text.split(MARKER)[0].rstrip() + "\n"
        text += NOTE
        TARGET.write_text(text, encoding="utf-8")
        print("cleaned+appended")
    else:
        print("no garbage marker found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())