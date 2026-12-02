"""神经网络模型：PilotNet —— 界面状态多标签分类 + 特征嵌入双头。

设计取舍（见 docs/ITERATION_LOG.md）：
- **不用 torchvision 预训练 backbone**：ImageNet 权重需联网下载，破坏"可复现"要求；
  改为自包含的残差 CNN，在合成数据集上从零训练即可达到高准确率（游戏 UI 是闭集、低纹理熵）。
- **多标签而非 softmax**：`popup`/`network_error` 会叠加在任意界面之上，必须能同时激活多个标签。
- **额外输出 L2 归一化 embedding**：专供开集拒识（Deep kNN / Mahalanobis）与相似帧去重，
  不参与分类损失，避免"为了拒识而牺牲分类精度"。
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

INPUT_H = 256
INPUT_W = 448
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


# --------------------------------------------------------------------------- #
class ResBlock(nn.Module):
    def __init__(self, cin: int, cout: int, stride: int = 1) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(cin, cout, 3, stride=stride, padding=1, bias=False)
        self.bn1 = nn.BatchNorm2d(cout)
        self.conv2 = nn.Conv2d(cout, cout, 3, stride=1, padding=1, bias=False)
        self.bn2 = nn.BatchNorm2d(cout)
        self.skip = (
            nn.Identity()
            if (cin == cout and stride == 1)
            else nn.Sequential(nn.Conv2d(cin, cout, 1, stride=stride, bias=False), nn.BatchNorm2d(cout))
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = F.relu(self.bn1(self.conv1(x)), inplace=True)
        out = self.bn2(self.conv2(out))
        return F.relu(out + self.skip(x), inplace=True)


@dataclass
class PilotNetConfig:
    num_labels: int = 24
    embed_dim: int = 128
    base_channels: int = 32
    input_h: int = INPUT_H
    input_w: int = INPUT_W
    dropout: float = 0.25
    labels: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "num_labels": self.num_labels,
            "embed_dim": self.embed_dim,
            "base_channels": self.base_channels,
            "input_h": self.input_h,
            "input_w": self.input_w,
            "dropout": self.dropout,
            "labels": list(self.labels),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PilotNetConfig":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in (d or {}).items() if k in known})


class PilotNet(nn.Module):
    """输入 (B,3,input_h,input_w) float[0,1] 已归一化；输出 (logits(B,L), embedding(B,E))。"""

    def __init__(self, cfg: PilotNetConfig) -> None:
        super().__init__()
        self.cfg = cfg
        c = cfg.base_channels
        self.stem = nn.Sequential(
            nn.Conv2d(3, c, 5, stride=2, padding=2, bias=False),
            nn.BatchNorm2d(c),
            nn.ReLU(inplace=True),
        )
        self.stage1 = nn.Sequential(ResBlock(c, c * 2, 2), ResBlock(c * 2, c * 2))
        self.stage2 = nn.Sequential(ResBlock(c * 2, c * 4, 2), ResBlock(c * 4, c * 4))
        self.stage3 = nn.Sequential(ResBlock(c * 4, c * 8, 2), ResBlock(c * 8, c * 8))
        self.stage4 = nn.Sequential(ResBlock(c * 8, c * 12, 2), ResBlock(c * 12, c * 12))
        self.feat_dim = c * 12
        self.pool = nn.AdaptiveAvgPool2d(1)
        self.drop = nn.Dropout(cfg.dropout)
        self.cls_head = nn.Linear(self.feat_dim, cfg.num_labels)
        self.emb_head = nn.Linear(self.feat_dim, cfg.embed_dim)

    def features(self, x: torch.Tensor) -> torch.Tensor:
        x = self.stem(x)
        x = self.stage1(x)
        x = self.stage2(x)
        x = self.stage3(x)
        x = self.stage4(x)
        return self.pool(x).flatten(1)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        f = self.drop(self.features(x))
        logits = self.cls_head(f)
        emb = F.normalize(self.emb_head(f), dim=1)
        return logits, emb

    def count_params(self) -> int:
        return sum(p.numel() for p in self.parameters())


# --------------------------------------------------------------------------- #
# 损失
# --------------------------------------------------------------------------- #
class MultiLabelFocalLoss(nn.Module):
    """带 pos_weight 的 focal BCE，应对类别不平衡与多标签共存。"""

    def __init__(self, pos_weight: torch.Tensor | None = None, gamma: float = 1.5) -> None:
        super().__init__()
        self.gamma = gamma
        self.register_buffer("pos_weight", pos_weight)

    def forward(self, logits: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        p = torch.sigmoid(logits)
        ce = F.binary_cross_entropy_with_logits(logits, target, reduction="none", pos_weight=self.pos_weight)
        pt = torch.where(target > 0.5, p, 1 - p)
        return (ce * (1 - pt) ** self.gamma).mean()


def compute_pos_weight(labels: np.ndarray, eps: float = 1e-6) -> torch.Tensor:
    """labels: (N, L) 0/1 矩阵。"""
    pos = labels.sum(axis=0).astype(np.float64)
    neg = labels.shape[0] - pos
    w = (neg + eps) / (pos + eps)
    return torch.tensor(np.clip(w, 1.0, 30.0), dtype=torch.float32)


# --------------------------------------------------------------------------- #
# 预处理
# --------------------------------------------------------------------------- #
def preprocess_bgr(img_bgr: np.ndarray, h: int = INPUT_H, w: int = INPUT_W) -> np.ndarray:
    """BGR uint8 -> float32 CHW，已做 resize + [0,1] + ImageNet 归一化。"""
    import cv2

    if img_bgr.shape[0] != h or img_bgr.shape[1] != w:
        img = cv2.resize(img_bgr, (w, h), interpolation=cv2.INTER_AREA)
    else:
        img = img_bgr
    arr = img.astype(np.float32) / 255.0
    arr = (arr - np.array(IMAGENET_MEAN[::-1], dtype=np.float32)) / np.array(IMAGENET_STD[::-1], dtype=np.float32)
    return np.ascontiguousarray(arr.transpose(2, 0, 1))


# --------------------------------------------------------------------------- #
# 存取
# --------------------------------------------------------------------------- #
def save_checkpoint(path: str | Path, model: PilotNet, cfg: PilotNetConfig, extra: dict[str, Any] | None = None) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"state_dict": model.state_dict(), "config": cfg.to_dict()}
    reserved = {"state_dict", "config"}
    for k, v in (extra or {}).items():
        # 保留键不可被覆盖：曾因 extra['config']=TrainConfig 覆盖模型配置，
        # 导致加载时 num_labels 回落到默认值而 state_dict 尺寸不匹配。
        payload[k if k not in reserved else f"extra_{k}"] = v
    torch.save(payload, p)
    return p


def _infer_cfg_from_state(sd: dict[str, Any], cfg: PilotNetConfig) -> PilotNetConfig:
    """配置缺失/被污染时，直接从权重形状反推结构参数。"""
    if "cls_head.weight" in sd:
        cfg.num_labels = int(sd["cls_head.weight"].shape[0])
    if "emb_head.weight" in sd:
        cfg.embed_dim = int(sd["emb_head.weight"].shape[0])
        cfg.__dict__.setdefault("_feat_dim", int(sd["emb_head.weight"].shape[1]))
    if "stem.0.weight" in sd:
        cfg.base_channels = int(sd["stem.0.weight"].shape[0])
    return cfg


def embedding_head_sha256(model: PilotNet) -> str:
    digest = hashlib.sha256()
    state = model.state_dict()
    for name in ("emb_head.weight", "emb_head.bias"):
        tensor = state[name].detach().cpu().contiguous()
        digest.update(name.encode("utf-8"))
        digest.update(str(tensor.dtype).encode("ascii"))
        digest.update(json.dumps(list(tensor.shape), separators=(",", ":")).encode("ascii"))
        digest.update(tensor.view(torch.uint8).numpy().tobytes())
    return digest.hexdigest()


def require_safe_torch() -> None:
    major, minor = (int(part) for part in torch.__version__.split("+")[0].split(".")[:2])
    if (major, minor) < (2, 6):
        raise RuntimeError("安全 checkpoint 加载要求 Torch >= 2.6；当前版本受 CVE-2025-32434 影响")


def load_checkpoint(path: str | Path | bytes, device: str = "cpu", map_labels: bool = True) -> tuple[PilotNet, PilotNetConfig, dict[str, Any]]:
    require_safe_torch()
    source = io.BytesIO(path) if isinstance(path, bytes) else Path(path)
    raw = torch.load(source, map_location=device, weights_only=True)
    if not isinstance(raw, dict) or not isinstance(raw.get("state_dict"), dict):
        raise ValueError("checkpoint schema 无效：缺少 state_dict")
    cfgd = raw.get("config", {})
    if not isinstance(cfgd, dict) or "num_labels" not in cfgd:
        cfgd = raw.get("extra_config", {}) if isinstance(raw.get("extra_config"), dict) else {}
    cfg = PilotNetConfig.from_dict(cfgd)
    sd = raw["state_dict"]
    inferred = _infer_cfg_from_state(sd, cfg)
    if "cls_head.weight" in sd and inferred.num_labels != cfg.num_labels:
        cfg.num_labels = inferred.num_labels
    feat_dim = int(sd["cls_head.weight"].shape[1]) if "cls_head.weight" in sd else inferred.base_channels * 12
    model = PilotNet(cfg)
    if model.feat_dim != feat_dim:  # base_channels 与实际不符，按实际重建
        cfg.base_channels = max(4, feat_dim // 12)
        model = PilotNet(cfg)
    model.load_state_dict(sd)
    model.eval()
    model.to(device)
    extra = {k: v for k, v in raw.items() if k not in ("state_dict", "config")}
    if map_labels and not cfg.labels:
        cfg.labels = [str(x) for x in extra.get("labels", [])]
    return model, cfg, extra


def export_onnx(path: str | Path, model: PilotNet, cfg: PilotNetConfig, opset: int = 17) -> Path:
    """导出 ONNX。torch>=2.9 默认走 dynamo 导出器（需要 onnxscript），
    这里显式回退到 TorchScript 导出器以避免额外依赖。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    model = model.eval().cpu()
    dummy = torch.zeros(1, 3, cfg.input_h, cfg.input_w, dtype=torch.float32)
    kwargs: dict[str, Any] = dict(
        input_names=["input"],
        output_names=["logits", "embedding"],
        dynamic_axes={"input": {0: "batch"}, "logits": {0: "batch"}, "embedding": {0: "batch"}},
        opset_version=opset,
    )
    try:
        torch.onnx.export(model, dummy, str(p), dynamo=False, **kwargs)
    except TypeError:
        torch.onnx.export(model, dummy, str(p), **kwargs)
    return p
