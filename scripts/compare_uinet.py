"""在同一个内容分组验证集上比较两个 UINet 检查点。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Iterable

import numpy as np
import torch
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.perception.uinet.dataset import UiDataset, discover_labels  # noqa: E402
from astralpilot.perception.uinet.model import load_checkpoint  # noqa: E402
from astralpilot.perception.uinet.ood import OodDetector  # noqa: E402
from astralpilot.perception.uinet.train import evaluate, pick_device  # noqa: E402

METRIC_KEYS = ("loss", "acc", "f1_macro_top1", "f1_macro", "f1_micro", "map", "n")


def content_hashes(dataset: UiDataset) -> set[str]:
    return path_content_hashes(path for path, _ in dataset.items)


def path_content_hashes(paths: Iterable[Path]) -> set[str]:
    return {hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def open_set_metrics(output, detector: OodDetector, labels: list[str], holdout: list[str]) -> dict:
    hold_idx = [i for i, label in enumerate(labels) if label in set(holdout)]
    known_idx = [i for i, label in enumerate(labels) if label not in set(holdout)]
    targets = output["targets"]
    has_hold = targets[:, hold_idx].sum(axis=1) > 0
    has_known = targets[:, known_idx].sum(axis=1) > 0
    in_mask = has_known
    out_mask = has_hold & ~has_known

    def scores(mask: np.ndarray) -> np.ndarray:
        return np.asarray([
            detector.score(output["embeddings"][i], output["features"][i], output["logits"][i]).score
            for i in np.flatnonzero(mask)
        ], dtype=np.float64)

    in_scores = scores(in_mask)
    out_scores = scores(out_mask)
    if not len(in_scores) or not len(out_scores):
        raise RuntimeError("开集验证样本不足")
    greater = in_scores[None, :] < out_scores[:, None]
    equal = in_scores[None, :] == out_scores[:, None]
    auroc = float((greater.sum() + 0.5 * equal.sum()) / (len(in_scores) * len(out_scores)))
    threshold95 = float(np.quantile(out_scores, 0.05))
    return {
        "auroc": auroc,
        "fpr95": float((in_scores >= threshold95).mean()),
        "tpr95": float((out_scores >= threshold95).mean()),
        "fpr95_threshold": threshold95,
        "deployed_threshold": float(detector.cfg.threshold),
        "deployed_fpr": float((in_scores >= detector.cfg.threshold).mean()),
        "deployed_tpr": float((out_scores >= detector.cfg.threshold).mean()),
        "n_in": len(in_scores),
        "n_out": len(out_scores),
        "in_mean": float(in_scores.mean()),
        "out_mean": float(out_scores.mean()),
    }


def infer_outputs(model, loader: DataLoader, device: str) -> dict:
    model.eval()
    logits, targets, features, embeddings = [], [], [], []
    with torch.no_grad():
        for x, y, _ in loader:
            x = x.to(device)
            feat = model.features(x)
            logits.append(model.cls_head(feat).cpu().numpy())
            emb = torch.nn.functional.normalize(model.emb_head(feat), dim=1)
            embeddings.append(emb.cpu().numpy())
            features.append(feat.cpu().numpy())
            targets.append(y.cpu().numpy())
    return {
        "logits": np.concatenate(logits),
        "targets": np.concatenate(targets),
        "features": np.concatenate(features),
        "embeddings": np.concatenate(embeddings),
    }


def load_model(path: Path, device: str):
    model, cfg, extra = load_checkpoint(path, device=device)
    embedded_val = extra.get("val")
    if isinstance(embedded_val, dict):
        embedded_val = {
            str(key): float(value) if isinstance(value, (int, float)) else str(value)
            for key, value in embedded_val.items()
        }
    metadata = {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
        "epoch": extra.get("epoch"),
        "embedded_val": embedded_val,
    }
    return model, cfg, metadata


def main() -> int:
    parser = argparse.ArgumentParser(description="比较两个 UINet 检查点")
    parser.add_argument("--data", required=True, help="数据集根目录")
    parser.add_argument("--old", required=True, help="旧模型 uinet.pt")
    parser.add_argument("--new", required=True, help="新模型 uinet.pt")
    parser.add_argument("--out", required=True, help="比较报告 JSON 路径")
    parser.add_argument("--val-ratio", type=float, default=0.12)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--old-ood", help="旧模型 uinet_ood.npz")
    parser.add_argument("--new-ood", help="新模型 uinet_ood.npz")
    parser.add_argument("--holdout", nargs="*", default=[], help="开集留出类")
    args = parser.parse_args()

    if args.batch_size <= 0:
        parser.error("--batch-size 必须为正数")
    if not 0 < args.val_ratio < 1:
        parser.error("--val-ratio 必须在 (0, 1) 内")
    if args.threads > 0:
        torch.set_num_threads(args.threads)
    ood_requested = any((args.old_ood, args.new_ood, args.holdout))
    if ood_requested and not (args.old_ood and args.new_ood and args.holdout):
        parser.error("开集比较需要同时提供 --old-ood、--new-ood 和 --holdout")

    device = pick_device(args.device)
    old_path = Path(args.old).resolve()
    new_path = Path(args.new).resolve()
    old_model, old_cfg, old_metadata = load_model(old_path, device)
    new_model, new_cfg, new_metadata = load_model(new_path, device)
    if old_cfg.labels != new_cfg.labels:
        raise ValueError(f"标签顺序不一致: old={old_cfg.labels} new={new_cfg.labels}")
    if (old_cfg.input_h, old_cfg.input_w) != (new_cfg.input_h, new_cfg.input_w):
        raise ValueError("旧/新模型输入尺寸不一致")

    root = Path(args.data).resolve()
    labels = list(old_cfg.labels)
    train_ds = UiDataset(
        [root], labels, split="train", val_ratio=args.val_ratio,
        seed=args.seed, h=old_cfg.input_h, w=old_cfg.input_w,
    )
    val_ds = UiDataset(
        [root], labels, split="val", aug=None, val_ratio=args.val_ratio,
        seed=args.seed, h=old_cfg.input_h, w=old_cfg.input_w,
    )
    overlap = content_hashes(train_ds) & content_hashes(val_ds)
    if overlap:
        raise RuntimeError(f"验证集与训练集存在 {len(overlap)} 个重复内容组，拒绝比较")
    if not val_ds.items:
        raise RuntimeError("验证集为空")

    pos_weight = train_ds.pos_weight().to(device)
    criterion = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False)
    results = {}
    for name, model in (("old", old_model), ("new", new_model)):
        started = time.perf_counter()
        output = evaluate(model, loader, device, criterion)
        results[name] = {
            "checkpoint": str(old_path if name == "old" else new_path),
            "checkpoint_metadata": old_metadata if name == "old" else new_metadata,
            "seconds": time.perf_counter() - started,
            "metrics": {key: float(output[key]) for key in METRIC_KEYS},
        }

    open_results = {}
    if ood_requested:
        all_labels = discover_labels([root])
        missing = set(args.holdout) - set(all_labels)
        if missing:
            raise ValueError(f"留出类不在数据集中: {sorted(missing)}")
        full_val_ds = UiDataset(
            [root], all_labels, split="val", aug=None, val_ratio=args.val_ratio,
            seed=args.seed, h=old_cfg.input_h, w=old_cfg.input_w,
        )
        known_names = set(all_labels) - set(args.holdout)
        in_paths, out_paths = [], []
        for path, idxs in full_val_ds.items:
            names = {all_labels[i] for i in idxs}
            if names & set(args.holdout) and not names & known_names:
                out_paths.append(path)
            elif names & known_names:
                in_paths.append(path)
        overlap = path_content_hashes(in_paths) & path_content_hashes(out_paths)
        if overlap:
            raise RuntimeError(f"开集已知/留出验证帧存在 {len(overlap)} 个重复内容组")
        full_loader = DataLoader(full_val_ds, batch_size=args.batch_size, shuffle=False)
        for name, model, ood_path in (
            ("old", old_model, args.old_ood),
            ("new", new_model, args.new_ood),
        ):
            detector = OodDetector.load(ood_path)
            if detector.labels != old_cfg.labels:
                raise ValueError(f"{name} OOD 标签顺序与模型不一致")
            started = time.perf_counter()
            output = infer_outputs(model, full_loader, device)
            open_results[name] = {
                "ood": str(Path(ood_path).resolve()),
                "seconds": time.perf_counter() - started,
                "metrics": open_set_metrics(output, detector, all_labels, args.holdout),
            }

    report = {
        "dataset": str(root),
        "device": device,
        "seed": args.seed,
        "val_ratio": args.val_ratio,
        "batch_size": args.batch_size,
        "labels": labels,
        "train_n": len(train_ds),
        "val_n": len(val_ds),
        "exact_duplicate_cross_split": len(overlap),
        "results": results,
        "delta_new_minus_old": {
            key: results["new"]["metrics"][key] - results["old"]["metrics"][key]
            for key in METRIC_KEYS
        },
        "open_set": open_results or None,
        "open_set_delta_new_minus_old": {
            key: open_results["new"]["metrics"][key] - open_results["old"]["metrics"][key]
            for key in ("auroc", "fpr95", "tpr95", "deployed_fpr", "deployed_tpr")
        } if open_results else None,
    }
    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"REPORT={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
