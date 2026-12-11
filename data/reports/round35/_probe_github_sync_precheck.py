#!/usr/bin/env python3
"""核对 github_sync.json 能改成 synced 的前置条件。"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(r"D:\xiix")
sys.path.insert(0, str(ROOT))

from scripts.audit_objective_completion import inspect_github_preflight, inspect_git_state  # noqa: E402

doc = json.loads((ROOT / "github_sync.json").read_text(encoding="utf-8"))
observed = inspect_github_preflight(ROOT)
current = doc.get("preflight") or {}

print("--- preflight observed vs recorded ---")
for field in ("gh_available", "gh_authenticated", "gh_account", "git_repository",
              "git_remote_present", "gitignore_exists", "license_exists"):
    mark = "OK " if observed.get(field) == current.get(field) else "DIFF"
    print(f"  {mark} {field}: recorded={current.get(field)!r} observed={observed.get(field)!r}")

log_path = ROOT / str(current.get("log_path") or "")
print("--- preflight log ---")
print("  path:", current.get("log_path"), "exists:", log_path.is_file())
if log_path.is_file():
    digest = hashlib.sha256(log_path.read_bytes()).hexdigest()
    print("  recorded:", current.get("log_sha256"))
    print("  actual  :", digest, "match:", digest == current.get("log_sha256"))

print("--- authorization ---")
print(json.dumps(doc.get("authorization"), ensure_ascii=False, indent=2))
print("--- git state ---")
state = inspect_git_state(ROOT)
print("  branch:", state.get("branch"), "head:", state.get("head"))
print("  remote ref:", state.get("remotes"))
print("  dirty:", state.get("dirty_files"))
