"""Windows 控制台默认 GBK，中文日志会抛 UnicodeEncodeError —— 统一在所有入口纠正为 UTF-8。"""

from __future__ import annotations

import io
import os
import sys


def ensure_utf8_stdio() -> None:
    """把 stdout/stderr 切到 UTF-8（幂等，失败静默）。"""
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
            elif getattr(stream, "encoding", "").lower() not in ("utf-8", "utf8"):
                setattr(sys, name, io.TextIOWrapper(stream.buffer, encoding="utf-8", errors="replace",
                                                    line_buffering=True))
        except Exception:  # noqa: BLE001 - 例如被重定向到非 TextIOWrapper 的对象
            pass


def safe_print(*args, **kwargs) -> None:
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", "utf-8") or "utf-8"
        print(*[str(a).encode(enc, "replace").decode(enc, "replace") for a in args], **kwargs)
