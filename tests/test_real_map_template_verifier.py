from __future__ import annotations

import cv2
import numpy as np

from astralpilot.core.types import Rect
from scripts.capture_templates import save_template
from scripts.verify_real_map_template import run_verification


def test_real_map_template_verifier_positive_and_negative(tmp_path) -> None:
    root = tmp_path / "templates"
    root.mkdir()
    image = np.full((1080, 1920, 3), 255, np.uint8)
    cv2.rectangle(image, (1530, 135), (1850, 195), (40, 40, 40), -1)
    cv2.putText(image, "MAP TITLE", (1560, 175), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    save_template(
        image, Rect(1500, 110, 400, 100), root, "map", "title_test",
        "MAP TITLE", "MAP TITLE", 0.80, kind="title",
    )

    positive = tmp_path / "positive.png"
    negative = tmp_path / "negative.png"
    cv2.imencode(".png", image)[1].tofile(str(positive))
    noise = np.random.default_rng(7).integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    cv2.imencode(".png", noise)[1].tofile(str(negative))

    report, exit_code = run_verification(
        positive_images=[positive],
        negative_images=[negative],
        out_dir=tmp_path / "out",
        template_id="real/map/title_test",
        assets_root=root,
        min_score=0.80,
        scales=[1.0],
    )

    assert exit_code == 0
    assert report["summary"]["positive_passed"] == 1
    assert report["summary"]["negative_passed"] == 1
    assert report["summary"]["min_positive_score"] >= 0.80
    assert report["summary"]["max_negative_score"] < 0.80
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent"] is False
