from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.core.types import Frame, Rect  # noqa: E402
from astralpilot.perception.assets import AssetStore  # noqa: E402
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher  # noqa: E402


def _entries(value: Any, field: str) -> list[dict[str, str]]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} 必须是非空列表")
    out: list[dict[str, str]] = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            out.append({"path": item, "screen_id": "unspecified"})
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            screen_id = item.get("screen_id", "unspecified")
            if not isinstance(screen_id, str) or not re.fullmatch(r"[A-Za-z0-9_]+", screen_id):
                raise ValueError(f"{field}[{index}].screen_id 格式无效")
            out.append({"path": item["path"], "screen_id": screen_id})
        else:
            raise ValueError(f"{field}[{index}] 必须是路径或包含 path 的对象")
    return out


def load_manifest(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("验证清单必须是 JSON 对象")
    template_id = data.get("template_id")
    if not isinstance(template_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_]+/[A-Za-z0-9_]+/[A-Za-z0-9_]+", template_id
    ):
        raise ValueError("template_id 必须使用 namespace/screen/name 格式")
    positive = _entries(data.get("positive"), "positive")
    negative = _entries(data.get("negative"), "negative")
    positive_paths = {resolve(item["path"]) for item in positive}
    negative_paths = {resolve(item["path"]) for item in negative}
    if positive_paths & negative_paths:
        raise ValueError("同一截图不能同时出现在 positive 和 negative 中")
    threshold = data.get("threshold")
    if threshold is not None and (
        isinstance(threshold, bool) or not isinstance(threshold, (int, float))
        or not math.isfinite(threshold) or not 0 < threshold <= 1
    ):
        raise ValueError("threshold 必须位于 (0, 1]")
    min_recall = data.get("min_positive_recall", 1.0)
    max_fpr = data.get("max_negative_fpr", 0.0)
    for name, value in (("min_positive_recall", min_recall), ("max_negative_fpr", max_fpr)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise ValueError(f"{name} 必须位于 [0, 1]")
    source = data.get("source", "unlabeled")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source 必须是非空字符串")
    return {
        "template_id": template_id,
        "assets_root": data.get("assets_root", "assets/templates"),
        "threshold": threshold,
        "min_positive_recall": float(min_recall),
        "max_negative_fpr": float(max_fpr),
        "source": source,
        "positive": positive,
        "negative": negative,
    }


def _read_frame(path: Path, seq: int) -> Frame:
    if not path.is_file():
        raise FileNotFoundError(f"截图不存在: {path}")
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"截图无法解码: {path}")
    height, width = image.shape[:2]
    if abs(width / height - 16 / 9) > 1e-6:
        raise ValueError(f"截图必须为 16:9，实际为 {width}x{height}: {path}")
    return Frame(image=image, seq=seq, source="template-validation-file")


def _best_match(matcher: TemplateMatcher, frame: Frame, template_id: str,
                region: Rect | None, threshold: float) -> dict[str, Any]:
    started = time.perf_counter()
    # 阈值设为 -1 保留最高分，避免未命中时丢失可用于标定的负样本分数。
    hits = matcher.match_one(frame, template_id, threshold=-1.0, region=region)
    elapsed_ms = (time.perf_counter() - started) * 1000
    if not hits:
        raise RuntimeError(f"无法计算最高匹配分: {template_id}")
    best = max(hits, key=lambda hit: hit.score)
    return {
        "score": round(float(best.score), 8),
        "rect": list(best.rect.as_tuple()),
        "hits_at_threshold": sum(hit.score >= threshold for hit in hits),
        "elapsed_ms": round(elapsed_ms, 3),
    }


def _measure(entries: list[dict[str, str]], kind: str, store: AssetStore,
             template_id: str, threshold: float) -> list[dict[str, Any]]:
    matcher = TemplateMatcher(store, MatcherConfig(scales=(1.0,), use_pyramid=False))
    asset = store.get(template_id)
    expected = asset.search_rect() if asset.rect is not None else None
    rows: list[dict[str, Any]] = []
    for seq, item in enumerate(entries, start=1):
        path = resolve(item["path"])
        frame = _read_frame(path, seq)
        row: dict[str, Any] = {
            "kind": kind,
            "path": str(path),
            "screen_id": item["screen_id"],
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "width": frame.width,
            "height": frame.height,
            "expected": _best_match(matcher, frame, template_id, expected, threshold),
            "full_screen": _best_match(matcher, frame, template_id, None, threshold),
        }
        row["expected"]["matched"] = row["expected"]["score"] >= threshold
        row["full_screen"]["matched"] = row["full_screen"]["score"] >= threshold
        rows.append(row)
    return rows


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"n": 0, "matched": 0, "rate": None}
    matched = sum(bool(row["expected"]["matched"]) for row in rows)
    return {
        "n": len(rows),
        "matched": matched,
        "rate": matched / len(rows),
        "max_expected_score": max(row["expected"]["score"] for row in rows),
        "min_expected_score": min(row["expected"]["score"] for row in rows),
        "avg_expected_ms": sum(row["expected"]["elapsed_ms"] for row in rows) / len(rows),
        "avg_full_screen_ms": sum(row["full_screen"]["elapsed_ms"] for row in rows) / len(rows),
    }


def run_validation(manifest_path: Path, threshold_override: float | None = None) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    store = AssetStore(root=resolve(manifest["assets_root"]), namespaces=("real",))
    store.load_index(force=True)
    asset = store.get(manifest["template_id"])
    store.ensure_loaded(asset)
    threshold = asset.threshold if threshold_override is None else threshold_override
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("有效阈值必须位于 (0, 1]")
    started = time.perf_counter()
    positive = _measure(manifest["positive"], "positive", store, manifest["template_id"], threshold)
    negative = _measure(manifest["negative"], "negative", store, manifest["template_id"], threshold)
    positive_metrics = _metrics(positive)
    negative_metrics = _metrics(negative)
    full_positive = sum(bool(row["full_screen"]["matched"]) for row in positive) / len(positive)
    full_negative = sum(bool(row["full_screen"]["matched"]) for row in negative) / len(negative)
    by_screen: dict[str, dict[str, Any]] = {}
    for row in negative:
        group = by_screen.setdefault(row["screen_id"], {"n": 0, "matched": 0, "max_score": -1.0})
        group["n"] += 1
        group["matched"] += int(row["expected"]["matched"])
        group["max_score"] = max(group["max_score"], row["expected"]["score"])
    for group in by_screen.values():
        group["false_positive_rate"] = group["matched"] / group["n"]
    passed = (
        positive_metrics["rate"] >= manifest["min_positive_recall"]
        and negative_metrics["rate"] <= manifest["max_negative_fpr"]
    )
    return {
        "manifest": str(manifest_path.resolve()),
        "dataset_source": manifest["source"],
        "template_id": manifest["template_id"],
        "template_path": str(asset.path),
        "threshold": threshold,
        "positive": positive_metrics,
        "negative": negative_metrics,
        "full_screen_positive_rate": full_positive,
        "full_screen_negative_fpr": full_negative,
        "negative_by_screen": by_screen,
        "gates": {
            "min_positive_recall": manifest["min_positive_recall"],
            "max_negative_fpr": manifest["max_negative_fpr"],
            "passed": passed,
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "results": positive + negative,
        "input_controller_created": False,
        "game_window_connected": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="离线验证模板正负样本；不连接游戏窗口或输入设备")
    parser.add_argument("--manifest", required=True, help="JSON 清单；相对路径按项目根目录解析")
    parser.add_argument("--threshold", type=float, default=None, help="覆盖模板阈值")
    parser.add_argument("--out", required=True, help="JSON 报告路径")
    args = parser.parse_args(argv)
    if args.threshold is not None and (
        not math.isfinite(args.threshold) or not 0 < args.threshold <= 1
    ):
        parser.error("threshold 必须位于 (0, 1]")
    try:
        report = run_validation(resolve(args.manifest), args.threshold)
        output = resolve(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"REPORT {output}")
        return 0 if report["gates"]["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
