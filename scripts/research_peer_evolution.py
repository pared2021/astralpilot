"""采集并审计同类项目的固定窗口版本演进与坑—修复链证据。"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.research_peer_gui import KEYWORDS, PROJECTS  # noqa: E402

DEFAULT_START = "2026-08-30T00:00:00Z"
DEFAULT_END = "2026-11-28T23:59:59Z"
DEFAULT_SEED = 20261128
DEFAULT_OUT_DIR = ROOT / "data/reports/iteration203_peer_evolution"
DEFAULT_EXCLUSIONS = DEFAULT_OUT_DIR / "exclusions.json"
FINDING_FILES = {
    "moesnow/March7thAssistant": "march7th_assistant.json",
    "OneDragon-Anything/StarRailOneDragon": "star_rail_one_dragon.json",
    "LmeSzinc/StarRailCopilot": "star_rail_copilot.json",
    "Shasnow/StarRailAssistant": "star_rail_assistant.json",
}
SHA256_RE = re.compile(r"[0-9a-f]{40}")
ISSUE_RE = re.compile(r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*#(\d+)", re.IGNORECASE)
EXPOSURE_KINDS = {"issue", "pr", "ci"}
SUPPORT_KINDS = {"commit_diff", "source", "test", "issue", "pr", "ci"}
COPYLEFT_LICENSES = {"GPL-3.0", "AGPL-3.0", "GPL-2.0", "LGPL-3.0"}


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _json_bytes(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _write_json(path: Path, data: Any) -> None:
    _atomic_write(path, _json_bytes(data))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _gh(arguments: list[str], *, paginate: bool = False) -> Any:
    command = ["gh", "api", *arguments]
    if paginate:
        command.insert(2, "--paginate")
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"gh exited {result.returncode}")
    if not paginate:
        return json.loads(result.stdout)
    decoder = json.JSONDecoder()
    output = result.stdout.lstrip()
    values: list[Any] = []
    while output:
        value, end = decoder.raw_decode(output)
        values.extend(value if isinstance(value, list) else [value])
        output = output[end:].lstrip()
    return values


def _safe_call(arguments: list[str], *, paginate: bool = False) -> tuple[Any, str | None]:
    try:
        return _gh(arguments, paginate=paginate), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _commit_date(item: dict[str, Any]) -> str:
    commit = item.get("commit") if isinstance(item.get("commit"), dict) else {}
    return str(commit.get("committer", {}).get("date") or commit.get("author", {}).get("date") or "")


def select_commits(commits: list[dict[str, Any]], seed: int, limit: int = 20) -> list[dict[str, Any]]:
    ordered = sorted((item for item in commits if SHA256_RE.fullmatch(str(item.get("sha", "")))), key=lambda item: item["sha"])
    selected = random.Random(seed).sample(ordered, min(limit, len(ordered)))
    return sorted(selected, key=lambda item: (_commit_date(item), item["sha"]))


def _issue_numbers(text: str) -> list[int]:
    return sorted({int(value) for value in ISSUE_RE.findall(text or "")})


def _fetch_commit(repo: str, sha: str) -> dict[str, Any]:
    detail, detail_error = _safe_call([f"repos/{repo}/commits/{sha}"])
    pulls, pulls_error = _safe_call([f"repos/{repo}/commits/{sha}/pulls"])
    checks, checks_error = _safe_call([f"repos/{repo}/commits/{sha}/check-runs"])
    status, status_error = _safe_call([f"repos/{repo}/commits/{sha}/status"])
    errors = {
        "commit": detail_error,
        "pulls": pulls_error,
        "check_runs": checks_error,
        "status": status_error,
    }
    discussions: list[dict[str, Any]] = []
    for pull in pulls or []:
        if not isinstance(pull, dict) or not isinstance(pull.get("number"), int):
            continue
        number = pull["number"]
        comments, comments_error = _safe_call([f"repos/{repo}/issues/{number}/comments"])
        reviews, reviews_error = _safe_call([f"repos/{repo}/pulls/{number}/reviews"])
        item: dict[str, Any] = {
            "summary": pull,
            "issue_comments": comments or [],
            "reviews": reviews or [],
            "errors": {"comments": comments_error, "reviews": reviews_error},
            "linked_issues": [],
        }
        body = str(pull.get("body") or "")
        for issue_number in _issue_numbers(body):
            issue, issue_error = _safe_call([f"repos/{repo}/issues/{issue_number}"])
            issue_comments, issue_comments_error = _safe_call([f"repos/{repo}/issues/{issue_number}/comments"])
            item["linked_issues"].append({
                "number": issue_number,
                "summary": issue,
                "comments": issue_comments or [],
                "errors": {"issue": issue_error, "comments": issue_comments_error},
            })
        discussions.append(item)
    return {
        "sha": sha,
        "commit": detail,
        "pulls": pulls or [],
        "discussions": discussions,
        "check_runs": checks or {},
        "status": status or {},
        "errors": {key: value for key, value in errors.items() if value},
    }


def _fetch_source(repo: str, path: str, ref: str) -> dict[str, Any]:
    import base64

    data, error = _safe_call([f"repos/{repo}/contents/{path}", "--method", "GET", "-f", f"ref={ref}"])
    if error or not isinstance(data, dict):
        return {"path": path, "error": error or "invalid contents response"}
    try:
        content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    except Exception as exc:
        return {"path": path, "error": f"{type(exc).__name__}: {exc}"}
    lines = content.splitlines()
    excerpts: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        if KEYWORDS.search(line):
            excerpts.append({
                "line": index + 1,
                "code": "\n".join(lines[max(0, index - 1):min(len(lines), index + 2)]),
            })
            if len(excerpts) >= 16:
                break
    return {
        "path": path,
        "sha": data.get("sha"),
        "content_sha256": _sha256_bytes(content.encode("utf-8")),
        "line_count": len(lines),
        "excerpts": excerpts,
    }


def _repository_slug(repo: str) -> str:
    return repo.lower().replace("/", "_").replace("-", "_")


def collect_evidence(
    out_dir: str | Path = DEFAULT_OUT_DIR,
    *,
    start: str = DEFAULT_START,
    end: str = DEFAULT_END,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    started = time.perf_counter()
    out_dir = Path(out_dir).resolve()
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    collected_at = datetime.now(timezone.utc).isoformat()
    repositories: dict[str, Any] = {}
    artifacts: list[dict[str, Any]] = []
    for repo, paths in PROJECTS.items():
        metadata, metadata_error = _safe_call([f"repos/{repo}"])
        if metadata_error or not isinstance(metadata, dict):
            raise RuntimeError(f"{repo}: repository metadata unavailable: {metadata_error}")
        branch = str(metadata["default_branch"])
        head, head_error = _safe_call([f"repos/{repo}/commits/{branch}"])
        eligible, eligible_error = _safe_call([
            f"repos/{repo}/commits",
            "--method", "GET",
            "-f", f"sha={branch}",
            "-f", f"since={start}",
            "-f", f"until={end}",
            "-f", "per_page=100",
        ], paginate=True)
        releases, releases_error = _safe_call([f"repos/{repo}/releases", "--method", "GET", "-f", "per_page=30"])
        if eligible_error:
            raise RuntimeError(f"{repo}: commit history unavailable: {eligible_error}")
        eligible = eligible or []
        sampled = select_commits(eligible, seed)
        item: dict[str, Any] = {
            "repo": repo,
            "repository_url": metadata.get("html_url"),
            "metadata": metadata,
            "head": head,
            "eligible_commits": eligible,
            "sampled_commits": [_fetch_commit(repo, str(commit["sha"])) for commit in sampled],
            "releases": releases or [],
            "source_files": [_fetch_source(repo, path, branch) for path in paths],
            "errors": {
                "head": head_error,
                "releases": releases_error,
            },
        }
        raw_path = raw_dir / f"{_repository_slug(repo)}.json"
        _write_json(raw_path, item)
        raw_bytes = raw_path.read_bytes()
        artifact_id = f"peer-raw-{_repository_slug(repo)}-{collected_at}"
        artifacts.append({
            "id": artifact_id,
            "path": raw_path.relative_to(out_dir).as_posix(),
            "sha256": _sha256_bytes(raw_bytes),
            "bytes": len(raw_bytes),
            "source": f"https://api.github.com/repos/{repo}",
            "collected_at": collected_at,
            "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
            "game_version": None,
            "labels": [repo, "github", "version_history"],
            "annotator": "automated-collector",
            "processing": ["gh-api", "deterministic-sample", "canonical-json"],
            "type": "project",
            "license": (metadata.get("license") or {}).get("spdx_id"),
            "privacy": "public",
            "upload_allowed": True,
        })
        repositories[repo] = {
            "raw_path": raw_path.relative_to(out_dir).as_posix(),
            "raw_sha256": _sha256_bytes(raw_bytes),
            "default_branch": branch,
            "head_sha": (head or {}).get("sha") if isinstance(head, dict) else None,
            "pushed_at": metadata.get("pushed_at"),
            "archived": metadata.get("archived"),
            "license": (metadata.get("license") or {}).get("spdx_id"),
            "eligible_count": len(eligible),
            "sampled_commits": [commit["sha"] for commit in sampled],
            "source_files": [entry["path"] for entry in item["source_files"]],
            "errors": item["errors"],
        }
        print(f"[collect] {repo} head={repositories[repo]['head_sha']} eligible={len(eligible)} sampled={len(sampled)}")
    evidence = {
        "schema_version": 1,
        "artifact_id": f"peer-evolution-{seed}",
        "mode": "github_peer_evolution_evidence",
        "source_kind": "project_material",
        "material_type": "project",
        "created_at": collected_at,
        "window": {
            "start": start,
            "end": end,
            "seed": seed,
            "limit": 20,
            "algorithm": "sort eligible default-branch commits by sha; random.Random(seed).sample; order report by commit date",
        },
        "collector": {
            "script": "scripts/research_peer_evolution.py",
            "command": f"python scripts/research_peer_evolution.py collect --out-dir {out_dir} --start {start} --end {end} --seed {seed}",
            "python": sys.version.split()[0],
            "platform": platform.platform(),
        },
        "repositories": repositories,
        "safety": {
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        },
    }
    evidence_path = out_dir / "evidence.json"
    _write_json(evidence_path, evidence)
    evidence_bytes = evidence_path.read_bytes()
    artifacts.append({
        "id": evidence["artifact_id"],
        "path": "evidence.json",
        "sha256": _sha256_bytes(evidence_bytes),
        "bytes": len(evidence_bytes),
        "source": "local-collector",
        "collected_at": collected_at,
        "environment": evidence["collector"],
        "game_version": None,
        "labels": ["github", "version_history", "evidence-index"],
        "annotator": "automated-collector",
        "processing": ["gh-api", "deterministic-sample", "canonical-json", "sha256"],
        "type": "project",
        "license": "per-repository",
        "privacy": "public",
        "upload_allowed": True,
    })
    manifest = {
        "schema_version": 1,
        "mode": "peer_evolution_artifact_manifest",
        "created_at": collected_at,
        "artifacts": artifacts,
    }
    _write_json(out_dir / "manifest.json", manifest)
    print(f"[collect] evidence={evidence_path}")
    print(f"[collect] wall_seconds={time.perf_counter() - started:.3f}")
    return evidence


def _artifact_path(root: Path, out_dir: Path, relative: str) -> Path:
    path = (out_dir / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"artifact escapes project root: {relative}")
    return path


def _validate_manifest(root: Path, out_dir: Path, evidence: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    verified: list[dict[str, Any]] = []
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        return ["manifest.json missing"], verified
    manifest = _read_json(manifest_path)
    artifacts = manifest.get("artifacts") if isinstance(manifest, dict) else None
    if not isinstance(artifacts, list) or not artifacts:
        return ["manifest artifacts missing"], verified
    by_path = {str(item.get("path")): item for item in artifacts if isinstance(item, dict)}
    evidence_entry = by_path.get("evidence.json")
    if not isinstance(evidence_entry, dict):
        errors.append("evidence.json is not bound by manifest")
    else:
        path = _artifact_path(root, out_dir, "evidence.json")
        if not path.is_file() or _sha256_bytes(path.read_bytes()) != evidence_entry.get("sha256"):
            errors.append("evidence.json hash mismatch")
        else:
            verified.append(evidence_entry)
    for repo, summary in evidence.get("repositories", {}).items():
        relative = str(summary.get("raw_path") or "")
        entry = by_path.get(relative)
        if not isinstance(entry, dict):
            errors.append(f"{repo}: raw artifact is not bound by manifest")
            continue
        try:
            path = _artifact_path(root, out_dir, relative)
            digest = _sha256_bytes(path.read_bytes())
        except Exception as exc:
            errors.append(f"{repo}: {type(exc).__name__}: {exc}")
            continue
        if digest != entry.get("sha256") or digest != summary.get("raw_sha256"):
            errors.append(f"{repo}: raw artifact hash mismatch")
        else:
            verified.append(entry)
    return errors, verified


def _valid_evidence_url(repo: str, value: str) -> bool:
    parsed = urlparse(value)
    if parsed.scheme != "https":
        return False
    if parsed.hostname == "github.com":
        return parsed.path.startswith(f"/{repo}/")
    return parsed.hostname == "api.github.com" and parsed.path.startswith(f"/repos/{repo}/")


def _validate_chain(repo: str, chain: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    exposure = chain.get("exposure_channel")
    if not isinstance(exposure, list) or not EXPOSURE_KINDS.intersection(str(item) for item in exposure):
        errors.append("confirmed chain lacks issue/PR/CI exposure channel")
    evidence = chain.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        errors.append("confirmed chain lacks evidence")
        evidence = []
    support = False
    for item in evidence:
        if not isinstance(item, dict):
            errors.append("evidence entry is not an object")
            continue
        if not _valid_evidence_url(repo, str(item.get("url") or "")):
            errors.append("evidence URL is missing or belongs to another repository")
        kind = str(item.get("kind") or "")
        if kind in SUPPORT_KINDS and str(item.get("excerpt") or "").strip():
            support = True
        sha = str(item.get("sha") or "")
        if sha and not SHA256_RE.fullmatch(sha):
            errors.append("evidence SHA is not a full commit SHA")
    if not support:
        errors.append("confirmed chain lacks diff/source/test/discussion/CI support")
    for field in ("observation_object", "failure", "root_cause", "fix", "implication", "avoid", "inherit"):
        if not str(chain.get(field) or "").strip():
            errors.append(f"confirmed chain missing {field}")
    if not isinstance(chain.get("added_tests"), list):
        errors.append("confirmed chain missing added_tests list")
    if not isinstance(chain.get("local_tests"), list) or not chain["local_tests"]:
        errors.append("confirmed chain missing local regression tests")
    recurrence = chain.get("recurrence")
    if not isinstance(recurrence, dict) or not isinstance(recurrence.get("count"), int) or recurrence["count"] < 0:
        errors.append("confirmed chain missing recurrence count")
    elif recurrence["count"] > 1 and not str(chain.get("alternative") or "").strip():
        errors.append("recurrent root cause lacks alternative")
    return errors


def audit_research(
    root: str | Path = ROOT,
    *,
    evidence_path: str | Path | None = None,
    findings_dir: str | Path | None = None,
    exclusions_path: str | Path | None = None,
    out_path: str | Path | None = None,
    write_report: bool = True,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(root).resolve()
    out_dir = Path(evidence_path).resolve().parent if evidence_path else DEFAULT_OUT_DIR
    evidence_path = Path(evidence_path).resolve() if evidence_path else out_dir / "evidence.json"
    findings_dir = Path(findings_dir).resolve() if findings_dir else out_dir / "findings"
    exclusions_path = Path(exclusions_path).resolve() if exclusions_path else out_dir / "exclusions.json"
    output = Path(out_path).resolve() if out_path else out_dir / "research_audit.json"
    checks: list[dict[str, Any]] = []

    def add(check_id: str, errors: list[str], details: Any) -> None:
        checks.append({
            "id": check_id,
            "status": "failed" if errors else "passed",
            "errors": errors,
            "details": details,
        })

    if not evidence_path.is_file():
        report = {
            "schema_version": 1,
            "mode": "peer_evolution_research_audit",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "failed",
            "passed": False,
            "checks": [{"id": "evidence_exists", "status": "failed", "errors": ["evidence.json missing"], "details": {}}],
            "report_path": str(output),
        }
        if write_report:
            _write_json(output, report)
        return report
    evidence = _read_json(evidence_path)
    manifest_errors, verified = _validate_manifest(root, out_dir, evidence)
    add("manifest_integrity", manifest_errors, {"verified_artifacts": len(verified)})
    contract_errors: list[str] = []
    if evidence.get("mode") != "github_peer_evolution_evidence":
        contract_errors.append("invalid evidence mode")
    if evidence.get("source_kind") != "project_material" or evidence.get("material_type") != "project":
        contract_errors.append("invalid material provenance")
    if evidence.get("safety") != {
        "game_window_connected": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }:
        contract_errors.append("missing read-only safety evidence")
    add("data_contract", contract_errors, {"artifact_id": evidence.get("artifact_id")})

    repos = evidence.get("repositories")
    if not isinstance(repos, dict):
        repos = {}
    exclusion_errors: list[str] = []
    excluded: dict[str, dict[str, Any]] = {}
    if exclusions_path.is_file():
        try:
            exclusion_data = _read_json(exclusions_path)
        except Exception as exc:
            exclusion_errors.append(f"exclusions unreadable: {type(exc).__name__}: {exc}")
            exclusion_data = {}
        if not isinstance(exclusion_data, dict) or exclusion_data.get("mode") != "peer_evolution_exclusions":
            exclusion_errors.append("invalid exclusions contract")
            exclusion_data = {}
        entries = exclusion_data.get("exclusions") if isinstance(exclusion_data, dict) else None
        if not isinstance(entries, list):
            exclusion_errors.append("exclusions list missing")
            entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                exclusion_errors.append("exclusion entry is not an object")
                continue
            repo = str(entry.get("repo") or "")
            if repo not in repos:
                exclusion_errors.append(f"unknown excluded repository: {repo}")
                continue
            if repo in excluded:
                exclusion_errors.append(f"duplicate exclusion: {repo}")
                continue
            if entry.get("status") != "excluded_unverified" or not str(entry.get("reason") or "").strip():
                exclusion_errors.append(f"{repo}: exclusion must be explicitly unverified with a reason")
                continue
            excluded[repo] = entry
    active_repos = [repo for repo in repos if repo not in excluded]
    repo_errors: list[str] = []
    if not 3 <= len(active_repos) <= 5:
        repo_errors.append(f"expected 3-5 active evolution repositories, got {len(active_repos)}")
    sample_errors: list[str] = []
    access_errors: list[str] = []
    source_errors: list[str] = []
    finding_errors: list[str] = []
    chain_errors: list[str] = []
    license_errors: list[str] = []
    observed_validations: list[dict[str, Any]] = []
    finding_artifacts: list[dict[str, Any]] = []
    chain_counts = {"confirmed": 0, "suspected": 0, "unverified": 0}
    if not 3 <= len(repos) <= 5:
        repo_errors.append(f"expected 3-5 repositories, got {len(repos)}")
    window = evidence.get("window") if isinstance(evidence.get("window"), dict) else {}
    seed = window.get("seed")
    if not isinstance(seed, int):
        sample_errors.append("sample seed missing")
        seed = 0
    try:
        duration = _parse_time(str(window.get("end"))) - _parse_time(str(window.get("start")))
        if not timedelta(days=89) <= duration <= timedelta(days=91):
            sample_errors.append("observation window is not approximately 90 days")
    except Exception:
        sample_errors.append("observation window timestamps invalid")
    created_at = _parse_time(str(evidence.get("created_at")))
    for repo, summary in repos.items():
        if not isinstance(summary, dict):
            repo_errors.append(f"{repo}: summary is not an object")
            continue
        head_sha = str(summary.get("head_sha") or "")
        if not SHA256_RE.fullmatch(head_sha):
            repo_errors.append(f"{repo}: head SHA missing")
        if summary.get("archived") is not False:
            repo_errors.append(f"{repo}: repository is archived or archive state is unknown")
        try:
            pushed = _parse_time(str(summary.get("pushed_at")))
            if not timedelta(0) <= created_at - pushed <= timedelta(days=90):
                repo_errors.append(f"{repo}: repository is stale or pushed_at is in the future")
        except Exception:
            repo_errors.append(f"{repo}: pushed_at invalid")
        if not str(summary.get("license") or "").strip():
            repo_errors.append(f"{repo}: license missing")
        relative = str(summary.get("raw_path") or "")
        try:
            raw = _read_json(_artifact_path(root, out_dir, relative))
        except Exception as exc:
            access_errors.append(f"{repo}: raw evidence unreadable: {type(exc).__name__}: {exc}")
            continue
        eligible = raw.get("eligible_commits")
        sampled = raw.get("sampled_commits")
        if not isinstance(eligible, list) or not isinstance(sampled, list):
            sample_errors.append(f"{repo}: commit collections missing")
            continue
        expected = [item["sha"] for item in select_commits(eligible, seed)]
        actual = [str(item.get("sha") or "") for item in sampled if isinstance(item, dict)]
        if actual != expected or actual != summary.get("sampled_commits"):
            sample_errors.append(f"{repo}: deterministic sample mismatch")
        if len(actual) != min(20, len(eligible)):
            sample_errors.append(f"{repo}: sample size mismatch")
        source_files = raw.get("source_files")
        if not isinstance(source_files, list) or not any(
            isinstance(item, dict) and item.get("excerpts") and not item.get("error")
            for item in source_files
        ):
            source_errors.append(f"{repo}: no fixed-head source excerpts")
        if repo in excluded:
            entry = excluded[repo]
            if eligible or summary.get("eligible_count") != 0:
                exclusion_errors.append(f"{repo}: only zero-commit repositories may be excluded")
            if entry.get("raw_path") != relative or entry.get("raw_sha256") != summary.get("raw_sha256"):
                exclusion_errors.append(f"{repo}: exclusion raw evidence binding mismatch")
            continue
        accessible = 0
        for commit in sampled:
            if not isinstance(commit, dict):
                access_errors.append(f"{repo}: sampled commit is not an object")
                continue
            has_external = bool(commit.get("pulls")) or bool(commit.get("check_runs")) or bool(commit.get("status"))
            if has_external and not any(commit.get("errors", {}).values()):
                accessible += 1
        if accessible == 0:
            access_errors.append(f"{repo}: no sampled commit has accessible PR/CI evidence")
        finding_path = findings_dir / FINDING_FILES.get(repo, "")
        if not finding_path.is_file():
            finding_errors.append(f"{repo}: findings file missing")
            continue
        try:
            finding = _read_json(finding_path)
        except Exception as exc:
            finding_errors.append(f"{repo}: findings invalid: {type(exc).__name__}: {exc}")
            continue
        finding_artifacts.append({
            "repo": repo,
            "path": str(finding_path),
            "sha256": _sha256_bytes(finding_path.read_bytes()),
        })
        finding_window = finding.get("window") if isinstance(finding.get("window"), dict) else {}
        if (
            finding.get("repo") != repo
            or finding.get("head_sha") != head_sha
            or finding.get("default_branch") != summary.get("default_branch")
            or finding.get("license") != summary.get("license")
            or finding_window.get("seed") != seed
            or set(finding_window.get("sampled_commits") or []) != set(actual)
        ):
            finding_errors.append(f"{repo}: findings do not bind to collected head/sample/license")
        implementations = finding.get("reusable_implementations")
        if not isinstance(implementations, list) or not implementations:
            finding_errors.append(f"{repo}: no reusable implementation analysis")
        else:
            for implementation in implementations:
                if not isinstance(implementation, dict) or not all(
                    str(implementation.get(field) or "").strip()
                    for field in ("id", "path", "problem", "adaptation", "risk", "alternative")
                ):
                    finding_errors.append(f"{repo}: incomplete reusable implementation")
                    continue
                validation = implementation.get("local_validation")
                if isinstance(validation, dict) and validation.get("status") == "observed":
                    evidence_files = validation.get("evidence")
                    valid = isinstance(evidence_files, list) and bool(evidence_files)
                    for value in evidence_files or []:
                        path = (root / str(value)).resolve()
                        if not path.is_relative_to(root) or not path.is_file():
                            valid = False
                    if valid and str(validation.get("command") or "").strip() and str(validation.get("result") or "").strip():
                        observed_validations.append({"repo": repo, "implementation": implementation.get("id"), "validation": validation})
                    else:
                        finding_errors.append(f"{repo}: observed local validation lacks command/result/evidence")
        chains = finding.get("pitfall_chains")
        if not isinstance(chains, list) or not chains:
            finding_errors.append(f"{repo}: no pitfall-chain review")
        else:
            confirmed = 0
            for chain in chains:
                if not isinstance(chain, dict):
                    finding_errors.append(f"{repo}: pitfall chain is not an object")
                    continue
                status = str(chain.get("status") or "")
                if status not in chain_counts:
                    finding_errors.append(f"{repo}: invalid pitfall status {status}")
                    continue
                chain_counts[status] += 1
                if status == "confirmed":
                    confirmed += 1
                    errors = _validate_chain(repo, chain)
                    if errors:
                        chain_errors.extend(f"{repo}/{chain.get('id')}: {error}" for error in errors)
            if confirmed == 0:
                chain_errors.append(f"{repo}: no confirmed pitfall chain")
        conclusions = finding.get("conclusions") if isinstance(finding.get("conclusions"), dict) else {}
        if summary.get("license") in COPYLEFT_LICENSES and conclusions.get("direct_reuse"):
            license_errors.append(f"{repo}: copyleft direct code reuse is not justified for this MIT project")
    if chain_counts["confirmed"] < 3:
        chain_errors.append(f"expected at least 3 confirmed pitfall chains across active repositories, got {chain_counts['confirmed']}")
    add("repository_activity", repo_errors, {"repositories": len(repos), "active_repositories": len(active_repos)})
    add("deterministic_sample", sample_errors, {"seed": seed, "window": window})
    add("external_evidence_access", access_errors, {"required": "at least one accessible PR/CI record per active repository"})
    add("fixed_head_source", source_errors, {"required": "source excerpts at the recorded head"})
    add("findings_binding", finding_errors, {"confirmed": chain_counts["confirmed"], "suspected": chain_counts["suspected"], "unverified": chain_counts["unverified"]})
    add("confirmed_pitfall_chains", chain_errors, {"counts": chain_counts})
    add("exclusion_boundary", exclusion_errors, {"excluded": {repo: entry.get("reason") for repo, entry in excluded.items()}})
    add("license_boundary", license_errors, {"project_license": "MIT", "copyleft_licenses": sorted(COPYLEFT_LICENSES)})
    add("measured_reuse", [] if observed_validations else ["no observed local validation"], {"validations": observed_validations})
    passed = all(check["status"] == "passed" for check in checks)
    checklist_bytes = json.dumps(checks, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    report = {
        "schema_version": 1,
        "mode": "peer_evolution_research_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "evidence_path": str(evidence_path),
        "evidence_sha256": _sha256_bytes(evidence_path.read_bytes()),
        "exclusions_path": str(exclusions_path),
        "exclusions_sha256": _sha256_bytes(exclusions_path.read_bytes()) if exclusions_path.is_file() else None,
        "findings_dir": str(findings_dir),
        "findings_evidence": finding_artifacts,
        "status": "passed" if passed else "failed",
        "passed": passed,
        "checks": checks,
        "checklist_sha256": _sha256_bytes(checklist_bytes),
        "summary": {
            "checks_total": len(checks),
            "passed": sum(check["status"] == "passed" for check in checks),
            "failed": sum(check["status"] == "failed" for check in checks),
            "repositories": len(repos),
            "active_repositories": len(active_repos),
            "excluded_repositories": sorted(excluded),
            "pitfall_chains": chain_counts,
            "observed_local_validations": len(observed_validations),
        },
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "report_path": str(output),
    }
    if write_report:
        _write_json(output, report)
    return report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="采集或审计同类项目版本演进证据")
    subparsers = parser.add_subparsers(dest="command", required=True)
    collect = subparsers.add_parser("collect", help="采集固定窗口 GitHub 原始证据")
    collect.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    collect.add_argument("--start", default=DEFAULT_START)
    collect.add_argument("--end", default=DEFAULT_END)
    collect.add_argument("--seed", type=int, default=DEFAULT_SEED)
    audit = subparsers.add_parser("audit", help="审计原始证据、研究结论与本地复用验证")
    audit.add_argument("--root", default=str(ROOT))
    audit.add_argument("--evidence", default=str(DEFAULT_OUT_DIR / "evidence.json"))
    audit.add_argument("--findings", default=str(DEFAULT_OUT_DIR / "findings"))
    audit.add_argument("--exclusions", default=str(DEFAULT_EXCLUSIONS))
    audit.add_argument("--out", default=str(DEFAULT_OUT_DIR / "research_audit.json"))
    args = parser.parse_args(argv)
    try:
        if args.command == "collect":
            collect_evidence(args.out_dir, start=args.start, end=args.end, seed=args.seed)
            return 0
        report = audit_research(
            args.root,
            evidence_path=args.evidence,
            findings_dir=args.findings,
            exclusions_path=args.exclusions,
            out_path=args.out,
        )
        print(json.dumps({
            "status": report["status"],
            "summary": report["summary"],
            "report_path": report["report_path"],
            "wall_ms": report["wall_ms"],
        }, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
