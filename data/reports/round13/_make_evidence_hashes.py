"""生成本轮证据哈希清单（SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FILES = [
    "astralpilot/cognition/state.py",
    "scripts/build_screen_graph.py",
    "scripts/cut_real_template.py",
    "assets/screens/screens.yaml",
    "assets/templates/thresholds.yaml",
    "tests/test_real_login_anchor.py",
    "tests/test_required_anchor_namespaces.py",
    "data/reports/round13/plan.md",
    "data/reports/round13/report.md",
    "data/reports/round13/round13_state.json",
    "data/reports/round13/manifest_clean_v2.json",
    "data/reports/round13/eval_clean_v2.json",
    "data/reports/round13/eval_clean_v1_after_g8.json",
    "data/reports/round13/eval_full_after_g8.json",
    "data/reports/round13/bootstrap_policy_latency.json",
    "data/reports/round13/product_policy_latency.json",
    "data/reports/round13/freeze_proposal_v2.json",
    "data/reports/round13/screens_regenerated.yaml",
    "data/reports/round13/task_dryrun_results.json",
    "data/reports/round13/_probe_login.json",
    "data/reports/round13/_probe_crops.json",
    "data/reports/round13/first_screen_login.png",
    "data/reports/round13/full_regression.log",
    "data/reports/round13/full_regression.junit.xml",
]

#: 真实模板素材按既有 .gitignore 策略（/assets/templates/real/）留在本地，不入库；
#: 这里单独记录它们的哈希，便于本地复核。
LOCAL_ONLY = [
    "assets/templates/real/index.yaml",
    "assets/templates/real/login/icon_update_real_1796909651275590500.png",
    "assets/templates/real/login/icon_logout_real_1796909651783131200.png",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    files = {}
    for rel in FILES:
        path = ROOT / rel
        if path.exists():
            files[rel] = sha256(path)
    local = {}
    for rel in LOCAL_ONLY:
        path = ROOT / rel
        if path.exists():
            local[rel] = sha256(path)
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "algorithm": "SHA-256",
        "files": files,
        "local_only_assets": local,
        "local_only_note": ("真实模板 PNG 与索引按既有 .gitignore 策略留在本地（不入库）；"
                            "克隆后需按 scripts/cut_real_template.py 与采集清单重建"),
    }
    dest = ROOT / "data" / "reports" / "round13" / "evidence_hashes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(files), "local_only": len(local)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())