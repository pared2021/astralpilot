"""证据入库范围与隐私预检（只读）。

为什么需要它：入库决策的对象不是"账本绑定了哪些文件"，而是"被 .gitignore 挡住的
整个目录里到底有什么"。第 38 轮按绑定统计得到 9.29 MB，但同一批目录里未被绑定的
内容可能多出几个数量级，并且包含截图与模型权重——契约明确禁止未经授权上传含账号
信息的截图，禁止把大文件直接提交到普通 Git 历史。在决定是否入库之前，必须先把
范围、类型、大文件与敏感内容命中情况测出来。

本脚本只读取与计数，绝不把命中内容写入输出：只输出模式名称与次数，不输出任何
匹配到的值；图片只读前 8 个字节用于识别格式，不解码、不上传。

email 命中区分两类：email（全部 email 形状串）与 email_non_reserved（域名不在
文档/保留域名白名单内的数量）。后者才是需要人工复核的候选，前者多数是测试夹具。

--redact 脱敏模式：逐文件明细（findings）、截图样例与命中样例路径全部移除，只保留
聚合数字、目录前缀与大文件资产路径，并附带对"输出自身残留路径"的模式扫描计数。
原因：完整明细会列出被忽略目录下的全部文件名，其中包含凭据命名的文件与含长数字
串的缓存/时间戳目录名；把这份清单公开，等于在建议"暂不入库"的同一轮里公开库存。

退出码：0 未发现需要人工复核的项；1 存在图片、大文件或敏感模式命中；2 材料不可读。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCOPE = "data/reports"
DEFAULT_MAX_READ_BYTES = 4 * 1024 * 1024
DEFAULT_READ_BUDGET_BYTES = 256 * 1024 * 1024
DEFAULT_LARGE_FILE_BYTES = 100 * 1024 * 1024
SAMPLE_LIMIT = 20
TOP_LEVEL_LIMIT = 15

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tiff"})
IMAGE_MAGIC = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"BM",
)
TEXT_EXTENSIONS = frozenset({
    ".json", ".jsonl", ".log", ".txt", ".md", ".py", ".toml", ".yaml", ".yml",
    ".csv", ".xml", ".ini", ".cfg", ".lock", ".tag", ".bak",
})

CREDENTIAL_PATTERN = re.compile(
    r"(?i)(password|passwd|secret|api[_-]?key|authorization|bearer|private[_-]?key"
    r"|access[_-]?token|refresh[_-]?token)"
)
IDENTITY_PATTERN = re.compile(
    r"(?i)(uid|account|账号|通行证|角色名|区服|服务器|player[_-]?id|角色id)"
)
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LONG_DIGIT_PATTERN = re.compile(r"\b\d{12,}\b")
GUIDE_PATTERN = re.compile(r"(?i)guide")

EMAIL_RESERVED_DOMAINS = frozenset({
    "example.invalid", "example.com", "example.org", "example.net",
    "users.noreply.github.com", "localhost", "invalid", "test",
})

PATTERN_NAMES = (
    "credential_keyword",
    "identity_keyword",
    "email",
    "email_non_reserved",
    "long_digit_run",
)

PATH_SCAN_PATTERNS = (
    ("email", EMAIL_PATTERN),
    ("long_digit_run", LONG_DIGIT_PATTERN),
    ("identity_keyword", IDENTITY_PATTERN),
    ("credential_keyword", CREDENTIAL_PATTERN),
)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def _list_files(root: Path, *args: str) -> list[str]:
    result = _git(root, "ls-files", *args)
    if result.returncode != 0:
        raise OSError(result.stderr.decode("utf-8", "replace").strip() or "git ls-files failed")
    return [line for line in result.stdout.decode("utf-8", "replace").splitlines() if line.strip()]


def _classify(path: Path, head: bytes) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS or any(head.startswith(magic) for magic in IMAGE_MAGIC):
        return "image"
    if b"\x00" in head:
        return "binary"
    if suffix in TEXT_EXTENSIONS or suffix == "":
        return "text"
    return "binary"


def _scan_text(data: str) -> dict[str, int]:
    emails = EMAIL_PATTERN.findall(data)
    non_reserved = sum(
        1 for item in emails if item.rsplit("@", 1)[-1].lower() not in EMAIL_RESERVED_DOMAINS
    )
    return {
        "credential_keyword": len(CREDENTIAL_PATTERN.findall(data)),
        "identity_keyword": len(IDENTITY_PATTERN.findall(data)),
        "email": len(emails),
        "email_non_reserved": non_reserved,
        "long_digit_run": len(LONG_DIGIT_PATTERN.findall(data)),
    }


def _scan_paths(paths: list[str]) -> dict[str, int]:
    """对路径字符串做模式扫描，只返回计数，绝不返回命中内容。"""
    return {
        name: sum(1 for item in paths if pattern.search(item))
        for name, pattern in PATH_SCAN_PATTERNS
    }


def _identity_hits_excluding_guide(paths: list[str]) -> int:
    """identity_keyword 会把 guide 误判为 uid；剔除 guide 后重新计数。"""
    return sum(1 for item in paths if IDENTITY_PATTERN.search(GUIDE_PATTERN.sub("", item)))


def _is_directory_prefix(prefix: str, paths: list[str]) -> bool:
    """前缀只有在确实覆盖其下文件时才是目录；否则它本身就是某个文件名。"""
    marker = prefix + "/"
    return any(item.startswith(marker) for item in paths)


def _collect_output_paths(report: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for item in report.get("summary", {}).values():
        for entry in item.get("top_level_bytes", []):
            paths.append(entry["prefix"])
        for entry in item.get("large_files", []):
            paths.append(entry["path"])
    return paths


def _relative_posix(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def audit(
    root: Path,
    scope: str = DEFAULT_SCOPE,
    max_read_bytes: int = DEFAULT_MAX_READ_BYTES,
    read_budget_bytes: int = DEFAULT_READ_BUDGET_BYTES,
    large_file_bytes: int = DEFAULT_LARGE_FILE_BYTES,
    exclude: tuple[str, ...] = (),
) -> dict[str, Any]:
    excluded = set(exclude)
    tracked = [item for item in _list_files(root) if item not in excluded]
    ignored_all = [
        item
        for item in _list_files(root, "--others", "--ignored", "--exclude-standard")
        if item not in excluded
    ]
    ignored = [item for item in ignored_all if item.startswith(scope)]

    groups = {"tracked": tracked, "ignored_in_scope": ignored}
    summary: dict[str, Any] = {}
    findings: list[dict[str, Any]] = []
    budget_left = read_budget_bytes
    budget_exhausted = False

    for group_name, paths in groups.items():
        kind_counts: dict[str, int] = {"image": 0, "text": 0, "binary": 0, "missing": 0}
        kind_bytes: dict[str, int] = {"image": 0, "text": 0, "binary": 0, "missing": 0}
        scanned_text_files = 0
        scanned_text_bytes = 0
        hits_files = 0
        non_reserved_email_files = 0
        large_files: list[dict[str, Any]] = []
        image_samples: list[str] = []
        hit_samples: list[dict[str, Any]] = []
        prefix_bytes: Counter[str] = Counter()
        prefix_files: Counter[str] = Counter()

        for relative in paths:
            path = root / relative
            if not path.is_file():
                kind_counts["missing"] += 1
                continue
            size = path.stat().st_size
            try:
                with path.open("rb") as handle:
                    head = handle.read(8)
            except OSError:
                kind_counts["missing"] += 1
                continue
            kind = _classify(path, head)
            kind_counts[kind] += 1
            kind_bytes[kind] += size
            prefix = "/".join(relative.split("/")[:3])
            prefix_bytes[prefix] += size
            prefix_files[prefix] += 1
            if kind == "image" and len(image_samples) < SAMPLE_LIMIT:
                image_samples.append(relative)
            if size > large_file_bytes and len(large_files) < SAMPLE_LIMIT:
                large_files.append({"path": relative, "bytes": size})

            entry: dict[str, Any] = {
                "group": group_name,
                "path": relative,
                "kind": kind,
                "bytes": size,
                "exceeds_large_file_threshold": size > large_file_bytes,
            }
            if kind == "text":
                read_size = min(size, max_read_bytes)
                if read_size > budget_left:
                    budget_exhausted = True
                    entry["text_scanned"] = False
                else:
                    budget_left -= read_size
                    try:
                        with path.open("rb") as handle:
                            raw = handle.read(read_size)
                        data = raw.decode("utf-8", "replace")
                    except OSError:
                        entry["text_scanned"] = False
                        findings.append(entry)
                        continue
                    counts = _scan_text(data)
                    scanned_text_files += 1
                    scanned_text_bytes += read_size
                    entry["text_scanned"] = True
                    entry["truncated"] = read_size < size
                    entry["pattern_counts"] = counts
                    if any(value > 0 for value in counts.values()):
                        hits_files += 1
                        if len(hit_samples) < SAMPLE_LIMIT:
                            hit_samples.append({
                                "path": relative,
                                "bytes": size,
                                "pattern_counts": counts,
                            })
                    if counts["email_non_reserved"] > 0:
                        non_reserved_email_files += 1
            findings.append(entry)

        top_level = sorted(
            (
                {"prefix": prefix, "bytes": prefix_bytes[prefix], "files": prefix_files[prefix]}
                for prefix in prefix_bytes
            ),
            key=lambda item: (-item["bytes"], item["prefix"]),
        )[:TOP_LEVEL_LIMIT]

        summary[group_name] = {
            "files": len(paths),
            "kind_counts": kind_counts,
            "kind_bytes": kind_bytes,
            "scanned_text_files": scanned_text_files,
            "scanned_text_bytes": scanned_text_bytes,
            "text_files_with_pattern_hits": hits_files,
            "files_with_non_reserved_email": non_reserved_email_files,
            "large_files": large_files,
            "image_samples": image_samples,
            "hit_samples": hit_samples,
            "top_level_bytes": top_level,
        }

    needs_review = (
        summary["tracked"]["kind_counts"]["image"]
        + summary["ignored_in_scope"]["kind_counts"]["image"]
        + summary["tracked"]["text_files_with_pattern_hits"]
        + summary["ignored_in_scope"]["text_files_with_pattern_hits"]
        + len(summary["tracked"]["large_files"])
        + len(summary["ignored_in_scope"]["large_files"])
    )
    return {
        "schema_version": 1,
        "mode": "objective_evidence_intake_readiness_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "scope": scope,
        "max_read_bytes": max_read_bytes,
        "read_budget_bytes": read_budget_bytes,
        "large_file_bytes": large_file_bytes,
        "read_budget_exhausted": budget_exhausted,
        "excluded_paths": sorted(excluded),
        "ignored_files_outside_scope": len(ignored_all) - len(ignored),
        "summary": summary,
        "needs_review_total": needs_review,
        "findings": findings,
        "note": (
            "只输出模式名称与命中次数，不输出任何匹配到的值；图片只读前 8 个字节识别格式，"
            "不解码、不上传。命中是复核候选，不等于确认泄露。"
            "email_non_reserved 指域名不在文档/保留域名白名单内的 email 形状串数量。"
        ),
    }


def redact(report: dict[str, Any]) -> dict[str, Any]:
    """生成可发布的脱敏输出：去掉逐文件明细与样例路径，保留聚合计数。

    脱敏后仍会公开两类路径：目录前缀（top_level_bytes）与大文件资产路径
    （large_files）。这两类是入库决策真正需要的对象，因此保留，但会对它们再做
    一次模式扫描并把计数写进 redaction.output_path_scan，供复核。
    """
    redacted = {key: value for key, value in report.items() if key != "findings"}

    all_paths = [finding["path"] for finding in report["findings"]]
    dropped_top_level = 0
    summary: dict[str, Any] = {}
    for group_name, item in report["summary"].items():
        entry = dict(item)
        entry["image_samples_count"] = len(item.get("image_samples", []))
        entry["hit_samples_count"] = len(item.get("hit_samples", []))
        entry.pop("image_samples", None)
        entry.pop("hit_samples", None)
        kept_prefixes = []
        for candidate in item.get("top_level_bytes", []):
            if _is_directory_prefix(candidate["prefix"], all_paths):
                kept_prefixes.append(candidate)
            else:
                dropped_top_level += 1
        entry["top_level_bytes"] = kept_prefixes
        summary[group_name] = entry
    redacted["summary"] = summary

    pattern_totals: dict[str, dict[str, int]] = {}
    coverage: dict[str, dict[str, int]] = {}
    for group_name in report["summary"]:
        totals = {name: 0 for name in PATTERN_NAMES}
        truncated = 0
        not_scanned = 0
        for finding in report["findings"]:
            if finding["group"] != group_name:
                continue
            if finding.get("truncated") is True:
                truncated += 1
            if finding.get("text_scanned") is False:
                not_scanned += 1
            for name, value in (finding.get("pattern_counts") or {}).items():
                totals[name] = totals.get(name, 0) + value
        pattern_totals[group_name] = totals
        coverage[group_name] = {
            "text_files_truncated": truncated,
            "text_files_not_scanned": not_scanned,
        }
    redacted["pattern_totals"] = pattern_totals
    redacted["coverage"] = coverage

    paths = _collect_output_paths(redacted)
    redacted["redaction"] = {
        "redacted": True,
        "removed_fields": [
            "findings",
            "summary.*.image_samples",
            "summary.*.hit_samples",
        ],
        "kept_path_fields": [
            "summary.*.top_level_bytes[].prefix",
            "summary.*.large_files[].path",
        ],
        "dropped_top_level_entries": dropped_top_level,
        "output_path_count": len(paths),
        "output_path_scan": _scan_paths(paths),
        "identity_hits_excluding_guide": _identity_hits_excluding_guide(paths),
        "note": (
            "脱敏模式只保留聚合数字、目录前缀与大文件资产路径；逐文件明细、截图样例与"
            "命中样例路径全部移除。output_path_scan 只输出计数，不输出任何匹配值。"
            "identity_keyword 会把 guide 误判为 uid，因此额外给出剔除 guide 后的命中数。"
            "top_level_bytes 只保留确认为目录的前缀；前缀本身就是文件名时丢弃并计入"
            "dropped_top_level_entries，否则脱敏输出仍会泄露文件名。"
            "coverage 中的截断/未扫描文件数说明文本模式计数是下界。"
        ),
    }
    return redacted


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="只读预检：证据入库范围、大文件与敏感内容命中")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--scope", default=DEFAULT_SCOPE)
    parser.add_argument("--out", default=None)
    parser.add_argument("--max-read-bytes", type=int, default=DEFAULT_MAX_READ_BYTES)
    parser.add_argument("--read-budget-bytes", type=int, default=DEFAULT_READ_BUDGET_BYTES)
    parser.add_argument("--large-file-bytes", type=int, default=DEFAULT_LARGE_FILE_BYTES)
    parser.add_argument("--redact", action="store_true", help="输出可发布脱敏版本")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATH",
        help="从统计中排除的仓库相对路径，可重复；用于排除本工具自身的历史输出",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    exclude = list(args.exclude)
    if args.out:
        own = _relative_posix(root, Path(args.out))
        if own is not None and own not in exclude:
            exclude.append(own)
    try:
        report = audit(
            root,
            scope=args.scope,
            max_read_bytes=args.max_read_bytes,
            read_budget_bytes=args.read_budget_bytes,
            large_file_bytes=args.large_file_bytes,
            exclude=tuple(exclude),
        )
    except (OSError, ValueError) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

    if args.redact:
        report = redact(report)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("mode=objective_evidence_intake_readiness_audit")
        print(f"scope={report['scope']}")
        print(f"redacted={bool(args.redact)}")
        print(f"excluded_paths={len(report['excluded_paths'])}")
        print(f"read_budget_exhausted={report['read_budget_exhausted']}")
        print(f"ignored_files_outside_scope={report['ignored_files_outside_scope']}")
        for group_name, item in report["summary"].items():
            print(f"group={group_name} files={item['files']}")
            for kind in ("image", "text", "binary", "missing"):
                print(f"  kind={kind} count={item['kind_counts'][kind]} bytes={item['kind_bytes'][kind]}")
            print(f"  scanned_text_files={item['scanned_text_files']} bytes={item['scanned_text_bytes']}")
            print(f"  text_files_with_pattern_hits={item['text_files_with_pattern_hits']}")
            print(f"  files_with_non_reserved_email={item['files_with_non_reserved_email']}")
            print(f"  large_files={len(item['large_files'])}")
        if args.redact:
            redaction = report["redaction"]
            print(f"output_path_count={redaction['output_path_count']}")
            for name, count in redaction["output_path_scan"].items():
                print(f"  output_path_scan pattern={name} hits={count}")
            print(f"  identity_hits_excluding_guide={redaction['identity_hits_excluding_guide']}")
        print(f"needs_review_total={report['needs_review_total']}")

    return 1 if report["needs_review_total"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
