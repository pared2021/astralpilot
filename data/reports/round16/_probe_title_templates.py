"""round16 探查 3：把三个界面的标题文字裁成候选锚点，测它们在全域真实语料上的判别力。

候选（源帧 = 各界面第一张带标签真实帧）：
  daily_training: "每日实训"  [101, 63, 103, 34]
  mail:           "邮箱"      [101, 39, 45, 26]
  daily_reward:   "获得物品"  [909, 159, 101, 31]

注意：不使用 "UID:..." 文本（含账号信息）。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

CORPUS_DIRS = [
    "data/reports/objective_rounds/objective_011_final_handoff/live_session",
    "data/real_frames",
    "data/real_captures",
    "data/user_provided_real",
    "data/user_screenshot_imports",
    "data/template_validation",
]
FROZEN = ROOT / "data" / "reports" / "round04" / "frozen_test_set.json"

CANDIDATES = {
    "daily_training": {"text": "每日实训", "rect": [101, 63, 103, 34]},
    "mail": {"text": "邮箱", "rect": [101, 39, 45, 26]},
    "daily_reward": {"text": "获得物品", "rect": [909, 159, 101, 31]},
}


def main() -> int:
    frames = json.loads(FROZEN.read_text(encoding="utf-8"))["frames"]
    source = {}
    for spec in frames:
        source.setdefault(spec["label"], spec["path"])
    seen = {}
    for rel in CORPUS_DIRS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.png")):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            seen.setdefault(digest, path)
    # 语料按 sha256 去重，同一帧可能在 live_session 与 real_frames 各有一份；
    # 标签要按 sha256 关联，否则同一画面的另一份副本会丢标签。
    label_by_digest = {}
    for spec in frames:
        digest = hashlib.sha256(Path(spec["path"]).read_bytes()).hexdigest()
        label_by_digest[digest] = spec["label"]
    corpus = []
    for digest, path in seen.items():
        image = cv2.imread(str(path))
        if image is None:
            continue
        corpus.append((path, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY),
                       label_by_digest.get(digest)))
    out = {"corpus_frames": len(corpus), "candidates": {}}
    for screen_id, spec in CANDIDATES.items():
        x, y, w, h = spec["rect"]
        src = cv2.imread(str(source[screen_id]))
        tpl = cv2.cvtColor(src[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        rows = []
        for path, gray, label in corpus:
            if gray.shape[0] < tpl.shape[0] or gray.shape[1] < tpl.shape[1]:
                continue
            x0 = max(0, x - 30)
            y0 = max(0, y - 30)
            x1 = min(gray.shape[1], x + w + 30)
            y1 = min(gray.shape[0], y + h + 30)
            roi = gray[y0:y1, x0:x1]
            if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
                continue
            score = round(float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max()), 4)
            rows.append({"score": score, "frame": str(path.relative_to(ROOT)), "label": label})
        rows.sort(key=lambda r: -r["score"])
        own = [r for r in rows if r["label"] == screen_id]
        other = [r for r in rows if r["label"] != screen_id]
        # 语料里大量帧没有标签（live_session / 用户导入副本）；它们里既有同画面副本也有别的画面，
        # 不能一律当负样本。只用**带标签且标签不同**的帧做负对照，另把无标签帧单列。
        other_labeled = [r for r in other if r["label"]]
        own_min = own[-1]["score"] if own else None
        other_max = other[0]["score"] if other else None
        out["candidates"][screen_id] = {
            "text": spec["text"],
            "rect": spec["rect"],
            "source_frame": str(Path(source[screen_id]).relative_to(ROOT)),
            "own_scores": [r["score"] for r in own],
            "own_min": own_min,
            "own_max": own[0]["score"] if own else None,
            "other_max": other_max,
            "other_labeled_max": other_labeled[0]["score"] if other_labeled else None,
            "other_labeled_top": other_labeled[:5],
            "unlabeled_max": max((r["score"] for r in other if not r["label"]), default=None),
            "unlabeled_frames_at_or_above_0_9": sum(1 for r in other if not r["label"] and r["score"] >= 0.9),
            "other_top": other[:5],
            "window_ok": bool(own) and bool(other) and other_max < own_min,
        }
        info = out["candidates"][screen_id]
        print("{:16} {:8} own[{}..{}] other_max={} window_ok={}".format(
            screen_id, spec["text"], info["own_min"], info["own_max"],
            info["other_max"], info["window_ok"]), flush=True)
    dest = ROOT / "data" / "reports" / "round16" / "_probe_title_templates.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
