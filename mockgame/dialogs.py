"""对话树定义：主线 3 章 + 普通 NPC 闲聊。数据驱动，供 env 与渲染器共用。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DialogNode:
    """一个对话节点。options 为空时点击空白处进入 next；next 也为空则对话结束。"""

    id: str
    speaker: str
    text: str
    options: list[tuple[str, str]] = field(default_factory=list)
    next: str = ""
    on_finish: str = ""
    rewards: dict[str, int] | None = None


DIALOGS: dict[str, list[DialogNode]] = {
    # ---------------- 第一章：空间站黑塔 ---------------- #
    "story_ch1": [
        DialogNode("c1_n1", "三月七", "开拓者！空间站的警报又响了，反物质军团打过来了！", next="c1_n2"),
        DialogNode("c1_n2", "开拓者", "别慌，我们先去主控舱段找姬子姐。", [
            ("立刻出发", "c1_n3"), ("先问问情况", "c1_n2b"),
        ]),
        DialogNode("c1_n2b", "三月七", "情况就是——到处都是虚卒！走吧走吧！", next="c1_n3"),
        DialogNode("c1_n3", "姬子", "列车被星核的力量困住了，需要有人去关闭防御闸口。", next="c1_n4"),
        DialogNode("c1_n4", "姬子", "开拓者，这一战就交给你了。愿此行，终抵群星。",
                   on_finish="cutscene"),
    ],
    # ---------------- 第二章：雅利洛-VI ---------------- #
    "story_ch2": [
        DialogNode("c2_n1", "丹恒", "雅利洛-VI，被永冬笼罩的星球。星核就藏在贝洛伯格。", next="c2_n2"),
        DialogNode("c2_n2", "开拓者", "我们要怎么进入贝洛伯格？", [
            ("走正门", "c2_n3"), ("找地脉通道", "c2_n3b"),
        ]),
        DialogNode("c2_n3", "丹恒", "正门有银鬃铁卫把守，正面冲突不明智。", next="c2_n4"),
        DialogNode("c2_n3b", "丹恒", "地脉通道在城郊，但那里盘踞着裂界造物。", next="c2_n4"),
        DialogNode("c2_n4", "布洛妮娅", "外来者？放下武器，跟我走一趟。", next="c2_n5"),
        DialogNode("c2_n5", "布洛妮娅", "……原来如此，星核的真相必须由我们亲手揭开。",
                   on_finish="cutscene"),
    ],
    # ---------------- 第三章：仙舟「罗浮」 ---------------- #
    "story_ch3": [
        DialogNode("c3_n1", "卡芙卡", "小可爱，听我说——星核猎手的剧本里，你很重要。", next="c3_n2"),
        DialogNode("c3_n2", "开拓者", "剧本？我只知道罗浮有麻烦了。", [
            ("听卡芙卡说", "c3_n3"), ("直接去太卜司", "c3_n3b"),
        ]),
        DialogNode("c3_n3", "卡芙卡", "乖，去玉兆核心，那里有你要的答案。", next="c3_n4"),
        DialogNode("c3_n3b", "符玄", "太卜司已推算出星核位置，随我来。", next="c3_n4"),
        DialogNode("c3_n4", "景元", "建木生发，星核作乱。今日，便让这出戏落幕吧。", next="c3_n5"),
        DialogNode("c3_n5", "景元", "开拓者，最后一战——罗浮的未来，就托付给你了。",
                   on_finish="cutscene"),
    ],
    # ---------------- 普通 NPC：姬子闲聊 ---------------- #
    "npc_himeko": [
        DialogNode("h_n1", "姬子", "旅途还习惯吗？累了就回列车喝杯咖啡吧。", next="h_n2"),
        DialogNode("h_n2", "开拓者", "姬子姐的咖啡……还是算了。", [
            ("聊聊星穹列车", "h_n3"), ("告辞", ""),
        ]),
        DialogNode("h_n3", "姬子", "列车会在每一个世界短暂停留，而你要做的，就是好好看，好好记住。",
                   on_finish="world", rewards={"星琼": 20}),
    ],
}


def get_node(dialog_id: str, node_id: str) -> DialogNode | None:
    for n in DIALOGS.get(dialog_id, []):
        if n.id == node_id:
            return n
    return None


def first_node(dialog_id: str) -> DialogNode | None:
    nodes = DIALOGS.get(dialog_id)
    return nodes[0] if nodes else None
