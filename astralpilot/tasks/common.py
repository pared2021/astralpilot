"""任务通用工具：语义化控件查找。

**为什么不硬编码 template_id**：同类项目（M7A/OneDragon）把模板 id 与坐标写死在业务代码里，
游戏一改版就全线崩溃。这里改为按"语义关键词"在**当前帧实际命中的锚点**里模糊查找：
锚点的 label/text 来自素材库 metadata，业务代码只关心"点那个'一键领取'按钮"。
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

from astralpilot.core.logger import get_logger
from astralpilot.core.types import Action, Decision, Perception, Rect
from astralpilot.perception.assets import AssetStore
from astralpilot.tasks.base import TaskContext

log = get_logger("tasks.common")

_NUM = re.compile(r"-?\d+")

#: **二次确认框**的判定词：画面上同时出现「确认」与「取消」两个按钮。
#: 为什么要有这个判定：目标是「不可逆操作误触发 = 0」（硬线）。
#: 任务层关弹窗用的是关键词匹配，close_overlay 的关键词里**含「确认」**；
#: 而删除邮件之类的二次确认框上也有一个「确认」按钮 —— 实测真实帧
#: m2_01_confirm.png 上 close_overlay() 会把语义定位落到「确认」上 (= 确认删除)。
#: 授权门禁管的是「有没有被授权执行」，管不了「点的是哪个按钮」，
#: 所以护栏必须落在任务层的按钮选择这一层。
#: 判据取「同时出现确认与取消」而不是「出现确认」：
#: 「获得物品」这类只有一个确认键的结算弹窗**必须还能点确认**，否则任务卡死（负对照）。
CONFIRM_BUTTON_WORDS: tuple[str, ...] = ("确认", "确定")
CANCEL_BUTTON_WORDS: tuple[str, ...] = ("取消", "算了", "否")


def detect_confirm_dialog(perc: Perception | None) -> dict[str, object] | None:
    """当前帧是否是**二次确认框**（同时有「确认」与「取消」两个按钮）。

    返回结构化明细（给审计/统计用），不是确认框时返回 None。
    判据只看 OCR 文本本身，不看坐标：确认框的按钮在哪不重要，
    "有没有两个互斥按钮"才是它的语义特征。
    """
    if perc is None:
        return None
    confirm: list[tuple[str, Rect]] = []
    cancel: list[tuple[str, Rect]] = []
    for hit in perc.texts:
        text = re.sub(r"\s+", "", hit.text)
        if not text:
            continue
        if any(text == w for w in CONFIRM_BUTTON_WORDS):
            confirm.append((hit.text, hit.rect))
        elif any(text == w for w in CANCEL_BUTTON_WORDS):
            cancel.append((hit.text, hit.rect))
    if not confirm or not cancel:
        return None
    return {
        "confirm_texts": [t for t, _ in confirm],
        "cancel_texts": [t for t, _ in cancel],
        "confirm_rects": [[r.x, r.y, r.w, r.h] for _, r in confirm],
        "cancel_rects": [[r.x, r.y, r.w, r.h] for _, r in cancel],
        "reason": (
            f"画面同时出现确认按钮 {confirm[0][0]} 与取消按钮 {cancel[0][0]}，"
            "是二次确认框；不可逆操作不得点「确认」"
        ),
    }

def safe_click_target(
    ctx: TaskContext,
    x: int,
    y: int,
    *,
    reason: str = "",
) -> tuple[int, int] | None:
    """点击前的**唯一护栏入口**：确认框里不得点「确认」。

    为什么要有这个统一入口（铁律 5.5：同一根因第二次出现必须封成硬检查）：
    round32 只在 find_control 里加了护栏，但同一条硬线还有别的路径能产生点击：
    - advance_dialog 直接从 OCR 文本构造 Action.click_rect，不走 find_control；
    - planner._detect_overlay 关叠加层时按边名/模板找关闭点，也不走 find_control。
    裸跑真实帧 m2_01_confirm.png 实测：advance_dialog 这次恰好点了「取消」，
    但那是**布局巧合**（x 排序在前），换个按钮顺序就会点到「确认」。
    所以护栏必须落在**所有能产生点击的路径**上，而不是某一个入口。

    判定：当前帧是二次确认框（同时有确认与取消两个按钮），
    且落点命中「确认/确定」按钮文本 -> 拒绝（返回 None），并记进拒绝通道。
    只有确认键的普通结算弹窗不受影响（负对照）。
    """
    perc = ctx.perception
    dialog = detect_confirm_dialog(perc)
    if dialog is None or perc is None:
        return (x, y)
    for hit in perc.texts:
        text = re.sub(r"\s+", "", hit.text)
        if not any(text == w for w in CONFIRM_BUTTON_WORDS):
            continue
        if not hit.rect.contains(x, y):
            continue
        ctx.ambiguity_refusals += 1
        ctx.ambiguity_last_event = {
            "keywords": list(CONFIRM_BUTTON_WORDS),
            "candidate_count": len(dialog["confirm_rects"]),
            "candidate_rects": dialog["confirm_rects"],
            "expected_rects": dialog["cancel_rects"],
            "matched_count": 0,
            "reason": (
                f"{dialog['reason']}；落点 ({x}, {y}) 命中「{hit.text}」按钮，已拒绝点击"
            ),
        }
        ctx.ambiguity_last_reason = ctx.ambiguity_last_event["reason"]
        ctx.ambiguity_events.append(dict(ctx.ambiguity_last_event))
        log.warning("二次确认框护栏：拒绝点击「%s」(%s)", hit.text, reason or "未说明")
        return None
    return (x, y)


#: 歧义拒绝的计数放在 **TaskContext** 上（每任务一份），不用模块全局：
#: 第一屏的 dry-run 与工作台的任务可能在同一进程各跑各的任务，用全局会互相污染。


def summarize_ambiguity_events(events: Sequence[dict]) -> dict[str, object]:
    """聚合拒绝事件：按关键词 / 候选数分布统计（"哪类控件最容易被拒"）。

    只用结构化字段，不解析人话文本。
    """
    by_keyword: dict[str, int] = {}
    candidate_hist: dict[str, int] = {}
    for event in events:
        for keyword in event.get("keywords") or []:
            by_keyword[str(keyword)] = by_keyword.get(str(keyword), 0) + 1
        count = str(int(event.get("candidate_count") or 0))
        candidate_hist[count] = candidate_hist.get(count, 0) + 1
    return {
        "total": len(events),
        "by_keyword": dict(sorted(by_keyword.items(), key=lambda kv: (-kv[1], kv[0]))),
        "candidate_count_histogram": dict(sorted(candidate_hist.items(), key=lambda kv: int(kv[0]))),
        "max_candidates": max((int(e.get("candidate_count") or 0) for e in events), default=0),
    }


def _expected_rects(store: AssetStore | None, keywords: Sequence[str]) -> list[Rect]:
    """登记了这些语义词的模板，其"期望出现位置"（用于同形控件消歧）。

    同一个界面上可能有多��同形按钮（每日实训页有三个"前往"），只看文字会点错实例；
    模板索引里登记过期望位置，就用它把候选收敛到正确的那一个。
    """
    if store is None or not keywords:
        return []
    out: list[Rect] = []
    for tid in store.template_ids():
        try:
            asset = store.get(tid)
        except Exception:  # noqa: BLE001
            continue
        blob = f"{asset.label} {asset.text} {tid}".lower()
        if asset.rect is not None and any(k.lower() in blob for k in keywords):
            out.append(asset.rect)
    return out


def find_control(
    ctx: TaskContext,
    keywords: Sequence[str],
    kinds: Sequence[str] = ("button",),
    region: Rect | None = None,
    exclude: Sequence[str] = (),
    store: AssetStore | None = None,
) -> tuple[int, int] | None:
    """在当前帧里按语义关键词找可点击控件，返回逻辑坐标。

    优先级：模板锚点(label/text 命中) > OCR 文本命中。
    """
    perc = ctx.perception
    if perc is None:
        return None
    kws = [k for k in keywords if k]
    exc = set(exclude or ())
    # --- 硬线护栏：二次确认框里不得点「确认」---
    # 判据：画面上同时出现「确认」与「取消」两个按钮。
    # 只点过「确认」没有「取消」的结算弹窗不受影响（负对照）。
    confirm_dialog = detect_confirm_dialog(perc)
    if confirm_dialog is not None and any(k in CONFIRM_BUTTON_WORDS for k in kws):
        ctx.ambiguity_refusals += 1
        ctx.ambiguity_last_event = {
            "keywords": list(kws),
            "candidate_count": len(confirm_dialog["confirm_rects"]),
            "candidate_rects": confirm_dialog["confirm_rects"],
            "expected_rects": [],
            "matched_count": 0,
            "reason": confirm_dialog["reason"],
        }
        ctx.ambiguity_last_reason = ctx.ambiguity_last_event["reason"]
        ctx.ambiguity_events.append(dict(ctx.ambiguity_last_event))
        log.warning("二次确认框护栏：拒绝点击「%s」", "/".join(kws))
        return None
    # 控件类型优先级：标题/正文也会命中关键词（如"每日签到"标题 vs"签到"按钮），
    # 但点标题没有反应。必须让 button 优先，否则机器人会反复点标题空转（实测 sign_in 卡 34 步）。
    KIND_PRIORITY = {"button": 0, "icon": 1, "text": 2, "title": 3}

    # 1) 模板锚点
    cands: list[tuple[int, int, float, tuple[int, int]]] = []
    for hit in perc.templates:
        if region and not region.contains(*hit.rect.center):
            continue
        label = text = kind = ""
        off_position = 0
        if store is not None:
            try:
                a = store.get(hit.template_id)
                label, text, kind = a.label, a.text, a.kind
                # 同形模板可能在别处也命中：优先"落在登记的期望位置"上的那个
                if a.rect is not None and not a.rect.inset(8, 8).contains(*hit.rect.center):
                    off_position = 1
            except Exception:  # noqa: BLE001
                label, text, kind = "", "", "icon"
        else:
            tail = hit.template_id.split("/")[-1]
            label, text, kind = tail, tail, "button"
        blob = f"{label} {text} {hit.template_id}".lower()
        if exc and any(e.lower() in blob for e in exc):
            continue
        if kinds and kind not in kinds and "button" not in kinds:
            continue
        if any(k.lower() in blob for k in kws):
            cands.append((KIND_PRIORITY.get(kind, 4), off_position, -hit.score, hit.rect.center))
    if cands:
        cands.sort(key=lambda z: (z[0], z[1], z[2]))
        return cands[0][3]

    # 2) OCR 文本（同名控件可能有多个实例：按"期望位置"消歧，别点错实例）
    ocr_cands: list[tuple[Rect, str]] = []
    for hit in perc.texts:
        if region and not region.contains(*hit.rect.center):
            continue
        t = hit.text
        if exc and any(e in t for e in exc):
            continue
        if any(k in t for k in kws):
            ocr_cands.append((hit.rect, t))
    if ocr_cands:
        if len(ocr_cands) == 1 or region is not None:
            return ocr_cands[0][0].center
        expected = _expected_rects(store, kws)
        if expected:
            picked = [c for c in ocr_cands
                      if any(r.inset(60, 60).contains(*c[0].center) for r in expected)]
            if picked:
                log.debug("同形控件消歧：%s 命中 %d 个，按期望位置取 %s", kws, len(ocr_cands), picked[0][1])
                return picked[0][0].center
            # 知道这个控件"该长在哪"，但没有一个候选落在那儿 → 那些命中是**别的实例**。
            # 此时取第一个就是在点错东西（领取/删除这类不可逆操作尤其危险）→ 拒绝执行。
            ctx.ambiguity_refusals += 1
            candidate_rects = [[c[0].x, c[0].y, c[0].w, c[0].h] for c in ocr_cands]
            expected_rects = [[r.x, r.y, r.w, r.h] for r in expected]
            ctx.ambiguity_last_event = {
                "keywords": list(kws),
                "candidate_count": len(ocr_cands),
                "candidate_rects": candidate_rects,
                "expected_rects": expected_rects,
                "matched_count": 0,
                "reason": (
                    f"{'/'.join(kws)} 命中 {len(ocr_cands)} 个同名候选，但都不在期望位置 "
                    f"{expected_rects}，已拒绝点击"
                ),
            }
            ctx.ambiguity_last_reason = ctx.ambiguity_last_event["reason"]
            ctx.ambiguity_events.append(dict(ctx.ambiguity_last_event))
            log.warning("同名控件歧义拒绝：%s", ctx.ambiguity_last_reason)
            return None
        log.debug("同形控件歧义：%s 命中 %d 个且无期望位置可用，取第一个", kws, len(ocr_cands))
        return ocr_cands[0][0].center
    return None


def click_control(ctx: TaskContext, keywords: Sequence[str], reason: str = "",
                  exclude: Sequence[str] = (), region: Rect | None = None,
                  store: AssetStore | None = None) -> Decision | None:
    pt = find_control(ctx, keywords, region=region, exclude=exclude, store=store)
    if pt is None:
        return None
    return Decision(action=Action.click(pt[0], pt[1], reason=reason or f"点击 {'/'.join(keywords)}"),
                    screen_id=ctx.screen_id, confidence=ctx.confidence,
                    reason=reason or f"语义定位到 {'/'.join(keywords)}", source="task",
                    task_id=ctx.task_id)


#: 枢纽界面进入大世界的按钮文案：mock 用「开始探索」，正式服可能是「开始游戏」。
KW_ENTER_WORLD = ["开始探索", "开始游戏", "点击进入", "进入世界"]


KW_DIALOG_AUTO = ["自动", "加速", "auto"]
KW_SKIP = ["跳过", "skip"]


def advance_dialog(ctx: TaskContext, step_n: int, store: AssetStore | None = None,
                   prefer_options: Sequence[str] = ()) -> Decision:
    """对话推进：偏好选项 > 自动/加速 > 首个选项 > 点空白。

    chest/farming 曾无 dialog 分支而落给 Q 策略：实测 seed=2 在 dialog 空转
    234 帧烧穿步数上限（e2e 9/10），且能否逃出依赖策略随机探索 → 不可复现。
    """
    if prefer_options:
        d = click_control(ctx, prefer_options, reason="选择偏好对话选项", store=store)
        if d:
            return d
    if step_n % 6 == 1:
        d = click_control(ctx, KW_DIALOG_AUTO, reason="开启对话自动/加速", store=store)
        if d:
            return d
    perc = ctx.perception
    if perc is not None:
        opts = [h for h in perc.texts if h.rect.y > 620 and h.rect.x > 620 and len(h.text) >= 2]
        if opts:
            opts.sort(key=lambda h: (h.rect.y, h.rect.x))
            t = opts[0]
            # 硬线护栏：确认框里的「确认」按钮不能点（这条路径不走 find_control）。
            pt = safe_click_target(ctx, t.rect.cx, t.rect.cy,
                                   reason=f"对话选项「{t.text[:14]}」")
            if pt is None:
                # 落点被拒 -> 改点取消（安全动作），没有取消就只等待。
                cancel = next((h for h in perc.texts
                               if re.sub(r"\s+", "", h.text) in CANCEL_BUTTON_WORDS), None)
                if cancel is not None:
                    cpt = safe_click_target(ctx, cancel.rect.cx, cancel.rect.cy,
                                           reason="二次确认框：点取消")
                    if cpt is not None:
                        return Decision(action=Action.click_rect(cancel.rect, reason="二次确认框：点取消"),
                                        screen_id=ctx.screen_id, confidence=ctx.confidence,
                                        reason="对话选项落在不可逆确认按钮上，改为点取消", source="task",
                                        task_id=ctx.task_id)
                return wait_decision(0.4, "对话选项落在不可逆确认按钮上，等待人工复核", ctx)
            return Decision(action=Action.click_rect(t.rect, reason=f"选择对话选项「{t.text[:14]}」"),
                            screen_id=ctx.screen_id, confidence=ctx.confidence,
                            reason=f"对话选项 {len(opts)} 个，选第一个", source="task",
                            task_id=ctx.task_id, alternatives=[o.text[:14] for o in opts[1:4]])
    return Decision(action=Action.click(960, 760, reason="推进对话"), screen_id=ctx.screen_id,
                    confidence=ctx.confidence, reason=f"推进对话（第 {step_n} 轮）",
                    source="task", task_id=ctx.task_id)


def skip_cutscene(ctx: TaskContext, store: AssetStore | None = None) -> Decision:
    d = click_control(ctx, KW_SKIP, reason="跳过过场动画", store=store)
    if d:
        return d
    return Decision(action=Action.click(1795, 135, reason="点击右上角跳过"), screen_id=ctx.screen_id,
                    confidence=ctx.confidence, reason="过场动画：点击右上角跳过",
                    source="task", task_id=ctx.task_id)


def enter_world(ctx: TaskContext, store: AssetStore | None = None,
                reason: str = "进入大世界") -> Decision | None:
    """从 main_menu 进入大世界；找不到按钮时返回 None，交由界面图寻路。

    main_menu 上按 ESC 只会**打开** esc_menu，而 esc_menu 的返回是「回到打开它的界面」，
    于是 main_menu→esc_menu→main_menu 死循环（实测三个任务各 18 帧震荡、目标达成 0%）。
    """
    return click_control(ctx, KW_ENTER_WORLD, reason=reason, store=store)


def has_control(ctx: TaskContext, keywords: Sequence[str], store: AssetStore | None = None) -> bool:
    return find_control(ctx, keywords, kinds=("button", "icon", "title", "text"), store=store) is not None


def read_number(ctx: TaskContext, keywords: Sequence[str], region: Rect | None = None,
                default: int | None = None) -> int | None:
    """从 OCR 文本里读数字，例如 "活跃度 300/500" -> 300。"""
    perc = ctx.perception
    if perc is None:
        return default
    for hit in perc.texts:
        if region and not region.contains(*hit.rect.center):
            continue
        if not any(k in hit.text for k in keywords):
            continue
        nums = _NUM.findall(hit.text.replace(",", "").replace("，", ""))
        if nums:
            try:
                return int(nums[0])
            except ValueError:
                continue
    # 退化：在关键词附近区域整块 OCR
    if region is not None and perc.texts:
        for hit in perc.texts:
            if region.contains(*hit.rect.center):
                nums = _NUM.findall(hit.text)
                if nums:
                    return int(nums[0])
    return default


def close_overlay(ctx: TaskContext, store: AssetStore | None = None) -> Decision | None:
    """关闭各种结算/奖励弹窗。

    硬线护栏：若当前帧是**二次确认框**（同时有「确认」与「取消」），
    「确认」那一路关键词被 find_control 拒掉；这里显式改点「取消」——
    关掉确认框是安全动作，而点「确认」是**不可逆操作**（实测会确认删除邮件）。
    """
    if detect_confirm_dialog(ctx.perception) is not None:
        d = click_control(ctx, ["取消", "算了"], reason="二次确认框：点取消", store=store)
        if d:
            return d
    return click_control(
        ctx,
        ["关闭", "确认", "确定", "领取", "继续", "知道了", "取消", "close", "confirm", "ok"],
        reason="关闭弹窗/结算",
        store=store,
    )


def press_back(ctx: TaskContext) -> Decision:
    return Decision(action=Action.press("esc", reason="返回上一层"), screen_id=ctx.screen_id,
                    confidence=ctx.confidence, reason="返回上一层", source="task", task_id=ctx.task_id)


def wait_decision(seconds: float, reason: str, ctx: TaskContext) -> Decision:
    return Decision(action=Action.wait_for(seconds, reason=reason), screen_id=ctx.screen_id,
                    confidence=ctx.confidence, reason=reason, source="task", task_id=ctx.task_id)


def seen(ctx: TaskContext, key: str) -> bool:
    return bool(ctx.progress.get(key))


def mark(ctx: TaskContext, key: str, value: object = True) -> None:
    ctx.progress[key] = value


def keywords_of(*groups: Iterable[str]) -> list[str]:
    out: list[str] = []
    for g in groups:
        out.extend(g)
    return out
