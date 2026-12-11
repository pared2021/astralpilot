#!/usr/bin/env python3
"""修测试卫生缺陷：GUI 的采集计划按钮把产物写进仓库目录，导致每次全量回归都弄脏工作树。

根因：tests/test_capture_plan.py 调用 win.on_capture_plan()，而该方法把
out_dir 硬编码为 "data/reports/round08"（仓库内路径）-> 跑一次回归就改写两个**已入库**
文件（只差 generated_at）-> 完成审计的 github_sync 检查要求推送后工作树干净
（除生命周期文件外），于是该要求在结构上无法满足。

改法：
1. on_capture_plan 增加可选 out_dir 参数（默认仍是 data/reports/round08，GUI 按钮行为不变）；
2. 测试改用 tmp_path，并断言产物落在 tmp_path 里（顺带把「输出到哪」变成可断言的行为）。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"D:\xiix")

FIRST = ROOT / "astralpilot/gui/first_screen.py"
TEST = ROOT / "tests/test_capture_plan.py"

old = (
    "    def on_capture_plan(self) -> None:\n"
    '        """算出真实素材缺口并给出采集命令（只读分析，不连游戏、不发输入）。\n'
).encode("utf-8")
new = (
    "    def on_capture_plan(self, out_dir: str | Path | None = None) -> None:\n"
    '        """算出真实素材缺口并给出采集命令（只读分析，不连游戏、不发输入）。\n'
).encode("utf-8")
data = FIRST.read_bytes()
if data.count(old) != 1:
    raise SystemExit(f"first_screen signature count={data.count(old)}")
data = data.replace(old, new)

old = '        out_dir = Path("data/reports/round08")\n'.encode("utf-8")
new = (
    "        # 输出目录可指定：默认仍是仓库内的 round08 目录（GUI 按钮行为不变），\n"
    "        # 但测试必须写到临时目录 —— 否则跑一次全量回归就会改写**已入库**的\n"
    "        # real_capture_plan.json / real_capture_checklist.generated.json\n"
    "        # （只差 generated_at），把工作树弄脏，让同步契约的\u201c推送后工作树干净\u201d\n"
    "        # 在结构上无法满足。\n"
    '        out_dir = Path(out_dir) if out_dir is not None else Path("data/reports/round08")\n'
).encode("utf-8")
if data.count(old) != 1:
    raise SystemExit(f"first_screen out_dir count={data.count(old)}")
data = data.replace(old, new)
FIRST.write_bytes(data)

old = "    win.on_capture_plan()\n".encode("utf-8")
new = (
    "    # 输出到临时目录：不许把产物写进仓库（否则每次回归都会弄脏工作树）\n"
    "    win.on_capture_plan(out_dir=tmp_path)\n"
).encode("utf-8")
data = TEST.read_bytes()
if data.count(old) != 1:
    raise SystemExit(f"test call count={data.count(old)}")
data = data.replace(old, new)

old = '    assert "缺真实素材" in win.lb_state.text()\n'.encode("utf-8")
new = (
    '    assert "缺真实素材" in win.lb_state.text()\n'
    '    assert (tmp_path / "real_capture_plan.json").is_file()\n'
    '    assert (tmp_path / "real_capture_checklist.generated.json").is_file()\n'
).encode("utf-8")
if data.count(old) != 1:
    raise SystemExit(f"test assert count={data.count(old)}")
data = data.replace(old, new)
TEST.write_bytes(data)

for path in (FIRST, TEST):
    raw = path.read_bytes()
    print(path.name, "crlf", raw.count(b"\r\n"), "lf", raw.count(b"\n"))
