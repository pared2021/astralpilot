# objective_026_production_approval_enforcement — 生产批准清单加载门禁

【本轮任务】
假设：final8 独立复审发现的 F8-M1 只需把批准清单校验接入真实生产加载入口，并在加载出口复核，即可关闭 missing/错配清单与加载期间替换的 fail-open；最小功能是修复 `_load_production_predictor()` 并补真实负对照；材料为 final11 冻结实现、final8 复审报告、正式批准清单/split/生产模型与现有审计器测试。成功判据是 9 项新回归、原 4 项生产链测试、完整审计器测试文件、两文件 Ruff 和独立复审均通过；失败判据是任一坏清单或加载期间替换仍被接受、正对照无法加载或出现新 High/Medium；独立验证由未参与实现的 Agent 在 final2 快照上复跑。

【步骤1：编码实现】
- 技术选型：复用现有批准清单、固定信任哈希和 `UiNetPredictor` 精确字节加载，不新增架构或依赖。
- 最小基线：正式批准清单已绑定 split 与 checkpoint/ONNX/OOD；旧实现只有辅助函数校验，真实加载入口未调用。
- 修复位置：`scripts/audit_objective_completion.py:1110-1111` 增加入口校验，`:1171-1172` 增加出口复验；`_valid_real_model_evaluation_report()` 通过该加载入口间接覆盖。
- 完整修改后的函数如下；其余 import、辅助函数和入口均保留在冻结文件中。

```python
def _load_production_predictor(root: Path, backend: str) -> tuple[Any, dict[str, Any]] | None:
    if backend not in {"onnx", "torch"}:
        return None
    if not _production_approval_manifest_matches(root):
        return None
    names = ("uinet.pt", "uinet_ood.npz") if backend == "torch" else (
        "uinet.pt", "uinet.onnx", "uinet_ood.npz"
    )
    paths = {name: _safe_production_artifact(root, name) for name in names}
    if any(path is None for path in paths.values()):
        return None
    try:
        from astralpilot.perception.uinet.infer import InferConfig, UiNetPredictor

        snapshots: dict[str, tuple[bytes, str]] = {}
        for name in names:
            snapshot = _snapshot_production_artifact(root, name, paths[name])
            if snapshot is None:
                return None
            snapshots[name] = snapshot
        artifact_name = "uinet.onnx" if backend == "onnx" else "uinet.pt"
        cfg = InferConfig(
            model_path=str(paths["uinet.pt"]),
            onnx_path=str(paths.get("uinet.onnx") or root / "assets/models/uinet.onnx"),
            ood_path=str(paths["uinet_ood.npz"]),
            model_bytes=snapshots["uinet.pt"][0],
            onnx_bytes=snapshots["uinet.onnx"][0] if backend == "onnx" else None,
            ood_bytes=snapshots["uinet_ood.npz"][0],
            artifact_name=paths[artifact_name].name,
            device="cpu",
            backend=backend,
            prefer_onnx=False,
        )
        predictor = UiNetPredictor(cfg)
        info = predictor.info()
        if (
            info.get("ready") is not True
            or info.get("ood") is not True
            or info.get("checkpoint_aligned") is not True
            or not _positive_int(info.get("embedding_dim"))
            or info.get("backend") != backend
            or (
                root.resolve() == ROOT.resolve()
                and info.get("embedding_head_sha256") != TRUSTED_EMBEDDING_HEAD_SHA256
            )
        ):
            return None
        if (
            info.get("artifact_sha256") != snapshots[artifact_name][1]
            or info.get("ood_sha256") != snapshots["uinet_ood.npz"][1]
            or info.get("labels_artifact_sha256") != snapshots["uinet.pt"][1]
        ):
            return None
        for name in names:
            current = _safe_production_artifact(root, name)
            if current is None:
                return None
            current_snapshot = _snapshot_production_artifact(root, name, current)
            if current_snapshot is None or current_snapshot[1] != snapshots[name][1]:
                return None
        identity_info = dict(info)
        identity_info["artifact"] = str(paths[artifact_name])
        identity_info["ood_artifact"] = str(paths["uinet_ood.npz"])
        identity_info["labels_artifact"] = str(paths["uinet.pt"])
        if not _production_approval_manifest_matches(root):
            return None
        return predictor, identity_info
    except Exception:
        return None
```

- 自动化测试：新增 `test_production_load_rejects_missing_or_mismatched_approval`（6 例）、`test_real_model_evaluation_rejects_bad_approval_before_production_load`（1 例）、`test_production_load_rejects_approval_replaced_during_load`（2 例）。完整测试代码在 `tests/test_objective_completion_audit.py:1312-1372` 与 final2 快照中。
- 依赖及安装命令：不新增依赖；`pip install -e .`。
- 复现命令：
```bash
pip install -e .
python -m pytest -p no:cacheprovider --basetemp "C:/Users/Administrator/AppData/Local/Temp/astralpilot_objective_026_focused" -o addopts="--tb=short" tests/test_objective_completion_audit.py -k "production_load_rejects_missing_or_mismatched_approval or real_model_evaluation_rejects_bad_approval_before_production_load or production_load_rejects_approval_replaced_during_load"
python -m pytest -p no:cacheprovider --basetemp "C:/Users/Administrator/AppData/Local/Temp/astralpilot_objective_026_full" -o addopts="--tb=short" tests/test_objective_completion_audit.py
python -m ruff check --no-cache scripts/audit_objective_completion.py tests/test_objective_completion_audit.py
```
- 预期：正式清单下 Torch/ONNX/OOD 正对照加载成功；missing、ONNX 哈希错配、split 哈希错配及加载期间替换均返回 `None`。
- 外部成功判据：上述测试、Ruff 与独立复审无未解决 High/Medium；外部失败判据：坏清单被接受、正对照恒拒绝、真实报告路径绕过门禁或出现新竞态。

【步骤2：运行验证】
- 修复前实测：独立负对照 `fail_closed=false`，6/6 坏清单仍 `ready=true`，退出码 1；新增回归 `7 failed, 88 deselected`，退出码 1。原始日志分别为 `pre_fix_negative_control.log`（SHA-256 `69aaff8cbe7f318826d22b6ae7c99ec4c4326c541962beb40532088f74b03cb8`）与 `pre_fix_regression_tests.log`（SHA-256 `f741beff5cff3529f9ebaa06a268c7afc9a60bb4a2552a8a56c2f8d5292f6253`）。
- 中间修正实测：入口门禁后 6 项通过、1 项失败；根因是测试最初整体替换加载函数，绕过门禁。改为监视真实 `_snapshot_production_artifact` 调用后 `7 passed`。失败与复跑日志均保留。
- final2 实测：9 项新回归 `9 passed, 88 deselected in 4.08s`；原 4 项生产链 `4 passed in 5.17s`；完整审计器文件 `94 passed, 3 skipped in 50.38s`；两文件 Ruff `All checks passed!`。
- 完整文件曾出现一次 `KeyError: gate_passed`：根因是 pytest `--basetemp` 位于项目轮次目录，fixture `manifest.json` 被 `_discover_real_manifests()` 误扫描。临时目录已移到系统 Temp，失败日志 `full_auditor_test_file_final.log`（SHA-256 `e42c68b3fd64cef24b460bb322751d7e49f1d6f631d4f0f0f028d66f24588c7d`）保留；复跑 `full_auditor_test_file_final2.log`（SHA-256 `a6b5cc5f6778c1b11cbb76767b2faa13595c6551cae061de7f4b50f65ea878fe`）通过。
- 输入/输出哈希：final2 snapshot manifest SHA-256 `369751bb099508a45626983934e6cce961abbf17d75f6a4b93b9c6799d843e46`；审计器 `c1c963d588f7a6af2a3ee55cff72ce1987c36a81669803ac8105ca0a38afa70b`；测试 `b78b7dfeffe8da3ffb6db90c3ed29d4c1afde74d8bb48a075c1d73b669934267`；批准清单 `cd5b1f868288fb8bbff76f811c161c0e20ab8e17b0419226adb0bae37ceb6f07`；split `1149d38072cdd3185a5c4d45fb1d74223799b64abe64aa08928a0bbfabe79582`。
- 独立验证：final9 Agent 在 final2 快照前后复核 5/5 哈希；独立复跑 9 项、原 4 项、完整 94/3 文件测试和两文件 Ruff；6 例坏清单与 2 例加载竞态全部拒绝，正对照真实 Torch/ONNX/OOD 加载成功。报告 `independent_review_final9.md` SHA-256 `ef88410af80693e2b7564c7f0146feb68d0aee9d6fcb02927bf9874129b6b5df`，JSON `6698ecf2a39db4545169210a13cebded1fa44515473c2fa76e1eaed78b505efd`，命令日志 `bb0452a4ab8ddbaf5eb7d3a670c34ce32a3f4896f584696ddf987da453c02fa7`。
- 资源/安全：CPU 加载，完整审计器文件约 50–56 秒；未连接游戏、未创建输入控制器、未发送键鼠输入、未修改生产模型或正式批准清单。

【步骤3：结果自评】
- 功能跑通：真实加载入口和报告验收路径均受批准清单门禁控制，正对照与负对照均符合预期。
- 稳定性：入口校验、精确字节快照、工件复验和出口清单复验共同关闭已测加载窗口竞态。
- 可复用性：后续真实模型评测和候选验收复用同一门禁，无需重复实现。
- 错误闭环：final8 Medium 已定位到未调用辅助 gate；新增回归先在旧代码失败，修复后通过；测试自证问题与 pytest 临时目录污染均已纠正并保留证据。
- 评分：8.5/10。功能、稳定性和错误闭环较强；全仓回归尚未在本轮正式完成审计中重跑，外部签名/干净 Runner 仍未验证。
- 证据支持：F8-M1 关闭，允许进入 map split-bound dry-run。证据不支持：map 候选训练有效、真实模型泛化、真实任务闭环或总目标完成。

【步骤4：修正迭代】
- 首次未通过：final8 独立复审发现 missing/ONNX 错配/split 错配清单下真实 Torch/ONNX 仍被接受，6 例 fail-open。
- 根因：`_production_approval_manifest_matches()` 只被辅助函数和测试调用，`_load_production_predictor()` 未调用。
- 修改：入口调用批准清单校验，失败立即返回 `None`；出口再次校验，拒绝加载期间清单替换。
- 测试修正：初始报告路径测试整体 monkeypatch 加载函数，导致门禁被绕过；改为监视真实工件快照调用，确保验证实际入口。
- 环境修正：pytest 临时目录从项目轮次目录移到系统 Temp，避免 fixture manifest 污染真实语料发现。
- 二次验证：9 项新回归、原 4 项、完整 94/3、Ruff 和 final9 独立复审全部通过；High/Medium/Low 均为 0。

【本轮最终结果】
- 本轮功能：通过；F8-M1 已关闭，final2 为当前冻结工程快照。
- 总目标：仍未完成；真实独立语料 5/8、真实 NN 评测、真实任务闭环和全仓最终审计仍需继续。
- 保留/回退：保留 pre-change、pre-race 快照、全部失败日志和独立复审；无回退。
- 下一轮最小目标：实现 map split-bound dry-run，枚举实际训练记录并拒绝 holdout 路径/SHA/pHash 泄漏，输出 `train_plan.json`，在候选训练前通过独立负对照。
- 用户已明确表示游戏保持运行并授权在明确任务/窗口/时限/停止条件下使用计算机控制获取所需真实材料；该授权用于后续有界真实采集，不改变当前离线 dry-run 的最小范围。
