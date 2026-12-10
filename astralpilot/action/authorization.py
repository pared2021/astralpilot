"""授权执行门禁：真实键鼠输入必须先有显式授权。

安全边界（目标提示词第 9 节，规则见 .qoder/rules/safety-boundary.md）：

- 默认 dry-run：没有有效授权时，任何真实输入都必须被拒绝（fail-closed）。
- 授权必须写明：任务、窗口、时段、输入范围（intent 白名单）、停止条件。
- 不可逆操作（领取、删除、消耗体力）必须额外显式放行；未知 intent 一律按不可逆处理。
- 每次尝试（允许或拒绝）都写入带哈希链的审计日志；急停立即生效，且只能显式解除。

本模块不发送任何输入，只做判定与审计。真实后端通过
``astralpilot.action.base.Controller.send`` 调用这里的门禁；合成/模拟后端
（``MockController``）不经过门禁，因为它不产生真实设备输入。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from astralpilot.core.types import ActionKind

#: 已知可逆 intent 白名单；不在其中的 intent 一律按不可逆处理（fail-closed）。
REVERSIBLE_INTENTS: frozenset[str] = frozenset(
    {
        "navigate",
        "open_menu",
        "close_menu",
        "scroll",
        "camera",
        "advance_dialog",
        "wait",
    }
)

#: 明确列举的不可逆 intent（仅用于审计可读性；判定以 REVERSIBLE_INTENTS 为准）。
IRREVERSIBLE_INTENTS: frozenset[str] = frozenset(
    {
        "claim_reward",
        "delete_item",
        "use_stamina",
        "confirm_purchase",
        "discard",
    }
)

GENESIS_HASH = "0" * 64

#: 内部令牌：只有持它才能登记"进入授权执行态 / 安全释放态"。
#: 放在策略模块而不是控制器模块：门禁的判定权与状态必须同源。
_GATE_TOKEN = object()

#: 门禁的**权威状态**放在本模块（策略层），不放化控制器实例上。
#: 原因：Python 的"模块私有"只是约定，控制器实例上的字段可以被
#: controller.__dict__[...] 或对象级改写直接伪造。把"是否处于授权执行态"
#: 放在策略模块里，控制器只能查询、不能决定。
#: 每个线程一份（threading.local），保证跨线程不互相借用。
_EXECUTION_STORE = threading.local()
_RELEASE_STORE = threading.local()


def _thread_table(store: threading.local) -> "weakref.WeakKeyDictionary[Any, str]":
    table = getattr(store, "table", None)
    if table is None:
        table = weakref.WeakKeyDictionary()
        store.table = table
    return table


def enter_authorized_execution(controller: Any, intent: str, *, token: object) -> None:
    """登记"进入授权执行态"。只有持内部令牌的调用方能进入。"""
    if token is not _GATE_TOKEN:
        raise AuthorizationDeniedError("authorized_execution_requires_internal_token")
    _thread_table(_EXECUTION_STORE)[controller] = str(intent or "")


def exit_authorized_execution(controller: Any) -> None:
    table = getattr(_EXECUTION_STORE, "table", None)
    if table is not None:
        table.pop(controller, None)


def active_execution_intent(controller: Any) -> str:
    """当前线程里该控制器已授权动作的 intent（未授权则空串）。"""
    table = getattr(_EXECUTION_STORE, "table", None) or {}
    return str(table.get(controller, "") or "")


def has_authorized_execution(controller: Any) -> bool:
    """当前线程里该控制器是否处于已授权执行态（权威判定）。"""
    table = getattr(_EXECUTION_STORE, "table", None) or {}
    return controller in table


def enter_release(controller: Any, *, token: object) -> None:
    """登记"进入安全释放态"（只允许 key-up / mouse-up）。"""
    if token is not _GATE_TOKEN:
        raise AuthorizationDeniedError("release_requires_internal_token")
    _thread_table(_RELEASE_STORE)[controller] = "1"


def exit_release(controller: Any) -> None:
    table = getattr(_RELEASE_STORE, "table", None)
    if table is not None:
        table.pop(controller, None)


def has_release(controller: Any) -> bool:
    table = getattr(_RELEASE_STORE, "table", None) or {}
    return controller in table

#: intent 与动作类型绑定；未知 intent 没有策略，一律拒绝。
INTENT_ALLOWED_KINDS: dict[str, frozenset[ActionKind]] = {
    "navigate": frozenset(
        {
            ActionKind.MOVE,
            ActionKind.CLICK,
            ActionKind.RIGHT_CLICK,
            ActionKind.DOUBLE_CLICK,
            ActionKind.DRAG,
            ActionKind.SCROLL,
            ActionKind.KEY,
            ActionKind.KEY_DOWN,
            ActionKind.KEY_UP,
            ActionKind.HOLD_MOVE,
        }
    ),
    "open_menu": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "close_menu": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "scroll": frozenset({ActionKind.SCROLL}),
    "camera": frozenset({ActionKind.MOVE, ActionKind.DRAG}),
    "advance_dialog": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "wait": frozenset({ActionKind.WAIT, ActionKind.NOOP}),
    "claim_reward": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "delete_item": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "use_stamina": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "confirm_purchase": frozenset({ActionKind.CLICK, ActionKind.KEY}),
    "discard": frozenset({ActionKind.CLICK, ActionKind.KEY}),
}


#: 可被门禁真正执行的停止条件。授权里必须至少声明一条，
#: 否则"停止条件"只是装饰性文字（复审 B/停止条件未落地的根因）。
#: - emergency_stop: 门禁急停（request_stop）后一律拒绝；
#: - controller_stop: 控制器收到停止请求后拒绝继续下发；
#: - deadline: 授权时段结束即失效；
#: - task_bound: 只在授权指定的任务里有效。
ENFORCEABLE_STOP_CONDITIONS: frozenset[str] = frozenset(
    {"emergency_stop", "controller_stop", "deadline", "task_bound"}
)


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    raise ValueError("allow_irreversible 必须是布尔值")


class AuthorizationDeniedError(RuntimeError):
    """真实输入被授权门禁拒绝。直接调用底层输入方法时抛出。"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("时间必须带时区")
    return parsed.astimezone(timezone.utc)


def is_irreversible(intent: str) -> bool:
    """未知 intent 按不可逆处理。"""
    return intent not in REVERSIBLE_INTENTS


@dataclass(frozen=True)
class AuthorizationGrant:
    """一次显式授权。字段缺一不可，缺任何一项都拒绝构造。"""

    task: str
    window_title: str
    window_hwnd: int
    not_before: datetime
    not_after: datetime
    allowed_intents: frozenset[str]
    stop_conditions: tuple[str, ...]
    granted_by: str
    reason: str
    allow_irreversible: bool = False
    granted_at: datetime = field(default_factory=_utcnow)

    def __post_init__(self) -> None:
        if not str(self.task).strip():
            raise ValueError("授权必须写明任务")
        if not str(self.window_title).strip():
            raise ValueError("授权必须写明窗口")
        if type(self.window_hwnd) is not int or self.window_hwnd <= 0:
            raise ValueError("授权必须写明有效窗口句柄")
        if self.not_before.tzinfo is None or self.not_after.tzinfo is None:
            raise ValueError("授权时段必须带时区")
        if self.not_after <= self.not_before:
            raise ValueError("授权时段无效：结束时间必须晚于开始时间")
        if not self.allowed_intents:
            raise ValueError("授权必须写明输入范围（allowed_intents）")
        if not self.stop_conditions or not any(str(item).strip() for item in self.stop_conditions):
            raise ValueError("授权必须写明停止条件")
        enforceable = {str(item).strip().lower() for item in self.stop_conditions} & ENFORCEABLE_STOP_CONDITIONS
        if not enforceable:
            raise ValueError(
                "授权必须至少声明一条可执行的停止条件："
                + "、".join(sorted(ENFORCEABLE_STOP_CONDITIONS))
            )
        if not str(self.granted_by).strip():
            raise ValueError("授权必须写明授权人")
        if not str(self.reason).strip():
            raise ValueError("授权必须写明理由")

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "window_title": self.window_title,
            "window_hwnd": self.window_hwnd,
            "not_before": _iso(self.not_before),
            "not_after": _iso(self.not_after),
            "allowed_intents": sorted(self.allowed_intents),
            "allow_irreversible": self.allow_irreversible,
            "stop_conditions": list(self.stop_conditions),
            "granted_by": self.granted_by,
            "reason": self.reason,
            "granted_at": _iso(self.granted_at),
        }


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    intent: str
    irreversible: bool


class AuthorizationGate:
    """授权门禁 + 审计日志 + 急停。默认无授权：全部拒绝。"""

    def __init__(self, audit_path: str | Path) -> None:
        self.audit_path = Path(audit_path)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._grant: AuthorizationGrant | None = None
        self._stopped = False
        self._audit_failed = False
        self._last_hash = self._read_last_hash()
        self._expected_entries = self._count_entries()

    # -- 状态 -- #
    @property
    def current_grant(self) -> AuthorizationGrant | None:
        with self._lock:
            return self._grant

    @property
    def stopped(self) -> bool:
        with self._lock:
            return self._stopped

    def state(self) -> dict[str, Any]:
        with self._lock:
            grant = self._grant
            return {
                "authorized": grant is not None and not self._stopped and not self._audit_failed,
                "stopped": self._stopped,
                "audit_failed": self._audit_failed,
                "grant": grant.to_dict() if grant is not None else None,
                "audit_path": str(self.audit_path),
            }

    # -- 授权生命周期 -- #
    def grant(
        self,
        *,
        task: str,
        window_title: str,
        window_hwnd: int,
        not_before: datetime,
        not_after: datetime,
        allowed_intents: Iterable[str],
        stop_conditions: Iterable[str],
        granted_by: str,
        reason: str,
        allow_irreversible: bool = False,
    ) -> AuthorizationGrant:
        grant = AuthorizationGrant(
            task=task,
            window_title=window_title,
            window_hwnd=window_hwnd,
            not_before=not_before,
            not_after=not_after,
            allowed_intents=frozenset(str(item).strip() for item in allowed_intents if str(item).strip()),
            stop_conditions=tuple(str(item) for item in stop_conditions),
            granted_by=granted_by,
            reason=reason,
            allow_irreversible=_coerce_bool(allow_irreversible),
        )
        with self._lock:
            # 先写审计再生效：审计失败时绝不留下“未审计的授权”。
            self._append({"event": "grant", "grant": grant.to_dict()})
            self._grant = grant
        return grant

    def load_grant_file(self, path: str | Path) -> AuthorizationGrant:
        """从用户写好的授权文件加载授权；文件缺字段即失败关闭。"""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("授权文件顶层必须是对象")
        raw_hwnd = payload.get("window_hwnd")
        if isinstance(raw_hwnd, bool):
            raise ValueError("window_hwnd 必须是整数")
        try:
            window_hwnd = int(raw_hwnd)
        except (TypeError, ValueError) as exc:
            raise ValueError("window_hwnd 必须是整数") from exc
        return self.grant(
            task=str(payload.get("task", "")),
            window_title=str(payload.get("window_title", "")),
            window_hwnd=window_hwnd,
            not_before=_parse_iso(str(payload.get("not_before", ""))),
            not_after=_parse_iso(str(payload.get("not_after", ""))),
            allowed_intents=payload.get("allowed_intents") or [],
            stop_conditions=payload.get("stop_conditions") or [],
            granted_by=str(payload.get("granted_by", "")),
            reason=str(payload.get("reason", "")),
            allow_irreversible=_coerce_bool(payload.get("allow_irreversible", False)),
        )

    def revoke(self, reason: str) -> None:
        with self._lock:
            self._append({"event": "revoke", "reason": str(reason)})
            self._grant = None

    def request_stop(self, reason: str = "emergency_stop") -> None:
        """急停：立即拒绝后续全部输入，只能用 clear_stop 显式解除。"""
        with self._lock:
            self._stopped = True
            self._append({"event": "emergency_stop", "reason": str(reason)})

    def clear_stop(self, reason: str) -> None:
        if not str(reason).strip():
            raise ValueError("解除急停必须写明理由")
        with self._lock:
            # 先写审计再解除：审计失败时保持急停状态。
            self._append({"event": "clear_stop", "reason": str(reason)})
            self._stopped = False

    # -- 判定 -- #
    def evaluate(
        self,
        intent: str,
        *,
        window_title: str | None,
        window_hwnd: int | None,
        action_kind: ActionKind | None = None,
        now: datetime | None = None,
        task: str | None = None,
    ) -> Decision:
        moment = now or _utcnow()
        if moment.tzinfo is None:
            raise ValueError("判定时间必须带时区")
        irreversible = is_irreversible(intent) if intent else True
        with self._lock:
            if not self._audit_intact():
                self._audit_failed = True
            grant = self._grant
            stopped = self._stopped
            audit_failed = self._audit_failed
        if audit_failed:
            return Decision(False, "audit_unavailable", intent, irreversible)
        if stopped:
            return Decision(False, "emergency_stop_active", intent, irreversible)
        if grant is None:
            return Decision(False, "no_authorization_grant", intent, irreversible)
        if moment < grant.not_before or moment > grant.not_after:
            return Decision(False, "outside_authorized_window", intent, irreversible)
        if not window_title:
            return Decision(False, "window_unknown", intent, irreversible)
        if window_title != grant.window_title:
            return Decision(False, "window_mismatch", intent, irreversible)
        if window_hwnd is None:
            return Decision(False, "window_handle_unknown", intent, irreversible)
        if window_hwnd != grant.window_hwnd:
            return Decision(False, "window_handle_mismatch", intent, irreversible)
        if grant.task and (task is None or str(task) != grant.task):
            return Decision(False, "task_not_authorized", intent, irreversible)
        if not intent:
            return Decision(False, "untagged_action", intent, irreversible)
        if intent not in grant.allowed_intents:
            return Decision(False, "intent_not_authorized", intent, irreversible)
        if intent not in INTENT_ALLOWED_KINDS:
            return Decision(False, "intent_policy_missing", intent, irreversible)
        if action_kind is not None and action_kind not in INTENT_ALLOWED_KINDS[intent]:
            return Decision(False, "action_kind_not_allowed_for_intent", intent, irreversible)
        if irreversible and not grant.allow_irreversible:
            return Decision(False, "irreversible_not_authorized", intent, irreversible)
        return Decision(True, "authorized", intent, irreversible)

    # -- 审计 -- #
    def record(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._append(event)

    def verify_audit(self, *, min_entries: int = 0) -> tuple[bool, str]:
        """校验哈希链；任何篡改、删除或乱序都必须被发现。

        ``min_entries`` 用于发现尾部截断或整文件删除：期望条目数不足即失败。
        """
        if not self.audit_path.is_file():
            if min_entries > 0:
                return False, "审计文件缺失"
            return True, "empty"
        previous = GENESIS_HASH
        lines = [line for line in self.audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if len(lines) < min_entries:
            return False, f"审计条目不足：{len(lines)} < {min_entries}"
        for index, line in enumerate(lines, start=1):
            entry = json.loads(line)
            recorded = entry.pop("entry_sha256", None)
            if recorded != _entry_hash(entry):
                return False, f"第 {index} 行内容哈希不匹配"
            if entry.get("prev_sha256") != previous:
                return False, f"第 {index} 行哈希链断裂"
            previous = recorded
        return True, f"{len(lines)} 条记录"

    def _count_entries(self) -> int:
        if not self.audit_path.is_file():
            return 0
        return sum(1 for line in self.audit_path.read_text(encoding="utf-8").splitlines() if line.strip())

    def audit_intact_now(self) -> bool:
        """对外暴露的审计链实时自检：交付前调用。

        判定通过之后、真正下发之前，审计文件仍可能被删/被改；
        这一步把它变成 fail-closed（不写 input_attempt 就已经写了一半）。
        """
        with self._lock:
            if not self._audit_intact():
                self._audit_failed = True
                return False
            return True

    def _audit_intact(self) -> bool:
        """运行时审计链自检：截断、删除、篡改都必须被发现（fail-closed）。

        复审原结论只查条目数，删文件后仍放行；这里改为每次判定都复核哈希链。
        代价是每次授权判定读一遍审计文件（文件很小），后续可换成外部锚点。
        """
        if self._audit_failed:
            return False
        if self._expected_entries == 0:
            return True
        if not self.audit_path.is_file():
            return False
        try:
            ok, _reason = self.verify_audit(min_entries=self._expected_entries)
        except Exception:  # noqa: BLE001 - 审计文件损坏一律按不可用处理
            return False
        return ok

    def _read_last_hash(self) -> str:
        if not self.audit_path.is_file():
            return GENESIS_HASH
        last = ""
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                last = line
        if not last:
            return GENESIS_HASH
        try:
            return str(json.loads(last).get("entry_sha256") or GENESIS_HASH)
        except json.JSONDecodeError:
            return GENESIS_HASH

    def _append(self, event: dict[str, Any]) -> None:
        try:
            entry: dict[str, Any] = {"ts": _iso(_utcnow()), **event, "prev_sha256": self._last_hash}
            entry["entry_sha256"] = _entry_hash(entry)
            serialized = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            self._last_hash = entry["entry_sha256"]
            self._expected_entries += 1
        except Exception:
            self._audit_failed = True
            raise


def _entry_hash(entry: dict[str, Any]) -> str:
    payload = {key: value for key, value in entry.items() if key != "entry_sha256"}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# -- 进程级门禁（默认无授权） -- #
_DEFAULT_AUDIT = Path(os.environ.get("ASTRALPILOT_AUTH_AUDIT", "data/logs/authorization_audit.jsonl"))
_gate: AuthorizationGate | None = None
_gate_lock = threading.RLock()


def get_gate() -> AuthorizationGate:
    global _gate
    with _gate_lock:
        if _gate is None:
            _gate = AuthorizationGate(_DEFAULT_AUDIT)
        return _gate


def set_gate(gate: AuthorizationGate | None) -> None:
    global _gate
    with _gate_lock:
        _gate = gate


def authorize_action(
    action: Any,
    *,
    controller_name: str,
    window_title: str | None,
    window_hwnd: int | None,
    task: str | None = None,
) -> Decision:
    """判定一次真实输入动作；拒绝时写入审计日志。"""
    gate = get_gate()
    intent = str(getattr(action, "intent", "") or "")
    decision = gate.evaluate(
        intent,
        window_title=window_title,
        window_hwnd=window_hwnd,
        action_kind=getattr(action, "kind", None),
        task=task,
    )
    gate.record(
        {
            "event": "input_attempt",
            "controller": controller_name,
            "intent": intent,
            "irreversible": decision.irreversible,
            "allowed": decision.allowed,
            "reason": decision.reason,
            "action": _action_summary(action),
        }
    )
    return decision


def record_delivery(
    action: Any,
    *,
    controller_name: str,
    ok: bool,
    delivered: bool,
    error: str | None,
    elapsed_ms: float,
) -> None:
    get_gate().record(
        {
            "event": "input_result",
            "controller": controller_name,
            "intent": str(getattr(action, "intent", "") or ""),
            "ok": bool(ok),
            "delivered": bool(delivered),
            "error": error,
            "elapsed_ms": round(float(elapsed_ms), 3),
            "action": _action_summary(action),
        }
    )


def record_gate_state(*, controller_name: str, state: str, detail: str = "") -> None:
    """进入门禁状态（授权执行 / 安全释放）时写审计。

    令牌可被 import，因此任何进入门禁状态的动作都必须留痕：
    否则"用令牌静默开授权"在审计链上看不见。
    """
    get_gate().record({
        "event": "gate_state",
        "controller": controller_name,
        "state": str(state),
        "detail": str(detail),
    })


def record_release(*, controller_name: str, detail: str) -> None:
    """释放按键/鼠标属于安全动作：不受门禁拦截，但必须写入审计。"""
    get_gate().record({"event": "release", "controller": controller_name, "detail": str(detail)})


def authorize_direct_call(
    intent: str,
    *,
    controller_name: str,
    window_title: str | None,
    window_hwnd: int | None,
    action: Any | None = None,
    task: str | None = None,
) -> None:
    """直接调用底层输入方法（不经 send()）时的门禁；拒绝即抛异常。"""
    gate = get_gate()
    decision = gate.evaluate(
        intent,
        window_title=window_title,
        window_hwnd=window_hwnd,
        action_kind=getattr(action, "kind", None) if action is not None else None,
        task=task,
    )
    gate.record(
        {
            "event": "direct_call_attempt",
            "controller": controller_name,
            "intent": intent,
            "irreversible": decision.irreversible,
            "allowed": decision.allowed,
            "reason": decision.reason,
            "action": _action_summary(action) if action is not None else None,
        }
    )
    if not decision.allowed:
        raise AuthorizationDeniedError(f"AuthorizationDenied: {decision.reason}")


def emergency_stop(reason: str = "controller_request_stop") -> None:
    get_gate().request_stop(reason)


def _action_summary(action: Any) -> dict[str, Any]:
    kind = getattr(action, "kind", None)
    return {
        "kind": getattr(kind, "name", str(kind)),
        "x": int(getattr(action, "x", 0) or 0),
        "y": int(getattr(action, "y", 0) or 0),
        "key": str(getattr(action, "key", "") or ""),
        "text": str(getattr(action, "text", "") or "")[:64],
    }


__all__ = [
    "AuthorizationDeniedError",
    "AuthorizationGate",
    "AuthorizationGrant",
    "Decision",
    "ENFORCEABLE_STOP_CONDITIONS",
    "IRREVERSIBLE_INTENTS",
    "REVERSIBLE_INTENTS",
    "authorize_action",
    "authorize_direct_call",
    "emergency_stop",
    "get_gate",
    "is_irreversible",
    "record_delivery",
    "record_gate_state",
    "set_gate",
]
