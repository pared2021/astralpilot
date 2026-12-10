"""推理运行时：把训练好的 PilotNet + OOD 检测器封装成一次调用即可得到 NnPrediction。

后端优先级：ONNXRuntime(CUDA→CPU) > PyTorch(CUDA→CPU)。ONNX 在生产路径上更快更稳，
但 PyTorch 后端保证"训练完立刻能用、无需导出成功"。
"""

from __future__ import annotations

import hashlib
import io
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from astralpilot.core.exceptions import ModelNotReadyError
from astralpilot.core.logger import get_logger
from astralpilot.core.types import NnPrediction
from astralpilot.perception.uinet.model import INPUT_H, INPUT_W, PilotNetConfig, preprocess_bgr
from astralpilot.perception.uinet.ood import OodDetector, OodReport

log = get_logger("uinet")


@dataclass
class InferConfig:
    model_path: str = "assets/models/uinet.pt"
    onnx_path: str = "assets/models/uinet.onnx"
    ood_path: str = "assets/models/uinet_ood.npz"
    model_bytes: bytes | None = None
    onnx_bytes: bytes | None = None
    ood_bytes: bytes | None = None
    artifact_name: str | None = None
    device: str = "auto"  # auto | cuda | cpu
    backend: str = "auto"  # auto | onnx | torch
    input_h: int = INPUT_H
    input_w: int = INPUT_W
    threshold: float = 0.55
    #: None = 使用训练时标定出的 OOD 阈值；显式赋值才覆盖。
    #: 曾因默认 0.72 无条件覆盖标定值(0.41)，导致留出类无法被拒识。
    ood_threshold: float | None = None
    #: 分类概率高于此值时，允许推翻 kNN 的"陌生感"判定为已知。
    #: 理由：Deep kNN 对像素级偏移敏感，而语义极明确的帧不该被误拒。
    override_ood_prob: float = 0.93
    #: 模型自己学出来的拒识类名：top-1 是它时，一律判为拒识（known=False）。
    #: 实测（round04 冻结集）：OOD 分数在真实帧上**分不开**开集与支持集
    #: （真实标题屏 0.461~0.474 vs daily_training 0.472~0.477，几乎重叠），
    #: 但 NN 的 top-1 标签在 11/12 帧标题屏上就是 "unknown"（置信 0.74~0.81）——
    #: 模型已经说了"我不认识"，必须把它当拒识，不能只看 OOD 分数。
    reject_on_unknown_class: bool = True
    unknown_class: str = "unknown"
    top_k: int = 6
    prefer_onnx: bool = True


class UiNetPredictor:
    """线程安全的界面状态预测器。"""

    def __init__(self, cfg: InferConfig | None = None) -> None:
        self.cfg = cfg or InferConfig()
        self._backend: str = ""
        self._sess: Any = None
        self._torch_model: Any = None
        self._torch_device: str = "cpu"
        self._net_cfg: PilotNetConfig | None = None
        self._labels: list[str] = []
        self._artifact_path: Path | None = None
        self._artifact_sha256 = ""
        self._labels_source = ""
        self._labels_artifact_path: Path | None = None
        self._labels_artifact_sha256 = ""
        self._embedding_dim: int | None = None
        self._embedding_head_sha256 = ""
        self._source_checkpoint_sha256 = ""
        self._checkpoint_aligned = False
        self._ood_artifact_path: Path | None = None
        self._ood_sha256 = ""
        self._ood: OodDetector | None = None
        self._ood_error: str = ""
        self._load_error: str = ""
        self._lock = threading.RLock()
        self.stats = {"calls": 0, "total_ms": 0.0, "last_ms": 0.0, "unknown": 0, "errors": 0}

    # ------------------------------------------------------------------ #
    @property
    def labels(self) -> list[str]:
        self.ensure_loaded()
        return list(self._labels)

    @property
    def ready(self) -> bool:
        try:
            self.ensure_loaded()
            return bool(self._labels)
        except ModelNotReadyError:
            return False

    @property
    def version(self) -> str:
        self.ensure_loaded()
        name = self._artifact_path.name if self._artifact_path is not None else self.cfg.artifact_name
        if not name or not self._artifact_sha256:
            return f"{self._backend}:unbound"
        version = f"{self._backend}:{name}:{self._artifact_sha256}"
        if self._backend == "onnx" and self._checkpoint_aligned and self._labels_artifact_sha256:
            version = f"{version}:labels={self._labels_artifact_sha256}"
        return version

    @property
    def load_error(self) -> str:
        return self._load_error

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _bind_model_artifact(self, path: Path) -> None:
        resolved = path.resolve()
        self._artifact_path = resolved
        self._artifact_sha256 = self._file_sha256(resolved)

    def _bind_ood_artifact(self, path: Path) -> None:
        resolved = path.resolve()
        self._ood_artifact_path = resolved
        self._ood_sha256 = self._file_sha256(resolved)

    def ensure_loaded(self) -> None:
        if self._labels and (self._sess is not None or self._torch_model is not None):
            return
        with self._lock:
            if self._labels and (self._sess is not None or self._torch_model is not None):
                return
            if self._load_error:
                raise ModelNotReadyError(self._load_error)
            order = ["onnx", "torch"] if self.cfg.prefer_onnx else ["torch", "onnx"]
            if self.cfg.backend in ("onnx", "torch"):
                order = [self.cfg.backend]
            errs: list[str] = []
            for b in order:
                try:
                    if b == "onnx":
                        self._load_onnx()
                    else:
                        self._load_torch()
                    self._backend = b
                    break
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{b}: {type(e).__name__}: {e}")
            if not self._backend:
                self._load_error = "模型加载失败 -> " + " | ".join(errs)
                raise ModelNotReadyError(self._load_error)
            self._load_ood()
            log.info("UINet 就绪 backend=%s device=%s labels=%d ood=%s",
                     self._backend, self._torch_device, len(self._labels),
                     "yes" if self._ood else "no")

    def _resolve_device(self) -> str:
        if self.cfg.device in ("cuda", "cpu"):
            return self.cfg.device
        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:  # noqa: BLE001
            return "cpu"

    def _load_onnx(self) -> None:
        if self.cfg.onnx_bytes is not None:
            self._artifact_path = None
            self._artifact_sha256 = hashlib.sha256(self.cfg.onnx_bytes).hexdigest()
            source: str | Path | bytes = self.cfg.onnx_bytes
        else:
            p = Path(self.cfg.onnx_path)
            if not p.is_absolute():
                from astralpilot.core.config import resolve

                p = resolve(p)
            if not p.exists():
                raise FileNotFoundError(f"ONNX 模型不存在: {p}")
            self._bind_model_artifact(p)
            source = str(p)
        import onnxruntime as ort

        dev = self._resolve_device()
        providers = (
            ["CUDAExecutionProvider", "CPUExecutionProvider"] if dev == "cuda" else ["CPUExecutionProvider"]
        )
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._sess = ort.InferenceSession(source, sess_options=so, providers=providers)
        self._torch_device = dev
        meta = self._sess.get_modelmeta().custom_metadata_map
        labels = meta.get("labels")
        self._labels_source = ""
        self._labels_artifact_path = None
        self._labels_artifact_sha256 = ""
        self._embedding_dim = None
        self._embedding_head_sha256 = ""
        self._source_checkpoint_sha256 = ""
        self._checkpoint_aligned = False
        if labels:
            self._labels = [x for x in labels.split(",") if x]
            self._labels_source = "onnx_metadata"
            if self.cfg.model_bytes is not None:
                self._labels_artifact_path = None
                self._labels_artifact_sha256 = hashlib.sha256(self.cfg.model_bytes).hexdigest()
            else:
                checkpoint = Path(self.cfg.model_path)
                if not checkpoint.is_absolute():
                    from astralpilot.core.config import resolve

                    checkpoint = resolve(checkpoint)
                if checkpoint.is_file():
                    self._labels_artifact_path = checkpoint.resolve()
                    self._labels_artifact_sha256 = self._file_sha256(checkpoint)
        else:
            self._labels = self._labels_from_torch_ckpt() or self._labels
            if self._labels:
                self._labels_source = "torch_checkpoint"
        if not self._labels:
            raise RuntimeError("ONNX 元数据里没有 labels，无法建立类别映射")
        outputs = self._sess.get_outputs()
        if not outputs:
            raise RuntimeError("ONNX 模型没有输出")
        output_shape = outputs[0].shape
        if len(output_shape) == 2 and isinstance(output_shape[1], int) and output_shape[1] != len(self._labels):
            raise RuntimeError(
                f"ONNX 输出维度与 labels 不一致：{output_shape[1]} != {len(self._labels)}"
            )
        if len(outputs) > 1 and len(outputs[1].shape) == 2 and isinstance(outputs[1].shape[1], int):
            self._embedding_dim = outputs[1].shape[1]
        inp = self._sess.get_inputs()[0]
        if len(inp.shape) == 4 and isinstance(inp.shape[2], int) and isinstance(inp.shape[3], int):
            self.cfg.input_h, self.cfg.input_w = inp.shape[2], inp.shape[3]
        if self._labels_artifact_path is not None or self.cfg.model_bytes is not None:
            try:
                self._verify_onnx_checkpoint_alignment()
            except Exception as e:  # noqa: BLE001
                self._checkpoint_aligned = False
                if self._labels_source == "torch_checkpoint":
                    raise
                log.warning("ONNX 内嵌 labels 未通过 checkpoint 对齐：%s", e)

    def _labels_from_torch_ckpt(self) -> list[str]:
        try:
            import torch

            from astralpilot.core.config import resolve
            from astralpilot.perception.uinet.model import require_safe_torch

            if self.cfg.model_bytes is not None:
                self._labels_artifact_path = None
                self._labels_artifact_sha256 = hashlib.sha256(self.cfg.model_bytes).hexdigest()
                source: str | Path | bytes = io.BytesIO(self.cfg.model_bytes)
            else:
                p = Path(self.cfg.model_path)
                if not p.is_absolute():
                    p = resolve(p)
                if not p.exists():
                    return []
                self._labels_artifact_path = p.resolve()
                self._labels_artifact_sha256 = self._file_sha256(p)
                source = p
            require_safe_torch()
            raw = torch.load(source, map_location="cpu", weights_only=True)
            if not isinstance(raw, dict) or not isinstance(raw.get("config", {}), dict):
                raise ValueError("checkpoint schema 无效")
            cfgd = raw.get("config", {})
            labels = cfgd.get("labels") or raw.get("labels") or []
            self._net_cfg = PilotNetConfig.from_dict(cfgd)
            return [str(x) for x in labels]
        except Exception as e:  # noqa: BLE001
            log.debug("从 torch ckpt 读取 labels 失败: %s", e)
            return []

    def _verify_onnx_checkpoint_alignment(self) -> None:
        import torch

        from astralpilot.perception.uinet.model import embedding_head_sha256, load_checkpoint

        if self.cfg.model_bytes is not None:
            source: str | Path | bytes = self.cfg.model_bytes
        elif self._labels_artifact_path is not None:
            source = self._labels_artifact_path
        else:
            raise RuntimeError("ONNX labels 来源 checkpoint 未绑定")
        model, net_cfg, extra = load_checkpoint(source, device="cpu")
        checkpoint_labels = net_cfg.labels or list(extra.get("labels", []))
        if [str(label) for label in checkpoint_labels] != self._labels:
            raise RuntimeError("ONNX labels 与 checkpoint 标签顺序不一致")
        if model.cls_head.out_features != len(self._labels):
            raise RuntimeError("checkpoint 分类头维度与 labels 不一致")
        element_count = 3 * self.cfg.input_h * self.cfg.input_w
        ramp = np.linspace(-1.0, 1.0, element_count, dtype=np.float32).reshape(
            1, 3, self.cfg.input_h, self.cfg.input_w,
        )
        probes = (
            np.zeros((1, 3, self.cfg.input_h, self.cfg.input_w), dtype=np.float32),
            np.ones((1, 3, self.cfg.input_h, self.cfg.input_w), dtype=np.float32),
            ramp,
            np.random.default_rng(0).normal(0.0, 1.0, ramp.shape).astype(np.float32),
        )
        embedding_dim: int | None = None
        with torch.no_grad():
            for index, probe in enumerate(probes):
                outputs = self._sess.run(None, {self._sess.get_inputs()[0].name: probe})
                if len(outputs) < 2:
                    raise RuntimeError("ONNX 缺少 embedding 输出，无法验证 OOD 对齐")
                onnx_logits = np.asarray(outputs[0], dtype=np.float32)
                onnx_embedding = np.asarray(outputs[1], dtype=np.float32)
                features = model.features(torch.from_numpy(probe))
                torch_logits = model.cls_head(features).cpu().numpy()
                torch_embedding = torch.nn.functional.normalize(
                    model.emb_head(features), dim=1,
                ).cpu().numpy()
                if onnx_logits.shape != torch_logits.shape or not np.allclose(
                    onnx_logits, torch_logits, rtol=1e-3, atol=1e-4,
                ):
                    raise RuntimeError(f"ONNX 与 checkpoint 分类输出不对齐：probe={index}")
                if onnx_embedding.shape != torch_embedding.shape or not np.allclose(
                    onnx_embedding, torch_embedding, rtol=1e-3, atol=1e-4,
                ):
                    raise RuntimeError(f"ONNX 与 checkpoint embedding 不对齐：probe={index}")
                embedding_dim = int(torch_embedding.shape[1])
        self._embedding_dim = embedding_dim
        self._embedding_head_sha256 = embedding_head_sha256(model)
        self._source_checkpoint_sha256 = self._labels_artifact_sha256
        self._checkpoint_aligned = True

    def _load_torch(self) -> None:
        import torch

        from astralpilot.core.config import resolve
        from astralpilot.perception.uinet.model import embedding_head_sha256, load_checkpoint

        if self.cfg.model_bytes is not None:
            self._artifact_path = None
            self._artifact_sha256 = hashlib.sha256(self.cfg.model_bytes).hexdigest()
            self._labels_artifact_path = None
            self._labels_artifact_sha256 = self._artifact_sha256
            source: str | Path | bytes = self.cfg.model_bytes
        else:
            p = Path(self.cfg.model_path)
            if not p.is_absolute():
                p = resolve(p)
            if not p.exists():
                raise FileNotFoundError(f"checkpoint 不存在: {p}")
            self._bind_model_artifact(p)
            source = p
        dev = self._resolve_device()
        if dev == "cuda" and not torch.cuda.is_available():
            dev = "cpu"
        model, net_cfg, extra = load_checkpoint(source, device=dev)
        labels = net_cfg.labels or list(extra.get("labels", []))
        if not labels:
            raise RuntimeError("checkpoint 里没有 labels")
        if model.cls_head.out_features != len(labels):
            raise RuntimeError("checkpoint 分类头维度与 labels 不一致")
        self._torch_model = model
        self._net_cfg = net_cfg
        self._labels = [str(x) for x in labels]
        self._labels_source = "torch_checkpoint"
        if self.cfg.model_bytes is None:
            self._labels_artifact_path = p.resolve()
        self._labels_artifact_sha256 = self._artifact_sha256
        self._embedding_dim = int(model.emb_head.out_features)
        self._embedding_head_sha256 = embedding_head_sha256(model)
        self._source_checkpoint_sha256 = self._artifact_sha256
        self._checkpoint_aligned = True
        self._torch_device = dev
        self.cfg.input_h, self.cfg.input_w = net_cfg.input_h, net_cfg.input_w

    def _load_ood(self) -> None:
        self._ood = None
        self._ood_error = ""
        self._ood_artifact_path = None
        self._ood_sha256 = ""
        try:
            from astralpilot.core.config import resolve

            if self.cfg.ood_bytes is not None:
                self._ood_sha256 = hashlib.sha256(self.cfg.ood_bytes).hexdigest()
                source: str | Path | bytes = self.cfg.ood_bytes
            else:
                p = Path(self.cfg.ood_path)
                if not p.is_absolute():
                    p = resolve(p)
                if not p.exists():
                    raise FileNotFoundError(f"OOD 工件不存在：{p}")
                source = p
            self._ood = OodDetector.load(source)
            if self.cfg.ood_threshold:
                self._ood.cfg.threshold = float(self.cfg.ood_threshold)
            if list(self._ood.labels) != list(self._labels):
                raise ValueError(
                    f"OOD 标签与模型标签不一致：{self._ood.labels} != {self._labels}"
                )
            if (
                not self._source_checkpoint_sha256
                or not self._embedding_head_sha256
                or self._ood.source_checkpoint_sha256 != self._source_checkpoint_sha256
                or self._ood.embedding_head_sha256 != self._embedding_head_sha256
            ):
                raise ValueError("OOD 未绑定到来源 checkpoint 与 embedding head")
            if self._embedding_dim is not None and (
                self._ood.bank.ndim != 2
                or self._ood.bank.shape[0] == 0
                or self._ood.bank.shape[1] != self._embedding_dim
            ):
                raise ValueError(
                    "OOD embedding 维度与模型不一致："
                    f"{self._ood.bank.shape} != (N, {self._embedding_dim})"
                )
            if self.cfg.ood_bytes is None:
                self._bind_ood_artifact(p)
        except Exception as e:  # noqa: BLE001
            self._ood_error = f"{type(e).__name__}: {e}"
            log.warning("OOD 检测器不可用，NN 将保持拒识：%s", self._ood_error)
            self._ood = None

    # ------------------------------------------------------------------ #
    def _forward(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
        """返回 (logits, embedding, feature|None)。"""
        if self._backend == "onnx":
            outs = self._sess.run(None, {self._sess.get_inputs()[0].name: x})
            logits = np.asarray(outs[0], np.float32)
            emb = np.asarray(outs[1], np.float32) if len(outs) > 1 else np.zeros((len(x), 128), np.float32)
            return logits, emb, None
        import torch

        with torch.no_grad():
            t = torch.from_numpy(x).to(self._torch_device)
            feat = self._torch_model.features(t)
            logits = self._torch_model.cls_head(feat)
            emb = torch.nn.functional.normalize(self._torch_model.emb_head(feat), dim=1)
            return (logits.cpu().numpy().astype(np.float32), emb.cpu().numpy().astype(np.float32),
                    feat.cpu().numpy().astype(np.float32))

    def predict(self, image_bgr: np.ndarray, with_ood: bool = True) -> NnPrediction:
        """输入 BGR 原图（任意分辨率），输出 NnPrediction。"""
        t0 = time.perf_counter()
        try:
            self.ensure_loaded()
        except ModelNotReadyError:
            self.stats["errors"] += 1
            return NnPrediction(labels={}, known=False, ood_score=1.0, elapsed_ms=0.0, model_version="unavailable")
        try:
            x = preprocess_bgr(image_bgr, self.cfg.input_h, self.cfg.input_w)[None, ...]
            logits, emb, feat = self._forward(x)
            if logits.ndim != 2 or logits.shape[0] != 1 or logits.shape[1] != len(self._labels):
                raise RuntimeError("模型输出维度与 labels 不一致")
            probs = 1.0 / (1.0 + np.exp(-logits[0]))
            pairs = sorted(zip(self._labels, probs.tolist()), key=lambda kv: -kv[1])
            top = {k: round(v, 5) for k, v in pairs[: self.cfg.top_k]}

            ood_rep: OodReport | None = None
            top_prob = float(pairs[0][1]) if pairs else 0.0
            if with_ood and self._ood is not None:
                ood_rep = self._ood.score(emb[0], feat[0] if feat is not None else None, logits[0])
                ood_score = ood_rep.score
                # kNN 对像素级偏移敏感：分类概率极高时允许推翻拒识，避免已知界面被频繁误判为陌生
                known = bool(ood_rep.known or top_prob >= self.cfg.override_ood_prob)
            elif with_ood:
                ood_score = 1.0
                known = False
            else:
                ood_score = float(1.0 - top_prob)
                known = top_prob >= self.cfg.threshold
            if top_prob < self.cfg.threshold:
                known = False
            # "unknown" 是模型自己学出来的拒识类：说"我不认识"就当拒识处理。
            rejected_by = ""
            if (
                self.cfg.reject_on_unknown_class
                and pairs
                and pairs[0][0] == self.cfg.unknown_class
            ):
                known = False
                rejected_by = "unknown_class"

            ms = (time.perf_counter() - t0) * 1000
            self.stats["calls"] += 1
            self.stats["total_ms"] += ms
            self.stats["last_ms"] = ms
            if not known:
                self.stats["unknown"] += 1
            pred = NnPrediction(
                labels=top,
                embedding=emb[0] if with_ood else None,
                ood_score=round(float(ood_score), 4),
                known=known,
                elapsed_ms=round(ms, 2),
                model_version=self.version,
            )
            pred.labels_all = dict(pairs)  # type: ignore[attr-defined]
            pred.top_prob = top_prob  # type: ignore[attr-defined]
            pred.game_frame = bool(pairs and pairs[0][0] != "unknown")  # type: ignore[attr-defined]
            pred.ood_overridden = bool(ood_rep is not None and not ood_rep.known and known)  # type: ignore[attr-defined]
            pred.rejected_by = rejected_by  # type: ignore[attr-defined]
            pred.ood_error = self._ood_error  # type: ignore[attr-defined]
            if ood_rep is not None:
                pred.ood_detail = ood_rep.__dict__  # type: ignore[attr-defined]
            if feat is not None:
                pred.feature = feat[0]  # type: ignore[attr-defined]
            return pred
        except Exception as e:  # noqa: BLE001
            self.stats["errors"] += 1
            log.warning("神经网络推理失败: %s", e)
            return NnPrediction(labels={}, known=False, ood_score=1.0,
                                elapsed_ms=(time.perf_counter() - t0) * 1000, model_version="error")

    @property
    def avg_ms(self) -> float:
        return self.stats["total_ms"] / self.stats["calls"] if self.stats["calls"] else 0.0

    def info(self) -> dict[str, Any]:
        try:
            self.ensure_loaded()
        except ModelNotReadyError as e:
            return {"ready": False, "error": str(e)}
        return {
            "ready": True,
            "backend": self._backend,
            "device": self._torch_device,
            "model_version": self.version,
            "artifact": str(self._artifact_path) if self._artifact_path else None,
            "artifact_sha256": self._artifact_sha256,
            "labels_source": self._labels_source,
            "labels_artifact": str(self._labels_artifact_path) if self._labels_artifact_path else None,
            "labels_artifact_sha256": self._labels_artifact_sha256,
            "checkpoint_aligned": self._checkpoint_aligned,
            "embedding_dim": self._embedding_dim,
            "embedding_head_sha256": self._embedding_head_sha256,
            "source_checkpoint_sha256": self._source_checkpoint_sha256,
            "ood_artifact": str(self._ood_artifact_path) if self._ood_artifact_path else None,
            "ood_sha256": self._ood_sha256,
            "num_labels": len(self._labels),
            "labels": self._labels,
            "input": f"{self.cfg.input_w}x{self.cfg.input_h}",
            "ood": bool(self._ood),
            "ood_error": self._ood_error,
            "ood_threshold": self._ood.cfg.threshold if self._ood else self.cfg.ood_threshold,
            "ood_bank": int(len(self._ood.bank)) if self._ood else 0,
            "temperature": round(self._ood.temperature, 4) if self._ood else None,
            "params": self._net_cfg.to_dict() if self._net_cfg else None,
            "avg_ms": round(self.avg_ms, 2),
            "stats": dict(self.stats),
        }

    def reload(self) -> None:
        with self._lock:
            self._sess = None
            self._torch_model = None
            self._ood = None
            self._ood_error = ""
            self._labels = []
            self._labels_source = ""
            self._labels_artifact_path = None
            self._labels_artifact_sha256 = ""
            self._embedding_dim = None
            self._embedding_head_sha256 = ""
            self._source_checkpoint_sha256 = ""
            self._checkpoint_aligned = False
            self._artifact_path = None
            self._artifact_sha256 = ""
            self._ood_artifact_path = None
            self._ood_sha256 = ""
            self._load_error = ""
            self._backend = ""
        self.ensure_loaded()

    def extend_known(self, embeddings: np.ndarray, labels: Sequence[str], features: np.ndarray | None = None) -> int:
        """自我迭代：把新确认样本并入 kNN 库，立即扩展"已知界面"流形（无需重训）。"""
        self.ensure_loaded()
        if self._ood is None:
            return 0
        idx = np.array([self._labels.index(label) if label in self._labels else -1 for label in labels], dtype=np.int64)
        keep = idx >= 0
        if not keep.any():
            return 0
        feats = features[keep] if features is not None else np.zeros((int(keep.sum()), 1), np.float32)
        added = self._ood.extend_bank(embeddings[keep], idx[keep], feats)
        if added:
            try:
                from astralpilot.core.config import resolve

                p = Path(self.cfg.ood_path)
                self._ood.save(p if p.is_absolute() else resolve(p))
            except Exception as e:  # noqa: BLE001
                log.warning("OOD 库保存失败: %s", e)
        return added
