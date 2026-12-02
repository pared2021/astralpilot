"""离线回放真实帧，验证 guide_page 严格语义捕获门禁；不连接游戏或发送输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import Config  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402
from scripts.capture_real_target import _perceive, _semantic_match  # noqa: E402


def verify(
    image_path: str | Path,
    *,
    expect: str = "reject",
    min_confidence: float | None = None,
    fixture: bool = False,
) -> dict[str, Any]:
    if expect not in ("capture", "reject"):
        raise ValueError("expect 必须为 capture/reject")
    path = Path(image_path).expanduser().resolve()
    data = path.read_bytes()
    cfg = Config.load()
    threshold = float(
        cfg.get("perception.fusion.unknown_threshold", 0.45)
        if min_confidence is None else min_confidence
    )
    if not 0 <= threshold <= 1:
        raise ValueError("min_confidence 必须位于 [0, 1]")
    perception = _perceive(cfg, path)
    semantic_match, ocr_texts, matched_groups = _semantic_match(
        "guide_page", perception.get("ocr"),
    )
    screen_id = str(perception.get("screen_id") or "")
    known = perception.get("known") is True
    confidence = float(perception.get("confidence") or 0.0)
    would_capture = bool(
        semantic_match and screen_id == "guide_page"
        and known and confidence >= threshold
    )
    passed = would_capture == (expect == "capture")
    return {
        "schema_version": 1,
        "mode": "offline_guide_page_capture_gate_verifier",
        "passed": passed,
        "expect": expect,
        "fixture": fixture,
        "image_path": str(path),
        "image_sha256": hashlib.sha256(data).hexdigest(),
        "screen_id": screen_id,
        "known": known,
        "confidence": confidence,
        "min_confidence": threshold,
        "semantic_match": semantic_match,
        "matched_groups": matched_groups,
        "ocr_texts": ocr_texts,
        "ocr": perception.get("ocr") or [],
        "would_capture": would_capture,
        "real_game_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "model_trained": False,
        "coverage_counted": False,
        "dataset_imported": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="离线验证指南页严格语义捕获门禁")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--expect", choices=("capture", "reject"), default="reject")
    parser.add_argument("--min-confidence", type=float, default=None)
    parser.add_argument("--fixture", action="store_true", help="标记为合成/测试帧，不计真实覆盖")
    args = parser.parse_args(argv)
    try:
        report = verify(
            args.image,
            expect=args.expect,
            min_confidence=args.min_confidence,
            fixture=args.fixture,
        )
        write_report(Path(args.out_report).expanduser().resolve(), report)
    except Exception:
        traceback.print_exc()
        return 1
    print(json.dumps({
        "passed": report["passed"],
        "expect": report["expect"],
        "screen_id": report["screen_id"],
        "known": report["known"],
        "confidence": report["confidence"],
        "semantic_match": report["semantic_match"],
        "matched_groups": report["matched_groups"],
        "would_capture": report["would_capture"],
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "coverage_counted": False,
    }, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
