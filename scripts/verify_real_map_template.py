"""验证真实地图标题模板在多截图、多分辨率下的正负例表现；不连接游戏、不发送输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402


def parse_scales(value: str) -> list[float]:
    scales = [float(item.strip()) for item in value.split(",") if item.strip()]
    if not scales or any(not np.isfinite(scale) or scale <= 0 for scale in scales):
        raise ValueError("--scales 必须是逗号分隔的正数")
    return scales


def _read_image(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"图片无法解码: {path}")
    return image


def _save_png(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError(f"PNG 编码失败: {path}")
    encoded.tofile(str(path))


def run_verification(
    *,
    positive_images: list[str | Path],
    negative_images: list[str | Path],
    out_dir: str | Path,
    template_id: str = "real/map/title_real",
    assets_root: str | Path = "assets/templates",
    min_score: float = 0.90,
    scales: list[float] | None = None,
) -> tuple[dict[str, Any], int]:
    if not positive_images:
        raise ValueError("至少需要一张正例图片")
    if not np.isfinite(min_score) or not 0 <= min_score <= 1:
        raise ValueError("min_score 必须在 0~1 之间")
    scale_values = scales or [1.0]
    directory = Path(out_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "real_map_template_report.json"

    store = AssetStore(root=assets_root, namespaces=("mock", "real"))
    store.load_index(force=True)
    template = store.get(template_id)
    matcher = TemplateMatcher(store, MatcherConfig())

    results: list[dict[str, Any]] = []
    for kind, paths in (("positive", positive_images), ("negative", negative_images)):
        for raw_path in paths:
            source = Path(raw_path).resolve()
            image = _read_image(source)
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            for scale in scale_values:
                if scale == 1.0:
                    scaled = image
                else:
                    scaled = cv2.resize(
                        image,
                        (max(8, int(round(image.shape[1] * scale))),
                         max(8, int(round(image.shape[0] * scale)))),
                        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                    )
                frame = Frame(image=scaled, seq=len(results) + 1, source=str(source))
                started = time.perf_counter()
                hits = matcher.match_one(frame, template_id, threshold=0.0)
                elapsed_ms = (time.perf_counter() - started) * 1000
                best = max(hits, key=lambda hit: hit.score) if hits else None
                score = float(best.score) if best is not None else 0.0
                passed = score >= min_score if kind == "positive" else score < min_score
                item = {
                    "kind": kind,
                    "path": str(source),
                    "sha256": source_hash,
                    "source_size": [int(image.shape[1]), int(image.shape[0])],
                    "scale": scale,
                    "scaled_size": [int(scaled.shape[1]), int(scaled.shape[0])],
                    "score": round(score, 6),
                    "threshold": min_score,
                    "passed": passed,
                    "elapsed_ms": round(elapsed_ms, 3),
                    "rect": list(best.rect.as_tuple()) if best is not None else None,
                }
                results.append(item)
                if best is not None and scale == 1.0:
                    annotated = frame.logical.copy()
                    cv2.rectangle(
                        annotated,
                        (best.rect.x, best.rect.y),
                        (best.rect.x2, best.rect.y2),
                        (0, 255, 0) if passed else (0, 0, 255),
                        2,
                    )
                    _save_png(directory / f"{kind}_{len(results):03d}.png", annotated)

    positives = [item for item in results if item["kind"] == "positive"]
    negatives = [item for item in results if item["kind"] == "negative"]
    summary = {
        "positive_total": len(positives),
        "positive_passed": sum(item["passed"] for item in positives),
        "negative_total": len(negatives),
        "negative_passed": sum(item["passed"] for item in negatives),
        "min_positive_score": min((item["score"] for item in positives), default=0.0),
        "max_negative_score": max((item["score"] for item in negatives), default=0.0),
        "avg_elapsed_ms": round(sum(item["elapsed_ms"] for item in results) / max(1, len(results)), 3),
        "all_passed": all(item["passed"] for item in results),
    }
    report = {
        "schema_version": 1,
        "template_id": template_id,
        "template_path": str(template.path),
        "template_threshold": float(template.threshold),
        "min_score": min_score,
        "scales": scale_values,
        "summary": summary,
        "results": results,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, 0 if summary["all_passed"] else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证真实地图标题模板的多截图/多分辨率一致性")
    parser.add_argument("--positive-image", action="append", required=True)
    parser.add_argument("--negative-image", action="append", default=[])
    parser.add_argument("--out-dir", default="data/reports/real_map_template")
    parser.add_argument("--template", default="real/map/title_real")
    parser.add_argument("--assets-root", default="assets/templates")
    parser.add_argument("--min-score", type=float, default=0.90)
    parser.add_argument("--scales", default="0.75,1.0,1.25")
    args = parser.parse_args(argv)
    try:
        report, exit_code = run_verification(
            positive_images=args.positive_image,
            negative_images=args.negative_image,
            out_dir=args.out_dir,
            template_id=args.template,
            assets_root=args.assets_root,
            min_score=args.min_score,
            scales=parse_scales(args.scales),
        )
    except Exception as exc:
        print(json.dumps({"error_type": type(exc).__name__, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
