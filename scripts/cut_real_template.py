"""从一张真实帧裁出模板并登记进素材索引（可复跑、可复用）。

用途：给界面图补真实锚点（如标题屏 login）。合成帧不能当真实素材，本脚本只接受
真实窗口截图（source_kind=window_capture/offline_image 的素材帧）。

用法：
    python scripts/cut_real_template.py --image data/real_frames/login_live_20261129/frame_00_initial.png \
        --screen login --name icon_update_real --rect 1811,150,37,36 --label 更新 --kind icon

写入：assets/templates/real/<screen>/<name>_<ns>.png + assets/templates/real/index.yaml + thresholds.yaml。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import ASSETS_DIR  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Rect  # noqa: E402
from scripts.capture_templates import save_template  # noqa: E402

ensure_utf8_stdio()


def parse_rect(text: str) -> Rect:
    parts = [int(p) for p in text.replace(" ", "").split(",")]
    if len(parts) != 4:
        raise SystemExit("--rect 必须是 x,y,w,h")
    return Rect(*parts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--screen", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--rect", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--text", default="")
    ap.add_argument("--kind", default="icon", choices=("button", "icon", "title", "text"))
    ap.add_argument("--threshold", type=float, default=0.9)
    ap.add_argument("--out", default=None, help="可选：把登记结果写到该 JSON")
    a = ap.parse_args()

    image_path = Path(a.image)
    if not image_path.is_file():
        raise SystemExit(f"图片不存在：{image_path}")
    image = cv2.imread(str(image_path))
    if image is None:
        raise SystemExit(f"图片读不出来：{image_path}")
    rect = parse_rect(a.rect)
    entry = save_template(image, rect, ASSETS_DIR / "templates", a.screen, a.name,
                          a.label, a.text, a.threshold, a.kind)
    path = Path(entry["path"])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = {**entry, "sha256": digest, "source_image": str(image_path),
              "source_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest()}
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())