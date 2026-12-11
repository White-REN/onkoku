"""Onkoku - desktop UI.

结构参考 Windows 官方应用（NavigationView + 设置卡片），
视觉语言保持不变：近黑底、荧光绿强调、等宽字体微标签、方括号编号。
"""

import ctypes
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox


# ============================================================
# Theme
# ============================================================

BG = "#0b0b0b"            # 窗口内容底
SIDEBAR = "#0d0d0d"       # 左侧导航
LAYER = "#171717"         # 卡片（靠明度差与底色分离，不描边）
LAYER_ALT = "#1f1f1f"     # 卡片内的次级层 / hover
STROKE = "#2c2c2c"        # 控件描边（按钮 / 分段 / 徽章）
STROKE_SOFT = "#232323"   # 分隔线

TEXT = "#ededed"
TEXT_2 = "#9b9b9b"
TEXT_3 = "#666666"

ACCENT = "#d9ff64"
ACCENT_DIM = "#55611f"
DANGER = "#ff6b6b"
TRACK = "#262626"

FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Consolas"

APP_TITLE = "Onkoku"
from version import APP_VERSION  # 单一来源，改版本只改 version.py

RADIUS = 10       # 卡片
RADIUS_CTRL = 6   # 控件

PAGE_PAD = 34

# 拖动窗口时内容重排的延迟：小于这个间隔的连续 Configure 合并成一次
RESIZE_SETTLE_MS = 130

# 拖动时内容跟随的最高频率：65ms 一次约等于 15 FPS，
# 比每像素都重排（78ms/帧、追不上）跟手，又比完全冻结自然
RESIZE_THROTTLE_MS = 65

SIDEBAR_W = 208


# ============================================================
# Paths
# ============================================================

import models_setup
import paths

ROOT = paths.RESOURCE_DIR
MAIN_PY = paths.script_path("main.py")
LOGO_PATH = paths.LOGO_PATH
CONFIG_FILE = paths.CONFIG_FILE

APP_DATA = paths.APP_DATA
MODEL_DIR = paths.USER_MODEL_DIR


# ============================================================
# Helpers
# ============================================================

def hex_to_rgb(value):
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def rgb_to_hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(*(int(v) for v in rgb))


def mix(color_a, color_b, t):
    a = hex_to_rgb(color_a)
    b = hex_to_rgb(color_b)
    return rgb_to_hex(tuple(a[i] + (b[i] - a[i]) * t for i in range(3)))


def cancel_after(widget, *attrs):
    """取消挂在控件上的 after 回调，避免控件销毁后 Tk 报 invalid command name。"""
    for attr in attrs:
        ident = getattr(widget, attr, None)
        if ident is None:
            continue
        try:
            widget.after_cancel(ident)
        except tk.TclError:
            pass
        setattr(widget, attr, None)


def boost_timer_resolution():
    """把 Windows 定时器精度提到 1ms。

    默认精度是 15.6ms，Tk 的 after(8) 实际要等 15.6ms 才触发，
    所有补间都会被量化成 ~64Hz 的抖动。提到 1ms 后 after 才能真正
    按毫秒触发，动画才谈得上顺滑。
    """
    if os.name != "nt":
        return False
    try:
        return ctypes.windll.winmm.timeBeginPeriod(1) == 0
    except Exception:
        return False


def release_timer_resolution():
    if os.name != "nt":
        return
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


def cubic_bezier(p1x, p1y, p2x, p2y, samples=14):
    """把 CSS cubic-bezier 转成可用的缓动函数。"""
    def curve(t, a, b):
        u = 1.0 - t
        return 3 * u * u * t * a + 3 * u * t * t * b + t ** 3

    def solve(x):
        x = max(0.0, min(1.0, x))
        low, high = 0.0, 1.0
        for _ in range(samples):
            mid = (low + high) / 2.0
            if curve(mid, p1x, p2x) < x:
                low = mid
            else:
                high = mid
        return curve((low + high) / 2.0, p1y, p2y)

    return solve


# Fluent 标准缓动 cubic-bezier(0.1, 0.9, 0.2, 1.0)：起步快、收尾长，适合状态变化
ease_out = cubic_bezier(0.1, 0.9, 0.2, 1.0)

# 位移类动画用两端缓：短距离移动如果也前倾，会像"瞬移 + 卡住"
ease_in_out = cubic_bezier(0.4, 0.0, 0.2, 1.0)

# 长距离位移：起步就有速度但不过冲，收尾干净。比 ease_out 平缓，
# 比 ease_in_out 果断，单帧最大跳变约为行程的 1/6。
ease_soft = cubic_bezier(0.25, 0.75, 0.25, 1.0)


def run_tween(widget, duration, on_frame, attr="_anim", interval=8, curve=None):
    """按真实时间推进的补间，on_frame 收到 0..1 的缓动后进度。

    用 time.perf_counter() 计时而不是数步数：Tk 的 after 在 Windows 上
    有 ~15ms 抖动，按步数推进会一顿一顿的。
    """
    cancel_after(widget, attr)

    ease = curve or ease_out
    start = time.perf_counter()
    total = max(1.0, float(duration)) / 1000.0

    def step():
        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return

        progress = min(1.0, (time.perf_counter() - start) / total)

        try:
            on_frame(ease(progress))
        except tk.TclError:
            return

        if progress < 1.0:
            try:
                setattr(widget, attr, widget.after(interval, step))
            except tk.TclError:
                setattr(widget, attr, None)
        else:
            setattr(widget, attr, None)

    try:
        setattr(widget, attr, widget.after(interval, step))
    except tk.TclError:
        setattr(widget, attr, None)


def round_rect_points(x1, y1, x2, y2, radius, steps=None):
    """解析采样圆角矩形的闭合顶点序列（顺时针）。"""
    radius = max(0.0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))

    if radius <= 0.01:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    steps = steps or max(10, int(radius * 3))

    corners = (
        (x2 - radius, y1 + radius, -90.0, 0.0),     # 右上
        (x2 - radius, y2 - radius, 0.0, 90.0),      # 右下
        (x1 + radius, y2 - radius, 90.0, 180.0),    # 左下
        (x1 + radius, y1 + radius, 180.0, 270.0),   # 左上
    )

    points = []
    for cx, cy, start, end in corners:
        for index in range(steps + 1):
            angle = math.radians(start + (end - start) * index / steps)
            points.append(cx + radius * math.cos(angle))
            points.append(cy + radius * math.sin(angle))

    return points


def round_rect(canvas, x1, y1, x2, y2, radius, fill="", outline="",
               width=1, tags=()):
    """圆角矩形。

    边框不画折线，而是「外框实心填充 + 内层实心填充」两层叠出来：
    Tk 没有抗锯齿，1px 折线在浅角度的斜边上会一段一段断开（就是那些
    虚线），而实心填充是逐像素覆盖的，绝不会断。
    """
    if outline and fill and width:
        canvas.create_polygon(
            round_rect_points(x1, y1, x2, y2, radius),
            fill=outline, outline="", tags=tags,
        )
        inset = float(width)
        canvas.create_polygon(
            round_rect_points(
                x1 + inset, y1 + inset, x2 - inset, y2 - inset,
                max(0.0, radius - inset),
            ),
            fill=fill, outline="", tags=tags,
        )
        return

    if fill:
        canvas.create_polygon(
            round_rect_points(x1, y1, x2, y2, radius),
            fill=fill, outline="", tags=tags,
        )
        return

    if outline and width:
        points = round_rect_points(x1, y1, x2, y2, radius)
        canvas.create_line(
            points + points[:2],
            fill=outline, width=width,
            capstyle="round", joinstyle="round",
            tags=tags,
        )


def human_size_bytes(size):
    size = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def human_size(path):
    try:
        size = float(path.stat().st_size)
    except OSError:
        return str(path)

    return human_size_bytes(size)


def format_eta(seconds):
    if seconds <= 0 or seconds > 86400:
        return "--"
    minutes, sec = divmod(int(seconds), 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours} 小时 {minutes} 分"
    return f"{minutes} 分 {sec} 秒"


def explain_failure(lines):
    """把子进程输出翻译成一句人话。

    流水线脚本失败时会往 stdout/stderr 打一整段 traceback，直接把最后几行丢给
    用户看没有意义（"进程退出，代码 1"）。这里优先匹配已知的失败原因，退而求其次
    才去找最后一条异常行。完整堆栈仍然留在日志区里。
    """
    joined = "\n".join(lines)

    for needle, hint in FAILURE_HINTS:
        if needle in joined:
            return hint

    for line in reversed(lines):
        stripped = line.strip()
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception)\b", stripped):
            return stripped[:200]

    for line in reversed(lines):
        if line.strip():
            return line.strip()[:200]

    return "任务异常结束，详情见日志区。"


FAILURE_HINTS = [
    (
        "没有检测到语音区域",
        "这段视频没有检测到人声。可能全程无对白，或者音轨是纯音乐 / 静音。",
    ),
    (
        "找不到翻译模型",
        "翻译模型还没安装。到「字幕翻译」页，把模型文件放到提示的目录即可。",
    ),
    (
        "找不到配置文件",
        "配置文件缺失。请重新运行安装包修复。",
    ),
    (
        "ModuleNotFoundError",
        "程序文件不完整，可能安装过程被中断。请重新运行安装包。",
    ),
    (
        "ImportError",
        "程序文件不完整，可能安装过程被中断。请重新运行安装包。",
    ),
    (
        "没有找到字幕文件",
        "字幕没有生成成功，请查看日志区上方的报错。",
    ),
    (
        "没有找到 MKV",
        "视频封装失败，请确认磁盘空间是否充足。",
    ),
]


def darken_titlebar(window):
    """Windows 10/11 深色标题栏，避免白条破坏整体配色。"""
    if os.name != "nt":
        return

    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        enabled = ctypes.c_int(1)

        for attribute in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute,
                ctypes.byref(enabled),
                ctypes.sizeof(enabled),
            )
    except Exception:
        pass


# ============================================================
# Card
# ============================================================

class Card(tk.Frame):
    """圆角卡片：Canvas 画底，Frame 承载内容。"""

    def __init__(self, parent, radius=RADIUS, fill=LAYER, outline="",
                 padx=4, pady=4, bg=None):
        page_bg = bg or parent.cget("bg")

        super().__init__(parent, bg=page_bg, highlightthickness=0, bd=0)

        self.radius = radius
        self.fill = fill
        self.outline = outline

        self.canvas = tk.Canvas(self, bg=page_bg, highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)

        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=padx, pady=pady)

        self._outline_item = None
        self._fill_item = None

        self.bind("<Configure>", self._redraw)

    def _redraw(self, _event=None):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 2 or height <= 2:
            return

        # 尺寸没变就不重画
        if getattr(self, "_drawn_size", None) == (width, height):
            return

        self._drawn_size = (width, height)

        # 拉伸时每张卡都 delete + 重建两个多边形（每个近百个坐标点），
        # 8 张卡一起做就是大头。改成图元复用、只更新坐标。
        outer = round_rect_points(0, 0, width, height, self.radius)
        inner = round_rect_points(1, 1, width - 1, height - 1, max(0.0, self.radius - 1))

        if self._outline_item is None:
            if self.outline:
                self._outline_item = self.canvas.create_polygon(
                    outer, fill=self.outline, outline="", tags="card"
                )
            self._fill_item = self.canvas.create_polygon(
                inner if self.outline else outer,
                fill=self.fill, outline="", tags="card",
            )
            return

        if self._outline_item is not None:
            self.canvas.coords(self._outline_item, *outer)
        self.canvas.coords(
            self._fill_item, *(inner if self.outline else outer)
        )

    def set_outline(self, color):
        if color == self.outline:
            return
        self.outline = color
        self._drawn_size = None
        self.canvas.delete("card")
        self._outline_item = None
        self._fill_item = None
        self._redraw()


# ============================================================
# Button
# ============================================================

class Btn(tk.Canvas):
    """Fluent 风格按钮：6px 圆角。"""

    STYLES = {
        "accent": {
            "fill": ACCENT, "fg": "#0a0a0a", "border": "",
            "hfill": "#e9ffa6", "hfg": "#0a0a0a", "hborder": "",
            "pfill": "#b6d94a",
        },
        "standard": {
            "fill": LAYER_ALT, "fg": TEXT, "border": STROKE,
            "hfill": "#232323", "hfg": TEXT, "hborder": "#3a3a3a",
            "pfill": "#2b2b2b",
        },
        "subtle": {
            "fill": None, "fg": TEXT_2, "border": "",
            "hfill": LAYER_ALT, "hfg": TEXT, "hborder": "",
            "pfill": "#252525",
        },
    }

    def __init__(self, parent, text, command=None, style="standard",
                 height=32, padx=14, width=None, font=None, bg=None):
        self.page_bg = bg or parent.cget("bg")
        self.style = style
        self.command = command
        self.padx = padx
        self.height = height
        self.font_spec = font or (FONT_UI, 9)
        self._text = text
        self._enabled = True
        self._t = 0.0
        self._press = 0.0
        self._anim = None
        self._press_anim = None
        self._fixed_width = width

        self._font = tkfont.Font(
            family=self.font_spec[0],
            size=self.font_spec[1],
            weight=self.font_spec[2] if len(self.font_spec) > 2 else "normal",
        )

        super().__init__(
            parent,
            width=width or self._auto_width(),
            height=height,
            bg=self.page_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )

        self.bind("<Configure>", lambda _e: self._paint())
        self.bind("<Enter>", lambda _e: self._animate(1.0))
        self.bind("<Leave>", lambda _e: self._animate(0.0))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _auto_width(self):
        return max(64, self._font.measure(self._text) + self.padx * 2)

    def _paint(self, t=None, press=None):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        if t is None:
            t = self._t
        if press is None:
            press = self._press

        self.delete("all")

        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            width = int(self["width"])
        if height <= 1:
            height = self.height

        spec = self.STYLES[self.style]

        if not self._enabled:
            fill, fg, border = LAYER_ALT, TEXT_3, STROKE
        else:
            base_fill = spec["fill"] or self.page_bg
            hover_fill = spec["hfill"] or self.page_bg
            fill = mix(base_fill, hover_fill, t)
            fill = mix(fill, spec["pfill"], press)
            fg = mix(spec["fg"], spec["hfg"], t)
            border = mix(spec["border"], spec["hborder"], t) if spec["border"] else ""

        round_rect(
            self, 0, 0, width, height,
            RADIUS_CTRL, fill=fill, outline=border, width=1,
        )

        self.create_text(
            width / 2, height / 2 + 1,
            text=self._text, fill=fg, font=self.font_spec,
        )

    def _animate(self, target):
        if not self._enabled:
            return

        start = self._t

        def frame(p):
            self._t = start + (target - start) * p
            self._paint()

        run_tween(self, 220, frame, attr="_anim")

    def _animate_press(self, target, duration=150):
        start = self._press

        def frame(p):
            self._press = start + (target - start) * p
            self._paint()

        run_tween(self, duration, frame, attr="_press_anim")

    def _on_press(self, _event=None):
        if self._enabled:
            self._animate_press(1.0, duration=110)

    def _on_release(self, _event=None):
        if not self._enabled:
            return

        self._animate_press(0.0, duration=280)

        if self.command is not None:
            self.command()

    def destroy(self):
        cancel_after(self, "_anim", "_press_anim")
        super().destroy()

    def set_state(self, state):
        self._enabled = state != "disabled"
        try:
            self.configure(cursor="hand2" if self._enabled else "")
        except tk.TclError:
            return
        self._paint(self._t)

    def set_text(self, text):
        self._text = text
        try:
            self.configure(width=self._fixed_width or self._auto_width())
        except tk.TclError:
            return
        self._paint(self._t)

    def set_style(self, style):
        if style == self.style:
            return
        self.style = style
        self._t = 0.0
        self._paint(0.0)


# ============================================================
# Chip
# ============================================================

class Chip(tk.Canvas):
    """小徽章：4px 圆角、1px 描边。"""

    def __init__(self, parent, text="", fg=TEXT_3, fill=None, border=STROKE,
                 height=22, padx=9, bg=None, font=(FONT_MONO, 8, "bold")):
        self.page_bg = bg or parent.cget("bg")
        self._text = text
        self._fg = fg
        self._fill = fill
        self._border = border
        self.height = height
        self.padx = padx
        self.font_spec = font

        self._font = tkfont.Font(
            family=font[0], size=font[1],
            weight=font[2] if len(font) > 2 else "normal",
        )

        super().__init__(
            parent, width=self._width(), height=height,
            bg=self.page_bg, highlightthickness=0, bd=0,
        )
        self.bind("<Configure>", lambda _e: self._paint())

    def _width(self):
        return max(30, self._font.measure(self._text) + self.padx * 2)

    def _paint(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self.delete("all")

        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            width = self._width()
        if height <= 1:
            height = self.height

        round_rect(
            self, 0, 0, width, height, RADIUS_CTRL,
            fill=self._fill or self.page_bg, outline=self._border, width=1,
        )
        self.create_text(
            width / 2, height / 2 + 1,
            text=self._text, fill=self._fg, font=self.font_spec,
        )

    def set(self, text, fg=TEXT_3, fill=None, border=STROKE):
        self._text = text
        self._fg = fg
        self._fill = fill
        self._border = border
        try:
            self.configure(width=self._width())
        except tk.TclError:
            return
        self._paint()


# ============================================================
# Progress bar
# ============================================================

class Bar(tk.Canvas):
    def __init__(self, parent, height=4, bg=None):
        super().__init__(
            parent, height=height, bg=bg or parent.cget("bg"),
            highlightthickness=0, bd=0,
        )
        self._h = height
        self._value = 0.0
        self._anim = None
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value):
        try:
            value = max(0.0, min(100.0, float(value)))
        except (TypeError, ValueError):
            return

        cancel_after(self, "_anim")

        if abs(self._value - value) < 0.5:
            # 值没变就别重画。首页 _home_tick 每 280ms 调一次 set()，
            # 原来这里照画不误 = 每 280ms delete("all") 重建一遍，看着就在闪
            self._value = value
            return

        start = self._value

        def frame(p):
            self._value = start + (value - start) * p
            self._draw()

        run_tween(self, 420, frame, attr="_anim")

    def destroy(self):
        cancel_after(self, "_anim")
        super().destroy()

    def _draw(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self.delete("all")

        width = self.winfo_width()
        if width <= 1:
            return

        radius = self._h / 2
        round_rect(self, 0, 0, width, self._h, radius, fill=TRACK, outline="")

        filled = width * self._value / 100
        if filled > 0:
            filled = max(filled, self._h)
            round_rect(self, 0, 0, filled, self._h, radius, fill=ACCENT, outline="")


# ============================================================
# Segmented
# ============================================================

class Segmented(tk.Canvas):
    def __init__(self, parent, options, value, command=None,
                 height=32, width=220, bg=None):
        self.page_bg = bg or parent.cget("bg")
        self.options = options
        self.value = value
        self.command = command
        self._h = height
        self._anim = None

        values = [option[0] for option in options]
        self._pos = float(values.index(value)) if value in values else 0.0

        super().__init__(
            parent, width=width, height=height, bg=self.page_bg,
            highlightthickness=0, bd=0, cursor="hand2",
        )

        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._click)

    def set(self, value):
        values = [option[0] for option in self.options]
        index = values.index(value) if value in values else 0
        self.value = value

        if abs(self._pos - index) > 0.01:
            self._slide_to(index)
        else:
            self._draw()

    def _slide_to(self, target):
        start = self._pos

        def frame(p):
            self._pos = start + (target - start) * p
            self._draw()

        run_tween(self, 320, frame, attr="_anim")

    def destroy(self):
        cancel_after(self, "_anim")
        super().destroy()

    def _click(self, event):
        width = self.winfo_width()
        if width <= 1 or not self.options:
            return

        count = len(self.options)
        index = min(count - 1, max(0, int(event.x / (width / count))))
        value = self.options[index][0]

        if value == self.value:
            return

        self.value = value
        self._slide_to(index)

        if self.command is not None:
            self.command(value)

    def _draw(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self.delete("all")

        width = self.winfo_width()
        height = self._h
        if width <= 1:
            return

        round_rect(self, 0, 0, width, height,
                   RADIUS_CTRL, fill=BG, outline=STROKE, width=1)

        count = len(self.options)
        segment = width / count
        values = [option[0] for option in self.options]
        index = values.index(self.value) if self.value in values else 0

        pad = 3
        left = self._pos * segment + pad
        right = (self._pos + 1) * segment - pad
        round_rect(
            self,
            left, pad, right, height - pad,
            RADIUS_CTRL - 1,
            fill=ACCENT, outline="",
        )

        for i, (_value, label) in enumerate(self.options):
            self.create_text(
                i * segment + segment / 2, height / 2 + 1,
                text=label,
                fill="#0a0a0a" if i == index else TEXT_2,
                font=(FONT_MONO, 8, "bold"),
            )


# ============================================================
# Status
# ============================================================

class StatusDot(tk.Frame):
    COLORS = {"ready": TEXT_3, "running": ACCENT, "done": ACCENT, "error": DANGER}
    LABELS = {"ready": "READY", "running": "RUNNING", "done": "DONE", "error": "ERROR"}

    def __init__(self, parent, bg=None):
        page_bg = bg or parent.cget("bg")

        super().__init__(parent, bg=page_bg)

        self.page_bg = page_bg
        self._pulse = None
        self._bright = True

        self.canvas = tk.Canvas(self, width=8, height=8, bg=page_bg,
                                highlightthickness=0, bd=0)
        self.canvas.pack(side="left")

        self.dot = self.canvas.create_oval(0, 0, 7, 7, fill=TEXT_3, outline="")

        self.label = tk.Label(
            self, text="READY", bg=page_bg, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"),
        )
        self.label.pack(side="left", padx=(8, 0))

    def set(self, state, text=None):
        if self._pulse is not None:
            try:
                self.after_cancel(self._pulse)
            except tk.TclError:
                pass
            self._pulse = None

        color = self.COLORS.get(state, TEXT_3)

        try:
            self.canvas.itemconfigure(self.dot, fill=color)
            self.label.configure(
                text=text or self.LABELS.get(state, "READY"),
                fg=color,
            )
        except tk.TclError:
            return

        if state == "running":
            self._bright = True
            self._pulse_loop()

    def _pulse_loop(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        self._bright = not self._bright

        try:
            self.canvas.itemconfigure(
                self.dot, fill=ACCENT if self._bright else ACCENT_DIM,
            )
        except tk.TclError:
            return

        self._pulse = self.after(620, self._pulse_loop)


# ============================================================
# Navigation item
# ============================================================

class NavItem(tk.Frame):
    def __init__(self, parent, index, title, command, bg=SIDEBAR):
        super().__init__(parent, bg=bg, height=40, cursor="hand2")
        self.pack_propagate(False)

        self.command = command
        self.base_bg = bg
        self.active = False

        self._t = 0.0          # 选中进度 0..1
        self._hv = 0.0         # 悬停进度 0..1
        self._t_anim = None
        self._hv_anim = None

        self.indicator = tk.Frame(self, width=3, bg=ACCENT)
        self.indicator.place(x=0, y=20, width=3, height=0)

        self.index_label = tk.Label(
            self, text=index, bg=bg, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"), cursor="hand2",
        )
        self.index_label.place(x=18, y=12)

        self.title_label = tk.Label(
            self, text=title, bg=bg, fg=TEXT_2,
            font=(FONT_UI, 10), cursor="hand2",
        )
        self.title_label.place(x=48, y=10)

        for widget in (self, self.index_label, self.title_label):
            widget.bind("<Button-1>", lambda _e: self.command())
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._hover(False))

    def _hover(self, entering):
        if self.active:
            return
        self._tween("_hv", 1.0 if entering else 0.0, duration=200)

    def _paint(self):
        try:
            level = max(self._t, self._hv * 0.5)
            bg = mix(self.base_bg, LAYER_ALT, level)

            self.configure(bg=bg)
            self.index_label.configure(bg=bg, fg=mix(TEXT_3, ACCENT, self._t))
            self.title_label.configure(bg=bg, fg=mix(TEXT_2, TEXT, level))

            bar = int(round(22 * self._t))
            self.indicator.place(
                x=0, y=(40 - bar) // 2, width=3, height=max(0, bar),
            )
        except tk.TclError:
            return

    def _tween(self, attr, target, duration=200):
        start = getattr(self, attr)

        def frame(p):
            setattr(self, attr, start + (target - start) * p)
            self._paint()

        run_tween(self, duration, frame, attr=attr + "_anim")

    def destroy(self):
        cancel_after(self, "_t_anim", "_hv_anim")
        super().destroy()

    def set_active(self, active):
        self.active = active

        if active:
            self._tween("_t", 1.0, duration=300)
            self._tween("_hv", 0.0, duration=160)
        else:
            self._tween("_t", 0.0, duration=300)


# ============================================================
# Log panel
# ============================================================

class LogPanel(tk.Frame):
    def __init__(self, parent, title="OUTPUT", bg=None):
        page_bg = bg or parent.cget("bg")

        super().__init__(parent, bg=page_bg)

        head = tk.Frame(self, bg=page_bg)
        head.pack(fill="x", pady=(0, 8))

        tk.Label(
            head, text="▪", bg=page_bg, fg=ACCENT,
            font=(FONT_MONO, 7),
        ).pack(side="left", padx=(0, 7))

        tk.Label(
            head, text=title, bg=page_bg, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"),
        ).pack(side="left")

        Btn(
            head, "CLEAR", self.clear, style="subtle",
            height=24, padx=9, font=(FONT_MONO, 7, "bold"), bg=page_bg,
        ).pack(side="right")

        self.card = Card(
            self, radius=RADIUS, fill=LAYER, outline="",
            padx=4, pady=4, bg=page_bg,
        )
        self.card.pack(fill="both", expand=True)

        self.text = tk.Text(
            self.card.body,
            bg=LAYER, fg="#9c9c9c",
            insertbackground=ACCENT,
            selectbackground="#2c3a10", selectforeground=TEXT,
            relief="flat", bd=0, highlightthickness=0,
            font=(FONT_MONO, 9), wrap="word", height=6,
            padx=10, pady=8, spacing1=1, spacing3=2,
            state="disabled",
        )
        self.text.pack(fill="both", expand=True)

        self.text.tag_configure("t", foreground=TEXT_3)
        self.text.tag_configure("info", foreground="#9c9c9c")
        self.text.tag_configure("step", foreground=ACCENT)
        self.text.tag_configure("cmd", foreground="#6f6f6f")
        self.text.tag_configure("err", foreground=DANGER)

    def _alive(self):
        try:
            return bool(self.text.winfo_exists())
        except tk.TclError:
            return False

    def append(self, message):
        if not self._alive():
            return

        message = message.rstrip()

        if not message:
            self._insert("", "info")
            return

        if (
            message.startswith("错误")
            or message.startswith("Traceback")
            or message.startswith("FAIL")
        ):
            tag = "err"
        elif message.startswith("==="):
            tag = "step"
        elif message.startswith(">>>"):
            tag = "cmd"
        else:
            tag = "info"

        self._insert(message, tag)

    def _insert(self, message, tag):
        try:
            at_bottom = self.text.yview()[1] > 0.995
        except tk.TclError:
            return

        try:
            self.text.configure(state="normal")
            self.text.insert("end", time.strftime("%H:%M:%S") + "  ", "t")
            self.text.insert("end", message + "\n", tag)

            lines = int(self.text.index("end-1c").split(".")[0])
            if lines > 3000:
                self.text.delete("1.0", "800.0")

            self.text.configure(state="disabled")

            if at_bottom:
                self.text.see("end")
        except tk.TclError:
            return

    def clear(self):
        if not self._alive():
            return
        try:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.configure(state="disabled")
        except tk.TclError:
            return


# ============================================================
# Model setup dialog
# ============================================================

MANAGE_ENTRY = "__manage_translation_model__"

MODEL_DIALOG_COPY = {
    "translate": {
        "title": "翻译模型",
        "eyebrow": "TRANSLATION MODEL",
        "heading": "翻译模型未安装",
        "body": "「字幕翻译」需要本地翻译模型，约 4.3GB。安装包不含这个文件，"
                "点「自动下载」或手动放进下面的目录都可以。",
        "folder": "目标目录",
    },
    "subtitle": {
        "title": "字幕模型",
        "eyebrow": "SPEECH MODEL",
        "heading": "字幕模型未安装",
        "body": "语音识别模型（whisper，约 1.6GB）缺失，多半是安装不完整。"
                "重新运行一次安装包即可修复。",
        "folder": "模型应放在",
    },
}


class ModelDialog(tk.Toplevel):
    """模型安装提示。

    kind="translate"：列出三个档位，按显存推荐一个。只做建议——用户可以在
    三档里随便选，也可以自己准备 gguf 丢进目录。
    kind="subtitle"：字幕模型缺失属于安装不完整，只提示重新安装。
    """

    def __init__(self, master, missing, kind="translate"):
        super().__init__(master)

        # 先藏起来：Toplevel 一创建就会被映射到默认位置（左上角），
        # 摆好位置再 deiconify，否则会先闪一下再跳到中间。
        self.withdraw()

        copy = MODEL_DIALOG_COPY.get(kind, MODEL_DIALOG_COPY["translate"])

        self._kind = kind
        self._missing = missing
        self._worker = None
        self._cancelled = False
        self._queue = queue.Queue()
        self._dl_t0 = None
        self._dl_base = 0
        self._selected = None
        self._rows = {}
        self._installed = set(models_setup.installed_models())
        self._current = str(getattr(master, "model_var").get()) if hasattr(master, "model_var") else ""

        self.configure(bg=BG)
        self.title(copy["title"])
        self.resizable(False, False)
        self.transient(master)

        logo = getattr(master, "logo_image", None)
        if logo is not None:
            try:
                self.iconphoto(False, logo)
            except tk.TclError:
                pass

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=20)

        tk.Label(
            body, text=copy["eyebrow"], bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 7, "bold"), anchor="w",
        ).pack(fill="x")

        heading = copy["heading"]
        if kind == "translate" and self._installed:
            heading = "选择翻译模型"

        tk.Label(
            body, text=heading, bg=BG, fg=TEXT,
            font=(FONT_UI, 15, "bold"), anchor="w",
        ).pack(fill="x", pady=(6, 8))

        if kind == "translate":
            self._build_picker(body)
            geometry = "600x540"
        else:
            self._build_missing(body, copy)
            geometry = "580x372"

        self.progress = Bar(body, height=6, bg=BG)
        self.progress.pack(fill="x", pady=(12, 0))
        self.progress.pack_forget()

        self.hint = tk.Label(
            body, text="", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="w", justify="left", wraplength=540,
        )
        self.hint.pack(fill="x", pady=(8, 0))

        actions = tk.Frame(body, bg=BG)
        actions.pack(fill="x", pady=(14, 0))

        Btn(actions, "稍后", self._close, style="subtle",
            height=32, padx=16, bg=BG).pack(side="right")

        Btn(actions, "重新检测", self._recheck, style="standard",
            height=32, padx=16, bg=BG).pack(side="right", padx=(0, 8))

        Btn(actions, "打开文件夹", self._open_folder, style="standard",
            height=32, padx=16, bg=BG).pack(side="right", padx=(0, 8))

        self.download_btn = None
        if kind == "translate":
            self.download_btn = Btn(
                actions, "下载", self._primary_action, style="accent",
                height=32, padx=18, bg=BG,
            )
            self.download_btn.pack(side="left")
            self._sync_download_btn()

        self.update_idletasks()
        self._place(master, geometry)
        self.deiconify()

        self.bind("<Escape>", lambda _e: self._close())
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: darken_titlebar(self))

    # --------------------------------------------------------
    # 布局
    # --------------------------------------------------------

    def _build_picker(self, body):
        chosen, device = models_setup.recommend()
        self._selected = chosen

        if device:
            hardware = (
                f"检测到 {device['name']} · "
                f"{device['total_mib'] / 1024:.0f}GB 显存"
            )
        else:
            hardware = "没有检测到可用的 GPU，将使用 CPU"

        tk.Label(
            body, text=f"{hardware}，推荐「{chosen['label']}」。",
            bg=BG, fg=TEXT_2, font=(FONT_UI, 9),
            anchor="w", justify="left", wraplength=540,
        ).pack(fill="x")

        rows = tk.Frame(body, bg=BG)
        rows.pack(fill="x", pady=(12, 0))

        for item in models_setup.REQUIRED:
            self._build_row(rows, item, item is chosen)

        tk.Label(
            body,
            text=f"也可以自己准备 gguf 模型，放进下面这个目录：\n"
                 f"{models_setup.target_dir()}",
            bg=BG, fg=TEXT_3, font=(FONT_UI, 9),
            anchor="w", justify="left", wraplength=540,
        ).pack(fill="x", pady=(12, 0))

    def _build_row(self, parent, item, recommended):
        frame = tk.Frame(parent, bg=LAYER, cursor="hand2")
        frame.pack(fill="x", pady=3)

        # 顶部对齐到标题那一行：整行居中会让圆点悬在标题和副标题之间
        mark = tk.Label(
            frame, text="○", bg=LAYER, fg=TEXT_3, font=(FONT_MONO, 9),
        )
        mark.pack(side="left", padx=(12, 10), pady=(11, 0), anchor="n")

        middle = tk.Frame(frame, bg=LAYER)
        middle.pack(side="left", fill="x", expand=True, pady=8, padx=(0, 16))

        head = tk.Frame(middle, bg=LAYER)
        head.pack(fill="x")

        title = tk.Label(
            head, text=item["label"], bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10, "bold"), anchor="w",
        )
        title.pack(side="left")

        note = tk.Label(
            middle, text=f"{item['tier']} · {item['note']}", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="w",
        )
        note.pack(fill="x", pady=(5, 0))

        # 徽章跟在模型名后面，右侧只留大小这一列，四行的数字才对得齐
        filename = item["filename"]

        badge_text = ""
        badge_color = TEXT_2

        if filename in self._installed:
            using = filename == self._current
            badge_text = "使用中" if using else "已安装"
            badge_color = ACCENT if using else TEXT_2
        elif recommended:
            badge_text = "推荐"
            badge_color = ACCENT

        badge = tk.Label(
            head, text=badge_text, bg=LAYER, fg=badge_color,
            font=(FONT_MONO, 7, "bold"),
        )
        badge.pack(side="left", padx=(8, 0), pady=(2, 0))

        size = item.get("size") or 0

        size_label = tk.Label(
            frame, text=human_size_bytes(size) if size else "—",
            bg=LAYER, fg=TEXT_2, font=(FONT_MONO, 8),
        )
        size_label.pack(side="right", padx=(0, 12))

        self._rows[item["key"]] = {
            "frame": frame, "mark": mark, "middle": middle,
            "head": head, "title": title, "note": note,
            "badge": badge, "size": size_label,
        }

        for widget in (frame, mark, middle, title, note):
            widget.bind("<Button-1>", lambda _e, key=item["key"]: self._select(key))

        self._paint_row(item["key"])

    def _paint_row(self, key):
        row = self._rows.get(key)
        if not row:
            return

        selected = self._selected is not None and self._selected["key"] == key
        background = LAYER_ALT if selected else LAYER

        try:
            for name in ("frame", "mark", "middle", "head", "title", "note", "badge", "size"):
                row[name].configure(bg=background)
            row["mark"].configure(
                text="●" if selected else "○",
                fg=ACCENT if selected else TEXT_3,
            )
            row["title"].configure(fg=TEXT if selected else TEXT_2)
        except tk.TclError:
            return

    def _build_missing(self, body, copy):
        tk.Label(
            body, text=copy["body"], bg=BG, fg=TEXT_2,
            font=(FONT_UI, 9), anchor="w", justify="left", wraplength=500,
        ).pack(fill="x")

        card = Card(body, radius=RADIUS, fill=LAYER, outline="",
                    padx=4, pady=4, bg=BG)
        card.pack(fill="x", pady=(14, 0))

        inner = tk.Frame(card.body, bg=LAYER)
        inner.pack(fill="x", padx=12, pady=10)

        tk.Label(
            inner, text=copy["folder"], bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7, "bold"), anchor="w",
        ).pack(fill="x")

        tk.Label(
            inner, text=str(models_setup.bundled_dir()),
            bg=LAYER, fg=TEXT, font=(FONT_MONO, 8),
            anchor="w", justify="left", wraplength=460,
        ).pack(fill="x", pady=(4, 0))

        names = "、".join(item["filename"] for item in self._missing)
        tk.Label(
            inner, text=names, bg=LAYER, fg=TEXT_2,
            font=(FONT_MONO, 8), anchor="w", justify="left", wraplength=460,
        ).pack(fill="x", pady=(8, 0))

    # --------------------------------------------------------
    # 交互
    # --------------------------------------------------------

    def _select(self, key):
        if self._worker is not None:
            return

        item = models_setup.by_key(key)
        if item is None:
            return

        self._selected = item
        for other in self._rows:
            self._paint_row(other)
        self._sync_download_btn()

    def _sync_download_btn(self):
        if self.download_btn is None or self._selected is None:
            return

        item = self._selected
        filename = item["filename"]
        installed = filename in self._installed

        if installed and filename == self._current:
            text, state, hint = "使用中", "disabled", ""
        elif installed:
            text, state, hint = "使用这个模型", "normal", ""
        else:
            text = f"下载 {item['label']}"

            has_url = bool(item.get("url"))
            state = "normal" if has_url else "disabled"
            hint = "" if has_url else "这一档暂未配置下载地址，请手动把文件放进上面那个目录。"

        self.download_btn.set_text(text)
        self.download_btn.set_state(state)

        if not self._cancelled:
            self.hint.configure(text=hint, fg=TEXT_3)

    def _primary_action(self):
        item = self._selected
        if item is None:
            return

        if item["filename"] in self._installed:
            self._use_model(item["filename"])
        else:
            self._start_download()

    def _use_model(self, filename):
        try:
            self.master._select_model(filename)
        except Exception:
            pass
        self._close()

    def _open_folder(self):
        if self._kind == "subtitle":
            models_setup.open_bundled_folder()
        else:
            models_setup.open_folder()

    def _place(self, master, geometry):
        """按给定的尺寸在主窗口上居中，一次到位。"""
        try:
            width, height = (int(v) for v in geometry.split("x"))
            x = master.winfo_rootx() + (master.winfo_width() - width) // 2
            y = master.winfo_rooty() + (master.winfo_height() - height) // 3
        except (ValueError, tk.TclError):
            return

        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    def _close(self):
        self._cancelled = True

        if self._kind == "translate":
            try:
                self.master._dismiss_translate_prompt()
            except Exception:
                pass

        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def _recheck(self):
        if self._kind == "subtitle":
            still = models_setup.missing_bundled()
        else:
            still = models_setup.missing()

        if not still:
            self._close()
            return

        self.hint.configure(text="仍然没有找到模型文件。", fg=DANGER)

    def _start_download(self):
        if self._worker is not None:
            return

        item = self._selected
        if item is None or not item.get("url"):
            self.hint.configure(text="这一档还没有配置下载地址，请手动放置文件。", fg=TEXT_3)
            return

        self.progress.pack(fill="x", pady=(12, 0))
        self.hint.configure(text="正在下载…", fg=TEXT_2)
        self.download_btn.set_state("disabled")

        def on_progress(done, total):
            self._queue.put(("progress", done, total))

        def work():
            try:
                models_setup.download(
                    item, on_progress=on_progress,
                    cancelled=lambda: self._cancelled,
                )
                self._queue.put(("done", 0, 0))
            except InterruptedError:
                self._queue.put(("cancelled", 0, 0))
            except Exception as exc:
                self._queue.put(("error", str(exc), 0))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()
        self._poll()

    def _poll(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        try:
            while True:
                kind, a, b = self._queue.get_nowait()

                if kind == "progress":
                    if b:
                        now = time.time()
                        if self._dl_t0 is None:
                            self._dl_t0 = now
                            self._dl_base = a

                        elapsed = max(0.001, now - self._dl_t0)
                        speed = max(0.0, (a - self._dl_base) / elapsed)
                        eta = (b - a) / speed if speed > 0 else 0

                        self.progress.set(a * 100.0 / b)
                        self.hint.configure(
                            text=(
                                f"{human_size_bytes(a)} / {human_size_bytes(b)}"
                                f"   ·   {human_size_bytes(speed)}/s"
                                f"   ·   剩余 {format_eta(eta)}"
                            ),
                            fg=TEXT_2,
                        )
                elif kind == "done":
                    self.hint.configure(text="下载完成，已切换到这个模型。", fg=ACCENT)
                    self.progress.set(100)
                    self._worker = None
                    if self._selected is not None:
                        self._installed.add(self._selected["filename"])
                        self._use_model(self._selected["filename"])
                    return
                elif kind == "cancelled":
                    self.hint.configure(text="已取消。", fg=TEXT_3)
                    self._worker = None
                    self._sync_download_btn()
                    return
                elif kind == "error":
                    self.hint.configure(text=f"下载失败：{a}", fg=DANGER)
                    self._worker = None
                    self._sync_download_btn()
                    return
        except queue.Empty:
            pass

        self.after(120, self._poll)


# ============================================================
# App
# ============================================================

class Onkoku(tk.Tk):

    def __init__(self):
        super().__init__()

        # 先藏起来，并且设成全透明：构建期间窗口要是已经映射出去，用户会先
        # 看到一个白框，再等 250ms 绘制完才有内容。透明状态下画完再显现，
        # 用户看到的第一帧就是完整界面。
        self.withdraw()

        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.minsize(1120, 810)
        self._center(1200, 840)
        self._set_icon()

        self.selected_video = None
        self.selected_mkv = None
        self.current_page = None

        self.busy = False
        self.job_name = ""
        self._process = None
        self._cancelled = False

        self.progress = None
        self.progress_text = None
        self.progress_value = None
        self.log_panel = None
        self.start_pill = None
        self.stages = []
        self._job_page = None
        self._pages = {}
        self._page_widgets = {}
        self._home_tick_job = None

        # 每个页面各存一份日志/进度/阶段状态。页面切换会重建控件，
        # 状态放在这里才不会丢，也不会串到另一个页面去。
        self._page_state = {
            "japanese": {
                "hint": "等待选择视频…",
                "log": [], "progress": 0.0, "text": "等待开始",
                "state": "idle", "stages": [],
            },
            "translate": {
                "hint": "等待选择日语字幕 MKV…",
                "log": [], "progress": 0.0, "text": "等待开始",
                "state": "idle", "stages": [],
            },
            "home": {
                "hint": "等待选择视频…",
                "log": [], "progress": 0.0, "text": "等待开始",
                "state": "idle", "stages": [],
            },
        }

        self.video_name = None
        self.video_meta = None
        self.mkv_name = None
        self.mkv_meta = None
        self.segmented = None
        self.engine_note = None
        self.model_box = None
        self.model_label = None
        self.model_size = None
        self._model_popup = None

        # 翻译引擎的状态得在页面构建之前就绪：界面在设置页，
        # 但翻译流程随时会读这几个变量（用户可能一次都没打开过设置页）。
        self._init_engine_state()

        self._queue = queue.Queue()
        self._pump_id = None
        self._page_anim = None
        self.page_host = None
        self._nav_items = {}

        self._timer_boosted = boost_timer_resolution()

        self._build_shell()
        self._pump()

        self.bind("<Control-Return>", lambda _e: self._start_current())
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # 双缓冲（WS_EX_COMPOSITED）在 Tk 上会引发重绘死循环，实测直接把
        # 进程挂死（CPU 100% 十几秒不返回），所以不能用。首页的闪烁另有原因，
        # 见 Bar.set 里「值没变就别重画」那段。

        self._goto("home")
        self.after(20, self._apply_dark_titlebar)
        self.after(300, self._apply_dark_titlebar)

        # 安装包不带翻译模型，首次启动提示一次
        self.after(900, self._check_models)

        # 透明状态下布局并画完首帧，再显现
        self.update_idletasks()
        self.deiconify()
        self.update()

        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

        self.update_idletasks()

    def _init_engine_state(self):
        config = self._read_config().setdefault("translation", {})

        self.engine_var = tk.StringVar(value=config.get("engine", "local"))
        self.model_var = tk.StringVar(
            value=config.get("model", "Hy-MT3-7B-Q4_K_M.gguf")
        )
        # 专名词表：喂给 whisper 的 initial_prompt，压同音误识别
        self.prompt_var = tk.StringVar(
            value=config.get("whisper_prompt", "")
        )
        # 多套 API 配置：老配置里只有一个 api_url/api_key/api_model，
        # 第一次读的时候把它迁成「默认」这一条，免得用户重填。
        configs = config.get("apis") or []

        if not configs:
            configs = [{
                "name": "默认",
                "url": config.get("api_url", "http://127.0.0.1:8080/v1/chat/completions"),
                "key": config.get("api_key", ""),
                "model": config.get("api_model", ""),
            }]

        index = config.get("api_active", 0)

        try:
            index = int(index)
        except (TypeError, ValueError):
            index = 0

        if not 0 <= index < len(configs):
            index = 0

        self.api_configs = configs
        self.api_active = index

        active = configs[index]
        self.api_url_var = tk.StringVar(value=active.get("url", ""))
        self.api_key_var = tk.StringVar(value=active.get("key", ""))
        self.api_model_var = tk.StringVar(value=active.get("model", ""))

    def _check_models(self):
        if self.busy or not self.winfo_exists():
            return

        try:
            # 字幕模型随「字幕模型包」安装，缺了连语音识别都做不了，优先提示
            missing_sub = models_setup.missing_bundled()
            if missing_sub:
                ModelDialog(self, missing_sub, kind="subtitle")
                return

            missing = models_setup.missing()
            dismissed = (
                self._read_config()
                .get("translation", {})
                .get("setup_dismissed", False)
            )
            # 用户自己放了别的量化版本、或者点过「稍后」，都别再打扰
            if missing and not models_setup.has_any_model() and not dismissed:
                ModelDialog(self, missing, kind="translate")
        except tk.TclError:
            pass

    # --------------------------------------------------------
    # Window
    # --------------------------------------------------------

    def _center(self, width, height):
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _set_icon(self):
        self.logo_image = None

        if not LOGO_PATH.exists():
            return

        try:
            # assets/logo.png 是 32×32 的成品图标：窗口 / 任务栏 / 对话框用它，
            # 左上角品牌位也直接用同一个。不在运行时缩放——PhotoImage 只有
            # subsample，而 subsample 是点采样，从大图缩下来边缘会锯齿。
            image = tk.PhotoImage(file=str(LOGO_PATH))
            self.logo_image = image
            # default=True：后面弹出的对话框（模型提示等）自动继承这个图标，
            # 否则子窗口左上角会是 Tk 默认的羽毛
            self.iconphoto(True, image)
        except Exception:
            self.logo_image = None

    def _apply_dark_titlebar(self):
        darken_titlebar(self)

    def _on_close(self):
        # 输入框还带着焦点时直接点右上角关闭，FocusOut 不一定来得及触发，
        # 专名词表之类的改动会丢。退出前补存一次
        try:
            self._save_translation_config()
        except Exception:
            pass

        if self.busy:
            if not messagebox.askyesno(
                "任务进行中",
                "当前任务仍在运行，确定要退出吗？\n\n"
                "退出会同时结束转录 / 翻译进程，包括正在占用显存的翻译引擎。",
            ):
                return

            # 必须连子进程一起收：否则 llama-server 会留在后台占着显存
            self._cancelled = True
            paths.kill_tree(self._process.pid if self._process else None)

        if self._pump_id is not None:
            try:
                self.after_cancel(self._pump_id)
            except tk.TclError:
                pass

        cancel_after(self, "_page_anim")

        if getattr(self, "_timer_boosted", False):
            release_timer_resolution()

        self.destroy()

    # --------------------------------------------------------
    # Thread -> UI queue
    # --------------------------------------------------------

    def _ui(self, callback):
        self._queue.put(callback)

    def _pump(self):
        try:
            while True:
                callback = self._queue.get_nowait()
                try:
                    callback()
                except tk.TclError:
                    pass
                except Exception:
                    pass
        except queue.Empty:
            pass

        try:
            self._pump_id = self.after(60, self._pump)
        except tk.TclError:
            self._pump_id = None

    # --------------------------------------------------------
    # Shell
    # --------------------------------------------------------

    def _build_shell(self):
        sidebar = tk.Frame(self, bg=SIDEBAR, width=SIDEBAR_W)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=SIDEBAR, height=62)
        brand.pack(fill="x")
        brand.pack_propagate(False)

        if self.logo_image is not None:
            tk.Label(brand, image=self.logo_image, bg=SIDEBAR).place(x=18, y=13)
        else:
            tk.Label(
                brand, text="[ST]", bg=SIDEBAR, fg=ACCENT,
                font=(FONT_MONO, 10, "bold"),
            ).place(x=20, y=22)

        tk.Label(
            brand, text="Onkoku", bg=SIDEBAR, fg=TEXT,
            font=(FONT_UI, 13, "bold"),
        ).place(x=56, y=8)

        tk.Label(
            brand, text="LOCAL PIPELINE", bg=SIDEBAR, fg=TEXT_3,
            font=(FONT_MONO, 7),
        ).place(x=57, y=35)

        nav = tk.Frame(sidebar, bg=SIDEBAR)
        nav.pack(fill="x", pady=(10, 0))

        for index, key, title in (
            ("01", "home", "工作台"),
            ("02", "japanese", "日语字幕"),
            ("03", "translate", "字幕翻译"),
            ("04", "settings", "设置"),
        ):
            item = NavItem(nav, index, title, lambda k=key: self._goto(k), bg=SIDEBAR)
            item.pack(fill="x", padx=8, pady=1)
            self._nav_items[key] = item

        footer = tk.Frame(sidebar, bg=SIDEBAR)
        footer.pack(side="bottom", fill="x", padx=20, pady=16)

        self.status = StatusDot(footer, bg=SIDEBAR)
        self.status.pack(anchor="w")

        tk.Label(
            footer, text=f"v{APP_VERSION}  ·  OFFLINE", bg=SIDEBAR, fg=TEXT_3,
            font=(FONT_MONO, 7),
        ).pack(anchor="w", pady=(8, 0))

        tk.Frame(self, bg=STROKE_SOFT, width=1).pack(side="left", fill="y")

        self.main = tk.Frame(self, bg=BG)
        self.main.pack(side="left", fill="both", expand=True)

        self._init_resize_freeze()

    # --------------------------------------------------------
    # Navigation
    # --------------------------------------------------------

    @staticmethod
    def _mouse_down():
        """左键是否还按着。拖窗口边框时 Windows 接管鼠标，Tk 收不到按下/松开。"""

        try:
            import ctypes

            return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            return False

    def _init_resize_freeze(self):
        """拖动窗口时按 65ms 一档跟随，松手再做最后一次精确对齐。

        走过的弯路记一下：

        - 每帧都重排：一帧 78ms，追不上，卡。
        - 完全冻结、松手才动：不卡了，但内容「死」在拖动过程中，用户觉得失控。
        - 隐藏内容：闪。

        所以取中间：拖动期间容器仍然是固定像素（这样 Tk 不会每像素重排一次），
        但每 65ms 主动把它拉到当前窗口尺寸——约 15 FPS 的跟随，看得见在动，
        又不会把自己拖死。
        """

        self._freeze_state = {
            "frozen": False,
            "job": None,
            "last_size": (-1, -1),
            "last_apply": 0.0,
            "pending": None,
            "settle": None,
            "busy": False,
            "applied": None,
        }

        def restore_relative(host):
            host.place_configure(
                x=0, y=0, width="", height="", relwidth=1, relheight=1
            )

        def apply_size():
            state = self._freeze_state
            state["job"] = None

            host = self._pages.get(self.current_page)

            if host is None or not host.winfo_ismapped() or state["pending"] is None:
                return

            if state["busy"]:
                # 上一帧还没排完。再来一次只会把几何变更堆起来，
                # 内容就变成「落后一段、然后成批追赶」——看着就是一顿一顿的
                return

            width, height = state["pending"]
            state["busy"] = True
            state["applied"] = state["pending"]
            state["last_apply"] = time.perf_counter()

            host.place_configure(
                x=0, y=0, width=max(1, width), height=max(1, height),
                relwidth="", relheight="",
            )

            def release():
                # 排完这一帧再放开，并且如果期间尺寸又变了，立刻跟上最新值
                state["busy"] = False

                if state["pending"] != state["applied"] and state["frozen"]:
                    apply_size()

            try:
                self.main.after_idle(release)
            except tk.TclError:
                state["busy"] = False

        def thaw():
            state = self._freeze_state

            if state["job"] is not None:
                try:
                    self.main.after_cancel(state["job"])
                except tk.TclError:
                    pass
                state["job"] = None

            state["settle"] = None

            if not state["frozen"]:
                return

            if self._mouse_down():
                # 还在拖就继续跟，别急着收尾
                state["job"] = self.main.after(60, thaw)
                return

            state["frozen"] = False
            host = self._pages.get(self.current_page)

            if host is not None and host.winfo_ismapped():
                # 最后一步用相对布局精确贴合，避免累积误差
                restore_relative(host)

        def on_main_configure(event):
            state = self._freeze_state
            size = (event.width, event.height)

            if size == state["last_size"]:
                return

            state["last_size"] = size

            if getattr(self, "_page_anim", None) is not None:
                return

            host = self._pages.get(self.current_page)

            if host is None or not host.winfo_ismapped():
                return

            if not state["frozen"]:
                width, height = host.winfo_width(), host.winfo_height()

                if width > 1 and height > 1:
                    state["frozen"] = True
                    host.place_configure(
                        x=0, y=0, width=width, height=height,
                        relwidth="", relheight="",
                    )

            state["pending"] = (max(1, event.width), max(1, event.height))

            # Leading + interval 节流：第一下立刻跟，之后最快 65ms 一次
            elapsed = (time.perf_counter() - state["last_apply"]) * 1000

            # 空闲就立刻跟上最新尺寸；忙就等 release 里自动接上
            if not state["busy"]:
                if state["job"] is not None:
                    try:
                        self.main.after_cancel(state["job"])
                    except tk.TclError:
                        pass
                    state["job"] = None

                self.main.after_idle(apply_size)

            if state["settle"] is not None:
                try:
                    self.main.after_cancel(state["settle"])
                except tk.TclError:
                    pass
            state["settle"] = self.main.after(RESIZE_SETTLE_MS, thaw)

        state = self._freeze_state
        self._thaw_page = thaw
        self.main.bind("<Configure>", on_main_configure, add="+")

    def _goto(self, page, animate=True):
        """切页。每个页面只构建一次，之后只切换显示。

        以前每切一次就销毁重建整页：销毁 34ms + 构建 60ms，按下之后要空转
        90ms 才开始滑动，手感就是"卡一下再动"。现在首次进入才构建，之后
        只 place 一下，切换基本无感。
        """
        self.current_page = page

        for key, item in self._nav_items.items():
            item.set_active(key == page)

        cancel_after(self, "_page_anim")

        if hasattr(self, "_thaw_page"):
            self._thaw_page()

        rail = getattr(self, "_scroll_rail", None)

        if rail is not None:
            if page == "settings":
                rail.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne", width=12)
                # Canvas 把 lift 覆盖成了 tag_raise，得绕到底层命令
                rail.tk.call("raise", rail._w)
            else:
                rail.place_forget()

        host = self._pages.get(page)

        if host is None:
            host = tk.Frame(self.main, bg=BG)
            self._pages[page] = host

            previous_host = self.page_host
            self.page_host = host

            self.progress = None
            self.progress_text = None
            self.progress_value = None
            self.log_panel = None
            self.start_pill = None
            self.stages = []

            builder = {
                "home": self._page_home,
                "japanese": self._page_japanese,
                "translate": self._page_translate,
                "settings": self._page_settings,
            }.get(page)

            if builder is not None:
                builder()

            self._page_widgets[page] = {
                "progress": self.progress,
                "progress_text": self.progress_text,
                "progress_value": self.progress_value,
                "log_panel": self.log_panel,
                "start_pill": self.start_pill,
                "stages": self.stages,
            }

            self.page_host = previous_host

        # 把这一页的控件引用装回 self，进度和日志都靠它们定位
        widgets = self._page_widgets.get(page)

        if widgets is None:
            self.progress = None
            self.progress_text = None
            self.progress_value = None
            self.log_panel = None
            self.start_pill = None
            self.stages = []
        else:
            for name, value in widgets.items():
                setattr(self, name, value)

        for other_page, other in self._pages.items():
            if other is not host:
                other.place_forget()

        host.place(x=0, y=0, relwidth=1, relheight=1)
        self.page_host = host

        self._sync_page_state(page)

        if page == "home" and getattr(self, "_home_tick_job", None) is None:
            self._home_tick_job = self.after(200, self._home_tick)

        if animate:
            self._slide_page()

    def _slide_page(self):
        """页面进场：从下方 88px 处上滑归位。

        对应 WinUI 的 EntranceNavigationTransitionInfo（NavigationView 默认
        的页面切换）：上滑 + 减速。88px 让位移足够明显；底部动作按钮在起始帧
        完全落在窗口下沿之外，所以是"整块升上来"，不会被切掉一半。
        300ms 配 ease_soft，单帧最大跳变约 15px，够快但不散。
        """
        offset = 88
        self.page_host.place_configure(x=0, y=offset)

        def frame(p):
            self.page_host.place_configure(
                x=0, y=round(offset * (1.0 - p)),
            )

        run_tween(self, 300, frame, attr="_page_anim", curve=ease_soft)

    # 兼容旧调用
    def show_home(self):
        self._goto("home")

    def show_japanese(self):
        self._goto("japanese")

    def show_translate(self):
        self._goto("translate")

    # --------------------------------------------------------
    # Small helpers
    # --------------------------------------------------------

    def _alive(self, widget):
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except (tk.TclError, AttributeError):
            return False

    def _page_body(self):
        body = tk.Frame(self.page_host, bg=BG)
        body.pack(fill="both", expand=True, padx=PAGE_PAD, pady=(26, 22))
        return body

    def _scroll_body(self):
        """可滚动页面容器 + 悬浮胶囊滚动条。

        两个关键点（Gemini 审计后改的）：

        1. 滚动条用 place 悬浮在最右侧，不占布局宽度。原来它挤掉 10px，
           卡片就得跟着变窄，视觉上永远差一口气。
        2. 拖动窗口时把内嵌窗口整个藏起来。45 个子控件 = 45 个原生 HWND，
           每个都要同步重绘一遍，Windows 的 WM_SIZE → WM_PAINT 是阻塞式
           模态循环，Tk 追不上就掉帧。藏起来只剩空 Canvas，一帧从 78ms
           掉到 31ms，松手后 60ms 再恢复。
        """

        wrap = tk.Frame(self.page_host, bg=BG)
        wrap.pack(fill="both", expand=True)

        canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0)
        canvas.pack(fill="both", expand=True)

        # 挂在 self.main 而不是 wrap 里：拖动窗口时页面容器会被冻结成固定像素，
        # 滚动条要是跟着它，就会停在旧位置、和窗口右边框脱节。挂在 main 上才能
        # 一直贴着窗口边缘，像原生滚动条那样。
        rail = tk.Canvas(self.main, bg=BG, width=12, highlightthickness=0, bd=0)
        rail.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne", width=12)

        self._scroll_rail = rail

        thumb = rail.create_line(0, 0, 0, 0, width=3, fill="#3a3a3a", capstyle="round")

        body = tk.Frame(canvas, bg=BG)
        window = canvas.create_window((0, 0), window=body, anchor="nw")

        content = tk.Frame(body, bg=BG)
        content.pack(fill="both", expand=True, padx=PAGE_PAD, pady=(26, 22))

        state = {
            "canvas_w": -1,
            "canvas_h": -1,
            "body_h": -1,
            "body_w": -1,
            "shown": False,
            "hover": False,
            "dragging": False,
            "hide_job": None,
            "fade_job": None,
            "job": None,
            "pending": None,
            "thumb_w": 3,
            "thumb_color": "#3a3a3a",
        }

        def cancel_job(key):
            job = state.get(key)

            if job is not None:
                try:
                    rail.after_cancel(job)
                except tk.TclError:
                    pass
                state[key] = None

        def lerp_hex(c1, c2, t):
            r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
            r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
            return "#%02x%02x%02x" % (
                int(r1 + (r2 - r1) * t),
                int(g1 + (g2 - g1) * t),
                int(b1 + (b2 - b1) * t),
            )

        def fade_out(step=0, total=6):
            if state["hover"] or state["dragging"]:
                return

            if step >= total:
                rail.itemconfigure(thumb, state="hidden")
                state["shown"] = False
                state["fade_job"] = None
                return

            colour = lerp_hex(state["thumb_color"], BG, (step + 1) / total)
            rail.itemconfigure(thumb, fill=colour)
            state["fade_job"] = rail.after(22, lambda: fade_out(step + 1, total))

        def schedule_hide():
            cancel_job("hide_job")
            cancel_job("fade_job")

            if not state["hover"] and not state["dragging"]:
                state["hide_job"] = rail.after(1000, fade_out)

        def update_thumb(*_args):
            view = max(1, canvas.winfo_height())
            total = max(1, state["body_h"] if state["body_h"] > 0 else body.winfo_reqheight())

            if total <= view + 2:
                cancel_job("hide_job")
                cancel_job("fade_job")

                if state["shown"]:
                    rail.itemconfigure(thumb, state="hidden")
                    state["shown"] = False
                return

            cancel_job("fade_job")

            # 拇指画在 rail 上，就用 rail 的高度算，拖动时两者高度不一致也不会错位
            rail_h = max(1, rail.winfo_height())
            height = max(36, int(rail_h * view / total))

            # yview()[0] 是「偏移量 / 内容总高」的比例，不能直接当像素用。
            # 先还原成像素偏移，再按可移动轨道（total - view）映射到轨道高度，
            # 否则滑块滚两下就贴到底了。
            offset = canvas.yview()[0] * total
            room = max(1, total - view)
            top = int(offset / room * max(0, rail_h - height))

            pad = state["thumb_w"] / 2 + 2
            x = 8 if state["thumb_w"] == 3 else 7

            rail.coords(thumb, x, top + pad, x, top + height - pad)
            rail.itemconfigure(
                thumb, width=state["thumb_w"], fill=state["thumb_color"], state="normal"
            )
            state["shown"] = True
            schedule_hide()

        def on_canvas_configure(event):
            width, height = max(1, event.width), max(1, event.height)
            state["pending"] = (width, height)

            # 外层已经按 65ms 一档在节流了，这里再攒就变成「拖动时内容不动、
            # 停手才跳过去」。直接跟着外层走，宽度一变就重排。
            cancel_job("job")
            apply_size()

        def apply_size():
            state["job"] = None

            if not state.get("pending"):
                return

            width, height = state["pending"]

            if width != state["canvas_w"]:
                state["canvas_w"] = width
                canvas.itemconfigure(window, width=width)

            if height != state["canvas_h"]:
                state["canvas_h"] = height
                update_thumb()

        def on_body_configure(event):
            body_h = max(1, event.height)
            body_w = max(1, event.width)

            # 宽度也要跟着更新：首次布局时 body 还很窄，只记高度会让
            # scrollregion 永远是那个窄值
            if body_h != state["body_h"] or body_w != state.get("body_w", -1):
                state["body_h"] = body_h
                state["body_w"] = body_w
                canvas.configure(scrollregion=(0, 0, body_w, body_h))
                update_thumb()

        canvas.configure(yscrollcommand=update_thumb)
        canvas.bind("<Configure>", on_canvas_configure)
        body.bind("<Configure>", on_body_configure)

        def wheel(event):
            if state["body_h"] > state["canvas_h"] + 2:
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        def bind_wheel_tree(widget):
            widget.bind("<MouseWheel>", wheel)
            for child in widget.winfo_children():
                bind_wheel_tree(child)

        canvas.bind("<MouseWheel>", wheel)
        bind_wheel_tree(content)
        self._scroll_refresh_wheel = lambda: bind_wheel_tree(content)

        drag = {"y": 0, "offset": 0.0}

        def press(event):
            state["dragging"] = True
            cancel_job("hide_job")
            cancel_job("fade_job")
            drag["y"] = event.y_root
            drag["offset"] = canvas.yview()[0] * max(1, state["body_h"])
            state["thumb_w"] = 5
            state["thumb_color"] = "#8e8e93"
            update_thumb()

        def release(_event):
            state["dragging"] = False

            if not state["hover"]:
                state["thumb_w"] = 3
                state["thumb_color"] = "#3a3a3a"
            update_thumb()

        def move(event):
            if not state["dragging"]:
                return

            view = max(1, state["canvas_h"])
            total = max(1, state["body_h"])

            # 滑块移 1px，内容滚 view/total 的比例，手感才对
            moved = (event.y_root - drag["y"]) * total / view
            canvas.yview_moveto(min(1.0, max(0.0, (drag["offset"] + moved) / total)))

        def rail_enter(_event):
            state["hover"] = True
            cancel_job("hide_job")
            cancel_job("fade_job")
            state["thumb_w"] = 5
            state["thumb_color"] = "#6e6e73"
            update_thumb()

        def rail_leave(_event):
            state["hover"] = False

            if not state["dragging"]:
                state["thumb_w"] = 3
                state["thumb_color"] = "#3a3a3a"
                update_thumb()

        rail.bind("<ButtonPress-1>", press)
        rail.bind("<ButtonRelease-1>", release)
        rail.bind("<B1-Motion>", move)
        rail.bind("<Enter>", rail_enter)
        rail.bind("<Leave>", rail_leave)

        return content

    def _page_header(self, parent, eyebrow, title, desc):
        tk.Label(
            parent, text=eyebrow, bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"), anchor="w",
        ).pack(fill="x")

        tk.Label(
            parent, text=title, bg=BG, fg=TEXT,
            font=(FONT_UI, 20, "bold"), anchor="w",
        ).pack(fill="x", pady=(9, 6))

        tk.Label(
            parent, text=desc, bg=BG, fg=TEXT_2,
            font=(FONT_UI, 9), anchor="w",
        ).pack(fill="x")

    def _group(self, parent, title, note=None):
        """分组标题。调用方负责 .pack()，以便控制顺序。"""
        row = tk.Frame(parent, bg=BG)

        tk.Label(
            row, text="▪", bg=BG, fg=ACCENT, font=(FONT_MONO, 7),
        ).pack(side="left", padx=(0, 7))

        tk.Label(
            row, text=title, bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"),
        ).pack(side="left")

        if note:
            tk.Label(
                row, text=note, bg=BG, fg=TEXT_3,
                font=(FONT_MONO, 7),
            ).pack(side="right")

        return row

    def _setting_row(self, parent, title, desc=None, control=None, divider=True):
        row = tk.Frame(parent, bg=LAYER)
        row.pack(fill="x", padx=12, pady=(12, 12))

        left = tk.Frame(row, bg=LAYER)
        left.pack(side="left", fill="x", expand=True)

        tk.Label(
            left, text=title, bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        ).pack(fill="x")

        if desc:
            tk.Label(
                left, text=desc, bg=LAYER, fg=TEXT_3,
                font=(FONT_MONO, 8), anchor="w",
            ).pack(fill="x", pady=(4, 0))

        if control is not None:
            control.pack(side="right", padx=(14, 0))

        if divider:
            tk.Frame(parent, bg=STROKE_SOFT, height=1).pack(fill="x", padx=12)

        return row

    def _tile(self, parent, text, size=38, fg=ACCENT, bg=LAYER_ALT):
        canvas = tk.Canvas(
            parent, width=size, height=size, bg=parent.cget("bg"),
            highlightthickness=0, bd=0,
        )
        round_rect(canvas, 0, 0, size, size, 8, fill=bg, outline="")
        canvas.create_text(
            size / 2, size / 2 + 1, text=text, fill=fg,
            font=(FONT_MONO, 11, "bold"),
        )
        return canvas

    def _stat(self, parent, label, value, ok=True):
        box = tk.Frame(parent, bg=LAYER)

        tk.Label(
            box, text=label, bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7, "bold"),
        ).pack(anchor="w")

        tk.Label(
            box, text=value, bg=LAYER,
            fg=TEXT if ok else DANGER,
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w", pady=(5, 0))

        return box

    # --------------------------------------------------------
    # Config
    # --------------------------------------------------------

    def _default_config(self):
        return {
            "transcription": {
                "tier": paths.DEFAULT_TRANSCRIBE_TIER,
            },
            "translation": {
                "engine": "local",
                "model": "Hy-MT3-7B-Q4_K_M.gguf",
                "api_url": "http://127.0.0.1:8080/v1/chat/completions",
                "api_key": "",
                "api_model": "",
                "setup_dismissed": False,
            }
        }

    def _read_config(self):
        if not CONFIG_FILE.exists():
            config = self._default_config()
            self._write_config(config)
            return config

        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            return self._default_config()

    def _dismiss_translate_prompt(self):
        """用户点过「稍后」就记下来，下次启动不再弹。"""
        config = self._read_config()
        config.setdefault("translation", {})["setup_dismissed"] = True
        self._write_config(config)

    def _write_config(self, config):
        try:
            CONFIG_FILE.write_text(
                json.dumps(config, ensure_ascii=False, indent=4),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _local_models(self):
        if not MODEL_DIR.exists():
            return []

        return sorted(
            (path for path in MODEL_DIR.glob("*.gguf") if path.is_file()),
            key=lambda path: path.name.lower(),
        )

    # --------------------------------------------------------
    # Page: home
    # --------------------------------------------------------

    def _page_home(self):
        body = self._page_body()

        self._page_header(
            body,
            "WORKBENCH  /  01",
            "字幕工作台",
            "本地离线的日语字幕流水线：识别、断句、翻译、封装",
        )

        config = self._read_config().get("translation", {})
        models = self._local_models()

        banner = Card(body, radius=RADIUS, fill=LAYER, outline="",
                      padx=4, pady=4)
        banner.pack(fill="x", pady=(22, 0))

        inner = tk.Frame(banner.body, bg=LAYER)
        inner.pack(fill="x", padx=16, pady=14)

        head = tk.Frame(inner, bg=LAYER)
        head.pack(fill="x")

        text = tk.Frame(head, bg=LAYER)
        text.pack(side="left", fill="x", expand=True)

        tk.Label(
            text, text="一键出片", bg=LAYER, fg=TEXT,
            font=(FONT_UI, 13, "bold"), anchor="w",
        ).pack(fill="x")

        tk.Label(
            text,
            text="选一个视频，识别日语、翻译中文、封成双语 MKV",
            bg=LAYER, fg=TEXT_3, font=(FONT_UI, 9), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        self.start_pill = Btn(
            head, "选择视频并开始", self._start_oneshot_from_home,
            style="accent", height=34, padx=20, bg=LAYER,
        )
        self.start_pill.pack(side="right", padx=(16, 0))

        foot = tk.Frame(inner, bg=LAYER)
        foot.pack(fill="x", pady=(12, 0))

        self.progress = Bar(foot, height=5, bg=LAYER)
        self.progress.pack(fill="x")

        prow = tk.Frame(foot, bg=LAYER)
        prow.pack(fill="x", pady=(7, 0))

        self.progress_text = tk.Label(
            prow, text="等待开始", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), anchor="w",
        )
        self.progress_text.pack(side="left")

        self.progress_value = tk.Label(
            prow, text="0%", bg=LAYER, fg=ACCENT,
            font=(FONT_MONO, 8, "bold"),
        )
        self.progress_value.pack(side="right")

        cards = tk.Frame(body, bg=BG)
        cards.pack(fill="x", pady=(14, 0))

        cards.grid_columnconfigure(0, weight=1, uniform="home")
        cards.grid_columnconfigure(1, minsize=14)
        cards.grid_columnconfigure(2, weight=1, uniform="home")
        cards.grid_rowconfigure(0, minsize=300)

        self._home_card(
            cards, 0, "JA", "日语字幕", "VIDEO → JAPANESE SUBTITLE",
            "语音识别 → VAD 分段 → SRT 断句 → 封装 MKV",
            ["WHISPER", "VAD", "SRT", "MKV"],
            "输出  *.ja.mkv",
            lambda: self._goto("japanese"),
        )

        self._home_card(
            cards, 2, "ZH", "字幕翻译", "JAPANESE → CHINESE",
            "将已有日语字幕翻译为简体中文，输出双语 MKV",
            ["LOCAL 7B", "API", "BILINGUAL"],
            "输出  *.ja.zh.mkv",
            lambda: self._goto("translate"),
        )

        footer = tk.Frame(body, bg=BG)
        footer.pack(side="bottom", fill="x")

        tk.Frame(footer, bg=STROKE_SOFT, height=1).pack(fill="x", pady=(0, 12))

        row = tk.Frame(footer, bg=BG)
        row.pack(fill="x")

        tk.Label(
            row, text="© 2026 REN   ·   GPT-5.6 LUNA × DeepSeek-V4.1-Flash",
            bg=BG, fg=TEXT_3, font=(FONT_MONO, 7),
        ).pack(side="left")

        tk.Label(
            row,
            text=f"{config.get('engine', 'local').upper()}  ·  {config.get('model', '-')}",
            bg=BG, fg=TEXT_3, font=(FONT_MONO, 7),
        ).pack(side="right")

        # 与上面两张功能卡同列对齐的状态卡：字幕下面放字幕，翻译下面放翻译
        status_row = tk.Frame(body, bg=BG)
        status_row.pack(fill="x", pady=(14, 0))

        status_row.grid_columnconfigure(0, weight=1, uniform="home")
        status_row.grid_columnconfigure(1, minsize=14)
        status_row.grid_columnconfigure(2, weight=1, uniform="home")
        status_row.grid_rowconfigure(0, minsize=104)

        self._status_rows = {}

        self._home_status_card(
            status_row, 0, "japanese", "日语字幕", "VIDEO → JA"
        )
        self._home_status_card(
            status_row, 2, "translate", "字幕翻译", "JA → ZH"
        )

        cancel_after(self, "_home_tick_job")
        self._home_tick_job = self.after(200, self._home_tick)


    def _home_status_card(self, parent, column, key, title, subtitle):
        """一张卡对应一条流水线：状态、进度条、当前步骤。

        数据读 _page_state——那是每一页自己的进度状态，所以两张卡能同时
        显示两个模块，和当前停在哪一页无关。
        """
        card = Card(parent, radius=RADIUS, fill=LAYER, outline="",
                    padx=4, pady=4)
        card.grid(row=0, column=column, sticky="nsew")

        body = tk.Frame(card.body, bg=LAYER)
        body.pack(fill="both", expand=True, padx=14, pady=12)

        line = tk.Frame(body, bg=LAYER)
        line.pack(fill="x")

        name = tk.Label(
            line, text=title, bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10, "bold"), anchor="w",
        )
        name.pack(side="left")

        tk.Label(
            line, text=subtitle, bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7), anchor="w",
        ).pack(side="left", padx=(8, 0))

        state = tk.Label(
            line, text="IDLE", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7, "bold"), anchor="e",
        )
        state.pack(side="right")

        bar = Bar(body, height=5, bg=LAYER)
        bar.pack(fill="x", pady=(14, 0))

        step = tk.Label(
            body, text="等待开始", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 8), anchor="w",
        )
        step.pack(fill="x", pady=(9, 0))

        self._status_rows[key] = {"state": state, "bar": bar, "step": step}

    STATUS_STYLES = {
        "idle": ("IDLE", TEXT_3),
        "running": ("RUNNING", ACCENT),
        "done": ("DONE", ACCENT),
        "error": ("FAILED", DANGER),
        "cancelled": ("CANCELLED", TEXT_2),
    }

    def _home_tick(self):
        """首页可见时轮询两条流水线的状态，切走就停。"""
        if not self.winfo_exists() or self.current_page != "home":
            self._home_tick_job = None
            return

        for key, row in getattr(self, "_status_rows", {}).items():
            state = self._page_state.get(key) or {}

            label, color = self.STATUS_STYLES.get(
                state.get("state", "idle"), ("IDLE", TEXT_3)
            )

            if self._alive(row["state"]):
                row["state"].configure(text=label, fg=color)

            if self._alive(row["bar"]):
                row["bar"].set(state.get("progress", 0.0))

            if self._alive(row["step"]):
                row["step"].configure(text=state.get("text") or "等待开始")

        self._home_tick_job = self.after(280, self._home_tick)

    def _home_card(self, parent, column, glyph, title, subtitle,
                   description, chips, footnote, command):
        card = Card(parent, radius=RADIUS, fill=LAYER, outline="",
                    padx=4, pady=4)
        card.grid(row=0, column=column, sticky="nsew")

        body = tk.Frame(card.body, bg=LAYER)
        body.pack(fill="both", expand=True, padx=14, pady=14)

        self._tile(body, glyph).pack(anchor="w")

        tk.Label(
            body, text=title, bg=LAYER, fg=TEXT,
            font=(FONT_UI, 15, "bold"), anchor="w",
        ).pack(fill="x", pady=(14, 4))

        tk.Label(
            body, text=subtitle, bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="w",
        ).pack(fill="x")

        tk.Label(
            body, text=description, bg=LAYER, fg=TEXT_2,
            font=(FONT_UI, 9), anchor="w", justify="left", wraplength=380,
        ).pack(fill="x", pady=(12, 0))

        chip_row = tk.Frame(body, bg=LAYER)
        chip_row.pack(fill="x", pady=(14, 0))

        for text in chips:
            Chip(chip_row, text, bg=LAYER).pack(side="left", padx=(0, 6))

        tk.Frame(body, bg=LAYER).pack(fill="both", expand=True)

        tk.Frame(body, bg=STROKE_SOFT, height=1).pack(fill="x", pady=(14, 10))

        foot = tk.Frame(body, bg=LAYER)
        foot.pack(fill="x")

        tk.Label(
            foot, text=footnote, bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 8),
        ).pack(side="left")

        # 卡片不描边，按钮常驻边框，和其它按钮保持同一套观感
        Btn(foot, "进入", command, style="standard",
            height=28, padx=12, bg=LAYER).pack(side="right")

    def _page_settings(self):
        body = self._scroll_body()

        self._page_header(
            body,
            "SYSTEM  /  04",
            "设置",
            "硬件、运行库与模型",
        )

        def section(title, note=None):
            self._group(body, title, note).pack(fill="x", pady=(20, 8))
            card = Card(body, radius=RADIUS, fill=LAYER, outline="", padx=4, pady=4)
            card.pack(fill="x")
            inner = tk.Frame(card.body, bg=LAYER)
            inner.pack(fill="x", padx=14, pady=12)
            return inner

        # ---------------- 硬件 ----------------
        hardware = section("HARDWARE")

        device = models_setup.detect_device()

        if device:
            rows = [
                ("显卡", device["name"]),
                ("显存", f'{device["total_gb"]} GB  ·  当前可用 {round(device["free_mib"] / 1024, 1)} GB'),
                ("后端", device["id"]),
            ]
        else:
            rows = [
                ("显卡", "未检测到可用的 GPU 后端"),
                ("运行", "纯 CPU 模式，速度会慢很多"),
            ]

        for index, (label, value) in enumerate(rows):
            row = tk.Frame(hardware, bg=LAYER)
            row.pack(fill="x", pady=(0 if index == 0 else 6, 0))

            tk.Label(
                row, text=label, bg=LAYER, fg=TEXT_3,
                font=(FONT_UI, 9), width=5, anchor="w",
            ).pack(side="left")

            tk.Label(
                row, text=value, bg=LAYER, fg=TEXT,
                font=(FONT_UI, 10), anchor="w",
            ).pack(side="left")

        # 运行库状态：原来在首页底部单独占一块，和硬件同属「这台机器
        # 现在能不能跑」，合并到这里
        tk.Frame(hardware, bg=STROKE_SOFT, height=1).pack(
            fill="x", pady=(14, 12)
        )

        env = tk.Frame(hardware, bg=LAYER)
        env.pack(fill="x")

        # 运行库装在程序目录里（{app}\runtime），不是用户数据目录。
        # 写死 APP_DATA/"runtime" 会在装好之后仍然显示 MISSING。
        runtime = paths.RUNTIME_DIR
        models_count = len(self._local_models())

        items = [
            ("FFMPEG", runtime / "ffmpeg" / "ffmpeg.exe", None),
            ("WHISPER", runtime / "whisper" / "whisper-cli.exe", None),
            ("LLAMA", runtime / "llama" / "llama-server.exe", None),
            ("MODELS", MODEL_DIR, models_count),
        ]

        for column, (name, path, count) in enumerate(items):
            env.grid_columnconfigure(column, weight=1, uniform="env")

            ok = path.exists() and (count is None or count > 0)
            detail = (
                f"{count} {'FILE' if count == 1 else 'FILES'}"
                if count is not None
                else ("READY" if ok else "MISSING")
            )
            if not ok:
                detail = "MISSING"

            box = self._stat(env, name, detail, ok)
            box.grid(row=0, column=column, sticky="w")

        # ---------------- 模型 ----------------
        # 识别模型和翻译引擎放在一张卡里：两者都是「选一个模型让它跑」，
        # 拆成两块会让翻译模型出现两次（MODEL 里一次、ENGINE 里一次）。
        models = section("MODEL")

        tk.Frame(models, bg=STROKE_SOFT, height=1).pack(fill="x", pady=(14, 0))

        tier = paths.transcribe_tier()
        tier_entry = paths.TRANSCRIBE_TIERS[tier]
        model_path = paths.transcribe_model(tier)

        self._settings_model_row(
            models,
            "识别模型",
            f'{tier_entry["label"]} · {tier_entry["note"]}',
            model_path,
            first=True,
        )

        tk.Frame(models, bg=STROKE_SOFT, height=1).pack(fill="x", pady=(14, 0))

        engine_head = tk.Frame(models, bg=LAYER)
        engine_head.pack(fill="x", pady=(12, 0))

        tk.Label(
            engine_head, text="翻译引擎", bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        ).pack(side="left")

        self.engine_note = tk.Label(
            engine_head, text="", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="e",
        )
        self.engine_note.pack(side="right")

        self.segmented = Segmented(
            models,
            [("local", "LOCAL"), ("api", "API")],
            self.engine_var.get(),
            self._engine_changed,
            height=30,
            width=200,
            bg=LAYER,
        )
        self.segmented.pack(anchor="w", pady=(10, 0))

        self.local_frame = tk.Frame(models, bg=LAYER)
        self.api_frame = tk.Frame(models, bg=LAYER)

        self._build_local_engine(self.local_frame)
        self._build_api_engine(self.api_frame)

        self._engine_changed(self.engine_var.get(), save=False)

        # ---------------- 模型总占用 ----------------
        # 和「选哪个模型」是同一个问题的两面，单独占一节要用户自己跑去下面看
        tk.Frame(models, bg=STROKE_SOFT, height=1).pack(fill="x", pady=(14, 0))

        total_size = 0

        for folder in (paths.BUNDLED_MODEL_DIR, MODEL_DIR):
            if not folder.exists():
                continue
            for item in folder.glob("*"):
                if item.is_file() and item.suffix in (".bin", ".gguf"):
                    total_size += item.stat().st_size

        total_row = tk.Frame(models, bg=LAYER)
        total_row.pack(fill="x", pady=(12, 0))

        Btn(total_row, "打开目录", self._open_models_folder, style="standard",
            height=26, padx=14, bg=LAYER).pack(side="right")

        total_left = tk.Frame(total_row, bg=LAYER)
        total_left.pack(side="left", fill="x", expand=True)

        tk.Label(
            total_left, text="模型总占用", bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        ).pack(fill="x")

        tk.Label(
            total_left, text=f"{total_size / 1024 ** 3:.2f} GB", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        # ---------------- 专名词表 ----------------
        # 识别和翻译都会用到，但和模型选择不是一回事：模型决定「用哪个」，
        # 词表决定「译成什么」，混在 MODEL 卡里容易被忽略
        glossary = section("GLOSSARY", "译名对照")

        # 专名词表：交给 whisper 当 initial_prompt，压同音误识别
        tk.Label(
            glossary,
            text="每行一个「日文=中文」。左边喂给语音识别纠音，"
                 "右边作为固定译名交给翻译。只写日文也行，那就只起纠音作用。",

            bg=LAYER, fg=TEXT_3, font=(FONT_UI, 9), anchor="w",
            justify="left", wraplength=560,
        ).pack(fill="x", pady=(4, 6))

        prompt_box = tk.Frame(
            glossary, bg=BG, highlightthickness=1, highlightbackground=STROKE
        )
        prompt_box.pack(fill="x")

        prompt_entry = tk.Entry(
            prompt_box, textvariable=self.prompt_var, bg=BG, fg=TEXT,
            insertbackground=ACCENT, relief="flat", bd=0,
            highlightthickness=0, font=(FONT_MONO, 9),
        )
        prompt_entry.pack(fill="x", padx=9, pady=5)
        prompt_entry.bind(
            "<FocusIn>",
            lambda _e: prompt_box.configure(highlightbackground=ACCENT_DIM),
        )
        prompt_entry.bind(
            "<FocusOut>",
            lambda _e: (
                prompt_box.configure(highlightbackground=STROKE),
                self._save_translation_config(),
            ),
        )

        tk.Label(
            glossary, text="例：お嬢ちゃん=大小姐   ミゲル=米格尔   ONE OK ROCK", bg=LAYER,
            fg=TEXT_3, font=(FONT_MONO, 8), anchor="w",
        ).pack(fill="x", pady=(6, 0))

        self._scroll_refresh_wheel()

    def _settings_model_row(self, parent, label, detail, path, first=False):
        row = tk.Frame(parent, bg=LAYER)
        row.pack(fill="x", pady=(0 if first else 12, 0))

        left = tk.Frame(row, bg=LAYER)
        left.pack(side="left", fill="x", expand=True)

        tk.Label(
            left, text=label, bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        ).pack(fill="x")

        if path is not None and path.exists():
            size = path.stat().st_size / 1024 ** 3
            state = f'{detail}  ·  {size:.2f} GB'
            colour = TEXT_3
        else:
            state = f"{detail}  ·  未安装"
            colour = ACCENT

        tk.Label(
            left, text=state, bg=LAYER, fg=colour,
            font=(FONT_UI, 9), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        return row

    def _open_model_dialog(self):
        missing = models_setup.missing()
        ModelDialog(self, missing, kind="translate")

    def _open_models_folder(self):
        try:
            os.startfile(str(paths.BUNDLED_MODEL_DIR))
        except OSError:
            pass

    # --------------------------------------------------------
    # One-click (首页横幅)
    # --------------------------------------------------------

    def _start_oneshot_from_home(self):
        """横幅按钮：空闲时选文件并开跑，运行中则当作取消。"""

        if self.busy:
            self._cancel_job()
            return

        file_path = filedialog.askopenfilename(
            title="选择视频",
            filetypes=[
                ("视频文件", "*.mp4 *.mkv *.avi *.mov *.webm *.flv"),
                ("所有文件", "*.*"),
            ],
        )

        if not file_path:
            return

        self.selected_video = Path(file_path)

        self._log("")
        self._log(f"已选择：{self.selected_video.name}")

        self.start_oneshot()

    def start_oneshot(self):
        if not self._guard_start():
            return

        if not self._ensure_translation_ready():
            return

        if self.selected_video is None:
            messagebox.showwarning("提示", "请先选择视频文件。")
            return

        self._launch(
            "一键出片",
            paths.script_command("main.py", "--full", self.selected_video),
            self._on_oneshot_line,
        )

    def _set_card(self, key, progress, text, state):
        """写首页下面两张卡的状态。卡片由 _home_tick 轮询绘制。"""

        card = self._page_state.get(key)

        if card is None:
            return

        card["progress"] = progress
        card["text"] = text
        card["state"] = state

        # 一键流程跑在首页，但用户很可能切到子页面去看；
        # 只写 state 不推控件的话，子页面进去之后进度条就定住不动了
        self._push_progress(key, min(100.0, max(0.0, progress)), text)

    def _on_oneshot_line(self, line):
        if "=== 第 1 步：语音识别" in line:
            self._set_progress(2, "语音识别…")
            self._set_card("japanese", 0.0, "语音识别…", "running")
            self._set_card("translate", 0.0, "等待日语字幕…", "idle")

        elif "[WHISPER_PROGRESS]" in line:
            try:
                payload = line.split("[WHISPER_PROGRESS]", 1)[1].strip()
                current, total = payload.split("/")
                ratio = int(current) / max(1, int(total))
                self._set_progress(2 + ratio * 48, f"语音识别 {current} / {total}")
                self._set_card(
                    "japanese", ratio * 90,
                    f"识别 {current} / {total}", "running",
                )
            except Exception:
                pass

        elif "=== 第 2 步：生成 SRT" in line:
            self._set_progress(52, "断句与时间轴…")
            self._set_card("japanese", 95, "断句与时间轴…", "running")

        elif "复用已生成的日文字幕" in line:
            self._set_progress(56, "启动翻译引擎…")
            self._set_card("japanese", 100, "日语字幕完成", "done")
            self._set_card("translate", 5, "启动翻译引擎…", "running")

        elif "[TRANSLATE_PROGRESS]" in line:
            try:
                payload = line.split("[TRANSLATE_PROGRESS]", 1)[1].strip()
                current, total = payload.split("/")
                ratio = int(current) / max(1, int(total))
                self._set_progress(56 + ratio * 30, f"翻译 {current} / {total}")
                self._set_card(
                    "translate", 10 + ratio * 80,
                    f"翻译 {current} / {total}", "running",
                )
            except Exception:
                pass

        elif "最后一步：封装双语 MKV" in line:
            self._set_progress(88, "封装双语 MKV…")
            self._set_card("translate", 92, "封装双语 MKV…", "running")

        elif "=== 一键出片完成" in line:
            self._set_card("translate", 100, "双语 MKV 完成", "done")

    # --------------------------------------------------------
    # Page: japanese
    # --------------------------------------------------------

    def _page_japanese(self):
        body = self._page_body()

        self._page_header(
            body,
            "02  /  JAPANESE SUBTITLE",
            "日语字幕生成",
            "视频 → 语音识别 → 断句 → 日语字幕 MKV",
        )

        self._group(body, "SOURCE").pack(fill="x", pady=(22, 8))

        source = Card(body, radius=RADIUS, fill=LAYER, outline="",
                      padx=4, pady=4)
        source.pack(fill="x")

        row = tk.Frame(source.body, bg=LAYER)
        row.pack(fill="x", padx=12, pady=12)

        info = tk.Frame(row, bg=LAYER)
        info.pack(side="left", fill="x", expand=True)

        self.video_name = tk.Label(
            info, text="未选择视频文件", bg=LAYER, fg=TEXT_2,
            font=(FONT_UI, 10), anchor="w",
        )
        self.video_name.pack(fill="x")

        self.video_meta = tk.Label(
            info, text="MP4 · MKV · MOV · AVI · WEBM", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8), anchor="w",
        )
        self.video_meta.pack(fill="x", pady=(4, 0))

        Btn(row, "浏览", self.select_video, style="standard",
            height=30, padx=16, bg=LAYER).pack(side="right", padx=(14, 0))

        self._group(body, "PIPELINE", "3 STAGES").pack(fill="x", pady=(18, 8))

        pipeline = Card(body, radius=RADIUS, fill=LAYER, outline="",
                        padx=4, pady=4)
        pipeline.pack(fill="x")

        self.stages = []

        for number, (name, cn_name) in enumerate(
            [
                ("TRANSCRIPTION", "语音识别"),
                ("SRT BUILD", "断句与时间轴"),
                ("JAPANESE MKV", "封装日语字幕"),
            ],
            start=1,
        ):
            self.stages.append(
                self._stage_row(pipeline.body, number, name, cn_name,
                                divider=number < 3)
            )

        self._group(body, "PROGRESS").pack(fill="x", pady=(18, 8))

        progress_card = Card(body, radius=RADIUS, fill=LAYER, outline="",
                             padx=4, pady=4)
        progress_card.pack(fill="x")

        progress_inner = tk.Frame(progress_card.body, bg=LAYER)
        progress_inner.pack(fill="x", padx=14, pady=12)

        self.progress = Bar(progress_inner, height=6, bg=LAYER)
        self.progress.pack(fill="x")

        prow = tk.Frame(progress_inner, bg=LAYER)
        prow.pack(fill="x", pady=(9, 0))

        self.progress_text = tk.Label(
            prow, text="等待开始", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), anchor="w",
        )
        self.progress_text.pack(side="left")

        self.progress_value = tk.Label(
            prow, text="0%", bg=LAYER, fg=ACCENT,
            font=(FONT_MONO, 8, "bold"),
        )
        self.progress_value.pack(side="right")

        actions = tk.Frame(body, bg=BG)
        actions.pack(side="bottom", fill="x", pady=(14, 0))

        hint = tk.Frame(actions, bg=BG)
        hint.pack(side="left")

        tk.Label(
            hint, text="CTRL + ENTER", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 7),
        ).pack(side="left")

        tk.Label(
            hint, text="快速开始", bg=BG, fg=TEXT_3,
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(6, 0))

        self.start_pill = Btn(
            actions, "开始处理", self._primary_action,
            style="accent", height=34, padx=22, bg=BG,
        )
        self.start_pill.pack(side="right")

        # 任务进行中切回这一页时，按钮要跟着显示成「取消」
        if self.busy:
            self.start_pill.set_text("取消")

        self.log_panel = LogPanel(body, "OUTPUT", bg=BG)
        self.log_panel.pack(fill="both", expand=True, pady=(16, 0))

    def _stage_row(self, parent, number, name, cn_name, divider=True,
                   compact=False):
        row = tk.Frame(parent, bg=LAYER)
        row.pack(fill="x", padx=12, pady=7 if compact else 11)

        tk.Label(
            row, text=f"{number:02d}", bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 8, "bold"),
        ).pack(side="left", padx=(0, 14))

        left = tk.Frame(row, bg=LAYER)
        left.pack(side="left", fill="x", expand=True)

        name_label = tk.Label(
            left, text=cn_name, bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        )
        name_label.pack(fill="x")

        tk.Label(
            left, text=name, bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7), anchor="w",
        ).pack(fill="x", pady=(3, 0))

        chip = Chip(row, "WAIT", bg=LAYER)
        chip.pack(side="right", padx=(14, 0))

        if divider:
            tk.Frame(parent, bg=STROKE_SOFT, height=1).pack(fill="x", padx=12)

        return (name_label, chip)

    def _set_stage(self, index, state, record=True, page="japanese"):
        if record and index >= 0:
            states = self._page_state.setdefault(page, {}).setdefault("stages", [])
            while len(states) <= index:
                states.append("wait")
            states[index] = state

        if index < 0 or index >= len(self.stages):
            return

        name_label, chip = self.stages[index]

        try:
            if state == "wait":
                name_label.configure(fg=TEXT)
                chip.set("WAIT", TEXT_3, None, STROKE)
            elif state == "run":
                name_label.configure(fg=TEXT)
                chip.set("RUN", ACCENT, None, ACCENT_DIM)
            elif state == "done":
                name_label.configure(fg=TEXT)
                chip.set("DONE", "#0a0a0a", ACCENT, ACCENT)
            elif state == "error":
                name_label.configure(fg=DANGER)
                chip.set("FAIL", DANGER, None, "#5a2a2a")
        except tk.TclError:
            return

    def _reset_stages(self, page="japanese"):
        for index in range(len(self.stages)):
            self._set_stage(index, "wait", page=page)

    def _fail_running_stage(self):
        for index, (_label, chip) in enumerate(self.stages):
            try:
                if chip._text == "RUN":
                    self._set_stage(index, "error")
                    return
            except Exception:
                return

    # --------------------------------------------------------
    # Page: translate
    # --------------------------------------------------------

    def _page_translate(self):
        body = self._page_body()

        self._page_header(
            body,
            "03  /  SUBTITLE TRANSLATION",
            "字幕翻译",
            "日语字幕 → 简体中文，输出双语 MKV",
        )

        self._group(body, "INPUT").pack(fill="x", pady=(22, 8))

        source = Card(body, radius=RADIUS, fill=LAYER, outline="",
                      padx=4, pady=4)
        source.pack(fill="x")

        row = tk.Frame(source.body, bg=LAYER)
        row.pack(fill="x", padx=12, pady=12)

        info = tk.Frame(row, bg=LAYER)
        info.pack(side="left", fill="x", expand=True)

        self.mkv_name = tk.Label(
            info, text="未选择日语字幕 MKV", bg=LAYER, fg=TEXT_2,
            font=(FONT_UI, 10), anchor="w",
        )
        self.mkv_name.pack(fill="x")

        self.mkv_meta = tk.Label(
            info, text="需包含日语字幕轨", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), anchor="w",
        )
        self.mkv_meta.pack(fill="x", pady=(4, 0))

        Btn(row, "浏览", self.select_mkv, style="standard",
            height=30, padx=16, bg=LAYER).pack(side="right", padx=(14, 0))

        self._group(body, "PIPELINE", "3 STAGES").pack(fill="x", pady=(18, 8))

        pipeline = Card(body, radius=RADIUS, fill=LAYER, outline="",
                        padx=4, pady=4)
        pipeline.pack(fill="x")

        self.stages = []

        for number, (name, cn_name) in enumerate(
            [
                ("EXTRACT", "读取日语字幕轨"),
                ("TRANSLATE", "逐句翻译"),
                ("BILINGUAL MKV", "封装双语字幕"),
            ],
            start=1,
        ):
            self.stages.append(
                self._stage_row(pipeline.body, number, name, cn_name,
                                divider=number < 3)
            )

        self._group(body, "PROGRESS").pack(fill="x", pady=(18, 8))

        progress_card = Card(body, radius=RADIUS, fill=LAYER, outline="",
                             padx=4, pady=4)
        progress_card.pack(fill="x")

        progress_inner = tk.Frame(progress_card.body, bg=LAYER)
        progress_inner.pack(fill="x", padx=14, pady=12)

        self.progress = Bar(progress_inner, height=6, bg=LAYER)
        self.progress.pack(fill="x")

        prow = tk.Frame(progress_inner, bg=LAYER)
        prow.pack(fill="x", pady=(9, 0))

        self.progress_text = tk.Label(
            prow, text="等待开始", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), anchor="w",
        )
        self.progress_text.pack(side="left")

        self.progress_value = tk.Label(
            prow, text="0%", bg=LAYER, fg=ACCENT,
            font=(FONT_MONO, 8, "bold"),
        )
        self.progress_value.pack(side="right")

        actions = tk.Frame(body, bg=BG)
        actions.pack(side="bottom", fill="x", pady=(14, 0))

        hint = tk.Frame(actions, bg=BG)
        hint.pack(side="left")

        tk.Label(
            hint, text="CTRL + ENTER", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 7),
        ).pack(side="left")

        tk.Label(
            hint, text="快速开始", bg=BG, fg=TEXT_3,
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(6, 0))

        self.start_pill = Btn(
            actions, "开始翻译", self._primary_action,
            style="accent", height=34, padx=22, bg=BG,
        )
        self.start_pill.pack(side="right")

        if self.busy:
            self.start_pill.set_text("取消")

        self.log_panel = LogPanel(body, "OUTPUT", bg=BG)
        self.log_panel.pack(fill="both", expand=True, pady=(16, 0))

    def _build_local_engine(self, parent):
        tk.Frame(parent, bg=STROKE_SOFT, height=1).pack(fill="x", padx=12, pady=(12, 0))

        row = tk.Frame(parent, bg=LAYER)
        row.pack(fill="x", padx=12, pady=12)

        left = tk.Frame(row, bg=LAYER)
        left.pack(side="left", fill="x", expand=True)

        tk.Label(
            left, text="翻译模型", bg=LAYER, fg=TEXT,
            font=(FONT_UI, 10), anchor="w",
        ).pack(fill="x")

        tk.Label(
            left, text="本地 GGUF · llama.cpp", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        self.model_box = tk.Frame(
            row, bg=BG, cursor="hand2",
            highlightthickness=1, highlightbackground=STROKE,
        )
        self.model_box.pack(side="right", padx=(14, 0))

        inner = tk.Frame(self.model_box, bg=BG)
        inner.pack(fill="x")

        self.model_label = tk.Label(
            inner, text=self.model_var.get(), bg=BG, fg=TEXT,
            font=(FONT_MONO, 8), anchor="w", cursor="hand2",
        )
        self.model_label.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=7)

        self.model_arrow = tk.Label(
            inner, text="▾", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 8), cursor="hand2",
        )
        self.model_arrow.pack(side="right", padx=(0, 10))

        self.model_size = tk.Label(
            inner, text="", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 7), cursor="hand2",
        )
        self.model_size.pack(side="right", padx=(0, 8))

        for widget in (self.model_box, inner, self.model_label,
                       self.model_size, self.model_arrow):
            widget.bind("<Button-1>", self._show_model_menu)

        self._refresh_model_size()

    def _build_api_engine(self, parent):
        tk.Frame(parent, bg=STROKE_SOFT, height=1).pack(fill="x", padx=12, pady=(10, 0))

        head = tk.Frame(parent, bg=LAYER)
        head.pack(fill="x", padx=12, pady=(10, 2))

        tk.Label(
            head, text="配置", bg=LAYER, fg=TEXT_3,
            font=(FONT_UI, 9), width=6, anchor="w",
        ).pack(side="left")

        self.api_box = tk.Frame(
            head, bg=BG, cursor="hand2",
            highlightthickness=1, highlightbackground=STROKE,
        )
        self.api_box.pack(side="left", padx=(10, 8))

        self.api_label = tk.Label(
            self.api_box, text=self._api_name(), bg=BG, fg=TEXT,
            font=(FONT_UI, 9), cursor="hand2",
        )
        self.api_label.pack(side="left", padx=(9, 4), pady=4)

        arrow = tk.Label(
            self.api_box, text="▾", bg=BG, fg=TEXT_3,
            font=(FONT_MONO, 8), cursor="hand2",
        )
        arrow.pack(side="right", padx=(0, 8))

        for widget in (self.api_box, self.api_label, arrow):
            widget.bind("<Button-1>", self._show_api_menu)

        self.api_save_btn = Btn(
            head, "保存", self._save_api_now, style="standard",
            height=26, padx=14, bg=LAYER,
        )
        self.api_save_btn.pack(side="right")

        self._field_row(parent, "API URL", self.api_url_var, divider=True)
        self._field_row(parent, "API KEY", self.api_key_var, show="*", divider=True)
        self._field_row(parent, "MODEL", self.api_model_var, divider=False)

    def _api_name(self):
        configs = getattr(self, "api_configs", None) or []
        index = getattr(self, "api_active", 0)

        if 0 <= index < len(configs):
            return configs[index].get("name") or f"配置 {index + 1}"

        return "未命名"

    def _show_api_menu(self, _event=None):
        popup = getattr(self, "_api_popup", None)

        if popup is not None:
            self._close_popup(popup)
            self._api_popup = None
            return

        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.configure(bg=STROKE)
        self._api_popup = popup

        body = tk.Frame(popup, bg=LAYER)
        body.pack(fill="both", expand=True, padx=1, pady=1)

        for index, entry in enumerate(self.api_configs):
            label = entry.get("name") or f"配置 {index + 1}"
            active = index == self.api_active

            row = tk.Frame(body, bg=LAYER, cursor="hand2")
            row.pack(fill="x")

            text = tk.Label(
                row, text=("●  " if active else "    ") + label,
                bg=LAYER, fg=ACCENT if active else TEXT,
                font=(FONT_UI, 9), anchor="w", cursor="hand2",
            )
            text.pack(side="left", padx=(10, 0), pady=8)

            sub = tk.Label(
                row, text=entry.get("model") or "未填模型",
                bg=LAYER, fg=TEXT_3, font=(FONT_MONO, 7), cursor="hand2",
            )
            sub.pack(side="right", padx=(0, 10))

            for widget in (row, text, sub):
                widget.bind(
                    "<Button-1>",
                    lambda _e, i=index: self._switch_api(i),
                )

        tk.Frame(body, bg=STROKE_SOFT, height=1).pack(fill="x", padx=8, pady=4)

        add = tk.Label(
            body, text="+  新建配置", bg=LAYER, fg=TEXT_2,
            font=(FONT_UI, 9), anchor="w", cursor="hand2",
        )
        add.pack(fill="x", padx=10, pady=8)
        add.bind("<Button-1>", lambda _e: self._add_api())

        width = 300
        height = body.winfo_reqheight()
        x = self.api_box.winfo_rootx()
        y = self.api_box.winfo_rooty() + self.api_box.winfo_height() + 4

        popup.geometry(f"{width}x{height}+{x}+{y}")

        self._bind_popup_close(popup)

    def _switch_api(self, index):
        # 先把当前输入框的内容落到旧配置上，再切
        self._save_translation_config()

        if 0 <= index < len(self.api_configs):
            self.api_active = index
            active = self.api_configs[index]

            self.api_url_var.set(active.get("url", ""))
            self.api_key_var.set(active.get("key", ""))
            self.api_model_var.set(active.get("model", ""))

            if self._alive(getattr(self, "api_label", None)):
                self.api_label.configure(text=self._api_name())

        # 再存一次，把新选中的索引记下来（第一次 save 用的还是旧索引）
        self._save_translation_config()
        self._close_api_popup()

    def _add_api(self):
        self._save_translation_config()

        name = f"配置 {len(self.api_configs) + 1}"
        self.api_configs.append({
            "name": name,
            "url": self.api_url_var.get(),
            "key": "",
            "model": "",
        })
        self.api_active = len(self.api_configs) - 1

        self.api_key_var.set("")
        self.api_model_var.set("")

        if self._alive(getattr(self, "api_label", None)):
            self.api_label.configure(text=self._api_name())

        self._save_translation_config()
        self._close_api_popup()

    def _save_api_now(self):
        self._save_translation_config()

        if self._alive(self.api_save_btn):
            self.api_save_btn.set_text("已保存")

            def restore():
                if self._alive(self.api_save_btn):
                    self.api_save_btn.set_text("保存")

            self.after(1200, restore)

    def _bind_popup_close(self, popup):
        """点空白处或按 Esc 关掉下拉。"""

        def outside(event):
            try:
                if not popup.winfo_exists():
                    return
                x, y = popup.winfo_rootx(), popup.winfo_rooty()
                w, h = popup.winfo_width(), popup.winfo_height()
                if x <= event.x_root <= x + w and y <= event.y_root <= y + h:
                    return
            except tk.TclError:
                return

            self._close_api_popup()

        self._api_outside = outside
        popup.bind_all("<Button-1>", outside, add="+")
        popup.bind("<Escape>", lambda _e: self._close_api_popup())

    def _close_api_popup(self):
        popup = getattr(self, "_api_popup", None)

        if popup is None:
            return

        outside = getattr(self, "_api_outside", None)
        if outside is not None:
            try:
                popup.unbind_all("<Button-1>")
            except tk.TclError:
                pass
            self._api_outside = None

        self._close_popup(popup)
        self._api_popup = None

    def _field_row(self, parent, label, variable, show=None, divider=True):
        row = tk.Frame(parent, bg=LAYER)
        row.pack(fill="x", padx=12, pady=8)

        tk.Label(
            row, text=label, bg=LAYER, fg=TEXT_3,
            font=(FONT_MONO, 7, "bold"), width=9, anchor="w",
        ).pack(side="left")

        box = tk.Frame(row, bg=BG, highlightthickness=1, highlightbackground=STROKE)
        box.pack(side="left", fill="x", expand=True, padx=(10, 0))

        entry = tk.Entry(
            box, textvariable=variable, bg=BG, fg=TEXT,
            insertbackground=ACCENT, relief="flat", bd=0,
            highlightthickness=0, font=(FONT_MONO, 9), show=show or "",
        )
        entry.pack(fill="x", padx=9, pady=5)

        entry.bind("<FocusIn>", lambda _e: box.configure(highlightbackground=ACCENT_DIM))
        entry.bind(
            "<FocusOut>",
            lambda _e: (
                box.configure(highlightbackground=STROKE),
                self._save_translation_config(),
            ),
        )

        if divider:
            tk.Frame(parent, bg=STROKE_SOFT, height=1).pack(fill="x", padx=12)

    def _refresh_model_size(self):
        if not self._alive(self.model_size):
            return

        path = MODEL_DIR / self.model_var.get()
        text = human_size(path) if path.exists() else "MISSING"
        self.model_size.configure(
            text=text,
            fg=TEXT_3 if path.exists() else DANGER,
        )

    def _engine_changed(self, value, save=True):
        self.engine_var.set(value)

        if self._alive(self.segmented):
            self.segmented.set(value)

        if self._alive(getattr(self, "engine_note", None)):
            self.engine_note.configure(
                text=(
                    "VULKAN · 4096 CTX · OFFLINE"
                    if value == "local"
                    else "OPENAI COMPATIBLE · HTTP"
                )
            )

        if value == "local":
            self.api_frame.pack_forget()
            self.local_frame.pack(fill="x")
        else:
            self.local_frame.pack_forget()
            self.api_frame.pack(fill="x")

        if save:
            self._save_translation_config()

    def _save_translation_config(self):
        try:
            config = self._read_config()
            translation = config.setdefault("translation", {})
            translation["engine"] = self.engine_var.get()
            translation["model"] = self.model_var.get()
            translation["whisper_prompt"] = self.prompt_var.get().strip()
            # 只有 API 模式才把自己的地址写进 api_url；本地模式那个字段
            # 指向本地 llama-server，覆盖了翻译会连不上。
            if self.engine_var.get() == "api":
                translation["api_url"] = self.api_url_var.get()
                translation["api_key"] = self.api_key_var.get()
                translation["api_model"] = self.api_model_var.get()

            # 当前的输入框内容写回选中的那一套配置
            if getattr(self, "api_configs", None):
                index = self.api_active
                if 0 <= index < len(self.api_configs):
                    self.api_configs[index].update({
                        "url": self.api_url_var.get(),
                        "key": self.api_key_var.get(),
                        "model": self.api_model_var.get(),
                    })

                translation["apis"] = self.api_configs
                translation["api_active"] = self.api_active

            self._write_config(config)
        except Exception:
            pass

    # --------------------------------------------------------
    # Model menu
    # --------------------------------------------------------

    def _show_model_menu(self, _event=None):
        if self._model_popup is not None:
            self._close_popup(self._model_popup)

        local = [path.name for path in self._local_models()]

        if local:
            names = local
            # 配置里指向的模型被删了，也列出来提醒一下
            if self.model_var.get() and self.model_var.get() not in names:
                names.insert(0, self.model_var.get())
        else:
            names = []

        # 末尾始终给一个入口：没有模型时是「去下载」，有模型时是「下载 / 更换」
        names.append(MANAGE_ENTRY)

        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.configure(bg=STROKE)
        self._model_popup = popup

        width = max(380, self.model_box.winfo_width())
        row_height = 38
        # 管理入口上面有一条分隔线，高度要多留一点，否则最后一行会被切掉
        divider = 14 if (MANAGE_ENTRY in names and len(names) > 1) else 0
        height = min(len(names), 8) * row_height + 8 + divider

        x = self.model_box.winfo_rootx()
        y = self.model_box.winfo_rooty() + self.model_box.winfo_height() + 4
        popup.geometry(f"{width}x{height}+{x}+{y}")

        container = tk.Frame(popup, bg=LAYER)
        container.pack(fill="both", expand=True, padx=1, pady=1)

        has_models = bool(local)

        for name in names:
            if name == MANAGE_ENTRY:
                if has_models:
                    tk.Frame(container, bg=STROKE_SOFT, height=1).pack(
                        fill="x", padx=8, pady=(4, 2)
                    )
                self._model_menu_manage_row(container, popup, has_models)
                continue

            selected = name == self.model_var.get()
            exists = (MODEL_DIR / name).exists()

            row = tk.Frame(
                container, bg=LAYER_ALT if selected else LAYER, cursor="hand2",
            )
            row.pack(fill="x", padx=4, pady=2)

            mark = tk.Label(
                row, text="●" if selected else "○",
                bg=row["bg"], fg=ACCENT if selected else TEXT_3,
                font=(FONT_MONO, 7),
            )
            mark.pack(side="left", padx=(10, 8))

            label = tk.Label(
                row, text=name, bg=row["bg"],
                fg=TEXT if selected else TEXT_2,
                font=(FONT_MONO, 8), anchor="w",
            )
            label.pack(side="left", fill="x", expand=True, pady=10)

            size_text = human_size(MODEL_DIR / name) if exists else "MISSING"
            tk.Label(
                row, text=size_text, bg=row["bg"],
                fg=TEXT_3 if exists else DANGER,
                font=(FONT_MONO, 7),
            ).pack(side="right", padx=(0, 12))

            def choose(value=name, window=popup):
                self._select_model(value)
                self._close_popup(window)

            for widget in (row, mark, label):
                widget.bind("<Button-1>", lambda _e, fn=choose: fn())
                widget.bind(
                    "<Enter>",
                    lambda _e, r=row, m=mark, lb=label, s=selected:
                    self._model_hover(r, m, lb, True, s),
                )
                widget.bind(
                    "<Leave>",
                    lambda _e, r=row, m=mark, lb=label, s=selected:
                    self._model_hover(r, m, lb, False, s),
                )

        popup.bind("<Escape>", lambda _e: self._close_popup(popup))
        popup.bind("<Button-1>", lambda _e, w=popup: self._close_popup(w))

        try:
            popup.grab_set()
        except tk.TclError:
            pass

        popup.focus_force()

    def _model_menu_manage_row(self, container, popup, has_models):
        row = tk.Frame(container, bg=LAYER, cursor="hand2")
        row.pack(fill="x", padx=4, pady=2)

        text = "下载 / 更换模型…" if has_models else "翻译模型未安装 · 点击下载"
        label = tk.Label(
            row, text=text,
            bg=LAYER, fg=ACCENT,
            font=(FONT_MONO, 8), anchor="w",
        )
        label.pack(side="left", fill="x", expand=True, padx=(10, 12), pady=10)

        def open_dialog(window=popup):
            self._close_popup(window)
            missing = models_setup.missing() or models_setup.REQUIRED
            self.after(10, lambda: ModelDialog(self, missing, kind="translate"))

        for widget in (row, label):
            widget.bind("<Button-1>", lambda _e, fn=open_dialog: fn())
            widget.bind(
                "<Enter>",
                lambda _e, r=row, lb=label: (
                    r.configure(bg=LAYER_ALT),
                    lb.configure(bg=LAYER_ALT),
                ),
            )
            widget.bind(
                "<Leave>",
                lambda _e, r=row, lb=label: (
                    r.configure(bg=LAYER),
                    lb.configure(bg=LAYER),
                ),
            )

    def _close_popup(self, popup):
        try:
            if popup.winfo_exists():
                popup.destroy()
        except tk.TclError:
            pass

    def _model_hover(self, row, mark, label, hover, selected):
        try:
            if not row.winfo_exists():
                return

            background = LAYER_ALT if (hover or selected) else LAYER

            row.configure(bg=background)
            mark.configure(bg=background)
            label.configure(bg=background, fg=TEXT if (hover or selected) else TEXT_2)
        except tk.TclError:
            return

    def _select_model(self, name):
        if name.startswith("("):
            return

        self.model_var.set(name)

        if self._alive(self.model_label):
            self.model_label.configure(text=name)

        self._refresh_model_size()
        self._save_translation_config()

    # --------------------------------------------------------
    # Pickers
    # --------------------------------------------------------

    def select_video(self):
        file_path = filedialog.askopenfilename(
            title="选择视频",
            filetypes=[
                ("视频文件", "*.mp4 *.mkv *.avi *.mov *.webm *.flv"),
                ("所有文件", "*.*"),
            ],
        )

        if not file_path:
            return

        self.selected_video = Path(file_path)

        if self._alive(self.video_name):
            self.video_name.configure(text=self.selected_video.name, fg=TEXT)

        if self._alive(self.video_meta):
            self.video_meta.configure(text=human_size(self.selected_video))

        self._log("")
        self._log(f"已选择：{self.selected_video.name}")

    def select_mkv(self):
        file_path = filedialog.askopenfilename(
            title="选择日语字幕 MKV",
            filetypes=[
                ("MKV 视频", "*.mkv"),
                ("所有文件", "*.*"),
            ],
        )

        if not file_path:
            return

        self.selected_mkv = Path(file_path)

        if self._alive(self.mkv_name):
            self.mkv_name.configure(text=self.selected_mkv.name, fg=TEXT)

        if self._alive(self.mkv_meta):
            self.mkv_meta.configure(text=human_size(self.selected_mkv))

        self._log("")
        self._log(f"已选择：{self.selected_mkv.name}")

    # --------------------------------------------------------
    # Job runner
    # --------------------------------------------------------

    def _start_current(self):
        if self.current_page == "japanese":
            self.start_japanese()
        elif self.current_page == "translate":
            self.start_translation()

    def _primary_action(self):
        """主按钮：空闲时开始，运行中变成取消。"""
        if self.busy:
            self._cancel_job()
            return

        if self.current_page == "japanese":
            self.start_japanese()
        elif self.current_page == "translate":
            self.start_translation()

    def _cancel_job(self):
        if not self.busy or self._cancelled:
            return

        self._cancelled = True

        self._log("")
        self._log("=== 正在取消 ===")

        if self._alive(self.start_pill):
            self.start_pill.set_state("disabled")
            self.start_pill.set_text("取消中…")

        # 杀进程树：main.py 底下还有 llama-server / whisper-cli / ffmpeg
        pid = self._process.pid if self._process is not None else None
        threading.Thread(
            target=paths.kill_tree, args=(pid,), daemon=True,
        ).start()

    def _idle_button_text(self):
        return {
            "japanese": "开始处理",
            "translate": "开始翻译",
            "home": "选择视频并开始",
        }.get(self.current_page, "开始处理")

    def _ensure_translation_ready(self):
        """开跑前检查翻译引擎配置。

        选的是 API 但没填地址或模型时，早点拦下来。否则任务会跑完识别、
        封完日语字幕，最后在翻译那一步报「API 模式没有设置 api_model」，
        前面几分钟全白费。
        """

        if self.engine_var.get() != "api":
            return True

        url = self.api_url_var.get().strip()
        model = self.api_model_var.get().strip()

        if url and model:
            # 输入框里可能改了但还没落盘，translate.py 读的是 config.json
            self._save_translation_config()
            return True

        missing = "API URL" if not url else "MODEL"

        messagebox.showwarning(
            "翻译引擎还没配好",
            f"当前用的是 API 引擎，但 {missing} 是空的。\n\n"
            "请到「设置」页的翻译引擎里填好再开始，"
            "或者把引擎切回本地模型。",
        )

        return False

    def _guard_start(self):
        if self.busy:
            messagebox.showwarning(
                "任务进行中",
                f"正在运行「{self.job_name}」，请等待完成。",
            )
            return False

        if not MAIN_PY.exists():
            messagebox.showerror("错误", f"找不到 main.py：\n{MAIN_PY}")
            return False

        return True

    def _launch(self, name, command, on_line):
        # 专名词表通过环境变量传给子进程：--full 和 --translate 两条路都覆盖，
        # 不用改 CLI 签名，也不用在 transcribe.py 里再读一次配置
        os.environ["ONKOKU_WHISPER_PROMPT"] = self.prompt_var.get().strip()

        self.busy = True
        self.job_name = name
        self._cancelled = False
        self._process = None

        # 任务绑定到发起的那个页面：进度和日志只写它自己的状态，
        # 切到别的页面看不到这个任务的进度，切回来还能接上。
        self._job_page = self.current_page
        state = self._page_state.get(self._job_page)

        if state is not None:
            state["log"].clear()
            state["progress"] = 0.0
            state["text"] = "启动…"
            state["state"] = "running"

        self.status.set("running")

        if self._alive(self.start_pill):
            self.start_pill.set_state("normal")
            self.start_pill.set_text("取消")

        self._apply_progress(0, "启动…")

        self._log("")
        self._log(">>> " + " ".join(str(part) for part in command[1:]))

        thread = threading.Thread(
            target=self._stream, args=(command, on_line), daemon=True,
        )
        thread.start()

    def _stream(self, command, on_line):
        flags = paths.quiet_flags()
        tail = []

        # 子进程默认按系统代码页（中文 Windows 是 cp936）输出，这里统一成 UTF-8，
        # 和下面的 decoding 对齐，否则日志里的中文全是问号。
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        # 不加这个，子进程的 stdout 是块缓冲的，阶段标记要等缓冲区满才出来，
        # 界面上的流程阶段就会一直停在 WAIT
        env["PYTHONUNBUFFERED"] = "1"

        try:
            process = subprocess.Popen(
                command,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
                env=env,
            )

            self._process = process

            # 极短的任务可能在 _cancel_job 之后才走到这里，补一刀
            if self._cancelled:
                paths.kill_tree(process.pid)

            if process.stdout is not None:
                for raw in process.stdout:
                    line = raw.rstrip()

                    if line:
                        tail.append(line)
                        tail = tail[-30:]
                        self._log(line)

                    try:
                        on_line(line)
                    except Exception:
                        pass

            code = process.wait()

            if self._cancelled:
                self._ui(lambda: self._job_done(False, "", cancelled=True))
                return

            if code != 0:
                raise RuntimeError(f"进程退出，代码 {code}")

            self._ui(lambda: self._job_done(True, "", ""))

        except Exception as exc:
            if self._cancelled:
                self._ui(lambda: self._job_done(False, "", cancelled=True))
                return

            # 不把 traceback 甩给用户，挑一句能看懂的原因；
            # 完整堆栈已经逐行进日志区了。
            reason = explain_failure(tail)
            self._ui(lambda: self._job_done(False, reason, ""))

    def _merge_auto_glossary(self):
        """把上一轮自动生成的词表填进「专名词表」输入框。

        词表是模型猜的（アラサカ → 阿拉萨卡），猜得对不对只有用户知道。
        不让他看见，就只能一直用错的译名；填进框里，他改成「荒坂」再重翻
        一次就行，配置退出时还会存下来。
        """

        try:
            import paths

            path = paths.APP_DATA / "auto_glossary.txt"

            if not path.exists():
                return

            lines = [
                line.strip()
                for line in path.read_text(encoding="utf-8").splitlines()
                if "=" in line
            ]
            path.unlink()
        except Exception:
            return

        if not lines:
            return

        current = self.prompt_var.get().strip()
        pairs = [
            item.strip()
            for item in current.replace("，", "\n").splitlines()
            if item.strip()
        ]
        known = {
            pair.split("=", 1)[0].strip()
            for pair in pairs
            if "=" in pair
        }

        added = []

        for line in lines:
            key = line.split("=", 1)[0].strip()

            if key and key not in known:
                pairs.append(line)
                known.add(key)
                added.append(line)

        if not added:
            return

        self.prompt_var.set("，".join(pairs))
        self._log("本片自动生成的词表已填入「专名词表」，译名不对可以直接改：")
        self._log("  " + "，".join(added))

    def _job_done(self, ok, message, detail="", cancelled=False):
        if ok and not cancelled:
            self._merge_auto_glossary()

        state = self._page_state.get(self._job_page or self.current_page)

        if state is not None:
            state["state"] = "cancelled" if cancelled else ("done" if ok else "error")

        self.busy = False
        self._process = None
        self._cancelled = False

        # 一键流程跑在首页，两张卡的状态得跟着收尾，否则会一直显示 RUNNING
        if self._job_page == "home":
            if cancelled:
                for key in ("japanese", "translate"):
                    self._set_card(key, 0, "已取消", "cancelled")
            elif not ok:
                for key in ("japanese", "translate"):
                    card = self._page_state.get(key) or {}
                    if card.get("state") == "running":
                        self._set_card(key, card.get("progress", 0),
                                       "中断", "error")

        if cancelled:
            # 用户主动取消：不算错误，不弹框，阶段条退回等待
            if self.status is not None:
                self.status.set("ready", "CANCELLED")

            if self._alive(self.start_pill):
                self.start_pill.set_state("normal")
                self.start_pill.set_text(
                    self._idle_button_text()
                )

            self._apply_progress(0, "已取消")
            self._reset_stages(self._job_page or "japanese")

            self._log("")
            self._log("=== 已取消 ===")
            return

        if self.status is not None:
            self.status.set("done" if ok else "error")

        if self._alive(self.start_pill):
            self.start_pill.set_state("normal")
            self.start_pill.set_text(
                self._idle_button_text()
            )

        if ok:
            page = self._job_page or "japanese"
            for index in range(len(self.stages)):
                self._set_stage(index, "done", record=False, page=page)
                states = self._page_state.setdefault(page, {}).setdefault("stages", [])
                while len(states) <= index:
                    states.append("wait")
                states[index] = "done"

            self._apply_progress(100, "完成")
            self._log("")
            self._log("=== 完成 ===")
            messagebox.showinfo("完成", f"{self.job_name}完成。")
            return

        self._fail_running_stage()
        self._log("")
        self._log(f"错误：{message}")

        text = f"{message}\n\n完整日志见下方日志区。"
        if detail:
            text = f"{message}\n\n{detail}"

        messagebox.showerror(f"{self.job_name}失败", text)

    # --------------------------------------------------------
    # Progress / log plumbing
    # --------------------------------------------------------

    def _apply_progress(self, value, text=None):
        page = self._job_page or self.current_page
        state = self._page_state.get(page)

        if state is not None:
            state["progress"] = value
            if text is not None:
                state["text"] = text

        # 进度只画在自己那个页面上：切到别的页面应该看到那一页自己的状态
        self._push_progress(page, value, text)

    def _push_progress(self, page, value, text=None):
        """把某一页的进度推到控件上，但这页得是用户正在看的那页。"""

        if page != self.current_page:
            return

        if self._alive(self.progress):
            self.progress.set(value)

        if self._alive(self.progress_value):
            self.progress_value.configure(text=f"{int(round(value))}%")

        if text is not None and self._alive(self.progress_text):
            self.progress_text.configure(text=text)

    def _set_progress(self, value, text=None):
        self._ui(lambda: self._apply_progress(value, text))

    def _log(self, message, panel=None):
        page = self._job_page or self.current_page

        # 一键出片的所有权在首页，但日志是给子页面看的：两条子流水线
        # 都写一份，否则从首页跑完整片再切过去，日志区一片空白
        pages = [page]
        if page == "home":
            pages += ["japanese", "translate"]

        for target_page in pages:
            state = self._page_state.get(target_page)

            if state is None:
                continue

            state["log"].append(message)

            # 长任务能刷几千行，留最近 2000 行足够回溯
            if len(state["log"]) > 2000:
                del state["log"][:200]
                state["shown"] = max(0, state.get("shown", 0) - 200)

        if panel is not None:
            self._ui(lambda: panel.append(message))
            return

        # 线程里不能碰 Tk（winfo_exists 会抛 "main thread is not in main loop"），
        # 存活判断和写入都放进主线程的回调里做
        self._ui(lambda: self._append_log(page, message))

    def _append_log(self, page, message):
        if page != self.current_page or not self._alive(self.log_panel):
            return

        target = self.log_panel
        try:
            target.append(message)
        except tk.TclError:
            return

        state = self._page_state.get(page)
        if state is not None:
            state["shown"] = min(state.get("shown", 0) + 1, len(state["log"]))

    def _sync_page_state(self, page):
        """把这一页的状态推到控件上：进度、日志、阶段。

        页面是缓存的，日志面板里可能已经有内容，所以只补 shown 之后新进来的行。
        """
        state = self._page_state.get(page)

        if state is None:
            return

        if not state["log"] and state.get("hint"):
            state["log"].append(state["hint"])

        # 视频是全局选一次、各页共用的，标签只在本页建过一次，
        # 切页时得按当前选中的文件重画，否则子页永远写着「未选择视频文件」
        if self._alive(self.video_name):
            if self.selected_video is not None:
                self.video_name.configure(text=self.selected_video.name, fg=TEXT)
                if self._alive(self.video_meta):
                    self.video_meta.configure(text=human_size(self.selected_video))
            else:
                self.video_name.configure(text="未选择视频文件", fg=TEXT_2)

        if self._alive(self.progress):
            self.progress.set(state["progress"])

        if self._alive(self.progress_value):
            self.progress_value.configure(
                text=f"{int(round(state['progress']))}%"
            )

        if self._alive(self.progress_text):
            self.progress_text.configure(text=state["text"])

        if self._alive(self.log_panel):
            shown = state.get("shown", 0)
            pending = state["log"][shown:]

            for line in pending:
                self.log_panel.append(line)

            state["shown"] = len(state["log"])

        for index, stage_state in enumerate(state.get("stages", [])):
            self._set_stage(index, stage_state, record=False)

    # --------------------------------------------------------
    # Japanese pipeline
    # --------------------------------------------------------

    def start_japanese(self):
        if not self._guard_start():
            return

        if self.selected_video is None:
            messagebox.showwarning("提示", "请先选择视频文件。")
            return

        self._reset_stages("japanese")

        self._launch(
            "日语字幕",
            paths.script_command("main.py", self.selected_video),
            self._on_pipeline_line,
        )

    def _on_pipeline_line(self, line):
        if "=== 第 1 步" in line:
            self._ui(lambda: self._set_stage(0, "run"))
            self._set_progress(2, "语音识别…")

        elif "[WHISPER_PROGRESS]" in line:
            try:
                payload = line.split("[WHISPER_PROGRESS]", 1)[1].strip()
                current, total = payload.split("/")
                ratio = int(current) / max(1, int(total))
                self._set_progress(2 + ratio * 76, f"Whisper {current} / {total}")
            except Exception:
                pass

        elif "=== 第 2 步" in line:
            self._ui(lambda: (self._set_stage(0, "done"), self._set_stage(1, "run")))
            self._set_progress(80, "生成 SRT…")

        elif "=== 第 3 步" in line:
            self._ui(lambda: (self._set_stage(1, "done"), self._set_stage(2, "run")))
            self._set_progress(90, "封装 MKV…")

        elif "=== 封装完成 ===" in line:
            self._set_progress(97, "写入文件…")

    # --------------------------------------------------------
    # Translation job
    # --------------------------------------------------------

    def start_translation(self):
        if not self._guard_start():
            return

        if not self._ensure_translation_ready():
            return

        if self.selected_mkv is None:
            messagebox.showwarning("提示", "请先选择日语字幕 MKV。")
            return

        self._reset_stages("translate")

        self._launch(
            "字幕翻译",
            paths.script_command("main.py", "--translate", self.selected_mkv),
            self._on_translate_line,
        )

    def _on_translate_line(self, line):
        if "=== 第 1 步" in line:
            self._set_progress(5, "提取日文字幕…")
            self._set_stage(0, "run", page="translate")

        elif "=== 第 2 步" in line:
            self._set_progress(10, "启动翻译引擎…")
            self._set_stage(0, "done", page="translate")
            self._set_stage(1, "run", page="translate")

        elif "[TRANSLATE_PROGRESS]" in line:
            try:
                payload = line.split("[TRANSLATE_PROGRESS]", 1)[1].strip()
                current, total = payload.split("/")
                ratio = int(current) / max(1, int(total))
                self._set_progress(12 + ratio * 68, f"翻译 {current} / {total}")
            except Exception:
                pass

        elif "=== 第 4 步" in line or "=== 添加中文字幕" in line:
            self._set_progress(88, "封装双语 MKV…")
            self._set_stage(1, "done", page="translate")
            self._set_stage(2, "run", page="translate")

        elif "双字幕封装完成" in line:
            self._set_progress(96, "写入文件…")


if __name__ == "__main__":
    app = Onkoku()
    app.mainloop()
