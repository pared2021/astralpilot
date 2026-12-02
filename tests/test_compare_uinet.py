from __future__ import annotations

import hashlib

from astralpilot.perception.uinet.model import PilotNet, PilotNetConfig, save_checkpoint
from scripts.compare_uinet import load_model


def _save(path, epoch: int, val_acc: float) -> None:
    cfg = PilotNetConfig(num_labels=2, embed_dim=4, base_channels=4, input_h=32, input_w=32,
                         labels=["world", "battle"])
    model = PilotNet(cfg)
    save_checkpoint(path, model, cfg, extra={"epoch": epoch, "val": {"val_acc": val_acc}})


def test_load_model_reports_checkpoint_identity_and_embedded_metrics(tmp_path) -> None:
    path = tmp_path / "uinet.pt"
    _save(path, epoch=3, val_acc=0.75)

    model, cfg, metadata = load_model(path, "cpu")

    assert isinstance(model, PilotNet)
    assert cfg.labels == ["world", "battle"]
    assert metadata["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert metadata["size_bytes"] == path.stat().st_size
    assert metadata["mtime_ns"] == path.stat().st_mtime_ns
    assert metadata["epoch"] == 3
    assert metadata["embedded_val"] == {"val_acc": 0.75}


def test_load_model_metadata_changes_when_checkpoint_is_replaced(tmp_path) -> None:
    path = tmp_path / "uinet.pt"
    _save(path, epoch=3, val_acc=0.75)
    _, _, before = load_model(path, "cpu")

    _save(path, epoch=4, val_acc=0.80)
    _, _, after = load_model(path, "cpu")

    assert after["epoch"] == 4
    assert after["embedded_val"] == {"val_acc": 0.80}
    assert after["sha256"] != before["sha256"]
