"""拍一张：真实游戏窗口截图。

三种后端（自动降级，借鉴 ZZZ-OneDragon 的 BitBlt/PrintWindow/PIL 三策略）：
- `mss`：全屏/区域抓取，最快（3~8ms），但要求游戏在前台且不被遮挡；
- `printwindow`：Win32 PrintWindow(flag=2/3)，**支持后台与被遮挡**（借鉴 March7thAssistant）；
- `bitblt`：兼容老窗口。

安全边界：只读屏幕像素，不接触游戏进程内存。
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass

import numpy as np

from astralpilot.capture.base import CaptureSource
from astralpilot.core.exceptions import CaptureError, GameWindowNotFoundError
from astralpilot.core.logger import get_logger

log = get_logger("capture.win")

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom（屏幕坐标）
    client: tuple[int, int, int, int]  # left, top, right, bottom（屏幕坐标）
    class_name: str = ""
    dpi_scale: float = 1.0

    @property
    def client_size(self) -> tuple[int, int]:
        return self.client[2] - self.client[0], self.client[3] - self.client[1]


def set_dpi_awareness() -> None:
    """避免 DPI 虚拟化导致坐标错位（M7A 的 utils/dpi.configure_dpi_awareness 同思路）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def _matches_game_window(title: str, class_name: str, title_keywords: list[str], expected_class: str) -> bool:
    if not any(keyword.lower() in title.lower() for keyword in title_keywords):
        return False
    return not expected_class or class_name == expected_class


def find_game_window(
    title_keywords: list[str] | None = None,
    class_name: str = "UnityWndClass",
) -> WindowInfo | None:
    """按窗口标题关键字和类名查找游戏窗口，返回最大可见的那个。"""
    if user32 is None:
        return None
    title_keywords = title_keywords or ["崩坏：星穹铁道", "Honkai: Star Rail"]
    found: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lparam):  # noqa: ANN001
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            cbuf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cbuf, 256)
            cls = cbuf.value
            if not _matches_game_window(title, cls, title_keywords, class_name):
                return True
            r = ctypes.wintypes.RECT() if hasattr(ctypes, "wintypes") else None
            left = user32.GetWindowLongW(hwnd, 0)
            rect = (0, 0, 0, 0)
            try:
                import ctypes.wintypes as wt

                rr = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rr))
                rect = (rr.left, rr.top, rr.right, rr.bottom)
                cr = wt.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(cr))
                pt = wt.POINT(0, 0)
                user32.ClientToScreen(hwnd, ctypes.byref(pt))
                client = (pt.x, pt.y, pt.x + cr.right, pt.y + cr.bottom)
            except Exception:  # noqa: BLE001
                client = rect
            found.append(WindowInfo(hwnd=int(hwnd), title=title, rect=rect, client=client, class_name=cls,
                                    dpi_scale=_dpi_scale(hwnd)))
            _ = (r, left)
        except Exception as e:  # noqa: BLE001
            log.debug("枚举窗口失败: %s", e)
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return None
    found.sort(key=lambda w: (w.client_size[0] * w.client_size[1]), reverse=True)
    return found[0]


def _dpi_scale(hwnd: int) -> float:
    try:
        dc = user32.GetDC(hwnd)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 90)  # LOGPIXELSY
        user32.ReleaseDC(hwnd, dc)
        return float(dpi) / 96.0 if dpi else 1.0
    except Exception:  # noqa: BLE001
        return 1.0


def dib32_to_bgr(arr: np.ndarray) -> np.ndarray:
    """GetDIBits(BI_RGB, 32bpp) 的内存字节序是 B,G,R,A —— 取前 3 通道即已是 BGR。

    **这里曾经有 bug**：多做了一次 `[:, :, ::-1]`，把 BGR 翻成了 RGB。
    后果非常隐蔽：模板匹配走灰度、神经网络训练/推理两端"一致地错"，
    所以识别结果看起来是对的，但所有依赖色相的逻辑（小地图找黄色宝箱点、
    红色敌人点、HSV 颜色过滤）会静默失效，GUI 预览也会偏色。
    这正是"颜色和实际相反但结果却正确"的成因。抽成纯函数以便单元测试锁死。
    """
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError(f"DIB 数组形状非法: {arr.shape}")
    return np.ascontiguousarray(arr[:, :, :3])


def looks_like_channel_swap(a: np.ndarray, b: np.ndarray) -> bool:
    """判断两帧是否相差一次通道翻转（用于自动检测 BGR/RGB 混淆）。"""
    if a.shape != b.shape:
        h = min(a.shape[0], b.shape[0])
        w = min(a.shape[1], b.shape[1])
        a, b = a[:h, :w], b[:h, :w]
    af, bf = a.astype(np.int16), b.astype(np.int16)
    direct = float(np.abs(af - bf).mean())
    swapped = float(np.abs(af - bf[:, :, ::-1]).mean())
    return swapped < direct


def _frame_diff(a: np.ndarray, b: np.ndarray) -> float:
    """归一化平均绝对差（0=完全相同，1=完全不同）。"""
    if a.shape != b.shape:
        h = min(a.shape[0], b.shape[0])
        w = min(a.shape[1], b.shape[1])
        a, b = a[:h, :w], b[:h, :w]
    if a.size == 0:
        return 1.0
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean()) / 255.0


def is_foreground(hwnd: int) -> bool:
    return bool(user32) and int(user32.GetForegroundWindow()) == int(hwnd)


def is_iconic(hwnd: int) -> bool:
    """窗口是否最小化。最小化时 PrintWindow 只能拿到过期/空白内容，必须拒绝。"""
    return bool(user32) and bool(user32.IsIconic(hwnd))


def is_occluded(hwnd: int, samples: int = 5) -> bool:
    """客户区是否被别的窗口盖住。

    用 WindowFromPoint 在客户区采样若干点：若该点最上层的窗口既不是 hwnd
    也不是它的子窗口，说明游戏画面被遮挡 —— 此时 mss 拍到的是**别人的窗口**，
    必须改用 PrintWindow（它抓的是窗口自身内容，与遮挡无关）。
    这就是"游戏在后台仍能正确拿到游戏界面而不是其他界面"的关键。
    """
    if user32 is None:
        return False
    import ctypes.wintypes as wt

    try:
        cr = wt.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(cr))
        pt0 = wt.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt0))
        w, h = cr.right - cr.left, cr.bottom - cr.top
        if w <= 0 or h <= 0:
            return True
        pts = [(0.5, 0.5), (0.2, 0.2), (0.8, 0.2), (0.2, 0.8), (0.8, 0.8)][:samples]
        for fx, fy in pts:
            p = wt.POINT(int(pt0.x + w * fx), int(pt0.y + h * fy))
            top = user32.WindowFromPoint(p)
            if not top:
                continue
            if int(top) == int(hwnd):
                continue
            root = user32.GetAncestor(top, 2)  # GA_ROOT
            if int(root or 0) == int(hwnd):
                continue  # 是游戏自己的子窗口（如内嵌控件）
            return True
        return False
    except Exception as e:  # noqa: BLE001
        log.debug("遮挡检测失败: %s", e)
        return False


def choose_backend(foreground: bool, occluded: bool, iconic: bool,
                   pref: str = "auto") -> str:
    """逐帧决定截图后端（纯函数，便于单元测试）。

    - 最小化：没有可用后端，调用方应抛错等待，而不是把过期画面喂给识别层
    - 前台且未被遮挡：mss 最快（3~8ms）
    - 其余（后台/被遮挡）：PrintWindow(PW_RENDERFULLCONTENT)，抓窗口自身内容
    """
    if pref in ("mss", "printwindow"):
        return pref
    if iconic:
        return "none"
    if foreground and not occluded:
        return "mss"
    return "printwindow"


class WindowCapture(CaptureSource):
    """抓取游戏窗口客户区。"""

    name = "window"

    def __init__(
        self,
        title_keywords: list[str] | None = None,
        class_name: str = "UnityWndClass",
        background: bool = False,
        backend: str = "auto",
        region: tuple[int, int, int, int] | None = None,
        hwnd: int | None = None,
        verify_every: int = 0,
    ) -> None:
        self.title_keywords = title_keywords
        self.class_name = class_name
        self.background = background
        self.backend_pref = backend
        self.region = region
        self.hwnd = hwnd
        self.backend = ""
        self.window: WindowInfo | None = None
        self._mss = None
        self._opened = False
        #: 每 verify_every 帧做一次 mss/PrintWindow 交叉校验，抓"静默拍错窗口"
        self.verify_every = int(verify_every)
        self._grab_count = 0
        self.stats = {"frames": 0, "errors": 0, "reacquire": 0, "last_ms": 0.0,
                      "mss": 0, "printwindow": 0, "occluded": 0, "verify_mismatch": 0}

        # 本帧是否做过 mss ↔ PrintWindow 交叉校验、是否因不一致而重抓过。
        # 这两个标记会写进语料 manifest，让每帧自带来源证据。
        self.last_cross_checked = False
        self.last_regrabbed = False

    # ------------------------------------------------------------------ #
    def open(self) -> None:
        set_dpi_awareness()
        if self.hwnd is None:
            w = find_game_window(self.title_keywords, self.class_name)
            if w is None:
                raise GameWindowNotFoundError(
                    f"未找到游戏窗口（关键字={self.title_keywords}）。请先启动《崩坏：星穹铁道》。"
                )
            self.window = w
            self.hwnd = w.hwnd
        else:
            self.window = self._describe(self.hwnd)
        # mss 只在"前台且未遮挡"的快路径上使用，因此两种后端都要准备好
        try:
            import mss

            self._mss = mss.mss()
        except Exception as e:  # noqa: BLE001
            log.warning("mss 不可用，将只使用 PrintWindow: %s", e)
            self._mss = None
        self.backend = "printwindow" if (self.backend_pref == "printwindow" or self.background) \
            else "auto"
        self._opened = True
        log.info("窗口截图就绪 hwnd=%s title=%r mode=%s client=%s dpi=%.2f",
                 self.hwnd, self.window.title if self.window else "", self.backend,
                 self.window.client_size if self.window else None,
                 self.window.dpi_scale if self.window else 1.0)

    def _describe(self, hwnd: int) -> WindowInfo:
        import ctypes.wintypes as wt

        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        cbuf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cbuf, 256)
        rr = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rr))
        cr = wt.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(cr))
        pt = wt.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        return WindowInfo(hwnd=hwnd, title=buf.value, rect=(rr.left, rr.top, rr.right, rr.bottom),
                          client=(pt.x, pt.y, pt.x + cr.right, pt.y + cr.bottom),
                          class_name=cbuf.value, dpi_scale=_dpi_scale(hwnd))

    def refresh_window(self) -> bool:
        """窗口被移动/改变大小后重新获取信息。"""
        if self.hwnd is None:
            return False
        try:
            if not user32.IsWindow(self.hwnd):
                self.hwnd = None
                self.window = None
                w = find_game_window(self.title_keywords, self.class_name)
                if w is None:
                    raise GameWindowNotFoundError("游戏窗口已关闭且未能重新找到")
                self.hwnd, self.window = w.hwnd, w
                self.stats["reacquire"] += 1
            else:
                self.window = self._describe(self.hwnd)
            return True
        except GameWindowNotFoundError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("刷新窗口信息失败: %s", e)
            return False

    # ------------------------------------------------------------------ #
    def grab(self) -> np.ndarray:
        t0 = time.perf_counter()
        if not self._opened:
            raise CaptureError("WindowCapture 未 open()")
        if self.window is None or not self.refresh_window():
            raise CaptureError("窗口信息不可用")
        assert self.hwnd is not None

        self.last_cross_checked = False
        self.last_regrabbed = False
        fg = is_foreground(self.hwnd)
        iconic = is_iconic(self.hwnd)
        occluded = False if (iconic or fg is False and self.background) else is_occluded(self.hwnd)
        if occluded:
            self.stats["occluded"] += 1
        backend = choose_backend(fg, occluded, iconic, self.backend_pref)
        if backend == "none":
            raise CaptureError("游戏窗口已最小化：无法获取有效画面，等待恢复")
        if backend == "mss" and self._mss is None:
            backend = "printwindow"
        self.backend = backend

        try:
            img = self._grab_printwindow() if backend == "printwindow" else self._grab_mss()
        except Exception as e:  # noqa: BLE001
            self.stats["errors"] += 1
            if backend == "mss":
                log.warning("mss 抓取失败(%s)，本帧降级 PrintWindow", e)
                backend = "printwindow"
                img = self._grab_printwindow()
            else:
                raise CaptureError(f"截图失败: {type(e).__name__}: {e}") from e
        if img is None or img.size == 0:
            self.stats["errors"] += 1
            raise CaptureError("截图返回空帧")
        if self.region:
            x, y, w, h = self.region
            img = img[y : y + h, x : x + w]
        self.stats[backend] = self.stats.get(backend, 0) + 1
        self.stats["frames"] += 1
        self._grab_count += 1
        self.stats["last_ms"] = (time.perf_counter() - t0) * 1000

        # 交叉校验：确认"快路径"拍到的确实是游戏画面而不是盖在上面的窗口。
        # 不一致时**本帧必须重抓**：错窗帧一旦返回给调用方，就会被当成真实语料写进 manifest
        # （2026-11-30 就发生过一次：报告写着游戏窗口，像素却是别的程序）。
        if (self.verify_every and backend == "mss"
                and self._grab_count % self.verify_every == 0):
            mismatch = False
            self.last_cross_checked = True
            try:
                ref = self._grab_printwindow()
                if self.region:
                    x, y, w, h = self.region
                    ref = ref[y : y + h, x : x + w]
                mismatch = looks_like_channel_swap(img, ref) or _frame_diff(img, ref) > 0.18
            except Exception as e:  # noqa: BLE001
                log.debug("交叉校验失败: %s", e)
            if mismatch:
                self.stats["verify_mismatch"] += 1
                log.warning("mss 与 PrintWindow 画面不一致（diff 超阈值）——画面可能被别的窗口盖住；"
                            "本帧改用 PrintWindow 重抓，后续帧强制 PrintWindow")
                self.backend_pref = "printwindow"
                img = self._grab_printwindow()
                self.backend = "printwindow"
                self.last_regrabbed = True
        return img

    def _grab_mss(self) -> np.ndarray:
        assert self._mss is not None and self.window is not None
        left, top, right, bottom = self.window.client
        mon = {"left": int(left), "top": int(top),
               "width": max(1, int(right - left)), "height": max(1, int(bottom - top))}
        shot = self._mss.grab(mon)
        # mss.rgb 是打包的 RGB bytes，不是三维数组。
        rgb = np.frombuffer(shot.rgb, dtype=np.uint8)
        if shot.width <= 0 or shot.height <= 0 or rgb.size != shot.width * shot.height * 3:
            raise CaptureError(f"mss 返回非法帧 size={rgb.size} dimensions={shot.width}x{shot.height}")
        rgb = rgb.reshape(shot.height, shot.width, 3)
        return np.ascontiguousarray(rgb[:, :, ::-1])

    def _grab_printwindow(self) -> np.ndarray:
        import ctypes.wintypes as wt

        assert self.hwnd and self.window
        w, h = self.window.client_size
        if w <= 0 or h <= 0:
            raise CaptureError(f"客户区尺寸非法: {w}x{h}")
        hdc_screen = user32.GetDC(0)
        hdc_mem = ctypes.windll.gdi32.CreateCompatibleDC(hdc_screen)
        hbmp = ctypes.windll.gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
        try:
            ctypes.windll.gdi32.SelectObject(hdc_mem, hbmp)
            # PW_RENDERFULLCONTENT = 0x00000002（对 DirectX/Unity 窗口必需）
            ok = user32.PrintWindow(self.hwnd, hdc_mem, 2)
            if not ok:
                ok = user32.PrintWindow(self.hwnd, hdc_mem, 3)
            if not ok:
                log.debug("PrintWindow 返回失败，尝试 BitBlt")
                ctypes.windll.gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen,
                                           self.window.client[0], self.window.client[1], 0x00CC0020)
            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
                ]

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth, bmi.biHeight = w, -h
            bmi.biPlanes, bmi.biBitCount = 1, 32
            bmi.biCompression = 0
            buf = ctypes.create_string_buffer(w * h * 4)
            got = ctypes.windll.gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
            if not got:
                raise CaptureError("GetDIBits 失败")
            arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
            return dib32_to_bgr(arr)  # BI_RGB 32bpp 内存序即 B,G,R,A
        finally:
            ctypes.windll.gdi32.DeleteObject(hbmp)
            ctypes.windll.gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)

    # ------------------------------------------------------------------ #
    def close(self) -> None:
        self._opened = False
        if self._mss is not None:
            try:
                self._mss.close()
            except Exception:  # noqa: BLE001
                pass
            self._mss = None

    @property
    def client_origin(self) -> tuple[int, int]:
        """客户区在屏幕上的左上角；配置 ROI 时加上裁剪偏移。"""
        if not self.window:
            return (0, 0)
        x, y = self.window.client[:2]
        if self.region:
            x += int(self.region[0])
            y += int(self.region[1])
        return x, y

    def focus(self) -> bool:
        """把游戏窗口切到前台（前台输入模式需要）。"""
        if not self.hwnd or user32 is None:
            return False
        try:
            if user32.IsIconic(self.hwnd):
                user32.ShowWindow(self.hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(self.hwnd)
            time.sleep(0.15)
            return int(user32.GetForegroundWindow()) == int(self.hwnd)
        except Exception as e:  # noqa: BLE001
            log.warning("激活窗口失败: %s", e)
            return False
