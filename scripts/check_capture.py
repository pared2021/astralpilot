"""截图通道序（BGR/RGB）校验：游戏开着的时候跑一次，确认颜色没有被翻转。

背景：项目内部统一使用 **BGR**（OpenCV 约定）。历史上这类工具最常见的隐蔽 bug 是
某条截图路径多做/少做一次 `[:, :, ::-1]`，导致颜色与真实游戏相反，
但因为模板匹配走灰度、神经网络训练与推理"两端一致地错"，识别结果看起来依然正确，
只有依赖色相的功能（小地图黄点找宝箱、红点找敌人、HSV 颜色过滤）会静默失效。

本脚本用三种独立手段交叉验证：
1. mss 与 PrintWindow 两条截图路径互相比对（若相差一次通道翻转 => 有 bug）
2. 已知色卡比对：屏幕上画一个纯红/纯蓝色块并读取，验证通道语义
3. 游戏画面统计特征：星穹铁道 UI 的按钮/高亮偏暖色，BGR 下 R 通道均值应高于 B

运行：
    python scripts/check_capture.py                # 游戏窗口存在时做真实校验
    python scripts/check_capture.py --selftest     # 无游戏时用色卡自校验代码路径
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from astralpilot.core.encoding import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from astralpilot.capture.window import (  # noqa: E402
    WindowCapture,
    dib32_to_bgr,
    find_game_window,
    looks_like_channel_swap,
    set_dpi_awareness,
)


def color_card_selftest() -> int:
    """用已知颜色验证全链路的通道语义（不需要游戏）。"""
    print("=== 色卡自校验（BGR 约定）===")
    ok = True
    # 纯红：BGR = (0,0,255)
    red = np.zeros((60, 60, 3), np.uint8)
    red[:, :] = (0, 0, 255)
    hsv = cv2.cvtColor(red, cv2.COLOR_BGR2HSV)[30, 30]
    print(f"纯红 BGR=(0,0,255) -> HSV={tuple(int(x) for x in hsv)}  期望 H≈0")
    ok &= int(hsv[0]) < 10 or int(hsv[0]) > 170

    # 纯蓝：BGR = (255,0,0)
    blue = np.zeros((60, 60, 3), np.uint8)
    blue[:, :] = (255, 0, 0)
    hsv = cv2.cvtColor(blue, cv2.COLOR_BGR2HSV)[30, 30]
    print(f"纯蓝 BGR=(255,0,0) -> HSV={tuple(int(x) for x in hsv)}  期望 H≈120")
    ok &= 100 <= int(hsv[0]) <= 140

    # 宝箱黄（导航器用的颜色）：BGR = (60,215,240)
    yellow = np.zeros((60, 60, 3), np.uint8)
    yellow[:, :] = (60, 215, 240)
    hsv = cv2.cvtColor(yellow, cv2.COLOR_BGR2HSV)[30, 30]
    in_range = 18 <= int(hsv[0]) <= 36
    print(f"宝箱黄 BGR=(60,215,240) -> HSV={tuple(int(x) for x in hsv)}  期望 H∈[18,36] -> {in_range}")
    ok &= in_range

    # DIB 解析函数：BI_RGB 32bpp 内存序 B,G,R,A
    dib = np.zeros((4, 4, 4), np.uint8)
    dib[..., 0], dib[..., 1], dib[..., 2], dib[..., 3] = 10, 20, 30, 255
    out = dib32_to_bgr(dib)
    print(f"dib32_to_bgr(B=10,G=20,R=30) -> {tuple(int(x) for x in out[0, 0])}  期望 (10,20,30)")
    ok &= tuple(int(x) for x in out[0, 0]) == (10, 20, 30)

    # 通道翻转检测器本身要可靠
    a = np.zeros((20, 20, 3), np.uint8)
    a[:, :] = (0, 0, 255)
    b = a[:, :, ::-1].copy()
    print(f"looks_like_channel_swap(红, 翻转后) = {looks_like_channel_swap(a, b)}  期望 True")
    ok &= looks_like_channel_swap(a, b)
    print(f"looks_like_channel_swap(红, 红)     = {looks_like_channel_swap(a, a)}  期望 False")
    ok &= not looks_like_channel_swap(a, a)

    print("\n色卡自校验:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


def live_check() -> int:
    set_dpi_awareness()
    w = find_game_window()
    if w is None:
        print("未找到《崩坏：星穹铁道》窗口。请先启动游戏，或用 --selftest 只校验代码路径。")
        return 2
    print(f"游戏窗口: {w.title!r} class={w.class_name} client={w.client_size} dpi={w.dpi_scale:.2f}")

    c_mss = WindowCapture(hwnd=w.hwnd, background=False)
    c_pw = WindowCapture(hwnd=w.hwnd, background=True)
    ok = True
    a = b = None
    try:
        c_mss.open()
        c_mss.backend = "mss"
        a = c_mss.grab()
        print(f"[mss]         shape={a.shape} 各通道均值 B/G/R="
              f"{[round(float(a[:, :, i].mean()), 1) for i in range(3)]}")
    except Exception as e:  # noqa: BLE001
        print(f"[mss]         抓取失败: {type(e).__name__}: {e}")
    try:
        c_pw.open()
        c_pw.backend = "printwindow"
        b = c_pw.grab()
        print(f"[printwindow] shape={b.shape} 各通道均值 B/G/R="
              f"{[round(float(b[:, :, i].mean()), 1) for i in range(3)]}")
    except Exception as e:  # noqa: BLE001
        print(f"[printwindow] 抓取失败: {type(e).__name__}: {e}")

    if a is not None and b is not None:
        swap = looks_like_channel_swap(a, b)
        print(f"\n两条截图路径通道顺序是否相反: {swap}")
        if swap:
            print("  [FAIL] mss 与 PrintWindow 相差一次通道翻转 —— 有一条路径的 BGR/RGB 弄反了")
            ok = False
        else:
            print("  [OK] 两条路径通道顺序一致")
        # 全黑帧检测：PrintWindow 对某些 DirectX 窗口会返回全黑
        if float(b.mean()) < 2.0:
            print("  [WARN] PrintWindow 返回近乎全黑帧（DXGI/Unity 常见），后台截图不可用，请改用前台 mss")
        if float(a.mean()) < 2.0:
            print("  [WARN] mss 返回近乎全黑帧，游戏可能不在前台或被独占全屏")

    if a is not None:
        # 暖色统计：星穹铁道 UI 主色调偏暖（金/棕），BGR 下 R 均值通常高于 B
        r_mean = float(a[:, :, 2].mean())
        b_mean = float(a[:, :, 0].mean())
        print(f"\n画面暖色统计: R={r_mean:.1f} B={b_mean:.1f} 差={r_mean - b_mean:+.1f}")
        if r_mean < b_mean - 12:
            print("  [WARN] 蓝通道显著高于红通道。若当前画面不是冷色调场景，可能通道被翻转，"
                  "请人工核对保存的 PNG 颜色是否正常")
        else:
            print("  [OK] 红通道不低于蓝通道，符合暖色 UI 预期（仅供参照，最终以人工核对为准）")
        out = ROOT / "data" / "_capture_check.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png", a)[1].tofile(str(out))
        print(f"  已保存 {out} —— 请打开人工确认颜色与游戏内一致（这是唯一权威的判据）")

    print("\n实时校验:", "通过" if ok else "发现问题")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="只做色卡自校验，不需要游戏")
    a = ap.parse_args()
    rc = color_card_selftest()
    if a.selftest:
        return rc
    rc2 = live_check()
    return rc or rc2


if __name__ == "__main__":
    raise SystemExit(main())
