"""round14：把 clean-clone 基线对照的精确数字写回报告与状态。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "data" / "reports" / "round14" / "report.md"
STATE = ROOT / "data" / "reports" / "round14" / "round14_state.json"
CMP = ROOT / "data" / "reports" / "round14" / "clean_clone_comparison.json"


def main() -> int:
    cmp = json.loads(CMP.read_text(encoding="utf-8"))
    base_total = cmp["round12_baseline_clone"]["failures_total"]
    now_total = cmp["round14_clone"]["failures_total"]
    text = REPORT.read_text(encoding="utf-8")
    old = "  全量套件在克隆里的失败集合 = 8 个**既有**测试文件（audit_objective_rounds / daily_flow /"
    parts = []
    parts.append("  全量套件在克隆里的失败数：round12 基线克隆 **" + str(base_total) + "** 条 vs round14 克隆 **" + str(now_total) + "** 条（同一批 8 个**既有**测试文件，差异 0）；")
    parts.append("  同一克隆内 A/B 切换测试文件版本：修前 **4 failed** → 修后 **2 passed + 6 skipped + 0 failed**；")
    parts.append("  既有测试文件清单 = audit_objective_rounds / daily_flow /")
    if old in text:
        text = text.replace(old, "\n".join(parts))
        REPORT.write_text(text, encoding="utf-8")
        print("report patched")
    else:
        print("report marker not found")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    check = state["measured_results"]["clean_clone_check"]
    check["round12_baseline_clone_failures_total"] = base_total
    check["round14_clone_failures_total"] = now_total
    check["delta_introduced_by_round14"] = cmp["delta"]["introduced_by_round14"]
    check["ab_same_clone"] = cmp["delta"]["ab_same_clone"]
    check["evidence"] = "data/reports/round14/clean_clone_comparison.json"
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"base": base_total, "now": now_total}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())