"""清点真实帧清单：标签分布、来源类型、分辨率、哈希；并与训练集做哈希级泄漏检查。"""
from __future__ import annotations

import glob
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


manifest_paths = sorted(glob.glob(str(ROOT / "data/real_frames/*/manifest.json")))
train_hashes: dict[str, str] = {}
for pattern in ("data/dataset/**/*.json", "data/jsonl_import_real*/**/*.jsonl",
                "data/jsonl_import_real_v2/**/*.jsonl", "data/real_jsonl/*.jsonl"):
    for raw in glob.glob(str(ROOT / pattern), recursive=True):
        try:
            text = Path(raw).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "frame_sha256" not in text and "sha256" not in text:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except Exception:
                continue
            if not isinstance(record, dict):
                continue
            digest = str(record.get("frame_sha256") or record.get("sha256") or "").strip().lower()
            if len(digest) == 64:
                train_hashes.setdefault(digest, raw)

out = {"manifests": [], "train_hash_index_size": len(train_hashes)}
for raw in manifest_paths:
    manifest = json.loads(Path(raw).read_text(encoding="utf-8"))
    frames = manifest.get("frames") or []
    labels = Counter()
    kinds = Counter()
    sizes = Counter()
    leaked = []
    missing = 0
    for frame in frames:
        labels[str(frame.get("label"))] += 1
        kinds[str(frame.get("source_kind"))] += 1
        path = Path(str(frame.get("path") or ""))
        if not path.is_absolute():
            path = Path(raw).parent / path
        if not path.is_file():
            missing += 1
            continue
        sizes[f"{frame.get('width')}x{frame.get('height')}"] += 1
        digest = str(frame.get("sha256") or "").strip().lower()
        if digest and digest in train_hashes:
            leaked.append({"path": str(path), "sha256": digest, "also_in": train_hashes[digest]})
    out["manifests"].append({
        "manifest": str(Path(raw).relative_to(ROOT)),
        "frames": len(frames),
        "labels": dict(labels),
        "source_kinds": dict(kinds),
        "sizes": dict(sizes),
        "missing_files": missing,
        "leaked_into_train": leaked,
    })

print(json.dumps(out, ensure_ascii=False, indent=2))
