"""离线感知任务进度与子目标快照测试。"""

from __future__ import annotations

import numpy as np

from astralpilot.core.config import Config
from astralpilot.core.types import Frame, OcrHit, Perception, Rect, ScreenEstimate
from astralpilot.gui.workers import OFFLINE_TASK_IDS, OfflinePerceptionWorker


def perception(texts: list[str]) -> Perception:
    frame = Frame(image=np.zeros((1080, 1920, 3), np.uint8), seq=1)
    hits = [
        OcrHit(text=text, rect=Rect(100 + index * 20, 100, 100, 30), score=0.99)
        for index, text in enumerate(texts)
    ]
    return Perception(frame=frame, texts=hits)


def snapshot(screen_id: str, texts: list[str], *, known: bool = True) -> dict:
    estimate = ScreenEstimate(screen_id=screen_id, confidence=0.95, known=known)
    return OfflinePerceptionWorker._task_snapshot(
        Config(), None, None, perception(texts), estimate, "daily",
    )


def test_daily_training_progress_and_subgoals_are_reported():
    result = snapshot("daily_training", ["活跃度", "500/500", "已领取"])

    assert result["progress"]["daily_points"] == 500
    assert result["progress"]["training_done"] is True
    assert result["progress"]["daily_reward_claimed"] is True
    done = {item["name"]: item["done"] for item in result["subgoals"]}
    assert done["打开每日实训"] is True
    assert done["完成实训条目"] is True
    assert done["领取实训奖励"] is True
    assert result["complete"] is False


def test_mail_claimed_progress_is_reported():
    result = snapshot("mail", ["邮件", "已领取"])

    assert result["progress"]["mail_claimed"] is True
    done = {item["name"]: item["done"] for item in result["subgoals"]}
    assert done["打开邮件"] is True
    assert done["领取邮件"] is True
    assert result["complete"] is False


def test_unknown_frame_does_not_parse_progress():
    result = snapshot("unknown", ["500/500", "已领取"], known=False)

    assert result["known"] is False
    assert result["progress"] == {}
    assert result["complete"] is False
    assert all(item["done"] is False for item in result["subgoals"])


def test_unknown_main_menu_does_not_complete_screen_subgoal():
    result = snapshot("main_menu", [], known=False)

    assert result["subgoals"][0]["name"] == "回到主界面"
    assert result["subgoals"][0]["done"] is False
    assert result["required_completed"] == 0


def test_known_main_menu_completes_screen_subgoal():
    result = snapshot("main_menu", [], known=True)

    assert result["subgoals"][0]["done"] is True
    assert result["required_completed"] == 1


def test_all_task_mode_builds_four_snapshots():
    estimate = ScreenEstimate(screen_id="main_menu", confidence=0.95, known=True)
    perc = perception(["开始探索"])

    snapshots = {
        task_id: OfflinePerceptionWorker._task_snapshot(
            Config(), None, None, perc, estimate, task_id,
        )
        for task_id in OFFLINE_TASK_IDS
    }

    assert set(snapshots) == {"daily", "main_story", "chest", "farming"}
    assert all(item["task_id"] == task_id for task_id, item in snapshots.items())
    assert all(item["required_total"] > 0 for item in snapshots.values())
