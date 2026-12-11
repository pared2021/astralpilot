"""生成界面图 assets/screens/screens.yaml。

两个来源合并：
1. **自动派生**：mockgame 的 `env.specs[sid].goto`（动作名 -> 目标界面）。
   命名约定 `click_<锚点名>` -> click_template；`key_<键>` -> 按键；其余视为被动转移。
2. **人工设计的补充边**（PASSIVE_EDGES / EXTRA）：
   游戏里存在大量"不是点某个控件造成"的转移——对话结束回世界、战斗胜利、加载完成、
   弹窗关闭回到底层界面。界面图若缺这类边，dialog/battle/loading 就会变成孤岛，
   寻路直接失败（这是第 3 轮迭代实测踩到的坑）。

生成后自动校验连通性并打印报告。运行：
    python scripts/build_screen_graph.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.cognition.screens import ScreenGraph  # noqa: E402
from astralpilot.core.config import ASSETS_DIR  # noqa: E402

OUT = ASSETS_DIR / "screens" / "screens.yaml"

#: goto 里出现但不是界面 id 的语义目标 -> 实际界面
TARGET_ALIAS = {"interact": "world", "interact_prompt": "interact_prompt", "*": ""}

#: `'*'` 表示"点击后落到哪个界面取决于上下文"（战斗胜利点空白、过场跳过、弹窗确认…）。
#: 这类边**必须保留为主动边**：否则该界面只剩被动边，规划器只会干等导致卡死。
#: 默认落点取 world，真实落点由识别层观测后重新规划（界面图允许"计划与观测不一致"）。
STAR_DEFAULT_TARGET = "world"
#: 判别力审计的探测阈值：远低于运行时阈值，才能看见"擦边误命中"并据此标定
PROBE_THRESHOLD = 0.60
#: 需要多渲染几个状态变体的界面（小地图/指南针随朝向与位置变化）
VARIANTS: dict[str, int] = {"world": 4, "interact_prompt": 3, "main_menu": 2}
#: 锚点在自家界面变体上的最低命中率，低于此值说明它是"动态区域"，不能当锚点
MIN_OWN_HIT_RATE = 0.6
#: 带这个 tag 的边是 `'*'` 上下文返回边：真实落点是"打开我的那个界面"，不是固定 world。
STAR_BACK_TAG = "star_back"
#: 返回边的额外代价：必须高于普通主动边（1.0），否则规划器会拿"返回"当捷径；
#: 又要低于 PASSIVE_COST_FLOOR(3.0)，否则真的需要返回时反而规划不出来。
STAR_BACK_COST_EXTRA = 0.5
#: 这些动作名不是点击而是"自然推进"，落成自环等待边，供 advance_edge 使用
AUTO_ACTION_NAMES = {"auto", "wait", "auto_advance", "tick"}

#: 被动转移边：{screen_id: [(动作名, 目标, cost, kind, extra)]}
PASSIVE_EDGES: dict[str, list[dict[str, Any]]] = {
    "loading": [
        {"name": "arrive_world", "target": "world", "cost": 0.4},
        {"name": "arrive_main_menu", "target": "main_menu", "cost": 0.5},
        {"name": "arrive_dialog", "target": "dialog", "cost": 0.6},
        {"name": "arrive_battle", "target": "battle", "cost": 0.6},
        {"name": "arrive_story_complete", "target": "story_complete", "cost": 0.7},
        {"name": "arrive_daily_training", "target": "daily_training", "cost": 0.7},
        {"name": "arrive_stamina_farm", "target": "stamina_farm", "cost": 0.7},
    ],
    "dialog": [
        {"name": "finish_to_world", "target": "world", "cost": 0.5, "kind": "click_ratio",
         "ratio": [0.42, 0.68, 0.58, 0.74]},
        {"name": "to_cutscene", "target": "cutscene", "cost": 0.6},
        {"name": "to_battle", "target": "battle", "cost": 0.7},
    ],
    "cutscene": [
        {"name": "to_dialog", "target": "dialog", "cost": 0.6},
        {"name": "to_world", "target": "world", "cost": 0.5},
        {"name": "to_battle", "target": "battle", "cost": 0.7},
    ],
    "battle": [{"name": "win", "target": "battle_victory", "cost": 0.4}],
    "battle_victory": [
        {"name": "to_dialog", "target": "dialog", "cost": 0.5, "kind": "click_ratio",
         "ratio": [0.45, 0.5, 0.55, 0.6]},
        {"name": "to_story_complete", "target": "story_complete", "cost": 0.6, "kind": "click_ratio",
         "ratio": [0.45, 0.5, 0.55, 0.6]},
        {"name": "to_chest_reward", "target": "chest_reward", "cost": 0.6},
    ],
    "story_complete": [
        {"name": "next_chapter_dialog", "target": "dialog", "cost": 0.5, "kind": "click_ratio",
         "ratio": [0.45, 0.5, 0.55, 0.6]},
        {"name": "to_loading", "target": "loading", "cost": 0.6},
    ],
    "interact_prompt": [
        {"name": "open_chest", "target": "chest_reward", "cost": 0.3},
        {"name": "start_dialog", "target": "dialog", "cost": 0.4},
        {"name": "start_battle", "target": "battle", "cost": 0.5},
        {"name": "harvest", "target": "reward_popup", "cost": 0.3},
        {"name": "back_to_world", "target": "world", "cost": 0.2},
    ],
    "world": [
        {"name": "encounter_battle", "target": "battle", "cost": 0.8},
        {"name": "open_chest", "target": "chest_reward", "cost": 0.6},
        {"name": "start_dialog", "target": "dialog", "cost": 0.7},
        {"name": "to_interact_prompt", "target": "interact_prompt", "cost": 0.2},
    ],
    "chest_reward": [{"name": "close_to_world", "target": "world", "cost": 0.2}],
    "reward_popup": [
        {"name": "back_to_phone_menu", "target": "phone_menu", "cost": 0.3},
        {"name": "back_to_world", "target": "world", "cost": 0.4},
        {"name": "back_to_mail", "target": "mail", "cost": 0.4},
        {"name": "back_to_assign", "target": "assign", "cost": 0.4},
        {"name": "back_to_sign_in", "target": "sign_in", "cost": 0.4},
        {"name": "back_to_daily_training", "target": "daily_training", "cost": 0.4},
    ],
    "daily_reward": [
        {"name": "back_to_daily_training", "target": "daily_training", "cost": 0.2},
        {"name": "back_to_world", "target": "world", "cost": 0.5},
    ],
    "popup": [
        {"name": "dismiss_to_world", "target": "world", "cost": 0.4, "kind": "click_point",
         "point": [1795, 135]},
        {"name": "dismiss_to_main_menu", "target": "main_menu", "cost": 0.5, "kind": "click_point",
         "point": [1795, 135]},
        {"name": "dismiss_to_phone_menu", "target": "phone_menu", "cost": 0.5, "kind": "click_point",
         "point": [1795, 135]},
    ],
    "network_error": [{"name": "reconnect_loading", "target": "loading", "cost": 0.2}],
    "esc_menu": [
        {"name": "to_main_menu", "target": "main_menu", "cost": 0.6},
        {"name": "to_world", "target": "world", "cost": 0.6},
    ],
    "main_menu": [{"name": "enter_world", "target": "world", "cost": 0.5, "kind": "key", "key": "w"}],
    "phone_menu": [
        {"name": "manual_open_guide", "target": "guide_page", "cost": 5.0,
         "kind": "wait", "tags": ["manual_only"]},
    ],
    "login": [{"name": "to_loading", "target": "loading", "cost": 0.3}],
}

#: 关键词（OCR 命中加分）与排斥词。
#: 注意优先使用**状态无关**的文字：面板标题在"领取前/领取后"两种视觉状态下不变，
#: 而按钮文字会变（一键领取 -> 已领取），只靠按钮文字会在状态切换后认不出界面。
KEYWORDS: dict[str, list[str]] = {
    "login": ["星穹铁道", "开始游戏"],
    "loading": ["加载中", "载入"],
    "main_menu": ["进行中", "开始探索", "W移动"],
    "world": ["交互", "宝箱", "采集"],
    "interact_prompt": ["开启宝箱", "继续任务", "采集", "对话"],
    "dialog": ["自动", "加速"],
    "cutscene": ["跳过"],
    "battle": ["回合", "自动战斗"],
    "battle_victory": ["战斗胜利", "点击空白处继续"],
    "story_complete": ["章节完成"],
    "phone_menu": ["每日实训", "邮件", "派遣", "签到", "商城"],
    "daily_training": ["每日实训", "活跃度", "领取奖励"],
    "daily_reward": ["获得", "确认"],
    "mail": ["邮件", "一键领取", "未读"],
    "assign": ["派遣委托", "派遣", "一键领取", "一键派遣", "已领取", "已派遣", "派遣中"],
    "sign_in": ["签到", "每日签到", "已签到"],
    "map": ["星轨航图", "传送", "雅利洛"],
    "chest_reward": ["宝箱", "获得"],
    "reward_popup": ["获得", "确认"],
    "popup": ["公告", "活动", "知道了"],
    "network_error": ["网络连接中断", "重新连接"],
    "esc_menu": ["设置", "图鉴", "退出游戏"],
    "stamina_farm": ["挑战", "开拓力"],
}
EXCLUDE_KEYWORDS: dict[str, list[str]] = {
    # "战斗胜利" 与 "战斗" 文本高度重叠，必须互斥，否则两个界面会同时高分
    "battle": ["战斗胜利", "点击空白处继续"],
    "world": ["每日实训", "活跃度"],
    "main_menu": ["每日实训"],
    "daily_training": ["邮件", "签到", "派遣委托"],
    "phone_menu": ["活跃度"],
    # 面板族共用骨架，模板会互相误命中；用各自标题/状态文字互斥是最可靠的判据
    "mail": ["派遣委托", "派遣中", "已派遣", "活跃度", "每日实训", "每日签到"],
    "assign": ["未读邮件", "活跃度", "每日实训", "每日签到", "收件箱"],
    "sign_in": ["派遣委托", "派遣中", "活跃度", "未读邮件"],
    "daily_reward": ["派遣委托", "未读邮件"],
}
OVERLAYS = {"popup", "network_error", "interact_prompt"}
#: 叠加在画面上、但**不该被关掉**的层：它是交互入口（按 F / 点按钮），不是遮挡。
NON_DISMISS_OVERLAYS = {"interact_prompt"}
NON_ACTIONABLE = {"loading", "unknown"}
WORLD_TAGS = {"world": ["world"], "interact_prompt": ["world"], "chest_reward": ["world"]}
#: 限定 OCR ROI，避免整屏 OCR（慢 3~10 倍）
OCR_REGIONS: dict[str, list[list[int]]] = {
    "daily_training": [[1330, 130, 320, 70], [180, 220, 1500, 600]],
    "mail": [[140, 120, 900, 700]],
    "stamina_farm": [[1000, 200, 700, 400]],
    "dialog": [[260, 700, 1500, 340]],
    "main_menu": [[30, 870, 420, 80]],
    "battle": [[860, 30, 220, 60]],
    # 手机菜单下的各个面板共用同一套骨架（标题条 + 返回按钮像素完全相同），
    # 只能靠标题文字区分，因此必须给标题区一个廉价 OCR ROI
    "assign": [[100, 40, 600, 110]],
    "sign_in": [[100, 40, 600, 110]],
    "phone_menu": [[1280, 120, 620, 120]],
    "map": [[120, 40, 400, 90]],
    "esc_menu": [[120, 60, 500, 110]],
    "chest_reward": [[600, 120, 700, 110]],
    "reward_popup": [[600, 120, 700, 110]],
    "daily_reward": [[120, 40, 600, 110]],
    "network_error": [[600, 300, 700, 140]],
    "story_complete": [[500, 150, 900, 140]],
    "battle_victory": [[500, 150, 900, 140]],
    "login": [[600, 200, 700, 140]],
    "cutscene": [[1500, 60, 350, 100]],
    "loading": [[600, 900, 700, 90]],
    "world": [[300, 20, 700, 60]],
    "interact_prompt": [[1400, 760, 480, 120]],
}
#: 锚点权重：判别力强的锚点给高权重
ANCHOR_WEIGHT: dict[str, float] = {"title": 1.0, "button": 0.95, "text": 0.8, "icon": 0.7}

OCR_SEMANTIC_GROUPS: dict[str, list[list[str]]] = {
    "login": [
        ["星穹铁道", "开始游戏"],
        ["星穹铁道", "登录"],
        ["开始游戏", "登录"],
    ],
    "main_menu": [
        ["开始探索", "副本挑战"],
        ["开始探索", "手机", "地图"],
        ["星穹铁道", "开始探索"],
        ["主线已全部完成", "开始探索"],
    ],
    "phone_menu": [
        ["指南", "导航", "任务"],
        ["短信", "跃迁", "角色"],
        ["商店", "好友", "委托"],
    ],
    "daily_training": [
        ["每日实训", "活跃度"],
        ["每日实训", "领取奖励"],
        ["每日实训", "前往"],
    ],
    "mail": [
        ["邮件", "一键领取"],
        ["邮件", "全部领取"],
        ["邮件", "已领取"],
        ["邮件", "帕姆"],
        ["邮件", "系统"],
    ],
    "map": [
        ["星轨航图", "传送"],
        ["星轨航图", "导航"],
    ],
    "dialog": [
        ["Enter", "旁听"],
        ["自动", "加速"],
    ],
}
#: **位置受限**的 OCR 语义组：文本必须出现在该界面的 ocr_regions 内才算证据。
#: 什么时候需要它：同一个词在别的界面也出现（例：手机菜单里也有「旅情事记」按钮 x=1299），
#: 只按文本匹配会让两个界面同时点亮；限定区域后互不串台（round30 引入）。
OCR_SCOPED_GROUPS: dict[str, list[list[str]]] = {
    # 旅情事记页标题在左上（x~101），手机菜单里的同名按钮在右侧（x=1299）——靠位置区分
    "travel_stories": [["旅情事记"]],
    # 委托页标题在左上（x~100）。实测：标题区 ROI 上 4/4 委托帧读到「委托」、0/202 其它帧读到
    "assign": [["委托"]],
}

OCR_EXCLUDE_GROUPS: dict[str, list[list[str]]] = {
    "daily_training": [
        ["星际和平指南"],
    ],
    "main_menu": [
        ["背包", "光锥"],
        ["背包", "强化", "详情"],
        ["背包", "分解"],
    ],
    "stamina_farm": [
        ["背包", "光锥"],
        ["背包", "强化", "详情"],
        ["背包", "分解"],
    ],
}

#: 已验证的真实模板锚点；与 mock 锚点一起参与运行时融合。
REAL_ANCHORS: dict[str, dict[str, float]] = {
    # round17：把"索引里有、界面图上却没挂上"的真实模板全部接上（原来 14/27 是孤儿）。
    "world": {
        "real/world/poi_currency_wars": 1.0,
        "real/world/btn_phone_real": 1.0,
        "real/world/btn_map_real": 1.0,
        "real/world/btn_minimap_real": 1.0,
    },
    "interact_prompt": {"real/interact_prompt/btn_currency_wars": 1.0},
    "map": {"real/map/title_real": 1.0},
    "phone_menu": {
        "real/phone_menu/btn_tasks_real": 1.0,
        "real/phone_menu/btn_close_real": 1.0,
        "real/phone_menu/btn_travel_stories_real": 1.0,
    },
    "battle": {"real/battle/wave_counter": 1.0},
    # round29：ESC 菜单标题（正样本 0.9934~1.0 / 负样本最高 0.5457，窗口 0.4477）
    "esc_menu": {"real/esc_menu/title_real": 1.0},
    # 真实标题屏（登录界面）：只有 mock 锚点时真实画面必然落 unknown/world（G8）。
    "login": {"real/login/icon_update_real": 1.0, "real/login/icon_logout_real": 1.0},
    # G12：界面标题文字是天然排他锚点（实测自有帧 0.9993~1.0，其它界面最高 0.358）。
    "mail": {"real/mail/title_real": 1.0},
    # round31：委托页(assign)真实标题锚点（正样本 0.997~1.0 / 负样本最高 0.511，窗口 0.486）
    "assign": {"real/assign/title_real": 1.0},
    "daily_training": {"real/daily_training/title_real": 1.0},
    "daily_reward": {"real/daily_reward/title_real": 1.0},
}

#: 已在真实窗口验证过的主动边；不参与 mock 判别力审计。
ACTIVE_EXTRA_EDGES: dict[str, dict[str, dict[str, Any]]] = {
    "phone_menu": {
        "click_btn_tasks_real": {
            "target": "task_menu",
            "kind": "click_template",
            "template_id": "real/phone_menu/btn_tasks_real",
            "cost": 1.0,
        },
        "click_btn_travel_stories_real": {
            "target": "travel_stories",
            "kind": "click_template",
            "template_id": "real/phone_menu/btn_travel_stories_real",
            "cost": 1.0,
        },
    },
}


def real_screen_nodes() -> dict[str, dict[str, Any]]:
    return {
        "guide_page": {
            "cn_name": "星际和平指南",
            "anchors": {},
            "keywords": ["星际和平指南", "每日实训", "活跃度", "领取奖励"],
            "ocr_semantic_groups": [
                ["星际和平指南", "每日实训"],
                ["星际和平指南", "活跃度"],
                ["星际和平指南", "领取奖励"],
            ],
            "min_anchors": 1,
            "overlay": False,
            "dismiss": True,
            "actionable": False,
            "needs_ocr": True,
            "tags": [],
            "edges": {
                "manual_close": {
                    "target": "phone_menu",
                    "kind": "wait",
                    "wait": 0.5,
                    "cost": 5.0,
                    "passive": True,
                    "tags": ["manual_only"],
                },
            },
            "ocr_regions": [[0, 0, 1920, 1080]],
            "meta": {
                "real_only": True,
                "capture_only": True,
                "entry_verified": False,
            },
        },
        "travel_stories": {
            "cn_name": "旅情事记",
            "anchors": {
                "real/travel_stories/title_real": 1.0,
            },
            "keywords": ["旅情事记", "事件", "剧情", "回顾"],
            # 位置受限的语义组：标题「旅情事记」必须出现在左上标题区内。
            # 手机菜单里也有同名按钮（x=1299），不限定区域会让两个界面同时点亮。
            "ocr_scoped_groups": [["旅情事记"]],
            "min_anchors": 1,
            "overlay": False,
            "dismiss": True,
            "actionable": True,
            "tags": [],
            "edges": {
                "key_esc": {"target": "phone_menu", "kind": "key", "key": "esc", "cost": 1.1},
            },
            "ocr_regions": [[20, 20, 700, 120]],
            "needs_ocr": True,
            "meta": {"real_only": True, "capture_only": True, "entry_verified": False},
            "exclude_templates": [],
        },
        # 二次确认框（硬线相关）：画面上同时有「确认」与「取消」两个按钮时，
        # 它是**不可逆操作**的最后一道关（例：删除邮件确认框）。
        # 识别成独立界面，任务层才能明确地「点取消」而不是误点确认。
        "confirm_dialog": {
            "cn_name": "二次确认框",
            "anchors": {
                "real/confirm_dialog/title_real": 1.0,
                "real/confirm_dialog/btn_cancel_real": 1.0,
            },
            "keywords": ["提示", "确定要删除", "确认", "取消"],
            # 位置受限：取消/确认两个键都必须落在弹窗按钮区。
            "ocr_scoped_groups": [["取消", "确认"]],
            "min_anchors": 1,
            "overlay": True,
            "dismiss": True,
            "actionable": True,
            "tags": ["confirm_dialog"],
            "edges": {
                "click_btn_cancel_real": {
                    "target": "mail",
                    "kind": "click_template",
                    "template_id": "real/confirm_dialog/btn_cancel_real",
                    "cost": 0.4,
                },
            },
            "ocr_regions": [[700, 630, 560, 90]],
            "needs_ocr": True,
            "meta": {"real_only": True, "capture_only": True, "entry_verified": False},
            "exclude_templates": [],
        },
        "task_menu": {
            "cn_name": "任务",
            "anchors": {
                "real/task_menu/title_real": 1.0,
                "real/task_menu/tab_01_selected_real": 1.0,
                "real/task_menu/tab_02_selected_real": 1.0,
                "real/task_menu/tab_03_selected_real": 1.0,
                "real/task_menu/tab_04_selected_real": 1.0,
            },
            "keywords": ["任务", "全部任务", "开拓任务", "开拓续闻", "同行任务", "冒险任务"],
            "ocr_semantic_groups": [
                ["任务", "全部任务"],
                ["任务", "开拓任务"],
                ["任务", "开拓续闻"],
                ["任务", "同行任务"],
                ["任务", "冒险任务"],
            ],
            "min_anchors": 1,
            "overlay": False,
            "dismiss": True,
            "actionable": True,
            "tags": [],
            "edges": {
                "key_esc": {"target": "phone_menu", "kind": "key", "key": "esc", "cost": 1.1},
            },
            "ocr_regions": [[20, 20, 700, 120], [700, 0, 600, 120]],
            "needs_ocr": True,
            "meta": {
                "real_only": True,
                "entry_verified": "iteration130",
                "daily_training_entry_verified": False,
            },
        },
    }


def _registered_anchors(screens: dict[str, Any], owner: dict[str, str]) -> dict[str, set[str]]:
    """模板 id -> 把它登记为锚点的界面集合（共享 HUD 的模板会有多个）。"""
    reg: dict[str, set[str]] = {tid: set() for tid in owner}
    for sid, node in screens.items():
        for tid in (node.get("anchors") or {}):
            reg.setdefault(tid, set()).add(sid)
    return reg


def audit_discriminativeness(screens: dict[str, Any], threshold: float | None = None,
                             max_foreign: int = 3, verbose: bool = True,
                             strong: float = 0.90) -> dict[str, Any]:
    """跨界面实测每个锚点的判别力，产出三件事：

    1. **IDF 式软降权**：权重 *= 1/(1+在别的界面命中数)，下限 0.15。
       共享骨架的锚点自然失去话语权，但不像硬剪枝那样把界面清空。
    2. **自动派生排斥锚点**（exclude_templates）：world / main_menu / interact_prompt
       共享同一套 HUD，公共锚点互相命中无法区分；但各自都有"独有锚点"。
       于是让每个界面排斥"与它共享骨架的其他界面的独有锚点"——靠反证区分界面族。
       （第一版用硬剪枝，结果 world 的锚点被清空，这是实测暴露的过度剪枝问题。）
    3. **硬剔除**：只有在极多界面（>max_foreign）都命中的锚点才删掉
       （实测 mail/assign/sign_in/daily_training 的 title、btn_back 互相 score=1.000）。
    """
    from astralpilot.core.types import Frame
    from astralpilot.perception.assets import AssetStore
    from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
    from mockgame.env import MockHSREnv

    # 审计必须用**运行时口径**：阈值取自 Config，且逐模板阈值交给 matcher 自己决定。
    # 曾用固定 0.88 审计、而运行时按模板阈值低到 0.79 也接受，导致
    # battle/bar_enemy_hp 在 world 帧上的误命中对审计"不可见"→ 不降权 →
    # 单个 0.798 的弱命中(0.559) 打败 world 五个 1.000 锚点(0.459)，world 被判成 battle。
    from astralpilot.core.config import Config

    mthr = float(Config.load().get("perception.template.default_threshold", 0.82))         if threshold is None else float(threshold)
    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    store = AssetStore(namespaces=("mock",))
    store.load_index(force=True)

    # 每个界面渲染**多个状态变体**：world 族的小地图/指南针会随朝向与位置变化，
    # 单帧审计会漏掉两类致命问题（实测各踩一次）：
    #   1. map/warp4 在"转过视角的 world 帧"上以 0.817 误命中（小地图传送点像地图图标）
    #      → map=0.572 > world=0.519，world 被判成 map，机器人连点 109 次地图返回键；
    #   2. world/icon_minimap、world/bar_compass 本身是**动态区域**，转向后就不匹配了，
    #      当锚点等于给识别埋雷。
    frames: dict[str, list] = {}
    for sid in screens:
        if sid == "unknown":
            continue
        try:
            env.force_screen(sid)
            imgs = [env.render()]
            w = getattr(env, "world", None)
            for k in range(VARIANTS.get(sid, 0)):
                if w is None:
                    break
                w.heading = (w.heading + 37.0 * (k + 1)) % 360.0
                w.px += 2.5 * (k + 1)
                w.py -= 1.8 * (k + 1)
                imgs.append(env.render())
            frames[sid] = imgs
        except Exception:  # noqa: BLE001
            continue

    owner: dict[str, str] = {}
    for sid, node in screens.items():
        for tid in (node.get("anchors") or {}):
            owner.setdefault(tid, sid)

    # 1) 实测每个锚点在各界面上的命中情况
    # 同一模板可能被多个界面登记为锚点（共享 HUD），这些界面不算"外来"
    # 1a) 用探测阈值实测每个模板在每个界面帧上的最高分
    probe = TemplateMatcher(store, MatcherConfig(default_threshold=PROBE_THRESHOLD, use_pyramid=True))
    registered = _registered_anchors(screens, owner)
    scores: dict[str, dict[str, float]] = {}
    own_rate: dict[str, float] = {}
    base_thr: dict[str, float] = {}
    low_var: list[str] = []
    for tid in sorted(owner):
        try:
            asset = store.get(tid)
            store.ensure_loaded(asset)
        except Exception:  # noqa: BLE001
            scores[tid] = {}
            continue
        if asset.gray is not None and float(asset.gray.std()) < 6.0:
            low_var.append(tid)
        base_thr[tid] = float(getattr(asset, "threshold", 0.0) or mthr)
        per: dict[str, float] = {}      # sid -> 该界面所有变体里的最高分
        own_hits: dict[str, float] = {}  # sid -> 自家变体命中率
        for sid, imgs in frames.items():
            best, hit = 0.0, 0
            for img in imgs:
                hits = probe.match_one(Frame(image=img, seq=1, source="audit"), tid,
                                       threshold=PROBE_THRESHOLD) or []
                if hits:
                    hit += 1
                    best = max(best, max(float(h.score) for h in hits))
            if best > 0.0:
                per[sid] = best
            own_hits[sid] = hit / max(1, len(imgs))
        own_rate[tid] = max([own_hits[s] for s in (registered.get(tid) or {owner[tid]})
                             if s in own_hits] or [0.0])
        scores[tid] = per

    # 1b) 标定逐模板阈值：卡在"外来界面最高分 + margin"与"自家界面最低分 - margin"之间。
    #     能用阈值分开的就分开（保住锚点），分不开的才交给 IDF 降权/硬剔除。
    calibrated: dict[str, float] = {}
    unresolvable: list[str] = []
    for tid, per in scores.items():
        regs = registered.get(tid) or {owner[tid]}
        own = [sc for sid, sc in per.items() if sid in regs]
        foreign = [sc for sid, sc in per.items() if sid not in regs]
        if not foreign:
            continue
        need = max(foreign) + 0.03
        cap = (min(own) - 0.02) if own else 0.97
        base = base_thr.get(tid, mthr)
        if need <= min(cap, 0.97):
            thr = round(min(max(need, base), cap), 3)
            if thr > base + 1e-6:
                calibrated[tid] = thr
        else:
            unresolvable.append(tid)
    if calibrated:
        thr_path = store.root / "thresholds.yaml"
        prev: dict[str, float] = {}
        if thr_path.exists():
            try:
                with open(thr_path, "r", encoding="utf-8") as fh:
                    prev = (yaml.safe_load(fh) or {}).get("thresholds") or {}
            except Exception:  # noqa: BLE001
                prev = {}
        prev.update(calibrated)
        with open(thr_path, "w", encoding="utf-8") as fh:
            print("# 由 scripts/build_screen_graph.py 的判别力审计实测生成，请勿手工编辑。", file=fh)
            print("# 每条 = 该模板能把自家界面与外来界面分开的最低匹配分。", file=fh)
            print("thresholds:", file=fh)
            for tid in sorted(prev):
                print(f"  {tid}: {prev[tid]}", file=fh)
        # 让本次审计后续步骤也用标定后的阈值
        for tid, thr in calibrated.items():
            try:
                store.get(tid).threshold = thr
            except Exception:  # noqa: BLE001
                pass
    eff_thr = {tid: calibrated.get(tid, base_thr.get(tid, mthr)) for tid in scores}
    fires = {tid: {sid for sid, sc in per.items() if sc >= eff_thr[tid]} for tid, per in scores.items()}
    fire_score = {(tid, sid): sc for tid, per in scores.items() for sid, sc in per.items()
                  if sc >= eff_thr[tid]}

    pruned: dict[str, list[str]] = {}
    dynamic: dict[str, list[str]] = {}
    reweighted = 0
    needs_ocr_screens: list[str] = []
    for sid, node in screens.items():
        anchors = node.get("anchors") or {}
        shared = False
        for tid in list(anchors):
            if tid.startswith("real/"):
                continue  # mock 审计无法加载真实模板，不能据此判为动态或误命中
            # 自家界面的**状态变体**上都匹配不稳 → 动态区域（小地图/指南针），不是锚点。
            # 只对真的渲染了多变体的界面生效：dialog/cutscene/daily_training 在 sandbox 里
            # force_screen 出来的画面本就不完整，单帧未命中不代表模板是动态的
            # （第一版无条件套用，误杀了 14 个静态锚点，含 dialog/box_main）。
            if sid in VARIANTS and own_rate.get(tid, 1.0) < MIN_OWN_HIT_RATE:
                dynamic.setdefault(tid, []).append(sid)
                anchors.pop(tid, None)
                continue
            foreign = sorted(fires.get(tid, set()) - {sid})
            if foreign:
                shared = True
            if len(foreign) > max_foreign:
                pruned.setdefault(tid, foreign)
                anchors.pop(tid, None)
                continue
            idf = 1.0 / (1.0 + len(foreign))
            new_w = round(max(0.15, float(anchors[tid]) * max(idf, 0.25)), 4)
            if abs(new_w - float(anchors[tid])) > 1e-6:
                reweighted += 1
            anchors[tid] = new_w
        node["anchors"] = anchors
        # 共享骨架的界面族：模板证据不可信，必须每帧读标题 ROI 做文字判别
        if shared and sid != "unknown":
            node["needs_ocr"] = True
            needs_ocr_screens.append(sid)
            if not node.get("ocr_regions"):
                node["ocr_regions"] = [[100, 40, 800, 110]]

    # 2) 自动派生排斥锚点
    # 只有"强命中且仅在自己的界面上出现"的锚点才有资格当排斥锚点。
    # 弱命中（阈值边缘）既不该降权到零，也不该拿来否决别的界面。
    strong_only: dict[str, set[str]] = {
        tid: {sid for sid in hit if fire_score.get((tid, sid), 0.0) >= strong}
        for tid, hit in fires.items()
    }
    unique_of: dict[str, list[str]] = {sid: [] for sid in screens}
    for tid, hit in strong_only.items():
        if len(fires[tid]) == 1 and len(hit) == 1:
            o = owner.get(tid)
            if o in unique_of:
                unique_of[o].append(tid)
    added_excl = 0
    for sid, node in screens.items():
        if sid == "unknown":
            continue
        my_tids = {t for t, o in owner.items() if o == sid}
        excl: list[str] = list(node.get("exclude_templates") or [])
        for other, ounique in unique_of.items():
            if other == sid or not ounique:
                continue
            other_tids = {t for t, o in owner.items() if o == other}
            if not (my_tids & other_tids):
                continue  # 不共享骨架，无需互斥
            for t in ounique[:2]:
                if t not in excl and t not in my_tids:
                    excl.append(t)
                    added_excl += 1
        node["exclude_templates"] = excl[:8]

    # 3) 自动派生 required_anchors：某界面有一个"只在它自己出现、且在所有状态变体上都命中"
    #    的标题锚点时，就把它设为必要条件。这样别的界面即使有零星误命中也顶不掉它，
    #    反过来它也顶不掉别人（实测 world 帧上 map/warp4=0.817 误命中，把 world 判成 map，
    #    然后 hint 收窄候选集，连续 122 帧锁死在 map）。
    required_added: list[str] = []
    for sid, node in screens.items():
        if sid == "unknown" or node.get("required_anchors"):
            continue
        for tid in list(node.get("anchors") or {}):
            if not tid.endswith("/title"):
                continue
            if fires.get(tid) != {sid} or own_rate.get(tid, 0.0) < 0.999:
                continue
            node["required_anchors"] = [tid]
            required_added.append(f"{sid}:{tid.split('/')[-2]}")
            break

    # 3b) 真实渲染也要能过"必需锚点"这道闸：把该界面已验证的真实锚点也登记进去。
    #     融合层按命名空间分组判定（mock 组 / real 组，任一组整体命中即满足），
    #     否则真实画面会被"必需锚点缺失"一票否决（G8 实测）。
    for sid, node in screens.items():
        real_anchors = REAL_ANCHORS.get(sid) or {}
        if not real_anchors or not node.get("required_anchors"):
            continue
        for tid in real_anchors:
            if tid not in node["required_anchors"]:
                node["required_anchors"].append(tid)
            break

    empty = [sid for sid, n in screens.items() if not (n.get("anchors") or {}) and sid != "unknown"]
    if verbose:
        print(f"[audit] 实测 {len(owner)} 个锚点 x {len(frames)} 个界面渲染帧"
              f"（探测阈值={PROBE_THRESHOLD}，运行时口径={mthr}+逐模板阈值）")
        print(f"[audit] 标定逐模板阈值 {len(calibrated)} 条（写入 assets/templates/thresholds.yaml）；"
              f"阈值无法分开、只能靠降权/剔除的 {len(unresolvable)} 个: {unresolvable[:6]}")
        print(f"[audit] 硬剔除 {len(pruned)} 个（在 >{max_foreign} 个界面命中）；"
              f"软降权 {reweighted} 个；新增排斥锚点 {added_excl} 条")
        print(f"[audit] 自动设为必要锚点(标题唯一且全变体命中) {len(required_added)} 个: {required_added}")
        print(f"[audit] 判为动态区域、撤销锚点资格 {len(dynamic)} 个（自家变体命中率 <"
              f"{MIN_OWN_HIT_RATE:.0%}）: {sorted(dynamic)[:8]}")
        for tid, bad in sorted(pruned.items(), key=lambda kv: -len(kv[1]))[:10]:
            print(f"        剔除 {tid:<40} 误命中 {len(bad)} 个界面: {bad[:5]}")
        for sid in ("world", "main_menu", "interact_prompt", "mail", "assign", "dialog"):
            n = screens.get(sid)
            if n:
                print(f"        {sid:<16} anchors={n.get('anchors')}")
                print(f"        {'':<16} exclude={[t.split('/')[-1] for t in n.get('exclude_templates', [])]}")
        if low_var:
            print(f"[audit] 零方差模板 {len(low_var)} 个（匹配器已自动改用 SQDIFF）: {low_var[:4]}")
        if needs_ocr_screens:
            print(f"[audit] 标记 needs_ocr（共享骨架，须每帧读标题 ROI）: {needs_ocr_screens}")
        if empty:
            print(f"[audit][warn] 仍无锚点的界面: {empty}（将完全依赖 OCR 关键词）")
    return {"pruned_anchors": sum(len(v) for v in pruned.values()), "pruned_ids": sorted(pruned),
            "reweighted": reweighted, "exclude_added": added_excl,
            "needs_ocr_screens": needs_ocr_screens,
            "low_variance": low_var, "frames_audited": len(frames), "empty_anchor_screens": empty}


def derive_edges(sid: str, spec: Any, anchors: list[Any]) -> dict[str, Any]:
    """从 spec.goto 自动派生边。"""
    by_tail: dict[str, Any] = {}
    for a in anchors:
        tail = a.template_id.rsplit("/", 1)[-1]
        by_tail.setdefault(tail, a)
    edges: dict[str, Any] = {}
    for name, target in (getattr(spec, "goto", {}) or {}).items():
        t = TARGET_ALIAS.get(target, target) if target in TARGET_ALIAS else target
        if not t:
            # '*': 上下文相关转移，仍要给出可执行的主动动作
            if name in AUTO_ACTION_NAMES or name.startswith("auto"):
                edges[name] = {"target": sid, "kind": "wait", "wait": 0.6, "cost": 0.3}
            elif name.startswith("key_"):
                edges[name] = {"target": STAR_DEFAULT_TARGET, "kind": "key",
                               "key": name[len("key_") :], "cost": 1.1,
                               "tags": [STAR_BACK_TAG]}
            elif name.startswith("click_"):
                tail = name[len("click_") :]
                a = by_tail.get(tail)
                if a is None and tail:
                    cand = [k for k in by_tail if tail in k or k.endswith(tail)]
                    a = by_tail[cand[0]] if cand else None
                if a is not None:
                    edges[name] = {"target": STAR_DEFAULT_TARGET, "kind": "click_template",
                                   "template_id": a.template_id, "cost": 1.0,
                                   "tags": [STAR_BACK_TAG]}
                else:
                    edges[name] = {"target": STAR_DEFAULT_TARGET, "kind": "click_ratio",
                                   "ratio": [0.45, 0.5, 0.55, 0.6], "cost": 1.0,
                                   "tags": [STAR_BACK_TAG]}
            else:
                edges[name] = {"target": sid, "kind": "wait", "wait": 0.6, "cost": 0.4}
            continue
        if name.startswith("click_"):
            tail = name[len("click_") :]
            a = by_tail.get(tail)
            if a is None:  # 前缀模糊匹配（click_option -> btn_option1）
                cand = [k for k in by_tail if tail in k or k.endswith(tail)]
                a = by_tail[cand[0]] if cand else None
            if a is not None:
                edges[name] = {"target": t, "kind": "click_template", "template_id": a.template_id,
                               "cost": 1.0}
            else:
                btn = next((x for x in anchors if x.kind == "button"), None)
                if btn is not None:
                    r = btn.rect
                    edges[name] = {"target": t, "kind": "click_ratio",
                                   "ratio": [round(r.x / 1920, 4), round(r.y / 1080, 4),
                                             round(r.x2 / 1920, 4), round(r.y2 / 1080, 4)],
                                   "cost": 1.2}
                else:
                    edges[name] = {"target": t, "kind": "click_ratio",
                                   "ratio": [0.45, 0.5, 0.55, 0.6], "cost": 1.5}
        elif name.startswith("key_"):
            edges[name] = {"target": t, "kind": "key", "key": name[len("key_") :], "cost": 1.1}
        else:
            edges[name] = {"target": t, "kind": "wait", "wait": 0.6, "cost": 0.8, "passive": True}
    return edges


def build(namespace: str = "mock") -> dict[str, Any]:
    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0)
    specs = env.specs
    screens: dict[str, Any] = {}
    dropped: list[str] = []
    for sid, spec in specs.items():
        raw_anchors = list(getattr(spec, "anchors", []) or [])
        # 只保留真的有 PNG 文件的锚点：specs 里登记的锚点可能未被导出
        # （实测有 mock/dialog/btn_option3、mock/map/warp7~8 三个缺失），
        # 留在图里会让识别层每次都对不存在的模板做无谓匹配。
        anchors = []
        for a in raw_anchors:
            if (ASSETS_DIR / "templates" / f"{a.template_id}.png").exists():
                anchors.append(a)
            else:
                dropped.append(a.template_id)
        aweights: dict[str, float] = {}
        for a in anchors:
            aweights[a.template_id] = ANCHOR_WEIGHT.get(getattr(a, "kind", "icon"), 0.8)
        aweights.update(REAL_ANCHORS.get(sid, {}))
        edges = derive_edges(sid, spec, anchors)
        # 为 back/close/confirm/continue 类按钮额外生成**比例坐标边**：
        # 这些按钮的模板常因"跨界面完全相同"被判别力审计剪枝，剪掉后界面就没有退出边，
        # 规划器会落到"无可用动作"死等（实测 mail 领取后卡 31 步）。比例边不依赖模板。
        for a in anchors:
            tail = a.template_id.rsplit("/", 1)[-1]
            if not tail.startswith(("btn_back", "btn_close", "btn_confirm", "btn_continue")):
                continue
            src_edge = edges.get(f"click_{tail}")
            target = src_edge["target"] if src_edge else None
            if target is None:
                continue
            r = a.rect
            edges[f"ratio_{tail}"] = {
                "target": target, "kind": "click_ratio",
                "ratio": [round(r.x / 1920, 4), round(r.y / 1080, 4),
                          round(r.x2 / 1920, 4), round(r.y2 / 1080, 4)],
                "cost": 1.1,
            }
        for extra in PASSIVE_EDGES.get(sid, []):
            e: dict[str, Any] = {"target": extra["target"], "kind": extra.get("kind", "wait"),
                                 "cost": extra.get("cost", 0.5), "passive": True,
                                 "tags": list(extra.get("tags") or [])}
            if e["kind"] == "wait":
                e["wait"] = extra.get("wait", 0.6)
            if "ratio" in extra:
                e["ratio"] = extra["ratio"]
                e["kind"] = "click_ratio"
                e.pop("wait", None)
            if "point" in extra:
                e["point"] = extra["point"]
                e["kind"] = "click_point"
                e.pop("wait", None)
            if "key" in extra:
                e["key"] = extra["key"]
                e["kind"] = "key"
                e.pop("wait", None)
            if "template_id" in extra:
                e["template_id"] = extra["template_id"]
                e["kind"] = "click_template"
                e.pop("wait", None)
            edges.setdefault(extra["name"], e)
        for name, extra in ACTIVE_EXTRA_EDGES.get(sid, {}).items():
            edges.setdefault(name, dict(extra))
        # 文本兜底边：模板失效（游戏改版）时仍能靠 OCR 点击
        for a in anchors:
            if a.kind == "button" and getattr(a, "text", ""):
                goto = (getattr(spec, "goto", {}) or {}).get(f"click_{a.template_id.rsplit('/',1)[-1]}")
                if goto and goto in specs:
                    edges.setdefault(f"text_{a.template_id.rsplit('/',1)[-1]}", {
                        "target": goto, "kind": "click_template", "requires_text": [a.text],
                        "cost": 1.3, "min_confidence": 0.0})
        node: dict[str, Any] = {
            "cn_name": getattr(spec, "cn_name", sid),
            "anchors": aweights,
            "keywords": KEYWORDS.get(sid, list(getattr(spec, "keywords", []) or [])),
            "min_anchors": 1,
            "overlay": sid in OVERLAYS,
            "dismiss": sid not in NON_DISMISS_OVERLAYS,
            "actionable": sid not in NON_ACTIONABLE,
            "tags": WORLD_TAGS.get(sid, []),
            "edges": edges,
        }
        if sid in EXCLUDE_KEYWORDS:
            node["exclude_keywords"] = EXCLUDE_KEYWORDS[sid]
        if sid in OCR_SEMANTIC_GROUPS:
            node["ocr_semantic_groups"] = OCR_SEMANTIC_GROUPS[sid]
        if sid in OCR_SCOPED_GROUPS:
            node["ocr_scoped_groups"] = OCR_SCOPED_GROUPS[sid]
        if sid in OCR_EXCLUDE_GROUPS:
            node["ocr_exclude_groups"] = OCR_EXCLUDE_GROUPS[sid]
        if sid in OCR_REGIONS:
            node["ocr_regions"] = OCR_REGIONS[sid]
        if sid == "unknown":
            node.update(anchors={}, min_anchors=99, actionable=False, tags=["fallback"], edges={})
        screens[sid] = node
    screens.update(real_screen_nodes())
    if dropped:
        print(f"[warn] 跳过 {len(dropped)} 个未导出 PNG 的锚点: {dropped[:8]}")
    n_back = expand_star_back(screens)
    if n_back:
        print(f"[info] 展开 {n_back} 条 '*' 返回边（落点=打开它的界面）")
    return screens


def expand_star_back(screens: dict[str, Any]) -> int:
    """把 `'*'` 返回边按"回到打开我的界面"展开成多条具体边。

    只给一个默认落点（world）是错的：esc_menu 从 main_menu 打开时，ESC/返回会回到
    main_menu。规划器按错误落点执行后会看到"计划与观测不一致"，若任务层再补一刀
    （曾在 main_menu 上按 ESC）就形成 main_menu↔esc_menu 死循环，实测三个任务 0% 达成。
    """
    parents: dict[str, set[str]] = {sid: set() for sid in screens}
    for src, node in screens.items():
        for e in node["edges"].values():
            if e.get("passive"):
                continue
            t = e.get("target")
            if t and t in parents and t != src:
                parents[t].add(src)
    added = 0
    for sid, node in screens.items():
        for name, e in list(node["edges"].items()):
            if STAR_BACK_TAG not in (e.get("tags") or []):
                continue
            for p in sorted(parents.get(sid, ())):
                if p == e.get("target") or p == sid:
                    continue
                alt = dict(e)
                alt["target"] = p
                alt["cost"] = round(float(e.get("cost", 1.0)) + STAR_BACK_COST_EXTRA, 3)
                node["edges"][f"{name}_to_{p}"] = alt
                added += 1
    return added


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--namespace", default="mock")
    ap.add_argument("--no-audit", action="store_true", help="跳过素材判别力审计")
    a = ap.parse_args()

    screens = build(a.namespace)
    audit: dict[str, Any] = {}
    if not a.no_audit:
        audit = audit_discriminativeness(screens)
        # 审计后可能出现"某界面锚点被清空"，此时必须靠关键词兜底，否则永远识别不出
        empty = [sid for sid, n in screens.items() if not (n.get("anchors") or {}) and sid != "unknown"]
        if empty:
            print(f"[warn] 审计后 {len(empty)} 个界面没有锚点，将完全依赖 OCR 关键词: {empty}")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# 自动生成，请勿手工编辑：python scripts/build_screen_graph.py\n"
        "# 来源：mockgame.env.specs（锚点/goto）+ 本脚本内的 PASSIVE_EDGES/KEYWORDS 设计\n"
        "#        + 素材判别力审计（自动剔除跨界面误命中的锚点）\n"
        "# passive=true 表示被动转移（对话结束、战斗胜利、加载完成等），\n"
        "# 缺了它们 dialog/battle/loading 会成为孤岛导致寻路失败。\n"
    )
    with open(out, "w", encoding="utf-8") as f:
        f.write(header)
        yaml.safe_dump({"screens": screens, "audit": audit}, f, allow_unicode=True,
                       sort_keys=False, width=120)
    print(f"[write] {out}（{len(screens)} 个界面）")

    g = ScreenGraph.from_yaml([out])
    st = g.stats()
    ids = [i for i in g.ids() if i != "unknown" and not g.get(i).overlay]
    unreachable: dict[str, list[str]] = {}
    for s in ids:
        bad = [t for t in ids if s != t and not g.reachable(s, t)]
        if bad:
            unreachable[s] = bad
    print(json.dumps({"nodes": st["nodes"], "edges": st["edges"], "passive_edges": st["passive_edges"],
                      "reachable_pairs": st["reachable_pairs"], "overlays": st["overlays"]},
                     ensure_ascii=False))
    if unreachable:
        print(f"[warn] {len(unreachable)} 个界面存在不可达目标：")
        for s, bad in list(unreachable.items())[:10]:
            print(f"   {s:>18} -> {bad[:8]}")
    else:
        print(f"[ok] {len(ids)} 个可导航界面两两可达（界面图强连通，叠加层/兜底节点除外）")

    # 关键业务路径验证
    checks = [("world", "sign_in"), ("world", "daily_training"), ("world", "mail"),
              ("dialog", "world"), ("battle", "world"), ("main_menu", "map"),
              ("loading", "world"), ("story_complete", "world"), ("chest_reward", "phone_menu"),
              ("battle_victory", "daily_training"), ("phone_menu", "task_menu"),
              ("task_menu", "phone_menu")]
    print("\n关键路径：")
    bad = 0
    for s, t in checks:
        try:
            p = g.path(s, t)
            print(f"  {s:>16} -> {t:<18} cost={g.distance(s,t):.2f} {'>'.join(p)}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"  {s:>16} -> {t:<18} FAIL {e}")

    # 锚点模板文件存在性：真实模板文件名带时间戳，必须通过素材索引解析。
    from astralpilot.perception.assets import AssetStore

    store = AssetStore(namespaces=("mock", "real"))
    store.load_index(force=True)
    missing = []
    for sid, node in g.nodes.items():
        for tid in node.anchor_ids():
            try:
                path = store.get(tid).path
            except Exception:  # noqa: BLE001
                missing.append(tid)
                continue
            if not path.exists():
                missing.append(tid)
    if missing:
        print(f"\n[warn] {len(missing)} 个锚点模板文件缺失，样例 {missing[:6]}")
    else:
        print("\n[ok] 全部锚点模板文件齐全")
    return 1 if (bad or unreachable) else 0


if __name__ == "__main__":
    raise SystemExit(main())
