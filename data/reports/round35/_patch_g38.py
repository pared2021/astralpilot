#!/usr/bin/env python3
"""round35 G38 patch: the known-gate must share the caliber of the reported confidence.

Byte-level patches so CRLF/LF line endings are preserved exactly.
Every replacement must match exactly once; otherwise the script aborts.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"D:\xiix")
CRLF = b"\r\n"
LF = b"\n"


def patch(rel: str, old: bytes, new: bytes, *, eol: bytes) -> str:
    path = ROOT / rel
    data = path.read_bytes()
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"FAIL {rel}: pattern count={count} (expected 1)")
    data = data.replace(old, new)
    path.write_bytes(data)
    after = path.read_bytes()
    crlf = after.count(CRLF)
    lf = after.count(LF)
    only_lf = lf - crlf
    if eol == CRLF and only_lf:
        raise SystemExit(f"FAIL {rel}: mixed line endings (only_lf={only_lf})")
    if eol == LF and crlf:
        raise SystemExit(f"FAIL {rel}: unexpected CRLF ({crlf})")
    return f"{rel}: patched, crlf={crlf} lf={lf} only_lf={only_lf}"


log = []

old = (
    "    nn_bonus_when_agree: float = 0.12\r\n"
    "    unknown_threshold: float = 0.45\r\n"
).encode("utf-8")
new = (
    "    nn_bonus_when_agree: float = 0.12\r\n"
    "    unknown_threshold: float = 0.45\r\n"
    "    #: 宣称\u201c已知\u201d所需的最低**最终置信度**（与对外报告的 confidence 同口径）。\r\n"
    "    #: 根因（round35 实测）：原来的拒识闸门只作用在**原始加权总分** best.total 上，\r\n"
    "    #: 而报告出去的 confidence 是扣掉区分度（margin）之后的值 —— 两个候选打平时\r\n"
    "    #: margin=0、conf 塌到 0.72*total，于是出现「known=true 但置信 0.34 < unknown_threshold 0.45」\r\n"
    "    #: 的自相矛盾判定（真实帧 m2_01_confirm.png：删除邮件二次确认框，背景被游戏模糊，\r\n"
    "    #: phone_menu 与 mail 打平 -> known=true、confidence=0.3356）。\r\n"
    "    #: GUI 的识别检查闸门（gui/pages/tasks.py）本来就要求 confidence >= 阈值，\r\n"
    "    #: 融合层却没有 -> 两层口径不一致。默认与 unknown_threshold 同值。\r\n"
    "    min_known_confidence: float = 0.45\r\n"
).encode("utf-8")
log.append(patch("astralpilot/cognition/state.py", old, new, eol=CRLF))

old = (
    "        # 与第二名的差距也是置信度的一部分（区分度）\r\n"
    "        if len(main_pool) > 1:\r\n"
    "            gap = best.total - main_pool[1].total\r\n"
    "            margin = min(1.0, max(0.0, gap) / max(best.total, 1e-6))\r\n"
    "            conf = min(1.0, round(0.72 * conf + 0.28 * margin, 4))\r\n"
    "        return ScreenEstimate(best.screen_id, conf, known=known, candidates=candidates,\r\n"
    "                              labels=labels, reason=\"; \".join(best.evidence[:6]))\r\n"
).encode("utf-8")
new = (
    "        # 与第二名的差距也是置信度的一部分（区分度）\r\n"
    "        if len(main_pool) > 1:\r\n"
    "            gap = best.total - main_pool[1].total\r\n"
    "            margin = min(1.0, max(0.0, gap) / max(best.total, 1e-6))\r\n"
    "            conf = min(1.0, round(0.72 * conf + 0.28 * margin, 4))\r\n"
    "        # --- 已知判定必须与对外报告的置信同口径（round35 G38）---\r\n"
    "        # 上面情况 3 的闸门量的是**原始加权总分** best.total，而这里报告出去的是\r\n"
    "        # **最终置信** conf（扣掉区分度之后）。两个候选打平时 margin=0，conf 塌到\r\n"
    "        # 0.72*total，于是出现「过了总分闸门、但置信低于阈值」的矛盾判定：\r\n"
    "        # known=true 而 confidence < unknown_threshold（实测 0.3356 < 0.45）。\r\n"
    "        # 融合层的 known 会让引擎把这张弱猜测当已知界面继续规划动作，所以这里补一道\r\n"
    "        # 与报告置信同口径的闸门：最终置信不过线就不宣称已知（强证据除外）。\r\n"
    "        if known and conf < self.cfg.min_known_confidence and not strong:\r\n"
    "            return ScreenEstimate(\r\n"
    "                UNKNOWN, round(min(1.0, max(0.0, conf)), 4), known=False,\r\n"
    "                candidates=candidates, labels=labels,\r\n"
    "                reason=(f\"置信不足({conf:.3f}<{self.cfg.min_known_confidence}):\"\r\n"
    "                       \"候选打平/证据弱，不判已知界面\"),\r\n"
    "            )\r\n"
    "        return ScreenEstimate(best.screen_id, conf, known=known, candidates=candidates,\r\n"
    "                              labels=labels, reason=\"; \".join(best.evidence[:6]))\r\n"
).encode("utf-8")
log.append(patch("astralpilot/cognition/state.py", old, new, eol=CRLF))

old = '            "unknown_threshold": 0.45,\r\n'.encode("utf-8")
new = (
    '            "unknown_threshold": 0.45,\r\n'
    '            # 宣称\u201c已知\u201d的最低最终置信度（与对外报告的 confidence 同口径，round35 G38）\r\n'
    '            "min_known_confidence": 0.45,\r\n'
).encode("utf-8")
log.append(patch("astralpilot/core/config.py", old, new, eol=CRLF))

old = (
    '        unknown_threshold=float(f.get("unknown_threshold", 0.45)),\r\n'
    "    ))\r\n"
).encode("utf-8")
new = (
    '        unknown_threshold=float(f.get("unknown_threshold", 0.45)),\r\n'
    '        min_known_confidence=float(f.get("min_known_confidence",\r\n'
    '                                        f.get("unknown_threshold", 0.45))),\r\n'
    "    ))\r\n"
).encode("utf-8")
log.append(patch("astralpilot/runtime/bootstrap.py", old, new, eol=CRLF))

old = (
    '                unknown_threshold=float(fusion.get("unknown_threshold", 0.45)),\n'
    "            ))\n"
).encode("utf-8")
new = (
    '                unknown_threshold=float(fusion.get("unknown_threshold", 0.45)),\n'
    '                min_known_confidence=float(fusion.get("min_known_confidence",\n'
    '                                                    fusion.get("unknown_threshold", 0.45))),\n'
    "            ))\n"
).encode("utf-8")
log.append(patch("astralpilot/gui/workers.py", old, new, eol=LF))

old = (
    '        threshold = float(self.ctx.cfg.get("perception.fusion.unknown_threshold", 0.45))\n'
).encode("utf-8")
new = (
    "        # 识别检查必须与融合层同口径（round35 G38）：融合层现在要求\n"
    '        # 「最终置信 >= min_known_confidence」才宣称已知，这里读同一个键，\n'
    '        # 避免 GUI 与融合层各判各的（原来这里读 unknown_threshold，融合层不读它）。\n'
    "        threshold = float(self.ctx.cfg.get(\n"
    '            "perception.fusion.min_known_confidence",\n'
    '            self.ctx.cfg.get("perception.fusion.unknown_threshold", 0.45),\n'
    "        ))\n"
).encode("utf-8")
log.append(patch("astralpilot/gui/pages/tasks.py", old, new, eol=LF))

print("\n".join(log))
