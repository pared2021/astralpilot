"""GUI 全局上下文：持有配置、经验库、界面图与（按需构建的）引擎栈。

引擎栈构建（build_stack）会加载模板/OCR/NN 模型，耗时数秒且真实模式下可能抛
GameWindowNotFoundError，因此只在工作线程或用户显式操作时构建，GUI 启动本身
不依赖引擎存在。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from astralpilot.core.config import Config, resolve
from astralpilot.core.logger import GLOBAL_BUS, EventBus
from astralpilot.cognition.screens import ScreenGraph
from astralpilot.memory.experience import ExperienceStore
from astralpilot.runtime.bootstrap import build_screen_graph

SCENARIOS = ("sandbox", "daily", "main_story", "chest", "farming", "stress")
SCENARIO_NAMES = {
    "sandbox": "基础练习", "daily": "每日任务", "main_story": "主线推进",
    "chest": "宝箱开启", "farming": "锄大地", "stress": "压力练习",
}
TASK_IDS = ("daily", "main_story", "chest", "farming")
TASK_NAMES = {"daily": "每日任务", "main_story": "主线推进", "chest": "宝箱开启", "farming": "锄大地"}


class GuiContext:
    """页面共享的后端引用。所有属性只在需要时惰性构建。"""

    def __init__(self) -> None:
        self.bus: EventBus = GLOBAL_BUS
        self.cfg: Config = Config.load()
        self.store: ExperienceStore = ExperienceStore(
            resolve(self.cfg.get("learning.db_path", "data/experience.db")))
        self.graph: ScreenGraph = build_screen_graph(self.cfg)
        self.env: Any = None            # MockHSREnv（合成模式）
        self.stack: dict[str, Any] | None = None
        self.mode: str = "mock"         # mock | real
        self.scenario: str = str(self.cfg.get("gui.smoke_scenario", "daily"))
        self._lock = threading.RLock()
        self._improver: Any = None

    # ------------------------------------------------------------------ #
    @property
    def engine(self) -> Any | None:
        return self.stack["engine"] if self.stack else None

    @property
    def guard(self) -> Any | None:
        return self.stack.get("guard") if self.stack else None

    @property
    def engine_running(self) -> bool:
        e = self.engine
        return bool(e is not None and e.state.running)

    @property
    def improver(self) -> Any:
        with self._lock:
            if self._improver is None:
                from astralpilot.learning.selfimprove import SelfImprover
                self._improver = SelfImprover(self.store, self.cfg)
            return self._improver

    # ------------------------------------------------------------------ #
    def ensure_mock_env(self, scenario: str) -> Any:
        """创建（或按新 scenario 重建）合成环境，供预览与引擎使用。"""
        with self._lock:
            if self.env is not None and self.scenario == scenario:
                return self.env
            from mockgame.env import MockHSREnv
            self.env = MockHSREnv(seed=0, scenario=scenario)
            self.env.reset()
            self.scenario = scenario
            self.stack = None  # 环境换了，旧引擎栈失效
            return self.env

    def ensure_stack(self, mode: str, scenario: str = "daily") -> dict[str, Any]:
        """构建完整引擎栈。真实模式找不到游戏窗口时抛 GameWindowNotFoundError。"""
        with self._lock:
            if self.stack is not None and self.mode == mode and (mode == "real" or self.scenario == scenario):
                return self.stack
            from astralpilot.runtime.bootstrap import build_stack
            self.mode = mode
            if mode == "mock":
                env = self.ensure_mock_env(scenario)
                self.stack = build_stack(env=env)
            else:
                self.env = None
                self.stack = build_stack()
            return self.stack

    # ------------------------------------------------------------------ #
    def preview_frame(self) -> Any | None:
        """抓一帧供仪表盘预览，失败返回 None。

        线程策略（有意为之）：
        - 合成环境：env.render() 是对环境状态的纯读取，引擎并行 step 时最坏
          出现一帧"画面撕裂"，不会崩溃，因此运行中也允许刷新预览。
        - 真实环境：capture 设备（mss/PrintWindow）由引擎工作线程在 run_task
          期间独占，且并发 grab 可能与引擎的帧序号/校验逻辑互相干扰，因此
          引擎运行时**禁止**预览抓取（调用方需先检查 engine_running）。
        """
        try:
            if self.env is not None:
                return self.env.render()
            if self.stack is not None:
                cap = self.stack["capture"]
                if not cap.is_open:
                    cap.open()
                return cap.grab()
        except Exception:  # noqa: BLE001 - 预览失败不打扰用户，仪表盘会显示占位文案
            return None
        return None

    def unknown_frames_dir(self) -> Path:
        return resolve(self.cfg.get("engine.frame_dump_dir", "data/frames")) / "unknown"

    def shutdown(self) -> None:
        try:
            self.store.close()
        except Exception:  # noqa: BLE001
            pass
        g = self.guard
        if g is not None:
            try:
                g.stop()
            except Exception:  # noqa: BLE001
                pass
