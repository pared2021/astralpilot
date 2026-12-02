"""只读预检用户真实截图批次；不连接游戏、不发送输入、不写语料。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.image_hash import perceptual_hash  # noqa: E402
from scripts import capture_real_checklist  # noqa: E402

DEFAULT_CHECKLIST = capture_real_checklist.DEFAULT_CHECKLIST
DEFAULT_REGISTRY = ROOT / "data/user_provided_real"
DEFAULT_IMPORT_ROOT = ROOT / "data/user_screenshot_imports"
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
WINDOW_MODES = {"fullscreen", "borderless", "windowed", "unknown"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_absolute(path: str | Path) -> Path:
    absolute = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
    current = absolute
    while True:
        if current.is_symlink():
            raise ValueError(f"路径不能包含符号链接：{current}")
        if current.parent == current:
            return absolute
        current = current.parent


def _timestamp(value: Any, field: str, errors: list[str]) -> str:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timestamp must include timezone")
    except ValueError:
        errors.append(f"{field} 必须是带时区的 ISO 时间")
        return text
    return parsed.isoformat()


def _phash_groups(hashes: list[int]) -> tuple[list[list[int]], list[list[int]]]:
    parents = list(range(len(hashes)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    pairs: list[list[int]] = []
    for left in range(len(hashes)):
        for right in range(left + 1, len(hashes)):
            if (hashes[left] ^ hashes[right]).bit_count() <= 5:
                union(left, right)
                pairs.append([left, right])
    grouped: dict[int, list[int]] = {}
    for index in range(len(hashes)):
        grouped.setdefault(find(index), []).append(index)
    return list(grouped.values()), pairs


def _duplicate_batch_ids(manifest_path: Path, batch_id: str, registry_root: Path) -> list[str]:
    if not registry_root.is_dir() or not manifest_path.resolve().is_relative_to(registry_root.resolve()):
        return []
    duplicates: list[str] = []
    for path in sorted(registry_root.rglob("batch_manifest.json")):
        if path.resolve() == manifest_path.resolve():
            continue
        try:
            data = _read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("batch_id") == batch_id:
            duplicates.append(str(path.resolve()))
    return duplicates


def _import_plan(root: Path, batch_id: str, frames: list[dict[str, Any]], import_root: Path) -> list[dict[str, Any]]:
    by_label: dict[str, list[dict[str, Any]]] = {}
    for frame in frames:
        by_label.setdefault(str(frame["label"]), []).append(frame)
    plan: list[dict[str, Any]] = []
    for label in sorted(by_label):
        selected = by_label[label]
        target = import_root / batch_id / label
        command = [
            sys.executable,
            str(ROOT / "scripts/import_user_screenshots.py"),
            "--user-provided-real",
            "--label", label,
            "--provenance", f"user batch {batch_id}; session {selected[0]['session_id']}",
            "--corpus-dir", str(target / "corpus"),
            "--jsonl", str(target / "labels.jsonl"),
            "--dataset-dir", str(target / "dataset"),
            "--out-report", str(target / "import_report.json"),
        ]
        for frame in selected:
            command.extend(["--image", str(frame["path"])])
        plan.append({
            "label": label,
            "images": len(selected),
            "command": command,
            "expected_report": str(target / "import_report.json"),
        })
    return plan


def preflight_user_screenshot_batch(
    manifest_path: str | Path,
    *,
    checklist_path: str | Path = DEFAULT_CHECKLIST,
    registry_root: str | Path = DEFAULT_REGISTRY,
    import_root: str | Path = DEFAULT_IMPORT_ROOT,
) -> dict[str, Any]:
    started = time.perf_counter()
    errors: list[str] = []
    warnings: list[str] = []
    frames: list[dict[str, Any]] = []
    manifest_file = _safe_absolute(manifest_path)
    registry = _safe_absolute(registry_root)
    imports = _safe_absolute(import_root)
    if not manifest_file.is_file():
        raise FileNotFoundError(f"批次 manifest 不存在：{manifest_file}")
    data = _read_json(manifest_file)
    if not isinstance(data, dict):
        raise ValueError("批次 manifest 顶层必须是对象")
    if data.get("schema_version") != 1 or data.get("mode") != "user_screenshot_batch":
        errors.append("批次 manifest schema/mode 无效")
    if data.get("example_only") is True:
        errors.append("example_only 批次不能导入")

    batch_id = str(data.get("batch_id") or "").strip()
    session_id = str(data.get("session_id") or "").strip()
    if not ID_PATTERN.fullmatch(batch_id):
        errors.append("batch_id 非法")
    if not ID_PATTERN.fullmatch(session_id):
        errors.append("session_id 非法")
    if batch_id:
        errors.extend(f"batch_id 与其他 manifest 重复：{path}" for path in _duplicate_batch_ids(manifest_file, batch_id, registry))
    if data.get("material_type") != "real":
        errors.append("真实导入只接受 material_type=real")
    if data.get("user_attested_real") is not True:
        errors.append("缺少 user_attested_real=true")
    if data.get("capture_type") != "screenshot":
        errors.append("本轮只支持 capture_type=screenshot")
    collected_at = _timestamp(data.get("collected_at"), "collected_at", errors)
    game_version = str(data.get("game_version") or "").strip()
    if not game_version:
        errors.append("game_version 缺失")
    license_name = str(data.get("license") or "").strip()
    privacy = str(data.get("privacy") or "").strip()
    upload_allowed = data.get("upload_allowed")
    if not license_name:
        errors.append("license 缺失")
    if privacy not in {"public", "local_only", "contains_account_info"}:
        errors.append("privacy 必须是 public/local_only/contains_account_info")
    if not isinstance(upload_allowed, bool):
        errors.append("upload_allowed 必须是布尔值")
    elif upload_allowed and privacy == "contains_account_info":
        errors.append("含账号信息的截图不允许上传")

    source = data.get("source")
    if not isinstance(source, dict):
        errors.append("source 必须是对象")
        source = {}
    for field in ("collector", "method", "task_intent"):
        if not str(source.get(field) or "").strip():
            errors.append(f"source.{field} 缺失")

    environment = data.get("environment")
    if not isinstance(environment, dict):
        errors.append("environment 必须是对象")
        environment = {}
    windows_version = str(environment.get("windows_version") or "").strip()
    dpi = environment.get("dpi")
    hdr = environment.get("hdr")
    window_mode = str(environment.get("window_mode") or "").strip()
    resolution = environment.get("resolution")
    fps = environment.get("fps")
    if not windows_version:
        errors.append("environment.windows_version 缺失")
    if not isinstance(dpi, int) or isinstance(dpi, bool) or dpi <= 0:
        errors.append("environment.dpi 必须是正整数")
    if not isinstance(hdr, bool):
        errors.append("environment.hdr 必须是布尔值")
    if window_mode not in WINDOW_MODES:
        errors.append("environment.window_mode 无效")
    if (
        not isinstance(resolution, list)
        or len(resolution) != 2
        or any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in resolution)
    ):
        errors.append("environment.resolution 必须是两个正整数")
    if fps is not None and (not isinstance(fps, (int, float)) or isinstance(fps, bool) or fps <= 0):
        errors.append("environment.fps 必须为正数或 null")

    annotators = data.get("annotators")
    if (
        not isinstance(annotators, list)
        or len({str(item).strip() for item in annotators if str(item).strip()}) < 2
    ):
        errors.append("真实批次至少需要两名不同 annotator")
        annotators = []
    else:
        annotators = sorted({str(item).strip() for item in annotators if str(item).strip()})
    disagreements = data.get("disagreements")
    if not isinstance(disagreements, list):
        errors.append("disagreements 必须是列表")
        disagreements = []
    for index, item in enumerate(disagreements):
        if (
            not isinstance(item, dict)
            or item.get("resolved") is not True
            or not str(item.get("resolution") or "").strip()
        ):
            errors.append(f"disagreements[{index}] 未解决或缺少 resolution")

    allowed_labels = {item["label"] for item in capture_real_checklist.load_checklist(checklist_path)}
    raw_frames = data.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        errors.append("frames 必须为非空列表")
        raw_frames = []
    seen_paths: set[Path] = set()
    seen_hashes: set[str] = set()
    computed_disagreements: list[dict[str, Any]] = []
    root = manifest_file.parent
    for index, item in enumerate(raw_frames):
        if not isinstance(item, dict):
            errors.append(f"frames[{index}] 必须是对象")
            continue
        relative = str(item.get("path") or "").strip()
        label = str(item.get("label") or "").strip()
        if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
            errors.append(f"frames[{index}].path 必须是批次内相对路径")
            continue
        try:
            path = _safe_absolute(root / relative)
        except ValueError as exc:
            errors.append(f"frames[{index}]: {exc}")
            continue
        if not path.resolve().is_relative_to(root.resolve()):
            errors.append(f"frames[{index}].path 越出批次目录")
            continue
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            errors.append(f"frames[{index}] 不是支持的截图格式")
            continue
        if path in seen_paths:
            errors.append(f"frames[{index}].path 重复")
            continue
        seen_paths.add(path)
        if label not in allowed_labels:
            errors.append(f"frames[{index}].label 不在采集清单白名单：{label}")
        captured_at = _timestamp(item.get("captured_at"), f"frames[{index}].captured_at", errors)
        annotations = item.get("annotations")
        if not isinstance(annotations, list):
            errors.append(f"frames[{index}].annotations 必须是列表")
            annotations = []
        normalized_annotations: list[dict[str, str]] = []
        for annotation in annotations:
            if not isinstance(annotation, dict):
                errors.append(f"frames[{index}] 标注不是对象")
                continue
            annotator = str(annotation.get("annotator") or "").strip()
            annotated_label = str(annotation.get("label") or "").strip()
            if annotator not in annotators or not annotated_label:
                errors.append(f"frames[{index}] 标注者或标签无效")
                continue
            normalized_annotations.append({"annotator": annotator, "label": annotated_label})
        if len({entry["annotator"] for entry in normalized_annotations}) < 2:
            errors.append(f"frames[{index}] 至少需要两名独立标注者")
        annotation_labels = {entry["label"] for entry in normalized_annotations}
        if len(annotation_labels) != 1 or label not in annotation_labels:
            computed_disagreements.append({
                "frame": relative,
                "labels": sorted(annotation_labels),
                "resolved": False,
            })
            errors.append(f"frames[{index}] 标注不一致或与 frame.label 不一致")
        if not path.is_file():
            errors.append(f"frames[{index}] 文件不存在：{path}")
            continue
        source_bytes = path.read_bytes()
        digest = hashlib.sha256(source_bytes).hexdigest()
        if digest in seen_hashes:
            errors.append(f"frames[{index}] 原始文件哈希重复")
        seen_hashes.add(digest)
        expected_digest = str(item.get("sha256") or "").lower()
        if expected_digest and expected_digest != digest:
            errors.append(f"frames[{index}] sha256 与文件不一致")
        image = cv2.imdecode(np.frombuffer(source_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            errors.append(f"frames[{index}] 图片无法解码")
            continue
        height, width = image.shape[:2]
        phash = perceptual_hash(image)
        if phash is None:
            errors.append(f"frames[{index}] pHash 计算失败")
            continue
        if not expected_digest:
            warnings.append(f"frames[{index}] 未提供 sha256，已由预检器计算")
        frames.append({
            "path": str(path.resolve()),
            "relative_path": relative,
            "label": label,
            "session_id": session_id,
            "captured_at": captured_at,
            "annotations": normalized_annotations,
            "sha256": digest,
            "width": width,
            "height": height,
            "phash": f"{phash:016x}",
            "phash_value": phash,
        })

    groups: list[list[int]] = []
    near_pairs: list[list[int]] = []
    if frames:
        groups, near_pairs = _phash_groups([frame["phash_value"] for frame in frames])
    for frame in frames:
        frame.pop("phash_value", None)
    ready = not errors
    report = {
        "schema_version": 1,
        "mode": "user_screenshot_batch_preflight",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(manifest_file.resolve()),
        "manifest_sha256": _sha256(manifest_file),
        "batch_id": batch_id,
        "session_id": session_id,
        "material_type": data.get("material_type"),
        "collected_at": collected_at,
        "game_version": game_version,
        "environment": {
            "windows_version": windows_version,
            "dpi": dpi,
            "hdr": hdr,
            "window_mode": window_mode,
            "resolution": resolution,
            "fps": fps,
        },
        "source": source,
        "license": license_name,
        "privacy": privacy,
        "upload_allowed": upload_allowed,
        "annotators": annotators,
        "disagreements": disagreements,
        "computed_disagreements": computed_disagreements,
        "frames": frames,
        "frames_seen": len(raw_frames),
        "frames_valid": len(frames),
        "phash_group_count": len(groups),
        "phash_groups": [[frames[index]["relative_path"] for index in group] for group in groups],
        "near_duplicate_pairs": [
            [frames[left]["relative_path"], frames[right]["relative_path"]]
            for left, right in near_pairs
        ],
        "errors": errors,
        "warnings": warnings,
        "ready_for_real_import": ready,
        "coverage_ready": False,
        "coverage_reason": "需要另一个独立 session/batch 的同标签样本，导入后由覆盖审计判定",
        "import_root": str(imports.resolve()),
        "import_plan": _import_plan(ROOT, batch_id, frames, imports) if ready else [],
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
        "game_window_connected": False,
        "corpus_created": False,
        "model_trained": False,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    return report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="只读预检用户真实截图批次；不连接游戏、不发送输入")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--checklist", default=DEFAULT_CHECKLIST)
    parser.add_argument("--registry-root", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--import-root", default=str(DEFAULT_IMPORT_ROOT))
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        report = preflight_user_screenshot_batch(
            args.manifest,
            checklist_path=args.checklist,
            registry_root=args.registry_root,
            import_root=args.import_root,
        )
        output = _safe_absolute(args.out)
        capture_real_checklist.write_report(output, report)
        report["report_path"] = str(output)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ready_for_real_import"] else 1
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
