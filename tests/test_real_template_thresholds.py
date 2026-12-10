"""真实模板阈值必须与实测一致：既不能高到永远命不中，也不能低到放进别的画面。

round15 实测（**运行时 ROI 口径**：只在登记 rect 附近 search_pad 内搜，与 match_many 一致）：
  real/map/title_real：正样本（真实 map 帧）0.8121~0.8286；负样本最高 0.3894。
  原阈值 0.9 高于正样本最高分 → 真实 map 帧一帧都命不中（模板形同虚设），
  无 OCR 快路径下 4 张真实 map 帧只认出 1 张（那 1 张还是靠 OCR 语义组救回来的）。
  标定到 0.80 后：正样本余量 +0.0121、负样本余量 +0.4106，真实 map 帧 4/4。

本文件锁住：阈值文件里的值 == 实测标定值；标定值落在 (negative_max, hit_min] 区间内；
并在本地素材存在时现场复核一张正样本帧与一张负样本帧。
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "data" / "reports" / "round15" / "_probe_roi_calibration.json"
THRESHOLDS = ROOT / "assets" / "templates" / "thresholds.yaml"
REAL_INDEX = ROOT / "assets" / "templates" / "real" / "index.yaml"

#: 本轮标定过的模板 -> 期望阈值（值来自 round15 实测）
CALIBRATED = {"real/map/title_real": 0.8}

MAP_FRAME = ROOT / "data" / "real_frames" / "map_live_20261130" / "mapscan_00.png"
NON_MAP_FRAME = ROOT / "data" / "real_frames" / "world_live_20261130" / "frame_42_world_clean2.png"


def _probe() -> dict:
    return json.loads(PROBE.read_text(encoding="utf-8"))


def _thresholds() -> dict:
    import yaml

    data = yaml.safe_load(THRESHOLDS.read_text(encoding="utf-8")) or {}
    return data.get("thresholds") or {}


def test_calibrated_thresholds_match_the_measurement() -> None:
    table = _probe()["templates"]
    thresholds = _thresholds()
    for template_id, expected in CALIBRATED.items():
        info = table.get(template_id)
        assert info is not None, f"实测表里没有 {template_id}"
        assert thresholds.get(template_id) == expected, (
            f"{template_id} 阈值被改了：{thresholds.get(template_id)} != 实测标定 {expected}")
        negative_max = info["negative_max"]
        hit_min = info["hit_min"]
        assert negative_max is not None and hit_min is not None, f"{template_id} 实测数据缺失"
        assert negative_max < expected <= hit_min, (
            f"{template_id} 的阈值 {expected} 落在实测窗口外："
            f"负样本最高 {negative_max} / 正样本最低 {hit_min}")


def test_calibrated_threshold_has_enough_margin() -> None:
    """余量必须大于噪声下限，否则这个标定不值得采用。"""
    table = _probe()["templates"]
    for template_id, expected in CALIBRATED.items():
        info = table[template_id]
        margin_negative = expected - float(info["negative_max"])
        margin_positive = float(info["hit_min"]) - expected
        assert margin_negative >= 0.05, f"{template_id} 对负样本余量太小：{margin_negative:.4f}"
        assert margin_positive >= 0.005, f"{template_id} 对正样本余量太小：{margin_positive:.4f}"


def test_live_spot_check_map_anchor() -> None:
    """现场复核：真实 map 帧命中、真实 world 帧不命中（素材缺失则跳过）。"""
    if not REAL_INDEX.exists() or not MAP_FRAME.exists():
        pytest.skip("本地没有真实模板/真实帧（按 .gitignore 不入库）")
    import yaml

    from astralpilot.core.types import Frame
    from astralpilot.perception.assets import AssetStore
    from astralpilot.perception.matcher import TemplateMatcher

    entries = {item["template_id"]: item for item in
               (yaml.safe_load(REAL_INDEX.read_text(encoding="utf-8")) or {}).get("templates") or []}
    entry = entries.get("real/map/title_real")
    assert entry is not None, "real/map/title_real 未登记"
    template_path = Path(entry["path"])
    assert template_path.is_file(), f"模板文件缺失：{template_path}"
    template = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
    assert template is not None

    store = AssetStore(namespaces=("mock", "real"))
    store.load_index(force=True)
    matcher = TemplateMatcher(store)
    threshold = _thresholds()["real/map/title_real"]

    def score(frame_path: Path) -> float:
        image = cv2.imread(str(frame_path))
        assert image is not None, f"读不出真实帧：{frame_path}"
        hits = matcher.match_one(Frame(image=image), "real/map/title_real", threshold=threshold)
        return max((h.score for h in hits), default=0.0)

    positives = sorted((ROOT / "data" / "real_frames" / "map_live_20261130").glob("*.png"))
    assert positives, "找不到真实 map 帧"
    for path in positives:
        assert score(path) >= threshold, f"{path.name} 未命中（{score(path):.4f} < {threshold}）"
    if NON_MAP_FRAME.exists():
        assert score(NON_MAP_FRAME) < threshold, (
            f"world 帧误命中 map 锚点（{score(NON_MAP_FRAME):.4f} >= {threshold}）")