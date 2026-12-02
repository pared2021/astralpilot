"""不依赖 mockgame 的自检：验证 UINet 全链路（建模/训练/评估/OOD/导出/推理）。

运行：python -m scripts.smoke_uinet
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.perception.uinet.dataset import AugConfig, UiDataset, build_stats, discover_labels  # noqa: E402
from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor  # noqa: E402
from astralpilot.perception.uinet.model import PilotNet, PilotNetConfig, preprocess_bgr  # noqa: E402
from astralpilot.perception.uinet.ood import OodConfig, OodDetector  # noqa: E402
from astralpilot.perception.uinet.train import TrainConfig, evaluate, train  # noqa: E402

TMP = ROOT / "data" / "_smoke"


def make_fake_dataset(out: Path, n_class: int = 60, num_classes: int = 6, seed: int = 0) -> dict:
    """造一个"每个类有独特几何图案"的小数据集，用于验证训练管线是否真的能学到东西。"""
    rng = np.random.RandomState(seed)
    img_dir = out / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    rows = ["filename,screen_id,labels,split"]
    names = [f"cls{i}" for i in range(num_classes)] + ["unknown"]
    counts = {n: 0 for n in names}
    for ci, name in enumerate(names):
        for i in range(n_class):
            img = np.full((360, 640, 3), 18 + ci * 12, np.uint8)
            # 每类一个独特的形状组合 + 位置
            for k in range(4):
                cx = 60 + ((ci * 97 + k * 53) % 520)
                cy = 50 + ((ci * 61 + k * 89) % 260)
                if ci % 3 == 0:
                    cv2.circle(img, (cx, cy), 22 + k * 4, (40 + ci * 30, 200 - ci * 20, 90 + ci * 15), -1)
                elif ci % 3 == 1:
                    cv2.rectangle(img, (cx - 25, cy - 18), (cx + 25, cy + 18), (30 * ci, 120 + 20 * ci, 250 - 25 * ci), -1)
                else:
                    pts = np.array([[cx, cy - 26], [cx + 26, cy + 20], [cx - 26, cy + 20]], np.int32)
                    cv2.fillPoly(img, [pts], (250 - 30 * ci, 60 + 25 * ci, 40 + 30 * ci))
            if name == "unknown":
                img = rng.randint(0, 255, img.shape, dtype=np.uint8)  # 纯噪声 = 分布外
            else:
                img = np.clip(img.astype(np.int16) + rng.randint(-12, 12, img.shape), 0, 255).astype(np.uint8)
            fn = f"{name}__{i:05d}.png"
            cv2.imwrite(str(img_dir / fn), img)
            split = "val" if i % 9 == 8 else "train"
            rows.append(f"{fn},{name},{name},{split}")
            counts[name] += 1
    (out / "labels.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return {"classes": names, "per_class": n_class, "counts": counts}


def pattern_image(ci: int, seed: int = 0, size: tuple[int, int] = (640, 360)) -> np.ndarray:
    """按 make_fake_dataset 的规则重现第 ci 类的图案。ci==len(classes)-1 时为纯噪声(unknown)。"""
    rng = np.random.RandomState(seed)
    W, H = size
    img = np.full((H, W, 3), 18 + ci * 12, np.uint8)
    if ci >= 6:
        return rng.randint(0, 255, img.shape, dtype=np.uint8)
    for k in range(4):
        cx = 60 + ((ci * 97 + k * 53) % 520)
        cy = 50 + ((ci * 61 + k * 89) % 260)
        if ci % 3 == 0:
            cv2.circle(img, (cx, cy), 22 + k * 4, (40 + ci * 30, 200 - ci * 20, 90 + ci * 15), -1)
        elif ci % 3 == 1:
            cv2.rectangle(img, (cx - 25, cy - 18), (cx + 25, cy + 18), (30 * ci, 120 + 20 * ci, 250 - 25 * ci), -1)
        else:
            pts = np.array([[cx, cy - 26], [cx + 26, cy + 20], [cx - 26, cy + 20]], np.int32)
            cv2.fillPoly(img, [pts], (250 - 30 * ci, 60 + 25 * ci, 40 + 30 * ci))
    return np.clip(img.astype(np.int16) + rng.randint(-12, 12, img.shape), 0, 255).astype(np.uint8)


def main() -> int:
    ok = True
    print("=" * 78)
    print("UINet 自检（不依赖 mockgame）")
    print("=" * 78)

    # --- 1. 模型前向 --- #
    t0 = time.time()
    cfg = PilotNetConfig(num_labels=5, embed_dim=32, base_channels=16)
    net = PilotNet(cfg)
    x = np.zeros((1920, 1080, 3), np.uint8)
    pre = preprocess_bgr(x, cfg.input_h, cfg.input_w)
    import torch

    logits, emb = net(torch.from_numpy(pre)[None])
    print(f"[1] 前向: params={net.count_params():,} pre={pre.shape} logits={tuple(logits.shape)} emb={tuple(emb.shape)}")
    assert logits.shape == (1, 5), logits.shape
    assert emb.shape == (1, 32), emb.shape
    assert abs(float(torch.norm(emb)) - 1.0) < 1e-4, "embedding 未 L2 归一化"
    print(f"    OK  ({(time.time()-t0)*1000:.1f} ms)")

    # --- 2. 数据集 --- #
    if TMP.exists():
        shutil.rmtree(TMP)
    ds_dir = TMP / "dataset"
    info = make_fake_dataset(ds_dir, n_class=45, num_classes=6, seed=1)
    labels = discover_labels([ds_dir])
    print(f"[2] 数据集: 发现标签 {labels}")
    assert labels == sorted(info["classes"]), f"{labels} != {sorted(info['classes'])}"
    st = build_stats([ds_dir], labels)
    print(f"    train={st.train} val={st.val} 每类={st.per_label}")
    ds = UiDataset([ds_dir], labels, "train")
    img, tgt, idx = ds[0]
    print(f"    样本: tensor={tuple(img.shape)} dtype={img.dtype} target_sum={float(tgt.sum())} idx={idx}")
    assert img.shape == (3, 256, 448)
    assert float(tgt.sum()) >= 1.0

    # --- 3. 训练（cls5 故意留出，用于严格评测开集拒识）--- #
    tcfg = TrainConfig(epochs=6, batch_size=32, lr=2e-3, base_channels=24, embed_dim=64,
                       out_dir=str(TMP / "models"), device="auto", export_onnx=True, num_workers=0)
    t0 = time.time()
    rep = train([ds_dir], tcfg, labels=labels, aug=AugConfig(), ood_holdout=["cls5"])
    print(f"[3] 训练完成 {time.time()-t0:.1f}s val={rep['val']} train={rep['train']}")
    print(f"    训练类别={rep['labels']}")
    print(f"    per_label_acc={rep['per_label_acc']}")
    print(f"    开集评测={rep['open_set']}")
    print(f"    ood={ {k: rep['ood'][k] for k in ('bank_size','temperature','threshold','knn_q99','maha_q99')} }")
    assert rep["val"]["acc"] > 0.9, f"验证准确率过低: {rep['val']}"
    assert rep["val"]["f1_macro"] > 0.85, f"macro F1 过低: {rep['val']}"
    assert rep["open_set"]["auroc"] > 0.8, f"开集 AUROC 过低（拒识能力不足）: {rep['open_set']}"

    # --- 4. OOD 拒识：已知类 / 留出类 / 纯噪声 / 伪造网页 --- #
    ck = dict(model_path=str(TMP / "models" / "uinet.pt"),
              onnx_path=str(TMP / "models" / "uinet.onnx"),
              ood_path=str(TMP / "models" / "uinet_ood.npz"))
    pred = UiNetPredictor(InferConfig(device="cpu", backend="torch", **ck))
    p_cls0 = pred.predict(pattern_image(0))
    p_cls3 = pred.predict(pattern_image(3))
    p_cls5 = pred.predict(pattern_image(5))          # 留出类：模型没学过
    p_noise = pred.predict(np.random.RandomState(9).randint(0, 255, (360, 640, 3), dtype=np.uint8))
    webpage = np.full((360, 640, 3), 250, np.uint8)
    for yy in range(30, 330, 22):
        cv2.rectangle(webpage, (40, yy), (600, yy + 9), (200, 200, 200), -1)
    p_web = pred.predict(webpage)
    print("[4] 拒识能力（ood 分数越大越陌生；game_frame=False 表示识别出'这不是游戏画面'）:")
    for name, p in [("已知 cls0", p_cls0), ("已知 cls3", p_cls3), ("留出 cls5", p_cls5),
                    ("纯噪声", p_noise), ("伪造网页", p_web)]:
        print(f"    {name:<10} top={p.top} ood={p.ood_score:.4f} known={p.known} "
              f"game={getattr(p, 'game_frame', None)} overridden={getattr(p, 'ood_overridden', None)}")
    assert p_cls0.known and p_cls0.top[0] == "cls0", f"已知类 cls0 判定错误: {p_cls0.top} known={p_cls0.known}"
    assert p_cls3.known and p_cls3.top[0] == "cls3", f"已知类 cls3 判定错误: {p_cls3.top}"
    assert not p_cls5.known, f"留出类（全新界面）未被拒识: ood={p_cls5.ood_score} thr={pred._ood.cfg.threshold}"
    assert p_cls5.ood_score > p_cls0.ood_score, "OOD 分数排序错误"
    # 噪声/网页属于训练过的 unknown 类：应被明确归类为"非游戏画面"，而不是拒识
    assert p_noise.top[0] == "unknown" and not p_noise.game_frame, f"噪声未归类为 unknown: {p_noise.top}"
    assert p_web.top[0] == "unknown" and not p_web.game_frame, f"非游戏画面未归类为 unknown: {p_web.top}"

    # --- 5. ONNX 后端一致性（若导出成功）--- #
    if Path(ck["onnx_path"]).exists():
        pred_onnx = UiNetPredictor(InferConfig(device="cpu", backend="onnx", **ck))
        p_onnx = pred_onnx.predict(pattern_image(0))
        print(f"[5] ONNX 后端: backend={pred_onnx._backend} top={p_onnx.top} known={p_onnx.known} "
              f"avg={pred_onnx.avg_ms:.2f}ms")
        assert p_onnx.top[0] == p_cls0.top[0], f"ONNX 与 torch 结果不一致: {p_onnx.top} vs {p_cls0.top}"
        assert abs(p_onnx.top[1] - p_cls0.top[1]) < 0.05, "概率偏差过大"
    else:
        print("[5] ONNX 未导出（缺 onnxscript），跳过一致性检查；torch 后端可用")

    # --- 6. GPU 推理耗时 --- #
    if torch.cuda.is_available():
        pg = UiNetPredictor(InferConfig(device="cuda", backend="torch", **ck))
        full = cv2.resize(pattern_image(0), (1920, 1080))
        for _ in range(10):
            pg.predict(full)
        times = []
        for _ in range(60):
            t = time.perf_counter()
            pg.predict(full)
            times.append((time.perf_counter() - t) * 1000)
        times.sort()
        print(f"[6] CUDA 推理: P50={times[len(times)//2]:.2f}ms P95={times[int(len(times)*0.95)]:.2f}ms "
              f"avg={pg.avg_ms:.2f}ms device={pg._torch_device}")
        assert times[len(times) // 2] < 60, "P50 推理耗时超出预算"

    # --- 7. 增量扩库（自我迭代的最小闭环）--- #
    added = pred.extend_known(
        embeddings=np.stack([p_cls5.embedding]) if p_cls5.embedding is not None else np.zeros((0, 64), np.float32),
        labels=["cls0"],
        features=getattr(p_cls5, "feature", None)[None] if getattr(p_cls5, "feature", None) is not None else None,
    )
    print(f"[7] OOD 库增量: added={added} bank={len(pred._ood.bank) if pred._ood else 0}")

    print("=" * 78)
    print("UINet 自检全部通过")
    print("=" * 78)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
