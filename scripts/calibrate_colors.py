"""小地图颜色标定 CLI（真实游戏适配用，只读截图，不发送任何输入）。

非交互（可脚本化/可测试）：
    python scripts/calibrate_colors.py --image shot.png --kind enemy --point 160,160
交互（cv2 窗口）：左键采样当前 kind，数字键 1-8 切换 kind，s 打印 YAML，q 退出：
    python scripts/calibrate_colors.py --image shot.png --interactive
输出 YAML 片段可直接粘贴进配置 navigator.colors（或 assets 标定文件）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import yaml

from astralpilot.core.encoding import ensure_utf8_stdio
from astralpilot.perception.color_calib import KINDS, sample_hsv_range, wraps_hue


def main() -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="游戏截图路径（BGR 读取）")
    ap.add_argument("--kind", default="enemy", choices=KINDS)
    ap.add_argument("--point", help="x,y 逻辑坐标；缺省进入交互模式")
    ap.add_argument("--radius", type=int, default=3)
    ap.add_argument("--interactive", action="store_true")
    a = ap.parse_args()
    img = cv2.imread(a.image, cv2.IMREAD_COLOR)
    if img is None:
        print(f"无法读取图像: {a.image}", file=sys.stderr)
        return 2
    out: dict[str, list] = {}

    def take(kind: str, x: int, y: int) -> None:
        lo, hi = sample_hsv_range(img, x, y, a.radius)
        out[kind] = [lo, hi]
        note = "  # 色相回绕：请同时标定 enemy/enemy2 两段" if wraps_hue(lo, hi) else ""
        print(f"{kind}: [{lo}, {hi}]{note}")

    if a.point and not a.interactive:
        x, y = (int(v) for v in a.point.split(","))
        take(a.kind, x, y)
        print(yaml.safe_dump(out, allow_unicode=True, sort_keys=False))
        return 0

    state = {"kind": a.kind}
    win = "calibrate_colors (1-8 kind, click sample, s dump, q quit)"
    cv2.namedWindow(win)

    def on_mouse(event: int, x: int, y: int, flags: int, param) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            take(state["kind"], x, y)

    cv2.setMouseCallback(win, on_mouse)
    while True:
        cv2.imshow(win, img)
        k = cv2.waitKey(30) & 0xFF
        if k == ord("q"):
            break
        if k == ord("s"):
            print(yaml.safe_dump(out, allow_unicode=True, sort_keys=False))
        if ord("1") <= k <= ord("8"):
            state["kind"] = KINDS[k - ord("1")]
            print(f"当前 kind: {state['kind']}")
    cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())