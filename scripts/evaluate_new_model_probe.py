"""Evaluate a candidate UINet checkpoint on ledger-bound frozen real frames."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Sequence

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor  # noqa: E402

REAL_SOURCE_KINDS = {"window_capture", "offline_image"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reject_reparse_before_resolve(path: Path) -> None:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            break
        except OSError as exc:
            raise ValueError(f"无法检查路径组件：{current}") from exc
        attributes = getattr(info, "st_file_attributes", 0)
        if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError(f"路径链包含 reparse point：{current}")


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    if ".." in path.parts:
        raise ValueError(f"路径不得包含上级组件：{value}")
    if not path.is_absolute():
        path = root / path
    path = path.absolute()
    _reject_reparse_before_resolve(path)
    path = path.resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"路径越界：{value}")
    return path


def _parse_json_bytes(data: bytes, source: str | Path) -> dict[str, Any]:
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"不是有效 UTF-8 JSON：{source}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"JSON 顶层必须是对象：{source}")
    return payload


def _read_json(path: Path) -> dict[str, Any]:
    return _parse_json_bytes(path.read_bytes(), path)


def _load_ledger_record(root: Path, ledger_path: str | Path, round_id: str) -> tuple[dict[str, Any], str]:
    ledger = _resolve(root, ledger_path)
    ledger_bytes = ledger.read_bytes()
    ledger_hash = hashlib.sha256(ledger_bytes).hexdigest()
    matches: list[dict[str, Any]] = []
    for line_number, line in enumerate(ledger_bytes.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"账本第 {line_number} 行不是有效 JSON：{exc.msg}") from exc
        if isinstance(record, dict) and record.get("round_id") == round_id:
            matches.append(record)
    if len(matches) != 1:
        raise ValueError(f"账本中 round_id 记录数必须为 1：{round_id}")
    record = matches[0]
    if record.get("record_type") != "round" or record.get("result") != "passed":
        raise ValueError(f"轮次记录未通过或类型错误：{round_id}")
    return record, ledger_hash


def _ledger_artifact(root: Path, record: dict[str, Any], relative: str) -> tuple[Path, bytes]:
    if not isinstance(relative, str) or not relative:
        raise ValueError("trust artifact 路径为空")
    matches = [item for item in record.get("artifacts", []) if isinstance(item, dict) and item.get("path") == relative]
    if len(matches) != 1:
        raise ValueError(f"trust artifact 未在轮次账本中唯一绑定：{relative}")
    path = _resolve(root, relative)
    if not path.is_file():
        raise FileNotFoundError(f"trust artifact 不存在：{path}")
    data = path.read_bytes()
    expected = matches[0].get("sha256")
    if re.fullmatch(r"[0-9a-f]{64}", str(expected)) is None or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"trust artifact 哈希与轮次账本不符：{relative}")
    return path, data


def _record_protected_paths(record: dict[str, Any]) -> list[str]:
    paths = {
        str(record.get(key))
        for key in ("report_path", "snapshot_manifest_path", "legacy_evidence_path", "elimination_record_path")
        if record.get(key)
    }
    paths.update(
        str(item.get("path"))
        for item in record.get("artifacts", [])
        if isinstance(item, dict) and item.get("path")
    )
    return sorted(paths)


def _verify_source_chain(root: Path, frame: dict[str, Any]) -> None:
    source_relative = frame.get("source_manifest")
    source_hash = frame.get("source_manifest_sha256")
    if not isinstance(source_relative, str) or re.fullmatch(r"[0-9a-f]{64}", str(source_hash)) is None:
        raise ValueError("冻结帧缺少 source_manifest/source_manifest_sha256")
    source_path = _resolve(root, source_relative)
    if not source_path.is_file():
        raise FileNotFoundError(f"原始来源 manifest 不存在：{source_path}")
    source_bytes = source_path.read_bytes()
    if hashlib.sha256(source_bytes).hexdigest() != source_hash:
        raise ValueError(f"原始来源 manifest 哈希不符：{source_relative}")
    source_payload = _parse_json_bytes(source_bytes, source_path)
    source_frames = source_payload.get("frames")
    if not isinstance(source_frames, list):
        raise ValueError(f"原始来源 manifest.frames 非法：{source_relative}")
    frame_path = _resolve(root, str(frame.get("path") or ""))
    matched = False
    for source_frame in source_frames:
        if not isinstance(source_frame, dict):
            continue
        source_frame_path = _resolve(root, str(source_frame.get("path") or ""))
        if (
            source_frame_path == frame_path
            and source_frame.get("sha256") == frame.get("sha256")
            and source_frame.get("label") == frame.get("label")
            and source_frame.get("source_kind") == frame.get("source_kind")
        ):
            matched = True
            break
    if not matched:
        raise ValueError(f"冻结帧未绑定原始来源记录：{frame.get('path')}")


def _verify_holdout(root: Path, holdout: Any) -> list[dict[str, Any]]:
    if not isinstance(holdout, list) or not holdout:
        raise ValueError("trust artifact.holdout 必须是非空列表")
    seen: set[tuple[str, str, str, str]] = set()
    seen_hashes: set[str] = set()
    for frame in holdout:
        if not isinstance(frame, dict):
            raise ValueError("trust artifact.holdout 条目必须是对象")
        label = str(frame.get("label") or "")
        source_kind = str(frame.get("source_kind") or "")
        frame_hash = str(frame.get("sha256") or "")
        if re.fullmatch(r"[A-Za-z0-9_-]+", label) is None or source_kind not in REAL_SOURCE_KINDS:
            raise ValueError("trust artifact.holdout label/source_kind 非法")
        if re.fullmatch(r"[0-9a-f]{64}", frame_hash) is None:
            raise ValueError("trust artifact.holdout sha256 非法")
        if frame_hash in seen_hashes:
            raise ValueError("trust artifact.holdout 存在同 SHA 别名帧")
        seen_hashes.add(frame_hash)
        _verify_source_chain(root, frame)
        frame_relative = _resolve(root, str(frame.get("path") or "")).relative_to(root).as_posix()
        key = (frame_relative, label, source_kind, frame_hash)
        if key in seen:
            raise ValueError("trust artifact.holdout 存在重复帧")
        seen.add(key)
    return holdout


def load_trust_context(
    *,
    root: str | Path = ROOT,
    ledger_path: str | Path = "data/reports/objective_rounds.jsonl",
    round_id: str,
    trust_artifact: str,
) -> dict[str, Any]:
    root_path = Path(root).resolve()
    record, ledger_hash = _load_ledger_record(root_path, ledger_path, round_id)
    trust_path, trust_bytes = _ledger_artifact(root_path, record, trust_artifact)
    payload = _parse_json_bytes(trust_bytes, trust_path)
    if payload.get("schema_version") != 1 or payload.get("round_id") != round_id:
        raise ValueError("trust artifact schema/round_id 不匹配")
    trust_hash = hashlib.sha256(trust_bytes).hexdigest()
    if "production_baseline" in payload:
        baseline = payload.get("production_baseline")
        if not isinstance(baseline, dict):
            raise ValueError("trust artifact.production_baseline 必须是对象")
        holdout = _verify_holdout(root_path, payload.get("holdout"))
        return {
            "kind": "split",
            "ledger": _resolve(root_path, ledger_path).relative_to(root_path).as_posix(),
            "ledger_sha256": ledger_hash,
            "round_id": round_id,
            "trust_artifact": trust_artifact,
            "trust_sha256": trust_hash,
            "split_manifest": trust_artifact,
            "split_manifest_sha256": trust_hash,
            "holdout": holdout,
            "protected_paths": _record_protected_paths(record),
            "model": baseline.get("model"),
            "ood": baseline.get("ood"),
            "expected_model_sha256": baseline.get("model_sha256"),
            "expected_ood_sha256": baseline.get("ood_sha256"),
        }
    split_relative = payload.get("split_manifest")
    split_hash = payload.get("split_manifest_sha256")
    if not isinstance(split_relative, str) or re.fullmatch(r"[0-9a-f]{64}", str(split_hash)) is None:
        raise ValueError("candidate trust artifact 缺少 split_manifest 绑定")
    split_path, split_bytes = _ledger_artifact(root_path, record, split_relative)
    if hashlib.sha256(split_bytes).hexdigest() != split_hash:
        raise ValueError("candidate trust artifact 的 split_manifest 哈希不符")
    split_payload = _parse_json_bytes(split_bytes, split_path)
    if split_payload.get("schema_version") != 1 or split_payload.get("round_id") != round_id:
        raise ValueError("split manifest schema/round_id 不匹配")
    holdout = _verify_holdout(root_path, split_payload.get("holdout"))
    if payload.get("holdout") != holdout:
        raise ValueError("candidate holdout 与 split manifest 不一致")
    return {
        "kind": "candidate",
        "ledger": _resolve(root_path, ledger_path).relative_to(root_path).as_posix(),
        "ledger_sha256": ledger_hash,
        "round_id": round_id,
        "trust_artifact": trust_artifact,
        "trust_sha256": trust_hash,
        "split_manifest": split_relative,
        "split_manifest_sha256": split_hash,
        "holdout": holdout,
        "protected_paths": _record_protected_paths(record),
        "model": payload.get("model"),
        "ood": payload.get("ood"),
        "expected_model_sha256": payload.get("model_sha256"),
        "expected_ood_sha256": payload.get("ood_sha256"),
    }


def load_frozen_frames(
    manifest_paths: Sequence[str | Path],
    *,
    root: str | Path = ROOT,
    allowed_frames: Sequence[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    root_path = Path(root).resolve()
    frames: list[dict[str, Any]] = []
    manifests: list[dict[str, Any]] = []
    seen_manifests: set[Path] = set()
    seen_frames: set[tuple[str, str, str, str]] = set()
    seen_hashes: set[str] = set()
    for raw_manifest in manifest_paths:
        manifest_path = _resolve(root_path, raw_manifest)
        if manifest_path in seen_manifests:
            raise ValueError(f"输入 manifest 重复：{manifest_path}")
        seen_manifests.add(manifest_path)
        manifest_bytes = manifest_path.read_bytes()
        manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
        manifests.append({"path": manifest_path.relative_to(root_path).as_posix(), "sha256": manifest_hash})
        payload = _parse_json_bytes(manifest_bytes, manifest_path)
        if payload.get("schema_version") != 1:
            raise ValueError(f"manifest schema_version 必须为 1：{manifest_path}")
        items = payload.get("frames")
        if not isinstance(items, list) or not items:
            raise ValueError(f"manifest.frames 必须是非空列表：{manifest_path}")
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"manifest.frames[{index}] 必须是对象")
            label = str(item.get("label") or "").strip()
            if re.fullmatch(r"[A-Za-z0-9_-]+", label) is None:
                raise ValueError(f"manifest.frames[{index}] label 非法")
            source_kind = str(item.get("source_kind") or "").strip()
            if source_kind not in REAL_SOURCE_KINDS:
                raise ValueError(f"manifest.frames[{index}] 不是真实截图来源：{source_kind}")
            expected_hash = str(item.get("sha256") or "").lower()
            if re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
                raise ValueError(f"manifest.frames[{index}] sha256 非法")
            frame_path = _resolve(root_path, str(item.get("path") or ""))
            if not frame_path.is_file():
                raise FileNotFoundError(f"冻结帧不存在：{frame_path}")
            frame_bytes = frame_path.read_bytes()
            actual_hash = hashlib.sha256(frame_bytes).hexdigest()
            if actual_hash != expected_hash:
                raise ValueError(f"冻结帧哈希不符：expected={expected_hash} actual={actual_hash}")
            if actual_hash in seen_hashes:
                raise ValueError(f"冻结帧存在同 SHA 别名：{frame_path}")
            seen_hashes.add(actual_hash)
            image = cv2.imdecode(np.frombuffer(frame_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None or image.ndim != 3 or image.shape[2] < 3 or image.size == 0:
                raise ValueError(f"冻结帧无法解码：{frame_path}")
            height, width = image.shape[:2]
            if abs(width / height - 16 / 9) > 1e-6:
                raise ValueError(f"冻结帧不是严格 16:9：{width}x{height}")
            frame_relative = frame_path.relative_to(root_path).as_posix()
            frame_key = (frame_relative, label, source_kind, actual_hash)
            if frame_key in seen_frames:
                raise ValueError(f"冻结帧重复：{frame_relative}")
            seen_frames.add(frame_key)
            frames.append({
                "label": label,
                "path": frame_relative,
                "source_kind": source_kind,
                "sha256": actual_hash,
                "width": int(width),
                "height": int(height),
                "manifest": manifest_path.relative_to(root_path).as_posix(),
                "manifest_index": index,
                "_image": image,
            })
    if allowed_frames is not None:
        allowed = {
            (str(item.get("path")), str(item.get("label")), str(item.get("source_kind")), str(item.get("sha256")))
            for item in allowed_frames
        }
        loaded = {(item["path"], item["label"], item["source_kind"], item["sha256"]) for item in frames}
        if len(allowed) != len(allowed_frames):
            raise ValueError("trust artifact 冻结帧存在重复项")
        if len(loaded) != len(allowed_frames) or loaded != allowed:
            raise ValueError(f"冻结帧集合与 trust artifact 不一致：missing={sorted(allowed-loaded)} extra={sorted(loaded-allowed)}")
        allowed_manifests = {
            (str(item.get("source_manifest")), str(item.get("source_manifest_sha256")))
            for item in allowed_frames
        }
        loaded_manifests = {(item["path"], item["sha256"]) for item in manifests}
        if loaded_manifests != allowed_manifests:
            raise ValueError(
                f"输入 manifest 与 trust artifact 来源链不一致：expected={sorted(allowed_manifests)} actual={sorted(loaded_manifests)}"
            )
    return frames, manifests


def _summarize(frames: list[dict[str, Any]]) -> dict[str, Any]:
    labels: dict[str, dict[str, Any]] = {}
    for frame in frames:
        item = labels.setdefault(frame["label"], {"samples": 0, "top1_correct": 0, "known_match": 0})
        item["samples"] += 1
        item["top1_correct"] += int(frame["top1"] == frame["label"])
        item["known_match"] += int(frame["known"] and frame["top1"] == frame["label"])
    samples = len(frames)
    top1_correct = sum(frame["top1"] == frame["label"] for frame in frames)
    known_match = sum(frame["known"] and frame["top1"] == frame["label"] for frame in frames)
    return {
        "samples": samples,
        "top1_correct": int(top1_correct),
        "top1_accuracy": round(top1_correct / samples, 6) if samples else None,
        "known_match": int(known_match),
        "known_match_rate": round(known_match / samples, 6) if samples else None,
        "mean_confidence": round(sum(frame["confidence"] for frame in frames) / samples, 6) if samples else None,
        "mean_wall_ms": round(sum(frame["elapsed_ms"] for frame in frames) / samples, 3) if samples else None,
        "per_label": labels,
    }


def probe(
    model_path: str | Path,
    tests: Sequence[dict[str, Any]],
    *,
    ood_path: str | Path,
    expected_model_sha256: str,
    expected_ood_sha256: str,
    device: str = "auto",
    root: str | Path = ROOT,
) -> dict[str, Any]:
    root_path = Path(root).resolve()
    model = _resolve(root_path, model_path)
    ood = _resolve(root_path, ood_path)
    if not model.is_file():
        raise FileNotFoundError(f"模型不存在：{model}")
    if not ood.is_file():
        raise FileNotFoundError(f"OOD 不存在：{ood}")
    model_bytes = model.read_bytes()
    ood_bytes = ood.read_bytes()
    model_hash = hashlib.sha256(model_bytes).hexdigest()
    ood_hash = hashlib.sha256(ood_bytes).hexdigest()
    if re.fullmatch(r"[0-9a-f]{64}", expected_model_sha256) is None:
        raise ValueError("expected_model_sha256 非法")
    if re.fullmatch(r"[0-9a-f]{64}", expected_ood_sha256) is None:
        raise ValueError("expected_ood_sha256 非法")
    if model_hash != expected_model_sha256:
        raise ValueError(f"模型哈希与 trust artifact 不符：expected={expected_model_sha256} actual={model_hash}")
    if ood_hash != expected_ood_sha256:
        raise ValueError(f"OOD 哈希与 trust artifact 不符：expected={expected_ood_sha256} actual={ood_hash}")
    cfg = InferConfig(
        model_path=str(model),
        ood_path=str(ood),
        model_bytes=model_bytes,
        ood_bytes=ood_bytes,
        artifact_name=model.name,
        backend="torch",
        prefer_onnx=False,
        device=device,
    )
    predictor = UiNetPredictor(cfg)
    predictor.ensure_loaded()
    info = predictor.info()
    if info.get("ready") is not True or info.get("ood") is not True:
        raise RuntimeError(f"模型或 OOD 未就绪：{info}")
    if info.get("artifact_sha256") != model_hash or info.get("ood_sha256") != ood_hash:
        raise RuntimeError("推理器模型/OOD 哈希与 trust artifact 不一致")
    if info.get("source_checkpoint_sha256") != model_hash or not info.get("embedding_head_sha256"):
        raise RuntimeError("OOD checkpoint/embedding head 绑定不完整")
    info["artifact"] = model.relative_to(root_path).as_posix()
    info["labels_artifact"] = model.relative_to(root_path).as_posix()
    info["ood_artifact"] = ood.relative_to(root_path).as_posix()
    info["artifact_snapshot_sha256"] = model_hash
    info["ood_snapshot_sha256"] = ood_hash
    results: list[dict[str, Any]] = []
    for test in tests:
        frame_path = _resolve(root_path, test["path"])
        image = test.get("_image")
        if not isinstance(image, np.ndarray) or image.size == 0:
            raise ValueError(f"冻结帧缺少已验证图像字节：{frame_path}")
        prediction = predictor.predict(image, with_ood=True)
        if not prediction.labels or prediction.model_version in {"error", "unavailable"}:
            raise RuntimeError(f"模型推理失败：{frame_path} version={prediction.model_version}")
        top1, confidence = prediction.top
        results.append({
            "label": test["label"],
            "path": test["path"],
            "sha256": test["sha256"],
            "source_kind": test["source_kind"],
            "top1": top1,
            "confidence": round(float(confidence), 6),
            "known": bool(prediction.known),
            "ood_score": round(float(prediction.ood_score), 6),
            "elapsed_ms": round(float(prediction.elapsed_ms), 3),
            "model_version": prediction.model_version,
            "top_labels": dict(prediction.labels),
        })
    return {
        "schema_version": 1,
        "mode": "candidate_model_frozen_frame_probe",
        "model": model.relative_to(root_path).as_posix(),
        "model_sha256": model_hash,
        "expected_model_sha256": expected_model_sha256,
        "ood": ood.relative_to(root_path).as_posix(),
        "ood_sha256": ood_hash,
        "expected_ood_sha256": expected_ood_sha256,
        "model_info": info,
        "frames": results,
        "summary": _summarize(results),
        "safety": {
            "learning_first": True,
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        },
    }


@dataclass(frozen=True)
class _OutputTarget:
    path: Path
    parent_identity: tuple[int, int]


def _open_windows_directory(path: Path) -> tuple[int, tuple[int, int]]:
    import ctypes
    from ctypes import wintypes

    class FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class ByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("attributes", wintypes.DWORD),
            ("creation_time", FileTime),
            ("access_time", FileTime),
            ("write_time", FileTime),
            ("volume_serial", wintypes.DWORD),
            ("size_high", wintypes.DWORD),
            ("size_low", wintypes.DWORD),
            ("links", wintypes.DWORD),
            ("index_high", wintypes.DWORD),
            ("index_low", wintypes.DWORD),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    get_info = kernel32.GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(ByHandleFileInformation)]
    get_info.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    invalid_handle = ctypes.c_void_p(-1).value
    handle = create_file(
        str(path),
        0x80000000,
        0x00000001,
        None,
        3,
        0x02000000 | 0x00200000,
        None,
    )
    if handle == invalid_handle:
        raise OSError(ctypes.WinError(ctypes.get_last_error()))
    try:
        info = ByHandleFileInformation()
        if not get_info(handle, ctypes.byref(info)):
            raise OSError(ctypes.WinError(ctypes.get_last_error()))
        if info.attributes & 0x00000010 == 0 or info.attributes & 0x00000400:
            raise ValueError(f"输出目录链包含 reparse point 或非目录：{path}")
        identity = (int(info.volume_serial), (int(info.index_high) << 32) | int(info.index_low))
        return int(handle), identity
    except Exception:
        close_handle(handle)
        raise


def _directory_chain(path: Path) -> list[Path]:
    current = Path(path.anchor)
    chain = [current]
    for part in path.parts[1:]:
        current /= part
        chain.append(current)
    return chain


def _directory_identity(path: Path) -> tuple[int, int]:
    if os.name != "nt":
        info = path.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"输出父路径不是目录：{path}")
        return int(info.st_dev), int(info.st_ino)
    import ctypes

    handle, identity = _open_windows_directory(path)
    ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))
    return identity


@contextmanager
def _locked_directory_chain(path: Path, expected_identity: tuple[int, int]) -> Iterator[None]:
    if os.name != "nt":
        if _directory_identity(path) != expected_identity:
            raise ValueError("输出目录身份已变化")
        if any(item.is_symlink() for item in _directory_chain(path)):
            raise ValueError("输出目录链包含 symlink")
        yield
        return

    import ctypes

    handles: list[int] = []
    close_handle = ctypes.WinDLL("kernel32").CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    try:
        identity: tuple[int, int] | None = None
        for component in _directory_chain(path):
            handle, identity = _open_windows_directory(component)
            handles.append(handle)
        if identity != expected_identity:
            raise ValueError("输出目录身份已变化")
        yield
    finally:
        for handle in reversed(handles):
            close_handle(ctypes.c_void_p(handle))


def _validate_output_path(
    root: str | Path,
    value: str | Path,
    *,
    trust_artifact: str,
    protected_paths: Sequence[str | Path],
) -> _OutputTarget:
    root_path = Path(root).resolve()
    output = _resolve(root_path, value)
    trust_directory = _resolve(root_path, trust_artifact).parent
    if output.parent != trust_directory:
        raise ValueError("输出必须直接位于 trust artifact 所在轮次目录")
    if output.suffix.lower() != ".json":
        raise ValueError("输出必须是 JSON 报告文件")
    protected = {_resolve(root_path, item) for item in protected_paths if item is not None and str(item)}
    if output in protected:
        raise ValueError(f"拒绝覆盖信任输入：{output}")
    if os.path.lexists(output):
        raise ValueError(f"拒绝覆盖既有输出：{output}")
    return _OutputTarget(output, _directory_identity(trust_directory))


def _open_exclusive_output(path: Path) -> int:
    if os.name != "nt":
        return os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)

    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    handle = create_file(str(path), 0xC0000000, 0x00000001, None, 1, 0x00000080, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.WinError(ctypes.get_last_error()))
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except Exception:
        close_handle(handle)
        raise


def _write_json(target: _OutputTarget, payload: dict[str, Any]) -> None:
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    expected_hash = hashlib.sha256(data).hexdigest()
    created = False
    verified = False
    with _locked_directory_chain(target.path.parent, target.parent_identity):
        if os.path.lexists(target.path):
            raise FileExistsError(f"拒绝覆盖既有输出：{target.path}")
        descriptor = _open_exclusive_output(target.path)
        created = True
        try:
            remaining = memoryview(data)
            while remaining:
                written = os.write(descriptor, remaining)
                if written <= 0:
                    raise OSError("输出写入未取得进展")
                remaining = remaining[written:]
            os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)
            digest = hashlib.sha256()
            while chunk := os.read(descriptor, 1024 * 1024):
                digest.update(chunk)
            if digest.hexdigest() != expected_hash:
                raise ValueError("发布输出哈希与序列化内容不一致")
            verified = True
        finally:
            os.close(descriptor)
            if created and not verified:
                target.path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="在轮次账本绑定的冻结真实帧上评估候选 UINet；不连接游戏")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--ledger", default="data/reports/objective_rounds.jsonl")
    parser.add_argument("--round-id", required=True)
    parser.add_argument("--trust-artifact", required=True)
    parser.add_argument("--manifest", action="append", required=True, help="冻结真实帧 manifest，可重复")
    parser.add_argument("--out", required=True)
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--min-known-rate", type=float, default=None)
    args = parser.parse_args(argv)
    if args.min_known_rate is not None and not 0 <= args.min_known_rate <= 1:
        parser.error("--min-known-rate 必须在 0..1")
    try:
        root = Path(args.root).resolve()
        trust = load_trust_context(
            root=root,
            ledger_path=args.ledger,
            round_id=args.round_id,
            trust_artifact=args.trust_artifact,
        )
        frames, manifests = load_frozen_frames(args.manifest, root=root, allowed_frames=trust["holdout"])
        protected_paths: list[str | Path] = [
            args.ledger,
            *trust.get("protected_paths", []),
            trust["trust_artifact"],
            trust.get("split_manifest"),
            trust["model"],
            trust["ood"],
            *[item["path"] for item in manifests],
            *[item["path"] for item in frames],
        ]
        protected_paths.extend(
            str(item.get(field) or "")
            for item in trust["holdout"]
            for field in ("path", "source_manifest")
        )
        output = _validate_output_path(
            root,
            args.out,
            trust_artifact=trust["trust_artifact"],
            protected_paths=protected_paths,
        )
        report = probe(
            trust["model"],
            frames,
            ood_path=trust["ood"],
            expected_model_sha256=trust["expected_model_sha256"],
            expected_ood_sha256=trust["expected_ood_sha256"],
            device=args.device,
            root=root,
        )
        rate = report["summary"]["known_match_rate"]
        report["manifests"] = manifests
        report["trust"] = trust
        report["command"] = [sys.executable, *sys.argv]
        report["min_known_rate"] = args.min_known_rate
        report["gate_passed"] = None if args.min_known_rate is None else rate is not None and rate >= args.min_known_rate
        _write_json(output, report)
        print(json.dumps({
            "report": str(output.path),
            "summary": report["summary"],
            "gate_passed": report["gate_passed"],
            "model_sha256": report["model_sha256"],
            "ood_sha256": report["ood_sha256"],
            "trust_sha256": trust["trust_sha256"],
        }, ensure_ascii=False, indent=2))
        return 0 if report["gate_passed"] is not False else 1
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
