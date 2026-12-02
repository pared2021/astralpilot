"""JSONL 标注导入训练数据集的完整性、去重与失败原子性测试。"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from astralpilot.learning.jsonl_dataset import LabelImportError, import_labels_jsonl, main


def make_frame(path: Path, seed: int = 0) -> dict:
    image = np.full((90, 160, 3), (20 + seed, 40, 60), dtype=np.uint8)
    assert cv2.imwrite(str(path), image)
    return {
        "id": seed + 1,
        "kind": "human",
        "screen_id": "world",
        "labels": ["world"],
        "frame_path": str(path),
        "frame_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "meta": {},
    }


def write_jsonl(path: Path, records: list[dict]) -> Path:
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")
    return path


def read_csv(root: Path) -> list[dict[str, str]]:
    with (root / "labels.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_import_verifies_hashes_deduplicates_and_loads_with_uinet(tmp_path):
    first = make_frame(tmp_path / "first.png", 0)
    second = make_frame(tmp_path / "second.png", 1)
    second["screen_id"] = "map"
    second["labels"] = ["map"]
    source = write_jsonl(tmp_path / "labels.jsonl", [first, first, second])
    out = tmp_path / "dataset"

    report = import_labels_jsonl([source], out, check_dataset=True)

    assert report["records_seen"] == 3
    assert report["imported"] == 2
    assert report["duplicates"] == 1
    assert report["non_fixture_records_imported"] == 2
    assert report["input_controller_created"] is False
    assert report["keyboard_mouse_input_sent_to_game"] is False
    assert report["dataset_check"]["loadable"] is True
    assert report["dataset_check"]["train_items"] + report["dataset_check"]["val_items"] == 2
    rows = read_csv(out)
    assert {row["screen_id"] for row in rows} == {"world", "map"}
    assert len(list((out / "images").glob("*.png"))) == 2
    assert hashlib.sha256((out / "labels.csv").read_bytes()).hexdigest() == report["labels_csv_sha256"]


def test_fixture_is_excluded_unless_explicitly_allowed(tmp_path):
    frame = make_frame(tmp_path / "fixture.png")
    frame["meta"] = {"fixture": True}
    source = write_jsonl(tmp_path / "fixture.jsonl", [frame])
    rejected_out = tmp_path / "rejected"

    with pytest.raises(LabelImportError, match="没有可导入"):
        import_labels_jsonl([source], rejected_out)
    assert not rejected_out.exists()

    accepted_out = tmp_path / "accepted"
    report = import_labels_jsonl([source], accepted_out, allow_fixtures=True)
    assert report["fixture_records_imported"] == 1
    assert read_csv(accepted_out)[0]["source"] == "jsonl:fixture:human"


def test_relative_frame_path_is_resolved_from_jsonl_directory(tmp_path):
    frame = make_frame(tmp_path / "frame.png")
    frame["frame_path"] = "frame.png"
    source = write_jsonl(tmp_path / "labels.jsonl", [frame])

    report = import_labels_jsonl([source], tmp_path / "dataset")

    assert report["imported"] == 1


@pytest.mark.parametrize("mutation,match", [
    (lambda record: record.update(frame_sha256="0" * 64), "画面哈希不符"),
    (lambda record: record.update(labels=[]), "labels 必须是非空列表"),
    (lambda record: record.update(labels=[1]), "labels 必须全部是字符串"),
    (lambda record: record.update(frame_path=str(Path(__file__).with_name("missing.png"))), "读取画面失败"),
])
def test_invalid_record_fails_without_publishing_dataset(tmp_path, mutation, match):
    frame = make_frame(tmp_path / "frame.png")
    mutation(frame)
    source = write_jsonl(tmp_path / "labels.jsonl", [frame])
    out = tmp_path / "dataset"

    with pytest.raises(LabelImportError, match=match):
        import_labels_jsonl([source], out)

    assert not out.exists()
    assert not list(tmp_path.glob(".dataset.tmp-*"))


def test_malformed_json_fails_without_publishing_dataset(tmp_path):
    source = tmp_path / "broken.jsonl"
    source.write_text('{"kind": "human"\n', encoding="utf-8")
    out = tmp_path / "dataset"

    with pytest.raises(LabelImportError, match="JSON 解析失败"):
        import_labels_jsonl([source], out)

    assert not out.exists()


def test_same_image_with_conflicting_labels_is_rejected(tmp_path):
    first = make_frame(tmp_path / "first.png")
    second = dict(first)
    second["screen_id"] = "map"
    second["labels"] = ["map"]
    source = write_jsonl(tmp_path / "labels.jsonl", [first, second])

    with pytest.raises(LabelImportError, match="同一画面标签冲突"):
        import_labels_jsonl([source], tmp_path / "dataset")


def test_nonempty_output_is_never_overwritten(tmp_path):
    frame = make_frame(tmp_path / "frame.png")
    source = write_jsonl(tmp_path / "labels.jsonl", [frame])
    out = tmp_path / "dataset"
    out.mkdir()
    (out / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError, match="输出目录必须不存在或为空"):
        import_labels_jsonl([source], out)

    assert (out / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_cli_prints_report_and_returns_nonzero_for_invalid_input(tmp_path, capsys):
    frame = make_frame(tmp_path / "frame.png")
    source = write_jsonl(tmp_path / "labels.jsonl", [frame])
    out = tmp_path / "dataset"

    assert main(["--input", str(source), "--out", str(out), "--check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["imported"] == 1 and report["dataset_check"]["loadable"] is True

    frame["frame_sha256"] = "0" * 64
    write_jsonl(source, [frame])
    assert main(["--input", str(source), "--out", str(tmp_path / "bad")]) == 1
    error = json.loads(capsys.readouterr().out)
    assert error["error"] == "LabelImportError"


def test_cli_redirected_stdout_is_utf8(tmp_path):
    frame = make_frame(tmp_path / "frame.png")
    source = write_jsonl(tmp_path / "labels.jsonl", [frame])
    result = subprocess.run(
        [sys.executable, "-m", "astralpilot.learning.jsonl_dataset",
         "--input", str(source), "--out", str(tmp_path / "dataset")],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    report = json.loads(result.stdout.decode("utf-8"))
    assert report["provenance_note"] == "non_fixture 仅表示未标记为 fixture，不单独证明真实游戏来源"
