"""开集拒识（OOD）：让神经网络"知道自己不知道"。

这是"自我判断能力"的关键一环：遇到没见过的界面（游戏更新、意外弹窗、其他软件窗口）时，
必须拒识并把截图丢进人工标注队列，而不是硬猜一个已知界面然后乱点。

三种互补打分（各自归一化到 [0,1]，越大越陌生），最终取加权融合：
1. **Deep kNN**（Sun et al. 2022）：在 L2 归一化 embedding 空间里到第 k 近邻的距离。
   对"训练集流形之外的样本"最敏感，是非参数方法，新增类别无需重训。
2. **Mahalanobis**（Lee et al. 2018）：类条件高斯的最小马氏距离，捕捉特征分布偏移。
3. **温度标定 max-softmax**：1 - max(p)，校准后的置信度缺口。

阈值不是拍脑袋定的：用验证集里的 in/out 样本按目标 FPR 自动标定（calibrate）。
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import torch


@dataclass
class OodReport:
    knn: float = 0.0
    maha: float = 0.0
    softmax: float = 0.0
    score: float = 0.0  # 融合分
    known: bool = True
    nearest_labels: list[str] = field(default_factory=list)
    nn_distances: list[float] = field(default_factory=list)


@dataclass
class OodConfig:
    k: int = 10
    weights: tuple[float, float, float] = (0.45, 0.35, 0.20)  # knn, maha, softmax
    threshold: float = 0.72
    target_fpr: float = 0.05  # 标定时允许的已知类误拒率
    max_bank: int = 6000  # embedding 库上限，超出按 FIFO 淘汰


class OodDetector:
    def __init__(self, labels: Sequence[str], cfg: OodConfig | None = None) -> None:
        self.labels = list(labels)
        self.source_checkpoint_sha256 = ""
        self.embedding_head_sha256 = ""
        self.cfg = cfg or OodConfig()
        self.bank: np.ndarray = np.zeros((0, 0), dtype=np.float32)  # (N, E) L2-normalized
        self.bank_labels: np.ndarray = np.zeros((0,), dtype=np.int64)
        self.features: np.ndarray = np.zeros((0, 0), dtype=np.float32)  # (N, F) 未归一化，用于 Mahalanobis
        self.temperature: float = 1.0
        self._class_mean: np.ndarray | None = None
        self._shared_prec: np.ndarray | None = None
        self._knn_q: float = 1.0  # 训练集 kNN 距离的高分位数，用于归一化
        self._maha_q: float = 1.0
        self.calibrated: bool = False
        self.calibration: dict[str, Any] = {}

    # ------------------------------------------------------------------ #
    def fit(
        self,
        embeddings: np.ndarray,
        features: np.ndarray,
        label_idx: np.ndarray,
        logits: np.ndarray | None = None,
        targets: np.ndarray | None = None,
    ) -> dict[str, Any]:
        """用训练集特征拟合 kNN 库、类条件高斯与温度；验证集只用于阈值标定。"""
        n = min(len(embeddings), self.cfg.max_bank)
        self.bank = np.ascontiguousarray(embeddings[:n], dtype=np.float32)
        self.bank_labels = np.ascontiguousarray(label_idx[:n], dtype=np.int64)
        self.features = np.ascontiguousarray(features[:n], dtype=np.float32)

        # 类条件均值 + 共享协方差（Tied Gaussian，样本少时更稳）
        dim = self.features.shape[1]
        means = np.zeros((len(self.labels), dim), np.float64)
        counts = np.zeros(len(self.labels), np.float64)
        for c in range(len(self.labels)):
            m = self.bank_labels == c
            if m.any():
                means[c] = self.features[m].mean(axis=0)
                counts[c] = m.sum()
        self._class_mean = means.astype(np.float32)
        centered = np.concatenate(
            [self.features[self.bank_labels == c] - means[c] for c in range(len(self.labels)) if (self.bank_labels == c).any()],
            axis=0,
        ) if counts.sum() else np.zeros((1, dim), np.float32)
        cov = (centered.T @ centered) / max(1, len(centered))
        cov += np.eye(dim, dtype=cov.dtype) * (1e-3 * np.trace(cov) / dim + 1e-6)
        self._shared_prec = np.linalg.pinv(cov).astype(np.float32)

        # kNN 距离归一化分位数
        sample = self.bank[np.random.RandomState(0).choice(len(self.bank), min(600, len(self.bank)), replace=False)]
        d_self = self._knn_distances(sample, exclude_self=True)
        self._knn_q = float(np.quantile(d_self, 0.99)) if len(d_self) else 1.0
        m_self = self._maha_raw(self.features[: min(600, len(self.features))])
        self._maha_q = float(np.quantile(m_self, 0.99)) if len(m_self) else 1.0

        # 温度标定（在提供 logits/targets 时用 NLL 最小化）
        if logits is not None and targets is not None and len(logits):
            self.temperature = self._fit_temperature(logits, targets)

        self.calibrated = True
        self.calibration = {
            "bank_size": int(len(self.bank)),
            "feature_dim": int(dim),
            "knn_q99": self._knn_q,
            "maha_q99": self._maha_q,
            "temperature": self.temperature,
            "labels": list(self.labels),
            "k": self.cfg.k,
            "weights": list(self.cfg.weights),
            "threshold": self.cfg.threshold,
        }
        return self.calibration

    @staticmethod
    def _fit_temperature(logits: np.ndarray, targets: np.ndarray, iters: int = 60) -> float:
        """单参数温度缩放：最小化多标签 NLL。"""
        lg = torch.tensor(logits, dtype=torch.float32)
        tg = torch.tensor(targets, dtype=torch.float32)
        t = torch.ones(1, requires_grad=True)
        opt = torch.optim.LBFGS([t], lr=0.05, max_iter=iters)

        def closure():
            opt.zero_grad()
            loss = torch.nn.functional.binary_cross_entropy_with_logits(lg / t.clamp(min=1e-2), tg)
            loss.backward()
            return loss

        try:
            opt.step(closure)
        except Exception:  # noqa: BLE001
            return 1.0
        # 下界 0.5：验证集上分类完美时 NLL 会把温度压到极低（过度自信），
        # 使 softmax 分量退化为 0/1 而失去区分度。
        return float(np.clip(t.detach().item(), 0.5, 8.0))

    # ------------------------------------------------------------------ #
    def _knn_distances(self, emb: np.ndarray, exclude_self: bool = False) -> np.ndarray:
        """返回每个样本到第 k 近邻的余弦距离（1 - cos）。"""
        if self.bank.shape[0] == 0:
            return np.zeros(len(emb), np.float32)
        k = min(self.cfg.k, self.bank.shape[0])
        sims = emb @ self.bank.T  # (n, N)
        if exclude_self:
            # 自己与自己的相似度=1，需排除：对每行去掉最大值
            np.put_along_axis(sims, sims.argmax(axis=1, keepdims=True), -2.0, axis=1)
        top = np.partition(sims, -k, axis=1)[:, -k]
        return (1.0 - top).astype(np.float32)

    def _knn_labels(self, emb: np.ndarray) -> tuple[list[list[str]], list[list[float]]]:
        if self.bank.shape[0] == 0:
            return [[] for _ in emb], [[] for _ in emb]
        k = min(self.cfg.k, self.bank.shape[0])
        sims = emb @ self.bank.T
        idx = np.argpartition(-sims, k - 1, axis=1)[:, :k]
        row_sort = np.argsort(-np.take_along_axis(sims, idx, axis=1), axis=1)
        idx = np.take_along_axis(idx, row_sort, axis=1)
        labels = [[self.labels[c] for c in row if 0 <= int(c) < len(self.labels)] for row in idx]
        d = (1.0 - np.take_along_axis(sims, idx, axis=1)).astype(np.float32)
        dists = [[float(x) for x in row] for row in d]
        return labels, dists

    def _maha_raw(self, feats: np.ndarray) -> np.ndarray:
        """每类马氏距离的最小值。"""
        if self._class_mean is None or self._shared_prec is None or len(feats) == 0:
            return np.zeros(len(feats), np.float32)
        out = np.zeros(len(feats), np.float32)
        P = self._shared_prec
        for i, f in enumerate(feats):
            best = np.inf
            for c in range(len(self.labels)):
                d = f - self._class_mean[c]
                v = float(d @ P @ d)
                if v < best:
                    best = v
            out[i] = np.sqrt(max(best, 0.0))
        return out

    def _softmax_gap(self, logits: np.ndarray) -> np.ndarray:
        z = logits / max(self.temperature, 1e-3)
        p = 1.0 / (1.0 + np.exp(-z))  # sigmoid（多标签）
        return (1.0 - p.max(axis=1)).astype(np.float32)

    # ------------------------------------------------------------------ #
    def score(self, embedding: np.ndarray, feature: np.ndarray | None, logits: np.ndarray) -> OodReport:
        emb = embedding.reshape(1, -1).astype(np.float32)
        norm = np.linalg.norm(emb) + 1e-9
        emb = emb / norm
        lg = logits.reshape(1, -1).astype(np.float32)

        knn_d = float(self._knn_distances(emb)[0])
        knn_n = float(np.clip(knn_d / max(self._knn_q, 1e-6), 0.0, 2.0) / 2.0)
        if feature is not None and self._shared_prec is not None:
            m = float(self._maha_raw(feature.reshape(1, -1).astype(np.float32))[0])
            maha_n = float(np.clip(m / max(self._maha_q, 1e-6), 0.0, 2.0) / 2.0)
        else:
            m, maha_n = 0.0, 0.0
        sm = float(self._softmax_gap(lg)[0])
        w = self.cfg.weights
        total = w[0] + w[1] + w[2]
        fused = (w[0] * knn_n + w[1] * maha_n + w[2] * sm) / total if total else sm

        near_labels, near_dists = self._knn_labels(emb)
        nl = near_labels[0] if near_labels else []
        nd = near_dists[0] if near_dists else []
        return OodReport(
            knn=round(knn_n, 4),
            maha=round(maha_n, 4),
            softmax=round(sm, 4),
            score=round(float(fused), 4),
            known=bool(fused <= self.cfg.threshold),
            nearest_labels=nl[:5],
            nn_distances=[round(x, 4) for x in nd[:5]],
        )

    # ------------------------------------------------------------------ #
    def calibrate_threshold(self, in_scores: Sequence[float], out_scores: Sequence[float]) -> float:
        """自动选阈值。in=已知样本分数，out=陌生样本分数，判定规则为 score >= threshold 时拒识。

        策略：优先保证已知样本误拒率 <= target_fpr；若两类可分（陌生样本的低分位
        仍高于已知样本的高分位），则取中点以同时拉高检出率。
        """
        if not len(in_scores):
            return self.cfg.threshold
        thr_fpr = float(np.quantile(np.asarray(in_scores, np.float32), 1.0 - self.cfg.target_fpr))
        if len(out_scores):
            thr_tpr = float(np.quantile(np.asarray(out_scores, np.float32), self.cfg.target_fpr))
            thr = (thr_fpr + thr_tpr) / 2 if thr_tpr > thr_fpr else thr_fpr
        else:
            thr = thr_fpr
        self.cfg.threshold = round(float(np.clip(thr, 0.05, 0.98)), 4)
        self.calibration["threshold"] = self.cfg.threshold
        self.calibration["calibrated_on"] = {
            "in": len(in_scores),
            "out": len(out_scores),
            "target_fpr": self.cfg.target_fpr,
            "thr_fpr": round(thr_fpr, 4),
        }
        return self.cfg.threshold

    def extend_bank(self, embeddings: np.ndarray, label_idx: np.ndarray, features: np.ndarray) -> int:
        """自我迭代：把新确认的样本并入 kNN 库（无需重训即可扩展已知流形）。"""
        add = min(len(embeddings), max(0, self.cfg.max_bank - len(self.bank)))
        if add <= 0:
            return 0
        self.bank = np.concatenate([self.bank, embeddings[:add].astype(np.float32)])
        self.bank_labels = np.concatenate([self.bank_labels, label_idx[:add].astype(np.int64)])
        self.features = np.concatenate([self.features, features[:add].astype(np.float32)])
        self.calibration["bank_size"] = int(len(self.bank))
        return int(add)

    # ------------------------------------------------------------------ #
    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            p,
            bank=self.bank,
            bank_labels=self.bank_labels,
            features=self.features[: min(len(self.features), self.cfg.max_bank)],
            class_mean=self._class_mean if self._class_mean is not None else np.zeros((0, 0), np.float32),
            shared_prec=self._shared_prec if self._shared_prec is not None else np.zeros((0, 0), np.float32),
            knn_q=np.float32(self._knn_q),
            maha_q=np.float32(self._maha_q),
            temperature=np.float32(self.temperature),
            threshold=np.float32(self.cfg.threshold),
            labels=np.array(self.labels),
            source_checkpoint_sha256=np.array(self.source_checkpoint_sha256),
            embedding_head_sha256=np.array(self.embedding_head_sha256),
            k=np.int64(self.cfg.k),
            weights=np.array(self.cfg.weights, np.float32),
        )
        return p

    @classmethod
    def load(cls, path: str | Path | bytes) -> "OodDetector":
        source = io.BytesIO(path) if isinstance(path, bytes) else Path(path)
        z = np.load(source, allow_pickle=False)
        labels = [str(x) for x in z["labels"]]
        cfg = OodConfig(
            k=int(z["k"]),
            weights=tuple(float(x) for x in z["weights"]),
            threshold=float(z["threshold"]),
        )
        det = cls(labels, cfg)
        det.source_checkpoint_sha256 = str(z["source_checkpoint_sha256"]) if "source_checkpoint_sha256" in z else ""
        det.embedding_head_sha256 = str(z["embedding_head_sha256"]) if "embedding_head_sha256" in z else ""
        det.bank = z["bank"]
        det.bank_labels = z["bank_labels"]
        det.features = z["features"]
        cm, sp = z["class_mean"], z["shared_prec"]
        det._class_mean = cm if cm.size else None
        det._shared_prec = sp if sp.size else None
        det._knn_q = float(z["knn_q"])
        det._maha_q = float(z["maha_q"])
        det.temperature = float(z["temperature"])
        det.calibrated = True
        det.calibration = {"bank_size": int(len(det.bank)), "temperature": det.temperature, "threshold": cfg.threshold}
        return det
