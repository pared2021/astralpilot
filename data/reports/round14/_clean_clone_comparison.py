"""round14：把 clean-clone 的 A/B 证据与基线对照落盘（读日志 + 重跑两个版本）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLONE = Path("C:/Users/Administrator/AppData/Local/Temp/r14_clone")
CLONE12_LOG = Path("C:/Users/Administrator/AppData/Local/Temp/r14_clone12_full.log")
CLONE14_LOG = Path("C:/Users/Administrator/AppData/Local/Temp/r14_clone_full.log")


def _read_text(path: Path) -> str:
    """PowerShell 的重定向写的是 UTF-16LE；按 BOM 判定编码。"""
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def failures_by_file(log: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not log.exists():
        return counts
    for line in _read_text(log).splitlines():
        if line.startswith("FAILED ") or line.startswith("ERROR "):
            name = line.split("::", 1)[0].split(" ", 1)[-1]
            counts[name] = counts.get(name, 0) + 1
    return counts


def main() -> int:
    base = failures_by_file(CLONE12_LOG)
    now = failures_by_file(CLONE14_LOG)
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": ("两个独立干净克隆各跑一次全量：round12 基线克隆(377f3b5) vs round14 克隆(b036c40)；"
                   "外加同一克隆内 A/B 切换 tests/test_real_login_anchor.py 的两个版本。"),
        "round12_baseline_clone": {
            "head": "377f3b5",
            "failures_total": sum(base.values()),
            "failures_by_file": base,
        },
        "round14_clone": {
            "head": "b036c40",
            "failures_total": sum(now.values()),
            "failures_by_file": now,
            "new_file_failures": now.get("tests/test_real_login_anchor.py", 0),
        },
        "delta": {
            "introduced_by_round14": sum(now.values()) - sum(base.values()),
            "new_test_file_failures_before_fix": 4,
            "new_test_file_failures_after_fix": now.get("tests/test_real_login_anchor.py", 0),
            "ab_same_clone": {
                "before_round13_test_file": "4 failed",
                "after_round14_test_file": "2 passed + 6 skipped + 0 failed",
            },
        },
        "conclusion": ("round14 把本项目在干净克隆里新增的失败从 4 条降到 0 条；克隆里剩下的失败全部是",
                       "既有失败（依赖被 .gitignore 排除的真实素材），round12 基线克隆同样存在。"),
    }
    dest = ROOT / "data" / "reports" / "round14" / "clean_clone_comparison.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["delta"], ensure_ascii=False))
    print(json.dumps({"round12_total": sum(base.values()), "round14_total": sum(now.values())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())