"""认一认：模板匹配与素材库的测试（含抗扰动与多分辨率）。"""

from __future__ import annotations

import csv
import hashlib

import cv2
import numpy as np
import yaml

from astralpilot.core.types import LOGICAL_H, LOGICAL_W, Frame, Rect
from astralpilot.perception.assets import AssetStore
from astralpilot.perception.matcher import MatcherConfig, TemplateMatcher
from astralpilot.perception.uinet import dataset as uinet_dataset
from astralpilot.perception.uinet.dataset import UiDataset


def test_store_loads_index_and_files(store, fake_screens):
    ids = store.template_ids()
    assert len(ids) == len(fake_screens) * 2
    st = store.stats()
    assert st["missing_files"] == [], st["missing_files"]
    a = store.get("mock/menu/btn_main")
    assert a.kind == "button" and a.text == "开始"
    assert a.rect is not None and a.rect.w > 0


def test_shared_index_respects_requested_namespace(tmp_path):
    entries = [
        {"template_id": "mock/menu/btn_main"},
        {"template_id": "real/sign_in/btn_sign"},
        {"template_id": "shared_button"},
    ]
    (tmp_path / "index.yaml").write_text(
        yaml.safe_dump({"templates": entries}, allow_unicode=True), encoding="utf-8")
    store = AssetStore(root=tmp_path, namespaces=("real",))
    assert set(store.template_ids()) == {"real/sign_in/btn_sign", "shared_button"}


def test_directory_fallback_does_not_duplicate_indexed_timestamped_file(tmp_path):
    directory = tmp_path / "real" / "battle"
    directory.mkdir(parents=True)
    path = directory / "wave_counter_1795491401437905700.png"
    cv2.imwrite(str(path), np.zeros((55, 150, 3), np.uint8))
    (tmp_path / "real" / "index.yaml").write_text(
        yaml.safe_dump({"templates": [{
            "template_id": "real/battle/wave_counter",
            "path": str(path),
        }]}, allow_unicode=True),
        encoding="utf-8",
    )
    store = AssetStore(root=tmp_path, namespaces=("real",))
    assert store.template_ids() == ["real/battle/wave_counter"]


def test_match_finds_button_at_expected_location(store, frame_factory, fake_screens):
    m = TemplateMatcher(store, MatcherConfig(default_threshold=0.80))
    f = frame_factory("menu")
    hits = m.match_one(f, "mock/menu/btn_main")
    assert hits, "模板未命中"
    exp = fake_screens["menu"][3]
    hit = hits[0]
    assert abs(hit.rect.x - exp[0]) <= 3 and abs(hit.rect.y - exp[1]) <= 3
    assert hit.score > 0.9


def test_match_many_only_returns_current_screen_templates(store, frame_factory):
    m = TemplateMatcher(store, MatcherConfig(default_threshold=0.80))
    f = frame_factory("battle")
    hits = m.match_many(f, use_expected_rect=True)
    ids = {h.template_id for h in hits}
    assert any("battle" in i for i in ids)
    assert not any("menu/btn_main" in i for i in ids), f"跨界面误检: {ids}"


def test_match_survives_ui_shift_and_brightness(store, draw_screen_fn):
    """版本更新/亮度变化下模板匹配仍应命中（靠多尺度 + search 区）。"""
    m = TemplateMatcher(store, MatcherConfig(default_threshold=0.78, use_pyramid=True))
    for jitter, bright in [(0, 0), (6, 0), (0, 25), (6, -20), (12, 10)]:
        img = draw_screen_fn("panel", jitter=jitter, brightness=bright, seed=3)
        f = Frame(image=img, seq=1, source="fake")
        hits = m.match_one(f, "mock/panel/btn_main", threshold=0.70)
        assert hits, f"jitter={jitter} brightness={bright} 时未命中"


def test_match_at_other_resolution_uses_logical_space(store, draw_screen_fn, fake_screens):
    """2560x1440 的真实帧缩放到逻辑空间后，命中坐标必须仍是逻辑坐标。"""
    m = TemplateMatcher(store, MatcherConfig(default_threshold=0.78))
    img = draw_screen_fn("world", size=(2560, 1440))
    f = Frame(image=img, seq=1, source="fake")
    assert f.logical.shape == (LOGICAL_H, LOGICAL_W, 3)
    hits = m.match_one(f, "mock/world/btn_main", threshold=0.72)
    assert hits, "非 1080p 分辨率下未命中"
    exp = fake_screens["world"][3]
    assert abs(hits[0].rect.cx - (exp[0] + exp[2] // 2)) <= 8


def test_nms_removes_duplicate_hits(store, frame_factory):
    m = TemplateMatcher(store, MatcherConfig())
    f = frame_factory("menu")
    raw = m.match_one(f, "mock/menu/btn_main", threshold=0.5)
    dedup = TemplateMatcher.nms(raw, iou_thr=0.35)
    assert len(dedup) <= len(raw)
    assert len(dedup) >= 1
    for a in dedup:
        for b in dedup:
            if a is not b:
                assert a.rect.iou(b.rect) < 0.35


def test_pyramid_is_faster_than_fullscan(store, frame_factory):
    f = frame_factory("world")
    ids = store.template_ids()
    fast = TemplateMatcher(store, MatcherConfig(default_threshold=0.80, use_pyramid=True))
    slow = TemplateMatcher(store, MatcherConfig(default_threshold=0.80, use_pyramid=False))
    for m in (fast, slow):  # 预热
        m.match_many(f, ids, use_expected_rect=False)
    import time

    t0 = time.perf_counter()
    for _ in range(5):
        fast.match_many(f, ids, use_expected_rect=False)
    t_fast = (time.perf_counter() - t0) / 5
    t0 = time.perf_counter()
    for _ in range(5):
        slow.match_many(f, ids, use_expected_rect=False)
    t_slow = (time.perf_counter() - t0) / 5
    assert len(fast.match_many(f, ids, use_expected_rect=False)) > 0
    assert t_fast < t_slow, f"金字塔没有加速: {t_fast*1000:.1f}ms vs {t_slow*1000:.1f}ms"


def test_color_match_finds_blob(frame_factory, draw_screen_fn):
    img = draw_screen_fn("world")
    cv2.circle(img, (1200, 400), 18, (60, 215, 240), -1)  # 黄色（BGR）
    f = Frame(image=img, seq=1)
    hits = TemplateMatcher.match_color(f, ((18, 120, 150), (36, 255, 255)),
                                       region=Rect(1000, 300, 400, 300), min_area=40)
    assert hits
    assert abs(hits[0].rect.cx - 1200) < 25 and abs(hits[0].rect.cy - 400) < 25


def test_feature_match_survives_global_scale(store, draw_screen_fn):
    t = store.get("mock/menu/logo")
    store.ensure_loaded(t)
    img = draw_screen_fn("menu")
    scaled = cv2.resize(img, None, fx=1.12, fy=1.12)
    scaled = cv2.resize(scaled, (LOGICAL_W, LOGICAL_H))
    f = Frame(image=scaled, seq=1)
    hit = TemplateMatcher.match_feature(f, t, min_matches=8, algo="sift")
    assert hit is not None, "SIFT 特征点匹配在 1.12x 整体缩放下失效"
    assert hit.score > 0.15


def _write_uinet_dataset(root, entries):
    images = root / "images"
    images.mkdir()
    with (root / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        for filename, screen_id, labels, value in entries:
            ok, encoded = cv2.imencode(".png", np.full((8, 8, 3), value, dtype=np.uint8))
            assert ok
            (images / filename).write_bytes(encoded.tobytes())
            writer.writerow([filename, screen_id, labels, "train"])


def _uinet_hashes(dataset):
    return {hashlib.sha256(path.read_bytes()).hexdigest() for path, _ in dataset.items}


def test_uinet_split_keeps_identical_content_together(tmp_path):
    entries = [(f"frame_{i:02d}.png", "world", "world", i) for i in range(12)]
    entries.append(("frame_01_copy.png", "world", "world", 0))
    _write_uinet_dataset(tmp_path, entries)
    train = UiDataset([tmp_path], ["world"], split="train", val_ratio=0.2, seed=0)
    val = UiDataset([tmp_path], ["world"], split="val", val_ratio=0.2, seed=0)

    assert len(train) + len(val) == 13
    assert not (_uinet_hashes(train) & _uinet_hashes(val))
    partitions = {}
    for name, dataset in (("train", train), ("val", val)):
        for path, _ in dataset.items:
            partitions.setdefault(path.name, set()).add(name)
    assert partitions["frame_00.png"] == partitions["frame_01_copy.png"]

    repeated_train = UiDataset([tmp_path], ["world"], split="train", val_ratio=0.2, seed=0)
    repeated_val = UiDataset([tmp_path], ["world"], split="val", val_ratio=0.2, seed=0)
    assert [p.name for p, _ in repeated_train.items] == [p.name for p, _ in train.items]
    assert [p.name for p, _ in repeated_val.items] == [p.name for p, _ in val.items]


def test_uinet_split_does_not_expand_one_seed_into_whole_class(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    shared, encoded = cv2.imencode(".png", np.full((16, 16, 3), 90, dtype=np.uint8))
    assert shared
    rows = []
    for index in range(8):
        filename = f"duplicates_{index}.png"
        (images / filename).write_bytes(encoded.tobytes())
        rows.append([filename, "world", "world", "train"])
    for index in range(8):
        filename = f"unique_{index}.png"
        image = np.zeros((16, 16, 3), dtype=np.uint8)
        cv2.rectangle(image, (index, 2), (index + 5, 12), (30 + index * 20, 180, 90), -1)
        cv2.circle(image, (12, 4 + index), 2, (220, 40 + index * 15, 30), -1)
        ok, data = cv2.imencode(".png", image)
        assert ok
        (images / filename).write_bytes(data.tobytes())
        rows.append([filename, "world", "world", "train"])
    rows.insert(0, ["duplicates.png", "world", "world", "train"])
    with (tmp_path / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        writer.writerows(rows)

    train = UiDataset([tmp_path], ["world"], split="train", val_ratio=0.2, seed=0)
    val = UiDataset([tmp_path], ["world"], split="val", val_ratio=0.2, seed=0)

    assert len(val) == 3
    assert len(train) == 13
    assert all(not path.name.startswith("duplicates_") for path, _ in val.items)


def test_uinet_split_groups_identical_content_across_labels(tmp_path):
    entries = [
        ("shared.png", "world", "world", 7),
        ("shared.png", "battle", "battle", 7),
    ]
    for label, offset in (("world", 20), ("battle", 40)):
        entries.extend((f"z{label}_{i}.png", label, label, offset + i) for i in range(6))
    _write_uinet_dataset(tmp_path, entries)
    labels = ["battle", "world"]
    train = UiDataset([tmp_path], labels, split="train", val_ratio=0.2, seed=0)
    val = UiDataset([tmp_path], labels, split="val", val_ratio=0.2, seed=0)

    assert len(train) + len(val) == 14
    assert not (_uinet_hashes(train) & _uinet_hashes(val))
    partitions = {}
    for name, dataset in (("train", train), ("val", val)):
        for path, _ in dataset.items:
            partitions.setdefault(path.name, set()).add(name)
    assert sum(path.name == "shared.png" for path, _ in train.items + val.items) == 2
    assert partitions["shared.png"] in ({"train"}, {"val"})


def test_uinet_split_keeps_training_primary_for_cross_label_group(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    ok, shared = cv2.imencode(".png", np.full((16, 16, 3), 90, dtype=np.uint8))
    assert ok
    (images / "shared.png").write_bytes(shared.tobytes())
    rows = []
    for index in range(4):
        filename = f"shared_{index}.png"
        (images / filename).write_bytes(shared.tobytes())
        rows.append([filename, "world", "world;battle", "train"])
    for index in range(4):
        filename = f"battle_{index}.png"
        image = np.zeros((16, 16, 3), dtype=np.uint8)
        cv2.rectangle(image, (index, 2), (index + 6, 13), (30 + index * 40, 180, 90), -1)
        cv2.circle(image, (12, 4 + index), 2, (220, 40 + index * 30, 30), -1)
        ok, data = cv2.imencode(".png", image)
        assert ok
        (images / filename).write_bytes(data.tobytes())
        rows.append([filename, "battle", "battle", "train"])
    with (tmp_path / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        writer.writerows(rows)

    train = UiDataset([tmp_path], ["battle", "world"], split="train", val_ratio=0.2, seed=0)
    val = UiDataset([tmp_path], ["battle", "world"], split="val", val_ratio=0.2, seed=0)

    assert train.label_counts()["world"] == 4
    assert val.label_counts()["world"] == 0
    assert len(train) + len(val) == 8


def test_validation_group_selection_covers_secondary_labels(tmp_path):
    rows = [(tmp_path / f"map_{index}.png", [0], "map") for index in range(8)]
    rows.extend([
        (tmp_path / "network.png", [1], "network_error"),
        (tmp_path / "network_map.png", [1, 0], "network_error"),
    ])
    groups = {0: list(range(8)), 1: [8], 2: [9]}

    val_idx = uinet_dataset._select_validation_groups(
        rows, groups, ["map", "network_error"], val_ratio=0.2, seed=0
    )

    assert val_idx == {9}
    assert sum(0 in rows[index][1] for index in range(10) if index not in val_idx) == 8
    assert sum(1 in rows[index][1] for index in range(10) if index not in val_idx) == 1


def test_uinet_split_keeps_near_duplicate_content_together(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    rows = []
    for index in range(10):
        base = np.zeros((96, 128, 3), dtype=np.uint8)
        cv2.rectangle(base, (8 + index * 2, 8), (48 + index * 2, 42), (30 + index * 8, 80, 140), -1)
        cv2.circle(base, (86, 62), 18 + index, (180, 60 + index * 5, 40), -1)
        cv2.putText(base, f"UI{index}", (12, 82), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 1)
        near = cv2.convertScaleAbs(base, alpha=0.98, beta=3)
        noise = np.random.RandomState(index).normal(0, 2, near.shape)
        near = np.clip(near.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        ok, jpeg = cv2.imencode(".jpg", near, [cv2.IMWRITE_JPEG_QUALITY, 85])
        assert ok
        near = cv2.imdecode(jpeg, cv2.IMREAD_COLOR)
        for suffix, image in (("a", base), ("b", near)):
            filename = f"pair_{index:02d}_{suffix}.png"
            ok, encoded = cv2.imencode(".png", image)
            assert ok
            (images / filename).write_bytes(encoded.tobytes())
            rows.append([filename, "world", "world", "train"])
    with (tmp_path / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "screen_id", "labels", "split"])
        writer.writerows(rows)

    train = UiDataset([tmp_path], ["world"], split="train", val_ratio=0.2, seed=0)
    val = UiDataset([tmp_path], ["world"], split="val", val_ratio=0.2, seed=0)
    partitions = {}
    for name, dataset in (("train", train), ("val", val)):
        for path, _ in dataset.items:
            partitions.setdefault(path.name, set()).add(name)

    assert len(train) + len(val) == 20
    for index in range(10):
        assert partitions[f"pair_{index:02d}_a.png"] == partitions[f"pair_{index:02d}_b.png"]


def test_perceptual_hash_separates_near_and_distinct_images():
    base = np.zeros((96, 128, 3), dtype=np.uint8)
    cv2.rectangle(base, (10, 10), (60, 55), (40, 120, 220), -1)
    cv2.circle(base, (90, 70), 22, (220, 80, 40), -1)
    near = cv2.convertScaleAbs(base, alpha=0.97, beta=4)
    distinct = np.full_like(base, 210)
    for row in range(0, 96, 12):
        cv2.line(distinct, (0, row), (127, row), (10, 10, 10), 2)

    base_hash = uinet_dataset.perceptual_hash(base)
    near_hash = uinet_dataset.perceptual_hash(near)
    distinct_hash = uinet_dataset.perceptual_hash(distinct)

    assert (base_hash ^ near_hash).bit_count() <= 5
    assert (base_hash ^ distinct_hash).bit_count() > 5


def test_image_hash_cache_invalidates_when_file_changes(tmp_path):
    path = tmp_path / "frame.png"
    path.write_bytes(b"first")
    first = uinet_dataset._image_hashes(path)
    path.write_bytes(b"second and longer")

    second = uinet_dataset._image_hashes(path)

    assert first[0] != second[0]
    assert first[1] is None and second[1] is None
