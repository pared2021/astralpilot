#!/usr/bin/env python3
"""AGENTS.md：新增「阻塞项必须显式上报」规则（用户 2026-12-11 的反馈）。

背景：连续 35 轮把需要用户配合的阻塞项（F 素材采集 / 授权执行 / 推送 / 口径决策）
只写进状态文件与轮次候选，对话里只回三行 -> 用户看不到自己在等什么。
"""
from pathlib import Path

ROOT = Path(r"D:\xiix")
TARGET = ROOT / "AGENTS.md"

OLD = ("8. 六节报告全文、日志与哈希落盘到 @@data/reports/roundNN/@@；对话只回三行。\n").replace("@@", chr(96))
NEW = (
    "8. 六节报告全文、日志与哈希落盘到 @@data/reports/roundNN/@@；对话只回三行。\n"
    "   **但阻塞项必须显式上报**：凡是需要用户配合才能推进的事项（真实素材采集 / 当轮授权 / "
    "GitHub 推送 / 口径与决策确认），每轮回复都要**点名列出**：卡住的是什么、解锁后能推进什么、"
    "需要用户做什么动作。不得只写进状态文件与「下一轮候选」——\n"
    "   用户看不到自己被等在哪，就等于这些轮次白跑（2026-12-11 用户反馈："
    "「不能做或者需要配合的你一个没说」）。\n"
).replace("@@", chr(96))

data = TARGET.read_text(encoding="utf-8")
if data.count(OLD) != 1:
    raise SystemExit(f"anchor count={data.count(OLD)}")
data = data.replace(OLD, NEW)
TARGET.write_text(data, encoding="utf-8")
after = TARGET.read_bytes()
print("AGENTS.md updated; crlf", after.count(b"\r\n"), "lf", after.count(b"\n"))
