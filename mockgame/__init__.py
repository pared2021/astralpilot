"""合成星穹铁道环境（Mock HSR）—— AstralPilot 的健身房。

纯 OpenCV/NumPy 软件渲染的迷你游戏模拟器：接受与真实控制器相同的 Action，
渲染 1920x1080 BGR 画面，维护界面/大世界/战斗/每日任务进度等内部状态。
"""

from mockgame.env import MockHSREnv, Obs
from mockgame.screens import SCREEN_IDS, OVERLAY_IDS, AnchorSpec, ScreenSpec, SPECS
from mockgame.world import Chest, Enemy, Harvest, Npc, WorldState

__all__ = [
    "MockHSREnv", "Obs", "WorldState", "Chest", "Enemy", "Harvest", "Npc",
    "ScreenSpec", "AnchorSpec", "SCREEN_IDS", "OVERLAY_IDS", "SPECS",
]
