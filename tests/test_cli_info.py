"""CLI info 的模型工件配置回归测试。"""

from __future__ import annotations

import json

import pytest

from astralpilot import cli
from astralpilot.core.config import Config


def test_default_config_contains_ood_path() -> None:
    assert Config().get("perception.nn.ood_path") == "assets/models/uinet_ood.npz"


@pytest.mark.parametrize("override", [{}, {"perception": {"nn": {"ood_path": None}}}])
def test_info_never_stringifies_missing_ood_path(monkeypatch, capsys, override: dict) -> None:
    captured: dict = {}
    window_args: dict = {}
    closed: list[bool] = []

    class Predictor:
        def __init__(self, cfg) -> None:
            captured.update(vars(cfg))

        def info(self) -> dict:
            return {"ready": True, "ood": True}

    class Assets:
        def stats(self) -> dict:
            return {}

    class Experience:
        def __init__(self, _path, *, read_only: bool = False) -> None:
            captured["read_only"] = read_only

        def close(self) -> None:
            closed.append(True)

        def stats(self) -> dict:
            return {}

        def label_stats(self) -> dict:
            return {}

    monkeypatch.setattr(Config, "load", classmethod(lambda cls: Config(override)))
    monkeypatch.setattr("astralpilot.perception.uinet.infer.UiNetPredictor", Predictor)
    monkeypatch.setattr("astralpilot.perception.assets.AssetStore", Assets)
    monkeypatch.setattr("astralpilot.memory.experience.ExperienceStore", Experience)
    monkeypatch.setattr("astralpilot.capture.window.find_game_window", lambda keywords, expected_class: window_args.update({
        "keywords": keywords,
        "expected_class": expected_class,
    }))

    assert cli.cmd_info(None) == 0
    report = json.loads(capsys.readouterr().out)

    assert captured["ood_path"] == "assets/models/uinet_ood.npz"
    assert captured["read_only"] is True
    assert closed == [True]
    assert window_args == {
        "keywords": ["崩坏：星穹铁道", "Honkai: Star Rail"],
        "expected_class": "UnityWndClass",
    }
    assert report["model"]["ood"] is True
    assert report["game_window"] is None
