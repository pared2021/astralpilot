"""训练脚本：从合成/采集数据集训练 PilotNet，产出 checkpoint + OOD 标定 + 指标报告。

用法：
    python -m astralpilot.perception.uinet.train --data data/dataset --epochs 30
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import torch
from torch.utils.data import DataLoader

from astralpilot.core.config import ASSETS_DIR, resolve
from astralpilot.core.logger import get_logger
from astralpilot.perception.uinet.dataset import AugConfig, UiDataset, build_stats, discover_labels
from astralpilot.perception.uinet.model import (
    MultiLabelFocalLoss,
    PilotNet,
    PilotNetConfig,
    embedding_head_sha256,
    export_onnx,
    load_checkpoint,
    save_checkpoint,
)
from astralpilot.perception.uinet.ood import OodConfig, OodDetector

log = get_logger("train")


@dataclass
class TrainConfig:
    epochs: int = 30
    batch_size: int = 32
    lr: float = 3e-4
    weight_decay: float = 1e-4
    warmup_epochs: int = 2
    gamma: float = 1.5
    device: str = "auto"
    num_workers: int = 0
    seed: int = 0
    base_channels: int = 32
    embed_dim: int = 128
    input_h: int = 256
    input_w: int = 448
    dropout: float = 0.25
    val_ratio: float = 0.12
    require_val_coverage: bool = False
    eval_every: int = 1
    early_stop_patience: int = 8
    out_dir: str = "assets/models"
    export_onnx: bool = True
    freeze_stem_epochs: int = 0


@dataclass
class EpochMetrics:
    epoch: int
    train_loss: float
    val_loss: float
    val_acc: float  # 主标签 top1 准确率
    val_f1_macro: float
    val_f1_micro: float
    val_mean_avg_prec: float
    lr: float
    seconds: float
    confusion_top: list[list[str]] = field(default_factory=list)


def pick_device(pref: str = "auto") -> str:
    if pref in ("cuda", "cpu"):
        return pref if (pref == "cpu" or torch.cuda.is_available()) else "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"


def evaluate(
    model: PilotNet,
    loader: DataLoader,
    device: str,
    criterion: torch.nn.Module | None = None,
) -> dict[str, Any]:
    model.eval()
    all_logits: list[np.ndarray] = []
    all_targets: list[np.ndarray] = []
    all_feats: list[np.ndarray] = []
    all_embs: list[np.ndarray] = []
    loss_sum, n = 0.0, 0
    crit = criterion or torch.nn.BCEWithLogitsLoss()
    with torch.no_grad():
        for x, y, _ in loader:
            x = x.to(device, non_blocking=True)
            y = y.to(device, non_blocking=True)
            feat = model.features(x)
            logits, emb = model.cls_head(feat), torch.nn.functional.normalize(model.emb_head(feat), dim=1)
            loss_sum += float(crit(logits, y).item()) * len(x)
            n += len(x)
            all_logits.append(logits.cpu().numpy())
            all_targets.append(y.cpu().numpy())
            all_feats.append(feat.cpu().numpy())
            all_embs.append(emb.cpu().numpy())
    if n == 0:
        return {"loss": 0.0, "acc": 0.0, "f1_macro": 0.0, "f1_micro": 0.0, "map": 0.0,
                "logits": np.zeros((0, 0)), "targets": np.zeros((0, 0)),
                "features": np.zeros((0, 0)), "embeddings": np.zeros((0, 0))}
    L = np.concatenate(all_logits)
    T = np.concatenate(all_targets)
    F_ = np.concatenate(all_feats)
    E = np.concatenate(all_embs)

    P = 1.0 / (1.0 + np.exp(-L))
    pred = (P >= 0.5).astype(np.float32)
    # 主标签 top1：取概率最大的标签（这是"判断在哪个界面"的真实任务视角）
    gt1 = T.argmax(axis=1)
    pr1 = L.argmax(axis=1)
    top1_acc = float((pr1 == gt1).mean())
    # top1 视角的 macro F1：不受多标签阈值过度激活影响，指标更贴近实际用途
    f1_top1 = []
    for c in range(T.shape[1]):
        tp = float(((pr1 == c) & (gt1 == c)).sum())
        fp = float(((pr1 == c) & (gt1 != c)).sum())
        fn = float(((pr1 != c) & (gt1 == c)).sum())
        if tp + fn == 0:
            continue
        p = tp / max(tp + fp, 1e-9)
        r = tp / max(tp + fn, 1e-9)
        f1_top1.append(2 * p * r / max(p + r, 1e-9))
    tp = (pred * T).sum()
    fp = (pred * (1 - T)).sum()
    fn = ((1 - pred) * T).sum()
    prec = tp / max(tp + fp, 1e-9)
    rec = tp / max(tp + fn, 1e-9)
    f1_micro = float(2 * prec * rec / max(prec + rec, 1e-9))
    # macro F1（逐标签）
    f1s = []
    aps = []
    for c in range(T.shape[1]):
        tpc = (pred[:, c] * T[:, c]).sum()
        fpc = (pred[:, c] * (1 - T[:, c])).sum()
        fnc = ((1 - pred[:, c]) * T[:, c]).sum()
        p = tpc / max(tpc + fpc, 1e-9)
        r = tpc / max(tpc + fnc, 1e-9)
        if T[:, c].sum() > 0:
            f1s.append(2 * p * r / max(p + r, 1e-9))
        # average precision：PR 曲线下面积（补 (0,1) 起点）
        order = np.argsort(-P[:, c])
        tg = T[order, c]
        if tg.sum() > 0:
            tp_cum = np.cumsum(tg)
            fp_cum = np.cumsum(1.0 - tg)
            rec_at = np.concatenate([[0.0], tp_cum / tg.sum()])
            prec_at = np.concatenate([[1.0], tp_cum / np.maximum(tp_cum + fp_cum, 1e-9)])
            trap = getattr(np, "trapezoid", None) or getattr(np, "trapz")
            aps.append(float(trap(prec_at, rec_at)))
    return {
        "loss": loss_sum / n,
        "acc": top1_acc,
        "f1_macro_top1": float(np.mean(f1_top1)) if f1_top1 else 0.0,
        "f1_macro": float(np.mean(f1s)) if f1s else 0.0,
        "f1_micro": f1_micro,
        "map": float(np.mean(aps)) if aps else 0.0,
        "logits": L,
        "targets": T,
        "features": F_,
        "embeddings": E,
        "n": n,
    }


def per_label_accuracy(logits: np.ndarray, targets: np.ndarray, labels: Sequence[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for c, name in enumerate(labels):
        m = targets[:, c] > 0.5
        if m.sum() == 0:
            continue
        out[name] = float((logits[m].argmax(axis=1) == c).mean())
    return out


def confusion_pairs(logits: np.ndarray, targets: np.ndarray, labels: Sequence[str], top: int = 8) -> list[list[str]]:
    """最常混淆的 (真实, 预测) 对，用于定位识别层薄弱点。"""
    gt = targets.argmax(axis=1)
    pr = logits.argmax(axis=1)
    bad = gt != pr
    pairs: dict[tuple[int, int], int] = {}
    for g, p in zip(gt[bad], pr[bad]):
        pairs[(int(g), int(p))] = pairs.get((int(g), int(p)), 0) + 1
    ranked = sorted(pairs.items(), key=lambda kv: -kv[1])[:top]
    return [[labels[g], labels[p], str(n)] for (g, p), n in ranked]


def audit_validation_coverage(
    labels: Sequence[str],
    train_ds: UiDataset,
    val_ds: UiDataset,
) -> dict[str, Any]:
    train_counts = train_ds.label_counts()
    val_counts = val_ds.label_counts()
    train_counts = {label: int(train_counts.get(label, 0)) for label in labels}
    val_counts = {label: int(val_counts.get(label, 0)) for label in labels}
    missing_train = [label for label, count in train_counts.items() if count == 0]
    missing_val = [label for label, count in val_counts.items() if count == 0]
    return {
        "expected_labels": list(labels),
        "train_counts": train_counts,
        "val_counts": val_counts,
        "missing_from_train": missing_train,
        "missing_from_val": missing_val,
        "ok": not missing_train and not missing_val,
    }


def fit_ood_from_train(labels: Sequence[str], train_eval: dict[str, Any]) -> OodDetector:
    """OOD 流形与温度只使用训练集；验证集不得进入 kNN/Mahalanobis 库。"""
    ood = OodDetector(list(labels), OodConfig())
    ood.fit(
        embeddings=train_eval["embeddings"],
        features=train_eval["features"],
        label_idx=train_eval["targets"].argmax(axis=1),
        logits=train_eval.get("logits"),
        targets=train_eval.get("targets"),
    )
    return ood


def split_open_set_samples(
    items: Sequence[tuple[Path, list[int]]],
    all_labels: Sequence[str],
    known_labels: Sequence[str],
    holdout: Sequence[str],
    *,
    seed: int = 0,
) -> tuple[dict[str, dict[str, list[Path]]], dict[str, int]]:
    """把验证样本按内容哈希分为 OOD 标定组与独立测试组。"""
    known_idx = {i for i, label in enumerate(all_labels) if label in set(known_labels)}
    hold_idx = {i for i, label in enumerate(all_labels) if label in set(holdout)}
    groups: dict[str, dict[str, Any]] = {}
    for path, idxs in items:
        labels = set(idxs)
        if labels & hold_idx and not labels & known_idx:
            role = "out"
        elif labels & known_idx:
            role = "in"
        else:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        group = groups.setdefault(digest, {"paths": set(), "roles": set()})
        group["paths"].add(path)
        group["roles"].add(role)

    samples: dict[str, dict[str, list[Path]]] = {
        "calibration": {"in": [], "out": []},
        "test": {"in": [], "out": []},
    }
    split_counts = {"calibration": 0, "test": 0}
    for role in ("in", "out"):
        role_groups = sorted(digest for digest, group in groups.items() if group["roles"] == {role})
        offset = seed % len(role_groups) if role_groups else 0
        for index, digest in enumerate(role_groups):
            side = "calibration" if (index + offset) % 2 == 0 else "test"
            samples[side][role].extend(sorted(groups[digest]["paths"], key=str))
            split_counts[side] += 1
    ambiguous = sum(1 for group in groups.values() if len(group["roles"]) != 1)
    info = {
        "content_groups": len(groups),
        "ambiguous_content_groups": ambiguous,
        "calibration_groups": split_counts["calibration"],
        "test_groups": split_counts["test"],
    }
    return samples, info


def _eval_open_set(
    model: PilotNet,
    ood: OodDetector,
    samples: dict[str, list[Path]],
    holdout: Sequence[str],
    cfg: TrainConfig,
    device: str,
) -> dict[str, Any]:
    """开集评测：留出类的帧当作"全新界面"，看模型能否拒识。

    指标：AUROC（越高越好）、FPR95（在 TPR=95% 时的误接受率，越低越好）。
    """
    empty = {"in_scores": [], "out_scores": [], "auroc": 0.0, "fpr95": 1.0, "holdout": list(holdout)}
    if not holdout:
        return empty
    in_items = list(samples.get("in", []))
    out_items = list(samples.get("out", []))
    if not in_items or not out_items:
        return {**empty, "note": "当前开集切分样本不足"}

    import cv2
    import torch

    from astralpilot.perception.uinet.model import preprocess_bgr

    model.eval()

    def run(paths: list[Path]) -> list[float]:
        scores: list[float] = []
        with torch.no_grad():
            for p in paths:
                img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    continue
                x = torch.from_numpy(preprocess_bgr(img, cfg.input_h, cfg.input_w)[None]).to(device)
                feat = model.features(x)
                logits = model.cls_head(feat).cpu().numpy()[0]
                emb = torch.nn.functional.normalize(model.emb_head(feat), dim=1).cpu().numpy()[0]
                scores.append(ood.score(emb, feat.cpu().numpy()[0], logits).score)
        return scores

    in_scores = run(in_items)
    out_scores = run(out_items)
    if not in_scores or not out_scores:
        return {**empty, "note": "推理后无有效样本"}

    # AUROC：out(陌生) 分数高于 in(已知) 的比例，含并列半分
    ins = np.asarray(in_scores, np.float64)
    outs = np.asarray(out_scores, np.float64)
    gt = ins[None, :] < outs[:, None]
    eq = ins[None, :] == outs[:, None]
    auroc = float((gt.sum() + 0.5 * eq.sum()) / (len(ins) * len(outs)))
    # FPR95 标准定义：当 TPR(陌生样本被正确拒识)=95% 时，已知样本被误拒的比例
    thr95 = float(np.quantile(outs, 0.05))
    fpr95 = float((ins >= thr95).mean())
    tpr_at_thr95 = float((outs >= thr95).mean())
    return {
        "in_scores": in_scores,
        "out_scores": out_scores,
        "auroc": round(auroc, 4),
        "fpr95": round(fpr95, 4),
        "fpr95_threshold": round(thr95, 4),
        "tpr95": round(tpr_at_thr95, 4),
        "holdout": list(holdout),
        "n_in": len(in_scores),
        "n_out": len(out_scores),
        "in_mean": round(float(ins.mean()), 4),
        "in_p95": round(float(np.quantile(ins, 0.95)), 4),
        "out_mean": round(float(outs.mean()), 4),
        "out_p05": round(float(np.quantile(outs, 0.05)), 4),
    }


def _evaluate_open_set_splits(
    model: PilotNet,
    ood: OodDetector,
    samples: dict[str, dict[str, list[Path]]],
    holdout: Sequence[str],
    cfg: TrainConfig,
    device: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    calibration = _eval_open_set(model, ood, samples["calibration"], holdout, cfg, device)
    test = _eval_open_set(model, ood, samples["test"], holdout, cfg, device)
    calibration["split"] = "calibration"
    test["split"] = "test"
    if calibration["in_scores"] and calibration["out_scores"]:
        calibration["threshold"] = ood.calibrate_threshold(
            calibration["in_scores"], calibration["out_scores"]
        )
        calibration["used_for_threshold"] = True
    else:
        calibration["threshold"] = ood.cfg.threshold
        calibration["used_for_threshold"] = False
        calibration["note"] = calibration.get("note", "OOD 标定切分样本不足")
    test["threshold"] = ood.cfg.threshold
    test["independent_from_calibration"] = True
    return calibration, test


def train(
    data_roots: Sequence[str | Path],
    cfg: TrainConfig | None = None,
    labels: Sequence[str] | None = None,
    aug: AugConfig | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    ood_holdout: Sequence[str] = (),
    pretrained: str | Path | None = None,
) -> dict[str, Any]:
    """训练 PilotNet。

    ood_holdout: 指定"故意不让模型学"的类别，用来严格评测开集拒识能力
    （模拟游戏更新后出现全新界面的真实场景）。为空则自动留出约 15% 的类。
    pretrained: 可选生产 checkpoint 路径；提供时加载其权重做微调（非随机初始化），
    用于真实数据适配并配合合成回放防止遗忘。
    """
    cfg = cfg or TrainConfig()
    if cfg.epochs < 1:
        raise ValueError("epochs 必须至少为 1，拒绝零轮次加载已有 checkpoint")
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)
    device = pick_device(cfg.device)
    roots = [str(Path(r)) for r in data_roots]
    all_labels = list(labels) if labels else discover_labels(roots)
    if not all_labels:
        raise RuntimeError(f"数据集里没有发现任何标签: {roots}")

    # --- 留出类别：模型完全不见过，用作开集拒识的负样本 --- #
    candidates = [label for label in all_labels if label != "unknown"]
    if ood_holdout:
        holdout = [label for label in ood_holdout if label in all_labels]
    else:
        rng = np.random.RandomState(cfg.seed)
        k = max(1, int(round(len(candidates) * 0.15)))
        holdout = sorted(rng.choice(candidates, size=min(k, len(candidates)), replace=False).tolist())
    label_list = [label for label in all_labels if label not in set(holdout)]
    log.info("全部标签 %d 类；训练 %d 类；留出(开集负样本) %d 类: %s",
             len(all_labels), len(label_list), len(holdout), ",".join(holdout))

    stats = build_stats(roots, all_labels)
    log.info("数据集 train=%d val=%d 多标签帧=%d", stats.train, stats.val, stats.multi_label_frames)
    if stats.train == 0:
        raise RuntimeError("训练集为空，请先用 mockgame.dataset_export.export_dataset 生成数据")

    train_ds = UiDataset(roots, label_list, "train", aug=aug or AugConfig(), val_ratio=cfg.val_ratio, seed=cfg.seed,
                         h=cfg.input_h, w=cfg.input_w)
    val_ds = UiDataset(roots, label_list, "val", aug=None, val_ratio=cfg.val_ratio, seed=cfg.seed,
                       h=cfg.input_h, w=cfg.input_w)
    fallback_from_train = False
    if len(val_ds) == 0:
        if cfg.require_val_coverage:
            raise RuntimeError("严格验证覆盖门禁拒绝训练：验证集为空")
        log.warning("验证集为空，从训练集切分 10%% 作为验证集")
        n_val = max(1, int(len(train_ds) * 0.1))
        val_ds.items = train_ds.items[-n_val:]
        train_ds.items = train_ds.items[:-n_val]
        fallback_from_train = True

    validation_coverage = audit_validation_coverage(label_list, train_ds, val_ds)
    validation_coverage["fallback_from_train"] = fallback_from_train
    if validation_coverage["ok"]:
        log.info("验证标签覆盖完整：%d/%d", len(label_list), len(label_list))
    else:
        log.warning(
            "验证标签覆盖不足：train 缺失 %s；val 缺失 %s",
            validation_coverage["missing_from_train"],
            validation_coverage["missing_from_val"],
        )
        if cfg.require_val_coverage:
            raise RuntimeError(
                "严格验证覆盖门禁拒绝训练："
                f"train 缺失 {validation_coverage['missing_from_train']}；"
                f"val 缺失 {validation_coverage['missing_from_val']}"
            )
    if progress:
        progress({"stage": "dataset", "validation_coverage": validation_coverage})

    train_dl = DataLoader(train_ds, batch_size=cfg.batch_size, shuffle=True, num_workers=cfg.num_workers,
                          drop_last=False, pin_memory=(device == "cuda"),
                          persistent_workers=cfg.num_workers > 0, prefetch_factor=2 if cfg.num_workers > 0 else None)
    val_dl = DataLoader(val_ds, batch_size=cfg.batch_size, shuffle=False, num_workers=cfg.num_workers,
                        pin_memory=(device == "cuda"),
                        persistent_workers=cfg.num_workers > 0, prefetch_factor=2 if cfg.num_workers > 0 else None)

    net_cfg = PilotNetConfig(
        num_labels=len(label_list), embed_dim=cfg.embed_dim, base_channels=cfg.base_channels,
        input_h=cfg.input_h, input_w=cfg.input_w, dropout=cfg.dropout, labels=label_list,
    )
    model = PilotNet(net_cfg).to(device)
    if pretrained:
        ck = torch.load(resolve(pretrained), map_location=device, weights_only=True)
        model.load_state_dict(ck.get("state_dict", ck), strict=True)
        log.info("微调：加载预训练权重 %s（非随机初始化）", pretrained)
    log.info("模型参数量 %s (%.2f M) device=%s", f"{model.count_params():,}", model.count_params() / 1e6, device)

    pos_w = train_ds.pos_weight().to(device) if len(train_ds) else None
    criterion = MultiLabelFocalLoss(pos_weight=pos_w, gamma=cfg.gamma).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    steps_per_epoch = max(1, len(train_dl))
    total_steps = steps_per_epoch * cfg.epochs
    warm = steps_per_epoch * cfg.warmup_epochs

    def lr_at(step: int) -> float:
        if step < warm:
            return cfg.lr * (step + 1) / max(1, warm)
        p = (step - warm) / max(1, total_steps - warm)
        return cfg.lr * 0.5 * (1 + np.cos(np.pi * p))

    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: lr_at(s) / cfg.lr)

    out_dir = resolve(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    history: list[EpochMetrics] = []
    best = {"f1_macro": -1.0, "epoch": -1}
    bad_epochs = 0
    t_start = time.time()
    global_step = 0

    for epoch in range(1, cfg.epochs + 1):
        t0 = time.time()
        if cfg.freeze_stem_epochs and epoch <= cfg.freeze_stem_epochs:
            for p in list(model.stem.parameters()) + list(model.stage1.parameters()):
                p.requires_grad_(False)
        else:
            for p in model.parameters():
                p.requires_grad_(True)
        model.train()
        run_loss, run_n = 0.0, 0
        for x, y, _ in train_dl:
            x = x.to(device, non_blocking=True)
            y = y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            logits, _emb = model(x)
            loss = criterion(logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 3.0)
            opt.step()
            sched.step()
            global_step += 1
            run_loss += float(loss.item()) * len(x)
            run_n += len(x)
        train_loss = run_loss / max(run_n, 1)

        em = EpochMetrics(epoch=epoch, train_loss=round(train_loss, 5), val_loss=0.0, val_acc=0.0,
                          val_f1_macro=0.0, val_f1_micro=0.0, val_mean_avg_prec=0.0,
                          lr=float(opt.param_groups[0]["lr"]), seconds=0.0)
        val_out: dict[str, Any] = {}
        if epoch % cfg.eval_every == 0 or epoch == cfg.epochs:
            val_out = evaluate(model, val_dl, device, criterion=torch.nn.BCEWithLogitsLoss(pos_weight=pos_w))
            em.val_loss = round(val_out["loss"], 5)
            em.val_acc = round(val_out["acc"], 5)
            em.val_f1_macro = round(val_out["f1_macro"], 5)
            em.val_f1_micro = round(val_out["f1_micro"], 5)
            em.val_mean_avg_prec = round(val_out["map"], 5)
            em.confusion_top = confusion_pairs(val_out["logits"], val_out["targets"], label_list)
        em.seconds = round(time.time() - t0, 3)
        history.append(em)
        log.info(
            "epoch %3d/%d loss=%.4f val_loss=%.4f acc=%.4f f1_macro=%.4f f1_micro=%.4f mAP=%.4f lr=%.2e %.1fs",
            epoch, cfg.epochs, em.train_loss, em.val_loss, em.val_acc, em.val_f1_macro,
            em.val_f1_micro, em.val_mean_avg_prec, em.lr, em.seconds,
        )
        if progress:
            progress({"stage": "epoch", **asdict(em)})

        if em.val_f1_macro > best["f1_macro"] + 1e-4:
            best = {"f1_macro": em.val_f1_macro, "epoch": epoch, "acc": em.val_acc}
            bad_epochs = 0
            save_checkpoint(out_dir / "uinet_best.pt", model, net_cfg, {
                "epoch": epoch, "val": {k: em.__dict__[k] for k in
                                        ("val_loss", "val_acc", "val_f1_macro", "val_f1_micro", "val_mean_avg_prec")},
                "labels": label_list,
            })
        else:
            bad_epochs += 1
            if bad_epochs >= cfg.early_stop_patience:
                log.info("早停：连续 %d 轮验证 F1 无提升", bad_epochs)
                break

    # 用最优权重继续
    best_ckpt = out_dir / "uinet_best.pt"
    if best_ckpt.exists():
        best_model, _, _ = load_checkpoint(best_ckpt, device=device, map_labels=False)
        model.load_state_dict(best_model.state_dict())
    final_val = evaluate(model, val_dl, device, criterion=torch.nn.BCEWithLogitsLoss(pos_weight=pos_w))
    train_eval = evaluate(model, DataLoader(train_ds, batch_size=cfg.batch_size, shuffle=False), device)

    # --- OOD 拟合与独立标定/测试 --- #
    # 流形和温度只使用训练集；验证样本再按内容哈希分为标定与测试两组。
    ood = fit_ood_from_train(label_list, train_eval)
    log.info("OOD kNN 库规模 %d（仅训练集）", len(ood.bank))
    full_val = UiDataset(roots, all_labels, "val", aug=None, val_ratio=cfg.val_ratio, seed=cfg.seed,
                         h=cfg.input_h, w=cfg.input_w)
    open_set_samples, split_info = split_open_set_samples(
        full_val.items,
        all_labels,
        label_list,
        holdout,
        seed=cfg.seed,
    )
    calibration, open_set = _evaluate_open_set_splits(
        model, ood, open_set_samples, holdout, cfg, device
    )
    if calibration["used_for_threshold"]:
        log.info("OOD 阈值标定(calibration): in=%d out=%d -> threshold=%.4f (AUROC=%.4f FPR95=%.4f)",
                 len(calibration["in_scores"]), len(calibration["out_scores"]), calibration["threshold"],
                 calibration["auroc"], calibration["fpr95"])
    else:
        log.warning("OOD 标定切分样本不足，保留默认阈值 %.4f", ood.cfg.threshold)
    log.info("OOD 独立测试(test): in=%d out=%d AUROC=%.4f FPR95=%.4f",
             len(open_set["in_scores"]), len(open_set["out_scores"]),
             open_set["auroc"], open_set["fpr95"])
    final_checkpoint = out_dir / "uinet.pt"
    save_checkpoint(final_checkpoint, model, net_cfg, {
        "labels": label_list,
        "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "device": device,
        "history": [asdict(h) for h in history],
        "best": best,
        "val": {k: round(float(v), 5) for k, v in final_val.items()
                if k in ("loss", "acc", "f1_macro", "f1_micro", "map", "n")},
        "train": {k: round(float(v), 5) for k, v in train_eval.items() if k in ("loss", "acc", "f1_macro", "n")},
        "per_label_acc": per_label_accuracy(final_val["logits"], final_val["targets"], label_list),
        "ood": ood.calibration,
        "dataset": stats.to_dict(),
        "validation_coverage": validation_coverage,
        "train_config": asdict(cfg),
        "ood_holdout": list(holdout),
    })
    model_binding = {
        "checkpoint_sha256": hashlib.sha256(final_checkpoint.read_bytes()).hexdigest(),
        "embedding_head_sha256": embedding_head_sha256(model),
    }
    ood.source_checkpoint_sha256 = model_binding["checkpoint_sha256"]
    ood.embedding_head_sha256 = model_binding["embedding_head_sha256"]
    ood.save(out_dir / "uinet_ood.npz")
    open_set_report = {k: v for k, v in open_set.items() if k not in ("in_scores", "out_scores")}
    open_set_report["threshold"] = ood.cfg.threshold
    open_set_report["n_in"] = len(open_set["in_scores"])
    open_set_report["n_out"] = len(open_set["out_scores"])
    open_set_report["evaluation_split"] = "test"
    open_set_report["split_info"] = split_info
    open_set_report["calibration"] = {
        "split": "calibration",
        "used_for_threshold": calibration["used_for_threshold"],
        "threshold": calibration["threshold"],
        "n_in": len(calibration["in_scores"]),
        "n_out": len(calibration["out_scores"]),
        "auroc": calibration["auroc"],
        "fpr95": calibration["fpr95"],
    }
    onnx_path = None
    if cfg.export_onnx:
        try:
            onnx_path = str(export_onnx(out_dir / "uinet.onnx", model, net_cfg))
            log.info("ONNX 导出成功: %s", onnx_path)
        except Exception as e:  # noqa: BLE001
            log.warning("ONNX 导出失败（不影响 torch 推理）: %s", e)

    report = {
        "labels": label_list,
        "num_labels": len(label_list),
        "params": model.count_params(),
        "device": device,
        "best": best,
        "val": {k: round(float(v), 5) for k, v in final_val.items()
                if k in ("loss", "acc", "f1_macro", "f1_micro", "map", "n")},
        "train": {k: round(float(v), 5) for k, v in train_eval.items() if k in ("loss", "acc", "f1_macro", "n")},
        "per_label_acc": per_label_accuracy(final_val["logits"], final_val["targets"], label_list),
        "confusion_top": confusion_pairs(final_val["logits"], final_val["targets"], label_list),
        "ood": ood.calibration,
        "dataset": stats.to_dict(),
        "validation_coverage": validation_coverage,
        "history": [asdict(h) for h in history],
        "checkpoint": str(final_checkpoint),
        "onnx": onnx_path,
        "model_binding": model_binding,
        "seconds": round(time.time() - t_start, 1),
        "train_config": asdict(cfg),
        "open_set": open_set_report,
        "ood_holdout": list(holdout),
    }
    rp = out_dir / "train_report.json"
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    log.info("训练完成，用时 %.1fs，报告: %s", report["seconds"], rp)
    if progress:
        progress({"stage": "done", "report": report})
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="训练 UINet 界面状态分类模型")
    ap.add_argument("--data", nargs="+", default=["data/dataset"], help="数据集根目录（含 images/ 与 labels.csv）")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--base-channels", type=int, default=32)
    ap.add_argument("--input-h", type=int, default=256)
    ap.add_argument("--input-w", type=int, default=448)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--out", default=str(ASSETS_DIR / "models"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-onnx", action="store_true")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--require-val-coverage", action="store_true",
                    help="训练标签在 train/val 中必须同时出现，否则拒绝训练")
    a = ap.parse_args()
    cfg = TrainConfig(
        epochs=a.epochs, batch_size=a.batch_size, lr=a.lr, base_channels=a.base_channels,
        input_h=a.input_h, input_w=a.input_w, device=a.device, out_dir=a.out, seed=a.seed,
        export_onnx=not a.no_onnx, num_workers=a.workers,
        require_val_coverage=a.require_val_coverage,
    )
    rep = train([resolve(d) for d in a.data], cfg)
    print(json.dumps({k: rep[k] for k in (
        "val", "train", "best", "params", "seconds", "checkpoint", "onnx", "validation_coverage"
    )}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
