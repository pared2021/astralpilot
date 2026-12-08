"""生成并校验 AstralPilot 的可恢复交接产物。"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402
from scripts.audit_objective_completion import inspect_git_state, load_github_sync_state  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_OBJECTIVE = ROOT / "data/reports/handoff/original_objective_v2.txt"
DEFAULT_AUDIT = ROOT / "data/reports/objective_completion_audit/report.json"
DEFAULT_HANDOFF = ROOT / "handoff.json"
DEFAULT_SUMMARY = ROOT / "HANDOFF.md"
DEFAULT_VALIDATION = ROOT / "data/reports/handoff/validation.json"
REQUIRED_FIELDS = (
    "schema_version",
    "mode",
    "generated_at",
    "root",
    "objective",
    "objective_file",
    "code_version",
    "environment",
    "current_state_ledger",
    "completed_items",
    "unfinished_items",
    "final_audit",
    "research",
    "models",
    "datasets",
    "real_imports",
    "gui_validation",
    "safety_boundary",
    "next_minimal_action",
    "do_not_repeat",
    "process_state",
    "recovery",
    "github_sync",
    "evidence_files",
)
REQUIRED_EVIDENCE_ROLES = {
    "objective_round_ledger_auditor": "scripts/audit_objective_rounds.py",
    "objective_round_ledger": "data/reports/objective_rounds.jsonl",
    "objective_round_audit": "data/reports/objective_round_audit.json",
    "objective_round_ledger_tests": "tests/test_audit_objective_rounds.py",
    "historical_iteration_manifest": "data/reports/historical_iteration_manifest.json",
    "real_nn_pilot_evaluator": "scripts/evaluate_real_samples.py",
    "real_nn_identity_runtime": "astralpilot/perception/uinet/infer.py",
    "real_nn_metric_tests": "tests/test_evaluate_real_samples.py",
    "real_nn_identity_tests": "tests/test_cli_knn.py",
    "real_nn_gate_tests": "tests/test_evaluate_user_screenshot_imports.py",
    "real_nn_pilot_report": "data/reports/objective_nn_real_pilot/evaluation_trusted_final.json",
    "real_nn_pilot_log": "data/reports/objective_nn_real_pilot/evaluation_trusted_final.log",
    "independent_nn_metrics_review": "data/reports/handoff/independent_validation_nn_metrics.md",
    "github_sync_state": "github_sync.json",
}
PACKAGE_NAMES = (
    "numpy",
    "opencv-python",
    "opencv-python-headless",
    "mss",
    "Pillow",
    "PyYAML",
    "psutil",
    "pywin32",
    "pydirectinput",
    "pynput",
    "torch",
    "torchvision",
    "onnx",
    "onnxruntime",
    "PySide6",
    "PySide6-Fluent-Widgets",
    "pytest",
    "ruff",
)
BLOCKER_GUIDANCE = {
    "peer_evolution_pitfalls": (
        "project_material",
        "基于已采集 raw 证据完成 3–5 个仓库的 findings、confirmed 坑—修复链和本地复用验证；"
        "OneDragon 窗口内 0 commit，必须改用 release 证据或明确排除，不得伪造。",
    ),
    "runnable_round_delivery": (
        "objective_round_evidence",
        "在目标内轮次账本补齐可运行代码、依赖、入口、测试和对应日志；不得用目标注册前的历史 iteration 替代。",
    ),
    "measured_error_closure": (
        "objective_round_evidence",
        "在目标内轮次账本补齐实测、评分、根因、修复和重跑证据；无法恢复的证据保持未证明。",
    ),
    "six_section_reports": (
        "objective_round_evidence",
        "目标内每轮报告必须包含固定六节；历史缺失不得篡改为已证明。",
    ),
    "path_elimination": (
        "objective_round_evidence",
        "目标内连续两轮同根因失败或连续无提升时，必须记录淘汰路径和替代方案。",
    ),
    "real_independent_corpus": (
        "external_real_material",
        "由用户操作或明确证明来源的真实截图，按独立批次提供；每个目标至少两个 pHash 独立组。",
    ),
    "human_confirmed_imports": (
        "user_confirmation",
        "用户明确确认真实候选或截图批次后，通过现有 intake 导入并重验 receipt、JSONL、hash 和数据集绑定。",
    ),
    "real_model_evaluation": (
        "blocked_by_real_data",
        "先通过真实独立语料和用户确认导入，再冻结真实测试集并运行逐类指标、校准和 OOD 评测。",
    ),
    "real_task_closure": (
        "authorization",
        "保持 learning-first；若要验证真实任务闭环，必须另行明确授权任务、窗口、时间、输入范围和停止条件。",
    ),
    "full_regression": ("engineering", "修复失败测试后重新运行完整 pytest，并保存原始日志与退出码。"),
    "github_sync": (
        "authorization",
        "先读取 github_sync.json；not_configured 需用户确认账号/组织、仓库名、private/public、描述、许可证、main 分支和非代码上传范围；pending/failed 先处理同步，未确认前不得创建仓库或首次推送。",
    ),
}
NEXT_ACTION = {
    "id": "confirm_github_repository_configuration",
    "title": "确认 GitHub 仓库配置并记录授权",
    "why": "gh 已登录，但项目不是 Git 仓库，仓库创建与首次推送尚未获得用户明确授权；按第十二节，恢复后必须先完成确认，不能直接创建仓库或开始新业务功能。",
    "inputs": [
        "github_sync.json（当前 not_configured）。",
        "gh auth status 的只读结果。",
        "用户对账号/组织、仓库名、可见性、描述、许可证、默认分支和非代码上传范围的明确确认。",
    ],
    "steps": [
        "运行 gh auth status 确认当前登录账号。",
        "向用户展示并确认账号/组织、仓库名、private/public（默认 private）、描述、许可证、默认分支（默认 main）以及是否允许上传截图、报告、模型和数据。",
        "把确认时间、确认证据和全部字段写入 github_sync.json；未确认前保持 not_configured。",
        "确认后才可按第十二节创建仓库、初始化 Git、审查文件、提交并推送一次。",
    ],
    "command": "gh auth status",
    "expected_output": "显示已登录的 GitHub 账号与认证状态；不会创建仓库、初始化 Git、提交或推送。随后等待用户明确确认仓库配置。",
    "pass_criteria": [
        "gh auth status 退出码为 0，账号与授权记录一致",
        "用户明确确认全部仓库配置和非代码上传范围",
        "github_sync.json 记录 confirmed_at、confirmation_evidence 和完整授权字段",
        "未确认前不得执行 gh repo create、git init、首次 commit 或 push",
    ],
    "failure_action": "若未登录或用户未确认，停止在 not_configured；保留本地工作，不创建仓库、不推送、不猜测配置。",
}
MAP_LABEL_POLICY_ACTION = {
    "id": "confirm_map_label_policy",
    "title": "确认 loading、login、story_complete 标签政策",
    "why": "objective_031 已完成真实审计：loading 82 帧/26 独立组，login 77 帧/2 独立组，story_complete 85 帧/21 独立组；政策仍为 pending_user_confirmation。下一步是用户确认 add_class/map_to/exclude，而不是重跑审计或直接训练。",
    "inputs": [
        "data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json",
        "data/reports/objective_rounds/objective_031_map_label_policy/round_summary_map_label_policy.md",
        "assets/models/uinet.pt 的 21 类 labels 与 final2 冻结 split。",
    ],
    "steps": [
        "阅读已冻结的标签审计报告，不重复运行 objective_031。",
        "由用户确认每个缺口标签采用 add_class、map_to 或 exclude，并记录确认证据。",
        "确认后再实现模型标签扩展或显式映射，并重跑训练输入预检与独立评测。",
    ],
    "command": (
        "python -c \"import json; from pathlib import Path; "
        "p=Path('data/reports/objective_rounds/objective_031_map_label_policy/label_policy_audit_final.json'); "
        "d=json.loads(p.read_text(encoding='utf-8')); "
        "print(json.dumps({'policy_status': d['policy_status'], "
        "'user_confirmation_required': d['user_confirmation_required'], 'labels': d['labels']}, "
        "ensure_ascii=False, indent=2))\""
    ),
    "expected_output": "打印已冻结报告中的 policy_status、user_confirmation_required 和三个标签的候选政策；不修改报告、不训练、不部署。",
    "pass_criteria": [
        "输出与 label_policy_audit_final.json 一致",
        "用户对三个标签逐一确认政策并留下证据",
        "未确认前不得训练、部署或静默丢帧",
    ],
    "failure_action": "若报告缺失或与冻结哈希不一致，停止并恢复 objective_031 证据；不得用模糊映射替代用户确认。",
}
GITHUB_RECOVERY_ACTION = {
    "id": "resolve_github_sync",
    "title": "诊断并处理 GitHub 同步状态",
    "why": "github_sync.json 当前为 pending 或 failed；按恢复规则必须先处理同步，再开始新功能。",
    "inputs": [
        "github_sync.json 的 failure_reason、pending_files、failure_history 与 last_push。",
        "git status --short、git remote -v 和当前分支。",
    ],
    "steps": [
        "运行 git status --short 与 git remote -v，确认本地提交、分支和远程地址。",
        "根据 failure_reason 诊断认证、网络、权限或大文件问题。",
        "只重试一次；若同一原因连续两轮失败，保持 auto_sync_paused 并请求用户处理。",
        "同步成功后记录 commit SHA、分支、推送结果和时间，再将状态改为 synced。",
    ],
    "command": "git status --short",
    "expected_output": "显示本地未提交或未同步文件；结合 github_sync.json 的失败原因定位，不自动强制推送或重写历史。",
    "pass_criteria": [
        "远程仓库、分支和 commit SHA 与授权配置一致",
        "pending_files 清空，last_push 成功，状态改为 synced",
        "未授权文件、敏感文件和未经批准的大文件均未提交",
    ],
    "failure_action": "保留本地提交和失败证据；不得强制推送、删除远程分支或无限重试。",
}


def select_next_action(github_sync: dict[str, Any]) -> dict[str, Any]:
    status = github_sync.get("status")
    if status == "not_configured":
        return NEXT_ACTION
    if status in {"pending", "failed"}:
        return GITHUB_RECOVERY_ACTION
    return MAP_LABEL_POLICY_ACTION
DO_NOT_REPEAT = (
    "不要重做第 22 轮自我迭代或重新启动已停止的候选训练。",
    "不要重复 objective_025 的 map 盲帧基线、pHash 划分或探针信任链加固；直接复用冻结 split 与最终探针。",
    "不要重复 objective_027 的 split-bound dry-run 或独立复审；复用 final2 门禁与拒绝证据，旧 train_plan.json 是修复前无效计划，不得用于训练。",
    "不要重复 objective_028 的 duplicate-safe 物化、final2 dry-run 或独立复审；复用 final2 三根与最终报告，旧 objective_028_map_dataset 是修复前证据，不得用于训练。",
    "不要重复 objective_030 的冻结 split 消费预检；复用 preflight_real_fix.json 的 244 行缺口清单，不得静默丢弃 loading/login/story_complete。",
    "不要重复 objective_031 的 loading/login/story_complete 标签审计；复用 label_policy_audit_final.json 与独立复审，下一步仅由用户确认标签政策。",
    "不要在 github_sync.json 为 not_configured 时创建仓库、初始化 Git、首次提交或推送；先完成用户确认。",
    "不要修改原始 data/dataset 或 data/jsonl_finetune_prod 来消除冲突；只能生成新的 duplicate-safe 派生数据集。",
    "不要重建截图 intake、真实评测、数据集构建、preflight 或受控训练入口；先修正审计暴露的具体问题。",
    "不要再次进行已穷尽的实时目标画面等待；历史 214 个文件/158 个唯一真实帧的负结果已经保存。",
    "不要重做已完成的同类项目版本演进：3 个活跃仓库、1 个零 commit 排除、3 条 confirmed 坑链和 3 个本地验证已有绑定证据。",
    "不要重建真实截图批次结构化预检、导入/JSONL/审计绑定或 example_only 模板；先提供真实批次并按现有入口执行。",
    "不要重复导入已覆盖的 map/world/main_menu/mail 批次（含 mail_20261129_a/b）；它们已计入 4/8 覆盖，不能靠重复计数达标。",
    "不要重建目标内轮次 JSONL 账本、六节报告校验或路径淘汰触发器；先按现有账本追加新轮次证据。",
    "不得把目标注册前的 56 个历史 iteration 当作本轮契约证据，也不得删除它们。",
    "不得拆分近重复组、降低 pHash 阈值或用 fixture/mock 填充真实独立覆盖。",
    "不得把单帧融合、mock E2E、可见 GUI 截图或绿色 pytest 当作真实任务闭环。",
    "不要在 learning-first 下发送真实键鼠输入或使用 assistant computer-use 代替用户操作。",
    "不要覆盖失败证据、历史报告或用户未提交工作。",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _write_json(path: Path, data: Any) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _relative(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _evidence(root: Path, path: Path, role: str) -> dict[str, Any]:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径越界：{resolved}")
    if not resolved.is_file():
        raise FileNotFoundError(f"证据文件不存在：{resolved}")
    return {
        "path": _relative(root, resolved),
        "sha256": _sha256(resolved),
        "bytes": resolved.stat().st_size,
        "role": role,
    }


def source_tree_hash(root: Path) -> dict[str, Any]:
    paths: list[Path] = []
    for directory in ("astralpilot", "mockgame", "scripts", "tests"):
        base = root / directory
        if base.is_dir():
            paths.extend(path for path in base.rglob("*.py") if "__pycache__" not in path.parts)
    for relative in ("pyproject.toml", "start_astralpilot.bat"):
        path = root / relative
        if path.is_file():
            paths.append(path)
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: _relative(root, item)):
        digest.update(_relative(root, path).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return {
        "kind": "non_git_source_tree_sha256",
        "algorithm": "sha256(sorted relative path + NUL + file bytes + NUL)",
        "files": len(paths),
        "sha256": digest.hexdigest(),
    }


def _incomplete_writes(root: Path) -> list[str]:
    paths: list[Path] = []
    for relative in (
        "astralpilot",
        "mockgame",
        "scripts",
        "tests",
        "data/reports/objective_completion_audit",
        "data/reports/handoff",
    ):
        base = root / relative
        if base.is_dir():
            paths.extend(base.rglob("*.tmp"))
    return sorted(_relative(root, path) for path in paths)


@lru_cache(maxsize=1)
def _torch_environment() -> dict[str, Any]:
    try:
        import torch
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "available": True,
        "version": torch.__version__,
        "cuda_available": bool(torch.cuda.is_available()),
        "cuda_version": torch.version.cuda,
        "device_count": int(torch.cuda.device_count()),
        "devices": [torch.cuda.get_device_name(index) for index in range(torch.cuda.device_count())],
    }


def collect_environment() -> dict[str, Any]:
    packages: dict[str, str | None] = {}
    for name in PACKAGE_NAMES:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    memory: dict[str, Any] = {}
    try:
        import psutil

        info = psutil.virtual_memory()
        memory = {"total_bytes": int(info.total), "available_bytes": int(info.available)}
    except Exception as exc:
        memory = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": sys.version,
        "executable": sys.executable,
        "packages": packages,
        "memory": memory,
        "torch": _torch_environment(),
        "gui_capture_input_modules_available": {
            name: importlib.util.find_spec(name) is not None
            for name in ("PySide6", "qfluentwidgets", "cv2", "mss", "pydirectinput", "pynput")
        },
    }


def _load_audit(root: Path, audit_path: Path, run_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    report = _read_json(audit_path)
    run = _read_json(run_path)
    if not isinstance(report, dict) or not isinstance(run, dict):
        raise ValueError("最终审计报告或 run.json 不是对象")
    if run.get("report_sha256") != _sha256(audit_path):
        raise ValueError("run.json 与最终审计报告哈希不匹配")
    expected_exit = 0 if report.get("status") == "complete" else 1
    if run.get("exit_code") != expected_exit:
        raise ValueError(f"最终审计退出码不一致：expected={expected_exit}, actual={run.get('exit_code')}")
    checks = report.get("checklist")
    if not isinstance(checks, list) or not checks:
        raise ValueError("最终审计缺少 checklist")
    regression = next((item for item in checks if isinstance(item, dict) and item.get("id") == "full_regression"), None)
    if not isinstance(regression, dict) or regression.get("status") != "passed":
        raise ValueError("最终审计未包含已通过的全量回归")
    return report, run


def _load_optional(root: Path, relative: str) -> dict[str, Any] | None:
    path = root / relative
    if not path.is_file():
        return None
    try:
        data = _read_json(path)
    except Exception as exc:
        return {"path": relative, "error": f"{type(exc).__name__}: {exc}"}
    return data if isinstance(data, dict) else {"path": relative, "error": "JSON 顶层不是对象"}


def _unfinished(report: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for check in report["checklist"]:
        if check.get("status") == "passed":
            continue
        category, needed = BLOCKER_GUIDANCE.get(
            str(check.get("id")),
            ("unverified", "补充可复现证据后重新审计。"),
        )
        items.append({
            "id": check.get("id"),
            "requirement": check.get("requirement"),
            "status": check.get("status"),
            "category": category,
            "details": check.get("details", {}),
            "needed": needed,
            "evidence": check.get("evidence", []),
        })
    return items


def _render_summary(handoff: dict[str, Any]) -> str:
    audit = handoff["final_audit"]
    lines = [
        "# AstralPilot 受控交接摘要",
        "",
        f"- 生成时间（UTC）：{handoff['generated_at']}",
        f"- 项目：`{handoff['root']}`",
        f"- 最终审计：**{audit['status']}**；退出码 `{audit['exit_code']}`",
        f"- 审计摘要：`{json.dumps(audit['summary'], ensure_ascii=False, sort_keys=True)}`",
        f"- 源码树 SHA-256：`{handoff['code_version']['sha256']}`",
        f"- 完整原始目标：`handoff.json.objective` 与 `{handoff['objective_file']}`",
        "",
        "## 现状账本",
        "",
        "| 能力/要求 | 状态 | 证据范围或阻塞 |",
        "|---|---|---|",
    ]
    for item in handoff["current_state_ledger"]:
        detail = item.get("scope") or item.get("needed") or ""
        lines.append(f"| {item['requirement']} | {item['status']} | {str(detail).replace('|', '/')} |")
    lines.extend([
        "",
        "## 模型、数据与 GUI",
        "",
        f"- 生产模型文件存在：`{handoff['models']['production_model_exists']}`",
        f"- 模型指标范围：`{handoff['models']['metrics_scope']}`",
        f"- 真实独立组：`{handoff['datasets']['real_independent_groups']}`；真实唯一帧：`{handoff['datasets']['real_unique_frames']}`",
        f"- 用户确认真实导入：`{handoff['real_imports'].get('real_receipts', 0)}`",
        f"- GUI 可见验证模式：`{handoff['gui_validation'].get('visible_report_mode', 'unknown')}`；真实任务闭环：`{handoff['gui_validation'].get('real_task_loop_verified', False)}`",
        "",
    ])
    real_evaluation = handoff.get("models", {}).get("real_model_evaluation", {})
    pilots = real_evaluation.get("details", {}).get("real_nn_pilot_evaluations", [])
    if pilots:
        pilot = next(
            (item for item in pilots if item.get("path", "").endswith("evaluation_trusted_final.json")),
            next((item for item in pilots if item.get("metrics_available") is True), pilots[0]),
        )
        lines.extend([
            f"- 真实 NN pilot：`{pilot.get('samples')}` 帧，支持类别 `{pilot.get('supported_samples')}`，"
            f"top-1 `{pilot.get('supported_top1_accuracy')}`，开集拒识 `{pilot.get('open_set_rejection_rate')}`；"
            "未通过独立阈值评测，不代表泛化。",
            "",
        ])
    lines.extend([
        "## GitHub 同步",
        "",
        f"- 状态：**{handoff['github_sync']['status']}**",
        f"- 仓库：`{handoff['github_sync']['repository_url']}`",
        f"- 分支：`{handoff['github_sync']['branch']}`；remote：`{handoff['github_sync']['remote']}`",
        f"- 最后成功 commit：`{handoff['github_sync']['last_successful_commit_sha']}`",
        f"- 待同步文件数：`{len(handoff['github_sync']['pending_files'])}`",
        f"- 失败原因：`{handoff['github_sync']['failure_reason']}`",
        f"- 恢复需先处理同步：`{handoff['github_sync']['recovery_requires_sync']}`",
        "",
        "## 安全边界",
        "",
        f"- 模式：**{handoff['safety_boundary']['mode']}**",
        f"- 真实键鼠输入授权：**{handoff['safety_boundary']['real_input_authorized']}**",
        "- 用户亲自操作游戏；系统仅只读观察、识别、标注、评测和学习管线验证。",
        "- 禁止绕过反作弊、读取/修改受保护内存、窃取凭据、隐藏操作或未经授权上传账号截图。",
        "",
        "## 下一个最小动作",
        "",
        f"### {handoff['next_minimal_action']['title']}",
        "",
        handoff["next_minimal_action"]["why"],
        "",
        "输入：",
    ])
    lines.extend(f"- `{value}`" for value in handoff["next_minimal_action"]["inputs"])
    lines.extend(["", "步骤："])
    lines.extend(f"{index}. {value}" for index, value in enumerate(handoff["next_minimal_action"]["steps"], 1))
    lines.extend([
        "",
        "```bash",
        handoff["next_minimal_action"]["command"],
        "```",
        "",
        f"预期输出：{handoff['next_minimal_action']['expected_output']}",
        "",
        "通过判据：",
    ])
    lines.extend(f"- {value}" for value in handoff["next_minimal_action"]["pass_criteria"])
    lines.extend([
        "",
        "## 不应重复的工作",
        "",
    ])
    lines.extend(f"- {value}" for value in handoff["do_not_repeat"])
    lines.extend([
        "",
        "## 恢复方式",
        "",
        "1. 使用 `/goal resume` 或等效机制恢复目标。",
        "2. 首先读取 `github_sync.json` 与 `handoff.json`；若同步状态为 pending/failed/not_configured，先处理同步授权或失败。",
        "3. 第一个业务动作是 `next_minimal_action.id`，不要重新审计已完成模块。",
        "4. 先运行交接校验：",
        "",
        "```bash",
        handoff["recovery"]["verify_command"],
        "```",
        "",
        f"5. 校验通过后再执行下一个最小动作；最终审计当前为 `{audit['status']}`，不得宣称总目标完成。",
        "",
        "## 进程与文件状态",
        "",
        f"- Git：`{handoff['process_state']['git']}`",
        f"- 本会话后台进程：`{handoff['process_state']['background_tasks_started']}`",
        f"- 未完成写入：`{handoff['process_state']['incomplete_writes']}`",
        f"- 用户工作覆盖：`{handoff['process_state']['user_work_overwritten']}`",
        "",
    ])
    return "\n".join(lines)


def build_handoff(
    root: str | Path = ROOT,
    *,
    audit_path: str | Path = DEFAULT_AUDIT,
    objective_path: str | Path = DEFAULT_OBJECTIVE,
    out_path: str | Path = DEFAULT_HANDOFF,
    summary_path: str | Path = DEFAULT_SUMMARY,
) -> dict[str, Any]:
    root = Path(root).resolve()
    audit_file = Path(audit_path).resolve()
    objective_file = Path(objective_path).resolve()
    output = Path(out_path).resolve()
    summary = Path(summary_path).resolve()
    run_file = audit_file.parent / ("run.json" if audit_file.name == "report.json" else f"run.{audit_file.name}")
    objective = objective_file.read_text(encoding="utf-8")
    report, run = _load_audit(root, audit_file, run_file)
    checks = report["checklist"]
    by_id = {str(item["id"]): item for item in checks}
    required_ids = (
        "github_research",
        "peer_evolution_pitfalls",
        "runnable_round_delivery",
        "measured_error_closure",
        "six_section_reports",
        "path_elimination",
        "four_task_implementation",
        "four_task_mock_e2e",
        "visual_neural_network",
        "interactive_gui",
        "core_loop_mock",
        "real_independent_corpus",
        "human_confirmed_imports",
        "real_model_evaluation",
        "real_task_closure",
        "learning_first_safety",
        "full_regression",
        "github_sync",
    )
    if set(by_id) != set(required_ids):
        raise ValueError(f"最终审计检查集合不完整：missing={sorted(set(required_ids) - set(by_id))}")
    for token in ("每日任务", "主线推进", "宝箱开启", "锄大地", "神经网络", "GUI", "截图", "键鼠模拟", "learning-first", "GitHub"):
        if token not in objective:
            raise ValueError(f"原始目标缺少必需范围：{token}")

    ledger: list[dict[str, Any]] = []
    for check in checks:
        details = check.get("details") if isinstance(check.get("details"), dict) else {}
        scope = details.get("metrics_scope") or details.get("verified_mode") or details.get("reason")
        if check.get("status") != "passed" and check.get("id") in BLOCKER_GUIDANCE:
            scope = BLOCKER_GUIDANCE[check["id"]][1]
        ledger.append({
            "id": check["id"],
            "requirement": check.get("requirement"),
            "status": check.get("status"),
            "state": "existing" if check.get("status") == "passed" else "missing_or_blocked",
            "scope": scope,
            "evidence": check.get("evidence", []),
            "details": details,
        })

    corpus = by_id["real_independent_corpus"].get("details", {})
    imports = by_id["human_confirmed_imports"].get("details", {})
    model_check = by_id["visual_neural_network"]
    gui_check = by_id["interactive_gui"]
    dataset_build = _load_optional(root, "data/reports/user_screenshot_dataset_build.json")
    evaluation = _load_optional(root, "data/reports/user_screenshot_evaluation.json")
    controlled_training = _load_optional(root, "data/reports/user_screenshot_controlled_training.json")
    train_report = _load_optional(root, "assets/models/train_report.json")
    research_audit = _load_optional(root, "data/reports/iteration203_peer_evolution/research_audit.json")
    model_path = root / "assets/models/uinet.pt"
    github_sync = load_github_sync_state(root)
    github_check = by_id["github_sync"]
    expected_github_status = {
        "not_configured": "blocked_by_authorization",
        "pending": "failed",
        "failed": "failed",
        "synced": "passed",
    }.get(github_sync.get("status"))
    if github_check.get("status") != expected_github_status or github_check.get("details", {}).get("status") != github_sync.get("status"):
        raise ValueError("最终审计 github_sync 检查与 github_sync.json 不一致")
    next_action = select_next_action(github_sync)
    git_state = inspect_git_state(root)

    handoff: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "mode": "astralpilot_controlled_handoff",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "objective": objective,
        "objective_file": _relative(root, objective_file),
        "code_version": source_tree_hash(root),
        "environment": collect_environment(),
        "current_state_ledger": ledger,
        "completed_items": [item["id"] for item in checks if item.get("status") == "passed"],
        "unfinished_items": _unfinished(report),
        "final_audit": {
            "status": report["status"],
            "complete": report.get("complete"),
            "summary": report.get("summary", {}),
            "blocking_items": report.get("blocking_items", []),
            "report_path": _relative(root, audit_file),
            "report_sha256": _sha256(audit_file),
            "run_path": _relative(root, run_file),
            "run_sha256": _sha256(run_file),
            "exit_code": run["exit_code"],
            "command": run.get("command", []),
            "pytest_log": run.get("pytest_log"),
        },
        "research": {
            "base": by_id["github_research"],
            "evolution": by_id["peer_evolution_pitfalls"],
            "collected_evidence": "data/reports/iteration203_peer_evolution/evidence.json",
            "raw_evidence": "data/reports/iteration203_peer_evolution/raw",
            "audit_path": "data/reports/iteration203_peer_evolution/research_audit.json",
            "audit_sha256": _sha256(root / "data/reports/iteration203_peer_evolution/research_audit.json")
            if (root / "data/reports/iteration203_peer_evolution/research_audit.json").is_file() else None,
            "findings_status": (
                "verified" if by_id["peer_evolution_pitfalls"].get("status") == "passed"
                else "incomplete" if by_id["peer_evolution_pitfalls"].get("status") in {"partial", "failed"}
                else "unverified"
            ),
            "documentation": "docs/RESEARCH.md",
            "summary": research_audit.get("summary") if isinstance(research_audit, dict) else None,
            "limitations": "observed 本地验证只覆盖控制材料/独立状态机；不证明真实游戏、生产调度器、真实键盘布局或任务闭环。",
        },
        "models": {
            "production_model_exists": model_path.is_file(),
            "production_model_path": "assets/models/uinet.pt" if model_path.is_file() else None,
            "artifacts": model_check.get("evidence", []),
            "metrics_scope": model_check.get("details", {}).get("metrics_scope"),
            "num_labels": model_check.get("details", {}).get("num_labels"),
            "dataset_total": model_check.get("details", {}).get("dataset_total"),
            "train_report": train_report,
            "real_model_evaluation": by_id["real_model_evaluation"],
            "acceptance_history": "current audit proves artifact presence only; historical acceptance is not re-proven",
        },
        "datasets": {
            "real_independent_groups": corpus.get("real_independent_groups"),
            "real_unique_frames": corpus.get("real_unique_frames"),
            "valid_real_records": corpus.get("valid_real_records"),
            "targets_independent_covered": corpus.get("targets_independent_covered"),
            "targets_total": corpus.get("targets_total"),
            "missing_targets": corpus.get("independent_missing_targets", []),
            "dataset_build": dataset_build,
            "evaluation": evaluation,
            "controlled_training": controlled_training,
        },
        "real_imports": imports,
        "gui_validation": {
            **gui_check.get("details", {}),
            "evidence": gui_check.get("evidence", []),
            "real_game_connected": False,
            "limitation": "可见 GUI 与导入评测界面证据不是真实游戏任务闭环；候选决策曾使用 fixture/内存/fake worker。",
        },
        "safety_boundary": {
            "mode": "learning_first_read_only",
            "real_input_authorized": False,
            "session_authorization_note": "用户于 2026-11-30 明确授权有界真实游戏控制（运行游戏、键鼠导航、只读采集），实测须以 UAC 提升运行（中等完整性进程被 HoYoKProtect 反作弊过滤）。授权范围限于导航与采集；不可逆游戏操作（领取/删除/传送确认等）须另行确认；模型训练与部署仍未授权。2026-11-30 用户再次表示游戏保持运行，并条件授权在明确任务/窗口/时限/输入范围/停止条件下使用计算机控制获取所需真实材料。real_input_authorized=False 表示尚未落到具体有界任务，恢复会话须先确认授权范围与提升。",
            "game_window_connected": False,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "model_trained": False,
            "dataset_imported": False,
            "coverage_counted": False,
            "user_operates_game": True,
            "authorization_required_for_real_input": [
                "明确任务", "明确窗口", "明确时间", "明确输入范围", "明确停止条件",
                "dry-run", "完整审计日志", "紧急停止", "回滚方式",
            ],
            "prohibited": [
                "绕过反作弊或规避检测", "读取或修改受保护内存", "窃取凭据或账号信息",
                "隐藏真实操作", "未经授权上传含账号信息的截图",
            ],
        },
        "next_minimal_action": next_action,
        "do_not_repeat": list(DO_NOT_REPEAT),
        "github_sync": github_sync,
        "process_state": {
            "git": "git_repository" if git_state["is_repository"] else "not_a_git_repository",
            "uncommitted_changes": (
                "not_applicable_non_git" if not git_state["is_repository"]
                else "present" if git_state["dirty_files"] else "clean"
            ),
            "uncommitted_files": git_state["dirty_files"],
            "file_state": "bound_by_source_tree_sha256",
            "background_tasks_started": [],
            "all_session_processes_stopped": True,
            "incomplete_writes": _incomplete_writes(root),
            "user_work_overwritten": False,
            "failed_evidence_deleted": False,
        },
        "recovery": {
            "resume": "/goal resume",
            "first_action_id": next_action["id"],
            "verify_command": (
                f'python "{(root / "scripts/handoff.py").as_posix()}" verify '
                f'--root "{root.as_posix()}" --handoff "{output.as_posix()}" --run-smoke'
            ),
            "smoke_command": [sys.executable, "-m", "astralpilot.cli", "info"],
            "read_first": ["github_sync.json", "handoff.json"],
            "sync_first": github_sync["recovery_requires_sync"],
            "rule": "先读 github_sync.json 与 handoff.json；pending/failed/not_configured 先处理同步授权或失败，再执行 next_minimal_action；不得直接宣称完成。",
        },
        "evidence_files": [],
    }

    evidence: dict[str, dict[str, Any]] = {}

    def add(path: Path, role: str, required: bool = True) -> None:
        if not path.is_file():
            if required:
                raise FileNotFoundError(f"必需证据不存在：{path}")
            return
        item = _evidence(root, path, role)
        evidence.setdefault(item["path"], item)

    add(audit_file, "final_objective_audit")
    add(run_file, "final_audit_run_metadata")
    add(audit_file.parent / "pytest.log", "full_pytest_log")
    add(objective_file, "original_objective")
    add(root / "github_sync.json", "github_sync_state")
    add(root / "scripts/handoff.py", "handoff_generator_and_verifier")
    add(root / "scripts/preflight_user_screenshot_batch.py", "real_batch_preflight")
    add(root / "scripts/import_user_screenshots.py", "real_batch_import_binding")
    add(root / "scripts/audit_objective_completion.py", "completion_audit_preflight_revalidation")
    add(root / "tests/test_objective_completion_audit.py", "github_sync_contract_tests")
    add(root / "scripts/audit_objective_rounds.py", "objective_round_ledger_auditor")
    add(root / "scripts/evaluate_real_samples.py", "real_nn_pilot_evaluator")
    add(root / "astralpilot/perception/uinet/infer.py", "real_nn_identity_runtime")
    add(root / "tests/test_evaluate_real_samples.py", "real_nn_metric_tests")
    add(root / "tests/test_cli_knn.py", "real_nn_identity_tests")
    add(root / "tests/test_evaluate_user_screenshot_imports.py", "real_nn_gate_tests")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_trusted_final.json", "real_nn_pilot_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_trusted_final.log", "real_nn_pilot_log")
    add(root / "data/reports/objective_nn_real_pilot/pilot_trusted_revalidation.log", "real_nn_pilot_independent_revalidation")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_snapshot_final.json", "real_nn_pilot_pre_trusted_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_snapshot_final_after_script_fix.log", "real_nn_pilot_pre_trusted_log")
    add(root / "data/reports/objective_nn_real_pilot/pilot_snapshot_revalidation.log", "real_nn_pilot_pre_trusted_revalidation")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_hardened_final.json", "real_nn_pilot_pre_snapshot_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_hardened_final.log", "real_nn_pilot_pre_snapshot_log")
    add(root / "data/reports/objective_nn_real_pilot/pilot_hardened_revalidation.log", "real_nn_pilot_pre_snapshot_revalidation")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_independent_final.json", "real_nn_pilot_pre_hardening_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_independent_final.log", "real_nn_pilot_pre_hardening_log")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_review_fixed.json", "real_nn_pilot_pre_identity_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_review_fixed.log", "real_nn_pilot_pre_identity_log")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_contract_fixed.json", "real_nn_pilot_contract_fixed_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation_contract_fixed.log", "real_nn_pilot_contract_fixed_log")
    add(root / "data/reports/objective_nn_real_pilot/evaluation.json", "real_nn_pilot_pre_contract_report")
    add(root / "data/reports/objective_nn_real_pilot/evaluation.log", "real_nn_pilot_pre_contract_log")
    add(root / "data/reports/objective_rounds.jsonl", "objective_round_ledger")
    add(root / "data/reports/objective_round_audit.json", "objective_round_audit")
    add(root / "data/reports/historical_iteration_manifest.json", "historical_iteration_manifest")
    add(root / "assets/real_batch_manifest.example.json", "real_batch_manifest_template")
    add(root / "tests/conftest.py", "shared_preflight_test_factory")
    add(root / "tests/test_preflight_user_screenshot_batch.py", "real_batch_preflight_tests")
    add(root / "tests/test_import_user_screenshots.py", "real_batch_import_tests")
    add(root / "tests/test_handoff.py", "handoff_regression_tests")
    add(root / "tests/test_cli_info.py", "ood_configuration_regression_tests")
    add(root / "tests/test_window_matching.py", "window_false_positive_regression_tests")
    add(root / "tests/test_experience_readonly.py", "readonly_database_regression_tests")
    add(root / "tests/test_audit_objective_rounds.py", "objective_round_ledger_tests")
    add(root / "data/reports/handoff/independent_validation_round_ledger.md", "independent_round_ledger_review")
    add(root / "data/reports/handoff/independent_validation_nn_metrics.md", "independent_nn_metrics_review")
    for check in checks:
        for item in check.get("evidence", []):
            if isinstance(item, dict) and item.get("exists") is True and item.get("path"):
                add(Path(str(item["path"])), f"audit:{check['id']}")
    for relative in (
        "data/reports/iteration203_peer_evolution/evidence.json",
        "data/reports/iteration203_peer_evolution/manifest.json",
        "data/reports/iteration203_peer_evolution/research_audit.json",
        "data/reports/iteration203_peer_evolution/audit.log",
        "data/reports/iteration203_peer_evolution/exclusions.json",
        "data/reports/iteration203_peer_evolution/findings/march7th_assistant.json",
        "data/reports/iteration203_peer_evolution/findings/star_rail_copilot.json",
        "data/reports/iteration203_peer_evolution/findings/star_rail_assistant.json",
        "data/reports/iteration203_peer_evolution/local_validation/scheduling.json",
        "data/reports/iteration203_peer_evolution/local_validation/scheduling.log",
        "data/reports/iteration203_peer_evolution/local_validation/config_refresh.json",
        "data/reports/iteration203_peer_evolution/local_validation/config_refresh.log",
        "data/reports/iteration203_peer_evolution/local_validation/sra_postcondition.log",
        "scripts/research_peer_evolution.py",
        "scripts/validate_peer_scheduling.py",
        "scripts/validate_peer_config_refresh.py",
        "tests/test_research_peer_evolution.py",
        "tests/test_peer_scheduling_validation.py",
        "tests/test_peer_config_refresh.py",
        "tests/test_real_mode_tools.py",
        "docs/RESEARCH.md",
        "data/reports/iteration203_peer_evolution/collect.log",
        "data/reports/iteration203_peer_evolution/raw/moesnow_march7thassistant.json",
        "data/reports/iteration203_peer_evolution/raw/onedragon_anything_starrailonedragon.json",
        "data/reports/iteration203_peer_evolution/raw/lmeszinc_starrailcopilot.json",
        "data/reports/iteration203_peer_evolution/raw/shasnow_starrailassistant.json",
        "data/reports/user_screenshot_dataset_build.json",
        "data/reports/user_screenshot_evaluation.json",
        "data/reports/user_screenshot_controlled_training.json",
        "data/reports/user_screenshot_training_preflight.json",
        "assets/models/uinet.pt",
        "assets/models/uinet.onnx",
        "assets/models/uinet_ood.npz",
        "assets/models/uinet_ood_pre_binding.npz",
        "assets/models/train_report.json",
        "data/reports/iteration201_gui_import_evaluation/visible_gui_report.json",
        "data/reports/iteration201_gui_import_evaluation/candidate_review_evaluation_gui.png",
        "data/reports/handoff/round_summary.md",
        "data/reports/handoff/round_summary_peer_evolution.md",
        "data/reports/handoff/round_summary_preflight.md",
        "data/reports/handoff/preflight_pytest.log",
        "data/reports/handoff/preflight_ruff.log",
        "data/reports/handoff/preflight_integration_pytest.log",
        "data/reports/handoff/preflight_integration_ruff.log",
        "data/reports/handoff/focused_pytest.log",
        "data/reports/handoff/ruff.log",
        "data/reports/handoff/pre_final_audit_cli.json",
        "data/reports/handoff/pre_final_audit_cli.stderr.log",
        "data/reports/handoff/pre_final_audit_exit_code.txt",
        "data/reports/handoff/independent_validation.md",
        "data/reports/handoff/independent_validation_final.md",
        "data/reports/handoff/independent_validation_peer_evolution.md",
        "data/reports/handoff/final_audit_cli.json",
        "data/reports/handoff/final_audit_cli.stderr.log",
        "data/reports/handoff/final_audit_exit_code.txt",
        "data/reports/handoff/smoke_before_ood_fix.log",
        "data/reports/handoff/smoke_after_ood_fix.log",
        "data/reports/handoff/smoke_after_readonly_window_fix.log",
    ):
        add(root / relative, "supporting_evidence", required=False)

    _atomic_write(summary, _render_summary(handoff))
    add(summary, "human_readable_handoff")
    handoff["evidence_files"] = sorted(evidence.values(), key=lambda item: item["path"])
    _write_json(output, handoff)
    return handoff


def verify_handoff(
    root: str | Path = ROOT,
    *,
    handoff_path: str | Path | None = None,
    out_path: str | Path | None = None,
    run_smoke: bool = False,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(root).resolve()
    handoff_file = Path(handoff_path).resolve() if handoff_path is not None else (root / "handoff.json").resolve()
    output = (
        Path(out_path).resolve()
        if out_path is not None
        else (root / "data/reports/handoff/validation.json").resolve()
    )
    errors: list[str] = []
    output_writable = True
    project_root = ROOT.resolve()
    if output.is_relative_to(project_root) and not output.is_relative_to(root):
        errors.append(f"validation output escapes verified root: {output}")
        output_writable = False
    try:
        handoff = _read_json(handoff_file)
    except Exception as exc:
        handoff = {}
        errors.append(f"handoff unreadable: {type(exc).__name__}: {exc}")
    if not isinstance(handoff, dict):
        errors.append("handoff JSON 顶层不是对象")
        handoff = {}
    for field in REQUIRED_FIELDS:
        if field not in handoff:
            errors.append(f"missing required field: {field}")
    if handoff.get("schema_version") != SCHEMA_VERSION or handoff.get("mode") != "astralpilot_controlled_handoff":
        errors.append("invalid handoff schema or mode")
    if handoff.get("root") != str(root):
        errors.append("handoff root mismatch")

    objective = handoff.get("objective")
    if not isinstance(objective, str) or len(objective) < 1000:
        errors.append("original objective missing or truncated")
    else:
        for token in ("每日任务", "主线推进", "宝箱开启", "锄大地", "神经网络", "GUI", "截图", "键鼠模拟", "learning-first", "GitHub"):
            if token not in objective:
                errors.append(f"objective scope missing: {token}")
    objective_file = handoff.get("objective_file")
    if isinstance(objective_file, str):
        path = (root / objective_file).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            errors.append("objective evidence file missing or outside root")
        elif path.read_text(encoding="utf-8") != objective:
            errors.append("objective text does not match original objective file")
    else:
        errors.append("objective_file is not a string")

    code_version = handoff.get("code_version")
    if not isinstance(code_version, dict):
        errors.append("code_version missing")
    else:
        current = source_tree_hash(root)
        if code_version.get("sha256") != current["sha256"] or code_version.get("files") != current["files"]:
            errors.append("source tree hash mismatch")

    evidence_files = handoff.get("evidence_files")
    verified_evidence = 0
    if not isinstance(evidence_files, list) or not evidence_files:
        errors.append("evidence_files missing or empty")
        evidence_files = []
    for item in evidence_files:
        if not isinstance(item, dict):
            errors.append("evidence entry is not an object")
            continue
        relative = item.get("path")
        digest = item.get("sha256")
        if not isinstance(relative, str) or not isinstance(digest, str):
            errors.append("evidence entry lacks path or sha256")
            continue
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            errors.append(f"evidence escapes root: {relative}")
            continue
        if not path.is_file():
            errors.append(f"evidence missing: {relative}")
            continue
        if _sha256(path) != digest:
            errors.append(f"evidence hash mismatch: {relative}")
            continue
        verified_evidence += 1
    for role, relative in REQUIRED_EVIDENCE_ROLES.items():
        matches = [item for item in evidence_files if isinstance(item, dict) and item.get("role") == role]
        if len(matches) != 1 or matches[0].get("path") != relative:
            errors.append(f"required evidence role missing or mismatched: {role}")

    recomputed_rounds: dict[str, Any] = {}
    try:
        from scripts import audit_objective_rounds

        recomputed_rounds = audit_objective_rounds.audit_objective_rounds(root, write_report=False)
        bound_round_path = root / REQUIRED_EVIDENCE_ROLES["objective_round_audit"]
        bound_rounds = _read_json(bound_round_path)
        if recomputed_rounds.get("status") == "failed":
            errors.append("objective round audit failed on recomputation")
        for field in ("status", "passed", "ledger_sha256", "objective_sha256"):
            if bound_rounds.get(field) != recomputed_rounds.get(field):
                errors.append(f"objective round audit mismatch: {field}")
        if bound_rounds.get("summary", {}).get("rounds_total") != recomputed_rounds.get("summary", {}).get("rounds_total"):
            errors.append("objective round audit round count mismatch")
        bound_ids = [item.get("round_id") for item in bound_rounds.get("rounds", [])]
        recomputed_ids = [item.get("round_id") for item in recomputed_rounds.get("rounds", [])]
        if bound_ids != recomputed_ids:
            errors.append("objective round audit round set mismatch")
        if bound_rounds.get("historical_iterations", {}).get("count") != recomputed_rounds.get(
            "historical_iterations", {}
        ).get("count"):
            errors.append("historical iteration count mismatch")
    except Exception as exc:
        errors.append(f"objective round audit revalidation failed: {type(exc).__name__}: {exc}")

    final_audit = handoff.get("final_audit")
    evidence_paths = {item.get("path") for item in evidence_files if isinstance(item, dict)}
    for relative in (
        handoff.get("objective_file"),
        final_audit.get("report_path") if isinstance(final_audit, dict) else None,
        final_audit.get("run_path") if isinstance(final_audit, dict) else None,
        "github_sync.json",
        "HANDOFF.md",
    ):
        if isinstance(relative, str) and relative not in evidence_paths:
            errors.append(f"required evidence not bound: {relative}")

    if not isinstance(final_audit, dict):
        errors.append("final_audit missing")
    else:
        report_relative = final_audit.get("report_path")
        run_relative = final_audit.get("run_path")
        if not isinstance(report_relative, str) or not isinstance(run_relative, str):
            errors.append("final audit paths missing")
        else:
            report_path = (root / report_relative).resolve()
            run_path = (root / run_relative).resolve()
            if not report_path.is_file() or not run_path.is_file():
                errors.append("final audit report or run metadata missing")
            else:
                try:
                    report, run = _load_audit(root, report_path, run_path)
                    if final_audit.get("status") != report.get("status"):
                        errors.append("handoff final audit status mismatch")
                    if final_audit.get("report_sha256") != _sha256(report_path):
                        errors.append("handoff final audit report hash mismatch")
                    if final_audit.get("run_sha256") != _sha256(run_path):
                        errors.append("handoff final audit run hash mismatch")
                    if final_audit.get("exit_code") != run.get("exit_code"):
                        errors.append("handoff final audit exit code mismatch")
                    checks = report.get("checklist", [])
                    check_by_id = {
                        str(item.get("id")): item
                        for item in checks
                        if isinstance(item, dict) and item.get("id")
                    }
                    for process_id in (
                        "runnable_round_delivery",
                        "measured_error_closure",
                        "six_section_reports",
                        "path_elimination",
                    ):
                        details = check_by_id.get(process_id, {}).get("details", {})
                        if details.get("round_audit_status") != recomputed_rounds.get("status"):
                            errors.append(f"final audit round status mismatch: {process_id}")
                    ledger = handoff.get("current_state_ledger")
                    if not isinstance(ledger, list) or [item.get("id") for item in ledger if isinstance(item, dict)] != list(check_by_id):
                        errors.append("current_state_ledger does not match final audit checklist")
                    expected_completed = [key for key, item in check_by_id.items() if item.get("status") == "passed"]
                    expected_unfinished = [key for key, item in check_by_id.items() if item.get("status") != "passed"]
                    if handoff.get("completed_items") != expected_completed:
                        errors.append("completed_items do not match final audit")
                    github_check = check_by_id.get("github_sync")
                    if not isinstance(github_check, dict):
                        errors.append("final audit github_sync check missing")
                    else:
                        try:
                            current_github = load_github_sync_state(root)
                            if handoff.get("github_sync") != current_github:
                                errors.append("handoff github_sync state mismatch")
                            expected_status = {
                                "not_configured": "blocked_by_authorization",
                                "pending": "failed",
                                "failed": "failed",
                                "synced": "passed",
                            }.get(current_github.get("status"))
                            if github_check.get("status") != expected_status:
                                errors.append("final audit github_sync status mismatch")
                            if github_check.get("details", {}).get("status") != current_github.get("status"):
                                errors.append("final audit github_sync details mismatch")
                            if handoff.get("next_minimal_action", {}).get("id") != select_next_action(current_github).get("id"):
                                errors.append("next action does not match github sync state")
                        except Exception as exc:
                            errors.append(f"github sync revalidation failed: {type(exc).__name__}: {exc}")
                    unfinished = handoff.get("unfinished_items")
                    if not isinstance(unfinished, list) or [item.get("id") for item in unfinished if isinstance(item, dict)] != expected_unfinished:
                        errors.append("unfinished_items do not match final audit")
                    corpus = check_by_id.get("real_independent_corpus", {}).get("details", {})
                    datasets = handoff.get("datasets")
                    if not isinstance(datasets, dict):
                        errors.append("datasets summary missing")
                    else:
                        for field in ("real_independent_groups", "real_unique_frames", "valid_real_records", "targets_independent_covered", "targets_total"):
                            if datasets.get(field) != corpus.get(field):
                                errors.append(f"datasets summary mismatch: {field}")
                    import_details = check_by_id.get("human_confirmed_imports", {}).get("details", {})
                    real_imports = handoff.get("real_imports")
                    if not isinstance(real_imports, dict) or real_imports.get("real_receipts") != import_details.get("real_receipts"):
                        errors.append("real_imports summary mismatch")
                    gui_details = check_by_id.get("interactive_gui", {}).get("details", {})
                    gui = handoff.get("gui_validation")
                    if not isinstance(gui, dict):
                        errors.append("gui_validation summary missing")
                    else:
                        for field in ("visible_report_mode", "real_task_loop_verified"):
                            if gui.get(field) != gui_details.get(field):
                                errors.append(f"gui_validation summary mismatch: {field}")
                except Exception as exc:
                    errors.append(f"final audit revalidation failed: {type(exc).__name__}: {exc}")

    research = handoff.get("research")
    if not isinstance(research, dict):
        errors.append("research summary missing")
    else:
        evolution = research.get("evolution")
        evolution_status = evolution.get("status") if isinstance(evolution, dict) else None
        expected_findings = (
            "verified" if evolution_status == "passed"
            else "incomplete" if evolution_status in {"partial", "failed"}
            else "unverified"
        )
        if research.get("findings_status") != expected_findings:
            errors.append("research findings status does not match final audit")
        if evolution_status == "passed":
            for relative in (research.get("audit_path"), research.get("documentation")):
                if not isinstance(relative, str) or relative not in evidence_paths:
                    errors.append("completed research evidence not bound")
            audit_relative = research.get("audit_path")
            if isinstance(audit_relative, str):
                audit_path = (root / audit_relative).resolve()
                if not audit_path.is_relative_to(root) or not audit_path.is_file():
                    errors.append("research audit missing or outside root")
                else:
                    if research.get("audit_sha256") != _sha256(audit_path):
                        errors.append("research audit hash mismatch")
                    try:
                        research_report = _read_json(audit_path)
                        if research_report.get("status") != "passed" or research_report.get("passed") is not True:
                            errors.append("research audit is not passed")
                    except Exception as exc:
                        errors.append(f"research audit unreadable: {type(exc).__name__}: {exc}")
            next_action = handoff.get("next_minimal_action")
            if isinstance(next_action, dict) and next_action.get("id") == "complete_peer_evolution_findings":
                errors.append("next action repeats completed peer evolution research")

    action = handoff.get("next_minimal_action")
    if not isinstance(action, dict):
        errors.append("next_minimal_action missing")
    else:
        for field in ("id", "title", "why", "inputs", "steps", "command", "expected_output", "pass_criteria", "failure_action"):
            if not action.get(field):
                errors.append(f"next_minimal_action missing {field}")
        if action.get("id") == "audit_map_label_policy":
            errors.append("next action repeats completed objective_031 label policy audit")
    safety = handoff.get("safety_boundary")
    if not isinstance(safety, dict) or safety.get("mode") != "learning_first_read_only" or safety.get("real_input_authorized") is not False:
        errors.append("learning-first safety boundary missing or weakened")
    process = handoff.get("process_state")
    if not isinstance(process, dict) or process.get("all_session_processes_stopped") is not True or process.get("background_tasks_started") != []:
        errors.append("process state does not confirm safe stop")
    elif process.get("incomplete_writes") != _incomplete_writes(root):
        errors.append("incomplete write inventory mismatch")
    action_id = action.get("id") if isinstance(action, dict) else None
    recovery = handoff.get("recovery")
    if not isinstance(recovery, dict) or recovery.get("resume") != "/goal resume" or recovery.get("first_action_id") != action_id:
        errors.append("recovery instructions missing or inconsistent")
    github_sync = handoff.get("github_sync")
    if not isinstance(github_sync, dict):
        errors.append("github_sync summary missing")
    elif not isinstance(recovery, dict):
        errors.append("recovery instructions missing for github sync")
    else:
        if recovery.get("read_first") != ["github_sync.json", "handoff.json"]:
            errors.append("recovery read-first order mismatch")
        if recovery.get("sync_first") is not github_sync.get("recovery_requires_sync"):
            errors.append("recovery sync-first flag mismatch")
    process = handoff.get("process_state")
    if isinstance(process, dict):
        git_state = inspect_git_state(root)
        expected_git = "git_repository" if git_state["is_repository"] else "not_a_git_repository"
        if process.get("git") != expected_git or process.get("uncommitted_files") != git_state["dirty_files"]:
            errors.append("process Git state mismatch")

    smoke: dict[str, Any] = {"requested": run_smoke, "status": "not_run"}
    if run_smoke:
        log_path = root / "data/reports/handoff/smoke.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, "-m", "astralpilot.cli", "info"]
        try:
            completed = subprocess.run(
                command,
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            log = (completed.stdout or "") + (completed.stderr or "")
            log_path.write_text(log, encoding="utf-8")
            smoke = {
                "requested": True,
                "status": "passed" if completed.returncode == 0 else "failed",
                "command": command,
                "exit_code": completed.returncode,
                "log_path": _relative(root, log_path),
                "log_sha256": _sha256(log_path),
            }
            if completed.returncode != 0:
                errors.append(f"smoke command failed with exit code {completed.returncode}")
        except Exception as exc:
            smoke = {"requested": True, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            errors.append(f"smoke command error: {type(exc).__name__}: {exc}")

    report = {
        "schema_version": SCHEMA_VERSION,
        "mode": "astralpilot_handoff_validation",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "handoff_path": str(handoff_file),
        "handoff_sha256": _sha256(handoff_file) if handoff_file.is_file() else None,
        "status": "passed" if not errors else "failed",
        "passed": not errors,
        "required_fields_checked": len(REQUIRED_FIELDS),
        "evidence_files_verified": verified_evidence,
        "source_tree_recomputed": True,
        "smoke": smoke,
        "errors": errors,
        "output_path": str(output),
        "output_written": output_writable,
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    if output_writable:
        _write_json(output, report)
    return report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成或校验 AstralPilot 受控交接产物")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="从最终审计生成 handoff.json 与 HANDOFF.md")
    build.add_argument("--root", default=str(ROOT))
    build.add_argument("--audit", default=str(DEFAULT_AUDIT))
    build.add_argument("--objective", default=str(DEFAULT_OBJECTIVE))
    build.add_argument("--out", default=str(DEFAULT_HANDOFF))
    build.add_argument("--summary", default=str(DEFAULT_SUMMARY))
    verify = subparsers.add_parser("verify", help="重算字段、源码树和证据哈希，可选运行只读 CLI 冒烟")
    verify.add_argument("--root", default=str(ROOT))
    verify.add_argument("--handoff", default=str(DEFAULT_HANDOFF))
    verify.add_argument("--out", default=str(DEFAULT_VALIDATION))
    verify.add_argument("--run-smoke", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            handoff = build_handoff(
                args.root,
                audit_path=args.audit,
                objective_path=args.objective,
                out_path=args.out,
                summary_path=args.summary,
            )
            print(json.dumps({
                "status": "built",
                "handoff_path": str(Path(args.out).resolve()),
                "summary_path": args.summary,
                "final_audit": handoff["final_audit"]["status"],
                "evidence_files": len(handoff["evidence_files"]),
                "source_tree_sha256": handoff["code_version"]["sha256"],
            }, ensure_ascii=False, indent=2))
            return 0
        report = verify_handoff(args.root, handoff_path=args.handoff, out_path=args.out, run_smoke=args.run_smoke)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
