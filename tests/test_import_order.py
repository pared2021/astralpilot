"""导入顺序回归测试。

实测踩坑：`import astralpilot.tasks.daily` 单独作为第一条导入时直接 ImportError——
tasks.base 实导入 cognition.navigator，触发 cognition/__init__ 导入 planner，
planner 又回头导入尚未初始化完的 tasks.base（循环）。
pytest 与 run_e2e 因为先导入了 bootstrap 而侥幸没暴露，任何新入口（GUI 页面、脚本）都可能踩到。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: 最"脆弱"的顺序：任务层先于认知层/运行时导入
FRAGILE_ORDER = (
    "import astralpilot.tasks.base, astralpilot.tasks.common, astralpilot.tasks.daily, "
    "astralpilot.tasks.chest, astralpilot.tasks.farming, astralpilot.tasks.mainstory, "
    "astralpilot.cognition.planner, astralpilot.cognition.navigator, "
    "astralpilot.runtime.engine, astralpilot.runtime.bootstrap"
)


def test_task_layer_imports_first_without_cycle() -> None:
    r = subprocess.run([sys.executable, "-c", FRAGILE_ORDER], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"任务层优先导入时出现循环导入:\n{r.stderr[-1500:]}"
