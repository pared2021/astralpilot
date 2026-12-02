"""语义化异常体系（借鉴 StarRailCopilot / Alas 的分级兜底设计）。

调度器按异常类型决定：重试 / 回退界面 / 重启游戏 / 请求人工接管。
"""

from __future__ import annotations


class AstralPilotError(Exception):
    """所有自定义异常的基类。"""

    #: 调度器默认处理策略
    default_policy = "retry"


class CaptureError(AstralPilotError):
    """截图失败。"""

    default_policy = "retry"


class GameWindowNotFoundError(CaptureError):
    """找不到游戏窗口。"""

    default_policy = "restart_game"


class GameNotForegroundError(CaptureError):
    """需要前台但游戏不在前台。"""

    default_policy = "focus"


class InputError(AstralPilotError):
    """输入模拟失败。"""

    default_policy = "retry"


class ControllerUnavailableError(InputError):
    """控制器不可用（例如非 Windows 平台使用了 win32 控制器）。"""

    default_policy = "abort"


class PerceptionError(AstralPilotError):
    """识别层异常。"""

    default_policy = "retry"


class AssetNotFoundError(PerceptionError):
    """模板/素材缺失。"""

    default_policy = "abort"


class ModelNotReadyError(PerceptionError):
    """神经网络模型未训练/未加载。"""

    default_policy = "degrade"


# --- 决策层 --- #
class UnknownScreenError(AstralPilotError):
    """认不出当前界面（含神经网络拒识的 OOD 情况）。"""

    default_policy = "recover"

    def __init__(self, message: str = "", candidates: list[tuple[str, float]] | None = None):
        super().__init__(message or "无法判断当前界面")
        self.candidates = candidates or []


class GameStuckError(AstralPilotError):
    """连续多帧界面与画面均无变化，判定卡死。"""

    default_policy = "unstick"


class TooManyClicksError(AstralPilotError):
    """在同一界面重复点击过多次仍无进展（防呆）。"""

    default_policy = "recover"


class TaskTimeoutError(AstralPilotError):
    """任务超时。"""

    default_policy = "skip"


class NavigationError(AstralPilotError):
    """界面图上找不到从当前界面到目标界面的路径。"""

    default_policy = "recover"


class RequestHumanTakeover(AstralPilotError):
    """需要人工接管（例如账号验证、未知弹窗反复出现）。"""

    default_policy = "human"


class SafetyAbortError(AstralPilotError):
    """用户触发急停或安全看门狗中止。"""

    default_policy = "abort"


POLICY_ORDER = ["retry", "degrade", "focus", "unstick", "recover", "restart_game", "skip", "human", "abort"]
