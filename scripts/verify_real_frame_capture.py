"""验证完整画面只读采集、manifest 去重和离线语料审计。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts import audit_real_corpus, capture_real_frame  # noqa: E402


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="验证真实画面采集 manifest；不连接游戏或输入设备")
    parser.add_argument("--out-dir", default="data/reports/iteration75_real_frame_capture")
    parser.add_argument(
        "--real-image",
        default="data/reports/iteration24_real_perception_offline/1795490526241396900/before.png",
    )
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    corpus = out_dir / "corpus"
    real_image = Path(args.real_image).resolve()
    if not real_image.is_file():
        raise FileNotFoundError(real_image)

    from mockgame.env import MockHSREnv

    env = MockHSREnv(seed=0, scenario="sandbox")
    env.reset()
    env.force_screen("world")
    mock_image = env.render()
    mock_source = out_dir / "mock_world_fixture.png"
    if not cv2.imwrite(str(mock_source), mock_image):
        raise RuntimeError("mock 夹具截图编码失败")

    first = capture_real_frame.save_capture(
        capture_real_frame.read_image(real_image), corpus, "battle_offline",
        note="既有真实游戏截图的离线导入", source_kind="offline_image", source_path=real_image,
    )
    duplicate = capture_real_frame.save_capture(
        capture_real_frame.read_image(real_image), corpus, "battle_offline",
        note="重复导入", source_kind="offline_image", source_path=real_image,
    )
    fixture = capture_real_frame.save_capture(
        capture_real_frame.read_image(mock_source), corpus, "world_fixture",
        note="mockgame 非战斗夹具，不是真实游戏负样本", source_kind="fixture", source_path=mock_source,
    )
    manifest = capture_real_frame.load_manifest(corpus / "manifest.json")
    if first["written"] is not True or duplicate["duplicate"] is not True or fixture["written"] is not True:
        raise RuntimeError("采集/去重结果不符合预期")
    if duplicate["path"] != first["path"]:
        raise RuntimeError("重复画面没有复用原文件")
    if len(manifest["frames"]) != 2:
        raise RuntimeError(f"manifest 帧数异常：{len(manifest['frames'])}")
    for record in manifest["frames"]:
        data = Path(record["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise RuntimeError(f"manifest 哈希不匹配：{record['path']}")
        if record["input_controller_created"] or record["keyboard_mouse_input_sent"]:
            raise RuntimeError("manifest 包含输入设备操作")

    audit = audit_real_corpus.audit_corpus(
        [corpus], pattern="*.png", min_non_battle=0, nn_device="cpu",
    )
    payload = {
        "first": first,
        "duplicate": duplicate,
        "fixture": fixture,
        "manifest_frames": len(manifest["frames"]),
        "manifest_hash_verified": True,
        "audit_counts": audit["counts"],
        "audit_gate_passed": audit["gate"]["passed"],
        "audit_input_controller_created": audit["input_controller_created"],
        "audit_game_window_connected": audit["game_window_connected"],
        "real_game_window_connected": False,
        "keyboard_mouse_input_sent_to_game": False,
        "real_non_battle_samples_added": 0,
        "note": "world_fixture 是 mockgame 夹具，不计入真实游戏非战斗负样本",
    }
    (out_dir / "capture_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    (out_dir / "corpus_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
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
