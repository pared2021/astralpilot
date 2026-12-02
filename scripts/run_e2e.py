"""端到端评测：让机器人真的去"玩"合成星穹铁道，并给出可对比的量化成绩。

评分维度（每轮迭代都用同一套口径，才能判断哪条路径更优）：
1. **正确性**：任务是否达成 + 目标完成度（对齐 mockgame 黄金路径的通关标准）
2. **可复现性**：**同一 seed** 重复跑（`--repeat`），比较步数/结果是否逐一致
3. **泛化**：**不同 seed**（不同世界布局，`--seeds`）下的通过率
4. **代价**：步数、墙钟时间、单步耗时分解（拍/认/想/按）
5. **感知质量**：界面识别准确率（估计 primary vs 环境真值 screen_id）、未知率、三路证据一致率

口径修正：早期 `--repeat` 用 seed+rep，把"跨种子泛化"误报成"可复现性不一致"（seed 0/1 是两张不同的地图）。

运行：
    python scripts/run_e2e.py --task daily
    python scripts/run_e2e.py --task all --nn                         # 启用神经网络
    python scripts/run_e2e.py --task all --repeat 2                   # 同种子可复现性
    python scripts/run_e2e.py --task chest --seeds 0,1,2,3,4 --jobs 5 # 跨种子泛化（并行）
    python scripts/run_e2e.py --task chest --seeds 0-4 --set navigator.frontier_home_weight=0 --tag a0
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.core.config import Config, resolve  # noqa: E402
from astralpilot.runtime.bootstrap import build_stack  # noqa: E402
from astralpilot.tasks import build_task  # noqa: E402

#: 通关标准，与 mockgame/selftest.py 的黄金路径断言一致
GOALS: dict[str, dict[str, Any]] = {
    "daily": {"daily_reward_claimed": True, "signed_in_days": 1, "mails_claimed": 1, "assign_claimed": True},
    "main_story": {"main_story_finished": True},
    "chest": {"chests_opened": 10},
    "farming": {"enemies_killed": 6, "harvests_taken": 8},
}
SCENARIOS = {"daily": "daily", "main_story": "main_story", "chest": "chest", "farming": "farming"}


def evaluate_goals(task_id: str, progress: dict[str, Any]) -> dict[str, Any]:
    goals = GOALS.get(task_id, {})
    detail: dict[str, Any] = {}
    met = 0
    for k, want in goals.items():
        got = progress.get(k)
        if isinstance(want, bool):
            ok = bool(got) == want
        else:
            ok = isinstance(got, (int, float)) and got >= want
        detail[k] = {"want": want, "got": got, "ok": bool(ok)}
        met += int(ok)
    return {"met": met, "total": len(goals), "ratio": round(met / len(goals), 4) if goals else 1.0,
            "detail": detail}


def run_once(task_id: str, seed: int, use_nn: bool, scenario: str, width: int, height: int,
             max_steps: int, perturb: dict[str, Any] | None, db_path: str,
             verbose: bool = False, real: bool = False,
             extra_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    env = None
    if not real:
        from mockgame.env import MockHSREnv

        env = MockHSREnv(seed=seed, width=width, height=height, scenario=scenario)
        env.reset()
        if extra_overrides and "env.minimap_north_up" in extra_overrides:
            env.minimap_north_up = bool(int(extra_overrides["env.minimap_north_up"]))
        if perturb:
            env.set_perturbation(**perturb)

    cfg = Config.load()
    overrides = {
        "capture.backend": "synthetic" if env is not None else "auto",
        "action.backend": "mock" if env is not None else "win32",
        "capture.fps_limit": 0 if env is not None else 15,
        "engine.tick_interval": 0.0 if env is not None else 0.06,
        "engine.max_steps_per_task": max_steps,
        "engine.max_steps_per_subgoal": max_steps,
        "perception.nn.enabled": use_nn,
        "perception.ocr.enabled": True,
        "learning.db_path": db_path,
        "learning.enabled": True,
        "safety.max_runtime_hours": 24.0,
    }
    overrides.update(extra_overrides or {})
    t0 = time.time()
    stack = build_stack(env=env, overrides=overrides)
    engine = stack["engine"]
    build_ms = (time.time() - t0) * 1000

    task = build_task(task_id, stack["cfg"], store=stack["store"], navigator=stack["navigator"])
    t0 = time.time()
    prog = engine.run_task(task, max_steps=max_steps)
    wall = time.time() - t0

    truth_progress = dict(env.progress) if env is not None else {}
    hist = list(engine.history)
    n = len(hist)
    # 合成环境对叠加层给的是**多标签**真值（world 帧上弹交互提示 → labels={world, interact_prompt}），
    # 而引擎上报的是 primary（叠加层优先）。只比 screen_id 会把"判对了叠加层"记成误识，
    # 实测 main_story 因此显示 11.6% 的假低准确率。两个口径都接受才算对。
    correct = sum(1 for h in hist if h.get("truth")
                  and (h["screen_id"] == h["truth"]
                       or h["screen_id"] in (h.get("truth_labels") or ())))
    with_truth = sum(1 for h in hist if h.get("truth"))
    unknown = sum(1 for h in hist if not h["known"])
    goal_eval = evaluate_goals(task_id, truth_progress) if env is not None else {
        "met": 0, "total": 0, "ratio": 1.0, "detail": {}, "note": "真实模式无环境真值，目标达成需人工确认"}

    per = engine.perception.report()
    result = {
        "task": task_id,
        "seed": seed,
        "scenario": scenario if not real else "REAL_GAME",
        "mode": "real" if real else "mock",
        "resolution": f"{width}x{height}",
        "use_nn": use_nn,
        "perturb": perturb or {},
        "status": prog.status.value,
        "message": prog.message,
        "steps": n,
        "wall_seconds": round(wall, 2),
        "ms_per_step": round(wall * 1000 / n, 2) if n else 0.0,
        "build_ms": round(build_ms, 1),
        "oracle_reward": round(sum(h.get("reward", 0.0) for h in hist), 3),
        "goal": goal_eval,
        "success": bool(prog.status.value == "success" and goal_eval["ratio"] >= 1.0) if env is not None
        else prog.status.value == "success",
        "recognition": {
            "steps_with_truth": with_truth,
            "screen_accuracy": round(correct / with_truth, 4) if with_truth else 0.0,
            "unknown_rate": round(unknown / n, 4) if n else 0.0,
            "estimator": {"calls": engine.estimator.stats["calls"],
                          "unknown": engine.estimator.stats["unknown"],
                          "agreed": engine.estimator.stats["agreed"],
                          "agree_rate": round(engine.estimator.stats["agreed"] /
                                              max(1, engine.estimator.stats["calls"]), 4),
                          "avg_ms": round(engine.estimator.avg_ms, 2)},
        },
        "timing": per,
        "planner": engine.planner.report(),
        "reward_components": dict(engine.reward.cumulative),
        "truth_progress": {k: v for k, v in truth_progress.items()
                           if isinstance(v, (int, float, bool)) or (isinstance(v, list) and len(v) < 20)},
        "task_metrics": prog.metrics,
        "screen_distribution": dict(sorted(((s, sum(1 for h in hist if h["screen_id"] == s))
                                            for s in {h["screen_id"] for h in hist}),
                                           key=lambda kv: -kv[1])),
        "misrecognized": _misrecognition_samples(hist),
        "q_table_size": engine.experience.stats()["q_rows"],
    }
    if verbose:
        result["trace"] = [{"i": h["index"], "est": h["screen_id"], "truth": h.get("truth", ""),
                            "act": h["action_key"].split("::")[-1][:34], "r": h["reward"],
                            "src": h["source"]} for h in hist[-60:]]
    return result


def _misrecognition_samples(hist: list[dict[str, Any]], limit: int = 10) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for h in hist:
        t = h.get("truth", "")
        if not t or t == h["screen_id"]:
            continue
        key = (t, h["screen_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"truth": t, "estimated": h["screen_id"], "at_step": str(h["index"]),
                    "confidence": str(h.get("confidence")), "source": h.get("source", "")})
        if len(out) >= limit:
            break
    return out


def print_report(r: dict[str, Any]) -> None:
    g = r["goal"]
    flag = "PASS" if r["success"] else "FAIL"
    print(f"\n[{flag}] {r['task']}  seed={r['seed']} scenario={r['scenario']} "
          f"res={r['resolution']} nn={'on' if r['use_nn'] else 'off'}")
    print(f"   status={r['status']} steps={r['steps']} wall={r['wall_seconds']}s "
          f"({r['ms_per_step']}ms/step) oracle_reward={r['oracle_reward']:+.1f}")
    print(f"   目标达成 {g['met']}/{g['total']} ({g['ratio']*100:.0f}%): "
          + ", ".join(f"{k}={v['got']}(需{v['want']}){'✓' if v['ok'] else '✗'}"
                      for k, v in g["detail"].items()))
    rec = r["recognition"]
    print(f"   识别准确率={rec['screen_accuracy']*100:.1f}% 未知率={rec['unknown_rate']*100:.1f}% "
          f"三路一致率={rec['estimator']['agree_rate']*100:.1f}%")
    t = r["timing"]
    print(f"   耗时: 总{t['avg_total_ms']}ms/帧 (模板{t['avg_template_ms']} OCR{t['avg_ocr_ms']} "
          f"NN{t['avg_nn_ms']}) OCR触发率={t['ocr_rate']*100:.0f}% 决策{r['planner']['avg_ms']}ms")
    if r["misrecognized"]:
        print("   误识样例: " + "; ".join(f"{m['truth']}->{m['estimated']}" for m in r["misrecognized"][:5]))
    print(f"   界面分布: {dict(list(r['screen_distribution'].items())[:8])}")


def _parse_seeds(spec: str, default: int) -> list[int]:
    """'0,1,2' / '0-4' / '' -> 种子列表。"""
    if not spec:
        return [default]
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.extend(range(int(lo), int(hi) + 1))
        elif part:
            out.append(int(part))
    return out


def _parse_sets(items: list[str]) -> dict[str, Any]:
    import yaml

    out: dict[str, Any] = {}
    for it in items or []:
        k, _, v = it.partition("=")
        out[k.strip()] = yaml.safe_load(v) if v else True
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="all", help="daily|main_story|chest|farming|all")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--seeds", default="", help="跨种子泛化，如 0,1,2 或 0-4（覆盖 --seed）")
    ap.add_argument("--nn", action="store_true", help="启用神经网络识别（默认只用模板+OCR，作为对照路径）")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--repeat", type=int, default=1, help="同一 seed 重复次数（>1 时检验可复现性）")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--max-steps", type=int, default=600)
    ap.add_argument("--perturb", default="", help="mockgame scenario 之外的扰动: none|stress")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="配置覆盖（可多次），如 navigator.frontier_home_weight=0.5")
    ap.add_argument("--jobs", type=int, default=1, help="并行进程数（各 run 独立装配、独立经验库）")
    ap.add_argument("--tag", default="", help="报告文件名标签（A/B 实验区分用）")
    ap.add_argument("--db", default="data/e2e_experience.db")
    ap.add_argument("--out", default="data/reports")
    ap.add_argument("--real", action="store_true",
                    help="对真实游戏运行：会发送鼠标键盘输入！请确认已了解 docs/DISCLAIMER.md 的风险")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    if a.real:
        print("!! 真实游戏模式：将向《崩坏：星穹铁道》发送输入。")
        print("!! 米哈游《公平运营声明》明确禁止脚本类第三方工具，存在封号风险（不可逆）。")
        print("!! 人类在场守卫已启用：检测到你操作鼠标键盘会立即让出；游戏不在前台不会发送输入。")
        print("!! 5 秒后开始，Ctrl+C 可取消。")
        time.sleep(5)

    tasks = ["daily", "main_story", "chest", "farming"] if a.task == "all" else [a.task]
    seeds = _parse_seeds(a.seeds, a.seed)
    sets = _parse_sets(a.set)
    perturb: dict[str, Any] | None = None
    scenario_override = ""
    if a.perturb == "stress":
        perturb = {"popup_prob": 0.10, "network_error_prob": 0.03, "fps_overlay": True,
                   "ui_shift_px": 5, "noise_sigma": 3.0}
        scenario_override = "stress"

    print("=" * 92)
    print(f"端到端评测  神经网络={'开' if a.nn else '关'}  分辨率={a.width}x{a.height}  "
          f"扰动={a.perturb or 'none'}  种子={seeds}  同种子重复={a.repeat}  覆盖={sets or '无'}")
    print("=" * 92)

    jobs: list[dict[str, Any]] = []
    for tid in tasks:
        for sd in seeds:
            for rep in range(a.repeat):
                scen = scenario_override or SCENARIOS.get(tid, "sandbox")
                multi = len(seeds) > 1 or a.repeat > 1
                jobs.append(dict(task_id=tid, seed=sd, use_nn=a.nn, scenario=scen,
                                 width=a.width, height=a.height, max_steps=a.max_steps,
                                 perturb=perturb,
                                 db_path=f"{a.db}.{a.tag or 'run'}.{tid}.{sd}.{rep}" if multi else a.db,
                                 verbose=a.verbose, real=a.real, extra_overrides=sets))

    all_results: list[dict[str, Any]] = []
    if a.jobs > 1 and len(jobs) > 1 and not a.real:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=a.jobs) as ex:
            all_results = list(ex.map(_run_job, jobs))
    else:
        for j in jobs:
            result = _run_job(j)
            all_results.append(result)
            if a.real and result["status"] == "paused":
                print("真实任务已中止，取消剩余任务。")
                break

    for r in all_results:
        if a.no_ocr:
            r["timing"]["ocr_disabled"] = True
        print_report(r)
        if a.verbose and r.get("trace"):
            print("   末尾轨迹:")
            for t in r["trace"][-24:]:
                mark = " " if t["truth"] == t["est"] else "!"
                print(f"     {mark} #{t['i']:<4} est={t['est']:<18} truth={t['truth']:<18} "
                      f"act={t['act']:<34} r={t['r']:+.2f} [{t['src']}]")

    # 汇总
    print("\n" + "=" * 92)
    passed = [r for r in all_results if r["success"]]
    print(f"汇总：{len(passed)}/{len(all_results)} 通过")
    for tid in tasks:
        rs = [r for r in all_results if r["task"] == tid]
        if not rs:
            continue
        ok = sum(1 for r in rs if r["success"])
        avg_steps = sum(r["steps"] for r in rs) / len(rs)
        avg_acc = sum(r["recognition"]["screen_accuracy"] for r in rs) / len(rs)
        avg_ms = sum(r["ms_per_step"] for r in rs) / len(rs)
        goal_ratio = sum(r["goal"]["ratio"] for r in rs) / len(rs)
        print(f"  {tid:<12} 通过 {ok}/{len(rs)}  目标达成 {goal_ratio*100:5.1f}%  "
              f"平均步数 {avg_steps:6.1f}  识别准确率 {avg_acc*100:5.1f}%  {avg_ms:6.1f}ms/步")
        if a.repeat > 1:
            # 可复现性：同一 seed 的多次运行必须逐一致
            bad = [sd for sd in seeds
                   if len({(r["status"], r["goal"]["met"], r["steps"])
                           for r in rs if r["seed"] == sd}) > 1]
            print(f"               可复现性(同种子×{a.repeat}): "
                  f"{'一致' if not bad else '不一致 seeds=' + str(bad)}")
        if len(seeds) > 1:
            per_seed = {sd: all(r["success"] for r in rs if r["seed"] == sd) for sd in seeds}
            print(f"               泛化(跨种子): {sum(per_seed.values())}/{len(seeds)} 个世界通过 "
                  f"失败={[sd for sd, v in per_seed.items() if not v] or '无'} "
                  f"steps={[r['steps'] for r in rs]}")
        if tid == "chest":
            got = [r["goal"]["detail"].get("chests_opened", {}).get("got") for r in rs]
            print(f"               开箱数={got}")

    out = resolve(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = f"_{a.tag}" if a.tag else ""
    p = out / f"e2e_{'nn' if a.nn else 'baseline'}_{a.task}{tag}_{int(time.time())}.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"args": vars(a), "seeds": seeds, "overrides": sets, "results": all_results},
                  f, ensure_ascii=False, indent=2, default=str)
    print(f"\n报告已写入 {p}")
    return 0 if len(passed) == len(all_results) else 1


def _run_job(kw: dict[str, Any]) -> dict[str, Any]:
    return run_once(**kw)


if __name__ == "__main__":
    raise SystemExit(main())
