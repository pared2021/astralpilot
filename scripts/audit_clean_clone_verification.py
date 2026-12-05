"""干净克隆直接验证（只读；只在临时目录写文件）。

为什么需要它：第 40 轮通过逐文件比对检出字节，推导出"审计链在干净克隆上不可复现"。
但那是推导，不是直接证据。本脚本做一次真实克隆，然后在克隆里用**克隆自带的已提交
代码**运行交接校验与轮次审计，得到干净克隆上的实际结论；再在**工作区**用同样的命令
跑一遍作为基线，最后比较两侧阻塞项，得到"克隆是否引入了工作区没有的阻塞项"。

这同时是对第 40 轮结论的独立复核：它不使用第 40 轮的分类逻辑，而是让 git 自己
materialize 文件、让项目自己的校验器自己报错。

输出只给分类计数与有界样例（SAMPLE_LIMIT）；完整原始报告保留在临时目录中，路径写入
输出。--redact 会把既不在 git ls-files 中、也不在 REQUIRED_EVIDENCE_ROLES 中的路径
token 替换为占位符，只保留替换计数，不保留被替换的值。

安全边界：只在临时目录写文件，不修改仓库内任何文件；不推送、不提交、不改写历史。
临时目录不会被删除，其路径写入输出，便于复核。

退出码：0 测量完成且克隆未引入工作区没有的阻塞项；1 克隆引入了新的阻塞项；
2 克隆或关键步骤失败。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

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

SOURCE_TREE_PROBE = (
    "import json,sys\n"
    "from pathlib import Path\n"
    "sys.path.insert(0, str(Path.cwd()))\n"
    "from scripts.handoff import source_tree_hash\n"
    "print(json.dumps(source_tree_hash(Path.cwd()), ensure_ascii=False))\n"
)

SAMPLE_LIMIT = 10
AUDIT_TIMEOUT = 900
CLONE_TIMEOUT = 900
PATH_TOKEN = re.compile(r"[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)+")
REDACTED = "<redacted:untracked-path>"


def _run(
    command: list[str],
    cwd: Path | None = None,
    timeout: int = AUDIT_TIMEOUT,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, cwd=str(cwd) if cwd else None, timeout=timeout, check=False)


def _parse_json_output(result: subprocess.CompletedProcess[bytes]) -> Any:
    text = result.stdout.decode("utf-8", "replace").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _tracked_paths(repo: Path) -> set[str]:
    result = _run(["git", "-C", str(repo), "ls-files"], timeout=300)
    if result.returncode != 0:
        return set()
    return {line for line in result.stdout.decode("utf-8", "replace").splitlines() if line}


def _clone(root: Path, destination: Path) -> dict[str, Any]:
    result = _run(
        ["git", "clone", "--quiet", "--no-hardlinks", str(root), str(destination)],
        timeout=CLONE_TIMEOUT,
    )
    return {
        "command": "git clone --quiet --no-hardlinks <root> <destination>",
        "exit_code": result.returncode,
        "stderr": result.stderr.decode("utf-8", "replace").strip()[:2000],
    }


def _role_presence(repo: Path) -> list[dict[str, Any]]:
    return [
        {"role": role, "path": relative, "present": (repo / relative).is_file()}
        for role, relative in sorted(REQUIRED_EVIDENCE_ROLES.items())
    ]


def _source_tree(repo: Path) -> dict[str, Any] | None:
    payload = _parse_json_output(_run([sys.executable, "-c", SOURCE_TREE_PROBE], cwd=repo))
    if not isinstance(payload, dict):
        return None
    return {"files": payload.get("files"), "sha256": payload.get("sha256")}


def _recorded_source_tree(handoff_path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(handoff_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"files": None, "sha256": None}
    code_version = payload.get("code_version") if isinstance(payload, dict) else None
    if not isinstance(code_version, dict):
        return {"files": None, "sha256": None}
    return {"files": code_version.get("files"), "sha256": code_version.get("sha256")}


def _handoff_error_category(error: str) -> str:
    if error.startswith("evidence missing: "):
        return "evidence_missing"
    if error.startswith("evidence hash mismatch: "):
        return "evidence_hash_mismatch"
    if error.startswith("required evidence role missing"):
        return "required_role_missing"
    return "other"


def _round_error_category(error: str) -> str:
    if "artifact missing: " in error:
        return "artifact_missing"
    if "artifact hash mismatch: " in error:
        return "artifact_hash_mismatch"
    if "round report hash mismatch" in error:
        return "round_report_hash_mismatch"
    if error == "objective hash mismatch":
        return "objective_hash_mismatch"
    if error == "historical manifest missing":
        return "historical_manifest_missing"
    return "other"


def _round_of(error: str) -> str | None:
    head = error.split(": ", 1)[0]
    return head if head.startswith("objective_") else None


def _summarize(errors: list[str], categorizer) -> dict[str, Any]:
    counts = Counter(categorizer(item) for item in errors)
    samples: dict[str, list[str]] = {}
    for item in errors:
        bucket = categorizer(item)
        bucket_samples = samples.setdefault(bucket, [])
        if len(bucket_samples) < SAMPLE_LIMIT:
            bucket_samples.append(item)
    return {
        "total": len(errors),
        "categories": dict(sorted(counts.items())),
        "samples": {key: value for key, value in sorted(samples.items())},
    }


def _redact_text(text: str, allowed: set[str]) -> tuple[str, int]:
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        token = match.group(0)
        if token in allowed:
            return token
        count += 1
        return REDACTED

    return PATH_TOKEN.sub(replace, text), count


def _redact_value(value: Any, allowed: set[str], stats: dict[str, int]) -> Any:
    if isinstance(value, str):
        redacted, count = _redact_text(value, allowed)
        stats["redacted_tokens"] += count
        return redacted
    if isinstance(value, list):
        return [_redact_value(item, allowed, stats) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item, allowed, stats) for key, item in value.items()}
    return value


def _handoff_verify(repo: Path, handoff_path: Path, out_path: Path) -> dict[str, Any]:
    command = [
        sys.executable,
        str(repo / "scripts/handoff.py"),
        "verify",
        "--root",
        str(repo),
        "--handoff",
        str(handoff_path),
        "--out",
        str(out_path),
    ]
    result = _run(command, cwd=repo)
    payload = _parse_json_output(result)
    if not isinstance(payload, dict):
        return {
            "exit_code": result.returncode,
            "parsed": False,
            "raw_report_path": str(out_path),
            "stderr": result.stderr.decode("utf-8", "replace")[:2000],
        }
    errors = payload.get("errors", [])
    return {
        "exit_code": result.returncode,
        "parsed": True,
        "status": payload.get("status"),
        "errors": _summarize(errors, _handoff_error_category),
        "evidence_files_verified": payload.get("evidence_files_verified"),
        "source_tree_recomputed": payload.get("source_tree_recomputed"),
        "raw_report_path": str(out_path),
    }


def _round_audit(repo: Path, out_path: Path) -> dict[str, Any]:
    command = [
        sys.executable,
        str(repo / "scripts/audit_objective_rounds.py"),
        "--root",
        str(repo),
        "--out",
        str(out_path),
        "--json",
    ]
    result = _run(command, cwd=repo)
    payload = _parse_json_output(result)
    if not isinstance(payload, dict):
        return {
            "exit_code": result.returncode,
            "parsed": False,
            "raw_report_path": str(out_path),
            "stderr": result.stderr.decode("utf-8", "replace")[:2000],
        }
    errors = payload.get("errors", [])
    affected = sorted({item for item in (_round_of(error) for error in errors) if item})
    return {
        "exit_code": result.returncode,
        "parsed": True,
        "status": payload.get("status"),
        "errors": _summarize(errors, _round_error_category),
        "affected_rounds": affected,
        "affected_round_count": len(affected),
        "summary": payload.get("summary", {}),
        "raw_report_path": str(out_path),
    }


def _side(side: str, repo: Path, handoff_path: Path, scratch: Path) -> dict[str, Any]:
    """在一侧（clone 或 worktree）用该侧自己的代码跑同一组检查。"""
    roles = _role_presence(repo)
    missing = [item["role"] for item in roles if not item["present"]]
    tree = _source_tree(repo)
    recorded = _recorded_source_tree(handoff_path)
    handoff_verify = _handoff_verify(repo, handoff_path, scratch / f"{side}_handoff_verify.json")
    round_audit = _round_audit(repo, scratch / f"{side}_round_audit.json")
    matches = tree is not None and tree.get("sha256") == recorded.get("sha256")

    blockers: list[dict[str, Any]] = []
    if missing:
        blockers.append(
            {"kind": "required_role_missing", "side": side, "count": len(missing), "detail": missing}
        )
    if not matches:
        blockers.append(
            {
                "kind": "source_tree_mismatch",
                "side": side,
                "count": 1,
                "detail": {
                    "recorded_files": recorded.get("files"),
                    "recorded_sha256": recorded.get("sha256"),
                    "side_files": None if tree is None else tree.get("files"),
                    "side_sha256": None if tree is None else tree.get("sha256"),
                },
            }
        )
    if handoff_verify.get("parsed") and handoff_verify.get("status") != "passed":
        blockers.append(
            {
                "kind": "handoff_verify_failed",
                "side": side,
                "count": handoff_verify["errors"]["total"],
                "detail": handoff_verify["errors"]["categories"],
            }
        )
    if round_audit.get("parsed") and round_audit.get("status") != "passed":
        blockers.append(
            {
                "kind": "round_audit_failed",
                "side": side,
                "count": round_audit["errors"]["total"],
                "detail": round_audit["errors"]["categories"],
            }
        )

    return {
        "side": side,
        "repo": str(repo),
        "handoff_path": str(handoff_path),
        "required_roles": roles,
        "required_roles_missing": missing,
        "source_tree": tree,
        "recorded_source_tree": recorded,
        "source_tree_matches_recorded": matches,
        "handoff_verify": handoff_verify,
        "round_audit": round_audit,
        "blockers": blockers,
    }


def _new_categories(clone_block: dict[str, Any], worktree_block: dict[str, Any]) -> list[str]:
    clone_categories = set(clone_block.get("errors", {}).get("categories", {}))
    worktree_categories = set(worktree_block.get("errors", {}).get("categories", {}))
    return sorted(clone_categories - worktree_categories)


def verify(root: Path, scratch: Path, handoff_path: Path, redact: bool = False) -> dict[str, Any]:
    clone = scratch / "clone"
    clone_info = _clone(root, clone)
    if clone_info["exit_code"] != 0 or not clone.is_dir():
        raise OSError(f"clone failed: {clone_info['stderr']}")

    clone_side = _side("clone", clone, clone / "handoff.json", scratch)
    worktree_side = _side("worktree", root, handoff_path, scratch)

    clone_kinds = {item["kind"] for item in clone_side["blockers"]}
    worktree_kinds = {item["kind"] for item in worktree_side["blockers"]}
    new_blocker_kinds = sorted(clone_kinds - worktree_kinds)

    report: dict[str, Any] = {
        "schema_version": 2,
        "mode": "objective_clean_clone_verification",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "handoff_path": str(handoff_path),
        "scratch_dir": str(scratch),
        "clone_dir": str(clone),
        "clone": clone_info,
        "clone_side": clone_side,
        "worktree_side": worktree_side,
        "new_blocker_kinds": new_blocker_kinds,
        "new_error_categories": {
            "handoff_verify": _new_categories(
                clone_side["handoff_verify"], worktree_side["handoff_verify"]
            ),
            "round_audit": _new_categories(clone_side["round_audit"], worktree_side["round_audit"]),
        },
        "blockers": clone_side["blockers"],
        "clean_clone_verified": not clone_side["blockers"],
        "clone_introduced_new_blockers": bool(new_blocker_kinds),
        "note": (
            "克隆使用 git clone --no-hardlinks，检出配置取本机全局/系统 git 配置，"
            "与第 37、38、40 轮用 git cat-file --filters 测得的配置一致。"
            "两侧校验器都是各自仓库自带的代码：克隆侧是已提交代码，工作区侧是当前工作区代码。"
            "工作区侧的源码树包含本轮尚未提交的新文件，因此 source_tree_mismatch 可能同时出现在两侧，"
            "比较只针对克隆侧新出现的阻塞项类别。"
            "错误只给分类计数与有界样例，完整原始报告在 raw_report_path。"
            "临时目录不会删除，路径见 scratch_dir。"
        ),
    }

    if redact:
        allowed = _tracked_paths(root) | _tracked_paths(clone) | set(REQUIRED_EVIDENCE_ROLES.values())
        stats = {"redacted_tokens": 0}
        report = _redact_value(report, allowed, stats)
        report["redaction"] = {
            "mode": "untracked-path",
            "redacted_tokens": stats["redacted_tokens"],
            "allowed_basis": "git ls-files of root and clone plus REQUIRED_EVIDENCE_ROLES",
        }

    return report


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def _print_report(report: dict[str, Any]) -> None:
    print("mode=objective_clean_clone_verification")
    print(f"scratch_dir={report['scratch_dir']}")
    print(f"clone_exit_code={report['clone']['exit_code']}")
    clone_side = report["clone_side"]
    worktree_side = report["worktree_side"]
    print(f"clone_required_roles_missing={len(clone_side['required_roles_missing'])}")
    for role in clone_side["required_roles_missing"]:
        print(f"  clone_missing_role={role}")
    print(f"worktree_required_roles_missing={len(worktree_side['required_roles_missing'])}")
    for side in (clone_side, worktree_side):
        tree = side["source_tree"]
        recorded = side["recorded_source_tree"]
        label = side["side"]
        print(
            "%s_source_tree files=%s sha256=%s"
            % (label, None if tree is None else tree.get("files"), None if tree is None else tree.get("sha256"))
        )
        print(
            "%s_recorded_source_tree files=%s sha256=%s"
            % (label, recorded.get("files"), recorded.get("sha256"))
        )
        print(f"{label}_source_tree_matches_recorded={side['source_tree_matches_recorded']}")
        verify_block = side["handoff_verify"]
        print(
            "%s_handoff_verify status=%s errors=%s"
            % (label, verify_block.get("status"), verify_block.get("errors", {}).get("total"))
        )
        for key, value in verify_block.get("errors", {}).get("categories", {}).items():
            print(f"  {label}_handoff_category={key} count={value}")
        audit_block = side["round_audit"]
        print(
            "%s_round_audit status=%s errors=%s affected_rounds=%s"
            % (
                label,
                audit_block.get("status"),
                audit_block.get("errors", {}).get("total"),
                audit_block.get("affected_round_count"),
            )
        )
        for key, value in audit_block.get("errors", {}).get("categories", {}).items():
            print(f"  {label}_round_category={key} count={value}")
        print(f"{label}_blockers={len(side['blockers'])}")
        for item in side["blockers"]:
            print(f"  {label}_blocker kind={item['kind']} count={item['count']}")
    print(f"new_blocker_kinds={','.join(report['new_blocker_kinds'])}")
    print(
        "new_error_categories handoff_verify=%s round_audit=%s"
        % (
            ",".join(report["new_error_categories"]["handoff_verify"]),
            ",".join(report["new_error_categories"]["round_audit"]),
        )
    )
    print(f"clean_clone_verified={report['clean_clone_verified']}")
    print(f"clone_introduced_new_blockers={report['clone_introduced_new_blockers']}")
    if "redaction" in report:
        print(f"redacted_tokens={report['redaction']['redacted_tokens']}")


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="只读：在临时目录做真实克隆并直接验证审计链")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--handoff", default=str(ROOT / "handoff.json"))
    parser.add_argument("--scratch", default=None, help="临时目录；缺省用系统临时目录新建")
    parser.add_argument("--out", default=None)
    parser.add_argument("--redact", action="store_true", help="替换未跟踪路径 token，只保留计数")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    handoff_path = Path(args.handoff).resolve()
    scratch = (
        Path(args.scratch).resolve()
        if args.scratch
        else Path(tempfile.mkdtemp(prefix="astralpilot_clean_clone_"))
    )
    scratch.mkdir(parents=True, exist_ok=True)

    try:
        report = verify(root, scratch, handoff_path, redact=args.redact)
    except (OSError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)

    return 0 if not report["clone_introduced_new_blockers"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
