"""采集一张完整游戏画面并写入带 SHA-256 的只读语料 manifest。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.config import resolve  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

MANIFEST_NAME = "manifest.json"
SOURCE_KINDS = {"window_capture", "offline_image", "fixture"}


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "frames": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError(f"manifest 格式不受支持：{path}")
    frames = data.get("frames")
    if not isinstance(frames, list) or any(not isinstance(item, dict) for item in frames):
        raise ValueError(f"manifest.frames 必须为条目列表：{path}")
    return data


def write_manifest(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def encode_frame(image: np.ndarray) -> tuple[bytes, int, int]:
    if image is None or image.ndim != 3 or image.shape[2] < 3 or image.size == 0:
        raise ValueError("截图必须是非空 BGR 图像")
    height, width = image.shape[:2]
    if abs(width / height - 16 / 9) > 1e-3:
        raise ValueError(f"截图必须为 16:9，实际为 {width}x{height}")
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("PNG 编码失败")
    return encoded.tobytes(), width, height


def save_capture(
    image: np.ndarray,
    out_dir: str | Path,
    label: str,
    note: str = "",
    source_kind: str = "offline_image",
    source_path: str | Path | None = None,
    backend: str = "",
    window_title: str = "",
    png_bytes: bytes | None = None,
    cross_checked: bool = False,
    regrabbed: bool = False,
) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    if source_kind not in SOURCE_KINDS:
        raise ValueError(f"未知 source_kind：{source_kind}")
    if png_bytes is None:
        png, width, height = encode_frame(image)
    else:
        if not isinstance(png_bytes, bytes) or not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("PNG 字节快照无效")
        snapshot = cv2.imdecode(np.frombuffer(png_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if snapshot is None:
            raise ValueError("PNG 字节快照无法解码")
        height, width = snapshot.shape[:2]
        if width * 9 != height * 16:
            raise ValueError(f"截图必须为严格 16:9，实际为 {width}x{height}")
        if snapshot.shape != image.shape or not np.array_equal(snapshot, image):
            raise ValueError("图像与 PNG 字节快照不一致")
        png = png_bytes
    digest = hashlib.sha256(png).hexdigest()
    directory = Path(out_dir).resolve()
    manifest_path = directory / MANIFEST_NAME
    manifest = load_manifest(manifest_path)
    for item in manifest["frames"]:
        if item.get("sha256") == digest:
            existing = Path(str(item.get("path", "")))
            if not existing.is_file():
                raise FileNotFoundError(f"manifest 中的截图已缺失：{existing}")
            return {
                "duplicate": True,
                "written": False,
                "path": str(existing),
                "manifest_path": str(manifest_path),
                "sha256": digest,
                "label": item.get("label"),
                "source_kind": item.get("source_kind"),
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
            }

    captured_at = datetime.now(timezone.utc).isoformat()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{label}_{stamp}.png"
    collision_index = 1
    while target.exists():
        # 系统时钟粒度可能让连续两次调用得到同一时间戳，排他创建会直接失败。
        target = directory / f"{label}_{stamp}_{collision_index}.png"
        collision_index += 1
        if collision_index > 1000:
            raise FileExistsError(f"无法为 {label} 生成唯一截图文件名：{directory}")
    record = {
        "path": str(target),
        "label": label,
        "note": note,
        "source_kind": source_kind,
        "source_path": str(Path(source_path).resolve()) if source_path else "",
        "captured_at": captured_at,
        "sha256": digest,
        "width": width,
        "height": height,
        "backend": backend,
        "window_title": window_title,
        # 来源证据：这帧是否做过 mss ↔ PrintWindow 交叉校验、是否因不一致而重抓过。
        "cross_checked": bool(cross_checked),
        "regrabbed": bool(regrabbed),
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    try:
        with target.open("xb") as stream:
            stream.write(png)
        manifest.setdefault("created_at", captured_at)
        manifest["updated_at"] = captured_at
        manifest["frames"].append(record)
        write_manifest(manifest_path, manifest)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return {
        "duplicate": False,
        "written": True,
        "path": str(target),
        "manifest_path": str(manifest_path),
        "sha256": digest,
        "label": label,
        "source_kind": source_kind,
        "width": width,
        "height": height,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def read_verified_capture(
    path: str | Path,
    sha256: str | None,
    *,
    root: str | Path | None = None,
    description: str = "画面",
) -> tuple[Path, bytes]:
    if not str(path or ""):
        raise ValueError(f"{description}路径为空")
    source = Path(path).resolve()
    if root is not None:
        root_path = Path(root).resolve()
        if not source.is_relative_to(root_path):
            raise ValueError(f"{description}路径超出采集目录：{source}")
    if not source.is_file():
        raise FileNotFoundError(f"{description}文件缺失：{source}")
    data = source.read_bytes()
    if sha256 is not None:
        expected = str(sha256)
        if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
            raise ValueError(f"{description} SHA-256 格式非法")
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected.lower():
            raise ValueError(f"{description} SHA-256 不匹配：{source}")
    return source, data


def verify_capture_file(
    path: str | Path,
    sha256: str | None,
    *,
    root: str | Path | None = None,
    description: str = "画面",
) -> Path:
    source, _ = read_verified_capture(
        path, sha256, root=root, description=description,
    )
    return source


def atomic_write_bytes(path: str | Path, data: bytes) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def discard_capture(
    path: str | Path,
    sha256: str,
    manifest_path: str | Path | None = None,
    *,
    allow_integrity_failure: bool = False,
) -> dict[str, Any]:
    source = Path(path).resolve()
    manifest_file = Path(manifest_path).resolve() if manifest_path else source.parent / MANIFEST_NAME
    manifest = load_manifest(manifest_file)
    matches = [
        item for item in manifest["frames"]
        if Path(str(item.get("path", ""))).resolve() == source
    ]
    if len(matches) != 1:
        raise ValueError(f"manifest 中未找到唯一待作废画面：{source}")
    record_hash = str(matches[0].get("sha256", ""))
    source_exists = source.is_file()
    if not source_exists and not allow_integrity_failure:
        raise FileNotFoundError(f"待作废画面缺失：{source}")
    actual_hash = hashlib.sha256(source.read_bytes()).hexdigest() if source_exists else ""
    if not allow_integrity_failure:
        if actual_hash != record_hash:
            raise ValueError(f"画面与 manifest 哈希不一致，拒绝作废：{source}")
        if sha256 != record_hash:
            raise ValueError(f"调用哈希不匹配，拒绝作废：{source}")
    target = None
    if source_exists:
        discarded_dir = source.parent / "discarded"
        discarded_dir.mkdir(parents=True, exist_ok=True)
        target = discarded_dir / source.name
        if target.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            target = discarded_dir / f"{source.stem}_{stamp}{source.suffix}"
        source.replace(target)
    manifest["frames"] = [item for item in manifest["frames"] if item not in matches]
    manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        write_manifest(manifest_file, manifest)
    except Exception:
        if target is not None:
            target.replace(source)
        raise
    return {
        "path": str(source),
        "discarded_path": str(target) if target is not None else "",
        "sha256": actual_hash,
        "expected_sha256": record_hash,
        "hash_mismatch": source_exists and actual_hash != record_hash,
        "missing": not source_exists,
        "manifest_path": str(manifest_file),
    }


def capture_window(
    out_dir: str | Path,
    label: str,
    note: str = "",
    backend: str = "auto",
    background: bool = False,
) -> dict[str, Any]:
    from astralpilot.capture.window import WindowCapture

    # verify_every=1：每一帧都做 mss ↔ PrintWindow 交叉校验，
    # 避免"抓到别的窗口"的帧被当成真实语料写进 manifest。
    capture = WindowCapture(backend=backend, background=background, verify_every=1)
    try:
        capture.open()
        image = capture.grab()
        window = capture.window
        return save_capture(
            image=image,
            out_dir=out_dir,
            label=label,
            note=note,
            source_kind="window_capture",
            backend=capture.backend or backend,
            window_title=str(getattr(window, "title", "") or ""),
            cross_checked=bool(getattr(capture, "last_cross_checked", False)),
            regrabbed=bool(getattr(capture, "last_regrabbed", False)),
        )
    finally:
        capture.close()


def read_image(path: str | Path) -> np.ndarray:
    source = Path(path)
    image = cv2.imdecode(np.fromfile(str(source), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"截图无法解码：{source}")
    return image


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="只读采集一张完整游戏画面并写入 manifest；不发送键鼠输入")
    parser.add_argument("--label", required=True, help="语料标签，例如 world、main_menu、login")
    parser.add_argument("--note", default="", help="采集说明")
    parser.add_argument("--out-dir", default="data/real_frames")
    parser.add_argument("--image", help="从已有截图导入；不连接游戏窗口")
    parser.add_argument("--source-kind", choices=("offline_image", "fixture"), default="offline_image")
    parser.add_argument("--backend", choices=("auto", "mss", "printwindow"), default="auto")
    parser.add_argument("--background", action="store_true", help="允许后台 PrintWindow 只读截图")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.label):
        parser.error("label 只能包含字母、数字、短横线和下划线")
    if args.image and args.background:
        parser.error("--image 不能与 --background 同时使用")
    try:
        if args.image:
            source = resolve(args.image)
            report = save_capture(
                image=read_image(source),
                out_dir=resolve(args.out_dir),
                label=args.label,
                note=args.note,
                source_kind=args.source_kind,
                source_path=source,
            )
        else:
            report = capture_window(
                out_dir=resolve(args.out_dir),
                label=args.label,
                note=args.note,
                backend=args.backend,
                background=args.background,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
