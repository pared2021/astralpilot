"""抓取同类项目 GUI 源码证据，输出可复核的 JSON 报告。"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

PROJECTS = {
    "moesnow/March7thAssistant": [
        "app/main_window.py",
        "app/home_interface.py",
        "app/log_interface.py",
        "app/setting_interface.py",
        "app/common/signal_bus.py",
        "module/config/config.py",
    ],
    "OneDragon-Anything/StarRailOneDragon": [
        "src/sr_od/gui/sr_full_app.py",
        "src/one_dragon_qt/windows/main_app_window_base.py",
        "src/one_dragon_qt/widgets/pivot_navi_interface.py",
        "src/one_dragon_qt/view/app_run_interface.py",
        "src/one_dragon_qt/widgets/log_display_card.py",
        "src/one_dragon/base/operation/application/application_run_context.py",
        "src/one_dragon/base/operation/context_event_bus.py",
    ],
    "LmeSzinc/StarRailCopilot": [
        "gui.py",
        "module/webui/app.py",
        "module/webui/process_manager.py",
        "module/webui/widgets.py",
        "module/config/watcher.py",
        "webapp/packages/renderer/src/components/Alas.vue",
    ],
    "Shasnow/StarRailAssistant": [
        "SRAFrontend/SRAFrontend.Desktop/App.axaml.cs",
        "SRAFrontend/SRAFrontend.Desktop/Views/MainWindow.axaml",
        "SRAFrontend/SRAFrontend.Desktop/ViewModels/ConsolePageViewModel.cs",
        "SRAFrontend/SRAFrontend/Services/ConfigService.cs",
        "SRAFrontend/srafrontend-webui/src/router/index.ts",
        "SRAFrontend/srafrontend-webui/src/components/StatusCard.vue",
        "SRACore/services/log_stream.py",
    ],
}
KEYWORDS = re.compile(
    r"FluentWindow|SettingPivot|QStackedWidget|QThread|QProcess|Signal|"
    r"navigation|sidebar|menu|setting|config|log|pause|stop|progress|"
    r"status|worker|thread|event|route|page|save|watch|poll|scroll",
    re.IGNORECASE,
)


def gh_json(*args: str) -> dict:
    result = subprocess.run(
        ["gh", "api", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return json.loads(result.stdout)


def fetch_source(repo: str, path: str, ref: str) -> tuple[list[dict], str]:
    data = gh_json(f"repos/{repo}/contents/{path}", "--method", "GET", "-f", f"ref={ref}")
    content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    lines = content.splitlines()
    excerpts: list[dict] = []
    for index, line in enumerate(lines):
        if KEYWORDS.search(line):
            start = max(0, index - 1)
            end = min(len(lines), index + 2)
            excerpts.append({
                "line": index + 1,
                "code": "\n".join(lines[start:end]),
            })
            if len(excerpts) >= 12:
                break
    return excerpts, data.get("sha", "")


def main() -> int:
    parser = argparse.ArgumentParser(description="调研同类项目 GUI 源码")
    parser.add_argument("--out", default="data/reports/iteration70_peer_gui/source_evidence.json")
    args = parser.parse_args()
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    report: dict[str, dict] = {}
    for repo, paths in PROJECTS.items():
        metadata = gh_json(f"repos/{repo}")
        branch = metadata["default_branch"]
        head = gh_json(f"repos/{repo}/commits/{branch}")["sha"]
        item = {
            "stars": metadata["stargazers_count"],
            "pushed_at": metadata["pushed_at"],
            "archived": metadata["archived"],
            "default_branch": branch,
            "head_sha": head,
            "files": {},
        }
        for path in paths:
            try:
                excerpts, sha = fetch_source(repo, path, branch)
                item["files"][path] = {"sha": sha, "excerpts": excerpts}
            except RuntimeError as exc:
                item["files"][path] = {"error": str(exc)}
        report[repo] = item
        print(
            f"[verify] {repo} stars={item['stars']} pushed={item['pushed_at']} "
            f"files={len(item['files'])}"
        )

    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(f"[verify] report={out_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
