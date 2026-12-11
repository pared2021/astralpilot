#!/usr/bin/env python3
from pathlib import Path

p = Path(r"D:\xiix\data\reports\round35\_probe_image_uid_scan.py")
text = p.read_text(encoding="utf-8")
text = text.replace(
    "    import cv2\n    from astralpilot.perception.ocr import OcrConfig, OcrEngine\n",
    "    import cv2\n    from astralpilot.core.types import Frame\n"
    "    from astralpilot.perception.ocr import OcrConfig, OcrEngine\n",
)
text = text.replace(
    "        texts = [hit.text for hit in ocr.recognize(image, force=True)]",
    "        texts = [hit.text for hit in ocr.recognize(Frame(image=image), force=True)]",
)
p.write_text(text, encoding="utf-8")
print("patched")
