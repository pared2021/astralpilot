"""界面声明：24 个 screen_id 的锚点、关键词与界面图（goto）。

数据驱动——渲染器按这里的 rect 画锚点，环境按这里做命中测试与寻路。
坐标一律为逻辑坐标 1920x1080。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from astralpilot.core.types import Rect

# 任务清单中的全部 24 个 screen_id（popup/network_error 既是叠加层也可成为主界面；
# interact_prompt 通常作为 world 的叠加标签出现）。
SCREEN_IDS: list[str] = [
    "login", "loading", "main_menu", "world", "interact_prompt", "dialog",
    "cutscene", "battle", "battle_victory", "phone_menu", "daily_training",
    "daily_reward", "mail", "assign", "sign_in", "map", "chest_reward",
    "reward_popup", "popup", "network_error", "esc_menu", "stamina_farm",
    "story_complete", "unknown",
]

OVERLAY_IDS: list[str] = ["popup", "network_error"]


@dataclass
class AnchorSpec:
    """一个可被模板匹配识别的稳定视觉锚点。"""

    screen_id: str
    template_id: str
    rect: Rect
    kind: str  # button | icon | title | text
    label: str
    text: str = ""


@dataclass
class AnchorInstance:
    """当前帧上一个实际生效（可能带扰动偏移/缩放）的锚点实例。"""

    template_id: str
    screen_id: str
    rect: Rect
    kind: str
    label: str
    text: str = ""
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"template_id": self.template_id,
                "rect": {"x": self.rect.x, "y": self.rect.y, "w": self.rect.w, "h": self.rect.h},
                "kind": self.kind, "label": self.label, "text": self.text,
                "enabled": self.enabled}


@dataclass
class ScreenSpec:
    """一个界面状态的完整声明。"""

    screen_id: str
    cn_name: str
    anchors: list[AnchorSpec] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    goto: dict[str, str] = field(default_factory=dict)


def _a(screen: str, tid: str, x: int, y: int, w: int, h: int, kind: str,
       label: str, text: str = "") -> AnchorSpec:
    return AnchorSpec(screen, f"mock/{screen}/{tid}", Rect(x, y, w, h), kind, label, text)


SPECS: dict[str, ScreenSpec] = {}


def _spec(screen_id: str, cn_name: str, anchors: list[AnchorSpec],
          keywords: list[str], goto: dict[str, str]) -> None:
    SPECS[screen_id] = ScreenSpec(screen_id, cn_name, anchors, keywords, goto)


# --------------------------------------------------------------------------- #
# 1. login 登录界面
# --------------------------------------------------------------------------- #
_spec("login", "登录界面", [
    _a("login", "title", 660, 220, 600, 110, "title", "游戏标题", "星穹铁道"),
    _a("login", "btn_start", 760, 620, 400, 90, "button", "开始游戏按钮", "开始游戏"),
    _a("login", "text_ver", 1650, 1020, 240, 40, "text", "版本号", "v3.7.0-mock"),
], ["星穹铁道", "开始游戏"], {"click_btn_start": "loading", "key_enter": "loading"})

# --------------------------------------------------------------------------- #
# 2. loading 加载
# --------------------------------------------------------------------------- #
_spec("loading", "加载界面", [
    _a("loading", "icon_spinner", 910, 430, 100, 100, "icon", "旋转加载图标"),
    _a("loading", "bar_progress", 660, 620, 600, 24, "icon", "加载进度条"),
    _a("loading", "text_tip", 660, 700, 600, 40, "text", "加载提示", "正在加载地图资源…"),
], ["正在加载"], {"auto": "*"})

# --------------------------------------------------------------------------- #
# 3. main_menu 主菜单
# --------------------------------------------------------------------------- #
_spec("main_menu", "主菜单", [
    _a("main_menu", "icon_minimap", 30, 30, 200, 200, "icon", "左上小地图"),
    _a("main_menu", "btn_phone", 1750, 30, 120, 60, "button", "手机菜单按钮", "手机"),
    _a("main_menu", "btn_map", 1610, 30, 120, 60, "button", "地图按钮", "地图"),
    _a("main_menu", "btn_adventure", 760, 880, 400, 80, "button", "开始探索按钮", "开始探索"),
    _a("main_menu", "btn_farm", 1490, 940, 240, 64, "button", "体力刷本入口", "副本挑战"),
    _a("main_menu", "text_tracker", 40, 880, 360, 56, "text", "任务追踪条", "进行中：第1章"),
    _a("main_menu", "bar_hint", 610, 1000, 700, 52, "text", "底部提示条", "W移动 F交互 M地图 ESC菜单"),
], ["手机", "地图", "开始探索", "进行中"], {
    "click_btn_phone": "phone_menu", "click_btn_map": "map",
    "click_btn_adventure": "world", "click_btn_farm": "stamina_farm",
    "key_esc": "esc_menu", "key_m": "map",
})

# --------------------------------------------------------------------------- #
# 4. world 大世界
# --------------------------------------------------------------------------- #
_spec("world", "大世界", [
    _a("world", "icon_minimap", 30, 30, 260, 260, "icon", "圆形小地图"),
    _a("world", "btn_phone", 1800, 26, 96, 50, "button", "手机按钮(小)", "手机"),
    _a("world", "btn_map", 1690, 26, 96, 50, "button", "地图按钮(小)", "地图"),
    _a("world", "bar_compass", 660, 14, 600, 44, "icon", "顶部指南针条"),
    _a("world", "bar_hotkey", 660, 986, 600, 74, "icon", "底部快捷键条"),
], ["交互", "宝箱", "采集"], {
    "click_btn_phone": "phone_menu", "click_btn_map": "map",
    "key_esc": "esc_menu", "key_m": "map", "key_f": "interact",
})

# --------------------------------------------------------------------------- #
# 5. interact_prompt 大世界交互提示（world 的叠加标签）
# --------------------------------------------------------------------------- #
_spec("interact_prompt", "交互提示", [
    _a("interact_prompt", "btn_action", 1480, 790, 320, 76, "button", "交互按钮", "开启宝箱"),
], ["开启宝箱", "对话", "采集", "继续任务"], {"click_btn_action": "interact", "key_f": "interact"})

# --------------------------------------------------------------------------- #
# 6. dialog 对话
# --------------------------------------------------------------------------- #
_spec("dialog", "对话", [
    _a("dialog", "box_main", 260, 790, 1400, 240, "icon", "底部对话框"),
    _a("dialog", "text_speaker", 300, 716, 320, 56, "text", "说话人姓名", "姬子"),
    _a("dialog", "btn_option1", 1120, 500, 600, 66, "button", "对话选项1", ""),
    _a("dialog", "btn_option2", 1120, 580, 600, 66, "button", "对话选项2", ""),
    _a("dialog", "btn_option3", 1120, 660, 600, 66, "button", "对话选项3", ""),
    _a("dialog", "btn_auto", 1600, 946, 120, 52, "button", "自动对话按钮", "自动"),
    _a("dialog", "btn_speed", 1740, 946, 120, 52, "button", "加速对话按钮", "加速"),
], ["对话", "自动", "加速"], {
    "click_option": "dialog", "click_blank": "dialog", "finish": "*",
})

# --------------------------------------------------------------------------- #
# 7. cutscene 过场动画
# --------------------------------------------------------------------------- #
_spec("cutscene", "过场动画", [
    _a("cutscene", "btn_skip", 1720, 150, 140, 56, "button", "跳过按钮", "跳过"),
    _a("cutscene", "bar_black_top", 0, 0, 1920, 130, "icon", "上黑边"),
    _a("cutscene", "bar_black_bottom", 0, 950, 1920, 130, "icon", "下黑边"),
], ["跳过"], {"click_btn_skip": "*", "auto": "*"})

# --------------------------------------------------------------------------- #
# 8. battle 战斗
# --------------------------------------------------------------------------- #
_spec("battle", "战斗", [
    _a("battle", "skill1", 585, 920, 130, 130, "icon", "角色技能1"),
    _a("battle", "skill2", 775, 920, 130, 130, "icon", "角色技能2"),
    _a("battle", "skill3", 965, 920, 130, 130, "icon", "角色技能3"),
    _a("battle", "skill4", 1155, 920, 130, 130, "icon", "角色技能4"),
    _a("battle", "btn_auto", 1660, 30, 220, 60, "button", "自动战斗开关", "自动战斗"),
    _a("battle", "text_round", 880, 40, 160, 44, "text", "回合数", "回合 1"),
    _a("battle", "bar_enemy_hp", 760, 170, 400, 26, "icon", "敌人血条"),
], ["战斗", "回合", "自动战斗"], {"click_btn_auto": "battle", "click_skill": "battle", "win": "battle_victory"})

# --------------------------------------------------------------------------- #
# 9. battle_victory 战斗胜利
# --------------------------------------------------------------------------- #
_spec("battle_victory", "战斗胜利", [
    _a("battle_victory", "title", 710, 260, 500, 130, "title", "战斗胜利大字", "战斗胜利"),
    _a("battle_victory", "item1", 770, 540, 120, 120, "icon", "奖励物品1"),
    _a("battle_victory", "item2", 900, 540, 120, 120, "icon", "奖励物品2"),
    _a("battle_victory", "item3", 1030, 540, 120, 120, "icon", "奖励物品3"),
    _a("battle_victory", "text_continue", 710, 900, 500, 50, "text", "点击继续提示", "点击空白处继续"),
], ["战斗胜利", "点击空白处继续"], {"click_any": "*"})

# --------------------------------------------------------------------------- #
# 10. phone_menu 手机菜单
# --------------------------------------------------------------------------- #
_phone_icons = [
    ("icon_daily", "每日实训", "daily_training", 1360, 240),
    ("icon_mail", "邮件", "mail", 1540, 240),
    ("icon_assign", "派遣", "assign", 1720, 240),
    ("icon_sign", "签到", "sign_in", 1360, 480),
    ("icon_map", "地图", "map", 1540, 480),
    ("icon_shop", "商城", "", 1720, 480),
]
_spec("phone_menu", "手机菜单", [
    _a("phone_menu", "panel", 1300, 120, 600, 840, "icon", "手机面板"),
] + [
    _a("phone_menu", tid, x, y, 140, 140, "button", name + "图标", name)
    for tid, name, _, x, y in _phone_icons
], ["每日实训", "邮件", "派遣", "签到", "地图", "商城"], {
    "click_icon_daily": "daily_training", "click_icon_mail": "mail",
    "click_icon_assign": "assign", "click_icon_sign": "sign_in",
    "click_icon_map": "map", "click_icon_shop": "popup", "key_esc": "main_menu",
})

# --------------------------------------------------------------------------- #
# 11. daily_training 每日实训
# --------------------------------------------------------------------------- #
_daily_tasks = ["完成1场战斗", "开启1个宝箱", "采集1份材料", "完成1次传送", "派遣1次委托"]
_spec("daily_training", "每日实训", [
    _a("daily_training", "title", 140, 60, 300, 60, "title", "每日实训标题", "每日实训"),
    _a("daily_training", "bar_activity", 140, 150, 1200, 30, "icon", "活跃度进度条"),
    _a("daily_training", "text_points", 1380, 142, 220, 44, "text", "活跃度数字", "0/500"),
] + [
    _a("daily_training", f"text_task{i}", 280, 240 + (i - 1) * 120, 900, 56, "text", f"任务{i}文本", t)
    for i, t in enumerate(_daily_tasks, 1)
] + [
    _a("daily_training", f"check_task{i}", 200, 244 + (i - 1) * 120, 44, 44, "icon", f"任务{i}勾选框")
    for i in range(1, 6)
] + [
    _a("daily_training", f"btn_goto{i}", 1480, 236 + (i - 1) * 120, 170, 62, "button", f"任务{i}前往按钮", "前往")
    for i in range(1, 6)
] + [
    _a("daily_training", "btn_claim", 820, 890, 280, 76, "button", "领取奖励按钮", "领取奖励"),
    _a("daily_training", "btn_back", 140, 890, 170, 64, "button", "返回按钮", "返回"),
], ["每日实训", "活跃度", "前往", "领取奖励"], {
    "click_btn_goto": "loading", "click_btn_claim": "daily_reward", "click_btn_back": "phone_menu",
})

# --------------------------------------------------------------------------- #
# 12. daily_reward 实训奖励结算
# --------------------------------------------------------------------------- #
_spec("daily_reward", "实训奖励结算", [
    _a("daily_reward", "title", 710, 180, 500, 80, "title", "结算标题", "实训奖励"),
] + [
    _a("daily_reward", f"item{i}", 640 + (i - 1) * 170, 420, 140, 140, "icon", f"奖励物品{i}")
    for i in range(1, 5)
] + [
    _a("daily_reward", "btn_confirm", 820, 820, 280, 76, "button", "确认按钮", "确认"),
], ["实训奖励", "确认"], {"click_btn_confirm": "daily_training"})

# --------------------------------------------------------------------------- #
# 13. mail 邮件
# --------------------------------------------------------------------------- #
_spec("mail", "邮件", [
    _a("mail", "title", 140, 60, 200, 60, "title", "邮件标题", "邮件"),
] + [
    _a("mail", f"list_item{i}", 140, 180 + (i - 1) * 130, 560, 110, "icon", f"邮件{i}")
    for i in range(1, 6)
] + [
    _a("mail", "text_content", 780, 220, 900, 500, "text", "邮件正文", "亲爱的开拓者：感谢您游玩星穹铁道，附件是本周补偿。"),
    _a("mail", "btn_claim_all", 1460, 880, 280, 76, "button", "一键领取按钮", "一键领取"),
    _a("mail", "btn_back", 140, 880, 170, 64, "button", "返回按钮", "返回"),
], ["邮件", "一键领取", "补偿"], {"click_btn_claim_all": "reward_popup", "click_btn_back": "phone_menu"})

# --------------------------------------------------------------------------- #
# 14. assign 派遣
# --------------------------------------------------------------------------- #
_spec("assign", "派遣", [
    _a("assign", "title", 140, 60, 200, 60, "title", "派遣标题", "派遣委托"),
] + [
    _a("assign", f"slot{i}", 220 + (i - 1) * 390, 300, 330, 340, "icon", f"派遣位{i}")
    for i in range(1, 5)
] + [
    _a("assign", "btn_claim_all", 620, 840, 280, 76, "button", "一键领取按钮", "一键领取"),
    _a("assign", "btn_dispatch_all", 980, 840, 280, 76, "button", "一键派遣按钮", "一键派遣"),
    _a("assign", "btn_back", 140, 850, 170, 64, "button", "返回按钮", "返回"),
], ["派遣委托", "已完成", "一键领取", "一键派遣"], {
    "click_btn_claim_all": "reward_popup", "click_btn_dispatch_all": "assign", "click_btn_back": "phone_menu",
})

# --------------------------------------------------------------------------- #
# 15. sign_in 签到
# --------------------------------------------------------------------------- #
_spec("sign_in", "签到", [
    _a("sign_in", "title", 710, 120, 500, 70, "title", "签到标题", "每日签到"),
] + [
    _a("sign_in", f"day{i}", 220 + (i - 1) * 215, 340, 185, 240, "icon", f"第{i}天")
    for i in range(1, 8)
] + [
    _a("sign_in", "btn_sign", 820, 760, 280, 76, "button", "签到按钮", "签到"),
    _a("sign_in", "btn_back", 140, 880, 170, 64, "button", "返回按钮", "返回"),
], ["每日签到", "签到"], {"click_btn_sign": "sign_in", "click_btn_back": "phone_menu"})

# --------------------------------------------------------------------------- #
# 16. map 大地图
# --------------------------------------------------------------------------- #
_warp_pos = [(300, 250), (700, 200), (1100, 300), (1500, 220),
             (450, 600), (900, 680), (1300, 620), (1650, 750)]
_spec("map", "大地图", [
    _a("map", "title", 140, 50, 300, 60, "title", "地图标题", "雅利洛-VI"),
] + [
    _a("map", f"warp{i}", x - 28, y - 28, 56, 56, "icon", f"传送点{i}")
    for i, (x, y) in enumerate(_warp_pos, 1)
] + [
    _a("map", "btn_teleport", 1580, 900, 240, 76, "button", "传送按钮", "传送"),
    _a("map", "btn_back", 140, 900, 170, 64, "button", "返回按钮", "返回"),
], ["传送", "雅利洛"], {
    "click_warp": "map", "click_btn_teleport": "loading", "click_btn_back": "main_menu",
})

# --------------------------------------------------------------------------- #
# 17. chest_reward 宝箱结算
# --------------------------------------------------------------------------- #
_spec("chest_reward", "宝箱开启结算", [
    _a("chest_reward", "icon_chest", 810, 260, 300, 250, "icon", "中央宝箱图"),
] + [
    _a("chest_reward", f"item{i}", 730 + (i - 1) * 160, 600, 130, 130, "icon", f"掉落物品{i}")
    for i in range(1, 4)
] + [
    _a("chest_reward", "btn_close", 820, 840, 280, 72, "button", "关闭按钮", "关闭"),
], ["宝箱", "关闭"], {"click_btn_close": "world"})

# --------------------------------------------------------------------------- #
# 18. reward_popup 通用获得物品弹窗
# --------------------------------------------------------------------------- #
_spec("reward_popup", "获得物品弹窗", [
    _a("reward_popup", "title", 710, 260, 500, 70, "title", "获得物品标题", "获得物品"),
    _a("reward_popup", "icon_item", 860, 400, 200, 200, "icon", "物品图标"),
    _a("reward_popup", "text_count", 810, 640, 300, 50, "text", "数量文本", "x1"),
    _a("reward_popup", "btn_confirm", 820, 760, 280, 72, "button", "确认按钮", "确认"),
], ["获得物品", "确认"], {"click_btn_confirm": "*"})

# --------------------------------------------------------------------------- #
# 19. popup 活动公告弹窗（叠加层）
# --------------------------------------------------------------------------- #
_spec("popup", "活动公告弹窗", [
    _a("popup", "panel", 460, 200, 1000, 660, "icon", "公告面板"),
    _a("popup", "title", 760, 240, 400, 70, "title", "公告标题", "活动公告"),
    _a("popup", "btn_close", 1380, 210, 64, 64, "button", "关闭按钮×", "×"),
], ["活动公告", "×"], {"click_btn_close": "*"})

# --------------------------------------------------------------------------- #
# 20. network_error 网络异常（叠加层）
# --------------------------------------------------------------------------- #
_spec("network_error", "网络异常", [
    _a("network_error", "panel", 610, 380, 700, 340, "icon", "异常面板"),
    _a("network_error", "text_title", 710, 440, 500, 80, "title", "网络中断提示", "网络连接中断"),
    _a("network_error", "btn_reconnect", 810, 590, 300, 80, "button", "重新连接按钮", "重新连接"),
], ["网络连接中断", "重新连接"], {"click_btn_reconnect": "loading"})

# --------------------------------------------------------------------------- #
# 21. esc_menu ESC 菜单
# --------------------------------------------------------------------------- #
_spec("esc_menu", "ESC菜单", [
    _a("esc_menu", "item_settings", 200, 300, 420, 84, "button", "设置菜单项", "设置"),
    _a("esc_menu", "item_gallery", 200, 420, 420, 84, "button", "图鉴菜单项", "图鉴"),
    _a("esc_menu", "item_exit", 200, 540, 420, 84, "button", "退出游戏菜单项", "退出游戏"),
    _a("esc_menu", "panel_char", 900, 180, 820, 720, "icon", "角色信息面板"),
    _a("esc_menu", "text_char", 960, 240, 400, 60, "text", "角色名", "开拓者"),
    _a("esc_menu", "btn_back", 200, 720, 420, 84, "button", "返回按钮", "返回"),
], ["设置", "图鉴", "退出游戏", "开拓者"], {
    "click_item_exit": "login", "click_btn_back": "*", "key_esc": "*",
})

# --------------------------------------------------------------------------- #
# 22. stamina_farm 体力刷本
# --------------------------------------------------------------------------- #
_spec("stamina_farm", "体力刷本", [
    _a("stamina_farm", "text_dungeon", 200, 140, 420, 80, "title", "副本名", "侵蚀隧洞"),
    _a("stamina_farm", "text_stamina", 200, 280, 460, 56, "text", "剩余体力", "剩余体力：240"),
    _a("stamina_farm", "text_count", 200, 360, 460, 56, "text", "挑战次数", "挑战次数：0/6"),
    _a("stamina_farm", "icon_dungeon", 800, 300, 480, 400, "icon", "副本插图"),
    _a("stamina_farm", "btn_challenge", 1460, 780, 280, 84, "button", "挑战按钮", "挑战"),
    _a("stamina_farm", "btn_back", 140, 880, 170, 64, "button", "返回按钮", "返回"),
], ["侵蚀隧洞", "剩余体力", "挑战"], {"click_btn_challenge": "loading", "click_btn_back": "main_menu"})

# --------------------------------------------------------------------------- #
# 23. story_complete 章节完成
# --------------------------------------------------------------------------- #
_spec("story_complete", "章节完成", [
    _a("story_complete", "title", 710, 240, 500, 120, "title", "章节完成大字", "章节完成"),
    _a("story_complete", "item1", 800, 500, 130, 130, "icon", "奖励1"),
    _a("story_complete", "item2", 970, 500, 130, 130, "icon", "奖励2"),
    _a("story_complete", "btn_continue", 820, 800, 280, 76, "button", "继续按钮", "继续"),
], ["章节完成", "继续"], {"click_btn_continue": "world"})

# --------------------------------------------------------------------------- #
# 24. unknown 未知界面（OOD 拒识测试）
# --------------------------------------------------------------------------- #
_spec("unknown", "未知界面", [], [], {})


def get_spec(screen_id: str) -> ScreenSpec:
    return SPECS[screen_id]
