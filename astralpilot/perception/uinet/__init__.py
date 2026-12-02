"""UINet：神经网络自主判断模块。"""

import importlib

from astralpilot.perception.uinet.dataset import AugConfig, DatasetStats, UiDataset, build_stats, discover_labels
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor
from astralpilot.perception.uinet.model import (
    PilotNet,
    PilotNetConfig,
    export_onnx,
    load_checkpoint,
    preprocess_bgr,
    save_checkpoint,
)
from astralpilot.perception.uinet.ood import OodConfig, OodDetector, OodReport


def __getattr__(name: str):
    if name in {"TrainConfig", "evaluate", "train"}:
        module = importlib.import_module("astralpilot.perception.uinet.train")
        for attribute in ("TrainConfig", "evaluate", "train"):
            globals()[attribute] = getattr(module, attribute)
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AugConfig",
    "DatasetStats",
    "UiDataset",
    "build_stats",
    "discover_labels",
    "InferConfig",
    "UiNetPredictor",
    "PilotNet",
    "PilotNetConfig",
    "export_onnx",
    "load_checkpoint",
    "preprocess_bgr",
    "save_checkpoint",
    "OodConfig",
    "OodDetector",
    "OodReport",
    "TrainConfig",
    "evaluate",
    "train",
]
