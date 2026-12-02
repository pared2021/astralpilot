"""按原始目标逐项审计当前证据；任一缺口或不确定项都判定未完成。"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.audit_real_coverage import REAL_SOURCE_KINDS, audit_manifest_coverage  # noqa: E402

_COMPLETION_LOCK_TOKEN: ContextVar[object | None] = ContextVar("astralpilot_completion_lock_token", default=None)

REQUIRED_CHECK_IDS = (
    "github_research",
    "peer_evolution_pitfalls",
    "runnable_round_delivery",
    "measured_error_closure",
    "six_section_reports",
    "path_elimination",
    "four_task_implementation",
    "four_task_mock_e2e",
    "visual_neural_network",
    "interactive_gui",
    "core_loop_mock",
    "real_independent_corpus",
    "human_confirmed_imports",
    "real_model_evaluation",
    "real_task_closure",
    "learning_first_safety",
    "full_regression",
    "github_sync",
)
PROCESS_CHECK_IDS = (
    "runnable_round_delivery",
    "measured_error_closure",
    "six_section_reports",
    "path_elimination",
)
TASKS = ("daily", "main_story", "chest", "farming")
SAFETY_FALSE_FIELDS = (
    "game_window_connected",
    "input_controller_created",
    "keyboard_mouse_input_sent",
    "model_trained",
    "coverage_counted",
    "dataset_imported",
    "corpus_created",
)
OBJECTIVE_FILE = ROOT / "data/reports/handoff/original_objective_v2.txt"
OBJECTIVE = OBJECTIVE_FILE.read_text(encoding="utf-8") if OBJECTIVE_FILE.is_file() else (
    "开发《崩坏：星穹铁道》自动化辅助工具，覆盖每日任务、主线推进、宝箱开启、锄大地；"
    "优先实现视觉识别自主判断神经网络与可交互 GUI，核心闭环为截图→图文识别→场景判断→键鼠模拟；"
    "先调研 3-5 个活跃同类项目并落地可复用代码，追踪固定窗口的版本演进与坑—修复链；"
    "每轮提供可运行代码、依赖、入口、测试、实测与错误闭环，并按授权执行 GitHub 仓库生命周期与同步。"
)
GITHUB_SYNC_SCHEMA_VERSION = 1
GITHUB_SYNC_STATUSES = {"synced", "pending", "failed", "not_configured"}
GITHUB_SYNC_REQUIRED_FIELDS = (
    "schema_version",
    "mode",
    "status",
    "repository_url",
    "owner",
    "repo",
    "visibility",
    "remote",
    "branch",
    "last_successful_commit_sha",
    "pending_files",
    "failure_reason",
    "recovery_requires_sync",
    "updated_at",
    "authorization",
    "preflight",
    "last_push",
    "failure_history",
    "consecutive_failure_count",
    "auto_sync_paused",
)
GITHUB_AUTHORIZATION_REQUIRED_FIELDS = (
    "user_confirmed",
    "confirmed_at",
    "account",
    "repository_name",
    "visibility",
    "description",
    "license",
    "default_branch",
    "non_code_upload_allowed",
    "confirmation_evidence",
)
GITHUB_PREFLIGHT_REQUIRED_FIELDS = (
    "checked_at",
    "gh_available",
    "gh_authenticated",
    "gh_account",
    "git_repository",
    "git_remote_present",
    "gitignore_exists",
    "license_exists",
    "log_path",
    "log_sha256",
)
GITHUB_PENDING_FILE_REQUIRED_FIELDS = (
    "path",
    "category",
    "bytes",
    "sha256",
    "privacy_reviewed",
    "contains_account_info",
    "upload_authorized",
    "license_cleared",
    "lfs_required",
    "lfs_tracked",
    "large_file_approval_evidence",
)
GITHUB_PENDING_CATEGORIES = {"code", "test", "report", "manifest", "model", "dataset", "screenshot", "video", "other"}
GITHUB_NON_CODE_CATEGORIES = {"report", "manifest", "model", "dataset", "screenshot", "video", "other"}
GITHUB_LARGE_FILE_BYTES = 10 * 1024 * 1024
GITHUB_SECRET_SCAN_CHUNK_BYTES = 1024 * 1024
GITHUB_SECRET_SCAN_OVERLAP_BYTES = 4096
GITHUB_FORBIDDEN_DIRECTORIES = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", ".cache", "dist", "build", ".idea", ".vscode",
}
GITHUB_FORBIDDEN_FILENAMES = {
    ".env", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "id_rsa", "id_dsa",
    "id_ecdsa", "id_ed25519", "credentials", "credentials.json", "secrets.json",
}
GITHUB_FORBIDDEN_SUFFIXES = {".tmp", ".temp", ".swp", ".swo", ".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx"}
GITHUB_FORBIDDEN_FILENAME_PATTERNS = (
    "*token*", "*password*", "*passwd*", "*secret*", "*credential*",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
)
GITHUB_NON_CODE_SUFFIXES = {
    ".pt", ".pth", ".ckpt", ".onnx", ".npz", ".npy", ".pkl", ".pickle", ".h5", ".hdf5", ".safetensors",
    ".csv", ".jsonl", ".parquet", ".arrow", ".feather",
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff",
    ".mp4", ".mkv", ".avi", ".mov", ".webm",
    ".md", ".log",
}
GITHUB_REPORT_PATH_DIRECTORIES = {"report", "reports"}
GITHUB_REPORT_FILENAME_PATTERNS = ("report*", "handoff*", "round_summary*", "objective_*")
GITHUB_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret|credential)\b\s*[:=]\s*[\"']?[A-Za-z0-9_./+\-=]{8,}"),
    re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:]+:[^\s/@]{4,}@"),
)
GITHUB_ALLOWED_DIRTY_FILES = {
    "github_sync.json", "handoff.json", "HANDOFF.md",
    "data/reports/objective_completion_audit/report.json",
    "data/reports/objective_completion_audit/run.json",
    "data/reports/objective_completion_audit/pytest.log",
    "data/reports/handoff/validation.json",
}
TRUSTED_PRODUCTION_SHA256 = {
    "uinet.pt": "66ad47ee486975e232ffef1ab4a6ececeebdb72627f0dd8645158959f95db15b",
    "uinet.onnx": "bfe4437854fb93302a8615367d421861a1bdce1415dca6024db4304c9cdf8901",
    "uinet_ood.npz": "3003bf73c6229553515046e15ffcc8f5a26d395eb716f5aa9585a34ed1b2836d",
}
PRODUCTION_APPROVAL_MANIFEST = (
    "data/reports/objective_rounds/objective_025_map_blind_baseline/production_approval_manifest.json"
)
TRUSTED_EMBEDDING_HEAD_SHA256 = "d9526760cb947d5906b06a78feb5df9a973852d41732c8d0e1d9937eaaeab601"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _evidence(root: Path, relative: str | Path) -> dict[str, Any]:
    path = Path(relative)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if not path.is_file():
        return {"path": str(path), "exists": False}
    return {
        "path": str(path),
        "exists": True,
        "bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }


def _check(
    check_id: str,
    requirement: str,
    status: str,
    evidence: list[dict[str, Any]],
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "requirement": requirement,
        "status": status,
        "blocking": status != "passed",
        "evidence": evidence,
        "details": details or {},
    }


def audit_research(root: Path) -> dict[str, Any]:
    source = root / "data/reports/iteration70_peer_gui/source_evidence.json"
    docs = root / "docs/RESEARCH.md"
    evidence = [_evidence(root, source), _evidence(root, docs)]
    if not source.is_file() or not docs.is_file():
        return _check("github_research", "调研 3-5 个活跃同类项目并落地具体代码", "failed", evidence)

    data = _read_json(source)
    docs_text = docs.read_text(encoding="utf-8")
    now = datetime.now(timezone.utc)
    valid: list[str] = []
    rejected: list[dict[str, Any]] = []
    if isinstance(data, dict):
        for name, item in data.items():
            if not isinstance(item, dict):
                rejected.append({"project": name, "reason": "not_object"})
                continue
            try:
                pushed = datetime.fromisoformat(str(item.get("pushed_at", "")).replace("Z", "+00:00"))
                recent = now - pushed <= timedelta(days=90)
            except ValueError:
                recent = False
            files = item.get("files")
            has_code = isinstance(files, dict) and any(
                isinstance(file_item, dict) and file_item.get("excerpts")
                for file_item in files.values()
            )
            head_sha = str(item.get("head_sha") or "")
            if (
                item.get("archived") is False
                and recent
                and re.fullmatch(r"[0-9a-f]{40}", head_sha)
                and has_code
            ):
                valid.append(name)
            else:
                rejected.append({
                    "project": name,
                    "reason": "archived_stale_missing_sha_or_code",
                    "archived": item.get("archived"),
                    "pushed_at": item.get("pushed_at"),
                })
    mentioned = sum(name.split("/")[-1] in docs_text for name in valid)
    passed = 3 <= len(valid) <= 5 and mentioned >= 3 and "本项目" in docs_text
    return _check(
        "github_research",
        "调研 3-5 个活跃同类项目并落地具体代码",
        "passed" if passed else "failed",
        evidence,
        {
            "valid_active_projects": len(valid),
            "projects": valid,
            "documented_projects": mentioned,
            "rejected": rejected,
            "recency_days": 90,
        },
    )


def audit_peer_evolution(root: Path) -> dict[str, Any]:
    from scripts import research_peer_evolution

    evidence_path = root / "data/reports/iteration203_peer_evolution/evidence.json"
    report_path = root / "data/reports/iteration203_peer_evolution/research_audit.json"
    evidence = [_evidence(root, evidence_path), _evidence(root, report_path)]
    if not evidence_path.is_file():
        return _check(
            "peer_evolution_pitfalls",
            "固定窗口追踪版本演进、issue/PR/CI、修复、回归测试与坑—修复链",
            "failed",
            evidence,
            {"reason": "版本演进原始证据缺失"},
        )
    try:
        report = research_peer_evolution.audit_research(root, write_report=False)
        frozen = _read_json(report_path)
        if (
            frozen.get("status") != report.get("status")
            or frozen.get("checklist_sha256") != report.get("checklist_sha256")
        ):
            return _check(
                "peer_evolution_pitfalls",
                "固定窗口追踪版本演进、issue/PR/CI、修复、回归测试与坑—修复链",
                "partial",
                evidence,
                {"reason": "frozen research audit does not match recomputed read-only audit"},
            )
    except Exception as exc:
        return _check(
            "peer_evolution_pitfalls",
            "固定窗口追踪版本演进、issue/PR/CI、修复、回归测试与坑—修复链",
            "partial",
            evidence,
            {"error": f"{type(exc).__name__}: {exc}"},
        )
    evidence = [
        _evidence(root, evidence_path),
        _evidence(root, report_path),
        *[
            _evidence(root, Path(str(item["path"])))
            for item in report.get("findings_evidence", [])
            if isinstance(item, dict) and item.get("path")
        ],
    ]
    if report.get("exclusions_sha256"):
        evidence.append(_evidence(root, Path(str(report["exclusions_path"]))))
    failed_checks = [
        {"id": item.get("id"), "errors": item.get("errors", [])}
        for item in report.get("checks", [])
        if isinstance(item, dict) and item.get("status") != "passed"
    ]
    return _check(
        "peer_evolution_pitfalls",
        "固定窗口追踪版本演进、issue/PR/CI、修复、回归测试与坑—修复链",
        "passed" if report.get("passed") is True else "partial",
        evidence,
        {
            "research_status": report.get("status"),
            "summary": report.get("summary", {}),
            "failed_checks": failed_checks,
        },
    )


def audit_process_requirements(root: Path) -> list[dict[str, Any]]:
    from scripts import audit_objective_rounds

    ledger_path = root / "data/reports/objective_rounds.jsonl"
    try:
        round_report = audit_objective_rounds.audit_objective_rounds(root, write_report=False)
    except Exception as exc:
        round_report = {
            "passed": False,
            "summary": {},
            "rounds": [],
            "path_elimination": [],
            "historical_iterations": {"count": 0},
            "errors": [f"{type(exc).__name__}: {exc}"],
        }
    rounds = round_report.get("rounds", [])
    evidence = [_evidence(root, ledger_path)]
    evidence.extend(
        _evidence(root, str(item.get("report_path")))
        for item in rounds
        if isinstance(item, dict) and item.get("report_path")
    )
    common = {
        "scope": round_report.get("scope"),
        "round_audit_status": round_report.get("status"),
        "round_audit_passed": round_report.get("passed") is True,
        "ledger_ok": round_report.get("ledger_ok") is True,
        "rounds_total": round_report.get("summary", {}).get("rounds_total", 0),
        "round_ids": [item.get("round_id") for item in rounds],
        "historical_iteration_summaries_excluded": round_report.get(
            "historical_iterations", {}
        ).get("count", 0),
        "gaps": round_report.get("gaps", []),
        "errors": round_report.get("errors", []),
    }

    def status_for(key: str) -> str:
        if round_report.get("status") == "failed":
            return "failed"
        values = [item.get(key) is True for item in rounds]
        if values and all(values):
            return "passed"
        return "partial" if any(values) or round_report.get("status") == "partial" else "failed"

    delivery_check = _check(
        "runnable_round_delivery",
        "每轮提供可运行代码、依赖、入口与测试",
        status_for("delivery_ok"),
        evidence,
        {
            **common,
            "rounds_with_delivery_contract": sum(item.get("delivery_ok") is True for item in rounds),
            "all_objective_rounds_proven": round_report.get("passed") is True and all(
                item.get("delivery_ok") is True for item in rounds
            ),
        },
    )
    closure_check = _check(
        "measured_error_closure",
        "每轮给出实测日志、评分与错误闭环",
        status_for("closure_ok"),
        evidence,
        {
            **common,
            "rounds_with_error_closure": sum(item.get("closure_ok") is True for item in rounds),
            "all_objective_rounds_proven": round_report.get("passed") is True and all(
                item.get("closure_ok") is True for item in rounds
            ),
        },
    )
    report_check = _check(
        "six_section_reports",
        "每轮输出固定六段式报告",
        status_for("sections_present"),
        evidence,
        {
            **common,
            "required_headings": list(audit_objective_rounds.HEADINGS),
            "rounds_with_six_sections": sum(item.get("sections_present") is True for item in rounds),
            "all_objective_rounds_proven": round_report.get("passed") is True and all(
                item.get("sections_present") is True for item in rounds
            ),
        },
    )
    elimination = round_report.get("path_elimination", [])
    elimination_check = _check(
        "path_elimination",
        "连续两轮失败或无提升时淘汰备选技术路径",
        "passed" if round_report.get("status") != "failed" and elimination and all(
            item.get("passed") is True for item in elimination
        ) else "failed",
        evidence,
        {
            **common,
            "records_required": sum(item.get("required") is True for item in elimination),
            "all_applicable_paths_proven": round_report.get("status") != "failed" and bool(elimination) and all(
                item.get("passed") is True for item in elimination
            ),
            "not_applicable": not any(item.get("required") is True for item in elimination),
        },
    )
    return [delivery_check, closure_check, report_check, elimination_check]


def audit_four_tasks(root: Path) -> dict[str, Any]:
    code_paths = [
        root / "astralpilot/tasks/daily.py",
        root / "astralpilot/tasks/mainstory.py",
        root / "astralpilot/tasks/chest.py",
        root / "astralpilot/tasks/farming.py",
    ]
    e2e_path = root / "data/reports/e2e_nn_all_nn_all_exact_ocr_1795637741.json"
    evidence = [_evidence(root, path) for path in code_paths] + [_evidence(root, e2e_path)]
    results: dict[str, dict[str, Any]] = {}
    if e2e_path.is_file():
        data = _read_json(e2e_path)
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            results = {
                str(item.get("task")): item
                for item in data["results"]
                if isinstance(item, dict) and item.get("task") in TASKS
            }
    passed = all(path.is_file() for path in code_paths) and all(
        results.get(task, {}).get("status") == "success"
        and results.get(task, {}).get("mode") == "mock"
        for task in TASKS
    )
    return _check(
        "four_task_implementation",
        "实现每日、主线、宝箱、锄大地四类任务",
        "passed" if passed else "failed",
        evidence,
        {
            "tasks": {
                task: {
                    "code_exists": (root / f"astralpilot/tasks/{ 'mainstory' if task == 'main_story' else task }.py").is_file(),
                    "mock_status": results.get(task, {}).get("status"),
                    "mode": results.get(task, {}).get("mode"),
                }
                for task in TASKS
            },
        },
    )


def audit_four_task_mock_e2e(root: Path) -> dict[str, Any]:
    path = root / "data/reports/e2e_nn_all_nn_all_exact_ocr_1795637741.json"
    results: dict[str, dict[str, Any]] = {}
    if path.is_file():
        data = _read_json(path)
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            results = {str(item.get("task")): item for item in data["results"] if isinstance(item, dict)}
    passed = all(
        results.get(task, {}).get("success") is True
        and results.get(task, {}).get("mode") == "mock"
        for task in TASKS
    )
    return _check(
        "four_task_mock_e2e",
        "四任务具备可运行的合成端到端验证",
        "passed" if passed else "failed",
        [_evidence(root, path)],
        {
            "results": {
                task: {
                    "success": results.get(task, {}).get("success"),
                    "status": results.get(task, {}).get("status"),
                    "steps": results.get(task, {}).get("steps"),
                    "mode": results.get(task, {}).get("mode"),
                }
                for task in TASKS
            },
            "real_game_closure": False,
        },
    )


def audit_model(root: Path) -> dict[str, Any]:
    paths = [
        root / "assets/models/uinet.pt",
        root / "assets/models/uinet.onnx",
        root / "assets/models/uinet_ood.npz",
        root / "assets/models/train_report.json",
    ]
    evidence = [_evidence(root, path) for path in paths]
    report = _read_json(paths[-1]) if paths[-1].is_file() else {}
    passed = all(path.is_file() and path.stat().st_size > 0 for path in paths) and (
        isinstance(report, dict)
        and int(report.get("num_labels", 0)) > 0
        and isinstance(report.get("ood"), dict)
        and report["ood"].get("threshold") is not None
    )
    return _check(
        "visual_neural_network",
        "实现视觉识别神经网络与 OOD 拒识",
        "passed" if passed else "failed",
        evidence,
        {
            "num_labels": report.get("num_labels") if isinstance(report, dict) else None,
            "dataset_total": report.get("dataset", {}).get("total") if isinstance(report, dict) else None,
            "ood_threshold": report.get("ood", {}).get("threshold") if isinstance(report, dict) else None,
            "metrics_scope": "synthetic_validation",
        },
    )


def audit_gui(root: Path) -> dict[str, Any]:
    app_path = root / "astralpilot/gui/app.py"
    report_path = root / "data/reports/iteration201_gui_import_evaluation/visible_gui_report.json"
    screenshot = root / "data/reports/iteration201_gui_import_evaluation/candidate_review_evaluation_gui.png"
    evidence = [_evidence(root, path) for path in (app_path, report_path, screenshot)]
    report = _read_json(report_path) if report_path.is_file() else {}
    passed = (
        app_path.is_file()
        and screenshot.is_file()
        and isinstance(report, dict)
        and report.get("manifest_unchanged") is True
        and all(report.get(field) is False for field in SAFETY_FALSE_FIELDS)
    )
    return _check(
        "interactive_gui",
        "提供可交互 GUI 与可见窗口证据",
        "passed" if passed else "failed",
        evidence,
        {
            "pages": 10,
            "visible_report_mode": report.get("mode") if isinstance(report, dict) else None,
            "real_task_loop_verified": False,
        },
    )


def audit_core_loop(root: Path) -> dict[str, Any]:
    paths = [
        root / "astralpilot/capture/window.py",
        root / "astralpilot/perception/fusion.py",
        root / "astralpilot/cognition/planner.py",
        root / "astralpilot/action/win32ctl.py",
    ]
    e2e_path = root / "data/reports/e2e_nn_all_nn_all_exact_ocr_1795637741.json"
    evidence = [_evidence(root, path) for path in paths] + [_evidence(root, e2e_path)]
    results: list[dict[str, Any]] = []
    if e2e_path.is_file():
        data = _read_json(e2e_path)
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            results = [item for item in data["results"] if isinstance(item, dict)]
    passed = all(path.is_file() for path in paths) and bool(results) and all(
        item.get("mode") == "mock"
        and item.get("use_nn") is True
        and int(item.get("planner", {}).get("decisions", 0)) > 0
        for item in results
        if item.get("task") in TASKS
    ) and sum(item.get("task") in TASKS for item in results) == len(TASKS)
    return _check(
        "core_loop_mock",
        "实现截图→识别→决策→输入模拟核心闭环",
        "passed" if passed else "failed",
        evidence,
        {
            "verified_mode": "mock",
            "tasks_with_nn_and_planner": sum(
                item.get("task") in TASKS
                and item.get("use_nn") is True
                and int(item.get("planner", {}).get("decisions", 0)) > 0
                for item in results
            ),
            "real_input_verified": False,
        },
    )


def _discover_real_manifests(root: Path) -> list[Path]:
    manifests: set[Path] = set()
    for relative in ("data/reports", "data/user_screenshot_imports", "data/real_frames"):
        base = root / relative
        if not base.is_dir():
            continue
        for path in base.rglob("manifest.json"):
            if "rejected_misclassified" in path.parts:
                continue
            try:
                data = _read_json(path)
            except (OSError, ValueError):
                manifests.add(path.resolve())
                continue
            if (
                isinstance(data, dict)
                and "frames" not in data
                and (
                    isinstance(data.get("artifacts"), list)
                    or isinstance(data.get("files"), list)
                )
            ):
                continue
            manifests.add(path.resolve())
    return sorted(manifests)


def _real_manifests_with_valid_records(root: Path) -> list[Path]:
    checklist = root / "assets/real_capture_checklist.example.json"
    try:
        checklist_data = _read_json(checklist)
    except (OSError, ValueError):
        return []
    screens = checklist_data.get("screens") if isinstance(checklist_data, dict) else checklist_data
    if not isinstance(screens, list):
        return []
    labels = {str(item.get("label")) for item in screens if isinstance(item, dict)}
    selected: list[Path] = []
    for manifest_path in _discover_real_manifests(root):
        try:
            manifest = _read_json(manifest_path)
        except (OSError, ValueError):
            continue
        frames = manifest.get("frames") if isinstance(manifest, dict) else None
        if isinstance(frames, list) and any(
            isinstance(frame, dict)
            and str(frame.get("source_kind")) in REAL_SOURCE_KINDS
            and str(frame.get("label")) in labels
            for frame in frames
        ):
            selected.append(manifest_path)
    return selected


def audit_real_corpus(root: Path) -> dict[str, Any]:
    manifests = _discover_real_manifests(root)
    checklist = root / "assets/real_capture_checklist.example.json"
    if not manifests or not checklist.is_file():
        return _check(
            "real_independent_corpus",
            "真实目标画面具备至少两个独立组",
            "failed",
            [_evidence(root, checklist)],
            {
                "manifests": len(manifests),
                "records_seen": 0,
                "valid_real_records": 0,
                "real_unique_frames": 0,
                "real_independent_groups": 0,
                "targets_independent_covered": 0,
                "targets_total": 0,
                "independent_missing_targets": [],
                "gate_passed": False,
            },
        )
    report = audit_manifest_coverage(
        [str(path) for path in manifests],
        checklist_path=str(checklist),
        min_per_target=2,
        min_independent_groups=2,
    )
    contributing_manifests = _real_manifests_with_valid_records(root)
    return _check(
        "real_independent_corpus",
        "真实目标画面具备至少两个独立组",
        "passed" if report["gate"]["passed"] else "failed",
        [_evidence(root, checklist), *[_evidence(root, path) for path in contributing_manifests]],
        {
            "manifests": len(manifests),
            "records_seen": report["records_seen"],
            "valid_real_records": report["valid_real_records"],
            "real_unique_frames": report["real_unique_frames"],
            "real_independent_groups": report["real_independent_groups"],
            "targets_independent_covered": report["targets_independent_covered"],
            "targets_total": report["targets_total"],
            "independent_missing_targets": report["independent_missing_targets"],
            "gate_passed": report["gate"]["passed"],
            "wall_ms": report["wall_ms"],
        },
    )


def _real_decision(decision: dict[str, Any]) -> bool:
    reviewer = str(decision.get("reviewer") or "").strip().lower()
    note = str(decision.get("review_note") or "").strip().lower()
    return bool(
        reviewer
        and reviewer != "test-reviewer"
        and "test-only" not in note
        and "not user human confirmation" not in note
    )


def _validate_user_screenshot_batch(report_path: Path) -> dict[str, Any]:
    report = _read_json(report_path)
    if not isinstance(report, dict) or report.get("mode") != "user_provided_screenshot_import":
        raise ValueError("用户截图导入报告模式无效")
    if report.get("fixture") is not False:
        raise ValueError("用户截图导入报告不是 fixture=false")
    label = str(report.get("label") or "")
    provenance = str(report.get("provenance") or "").strip()
    images_seen = int(report.get("images_seen", 0))
    imported = int(report.get("imported", 0))
    if not label or not provenance or images_seen < 1 or imported < 1:
        raise ValueError("用户截图导入报告缺少标签、来源声明或有效样本")
    if report.get("dataset", {}).get("dataset_check", {}).get("loadable") is not True:
        raise ValueError("用户截图导入数据集不可加载")
    if any(report.get(field) is not False for field in (
        "game_window_connected",
        "input_controller_created",
        "keyboard_mouse_input_sent",
        "model_trained",
        "coverage_counted",
    )):
        raise ValueError("用户截图导入报告包含副作用或缺少安全证据")

    preflight_binding = report.get("preflight_report")
    if not isinstance(preflight_binding, dict):
        raise ValueError("用户截图导入报告缺少批次预检绑定")
    preflight_path = Path(str(preflight_binding.get("path") or "")).expanduser().resolve()
    preflight_digest = str(preflight_binding.get("sha256") or "").lower()
    if (
        not re.fullmatch(r"[0-9a-f]{64}", preflight_digest)
        or not preflight_path.is_file()
        or _sha256(preflight_path) != preflight_digest
    ):
        raise ValueError("用户截图批次预检报告路径或哈希不一致")
    preflight = _read_json(preflight_path)
    if (
        not isinstance(preflight, dict)
        or preflight.get("mode") != "user_screenshot_batch_preflight"
        or preflight.get("ready_for_real_import") is not True
        or preflight.get("material_type") != "real"
    ):
        raise ValueError("用户截图批次预检报告不是 ready 的真实批次")
    batch_id = str(preflight_binding.get("batch_id") or "")
    session_id = str(preflight_binding.get("session_id") or "")
    if (
        not batch_id
        or batch_id != preflight.get("batch_id")
        or not session_id
        or session_id != preflight.get("session_id")
    ):
        raise ValueError("用户截图导入报告与预检报告 batch/session 不一致")
    preflight_frames = {
        Path(str(frame.get("path") or "")).expanduser().resolve(): frame
        for frame in preflight.get("frames", [])
        if isinstance(frame, dict)
    }

    jsonl_path = Path(str(report.get("jsonl_path") or "")).expanduser().resolve()
    dataset_path = Path(str(report.get("dataset_path") or "")).expanduser().resolve()
    records = [
        json.loads(line)
        for line in jsonl_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    captures = report.get("captures")
    if len(records) != images_seen or not isinstance(captures, list) or len(captures) != images_seen:
        raise ValueError("用户截图导入报告、JSONL 与 captures 数量不一致")

    manifest_paths: set[Path] = set()
    validated_frames: list[dict[str, Any]] = []
    for record, capture in zip(records, captures, strict=True):
        if not isinstance(record, dict) or not isinstance(capture, dict):
            raise ValueError("用户截图 JSONL 或 capture 记录不是对象")
        if record.get("screen_id") != label or record.get("labels") != [label]:
            raise ValueError("用户截图 JSONL 标签与导入报告不一致")
        meta = record.get("meta")
        if (
            not isinstance(meta, dict)
            or meta.get("fixture") is not False
            or meta.get("user_attested_real") is not True
            or meta.get("source_kind") != "offline_image"
            or meta.get("provenance_note") != provenance
        ):
            raise ValueError("用户截图 JSONL 缺少真实来源结构化证据")
        capture_path = Path(str(capture.get("path") or "")).expanduser().resolve()
        frame_path = Path(str(record.get("frame_path") or "")).expanduser().resolve()
        digest = str(capture.get("sha256") or "").lower()
        if (
            capture_path != frame_path
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or record.get("frame_sha256") != digest
            or _sha256(capture_path) != digest
        ):
            raise ValueError("用户截图语料帧路径或哈希不一致")
        source_path = Path(str(meta.get("source_path") or "")).expanduser().resolve()
        source_digest = str(meta.get("source_sha256") or "").lower()
        if (
            not re.fullmatch(r"[0-9a-f]{64}", source_digest)
            or _sha256(source_path) != source_digest
        ):
            raise ValueError("用户截图原始文件路径或哈希不一致")
        if (
            meta.get("preflight_report_path") != str(preflight_path)
            or meta.get("preflight_report_sha256") != preflight_digest
            or meta.get("batch_id") != batch_id
            or meta.get("session_id") != session_id
        ):
            raise ValueError("用户截图 JSONL 与批次预检绑定不一致")
        preflight_frame = preflight_frames.get(source_path)
        if (
            not isinstance(preflight_frame, dict)
            or preflight_frame.get("label") != label
            or preflight_frame.get("sha256") != source_digest
        ):
            raise ValueError("用户截图原始文件不在预检报告或标签/哈希不一致")
        manifest_path = Path(str(capture.get("manifest_path") or "")).expanduser().resolve()
        manifest_paths.add(manifest_path)
        validated_frames.append({
            "label": label,
            "path": str(capture_path),
            "sha256": digest,
            "source_kind": "offline_image",
            "source_path": str(source_path),
            "manifest": str(manifest_path),
            "width": capture.get("width"),
            "height": capture.get("height"),
            "fixture": False,
            "provenance": provenance,
            "report": str(report_path),
        })
    if len(manifest_paths) != 1:
        raise ValueError("用户截图批次包含多个语料 manifest")
    manifest_path = next(iter(manifest_paths))
    manifest = _read_json(manifest_path)
    frames = manifest.get("frames") if isinstance(manifest, dict) else None
    if not isinstance(frames, list):
        raise ValueError("用户截图语料 manifest 无效")
    for capture in captures:
        capture_path = Path(str(capture.get("path") or "")).expanduser().resolve()
        matches = [
            frame for frame in frames
            if isinstance(frame, dict)
            and Path(str(frame.get("path") or "")).expanduser().resolve() == capture_path
        ]
        if (
            len(matches) != 1
            or matches[0].get("sha256") != capture.get("sha256")
            or matches[0].get("label") != label
            or matches[0].get("source_kind") != "offline_image"
        ):
            raise ValueError("用户截图语料 manifest 绑定不一致")

    dataset_report_path = dataset_path / "import_report.json"
    labels_csv = dataset_path / "labels.csv"
    dataset_report = _read_json(dataset_report_path)
    if (
        not isinstance(dataset_report, dict)
        or dataset_report.get("labels_csv_sha256") != _sha256(labels_csv)
        or not any(
            isinstance(item, dict)
            and Path(str(item.get("path") or "")).expanduser().resolve() == jsonl_path
            and item.get("sha256") == _sha256(jsonl_path)
            for item in dataset_report.get("inputs", [])
        )
    ):
        raise ValueError("用户截图数据集报告或 JSONL 哈希不一致")
    return {
        "path": str(report_path),
        "label": label,
        "images": images_seen,
        "imported": imported,
        "preflight_report": preflight_binding,
        "frames": validated_frames,
    }


def audit_real_imports(root: Path) -> dict[str, Any]:
    import_root = root / "data/reviewed_candidate_imports"
    receipts = sorted((import_root / "imports").glob("*/receipt.json")) if import_root.is_dir() else []
    user_root = root / "data/user_screenshot_imports"
    user_reports = sorted(
        path for path in user_root.rglob("import_report.json")
        if path.parent.name != "dataset"
        and (
            path.parent.parent == user_root
            or path.parent.parent.parent == user_root
        )
    ) if user_root.is_dir() else []
    if not receipts and not user_reports:
        return _check(
            "human_confirmed_imports",
            "具有用户显式确认并成功导入的真实候选或截图",
            "failed",
            [_evidence(root, import_root), _evidence(root, user_root)],
            {
                "receipts_seen": 0,
                "user_batches_seen": 0,
                "real_candidate_receipts": 0,
                "real_user_screenshot_batches": 0,
                "real_receipts": 0,
                "errors": [],
                "excluded": [],
            },
        )

    real_candidates = 0
    real_user_batches = 0
    errors: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    if receipts:
        from scripts import import_reviewed_audited_candidate as importer
        from scripts import review_audited_candidate as reviewer

        for receipt_path in receipts:
            try:
                receipt = _read_json(receipt_path)
                if not isinstance(receipt, dict) or receipt.get("mode") != "reviewed_audited_candidate_import":
                    raise ValueError("导入回执模式无效")
                if receipt.get("fixture") is True:
                    excluded.append({"receipt": str(receipt_path), "reason": "fixture"})
                    continue
                jsonl_path = importer._absolute_path(str(receipt.get("jsonl") or ""))
                records = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
                if len(records) != 1 or not isinstance(records[0], dict):
                    raise ValueError("导入 JSONL 必须只有一条记录")
                meta = records[0].get("meta")
                if not isinstance(meta, dict) or meta.get("fixture") is not False:
                    raise ValueError("导入 JSONL 缺少 fixture=false")
                decisions_path = importer._absolute_path(str(meta.get("decisions_path") or ""))
                queue_sha256 = str(meta.get("queue_manifest_sha256") or "")
                decisions = reviewer._load_decisions(decisions_path, queue_sha256)
                digest = str(receipt.get("sha256") or "").lower()
                decision = next((item for item in decisions if item.get("sha256") == digest), None)
                if decision is None or not _real_decision(decision):
                    excluded.append({"receipt": str(receipt_path), "reason": "not_user_confirmed"})
                    continue
                queue_path = importer._absolute_path(str(decision.get("queue_manifest") or ""))
                queue_bytes = queue_path.read_bytes()
                actual_queue_sha256 = hashlib.sha256(queue_bytes).hexdigest()
                importer._validate_decision(decisions_path, digest, queue_bytes, actual_queue_sha256)
                capture = receipt.get("capture")
                if not isinstance(capture, dict):
                    raise ValueError("导入回执缺少 capture")
                corpus = importer._absolute_path(str(capture.get("manifest_path") or "")).parent
                validated = importer._load_receipt(
                    receipt_path,
                    decision,
                    corpus=corpus,
                    jsonl=jsonl_path,
                    dataset=importer._absolute_path(str(receipt.get("dataset_path") or "")),
                )
                if validated is None:
                    raise ValueError("导入回执未通过哈希复验")
                real_candidates += 1
            except Exception as exc:
                errors.append({"receipt": str(receipt_path), "error": f"{type(exc).__name__}: {exc}"})

    for report_path in user_reports:
        try:
            report = _read_json(report_path)
            if isinstance(report, dict) and report.get("fixture") is True:
                excluded.append({"report": str(report_path), "reason": "fixture"})
                continue
            _validate_user_screenshot_batch(report_path)
            real_user_batches += 1
        except Exception as exc:
            errors.append({"report": str(report_path), "error": f"{type(exc).__name__}: {exc}"})

    real = real_candidates + real_user_batches
    return _check(
        "human_confirmed_imports",
        "具有用户显式确认并成功导入的真实候选或截图",
        "passed" if real > 0 and not errors else "failed",
        [_evidence(root, receipt) for receipt in receipts]
        + [_evidence(root, report) for report in user_reports],
        {
            "receipts_seen": len(receipts),
            "user_batches_seen": len(user_reports),
            "real_candidate_receipts": real_candidates,
            "real_user_screenshot_batches": real_user_batches,
            "real_receipts": real,
            "errors": errors,
            "excluded": excluded,
        },
    )


def _finite_number(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number)


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_reparse_point(path: Path) -> bool:
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
    except OSError:
        return False
    return path.is_symlink() or bool(
        attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _safe_production_artifact(root: Path, name: str) -> Path | None:
    if name not in {"uinet.pt", "uinet.onnx", "uinet_ood.npz"}:
        return None
    try:
        root_resolved = root.resolve()
        assets = root / "assets"
        model_root = assets / "models"
        if _is_reparse_point(assets) or _is_reparse_point(model_root):
            return None
        model_root_resolved = model_root.resolve(strict=True)
        if not model_root_resolved.is_relative_to(root_resolved):
            return None
        candidate = model_root / name
        if _is_reparse_point(candidate):
            return None
        resolved = candidate.resolve(strict=True)
        if (
            resolved.parent != model_root_resolved
            or not resolved.is_relative_to(root_resolved)
            or not resolved.is_file()
            or resolved.stat().st_size == 0
            or resolved.stat().st_nlink != 1
        ):
            return None
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


@contextmanager
def _locked_files(paths: list[Path]) -> Iterator[None]:
    unique_paths = list(dict.fromkeys(path.resolve() for path in paths))
    if not unique_paths:
        yield
        return
    handles: list[int] = []
    try:
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            create_file = kernel32.CreateFileW
            create_file.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ]
            create_file.restype = ctypes.c_void_p
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [ctypes.c_void_p]
            close_handle.restype = ctypes.c_bool
            invalid_handle = ctypes.c_void_p(-1).value
            for path in unique_paths:
                handle = create_file(
                    str(path),
                    0x80000000,
                    1,
                    None,
                    3,
                    0x80,
                    None,
                )
                if handle == invalid_handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                handles.append(handle)
        else:
            import fcntl

            for path in unique_paths:
                descriptor = os.open(path, os.O_RDONLY)
                handles.append(descriptor)
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        if os.name == "nt" and handles:
            for handle in handles:
                close_handle(handle)
        else:
            for handle in handles:
                os.close(handle)


def _snapshot_production_artifact(root: Path, name: str, path: Path) -> tuple[bytes, str] | None:
    try:
        if _safe_production_artifact(root, name) != path:
            return None
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1
                or before.st_size == 0
                or getattr(before, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                return None
            data = handle.read()
            after = os.fstat(handle.fileno())
        metadata = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns")
        if any(getattr(before, field) != getattr(after, field) for field in metadata):
            return None
        if getattr(before, "st_file_attributes", 0) != getattr(after, "st_file_attributes", 0):
            return None
        digest = hashlib.sha256(data).hexdigest()
        if root.resolve() == ROOT.resolve() and digest != TRUSTED_PRODUCTION_SHA256.get(name):
            return None
        current = _safe_production_artifact(root, name)
        if current != path:
            return None
        current_stat = os.stat(path, follow_symlinks=False)
        if any(getattr(current_stat, field) != getattr(after, field) for field in metadata):
            return None
        return data, digest
    except (OSError, RuntimeError, ValueError):
        return None


def _production_approval_manifest_matches(root: Path) -> bool:
    if root.resolve() != ROOT.resolve():
        return True
    try:
        manifest_path = root / PRODUCTION_APPROVAL_MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        if manifest.get("schema_version") != 1 or manifest.get("round_id") != "objective_025_map_blind_baseline":
            return False
        split_value = manifest.get("split_manifest")
        if not isinstance(split_value, dict):
            return False
        split_path = (root / str(split_value.get("path") or "")).resolve()
        if split_path != (
            root / "data/reports/objective_rounds/objective_025_map_blind_baseline/split_manifest.json"
        ).resolve():
            return False
        if _sha256(split_path) != split_value.get("sha256"):
            return False
        artifacts = manifest.get("artifacts")
        if not isinstance(artifacts, dict) or set(artifacts) != set(TRUSTED_PRODUCTION_SHA256):
            return False
        for name, expected_hash in TRUSTED_PRODUCTION_SHA256.items():
            item = artifacts[name]
            if not isinstance(item, dict):
                return False
            if item.get("path") != f"assets/models/{name}" or item.get("sha256") != expected_hash:
                return False
        return True
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _trusted_production_hashes_match(root: Path, names: tuple[str, ...]) -> bool:
    if not _production_approval_manifest_matches(root):
        return False
    if root.resolve() != ROOT.resolve():
        return True
    for name in names:
        path = _safe_production_artifact(root, name)
        if path is None:
            return False
        snapshot = _snapshot_production_artifact(root, name, path)
        if snapshot is None or snapshot[1] != TRUSTED_PRODUCTION_SHA256.get(name):
            return False
    return True


def _load_production_predictor(root: Path, backend: str) -> tuple[Any, dict[str, Any]] | None:
    if backend not in {"onnx", "torch"}:
        return None
    if not _production_approval_manifest_matches(root):
        return None
    names = ("uinet.pt", "uinet_ood.npz") if backend == "torch" else (
        "uinet.pt", "uinet.onnx", "uinet_ood.npz"
    )
    paths = {name: _safe_production_artifact(root, name) for name in names}
    if any(path is None for path in paths.values()):
        return None
    try:
        from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

        snapshots: dict[str, tuple[bytes, str]] = {}
        for name in names:
            snapshot = _snapshot_production_artifact(root, name, paths[name])
            if snapshot is None:
                return None
            snapshots[name] = snapshot
        artifact_name = "uinet.onnx" if backend == "onnx" else "uinet.pt"
        cfg = InferConfig(
            model_path=str(paths["uinet.pt"]),
            onnx_path=str(paths.get("uinet.onnx") or root / "assets/models/uinet.onnx"),
            ood_path=str(paths["uinet_ood.npz"]),
            model_bytes=snapshots["uinet.pt"][0],
            onnx_bytes=snapshots["uinet.onnx"][0] if backend == "onnx" else None,
            ood_bytes=snapshots["uinet_ood.npz"][0],
            artifact_name=paths[artifact_name].name,
            device="cpu",
            backend=backend,
            prefer_onnx=False,
        )
        predictor = UiNetPredictor(cfg)
        info = predictor.info()
        if (
            info.get("ready") is not True
            or info.get("ood") is not True
            or info.get("checkpoint_aligned") is not True
            or not _positive_int(info.get("embedding_dim"))
            or info.get("backend") != backend
            or (
                root.resolve() == ROOT.resolve()
                and info.get("embedding_head_sha256") != TRUSTED_EMBEDDING_HEAD_SHA256
            )
        ):
            return None
        if (
            info.get("artifact_sha256") != snapshots[artifact_name][1]
            or info.get("ood_sha256") != snapshots["uinet_ood.npz"][1]
            or info.get("labels_artifact_sha256") != snapshots["uinet.pt"][1]
        ):
            return None
        for name in names:
            current = _safe_production_artifact(root, name)
            if current is None:
                return None
            current_snapshot = _snapshot_production_artifact(root, name, current)
            if current_snapshot is None or current_snapshot[1] != snapshots[name][1]:
                return None
        identity_info = dict(info)
        identity_info["artifact"] = str(paths[artifact_name])
        identity_info["ood_artifact"] = str(paths["uinet_ood.npz"])
        identity_info["labels_artifact"] = str(paths["uinet.pt"])
        if not _production_approval_manifest_matches(root):
            return None
        return predictor, identity_info
    except Exception:
        return None


def _production_artifacts_unchanged(root: Path, actual_info: dict[str, Any]) -> bool:
    bindings = [
        (actual_info.get("artifact"), actual_info.get("artifact_sha256")),
        (actual_info.get("ood_artifact"), actual_info.get("ood_sha256")),
        (actual_info.get("labels_artifact"), actual_info.get("labels_artifact_sha256")),
    ]
    for raw_path, expected_hash in bindings:
        if not isinstance(raw_path, str) or not re.fullmatch(r"[0-9a-f]{64}", str(expected_hash)):
            return False
        try:
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                return False
            safe_path = _safe_production_artifact(root, path.name)
            if safe_path is None or path.resolve() != safe_path:
                return False
            snapshot = _snapshot_production_artifact(root, path.name, safe_path)
            if snapshot is None or snapshot[1] != expected_hash:
                return False
        except (OSError, RuntimeError, ValueError):
            return False
    return True


def _production_model_identity(frame: Any, actual_info: dict[str, Any]) -> tuple[str, ...] | None:
    if not isinstance(frame, dict):
        return None
    model = frame.get("model")
    if not isinstance(model, dict) or model.get("ready") is not True or model.get("fixture") is True:
        return None
    labels = model.get("labels")
    if not isinstance(labels, list) or not labels or any(not isinstance(label, str) or not label for label in labels):
        return None
    backend = str(model.get("backend") or "").lower()
    if backend != actual_info.get("backend") or model.get("num_labels") != len(labels):
        return None
    engine = frame.get("engine")
    if not isinstance(engine, dict) or engine.get("nn_ready") is not True:
        return None
    sources = frame.get("sources")
    if not isinstance(sources, dict) or any(str(key).lower() in {"fixture", "mock"} for key in sources):
        return None
    nn = frame.get("nn")
    if not isinstance(nn, dict) or not isinstance(nn.get("labels"), dict) or not nn["labels"]:
        return None
    identity_fields = (
        "backend",
        "num_labels",
        "labels",
        "model_version",
        "artifact",
        "artifact_sha256",
        "labels_source",
        "labels_artifact",
        "labels_artifact_sha256",
        "checkpoint_aligned",
        "embedding_dim",
        "embedding_head_sha256",
        "source_checkpoint_sha256",
        "ood",
        "ood_artifact",
        "ood_sha256",
    )
    if any(model.get(field) != actual_info.get(field) for field in identity_fields):
        return None
    if actual_info.get("checkpoint_aligned") is not True or not _positive_int(
        actual_info.get("embedding_dim")
    ):
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", str(actual_info.get("embedding_head_sha256") or "")):
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", str(actual_info.get("source_checkpoint_sha256") or "")):
        return None
    if not actual_info.get("labels_artifact") or not actual_info.get("labels_artifact_sha256"):
        return None
    labels_source = actual_info.get("labels_source")
    if labels_source == "onnx_metadata":
        if actual_info.get("labels_artifact") == actual_info.get("artifact"):
            return None
    elif labels_source == "torch_checkpoint":
        if backend == "torch" and actual_info.get("labels_artifact") != actual_info.get("artifact"):
            return None
    else:
        return None
    if nn.get("model_version") != actual_info.get("model_version"):
        return None
    return tuple(str(actual_info.get(field)) for field in identity_fields)


def _nn_prediction_matches(predictor: Any, frame: Any) -> bool:
    try:
        import cv2
        import numpy as np

        image_path = Path(str(frame.get("path") or "")).expanduser()
        image_bytes = image_path.read_bytes()
        if hashlib.sha256(image_bytes).hexdigest() != frame.get("sha256"):
            return False
        image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return False
        predicted = predictor.predict(image)
        reported = frame.get("nn")
        if not isinstance(reported, dict) or predicted.model_version != reported.get("model_version"):
            return False
        if bool(predicted.known) != reported.get("known"):
            return False
        reported_ood = _finite_number(reported.get("ood_score"))
        if reported_ood is False or abs(float(predicted.ood_score) - float(reported["ood_score"])) > 1e-3:
            return False
        reported_labels = reported.get("labels")
        if not isinstance(reported_labels, dict) or set(predicted.labels) != set(reported_labels):
            return False
        return all(
            _finite_number(reported_labels[label]) is not False
            and abs(float(predicted.labels[label]) - float(reported_labels[label])) <= 2e-4
            for label in predicted.labels
        )
    except Exception:
        return False


def _valid_real_model_evaluation_report(root: Path, report: Any) -> bool:
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        return False
    if report.get("mode") != "user_screenshot_import_evaluation":
        return False
    if report.get("status") != "real_imports_evaluated":
        return False
    if report.get("evaluation_passed") is not True or report.get("real_evaluation_passed") is not True:
        return False
    if report.get("nn_evaluation_passed") is not True:
        return False
    if any(report.get(field) is not False for field in SAFETY_FALSE_FIELDS):
        return False
    if _safe_production_artifact(root, "uinet.pt") is None:
        return False
    real_samples = report.get("real_samples")
    if not _positive_int(real_samples) or report.get("samples_loaded") != real_samples:
        return False
    if report.get("error_count") != 0 or isinstance(report.get("error_count"), bool):
        return False
    if not isinstance(report.get("errors"), list) or report["errors"]:
        return False
    if not isinstance(report.get("conflicts"), list) or report["conflicts"]:
        return False
    threshold = report.get("min_known_rate")
    if not _finite_number(threshold) or not 0.0 <= float(threshold) <= 1.0:
        return False
    frames = report.get("frames")
    if not isinstance(frames, list) or len(frames) != real_samples:
        return False
    first_model = frames[0].get("model") if isinstance(frames[0], dict) else None
    backend = str(first_model.get("backend") or "").lower() if isinstance(first_model, dict) else ""
    loaded = _load_production_predictor(root, backend)
    if loaded is None:
        return False
    predictor, actual_info = loaded
    if not _production_artifacts_unchanged(root, actual_info):
        return False
    identities: list[tuple[str, ...]] = []
    for frame in frames:
        identity = _production_model_identity(frame, actual_info)
        if identity is None or frame.get("error") or frame.get("fixture") is not False:
            return False
        if not _nn_prediction_matches(predictor, frame):
            return False
        identities.append(identity)
    if len(set(identities)) != 1:
        return False

    import_root = Path(str(report.get("import_root") or "")).expanduser().resolve()
    canonical_import_root = (root / "data/user_screenshot_imports").resolve()
    if import_root != canonical_import_root or not import_root.is_dir():
        return False
    actual_reports = sorted(
        path for path in import_root.rglob("import_report.json")
        if path.parent.name != "dataset"
        and (
            path.parent.parent == import_root
            or path.parent.parent.parent == import_root
        )
    )
    report_snapshot = {path: _sha256(path) for path in actual_reports}
    batches = report.get("batches")
    if not isinstance(batches, list) or not batches:
        return False
    if not _positive_int(report.get("batches_seen")) or report["batches_seen"] != len(actual_reports):
        return False
    excluded = report.get("excluded")
    if not isinstance(excluded, list):
        return False
    fixture_reports: set[Path] = set()
    for item in excluded:
        if not isinstance(item, dict) or item.get("reason") != "fixture":
            continue
        fixture_path = Path(str(item.get("report") or "")).expanduser().resolve()
        if not fixture_path.is_absolute() or fixture_path not in actual_reports:
            return False
        try:
            fixture_report = _read_json(fixture_path)
        except Exception:
            return False
        if not isinstance(fixture_report, dict) or fixture_report.get("fixture") is not True:
            return False
        fixture_reports.add(fixture_path)
    listed_reports: set[Path] = set()
    expected_by_digest: dict[str, tuple[tuple[str, str, str, str], str]] = {}
    for row in batches:
        if not isinstance(row, dict):
            return False
        raw_report = str(row.get("report") or "")
        report_path = Path(raw_report).expanduser().resolve()
        if not report_path.is_absolute() or not report_path.is_relative_to(import_root):
            return False
        if report_path in listed_reports:
            return False
        listed_reports.add(report_path)
        digest = str(row.get("report_sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or not report_path.is_file():
            return False
        if _sha256(report_path) != digest:
            return False
        try:
            validated = _validate_user_screenshot_batch(report_path)
        except Exception:
            return False
        if (
            row.get("label") != validated["label"]
            or row.get("images") != validated["images"]
            or row.get("imported") != validated["imported"]
        ):
            return False
        for frame in validated["frames"]:
            frame_digest = str(frame["sha256"])
            label = str(frame["label"])
            binding = (
                str(Path(frame["path"]).resolve()),
                frame_digest,
                label,
                str(report_path),
            )
            previous = expected_by_digest.get(frame_digest)
            if previous is not None and previous[1] != label:
                return False
            expected_by_digest.setdefault(frame_digest, (binding, label))
    if (
        listed_reports & fixture_reports
        or listed_reports | fixture_reports != set(actual_reports)
        or len(expected_by_digest) != real_samples
    ):
        return False

    frame_bindings: list[tuple[str, str, str, str]] = []
    for frame in frames:
        binding = (
            str(Path(str(frame.get("path") or "")).expanduser().resolve()),
            str(frame.get("sha256") or ""),
            str(frame.get("label") or ""),
            str(Path(str(frame.get("report") or "")).expanduser().resolve()),
        )
        if binding not in {item[0] for item in expected_by_digest.values()}:
            return False
        frame_bindings.append(binding)
    expected_bindings = {item[0] for item in expected_by_digest.values()}
    if len(set(frame_bindings)) != real_samples or set(frame_bindings) != expected_bindings:
        return False

    screen_matches = 0
    known_matches = 0
    for frame in frames:
        screen_match = str(frame.get("screen_id") or "unknown") == str(frame.get("label") or "")
        screen_matches += int(screen_match)
        known_matches += int(screen_match and frame.get("known") is True)
    summary = report.get("summary")
    if not isinstance(summary, dict):
        return False
    if summary.get("samples") != real_samples or summary.get("screen_match") != screen_matches:
        return False
    if summary.get("known_match") != known_matches:
        return False
    expected_rate = round(known_matches / real_samples, 6)
    reported_rate = summary.get("known_match_rate")
    if not _finite_number(reported_rate) or abs(float(reported_rate) - expected_rate) > 1e-6:
        return False

    from scripts.evaluate_real_samples import summarize_nn

    expected_nn = summarize_nn(frames)
    if report.get("nn_summary") != expected_nn:
        return False
    if (
        expected_nn["metrics_available"] is not True
        or expected_nn["invalid_prediction_samples"] != 0
        or not _positive_int(expected_nn["supported_samples"])
    ):
        return False
    nn_rate = expected_nn["supported_known_match_rate"]
    if not _finite_number(nn_rate) or float(nn_rate) < float(threshold):
        return False
    if not _production_artifacts_unchanged(root, actual_info):
        return False
    actual_reports_final = sorted(
        path for path in import_root.rglob("import_report.json")
        if path.parent.name != "dataset"
        and (
            path.parent.parent == import_root
            or path.parent.parent.parent == import_root
        )
    )
    if set(actual_reports_final) != set(report_snapshot) or any(
        _sha256(path) != report_snapshot[path] for path in actual_reports_final
    ):
        return False
    return expected_rate >= float(threshold)


def _file_bytes_unchanged(path: Path, expected: bytes) -> bool:
    try:
        return path.read_bytes() == expected
    except OSError:
        return False


def _evaluation_report_paths(root: Path, *, exclude: set[Path] | None = None) -> list[Path]:
    excluded = {path.resolve() for path in (exclude or set())}
    reports = root / "data/reports"
    if not reports.is_dir():
        return []
    return sorted(
        path.resolve()
        for path in reports.rglob("*evaluation*.json")
        if path.is_file() and path.resolve() not in excluded
    )


def _audit_real_model_evaluation_unlocked(
    root: Path,
    corpus: dict[str, Any],
    imports: dict[str, Any],
    candidates: list[Path],
) -> dict[str, Any]:
    passing: list[dict[str, Any]] = []
    pilots: list[dict[str, Any]] = []
    deployed_model_exists = _safe_production_artifact(root, "uinet.pt") is not None
    for path in candidates:
        try:
            report_bytes = path.read_bytes()
            report = json.loads(report_bytes.decode("utf-8"))
            report_sha256 = hashlib.sha256(report_bytes).hexdigest()
        except Exception:
            continue
        if (
            deployed_model_exists
            and _valid_real_model_evaluation_report(root, report)
            and _file_bytes_unchanged(path, report_bytes)
        ):
            passing.append({
                "path": str(path),
                "real_samples": report["real_samples"],
                "report_sha256": report_sha256,
            })
        nn_summary = report.get("nn_summary") if isinstance(report, dict) else None
        nn_samples = nn_summary.get("samples") if isinstance(nn_summary, dict) else None
        frames = report.get("frames") if isinstance(report, dict) else None
        if (
            isinstance(report, dict)
            and report.get("schema_version") == 1
            and report.get("mode") == "offline_real_sample_evaluation"
            and _positive_int(nn_samples)
            and isinstance(frames, list)
            and len(frames) == nn_samples
            and all(isinstance(frame, dict) and not frame.get("error") for frame in frames)
            and report.get("error_count") == 0
            and not isinstance(report.get("error_count"), bool)
            and all(report.get(field) is False for field in SAFETY_FALSE_FIELDS)
        ):
            from scripts.evaluate_real_samples import summarize_nn

            expected_nn = summarize_nn(frames)
            if nn_summary != expected_nn or not _file_bytes_unchanged(path, report_bytes):
                continue
            calibration = expected_nn["calibration"]
            ood = expected_nn["ood"]
            pilots.append({
                "path": str(path),
                "report_sha256": report_sha256,
                "samples": expected_nn["samples"],
                "model_labels_source": expected_nn["model_labels_source"],
                "metrics_available": expected_nn["metrics_available"],
                "invalid_prediction_samples": expected_nn["invalid_prediction_samples"],
                "supported_samples": expected_nn["supported_samples"],
                "unsupported_samples": expected_nn["unsupported_samples"],
                "supported_top1_accuracy": expected_nn["supported_top1_accuracy"],
                "supported_known_match_rate": expected_nn["supported_known_match_rate"],
                "top_label_brier": calibration.get("top_label_brier"),
                "ece": calibration.get("ece"),
                "open_set_rejection_rate": ood.get("open_set_rejection_rate"),
                "threshold_gate_passed": report.get("gate_passed"),
                "nn_summary_recomputed": True,
                "independent_evaluation": False,
            })
    passed = (
        deployed_model_exists
        and corpus["status"] == "passed"
        and imports["status"] == "passed"
        and bool(passing)
    )
    evidence = [_evidence(root, item["path"]) for item in passing + pilots]
    return _check(
        "real_model_evaluation",
        "生产模型在真实独立样本上完成阈值评测",
        "passed" if passed else "failed",
        evidence or [_evidence(root, "assets/models/train_report.json")],
        {
            "passing_real_evaluations": passing,
            "real_nn_pilot_evaluations": pilots,
            "deployed_model_exists": deployed_model_exists,
            "real_corpus_gate_passed": corpus["status"] == "passed",
            "real_import_gate_passed": imports["status"] == "passed",
        },
    )


class _EvidenceIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True)
class _CompletionLockToken:
    root: Path
    model_paths: tuple[Path, ...]
    model_hashes: tuple[str, ...]
    candidates: tuple[Path, ...]
    candidate_hashes: tuple[str, ...]


def _validate_evidence_path(root: Path, path: Path) -> Path:
    raw = path.expanduser()
    if not raw.is_absolute():
        raw = root / raw
    try:
        info = raw.lstat()
    except OSError as exc:
        raise _EvidenceIntegrityError(f"接受证据缺失或不可读取：{raw}: {exc}") from exc
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or attributes & 0x400:
        raise _EvidenceIntegrityError(f"接受证据不得为符号链接或重解析点：{raw}")
    try:
        resolved = raw.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _EvidenceIntegrityError(f"接受证据路径解析失败：{raw}: {exc}") from exc
    if not resolved.is_relative_to(root.resolve()):
        raise _EvidenceIntegrityError(f"接受证据越出项目根：{raw}")
    try:
        relative = raw.absolute().relative_to(root.resolve())
    except ValueError as exc:
        raise _EvidenceIntegrityError(f"接受证据路径不在项目根内：{raw}") from exc
    current = root.resolve()
    for part in relative.parts:
        current = current / part
        try:
            parent_info = current.lstat()
        except OSError as exc:
            raise _EvidenceIntegrityError(f"接受证据父级不可读取：{current}: {exc}") from exc
        parent_attributes = getattr(parent_info, "st_file_attributes", 0)
        if stat.S_ISLNK(parent_info.st_mode) or parent_attributes & 0x400:
            raise _EvidenceIntegrityError(f"接受证据父级包含符号链接或重解析点：{current}")
    if stat.S_ISREG(info.st_mode):
        if info.st_nlink != 1:
            raise _EvidenceIntegrityError(f"接受证据不得为硬链接：{raw}")
        if info.st_size == 0:
            raise _EvidenceIntegrityError(f"接受证据不得为空文件：{raw}")
    elif not stat.S_ISDIR(info.st_mode):
        raise _EvidenceIntegrityError(f"接受证据不是普通文件或目录：{raw}")
    return resolved


def _expand_evidence_path(root: Path, path: Path) -> list[Path]:
    resolved = _validate_evidence_path(root, path)
    if resolved.is_file():
        return [resolved]
    files: list[Path] = []
    for child in resolved.rglob("*"):
        child_resolved = _validate_evidence_path(root, child)
        if child_resolved.is_file():
            files.append(child_resolved)
    if not files:
        raise _EvidenceIntegrityError(f"接受证据目录不得为空：{resolved}")
    return sorted(set(files))


def _referenced_evidence_paths(root: Path, json_paths: list[Path]) -> tuple[list[Path], dict[Path, str]]:
    path_keys = {
        "path", "source_path", "frame_path", "capture_path", "report_path", "report",
        "manifest_path", "manifest", "receipt_path", "receipt", "labels_csv", "jsonl",
        "jsonl_path", "dataset_path", "filename", "preflight_report", "preflight_path",
        "queue_manifest", "decisions_path",
    }
    hash_keys = {
        "path", "frame_path", "capture_path", "report_path", "report", "manifest_path",
        "manifest", "receipt_path", "receipt", "labels_csv", "jsonl", "jsonl_path",
        "filename", "preflight_report", "preflight_path", "queue_manifest", "decisions_path",
    }
    digest_keys = {
        "path": ("sha256", "frame_sha256", "source_sha256"),
        "frame_path": ("sha256", "frame_sha256", "source_sha256"),
        "capture_path": ("sha256", "frame_sha256", "source_sha256"),
        "report_path": ("report_sha256",),
        "report": ("report_sha256",),
        "manifest_path": ("manifest_sha256",),
        "manifest": ("manifest_sha256",),
        "receipt_path": ("receipt_sha256", "sha256"),
        "receipt": ("receipt_sha256", "sha256"),
        "labels_csv": ("sha256", "labels_sha256"),
        "jsonl": ("jsonl_sha256", "sha256"),
        "jsonl_path": ("jsonl_sha256", "sha256"),
        "filename": ("sha256", "frame_sha256", "source_sha256"),
        "preflight_report": ("report_sha256", "sha256"),
        "preflight_path": ("sha256", "report_sha256"),
        "queue_manifest": ("queue_manifest_sha256", "manifest_sha256"),
        "decisions_path": ("decisions_sha256", "sha256"),
    }
    referenced_paths: set[Path] = set()
    expected: dict[Path, str] = {}
    pending_documents = list(json_paths)
    seen_documents: set[Path] = set()

    def resolve_value(source: Path, value: str) -> Path:
        raw = Path(value).expanduser()
        candidates = [raw] if raw.is_absolute() else [
            root / raw,
            source.parent / raw,
            source.parent / "images" / raw,
        ]
        for candidate in candidates:
            if candidate.exists() or candidate.is_symlink():
                return _validate_evidence_path(root, candidate)
        raise _EvidenceIntegrityError(f"接受证据引用缺失：{source}: {value}")

    def walk(source: Path, value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in path_keys and isinstance(item, str) and item:
                    resolved = resolve_value(source, item)
                    for expanded in _expand_evidence_path(root, resolved):
                        referenced_paths.add(expanded)
                        if expanded.suffix.lower() in {".json", ".jsonl"}:
                            pending_documents.append(expanded)
                    digest = next((
                        candidate for name in digest_keys.get(key, ())
                        if isinstance(candidate := value.get(name), str)
                        and re.fullmatch(r"[0-9a-f]{64}", candidate)
                    ), None) if key in hash_keys and resolved.is_file() else None
                    if digest is not None:
                        previous = expected.get(resolved)
                        if previous is not None and previous != digest:
                            raise _EvidenceIntegrityError(f"证据哈希冲突：{resolved}")
                        expected[resolved] = digest
                walk(source, item)
        elif isinstance(value, list):
            for item in value:
                walk(source, item)

    while pending_documents:
        source = _validate_evidence_path(root, pending_documents.pop(0))
        if source in seen_documents:
            continue
        seen_documents.add(source)
        try:
            if source.suffix.lower() == ".jsonl":
                for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
                    if not line.strip():
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise _EvidenceIntegrityError(
                            f"接受证据 JSONL 不可读取：{source}:{line_number}: {exc}"
                        ) from exc
                    walk(source, payload)
                continue
            payload = json.loads(source.read_text(encoding="utf-8"))
        except _EvidenceIntegrityError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise _EvidenceIntegrityError(f"接受证据 JSON 不可读取：{source}: {exc}") from exc
        walk(source, payload)
    return sorted(referenced_paths), expected


@contextmanager
def _completion_evidence_locks(
    root: Path,
    checks: list[dict[str, Any]],
    model_paths: list[Path],
    *,
    evaluation_reports: list[Path] | None = None,
    output_path: Path | None = None,
) -> Iterator[_CompletionLockToken]:
    output = output_path.resolve() if output_path is not None else None
    excluded = {output, output.with_name(output.name + ".tmp")} if output is not None else set()
    frozen_reports = list(evaluation_reports) if evaluation_reports is not None else _evaluation_report_paths(root, exclude=excluded)
    frozen_model_paths = sorted({
        _validate_evidence_path(root, path)
        for path in model_paths
        if path.resolve() not in excluded
    })
    base_paths: list[Path] = [*frozen_model_paths, *frozen_reports]
    reference_json: list[Path] = []
    for check in checks:
        for item in check.get("evidence", []):
            if not isinstance(item, dict) or not item.get("exists"):
                continue
            path = _validate_evidence_path(root, Path(str(item.get("path") or "")))
            base_paths.append(path)
            if check.get("id") in {"real_independent_corpus", "human_confirmed_imports"} and path.suffix.lower() == ".json":
                reference_json.append(path)
    reference_json.extend(frozen_reports)
    base_paths = list(dict.fromkeys(base_paths))
    reference_json = list(dict.fromkeys(reference_json))
    try:
        referenced, expected = _referenced_evidence_paths(root, reference_json)
        all_paths = sorted(set(base_paths) | set(referenced))
        locked = _locked_files(all_paths)
        locked.__enter__()
    except _EvidenceIntegrityError:
        raise
    except OSError as exc:
        raise _EvidenceIntegrityError(str(exc)) from exc
    try:
        try:
            current_reports = _evaluation_report_paths(root, exclude=excluded)
            if current_reports != frozen_reports:
                raise _EvidenceIntegrityError("评测候选集合在加锁前发生变化")
            referenced_after, expected_after = _referenced_evidence_paths(root, reference_json)
            if referenced_after != referenced or expected_after != expected:
                raise _EvidenceIntegrityError("接受证据图在加锁前发生变化")
            for path, digest in expected.items():
                if _sha256(path) != digest:
                    raise _EvidenceIntegrityError(f"接受证据哈希不一致：{path}")
        except _EvidenceIntegrityError:
            raise
        except OSError as exc:
            raise _EvidenceIntegrityError(str(exc)) from exc
        token = _CompletionLockToken(
            root=root.resolve(),
            model_paths=tuple(frozen_model_paths),
            model_hashes=tuple(_sha256(path) for path in frozen_model_paths),
            candidates=tuple(path.resolve() for path in frozen_reports),
            candidate_hashes=tuple(_sha256(path) for path in frozen_reports),
        )
        context_token = _COMPLETION_LOCK_TOKEN.set(token)
        try:
            yield token
        finally:
            _COMPLETION_LOCK_TOKEN.reset(context_token)
    finally:
        locked.__exit__(None, None, None)


def _verify_check_evidence(root: Path, checks: list[dict[str, Any]]) -> None:
    for check in checks:
        for item in check.get("evidence", []):
            if not isinstance(item, dict):
                continue
            expected = item.get("sha256")
            if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                continue
            try:
                path = _validate_evidence_path(root, Path(str(item.get("path") or "")))
                if not path.is_file() or _sha256(path) != expected:
                    raise _EvidenceIntegrityError(f"接受证据哈希不一致：{path}")
            except _EvidenceIntegrityError:
                raise
            except OSError as exc:
                raise _EvidenceIntegrityError(str(exc)) from exc


def _real_model_lock_failure(root: Path, corpus: dict[str, Any], imports: dict[str, Any], error: str) -> dict[str, Any]:
    return _check(
        "real_model_evaluation",
        "生产模型在真实独立样本上完成阈值评测",
        "failed",
        [_evidence(root, "assets/models/uinet.pt")],
        {
            "passing_real_evaluations": [],
            "real_nn_pilot_evaluations": [],
            "deployed_model_exists": _safe_production_artifact(root, "uinet.pt") is not None,
            "real_corpus_gate_passed": corpus["status"] == "passed",
            "real_import_gate_passed": imports["status"] == "passed",
            "artifact_lock_error": error,
        },
    )


def audit_real_model_evaluation(
    root: Path,
    corpus: dict[str, Any],
    imports: dict[str, Any],
    *,
    lock_token: _CompletionLockToken | None = None,
    candidates: list[Path] | None = None,
) -> dict[str, Any]:
    if os.name != "nt" and root.resolve() == ROOT.resolve():
        return _real_model_lock_failure(
            root,
            corpus,
            imports,
            "生产模型审计要求 Windows 强制共享锁；POSIX flock 仅能约束协作进程",
        )
    if lock_token is not None:
        candidate_tuple = tuple(path.resolve() for path in candidates) if candidates is not None else ()
        if (
            not isinstance(lock_token, _CompletionLockToken)
            or lock_token is not _COMPLETION_LOCK_TOKEN.get()
            or lock_token.root != root.resolve()
            or candidate_tuple != lock_token.candidates
        ):
            return _real_model_lock_failure(root, corpus, imports, "无效锁令牌、根或冻结评测候选集")
        try:
            if any(
                not path.is_file() or _sha256(path) != digest
                for path, digest in zip(lock_token.model_paths, lock_token.model_hashes, strict=True)
            ) or any(
                not path.is_file() or _sha256(path) != digest
                for path, digest in zip(lock_token.candidates, lock_token.candidate_hashes, strict=True)
            ):
                return _real_model_lock_failure(root, corpus, imports, "锁令牌工件或候选哈希已变化")
        except OSError as exc:
            return _real_model_lock_failure(root, corpus, imports, str(exc))
        return _audit_real_model_evaluation_unlocked(root, corpus, imports, list(candidate_tuple))
    frozen_candidates = list(candidates) if candidates is not None else _evaluation_report_paths(root)
    model_paths = [
        path
        for name in ("uinet.pt", "uinet.onnx", "uinet_ood.npz")
        if (path := _safe_production_artifact(root, name)) is not None
    ]
    model_paths.extend(frozen_candidates)
    try:
        with _locked_files(model_paths):
            if _evaluation_report_paths(root) != frozen_candidates:
                raise _EvidenceIntegrityError("评测候选集合在加锁前发生变化")
            result = _audit_real_model_evaluation_unlocked(root, corpus, imports, frozen_candidates)
            if _evaluation_report_paths(root) != frozen_candidates:
                raise _EvidenceIntegrityError("评测候选集合在评测后发生变化")
            return result
    except _EvidenceIntegrityError as exc:
        return _real_model_lock_failure(root, corpus, imports, str(exc))
    except OSError as exc:
        return _real_model_lock_failure(root, corpus, imports, str(exc))


def audit_real_task_closure(root: Path) -> dict[str, Any]:
    old_audit = root / "data/reports/project_direction_audit_20261126/summary.json"
    safety = root / "data/reports/gui_candidate_evaluation_threshold_visible/report.json"
    verified: dict[str, bool] = {task: False for task in TASKS}
    return _check(
        "real_task_closure",
        "四任务在真实游戏完成闭环",
        "blocked_by_learning_first",
        [_evidence(root, old_audit), _evidence(root, safety)],
        {
            "verified_tasks": verified,
            "permission": "learning-first read-only; no real-game keyboard/mouse input",
            "reason": "当前安全边界禁止真实游戏输入，真实闭环不能在本阶段验证或完成",
        },
    )


def audit_safety(root: Path) -> dict[str, Any]:
    paths = [
        root / "data/reports/iteration201_gui_import_evaluation/visible_gui_report.json",
        root / "data/reports/gui_candidate_evaluation_threshold_visible/report.json",
        root / "scripts/verify_gui_candidate_evaluation_threshold_visible.py",
    ]
    evidence = [_evidence(root, path) for path in paths]
    reports = [_read_json(path) for path in paths[:2] if path.is_file()]
    passed = len(reports) == 2 and all(
        isinstance(report, dict)
        and all(report.get(field) is False for field in SAFETY_FALSE_FIELDS)
        for report in reports
    ) and paths[2].is_file()
    return _check(
        "learning_first_safety",
        "保持 learning-first 只读边界，不发送真实键鼠输入",
        "passed" if passed else "failed",
        evidence,
        {
            "reports_checked": len(reports),
            "forbidden_fields": list(SAFETY_FALSE_FIELDS),
        },
    )


def _is_iso8601(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _safe_relative_posix(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        return False
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        return False
    return all(part not in {"", ".", ".."} for part in value.split("/"))


def _valid_github_owner(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", value) is not None


def _valid_github_repo(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", value) is not None and value not in {".", ".."}


def _valid_git_branch(value: Any) -> bool:
    if not isinstance(value, str) or not value or value.startswith("-") or value.endswith("."):
        return False
    if ".." in value or "@{" in value or "//" in value or value.endswith(".lock"):
        return False
    return re.fullmatch(r"[A-Za-z0-9._/-]+", value) is not None


def _valid_commit_sha(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def _run_git(root: Path, *args: str) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"returncode": None, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}
    return {"returncode": completed.returncode, "stdout": completed.stdout or "", "stderr": completed.stderr or ""}


def inspect_git_state(root: Path) -> dict[str, Any]:
    probe = _run_git(root, "rev-parse", "--is-inside-work-tree")
    if probe["returncode"] != 0 or probe["stdout"].strip() != "true":
        return {
            "is_repository": False,
            "branch": None,
            "head": None,
            "remotes": {},
            "dirty_files": [],
            "dirty_state_known": False,
            "probe_errors": [],
            "status": probe,
        }
    branch = _run_git(root, "branch", "--show-current")
    head = _run_git(root, "rev-parse", "HEAD")
    remotes = _run_git(root, "remote", "-v")
    status = _run_git(root, "status", "--porcelain")
    probe_errors: list[str] = []
    for command, result in (
        ("git branch --show-current", branch),
        ("git rev-parse HEAD", head),
        ("git remote -v", remotes),
        ("git status --porcelain", status),
    ):
        if result["returncode"] != 0:
            probe_errors.append(f"{command} failed: {result['stderr'].strip() or result['returncode']}")
    remote_map: dict[str, str] = {}
    for line in remotes["stdout"].splitlines():
        parts = line.split()
        if len(parts) >= 2:
            remote_map.setdefault(parts[0], parts[1])
    dirty_files: list[str] = []
    for line in status["stdout"].splitlines():
        if len(line) >= 4:
            dirty_files.append(line[3:].split(" -> ")[-1])
    return {
        "is_repository": True,
        "branch": branch["stdout"].strip() if branch["returncode"] == 0 else None,
        "head": head["stdout"].strip() if head["returncode"] == 0 else None,
        "remotes": remote_map,
        "dirty_files": sorted(set(dirty_files)),
        "dirty_state_known": status["returncode"] == 0,
        "probe_errors": probe_errors,
        "status": status,
    }


def inspect_github_preflight(root: Path) -> dict[str, Any]:
    gh = shutil.which("gh")
    gh_available = gh is not None
    authenticated = False
    account: str | None = None
    auth_result: dict[str, Any] = {"returncode": None, "stdout": "", "stderr": "gh not found"}
    if gh is not None:
        try:
            completed = subprocess.run(
                [gh, "auth", "status"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            auth_result = {
                "returncode": completed.returncode,
                "stdout": completed.stdout or "",
                "stderr": completed.stderr or "",
            }
            authenticated = completed.returncode == 0
            match = re.search(r"account\s+([^\s]+)", (completed.stdout or "") + (completed.stderr or ""))
            account = match.group(1) if match else None
        except (OSError, subprocess.TimeoutExpired) as exc:
            auth_result = {"returncode": None, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}
    git_state = inspect_git_state(root)
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "gh_available": gh_available,
        "gh_authenticated": authenticated,
        "gh_account": account,
        "git_repository": git_state["is_repository"],
        "git_remote_present": bool(git_state["remotes"]),
        "gitignore_exists": (root / ".gitignore").is_file(),
        "license_exists": (root / "LICENSE").is_file(),
        "gh_auth_status": auth_result,
        "git_state": git_state,
    }


def _normalized_github_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if candidate.startswith("git@github.com:"):
        candidate = candidate.removeprefix("git@github.com:")
    elif candidate.startswith("https://github.com/"):
        candidate = candidate.removeprefix("https://github.com/")
    elif candidate.startswith("ssh://git@github.com/"):
        candidate = candidate.removeprefix("ssh://git@github.com/")
    else:
        return None
    candidate = candidate.rstrip("/")
    if candidate.endswith(".git"):
        candidate = candidate[:-4]
    return f"https://github.com/{candidate}"


def _reject_reparse_chain(root: Path, relative: str) -> str | None:
    current = root
    for part in relative.split("/"):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return f"missing path component: {relative}"
        except OSError as exc:
            return f"cannot lstat {relative}: {type(exc).__name__}: {exc}"
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            return f"reparse or symlink component: {relative}"
    return None


def _scan_github_secrets(path: Path) -> list[str]:
    matches: set[str] = set()
    overlap = b""
    with path.open("rb") as handle:
        while chunk := handle.read(GITHUB_SECRET_SCAN_CHUNK_BYTES):
            data = overlap + chunk
            text = data.decode("utf-8", errors="replace")
            for pattern in GITHUB_SECRET_PATTERNS:
                if pattern.search(text):
                    matches.add(pattern.pattern)
            overlap = data[-GITHUB_SECRET_SCAN_OVERLAP_BYTES:]
    return sorted(matches)


def _valid_large_file_approval_evidence(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    normalized = value.strip().casefold()
    if len(normalized) < 12:
        return False
    return not any(marker in normalized for marker in ("placeholder", "dummy", "fixture", "todo", "pending", "n/a"))


def _validate_large_file_lfs(root: Path, relative: str) -> list[str]:
    errors: list[str] = []
    git_state = inspect_git_state(root)
    if not git_state["is_repository"]:
        errors.append("large file Git LFS verification requires a Git repository")
    if not (root / ".gitattributes").is_file():
        errors.append("large file Git LFS verification requires .gitattributes")
    attr = _run_git(root, "check-attr", "filter", "diff", "merge", "text", "--", relative)
    if attr["returncode"] != 0:
        errors.append("large file Git LFS attribute probe failed")
    else:
        attributes: dict[str, str] = {}
        for line in attr["stdout"].splitlines():
            parts = line.rsplit(": ", 2)
            if len(parts) == 3:
                attributes[parts[1]] = parts[2]
        if any(attributes.get(name) != "lfs" for name in ("filter", "diff", "merge")):
            errors.append("large file is not tracked by Git LFS attributes")
        if attributes.get("text") != "unset":
            errors.append("large file Git LFS attributes must disable text normalization")
    lfs_files = _run_git(root, "lfs", "ls-files", "--name-only", "--", relative)
    tracked = {line.strip().strip('"') for line in lfs_files["stdout"].splitlines() if line.strip()}
    if lfs_files["returncode"] != 0 or relative not in tracked:
        errors.append("large file is not present in Git LFS index")
    return errors


def validate_github_pending_files(root: Path, pending_files: Any, authorization: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(pending_files, list):
        return ["pending_files is not a list"]
    seen: set[str] = set()
    for index, item in enumerate(pending_files):
        if not isinstance(item, dict):
            errors.append(f"pending_files[{index}] is not an object")
            continue
        for field in GITHUB_PENDING_FILE_REQUIRED_FIELDS:
            if field not in item:
                errors.append(f"pending_files[{index}] missing {field}")
        relative = item.get("path")
        if not _safe_relative_posix(relative):
            errors.append(f"pending_files[{index}] unsafe relative path")
            continue
        if relative in seen:
            errors.append(f"duplicate pending file: {relative}")
        seen.add(relative)
        parts = relative.split("/")
        lowered = [part.lower() for part in parts]
        if any(part in GITHUB_FORBIDDEN_DIRECTORIES for part in lowered):
            errors.append(f"forbidden directory in pending file: {relative}")
        name = parts[-1].lower()
        if (
            name in GITHUB_FORBIDDEN_FILENAMES
            or name.startswith(".env.")
            or Path(name).suffix in GITHUB_FORBIDDEN_SUFFIXES
            or any(fnmatch.fnmatch(name, pattern) for pattern in GITHUB_FORBIDDEN_FILENAME_PATTERNS)
        ):
            errors.append(f"forbidden sensitive or temporary filename: {relative}")
        if name.endswith("~"):
            errors.append(f"forbidden editor backup filename: {relative}")
        path = root / relative
        reparse_error = _reject_reparse_chain(root, relative)
        if reparse_error:
            errors.append(reparse_error)
            continue
        if not path.is_file():
            errors.append(f"pending file missing: {relative}")
            continue
        category = item.get("category")
        if category not in GITHUB_PENDING_CATEGORIES:
            errors.append(f"invalid pending category: {relative}")
        size = path.stat().st_size
        if type(item.get("bytes")) is not int or item.get("bytes") != size:
            errors.append(f"pending file size mismatch: {relative}")
        digest = _sha256(path)
        if item.get("sha256") != digest:
            errors.append(f"pending file hash mismatch: {relative}")
        if item.get("privacy_reviewed") is not True:
            errors.append(f"pending file privacy review missing: {relative}")
        if item.get("contains_account_info") is not False:
            errors.append(f"pending file contains or has not cleared account info: {relative}")
        if item.get("upload_authorized") is not True:
            errors.append(f"pending file upload not authorized: {relative}")
        if item.get("license_cleared") is not True:
            errors.append(f"pending file license not cleared: {relative}")
        report_path = any(part in GITHUB_REPORT_PATH_DIRECTORIES for part in lowered[:-1]) or (
            path.suffix.lower() in {".json", ".md", ".log", ".txt"}
            and any(fnmatch.fnmatch(name, pattern) for pattern in GITHUB_REPORT_FILENAME_PATTERNS)
        )
        if report_path and category not in {"report", "manifest"}:
            errors.append(f"pending file category mislabels report/manifest path: {relative}")
        if category in GITHUB_NON_CODE_CATEGORIES or path.suffix.lower() in GITHUB_NON_CODE_SUFFIXES or report_path:
            if authorization.get("non_code_upload_allowed") is not True:
                errors.append(f"non-code upload not authorized: {relative}")
        if size > GITHUB_LARGE_FILE_BYTES:
            if item.get("lfs_required") is not True or item.get("lfs_tracked") is not True:
                errors.append(f"large file requires confirmed Git LFS: {relative}")
            if not _valid_large_file_approval_evidence(item.get("large_file_approval_evidence")):
                errors.append(f"large file approval evidence missing or placeholder: {relative}")
            errors.extend(f"{relative}: {error}" for error in _validate_large_file_lfs(root, relative))
        try:
            secret_patterns = _scan_github_secrets(path)
        except OSError as exc:
            errors.append(f"secret scan failed for {relative}: {type(exc).__name__}: {exc}")
        else:
            for pattern in secret_patterns:
                errors.append(f"secret pattern detected in {relative}: {pattern}")
    return errors


def validate_github_sync_state(
    data: Any,
    *,
    root: Path | None = None,
    verify_files: bool = False,
    verify_git: bool = False,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["github_sync JSON top-level is not an object"]
    for field in GITHUB_SYNC_REQUIRED_FIELDS:
        if field not in data:
            errors.append(f"missing required field: {field}")
    if type(data.get("schema_version")) is not int or data.get("schema_version") != GITHUB_SYNC_SCHEMA_VERSION:
        errors.append("invalid schema_version")
    if data.get("mode") != "astralpilot_github_sync":
        errors.append("invalid mode")
    status = data.get("status")
    if status not in GITHUB_SYNC_STATUSES:
        errors.append("invalid status")
    if not _is_iso8601(data.get("updated_at")):
        errors.append("invalid updated_at")
    if type(data.get("recovery_requires_sync")) is not bool:
        errors.append("recovery_requires_sync is not bool")
    if type(data.get("auto_sync_paused")) is not bool:
        errors.append("auto_sync_paused is not bool")
    if type(data.get("consecutive_failure_count")) is not int or data.get("consecutive_failure_count", -1) < 0:
        errors.append("invalid consecutive_failure_count")
    repository_url = data.get("repository_url")
    owner = data.get("owner")
    repo = data.get("repo")
    visibility = data.get("visibility")
    remote = data.get("remote")
    branch = data.get("branch")
    commit = data.get("last_successful_commit_sha")
    if status != "not_configured":
        if not _valid_github_owner(owner):
            errors.append("invalid owner")
        if not _valid_github_repo(repo):
            errors.append("invalid repo")
        if repository_url != f"https://github.com/{owner}/{repo}":
            errors.append("repository_url does not match owner/repo")
        if visibility not in {"private", "public"}:
            errors.append("invalid visibility")
        if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", remote):
            errors.append("invalid remote")
        if not _valid_git_branch(branch):
            errors.append("invalid branch")
        if commit is not None and not _valid_commit_sha(commit):
            errors.append("invalid last_successful_commit_sha")
    else:
        if any(value is not None for value in (repository_url, owner, repo, visibility, remote, branch, commit)):
            errors.append("not_configured state contains repository configuration")
    authorization = data.get("authorization")
    if not isinstance(authorization, dict):
        errors.append("authorization is not an object")
        authorization = {}
    for field in GITHUB_AUTHORIZATION_REQUIRED_FIELDS:
        if field not in authorization:
            errors.append(f"authorization missing {field}")
    if type(authorization.get("user_confirmed")) is not bool:
        errors.append("authorization.user_confirmed is not bool")
    if type(authorization.get("non_code_upload_allowed")) is not bool:
        errors.append("authorization.non_code_upload_allowed is not bool")
    if authorization.get("user_confirmed") is True:
        if not _is_iso8601(authorization.get("confirmed_at")):
            errors.append("authorization.confirmed_at invalid")
        for field in ("account", "repository_name", "visibility", "description", "license", "default_branch", "confirmation_evidence"):
            if not isinstance(authorization.get(field), str) or not authorization.get(field):
                errors.append(f"authorization.{field} missing")
        if authorization.get("visibility") not in {"private", "public"}:
            errors.append("authorization.visibility invalid")
        if status != "not_configured":
            if authorization.get("account") != owner:
                errors.append("authorization.account does not match owner")
            if authorization.get("repository_name") != repo:
                errors.append("authorization.repository_name does not match repo")
            if authorization.get("visibility") != visibility:
                errors.append("authorization.visibility does not match repository")
            if authorization.get("default_branch") != branch:
                errors.append("authorization.default_branch does not match branch")
    elif authorization.get("user_confirmed") is False:
        if authorization.get("confirmed_at") is not None:
            errors.append("unconfirmed authorization has confirmed_at")
        for field in ("account", "repository_name", "visibility", "description", "license", "default_branch", "confirmation_evidence"):
            if authorization.get(field) is not None:
                errors.append(f"unconfirmed authorization has {field}")
        if authorization.get("non_code_upload_allowed") is not False:
            errors.append("unconfirmed authorization allows non-code upload")
    pending_files = data.get("pending_files")
    if not isinstance(pending_files, list):
        errors.append("pending_files is not a list")
    failure_reason = data.get("failure_reason")
    if failure_reason is not None and not isinstance(failure_reason, str):
        errors.append("failure_reason is not string or null")
    last_push = data.get("last_push")
    if last_push is not None and not isinstance(last_push, dict):
        errors.append("last_push is not object or null")
    history = data.get("failure_history")
    if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
        errors.append("failure_history is not a list of objects")
    preflight = data.get("preflight")
    if not isinstance(preflight, dict):
        errors.append("preflight is not an object")
        preflight = {}
    for field in GITHUB_PREFLIGHT_REQUIRED_FIELDS:
        if field not in preflight:
            errors.append(f"preflight missing {field}")
    for field in ("gh_available", "gh_authenticated", "git_repository", "git_remote_present", "gitignore_exists", "license_exists"):
        if type(preflight.get(field)) is not bool:
            errors.append(f"preflight.{field} is not bool")
    if not _is_iso8601(preflight.get("checked_at")):
        errors.append("preflight.checked_at invalid")
    if preflight.get("gh_account") is not None and not isinstance(preflight.get("gh_account"), str):
        errors.append("preflight.gh_account is not string or null")
    if root is not None and verify_files:
        if not _safe_relative_posix(preflight.get("log_path")):
            errors.append("preflight.log_path unsafe")
        else:
            log_path = root / preflight["log_path"]
            if _reject_reparse_chain(root, preflight["log_path"]):
                errors.append("preflight.log_path reparse or missing")
            elif not log_path.is_file():
                errors.append("preflight log missing")
            elif preflight.get("log_sha256") != _sha256(log_path):
                errors.append("preflight log hash mismatch")
        errors.extend(validate_github_pending_files(root, pending_files, authorization))
    if status == "not_configured":
        if pending_files != []:
            errors.append("not_configured state has pending files")
        if not isinstance(failure_reason, str) or not failure_reason:
            errors.append("not_configured state requires failure_reason")
        if data.get("recovery_requires_sync") is not True:
            errors.append("not_configured state requires recovery sync")
        if authorization.get("user_confirmed") is not False:
            errors.append("not_configured state requires unconfirmed authorization")
        if last_push is not None or history != [] or data.get("consecutive_failure_count") != 0 or data.get("auto_sync_paused") is not False:
            errors.append("not_configured state contains sync attempts")
    elif status == "pending":
        if authorization.get("user_confirmed") is not True:
            errors.append("pending state requires confirmed authorization")
        if not pending_files:
            errors.append("pending state requires pending files")
        if data.get("recovery_requires_sync") is not True:
            errors.append("pending state requires recovery sync")
    elif status == "failed":
        if authorization.get("user_confirmed") is not True:
            errors.append("failed state requires confirmed authorization")
        if not isinstance(failure_reason, str) or not failure_reason:
            errors.append("failed state requires failure_reason")
        if data.get("recovery_requires_sync") is not True:
            errors.append("failed state requires recovery sync")
        if data.get("consecutive_failure_count", 0) < 1 or not history:
            errors.append("failed state requires failure history")
        if data.get("consecutive_failure_count", 0) >= 2 and data.get("auto_sync_paused") is not True:
            errors.append("repeated failure must pause auto sync")
    elif status == "synced":
        if authorization.get("user_confirmed") is not True:
            errors.append("synced state requires confirmed authorization")
        if pending_files != []:
            errors.append("synced state has pending files")
        if failure_reason is not None:
            errors.append("synced state has failure_reason")
        if data.get("recovery_requires_sync") is not False:
            errors.append("synced state cannot require recovery sync")
        if not _valid_commit_sha(commit):
            errors.append("synced state requires successful commit SHA")
        if not isinstance(last_push, dict) or last_push.get("result") != "success" or last_push.get("exit_code") != 0:
            errors.append("synced state requires successful last_push")
        if isinstance(last_push, dict):
            if last_push.get("commit_sha") != commit or last_push.get("branch") != branch or last_push.get("remote") != remote:
                errors.append("last_push identity mismatch")
            if not _is_iso8601(last_push.get("pushed_at")):
                errors.append("last_push.pushed_at invalid")
        for field in ("git_repository", "git_remote_present", "gitignore_exists", "license_exists", "gh_authenticated"):
            if preflight.get(field) is not True:
                errors.append(f"synced state preflight.{field} must be true")
        if data.get("consecutive_failure_count") != 0 or data.get("auto_sync_paused") is not False:
            errors.append("synced state has active failure pause")
    if root is not None and verify_git and status in {"pending", "failed", "synced"}:
        git_state = inspect_git_state(root)
        if not git_state["is_repository"]:
            errors.append("configured state is not a Git repository")
        else:
            errors.extend(f"Git probe failed: {error}" for error in git_state.get("probe_errors", []))
            if git_state["branch"] != branch:
                errors.append("current Git branch mismatch")
            actual_remote = git_state["remotes"].get(remote)
            if _normalized_github_url(actual_remote) != repository_url:
                errors.append("Git remote URL mismatch")
            if status == "synced":
                if git_state["head"] != commit:
                    errors.append("Git HEAD mismatch")
                if git_state.get("dirty_state_known") is not True or git_state.get("status", {}).get("returncode") != 0:
                    errors.append("Git status probe failed")
                remote_ref = _run_git(root, "rev-parse", f"refs/remotes/{remote}/{branch}")
                if remote_ref["returncode"] != 0 or remote_ref["stdout"].strip() != commit:
                    errors.append("remote-tracking ref mismatch")
                unexpected = [path for path in git_state["dirty_files"] if path not in GITHUB_ALLOWED_DIRTY_FILES]
                if unexpected:
                    errors.append(f"unexpected dirty files after sync: {unexpected}")
    return errors


def audit_github_sync(root: Path) -> dict[str, Any]:
    path = root / "github_sync.json"
    evidence = [
        _evidence(root, path),
        _evidence(root, root / ".gitignore"),
        _evidence(root, root / "LICENSE"),
        _evidence(root, root / "scripts/audit_objective_completion.py"),
        _evidence(root, root / "tests/test_objective_completion_audit.py"),
    ]
    if not path.is_file():
        return _check(
            "github_sync",
            "GitHub 仓库已按授权创建，且本轮同步状态已记录",
            "failed",
            evidence,
            {"reason": "github_sync.json 缺失"},
        )
    try:
        data = _read_json(path)
    except Exception as exc:
        return _check(
            "github_sync",
            "GitHub 仓库已按授权创建，且本轮同步状态已记录",
            "failed",
            evidence,
            {"reason": "github_sync.json 不可读取", "error": f"{type(exc).__name__}: {exc}"},
        )
    observed = inspect_github_preflight(root)
    errors = validate_github_sync_state(data, root=root, verify_files=True, verify_git=True)
    preflight = data.get("preflight") if isinstance(data, dict) else None
    if isinstance(preflight, dict):
        for field in ("gh_available", "gh_authenticated", "gh_account", "git_repository", "git_remote_present", "gitignore_exists", "license_exists"):
            if preflight.get(field) != observed.get(field):
                errors.append(f"preflight mismatch: {field}")
    status = data.get("status") if isinstance(data, dict) else None
    if errors:
        check_status = "failed"
    elif status == "not_configured":
        check_status = "blocked_by_authorization"
    elif status == "synced":
        check_status = "passed"
    else:
        check_status = "failed"
    return _check(
        "github_sync",
        "GitHub 仓库已按授权创建，且本轮同步状态已记录",
        check_status,
        evidence,
        {
            "status": status,
            "repository_url": data.get("repository_url") if isinstance(data, dict) else None,
            "branch": data.get("branch") if isinstance(data, dict) else None,
            "last_successful_commit_sha": data.get("last_successful_commit_sha") if isinstance(data, dict) else None,
            "pending_files": len(data.get("pending_files", [])) if isinstance(data, dict) and isinstance(data.get("pending_files"), list) else None,
            "failure_reason": data.get("failure_reason") if isinstance(data, dict) else None,
            "recovery_requires_sync": data.get("recovery_requires_sync") if isinstance(data, dict) else None,
            "authorization": data.get("authorization") if isinstance(data, dict) else None,
            "preflight": preflight,
            "observed_preflight": observed,
            "errors": errors,
        },
    )


def load_github_sync_state(root: Path) -> dict[str, Any]:
    path = root / "github_sync.json"
    data = _read_json(path)
    errors = validate_github_sync_state(data, root=root, verify_files=True, verify_git=True)
    if errors:
        raise ValueError("github_sync.json 校验失败：" + "；".join(errors))
    return data


def run_full_regression(root: Path, log_path: Path) -> dict[str, Any]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # 独立 basetemp：默认临时目录 %TEMP%\pytest-of-<user> 里残留的 pytest-current 符号链接在
    # Windows 上无法删除（Access Denied, WinError 5），会让 pytest 在 sessionfinish 抛异常、
    # 丢掉 FAILURES/summary 段并以退出码 1 结束——即使 0 个测试失败也会把全量回归判为 failed。
    # 这里只把临时目录换到专用路径，不改变收集范围、断言或插件配置。
    basetemp = Path(tempfile.gettempdir()) / "astralpilot_pytest_basetemp"
    command = [sys.executable, "-m", "pytest", f"--basetemp={basetemp}"]
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            check=False,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        summary_match = None
        for line in reversed(output.splitlines()):
            if re.search(r"\d+ passed", line):
                summary_match = line.strip()
                break
        status = "passed" if completed.returncode == 0 and summary_match else "failed"
        details = {
            "command": " ".join(command),
            "basetemp": str(basetemp),
            "exit_code": completed.returncode,
            "summary": summary_match,
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") + (exc.stderr or "")
        status = "failed"
        details = {
            "command": " ".join(command),
            "basetemp": str(basetemp),
            "exit_code": None,
            "summary": "timeout",
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    log_path.write_text(output, encoding="utf-8")
    return _check(
        "full_regression",
        "完整测试套件实际运行通过",
        status,
        [_evidence(root, log_path)],
        details,
    )


def _build_completion_report(root: Path, checks: list[dict[str, Any]], started: float) -> dict[str, Any]:
    order = {check_id: index for index, check_id in enumerate(REQUIRED_CHECK_IDS)}
    checks.sort(key=lambda item: order[item["id"]])
    blocking = [item["id"] for item in checks if item["status"] != "passed"]
    complete = not blocking and all(item["id"] in order for item in checks)
    checklist_json = json.dumps(checks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "schema_version": 1,
        "mode": "objective_completion_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "objective": OBJECTIVE,
        "status": "complete" if complete else "not_complete",
        "complete": complete,
        "checklist": checks,
        "checklist_sha256": hashlib.sha256(checklist_json.encode("utf-8")).hexdigest(),
        "summary": {
            "checks_total": len(checks),
            "passed": sum(item["status"] == "passed" for item in checks),
            "partial": sum(item["status"] == "partial" for item in checks),
            "failed": sum(item["status"] == "failed" for item in checks),
            "blocked": sum(str(item["status"]).startswith("blocked") for item in checks),
            "unverified": sum(item["status"] == "unverified" for item in checks),
        },
        "blocking_items": blocking,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "dataset_imported": False,
            "model_trained": False,
            "coverage_counted": False,
            "corpus_created": False,
        },
    }


def _write_completion_report(output: Path, report: dict[str, Any]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)


def audit_objective(
    root: str | Path = ROOT,
    *,
    out_path: str | Path | None = None,
    run_tests: bool = False,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(root).resolve()
    output = Path(out_path).resolve() if out_path else root / "data/reports/objective_completion_audit/report.json"
    checks: list[dict[str, Any]] = []
    functions: list[tuple[str, Callable[[Path], dict[str, Any]]]] = [
        ("github_research", audit_research),
        ("peer_evolution_pitfalls", audit_peer_evolution),
        ("four_task_implementation", audit_four_tasks),
        ("four_task_mock_e2e", audit_four_task_mock_e2e),
        ("visual_neural_network", audit_model),
        ("interactive_gui", audit_gui),
        ("core_loop_mock", audit_core_loop),
        ("real_independent_corpus", audit_real_corpus),
        ("human_confirmed_imports", audit_real_imports),
        ("learning_first_safety", audit_safety),
        ("github_sync", audit_github_sync),
    ]
    for check_id, function in functions:
        try:
            checks.append(function(root))
        except Exception as exc:
            checks.append(_check(
                check_id,
                check_id,
                "failed",
                [],
                {"error": f"{type(exc).__name__}: {exc}"},
            ))
    try:
        checks.extend(audit_process_requirements(root))
    except Exception as exc:
        for check_id in PROCESS_CHECK_IDS:
            checks.append(_check(check_id, check_id, "failed", [], {"error": f"{type(exc).__name__}: {exc}"}))

    by_id = {item["id"]: item for item in checks}
    checks.append(audit_real_task_closure(root))
    if run_tests:
        checks.append(run_full_regression(root, output.parent / "pytest.log"))
        checks = [
            audit_peer_evolution(root) if item.get("id") == "peer_evolution_pitfalls" else item
            for item in checks
        ]
    else:
        checks.append(_check(
            "full_regression",
            "完整测试套件实际运行通过",
            "unverified",
            [],
            {"reason": "未传 --run-tests；此前绿色测试不作为本次完成证明"},
        ))

    model_paths = [
        path
        for name in ("uinet.pt", "uinet.onnx", "uinet_ood.npz")
        if (path := _safe_production_artifact(root, name)) is not None
    ]
    pytest_log = output.parent / "pytest.log"
    if run_tests and pytest_log.is_file():
        model_paths.append(pytest_log.resolve())
    try:
        frozen_reports = _evaluation_report_paths(root, exclude={output, output.with_name(output.name + ".tmp")})
        with _completion_evidence_locks(
            root,
            checks,
            model_paths,
            evaluation_reports=frozen_reports,
            output_path=output,
        ) as lock_token:
            checks.append(audit_real_model_evaluation(
                root,
                by_id["real_independent_corpus"],
                by_id["human_confirmed_imports"],
                lock_token=lock_token,
                candidates=frozen_reports,
            ))
            if _evaluation_report_paths(root, exclude={output, output.with_name(output.name + ".tmp")}) != frozen_reports:
                raise _EvidenceIntegrityError("评测候选集合在最终评测后发生变化")
            _verify_check_evidence(root, checks)
            report = _build_completion_report(root, checks, started)
            _write_completion_report(output, report)
    except _EvidenceIntegrityError as exc:
        checks = [item for item in checks if item.get("id") != "real_model_evaluation"]
        checks.append(_real_model_lock_failure(
            root,
            by_id["real_independent_corpus"],
            by_id["human_confirmed_imports"],
            f"最终证据锁或哈希复验失败：{exc}",
        ))
        report = _build_completion_report(root, checks, started)
        _write_completion_report(output, report)
    report["report_path"] = str(output)
    return report


def completion_exit_code(report: dict[str, Any]) -> int:
    return 0 if (
        report.get("status") == "complete"
        and report.get("complete") is True
        and all(item.get("status") == "passed" for item in report.get("checklist", []))
    ) else 1


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="按原始目标审计当前证据；缺口或不确定项均返回未完成")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default=str(ROOT / "data/reports/objective_completion_audit/report.json"))
    parser.add_argument("--run-tests", action="store_true", help="实际运行完整 pytest 并保存日志")
    parser.add_argument("--json", action="store_true", help="打印完整 JSON；默认只打印摘要")
    args = parser.parse_args(argv)
    try:
        report = audit_objective(args.root, out_path=args.out, run_tests=args.run_tests)
        exit_code = completion_exit_code(report)
        report_path = Path(args.out).resolve()
        pytest_log = report_path.parent / "pytest.log"
        run_metadata = {
            "schema_version": 1,
            "mode": "objective_completion_audit_run",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "command": [sys.executable, "scripts/audit_objective_completion.py", "--root", args.root, "--out", args.out]
            + (["--run-tests"] if args.run_tests else []),
            "exit_code": exit_code,
            "status": report["status"],
            "report_path": str(report_path),
            "report_sha256": _sha256(report_path),
            "pytest_log": _evidence(ROOT, pytest_log) if args.run_tests else None,
        }
        run_name = "run.json" if report_path.name == "report.json" else f"run.{report_path.name}"
        run_path = report_path.parent / run_name
        temporary = run_path.with_name(run_path.name + ".tmp")
        temporary.write_text(json.dumps(run_metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(run_path)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({
                "status": report["status"],
                "summary": report["summary"],
                "blocking_items": report["blocking_items"],
                "report_path": report["report_path"],
                "wall_ms": report["wall_ms"],
            }, ensure_ascii=False, indent=2))
        return completion_exit_code(report)
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
