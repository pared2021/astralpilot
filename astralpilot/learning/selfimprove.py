"""自我迭代闭环：让机器人越跑越准，而不是永远依赖人工维护素材。

四条通路（按性价比排序，均可独立开关）：
1. **伪标签自训练**：teacher = 模板匹配(score>=0.95) + OCR 关键词命中，这类帧的标签是确定的，
   零人工成本地扩充神经网络训练集；
2. **主动学习**：神经网络拒识(OOD)或三路证据分歧的帧落盘进标注队列，GUI 里一键标注，
   每标 20~50 张就能重训一次 head；
3. **策略学习**：界面图上的表格型 Q-learning，从"哪个脱困动作真的有效""哪条边回报更高"里学习；
4. **kNN 库在线扩充**：新确认的界面样本直接并入 OOD 库，无需重训即可扩展"已知界面"流形。

每一轮迭代都产出**可对比的指标**（闭环/开集/端到端成功率），写进 model_versions 表，
这样才能判断"哪条路径更优"，而不是凭感觉改参数。
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator, Sequence

from astralpilot.core.config import Config, resolve
from astralpilot.core.logger import get_logger
from astralpilot.memory.experience import ExperienceStore

log = get_logger("selfimprove")

_MODEL_FILES = ("uinet.pt", "uinet_best.pt", "uinet.onnx", "uinet_ood.npz", "train_report.json")


class IterationLockError(RuntimeError):
    pass


@contextmanager
def model_iteration_lock(model_dir: str | Path) -> Iterator[None]:
    """非阻塞跨进程锁；同一模型目录只允许一个自我迭代。"""
    target = Path(model_dir).resolve()
    lock_path = target.parent / f".{target.name}.iteration.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise IterationLockError(f"另一个自我迭代正在使用模型目录：{target}") from exc

        try:
            yield
        finally:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                log.exception("自我迭代锁释放失败：%s", lock_path)


@dataclass
class IterationConfig:
    dataset_dir: str = "data/dataset"
    merged_dir: str = "data/dataset_merged"
    model_dir: str = "assets/models"
    min_new_labels: int = 40
    epochs: int = 20
    batch_size: int = 32
    lr: float = 2e-4
    device: str = "auto"
    holdout_ratio: float = 0.15
    backup_previous: bool = True
    #: 新模型必须在开集 AUROC 与闭集 acc 上都不劣于旧模型，否则回滚（防止自训练把模型带崩）
    require_no_regression: bool = True
    min_closed_acc: float = 0.90
    min_open_auroc: float = 0.75


@dataclass
class IterationReport:
    ts: float = field(default_factory=time.time)
    triggered_by: str = ""
    new_labels: int = 0
    per_screen: dict[str, int] = field(default_factory=dict)
    dataset_total: int = 0
    trained: bool = False
    previous: dict[str, Any] = field(default_factory=dict)
    current: dict[str, Any] = field(default_factory=dict)
    accepted: bool = False
    reason: str = ""
    rolled_back: bool = False
    seconds: float = 0.0
    q_updates: int = 0
    knn_extended: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def select_holdout_labels(
    labels: Sequence[str],
    previous: dict[str, Any],
    holdout_ratio: float,
) -> list[str]:
    """保留旧模型留出集合，防止新增类别改变随机抽样后删除已训练类别。"""
    label_set = set(labels)
    previous_labels = previous.get("labels")
    previous_holdout = previous.get("ood_holdout")
    if previous_holdout is None:
        previous_holdout = (previous.get("open_set") or {}).get("holdout")

    if isinstance(previous_labels, list) and previous_labels:
        previous_set = set(previous_labels)
        missing = sorted(previous_set - label_set)
        if missing:
            raise ValueError(f"数据集缺少旧模型已训练类别：{missing}")
        if previous_holdout is not None:
            holdout_set = set(previous_holdout)
            missing_holdout = sorted(holdout_set - label_set)
            if missing_holdout:
                raise ValueError(f"旧模型留出类别不在当前数据集：{missing_holdout}")
            required = previous_set - holdout_set
            training_labels = label_set - holdout_set
            dropped = sorted(required - training_labels)
            if dropped:
                raise ValueError(f"留出集合会删除旧模型已训练类别：{dropped}")
            return sorted(holdout_set)

        candidates = [label for label in labels if label not in previous_set and label != "unknown"]
        if not candidates:
            return []
        import numpy as np

        k = max(1, int(round(len(candidates) * holdout_ratio)))
        return sorted(np.random.RandomState(0).choice(
            candidates, size=min(k, len(candidates)), replace=False
        ).tolist())

    if previous_holdout is not None:
        holdout_set = set(previous_holdout)
        missing = sorted(holdout_set - label_set)
        if missing:
            raise ValueError(f"旧模型留出类别不在当前数据集：{missing}")
        return sorted(holdout_set)

    candidates = [label for label in labels if label != "unknown"]
    if len(labels) <= 4 or not candidates:
        return []
    import numpy as np

    k = max(1, int(round(len(candidates) * holdout_ratio)))
    return sorted(np.random.RandomState(0).choice(
        candidates, size=min(k, len(candidates)), replace=False
    ).tolist())


def validate_model_artifacts(staging: Path, report: dict[str, Any]) -> None:
    missing = [
        name for name in _MODEL_FILES
        if not (staging / name).is_file() or (staging / name).stat().st_size == 0
    ]
    if missing:
        raise RuntimeError(f"训练产物不完整：{missing}")
    onnx = report.get("onnx")
    expected = (staging / "uinet.onnx").resolve()
    if not onnx or Path(onnx).resolve() != expected:
        raise RuntimeError("ONNX 导出未完成，拒绝接受新模型")


def publish_model_directory(staging: Path, target: Path) -> None:
    """用同级目录替换发布完整模型；切换失败时恢复旧目录，避免混合模型。"""
    staging = staging.resolve()
    target = target.resolve()
    if not staging.is_dir():
        raise FileNotFoundError(f"待发布模型目录不存在：{staging}")
    if not target.is_dir():
        raise FileNotFoundError(f"当前模型目录不存在：{target}")

    for item in target.iterdir():
        if (
            item.name in _MODEL_FILES
            or item.name.startswith("backup_")
            or item.name.startswith(f".{target.name}_")
        ):
            continue
        if item.is_file() and not item.is_symlink():
            shutil.copy2(item, staging / item.name)

    retired = Path(tempfile.mkdtemp(
        prefix=f".{target.name}_retired_{time.time_ns()}_", dir=target.parent
    ))
    retired.rmdir()
    target.rename(retired)
    try:
        staging.rename(target)
    except BaseException:
        try:
            retired.rename(target)
        except BaseException as restore_error:
            raise OSError(f"模型发布失败且旧目录恢复失败：{restore_error}") from restore_error
        raise

    log.info("新模型已发布，旧模型保留在退役目录：%s", retired)


class SelfImprover:
    def __init__(self, store: ExperienceStore, cfg: Config | None = None,
                 icfg: IterationConfig | None = None) -> None:
        self.store = store
        self.cfg = cfg or Config.load()
        self.icfg = icfg or IterationConfig(
            epochs=int(self.cfg.get("learning.iteration_epochs", 20)),
            device=str(self.cfg.get("perception.nn.device", "auto")),
        )
        self.history: list[IterationReport] = []

    # ------------------------------------------------------------------ #
    def pending_work(self) -> dict[str, Any]:
        st = self.store.label_stats()
        return {
            "pending_labels": st["pending"],
            "total_labels": st["total"],
            "per_kind": st["per_kind"],
            "min_required": self.icfg.min_new_labels,
            "ready": st["pending"] >= self.icfg.min_new_labels,
            "experience_rows": self.store.stats()["experience_rows"],
            "q_rows": self.store.stats()["q_rows"],
        }

    # ------------------------------------------------------------------ #
    def build_merged_dataset(self) -> dict[str, Any]:
        """把经验库里的标注帧导出，与既有数据集合并成独立的可训练目录。"""
        root = resolve(self.icfg.merged_dir)
        root.mkdir(parents=True, exist_ok=True)
        merged = Path(tempfile.mkdtemp(prefix=f"iteration_{time.time_ns()}_", dir=root))
        exported = self.store.export_training_set(merged, min_confidence=0.0, consume=False)
        fields = ["filename", "screen_id", "labels", "split", "source"]
        with (merged / "labels.csv").open(encoding="utf-8", newline="") as f:
            new_rows = list(csv.DictReader(f))
        base_rows = []
        img_out = merged / "images"
        counts: dict[str, int] = {}
        n_copied = 0
        n_copy_failed = 0
        d = resolve(self.icfg.dataset_dir)
        csvp = d / "labels.csv"
        if csvp.exists():
            with csvp.open(encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    fn, sid = row.get("filename"), row.get("screen_id")
                    if not fn or not sid or row.get("labels") is None:
                        continue
                    images = (d / "images").resolve()
                    # 导出器写 "images/xxx.png"（相对数据集根）；旧夹具写裸文件名（相对 images/）。
                    src = (d / fn).resolve()
                    if not src.is_relative_to(images):
                        src = (images / fn).resolve()
                    if not src.is_relative_to(images):
                        raise ValueError("基础数据图片路径越界")
                    newname = f"base_{n_copied:07d}.png"
                    try:
                        shutil.copyfile(src, img_out / newname)
                    except OSError:
                        n_copy_failed += 1
                        continue
                    n_copied += 1
                    base_rows.append({"filename": newname, "screen_id": sid, "labels": row["labels"],
                                      "split": row.get("split") or "train", "source": "base"})
                    counts[sid] = counts.get(sid, 0) + 1
        if n_copy_failed:
            log.warning("基础数据集 %d 张图片复制失败（文件缺失或不可读），合并集将不含这些样本", n_copy_failed)
        for row in new_rows:
            sid = row["screen_id"]
            counts[sid] = counts.get(sid, 0) + 1
        with (merged / "labels.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(base_rows)
            writer.writerows(new_rows)
        return {"copied_from_base": n_copied, "new_from_db": exported["written"],
                "missing_frames": exported["missing_frames"], "base_copy_failed": n_copy_failed,
                "per_screen": counts,
                "total": n_copied + len(new_rows), "out": str(merged),
                "label_ids": exported["label_ids"]}

    # ------------------------------------------------------------------ #
    def previous_metrics(self) -> dict[str, Any]:
        rp = resolve(self.icfg.model_dir) / "train_report.json"
        if not rp.exists():
            return {}
        try:
            with open(rp, "r", encoding="utf-8") as f:
                rep = json.load(f)
            return {"val": rep.get("val", {}), "open_set": rep.get("open_set", {}),
                    "ood": rep.get("ood", {}), "dataset": rep.get("dataset", {}),
                    "labels": rep.get("labels"),
                    "ood_holdout": rep.get("ood_holdout"),
                    "trained_at": rep.get("trained_at", "")}
        except Exception as e:  # noqa: BLE001
            log.warning("读取旧模型报告失败: %s", e)
            return {}

    def _backup(self) -> Path | None:
        if not self.icfg.backup_previous:
            return None
        d = resolve(self.icfg.model_dir)
        files = [d / n for n in _MODEL_FILES if (d / n).exists()]
        if not files:
            return None
        bak = Path(tempfile.mkdtemp(prefix=f"backup_{time.time_ns()}_", dir=d.parent))
        for f in files:
            shutil.copy2(f, bak / f.name)
        return bak

    def _rollback(self, bak: Path | None) -> bool:
        if bak is None or not (bak / "uinet.pt").is_file():
            return False
        d = resolve(self.icfg.model_dir)
        errors = []
        for name in _MODEL_FILES:
            try:
                if (bak / name).exists():
                    shutil.copy2(bak / name, d / name)
                else:
                    # 旧版本没有的产物也必须恢复为不存在，不能混用本轮残留。
                    (d / name).unlink(missing_ok=True)
            except OSError as e:
                errors.append(f"{name}: {e}")
        if errors:
            raise OSError("模型回滚不完整：" + "; ".join(errors))
        log.warning("已从 %s 回滚模型", bak)
        return True

    # ------------------------------------------------------------------ #
    def run_iteration(self, triggered_by: str = "manual", force: bool = False,
                      extra_data: Sequence[str | Path] = ()) -> IterationReport:
        rep = IterationReport(triggered_by=triggered_by)
        started = time.time()
        try:
            with model_iteration_lock(resolve(self.icfg.model_dir)):
                return self._run_iteration_locked(
                    triggered_by=triggered_by,
                    force=force,
                    extra_data=extra_data,
                    rep=rep,
                )
        except IterationLockError as exc:
            rep.accepted = False
            rep.reason = f"迭代锁获取失败：{exc}"
            rep.seconds = round(time.time() - started, 2)
            self.history.append(rep)
            try:
                self._save_history()
            except (Exception, KeyboardInterrupt):
                log.exception("保存迭代锁失败历史记录失败")
            return rep

    def _run_iteration_locked(
        self,
        triggered_by: str = "manual",
        force: bool = False,
        extra_data: Sequence[str | Path] = (),
        *,
        rep: IterationReport | None = None,
    ) -> IterationReport:
        """在持有模型目录锁时执行一轮自我迭代。"""
        t0 = time.time()
        rep = rep or IterationReport(triggered_by=triggered_by)
        bak = None
        staging: Path | None = None
        label_ids: list[int] = []
        labels_consumed = False
        training_started = False
        try:
            pending = self.pending_work()
            rep.new_labels = pending["pending_labels"]
            if not force and not pending["ready"]:
                rep.reason = (f"待标注样本 {pending['pending_labels']} < 阈值 {self.icfg.min_new_labels}，本轮跳过"
                              "（避免用太少的新数据把模型带偏）")
                return rep

            rep.previous = self.previous_metrics()
            merged = self.build_merged_dataset()
            label_ids = merged["label_ids"]
            rep.new_labels = merged["new_from_db"]
            rep.per_screen = merged["per_screen"]
            rep.dataset_total = merged["total"]
            if not label_ids or rep.new_labels <= 0:
                rep.reason = "没有可用的新标注样本，本轮跳过"
                return rep
            if merged["total"] < 50:
                rep.reason = f"合并后数据集只有 {merged['total']} 张，不足以训练"
                return rep

            bak = self._backup()
            if bak is None or not (bak / "uinet.pt").is_file():
                rep.reason = "没有可用的旧 uinet.pt 备份，拒绝覆盖训练（请先训练初始模型并启用备份）"
                return rep

            from astralpilot.perception.uinet.dataset import discover_labels
            from astralpilot.perception.uinet.train import TrainConfig, train

            roots = [Path(merged["out"]), *[resolve(d) for d in extra_data]]
            labels = discover_labels([str(r) for r in roots])
            holdout = select_holdout_labels(labels, rep.previous, self.icfg.holdout_ratio)
            model_dir = resolve(self.icfg.model_dir)
            staging = Path(tempfile.mkdtemp(
                prefix=f".{model_dir.name}_staging_{time.time_ns()}_", dir=model_dir.parent
            ))
            tcfg = TrainConfig(epochs=self.icfg.epochs, batch_size=self.icfg.batch_size,
                               lr=self.icfg.lr, device=self.icfg.device,
                               out_dir=str(staging), export_onnx=True)
            # 备份与所有前置检查成功后才占用本批标签；失败仅释放本批 ID。
            labels_consumed = True
            self.store.mark_labels_consumed(label_ids)
            training_started = True
            report = train([str(r) for r in roots], tcfg, labels=labels, ood_holdout=holdout)
            rep.trained = True
            validate_model_artifacts(staging, report)
            rep.current = {"val": report.get("val") or {}, "open_set": report.get("open_set") or {},
                           "ood": report.get("ood") or {}, "dataset": report.get("dataset") or {},
                           "labels": report.get("labels") or [],
                           "ood_holdout": report.get("ood_holdout") or []}
            rep.q_updates = self.store.stats()["q_rows"]

            # --- 回归门禁：保持原有容差，旧版有开集指标时新版不得缺失 --- #
            prev_val = rep.previous.get("val") or {}
            cur_val = rep.current["val"]
            prev_open = rep.previous.get("open_set") or {}
            cur_open = rep.current["open_set"]
            acc_ok = float(cur_val.get("acc", 0)) >= max(self.icfg.min_closed_acc,
                                                         float(prev_val.get("acc", 0)) - 0.02)
            auroc_ok = ((not holdout and not prev_open and not cur_open) or
                        (bool(cur_open) and float(cur_open.get("auroc", 0)) >= max(
                            self.icfg.min_open_auroc, float(prev_open.get("auroc", 0)) - 0.05)))
            if self.icfg.require_no_regression and not (acc_ok and auroc_ok):
                rep.reason = (f"回归门禁未通过（acc {cur_val.get('acc')} vs 旧 {prev_val.get('acc')}; "
                              f"auroc {cur_open.get('auroc')} vs 旧 {prev_open.get('auroc')}）")
            else:
                publish_model_directory(staging, model_dir)
                staging = None
                self.store.record_model_version(report, path=str(model_dir / "uinet.pt"),
                                                notes=f"self-iteration:{triggered_by}")
                rep.accepted = True
                f1 = cur_val.get("f1_macro", cur_val.get("f1_macro_top1"))
                rep.reason = (f"接受新模型：闭集 acc={cur_val.get('acc')} f1={f1} "
                              f"开集 auroc={cur_open.get('auroc')} fpr95={cur_open.get('fpr95')}")
        except (Exception, KeyboardInterrupt) as e:
            rep.accepted = False
            rep.reason = f"迭代失败：{type(e).__name__}: {e}"
            log.exception("自我迭代失败")
        finally:
            if staging is not None and staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            if not rep.accepted:
                if training_started:
                    try:
                        rep.rolled_back = self._rollback(bak)
                        rep.reason += "，已回滚" if rep.rolled_back else "，模型未回滚（无可用备份）"
                    except (Exception, KeyboardInterrupt) as e:
                        rep.reason += f"，模型回滚失败：{e}"
                        log.exception("模型回滚失败")
                if labels_consumed:
                    try:
                        self.store.mark_labels_consumed(label_ids, consumed=False)
                    except (Exception, KeyboardInterrupt) as e:
                        rep.reason += f"，本批标签恢复失败：{e}"
                        log.exception("本批标签恢复失败")
            rep.seconds = round(time.time() - t0, 2)
            self.history.append(rep)
            try:
                self._save_history()
            except (Exception, KeyboardInterrupt):
                # 历史日志写入失败不应改变已完成的模型/标签事务结果。
                log.exception("保存迭代历史失败")
            log.info("自我迭代完成：%s（%.1fs）", rep.reason, rep.seconds)
        return rep

    # ------------------------------------------------------------------ #
    def _save_history(self) -> None:
        p = resolve("data/iteration_history.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in self.history[-50:]], f, ensure_ascii=False, indent=2)

    def extend_knn(self, embeddings, labels: Sequence[str], features=None) -> int:
        """通路 4：把新确认样本并入 OOD kNN 库（无需重训）。"""
        try:
            from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

            n = self.cfg.section("perception.nn")
            pred = UiNetPredictor(InferConfig(
                model_path=str(n.get("model_path", "assets/models/uinet.pt")),
                onnx_path=str(n.get("onnx_path", "assets/models/uinet.onnx")),
                ood_path=str(n.get("ood_path", "assets/models/uinet_ood.npz")),
                device="cpu", backend="torch", prefer_onnx=False,
            ))
            return pred.extend_known(embeddings, labels, features)
        except Exception as e:  # noqa: BLE001
            log.warning("kNN 库扩充失败: %s", e)
            return 0

    def queue_stats(self) -> dict[str, Any]:
        d = resolve("data/frames/unknown")
        files = sorted(d.glob("*.png")) if d.is_dir() else []
        return {"unknown_frames": len(files), "dir": str(d),
                "latest": [f.name for f in files[-8:]]}

    def report(self) -> dict[str, Any]:
        return {
            "pending": self.pending_work(),
            "queue": self.queue_stats(),
            "iterations": [r.to_dict() for r in self.history[-10:]],
            "model_versions": self.store.model_versions()[:5],
            "store": self.store.stats(),
        }
