# -*- coding: utf-8 -*-
"""
桌面时钟 - Apple Watch 风格
依赖: pip install pywin32 lunar-python
"""

import json
import os
import threading
import tkinter as tk
from datetime import datetime

import pythoncom
import win32com.client
from lunar_python import Lunar

# 开启 Windows 高 DPI 感知，防止高分屏字体模糊
try:
    from ctypes import windll

    windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".win_desktop_clock.json")
WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


class DesktopClock:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("桌面时钟")

        # 默认配置
        self.config = {
            "x": None,
            "y": None,
            "topmost": True,
            "chime": True,
            "quiet_hours": True,
            "alpha": 0.96,
        }
        self.load_config()

        # 窗口尺寸（Apple Watch 风格圆角表盘）
        self.W = 360
        self.H = 420

        # 窗口样式：无边框、置顶、半透明、圆角（透明色抠图）
        self.transparent = "#010203"
        self.root.overrideredirect(True)
        self.root.configure(bg=self.transparent)
        try:
            self.root.attributes("-transparentcolor", self.transparent)
        except Exception:
            # 非 Windows 系统降级为普通背景
            self.transparent = "#000000"
            self.root.configure(bg=self.transparent)

        self.root.attributes("-topmost", self.config["topmost"])
        self.root.attributes("-alpha", self.config["alpha"])

        # 配色方案（Apple Watch 风格）
        self.bg = "#000000"
        self.card_bg = "#1C1C1E"
        self.ring_bg = "#2C2C2E"
        self.border = "#3A3A3C"
        self.text_main = "#FFFFFF"
        self.text_sub = "#F2F2F7"
        self.text_dim = "#8E8E93"
        self.cyan = "#5AC8FA"
        self.green = "#30D158"
        self.orange = "#FF9F0A"
        self.red = "#FF453A"
        self.yellow = "#FFD60A"
        self.gray = "#636366"

        # 状态变量
        self.topmost_var = tk.BooleanVar(value=self.config["topmost"])
        self.chime_var = tk.BooleanVar(value=self.config["chime"])
        self.quiet_var = tk.BooleanVar(value=self.config["quiet_hours"])
        self.alpha_var = tk.DoubleVar(value=self.config["alpha"])
        self.last_date_key = None
        self.last_announced_key = None
        self.speak_lock = threading.Lock()
        self._dragging = False
        self._offset_x = 0
        self._offset_y = 0

        # 圆环参数
        self.ring_radius = 36
        self.ring_width = 7

        self.build_ui()
        self.build_menu()
        self.bind_events()

        self.update_clock()
        self.position_window()

    def build_ui(self):
        self.canvas = tk.Canvas(
            self.root,
            width=self.W,
            height=self.H,
            bg=self.transparent,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()

        # 主背景（圆角黑色表盘）
        self.round_rect(3, 3, self.W - 3, self.H - 3, r=46, fill=self.bg, outline=self.border, width=2)
        # 内层微边框，增加质感
        self.round_rect(8, 8, self.W - 8, self.H - 8, r=42, fill="", outline="#1A1A1C", width=1)

        # 顶部状态栏
        self.canvas.create_text(
            34,
            38,
            text="DESKTOP CLOCK",
            fill=self.cyan,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.status_dot = self.canvas.create_oval(248, 33, 258, 43, fill=self.green, outline="")
        self.status_text = self.canvas.create_text(
            264,
            38,
            text="报时开启",
            fill=self.green,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        )

        # 日期
        self.date_id = self.canvas.create_text(
            34,
            74,
            text="",
            fill=self.text_sub,
            font=("Microsoft YaHei UI", 13),
            anchor="w",
        )

        # 主时间
        self.time_id = self.canvas.create_text(
            self.W // 2,
            142,
            text="00:00",
            fill=self.text_main,
            font=("Segoe UI", 68, "bold"),
            anchor="center",
        )

        # 秒数
        self.sec_id = self.canvas.create_text(
            self.W // 2,
            196,
            text=":00",
            fill=self.cyan,
            font=("Segoe UI", 20, "bold"),
            anchor="center",
        )

        # 农历信息卡片
        self.round_rect(28, 228, self.W - 28, 292, r=18, fill=self.card_bg, outline=self.border, width=1)
        self.canvas.create_text(
            44,
            247,
            text="农历",
            fill=self.orange,
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="w",
        )
        self.lunar_extra_id = self.canvas.create_text(
            self.W - 44,
            247,
            text="",
            fill=self.cyan,
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="e",
        )
        self.lunar_main_id = self.canvas.create_text(
            44,
            273,
            text="",
            fill=self.text_sub,
            font=("Microsoft YaHei UI", 11),
            anchor="w",
        )

        # 三个圆环组件（秒 / 分 / 时）
        ring_y = 348
        self.ring_centers = {
            "sec": (82, ring_y),
            "min": (180, ring_y),
            "hour": (278, ring_y),
        }

        # 环1：秒
        cx, cy = self.ring_centers["sec"]
        self.create_ring_base(cx, cy, self.ring_radius, self.ring_bg)
        self.sec_ring_text = self.canvas.create_text(
            cx,
            cy - 5,
            text="00",
            fill=self.text_main,
            font=("Segoe UI", 15, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 14,
            text="SEC",
            fill=self.cyan,
            font=("Segoe UI", 7, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 49,
            text="秒",
            fill=self.text_dim,
            font=("Microsoft YaHei UI", 9),
            anchor="center",
        )

        # 环2：分
        cx, cy = self.ring_centers["min"]
        self.create_ring_base(cx, cy, self.ring_radius, self.ring_bg)
        self.min_ring_text = self.canvas.create_text(
            cx,
            cy - 5,
            text="00",
            fill=self.text_main,
            font=("Segoe UI", 15, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 14,
            text="MIN",
            fill=self.green,
            font=("Segoe UI", 7, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 49,
            text="分",
            fill=self.text_dim,
            font=("Microsoft YaHei UI", 9),
            anchor="center",
        )

        # 环3：时
        cx, cy = self.ring_centers["hour"]
        self.create_ring_base(cx, cy, self.ring_radius, self.ring_bg)
        self.hour_ring_text = self.canvas.create_text(
            cx,
            cy - 5,
            text="00",
            fill=self.text_main,
            font=("Segoe UI", 15, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 14,
            text="HOUR",
            fill=self.orange,
            font=("Segoe UI", 7, "bold"),
            anchor="center",
            tags="ring_fg",
        )
        self.canvas.create_text(
            cx,
            cy + 49,
            text="时",
            fill=self.text_dim,
            font=("Microsoft YaHei UI", 9),
            anchor="center",
        )

        self.refresh_status_badge()

    def round_rect(self, x1, y1, x2, y2, r=30, **kwargs):
        """绘制圆角矩形（平滑多边形近似）"""
        r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [
            x1 + r, y1,
            x1 + r, y1,
            x2 - r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1 + r,
            x1, y1,
        ]
        return self.canvas.create_polygon(points, smooth=True, **kwargs)

    def create_ring_base(self, cx, cy, r, color):
        """绘制圆环底圈"""
        self.canvas.create_oval(
            cx - r,
            cy - r,
            cx + r,
            cy + r,
            outline=color,
            width=self.ring_width,
        )

    def draw_ring_progress(self, tag, cx, cy, r, progress, color):
        """绘制圆环进度弧（先删除旧的，再画新的）"""
        self.canvas.delete(tag)
        progress = max(0.0, min(1.0, float(progress)))
        if progress <= 0:
            return None
        # tkinter arc: extent 负值为顺时针；359.9 避免满圆不显示
        extent = -359.9 * progress
        return self.canvas.create_arc(
            cx - r,
            cy - r,
            cx + r,
            cy + r,
            start=90,
            extent=extent,
            style="arc",
            outline=color,
            width=self.ring_width,
            tags=tag,
        )

    def build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0, font=("Microsoft YaHei UI", 9))
        self.menu.add_checkbutton(
            label="窗口置顶",
            variable=self.topmost_var,
            command=self.toggle_topmost,
        )
        self.menu.add_checkbutton(
            label="整点语音报时",
            variable=self.chime_var,
            command=self.toggle_chime,
        )
        self.menu.add_checkbutton(
            label="夜间免打扰 (23:00-07:00)",
            variable=self.quiet_var,
            command=self.toggle_quiet,
        )
        self.menu.add_command(label="试听当前时间报时", command=self.test_speak)

        # 透明度子菜单
        alpha_menu = tk.Menu(self.menu, tearoff=0, font=("Microsoft YaHei UI", 9))
        for label, val in [
            ("100% (不透明)", 1.0),
            ("96% (默认)", 0.96),
            ("88%", 0.88),
            ("75%", 0.75),
            ("60%", 0.60),
        ]:
            alpha_menu.add_radiobutton(
                label=label,
                value=val,
                variable=self.alpha_var,
                command=lambda v=val: self.set_alpha(v),
            )
        self.menu.add_cascade(label="透明度", menu=alpha_menu)

        self.menu.add_separator()
        self.menu.add_command(label="退出时钟", command=self.quit_app)

    def bind_events(self):
        for widget in (self.root, self.canvas):
            widget.bind("<ButtonPress-1>", self.start_move)
            widget.bind("<B1-Motion>", self.do_move)
            widget.bind("<ButtonRelease-1>", self.stop_move)
            widget.bind("<Button-3>", self.show_menu)

    def position_window(self):
        self.root.update_idletasks()
        w = self.W
        h = self.H
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x, y = self.config.get("x"), self.config.get("y")
        # 若无保存位置或位置超出屏幕范围，则默认放在右上角
        if x is None or y is None or not (-w // 2 <= x <= sw - 40 and 0 <= y <= sh - 40):
            x = sw - w - 36
            y = 36
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def update_clock(self):
        now = datetime.now()

        # 更新时间
        self.canvas.itemconfig(self.time_id, text=now.strftime("%H:%M"))
        self.canvas.itemconfig(self.sec_id, text=now.strftime(":%S"))

        # 更新圆环（秒 / 分 / 时）
        sec_progress = now.second / 60.0
        min_progress = (now.minute + now.second / 60.0) / 60.0
        hour_12 = now.hour % 12
        hour_progress = (hour_12 + now.minute / 60.0) / 12.0
        if hour_progress == 0 and now.hour % 12 == 0 and (now.minute > 0 or now.second > 0):
            # 12点后有分钟/秒时，显示微小进度避免空环
            hour_progress = (now.minute / 60.0) / 12.0

        sec_cx, sec_cy = self.ring_centers["sec"]
        min_cx, min_cy = self.ring_centers["min"]
        hour_cx, hour_cy = self.ring_centers["hour"]

        self.draw_ring_progress("sec_ring", sec_cx, sec_cy, self.ring_radius, sec_progress, self.cyan)
        self.draw_ring_progress("min_ring", min_cx, min_cy, self.ring_radius, min_progress, self.green)
        self.draw_ring_progress("hour_ring", hour_cx, hour_cy, self.ring_radius, hour_progress, self.orange)

        self.canvas.itemconfig(self.sec_ring_text, text=f"{now.second:02d}")
        self.canvas.itemconfig(self.min_ring_text, text=f"{now.minute:02d}")
        self.canvas.itemconfig(self.hour_ring_text, text=f"{now.hour:02d}")

        # 确保圆环文字在弧线之上
        self.canvas.tag_raise("ring_fg")

        # 日期变化时更新公历与农历（避免重复计算）
        date_key = now.strftime("%Y-%m-%d")
        if date_key != self.last_date_key:
            self.last_date_key = date_key
            weekday = WEEKDAYS[now.weekday()]
            self.canvas.itemconfig(
                self.date_id,
                text=f"{now.year}年{now.month}月{now.day}日  {weekday}",
            )
            main, extra = self.get_lunar_parts(now)
            self.canvas.itemconfig(self.lunar_main_id, text=main)
            self.canvas.itemconfig(self.lunar_extra_id, text=extra)

        # 整点报时检测（允许 0~2 秒窗口，防止系统瞬间卡顿漏报）
        if self.chime_var.get() and now.minute == 0 and now.second <= 2:
            hour_key = (date_key, now.hour)
            if self.last_announced_key != hour_key:
                self.last_announced_key = hour_key
                in_quiet = self.quiet_var.get() and (now.hour >= 23 or now.hour < 7)
                if not in_quiet:
                    text = self.build_speech_text(now, is_hourly=True)
                    self.speak_async(text)

        # 每 200 毫秒刷新一次，保证秒数切换精准
        self.root.after(200, self.update_clock)

    @staticmethod
    def get_lunar_parts(dt: datetime):
        lunar = Lunar.fromDate(dt)
        ganzhi = lunar.getYearInGanZhi()
        shengxiao = lunar.getYearShengXiao()
        month_cn = lunar.getMonthInChinese()
        day_cn = lunar.getDayInChinese()
        main = f"{ganzhi}({shengxiao})年  {month_cn}月{day_cn}"
        extras = []
        jieqi = lunar.getJieQi()
        if jieqi:
            extras.append(jieqi)
        festivals = lunar.getFestivals()
        if festivals:
            extras.append(festivals[0])
        extra = " · ".join(extras)
        return main, extra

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
        # 防止连续点击导致语音重叠
        if not self.speak_lock.acquire(blocking=False):
            return

        def _worker():
            initialized = False
            try:
                pythoncom.CoInitialize()
                initialized = True
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                # 优先选择中文语音包
                try:
                    for voice in speaker.GetVoices():
                        desc = voice.GetDescription()
                        if any(
                            k in desc
                            for k in ("Chinese", "Huihui", "Yaoyao", "Kangkang", "Xiaoxiao")
                        ):
                            speaker.Voice = voice
                            break
                except Exception:
                    pass
                speaker.Rate = 0
                speaker.Volume = 100
                speaker.Speak(text)
            except Exception as e:
                print(f"语音播报失败: {e}")
            finally:
                if initialized:
                    pythoncom.CoUninitialize()
                self.speak_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def test_speak(self):
        text = self.build_speech_text(datetime.now(), is_hourly=False)
        self.speak_async(text)

    def refresh_status_badge(self):
        if self.chime_var.get():
            self.canvas.itemconfig(self.status_dot, fill=self.green)
            self.canvas.itemconfig(self.status_text, text="报时开启", fill=self.green)
        else:
            self.canvas.itemconfig(self.status_dot, fill=self.gray)
            self.canvas.itemconfig(self.status_text, text="报时关闭", fill=self.gray)

    def toggle_topmost(self):
        val = self.topmost_var.get()
        self.root.attributes("-topmost", val)
        self.config["topmost"] = val
        self.save_config()

    def toggle_chime(self):
        self.config["chime"] = self.chime_var.get()
        self.refresh_status_badge()
        self.save_config()

    def toggle_quiet(self):
        self.config["quiet_hours"] = self.quiet_var.get()
        self.save_config()

    def set_alpha(self, val: float):
        self.root.attributes("-alpha", val)
        self.config["alpha"] = val
        self.save_config()

    def start_move(self, event):
        self._dragging = True
        self._offset_x = event.x_root - self.root.winfo_x()
        self._offset_y = event.y_root - self.root.winfo_y()

    def do_move(self, event):
        if self._dragging:
            x = event.x_root - self._offset_x
            y = event.y_root - self._offset_y
            self.root.geometry(f"+{x}+{y}")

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

    def load_config(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self.config.update(data)
            except Exception:
                pass

    def save_config(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def quit_app(self):
        self.save_config()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = DesktopClock()
    app.run()