"""审计链锚点的干净克隆可复现性预检（只读）。

为什么需要它：第 37 轮的干净克隆预检只覆盖"账本登记的绑定"，第 38 轮量化了换行与
入库策略，第 39 轮量化了被忽略目录的规模。但承载审计链自身的文件从未被测量：

- 账本本身 data/reports/objective_rounds.jsonl 记录了每轮证据哈希；
- handoff.json / HANDOFF.md / github_sync.json / data/reports/handoff/validation.json
  是每轮重建的生命周期文件；
- handoff verify 硬性要求 14 个证据角色（scripts/handoff.py 的 REQUIRED_EVIDENCE_ROLES）；
- code_version.sha256 覆盖 301 个源码树文件的工作区字节。

如果这些文件在干净克隆上取不到、或字节与登记值不同，独立验证者就无法复现审计链，
"证据可追溯、可复现、可被独立推翻"这一条就失去落点。本脚本用 git cat-file --filters
实测"干净克隆会写出什么字节"，并与工作区字节、交接快照登记值分别比对。

分类（按失配根因区分）：
- reproducible：当前 git 配置下的检出字节等于工作区字节。
- eol_drift：检出字节不等于工作区字节，但强制 LF 的检出字节等于工作区字节。
- uncommitted_change：路径在 git diff HEAD 中，工作区含未提交修改。
- content_drift：两种检出形式都不等于工作区字节（例如混合换行），换行策略修不好。
- missing_in_worktree：HEAD 中有该路径，但工作区文件不存在。
- ignored_absent_in_clone：不在 HEAD 中且被忽略规则挡住，干净克隆不会产生该文件。
- untracked_absent_in_clone：不在 HEAD 中且未被忽略，干净克隆同样不会产生。

已跟踪路径必须永远有 HEAD 条目，因此 tracked_absent_in_clone 恒为 0；若非 0 说明
路径规范化或引用方式有缺陷，由测试固定该不变量。

退出码：0 审计链在干净克隆上可复现；1 存在阻塞项；2 关键材料不可读。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HANDOFF = ROOT / "handoff.json"

CHAIN_STATE_FILES = (
    "data/reports/objective_rounds.jsonl",
    "handoff.json",
    "HANDOFF.md",
    "github_sync.json",
    "data/reports/handoff/validation.json",
)

# 与 scripts/handoff.py 的 REQUIRED_EVIDENCE_ROLES 保持一致；由测试固定，防止漂移。
REQUIRED_EVIDENCE_ROLES = {
    "objective_round_ledger_auditor": "scripts/audit_objective_rounds.py",
    "objective_round_ledger": "data/reports/objective_rounds.jsonl",
    "objective_round_audit": "data/reports/objective_round_audit.json",
    "objective_round_ledger_tests": "tests/test_audit_objective_rounds.py",
    "historical_iteration_manifest": "data/reports/historical_iteration_manifest.json",
    "real_nn_pilot_evaluator": "scripts/evaluate_real_samples.py",
    "real_nn_identity_runtime": "astralpilot/perception/uinet/infer.py",
    "real_nn_metric_tests": "tests/test_evaluate_real_samples.py",
    "real_nn_identity_tests": "tests/test_cli_knn.py",
    "real_nn_gate_tests": "tests/test_evaluate_user_screenshot_imports.py",
    "real_nn_pilot_report": "data/reports/objective_nn_real_pilot/evaluation_trusted_final.json",
    "real_nn_pilot_log": "data/reports/objective_nn_real_pilot/evaluation_trusted_final.log",
    "independent_nn_metrics_review": "data/reports/handoff/independent_validation_nn_metrics.md",
    "github_sync_state": "github_sync.json",
}

SOURCE_TREE_DIRS = ("astralpilot", "mockgame", "scripts", "tests")
SOURCE_TREE_EXTRA = ("pyproject.toml", "start_astralpilot.bat")

CLASSIFICATIONS = (
    "reproducible",
    "eol_drift",
    "uncommitted_change",
    "content_drift",
    "missing_in_worktree",
    "ignored_absent_in_clone",
    "untracked_absent_in_clone",
)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _nul_lines(result: subprocess.CompletedProcess[bytes]) -> list[str]:
    if result.returncode != 0:
        raise OSError(result.stderr.decode("utf-8", "replace").strip() or "git command failed")
    return [item for item in result.stdout.decode("utf-8", "replace").split("\0") if item.strip()]


def _tracked_files(root: Path) -> list[str]:
    return _nul_lines(_git(root, "ls-files", "-z"))


def _dirty_paths(root: Path) -> set[str]:
    return set(_nul_lines(_git(root, "diff", "--name-only", "-z", "HEAD")))


def _checkout_bytes(root: Path, relative: str, autocrlf: str | None) -> bytes | None:
    """返回 HEAD:<relative> 在指定 core.autocrlf 下检出时会写出的字节；不在 HEAD 中返回 None。"""
    prefix: tuple[str, ...] = ()
    if autocrlf is not None:
        prefix = ("-c", f"core.autocrlf={autocrlf}")
    result = _git(root, *prefix, "cat-file", "--filters", f"HEAD:{relative}")
    if result.returncode != 0:
        return None
    return result.stdout


def _is_ignored(root: Path, relative: str) -> bool:
    return _git(root, "check-ignore", "-q", "--", relative).returncode == 0


def _source_tree_paths(root: Path) -> list[str]:
    """复刻 scripts/handoff.py 的 source_tree_hash 文件选择。"""
    paths: list[Path] = []
    for directory in SOURCE_TREE_DIRS:
        base = root / directory
        if base.is_dir():
            paths.extend(path for path in base.rglob("*.py") if "__pycache__" not in path.parts)
    for relative in SOURCE_TREE_EXTRA:
        path = root / relative
        if path.is_file():
            paths.append(path)
    return sorted(path.resolve().relative_to(root.resolve()).as_posix() for path in paths)


def _source_tree_digest(root: Path, relative_paths: list[str], payloads: dict[str, bytes]) -> str | None:
    digest = hashlib.sha256()
    for relative in relative_paths:
        data = payloads.get(relative)
        if data is None:
            return None
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


def _load_handoff(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("handoff JSON top-level is not an object")
    return data


def _redact(report: dict[str, Any], public_paths: set[str]) -> dict[str, Any]:
    """只保留已公开路径的明细；被忽略或未跟踪的证据路径只给计数。

    为什么需要：完整明细会列出被忽略目录下的证据文件名，其中包含第三方抓取文件与
    凭据命名文件。第 39 轮已确认这类清单不应公开，本轮沿用同一原则。
    已跟踪路径本身就在 Git 中；必需角色路径是 scripts/handoff.py 的字面量，同样已公开。
    """

    def keep(paths: list[str]) -> list[str]:
        return [item for item in paths if item in public_paths]

    redacted = dict(report)
    findings = [item for item in report["findings"] if item["path"] in public_paths]
    blockers = [item for item in report["blockers"] if item["path"] in public_paths]
    evidence = dict(report["handoff_evidence"])
    evidence["mismatched_paths"] = keep(evidence["mismatched_paths"])
    evidence["absent_in_clone_paths"] = keep(evidence["absent_in_clone_paths"])
    tree = dict(report["source_tree"])
    tree["absent_in_head_members"] = keep(tree["absent_in_head_members"])
    tree["non_reproducible_members"] = keep(tree["non_reproducible_members"])
    redacted["findings"] = findings
    redacted["blockers"] = blockers
    redacted["handoff_evidence"] = evidence
    redacted["source_tree"] = tree
    redacted["redaction"] = {
        "redacted": True,
        "rule": "只保留已跟踪路径与 scripts/handoff.py 公开声明的必需角色路径；其余只给计数",
        "findings_before": len(report["findings"]),
        "findings_after": len(findings),
        "blockers_before": len(report["blockers"]),
        "blockers_after": len(blockers),
        "evidence_mismatch_before": len(report["handoff_evidence"]["mismatched_paths"]),
        "evidence_absent_before": len(report["handoff_evidence"]["absent_in_clone_paths"]),
        "source_tree_absent_in_head_before": len(report["source_tree"]["absent_in_head_members"]),
        "source_tree_non_reproducible_before": len(report["source_tree"]["non_reproducible_members"]),
        "note": (
            "被忽略或未跟踪的证据路径不写入输出，其存在与数量由计数保留。"
            "required_evidence_roles 与 chain_state_files 的路径来自 scripts/handoff.py "
            "与本脚本常量，属于已公开信息，予以保留。"
        ),
    }
    return redacted


def audit(
    root: Path,
    handoff_path: Path,
    all_findings: bool = False,
    redact: bool = False,
) -> dict[str, Any]:
    handoff = _load_handoff(handoff_path)
    tracked = _tracked_files(root)
    tracked_set = set(tracked)
    dirty = _dirty_paths(root)
    source_tree = _source_tree_paths(root)
    source_tree_set = set(source_tree)

    evidence_map: dict[str, str] = {}
    evidence_entries = handoff.get("evidence_files")
    if isinstance(evidence_entries, list):
        for item in evidence_entries:
            if isinstance(item, dict):
                path_value = item.get("path")
                digest_value = item.get("sha256")
                if isinstance(path_value, str) and isinstance(digest_value, str) and digest_value:
                    evidence_map[path_value] = digest_value

    code_version = handoff.get("code_version")
    recorded_source_sha = code_version.get("sha256") if isinstance(code_version, dict) else None
    recorded_source_files = code_version.get("files") if isinstance(code_version, dict) else None

    role_by_path: dict[str, list[str]] = {}
    for role, relative in REQUIRED_EVIDENCE_ROLES.items():
        role_by_path.setdefault(relative, []).append(role)

    candidates = sorted(
        tracked_set
        | set(REQUIRED_EVIDENCE_ROLES.values())
        | source_tree_set
        | set(evidence_map)
        | set(CHAIN_STATE_FILES)
    )

    checkout_payloads: dict[str, bytes] = {}
    worktree_payloads: dict[str, bytes] = {}
    findings: list[dict[str, Any]] = []
    counts = {name: 0 for name in CLASSIFICATIONS}
    tracked_absent = 0

    for relative in candidates:
        path = root / relative
        roles: list[str] = []
        for role in role_by_path.get(relative, []):
            roles.append(f"required_evidence_role:{role}")
        if relative in CHAIN_STATE_FILES:
            roles.append("chain_state_file")
        if relative in source_tree_set:
            roles.append("source_tree_member")
        if relative in evidence_map:
            roles.append("handoff_evidence")

        checkout = _checkout_bytes(root, relative, None)
        worktree = path.read_bytes() if path.is_file() else None
        in_head = checkout is not None
        checkout_sha = _sha256_bytes(checkout) if checkout is not None else None
        worktree_sha = _sha256_bytes(worktree) if worktree is not None else None

        if in_head:
            checkout_payloads[relative] = checkout  # type: ignore[assignment]
        if worktree is not None:
            worktree_payloads[relative] = worktree

        if not in_head:
            classification = (
                "ignored_absent_in_clone" if _is_ignored(root, relative) else "untracked_absent_in_clone"
            )
            if relative in tracked_set:
                tracked_absent += 1
        elif worktree is None:
            classification = "missing_in_worktree"
        elif relative in dirty:
            classification = "uncommitted_change"
        elif checkout_sha == worktree_sha:
            classification = "reproducible"
        else:
            forced = _checkout_bytes(root, relative, "false")
            classification = (
                "eol_drift"
                if forced is not None and _sha256_bytes(forced) == worktree_sha
                else "content_drift"
            )

        counts[classification] += 1
        entry = {
            "path": relative,
            "roles": roles,
            "in_head": in_head,
            "tracked": relative in tracked_set,
            "dirty": relative in dirty,
            "classification": classification,
            "checkout_sha256": checkout_sha,
            "worktree_sha256": worktree_sha,
            "recorded_sha256": evidence_map.get(relative),
            "recorded_matches_checkout": (
                evidence_map.get(relative) is not None and evidence_map.get(relative) == checkout_sha
            ),
        }
        if all_findings or classification != "reproducible" or roles:
            findings.append(entry)

    head_members = [relative for relative in source_tree if relative in checkout_payloads]
    absent_in_head = [relative for relative in source_tree if relative not in checkout_payloads]
    worktree_source_sha = _source_tree_digest(root, head_members, worktree_payloads)
    clone_source_sha = _source_tree_digest(root, head_members, checkout_payloads)
    source_tree_non_reproducible = [
        relative
        for relative in head_members
        if relative not in worktree_payloads
        or _sha256_bytes(checkout_payloads[relative]) != _sha256_bytes(worktree_payloads[relative])
    ]

    required_roles = []
    for role, relative in sorted(REQUIRED_EVIDENCE_ROLES.items()):
        match = [item for item in findings if item["path"] == relative]
        base = match[0] if match else {}
        required_roles.append({
            "role": role,
            "path": relative,
            "in_head": base.get("in_head"),
            "classification": base.get("classification"),
            "recorded_sha256": evidence_map.get(relative),
            "checkout_sha256": base.get("checkout_sha256"),
            "recorded_matches_checkout": base.get("recorded_matches_checkout"),
        })

    evidence_mismatch = [
        item["path"] for item in findings if item["roles"] and "handoff_evidence" in item["roles"]
        and item["recorded_sha256"] is not None and not item["recorded_matches_checkout"]
    ]
    evidence_absent = [
        item["path"] for item in findings if "handoff_evidence" in item["roles"] and not item["in_head"]
    ]

    blockers = [
        {"path": item["path"], "roles": item["roles"], "classification": item["classification"]}
        for item in findings
        if item["roles"] and item["classification"] != "reproducible"
    ]

    source_tree_reproducible = (
        clone_source_sha is not None and clone_source_sha == recorded_source_sha
    )

    report: dict[str, Any] = {
        "schema_version": 1,
        "mode": "objective_chain_anchor_reproducibility_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "handoff_path": str(handoff_path),
        "handoff_sha256": _sha256_bytes(handoff_path.read_bytes()),
        "handoff_is_dirty": "handoff.json" in dirty,
        "tracked_files": len(tracked),
        "candidate_files": len(candidates),
        "classification_counts": counts,
        "tracked_absent_in_clone": tracked_absent,
        "source_tree": {
            "files_worktree": len(source_tree),
            "files_in_head": len(head_members),
            "absent_in_head_members": absent_in_head,
            "recorded_files": recorded_source_files,
            "recorded_sha256": recorded_source_sha,
            "worktree_sha256": worktree_source_sha,
            "worktree_matches_recorded": worktree_source_sha == recorded_source_sha,
            "clean_clone_sha256": clone_source_sha,
            "reproducible": source_tree_reproducible,
            "non_reproducible_members": source_tree_non_reproducible,
        },
        "required_evidence_roles": required_roles,
        "required_roles_total": len(REQUIRED_EVIDENCE_ROLES),
        "required_roles_reproducible": sum(
            1 for item in required_roles if item["classification"] == "reproducible"
        ),
        "handoff_evidence": {
            "total": len(evidence_map),
            "recorded_matches_checkout": sum(
                1
                for item in findings
                if "handoff_evidence" in item["roles"] and item["recorded_matches_checkout"]
            ),
            "mismatched_paths": evidence_mismatch,
            "absent_in_clone_paths": evidence_absent,
        },
        "chain_state_files": [
            {
                "path": relative,
                "classification": next(
                    (item["classification"] for item in findings if item["path"] == relative),
                    None,
                ),
            }
            for relative in CHAIN_STATE_FILES
        ],
        "blockers": blockers,
        "chain_reproducible_on_clean_clone": not blockers and source_tree_reproducible,
        "findings": findings,
        "note": (
            "checkout_sha256 使用当前 git 配置（未覆盖 core.autocrlf），即干净克隆会写出的字节；"
            "eol_drift 判定额外使用 -c core.autocrlf=false。source_tree 的 clean_clone_sha256 "
            "按 scripts/handoff.py 的 source_tree_hash 算法对检出字节重算。"
            "handoff_evidence 与 required_evidence_roles 的登记值来自 handoff.json；该文件本身是"
            "未提交的生命周期文件，因此依赖它的结论以 handoff_sha256 为准。"
        ),
    }

    if redact:
        return _redact(report, tracked_set | set(REQUIRED_EVIDENCE_ROLES.values()))
    return report


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="只读预检：审计链锚点在干净克隆上是否可复现")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--handoff", default=str(DEFAULT_HANDOFF))
    parser.add_argument("--out", default=None)
    parser.add_argument("--all-findings", action="store_true", help="输出全部候选文件明细")
    parser.add_argument("--redact", action="store_true", help="只输出已公开路径的明细")
    parser.add_argument("--summary-only", action="store_true", help="不逐条打印阻塞项，明细只留在 JSON")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    handoff_path = Path(args.handoff).resolve()
    if not handoff_path.is_file():
        print(f"blocked: handoff not found: {handoff_path}")
        return 2
    try:
        report = audit(
            root,
            handoff_path,
            all_findings=args.all_findings,
            redact=args.redact,
        )
    except (OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("mode=objective_chain_anchor_reproducibility_audit")
        print(f"handoff_sha256={report['handoff_sha256']}")
        print(f"handoff_is_dirty={report['handoff_is_dirty']}")
        print(f"tracked_files={report['tracked_files']}")
        print(f"candidate_files={report['candidate_files']}")
        for name in CLASSIFICATIONS:
            print(f"classification_{name}={report['classification_counts'][name]}")
        print(f"tracked_absent_in_clone={report['tracked_absent_in_clone']}")
        tree = report["source_tree"]
        print(
            "source_tree files_worktree=%d files_in_head=%d recorded_files=%s"
            % (tree["files_worktree"], tree["files_in_head"], tree["recorded_files"])
        )
        print(f"  absent_in_head_members={len(tree['absent_in_head_members'])}")
        print(f"  recorded_sha256={tree['recorded_sha256']}")
        print(f"  worktree_sha256={tree['worktree_sha256']}")
        print(f"  worktree_matches_recorded={tree['worktree_matches_recorded']}")
        print(f"  clean_clone_sha256={tree['clean_clone_sha256']}")
        print(f"  reproducible={tree['reproducible']}")
        print(f"  non_reproducible_members={len(tree['non_reproducible_members'])}")
        print(
            "required_roles reproducible=%d/%d"
            % (report["required_roles_reproducible"], report["required_roles_total"])
        )
        for item in report["required_evidence_roles"]:
            print(
                f"  role={item['role']} classification={item['classification']} "
                f"path={item['path']}"
            )
        evidence = report["handoff_evidence"]
        print(
            "handoff_evidence total=%d recorded_matches_checkout=%d mismatched=%d absent=%d"
            % (
                evidence["total"],
                evidence["recorded_matches_checkout"],
                len(evidence["mismatched_paths"]),
                len(evidence["absent_in_clone_paths"]),
            )
        )
        for item in report["chain_state_files"]:
            print(f"chain_state path={item['path']} classification={item['classification']}")
        print(f"blockers={len(report['blockers'])}")
        if not args.summary_only:
            for item in report["blockers"]:
                print(
                    f"  blocker classification={item['classification']} "
                    f"roles={','.join(item['roles'])} path={item['path']}"
                )
        print(f"chain_reproducible_on_clean_clone={report['chain_reproducible_on_clean_clone']}")
        redaction = report.get("redaction")
        if isinstance(redaction, dict) and redaction.get("redacted"):
            print(
                "redacted=True findings %d->%d blockers %d->%d"
                % (
                    redaction["findings_before"],
                    redaction["findings_after"],
                    redaction["blockers_before"],
                    redaction["blockers_after"],
                )
            )

    return 0 if report["chain_reproducible_on_clean_clone"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
