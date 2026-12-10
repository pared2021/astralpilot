"""真实素材盘点：仓库里到底有多少**真实游戏画面**，以及哪些进过训练。

背景：round04 发现真实锚点几乎为空（26 界面 123 锚点只有 8 个 real/），
一直不确定是"图里没写"还是"帧不够"。本轮把仓库里所有**疑似真实**的图片来源查清：
- 逐个目录列出图片数量与 sha256；
- 判定是否出现在真实训练语料（data/jsonl_*/images、data/dataset/images，按内容哈希）；
- 区分"真实窗口截图"与"合成渲染"（用目录来源 + 抽样目视）。

只读，不改任何语料。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from astralpilot.perception.capture_plan import captured_frames, real_template_files  # noqa: E402

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}

#: 候选"真实"来源目录（合成渲染目录 data/frames 另行标注）
CANDIDATE_DIRS = (
    "data/real_frames",
    "data/real_captures",
    "data/user_provided_real",
    "data/user_screenshot_imports",
    "data/template_validation",
    "data/frames/unknown",
    "data/frames/pseudo",
    "data/dataset/images",
)


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def training_index() -> set[str]:
    """真实训练语料的内容哈希集合（文件名是哈希的目录直接取名，否则算内容哈希）。"""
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
            if len(stem) == 64 and all(c in "0123456789abcdef" for c in stem):
                index.add(stem)
            else:
                index.add(sha256_file(path))
    return index


def main() -> int:
    train = training_index()
    rows = []
    for raw in CANDIDATE_DIRS:
        directory = ROOT / raw
        if not directory.is_dir():
            continue
        files = [p for p in directory.rglob("*")
                 if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]
        in_train = 0
        for path in files:
            stem = path.stem.lower()
            digest = stem if (len(stem) == 64 and all(c in "0123456789abcdef" for c in stem)) else sha256_file(path)
            if digest in train:
                in_train += 1
        rows.append({
            "dir": raw,
            "images": len(files),
            "in_training_corpus": in_train,
            "not_in_training": len(files) - in_train,
        })
    labels, sessions = captured_frames(ROOT)
    payload = {
        "schema_version": 1,
        "mode": "real_material_inventory",
        "training_corpus_hashes": len(train),
        "directories": rows,
        "labelled_real_frames": labels,
        "labelled_real_sessions": sessions,
        "real_template_files_total": sum(len(v) for v in real_template_files(ROOT).values()),
        "note": "data/frames/* 与 data/dataset/images 是合成渲染（mockgame 画的界面），不是真实游戏画面；"
                "真实画面只在 data/real_frames、data/real_captures、data/user_provided_real、"
                "data/user_screenshot_imports 这几处",
    }
    out = ROOT / "data/reports/round10/real_material_inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
