"""capture 包：拍一张。"""

from __future__ import annotations

from astralpilot.capture.base import CaptureSource, FrameProducer
from astralpilot.capture.replay import FileReplayCapture, SyntheticCapture
from astralpilot.core.config import Config
from astralpilot.core.exceptions import CaptureError


def build_capture(cfg: Config, env=None) -> CaptureSource:  # noqa: ANN001
    """按配置构造截图源。backend: auto | mss | printwindow | replay | synthetic。"""
    backend = cfg.get("capture.backend", "auto")
    if backend == "synthetic" or env is not None:
        from astralpilot.capture.replay import SyntheticCapture

        if env is None:
            raise CaptureError("backend=synthetic 需要传入 env")
        return SyntheticCapture.from_env(env)
    if backend == "replay":
        from astralpilot.capture.replay import FileReplayCapture

        d = cfg.get("capture.replay_dir", "data/replay")
        return FileReplayCapture(d, loop=bool(cfg.get("capture.replay_loop", True)))
    from astralpilot.capture.window import WindowCapture

    region = cfg.get("capture.region")
    return WindowCapture(
        title_keywords=cfg.get("game.window_title_keywords"),
        class_name=cfg.get("game.window_class", "UnityWndClass"),
        background=bool(cfg.get("capture.background", False)),
        backend="auto" if backend == "auto" else backend,
        region=tuple(region) if region else None,
        verify_every=int(cfg.get("capture.verify_every", 30)),
    )


__all__ = [
    "CaptureSource",
    "FrameProducer",
    "FileReplayCapture",
    "SyntheticCapture",
    "build_capture",
    "CaptureError",
]
