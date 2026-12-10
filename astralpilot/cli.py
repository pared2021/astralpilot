"""命令行入口。

    astralpilot run      --task daily --mock            在合成环境跑任务（无需游戏）
    astralpilot run      --task all  --real             在真实游戏跑任务链（会发送输入！）
    astralpilot train    --data data/dataset            训练界面状态神经网络
    astralpilot iterate  --force                        执行一轮自我迭代（伪标签->重训->回归门禁）
    astralpilot dataset  --per-class 90                 从合成环境导出训练数据集
    astralpilot graph                                   重新生成界面图（含素材判别力审计）
    astralpilot selftest                                跑合成环境自检 + 单元/集成测试
    astralpilot diagnose --screen world                 识别层诊断
    astralpilot check-capture                           截图通道序/后台截图校验（需游戏开着）
    astralpilot gui                                     启动图形界面
    astralpilot info                                    打印系统/模型/素材/经验库概况
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def _py(*args: str) -> int:
    return subprocess.call([sys.executable, *args], cwd=str(ROOT))


def cmd_run(a: argparse.Namespace) -> int:
    return _py("scripts/run_e2e.py", "--task", a.task,
               *(["--nn"] if a.nn else []),
               *(["--max-steps", str(a.max_steps)] if a.max_steps else []),
               *(["--seed", str(a.seed)] if a.seed else []),
               *(["--repeat", str(a.repeat)] if a.repeat > 1 else []),
               *(["--perturb", a.perturb] if a.perturb else []),
               *(["--width", str(a.width), "--height", str(a.height)]),
               *(["--verbose"] if a.verbose else []),
               *([] if a.mock else ["--real"]))


def cmd_train(a: argparse.Namespace) -> int:
    data_roots = [a.data]
    if a.jsonl:
        if not a.jsonl_out:
            print(json.dumps({"error": "ValueError", "message": "使用 --jsonl 时必须指定 --jsonl-out"},
                             ensure_ascii=False))
            return 2
        from astralpilot.learning.jsonl_dataset import LabelImportError, import_labels_jsonl

        try:
            imported = import_labels_jsonl(
                a.jsonl,
                a.jsonl_out,
                allow_fixtures=a.allow_jsonl_fixtures,
                check_dataset=True,
            )
        except (LabelImportError, OSError) as exc:
            print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        print(json.dumps({"jsonl_import": imported}, ensure_ascii=False, indent=2), flush=True)
        data_roots.append(imported["out"])
    elif a.jsonl_out:
        print(json.dumps({"error": "ValueError", "message": "--jsonl-out 只能与 --jsonl 一起使用"},
                         ensure_ascii=False))
        return 2
    return _py("-m", "astralpilot.perception.uinet.train",
               "--data", *data_roots, "--epochs", str(a.epochs),
               "--batch-size", str(a.batch_size), "--workers", str(a.workers),
               "--out", a.out, *(["--device", a.device] if a.device else []),
               *(["--require-val-coverage"] if a.require_val_coverage else []))


def cmd_iterate(a: argparse.Namespace) -> int:
    from astralpilot.core.config import Config, resolve
    from astralpilot.learning.selfimprove import SelfImprover
    from astralpilot.memory.experience import ExperienceStore

    cfg = Config.load(resolve(a.config) if a.config else None)
    store = ExperienceStore(resolve(cfg.get("learning.db_path", "data/experience.db")))
    try:
        imp = SelfImprover(store, cfg)
        if getattr(a, "epochs", None) is not None:
            imp.icfg.epochs = a.epochs
        if getattr(a, "batch_size", None) is not None:
            imp.icfg.batch_size = a.batch_size
        if getattr(a, "dry_run", False):
            print(json.dumps(imp.pending_work(), ensure_ascii=False, indent=2))
            return 0
        rep = imp.run_iteration(triggered_by="cli", force=a.force)
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
        return 0 if rep.accepted or "跳过" in rep.reason else 1
    finally:
        store.close()


def cmd_dataset(a: argparse.Namespace) -> int:
    from mockgame.dataset_export import export_dataset

    rep = export_dataset(Path(a.out), per_class=a.per_class, width=a.width, height=a.height,
                         seed=a.seed, with_perturbation=not a.no_perturb)
    print(json.dumps({k: v for k, v in rep.items() if k != "per_screen"}, ensure_ascii=False, indent=2))
    return 0


def cmd_graph(a: argparse.Namespace) -> int:
    return _py("scripts/build_screen_graph.py", *(["--no-audit"] if a.no_audit else []))


def cmd_selftest(_a: argparse.Namespace) -> int:
    rc1 = _py("-m", "mockgame.selftest")
    rc2 = _py("-m", "pytest", "tests", "-q")
    rc3 = _py("scripts/smoke_uinet.py")
    print(f"\nmockgame={rc1} pytest={rc2} uinet={rc3}")
    return rc1 or rc2 or rc3


def cmd_diagnose(a: argparse.Namespace) -> int:
    if a.frames:
        return _py("scripts/diagnose_state.py", "--frames", a.frames,
                   *(["--nn"] if a.nn else []), *(["--no-ocr"] if a.no_ocr else []))
    if a.state:
        return _py("scripts/diagnose_state.py",
                   *(["--nn"] if a.nn else []), *(["--no-ocr"] if a.no_ocr else []),
                   *(["--hint"] if a.hint else []), *(["--perturb"] if a.perturb else []))
    return _py("scripts/diagnose_perception.py",
               *(["--screen", a.screen] if a.screen else []),
               *(["--ocr"] if a.ocr else []))


def cmd_check_capture(a: argparse.Namespace) -> int:
    return _py("scripts/check_capture.py", *(["--selftest"] if a.selftest else []))


def cmd_gui(a: argparse.Namespace) -> int:
    """默认启动第一屏（左侧四入口 / 右侧状态+最近识别截图 / 底部三按钮）。

    --workspace 打开十页签工作台（数据集/模型/训练/日志）。
    """
    if getattr(a, "workspace", False):
        return _py("scripts/run_gui.py")
    from astralpilot.gui.first_screen import run_first_screen

    return run_first_screen()


def cmd_info(_a: argparse.Namespace) -> int:
    import cv2
    import numpy as np

    from astralpilot.core.config import ASSETS_DIR, Config, resolve
    from astralpilot.memory.experience import ExperienceStore
    from astralpilot.perception.assets import AssetStore
    from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

    out: dict = {}
    out["python"] = sys.version.split()[0]
    out["opencv"] = cv2.__version__
    out["numpy"] = np.__version__
    try:
        import torch

        out["torch"] = torch.__version__
        out["cuda"] = torch.cuda.is_available()
        if torch.cuda.is_available():
            out["gpu"] = torch.cuda.get_device_name(0)
    except Exception as e:  # noqa: BLE001
        out["torch"] = f"unavailable: {e}"
    cfg = Config.load()
    store = AssetStore()
    out["assets"] = store.stats()
    nn_cfg = cfg.section("perception.nn")
    nn = UiNetPredictor(InferConfig(
        model_path=str(nn_cfg.get("model_path") or "assets/models/uinet.pt"),
        onnx_path=str(nn_cfg.get("onnx_path") or "assets/models/uinet.onnx"),
        ood_path=str(nn_cfg.get("ood_path") or "assets/models/uinet_ood.npz"),
        device="cpu", backend="torch", prefer_onnx=False))
    out["model"] = nn.info()
    try:
        exp = ExperienceStore(resolve(cfg.get("learning.db_path", "data/experience.db")), read_only=True)
        try:
            out["experience"] = exp.stats()
            out["experience"]["labels"] = exp.label_stats()
        finally:
            exp.close()
    except Exception as exc:  # noqa: BLE001
        out["experience"] = {"error": f"{type(exc).__name__}: {exc}"}
    from astralpilot.capture.window import find_game_window

    game_cfg = cfg.section("game")
    w = find_game_window(
        list(game_cfg.get("window_title_keywords") or []),
        str(game_cfg.get("window_class") or "UnityWndClass"),
    )
    out["game_window"] = None if w is None else {"title": w.title, "class": w.class_name,
                                                "client": w.client_size, "hwnd": w.hwnd}
    out["screens_yaml"] = str(ASSETS_DIR / "screens" / "screens.yaml")
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


def _positive_int(value: str) -> int:
    n = int(value)
    if n <= 0:
        raise argparse.ArgumentTypeError("必须为正整数")
    return n


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="astralpilot", description="星穹领航 - 星穹铁道自动化助手")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="运行任务（默认合成环境）")
    r.add_argument("--task", default="daily")
    mode = r.add_mutually_exclusive_group()
    mode.add_argument("--real", dest="mock", action="store_false", help="对真实游戏运行（会发送输入，请确认风险）")
    mode.add_argument("--mock", dest="mock", action="store_true")
    r.set_defaults(mock=True)
    r.add_argument("--nn", action="store_true")
    r.add_argument("--max-steps", type=int, default=0)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--perturb", default="")
    r.add_argument("--width", type=int, default=1920)
    r.add_argument("--height", type=int, default=1080)
    r.add_argument("--verbose", action="store_true")
    r.set_defaults(fn=cmd_run)

    t = sub.add_parser("train", help="训练神经网络")
    t.add_argument("--data", default="data/dataset", help="基础数据集目录")
    t.add_argument("--jsonl", nargs="+", default=None, help="导入后再训练的 JSONL 标注文件")
    t.add_argument("--jsonl-out", default=None, help="JSONL 导入目录；必须不存在或为空")
    t.add_argument("--allow-jsonl-fixtures", action="store_true", help="允许导入 JSONL 中的 fixture 记录")
    t.add_argument("--epochs", type=int, default=25)
    t.add_argument("--batch-size", type=int, default=32)
    t.add_argument("--workers", type=int, default=4)
    t.add_argument("--out", default="assets/models")
    t.add_argument("--device", default="")
    t.add_argument("--require-val-coverage", action="store_true",
                   help="训练标签在 train/val 中必须同时出现，否则拒绝训练")
    t.set_defaults(fn=cmd_train)

    i = sub.add_parser("iterate", aliases=["incremental-train"], help="合并新标注并重训一轮（非续训/微调）")
    i.add_argument("--force", action="store_true")
    i.add_argument("--config", default=None)
    i.add_argument("--epochs", type=_positive_int, default=None)
    i.add_argument("--batch-size", type=_positive_int, default=None)
    i.add_argument("--dry-run", action="store_true", help="仅显示待处理样本，不导出或训练")
    i.set_defaults(fn=cmd_iterate)

    d = sub.add_parser("dataset", help="导出训练数据集")
    d.add_argument("--out", default="data/dataset")
    d.add_argument("--per-class", type=int, default=90)
    d.add_argument("--width", type=int, default=1920)
    d.add_argument("--height", type=int, default=1080)
    d.add_argument("--seed", type=int, default=7)
    d.add_argument("--no-perturb", action="store_true")
    d.set_defaults(fn=cmd_dataset)

    g = sub.add_parser("graph", help="重新生成界面图")
    g.add_argument("--no-audit", action="store_true")
    g.set_defaults(fn=cmd_graph)

    s = sub.add_parser("selftest", help="全套自检")
    s.set_defaults(fn=cmd_selftest)

    dg = sub.add_parser("diagnose", help="识别层诊断")
    dg.add_argument("--screen", default="")
    dg.add_argument("--frames", default="")
    dg.add_argument("--state", action="store_true")
    dg.add_argument("--ocr", action="store_true")
    dg.add_argument("--no-ocr", action="store_true")
    dg.add_argument("--nn", action="store_true")
    dg.add_argument("--hint", action="store_true")
    dg.add_argument("--perturb", action="store_true")
    dg.set_defaults(fn=cmd_diagnose)

    c = sub.add_parser("check-capture", help="截图校验")
    c.add_argument("--selftest", action="store_true")
    c.set_defaults(fn=cmd_check_capture)

    gu = sub.add_parser("gui", help="启动图形界面（默认第一屏）")
    gu.add_argument("--workspace", action="store_true",
                    help="打开十页签工作台而不是第一屏")
    gu.set_defaults(fn=cmd_gui)

    inf = sub.add_parser("info", help="系统概况")
    inf.set_defaults(fn=cmd_info)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return int(a.fn(a) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
