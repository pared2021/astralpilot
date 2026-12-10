"""按一下：合成环境控制器。

它把 Action 直接投递给 mockgame 环境，并把环境返回的 reward/done/真值界面 作为
**评测参照**（不用于决策，避免"作弊"）。真实运行时不存在这个反馈通道，
奖励必须由 cognition.reward.RewardEstimator 从进度信号里自行推断。
"""

from __future__ import annotations

import time
from typing import Any

from astralpilot.action.base import Controller, register_synthetic_backend
from astralpilot.core.types import Action, ActionResult


class MockController(Controller):
    """驱动 mockgame.MockHSREnv 的控制器。"""

    name = "mock"
    allows_unknown_recovery = True

    def __init__(self, env: Any, record: bool = True) -> None:
        super().__init__(humanize=False, jitter_px=0)
        self.env = env
        self.record = record
        self.history: list[tuple[float, Action, ActionResult]] = []
        self.last_feedback: dict[str, Any] | None = None
        self._pending: list[dict[str, Any]] = []
        self._opened = False

    def open(self) -> None:
        self._opened = True

    def close(self) -> None:
        self._opened = False

    def _execute(self, action: Action) -> None:
        obs = self.env.step(action)
        fb: dict[str, Any] = {
            "reward": float(getattr(obs, "reward", 0.0)),
            "done": bool(getattr(obs, "done", False)),
        }
        info = getattr(obs, "info", None) or {}
        fb["truth_screen_id"] = info.get("screen_id", "")
        fb["truth_labels"] = dict(info.get("screen_labels", {}) or {})
        fb["reason"] = info.get("reason", "")
        fb["progress"] = dict(info.get("progress", {}) or {})
        fb["step_index"] = info.get("step_index", 0)
        self.last_feedback = fb
        self._pending.append(fb)

    def send(self, action: Action) -> ActionResult:
        t0 = time.perf_counter()
        try:
            self._execute(action)
            res = ActionResult(ok=True, action=action, elapsed_ms=(time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001
            res = ActionResult(ok=False, action=action, elapsed_ms=(time.perf_counter() - t0) * 1000,
                               error=f"{type(e).__name__}: {e}", delivered=False)
        if self.record:
            self.history.append((time.time(), action, res))
        return res

    # -- 评测参照通道（引擎只读，不参与决策） -- #
    def take_feedback(self) -> dict[str, Any] | None:
        if not self._pending:
            return self.last_feedback
        merged = dict(self._pending[-1])
        merged["reward"] = sum(float(f.get("reward", 0.0)) for f in self._pending)
        merged["done"] = any(bool(f.get("done")) for f in self._pending)
        self._pending.clear()
        self.last_feedback = merged
        return merged


#: 合成后端显式登记：只有登记过的类才允许不受授权门禁约束。
register_synthetic_backend(MockController)
