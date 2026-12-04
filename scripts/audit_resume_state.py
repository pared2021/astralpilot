"""恢复期只读状态审计：检测交接产物与当前工作区、目标文本之间的漂移。

为什么需要它：handoff.json / github_sync.json / 轮次账本都是快照。恢复时如果直接
采信快照，可能把过期状态当成事实。本脚本只做只读比对并输出可复核的漂移清单，
默认不写入任何文件（只有显式传入 --out 才落盘审计结果）。

退出码：0 无漂移；1 检测到漂移；2 关键材料不可读（blocked）。
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

HANDOFF_RELATIVE = "handoff.json"
GITHUB_SYNC_RELATIVE = "github_sync.json"
LEDGER_RELATIVE = "data/reports/objective_rounds.jsonl"
LABEL_POLICY_RELATIVE = (
    "data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json"
)
SYNC_STATES = {"synced", "pending", "failed", "not_configured"}
SEVERITY = {"ok": "info", "gate": "warning", "drift": "error", "blocked": "error"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize(value: str) -> str:
    return value.replace("\\", "/").strip()


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _diff_lines(left: str, right: str) -> list[str]:
    diff = difflib.unified_diff(left.splitlines(), right.splitlines(), lineterm="")
    return [line for line in diff if line[:1] in {"+", "-"} and not line.startswith(("+++", "---"))]


def collect_git_state(root: Path) -> dict[str, Any]:
    """只读采集 Git 状态；非仓库或命令失败时返回 available=False。"""

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    probe = run(["rev-parse", "--is-inside-work-tree"])
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return {"available": False, "reason": (probe.stderr or probe.stdout).strip()[:200]}
    head = run(["rev-parse", "HEAD"]).stdout.strip() or None
    committed = run(["log", "-1", "--format=%cI"]).stdout.strip() or None
    status = run(["status", "--porcelain"])
    dirty: list[str] = []
    untracked: list[str] = []
    for line in status.stdout.splitlines():
        if len(line) < 4:
            continue
        code, raw = line[:2], line[3:].strip()
        if " -> " in raw:
            raw = raw.split(" -> ", 1)[1]
        raw = raw.strip('"')
        if not raw:
            continue
        (untracked if code == "??" else dirty).append(_normalize(raw))
    return {
        "available": True,
        "head": head,
        "head_committed_at": committed,
        "dirty_files": sorted(set(dirty)),
        "untracked_files": sorted(set(untracked)),
    }


def _finding(
    identifier: str,
    status: str,
    detail: str,
    *,
    expected: Any = None,
    observed: Any = None,
) -> dict[str, Any]:
    return {
        "id": identifier,
        "status": status,
        "severity": SEVERITY[status],
        "detail": detail,
        "expected": expected,
        "observed": observed,
    }


def _load_optional_json(path: Path) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, "missing"
    try:
        return _read_json(path), None
    except Exception as exc:  # noqa: BLE001 - 明确记录不可读原因
        return None, f"{type(exc).__name__}: {exc}"


def audit_resume_state(
    root: str | Path = ROOT,
    *,
    current_objective: str | Path | None = None,
    git_state: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """比对交接产物与当前工作区/目标文本，返回结构化漂移清单（只读）。"""

    root = Path(root).resolve()
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    state = git_state if git_state is not None else collect_git_state(root)
    findings: list[dict[str, Any]] = []

    def add(identifier: str, status: str, detail: str, *, expected: Any = None, observed: Any = None) -> None:
        findings.append(_finding(identifier, status, detail, expected=expected, observed=observed))

    handoff, handoff_error = _load_optional_json(root / HANDOFF_RELATIVE)
    if handoff_error is not None or not isinstance(handoff, dict):
        add(
            "handoff_readable",
            "blocked",
            f"handoff.json 不可用（{handoff_error or '顶层不是对象'}），无法判断恢复状态",
        )
        return _report(root, moment, current_objective, state, findings)

    sync, sync_error = _load_optional_json(root / GITHUB_SYNC_RELATIVE)
    if sync_error is not None or not isinstance(sync, dict):
        add("github_sync_readable", "blocked", f"github_sync.json 不可用（{sync_error or '顶层不是对象'}）")
        sync = None
    else:
        add("github_sync_readable", "ok", "github_sync.json 可解析")

    ledger_path = root / LEDGER_RELATIVE
    ledger_meta: dict[str, Any] | None = None
    if not ledger_path.is_file():
        add("ledger_readable", "blocked", f"{LEDGER_RELATIVE} 缺失，无法核对目标绑定")
    else:
        try:
            first = ledger_path.read_text(encoding="utf-8").splitlines()[0]
            record = json.loads(first)
        except Exception as exc:  # noqa: BLE001
            add("ledger_readable", "blocked", f"账本首行不可解析：{type(exc).__name__}: {exc}")
        else:
            if isinstance(record, dict) and record.get("record_type") == "meta":
                ledger_meta = record
                add("ledger_readable", "ok", "账本首行是 meta 记录")
            else:
                add("ledger_readable", "blocked", "账本首行不是 meta 记录，无法核对目标绑定")

    # 1) 工作区脏文件 vs handoff.process_state
    expected_dirty = sorted(
        {_normalize(str(item)) for item in (handoff.get("process_state") or {}).get("uncommitted_files") or []}
    )
    if not state.get("available"):
        add("worktree_vs_handoff_process_state", "blocked", f"无法读取 Git 状态：{state.get('reason')}")
    else:
        observed_dirty = list(state.get("dirty_files") or [])
        missing = sorted(set(observed_dirty) - set(expected_dirty))
        stale = sorted(set(expected_dirty) - set(observed_dirty))
        if missing or stale:
            add(
                "worktree_vs_handoff_process_state",
                "drift",
                "工作区脏文件与 handoff.process_state.uncommitted_files 不一致",
                expected=expected_dirty,
                observed={
                    "dirty_files": observed_dirty,
                    "missing_from_handoff": missing,
                    "stale_in_handoff": stale,
                    "untracked_files": list(state.get("untracked_files") or []),
                },
            )
        else:
            add(
                "worktree_vs_handoff_process_state",
                "ok",
                "工作区脏文件与 handoff.process_state 一致",
                expected=expected_dirty,
                observed={"dirty_files": observed_dirty},
            )

    # 2) 目标文本绑定
    meta_objective = str((ledger_meta or {}).get("objective_path") or "")
    meta_objective_path = root / meta_objective if meta_objective else None
    if meta_objective_path is None or not meta_objective_path.is_file():
        add("ledger_objective_hash", "blocked", f"账本绑定的目标文件不可读：{meta_objective or '(空)'}")
    else:
        actual = _sha256(meta_objective_path)
        expected_hash = str((ledger_meta or {}).get("objective_sha256") or "")
        if expected_hash != actual:
            add(
                "ledger_objective_hash",
                "drift",
                "账本登记的目标文件哈希与当前文件不一致",
                expected=expected_hash,
                observed=actual,
            )
        else:
            add("ledger_objective_hash", "ok", "账本目标文件哈希一致", expected=expected_hash, observed=actual)

    handoff_objective_file = str(handoff.get("objective_file") or "")
    if ledger_meta is not None and handoff_objective_file and meta_objective:
        if _normalize(handoff_objective_file) != _normalize(meta_objective):
            add(
                "objective_file_binding",
                "drift",
                "handoff.objective_file 与账本 meta.objective_path 指向不同目标文件",
                expected=_normalize(meta_objective),
                observed=_normalize(handoff_objective_file),
            )
        else:
            add(
                "objective_file_binding",
                "ok",
                "handoff.objective_file 与账本绑定一致",
                expected=_normalize(meta_objective),
                observed=_normalize(handoff_objective_file),
            )

    handoff_objective_text = handoff.get("objective")
    objective_file_path = root / handoff_objective_file if handoff_objective_file else None
    if isinstance(handoff_objective_text, str) and objective_file_path is not None and objective_file_path.is_file():
        on_disk = objective_file_path.read_text(encoding="utf-8")
        if _normalize(handoff_objective_text) != _normalize(on_disk):
            add(
                "handoff_objective_text",
                "drift",
                "handoff.objective 内嵌文本与 objective_file 磁盘内容不一致",
                expected=f"{len(_normalize(on_disk))} 字符（磁盘）",
                observed=f"{len(_normalize(handoff_objective_text))} 字符（内嵌）",
            )
        else:
            add("handoff_objective_text", "ok", "handoff.objective 与 objective_file 内容一致")

    # 3) 当前会话目标文本 vs 冻结目标
    if current_objective is not None:
        current_path = Path(current_objective)
        if not current_path.is_file():
            add("current_objective_vs_frozen", "blocked", f"当前目标文本不可读：{current_path}")
        else:
            current_text = current_path.read_text(encoding="utf-8")
            candidates: dict[str, str] = {}
            for label, relative in (
                ("ledger_meta", meta_objective),
                ("handoff_objective_file", handoff_objective_file),
            ):
                if not relative:
                    continue
                candidate = root / relative
                if candidate.is_file():
                    candidates[label] = candidate.read_text(encoding="utf-8")
            if not candidates:
                add("current_objective_vs_frozen", "blocked", "没有任何可读的冻结目标文件")
            else:
                matches = [label for label, text in candidates.items() if _normalize(text) == _normalize(current_text)]
                diffs = {
                    label: _diff_lines(text, current_text)
                    for label, text in candidates.items()
                    if _normalize(text) != _normalize(current_text)
                }
                if matches:
                    add(
                        "current_objective_vs_frozen",
                        "ok",
                        f"当前目标文本与冻结目标一致：{', '.join(sorted(matches))}",
                        observed={"matched": sorted(matches)},
                    )
                else:
                    add(
                        "current_objective_vs_frozen",
                        "drift",
                        "当前目标文本与所有冻结目标文件都不一致",
                        expected={label: len(_normalize(text)) for label, text in candidates.items()},
                        observed={
                            "current_chars": len(_normalize(current_text)),
                            "diff_line_counts": {label: len(lines) for label, lines in diffs.items()},
                            "diff_preview": {label: lines[:6] for label, lines in diffs.items()},
                        },
                    )

    # 4) GitHub 同步状态
    if sync is not None:
        status_value = str(sync.get("status") or "")
        pending = list(sync.get("pending_files") or [])
        if status_value not in SYNC_STATES:
            add("github_sync_status", "drift", f"github_sync.status 非法：{status_value!r}")
        elif status_value != "synced":
            add(
                "github_sync_status",
                "drift",
                f"同步状态为 {status_value}，恢复后必须先处理同步再开始新功能",
                expected="synced",
                observed=status_value,
            )
        elif pending:
            add("github_sync_status", "drift", "同步状态为 synced 但仍有待同步文件", observed=pending)
        else:
            add("github_sync_status", "ok", "同步状态为 synced 且无待同步文件")

        recorded_head = str(sync.get("last_successful_commit_sha") or "")
        if state.get("available") and status_value == "synced" and recorded_head:
            head = str(state.get("head") or "")
            if head and head != recorded_head:
                add(
                    "github_sync_head",
                    "drift",
                    "github_sync 记录的最后成功提交与当前 HEAD 不一致",
                    expected=recorded_head,
                    observed=head,
                )
            else:
                add("github_sync_head", "ok", "github_sync 记录与当前 HEAD 一致", observed=head)

    # 5) 账本是否仍与交接证据绑定一致
    evidence = handoff.get("evidence_files")
    ledger_entry = None
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, dict) and _normalize(str(item.get("path") or "")) == LEDGER_RELATIVE:
                ledger_entry = item
                break
    if ledger_path.is_file():
        actual_ledger = _sha256(ledger_path)
        if ledger_entry is None:
            add("ledger_evidence_binding", "drift", "轮次账本未纳入 handoff.evidence_files")
        elif str(ledger_entry.get("sha256") or "") != actual_ledger:
            add(
                "ledger_evidence_binding",
                "drift",
                "轮次账本已偏离 handoff 登记的证据哈希（交接快照早于当前账本）",
                expected=str(ledger_entry.get("sha256") or ""),
                observed=actual_ledger,
            )
        else:
            add("ledger_evidence_binding", "ok", "轮次账本与 handoff 证据哈希一致")

    # 6) 交接快照新鲜度
    generated_at = _parse_time(handoff.get("generated_at"))
    head_time = _parse_time(state.get("head_committed_at")) if state.get("available") else None
    if generated_at is None:
        add("handoff_snapshot_freshness", "blocked", "handoff.generated_at 缺失或不可解析")
    else:
        age_hours = round((moment - generated_at).total_seconds() / 3600, 2)
        if head_time is not None and generated_at < head_time:
            add(
                "handoff_snapshot_freshness",
                "drift",
                "交接快照生成时间早于当前 HEAD 提交时间，快照未覆盖最新提交",
                expected=head_time.isoformat(),
                observed={"generated_at": generated_at.isoformat(), "age_hours": age_hours},
            )
        else:
            add(
                "handoff_snapshot_freshness",
                "ok",
                f"交接快照不早于 HEAD 提交（快照年龄 {age_hours} 小时）",
                observed={"generated_at": generated_at.isoformat(), "age_hours": age_hours},
            )

    # 7) 安全边界自洽性
    safety = handoff.get("safety_boundary") or {}
    mode = str(safety.get("mode") or "")
    authorized = safety.get("real_input_authorized")
    if mode.startswith("learning_first") and authorized is True:
        add(
            "safety_boundary",
            "drift",
            "learning-first 模式下 real_input_authorized 为 True，边界自相矛盾",
            expected=False,
            observed=authorized,
        )
    else:
        add(
            "safety_boundary",
            "ok",
            f"安全边界模式 {mode or '(未知)'}，真实输入授权={authorized}",
            observed={
                "mode": mode,
                "real_input_authorized": authorized,
                "keyboard_mouse_input_sent": safety.get("keyboard_mouse_input_sent"),
            },
        )

    # 8) 下一动作门禁（需要用户裁决，不属于漂移）
    policy, policy_error = _load_optional_json(root / LABEL_POLICY_RELATIVE)
    if policy_error is not None or not isinstance(policy, dict):
        add("label_policy_confirmation", "blocked", f"标签政策报告不可读：{policy_error or '顶层不是对象'}")
    else:
        policy_status = str(policy.get("policy_status") or "")
        if policy_status == "pending_user_confirmation":
            add(
                "label_policy_confirmation",
                "gate",
                "loading/login/story_complete 标签政策仍待用户确认，未确认前不得训练或部署",
                observed={
                    "policy_status": policy_status,
                    "user_confirmation_required": policy.get("user_confirmation_required"),
                    "labels": sorted((policy.get("labels") or {}).keys()),
                },
            )
        else:
            add("label_policy_confirmation", "ok", f"标签政策状态：{policy_status or '(未知)'}")

    return _report(root, moment, current_objective, state, findings)


def _report(
    root: Path,
    moment: datetime,
    current_objective: str | Path | None,
    state: dict[str, Any],
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    counts = {key: sum(1 for item in findings if item["status"] == key) for key in SEVERITY}
    status = "blocked" if counts["blocked"] else "drift" if counts["drift"] else "clean"
    return {
        "schema_version": 1,
        "mode": "astralpilot_resume_state_audit",
        "generated_at": moment.isoformat(),
        "root": str(root),
        "current_objective": str(current_objective) if current_objective is not None else None,
        "read_only": True,
        "git": state,
        "findings": findings,
        "summary": {"total": len(findings), **counts},
        "status": status,
        "exit_code": resume_exit_code({"summary": counts}),
    }


def resume_exit_code(report: dict[str, Any]) -> int:
    summary = report.get("summary") or {}
    if summary.get("blocked"):
        return 2
    return 1 if summary.get("drift") else 0


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="只读审计交接产物与当前工作区/目标文本的漂移")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--current-objective", default=None, help="当前会话使用的目标文本路径")
    parser.add_argument("--out", default=None, help="可选：把审计结果写入该路径")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = audit_resume_state(args.root, current_objective=args.current_objective)
    except Exception as exc:  # noqa: BLE001
        print(f"resume state audit crashed: {type(exc).__name__}: {exc}")
        return 2
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({
            "status": report["status"],
            "summary": report["summary"],
            "exit_code": report["exit_code"],
            "findings": [
                {"id": item["id"], "status": item["status"], "detail": item["detail"]}
                for item in report["findings"]
            ],
        }, ensure_ascii=False, indent=2))
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
