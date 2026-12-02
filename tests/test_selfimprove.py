"""自训练事务回归：仅临时目录/SQLite 与 mock 训练，不加载或训练真实模型。"""

from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call

import pytest

from astralpilot import cli
from astralpilot.core import config
from astralpilot.core.config import Config
from astralpilot.learning import selfimprove
from astralpilot.learning.selfimprove import (
    IterationConfig,
    IterationLockError,
    IterationReport,
    SelfImprover,
    model_iteration_lock,
    publish_model_directory,
    select_holdout_labels,
    validate_model_artifacts,
)
from astralpilot.memory import experience
from astralpilot.memory.experience import ExperienceStore, LabelRecord

FIELDS = ["filename", "screen_id", "labels", "split", "source"]
MODEL_FILES = ("uinet.pt", "uinet_best.pt", "uinet.onnx", "uinet_ood.npz", "train_report.json")


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    # 包括 iteration_history.json 在内的相对路径全部落入临时目录。
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(Config, "load", Mock(return_value=Config()))
    # 替换整个训练模块，保证即使测试配置错误也绝不触发真实训练/模型导入。
    package = ModuleType("astralpilot.perception.uinet")
    package.__path__ = []
    dataset = ModuleType("astralpilot.perception.uinet.dataset")
    dataset.discover_labels = Mock(return_value=["screen,one"])
    trainer = ModuleType("astralpilot.perception.uinet.train")
    trainer.TrainConfig = Mock(side_effect=lambda **kw: SimpleNamespace(**kw))
    trainer.train = Mock(side_effect=AssertionError("unexpected training call"))
    for module in (package, dataset, trainer):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return SimpleNamespace(dataset=dataset, trainer=trainer)


def add_label(db, root, name, *, confidence=1.0, missing=False):
    path = root / f"{name}.png"
    if not missing:
        path.write_bytes(name.encode())
    return db.add_label(LabelRecord(str(path), "screen,one", 'label,"quoted"\nsecond',
                                    "human", confidence=confidence))


def test_rejected_labels_are_not_pending_training(exp_db, tmp_path):
    frame = tmp_path / "rejected.png"
    frame.write_bytes(b"rejected frame")
    rejected = exp_db.add_label(LabelRecord(
        str(frame), "battle", "unknown;phone_menu", "rejected",
        teacher="real_mode_gate", confidence=1.0,
    ))
    human = add_label(exp_db, tmp_path, "human")

    stats = exp_db.label_stats()
    assert stats["total"] == 2
    assert stats["pending"] == 1
    assert stats["per_kind"] == {"rejected": 1, "human": 1}
    assert [row["id"] for row in exp_db.pending_labels()] == [human]
    assert rejected != human


def states(db):
    return {r["id"]: r["consumed"] for r in db._conn.execute("SELECT id, consumed FROM labels")}


def read_csv(root):
    with (root / "labels.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def make_base(root, count):
    (root / "images").mkdir(parents=True, exist_ok=True)
    with (root / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for n in range(count):
            name = f"frame,{n}.png"
            (root / "images" / name).write_bytes(f"base image {n}".encode())
            writer.writerow({"filename": name, "screen_id": "screen,one", "labels": 'base,"label"',
                             "split": "val" if n == 0 else "train", "source": "test"})


def model_bytes(root):
    return {name: (root / name).read_bytes() for name in MODEL_FILES if (root / name).exists()}


def test_model_iteration_lock_is_cross_process(tmp_path):
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    script = """
import sys
from astralpilot.learning.selfimprove import IterationLockError, model_iteration_lock
try:
    with model_iteration_lock(sys.argv[1]):
        print("acquired")
except IterationLockError:
    print("busy")
"""

    with model_iteration_lock(model_dir):
        busy = subprocess.run(
            [sys.executable, "-c", script, str(model_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
    assert busy.returncode == 0, busy.stderr
    assert busy.stdout.strip() == "busy"

    free = subprocess.run(
        [sys.executable, "-c", script, str(model_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert free.returncode == 0, free.stderr
    assert free.stdout.strip() == "acquired"


def test_busy_iteration_lock_has_no_training_or_data_side_effects(iteration, monkeypatch):
    env = iteration

    @contextmanager
    def busy_lock(*_args, **_kwargs):
        raise IterationLockError("another iteration is running")
        yield

    monkeypatch.setattr(selfimprove, "model_iteration_lock", busy_lock)
    before = model_bytes(env.models)

    rep = env.imp.run_iteration(force=True)

    assert not rep.accepted and not rep.trained and not rep.rolled_back
    assert "迭代锁获取失败" in rep.reason
    env.train.assert_not_called()
    assert states(env.db)[env.new] == 0
    assert model_bytes(env.models) == before
    assert env.db.model_versions() == env.versions


def test_publish_model_directory_swaps_complete_set_and_preserves_extra_files(tmp_path):
    target = tmp_path / "models"
    staging = tmp_path / ".models_staging_test"
    target.mkdir()
    staging.mkdir()
    old = {name: f"old {name}".encode() for name in MODEL_FILES}
    new = {name: f"new {name}".encode() for name in MODEL_FILES}
    for name, data in old.items():
        (target / name).write_bytes(data)
    for name, data in new.items():
        (staging / name).write_bytes(data)
    (target / "unrelated.txt").write_text("keep", encoding="utf-8")
    (staging / "new_extra.txt").write_text("new", encoding="utf-8")

    publish_model_directory(staging, target)

    assert model_bytes(target) == new
    assert (target / "unrelated.txt").read_text(encoding="utf-8") == "keep"
    assert (target / "new_extra.txt").read_text(encoding="utf-8") == "new"
    assert not staging.exists()


def test_publish_failure_restores_old_directory(tmp_path, monkeypatch):
    target = tmp_path / "models"
    staging = tmp_path / ".models_staging_test"
    target.mkdir()
    staging.mkdir()
    old = {name: f"old {name}".encode() for name in MODEL_FILES}
    for name, data in old.items():
        (target / name).write_bytes(data)
        (staging / name).write_bytes(f"new {name}".encode())
    (target / "unrelated.txt").write_text("keep", encoding="utf-8")
    original_rename = Path.rename

    def fail_staging_swap(self, destination):
        if self.resolve() == staging.resolve():
            raise OSError("simulated swap failure")
        return original_rename(self, destination)

    monkeypatch.setattr(Path, "rename", fail_staging_swap)
    with pytest.raises(OSError, match="simulated swap failure"):
        publish_model_directory(staging, target)

    assert model_bytes(target) == old
    assert (target / "unrelated.txt").read_text(encoding="utf-8") == "keep"


def test_validate_model_artifacts_rejects_incomplete_or_mismatched_output(tmp_path):
    for name in MODEL_FILES:
        (tmp_path / name).write_bytes(name.encode())
    (tmp_path / "uinet_best.pt").unlink()
    with pytest.raises(RuntimeError, match="训练产物不完整"):
        validate_model_artifacts(tmp_path, {"onnx": str(tmp_path / "uinet.onnx")})

    (tmp_path / "uinet_best.pt").write_bytes(b"best")
    with pytest.raises(RuntimeError, match="ONNX 导出未完成"):
        validate_model_artifacts(tmp_path, {"onnx": str(tmp_path / "old.onnx")})


@pytest.fixture
def iteration(tmp_path, exp_db, sandbox):
    base = tmp_path / "base"
    make_base(base, 49)
    models = tmp_path / "models"
    models.mkdir()
    previous = {"val": {"acc": 0.96}, "open_set": {"auroc": 0.9}, "trained_at": "old"}
    for name in MODEL_FILES:
        (models / name).write_bytes(f"old {name}".encode())
    (models / "train_report.json").write_text(json.dumps(previous), encoding="utf-8")
    (models / "unrelated.txt").write_text("keep", encoding="utf-8")
    old = add_label(exp_db, tmp_path, "old")
    exp_db.mark_labels_consumed([old])
    new = add_label(exp_db, tmp_path, "new")
    missing = add_label(exp_db, tmp_path, "missing", missing=True)
    exp_db.record_model_version(previous, notes="old-version")
    icfg = IterationConfig(dataset_dir=str(base), merged_dir=str(tmp_path / "merged"),
                           model_dir=str(models), epochs=3, batch_size=8, device="cpu")
    imp = SelfImprover(exp_db, Config(), icfg)
    env = SimpleNamespace(imp=imp, db=exp_db, base=base, models=models, old=old, new=new,
                          missing=missing, before=model_bytes(models), concurrent={},
                          versions=exp_db.model_versions(), train=sandbox.trainer.train,
                          trainer=sandbox.trainer, discover=sandbox.dataset.discover_labels)
    env.report = {"val": {"acc": 0.97, "f1_macro_top1": 0.96},
                  "open_set": {"auroc": 0.92, "fpr95": 0.1}, "dataset": {"total": 50},
                  "trained_at": "new", "onnx": str(models / "uinet.onnx")}

    def fake_train(roots, cfg, **kwargs):
        assert states(exp_db)[new] == 1
        assert Path(roots[0]).parent == Path(icfg.merged_dir)
        assert Path(roots[0]) != Path(icfg.merged_dir)
        assert len(read_csv(Path(roots[0]))) == 50
        staging = Path(cfg.out_dir)
        assert staging != Path(models)
        assert staging.parent == Path(models).parent
        assert staging.name.startswith(".models_staging_")
        assert kwargs["labels"] == ["screen,one"]
        for name in MODEL_FILES:
            (staging / name).write_bytes(f"new {name}".encode())
        env.report["onnx"] = str(staging / "uinet.onnx")
        # 模拟训练期间另一个数据库连接新增的标签，含已被其他使用者消费的标签。
        other = ExperienceStore(exp_db.path)
        try:
            pending = add_label(other, tmp_path, "parallel-pending")
            consumed = add_label(other, tmp_path, "parallel-consumed")
            other.mark_labels_consumed([consumed])
            env.concurrent = {pending: 0, consumed: 1}
        finally:
            other.close()
        return env.report

    env.fake_train = fake_train
    env.train.side_effect = fake_train
    return env


def test_mark_labels_consumed_is_reversible_and_atomic(exp_db, tmp_path):
    a, b = [add_label(exp_db, tmp_path, name) for name in ("a", "b")]
    assert exp_db.mark_labels_consumed(iter([a, b])) == 2
    assert states(exp_db) == {a: 1, b: 1}
    assert exp_db.mark_labels_consumed([a], consumed=False) == 1
    assert states(exp_db) == {a: 0, b: 1}
    assert exp_db.mark_labels_consumed([]) == 0
    exp_db.mark_labels_consumed([b], consumed=False)
    exp_db._conn.execute(f"CREATE TRIGGER reject_update BEFORE UPDATE ON labels WHEN NEW.id={b} "
                         "BEGIN SELECT RAISE(ABORT, 'test update failure'); END")
    exp_db._conn.commit()
    with pytest.raises(sqlite3.IntegrityError, match="test update failure"):
        exp_db.mark_labels_consumed([a, b])
    assert states(exp_db) == {a: 0, b: 0}
    assert not exp_db._conn.in_transaction


def test_export_unique_files_csv_and_exact_consumption(exp_db, tmp_path, monkeypatch):
    good = add_label(exp_db, tmp_path, "good")
    low = add_label(exp_db, tmp_path, "low", confidence=0.2)
    missing = add_label(exp_db, tmp_path, "missing", missing=True)
    unwritable = add_label(exp_db, tmp_path, "unwritable")
    monkeypatch.setattr(experience.time, "time_ns", lambda: 123)
    out = tmp_path / "export"
    (out / "images").mkdir(parents=True)
    collision = out / "images" / f"human_{good:07d}_123.png"
    collision.write_bytes(b"existing image")
    original_open = Path.open

    def fail_image(path, mode="r", *args, **kwargs):
        if mode == "xb" and path.name.startswith(f"human_{unwritable:07d}_"):
            raise OSError("cannot write image")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_image)
    for consume in (False, False, True):
        rep = exp_db.export_training_set(out, min_confidence=0.8, consume=consume)
        assert rep == {"written": 1, "missing_frames": 2, "out": str(out), "label_ids": [good]}
        assert states(exp_db) == {good: int(consume), low: 0, missing: 0, unwritable: 0}
    rows = read_csv(out)
    assert len(rows) == 3
    assert len({r["filename"] for r in rows}) == 3
    assert all(r["screen_id"] == "screen,one" and r["labels"] == 'label,"quoted"\nsecond' for r in rows)
    assert all((out / "images" / r["filename"]).read_bytes() == b"good" for r in rows)
    assert collision.read_bytes() == b"existing image"


@pytest.mark.parametrize("stage", ["row", "close"])
def test_export_csv_failure_never_consumes(exp_db, tmp_path, monkeypatch, stage):
    new = add_label(exp_db, tmp_path, "new")
    out = tmp_path / "export"
    if stage == "row":
        writer = Mock()
        writer.writerow.side_effect = [None, OSError("CSV failed")]
        monkeypatch.setattr(experience.csv, "writer", Mock(return_value=writer))
    else:
        from contextlib import contextmanager

        original_open = Path.open

        @contextmanager
        def fail_close(path, *args, **kwargs):
            with original_open(path, *args, **kwargs) as f:
                yield f
            raise OSError("CSV failed")

        monkeypatch.setattr(Path, "open", lambda p, mode="r", *a, **kw:
                            fail_close(p, mode, *a, **kw) if p.name == "labels.csv"
                            else original_open(p, mode, *a, **kw))
    with pytest.raises(OSError, match="CSV failed"):
        exp_db.export_training_set(out)
    assert states(exp_db) == {new: 0}


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_export_partial_image_write_does_not_consume(exp_db, tmp_path, monkeypatch, error):
    from contextlib import contextmanager

    new = add_label(exp_db, tmp_path, "new")
    original_open = Path.open

    @contextmanager
    def interrupted_image(path, *args, **kwargs):
        with original_open(path, *args, **kwargs) as f:
            def write(_data):
                f.write(b"partial image")
                raise error("image write interrupted")

            yield SimpleNamespace(write=write)

    monkeypatch.setattr(Path, "open", lambda p, mode="r", *a, **kw:
                        interrupted_image(p, mode, *a, **kw) if mode == "xb"
                        else original_open(p, mode, *a, **kw))
    out = tmp_path / "export"
    if error is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            exp_db.export_training_set(out)
    else:
        result = exp_db.export_training_set(out)
        assert result["label_ids"] == [] and result["written"] == 0
        assert result["missing_frames"] == 1
    assert states(exp_db) == {new: 0}
    assert read_csv(out) == []


def test_merge_preserves_same_class_images_and_previous_runs(iteration, monkeypatch):
    env = iteration
    root = Path(env.imp.icfg.merged_dir)
    root.mkdir()
    (root / "labels.csv").write_text("previous dataset", encoding="utf-8")
    monkeypatch.setattr(selfimprove.time, "time_ns", lambda: 123)
    export = Mock(wraps=env.db.export_training_set)
    monkeypatch.setattr(env.db, "export_training_set", export)
    first = env.imp.build_merged_dataset()
    first_files = {p.relative_to(first["out"]): p.read_bytes()
                   for p in Path(first["out"]).rglob("*") if p.is_file()}
    second = env.imp.build_merged_dataset()
    assert first["out"] != second["out"]
    assert "123" in Path(first["out"]).name
    assert (root / "labels.csv").read_text(encoding="utf-8") == "previous dataset"
    assert first_files == {p.relative_to(first["out"]): p.read_bytes()
                           for p in Path(first["out"]).rglob("*") if p.is_file()}
    for merged in (first, second):
        assert merged["copied_from_base"] == 49
        assert merged["new_from_db"] == 1
        assert merged["total"] == 50
        assert merged["per_screen"] == {"screen,one": 50}
        assert merged["label_ids"] == [env.new]
        rows = read_csv(Path(merged["out"]))
        assert len({r["filename"] for r in rows}) == 50
        for n, row in enumerate(rows[:49]):
            assert row["filename"] == f"base_{n:07d}.png"
            assert row["labels"] == 'base,"label"'
            assert (Path(merged["out"]) / "images" / row["filename"]).read_bytes() == f"base image {n}".encode()
        assert rows[0]["split"] == "val"
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0}
    assert all(c.kwargs == {"min_confidence": 0.0, "consume": False} for c in export.call_args_list)


def test_merge_copy_failure_does_not_reuse_successful_image_names(iteration, monkeypatch):
    env = iteration
    copy = selfimprove.shutil.copyfile

    def fail_first(src, dst):
        if Path(src).name == "frame,0.png":
            raise OSError("base image unreadable")
        return copy(src, dst)

    monkeypatch.setattr(selfimprove.shutil, "copyfile", fail_first)
    merged = env.imp.build_merged_dataset()
    rows = read_csv(Path(merged["out"]))
    assert merged["copied_from_base"] == 48 and merged["total"] == 49
    assert merged["base_copy_failed"] == 1
    assert len({r["filename"] for r in rows}) == 49
    for n, row in enumerate(rows[:48]):
        assert row["filename"] == f"base_{n:07d}.png"
        path = Path(merged["out"]) / "images" / row["filename"]
        assert path.read_bytes() == f"base image {n + 1}".encode()
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0}


def test_merge_accepts_exporter_images_prefix(iteration):
    """真实导出器（mockgame/dataset_export）的 filename 带 images/ 前缀，必须能合并。"""
    env = iteration
    rows = read_csv(env.base)
    with (env.base / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            row["filename"] = "images/" + row["filename"]
            writer.writerow(row)
    merged = env.imp.build_merged_dataset()
    assert merged["copied_from_base"] == 49
    assert merged["base_copy_failed"] == 0
    assert merged["total"] == 50
    out = Path(merged["out"])
    base_rows = [r for r in read_csv(out) if r["source"] == "base"]
    assert len(base_rows) == 49
    for n, row in enumerate(base_rows):
        assert (out / "images" / row["filename"]).read_bytes() == f"base image {n}".encode()


def test_merge_prefix_layout_rejects_traversal(iteration):
    env = iteration
    with (env.base / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow({"filename": "images/../../outside.png", "screen_id": "world",
                         "labels": "world", "split": "train", "source": "test"})
    with pytest.raises(ValueError, match="越界"):
        env.imp.build_merged_dataset()


def test_backups_are_unique_and_include_best_checkpoint(iteration, monkeypatch):
    env = iteration
    monkeypatch.setattr(selfimprove.time, "time_ns", lambda: 987)
    first = env.imp._backup()
    (env.models / "uinet_best.pt").write_bytes(b"changed")
    second = env.imp._backup()
    assert first != second
    assert "987" in first.name
    assert model_bytes(first) == env.before
    assert (second / "uinet_best.pt").read_bytes() == b"changed"
    assert env.imp._rollback(None) is False
    assert (env.models / "uinet_best.pt").read_bytes() == b"changed"
    assert env.imp._rollback(first) is True
    assert model_bytes(env.models) == env.before


@pytest.mark.parametrize("failure", ["acc", "auroc", "missing_open", "empty_open", "null_open",
                                     "exception", "interrupt"])
def test_failed_iteration_restores_models_and_only_batch_ids(iteration, monkeypatch, failure):
    env = iteration
    mark = Mock(wraps=env.db.mark_labels_consumed)
    monkeypatch.setattr(env.db, "mark_labels_consumed", mark)

    def train(*args, **kwargs):
        report = env.fake_train(*args, **kwargs)
        if failure == "acc":
            report["val"]["acc"] = 0.93
        elif failure == "auroc":
            report["open_set"]["auroc"] = 0.84
        elif failure == "missing_open":
            del report["open_set"]
        elif failure == "empty_open":
            report["open_set"] = {}
        elif failure == "null_open":
            report["open_set"] = None
        elif failure == "exception":
            raise RuntimeError("mock training failed")
        elif failure == "interrupt":
            raise KeyboardInterrupt("mock training interrupted")
        return report

    env.train.side_effect = train
    rep = env.imp.run_iteration(force=True)
    assert not rep.accepted
    assert rep.rolled_back
    assert rep.trained is (failure not in ("exception", "interrupt"))
    assert rep.new_labels == 1 and rep.dataset_total == 50
    assert "已回滚" in rep.reason
    assert model_bytes(env.models) == env.before
    assert (env.models / "unrelated.txt").read_text(encoding="utf-8") == "keep"
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0, **env.concurrent}
    assert mark.call_args_list == [call([env.new]), call([env.new], consumed=False)]
    assert env.db.model_versions() == env.versions
    assert env.imp.history == [rep]
    history = config.resolve("data/iteration_history.json")
    assert json.loads(history.read_text(encoding="utf-8"))[0]["rolled_back"] is True


@pytest.mark.parametrize("failure", ["none", "missing", "wrong_path"])
def test_onnx_export_failure_restores_model_and_labels(iteration, failure):
    env = iteration
    def train(*args, **kwargs):
        report = env.fake_train(*args, **kwargs)
        staging = Path(args[1].out_dir)
        if failure == "none":
            (staging / "uinet.onnx").write_bytes(env.before["uinet.onnx"])
            report["onnx"] = None
        elif failure == "missing":
            (staging / "uinet.onnx").unlink()
        else:
            report["onnx"] = str(staging / "other.onnx")
        return report
    env.train.side_effect = train
    rep = env.imp.run_iteration(force=True)
    assert not rep.accepted and rep.rolled_back
    assert "ONNX" in rep.reason or "训练产物不完整" in rep.reason
    assert model_bytes(env.models) == env.before
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0, **env.concurrent}
    assert env.db.model_versions() == env.versions


def test_merge_rejects_escaping_source_paths(iteration):
    env = iteration
    with (env.base / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow({"filename": "../../outside.png", "screen_id": "world", "labels": "world"})
    with pytest.raises(ValueError, match="路径越界"):
        env.imp.build_merged_dataset()
    assert states(env.db)[env.new] == 0


def test_new_label_keeps_previous_holdout_and_trained_classes():
    previous_labels = ["main_menu", "unknown", "world"]
    previous = {
        "labels": previous_labels,
        "ood_holdout": ["loading", "login", "story_complete"],
    }
    labels = sorted(previous_labels + previous["ood_holdout"] + ["light_cone_detail"])

    holdout = select_holdout_labels(labels, previous, holdout_ratio=0.15)

    assert holdout == ["loading", "login", "story_complete"]
    assert "main_menu" not in holdout
    assert "light_cone_detail" not in holdout


def test_missing_previous_trained_class_is_rejected():
    previous = {"labels": ["main_menu"], "ood_holdout": ["loading"]}
    with pytest.raises(ValueError, match="数据集缺少旧模型已训练类别：\\['main_menu'\\]"):
        select_holdout_labels(["loading"], previous, holdout_ratio=0.15)


def test_missing_previous_holdout_class_is_rejected():
    previous = {"labels": ["main_menu"], "ood_holdout": ["loading"]}
    with pytest.raises(ValueError, match="旧模型留出类别不在当前数据集：\\['loading'\\]"):
        select_holdout_labels(["main_menu"], previous, holdout_ratio=0.15)


def test_legacy_report_without_holdout_only_holds_out_new_labels():
    previous = {"labels": ["main_menu", "world"]}
    holdout = select_holdout_labels(
        ["light_cone_detail", "main_menu", "world"], previous, holdout_ratio=0.5
    )
    assert holdout == ["light_cone_detail"]


def test_iteration_passes_frozen_holdout_to_trainer(iteration):
    env = iteration
    previous = {
        "val": {"acc": 0.96},
        "open_set": {"auroc": 0.9},
        "labels": ["main_menu", "screen,one"],
        "ood_holdout": ["loading"],
        "trained_at": "old",
    }
    (env.models / "train_report.json").write_text(json.dumps(previous), encoding="utf-8")
    env.discover.return_value = ["light_cone_detail", "loading", "main_menu", "screen,one"]
    def train_stub(roots, cfg, **kwargs):
        staging = Path(cfg.out_dir)
        for name in MODEL_FILES:
            (staging / name).write_bytes(f"new {name}".encode())
        env.report["onnx"] = str(staging / "uinet.onnx")
        return env.report
    env.train.side_effect = train_stub

    rep = env.imp.run_iteration(force=True)

    assert rep.accepted
    assert env.train.call_args.kwargs["ood_holdout"] == ["loading"]


def test_holdout_requires_open_metrics_even_without_previous_metrics(iteration):
    env = iteration
    env.imp.previous_metrics = Mock(return_value={"val": {"acc": 0.96}})
    env.discover.return_value = ["a", "b", "c", "d", "e"]
    env.train.side_effect = None
    env.report["open_set"] = {}
    env.train.return_value = env.report
    rep = env.imp.run_iteration(force=True)
    assert not rep.accepted and rep.rolled_back
    assert states(env.db)[env.new] == 0
    assert env.train.call_args.kwargs["ood_holdout"]


def test_rollback_removes_artifacts_absent_in_old_model(iteration):
    env = iteration
    for name in ("uinet_best.pt", "uinet.onnx", "uinet_ood.npz"):
        (env.models / name).unlink()
    before = model_bytes(env.models)
    env.report["val"]["acc"] = 0.1
    rep = env.imp.run_iteration(force=True)
    assert rep.rolled_back
    assert model_bytes(env.models) == before


@pytest.mark.parametrize("old_acc,new_acc,old_open,new_open,require,accepted", [
    (0.98, 0.96, 0.90, 0.85, True, True),
    (0.80, 0.89, 0.90, 0.90, True, False),
    (0.80, 0.90, 0.70, 0.74, True, False),
    (0.80, 0.90, 0.70, 0.75, True, True),
    (0.96, 0.97, None, None, True, True),
    (0.96, 0.97, None, 0.74, True, False),
    (0.96, 0.10, 0.90, None, False, True),
])
def test_gate_tolerances_minimums_and_config_compatibility(
        iteration, old_acc, new_acc, old_open, new_open, require, accepted):
    env = iteration
    previous = {"val": {"acc": old_acc}, "open_set": {} if old_open is None else {"auroc": old_open}}
    (env.models / "train_report.json").write_text(json.dumps(previous), encoding="utf-8")
    env.report["val"]["acc"] = new_acc
    env.report["open_set"] = {} if new_open is None else {"auroc": new_open}
    env.imp.icfg.require_no_regression = require
    rep = env.imp.run_iteration(force=True)
    assert rep.accepted is accepted
    assert rep.rolled_back is not accepted
    assert states(env.db)[env.new] == int(accepted)
    assert len(env.db.model_versions()) == len(env.versions) + int(accepted)


def test_success_trains_actual_merged_root_consumes_and_records(iteration, monkeypatch):
    env = iteration
    mark = Mock(wraps=env.db.mark_labels_consumed)
    monkeypatch.setattr(env.db, "mark_labels_consumed", mark)
    rep = env.imp.run_iteration(triggered_by="test", force=True, extra_data=["extra"])
    assert rep.accepted and rep.trained and not rep.rolled_back
    assert "f1=0.96" in rep.reason
    assert states(env.db) == {env.old: 1, env.new: 1, env.missing: 0, **env.concurrent}
    mark.assert_called_once_with([env.new])
    roots, train_cfg = env.train.call_args.args
    assert Path(roots[0]).name.startswith("iteration_")
    assert roots[1] == str(config.resolve("extra"))
    env.discover.assert_called_once_with(roots)
    assert train_cfg.epochs == 3 and train_cfg.batch_size == 8 and train_cfg.device == "cpu"
    assert Path(train_cfg.out_dir) != Path(env.models)
    assert Path(train_cfg.out_dir).parent == Path(env.models).parent
    assert set(env.trainer.TrainConfig.call_args.kwargs) == {
        "epochs", "batch_size", "lr", "device", "out_dir", "export_onnx"}
    versions = env.db.model_versions()
    assert len(versions) == 2
    current = next(v for v in versions if v["version"] == "new")
    assert current["dataset_size"] == 50
    assert current["notes"] == "self-iteration:test"
    assert current["path"] == str(env.models / "uinet.pt")
    assert (env.models / "uinet_best.pt").read_bytes() == b"new uinet_best.pt"


@pytest.mark.parametrize("val,expected", [
    ({"acc": 0.97, "f1_macro_top1": 0.96}, "f1=0.96"),
    ({"acc": 0.97, "f1_macro": 0.97334}, "f1=0.97334"),
])
def test_acceptance_reason_reports_available_f1(iteration, val, expected):
    env = iteration
    env.report["val"] = val
    rep = env.imp.run_iteration(force=True)
    assert rep.accepted and expected in rep.reason and "f1=None" not in rep.reason


@pytest.mark.parametrize("stage", ["pending", "small", "no_new", "merge", "backup", "disabled",
                                   "no_checkpoint", "empty_models", "discover", "consume"])
def test_early_exit_preserves_labels_and_models(iteration, monkeypatch, stage):
    env = iteration
    if stage == "small":
        make_base(env.base, 48)
    elif stage == "no_new":
        make_base(env.base, 50)
        (env.base.parent / "new.png").unlink()
    elif stage == "merge":
        build = env.imp.build_merged_dataset

        def fail_merge():
            build()
            raise OSError("merge failed after export")

        monkeypatch.setattr(env.imp, "build_merged_dataset", fail_merge)
    elif stage == "backup":
        copy = selfimprove.shutil.copy2

        def fail_backup(src, dst):
            if Path(src).name == "uinet_best.pt":
                raise OSError("partial backup failed")
            return copy(src, dst)

        monkeypatch.setattr(selfimprove.shutil, "copy2", fail_backup)
    elif stage == "disabled":
        env.imp.icfg.backup_previous = False
    elif stage == "no_checkpoint":
        (env.models / "uinet.pt").unlink()
    elif stage == "empty_models":
        for name in MODEL_FILES:
            (env.models / name).unlink()
    elif stage == "discover":
        env.discover.side_effect = ValueError("discovery failed")
    elif stage == "consume":
        mark = env.db.mark_labels_consumed

        def fail_after_consume(ids, consumed=True):
            mark(ids, consumed)
            if consumed:
                raise KeyboardInterrupt("interrupted after consumption")

        monkeypatch.setattr(env.db, "mark_labels_consumed", fail_after_consume)
    before = model_bytes(env.models)
    rep = env.imp.run_iteration(force=stage != "pending")
    assert not rep.accepted and not rep.trained and not rep.rolled_back
    assert "已回滚" not in rep.reason
    assert model_bytes(env.models) == before
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0}
    assert env.db.model_versions() == env.versions
    env.train.assert_not_called()
    assert env.imp.history == [rep]
    if stage == "pending":
        assert not Path(env.imp.icfg.merged_dir).exists()
    if stage == "no_new":
        assert rep.new_labels == 0 and rep.dataset_total == 50


@pytest.mark.parametrize("mode", ["no_backup", "copy_failure"])
def test_failed_rollback_reports_truth_and_still_restores_ids(iteration, monkeypatch, mode):
    env = iteration
    env.report["val"]["acc"] = 0.1
    if mode == "no_backup":
        monkeypatch.setattr(env.imp, "_rollback", Mock(return_value=False))
    else:
        copy = selfimprove.shutil.copy2

        def fail_restore(src, dst):
            if Path(src).parent.name.startswith("backup_") and Path(src).name == "uinet_best.pt":
                raise OSError("cannot restore best")
            return copy(src, dst)

        monkeypatch.setattr(selfimprove.shutil, "copy2", fail_restore)
    rep = env.imp.run_iteration(force=True)
    assert not rep.accepted and not rep.rolled_back
    assert "已回滚" not in rep.reason
    assert "未回滚" in rep.reason or "回滚失败" in rep.reason
    assert states(env.db) == {env.old: 1, env.new: 0, env.missing: 0, **env.concurrent}
    assert env.db.model_versions() == env.versions
    if mode == "copy_failure":
        for name in MODEL_FILES:
            if name != "uinet_best.pt":
                assert (env.models / name).read_bytes() == env.before[name]


def test_version_record_failure_rolls_back(iteration, monkeypatch):
    env = iteration
    monkeypatch.setattr(env.db, "record_model_version", Mock(side_effect=sqlite3.OperationalError("db failed")))
    rep = env.imp.run_iteration(force=True)
    assert not rep.accepted and rep.rolled_back
    assert model_bytes(env.models) == env.before
    assert states(env.db)[env.new] == 0
    assert env.db.model_versions() == env.versions


def test_history_failure_does_not_undo_accepted_model(iteration, monkeypatch):
    env = iteration
    monkeypatch.setattr(env.imp, "_save_history", Mock(side_effect=OSError("history failed")))
    rep = env.imp.run_iteration(force=True)
    assert rep.accepted and not rep.rolled_back
    assert states(env.db)[env.new] == 1
    assert len(env.db.model_versions()) == 2


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    cfg = Config({"learning": {"iteration_epochs": 27, "db_path": "data/custom.db"},
                  "perception": {"nn": {"device": "cpu"}}})
    load = Mock(return_value=cfg)
    monkeypatch.setattr(Config, "load", load)
    store = ExperienceStore(tmp_path / "cli.db")
    close = Mock(wraps=store.close)
    monkeypatch.setattr(store, "close", close)
    store_factory = Mock(return_value=store)
    monkeypatch.setattr(experience, "ExperienceStore", store_factory)
    imp = SelfImprover(store, cfg)
    imp.pending_work = Mock(return_value={"pending_labels": 3, "ready": False})
    imp.run_iteration = Mock(return_value=IterationReport(accepted=True))
    imp.build_merged_dataset = Mock(side_effect=AssertionError("unexpected export"))
    factory = Mock(return_value=imp)
    monkeypatch.setattr(selfimprove, "SelfImprover", factory)
    yield SimpleNamespace(imp=imp, store=store, close=close, load=load,
                          store_factory=store_factory, factory=factory)
    store.close()


@pytest.mark.parametrize("command", ["iterate", "incremental-train"])
def test_cli_alias_dry_run_overrides_resolves_and_closes(cli_env, command, capsys):
    env = cli_env
    assert cli.main([command, "--config", "config/custom.yaml", "--force", "--dry-run",
                     "--epochs", "2", "--batch-size", "4"]) == 0
    assert json.loads(capsys.readouterr().out) == {"pending_labels": 3, "ready": False}
    env.load.assert_called_once_with(config.resolve("config/custom.yaml"))
    env.store_factory.assert_called_once_with(config.resolve("data/custom.db"))
    env.imp.pending_work.assert_called_once_with()
    env.imp.run_iteration.assert_not_called()
    env.imp.build_merged_dataset.assert_not_called()
    assert env.imp.icfg.epochs == 2 and env.imp.icfg.batch_size == 4
    assert env.imp.icfg.device == "cpu"
    env.close.assert_called_once_with()
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        env.store._conn.execute("SELECT 1")


@pytest.mark.parametrize("accepted,reason,code", [(True, "accepted", 0), (False, "本轮跳过", 0),
                                                  (False, "failed", 1)])
def test_cli_iteration_defaults_return_code_and_close(cli_env, accepted, reason, code):
    env = cli_env
    env.imp.run_iteration.return_value = IterationReport(accepted=accepted, reason=reason)
    assert cli.main(["incremental-train", "--force"]) == code
    assert env.imp.icfg.epochs == 27 and env.imp.icfg.batch_size == 32
    env.imp.run_iteration.assert_called_once_with(triggered_by="cli", force=True)
    env.imp.pending_work.assert_not_called()
    env.load.assert_called_once_with(None)
    env.close.assert_called_once_with()


@pytest.mark.parametrize("stage", ["constructor", "pending", "run", "print"])
def test_cli_closes_on_errors_and_interrupt(cli_env, monkeypatch, stage):
    env = cli_env
    flags = []
    if stage == "constructor":
        env.factory.side_effect = RuntimeError("constructor failed")
    elif stage == "pending":
        env.imp.pending_work.side_effect = RuntimeError("pending failed")
        flags = ["--dry-run"]
    elif stage == "run":
        env.imp.run_iteration.side_effect = KeyboardInterrupt("interrupted")
    else:
        monkeypatch.setattr("builtins.print", Mock(side_effect=OSError("output failed")))
    with pytest.raises((RuntimeError, KeyboardInterrupt, OSError)):
        cli.main(["iterate", *flags])
    env.close.assert_called_once_with()


@pytest.mark.parametrize("command", ["iterate", "incremental-train"])
@pytest.mark.parametrize("flag", ["--epochs", "--batch-size"])
@pytest.mark.parametrize("value", ["0", "-1", "1.5", "invalid"])
def test_cli_requires_positive_integers(cli_env, command, flag, value):
    with pytest.raises(SystemExit) as exc:
        cli.main([command, flag, value])
    assert exc.value.code == 2
    cli_env.store_factory.assert_not_called()


@pytest.mark.parametrize("flags,real", [([], False), (["--mock"], False), (["--real"], True)])
def test_run_cli_mode_fix_is_preserved(monkeypatch, flags, real):
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "_py", run)
    assert cli.main(["run", *flags]) == 0
    assert ("--real" in run.call_args.args) is real
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["run", "--mock", "--real"])
