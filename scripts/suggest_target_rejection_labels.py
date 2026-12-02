"""为待复核真实拒绝帧生成标签建议；不自动确认、不导入、不计覆盖。"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.capture_real_checklist import write_report  # noqa: E402


RULES = (
    ("light_cone_detail", ("光锥详情", "详情"), ("叠影", "消耗材料", "自动置入")),
    ("daily_training", ("每日实训", "星际和平指南"), ("活跃度", "领取奖励", "前往")),
    ("mail", ("邮件",), ("一键领取", "全部领取", "已领取", "帕姆")),
    ("sign_in", ("签到",), ("已签到", "立即签到", "每日签到")),
    ("assign", ("派遣", "委托"), ("领取", "重新派遣", "已派遣", "派遣中")),
    ("main_menu", ("开始探索",), ("副本挑战", "手机地图", "星穹铁道")),
    ("login", ("登录", "进入游戏"), ("星穹铁道", "账号", "服务器")),
)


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


def propose_label(record: dict[str, Any]) -> dict[str, Any] | None:
    texts = [
        str(item).strip().lower()
        for item in record.get("ocr_texts", [])
        if str(item).strip()
    ]
    if not texts:
        return None
    nn = record.get("nn") if isinstance(record.get("nn"), dict) else {}
    nn_labels = nn.get("labels") if isinstance(nn.get("labels"), dict) else {}
    nn_top = max(nn_labels, key=lambda key: float(nn_labels[key]), default="")

    label = ""
    matched: list[str] = []
    if any(text in {"旁听", "与同伴们商讨对策", "enter", "下一步"} for text in texts):
        label = "dialog"
        matched = [
            text for text in texts
            if text in {"旁听", "与同伴们商讨对策", "enter", "下一步", "继续"}
        ]
    elif sum(text in {"enter", "下一步", "继续"} for text in texts) >= 2:
        label = "dialog"
        matched = [text for text in texts if text in {"enter", "下一步", "继续"}]
    elif "f" in texts and any(
        keyword in text for text in texts for keyword in ("开启", "调查", "对话", "宝箱")
    ):
        label = "interact_prompt"
        matched = ["f"] + [
            keyword for keyword in ("开启", "调查", "对话", "宝箱")
            if any(keyword in text for text in texts)
        ]
    else:
        for candidate, primary, supporting in RULES:
            primary_hits = [keyword for keyword in primary if any(keyword in text for text in texts)]
            supporting_hits = [
                keyword for keyword in supporting if any(keyword in text for text in texts)
            ]
            if primary_hits and supporting_hits:
                label = candidate
                matched = primary_hits + supporting_hits
                break
    if not label:
        return None
    reason = [f"ocr:{keyword}" for keyword in matched]
    if nn_top == label:
        reason.append(f"nn_top:{nn_top}")
    return {
        "proposed_label": label,
        "proposal_reason": reason,
        "proposal_source": "ocr_rules_v1",
        "proposed_at": datetime.now(timezone.utc).isoformat(),
    }


def suggest_labels(
    manifest_path: str | Path,
    out_report_path: str | Path,
    *,
    sha256: str | None = None,
) -> dict[str, Any]:
    manifest_path = Path(manifest_path).expanduser().resolve()
    manifest = _load_manifest(manifest_path)
    selected = 0
    proposed = 0
    skipped_reviewed = 0
    for record in manifest["records"]:
        if not isinstance(record, dict):
            continue
        if sha256 is not None and record.get("sha256") != sha256:
            continue
        selected += 1
        if record.get("status") != "pending_review":
            skipped_reviewed += 1
            continue
        suggestion = propose_label(record)
        if suggestion is None:
            continue
        record.update(suggestion)
        proposed += 1
    if sha256 is not None and selected == 0:
        raise ValueError(f"复核清单中不存在 SHA-256：{sha256}")
    manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
    write_report(manifest_path, manifest)
    result = {
        "schema_version": 1,
        "manifest": str(manifest_path),
        "selected": selected,
        "proposed": proposed,
        "skipped_reviewed": skipped_reviewed,
        "human_label_changed": False,
        "coverage_counted": False,
        "dataset_imported": False,
        "input_controller_created": False,
        "keyboard_mouse_input_sent": False,
    }
    write_report(Path(out_report_path).expanduser().resolve(), result)
    return result


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="复核帧标签建议；不自动确认或导入")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--sha256", default=None)
    args = parser.parse_args(argv)
    try:
        result = suggest_labels(args.manifest, args.out_report, sha256=args.sha256)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
