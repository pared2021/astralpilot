#!/usr/bin/env python3
"""AstralPilot 轮次账本证据绑定硬检查（只读仓库）。

为什么需要它（round34 实测，两次同根因）：
1. objective_041 登记的工件是**活文件** scripts/capture_real_frame.py；
   round11/round12 合法修改了它（capture-guard + corpus-provenance），
   于是登记哈希与工作区字节不一致 -> 轮次审计报 hash mismatch。
   证据本身没坏，是**绑错了东西**：不可变证据必须指向不可变快照。
2. objective_034 的两个文件被外部工具改写（当前带 AIGC 溯源水印头），
   git 全库 blob + 多种确定性归一化 + 空白/编码变体都无法复现登记哈希
   -> 字节确实不可恢复。这类绑定必须有**独立可恢复性判定**逐路径确认，
   才允许降级为 gap；否则一律算 error。

硬规则：
R1 账本登记的 code/test 工件不得指向**可变活文件**（工作区源码树里的文件）。
   合法形态：不可变快照目录下的副本，或显式声明 legacy_unverified（哈希字段为 null）。
R2 登记哈希与工作区字节不一致时，必须落在以下之一：
   a) 工件是活文件 -> 违规（说明绑错了）；
   b) 策略是 legacy_unrecoverable，且独立证据文件**逐路径**列出该路径 -> 允许降级为 gap；
   c) 其它 -> 违规。
R3 legacy_unrecoverable 必须给出 legacy_reason 与可读的 legacy_evidence_path。
R4 降级用到的证据文件本身必须存在、可解析、且声明了不可恢复路径。

用法：
    python scripts/check_ledger_evidence_binding.py --root D:/xiix \
        --out D:/xiix/data/reports/roundNN/ledger_evidence_binding_check.json

退出码：0 全部通过；1 有失败项。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LEDGER_REL = "data/reports/objective_rounds.jsonl"
#: 活文件：工作区源码树里会被后续合法修改的文件
LIVE_SOURCE_PREFIXES = ("scripts/", "astralpilot/", "tests/", "docs/", "assets/")
#: 快照目录标志（不可变副本）
SNAPSHOT_MARKERS = ("/snapshot", "/snapshot_final", "/snapshot_round")
#: 生命周期状态文件：按设计会随状态迁移而变，审计器另有豁免
LIFECYCLE_FILES = frozenset({"github_sync.json", ".gitignore"})

HASH_RE = re.compile(r"[0-9a-f]{64}")
#: 与审计器一致的三种工件角色
ARTIFACT_ROLES = frozenset({"code", "test", "log"})


def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_live_source(path: str) -> bool:
    if path in LIFECYCLE_FILES:
        return False
    if any(marker in path for marker in SNAPSHOT_MARKERS):
        return False
    return path.startswith(LIVE_SOURCE_PREFIXES)


def _git_rev_list(root: Path, path: str) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(root), "log", "--format=%H", "--all", "--", path],
        capture_output=True, check=False,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.decode("utf-8", "replace").split() if line]


def _git_blob(root: Path, rev: str, path: str) -> bytes | None:
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"{rev}:{path}"],
        capture_output=True, check=False,
    )
    return result.stdout if result.returncode == 0 else None


def main() -> int:
    parser = argparse.ArgumentParser(description="检查轮次账本的证据绑定是否指向不可变内容")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    root = Path(args.root).resolve()

    checks: list[dict[str, Any]] = []

    def check(check_id: str, passed: bool, detail: str) -> None:
        checks.append({"id": check_id, "passed": bool(passed), "detail": detail})

    ledger = root / LEDGER_REL
    if not ledger.is_file():
        check("ledger_present", False, f"账本不存在: {LEDGER_REL}")
        report = {"mode": "ledger_evidence_binding_check", "passed": False, "checks": checks}
        _write(report, args.out)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    check("ledger_present", True, f"账本存在: {LEDGER_REL}")

    records: list[dict[str, Any]] = []
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))

    live_bindings: list[dict[str, Any]] = []
    unrecoverable_ok: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []

    for record in records:
        if record.get("record_type") != "round":
            continue
        round_id = str(record.get("round_id"))
        policy = str(record.get("artifact_hash_policy"))
        if policy == "legacy_unrecoverable" and not str(record.get("legacy_reason") or "").strip():
            # R3：降级必须写明理由（否则"降级"就变成"没有依据地放行"）。
            violations.append({
                "round_id": round_id,
                "path": str(record.get("report_path") or ""),
                "reason": "legacy_unrecoverable 缺少 legacy_reason（降级必须写明理由）",
            })
        evidence_paths: set[str] = set()
        evidence_path = record.get("legacy_evidence_path")
        if policy == "legacy_unrecoverable" and isinstance(evidence_path, str) and evidence_path:
            resolved = root / evidence_path
            if resolved.is_file():
                try:
                    verdict = json.loads(resolved.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    verdict = {}
                evidence_paths = {
                    str(item) for item in (verdict.get("unrecoverable_paths") or []) if isinstance(item, str)
                }

        # 报告绑定同样要查：报告也是"当时那一版"的证据，活路径会漂移。
        report_rel = str(record.get("report_path") or "")
        report_expected = record.get("report_sha256")
        if report_rel and isinstance(report_expected, str) and HASH_RE.fullmatch(report_expected):
            report_file = root / report_rel
            if report_file.is_file() and _sha256(report_file) != report_expected:
                if report_rel in LIFECYCLE_FILES:
                    pass
                elif _is_live_source(report_rel):
                    live_bindings.append({
                        "round_id": round_id,
                        "path": report_rel,
                        "registered_sha256": report_expected,
                        "current_sha256": _sha256(report_file),
                        "git_revisions_with_registered_bytes": [
                            rev for rev in _git_rev_list(root, report_rel)
                            if (blob := _git_blob(root, rev, report_rel)) is not None
                            and __import__("hashlib").sha256(blob).hexdigest() == report_expected
                        ],
                    })
                    violations.append({
                        "round_id": round_id,
                        "path": report_rel,
                        "reason": "报告指向可变活文件且哈希已失配（不可变证据必须指向不可变快照）",
                    })
                elif policy == "legacy_unrecoverable" and report_rel in evidence_paths:
                    unrecoverable_ok.append({
                        "round_id": round_id, "path": report_rel,
                        "registered_sha256": report_expected,
                    })
                else:
                    violations.append({
                        "round_id": round_id,
                        "path": report_rel,
                        "reason": "报告哈希失配但既非活文件绑定、也无独立可恢复性判定覆盖",
                    })

        for artifact in record.get("artifacts") or []:
            if not isinstance(artifact, dict):
                continue
            path = str(artifact.get("path"))
            role = str(artifact.get("role"))
            if role not in ARTIFACT_ROLES:
                continue
            expected = artifact.get("sha256")
            if expected is None:
                continue  # legacy_unverified：显式声明哈希不可得，另有审计器口径
            if not (isinstance(expected, str) and HASH_RE.fullmatch(expected)):
                violations.append({"round_id": round_id, "path": path, "reason": "登记哈希格式非法"})
                continue

            resolved = root / path
            if not resolved.is_file():
                violations.append({"round_id": round_id, "path": path, "reason": "工件文件不存在"})
                continue
            actual = _sha256(resolved)
            if actual == expected:
                continue

            # 失配：按 R1/R2 判定
            if path in LIFECYCLE_FILES:
                # 生命周期状态文件：按设计随状态迁移而变，审计器有显式豁免。
                continue
            if _is_live_source(path):
                live_bindings.append({
                    "round_id": round_id,
                    "path": path,
                    "registered_sha256": expected,
                    "current_sha256": actual,
                    "git_revisions_with_registered_bytes": [
                        rev for rev in _git_rev_list(root, path)
                        if (blob := _git_blob(root, rev, path)) is not None
                        and __import__("hashlib").sha256(blob).hexdigest() == expected
                    ],
                })
                violations.append({
                    "round_id": round_id,
                    "path": path,
                    "reason": "工件指向可变活文件且哈希已失配（不可变证据必须指向不可变快照）",
                })
            elif policy == "legacy_unrecoverable" and path in evidence_paths:
                unrecoverable_ok.append({"round_id": round_id, "path": path, "registered_sha256": expected})
            else:
                violations.append({
                    "round_id": round_id,
                    "path": path,
                    "reason": "哈希失配但既非活文件绑定、也无独立可恢复性判定覆盖",
                })

    check(
        "no_live_source_binding_drift",
        not live_bindings,
        f"存在指向可变活文件且哈希失配的工件绑定: {len(live_bindings)} 条"
        + ("；例: " + ", ".join(item["path"] for item in live_bindings[:3]) if live_bindings else ""),
    )
    check(
        "all_drift_justified",
        not violations,
        f"存在无正当理由的哈希失配: {len(violations)} 条"
        + ("；例: " + "; ".join(f"{v['round_id']}:{v['path']}" for v in violations[:3]) if violations else ""),
    )

    report = {
        "schema_version": 1,
        "mode": "ledger_evidence_binding_check",
        "root": str(root),
        "ledger": LEDGER_REL,
        "rounds_scanned": sum(1 for r in records if r.get("record_type") == "round"),
        "live_source_drift": live_bindings,
        "unrecoverable_downgraded": unrecoverable_ok,
        "violations": violations,
        "checks": checks,
        "passed": all(item["passed"] for item in checks),
    }
    _write(report, args.out)
    print(json.dumps({
        "passed": report["passed"],
        "rounds_scanned": report["rounds_scanned"],
        "live_source_drift": len(live_bindings),
        "unrecoverable_downgraded": len(unrecoverable_ok),
        "violations": len(violations),
        "checks": checks,
    }, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


def _write(report: dict[str, Any], out: str | None) -> None:
    if not out:
        return
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
