"""G8 探查：真实标题屏帧的近重复切分 + 右侧静态图标定位。

只读探查：不写素材、不改界面图，只输出切分建议与候选裁剪框。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402

LOGIN_DIR = ROOT / "data" / "real_frames" / "login_live_20261129"


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def find_icons(gray: np.ndarray) -> list[dict]:
    """在右侧竖排按钮列里找白色图标连通域。"""
    roi = gray[0:1080, 1790:1920]
    mask = (roi > 200).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if area < 60 or w > 120 or h > 120:
            continue
        if w < 8 or h < 8:
            continue
        out.append({"x": int(x) + 1790, "y": int(y), "w": int(w), "h": int(h), "area": int(area)})
    out.sort(key=lambda d: d["y"])
    return out


def main() -> int:
    frames = sorted(p for p in LOGIN_DIR.glob("frame_*.png"))
    hashes: dict[str, int] = {}
    icons: dict[str, list] = {}
    for p in frames:
        img = cv2.imread(str(p))
        if img is None:
            print(f"[warn] 读不到 {p}")
            continue
        hashes[p.name] = int(perceptual_hash(img))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        icons[p.name] = find_icons(gray)
    names = list(hashes)
    matrix = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            matrix[f"{a}|{b}"] = hamming(hashes[a], hashes[b])
    dist = {
        "frames": names,
        "perceptual_hash": {k: hex(v) for k, v in hashes.items()},
        "pairwise_hamming": matrix,
        "icons": icons,
    }
    out = ROOT / "data" / "reports" / "round13" / "_probe_login.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dist, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"frames": len(names), "min_pair": min(matrix.values()) if matrix else None,
                      "pairs_le8": sum(1 for v in matrix.values() if v <= 8)}, ensure_ascii=False))
    for name in names[:3]:
        print(name, json.dumps(icons[name], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())