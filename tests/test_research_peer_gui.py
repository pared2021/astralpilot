from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import Mock

from scripts import research_peer_gui as research


def test_gh_json_builds_api_command_and_parses_json(monkeypatch) -> None:
    run = Mock(return_value=SimpleNamespace(
        returncode=0,
        stdout='{"stars": 12}',
        stderr="",
    ))
    monkeypatch.setattr(research.subprocess, "run", run)

    assert research.gh_json("repos/example/project") == {"stars": 12}
    args = run.call_args.args[0]
    assert args[:2] == ["gh", "api"]
    assert args[2] == "repos/example/project"


def test_gh_json_surfaces_github_error(monkeypatch) -> None:
    monkeypatch.setattr(research.subprocess, "run", Mock(return_value=SimpleNamespace(
        returncode=1,
        stdout="",
        stderr="HTTP 403: rate limit exceeded",
    )))

    try:
        research.gh_json("repos/example/project")
    except RuntimeError as exc:
        assert "HTTP 403" in str(exc)
    else:
        raise AssertionError("GitHub API error was not surfaced")


def test_fetch_source_decodes_and_extracts_gui_excerpt(monkeypatch) -> None:
    source = "class AppRunner(QThread):\n    pass\n# settings and log bridge\n"
    payload = {
        "content": base64.b64encode(source.encode("utf-8")).decode("ascii"),
        "sha": "abc123",
    }
    gh_json = Mock(return_value=payload)
    monkeypatch.setattr(research, "gh_json", gh_json)

    excerpts, sha = research.fetch_source("example/project", "gui/app.py", "main")

    assert sha == "abc123"
    assert excerpts[0]["line"] == 1
    assert "class AppRunner(QThread)" in excerpts[0]["code"]
    args = gh_json.call_args.args
    assert "--method" in args
    assert "GET" in args
    assert json.loads(json.dumps(payload))["sha"] == "abc123"
