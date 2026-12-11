"""配置系统：YAML + 默认值增量合并（借鉴 March7thAssistant 的 config.example.yaml 合并策略）。"""

from __future__ import annotations

import copy
import os
import threading
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
ASSETS_DIR = PROJECT_ROOT / "assets"
DATA_DIR = PROJECT_ROOT / "data"

DEFAULTS: dict[str, Any] = {
    "app": {
        "name": "星穹领航 AstralPilot",
        "language": "zh_CN",
        "log_level": "INFO",
        "log_file": "data/logs/astralpilot.log",
    },
    "game": {
        # 星穹铁道 PC 客户端窗口标题关键字与类名（Unity 窗口类名为 UnityWndClass）
        "window_title_keywords": ["崩坏：星穹铁道", "Honkai: Star Rail"],
        "window_class": "UnityWndClass",
        "process_names": ["StarRail.exe"],
        "preflight_wait_seconds": 5.0,
        "preflight_interval_seconds": 0.5,
        "preflight_capture_attempts": 3,
        "logical_width": 1920,
        "logical_height": 1080,
    },
    "capture": {
        # mss | printwindow | auto | replay | synthetic
        # auto = 逐帧自适应：前台且未遮挡用 mss（快），后台/被遮挡用 PrintWindow（抓窗口自身内容）
        "backend": "auto",
        "background": False,  # True 时强制 PrintWindow，可被遮挡
        "fps_limit": 15,
        "region": None,  # [x, y, w, h]，None 表示整个游戏窗口
        "retry_timeout": 60.0,
        # 每 N 帧做一次 mss/PrintWindow 交叉校验，防止"静默拍错窗口"；0=关闭
        "verify_every": 30,
    },
    "perception": {
        "template": {
            "enabled": True,
            "default_threshold": 0.82,
            # 帧已统一归一化到逻辑分辨率 1920x1080（Frame.logical），
            # 所以逐模板再做 5 档缩放搜索是重复劳动：实测它吃掉 760~870ms/帧里的绝大部分，
            # 而识别准确率在多档与单档下都是 100%。真实截图若有 DPI 取整误差，
            # 再按需改回 [1.0, 0.97, 1.03]。
            "scales": [1.0],
            "max_hits_per_template": 8,
            "nms_iou": 0.35,
            "cache_templates": True,
        },
        "ocr": {
            "enabled": True,
            "engine": "rapidocr",
            "min_interval": 0.35,  # OCR 昂贵：同一帧最多跑一次，跨帧限频
            "cache_seconds": 0.5,
            "regions": [],  # 限定 ROI，空表示整屏（慢）
            "min_score": 0.6,
        },
        "nn": {
            "enabled": True,
            # 键名必须与 bootstrap/InferConfig 一致：model_path=Torch checkpoint（主后端），
            # onnx_path=可移植后备。曾把 model_path 误指 uinet.onnx，torch.load 读到 ONNX
            # protobuf 头 \x08 报 UnpicklingError，ONNX 兜底又因元数据无 labels 失败，
            # 导致 NN 在所有运行时路径静默退化成纯模板+OCR（e2e 对照因此长期无效）。
            "model_path": "assets/models/uinet.pt",
            "onnx_path": "assets/models/uinet.onnx",
            "ood_path": "assets/models/uinet_ood.npz",
            "prefer_onnx": False,  # Torch+CUDA 为主（P50 ~8ms）；ONNX 仅作无 GPU 环境降级
            "input_width": 448,
            "input_height": 256,
            "device": "auto",  # auto | cuda | cpu
            "threshold": 0.55,  # 主标签最低置信度
            # None=用训练标定值（当前 0.2863）。切勿无条件覆盖：曾设 0.72 使留出类无法拒识（轮次1）。
            # 注意：随包发布的 uinet_ood.npz 里存的 threshold 实为默认值 0.72（不是 0.2863），
            # 且实测 OOD 分数在真实帧上分不开开集与支持集（round04 冻结集），
            # 因此真实帧的拒识主要靠下面这个"unknown 类"规则，而不是 OOD 分数。
            "ood_threshold": None,
            # NN top-1 是自己学出来的拒识类时，一律判拒识（known=False）
            "reject_on_unknown_class": True,
            "unknown_class": "unknown",
            "embed_dim": 128,
            "min_interval": 0.0,
        },
        "fusion": {
            # 三路证据权重（想一想的融合系数，可由自我迭代模块自动调整）
            "weights": {"template": 1.0, "ocr": 0.85, "nn": 1.15},
            "nn_bonus_when_agree": 0.12,
            "unknown_threshold": 0.45,
            # 宣称“已知”的最低最终置信度（与对外报告的 confidence 同口径，round35 G38）
            "min_known_confidence": 0.45,
            # 排斥锚点的否决门槛：弱误命中（<0.9）不足以推翻本界面的强锚点证据
            "exclude_min_score": 0.90,
        },
    },
    "action": {
        # win32 | directinput | background | mock
        "backend": "win32",
        "humanize": True,  # 拟人化：随机延迟 + 贝塞尔轨迹 + 坐标抖动
        "click_delay": [0.04, 0.11],
        "key_delay": [0.03, 0.08],
        "jitter_px": 2,
        "move_duration": [0.08, 0.22],
        "background": False,
        "turn_sensitivity": 1.0,  # 鼠标相对位移 -> 视角转动 的比例（可在线学习）
    },
    "engine": {
        "tick_interval": 0.06,
        # 策略探索随机种子。曾缺省 None → random.Random(None) 取 OS 熵，
        # 同种子重复跑的 Q 探索不同 → e2e 不可复现（repeat18 9/10）。
        "seed": 0,
        # 与 scripts/run_e2e.py 的正式评测口径一致：chest/farming 需要 300~460 步，
        # 旧默认 400/150 会在任务声明的预算之前截断（GUI 直接跑 chest 必失败）
        "max_steps_per_task": 600,
        "max_steps_per_subgoal": 600,
        "subgoal_timeout": 900.0,
        "stuck_frames": 12,  # 连续 N 帧画面无变化判定卡死
        "stuck_similarity": 0.995,
        "same_screen_click_limit": 25,
        "task_timeout": 1800.0,
        "save_frame_on_unknown": True,
        "frame_dump_dir": "data/frames",
    },
    "learning": {
        "enabled": True,
        "db_path": "data/experience.db",
        "pseudo_label_min_conf": 0.95,  # teacher（模板/OCR）置信度超过此值才生成伪标签
        "active_learning_queue": "data/queue",
        "retrain_every": 500,  # 累积 N 条新样本触发一次增量训练
        "reward": {
            "task_step": 1.0,
            "task_done": 10.0,
            "screen_progress": 0.3,
            "unknown_screen": -0.5,
            "stuck": -1.0,
            "invalid_action": -0.2,
            "loop_repeat": -0.4,
        },
        "policy": {
            "learning_rate": 0.15,
            "discount": 0.95,
            "epsilon": 0.08,
        },
    },
    "tasks": {
        "daily": {"enabled": True, "sign_in": True, "mail": True, "assign": True, "training": True, "stamina": True},
        # max_chapters 取合成环境的剧情深度（3 章）。曾是 99，于是通关后仍排下
        # "推进第4章"…这些永不满足的子目标，机器人在世界里游荡到超时，任务判失败
        # （实测 main_story 目标已 100% 达成、状态却是 failed）。真实游戏按需调大。
        "main_story": {"enabled": True, "auto_dialog": True, "skip_cutscene": True, "auto_battle": True, "max_chapters": 3},
        # max_chests_per_run=0 表示"以给定清单为准"（目标提示词 §1：逐个开完清单）。
        # >0 才是单次上限（安全阀），完成条件取 min(上限, 清单长度)。
        "chest": {"enabled": True, "detect_mode": "nn", "max_chests_per_run": 0, "interaction_range": 3.0},
        # 锄大地的配额：达到 target_kills/target_harvests 才算成功；预算耗尽报失败。
        # 没有正配额时任务会巡逻到预算结束并失败，不会把预算耗尽伪装成目标达成。
        "farming": {"enabled": True, "route_mode": "vision", "max_minutes": 15, "target_kills": 6,
                    "target_harvests": 8, "collect": True, "fight": True, "return_stamina": True},
    },
    "safety": {
        "emergency_stop_hotkey": "f12",
        "pause_hotkey": "f11",
        "max_runtime_hours": 6.0,
        "random_break": True,
        "break_every_minutes": [45, 70],
        "break_duration_seconds": [60, 240],
        "night_pause": False,
        # 人类在场守卫：检测到真人物理输入立即让出，静默 grace 秒后才恢复
        "guard_enabled": True,
        "guard_grace_seconds": 2.5,
        # 前台输入模式下，游戏不在前台绝不发送输入
        "require_foreground": True,
    },
    "gui": {
        "theme": "dark",
        "live_preview": True,
        "preview_fps": 10,
        "show_overlay": True,
        "window_size": [1360, 860],
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def resolve(path: str | Path) -> Path:
    """把配置里的相对路径解析为项目内绝对路径。"""
    p = Path(path)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


class Config:
    """线程安全的点式访问配置：cfg.get('perception.nn.threshold')。"""

    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None) -> None:
        self._data = _deep_merge(DEFAULTS, data or {})
        self._path = path
        self._lock = threading.RLock()

    # -- 读取 -- #
    def get(self, dotted: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._data
            for part in dotted.split("."):
                if isinstance(node, dict) and part in node:
                    node = node[part]
                else:
                    return default
            return copy.deepcopy(node)

    def set(self, dotted: str, value: Any) -> None:
        with self._lock:
            parts = dotted.split(".")
            node = self._data
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value

    def section(self, name: str) -> dict[str, Any]:
        return self.get(name, {}) or {}

    @property
    def data(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    # -- 持久化 -- #
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        p = Path(path) if path else CONFIG_DIR / "config.yaml"
        data: dict[str, Any] = {}
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        env_override = os.environ.get("ASTRALPILOT_CONFIG")
        if env_override and Path(env_override).exists():
            with open(env_override, "r", encoding="utf-8") as f:
                data = _deep_merge(data, yaml.safe_load(f) or {})
        return cls(data, p)

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else (self._path or CONFIG_DIR / "config.yaml")
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.data, f, allow_unicode=True, sort_keys=False)
        self._path = p
        return p

    def export_example(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else CONFIG_DIR / "config.example.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump(DEFAULTS, f, allow_unicode=True, sort_keys=False)
        return p
