"""找出"已经在磁盘上、但没进冻结评测集、也没进训练语料"的真实帧。

意义：这些帧是**免费**的评测数据——用上它们，用户的采集量就能少一点。
判定：
- 真实来源目录（real_frames / real_captures / user_provided_real / user_screenshot_imports /
  template_validation）；
- 16:9 全帧（template_validation 多半是裁剪块，不可用）；
- 不在训练语料内容哈希集合里；
- 不在 round04 冻结集里。
只读。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
REAL_DIRS = ("data/real_frames", "data/real_captures", "data/user_provided_real",
             "data/user_screenshot_imports", "data/template_validation")


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def training_index() -> set[str]:
    index: set[str] = set()
    for raw in ("data/dataset/images", "data/jsonl_import_real/images",
                "data/jsonl_import_real_v2/images", "data/jsonl_finetune_prod/images",
                "data/jsonl_finetune_mm/images"):
        directory = ROOT / raw
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            stem = path.stem.lower()
            index.add(stem if (len(stem) == 64 and all(c in "0123456789abcdef" for c in stem))
                      else sha256_file(path))
    return index


def main() -> int:
    import cv2

    train = training_index()
    frozen = json.loads((ROOT / "data/reports/round04/frozen_test_set.json").read_text(encoding="utf-8"))
    frozen_hashes = {str(f["sha256"]).lower() for f in frozen["frames"]}

    rows = []
    for raw in REAL_DIRS:
        directory = ROOT / raw
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            digest = sha256_file(path)
            image = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if image is None:
                continue
            height, width = image.shape[:2]
            in_train = digest in train
            in_frozen = digest in frozen_hashes
            rows.append({
                "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "sha256": digest,
                "width": width,
                "height": height,
                "ratio_16_9": abs(width / height - 16 / 9) < 1e-3,
                "in_training": in_train,
                "in_frozen_eval": in_frozen,
                "usable_clean": (not in_train) and (not in_frozen) and abs(width / height - 16 / 9) < 1e-3,
            })
    usable = [r for r in rows if r["usable_clean"]]
    payload = {
        "schema_version": 1,
        "mode": "unused_clean_real_frames",
        "counts": {
            "real_images_total": len(rows),
            "in_training": sum(1 for r in rows if r["in_training"]),
            "in_frozen_eval": sum(1 for r in rows if r["in_frozen_eval"]),
            "usable_clean_16_9": len(usable),
            "not_16_9": sum(1 for r in rows if not r["ratio_16_9"]),
        },
        "usable_clean": usable,
        "all": rows,
    }
    out = ROOT / "data/reports/round10/unused_clean_real_frames.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"counts": payload["counts"], "usable_clean": usable}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
