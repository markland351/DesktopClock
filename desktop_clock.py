"""桌面时钟 · NOMOS 极简腕表风格

界面参考 NOMOS Glashütte Tangente 表盘：银白圆形表盘、抛光钢圈、
细黑刻度与瘦长数字、蓝钢叶形指针、6 点位小秒盘，正文仅显示日期。
保留原有功能：整点语音报时、夜间免打扰、窗口置顶、透明度、拖动、右键菜单。
"""

import argparse
import ctypes
import ctypes.wintypes
from ctypes import wintypes
import json
import math
import os
import struct
import sys
import tempfile
import threading
import tkinter as tk
import traceback
import wave
from datetime import date, datetime, timedelta

import numpy as np
import pythoncom
import win32com.client
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

try:
    import winsound
except ImportError:  # 非 Windows 环境
    winsound = None

# 开启 Windows 高 DPI 感知，防止高分屏字体模糊
try:
    from ctypes import windll

    windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


# ---------------------------------------------------------------- 逐像素透明分层窗口
# 传统的 -transparentcolor 只能做单色抠图：表壳外缘的半透明像素会被与近黑色
# 键色混合，只保留精确键色透明，于是在圆形轮廓外留下一圈黑色毛刺。
# 这里改用 Win32 分层窗口（UpdateLayeredWindow + 32bpp BGRA 预乘 alpha），
# 边缘直接按真实透明度与桌面合成，从根本上消除黑边与阶梯锯齿。
class _WinBlendFunction(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _WinBitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _WinBitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _WinBitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


class LayeredSurface:
    """把带 alpha 的 PIL 图像直接作为分层窗口内容显示（Windows 专用）。"""

    _BlendFunction = _WinBlendFunction
    _BitmapInfoHeader = _WinBitmapInfoHeader
    _BitmapInfo = _WinBitmapInfo
    _HANDLE = ctypes.c_void_p
    _ULW_ALPHA = 0x00000002
    _AC_SRC_OVER = 0x00
    _AC_SRC_ALPHA = 0x01
    _GWL_EXSTYLE = -20
    _WS_EX_LAYERED = 0x00080000
    _GA_ROOT = 2

    def __init__(self, hwnd: int, width: int, height: int):
        self.u = ctypes.windll.user32
        self.g = ctypes.windll.gdi32
        H = self._HANDLE
        for fn in (self.u.GetDC, self.u.ReleaseDC, self.g.CreateCompatibleDC,
                   self.g.CreateDIBSection, self.g.SelectObject, self.g.DeleteObject,
                   self.g.DeleteDC):
            fn.restype = H
        self.u.GetDC.argtypes = [wintypes.HWND]
        self.u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self.g.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(self._BitmapInfo), wintypes.UINT,
            ctypes.POINTER(H), H, wintypes.DWORD,
        ]
        self.g.SelectObject.argtypes = [wintypes.HDC, H]
        self.g.DeleteObject.argtypes = [H]
        self.g.DeleteDC.argtypes = [wintypes.HDC]
        self.u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.u.GetAncestor.restype = wintypes.HWND
        self.u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.u.GetWindowLongW.restype = ctypes.c_long
        self.u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        self.u.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.POINTER(wintypes.SIZE),
            wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
            ctypes.POINTER(self._BlendFunction), wintypes.DWORD,
        ]

        # Tk 的 winfo_id() 是子窗口，分层属性必须设在最外层顶层窗口上
        self.hwnd = int(self.u.GetAncestor(hwnd, self._GA_ROOT)) or hwnd
        self.u.SetWindowLongW(
            self.hwnd, self._GWL_EXSTYLE,
            self.u.GetWindowLongW(self.hwnd, self._GWL_EXSTYLE) | self._WS_EX_LAYERED,
        )

        self.width, self.height = width, height
        self.hdc_screen = self.u.GetDC(0)
        self.hdc_mem = self.g.CreateCompatibleDC(self.hdc_screen)
        bmi = self._BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(self._BitmapInfoHeader)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height          # 顶向下 DIB，避免上下颠倒
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0           # BI_RGB
        self.bits = H()
        self.hbmp = self.g.CreateDIBSection(
            self.hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0
        )
        if not self.hbmp or not self.bits.value:
            raise RuntimeError("CreateDIBSection 失败")
        self.old_bmp = self.g.SelectObject(self.hdc_mem, self.hbmp)
        self._size = wintypes.SIZE(width, height)
        self._pt = wintypes.POINT(0, 0)
        self._bf = self._BlendFunction(self._AC_SRC_OVER, 0, 255, self._AC_SRC_ALPHA)

        # 复用缓冲区：避免每帧重新分配约 7MB 的 BGRA 数组与中间结果
        self._bgra = np.empty((height, width, 4), dtype=np.uint8)
        self._alpha = np.empty((height, width), dtype=np.uint16)
        self._tmp = np.empty((height, width), dtype=np.uint16)

    def update(self, rgba: Image.Image, opacity: float = 1.0):
        """把 RGBA 图像按预乘 alpha 写入 DIB 并更新分层窗口。"""
        if rgba.size != (self.width, self.height):
            rgba = rgba.resize((self.width, self.height), Image.LANCZOS)
        arr = np.asarray(rgba.convert("RGBA"), dtype=np.uint8)

        # 用整数完成“alpha 缩放 + 预乘”，不再每帧往返 float32。
        opacity = max(0.0, min(1.0, float(opacity)))
        scale = int(round(opacity * 256.0))
        np.multiply(arr[:, :, 3], scale, out=self._alpha, dtype=np.uint16)
        np.right_shift(self._alpha, 8, out=self._alpha)

        # BGRA = (B, G, R, A)，RGB 通道先乘 alpha 再除 255 四舍五入
        for src_channel, dst_channel in ((2, 0), (1, 1), (0, 2)):
            np.multiply(arr[:, :, src_channel], self._alpha, out=self._tmp, dtype=np.uint16)
            np.add(self._tmp, 127, out=self._tmp)
            np.floor_divide(self._tmp, 255, out=self._tmp)
            self._bgra[:, :, dst_channel] = self._tmp
        self._bgra[:, :, 3] = self._alpha

        ctypes.memmove(self.bits, self._bgra.ctypes.data, self.width * self.height * 4)
        return bool(self.u.UpdateLayeredWindow(
            self.hwnd, self.hdc_screen, None, ctypes.byref(self._size),
            self.hdc_mem, ctypes.byref(self._pt), 0, ctypes.byref(self._bf),
            self._ULW_ALPHA,
        ))

    def close(self):
        if getattr(self, "hdc_mem", None):
            try:
                self.g.SelectObject(self.hdc_mem, self.old_bmp)
                self.g.DeleteObject(self.hbmp)
                self.g.DeleteDC(self.hdc_mem)
                self.u.ReleaseDC(0, self.hdc_screen)
            except Exception:
                pass
            self.hdc_mem = None

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".win_desktop_clock.json")

# 当前 UI 缩放（按系统 DPI 在启动时确定；预览渲染默认为 1.0）
_UI_SCALE = 1.0


def _detect_ui_scale(root) -> float:
    """返回系统 DPI 对应的界面缩放倍数（96 DPI = 1.0）。"""
    dpi = 0
    try:
        hwnd = int(root.winfo_id())
        dpi = int(ctypes.windll.user32.GetDpiForWindow(hwnd))
    except Exception:
        dpi = 0
    if not dpi or dpi < 48:
        try:
            dpi = int(round(root.winfo_fpixels("1i")))
        except Exception:
            dpi = 96
    return max(1.0, min(2.0, dpi / 96.0))


ERROR_LOG_PATH = os.path.join(tempfile.gettempdir(), "desktop_clock_error.log")


def _write_error_log(e: BaseException, detail: str):
    try:
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {e!r}\n{detail}\n")
    except Exception:
        pass


def report_fatal_error(e: BaseException):
    """把异常写入 %TEMP% 日志，并用系统 MessageBox 提示用户（打包成 GUI 后没有控制台）。"""
    detail = traceback.format_exc()
    _write_error_log(e, detail)
    try:
        text = (
            "桌面时钟启动或运行失败。\n\n"
            f"{e}\n\n详细信息已写入日志：\n{ERROR_LOG_PATH}"
        )
        ctypes.windll.user32.MessageBoxW(0, text, "桌面时钟", 0x10)
    except Exception:
        try:
            sys.stderr.write(detail)
        except Exception:
            pass


# ---------------------------------------------------------------- 视觉参数
DIAL_W, DIAL_H = 320, 320   # 表盘逻辑尺寸（正圆部分）
SS = 4                   # 超采样倍数（抗锯齿）
CX, CY = DIAL_W / 2.0, DIAL_H / 2.0
CASE_R = 155.5           # 表壳外半径（与 assets/case_ring.png 的提取参数一致）
DIAL_R = 140.0           # 表盘半径

# 表冠（拨轮）装饰：表壳 3 点钟方向凸出的旋钮，整体画布需相应加宽
CROWN_W = 21.0           # 表冠向右凸出的逻辑宽度
CROWN_H = 49.0           # 表冠逻辑高度（竖直方向）
CROWN_R = 4.0            # 表冠圆角半径
W, H = DIAL_W + int(CROWN_W), DIAL_H   # 窗口/画布最终逻辑尺寸（加宽不加高）

# ---------------------------------------------------------------- 外部素材
# 表壳与表冠改用 sam.jpg 实物照片提取出的 PNG，不再程序化绘制。
# 素材放在外部 assets 目录，缺失时自动回退到程序化绘制。
_ASSET_DIRS = [
    os.environ.get("QW_CLOCK_ASSETS", ""),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets"),
    os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "assets"),
    getattr(sys, "_MEIPASS", "") and os.path.join(sys._MEIPASS, "assets"),
    os.path.join(os.getcwd(), "assets"),
]
_asset_cache = {}


def _find_asset(name: str) -> str:
    """在候选目录中查找素材文件，返回首个存在的完整路径。"""
    for d in _ASSET_DIRS:
        if not d:
            continue
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ""


def load_asset(name: str):
    """加载外部素材（成功结果缓存），不存在返回 None。"""
    if name in _asset_cache:
        return _asset_cache[name]
    img = None
    path = _find_asset(name)
    if path:
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            print(f"素材加载失败 {path}: {e}")
            img = None
    if img is not None:
        if name == "case_ring.png":
            img = _polish_case_ring(img)
        _asset_cache[name] = img
    return img


def _polish_case_ring(ring: Image.Image) -> Image.Image:
    """打磨实物表壳的外沿：修成完美圆形、提亮暗褐阴影并加一圈细高光。

    照片提取的外缘带有暗褐反光斑与轻微不规则边界，直接显示会显得轮廓发暗、
    不够圆润。这里只处理最外侧约 4 个逻辑像素，保留表圈中段原有的金属质感。
    """
    arr = np.asarray(ring.convert("RGBA"), dtype=np.float32)
    h, w, _ = arr.shape
    cx = cy = (w - 1) / 2.0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot(xx - cx, yy - cy)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx))
    alpha = arr[:, :, 3].copy()
    rgb = arr[:, :, :3].copy()

    # 0) 金色校准：以 sam.jpg 表壳金色分布为目标做分位映射，
    #    把素材偏灰暗的金色提亮、加饱和成照片中明亮的暖黄 K 金
    grade_knots = (
        ((0, 118, 158, 196, 223, 236, 255), (0, 143, 191, 226, 239, 246, 255)),
        ((0, 93, 133, 164, 189, 213, 255), (0, 109, 158, 185, 209, 223, 255)),
        ((0, 61, 85, 115, 145, 169, 255), (0, 50, 89, 121, 161, 183, 255)),
    )
    for ch, (src, dst) in enumerate(grade_knots):
        rgb[:, :, ch] = np.interp(rgb[:, :, ch], src, dst)

    # 1) 几何正圆外边界 + 亚像素羽化，消除照片抠图残留的毛边
    r_out = CASE_R * SS
    alpha *= np.clip((r_out + 0.4 - r) / 1.4, 0.0, 1.0)

    # 2) 外沿提亮：暗褐阴影平滑过渡为暖金，并按光源方向形成连续金属高光
    #    （光源在左上方，约 -135°）
    t = 0.5 + 0.5 * np.cos(np.radians(ang + 135.0))
    spec = 0.55 + 0.45 * t
    target = np.stack([
        214.0 + 40.0 * spec,
        176.0 + 52.0 * spec,
        104.0 + 62.0 * spec,
    ], axis=-1)
    lum = rgb.mean(axis=-1)
    darkness = np.clip((165.0 - lum) / 120.0, 0.0, 1.0)
    band = np.clip((r - (r_out - 16.0)) / 14.0, 0.0, 1.0)
    w_lift = np.clip(band * (0.28 + 0.70 * darkness), 0.0, 0.92)
    rgb = rgb * (1.0 - w_lift[..., None]) + target * w_lift[..., None]

    # 紧贴外缘内侧的细抛光高光线
    hi = np.exp(-((r - (r_out - 1.8)) / 1.3) ** 2) * (0.45 + 0.45 * t)
    hicol = np.array([252.0, 232.0, 172.0], dtype=np.float32)
    rgb = rgb * (1.0 - hi[..., None]) + hicol * hi[..., None]

    out = np.dstack([
        np.clip(rgb, 0, 255),
        np.clip(alpha, 0, 255),
    ]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _load_geometry():
    """读取素材落位信息 geometry.json（缺失返回 None）。"""
    if "geometry" in _asset_cache:
        return _asset_cache["geometry"]
    geo = None
    path = _find_asset("geometry.json")
    if path:
        try:
            with open(path, "r", encoding="utf-8") as f:
                geo = json.load(f)
        except Exception as e:
            print(f"geometry.json 读取失败: {e}")
            geo = None
    if geo is not None:
        _asset_cache["geometry"] = geo
    return geo


# 配色
COL_INK = (38, 38, 42)           # 刻度、数字、品牌主色

# NOMOS 式数字/品牌字体
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
FONT_FILES = {
    "num": "bahnschrift.ttf",
    "cjk": "msyh.ttc",
}

_font_cache = {}

# ---------------------------------------------------------------- 二十四节气
JIEQI_NAMES = [
    "小寒", "大寒", "立春", "雨水", "惊蛰", "春分", "清明", "谷雨",
    "立夏", "小满", "芒种", "夏至", "小暑", "大暑", "立秋", "处暑",
    "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至",
]
_jieqi_cache = {}
_JIEQI_C = [
    5.4055, 20.12, 4.6295, 19.4599, 6.3826, 21.4155, 5.59, 20.888,
    6.318, 21.86, 6.5, 22.2, 7.928, 23.65, 8.35, 23.95,
    8.44, 23.822, 9.098, 24.218, 8.218, 23.08, 7.9, 22.6,
]


def _solar_term_date(year: int, term_index: int) -> date:
    """按年份与节气序号（0=小寒...23=冬至）计算公历日期（天文近似公式，误差一般 ≤1 天）。"""
    d_coef = 0.2422
    c = _JIEQI_C[term_index]
    y = year % 100
    day = int(y * d_coef + c) - int(y / 4)
    month = term_index // 2 + 1
    return date(year, month, 1) + timedelta(days=day - 1)


def next_jieqi_info(today: date):
    """返回 (节气名称, 距今天数)；今天恰好是节气日时天数为 0。

    结果按日期缓存：表盘只在跨天时需要新的节气信息，没必要每帧重算 48 个日期。
    """
    cached = _jieqi_cache.get(today)
    if cached is not None:
        return cached
    candidates = []
    for y in (today.year, today.year + 1):
        for idx in range(24):
            d = _solar_term_date(y, idx)
            if d >= today:
                candidates.append((d, JIEQI_NAMES[idx]))
    candidates.sort(key=lambda item: item[0])
    target_date, name = candidates[0]
    result = (name, (target_date - today).days)
    if len(_jieqi_cache) >= 8:
        _jieqi_cache.clear()
    _jieqi_cache[today] = result
    return result


def font(kind: str, size: float, variation: str = None):
    """按类别和逻辑字号取字体（内部自动乘以超采样倍数）。"""
    key = (kind, round(size, 2), variation)
    if key in _font_cache:
        return _font_cache[key]
    path = os.path.join(FONT_DIR, FONT_FILES.get(kind, "segoeui.ttf"))
    px = max(6, int(round(size * SS)))
    try:
        f = ImageFont.truetype(path, px)
        if variation:
            try:
                f.set_variation_by_name(variation)
            except Exception:
                pass
    except Exception:
        f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def spaced_text_centered(draw, center, text, fnt, fill, spacing=0.0):
    """按字符逐个绘制带字距的文本，并按实际字形外框做视觉居中。"""
    if not text:
        return
    widths = [draw.textlength(ch, font=fnt) for ch in text]
    xs = []
    x = 0.0
    left = top = float("inf")
    right = bottom = float("-inf")
    for ch, w in zip(text, widths):
        bbox = draw.textbbox((x, 0), ch, font=fnt, anchor="ls")
        left = min(left, bbox[0])
        top = min(top, bbox[1])
        right = max(right, bbox[2])
        bottom = max(bottom, bbox[3])
        xs.append(x)
        x += w + spacing
    draw_x = center[0] - (left + right) / 2.0
    baseline_y = center[1] - (top + bottom) / 2.0
    for ch, ch_x in zip(text, xs):
        draw.text((ch_x + draw_x, baseline_y), ch, font=fnt, fill=fill, anchor="ls")


def _annulus_mask(size, cx, cy, r_in, r_out):
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=255)
    md.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=0)
    return mask


# ---------------------------------------------------------------- 静态表盘
_static_cache = {"img": None}
_base_cache = {"img": None, "key": None}


def _render_base(date_txt: str, jieqi_txt: str, scale: float = 1.0) -> Image.Image:
    """渲染并缓存最终尺寸的静态底图（表壳、刻度、数字、小秒盘底、日期文字）。

    底图内容仅在日期、节气信息或界面缩放变化时才需要重画；缩放只在这里做一次。
    返回带真实 alpha 通道的 RGBA 图，由分层窗口直接按像素透明度合成。
    """
    target = (
        max(1, int(round(W * scale))),
        max(1, int(round(H * scale))),
    )
    key = (date_txt, jieqi_txt, target)
    if _base_cache["img"] is not None and _base_cache["key"] == key:
        return _base_cache["img"]

    static = _render_static().copy()
    d = ImageDraw.Draw(static)
    _draw_date_block(d, CX * SS, date_txt, jieqi_txt)

    base = _resize_premultiplied(static, target)
    # 极低 alpha 的缩放 ringing 直接归零，避免轮廓外出现微弱光晕
    a = np.array(base, dtype=np.uint8, copy=True)
    a[:, :, 3][a[:, :, 3] < 4] = 0
    base = Image.fromarray(a, "RGBA")
    _base_cache["img"] = base
    _base_cache["key"] = key
    return base


def _render_static() -> Image.Image:
    """渲染不随时间变化的表盘底图（金色表壳、刻度、数字、小秒盘）。

    表壳（外圈金壳+表圈）优先使用 sam.jpg 实物照片提取出的 assets/case_ring.png；
    素材缺失时回退到程序化绘制的抛光金色表圈。
    """
    if _static_cache["img"] is not None:
        return _static_cache["img"]

    size = W * SS
    cx, cy = CX * SS, CY * SS
    r_case = CASE_R * SS
    r_dial = DIAL_R * SS
    ink = COL_INK + (255,)

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    ring = load_asset("case_ring.png")
    if ring is not None:
        # 实物金壳：整幅贴图居中叠加（中心镂空、外缘羽化）
        img.alpha_composite(ring, (int(cx - ring.width / 2), int(cy - ring.height / 2)))
        d = ImageDraw.Draw(img)
    else:
        # 1. 表壳最外缘细边（金色暗边）
        d.ellipse([cx - r_case, cy - r_case, cx + r_case, cy + r_case], fill=(96, 74, 28, 255))

        # 2. 抛光金色表圈（左上高光的角度渐变）
        bezel = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        bz = ImageDraw.Draw(bezel)
        light_angle = 225.0
        steps = 720
        for i in range(steps):
            a0 = i * 360.0 / steps
            mid = a0 + 180.0 / steps
            t = 0.5 + 0.5 * math.cos(math.radians(mid - light_angle))
            shade = 158.0 + 84.0 * (t ** 1.5)
            col = (int(shade), int(shade * 0.92), int(shade * 0.60), 255)
            bz.pieslice(
                [cx - r_case, cy - r_case, cx + r_case, cy + r_case],
                a0, a0 + 360.0 / steps + 0.8, fill=col,
            )
        bezel.putalpha(_annulus_mask(size, cx, cy, r_dial - 0.5 * SS, r_case - 1.2 * SS))
        img.alpha_composite(bezel)
        d = ImageDraw.Draw(img)

    # 3. 银白表盘（中性冷白，中心略亮、边缘微暗的径向渐变，贴合照片观感）
    dial = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dial)
    c_center = (251, 251, 252)
    c_edge = (233, 234, 236)
    rings = 90
    for k in range(rings, 0, -1):
        f = k / rings
        r = r_dial * f
        t = f ** 1.6
        col = tuple(int(c_center[j] + (c_edge[j] - c_center[j]) * t) for j in range(3))
        dd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (255,))
    img.alpha_composite(dial)
    d = ImageDraw.Draw(img)

    # 表盘与金色表圈的交界不再额外描边：衔接由实物提取的金壳素材自然完成，
    # 额外描边会在白盘与金圈之间形成一圈灰黑线条。

    # 4. 外圈分钟轨刻度
    for m in range(60):
        ang = math.radians(m * 6 - 90)
        is_five = (m % 5 == 0)
        r_out = 132.5 * SS
        r_in = (126.0 if is_five else 129.2) * SS
        w = max(1, int(round((1.45 if is_five else 0.85) * SS)))
        d.line(
            [
                (cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)),
                (cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)),
            ],
            fill=ink, width=w,
        )

    # 5. 瘦长阿拉伯数字（12 / 2 / 4 / 8 / 10）
    num_font = font("num", 33, "Light SemiCondensed")
    r_num = 108 * SS
    bar_geo = []
    for h in (1, 3, 5, 7, 9, 11):
        ang = math.radians(h * 30 - 90)
        ux, uy = math.cos(ang), math.sin(ang)
        vx, vy = -uy, ux
        r1, r2 = 102.0 * SS, 118.0 * SS
        hw = 1.25 * SS
        bar_geo.append([
            (cx + r1 * ux - hw * vx, cy + r1 * uy - hw * vy),
            (cx + r2 * ux - hw * vx, cy + r2 * uy - hw * vy),
            (cx + r2 * ux + hw * vx, cy + r2 * uy + hw * vy),
            (cx + r1 * ux + hw * vx, cy + r1 * uy + hw * vy),
        ])

    # 数字与时标的立体感：先在右下方叠一层柔和投影，再绘制本体，呈现微凸起的浮印效果
    emboss = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ed = ImageDraw.Draw(emboss)
    shadow_fill = (64, 62, 58, 125)
    sdx, sdy = 0.55 * SS, 0.70 * SS
    for h in (12, 2, 4, 8, 10):
        ang = math.radians(h * 30 - 90)
        pos = (cx + r_num * math.cos(ang) + sdx, cy + r_num * math.sin(ang) + sdy)
        spaced_text_centered(ed, pos, str(h), num_font, shadow_fill, spacing=0)
    for pts in bar_geo:
        ed.polygon([(x + sdx, y + sdy) for x, y in pts], fill=shadow_fill)
    emboss = emboss.filter(ImageFilter.GaussianBlur(radius=0.45 * SS))
    img.alpha_composite(emboss)
    d = ImageDraw.Draw(img)

    for h in (12, 2, 4, 8, 10):
        ang = math.radians(h * 30 - 90)
        pos = (cx + r_num * math.cos(ang), cy + r_num * math.sin(ang))
        spaced_text_centered(d, pos, str(h), num_font, ink, spacing=0)

    # 6. 其余整点细长条形时标（1 / 3 / 5 / 7 / 9 / 11；6 点位留给小秒盘）
    for pts in bar_geo:
        d.polygon(pts, fill=ink)

    # 7. 六点位小秒盘（微凹银白底 + 细刻度）
    sub_cx = cx
    sub_cy = (CY + 59) * SS
    sub_r = 27.5 * SS

    sub_bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sub_bg)
    for k in range(40, 0, -1):
        f = k / 40.0
        r = sub_r * f
        t = f ** 1.8
        rr = int(252 + (238 - 252) * t)
        gg = int(252 + (239 - 252) * t)
        bb = int(253 + (241 - 253) * t)
        sd.ellipse([sub_cx - r, sub_cy - r, sub_cx + r, sub_cy + r], fill=(rr, gg, bb, 255))
    img.alpha_composite(sub_bg)
    d = ImageDraw.Draw(img)

    d.ellipse(
        [sub_cx - sub_r, sub_cy - sub_r, sub_cx + sub_r, sub_cy + sub_r],
        outline=(192, 193, 195, 255), width=max(1, int(0.9 * SS)),
    )
    inner_hi = sub_r - 1.6 * SS
    d.ellipse(
        [sub_cx - inner_hi, sub_cy - inner_hi, sub_cx + inner_hi, sub_cy + inner_hi],
        outline=(253, 253, 254, 255), width=max(1, int(0.6 * SS)),
    )

    for s in range(60):
        ang = math.radians(s * 6 - 90)
        is5 = (s % 5 == 0)
        r_out = sub_r - 2.6 * SS
        r_in = sub_r - (6.6 if is5 else 4.2) * SS
        w = max(1, int(round((1.15 if is5 else 0.62) * SS)))
        d.line(
            [
                (sub_cx + r_in * math.cos(ang), sub_cy + r_in * math.sin(ang)),
                (sub_cx + r_out * math.cos(ang), sub_cy + r_out * math.sin(ang)),
            ],
            fill=(62, 62, 66, 255), width=w,
        )

    # 8. 表冠（拨轮）：优先用 sam.jpg 实物提取的 crown.png，否则程序化绘制
    full = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    full.alpha_composite(img, (0, 0))
    _draw_crown(full, cx, cy, r_case)

    _static_cache["img"] = full
    return full


def _draw_crown(img: Image.Image, cx: float, cy: float, r_case: float):
    """在表壳右侧（3 点钟方向）绘制表冠（拨轮）。

    优先使用从 sam.jpg 实物照片提取的 assets/crown.png（含真实滚花与接缝阴影），
    按 geometry.json 给出的落位贴到表壳外缘；素材缺失时回退到程序化绘制的
    金色齿纹表冠。
    """
    crown = load_asset("crown.png")
    geo = _load_geometry()
    if crown is not None and geo:
        left = int(round((CX + geo["crown_left_logical"]) * SS))
        top = int(round((CY + geo["crown_top_logical"]) * SS))
        img.alpha_composite(crown, (left, top))
        return

    d = ImageDraw.Draw(img)
    cw = CROWN_W * SS
    ch = CROWN_H * SS
    cr = CROWN_R * SS

    # 表冠左边缘与表壳边缘略微重叠，保证视觉上是“长在”表壳上而不是悬空
    overlap = 3.0 * SS
    x0 = cx + r_case - overlap
    x1 = x0 + cw
    y0 = cy - ch / 2.0
    y1 = cy + ch / 2.0

    # 基础金色（均匀哑光金，比指针金色更贴近表壳主色，弱化明暗渐变）
    COL_CROWN_BASE = (198, 162, 72)      # 主体底色
    COL_CROWN_LIGHT = (224, 192, 108)    # 中段高光带
    COL_CROWN_GROOVE = (118, 90, 32)     # 竖纹凹槽暗色（深褐金，对比明显）
    COL_CROWN_OUTLINE = (90, 68, 24)     # 外轮廓分界线（更深，突出台阶感）

    # 1. 外轮廓分界（比表壳边缘更深的描边，形成清晰的“台阶”分界，不柔和融合）
    pad = 1.2 * SS
    d.rounded_rectangle(
        [x0 - pad, y0 - pad, x1 + pad, y1 + pad],
        radius=cr + pad,
        fill=COL_CROWN_OUTLINE + (255,),
    )

    # 2. 圆柱体主体：竖直方向弱渐变（中段略亮，模拟均匀哑光金属的横截面高光带）
    body = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    bd.rounded_rectangle([x0, y0, x1, y1], radius=cr, fill=(255, 255, 255, 255))
    grad = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    rows = max(1, int(ch))
    for i in range(rows):
        t = i / float(rows - 1) if rows > 1 else 0.0
        shade = 1.0 - abs(t - 0.5) * 0.7   # 对比弱化，整体更均匀
        shade = max(0.0, min(1.0, shade))
        col = tuple(
            int(COL_CROWN_BASE[j] + (COL_CROWN_LIGHT[j] - COL_CROWN_BASE[j]) * shade)
            for j in range(3)
        )
        yy = y0 + ch * i / rows
        gd.line([(x0 - pad, yy), (x1 + pad, yy)], fill=col + (255,), width=2)
    mask = body.split()[3]
    body_colored = Image.composite(grad, Image.new("RGBA", img.size, (0, 0, 0, 0)), mask)
    img.alpha_composite(body_colored)
    d = ImageDraw.Draw(img)

    # 3. 密集竖纹防滑齿纹：窄而深，贴满整个圆柱侧面宽度（还原实物密度）
    notch_count = 15
    notch_margin = 1.6 * SS
    usable = cw - 2 * notch_margin
    groove_w = max(1, int(round(0.45 * SS)))
    for i in range(notch_count):
        nx = x0 + notch_margin + usable * (i / float(notch_count - 1))
        d.line(
            [(nx, y0 + 1.5 * SS), (nx, y1 - 1.5 * SS)],
            fill=COL_CROWN_GROOVE + (255,), width=groove_w,
        )

    # 4. 外轮廓细描边收尾，让表冠整体边界干净利落
    d.rounded_rectangle([x0, y0, x1, y1], radius=cr, outline=COL_CROWN_OUTLINE + (255,), width=max(1, int(0.5 * SS)))


# ---------------------------------------------------------------- 指针绘制
COL_HAND_LIGHT = (245, 224, 172)     # 指针受光面（明亮香槟金，取自实物照片）
COL_HAND_SHADE = (150, 124, 70)      # 指针背光面（朝下一侧，暗金阴影）
COL_HAND_HIGHLIGHT = (255, 248, 228) # 正对上方光源时的镜面高光
COL_HAND_EDGE = (108, 84, 40)        # 阴影侧窄边（深金色轮廓）


_GOLD_LUT = None


def _gold_lut():
    """构建 256 级金属金色查找表（float32，形状 (256, 3)），避免每帧重复插值。"""
    global _GOLD_LUT
    if _GOLD_LUT is None:
        t = np.linspace(0.0, 1.0, 256, dtype=np.float32)
        c_shadow = np.array(COL_HAND_SHADE, dtype=np.float32)
        c_light = np.array(COL_HAND_LIGHT, dtype=np.float32)
        c_spec = np.array(COL_HAND_HIGHLIGHT, dtype=np.float32)
        f1 = np.clip(t / 0.72, 0.0, 1.0)[:, None]
        f2 = np.clip((t - 0.72) / 0.28, 0.0, 1.0)[:, None]
        _GOLD_LUT = np.where(
            (t < 0.72)[:, None],
            c_shadow + (c_light - c_shadow) * f1,
            c_light + (c_spec - c_light) * f2,
        ).astype(np.float32)
    return _GOLD_LUT


def _gold_ramp(t):
    """把受光强度 t∈[0,1] 映射为金属金色 RGB 数组（形状 (..., 3)，float32）。

    t 越小越接近背光暗金，中段过渡到受光亮金，接近 1 时带一点镜面高光。
    """
    lut = _gold_lut()
    idx = np.clip(t * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return lut[idx]


def _draw_hand(canvas: Image.Image, cx, cy, angle, length, width, tail=10.0, scale=None,
               edge_width=0.26, tail_outline=True):
    """绘制 NOMOS 式直针：粗细一致（等宽直身 + 圆弧收尾），形状对照 sam.jpg。

    光照效果对照 sam.jpg 实物照片：表盘正上方（屏幕外、世界坐标 -Y 方向）有一个
    固定光源。
      * 横向截面：朝向世界上方的半边受光，从镜面高光过渡到亮金；朝向下的半边
        落入阴影并保留一条窄的深金边；
      * 沿针身方向：越靠上（dy<0）越明亮、越靠下（dy>0）越暗。
    明暗全部按世界坐标计算，因此指针转动时朝上的部分始终发亮、朝下的部分始终
    处于阴影中。
    参数:
      canvas: RGBA 画布（动态层），指针按 alpha 直接合成到上面
      length: 针尖到中心的长度（逻辑像素）
      width:  针身恒定宽度（逻辑像素）
      tail:   穿过中心向反方向伸出的尾翼长度（逻辑像素）
      scale:  绘制倍率，默认 SS（超采样画布）
      edge_width: 阴影窄边宽度（逻辑像素）
      tail_outline: 是否给尾翼画阴影窄边（小秒针不需要）
    """
    sc = SS if scale is None else scale
    ux, uy = math.cos(angle), math.sin(angle)
    vx, vy = -uy, ux
    hw = width * sc / 2.0
    L = length * sc - hw        # 尖端圆心位置，保证总长仍为 length
    T = tail * sc
    tail_hw = hw * 0.78
    ew = max(1.0, edge_width * sc)
    span = max(1.0, length * sc)

    # 只光栅化指针所在的包围盒，避免整幅 4x 画布做浮点运算
    corners = (
        (-T, -hw), (-T, hw), (L + hw, -hw), (L + hw, hw),
    )
    xs = [cx + a * ux + b * vx for a, b in corners]
    ys = [cy + a * uy + b * vy for a, b in corners]
    x0 = max(0, int(math.floor(min(xs))) - 1)
    y0 = max(0, int(math.floor(min(ys))) - 1)
    x1 = min(canvas.width, int(math.ceil(max(xs))) + 1)
    y1 = min(canvas.height, int(math.ceil(max(ys))) + 1)
    if x1 <= x0 or y1 <= y0:
        return

    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx = (xx - cx).astype(np.float32)
    dy = (yy - cy).astype(np.float32)
    # 指针局部坐标：a 沿针身方向，b 沿法线方向（画布像素）
    a = dx * ux + dy * uy
    b = dx * vx + dy * vy
    absb = np.abs(b)

    # 针身：a∈[0, L] 等宽矩形 + 针尖半圆（半径 hw），整根指针粗细一致
    a_clamp = np.clip(a, 0.0, L)
    dist = np.sqrt((a - a_clamp) * (a - a_clamp) + b * b)
    inside_body = (a >= 0.0) & (dist <= hw)
    inner_body = (a >= 0.0) & (np.sqrt((a - a_clamp) * (a - a_clamp) + b * b) <= hw - ew)

    # 尾翼：顶点 (0, ±tail_hw) 与 (-T, 0) 组成的三角形
    tri_w = tail_hw * (a + T) / T
    inside_tail = (a <= 0.0) & (a >= -T) & (absb <= tri_w)
    if tail_outline:
        ti_hw = max(0.5, tail_hw - ew)
        Ti = max(1.0, T - ew * 1.2)
        inside_tail_inner = (
            (a <= 0.0) & (a >= -Ti) & (absb <= ti_hw * (a + Ti) / Ti)
        )
    else:
        inside_tail_inner = inside_tail

    inside = inside_body | inside_tail
    if not inside.any():
        return
    interior = inner_body | inside_tail_inner
    edge = inside & ~interior

    # 固定顶光：p 沿世界竖直方向（上亮下暗），q 为针身横向朝上侧反光
    p = np.clip(-dy / span, -1.0, 1.0)
    q = np.clip(-vy * b / hw, -1.0, 1.0) if hw > 0 else 0.0
    t = np.clip(0.55 + 0.32 * p + 0.55 * q, 0.0, 1.0)
    col = _gold_ramp(t)

    # 阴影窄边：背光侧为深金暗边，受光侧过渡为高光，指针整体朝下时同步压暗
    qe = -vy * np.sign(b)
    pe = np.clip(0.9 + 1.0 * p, 0.0, 1.0)
    fe = (np.clip(0.5 + 0.5 * qe, 0.0, 1.0) ** 1.4) * pe
    c_edge = np.array(COL_HAND_EDGE, dtype=np.float32)
    c_spec = np.array(COL_HAND_HIGHLIGHT, dtype=np.float32)
    edge_col = c_edge + (c_spec - c_edge) * fe[..., None]
    col = np.where(edge[..., None], edge_col, col)

    rgba = np.empty((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(col + 0.5, 0.0, 255.0).astype(np.uint8)
    rgba[..., 3] = np.where(inside, 255, 0).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(rgba, "RGBA"), (x0, y0))


def _draw_lit_disc(canvas: Image.Image, cx, cy, r, edge_width=0.0,
                   edge_color=None, strength=0.42):
    """按同一顶光方向绘制金色的圆形轴帽（上亮下暗的金属渐变 + 可选窄描边）。"""
    x0 = max(0, int(math.floor(cx - r)) - 1)
    y0 = max(0, int(math.floor(cy - r)) - 1)
    x1 = min(canvas.width, int(math.ceil(cx + r)) + 1)
    y1 = min(canvas.height, int(math.ceil(cy + r)) + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx = (xx - cx).astype(np.float32)
    dy = (yy - cy).astype(np.float32)
    dist = np.hypot(dx, dy)
    inside = dist <= r
    if not inside.any():
        return
    if edge_width > 0:
        inner = dist <= max(0.0, r - edge_width)
    else:
        inner = inside

    t = np.clip(0.5 - strength * np.clip(dy / max(r, 1.0), -1.0, 1.0), 0.0, 1.0)
    col = _gold_ramp(t)
    if edge_width > 0 and edge_color is not None:
        col = np.where(
            (inside & ~inner)[..., None],
            np.array(edge_color, dtype=np.float32),
            col,
        )

    rgba = np.empty((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(col + 0.5, 0.0, 255.0).astype(np.uint8)
    rgba[..., 3] = np.where(inside, 255, 0).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(rgba, "RGBA"), (x0, y0))


# 时针：略宽略短；分针：细长；均为等宽直身 + 圆头的直针
_HOUR_HAND_WIDTH = 3.8
_MINUTE_HAND_WIDTH = 2.8


def render_face(now: datetime, scale: float = None) -> Image.Image:
    """合成当前时刻的表盘图像（RGBA，带真实 alpha 通道）。

    为了流畅，把画面拆成两部分：
      * 静态底图（表壳、表圈、刻度、数字、小秒盘底、日期文字）——内容只在
        跨天/跨节气时才变，预先渲染、缩放并抠好图后缓存；
      * 动态层（时针、分针、秒针、中心轴帽、小秒针）——每帧绘制。

    动态层在 4x 超采样画布上绘制后缩放合成，保证指针的细描边与原版一致
    （1x 直接画会让 1px 描边显得过重）。因为只缩放指针区域，开销很小。

    scale 为系统 DPI 对应的物理缩放倍数，1.0 时输出逻辑尺寸 W×H。
    """
    if scale is None:
        scale = _UI_SCALE
    date_txt = f"{now.month}月{now.day}日 周{'一二三四五六日'[now.weekday()]}"
    jieqi_name, jieqi_days = next_jieqi_info(now.date())
    jieqi_txt = f"下一个节气{jieqi_name}还有{jieqi_days}天"

    base = _render_base(date_txt, jieqi_txt, scale)
    img = base.copy()

    # 动态层：在 4x 超采样画布上绘制指针，再缩放合成，保证细描边与原版一致
    # （1x 直接画会让 1px 描边显得过重）。
    # 为省开销，只对指针所在的局部区域建 4x 画布并缩放，而不是整幅。
    # 画布用 RGBA（透明底），缩放后按 alpha 合成，避免黑底污染指针周围。
    pad = 130                       # 覆盖最长的分针（116）与小秒针所需范围
    ox0, oy0 = max(0, int(CX) - pad), max(0, int(CY) - pad)
    ox1 = min(W, int(CX) + pad)
    oy1 = min(H, int(CY) + pad)
    bw, bh = ox1 - ox0, oy1 - oy0

    hands = Image.new("RGBA", (bw * SS, bh * SS), (0, 0, 0, 0))
    cx = CX * SS - ox0 * SS
    cy = CY * SS - oy0 * SS

    # 连续走时（与真实机械表一致的平滑扫秒）
    sec_val = now.second + now.microsecond / 1_000_000.0
    min_val = now.minute + sec_val / 60.0
    hour_val = (now.hour % 12) + min_val / 60.0

    a_hour = math.radians(hour_val * 30.0 - 90.0)
    a_min = math.radians(min_val * 6.0 - 90.0)
    a_sec = math.radians(sec_val * 6.0 - 90.0)

    # 主指针：时针在下、分针在上（剑形细针，按固定顶光实时计算明暗）
    _draw_hand(hands, cx, cy, a_hour, 78.0, _HOUR_HAND_WIDTH)
    _draw_hand(hands, cx, cy, a_min, 116.0, _MINUTE_HAND_WIDTH)

    # 中心金色轴帽（同样上亮下暗的金属外圈 + 银色中心销）
    r_hub = 5.6 * SS
    _draw_lit_disc(
        hands, cx, cy, r_hub, edge_width=max(1.0, 0.6 * SS),
        edge_color=COL_HAND_EDGE, strength=0.55,
    )
    d = ImageDraw.Draw(hands)
    r_pin = 2.2 * SS
    d.ellipse(
        [cx - r_pin, cy - r_pin, cx + r_pin, cy + r_pin],
        fill=(232, 233, 236, 255), outline=(96, 118, 164, 255),
        width=max(1, int(0.5 * SS)),
    )

    # 小秒盘指针（细长直针，末端收尖）
    sub_cx = cx
    sub_cy = (CY + 59) * SS - oy0 * SS
    _draw_sub_seconds_hand(hands, sub_cx, sub_cy, a_sec)
    r_sh = 2.2 * SS
    _draw_lit_disc(hands, sub_cx, sub_cy, r_sh, strength=0.45)
    d = ImageDraw.Draw(hands)
    r_sp = 0.75 * SS
    d.ellipse(
        [sub_cx - r_sp, sub_cy - r_sp, sub_cx + r_sp, sub_cy + r_sp],
        fill=(232, 233, 236, 255),
    )

    # 表盘上的浅浅投影：光源在上方，阴影整体向下偏移并做轻微模糊
    shadow_dy = max(1, int(round(2.4 * SS)))
    sh_alpha = Image.new("L", hands.size, 0)
    sh_alpha.paste(hands.getchannel("A"), (0, shadow_dy))
    sh_alpha = sh_alpha.filter(ImageFilter.GaussianBlur(radius=1.2 * SS))
    sh_alpha = sh_alpha.point(lambda v: int(v * 0.38))
    dyn = Image.new("RGBA", hands.size, (46, 36, 20, 0))
    dyn.putalpha(sh_alpha)
    dyn.alpha_composite(hands)

    # 缩放动态层并按真实 alpha 合成到底图上（保留 RGBA 透明通道）。
    # 用预乘 alpha 的 RGBa 模式配合 LANCZOS 缩小，让指针边缘更锐利干净，
    # 同时避免直通 alpha 缩放时透明黑像素渗入边缘形成暗边。
    px0 = int(round(ox0 * scale))
    py0 = int(round(oy0 * scale))
    px1 = max(px0 + 1, int(round(ox1 * scale)))
    py1 = max(py0 + 1, int(round(oy1 * scale)))
    dyn = (
        dyn.convert("RGBa")
        .resize((px1 - px0, py1 - py0), Image.LANCZOS)
        .convert("RGBA")
    )
    img.alpha_composite(dyn, (px0, py0))
    return img


def _resize_premultiplied(img: Image.Image, size) -> Image.Image:
    """高质量缩放 RGBA，同时保证边缘不产生黑色描边。

    直接对 RGBA 做 LANCZOS 会把透明像素的 RGB（这里是黑色）混入边缘像素，
    在表壳和表冠轮廓上形成一圈黑边；而预乘反解在 alpha 极小时又会把颜色
    算成黑色。

    这里的做法：把 RGB 通道先"向外填满"（用邻近不透明像素的颜色覆盖掉
    透明与低 alpha 区域），再做缩放；alpha 作为独立通道缩放。
    这样边缘像素的颜色始终是金属本色，缩放插值也不会拉进黑色。
    """
    a = np.asarray(img, dtype=np.float64)
    alpha = a[:, :, 3]
    rgb = a[:, :, :3]
    h, w = alpha.shape

    # 1) 颜色向内延伸：alpha 低的像素用邻近实心色覆盖
    known = alpha >= 200
    c = rgb.copy()
    c[~known] = 0.0
    for _ in range(8):
        if known.all():
            break
        acc = np.zeros((h, w, 3), dtype=np.float64)
        cnt = np.zeros((h, w), dtype=np.int16)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sk = np.roll(known, (dy, dx), axis=(0, 1))
            sc = np.roll(c, (dy, dx), axis=(0, 1))
            if dy == -1: sk[0, :] = False
            if dy == 1:  sk[-1, :] = False
            if dx == -1: sk[:, 0] = False
            if dx == 1:  sk[:, -1] = False
            acc += sc * sk[..., None]
            cnt += sk
        newly = (~known) & (cnt > 0)
        if not newly.any():
            break
        c[newly] = acc[newly] / cnt[newly][:, None]
        known = known | newly

    # 未被覆盖到的（远离任何实心区）保持原样即可，它们 alpha 也接近 0
    filled = Image.fromarray(np.clip(c, 0, 255).astype("uint8"), "RGB")
    alpha_img = Image.fromarray(alpha.astype("uint8"), "L")

    filled_r = filled.resize(size, Image.LANCZOS)
    alpha_r = alpha_img.resize(size, Image.LANCZOS)

    out = np.dstack([
        np.asarray(filled_r, dtype=np.uint8),
        np.asarray(alpha_r, dtype=np.uint8),
    ])
    return Image.fromarray(out, "RGBA")


def _draw_date_block(draw, cx, date_txt, jieqi_txt):
    """在表盘中心正上方的空白区域里，整体居中绘制“日期”与“节气倒计时”两行文字。

    该空白区域上边界约在 12 点数字下缘（约 CY-96），下边界为指针轴帽上缘（约 CY-8），
    两行文字作为一个整体在这段区间里居中排布，行距紧凑、字号由大到小，视觉上与
    原版单行日期一致地融入表盘，不显突兀。
    """
    date_font = font("cjk", 11.5)
    jieqi_font = font("cjk", 8.3)
    date_spacing = 1.2 * SS
    jieqi_spacing = 0.5 * SS

    line_gap = 13.5 * SS          # 两行文字基线间距（逻辑像素 * SS）
    # 两行文字整体居中基准：在原先（CY-50）基础上向下移动表盘半径的 1/10（14px）
    block_center_y = (CY - 50 + DIAL_R * 0.1) * SS

    date_center = (cx, block_center_y - line_gap / 2.0)
    # “下一个节气…”整行向下移动其字形高度的 1/3
    jieqi_bbox = draw.textbbox((0, 0), jieqi_txt, font=jieqi_font, anchor="ls")
    jieqi_h = jieqi_bbox[3] - jieqi_bbox[1]
    jieqi_center = (cx, block_center_y + line_gap / 2.0 + jieqi_h / 3.0)

    spaced_text_centered(draw, date_center, date_txt, date_font, (48, 48, 52, 255), spacing=date_spacing)
    spaced_text_centered(draw, jieqi_center, jieqi_txt, jieqi_font, (150, 120, 46, 255), spacing=jieqi_spacing)


def _draw_sub_seconds_hand(canvas, cx, cy, angle, scale=None):
    """小秒针：上下等宽的极细直针，仅针尖收小锐角，受光方式与主针一致。"""
    _draw_hand(
        canvas, cx, cy, angle, length=20.5, width=1.5, tail=4.0,
        scale=scale, edge_width=0.22, tail_outline=False,
    )


def flatten(face: Image.Image, key_rgb):
    """把带 alpha 的表盘转成 RGB（仅用于色键透明的降级路径）。

    窗口用 -transparentcolor 做整窗抠图，只有精确等于 key 色的像素才透明。
    若把半透明边缘像素按覆盖率与近黑色键色混合，就会在轮廓上留下一圈黑色毛刺。
    _resize_premultiplied 已把边缘 RGB 向外蔓延为金属本色，因此这里直接保留
    金属色，仅把 alpha 极低的像素设为精确键色，避免任何暗边残留。
    """
    a = np.array(face.convert("RGBA"), dtype=np.uint8, copy=True)
    rgb = a[:, :, :3]
    alpha = a[:, :, 3]
    rgb[alpha < 8] = np.array(key_rgb, dtype=np.uint8)
    return Image.fromarray(rgb, "RGB")


# ---------------------------------------------------------------- 报时声音
CHIME_PATH = os.path.join(tempfile.gettempdir(), "desktop_clock_chime.wav")


def build_chime_wav(path: str) -> str:
    """合成一段三音上行钟声（正弦叠加 + 指数衰减），无语音包时用来报时。"""
    sr = 44100
    total = 2.2
    buf = [0.0] * int(sr * total)
    for freq, start in ((1046.5, 0.00), (1318.5, 0.16), (1568.0, 0.32)):
        start_i = int(start * sr)
        n = int(sr * 1.7)
        for i in range(n):
            t = i / sr
            env = math.exp(-t * 3.4) * (1 - math.exp(-t * 400))
            v = (
                math.sin(2 * math.pi * freq * t)
                + 0.35 * math.sin(4 * math.pi * freq * t)
                + 0.12 * math.sin(6 * math.pi * freq * t)
            ) * env
            idx = start_i + i
            if idx < len(buf):
                buf[idx] += v * 0.30
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(
            b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767)) for v in buf)
        )
    return path


def ensure_chime() -> str:
    if not os.path.exists(CHIME_PATH) or os.path.getsize(CHIME_PATH) < 1000:
        try:
            build_chime_wav(CHIME_PATH)
        except Exception:
            return ""
    return CHIME_PATH


def play_chime():
    """异步播放钟声，不阻塞界面。"""
    if winsound is None:
        return
    path = ensure_chime()
    if not path:
        return
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception as e:
        print(f"播放钟声失败: {e}")


# ---------------------------------------------------------------- 应用主体
class DesktopClock:
    KEY_RGB = (1, 2, 3)
    KEY_HEX = "#010203"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("桌面时钟")

        global _UI_SCALE
        self.scale = _detect_ui_scale(self.root)
        _UI_SCALE = self.scale
        self.fw = max(1, int(round(W * self.scale)))
        self.fh = max(1, int(round(H * self.scale)))

        self.config = {
            "x": None,
            "y": None,
            "topmost": True,
            "chime": True,
            "quiet_hours": True,
            "alpha": 0.92,
        }
        self.load_config()

        self.root.overrideredirect(True)
        self.root.attributes("-topmost", self.config["topmost"])
        self.root.geometry(f"{self.fw}x{self.fh}")
        self.root.update()   # 先让 Tk 完整创建并落地原生窗口，再接管为分层窗口

        self._surface = None
        self._canvas = None
        self._photo = None
        self._last_key = None
        try:
            self._surface = LayeredSurface(int(self.root.winfo_id()), self.fw, self.fh)
        except Exception as e:
            print(f"分层窗口不可用，回退到色键透明: {e}")
            self.root.configure(bg=self.KEY_HEX)
            self.root.attributes("-alpha", self.config["alpha"])
            try:
                self.root.attributes("-transparentcolor", self.KEY_HEX)
            except Exception:
                pass
            self._canvas = tk.Canvas(
                self.root, width=self.fw, height=self.fh, bg=self.KEY_HEX,
                highlightthickness=0, bd=0,
            )
            self._canvas.pack()
        self._layered_ok = self._surface is not None

        start = datetime.now()
        self.last_announced_key = (start.strftime("%Y-%m-%d"), start.hour)
        self.speak_lock = threading.Lock()
        self.voice_ok = self.detect_voice()
        self._error_shown = False
        self._dragging = False
        self._offset_x = 0
        self._offset_y = 0

        self.build_menu()
        self.bind_events()
        # Tk 回调（菜单、定时刷新、拖动）里抛出的异常默认只打印到 stderr，
        # 打包成 GUI 后不可见且会中断 tick 调度；统一走日志 + 一次性提示。
        self.root.report_callback_exception = self._on_callback_error

        self.position_window()
        self.redraw(force=True)
        self.tick()

    def _on_callback_error(self, exc_type, exc_value, exc_tb):
        detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _write_error_log(exc_value, detail)
        if self._error_shown:
            return
        self._error_shown = True
        try:
            text = (
                "桌面时钟运行时出错。\n\n"
                f"{exc_value}\n\n详细信息已写入日志：\n{ERROR_LOG_PATH}"
            )
            ctypes.windll.user32.MessageBoxW(0, text, "桌面时钟", 0x10)
        except Exception:
            pass

    # ------------------------------------------------------------ 绘制刷新
    def redraw(self, force=False, now=None):
        if now is None:
            now = datetime.now()
        key = (
            now.strftime("%Y-%m-%d"),
            now.hour,
            now.minute,
            now.second,
            now.microsecond // 100000,
        )
        if not force and key == self._last_key:
            return
        self._last_key = key
        face = render_face(now, self.scale)
        if self._layered_ok:
            self._surface.update(face, self.config.get("alpha", 1.0))
        else:
            rgb = flatten(face, self.KEY_RGB)
            self._photo = ImageTk.PhotoImage(rgb)
            if self._canvas.find_withtag("face"):
                self._canvas.itemconfig("face", image=self._photo)
            else:
                self._canvas.create_image(0, 0, anchor="nw", image=self._photo, tags="face")

    def tick(self):
        try:
            now = datetime.now()
            self.redraw(now=now)

            # 整点报时：按“本小时未播报”标记补报；系统睡眠/卡顿后
            # 只要仍在本小时的前两分钟内，就不会因为错过第 0 秒而漏报。
            if self.config.get("chime", True):
                hour_key = (now.strftime("%Y-%m-%d"), now.hour)
                if self.last_announced_key != hour_key and now.minute < 2:
                    self.last_announced_key = hour_key
                    in_quiet = self.config.get("quiet_hours", True) and (
                        now.hour >= 23 or now.hour < 7
                    )
                    if not in_quiet:
                        self.announce(self.build_speech_text(now, is_hourly=True))
        except Exception:
            # 即使某一帧渲染失败也要继续调度，避免时钟静默冻结；
            # 异常按 Tk 回调的同一路径记录/提示。
            try:
                self._on_callback_error(*sys.exc_info())
            except Exception:
                pass
        finally:
            self.root.after(200, self.tick)

    # ------------------------------------------------------------ 位置与交互
    def position_window(self):
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x, y = self.config.get("x"), self.config.get("y")
        margin = max(1, int(round(36 * self.scale)))
        if x is None or y is None or not (
            -self.fw // 2 <= x <= sw - 40 and 0 <= y <= sh - 40
        ):
            x = sw - self.fw - margin
            y = margin
        self.root.geometry(f"{self.fw}x{self.fh}+{x}+{y}")
        self.root.update_idletasks()

    def bind_events(self):
        widgets = [self.root] + ([self._canvas] if self._canvas is not None else [])
        for w in widgets:
            w.bind("<ButtonPress-1>", self.start_move)
            w.bind("<B1-Motion>", self.do_move)
            w.bind("<ButtonRelease-1>", self.stop_move)
            w.bind("<Button-3>", self.show_menu)

    def start_move(self, event):
        self._dragging = True
        self._offset_x = event.x_root - self.root.winfo_x()
        self._offset_y = event.y_root - self.root.winfo_y()

    def do_move(self, event):
        if self._dragging:
            self.root.geometry(f"+{event.x_root - self._offset_x}+{event.y_root - self._offset_y}")

    def stop_move(self, _event):
        if self._dragging:
            self._dragging = False
            self.config["x"] = self.root.winfo_x()
            self.config["y"] = self.root.winfo_y()
            self.save_config()

    def show_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    # ------------------------------------------------------------ 菜单
    def build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0, font=("Microsoft YaHei UI", 9))
        self.topmost_var = tk.BooleanVar(value=self.config["topmost"])
        self.chime_var = tk.BooleanVar(value=self.config["chime"])
        self.quiet_var = tk.BooleanVar(value=self.config["quiet_hours"])
        self.alpha_var = tk.DoubleVar(value=self.config["alpha"])

        self.menu.add_checkbutton(label="窗口置顶", variable=self.topmost_var, command=self.toggle_topmost)
        self.menu.add_checkbutton(label="整点语音报时", variable=self.chime_var, command=self.toggle_chime)
        self.menu.add_checkbutton(
            label="夜间免打扰 (23:00-07:00)", variable=self.quiet_var, command=self.toggle_quiet
        )
        self.menu.add_command(label="试听当前时间报时", command=self.test_speak)

        alpha_menu = tk.Menu(self.menu, tearoff=0, font=("Microsoft YaHei UI", 9))
        for label, val in [
            ("100% (不透明)", 1.0), ("92% (默认)", 0.92),
            ("75%", 0.75), ("60%", 0.60), ("45%", 0.45),
        ]:
            alpha_menu.add_radiobutton(
                label=label, value=val, variable=self.alpha_var,
                command=lambda v=val: self.set_alpha(v),
            )
        self.menu.add_cascade(label="透明度", menu=alpha_menu)
        self.menu.add_separator()
        self.menu.add_command(label="退出时钟", command=self.quit_app)

    def toggle_topmost(self):
        val = self.topmost_var.get()
        self.root.attributes("-topmost", val)
        self.config["topmost"] = val
        self.save_config()

    def toggle_chime(self):
        self.config["chime"] = self.chime_var.get()
        self.redraw(force=True)
        self.save_config()

    def toggle_quiet(self):
        self.config["quiet_hours"] = self.quiet_var.get()
        self.save_config()

    def set_alpha(self, val):
        self.config["alpha"] = val
        if self._layered_ok:
            self.redraw(force=True)
        else:
            self.root.attributes("-alpha", val)
        self.save_config()

    # ------------------------------------------------------------ 语音 / 钟声
    @staticmethod
    def detect_voice() -> bool:
        """检测系统是否有可用的 TTS 语音包。"""
        initialized = False
        try:
            pythoncom.CoInitialize()
            initialized = True
            sp = win32com.client.Dispatch("SAPI.SpVoice")
            return sp.GetVoices().Count > 0
        except Exception:
            return False
        finally:
            if initialized:
                pythoncom.CoUninitialize()

    def announce(self, text: str):
        """有语音包就说话，没有就敲钟。"""
        if self.voice_ok:
            self.speak_async(text)
        else:
            play_chime()

    @staticmethod
    def build_speech_text(dt: datetime, is_hourly: bool = True) -> str:
        h, m = dt.hour, dt.minute
        if h == 0:
            period, h_str = "", "零"
        elif 1 <= h <= 5:
            period, h_str = "凌晨", "两" if h == 2 else str(h)
        elif 6 <= h <= 8:
            period, h_str = "早上", str(h)
        elif 9 <= h <= 11:
            period, h_str = "上午", str(h)
        elif h == 12:
            period, h_str = "中午", "12"
        elif 13 <= h <= 17:
            h12 = h - 12
            period, h_str = "下午", "两" if h12 == 2 else str(h12)
        else:
            h12 = h - 12
            period, h_str = "晚上", str(h12)

        if is_hourly or m == 0:
            return f"现在是北京时间，{period}{h_str}点整。"
        if m < 10:
            return f"现在是北京时间，{period}{h_str}点零{m}分。"
        return f"现在是北京时间，{period}{h_str}点{m}分。"

    def speak_async(self, text: str):
        if not self.speak_lock.acquire(blocking=False):
            return

        def _worker():
            initialized = False
            try:
                pythoncom.CoInitialize()
                initialized = True
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                try:
                    for voice in speaker.GetVoices():
                        desc = voice.GetDescription()
                        if any(k in desc for k in ("Chinese", "Huihui", "Yaoyao", "Kangkang", "Xiaoxiao")):
                            speaker.Voice = voice
                            break
                except Exception:
                    pass
                speaker.Rate = 0
                speaker.Volume = 100
                speaker.Speak(text)
            except Exception as e:
                print(f"语音播报失败，改用钟声: {e}")
                play_chime()
            finally:
                if initialized:
                    pythoncom.CoUninitialize()
                self.speak_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def test_speak(self):
        self.announce(self.build_speech_text(datetime.now(), is_hourly=False))

    # ------------------------------------------------------------ 配置
    def load_config(self):
        if not os.path.exists(CONFIG_PATH):
            return
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        if not isinstance(data, dict):
            return

        def is_int(v):
            return isinstance(v, int) and not isinstance(v, bool)

        def is_bool(v):
            return isinstance(v, bool)

        for key, validator in (
            ("topmost", is_bool),
            ("chime", is_bool),
            ("quiet_hours", is_bool),
        ):
            if validator(data.get(key)):
                self.config[key] = data[key]

        if "x" in data and (data["x"] is None or is_int(data["x"])):
            self.config["x"] = data["x"]
        if "y" in data and (data["y"] is None or is_int(data["y"])):
            self.config["y"] = data["y"]

        alpha = data.get("alpha")
        if isinstance(alpha, (int, float)) and not isinstance(alpha, bool):
            if math.isfinite(alpha):
                self.config["alpha"] = max(0.0, min(1.0, float(alpha)))

    def save_config(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def quit_app(self):
        self.save_config()
        if self._surface is not None:
            self._surface.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--render", help="只渲染一张预览图到指定路径并退出")
    parser.add_argument("--at", help="预览时间，格式 HH:MM:SS")
    parser.add_argument("--chime", type=int, default=1, help="预览时报时状态 0/1")
    args = parser.parse_args()

    try:
        if args.render:
            now = datetime.now()
            if args.at:
                h, m, s = (int(x) for x in args.at.split(":"))
                now = now.replace(hour=h, minute=m, second=s, microsecond=0)
            face = render_face(now, 1.0)
            # 预览图用与桌面相近的蓝色底，便于直接查看平滑透明轮廓
            preview = Image.new("RGBA", face.size, (135, 173, 207, 255))
            preview.alpha_composite(face)
            preview.convert("RGB").save(args.render)
            print(f"已输出预览: {args.render}")
            return

        DesktopClock().run()
    except Exception as e:
        report_fatal_error(e)
        sys.exit(1)


if __name__ == "__main__":
    main()
