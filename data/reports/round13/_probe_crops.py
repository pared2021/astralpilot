"""G8 裁剪候选筛选：登录界面真实模板的负对照选型。

对每个候选裁剪框（源帧 = login/frame_00_initial.png）：
  * 在其余 11 张登录帧上的最大相关分数（应高）
  * 在非登录真实帧（world/map/mail/main_menu/daily_* + 错窗桌面帧）上的最大分数（应低）
只读探查：不写素材。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

LOGIN_DIR = ROOT / "data" / "real_frames" / "login_live_20261129"
FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"
WRONG_DIR = ROOT / "data" / "real_captures"


def score_crop(tpl: np.ndarray, frame: np.ndarray, rect: tuple[int, int, int, int], pad: int = 60) -> float:
    x, y, w, h = rect
    H, W = frame.shape[:2]
    x0 = max(0, x - pad); y0 = max(0, y - pad)
    x1 = min(W, x + w + pad); y1 = min(H, y + h + pad)
    roi = frame[y0:y1, x0:x1]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def main() -> int:
    src_path = LOGIN_DIR / "frame_00_initial.png"
    src = cv2.imread(str(src_path))
    gray_src = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY)

    # 候选裁剪框：(名称, x, y, w, h)
    candidates = [
        ("icon_announce", 1811, 58, 36, 29),
        ("icon_update", 1811, 150, 37, 36),
        ("icon_settings", 1816, 252, 21, 21),
        ("icon_logout", 1811, 353, 34, 20),
        ("icon_power", 1817, 447, 25, 24),
        ("text_click_enter", 895, 995, 130, 38),
    ]

    frames = json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]
    login_paths = [f for f in frames if f["label"] == "login"]
    other_paths = [f for f in frames if f["label"] != "login"]
    wrong: list[str] = []
    if WRONG_DIR.exists():
        # 抓错窗的帧在 <会话>/<attempt>/frame.png（round14 修：原来写 "*/*.png" 匹配 0，空跑）
        for p in sorted(WRONG_DIR.glob("*/*/frame.png")):
            wrong.append(str(p))

    out: dict[str, dict] = {}
    for name, x, y, w, h in candidates:
        tpl = gray_src[y:y + h, x:x + w]
        if tpl.size == 0:
            continue
        login_scores = []
        for f in login_paths:
            if Path(f["path"]).name == src_path.name:
                continue
            img = cv2.imread(f["path"])
            if img is None:
                continue
            login_scores.append(round(score_crop(tpl, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (x, y, w, h)), 4))
        other_scores = []
        for f in other_paths:
            img = cv2.imread(f["path"])
            if img is None:
                continue
            other_scores.append((f["label"], round(score_crop(tpl, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (x, y, w, h)), 4)))
        wrong_scores = []
        for p in wrong:
            img = cv2.imread(p)
            if img is None:
                continue
            wrong_scores.append(round(score_crop(tpl, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (x, y, w, h)), 4))
        out[name] = {
            "rect": [x, y, w, h],
            "login_min": min(login_scores) if login_scores else None,
            "login_max": max(login_scores) if login_scores else None,
            "login_scores": login_scores,
            "other_max": max((s for _, s in other_scores), default=None),
            "other_top": sorted(other_scores, key=lambda t: -t[1])[:3],
            "wrong_max": max(wrong_scores) if wrong_scores else None,
        }

    dest = ROOT / "data" / "reports" / "round13" / "_probe_crops.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, v in out.items():
        print(f"{name:>18} rect={v['rect']} login[{v['login_min']}..{v['login_max']}] other_max={v['other_max']} wrong_max={v['wrong_max']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())