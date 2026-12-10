"""任务链 dry-run：在**合成环境**里跑一遍任务链，并给出后置条件判定。

诚实口径（必须写在界面与审计里）：
- 这是**模拟环境**（合成画面 + mock 控制器），验证的是**任务链逻辑与判定口径**，
  不是真实游戏里的任务完成；
- 界面与审计一律标注 `environment=synthetic`、`real_input=false`；
- 后置条件按目标提示词 §1 的口径逐条列出：达成/未达成 + 具体数值，
  未达成项要能逐条点名（宝箱还要给出"清单总数 vs 本次开启"的差额）。

只读：不连游戏、不发送任何键鼠输入。
"""

from __future__ import annotations

import time
from typing import Any, Callable

#: 四个任务入口对应的合成环境剧本
TASK_SCENARIO: dict[str, str] = {
    "daily": "daily",
    "main_story": "main_story",
    "chest": "chest",
    "farming": "farming",
}

TASK_CN_NAME: dict[str, str] = {
    "daily": "每日任务",
    "main_story": "主线推进",
    "chest": "宝箱开启",
    "farming": "锄大地",
}


def _make_task(task_id: str, options: dict[str, Any], stack: dict[str, Any]) -> Any:
    """按 task_id 构造任务实例（统一签名：options / store / navigator）。"""
    from astralpilot.tasks.chest import ChestTask
    from astralpilot.tasks.daily import DailyTask
    from astralpilot.tasks.farming import FarmingTask
    from astralpilot.tasks.mainstory import MainStoryTask

    factories = {
        "daily": DailyTask,
        "main_story": MainStoryTask,
        "chest": ChestTask,
        "farming": FarmingTask,
    }
    factory = factories[task_id]
    return factory(options=options, store=stack.get("store"), navigator=stack.get("navigator"))


def _task_options(task_id: str) -> dict[str, Any]:
    """任务级配置（config.tasks.<id>）；没有就用默认值。"""
    try:
        from astralpilot.core.config import Config

        section = Config.load().section(f"tasks.{task_id}")
        return dict(section) if isinstance(section, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _conditions(task_id: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """后置条件（目标提示词 §1）：逐条给出取值与是否达成。"""
    def flag(key: str) -> Callable[[dict[str, Any]], bool]:
        return lambda d: bool(d.get(key))

    if task_id == "daily":
        specs = [
            ("signed_in", "签到完成", flag("signed_in")),
            ("mail_claimed", "邮件奖励已领取", flag("mail_claimed")),
            ("assign_claimed", "派遣奖励已领取", flag("assign_claimed")),
            ("assign_dispatched", "已重新派遣", flag("assign_dispatched")),
            ("daily_reward_claimed", "每日实训奖励已领取", flag("daily_reward_claimed")),
        ]
    elif task_id == "main_story":
        specs = [
            ("dialog_steps", "发生了连续对话（步数 ≥ 1）",
             lambda d: int(d.get("dialog_steps") or 0) >= 1),
            ("battles", "完成了一次结算（战斗数 ≥ 1）",
             lambda d: int(d.get("battles") or 0) >= 1),
        ]
    elif task_id == "chest":
        specs = [
            ("chests_opened", "开启数与清单一致",
             lambda d: int(d.get("chests_total") or 0) > 0
             and int(d.get("chests_opened") or 0) == int(d.get("chests_total") or 0)),
        ]
    else:  # farming
        target_kills = int(data.get("target_kills") or 0)
        target_harvests = int(data.get("target_harvests") or 0)
        specs = [
            ("kills", f"敌点清完（击杀 {int(data.get('kills') or 0)}"
                      + (f"/目标 {target_kills}" if target_kills else "") + "）",
             lambda d: (int(d.get("kills") or 0) >= target_kills) if target_kills
             else int(d.get("kills") or 0) > 0),
            ("harvests", f"采集达成（采集 {int(data.get('harvests') or 0)}"
                         + (f"/目标 {target_harvests}" if target_harvests else "") + "）",
             lambda d: (int(d.get("harvests") or 0) >= target_harvests) if target_harvests
             else int(d.get("harvests") or 0) > 0),
        ]
    out: list[dict[str, Any]] = []
    for key, name, getter in specs:
        try:
            passed = bool(getter(data))
        except Exception:  # noqa: BLE001
            passed = False
        out.append({"key": key, "name": name, "value": data.get(key), "passed": passed})
    return out


def _unmet_items(task_id: str, data: dict[str, Any]) -> list[str]:
    """未达成项要能逐条点名（宝箱给差额）。"""
    unmet: list[str] = []
    if task_id == "chest":
        opened = int(data.get("chests_opened") or 0)
        total = int(data.get("chests_total") or 0)
        if total and opened < total:
            unmet.append(f"未开启 {total - opened} 个（清单 {total}，本次开启 {opened}）")
        elif not total:
            unmet.append("清单里没有宝箱（chests_total=0）")
        return unmet
    return unmet


def run_task_dryrun(
    task_id: str,
    *,
    max_steps: int = 150,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """在合成环境里跑一遍任务链，返回后置条件判定结果。"""
    if task_id not in TASK_SCENARIO:
        raise ValueError(f"未知任务：{task_id}")
    from mockgame.env import MockHSREnv

    from astralpilot.core.types import TaskStatus
    from astralpilot.runtime.bootstrap import build_stack

    scenario = TASK_SCENARIO[task_id]
    env = MockHSREnv(seed=0, scenario=scenario)
    env.reset()
    stack = build_stack(env=env)
    engine = stack["engine"]
    task_options = dict(_task_options(task_id))
    task_options.update(options or {})
    task = _make_task(task_id, task_options, stack)

    started = time.perf_counter()
    progress = engine.run_task(task, max_steps=max_steps)
    elapsed_ms = (time.perf_counter() - started) * 1000

    metrics = dict(progress.metrics or {})
    snapshot = dict(metrics.get("progress_snapshot") or {})
    data: dict[str, Any] = {**metrics, **snapshot}
    data.setdefault("target_kills", task_options.get("target_kills", 0))
    data.setdefault("target_harvests", task_options.get("target_harvests", 0))

    conditions = _conditions(task_id, data)
    status_ok = progress.status is TaskStatus.SUCCESS
    verdict_ok = status_ok and all(item["passed"] for item in conditions)
    unmet = [item["name"] for item in conditions if not item["passed"]]
    unmet += _unmet_items(task_id, data)
    # 安全侧可观测：同名控件歧义而拒绝点击的次数（硬线相关；每任务计数，来自引擎 metrics）
    refusal_count = int(metrics.get("ambiguity_refusals") or 0)
    refusal_reason = str(metrics.get("ambiguity_last_reason") or "")
    refusal_event = dict(metrics.get("ambiguity_last_event") or {})
    refusal_events = list(metrics.get("ambiguity_events") or [])
    refusal_summary = dict(metrics.get("ambiguity_summary") or {})

    return {
        "task_id": task_id,
        "ambiguity_refusals": refusal_count,
        "ambiguity_last_reason": refusal_reason,
        "ambiguity_last_event": refusal_event,
        "ambiguity_events": refusal_events,
        "ambiguity_summary": refusal_summary,
        "task_name": TASK_CN_NAME.get(task_id, task_id),
        "environment": "synthetic",
        "environment_note": "合成环境（合成画面 + mock 控制器）；验证任务链逻辑与判定口径，不是真实游戏结果",
        "real_input": False,
        "status": str(getattr(progress.status, "value", progress.status)),
        "message": str(progress.message or ""),
        "steps_done": int(getattr(progress, "steps_done", 0) or 0),
        "steps_total": int(getattr(progress, "steps_total", 0) or 0),
        "elapsed_ms": round(elapsed_ms, 1),
        "conditions": conditions,
        "unmet": unmet,
        "verdict": "通过" if verdict_ok else "未通过",
        "verdict_ok": verdict_ok,
        "metrics": {key: value for key, value in metrics.items()
                    if isinstance(value, (int, float, str, bool))},
    }
