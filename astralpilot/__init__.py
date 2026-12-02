"""星穹领航 AstralPilot —— 崩坏：星穹铁道 自动化助手。

执行范式：拍一张(capture) -> 认一认(perception) -> 想一想(cognition) -> 按一下(action)

本项目仅通过截图与系统级鼠标键盘输入与游戏交互，不读写游戏内存、不注入、不加载驱动。
详见 docs/DISCLAIMER.md。
"""

__version__ = "0.1.0"
__app_name__ = "星穹领航 AstralPilot"

LOGICAL_WIDTH = 1920
LOGICAL_HEIGHT = 1080

from astralpilot.core.types import (  # noqa: E402
    Action,
    ActionKind,
    Experience,
    Frame,
    OcrHit,
    Perception,
    Rect,
    ScreenEstimate,
    StepRecord,
    TemplateHit,
)

__all__ = [
    "__version__",
    "Action",
    "ActionKind",
    "Experience",
    "Frame",
    "OcrHit",
    "Perception",
    "Rect",
    "ScreenEstimate",
    "StepRecord",
    "TemplateHit",
]
