# Independent review — objective_042_handoff_validation_isolation

- Reviewer: independent_agent (did not write the code under review)
- Reviewed at: 2026-12-08T05:20:06Z
- Verdict: **approved = true**, no blocking findings

## Repo artifact hash

| | sha256 of `data/reports/handoff/validation.json` |
|---|---|
| before | `cdd6da5a9a61773d8abebe974994a8c84a6793c1d3e1487bb0a064e749d02dd9` |
| after  | `cdd6da5a9a61773d8abebe974994a8c84a6793c1d3e1487bb0a064e749d02dd9` |

Unchanged. `git status --porcelain` identical before and after.

## Checks

| id | verdict |
|---|---|
| root_cause_confirmed_via_git_head | PASS — HEAD defaults were `DEFAULT_HANDOFF` / `DEFAULT_VALIDATION`, `root` unused |
| working_tree_diff_matches_claim | PASS |
| pre_fix_repo_artifact_is_polluted | PASS — `root` = pytest temp dir; HEAD copy had `root` = `D:\xiix` |
| polluting_call_site_identified | PASS — `test_custom_audit_name_uses_matching_run_metadata` line 302 |
| focused_pytest_passes | PASS — 27 collected / 27 passed, exit 0 (run twice) |
| no_repo_pollution_from_test_run | PASS |
| control_a_default_output_inside_verified_root | PASS |
| control_b_explicit_repo_out_path_refused | PASS |
| control_c_outside_repo_and_root_allowed | PASS |
| control_d_guard_precision_external_out | PASS |
| control_e_no_regression_for_repo_root | PASS |
| clean_clone_caller_not_broken | PASS (code reading + control c/d; **not** run end-to-end) |
| ruff_clean | PASS |
| new_tests_match_claim | PASS |

## Findings (all non-blocking)

1. **Residual polluted evidence (medium).** `data/reports/handoff/validation.json` in the
   working tree is still the polluted artifact (`root` = pytest temp dir, `status` = passed).
   The fix prevents recurrence but did not restore/regenerate the file. Disclosed by the
   implementer; should be remediated in a follow-up round.
2. **`build_handoff()` has the same hazard (medium).** It still defaults
   `out_path=DEFAULT_HANDOFF` / `summary_path=DEFAULT_SUMMARY` ignoring `root`, so
   `build_handoff(temp_root)` would overwrite repo `handoff.json` and `HANDOFF.md`.
   No current test triggers it. Outside the stated claim.
3. **CLI `--out` default still repo-constant (low).** `handoff.py verify --root <other>`
   now fails closed (exit 1, no write) instead of writing. Intended direction, but a
   behaviour change for external callers.
4. **Guard scope (low).** Only the importing module's own project root is protected; if
   `root` were an ancestor of the project root the guard would not fire. No such caller
   exists. Reasoned, not executed.

## Unverified

- End-to-end run of `scripts/audit_clean_clone_verification.py` (real git clone) — not executed.
- Full regression suite — not re-executed by this reviewer (implementer's log only).
