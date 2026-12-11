"""G38：宣称「已知」必须与对外报告的置信同口径。

根因（round35 实测，真实帧 m2_01_confirm.png）：
删除邮件二次确认框那一张，底层界面在游戏自带模糊下本就不可知，但 OCR 读到的
「确定要删除邮件吗？」里含「邮件」——而「邮件」同时是 mail 与 phone_menu 的关键词，
于是两个候选**打平**（各 0.4661）。区分度 margin=0 -> 对外报告的置信塌成
0.72 * total = 0.3356；而融合层的拒识闸门量的是**原始加权总分** best.total=0.4661
（过了 0.45 的 unknown_threshold）。两层口径不一致，于是出现

    known=true  但  confidence(0.336) < unknown_threshold(0.45)

的自相矛盾判定：GUI 的识别检查闸门（gui/pages/tasks.py）本来会判不通过，
融合层却宣称「已知」，引擎会拿这张 0.34 置信的猜测继续规划动作。

本文件锁住四件事：
1. 配置默认值与 unknown_threshold 同值，GUI 诊断闸门读同一个键；
2. 候选打平（弱证据）**不得**宣称已知 —— 用**真实 screens.yaml** 复现 m2_01 的成因；
3. 强证据（完整 OCR 语义组）**不得**被这道闸门误伤（负对照）；
4. 真实帧 m2_01_confirm.png：底层界面 unknown、known=false、primary 仍是 confirm_dialog；
   证据清楚的真实帧仍然判已知（负对照）。

依赖本地真实素材的用例按既有规矩 skip（assets/templates/real/ 按 .gitignore 不入库）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from astralpilot.cognition.screens import ScreenGraph
from astralpilot.cognition.state import FusionConfig, StateEstimator
from astralpilot.core.config import Config
from astralpilot.core.types import Frame, OcrHit, Perception, Rect

ROOT = Path(__file__).resolve().parents[1]
SCREENS = ROOT / "assets" / "screens" / "screens.yaml"
REAL_INDEX = ROOT / "assets" / "templates" / "real" / "index.yaml"
LIVE = ROOT / "data" / "reports" / "objective_rounds" / "objective_011_final_handoff" / "live_session"
CONFIRM_FRAME = LIVE / "m2_01_confirm.png"
#: 证据清楚的真实帧（负对照）：旅行时记活动页 + 委托页
CLEAR_FRAMES = (LIVE / "current_state2.png", LIVE / "dp_02_assign.png")


def _require_local_assets() -> None:
    if not REAL_INDEX.exists():
        pytest.skip("本地没有真实模板素材（assets/templates/real/ 按 .gitignore 不入库）")
    if not CONFIRM_FRAME.is_file():
        pytest.skip("本地没有真实帧 m2_01_confirm.png")


def _graph() -> ScreenGraph:
    return ScreenGraph.from_yaml([SCREENS])


def test_min_known_confidence_defaults_match_unknown_threshold() -> None:
    """新闸门默认与 unknown_threshold 同值，避免出现两套阈值。"""
    config = FusionConfig()
    assert config.min_known_confidence == config.unknown_threshold
    settings = Config.load()
    assert settings.get("perception.fusion.min_known_confidence") == settings.get(
        "perception.fusion.unknown_threshold"
    )


def test_gui_diagnostic_gate_reads_the_same_key() -> None:
    """GUI 的识别检查必须与融合层读同一个键（原来 GUI 读 unknown_threshold，融合层不读）。"""
    source = (ROOT / "astralpilot" / "gui" / "pages" / "tasks.py").read_text(encoding="utf-8")
    assert "perception.fusion.min_known_confidence" in source
    settings = Config.load()
    assert float(settings.get("perception.fusion.min_known_confidence")) == 0.45


def test_tied_candidates_are_not_known() -> None:
    """复现 m2_01_confirm.png 的成因：「邮件」同时是 mail 与 phone_menu 的关键词。

    证据打平 -> 区分度 0 -> 报告置信塌到 0.72*total -> 低于阈值 -> 不得宣称已知。
    用的是**真实 screens.yaml**（mail/phone_menu 的关键词与语义组都取自入库资产）。
    """
    estimator = StateEstimator(_graph(), FusionConfig())
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[OcrHit("邮件", Rect(851, 513, 210, 27), 0.99)],
    )
    estimate = estimator.estimate(perception)
    assert estimate.screen_id == "unknown", estimate.reason
    assert estimate.known is False, estimate.reason
    assert estimate.confidence < 0.45, estimate.confidence
    assert "置信不足" in estimate.reason, estimate.reason


def test_strong_ocr_semantic_group_is_not_rejected() -> None:
    """负对照：完整 OCR 语义组是强证据，不得被这道闸门误伤。"""
    estimator = StateEstimator(_graph(), FusionConfig())
    perception = Perception(
        Frame(np.zeros((1080, 1920, 3), np.uint8)),
        texts=[
            OcrHit("邮件", Rect(200, 120, 80, 40), 0.99),
            OcrHit("一键领取", Rect(200, 200, 120, 40), 0.98),
        ],
    )
    estimate = estimator.estimate(perception)
    assert estimate.screen_id == "mail", estimate.reason
    assert estimate.known is True, estimate.reason


def test_real_confirm_dialog_frame_base_screen_is_unknown() -> None:
    """真实帧：背景被游戏模糊，底层界面不可知 -> 不得宣称已知；叠加层仍要认出来。"""
    _require_local_assets()
    from scripts.audit_missing_target_frames import read_frame
    from scripts.verify_real_mode import RealPerceptionRunner

    runner = RealPerceptionRunner(str(ROOT / "assets" / "templates"), "auto")
    result = runner.perceive(read_frame(CONFIRM_FRAME))
    assert result["screen_id"] == "unknown", result
    assert result["known"] is False, result
    assert result["primary"] == "confirm_dialog", result
    assert "置信不足" in result["reason"], result


def test_real_frames_with_clear_evidence_stay_known() -> None:
    """负对照：证据清楚的真实帧必须仍然判已知（不得被新闸门一刀切）。"""
    _require_local_assets()
    from scripts.audit_missing_target_frames import read_frame
    from scripts.verify_real_mode import RealPerceptionRunner

    runner = RealPerceptionRunner(str(ROOT / "assets" / "templates"), "auto")
    for path in CLEAR_FRAMES:
        if not path.is_file():
            pytest.skip(f"缺少真实帧：{path.name}")
        result = runner.perceive(read_frame(path))
        assert result["known"] is True, (path.name, result)
        assert float(result["confidence"]) >= 0.45, (path.name, result)
