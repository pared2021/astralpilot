"""审计目标注册后各轮次是否满足可复现证据契约。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

DEFAULT_LEDGER = ROOT / "data/reports/objective_rounds.jsonl"
DEFAULT_REPORT = ROOT / "data/reports/objective_round_audit.json"
HEADINGS = (
    "【本轮任务】",
    "【步骤1：编码实现】",
    "【步骤2：运行验证】",
    "【步骤3：结果自评】",
    "【步骤4：修正迭代",
    "【本轮最终结果】",
)
ARTIFACT_ROLES = {"code", "test", "log"}
#: legacy_unverified：登记哈希**缺失**（该轮早于逐文件哈希契约），降级为 gap。
#: legacy_unrecoverable：登记哈希**有值但登记字节已不可获得**（例如文件被外部工具
#: 改写、且 git 历史与任何确定性归一化都无法还原），同样降级为 gap 而不是 error。
#: 区别在于后者必须给出独立的可恢复性判定证据（recoverability_evidence_path），
#: 证明"确实找不回来"这一事实，避免把"找不到"当成"不需要找"。
HASH_POLICIES = {"required", "legacy_unverified", "legacy_unrecoverable"}
# 生命周期状态文件：按 MARVIS_PROMPT 第十二节，这类文件必须在状态迁移时改写
# （例如 GitHub 仓库创建/推送后 github_sync.json 必须从 not_configured 变为 synced；
# 例如 2026-12-03 用户决定把本地运行产物移出 git 可见状态后 .gitignore 必须新增锚定忽略规则）。
# 把它们的内容哈希钉成必需证据会让每一次合规迁移都必然造成证据漂移，因此这里只豁免
# “哈希相等”这一条：文件必须存在、必须仍登记哈希（作为首次登记记录），并且由
# scripts/audit_objective_completion.py 的 validate_github_sync_state 做结构+实时 Git 校验，
# 其强度高于单个哈希。其它证据文件（代码、测试、日志、轮次报告）的哈希绑定不变。
# 名单是精确的固定集合，不做前缀/通配匹配；新增条目需要对应的结构校验或用户决策作为依据。
LIFECYCLE_STATE_ARTIFACTS = frozenset({"github_sync.json", ".gitignore"})
ROUND_RESULTS = {"passed", "failed"}
LOG_SUFFIXES = {".log", ".txt"}
FAILURE_LOG_PATTERNS = (
    r"(?m)^FAILED(?:\s|$)",
    r"\b[1-9]\d*\s+failed\b",
    r"\b[1-9]\d*\s+errors?\b(?!\s*=)",
    r"Traceback \(most recent call last\)",
    r'(?m)^[ \t]{0,2}\{?"status"\s*:\s*"failed"',
    r'(?m)^[ \t]{0,2}\{?"passed"\s*:\s*false',
    r"\bexit(?:[_ ]code)?\s*[:=]\s*[1-9]\d*",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_path(root: Path, value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"证据路径必须是根目录内相对路径：{value}")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径越界：{value}")
    return path


def _has_failure_marker(text: str) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in FAILURE_LOG_PATTERNS)


def _validate_log_artifact(path: Path, artifact: dict[str, Any]) -> list[str]:
    if path.suffix.lower() not in LOG_SUFFIXES:
        return []
    expected_failure = artifact.get("expected_failure", False)
    if type(expected_failure) is not bool:
        return ["log artifact expected_failure must be boolean"]
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"log artifact is not valid UTF-8: {exc}"]
    if not text.strip():
        return ["log artifact is empty"]
    has_failure = _has_failure_marker(text)
    if expected_failure:
        return [] if has_failure else ["expected_failure log lacks explicit failure evidence"]
    return ["log artifact contains explicit failure evidence"] if has_failure else []


def _load_ledger(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"账本第 {line_number} 行不是有效 JSON：{exc.msg}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"账本第 {line_number} 行必须是对象")
        records.append(record)
    return records


def _section(text: str, heading: str, next_heading: str | None = None) -> str:
    pattern = rf"^(?:#{{1,6}}\s*)?{re.escape(heading)}[^\n]*$"
    match = re.search(pattern, text, flags=re.MULTILINE)
    if match is None:
        return ""
    start = match.end()
    if next_heading is None:
        return text[start:]
    next_pattern = rf"^(?:#{{1,6}}\s*)?{re.escape(next_heading)}[^\n]*$"
    next_match = re.search(next_pattern, text[start:], flags=re.MULTILINE)
    return text[start:start + next_match.start()] if next_match else text[start:]


def _validate_report(root: Path, record: dict[str, Any]) -> dict[str, Any]:
    round_id = str(record.get("round_id") or "")
    errors: list[str] = []
    gaps: list[str] = []
    # 先定策略与"已证明不可恢复"的路径集合，再校验哈希：
    # 报告哈希与工件哈希共用同一套降级口径，必须在报告校验之前就位。
    hash_policy = record.get("artifact_hash_policy")
    unrecoverable_paths: set[str] = set()
    if hash_policy not in HASH_POLICIES:
        errors.append(f"invalid artifact_hash_policy: {hash_policy}")
    if hash_policy in {"legacy_unverified", "legacy_unrecoverable"}:
        legacy_path = record.get("legacy_evidence_path")
        legacy_reason = record.get("legacy_reason")
        if not isinstance(legacy_path, str) or not legacy_path:
            errors.append("legacy hash policy requires legacy_evidence_path")
        elif not _safe_path(root, legacy_path).is_file():
            errors.append("legacy evidence path missing")
        elif hash_policy == "legacy_unrecoverable":
            # 证据文件必须**逐路径**确认该绑定不可恢复，不能只凭一句声明。
            try:
                verdict = _read_json(_safe_path(root, legacy_path))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"legacy evidence unreadable: {exc}")
            else:
                unrecoverable_paths = {
                    str(item) for item in (verdict.get("unrecoverable_paths") or [])
                    if isinstance(item, str)
                }
                if not unrecoverable_paths:
                    errors.append("legacy evidence declares no unrecoverable paths")
        if not isinstance(legacy_reason, str) or not legacy_reason:
            errors.append("legacy hash policy requires legacy_reason")

    report_path = _safe_path(root, str(record.get("report_path") or ""))
    report_hash_ok = False
    if not report_path.is_file():
        errors.append("round report missing")
        text = ""
    else:
        expected_hash = str(record.get("report_sha256") or "")
        actual_hash = _sha256(report_path)
        report_hash_ok = re.fullmatch(r"[0-9a-f]{64}", expected_hash) is not None and expected_hash == actual_hash
        if not report_hash_ok:
            if hash_policy == "legacy_unrecoverable" and str(record.get("report_path")) in unrecoverable_paths:
                gaps.append(f"legacy report bytes unrecoverable: {record.get('report_path')}")
            else:
                errors.append("round report hash mismatch")
        text = report_path.read_text(encoding="utf-8")

    sections = {
        heading: _section(text, heading, HEADINGS[index + 1] if index + 1 < len(HEADINGS) else None)
        for index, heading in enumerate(HEADINGS)
    }
    missing_headings = [heading for heading, content in sections.items() if not content.strip()]
    if missing_headings:
        errors.append(f"missing or empty sections: {missing_headings}")

    implementation = sections["【步骤1：编码实现】"]
    delivery_tokens = ("技术选型", "最小基线", "依赖", "命令", "预期", "外部成功判据", "外部失败判据")
    if any(token not in implementation for token in delivery_tokens):
        errors.append("implementation section lacks delivery contract")
    if "```" not in implementation:
        errors.append("implementation section lacks runnable command block")
    if "pip install" not in implementation and "不新增依赖" not in implementation:
        errors.append("implementation section lacks dependency installation statement")

    verification = sections["【步骤2：运行验证】"]
    if any(token not in verification for token in ("实测", "SHA-256", "独立验证")):
        errors.append("verification section lacks measured or independent evidence")

    review = sections["【步骤3：结果自评】"]
    if any(token not in review for token in ("功能跑通", "稳定性", "可复用性", "错误闭环")):
        errors.append("review section lacks four required dimensions")
    score_match = re.search(r"评分[：:\s*]*\**\s*(\d+(?:\.\d+)?)\s*/\s*10", review)
    score = float(score_match.group(1)) if score_match else None
    if score is None or not 0 <= score <= 10:
        errors.append("review section lacks valid score")

    correction = sections["【步骤4：修正迭代"]
    if not correction.strip():
        errors.append("correction section is empty")
    elif "根因" not in correction and "未淘汰" not in correction and "无需修正" not in correction:
        errors.append("correction section lacks root cause or explicit no-change decision")

    final = sections["【本轮最终结果】"]
    if "本轮" not in final or "总目标" not in final:
        errors.append("final section lacks round and objective status")

    artifacts = record.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("artifacts must be a non-empty list")
        artifacts = []
    roles: set[str] = set()
    seen_paths: dict[str, str] = {}
    artifact_results: list[dict[str, Any]] = []
    state_artifact_drift: list[str] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            errors.append("artifact must be an object")
            continue
        role = str(artifact.get("role") or "")
        if role not in ARTIFACT_ROLES:
            errors.append(f"invalid artifact role: {role}")
            continue
        roles.add(role)
        try:
            path = _safe_path(root, str(artifact.get("path") or ""))
        except ValueError as exc:
            errors.append(str(exc))
            continue
        path_key = path.resolve().as_posix().casefold()
        if path_key in seen_paths:
            errors.append(f"duplicate artifact path across roles: {artifact.get('path')}")
        else:
            seen_paths[path_key] = role
        relative = path.relative_to(root).as_posix()
        if role == "test" and not ("tests" in Path(relative).parts and path.suffix == ".py"):
            errors.append(f"test artifact must be a Python test source under tests/: {artifact.get('path')}")
        item: dict[str, Any] = {"path": str(path), "role": role, "exists": path.is_file()}
        if not path.is_file():
            errors.append(f"artifact missing: {artifact.get('path')}")
        else:
            actual = _sha256(path)
            item["sha256"] = actual
            if role == "log":
                item["expected_failure"] = artifact.get("expected_failure", False)
                errors.extend(_validate_log_artifact(path, artifact))
            expected = artifact.get("sha256")
            if expected is None:
                if role in {"code", "test"} and hash_policy == "legacy_unverified":
                    item["hash_verified"] = False
                    gaps.append(f"legacy artifact hash unavailable: {artifact.get('path')}")
                else:
                    errors.append(f"artifact hash missing: {artifact.get('path')}")
            elif not isinstance(expected, str) or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
                errors.append(f"artifact hash invalid: {artifact.get('path')}")
            elif expected != actual:
                if relative in LIFECYCLE_STATE_ARTIFACTS:
                    item["hash_verified"] = False
                    item["hash_drift_exempt"] = True
                    item["registered_sha256"] = expected
                    state_artifact_drift.append(
                        f"{artifact.get('path')}: registered {expected[:12]}... now {actual[:12]}..."
                    )
                elif hash_policy == "legacy_unrecoverable" and str(artifact.get("path")) in unrecoverable_paths:
                    # 独立可恢复性判定已逐路径确认：登记字节确实找不回来 -> 降级为 gap。
                    item["hash_verified"] = False
                    item["hash_unrecoverable"] = True
                    item["registered_sha256"] = expected
                    gaps.append(
                        f"legacy artifact bytes unrecoverable: {artifact.get('path')}"
                    )
                else:
                    errors.append(f"artifact hash mismatch: {artifact.get('path')}")
            else:
                item["hash_verified"] = True
        artifact_results.append(item)
    if roles != ARTIFACT_ROLES:
        errors.append(f"artifacts must include code, test and log; got {sorted(roles)}")

    delivery_markers = ("implementation", "dependency", "runnable", "artifact", "证据路径", "hash")
    closure_markers = ("verification", "review", "score", "correction")
    delivery_ok = report_hash_ok and not missing_headings and not gaps and not any(
        marker in error for error in errors for marker in delivery_markers
    )
    closure_ok = report_hash_ok and not missing_headings and not any(
        marker in error for error in errors for marker in closure_markers
    )
    status = "failed" if errors else "partial" if gaps else "passed"
    return {
        "round_id": round_id,
        "sequence": record.get("sequence"),
        "result": record.get("result"),
        "reproducible_improvement": record.get("reproducible_improvement"),
        "artifact_hash_policy": hash_policy,
        "report_path": str(report_path),
        "report_sha256": _sha256(report_path) if report_path.is_file() else None,
        "report_hash_ok": report_hash_ok,
        "sections_present": report_hash_ok and not missing_headings,
        "delivery_ok": delivery_ok,
        "closure_ok": closure_ok,
        "score": score,
        "artifacts": artifact_results,
        "state_artifact_drift": state_artifact_drift,
        "status": status,
        "errors": errors,
        "gaps": gaps,
        "passed": status == "passed",
    }


def _elimination_required(previous: dict[str, Any] | None, current: dict[str, Any]) -> bool:
    if previous is None:
        return False
    same_root_failure = (
        previous.get("result") == "failed"
        and current.get("result") == "failed"
        and isinstance(previous.get("failure_root"), str)
        and bool(previous.get("failure_root"))
        and previous.get("failure_root") == current.get("failure_root")
    )
    no_improvement = (
        previous.get("reproducible_improvement") is False
        and current.get("reproducible_improvement") is False
    )
    return same_root_failure or no_improvement


def _validate_elimination(root: Path, record: dict[str, Any], required: bool) -> list[str]:
    errors: list[str] = []
    if record.get("result") == "failed" and not record.get("failure_root"):
        errors.append("failed round must record failure_root")
    if not required:
        if record.get("elimination_record_path"):
            errors.append("elimination record provided without consecutive trigger")
        return errors
    value = record.get("elimination_record_path")
    if not value:
        errors.append("consecutive failure or no-improvement requires elimination record")
        return errors
    try:
        path = _safe_path(root, str(value))
    except ValueError as exc:
        return [str(exc)]
    if not path.is_file():
        return ["elimination record missing"]
    text = path.read_text(encoding="utf-8")
    if "淘汰" not in text or "替代" not in text:
        errors.append("elimination record must state eliminated path and alternative")
    return errors


def _validate_historical_manifest(root: Path, meta: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    details: dict[str, Any] = {"verified": False, "count": 0}
    value = meta.get("historical_manifest_path")
    expected_hash = meta.get("historical_manifest_sha256")
    if not isinstance(value, str) or not value:
        return ["historical manifest path missing"], details
    try:
        path = _safe_path(root, value)
    except ValueError as exc:
        return [str(exc)], details
    details["path"] = str(path)
    if not path.is_file():
        return ["historical manifest missing"], details
    actual_hash = _sha256(path)
    details["sha256"] = actual_hash
    if not isinstance(expected_hash, str) or re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
        errors.append("historical manifest hash invalid")
    elif expected_hash != actual_hash:
        errors.append("historical manifest hash mismatch")
    try:
        manifest = _read_json(path)
    except Exception as exc:
        errors.append(f"historical manifest unreadable: {type(exc).__name__}: {exc}")
        return errors, details
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        errors.append("historical manifest schema invalid")
        return errors, details
    files = manifest.get("files")
    if not isinstance(files, list):
        errors.append("historical manifest files must be a list")
        return errors, details
    expected_files: list[dict[str, str]] = []
    for item in files:
        if not isinstance(item, dict):
            errors.append("historical manifest entry must be an object")
            continue
        relative = item.get("path")
        digest = item.get("sha256")
        if not isinstance(relative, str) or not isinstance(digest, str):
            errors.append("historical manifest entry lacks path or sha256")
            continue
        try:
            file_path = _safe_path(root, relative)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if not file_path.is_file():
            errors.append(f"historical evidence missing: {relative}")
            continue
        actual = _sha256(file_path)
        if digest != actual:
            errors.append(f"historical evidence hash mismatch: {relative}")
        expected_files.append({"path": relative, "sha256": digest})
    current_files = [
        {"path": path.relative_to(root).as_posix(), "sha256": _sha256(path)}
        for path in sorted((root / "data/reports").glob("iteration*/summary.json"))
    ]
    if expected_files != current_files:
        errors.append("historical iteration set does not match frozen manifest")
    details["count"] = len(current_files)
    details["verified"] = not errors
    return errors, details


def audit_objective_rounds(
    root: str | Path = ROOT,
    *,
    ledger_path: str | Path | None = None,
    out_path: str | Path | None = None,
    write_report: bool = True,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(root).resolve()
    ledger = Path(ledger_path).resolve() if ledger_path else root / "data/reports/objective_rounds.jsonl"
    output = Path(out_path).resolve() if out_path else root / "data/reports/objective_round_audit.json"
    errors: list[str] = []
    gaps: list[str] = []
    state_drift: list[str] = []
    records: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    historical: dict[str, Any] = {"verified": False, "count": 0}
    if not ledger.is_file():
        errors.append("objective round ledger missing")
    else:
        try:
            records = _load_ledger(ledger)
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    if records:
        meta = records[0]
        if meta.get("record_type") != "meta" or type(meta.get("schema_version")) is not int or meta.get("schema_version") != 1:
            errors.append("ledger must start with schema_version=1 meta record")
        if meta.get("scope") != "rounds_started_after_objective_registration":
            errors.append("ledger scope is not objective registration rounds")
        if meta.get("historical_iteration_policy") != "preserved_out_of_scope":
            errors.append("ledger must preserve historical iterations out of scope")
        try:
            objective_path = _safe_path(root, str(meta.get("objective_path") or ""))
            expected_objective = str(meta.get("objective_sha256") or "")
            if not objective_path.is_file() or _sha256(objective_path) != expected_objective:
                errors.append("objective hash mismatch")
        except ValueError as exc:
            errors.append(str(exc))
        historical_errors, historical = _validate_historical_manifest(root, meta)
        errors.extend(historical_errors)
        if sum(record.get("record_type") == "meta" for record in records) != 1:
            errors.append("ledger must contain exactly one meta record")

    rounds: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        record_type = record.get("record_type")
        if record_type == "meta":
            if index != 0:
                errors.append("meta record must be the first ledger record")
            continue
        if record_type != "round":
            errors.append(f"unknown ledger record_type at line {index + 1}: {record_type}")
            continue
        rounds.append(record)
        round_id = record.get("round_id")
        if not isinstance(round_id, str) or not round_id:
            errors.append(f"round at line {index + 1} has invalid round_id")
        if type(record.get("sequence")) is not int:
            errors.append(f"round {round_id} sequence must be an integer")
        if not isinstance(record.get("title"), str) or not record.get("title"):
            errors.append(f"round {round_id} title must be a non-empty string")
        if record.get("result") not in ROUND_RESULTS:
            errors.append(f"round {round_id} result must be passed or failed")
        if type(record.get("reproducible_improvement")) is not bool:
            errors.append(f"round {round_id} reproducible_improvement must be boolean")
        failure_root = record.get("failure_root")
        if failure_root is not None and not isinstance(failure_root, str):
            errors.append(f"round {round_id} failure_root must be a string or null")
        elimination_path = record.get("elimination_record_path")
        if elimination_path is not None and not isinstance(elimination_path, str):
            errors.append(f"round {round_id} elimination_record_path must be a string or null")

    if not rounds:
        errors.append("ledger contains no objective rounds")
    sequences = [record.get("sequence") for record in rounds]
    if sequences != list(range(1, len(rounds) + 1)):
        errors.append("round sequence must be contiguous and start at 1")
    round_ids = [record.get("round_id") for record in rounds]
    if any(not isinstance(value, str) or not value for value in round_ids) or len(set(round_ids)) != len(round_ids):
        errors.append("round IDs must be non-empty and unique")

    round_results: list[dict[str, Any]] = []
    elimination_results: list[dict[str, Any]] = []
    ledger_ok = not errors
    previous: dict[str, Any] | None = None
    for record in rounds:
        result = _validate_report(root, record)
        round_results.append(result)
        required = _elimination_required(previous, record)
        elimination_errors = _validate_elimination(root, record, required)
        elimination_results.append({
            "round_id": result["round_id"],
            "required": required,
            "record_path": record.get("elimination_record_path"),
            "errors": elimination_errors,
            "passed": not elimination_errors,
        })
        errors.extend(f"{result['round_id']}: {error}" for error in result["errors"])
        gaps.extend(f"{result['round_id']}: {gap}" for gap in result["gaps"])
        errors.extend(f"{result['round_id']}: {error}" for error in elimination_errors)
        state_drift.extend(
            f"{result['round_id']}: {entry}" for entry in result.get("state_artifact_drift", [])
        )
        previous = record

    status = "failed" if errors else "partial" if gaps else "passed"
    report = {
        "schema_version": 1,
        "mode": "objective_round_evidence_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "ledger_path": str(ledger),
        "ledger_sha256": _sha256(ledger) if ledger.is_file() else None,
        "objective_path": str(root / str(meta.get("objective_path") or "")),
        "objective_sha256": meta.get("objective_sha256"),
        "scope": meta.get("scope"),
        "ledger_ok": ledger_ok,
        "status": status,
        "passed": status == "passed",
        "summary": {
            "rounds_total": len(rounds),
            "rounds_passed": sum(item["status"] == "passed" for item in round_results),
            "rounds_partial": sum(item["status"] == "partial" for item in round_results),
            "rounds_failed": sum(item["status"] == "failed" for item in round_results),
            "elimination_records_required": sum(item["required"] for item in elimination_results),
            "historical_iteration_summaries_excluded": historical.get("count", 0),
        },
        "rounds": round_results,
        "path_elimination": elimination_results,
        "historical_iterations": {
            **historical,
            "scope": "preserved_out_of_scope",
            "reason": "这些 iteration 早于当前目标注册；不得用来替代目标内轮次证据。",
        },
        "errors": errors,
        "gaps": gaps,
        "state_artifact_drift": state_drift,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    if write_report:
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(output.name + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
        report["report_path"] = str(output)
    else:
        report["report_path"] = None
    return report


def audit_exit_code(report: dict[str, Any]) -> int:
    return 0 if report.get("passed") is True and report.get("status") == "passed" else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="审计目标内轮次的代码、日志、报告和错误闭环证据")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    parser.add_argument("--out", default=str(DEFAULT_REPORT))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = audit_objective_rounds(args.root, ledger_path=args.ledger, out_path=args.out)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({
                "status": report["status"],
                "summary": report["summary"],
                "errors": report["errors"],
                "gaps": report["gaps"],
                "report_path": report["report_path"],
                "wall_ms": report["wall_ms"],
            }, ensure_ascii=False, indent=2))
        return audit_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
