"""训练数据集导出：为每个 screen_id 渲染带随机扰动的均衡样本，写 labels.csv / val_labels.csv。

labels 为分号分隔的多标签（如 "world;interact_prompt"），screen_id 列为叠加层优先的主界面。
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

import cv2
import numpy as np

from mockgame.env import MockHSREnv
from mockgame.screens import SCREEN_IDS

_SCENARIOS = ["sandbox", "daily", "main_story", "chest", "farming", "stress"]
_POPUP_TITLES = ["活动公告", "版本更新", "签到提醒"]
_INTERACT_LABELS = ["开启宝箱", "采集", "对话 姬子", "继续任务"]


def _randomize_substate(env: MockHSREnv, screen: str, rng: random.Random) -> None:
    """给界面子状态注入多样性（世界位置/朝向、对话节点、战斗回合、宝箱档次等）。"""
    w = env.world
    w.px = rng.uniform(10, 230)
    w.py = rng.uniform(10, 230)
    w.heading = rng.uniform(0, 360)
    if screen == "dialog":
        did = rng.choice(["story_ch1", "story_ch2", "story_ch3", "npc_himeko"])
        env.force_screen("dialog", dialog_id=did)
        if rng.random() < 0.6:
            from mockgame.dialogs import DIALOGS
            env._dialog_node_id = rng.choice(DIALOGS[did]).id
            env._build_layout()
        return
    if screen == "battle":
        env.force_screen("battle", kind=rng.choice(["aggro", "farm", "story"]),
                         round=rng.randint(1, 5), hp_frac=rng.uniform(0.15, 1.0),
                         auto=rng.random() < 0.5)
        return
    if screen == "cutscene":
        env.force_screen("cutscene", caption=rng.choice(list(
            {"第一章 · 空间站黑塔 —— 防御闸口正在关闭……",
             "第二章 · 雅利洛-VI —— 永冬之地的风雪席卷而来……",
             "第三章 · 仙舟罗浮 —— 建木生发，决战时刻……"})))
        return
    if screen == "daily_training":
        env.force_screen("daily_training", tasks_done=rng.randint(0, 5))
        return
    if screen == "chest_reward":
        env.force_screen("chest_reward", tier=rng.choice(["normal", "rare"]))
        return
    if screen == "reward_popup":
        env.force_screen("reward_popup", name=rng.choice(["星琼", "信用点", "采集材料", "遗器残件"]),
                         count=rng.randint(1, 60))
        return
    if screen == "popup":
        env.force_screen("popup", base=rng.choice(["world", "main_menu", "phone_menu"]),
                         title=rng.choice(_POPUP_TITLES))
        return
    if screen == "network_error":
        env.force_screen("network_error", base=rng.choice(["world", "battle", "map"]))
        return
    if screen == "interact_prompt":
        env.force_screen("interact_prompt", label=rng.choice(_INTERACT_LABELS))
        return
    if screen == "unknown":
        env.force_screen("unknown", variant=rng.randint(0, 2))
        return
    if screen == "map":
        env.force_screen("map", selected=rng.choice([None, 0, 2, 4]))
        return
    if screen == "story_complete":
        env.progress["main_story_chapter"] = rng.randint(1, 3)
        env.force_screen("story_complete")
        return
    if screen == "sign_in":
        env.force_screen("sign_in")
        env.progress["signed_in_days"] = rng.choice([0, 0, 1])
        env._build_layout()
        return
    if screen == "mail":
        env.force_screen("mail")
        env.progress["mails_claimed"] = rng.choice([0, 0, 5])
        env._build_layout()
        return
    if screen == "assign":
        env.force_screen("assign")
        env.progress["assign_claimed"] = rng.random() < 0.4
        env.progress["assign_dispatched"] = env.progress["assign_claimed"] and rng.random() < 0.5
        env._build_layout()
        return
    if screen == "stamina_farm":
        env.force_screen("stamina_farm")
        env.progress["stamina"] = rng.choice([0, 30, 120, 240])
        env.progress["farm_runs"] = rng.randint(0, 6)
        env._build_layout()
        return
    env.force_screen(screen)


def export_dataset(out_dir: Path, per_class: int = 120, width: int = 1920, height: int = 1080,
                   seed: int = 0, with_perturbation: bool = True) -> dict:
    """导出均衡多标签数据集。返回 {"total", "per_screen", "labels_csv", "val_csv"}。"""
    out_dir = Path(out_dir)
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    from mockgame import renderer_world as rw
    shared_terrain = rw.make_terrain(np.random.default_rng(777))
    rows: list[dict] = []
    per_screen: dict[str, int] = {}
    for screen in SCREEN_IDS:
        n = 0
        for i in range(per_class):
            scenario = rng.choice(_SCENARIOS)
            env = MockHSREnv(seed=rng.randrange(1 << 30), width=width, height=height,
                             scenario=scenario)
            env.reset()
            env._terrain = shared_terrain
            _randomize_substate(env, screen, rng)
            if with_perturbation and rng.random() < 0.85:
                env.set_perturbation(
                    brightness=rng.uniform(-0.12, 0.12),
                    contrast=rng.uniform(-0.15, 0.2),
                    gamma=rng.uniform(0.85, 1.2),
                    noise_sigma=rng.choice([0.0, 0.0, 3.0, 6.0, 12.0]),
                    blur=rng.choice([0, 0, 0, 1, 2]),
                    jpeg_quality=rng.choice([0, 0, 60, 80, 95]),
                    ui_shift_px=rng.choice([0, 0, 2, 4, 6, 8]),
                    scale_jitter=rng.choice([0.0, 0.0, 0.05, 0.1]),
                    popup_prob=0.08 if screen not in ("popup", "login", "loading") else 0.0,
                    fps_overlay=rng.random() < 0.1,
                )
            frame = env.render()
            filename = f"{screen}__{i:05d}.png"
            cv2.imwrite(str(images_dir / filename), frame)
            labels = env.screen_labels
            rows.append({
                "filename": f"images/{filename}",
                "screen_id": env.screen_id,
                "labels": ";".join(sorted(labels.keys())),
                "split": "train",
            })
            n += 1
        per_screen[screen] = n
    # 最后 10% 划为验证集
    n_val = max(1, len(rows) // 10)
    for r in rows[-n_val:]:
        r["split"] = "val"
    labels_csv = out_dir / "labels.csv"
    val_csv = out_dir / "val_labels.csv"
    with open(labels_csv, "w", newline="", encoding="utf-8") as f:
        wtr = csv.DictWriter(f, fieldnames=["filename", "screen_id", "labels", "split"])
        wtr.writeheader()
        wtr.writerows(rows)
    with open(val_csv, "w", newline="", encoding="utf-8") as f:
        wtr = csv.DictWriter(f, fieldnames=["filename", "screen_id", "labels", "split"])
        wtr.writeheader()
        wtr.writerows([r for r in rows if r["split"] == "val"])
    return {"total": len(rows), "per_screen": per_screen,
            "labels_csv": str(labels_csv), "val_csv": str(val_csv)}


if __name__ == "__main__":
    import sys
    per = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    print(export_dataset(Path("data/mock_dataset"), per_class=per))
