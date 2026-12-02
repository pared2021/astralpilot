"""Fine-tune production UINet adding main_menu real frames + synthetic replay; fit OOD."""
from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import torch  # noqa: E402
from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from astralpilot.learning.jsonl_dataset import import_labels_jsonl  # noqa: E402
from astralpilot.perception.uinet.train import TrainConfig, train  # noqa: E402

ensure_utf8_stdio()
PROD = ROOT / "assets/models/uinet.pt"


def main() -> int:
    ck = torch.load(PROD, map_location="cpu", weights_only=True)
    labels = list(ck["labels"])
    holdout = list(ck.get("ood_holdout") or [])
    jsonl_out = ROOT / "data/jsonl_finetune_mm"
    jsonls = [
        ROOT / "data/user_screenshot_imports/mail_20261129_a/mail/labels.jsonl",
        ROOT / "data/user_screenshot_imports/mail_20261129_b/mail/labels.jsonl",
        ROOT / "data/real_jsonl/live_map_world.jsonl",
        ROOT / "data/real_jsonl/live_main_menu.jsonl",
    ]
    import_labels_jsonl([str(p) for p in jsonls], str(jsonl_out), allow_fixtures=False, check_dataset=True)
    cfg = TrainConfig(
        epochs=6, lr=5e-5, batch_size=32, embed_dim=128, base_channels=32,
        input_h=256, input_w=448, freeze_stem_epochs=2, warmup_epochs=1,
        out_dir=str(ROOT / "data/models_finetune_mm"), device="cuda", export_onnx=True,
    )
    report = train(
        [str(ROOT / "data/dataset"), str(jsonl_out)],
        cfg=cfg, labels=labels, ood_holdout=holdout, pretrained=str(PROD),
    )
    print(json.dumps({"status": "finetune_mm_done", "out_dir": cfg.out_dir,
                      "val": report.get("val"), "labels": len(labels)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())