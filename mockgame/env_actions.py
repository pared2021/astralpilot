"""动作分发 mixin：点击/按键/移动的命中测试与状态转移、对话树推进、战斗推进。"""

from __future__ import annotations

import math

from astralpilot.core.types import Action, ActionKind

from mockgame.dialogs import DialogNode, first_node
from mockgame.screens import AnchorInstance
from mockgame.world import Chest, Enemy, Harvest, Npc

# 奖励表（稀疏、真实进度信号）
R_CHEST = 5.0
R_KILL = 3.0
R_HARVEST = 1.0
R_DAILY_TASK = 2.0
R_DAILY_CLAIM = 6.0
R_MAIL = 3.0
R_ASSIGN = 2.0
R_SIGN = 2.0
R_DIALOG_NODE = 0.5
R_CHAPTER = 20.0
R_FARM = 4.0
R_INVALID = -0.2
R_STUCK = -0.5
R_POPUP_IGNORED = -0.1

BASE_DT = 0.1  # 每个 step 基础推进的虚拟秒

_DAILY_TASK_NAMES = ["完成1场战斗", "开启1个宝箱", "采集1份材料", "完成1次传送", "派遣1次委托"]
_CHAPTER_CAPTIONS = {
    1: "第一章 · 空间站黑塔 —— 防御闸口正在关闭……",
    2: "第二章 · 雅利洛-VI —— 永冬之地的风雪席卷而来……",
    3: "第三章 · 仙舟罗浮 —— 建木生发，决战时刻……",
}


class ActionsMixin:
    # ------------------------------------------------------------------ #
    # 命中测试与点击分发
    # ------------------------------------------------------------------ #
    def _miss(self, inst: AnchorInstance | None, where: str) -> float:
        """点击落点不是可操作按钮时的兜底：命中展示型锚点=查看（中性），空白=无效动作。"""
        if inst is not None and inst.kind in ("icon", "title", "text"):
            self._reason = f"查看{inst.label}"
            return 0.0
        self._reason = f"无效动作：{where}空白点击"
        return R_INVALID

    def _hit(self, x: int, y: int) -> AnchorInstance | None:
        for inst in reversed(self.layout):
            if inst.rect.contains(x, y):
                return inst
        return None

    def _handle_click(self, x: int, y: int, kind: ActionKind) -> float:
        inst = self._hit(x, y)
        s = self._screen
        if inst and not inst.enabled:
            self._reason = f"无效动作：{inst.label} 当前不可点击"
            return R_INVALID
        tid = inst.template_id if inst else ""
        short = tid.rsplit("/", 1)[1] if tid else ""
        # ---- 各界面分发 ---- #
        if s == "login":
            if short == "btn_start":
                self._start_loading("main_menu")
                self._reason = "点击开始游戏"
                return 0.0
            return self._miss(inst, "登录界面")
        if s == "loading":
            self._reason = "加载中，点击被忽略"
            return 0.0
        if s == "main_menu":
            if short == "btn_phone":
                self._goto("phone_menu", push=True); self._reason = "打开手机菜单"; return 0.0
            if short in ("btn_map", "icon_minimap"):
                self._goto("map", push=True); self._reason = "打开地图"; return 0.0
            if short == "btn_adventure":
                self._goto("world"); self._reason = "进入大世界"; return 0.0
            if short == "btn_farm":
                self._goto("stamina_farm"); self._reason = "进入体力刷本"; return 0.0
            if short == "text_tracker":
                self._goto("world"); self._reason = "点击任务追踪条，前往任务"; return 0.0
            return self._miss(inst, "主菜单")
        if s == "world":
            if tid == "mock/interact_prompt/btn_action":
                return self._do_interact()
            if short == "btn_phone":
                self._goto("phone_menu", push=True); self._reason = "打开手机菜单"; return 0.0
            if short == "btn_map":
                self._goto("map", push=True); self._reason = "打开地图"; return 0.0
            return self._miss(inst, "大世界")
        if s == "dialog":
            return self._dialog_click(inst)
        if s == "cutscene":
            if short == "btn_skip":
                self._reason = "跳过过场动画，进入战斗"
                self._start_battle("story", None)
                return 0.0
            self._reason = "过场动画播放中"
            return 0.0
        if s == "battle":
            if short == "btn_auto":
                self.battle["auto"] = not self.battle["auto"]
                self._reason = f"自动战斗：{'开' if self.battle['auto'] else '关'}"
                return 0.0
            if short.startswith("skill"):
                if self.battle and not self.battle["auto"]:
                    self._advance_round()
                    return 0.0
                self._reason = "自动战斗中，无需手动出招"
                return 0.0
            return self._miss(inst, "战斗界面")
        if s == "battle_victory":
            target = self._victory_return
            self._reason = f"离开战斗胜利界面 -> {target}"
            self._goto(target)
            return 0.0
        if s == "phone_menu":
            m = {"icon_daily": "daily_training", "icon_mail": "mail", "icon_assign": "assign",
                 "icon_sign": "sign_in", "icon_map": "map"}
            if short in m:
                self._goto(m[short]); self._reason = f"打开手机功能 {short}"; return 0.0
            if short == "icon_shop":
                self._overlays.add("popup")
                self.popup_title = "活动公告"
                self._reason = "商城促销弹窗"
                return 0.0
            return self._miss(inst, "手机菜单")
        if s == "daily_training":
            if short.startswith("btn_goto"):
                i = int(short[-1]) - 1
                self._start_loading("daily_training", post=("task", i))
                self._reason = f"前往完成实训任务{i + 1}"
                return 0.0
            if short == "btn_claim":
                self._goto("daily_reward"); self._reason = "进入实训奖励结算"; return 0.0
            if short == "btn_back":
                self._goto("phone_menu"); self._reason = "返回手机菜单"; return 0.0
            return self._miss(inst, "每日实训")
        if s == "daily_reward":
            if short == "btn_confirm":
                self._progress["daily_reward_claimed"] = True
                self._goto("daily_training")
                self._reason = "领取实训奖励"
                return R_DAILY_CLAIM
            return self._miss(inst, "结算界面")
        if s == "mail":
            if short == "btn_claim_all":
                self._progress["mails_claimed"] = 5
                self._open_reward_popup("邮件附件", 1, "mail")
                self._reason = "一键领取邮件"
                return R_MAIL
            if short == "btn_back":
                self._goto("phone_menu"); self._reason = "返回手机菜单"; return 0.0
            if short.startswith("list_item"):
                self._reason = f"查看{short}"; return 0.0
            return self._miss(inst, "邮件界面")
        if s == "assign":
            if short == "btn_claim_all":
                self._progress["assign_claimed"] = True
                self._open_reward_popup("派遣奖励", 4, "assign")
                self._reason = "一键领取派遣奖励"
                return R_ASSIGN
            if short == "btn_dispatch_all":
                self._progress["assign_dispatched"] = True
                self._reason = "一键派遣完成"
                return 0.0
            if short == "btn_back":
                self._goto("phone_menu"); self._reason = "返回手机菜单"; return 0.0
            return self._miss(inst, "派遣界面")
        if s == "sign_in":
            if short == "btn_sign":
                self._progress["signed_in_days"] = 1
                self._reason = "签到成功"
                return R_SIGN
            if short == "btn_back":
                self._goto("phone_menu"); self._reason = "返回手机菜单"; return 0.0
            if short.startswith("day"):
                self._reason = "查看签到日历"; return 0.0
            return self._miss(inst, "签到界面")
        if s == "map":
            if short.startswith("warp"):
                self.selected_warp = int(short[4:]) - 1
                self._reason = f"选中传送点 {self._world.warps[self.selected_warp][0]}"
                return 0.0
            if short == "btn_teleport":
                self._start_loading("world", post=("teleport", self.selected_warp))
                self._reason = "开始传送"
                return 0.0
            if short == "btn_back":
                self._back(); self._reason = "关闭地图"; return 0.0
            return self._miss(inst, "地图")
        if s == "chest_reward":
            if short == "btn_close":
                self._goto("world"); self._reason = "关闭宝箱结算"; return 0.0
            self._reason = "查看掉落物品"
            return 0.0
        if s == "reward_popup":
            if short == "btn_confirm":
                target = self._reward_return
                self._goto(target)
                self._reason = f"确认获得物品 -> {target}"
                return 0.0
            return self._miss(inst, "奖励弹窗")
        if s == "esc_menu":
            if short == "item_exit":
                self._screen = "login"; self._back_stack.clear()
                self._reason = "退出游戏到登录界面"
                return 0.0
            if short == "btn_back":
                self._back(); self._reason = "返回上一界面"; return 0.0
            if short in ("item_settings", "item_gallery", "panel_char", "text_char"):
                self._reason = f"{short}（占位功能）"
                return 0.0
            return self._miss(inst, "ESC菜单")
        if s == "stamina_farm":
            if short == "btn_challenge":
                self._progress["stamina"] -= 30
                self._progress["stamina_spent"] += 30
                self._start_loading("battle", post=("battle", "farm"))
                self._reason = "发起副本挑战（体力-30）"
                return 0.0
            if short == "btn_back":
                self._back(); self._reason = "返回"; return 0.0
            return self._miss(inst, "刷本界面")
        if s == "story_complete":
            if short == "btn_continue":
                ch = self._progress["main_story_chapter"]
                self._progress["main_story_chapter"] = ch + 1
                if ch >= 3:
                    self._progress["main_story_finished"] = True
                self._goto("world")
                self._reason = f"第{ch}章完成，推进主线"
                return 0.0
            return self._miss(inst, "章节完成")
        if s == "unknown":
            if action_kind_is_wait := False:
                pass
            self._reason = "无效动作：未知界面无法操作"
            return R_INVALID
        self._reason = "无效动作"
        return R_INVALID

    def _handle_key(self, key: str) -> float:
        s = self._screen
        if s in ("world", "main_menu"):
            if key == "esc":
                self._goto("esc_menu", push=True)
                self._reason = "ESC 打开菜单"
                return 0.0
            if key == "m":
                self._goto("map", push=True)
                self._reason = "打开地图"
                return 0.0
            if key == "f" and s == "world":
                return self._do_interact()
            self._reason = f"无效动作：按键 {key} 在 {s} 无效果"
            return R_INVALID
        if s == "login" and key == "enter":
            self._start_loading("main_menu")
            self._reason = "回车开始游戏"
            return 0.0
        if s == "esc_menu" and key == "esc":
            self._back(); self._reason = "ESC 返回"; return 0.0
        if s in ("phone_menu", "daily_training", "mail", "assign", "sign_in", "map",
                 "stamina_farm") and key == "esc":
            self._back(); self._reason = "ESC 返回上一界面"; return 0.0
        self._reason = f"无效动作：按键 {key} 在 {s} 无效果"
        return R_INVALID

    def _handle_hold_move(self, action: Action) -> float:
        if self._screen != "world":
            self._reason = f"无效动作：HOLD_MOVE 仅在 world 有效（当前 {self._screen}）"
            return R_INVALID
        keys = [k.lower() for k in action.keys]
        dist = self._world.move(keys, action.duration)
        if action.dx:
            self._world.turn(action.dx)
        self._reason = f"移动 {dist:.2f} 米（heading={self._world.heading:.1f}°）"
        self._check_aggro()
        return 0.0

    def _handle_move(self, action: Action) -> float:
        if self._screen != "world":
            self._reason = f"无效动作：转视角仅在 world 有效（当前 {self._screen}）"
            return R_INVALID
        self._world.turn(action.dx)
        self._reason = f"转视角 dx={action.dx} -> heading={self._world.heading:.1f}°"
        return 0.0

    # ------------------------------------------------------------------ #
    # 交互 / 对话 / 战斗
    # ------------------------------------------------------------------ #
    def _do_interact(self) -> float:
        # 开箱动画进行中角色被锁定（真实游戏行为）。曾因缺少这个锁，
        # 两次快速交互把两个相邻宝箱都置为 opened，但 _pending_chest 被覆盖，
        # 结算与计数只触发一次——机器人物理上开了 10 个箱、进度只记 9 个，e2e 判负。
        if self._pending_chest is not None:
            self._reason = "无效动作：开箱动画进行中，角色被锁定"
            return R_INVALID
        it = self._active_interaction()
        if it is None:
            self._reason = "无效动作：附近没有可交互物"
            return R_INVALID
        kind = it["kind"]
        if kind == "chest":
            c: Chest = it["obj"]
            c.opened = True
            self._pending_chest = c
            self._chest_anim_end = self.elapsed + 0.5
            self._reason = f"开始开启宝箱 {c.id}"
            return 0.0
        if kind == "harvest":
            h: Harvest = it["obj"]
            h.taken = True
            self._progress["harvests_taken"] += 1
            self._open_reward_popup("采集材料" if h.kind == "material" else "消耗品", 1, "world")
            self._reason = f"采集 {h.id}"
            return R_HARVEST
        if kind == "npc":
            n: Npc = it["obj"]
            self._start_dialog(n.dialog_id)
            self._reason = f"与 {n.name} 对话"
            return 0.0
        if kind == "story":
            ch = min(3, self._progress["main_story_chapter"])
            self._start_dialog(f"story_ch{ch}")
            self._reason = f"进入主线第{ch}章对话"
            return 0.0
        return R_INVALID

    def _check_aggro(self) -> None:
        if self._screen != "world":
            return
        e = self._world.aggro_enemy()
        if e is not None:
            self._reason = f"被敌人 {e.id} 拉入战斗"
            self._start_battle("aggro", e)

    def _start_dialog(self, dialog_id: str) -> None:
        node = first_node(dialog_id)
        if node is None:
            return
        self._dialog_id = dialog_id
        self._dialog_node_id = node.id
        self.dialog_auto = False
        self.dialog_fast = False
        self._dialog_next_at = self.elapsed + 0.8
        self._goto("dialog", push=True)

    def _dialog_click(self, inst: AnchorInstance | None) -> float:
        node = self.dialog_node
        if node is None:
            self._finish_dialog(node)
            return 0.0
        if inst is not None:
            short = inst.template_id.rsplit("/", 1)[1]
            if short.startswith("btn_option"):
                idx = int(short[-1]) - 1
                if idx < len(node.options):
                    _, nxt = node.options[idx]
                    self._pending_reward += R_DIALOG_NODE
                    if nxt:
                        self._dialog_node_id = nxt
                        self._dialog_next_at = self.elapsed + self._dialog_interval()
                        self._reason = f"选择对话选项 -> {nxt}"
                    else:
                        self._reason = "对话结束（选项告辞）"
                        self._finish_dialog(node)
                    return 0.0
            if short == "btn_auto":
                self.dialog_auto = not self.dialog_auto
                self._dialog_next_at = self.elapsed + self._dialog_interval()
                self._reason = f"自动对话：{'开' if self.dialog_auto else '关'}"
                return 0.0
            if short == "btn_speed":
                self.dialog_fast = not self.dialog_fast
                self._reason = f"对话加速：{'开' if self.dialog_fast else '关'}"
                return 0.0
        if node.options:
            self._reason = "无效动作：对话需要从选项中选择"
            return R_INVALID
        self._pending_reward += R_DIALOG_NODE
        self._reason = "点击空白推进对话"
        if node.next:
            self._dialog_node_id = node.next
            self._dialog_next_at = self.elapsed + self._dialog_interval()
        else:
            self._finish_dialog(node)
        return 0.0

    def _dialog_interval(self) -> float:
        return 0.35 if self.dialog_fast else 0.8

    def _dialog_advance_auto(self) -> None:
        node = self.dialog_node
        if node is None:
            return
        self._pending_reward += R_DIALOG_NODE
        if node.options:
            _, nxt = node.options[0]
            if nxt:
                self._dialog_node_id = nxt
            else:
                self._finish_dialog(node)
                return
        elif node.next:
            self._dialog_node_id = node.next
        else:
            self._finish_dialog(node)
            return
        self._dialog_next_at = self.elapsed + self._dialog_interval()
        self._reason = f"自动对话推进 -> {self._dialog_node_id}"

    def _finish_dialog(self, node: DialogNode | None) -> None:
        on_finish = (node.on_finish if node else "") or "world"
        rewards = node.rewards if node else None
        if rewards:
            name, cnt = next(iter(rewards.items()))
            self._open_reward_popup(name, cnt, on_finish if on_finish != "cutscene" else "world")
            self._reason = "对话结束，获得奖励"
            return
        if on_finish == "cutscene":
            ch = self._progress["main_story_chapter"]
            self.cutscene_caption = _CHAPTER_CAPTIONS.get(ch, "过场动画……")
            self._cutscene_start = self.elapsed
            self._cutscene_dur = 3.0
            self._goto("cutscene")
            self._reason = "对话结束，播放过场动画"
            return
        self._goto(on_finish)
        self._reason = f"对话结束 -> {on_finish}"

    def _start_battle(self, kind: str, enemy: Enemy | None) -> None:
        rounds = self._rng.randint(3, 6)
        level = enemy.level if enemy else 40 + self._rng.randint(0, 8)
        hp_max = 100 + level
        dmg = math.ceil(hp_max / rounds)
        self.battle = {
            "kind": kind,
            "enemy_id": enemy.id if enemy else "",
            "level": level,
            "round": 1,
            "rounds_total": rounds,
            "auto": False,
            "hp": hp_max,
            "hp_max": hp_max,
            "hp_frac": 1.0,
            "dmg": dmg,
            "team_hp": [1.0, 1.0, 1.0, 1.0],
            "next_round_at": self.elapsed + self._rng.uniform(0.6, 1.2),
            "pre_pos": (self._world.px, self._world.py),
        }
        self._goto("battle")

    def _advance_round(self) -> None:
        b = self.battle
        if b is None:
            return
        b["hp"] = max(0, b["hp"] - b["dmg"])
        b["hp_frac"] = b["hp"] / b["hp_max"]
        for i in range(4):
            b["team_hp"][i] = max(0.15, b["team_hp"][i] - self._rng.uniform(0.0, 0.08))
        if b["hp"] <= 0:
            self._end_battle_win()
            return
        b["round"] += 1
        b["next_round_at"] = self.elapsed + self._rng.uniform(0.6, 1.2)
        self._reason = f"战斗第{b['round']}回合"

    def _end_battle_win(self) -> None:
        b = self.battle or {}
        kind = b.get("kind", "world")
        gain = 0.0
        if kind == "aggro":
            eid = b.get("enemy_id")
            for e in self._world.enemies:
                if e.id == eid:
                    e.alive = False
            self._progress["enemies_killed"] += 1
            gain += R_KILL
            px, py = b.get("pre_pos", (self._world.px, self._world.py))
            self._world.px, self._world.py = px, py
            self._victory_return = "world"
            self._reason = "战斗胜利（击杀敌人，回到战前位置）"
        elif kind == "story":
            self._victory_return = "story_complete"
            gain += R_CHAPTER
            self._reason = "主线战斗胜利，章节完成"
        elif kind == "farm":
            self._progress["farm_runs"] += 1
            gain += R_FARM
            self._victory_return = "stamina_farm"
            self._reason = "副本挑战完成"
        else:
            self._victory_return = "world"
            self._reason = "战斗胜利"
        self.battle = None
        self._pending_reward += gain
        self._goto("battle_victory")


