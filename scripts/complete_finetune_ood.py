"""Complete fine-tune pipeline: load best checkpoint, fit OOD on train embeddings, save bound model."""
from __future__ import annotations
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import torch  # noqa: E402
from torch.utils.data import DataLoader  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.perception.uinet.dataset import UiDataset  # noqa: E402
from astralpilot.perception.uinet.model import (  # noqa: E402
    embedding_head_sha256, load_checkpoint, save_checkpoint,
)
from astralpilot.perception.uinet.train import evaluate, fit_ood_from_train  # noqa: E402

ensure_utf8_stdio()
OUT = ROOT / "data/models_finetune_prod"


def main() -> int:
    device = "cuda" if torch.cuda.is_available() else "cpu"
    ck = torch.load(ROOT / "assets/models/uinet.pt", map_location="cpu", weights_only=True)
    labels = list(ck["labels"])
    model, net_cfg, _ = load_checkpoint(OUT / "uinet_best.pt", device=device, map_labels=False)
    roots = [str(ROOT / "data/dataset"), str(ROOT / "data/jsonl_finetune_prod")]
    train_ds = UiDataset(roots, labels, "train", aug=None, val_ratio=0.12, seed=0, h=256, w=448)
    train_eval = evaluate(model, DataLoader(train_ds, batch_size=32, shuffle=False), device)
    ood = fit_ood_from_train(labels, train_eval)
    final = OUT / "uinet.pt"
    save_checkpoint(final, model, net_cfg, {
        "labels": labels, "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "device": device, "finetune_from": "assets/models/uinet.pt",
        "train": {k: round(float(v), 5) for k, v in train_eval.items() if k in ("loss", "acc", "f1_macro", "n")},
        "ood": ood.calibration, "ood_holdout": list(ck.get("ood_holdout") or []),
    })
    ood.source_checkpoint_sha256 = hashlib.sha256(final.read_bytes()).hexdigest()
    ood.embedding_head_sha256 = embedding_head_sha256(model)
    ood.save(OUT / "uinet_ood.npz")
    print(json.dumps({"status": "ood_complete", "model": str(final),
                      "ood_bank": len(ood.bank), "checkpoint_sha256": ood.source_checkpoint_sha256[:16]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())