"""有界真实邮件批次采集：导航 → 感知门禁采帧 → 批次清单草稿。

授权边界（用户本轮明确授权，见 data/reports/real_mail_capture/authorization.json）：
仅允许 Esc / 点击手机图标、点击 OCR 全词「邮件」、滚动邮件列表；
禁止领取/购买/抽卡/充值/战斗/改设置/账号输入；超时、未知界面、禁止文本、
F12 急停或检测到物理输入时一律 fail-closed 停止。

默认 dry-run：只截图/识别/打印计划动作，不创建输入控制器；
只有显式 ``--execute`` 才会创建控制器并发送真实键鼠输入。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

MAIL = "mail"
PHONE_MENU = "phone_menu"
DANGER = "danger"
UNKNOWN = "unknown"
WORLD_KINDS = ("world", "main_menu", "dialog")
ALLOWED_START = set(WORLD_KINDS) | {PHONE_MENU, MAIL}

DANGER_TERMS = ("充值", "购买", "抽卡", "支付", "验证码", "登录", "注销", "实名认证")
FORBIDDEN_ACTION_TERMS = (
    "领取", "购买", "抽卡", "充值", "登录", "验证码", "设置", "退出", "删除", "注销",
)
STRONG_MAIL_MARKERS = ("一键领取", "全部领取", "已领取", "帕姆", "系统公告", "邮箱", "邮件附件")
MAIL_TAB_TEXT = "邮件"
MIN_TEXT_SCORE = 0.85
MIN_TEMPLATE_SCORE = 0.80
PHONE_TEMPLATE_PREFIX = "real/world/btn_phone"

SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes(
            (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class Probe:
    """一次只读感知结果。"""

    kind: str
    screen_id: str
    confidence: float
    known: bool
    texts: list[str]
    ocr: list[dict[str, Any]]
    templates: list[dict[str, Any]]
    perception: dict[str, Any]
    path: str
    sha256: str
    captured_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "screen_id": self.screen_id,
            "confidence": self.confidence,
            "known": self.known,
            "texts": self.texts,
            "path": self.path,
            "sha256": self.sha256,
            "captured_at": self.captured_at,
        }


def classify_perception(perception: dict[str, Any]) -> str:
    """把感知结果归入导航状态；禁止文本优先于一切。"""
    ocr = perception.get("ocr") if isinstance(perception.get("ocr"), list) else []
    texts = [
        _normalized(str(item.get("text") or ""))
        for item in ocr
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    joined = "".join(texts)
    # 邮件页自带「登录奖励」等邮件标题，禁止词必须在确认不是邮件页之后才生效。
    if any(marker in joined for marker in STRONG_MAIL_MARKERS):
        return MAIL
    if any(term in joined for term in DANGER_TERMS):
        return DANGER
    screen_id = str(perception.get("screen_id") or "")
    if screen_id == MAIL:
        return MAIL
    if screen_id == PHONE_MENU:
        return PHONE_MENU
    if screen_id == "esc_menu" and ("指南" in joined or MAIL_TAB_TEXT in joined):
        return PHONE_MENU
    if "指南" in joined and MAIL_TAB_TEXT in joined:
        return PHONE_MENU
    if screen_id in WORLD_KINDS:
        return screen_id
    return UNKNOWN


def make_probe(perception: dict[str, Any], path: str, sha256: str) -> Probe:
    ocr = perception.get("ocr") if isinstance(perception.get("ocr"), list) else []
    templates = perception.get("templates") if isinstance(perception.get("templates"), list) else []
    texts = [
        _normalized(str(item.get("text") or ""))
        for item in ocr
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    return Probe(
        kind=classify_perception(perception),
        screen_id=str(perception.get("screen_id") or ""),
        confidence=float(perception.get("confidence") or 0.0),
        known=perception.get("known") is True,
        texts=texts,
        ocr=[item for item in ocr if isinstance(item, dict)],
        templates=[item for item in templates if isinstance(item, dict)],
        perception=perception,
        path=path,
        sha256=sha256,
        captured_at=_now_iso(),
    )


def _best_ocr_match(probe: Probe, text: str) -> dict[str, Any] | None:
    wanted = _normalized(text)
    candidates = [
        item for item in probe.ocr
        if _normalized(str(item.get("text") or "")) == wanted
        and float(item.get("score", 0.0)) >= MIN_TEXT_SCORE
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: float(item.get("score", 0.0)))


def _best_phone_template(probe: Probe) -> dict[str, Any] | None:
    candidates = [
        item for item in probe.templates
        if str(item.get("template_id") or "").startswith(PHONE_TEMPLATE_PREFIX)
        and float(item.get("score", 0.0)) >= MIN_TEMPLATE_SCORE
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: float(item.get("score", 0.0)))


def _rect_center(rect: Any) -> tuple[int, int] | None:
    if not isinstance(rect, (list, tuple)) or len(rect) < 4:
        return None
    try:
        x, y, w, h = (int(round(float(value))) for value in rect[:4])
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x + w // 2, y + h // 2


def _is_forbidden_target(text: str) -> bool:
    normalized = _normalized(text)
    return any(term in normalized for term in FORBIDDEN_ACTION_TERMS)


def _mail_list_point(probe: Probe) -> tuple[int, int]:
    """邮件列表区域（左栏）中心；滚轮必须落在列表上才会滚动列表。"""
    width = int(probe.perception.get("width") or 1920)
    height = int(probe.perception.get("height") or 1080)
    return round(width * 0.16), round(height * 0.5)


def _mail_icon_point(probe: Probe) -> tuple[int, int]:
    """手机菜单右侧栏邮件图标（无文字）的坐标；按 1920x1080 实测比例换算。"""
    width = int(probe.perception.get("width") or 1920)
    height = int(probe.perception.get("height") or 1080)
    x = width - max(24, width // 32)
    y = round(height * 0.252)
    return x, y


def plan_action(probe: Probe) -> dict[str, Any]:
    """根据当前状态给出下一个白名单动作；不执行。"""
    if probe.kind == MAIL:
        return {"name": "capture", "reason": "已在邮件页，进入感知门禁采帧"}
    if probe.kind == DANGER:
        return {"name": "stop", "reason": "出现禁止界面文本"}
    if probe.kind == UNKNOWN:
        return {"name": "stop", "reason": f"未知界面：{probe.screen_id or 'unknown'}"}
    if probe.kind == PHONE_MENU:
        item = _best_ocr_match(probe, MAIL_TAB_TEXT)
        center = _rect_center(item.get("rect")) if item else None
        if item is not None and center is not None:
            if _is_forbidden_target(str(item.get("text") or "")):
                return {"name": "stop", "reason": "拒绝点击禁止语义控件"}
            return {
                "name": "click_mail_tab",
                "x": center[0], "y": center[1], "reason": "点击 OCR 全词「邮件」",
            }
        x, y = _mail_icon_point(probe)
        return {
            "name": "click_mail_sidebar",
            "x": x, "y": y,
            "reason": "点击手机菜单右侧栏邮件图标（图标无文字，按实测布局）",
        }
    if probe.kind in WORLD_KINDS:
        template = _best_phone_template(probe)
        center = _rect_center(template.get("rect")) if template else None
        if template is not None and center is not None:
            # 模板框可能比图标本体偏上（通知角标被算进框内），点击框内下三分之一更稳。
            click_y = center[1] + max(1, int(template["rect"][3]) // 4)
            return {
                "name": "click_phone_template",
                "x": center[0], "y": click_y,
                "reason": f"点击手机图标模板 {template.get('template_id')}",
            }
        return {"name": "press_escape", "reason": "世界/对话界面按 Esc 打开手机菜单"}
    return {"name": "stop", "reason": f"不允许的起始界面：{probe.kind}"}


class SessionStopped(RuntimeError):
    """本轮必须 fail-closed 停止。"""

    def __init__(self, reason: str, *, kind: str = "stopped") -> None:
        super().__init__(reason)
        self.reason = reason
        self.kind = kind


class InputRefused(SessionStopped):
    def __init__(self, reason: str) -> None:
        super().__init__(reason, kind="refused")


@dataclass
class SessionDeps:
    probe: Callable[[], Probe]
    act: Callable[[dict[str, Any], str], dict[str, Any]]
    capture_frames: Callable[[int], list[dict[str, Any]]]
    stop_requested: Callable[[], bool] = lambda: False
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    release_all: Callable[[], None] = lambda: None
    close: Callable[[], None] = lambda: None
    guard_ready: Callable[[], tuple[bool, str]] = lambda: (True, "")
    environment: dict[str, Any] = field(default_factory=dict)
    input_backend: str = "none"
    controller_created: bool = False
    authorization_path: str = ""
    window: dict[str, Any] = field(default_factory=dict)


class MailSession:
    def __init__(
        self,
        out_dir: Path,
        deps: SessionDeps,
        *,
        execute: bool,
        session_label: str,
        scrolls: int,
        frames: int,
        max_clicks: int,
        max_scrolls: int,
        timeout: float,
    ) -> None:
        self.out_dir = out_dir
        self.deps = deps
        self.execute = execute
        self.session_label = session_label
        self.scrolls = scrolls
        self.frames = frames
        self.max_clicks = max_clicks
        self.max_scrolls = max_scrolls
        self.timeout = timeout
        self.deadline = deps.clock() + timeout
        self.report: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "mode": "bounded_real_mail_capture",
            "session_label": session_label,
            "execute": execute,
            "dry_run": not execute,
            "started_at": _now_iso(),
            "limits": {
                "max_clicks": max_clicks,
                "max_scrolls": max_scrolls,
                "timeout_seconds": timeout,
                "scrolls_requested": scrolls,
                "frames_requested": frames,
            },
            "authorization_path": deps.authorization_path,
            "window": deps.window,
            "input_backend": deps.input_backend,
            "input_controller_created": deps.controller_created,
            "keyboard_mouse_input_sent": False,
            "probes": [],
            "steps": [],
            "counters": {"clicks": 0, "scrolls": 0, "escapes": 0},
            "navigation": {"status": "not_started"},
            "capture": {"attempted": 0, "accepted": 0, "frames": [], "rejected": []},
            "captured": False,
            "stop_reason": "",
            "error": "",
            "exit_code": 1,
        }
        self.log_path = out_dir / "capture_log.jsonl"
        self.probes_dir = out_dir / "probes"
        self.last_probe: Probe | None = None
        self.known_keys: set[str] = set()
        self.actions_sent = 0

    # -- 日志 -- #
    def _log(self, event: dict[str, Any]) -> None:
        payload = {"at": _now_iso(), **event}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def _check(self) -> None:
        if self.deps.stop_requested():
            raise SessionStopped("收到停止请求（F12/热键/守卫）", kind="cancelled")
        if self.deps.clock() > self.deadline:
            raise SessionStopped("超时", kind="timeout")

    # -- 只读感知 -- #
    def probe(self) -> Probe:
        self._check()
        result = self.deps.probe()
        self._check()
        self.last_probe = result
        key = f"{result.sha256}:{result.kind}"
        if key in self.known_keys:
            return result
        self.known_keys.add(key)
        entry = result.to_dict()
        self.report["probes"].append(entry)
        self._log({"event": "probe", **entry})
        return result

    def _wait_for(self, kinds: set[str], timeout: float) -> Probe:
        deadline = min(self.deadline, self.deps.clock() + timeout)
        while True:
            current = self.probe()
            if current.kind in kinds or current.kind in (DANGER, UNKNOWN):
                return current
            if self.deps.clock() >= deadline:
                return current
            self.deps.sleep(0.8)

    # -- 动作 -- #
    def _act(
        self,
        spec: dict[str, Any],
        before: str,
        *,
        post_kinds: set[str] | None = None,
        post_timeout: float = 8.0,
    ) -> Probe:
        self._check()
        name = str(spec.get("name") or "")
        if name in ("click_phone_template", "click_mail_tab", "click_mail_sidebar"):
            if self.report["counters"]["clicks"] >= self.max_clicks:
                raise SessionStopped("达到点击上限", kind="limit")
            self.report["counters"]["clicks"] += 1
        elif name == "press_escape":
            if self.report["counters"]["escapes"] >= 2:
                raise SessionStopped("达到 Esc 上限", kind="limit")
            self.report["counters"]["escapes"] += 1
        elif name == "scroll":
            if self.report["counters"]["scrolls"] >= self.max_scrolls:
                raise SessionStopped("达到滚动上限", kind="limit")
            self.report["counters"]["scrolls"] += 1
        else:
            raise SessionStopped(f"非白名单动作：{name}", kind="refused")

        step: dict[str, Any] = {
            "step": len(self.report["steps"]) + 1,
            "action": name,
            "reason": str(spec.get("reason") or ""),
            "coordinates": [spec.get("x"), spec.get("y")]
            if spec.get("x") is not None else None,
            "before": before,
            "at": _now_iso(),
            "ok": False,
            "after": "",
            "screen_id": "",
            "kind": "",
        }
        try:
            outcome = self.deps.act(spec, before)
        except SessionStopped:
            step["error"] = "stopped before action completed"
            self.report["steps"].append(step)
            self._log({"event": "action", **step})
            raise
        except Exception as exc:  # noqa: BLE001
            step["error"] = f"{type(exc).__name__}: {exc}"
            self.report["steps"].append(step)
            self._log({"event": "action", **step})
            raise SessionStopped(step["error"], kind="error") from exc

        step["ok"] = outcome.get("ok") is True
        step["sent"] = outcome.get("sent") is True
        if step["sent"]:
            self.actions_sent += 1
            self.report["keyboard_mouse_input_sent"] = True
        if not step["ok"]:
            step["error"] = str(outcome.get("error") or "动作失败")
            self.report["steps"].append(step)
            self._log({"event": "action", **step})
            raise SessionStopped(step["error"], kind="error")

        if post_kinds is None:
            post_kinds = {PHONE_MENU, MAIL} if name != "scroll" else {MAIL}
        # 菜单/页面有开启动画：先给 1.2s 稳定时间再抓后置证据，避免拍到过渡帧。
        self.deps.sleep(1.2)
        post = self._wait_for(post_kinds, post_timeout)
        step["after"] = post.path
        step["screen_id"] = post.screen_id
        step["kind"] = post.kind
        step["after_sha256"] = post.sha256
        self.report["steps"].append(step)
        self._log({"event": "action", **step})
        return post

    # -- 导航 -- #
    def _open_phone_menu(self, start: Probe) -> Probe:
        """Esc 优先；失败后点手机模板（main_menu 先点后 Esc）。最多 3 次进入动作。"""
        current = start
        escape_used = False
        click_attempts = 0
        entry_kinds = set(WORLD_KINDS) | {PHONE_MENU}
        for _ in range(3):
            if current.kind == PHONE_MENU:
                return current
            if current.kind in (DANGER, UNKNOWN):
                raise SessionStopped(
                    f"打开手机菜单时出现不可用界面：{current.kind}", kind="blocked"
                )
            if current.kind not in WORLD_KINDS:
                break
            template = _best_phone_template(current)
            if not escape_used and (current.kind != "main_menu" or template is None):
                plan = {"name": "press_escape", "reason": "Esc 关闭对话/打开手机菜单"}
            elif template is not None and click_attempts < 2:
                center = _rect_center(template.get("rect"))
                if center is None:
                    break
                click_attempts += 1
                plan = {
                    "name": "click_phone_template",
                    "x": center[0],
                    "y": center[1] + max(1, int(template["rect"][3]) // 4),
                    "reason": f"点击手机图标模板 {template.get('template_id')}",
                }
            elif not escape_used:
                plan = {"name": "press_escape", "reason": "Esc 打开手机菜单（备用）"}
            else:
                break
            escape_used = escape_used or plan["name"] == "press_escape"
            current = self._act(plan, current.path, post_kinds=entry_kinds, post_timeout=6.0)
            if current.kind == PHONE_MENU:
                return current
        if current.kind == PHONE_MENU:
            return current
        raise SessionStopped(
            f"后置条件失败：期望 {PHONE_MENU}，实际 {current.kind or current.screen_id}",
            kind="postcondition",
        )

    def _open_mail(self, current: Probe) -> Probe:
        plan = plan_action(current)
        if plan["name"] not in ("click_mail_tab", "click_mail_sidebar"):
            raise SessionStopped(str(plan.get("reason") or "无法进入邮件页"), kind="blocked")
        after = self._act(plan, current.path)
        if after.kind == MAIL:
            return after
        retry = plan_action(after)
        if retry["name"] not in ("click_mail_tab", "click_mail_sidebar"):
            raise SessionStopped(
                f"后置条件失败：期望 {MAIL}，实际 {after.kind or after.screen_id}",
                kind="postcondition",
            )
        after = self._act(retry, after.path)
        if after.kind != MAIL:
            raise SessionStopped(
                f"后置条件失败：期望 {MAIL}，实际 {after.kind or after.screen_id}",
                kind="postcondition",
            )
        return after

    def _navigate(self) -> Probe:
        current = self.probe()
        start_kind = current.kind
        self.report["navigation"] = {
            "status": "in_progress",
            "start_kind": start_kind,
            "start_screen_id": current.screen_id,
        }
        if start_kind == DANGER:
            raise SessionStopped("起始界面出现禁止文本", kind="blocked")
        if start_kind == UNKNOWN:
            raise SessionStopped(
                f"起始界面未知，拒绝盲点：{current.screen_id or 'unknown'}", kind="blocked"
            )
        if start_kind not in ALLOWED_START:
            raise SessionStopped(f"不允许的起始界面：{start_kind}", kind="blocked")
        if start_kind == MAIL:
            self.report["navigation"].update({
                "status": "arrived",
                "final_kind": current.kind,
                "final_screen_id": current.screen_id,
            })
            return current
        if start_kind in WORLD_KINDS:
            current = self._open_phone_menu(current)
        current = self._open_mail(current)
        self.report["navigation"]["status"] = "arrived"
        self.report["navigation"]["final_kind"] = current.kind
        self.report["navigation"]["final_screen_id"] = current.screen_id
        return current

    def _scroll_for_second_group(self, current: Probe) -> Probe:
        for index in range(max(0, self.scrolls)):
            x, y = _mail_list_point(current)
            spec = {
                "name": "scroll",
                "amount": -3,
                "x": x,
                "y": y,
                "reason": f"滚动邮件列表第 {index + 1} 格（形成第二组视觉差异）",
            }
            current = self._act(spec, current.path)
            if current.kind != MAIL:
                raise SessionStopped(
                    f"滚动后不在邮件页：{current.kind or current.screen_id}",
                    kind="postcondition",
                )
        return current

    def _capture(self) -> list[dict[str, Any]]:
        results = self.deps.capture_frames(self.frames) or []
        accepted: list[dict[str, Any]] = []
        for item in results:
            report = item if isinstance(item, dict) else {}
            entry = {
                "captured": report.get("captured") is True,
                "stop_reason": report.get("stop_reason"),
                "report_path": report.get("report_path"),
                "capture": report.get("capture"),
                "attempt_count": len(report.get("attempts") or []),
            }
            self.report["capture"]["attempted"] += 1
            if entry["captured"] and isinstance(entry.get("capture"), dict):
                accepted.append(entry)
                self.report["capture"]["frames"].append(entry)
            else:
                self.report["capture"]["rejected"].append(entry)
            self._log({"event": "capture", **entry})
        self.report["capture"]["accepted"] = len(accepted)
        if not results or not accepted:
            raise SessionStopped(
                "感知门禁未接受任何邮件帧（不绕过 admission gate）", kind="admission"
            )
        self.report["captured"] = True
        return accepted

    # -- 主流程 -- #
    def run(self) -> tuple[dict[str, Any], int]:
        try:
            self._log({"event": "session_start", "session_label": self.session_label,
                       "execute": self.execute, "timeout": self.timeout})
            if self.execute:
                ready, why = self.deps.guard_ready()
                if not ready:
                    raise InputRefused(f"人类在场守卫未就绪，拒绝发送输入：{why}")
            start = self._navigate()
            current = start
            if self.scrolls:
                current = self._scroll_for_second_group(current)
            self._capture()
            self.report["exit_code"] = 0
            self.report["stop_reason"] = "completed"
        except SessionStopped as exc:
            self.report.update({
                "stop_reason": exc.kind,
                "error": exc.reason,
                "exit_code": 0 if exc.kind == "dry_run" else 1,
            })
            if self.report["navigation"].get("status") == "in_progress":
                self.report["navigation"]["status"] = "failed"
        except Exception as exc:  # noqa: BLE001
            self.report.update({
                "stop_reason": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "exit_code": 1,
            })
        finally:
            try:
                self.deps.release_all()
            except Exception:  # noqa: BLE001
                pass
            self.report["finished_at"] = _now_iso()
            self.report["session_report_path"] = str(self.out_dir / "session_report.json")
            _write_json(self.out_dir / "session_report.json", self.report)
            self._write_manifest_draft()
            self._log({"event": "session_end", "stop_reason": self.report["stop_reason"],
                       "error": self.report["error"], "exit_code": self.report["exit_code"]})
            try:
                self.deps.close()
            except Exception:  # noqa: BLE001
                pass
        return self.report, int(self.report["exit_code"])

    def _write_manifest_draft(self) -> None:
        summary = self.report["capture"]
        frames = []
        for entry in summary.get("frames") or []:
            capture = entry.get("capture") or {}
            frames.append({
                "path": capture.get("path"),
                "label": capture.get("label"),
                "captured_at": capture.get("captured_at"),
                "sha256": capture.get("sha256"),
                "width": capture.get("width"),
                "height": capture.get("height"),
                "source_kind": capture.get("source_kind"),
                "admission": "accepted",
            })
        draft = {
            "schema_version": SCHEMA_VERSION,
            "status": "pending_blind_review",
            "session_label": self.session_label,
            "suggested_batch_id": f"mail_{datetime.now(timezone.utc):%Y%m%d}_{self.session_label}",
            "material_type": "real",
            "capture_type": "screenshot",
            "collected_at": self.report["started_at"],
            "game_version": (self.deps.environment or {}).get("game_version", ""),
            "environment": self.deps.environment,
            "source": {
                "collector": "scripts/capture_real_mail_batch.py",
                "method": "window_capture",
                "task_intent": MAIL,
                "input_backend": self.deps.input_backend,
                "input_controller_created": self.deps.controller_created,
                "keyboard_mouse_input_sent": self.actions_sent > 0,
                "authorization": self.deps.authorization_path,
            },
            "license": "user-provided-local-only",
            "privacy": "contains_account_info",
            "upload_allowed": False,
            "user_attested_real": True,
            "annotators": [],
            "disagreements": [],
            "frames": frames,
            "rejected": [entry.get("report_path") for entry in summary.get("rejected") or []],
        }
        path = self.out_dir / "manifest_draft.json"
        _write_json(path, draft)
        self.report["manifest_draft_path"] = str(path)


def dry_run_plan(probe: Probe, *, scrolls: int, frames: int) -> dict[str, Any]:
    plan = plan_action(probe)
    steps: list[dict[str, Any]] = []
    kind = probe.kind
    if kind == PHONE_MENU:
        steps.append(plan)
    elif kind in WORLD_KINDS:
        steps.append({"name": "press_escape", "reason": "Esc 关闭对话/打开手机菜单"})
        steps.append({"name": "click_mail_tab", "reason": "点击 OCR 全词「邮件」"})
    elif kind == MAIL:
        pass
    for index in range(max(0, scrolls)):
        steps.append({"name": "scroll", "amount": -3, "reason": f"滚动邮件列表第 {index + 1} 格"})
    steps.append({"name": "capture", "frames": frames, "reason": "感知门禁采帧 ×N"})
    return {
        "plan": steps,
        "would_send_input": any(
            step["name"] in {"click_phone_template", "click_mail_tab", "press_escape", "scroll"}
            for step in steps
        ),
        "controller_created": False,
        "keyboard_mouse_input_sent": False,
    }


def run_session(
    out_dir: str | Path,
    *,
    execute: bool = False,
    session_label: str = "a",
    scrolls: int = 0,
    frames: int = 3,
    max_clicks: int = 8,
    max_scrolls: int = 2,
    timeout: float = 600.0,
    deps: SessionDeps | None = None,
    cfg: Any | None = None,
    input_backend: str = "win32",
) -> tuple[dict[str, Any], int]:
    if frames < 1:
        raise ValueError("frames 必须为正整数")
    if scrolls < 0:
        raise ValueError("scrolls 不能为负数")
    if max_clicks < 1 or max_scrolls < 0:
        raise ValueError("动作上限无效")
    if timeout <= 0:
        raise ValueError("timeout 必须为正数")
    directory = Path(out_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    if deps is None:
        deps = build_real_deps(
            directory,
            execute=execute,
            input_backend=input_backend,
            timeout=timeout,
            cfg=cfg,
        )
    runner = MailSession(
        directory,
        deps,
        execute=execute,
        session_label=session_label,
        scrolls=scrolls,
        frames=frames,
        max_clicks=max_clicks,
        max_scrolls=max_scrolls,
        timeout=timeout,
    )
    return runner.run()


# --------------------------------------------------------------------------- #
# 真实组件装配（只在显式执行或真机 dry-run 时导入重型依赖）
# --------------------------------------------------------------------------- #
class RealProbe:
    def __init__(self, capture: Any, cfg: Any, out_dir: Path) -> None:
        self.capture = capture
        self.cfg = cfg
        self.dir = out_dir / "probes"
        self.index = 0

    def __call__(self) -> Probe:
        from scripts.capture_real_frame import encode_frame
        from scripts.capture_real_target import _perceive

        if not self.capture.focus():
            raise InputRefused("无法把游戏窗口切到前台，拒绝继续")
        image = self.capture.grab()
        png, _width, _height = encode_frame(image)
        digest = hashlib.sha256(png).hexdigest()
        self.index += 1
        path = self.dir / f"probe_{self.index:03d}_{digest[:10]}.png"
        self.dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        perception = _perceive(self.cfg, path)
        return make_probe(perception, str(path), digest)


class RealInput:
    def __init__(
        self,
        capture: Any,
        controller: Any,
        guard: Any,
        hotkey: Any,
        stop_event: Any,
    ) -> None:
        self.capture = capture
        self.controller = controller
        self.guard = guard
        self.hotkey = hotkey
        self.stop_event = stop_event

    def _foreground(self) -> None:
        if not self.capture.focus():
            raise InputRefused("游戏窗口不在前台，拒绝发送输入")

    def __call__(self, spec: dict[str, Any], before: str) -> dict[str, Any]:
        from astralpilot.core.types import Action, ActionKind, Frame

        ok, why = self.guard.can_act()
        if not ok:
            raise InputRefused(f"守卫拒绝发送输入：{why}")
        if self.hotkey is not None and self.hotkey.should_stop:
            raise SessionStopped("F12 急停", kind="cancelled")
        if self.stop_event is not None and self.stop_event.is_set():
            raise SessionStopped("收到停止请求", kind="cancelled")
        self._foreground()
        image = self.capture.grab()
        client = getattr(self.capture.window, "client", (0, 0, 0, 0))
        frame = Frame(image)
        self.controller.bind_frame(frame, origin=(int(client[0]), int(client[1])))
        name = str(spec["name"])
        reason = str(spec.get("reason") or "")
        if name in {"click_phone_template", "click_mail_tab", "click_mail_sidebar"}:
            action = Action.click(int(spec["x"]), int(spec["y"]), reason)
        elif name == "press_escape":
            action = Action.press("esc", reason)
        elif name == "scroll":
            x, y = int(spec.get("x", 960)), int(spec.get("y", 540))
            device_x, device_y = self.controller.to_device(x, y)
            self.controller.move_to(device_x, device_y, precise=True)
            action = Action(ActionKind.SCROLL, x=x, y=y,
                            amount=int(spec.get("amount", -3)), reason=reason)
        else:
            raise InputRefused(f"非白名单动作：{name}")
        result = self.controller.send(action)
        if not result.ok:
            return {"ok": False, "sent": result.delivered, "error": str(result.error)}
        return {"ok": True, "sent": result.delivered}


def build_real_deps(
    out_dir: Path,
    *,
    execute: bool,
    input_backend: str,
    timeout: float,
    cfg: Any | None = None,
) -> SessionDeps:
    import threading

    from astralpilot.action.guard import HumanPresenceGuard
    from astralpilot.action.hotkey import HotkeyListener
    from astralpilot.capture.window import WindowCapture
    from astralpilot.core.config import Config
    from scripts.capture_real_target import capture_target

    resolved_cfg = cfg or Config.load()
    capture = WindowCapture(backend="auto", background=False)
    capture.open()
    if not capture.focus():
        capture.close()
        raise InputRefused("游戏窗口未找到或无法聚焦")
    hwnd = int(getattr(capture, "hwnd", 0) or 0)
    window = {
        "hwnd": hwnd,
        "title": str(getattr(getattr(capture, "window", None), "title", "") or ""),
        "class_name": str(getattr(getattr(capture, "window", None), "class_name", "") or ""),
        "client": list(getattr(getattr(capture, "window", None), "client", ()) or ()),
    }
    env: dict[str, Any] = {}
    env_path = out_dir.parent / "environment.json"
    if env_path.is_file():
        try:
            env = json.loads(env_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            env = {}
    probe = RealProbe(capture, resolved_cfg, out_dir)
    controller = None
    guard = None
    hotkey = None
    stop_event = None
    act = None
    if execute:
        stop_event = threading.Event()
        guard = HumanPresenceGuard(
            grace_seconds=float(resolved_cfg.get("safety.guard_grace_seconds", 2.5)),
            require_foreground=True,
            on_human=lambda: stop_event.set(),
        )
        guard.bind_target(hwnd)
        if not guard.start():
            capture.close()
            raise InputRefused("人类在场守卫启动失败")
        if input_backend == "directinput":
            from astralpilot.action.win32ctl import DirectInputController

            controller = DirectInputController(require_foreground=True)
        else:
            from astralpilot.action.win32ctl import Win32Controller

            controller = Win32Controller(require_foreground=True)
        controller.open()
        hotkey = HotkeyListener(
            on_stop=lambda: (controller.request_stop(), stop_event.set()),
        )
        hotkey.start()
        act = RealInput(capture, controller, guard, hotkey, stop_event)

    def capture_frames(count: int) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for index in range(count):
            report, code = capture_target(
                out_dir / f"target_{index + 1:02d}",
                label=MAIL,
                max_attempts=2,
                interval_seconds=0.4,
                static_frame_limit=2,
                background=False,
                cfg=resolved_cfg,
            )
            report = dict(report)
            report["exit_code"] = code
            results.append(report)
        return results

    def release_all() -> None:
        if guard is not None:
            guard.stop()
        if hotkey is not None:
            hotkey.stop()
        if controller is not None:
            controller.release_all()

    def close() -> None:
        if controller is not None:
            try:
                controller.close()
            except Exception:  # noqa: BLE001
                pass
        capture.close()

    return SessionDeps(
        probe=probe,
        act=act if act is not None else (lambda spec, before: {"ok": False, "sent": False,
                                                               "error": "dry-run 不允许动作"}),
        capture_frames=capture_frames,
        stop_requested=(lambda: stop_event.is_set()) if stop_event is not None else (lambda: False),
        release_all=release_all,
        close=close,
        guard_ready=(
            (lambda: guard.can_act())
            if guard is not None else (lambda: (False, "未创建守卫"))
        ),
        environment=env,
        input_backend=input_backend if execute else "none",
        controller_created=controller is not None,
        authorization_path=str((out_dir.parent / "authorization.json")),
        window=window,
    )


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="有界真实邮件批次采集；默认 dry-run，不创建输入控制器",
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--session-label", default="a")
    parser.add_argument("--scrolls", type=int, default=0,
                        help="进入邮件页后滚动的格数（第二组采集建议 2–3）")
    parser.add_argument("--frames", type=int, default=3)
    parser.add_argument("--max-actions", type=int, default=8)
    parser.add_argument("--max-scrolls", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--input-backend", choices=("win32", "directinput"), default="win32")
    parser.add_argument("--execute", action="store_true",
                        help="显式允许发送真实键鼠输入；缺省只做 dry-run")
    args = parser.parse_args(argv)

    if not args.execute:
        out_dir = Path(args.out).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            deps = build_real_deps(
                out_dir, execute=False, input_backend="win32", timeout=args.timeout,
            )
        except Exception as exc:  # noqa: BLE001
            report = {
                "schema_version": SCHEMA_VERSION,
                "mode": "bounded_real_mail_capture",
                "dry_run": True,
                "input_controller_created": False,
                "keyboard_mouse_input_sent": False,
                "feasible": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
            _write_json(out_dir / "dry_run_plan.json", report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        try:
            probe = deps.probe()
        finally:
            deps.close()
        plan = dry_run_plan(probe, scrolls=args.scrolls, frames=args.frames)
        report = {
            "schema_version": SCHEMA_VERSION,
            "mode": "bounded_real_mail_capture",
            "dry_run": True,
            "session_label": args.session_label,
            "input_controller_created": False,
            "keyboard_mouse_input_sent": False,
            "window": deps.window,
            "start_kind": probe.kind,
            "start_screen_id": probe.screen_id,
            "start_confidence": probe.confidence,
            "start_known": probe.known,
            "start_texts": probe.texts,
            "start_frame": probe.path,
            **plan,
        }
        ok = probe.kind in ALLOWED_START and probe.kind != DANGER
        report["feasible"] = ok
        if not ok:
            report["error"] = f"起始界面不可用：{probe.kind}"
        path = out_dir / "dry_run_plan.json"
        _write_json(path, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    report, code = run_session(
        args.out,
        execute=True,
        session_label=args.session_label,
        scrolls=args.scrolls,
        frames=args.frames,
        max_clicks=args.max_actions,
        max_scrolls=args.max_scrolls,
        timeout=args.timeout,
        input_backend=args.input_backend,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())