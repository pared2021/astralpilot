"""账本证据绑定硬检查的回归测试（含负对照）。

检查器本身必须有效：只跑"通过"不算证明，必须证明它能抓到违规。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts/check_ledger_evidence_binding.py"
LEDGER = ROOT / "data/reports/objective_rounds.jsonl"


def _run(root: Path, out: Path) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(root), "--out", str(out)],
        capture_output=True, check=False,
    )
    return result.returncode, json.loads(out.read_text(encoding="utf-8"))


def _copy_repo(tmp_path: Path) -> Path:
    work = tmp_path / "repo"
    (work / "data/reports/objective_rounds").mkdir(parents=True)
    (work / "data/reports/handoff").mkdir(parents=True)
    (work / "scripts").mkdir(parents=True)
    (work / "data/reports/objective_rounds.jsonl").write_bytes(LEDGER.read_bytes())
    return work


def test_real_repository_passes(tmp_path: Path):
    """真实仓库：0 违规，且 objective_034 的两处降级被识别。"""
    code, data = _run(ROOT, tmp_path / "check.json")
    assert code == 0, data["checks"]
    assert data["passed"] is True
    assert data["violations"] == []
    assert data["live_source_drift"] == []
    assert len(data["unrecoverable_downgraded"]) == 2, data["unrecoverable_downgraded"]


def test_live_source_binding_drift_is_caught(tmp_path: Path):
    """负对照 C1：工件指向可变活文件且哈希失配 -> 必须被抓到。"""
    work = _copy_repo(tmp_path)
    (work / "scripts/live_example.py").write_text("V1\n", encoding="utf-8")
    ledger = work / "data/reports/objective_rounds.jsonl"
    records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    records[1]["artifacts"].append({"path": "scripts/live_example.py", "role": "code", "sha256": "0" * 64})
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    code, data = _run(work, tmp_path / "check.json")
    assert code == 1
    assert data["passed"] is False
    assert len(data["live_source_drift"]) == 1, data["live_source_drift"]
    assert data["live_source_drift"][0]["path"] == "scripts/live_example.py"


def test_uncovered_drift_is_caught(tmp_path: Path):
    """负对照 C2：失配但证据文件没覆盖该路径 -> 必须报违规。"""
    work = _copy_repo(tmp_path)
    evidence = work / "data/reports/objective_rounds/objective_036_evidence_recoverability/evidence.json"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        json.dumps({"unrecoverable_paths": ["data/reports/other.md"]}), encoding="utf-8"
    )
    ledger = work / "data/reports/objective_rounds.jsonl"
    records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    for record in records:
        if record.get("round_id") == "objective_034_independent_reverify":
            record["legacy_evidence_path"] = (
                "data/reports/objective_rounds/objective_036_evidence_recoverability/evidence.json"
            )
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    code, data = _run(work, tmp_path / "check.json")
    assert code == 1
    assert data["passed"] is False
    assert data["violations"], data["violations"]


def test_snapshot_binding_is_not_treated_as_live(tmp_path: Path):
    """快照目录下的副本不算活文件（不可变证据的合法形态）。

    只断言"没被当成活文件"：临时副本不含全部工件文件，会产生与本断言无关的
    缺失/失配告警（那属于另一条规则的职责）。
    """
    work = _copy_repo(tmp_path)
    snapshot = work / "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(
        (ROOT / "data/reports/objective_rounds/objective_041_clean_clone_verification/snapshot_final/scripts/capture_real_frame.py").read_bytes()
    )
    _, data = _run(work, tmp_path / "check.json")
    assert data["live_source_drift"] == [], data["live_source_drift"]
    snapshot_rel = (
        "data/reports/objective_rounds/objective_041_clean_clone_verification/"
        "snapshot_final/scripts/capture_real_frame.py"
    )
    assert not any(
        item["path"] == snapshot_rel and "活文件" in str(item.get("reason"))
        for item in data["violations"]
    ), [i for i in data["violations"] if i["path"] == snapshot_rel]
