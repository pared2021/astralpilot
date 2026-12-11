#!/usr/bin/env python3
"""生成 round35 的证据哈希清单（不自指：清单自身不列入）。

范围：
  1. data/reports/round35/ 下本轮全部产物（排除 evidence_hashes.json 本身）；
  2. 本轮改动的源码与新增脚本/测试；
  3. 上游对照证据（round34 的评测存档、冻结提案、评测集清单、账本）。

用法：
    python data/reports/round35/_probe_hash_list.py            # 生成
    python data/reports/round35/_probe_hash_list.py --check     # 只核对
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(r"D:\xiix")
ROUND = "data/reports/round35"
LIST = f"{ROUND}/evidence_hashes.json"

EXTRA = [
    "astralpilot/cognition/state.py",
    "astralpilot/core/config.py",
    "astralpilot/runtime/bootstrap.py",
    "astralpilot/gui/workers.py",
    "astralpilot/gui/pages/tasks.py",
    "scripts/score_reviewed_labels.py",
    "tests/test_confidence_known_gate.py",
    "data/reports/round17/manifest_weak_186.json",
    "data/reports/round34/eval_weak_206_after_reject_nn_only.json",
    "data/reports/round34/_probe_weak_fast_path_r34.json",
    "data/reports/round13/freeze_proposal_v2.json",
    "data/reports/objective_rounds.jsonl",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect() -> dict[str, dict]:
    artifacts: dict[str, dict] = {}
    round_dir = ROOT / ROUND
    for path in sorted(round_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel == LIST:
            continue
        artifacts[rel] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    for rel in EXTRA:
        path = ROOT / rel
        if path.is_file():
            artifacts[rel] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    return artifacts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    list_path = ROOT / LIST
    if args.check:
        if not list_path.is_file():
            print("清单不存在")
            return 2
        payload = json.loads(list_path.read_text(encoding="utf-8"))
        stale = []
        for rel, meta in payload["artifacts"].items():
            path = ROOT / rel
            if not path.is_file():
                stale.append((rel, "MISSING"))
                continue
            if sha256_file(path) != meta["sha256"]:
                stale.append((rel, "CHANGED"))
        print("清单条目", len(payload["artifacts"]), "| 与当前文件不一致:", len(stale))
        for rel, why in stale:
            print("  ", why, rel)
        return 0 if not stale else 1
    artifacts = collect()
    payload = {
        "schema_version": 1,
        "mode": "astralpilot_round_evidence_hashes",
        "note": "清单自身不列入（不自指）；核对命令见本文件同目录 _probe_hash_list.py --check",
        "artifacts": artifacts,
    }
    list_path.parent.mkdir(parents=True, exist_ok=True)
    list_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("written", list_path, "entries", len(artifacts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
