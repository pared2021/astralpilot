"""人工复核真实目标捕获拒绝帧；只更新复核清单，不发布语料或数据集。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


def _load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("mode") != "real_target_rejection_review"
        or not isinstance(manifest.get("records"), list)
    ):
        raise ValueError("复核清单格式无效")
    return manifest


def review_target_rejection(
    manifest_path: str | Path,
    *,
    sha256: str,
    label: str,
    reviewer: str,
    note: str = "",
) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("label 只能包含字母、数字、短横线和下划线")
    reviewer = reviewer.strip()
    if not reviewer:
        raise ValueError("reviewer 不能为空")
    manifest_path = Path(manifest_path).expanduser().resolve()
    manifest = _load_manifest(manifest_path)
    record = next(
        (item for item in manifest["records"] if isinstance(item, dict) and item.get("sha256") == sha256),
        None,
    )
    if record is None:
        raise ValueError(f"复核清单中不存在 SHA-256：{sha256}")
    if record.get("status") == "reviewed":
        if record.get("human_label") != label:
            raise ValueError("该帧已复核为其他标签，拒绝覆盖；如需更正请人工备份后处理")
        return {
            "schema_version": 1,
            "manifest": str(manifest_path),
            "sha256": sha256,
            "status": "reviewed",
            "human_label": record.get("human_label"),
            "already_reviewed": True,
            "coverage_counted": False,
            "dataset_imported": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
        }

    record.update({
        "status": "reviewed",
        "reviewed": True,
        "human_label": label,
        "reviewer": reviewer,
        "review_note": note,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    })
    manifest["updated_at"] = record["reviewed_at"]
    write_report(manifest_path, manifest)
    return {
        "schema_version": 1,
        "manifest": str(manifest_path),
        "sha256": sha256,
        "status": "reviewed",
        "human_label": label,
        "reviewer": reviewer,
        "already_reviewed": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="人工复核真实拒绝帧；不写语料/数据集")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    try:
        result = review_target_rejection(
            args.manifest,
            sha256=args.sha256,
            label=args.label,
            reviewer=args.reviewer,
            note=args.note,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
