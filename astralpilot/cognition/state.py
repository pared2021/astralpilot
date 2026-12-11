"""想一想（2/3）：三路证据融合的状态估计器。

模板匹配、OCR、神经网络各自都会出错，且出错方式不同：
- 模板匹配：对像素级变化敏感（版本更新/亮度/分辨率），但命中即高度可信；
- OCR：能读懂语义（"每日实训"），但慢、且会被字体/遮挡干扰；
- 神经网络：能泛化到没见过的画面变体，但可能"自信地猜错"。

融合规则（可解释、可回归测试）：
1. 各路独立打分 -> 加权求和（权重来自配置，可由自我迭代模块在线调整）；
2. **一致性奖励**：三路指向同一界面时加成，说明证据互证；
3. **强证据直通**：required_anchors 全中 + OCR 关键词命中，直接判定（不等 NN）；
4. **排斥证据否决**：命中 exclude_keywords 或完整高置信 OCR 排斥组的界面直接出局；
5. **叠加层单列**：overlay 界面（弹窗/断线）不参与主界面竞争，单独报告；
6. **拒识**：最高分低于 unknown_threshold 或 NN 判 OOD 且无模板证据 -> screen_id='unknown'，
   此时引擎**不执行任何动作**，落盘截图并进入人工标注队列。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from astralpilot.core.logger import get_logger
from astralpilot.core.types import NnPrediction, OcrHit, Perception, Rect, ScreenEstimate, TemplateHit
from astralpilot.cognition.screens import UNKNOWN, ScreenGraph

log = get_logger("state")


@dataclass
class FusionConfig:
    weights: dict[str, float] = field(default_factory=lambda: {"template": 1.0, "ocr": 0.85, "nn": 1.15})
    nn_bonus_when_agree: float = 0.12
    unknown_threshold: float = 0.45
    #: 宣称“已知”所需的最低**最终置信度**（与对外报告的 confidence 同口径）。
    #: 根因（round35 实测）：原来的拒识闸门只作用在**原始加权总分** best.total 上，
    #: 而报告出去的 confidence 是扣掉区分度（margin）之后的值 —— 两个候选打平时
    #: margin=0、conf 塌到 0.72*total，于是出现「known=true 但置信 0.34 < unknown_threshold 0.45」
    #: 的自相矛盾判定（真实帧 m2_01_confirm.png：删除邮件二次确认框，背景被游戏模糊，
    #: phone_menu 与 mail 打平 -> known=true、confidence=0.3356）。
    #: GUI 的识别检查闸门（gui/pages/tasks.py）本来就要求 confidence >= 阈值，
    #: 融合层却没有 -> 两层口径不一致。默认与 unknown_threshold 同值。
    min_known_confidence: float = 0.45
    #: 单个锚点命中给该界面加的分 = score * anchor_weight
    anchor_score_cap: float = 1.0
    #: OCR 关键词命中的基础分
    keyword_score: float = 0.55
    #: 完整 OCR 语义组中每条文本的最低置信度
    ocr_semantic_min_score: float = 0.90
    #: 排斥词命中直接否决
    hard_veto: bool = True
    #: 排斥锚点要命中到多强才允许否决本界面。
    #: 必须是"强命中"：实测 world 帧上 battle/bar_enemy_hp 只有 0.798 的弱误命中，
    #: 却否决掉了 5 个 1.000 的 world 锚点，导致 world 被判成 battle（conf 0.45）。
    exclude_min_score: float = 0.90
    #: NN 概率低于此值不参与融合（避免噪声标签）
    nn_min_prob: float = 0.12
    #: NN 只取 top_n 标签参与融合
    nn_top_n: int = 3
    #: 无模板证据时，NN 单独判定所需的最小概率
    nn_only_threshold: float = 0.80
    #: 零外部证据（无模板命中、无 OCR 关键词/语义组）时是否强制拒识。
    #: True（默认）：NN 独断不算证据 -> screen_id=unknown，引擎不执行任何动作。
    #: False：退回旧行为（NN 自信就接受），只用于对照实验。
    #: 依据：round34 实测差分宇宙模式选择页（模板 0 命中、OCR 语义 0 命中）
    #: 被 NN 以 p=0.852 认成 world，硬线"未知场景必须判 unknown"被破。
    reject_nn_only: bool = True
    #: 模板证据达到这个分数才算"强证据"（NN 不能推翻它）。
    #: 旧口径写死 0.85，那是按 mock 模板定的；真实模板按实测标定在 0.80~0.90，
    #: 在自己的真实画面上通常只打 0.80~0.83（例：real/map/title_real 实测 0.8121~0.8286），
    #: 于是会被 NN 的 unknown（0.80 左右）翻掉（G17 实测：map 帧判成 unknown）。
    strong_template_score: float = 0.80
    #: 融合分低于此值但 NN 极自信时，仍接受 NN 结论（弱证据兜底）
    accept_nn_fallback: bool = True
    #: 记录每路明细，供 GUI 展示与调试
    explain: bool = True


@dataclass
class ScoreBreakdown:
    screen_id: str
    template: float = 0.0
    ocr: float = 0.0
    ocr_semantic: bool = False
    nn: float = 0.0
    agree_bonus: float = 0.0
    veto: bool = False
    #: 该否决是否来自**排斥证据**（排斥词 / 排斥锚点 / OCR 排斥组）。
    #: 与 veto:必需锚点缺失 这类**结构性否决**必须区分开：
    #: 真实界面图里 8 个界面带 required_anchors，几乎每帧都会产生结构性否决，
    #: 若把它当成"外部证据"，零证据拒识闸门在真实图上就永远不会触发（round34 独立复核实测）。
    exclusion_veto: bool = False
    total: float = 0.0
    evidence: list[str] = field(default_factory=list)


def _required_anchors_satisfied(required: list[str], tpl_by_id: dict[str, list[TemplateHit]]) -> bool:
    """必需锚点按**命名空间分组**判定：组内全中即满足，组间任一组满足即可。

    为什么改口径：同一个界面在 mock 渲染与真实渲染下的锚点不是同一个模板
    （mock/login/title vs real/login/icon_update_real）。旧口径是"所有必需锚点都要中"，
    于是**真实画面必然被"必需锚点缺失"一票否决**（G8 实测：模板命中 1.000 仍判 unknown）。
    单命名空间的节点行为与旧口径完全一致（只有一组，组内仍是 AND）。
    """
    if not required:
        return True
    groups: dict[str, list[str]] = {}
    for tid in required:
        groups.setdefault(tid.split("/", 1)[0], []).append(tid)
    return any(all(tid in tpl_by_id for tid in tids) for tids in groups.values())


def _text_in_regions(
    keyword: str,
    regions: list[Rect],
    perc: Perception,
    min_score: float,
) -> bool:
    """关键词是否以足够置信度出现在**给定区域集合**内。

    判定口径与整屏 OCR 语义组一致：
    - 文本必须**完整相等**（去空白后），子串不算（例：「任务日志」不能当「任务」）；
    - 分数必须 >= min_score；
    - 命中框的**中心点**必须落在区域内（中心点比四角更抗 OCR 框轻微越界）。
    """
    key = re.sub(r"\s+", "", keyword)
    if not key:
        return False
    for hit in perc.texts:
        if re.sub(r"\s+", "", hit.text) != key:
            continue
        if hit.score < min_score:
            continue
        cx, cy = hit.rect.center
        if any(r.contains(cx, cy) for r in regions):
            return True
    return False


class StateEstimator:
    def __init__(self, graph: ScreenGraph, config: FusionConfig | None = None) -> None:
        self.graph = graph
        self.cfg = config or FusionConfig()
        self._last: ScreenEstimate | None = None
        self._last_breakdown: list[ScoreBreakdown] = []
        self.stats = {
            "calls": 0,
            "unknown": 0,
            "agreed": 0,
            "disagreed": 0,
            "total_ms": 0.0,
            "by_screen": {},
            "vetoed": 0,
        }

    # ------------------------------------------------------------------ #
    def estimate(self, perc: Perception, hint: Iterable[str] | None = None) -> ScreenEstimate:
        """融合三路证据，给出当前界面判断。hint 为"上一帧界面及其邻居"，用于加权先验。"""
        t0 = time.perf_counter()
        nodes = self.graph.nodes
        hint_set = set(hint or [])

        tpl_by_id: dict[str, list[TemplateHit]] = {}
        for h in perc.templates:
            tpl_by_id.setdefault(h.template_id, []).append(h)
        text_blob = perc.texts_joined()
        normalized_texts = {re.sub(r"\s+", "", h.text): h.score for h in perc.texts}
        nn = perc.nn

        nn_probs: dict[str, float] = {}
        nn_known = True
        if nn is not None and nn.labels:
            all_labels = getattr(nn, "labels_all", None) or nn.labels
            ranked = sorted(all_labels.items(), key=lambda kv: -kv[1])[: self.cfg.nn_top_n]
            nn_probs = {k: v for k, v in ranked if v >= self.cfg.nn_min_prob and k in nodes}
            nn_known = nn.known

        breakdowns: list[ScoreBreakdown] = []
        for sid, node in nodes.items():
            b = ScoreBreakdown(screen_id=sid)
            # --- 排斥证据否决（关键词 + 排斥锚点）--- #
            if self.cfg.hard_veto and node.exclude_keywords:
                hit_ex = [k for k in node.exclude_keywords if k in text_blob]
                if hit_ex:
                    b.veto = True
                    b.exclusion_veto = True
                    b.evidence.append(f"veto:排斥词{hit_ex}")
                    breakdowns.append(b)
                    continue
            if self.cfg.hard_veto and node.exclude_templates:
                hit_xt = [(t, max((h.score for h in tpl_by_id[t]), default=0.0))
                          for t in node.exclude_templates if t in tpl_by_id]
                hit_xt = [t for t, sc in hit_xt if sc >= self.cfg.exclude_min_score]
                if hit_xt:
                    b.veto = True
                    b.exclusion_veto = True
                    b.evidence.append(f"veto:排斥锚点{[x.split('/')[-1] for x in hit_xt]}")
                    breakdowns.append(b)
                    continue
            if self.cfg.hard_veto:
                for group in node.ocr_exclude_groups:
                    if not group:
                        continue
                    scores = [
                        normalized_texts.get(re.sub(r"\s+", "", keyword), 0.0)
                        for keyword in group
                    ]
                    if all(score >= self.cfg.ocr_semantic_min_score for score in scores):
                        b.veto = True
                        b.exclusion_veto = True
                        b.evidence.append(f"veto:OCR排斥组{group}")
                        breakdowns.append(b)
                        break
                if b.veto:
                    continue
            # --- 模板证据 --- #
            anchors = node.anchor_ids()
            if anchors:
                hit_scores: list[float] = []
                for tid in anchors:
                    hits = tpl_by_id.get(tid)
                    if not hits:
                        continue
                    w = float(node.anchors.get(tid, 1.0))
                    s = min(hits[0].score, self.cfg.anchor_score_cap) * w
                    hit_scores.append(s)
                    b.evidence.append(f"tpl:{tid.split('/')[-1]}={hits[0].score:.3f}*{w:.2f}")
                required_ok = _required_anchors_satisfied(node.required_anchors, tpl_by_id)
                if required_ok and len(hit_scores) >= max(1, node.min_anchors):
                    # 用 top-2 之和而非全部之和，避免"锚点多的界面天然占优"
                    top = sorted(hit_scores, reverse=True)[:2]
                    b.template = top[0] + (0.45 * top[1] if len(top) > 1 else 0.0)
            # --- OCR 证据 --- #
            if node.keywords:
                if node.overlay:
                    kw_hits = [k for k in node.keywords if k and re.sub(r"\s+", "", k) in normalized_texts]
                    best_conf = max((normalized_texts.get(re.sub(r"\s+", "", k), 0.0) for k in kw_hits),
                                    default=0.8)
                else:
                    kw_hits = [k for k in node.keywords if k and k in text_blob]
                    best_conf = max((h.score for h in perc.texts if any(k in h.text for k in kw_hits)), default=0.8)
                if kw_hits:
                    b.ocr = min(1.0, self.cfg.keyword_score * len(kw_hits) ** 0.6) * (0.6 + 0.4 * best_conf)
                    b.evidence.append(f"ocr:{kw_hits[:3]}")
            for group in node.ocr_semantic_groups:
                if not group:
                    continue
                scores = [normalized_texts.get(re.sub(r"\s+", "", keyword), 0.0) for keyword in group]
                if all(score >= self.cfg.ocr_semantic_min_score for score in scores):
                    b.ocr_semantic = True
                    b.ocr = max(b.ocr, 1.0)
                    b.evidence.append(f"ocr_semantic:{group}")
                    break
            # --- 位置受限的 OCR 语义组：文本必须在**本界面登记的 OCR 区域内** ---
            # 为什么不能只看文本：同一个词可能在别的界面也出现（例：手机菜单里的
            # 「旅情事记」按钮 x=1299 vs 旅情事记页面标题 x=104）。
            # 只按文本匹配会让两个界面同时点亮；限定区域后互不串台。
            for group in node.ocr_scoped_groups:
                if not group or not node.ocr_regions:
                    continue
                if all(
                    _text_in_regions(kw, node.ocr_regions, perc, self.cfg.ocr_semantic_min_score)
                    for kw in group
                ):
                    b.ocr_semantic = True
                    b.ocr = max(b.ocr, 1.0)
                    b.evidence.append(f"ocr_scoped:{group}")
                    break
            if anchors and not required_ok and not b.ocr_semantic:
                b.veto = True
                b.evidence.append("veto:必需锚点缺失")
                breakdowns.append(b)
                continue
            # --- 神经网络证据 --- #
            if sid in nn_probs:
                b.nn = nn_probs[sid]
                b.evidence.append(f"nn:{nn_probs[sid]:.3f}")
            # --- 先验：上一帧的界面/邻居轻微加成（界面有惯性）--- #
            prior = 0.06 if sid in hint_set else 0.0
            b.total = (
                self.cfg.weights.get("template", 1.0) * b.template
                + self.cfg.weights.get("ocr", 0.85) * b.ocr
                + prior
            )
            breakdowns.append(b)

        # --- 强模板/OCR 证据保护：NN 只能辅助，不能推翻强证据 --- #
        # 生产模型把 loading/login/story_complete 留作 OOD 未训练，NN 在这些帧上
        # 会自信猜错；若让 NN 投票覆盖强模板+OCR，识别率从 100% 崩到 17~60%（实测）。
        strong_b = None
        strong_score = -1.0
        for b in breakdowns:
            if b.veto:
                continue
            s = b.template + b.ocr
            if (b.template >= self.cfg.strong_template_score or b.ocr_semantic) and s > strong_score:
                strong_score, strong_b = s, b
        for b in breakdowns:
            if b.veto:
                continue
            if strong_b is None or b is strong_b:
                b.total += self.cfg.weights.get("nn", 1.15) * b.nn
            elif b.nn > 0:
                b.nn = 0.0
                b.evidence.append("nn:被强模板/OCR证据抑制")

        # --- 一致性奖励：三路都指向同一界面 --- #
        for b in breakdowns:
            n_src = sum(1 for v in (b.template, b.ocr, b.nn) if v > 0.05)
            if n_src >= 2:
                b.agree_bonus = self.cfg.nn_bonus_when_agree * (n_src - 1)
                b.total += b.agree_bonus
                b.evidence.append(f"agree:{n_src}路互证")

        ranked = sorted(
            [b for b in breakdowns if not b.veto],
            key=lambda z: (-z.total, -nodes[z.screen_id].tie_priority),
        )
        self._last_breakdown = breakdowns

        overlays: list[tuple[str, float]] = []
        main_pool: list[ScoreBreakdown] = []
        for b in ranked:
            node = nodes.get(b.screen_id)
            # 叠加层（弹窗/断线/交互提示）必须有模板或 OCR 佐证：NN 会在普通 world/loading
            # 帧上幻觉出 interact_prompt/network_error，若允许 NN 单独召唤叠加层，
            # primary 被叠加层抢占，识别率从 100% 崩到 ~27%（实测 --nn）。
            if (node is not None and node.overlay and b.total > 0
                    and (b.template > 0.05 or b.ocr > 0.05)):
                overlays.append((b.screen_id, round(b.total, 4)))
            else:
                main_pool.append(b)

        best = main_pool[0] if main_pool else None
        vetoed_labels = {b.screen_id for b in breakdowns if b.veto}

        # --- 零外部证据必须拒识（NN 独断不算证据）---
        # 根因（round34 实测）：差分宇宙/乐园漫记模式选择页被判成 world（known=true，置信 0.826），
        # 但该帧**模板命中 0 个、OCR 语义组命中 0 个** —— 唯一支撑是 NN 的 p=0.852。
        # 原来那道 nn_only_threshold 闸门写在"完全无证据"分支里（best.total <= 0），
        # 而 NN 加权（1.15*p）必然把 total 抬到 > 0，所以**那道闸门数学上不可达**：
        # 零外部证据的帧只要 NN 自信就会被接受成已知界面。
        # 这违反硬线"未知场景必须判 unknown、拒识 >= 99%"：模型没见过的场景
        # （这里是模式选择页，不是 world）被自信地认成 world。
        # 闸门判据：整张界面图里**有没有任何外部证据**（任一未被排斥否决的界面的
        # 模板命中 / OCR 关键词 / OCR 语义组）。没有 -> 直接拒识，不给 NN 独断的余地。
        zero_evidence_reject = False
        if self.cfg.reject_nn_only and best is not None:
            # 「有界面被**排斥证据**否决」本身就是外部证据（排斥词 / 排斥锚点 / OCR 排斥组），
            # 此时该走排斥分支给出"被排斥证据否决"的理由，不能被零证据闸门抢走。
            # 注意：**只认 exclusion_veto**（排斥证据），不认「必需锚点缺失」这类结构性否决 ——
            # 真实界面图里 8 个界面带 required_anchors，几乎每帧都产生结构性否决；
            # 若把它当成外部证据，零证据闸门在真实图上就永远不触发（round34 独立复核实测发现）。
            has_exclusion_evidence = any(b.exclusion_veto for b in breakdowns)
            has_external_evidence = any(
                not b.veto and (b.template > 0.0 or b.ocr > 0.0 or b.ocr_semantic)
                for b in breakdowns
            )
            zero_evidence_reject = (not has_external_evidence) and (not has_exclusion_evidence)
            if zero_evidence_reject:
                # 写进 evidence：下面收尾会用 best.evidence 覆盖 est.reason，
                # 不留标记的话 GUI/日志看不到"为什么不动手"。
                best.evidence.append("零外部证据(无模板/OCR命中):NN独断不采信->拒识")

        est = self._finalize(
            best, main_pool, overlays, nn, nn_known, vetoed_labels, perc,
            zero_evidence_reject=zero_evidence_reject,
        )
        est.sources = {
            "template": round(best.template, 4) if best else 0.0,
            "ocr": round(best.ocr, 4) if best else 0.0,
            "ocr_semantic": bool(best.ocr_semantic) if best else False,
            "nn": round(best.nn, 4) if best else 0.0,
            "agree": round(best.agree_bonus, 4) if best else 0.0,
            "overlays": overlays,
        }
        if self.cfg.explain and best is not None and best.evidence:
            est.reason = "; ".join(best.evidence[:6])

        ms = (time.perf_counter() - t0) * 1000
        self.stats["calls"] += 1
        self.stats["total_ms"] += ms
        self.stats["by_screen"][est.screen_id] = self.stats["by_screen"].get(est.screen_id, 0) + 1
        if est.is_unknown:
            self.stats["unknown"] += 1
        n_src = sum(1 for k in ("template", "ocr", "nn") if float(est.sources.get(k, 0)) > 0.05)
        if n_src >= 2:
            self.stats["agreed"] += 1
        else:
            self.stats["disagreed"] += 1
        self.stats["vetoed"] += sum(1 for b in breakdowns if b.veto)
        self._last = est
        return est

    # ------------------------------------------------------------------ #
    def _finalize(
        self,
        best: ScoreBreakdown | None,
        main_pool: list[ScoreBreakdown],
        overlays: list[tuple[str, float]],
        nn: NnPrediction | None,
        nn_known: bool,
        vetoed_labels: set[str],
        perc: Perception,
        zero_evidence_reject: bool = False,
    ) -> ScreenEstimate:
        candidates = [(b.screen_id, round(b.total, 4)) for b in main_pool[:5]]
        labels: dict[str, float] = {}
        if best is not None:
            labels[best.screen_id] = round(min(1.0, best.total), 4)
        for sid, sc in overlays:
            labels[sid] = sc

        # 情况 0：零外部证据 -> 必须拒识（NN 独断不算证据）
        # 放在"情况 1"之前：那一分支里的 nn_only_threshold 闸门在 best.total > 0 时不可达
        # （NN 加权 1.15*p 必然把 total 抬过 unknown_threshold），零证据帧会从它旁边绕过去。
        if zero_evidence_reject and best is not None:
            # 置信度给 0：这是"证据不足所以拒识"，不是"有把握地拒识"。
            # 沿用 best.total 会得到 0.98 这种数字，GUI/日志会被误导成高置信的已知判断。
            return ScreenEstimate(
                UNKNOWN, 0.0, known=False,
                candidates=candidates, labels=labels,
                reason="零外部证据（无模板/OCR命中），NN 独断不采信 -> 拒识",
            )

        # 情况 1：完全无证据
        if best is None or best.total <= 0:
            if nn is not None and not nn_known and self.cfg.accept_nn_fallback is False:
                return ScreenEstimate(UNKNOWN, 0.0, known=False, candidates=candidates,
                                      labels=labels, reason="无任何证据且神经网络拒识")
            if nn is not None and nn.labels:
                top_label, top_p = nn.top
                if top_label in vetoed_labels:
                    return ScreenEstimate(
                        UNKNOWN, 0.0, known=False, candidates=candidates, labels=labels,
                        reason=f"神经网络候选 {top_label} 被排斥证据否决",
                    )
                if top_p >= self.cfg.nn_only_threshold and top_label in self.graph:
                    return ScreenEstimate(top_label, round(top_p, 4), known=nn_known,
                                          candidates=candidates, labels={top_label: round(top_p, 4)},
                                          reason=f"仅神经网络证据 p={top_p:.3f}")
            return ScreenEstimate(UNKNOWN, 0.0, known=False, candidates=candidates, labels=labels,
                                  reason="模板/OCR/神经网络均无有效证据")

        # 情况 2：模板 + OCR 强证据（即使 NN 不同意也接受，但记录分歧）
        strong = (best.template >= self.cfg.strong_template_score and best.ocr > 0.2) or best.ocr_semantic
        # 情况 3：分数太低 -> 拒识，不再把低置信最高分当作已知界面。
        if best.total < self.cfg.unknown_threshold and not strong:
            # 置信度必须落在 [0,1]：best.total 是三路加权之和，可能 >1
            # （实测：非游戏画面被判 unknown 时曾返回 1.0422，界面显示与采集闸门都会被误导）。
            return ScreenEstimate(UNKNOWN, round(min(1.0, max(0.0, best.total)), 4), known=False,
                                  candidates=candidates, labels=labels,
                                  reason=f"证据不足({best.total:.3f}<{self.cfg.unknown_threshold})")

        if best.screen_id == UNKNOWN:
            return ScreenEstimate(UNKNOWN, round(min(1.0, max(0.0, best.total)), 4), known=False,
                                  candidates=candidates, labels=labels, reason="神经网络拒识标签胜出")

        # 情况 4：正常判定
        conf = min(1.0, best.total)
        known = True
        if nn is not None and not nn_known and best.template < 0.5 and not best.ocr_semantic:
            # 完整 OCR 语义组或强模板可覆盖 NN 的 known=false；NN 概率本身不能覆盖 OOD。
            known = False
            conf = min(conf, 0.5)
        # 与第二名的差距也是置信度的一部分（区分度）
        if len(main_pool) > 1:
            gap = best.total - main_pool[1].total
            margin = min(1.0, max(0.0, gap) / max(best.total, 1e-6))
            conf = min(1.0, round(0.72 * conf + 0.28 * margin, 4))
        # --- 已知判定必须与对外报告的置信同口径（round35 G38）---
        # 上面情况 3 的闸门量的是**原始加权总分** best.total，而这里报告出去的是
        # **最终置信** conf（扣掉区分度之后）。两个候选打平时 margin=0，conf 塌到
        # 0.72*total，于是出现「过了总分闸门、但置信低于阈值」的矛盾判定：
        # known=true 而 confidence < unknown_threshold（实测 0.3356 < 0.45）。
        # 融合层的 known 会让引擎把这张弱猜测当已知界面继续规划动作，所以这里补一道
        # 与报告置信同口径的闸门：最终置信不过线就不宣称已知（强证据除外）。
        if known and conf < self.cfg.min_known_confidence and not strong:
            message = (f"置信不足({conf:.3f}<{self.cfg.min_known_confidence}):"
                       "候选打平/证据弱，不判已知界面")
            # estimate() 收尾会用 best.evidence 覆盖 est.reason，所以说明必须
            # 写进 evidence；插到最前面，保证不会被 [:6] 截掉。
            best.evidence.insert(0, message)
            return ScreenEstimate(
                UNKNOWN, round(min(1.0, max(0.0, conf)), 4), known=False,
                candidates=candidates, labels=labels, reason=message,
            )
        return ScreenEstimate(best.screen_id, conf, known=known, candidates=candidates,
                              labels=labels, reason="; ".join(best.evidence[:6]))

    # ------------------------------------------------------------------ #
    @property
    def last(self) -> ScreenEstimate | None:
        return self._last

    @property
    def last_breakdown(self) -> list[ScoreBreakdown]:
        return list(self._last_breakdown)

    def explain(self, screen_id: str | None = None) -> dict[str, Any]:
        sid = screen_id or (self._last.screen_id if self._last else "")
        for b in self._last_breakdown:
            if b.screen_id == sid:
                return {
                    "screen_id": b.screen_id,
                    "template": round(b.template, 4),
                    "ocr": round(b.ocr, 4),
                    "ocr_semantic": b.ocr_semantic,
                    "nn": round(b.nn, 4),
                    "agree_bonus": round(b.agree_bonus, 4),
                    "total": round(b.total, 4),
                    "veto": b.veto,
                    "evidence": b.evidence,
                }
        return {"screen_id": sid, "note": "无该界面的打分明细"}

    def top_candidates(self, n: int = 5) -> list[dict[str, Any]]:
        out = []
        for b in sorted(
            self._last_breakdown,
            key=lambda z: (
                -z.total,
                -(self.graph.get(z.screen_id).tie_priority if self.graph.get(z.screen_id) else 0),
            ),
        )[:n]:
            out.append({
                "screen_id": b.screen_id,
                "total": round(b.total, 4),
                "template": round(b.template, 4),
                "ocr": round(b.ocr, 4),
                "ocr_semantic": b.ocr_semantic,
                "nn": round(b.nn, 4),
                "veto": b.veto,
                "evidence": list(b.evidence[:6]),
            })
        return out

    @property
    def avg_ms(self) -> float:
        return self.stats["total_ms"] / self.stats["calls"] if self.stats["calls"] else 0.0


# --------------------------------------------------------------------------- #
# 供决策层复用的工具：从 Perception 里找"该点哪里"
# --------------------------------------------------------------------------- #
def locate_template(perc: Perception, template_id: str, min_score: float = 0.0) -> Rect | None:
    hit = perc.find(template_id, min_score)
    return hit.rect if hit else None


def locate_text(perc: Perception, keyword: str) -> Rect | None:
    hit: OcrHit | None = perc.text_contains(keyword)
    return hit.rect if hit else None


def pick_click_target(perc: Perception, template_id: str = "", keyword: str = "",
                      region: Rect | None = None, min_score: float = 0.0) -> tuple[int, int] | None:
    """按优先级 模板 > 文字 找到点击坐标（逻辑坐标）。"""
    if template_id:
        for h in perc.find_all(template_id, min_score):
            if region is None or region.contains(*h.rect.center):
                return h.rect.center
    if keyword:
        for h in perc.texts:
            if keyword in h.text and (region is None or region.contains(*h.rect.center)):
                return h.rect.center
    return None
