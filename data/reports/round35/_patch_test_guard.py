#!/usr/bin/env python3
"""给采集计划测试加守卫：调用后**仓库里的**计划文件必须一字未变。

为什么需要（round35 实测）：GUI 的 on_capture_plan 原来把产物硬编码写进
data/reports/round08，于是跑一次全量回归就改写两个已入库文件（只差 generated_at），
把工作树弄脏 -> 完成审计的 github_sync 检查（要求推送后工作树干净）永远无法满足。
"""
from pathlib import Path

TEST = Path(r"D:\xiix\tests\test_capture_plan.py")
data = TEST.read_bytes()

old = (
    "    # 输出到临时目录：不许把产物写进仓库（否则每次回归都会弄脏工作树）\n"
    "    win.on_capture_plan(out_dir=tmp_path)\n"
).encode("utf-8")
new = (
    "    # 输出到临时目录：不许把产物写进仓库（否则每次回归都会弄脏工作树）\n"
    "    repo_plan = Path(\"data/reports/round08/real_capture_plan.json\")\n"
    "    before = repo_plan.read_bytes() if repo_plan.is_file() else None\n"
    "    win.on_capture_plan(out_dir=tmp_path)\n"
    "    after = repo_plan.read_bytes() if repo_plan.is_file() else None\n"
    "    assert before == after, \"采集计划不得改写仓库里的已入库产物\"\n"
).encode("utf-8")
if data.count(old) != 1:
    raise SystemExit(f"anchor count={data.count(old)}")
data = data.replace(old, new)
TEST.write_bytes(data)
print("guard assertion added")
