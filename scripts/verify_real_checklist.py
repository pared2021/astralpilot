"""验证清单驱动的只读批量采集；使用明确标注的 mockgame 夹具。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts import audit_real_corpus, capture_real_checklist, capture_real_frame  # noqa: E402


def _contact_sheet(paths: list[Path], output: Path) -> None:
    sheet = np.zeros((3 * 300, 2 * 520, 3), dtype=np.uint8)
    for index, path in enumerate(paths):
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        thumb = cv2.resize(image, (480, 270), interpolation=cv2.INTER_AREA)
        row, column = divmod(index, 2)
        x, y = column * 520 + 20, row * 300 + 20
        sheet[y:y + 270, x:x + 480] = thumb
        cv2.putText(sheet, path.stem, (x, y + 292), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (255, 255, 255), 1, cv2.LINE_AA)
    if not cv2.imwrite(str(output), sheet):
        raise RuntimeError("联系表写入失败")


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证非战斗采集清单；不连接游戏或输入设备")
    parser.add_argument("--out-dir", default="data/reports/iteration76_real_checklist")
    parser.add_argument("--checklist", default=capture_real_checklist.DEFAULT_CHECKLIST)
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    fixtures = out_dir / "fixtures"
    corpus = out_dir / "corpus"
    fixtures.mkdir(parents=True, exist_ok=True)

    from mockgame.env import MockHSREnv

    screens = capture_real_checklist.load_checklist(ROOT / args.checklist)
    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    fixture_paths: list[Path] = []
    for screen in screens:
        env.force_screen(screen["label"])
        path = fixtures / f"{screen['label']}.png"
        if not cv2.imwrite(str(path), env.render()):
            raise RuntimeError(f"夹具截图写入失败：{path}")
        fixture_paths.append(path)

    report = capture_real_checklist.run_checklist(
        ROOT / args.checklist, corpus, image_dir=fixtures,
    )
    if report["captured"] != len(screens) or report["errors"]:
        raise RuntimeError(f"清单采集结果异常：{report}")
    manifest = capture_real_frame.load_manifest(corpus / "manifest.json")
    if len(manifest["frames"]) != len(screens):
        raise RuntimeError("manifest 帧数与清单不一致")
    if any(item["source_kind"] != "fixture" for item in manifest["frames"]):
        raise RuntimeError("manifest 包含未标记为 fixture 的帧")
    audit = audit_real_corpus.audit_corpus([corpus], pattern="*.png", min_non_battle=0, nn_device="cpu")
    contact_sheet = out_dir / "checklist_contact_sheet.png"
    _contact_sheet(fixture_paths, contact_sheet)
    payload = {
        "total": report["total"],
        "captured": report["captured"],
        "duplicates": report["duplicates"],
        "errors": report["errors"],
        "manifest_frames": len(manifest["frames"]),
        "all_sources_fixture": True,
        "audit_counts": audit["counts"],
        "audit_gate_passed": audit["gate"]["passed"],
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent_to_game": False,
        "real_non_battle_samples_added": 0,
        "contact_sheet": str(contact_sheet),
        "note": "全部画面均为 mockgame 夹具，不计入真实游戏非战斗负样本",
    }
    (out_dir / "checklist_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    (out_dir / "corpus_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    (out_dir / "verification_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
