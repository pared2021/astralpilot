"""装配层：从 Config 构造出完整可运行的引擎（依赖注入，便于替换真实/合成后端）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from astralpilot.action.base import Controller
from astralpilot.capture.base import CaptureSource
from astralpilot.cognition.navigator import Navigator, NavigatorConfig
from astralpilot.cognition.planner import Planner, Policy, PolicyConfig
from astralpilot.cognition.reward import RewardEstimator, RewardWeights
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.config import ASSETS_DIR, Config, resolve
from astralpilot.core.logger import GLOBAL_BUS, EventBus, get_logger, setup_logger
from astralpilot.memory.experience import ExperienceStore
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.fusion import PerceptionConfig, PerceptionEngine
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
from astralpilot.perception.ocr import OcrConfig, OcrEngine
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor
from astralpilot.runtime.engine import Engine, EngineConfig

log = get_logger("bootstrap")

_CAPTURE_BACKENDS = {"auto", "mss", "printwindow", "replay", "synthetic"}
_ACTION_BACKENDS = {"win32", "directinput", "background", "mock"}
_REAL_ACTION_BACKENDS = {"win32", "directinput", "background"}
_OFFLINE_CAPTURE_BACKENDS = {"replay", "synthetic"}


def validate_mode_matrix(capture_backend: str, action_backend: str, *, has_env: bool) -> None:
    """在创建设备前拒绝会把离线画面送入真实输入后端的组合。"""
    if capture_backend not in _CAPTURE_BACKENDS:
        raise ValueError(f"未知截图后端：{capture_backend}")
    if action_backend not in _ACTION_BACKENDS:
        raise ValueError(f"未知输入后端：{action_backend}")
    if has_env:
        if (capture_backend, action_backend) != ("synthetic", "mock"):
            raise ValueError("传入合成环境时必须使用 synthetic 截图与 mock 输入")
        return
    if action_backend == "mock":
        raise ValueError("mock 输入控制器必须传入合成环境")
    if capture_backend in _OFFLINE_CAPTURE_BACKENDS and action_backend in _REAL_ACTION_BACKENDS:
        raise ValueError("离线/合成截图源不能与真实输入控制器组合")


def build_screen_graph(cfg: Config, extra: list[str | Path] | None = None) -> ScreenGraph:
    """加载界面图：assets/screens/*.yaml（数据驱动，加界面不改代码）。"""
    d = ASSETS_DIR / "screens"
    files = sorted(d.glob("*.yaml")) if d.is_dir() else []
    files += [Path(p) for p in (extra or [])]
    g = ScreenGraph.from_yaml(files) if files else ScreenGraph()
    if not len(g):
        log.warning("界面图为空：%s 下没有 yaml。请先运行 scripts/build_screen_graph.py", d)
    return g


def build_navigator(cfg: Config) -> Navigator:
    r = cfg.get("navigator.minimap_rect", [30, 30, 260, 260])
    nc = NavigatorConfig(
        minimap_rect=__import__("astralpilot.core.types", fromlist=["Rect"]).Rect(*r),
        px_per_deg=float(cfg.get("action.turn_sensitivity", 1.0)) * 6.4,
        align_tolerance_deg=float(cfg.get("navigator.align_tolerance_deg", 12.0)),
        step_duration=float(cfg.get("navigator.step_duration", 0.55)),
        arrive_px=float(cfg.get("navigator.arrive_px", 14.0)),
        explore_stride=float(cfg.get("navigator.explore_stride", 0.8)),
        explore_turn_deg=float(cfg.get("navigator.explore_turn_deg", 32.0)),
        frontier_explore=bool(cfg.get("navigator.frontier_explore", True)),
        frontier_home_weight=float(cfg.get("navigator.frontier_home_weight", 1.0)),
        cell_size_m=float(cfg.get("navigator.cell_size_m", 12.0)),
        minimap_range_m=float(cfg.get("navigator.minimap_range_m", 30.0)),
        walk_speed_mps=float(cfg.get("navigator.walk_speed_mps", 6.0)),
    )
    colors = cfg.get("navigator.colors")
    if isinstance(colors, dict):
        nc.colors.update({k: (tuple(v[0]), tuple(v[1])) for k, v in colors.items()})
    return Navigator(nc)


def build_perception(cfg: Config, store: AssetStore, graph: ScreenGraph) -> PerceptionEngine:
    t = cfg.section("perception.template")
    matcher = TemplateMatcher(store, MatcherConfig(
        default_threshold=float(t.get("default_threshold", 0.82)),
        scales=tuple(t.get("scales", [1.0])),
        max_hits_per_template=int(t.get("max_hits_per_template", 8)),
        nms_iou=float(t.get("nms_iou", 0.35)),
        use_pyramid=bool(t.get("use_pyramid", True)),
    ))
    o = cfg.section("perception.ocr")
    from astralpilot.core.types import Rect

    ocr = OcrEngine(OcrConfig(
        enabled=bool(o.get("enabled", True)),
        min_interval=float(o.get("min_interval", 0.35)),
        cache_seconds=float(o.get("cache_seconds", 0.5)),
        min_score=float(o.get("min_score", 0.6)),
        regions=[Rect(*r) for r in (o.get("regions") or [])],
        preprocess=str(o.get("preprocess", "auto")),
    ))
    n = cfg.section("perception.nn")
    nn = UiNetPredictor(InferConfig(
        model_path=str(n.get("model_path", "assets/models/uinet.pt")),
        onnx_path=str(n.get("onnx_path", "assets/models/uinet.onnx")),
        ood_path=str(n.get("ood_path", "assets/models/uinet_ood.npz")),
        device=str(n.get("device", "auto")),
        backend=str(n.get("backend", "auto")),
        input_h=int(n.get("input_height", 256)),
        input_w=int(n.get("input_width", 448)),
        threshold=float(n.get("threshold", 0.55)),
        ood_threshold=(float(n["ood_threshold"]) if n.get("ood_threshold") else None),
        reject_on_unknown_class=bool(n.get("reject_on_unknown_class", True)),
        unknown_class=str(n.get("unknown_class", "unknown")),
        prefer_onnx=bool(n.get("prefer_onnx", False)),
    ))
    return PerceptionEngine(store, graph, matcher, ocr, nn, PerceptionConfig(
        enable_template=bool(t.get("enabled", True)),
        enable_ocr=bool(o.get("enabled", True)),
        enable_nn=bool(n.get("enabled", True)),
        neighbor_expand=int(cfg.get("perception.neighbor_expand", 1)),
        force_ocr_every=int(cfg.get("perception.force_ocr_every", 25)),
    ))


def build_engine(
    cfg: Config,
    capture: CaptureSource,
    controller: Controller,
    graph: ScreenGraph | None = None,
    store: AssetStore | None = None,
    experience: ExperienceStore | None = None,
    bus: EventBus | None = None,
    env: Any = None,
    guard: Any = None,
) -> Engine:
    """装配引擎。capture/controller 由调用方注入（真实 or 合成）。"""
    setup_logger("astralpilot", level=getattr(__import__("logging"), str(cfg.get("app.log_level", "INFO"))),
                 log_file=str(resolve(cfg.get("app.log_file", "data/logs/astralpilot.log"))))
    graph = graph if graph is not None else build_screen_graph(cfg)
    store = store or AssetStore(namespaces=("mock", "real") if env is not None else ("real", "mock"))
    experience = experience or ExperienceStore(resolve(cfg.get("learning.db_path", "data/experience.db")))
    perception = build_perception(cfg, store, graph)
    f = cfg.section("perception.fusion")
    estimator = StateEstimator(graph, FusionConfig(
        weights=dict(f.get("weights", {"template": 1.0, "ocr": 0.85, "nn": 1.15})),
        nn_bonus_when_agree=float(f.get("nn_bonus_when_agree", 0.12)),
        unknown_threshold=float(f.get("unknown_threshold", 0.45)),
        min_known_confidence=float(f.get("min_known_confidence",
                                        f.get("unknown_threshold", 0.45))),
    ))
    nav = build_navigator(cfg)
    lp = cfg.section("learning.policy")
    policy = Policy(experience, PolicyConfig(
        epsilon=float(lp.get("epsilon", 0.08)),
        learning_rate=float(lp.get("learning_rate", 0.15)),
        discount=float(lp.get("discount", 0.95)),
    ))
    planner = Planner(graph, store, policy=policy, navigator=nav, experience=experience,
                      rng_seed=cfg.get("engine.seed"))
    rw = cfg.section("learning.reward")
    reward = RewardEstimator(RewardWeights(
        task_step=float(rw.get("task_step", 1.0)),
        task_done=float(rw.get("task_done", 10.0)),
        screen_progress=float(rw.get("screen_progress", 0.3)),
        unknown_screen=float(rw.get("unknown_screen", -0.5)),
        stuck=float(rw.get("stuck", -1.0)),
        invalid_action=float(rw.get("invalid_action", -0.2)),
        loop_repeat=float(rw.get("loop_repeat", -0.4)),
    ))
    engine = Engine(cfg, capture, controller, perception, estimator, planner, graph, experience,
                    reward=reward, bus=bus or GLOBAL_BUS,
                    engine_cfg=EngineConfig(
                        tick_interval=float(cfg.get("engine.tick_interval", 0.06)),
                        max_steps_per_task=int(cfg.get("engine.max_steps_per_task", 400)),
                        max_steps_per_subgoal=int(cfg.get("engine.max_steps_per_subgoal", 150)),
                        stuck_frames=int(cfg.get("engine.stuck_frames", 12)),
                        stuck_similarity=float(cfg.get("engine.stuck_similarity", 0.995)),
                        same_screen_click_limit=int(cfg.get("engine.same_screen_click_limit", 25)),
                        subgoal_timeout=float(cfg.get("engine.subgoal_timeout", 240)),
                        task_timeout=float(cfg.get("engine.task_timeout", 1800)),
                        save_frame_on_unknown=bool(cfg.get("engine.save_frame_on_unknown", True)),
                        frame_dump_dir=str(cfg.get("engine.frame_dump_dir", "data/frames")),
                        pseudo_label_min_conf=float(cfg.get("learning.pseudo_label_min_conf", 0.95)),
                        pseudo_label_every=int(cfg.get("learning.pseudo_label_every", 5)),
                        max_runtime_hours=float(cfg.get("safety.max_runtime_hours", 6.0)),
                        recheck_confidence=float(cfg.get("engine.recheck_confidence", 0.55)),
                    ))
    engine.navigator = nav  # type: ignore[attr-defined]
    engine.asset_store = store  # type: ignore[attr-defined]
    engine.guard = guard
    if guard is not None:
        guard.on_human = engine._on_human_presence
    return engine


def build_guard(cfg: Config, capture: CaptureSource | None = None,
                controller: Controller | None = None) -> Any:
    """构造并启动人类在场守卫。合成环境（无真实窗口）时返回 None。"""
    if not bool(cfg.get("safety.guard_enabled", True)):
        return None
    hwnd = getattr(capture, "hwnd", None)
    if not hwnd:
        # 合成/回放环境没有真实窗口，守卫没有意义
        return None
    from astralpilot.action.guard import HumanPresenceGuard
    from astralpilot.core.exceptions import SafetyAbortError

    def on_human() -> None:
        if controller is not None and hasattr(controller, "request_stop"):
            controller.request_stop()
        if controller is not None and hasattr(controller, "release_all"):
            try:
                controller.release_all()
            except Exception:  # noqa: BLE001
                log.exception("释放按键失败")

    g = HumanPresenceGuard(
        grace_seconds=float(cfg.get("safety.guard_grace_seconds", 2.5)),
        require_foreground=bool(cfg.get("safety.require_foreground", True)),
        on_human=on_human,
    )
    g.bind_target(int(hwnd))
    if not g.start():
        g.stop()
        raise SafetyAbortError("控制守卫启动失败，禁止在真实环境发送输入")
    return g


def build_stack(env: Any = None, config_path: str | Path | None = None,
                overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """一次性构造 capture/controller/engine，用于合成环境端到端跑测。"""
    from astralpilot.action import build_controller
    from astralpilot.capture import build_capture

    cfg = Config.load(config_path)
    for k, v in (overrides or {}).items():
        cfg.set(k, v)
    if env is not None:
        cfg.set("capture.backend", "synthetic")
        cfg.set("action.backend", "mock")
    validate_mode_matrix(
        str(cfg.get("capture.backend", "auto")),
        str(cfg.get("action.backend", "win32")),
        has_env=env is not None,
    )
    capture = build_capture(cfg, env=env)
    controller = build_controller(cfg, env=env)
    guard = None
    try:
        if env is None and not capture.is_open:
            capture.open()
        if env is None and getattr(capture, "hwnd", None):
            controller.target_hwnd = int(capture.hwnd)
        guard = build_guard(cfg, capture, controller)
        engine = build_engine(cfg, capture, controller, env=env, guard=guard)
    except BaseException:
        try:
            if guard is not None:
                guard.stop()
        finally:
            capture.close()
        raise
    return {"cfg": cfg, "capture": capture, "controller": controller, "engine": engine,
            "graph": engine.graph, "store": engine.asset_store, "experience": engine.experience,
            "navigator": engine.navigator, "guard": guard}
