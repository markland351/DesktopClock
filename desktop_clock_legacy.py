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
            "alpha": 0.88,
        }
        self.load_config()

        # 窗口样式：无边框、置顶、半透明
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", self.config["topmost"])
        self.root.attributes("-alpha", self.config["alpha"])

        # 配色方案（现代深色主题）
        self.bg_color = "#181825"
        self.border_color = "#313244"
        self.time_color = "#F1F5F9"
        self.sec_color = "#38BDF8"
        self.date_color = "#CBD5E1"
        self.lunar_color = "#FBBF24"
        self.status_on_color = "#4ADE80"
        self.status_off_color = "#64748B"

        self.root.configure(bg=self.border_color)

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

        self.build_ui()
        self.build_menu()
        self.bind_events()

        # 先刷新一次内容以计算真实窗口大小，再定位
        self.update_clock()
        self.position_window()

    def build_ui(self):
        # 外层容器（留出 1px 边框）
        self.container = tk.Frame(self.root, bg=self.bg_color, padx=22, pady=14)
        self.container.pack(fill="both", expand=True, padx=1, pady=1)

        # 顶部栏：公历日期 + 星期 + 报时状态
        top_frame = tk.Frame(self.container, bg=self.bg_color)
        top_frame.pack(fill="x")

        self.date_label = tk.Label(
            top_frame,
            text="",
            font=("Microsoft YaHei UI", 11),
            fg=self.date_color,
            bg=self.bg_color,
        )
        self.date_label.pack(side="left")

        self.status_label = tk.Label(
            top_frame,
            text="",
            font=("Microsoft YaHei UI", 9),
            bg=self.bg_color,
        )
        self.status_label.pack(side="right", padx=(12, 0))
        self.refresh_status_badge()

        # 中间栏：大号时间（时:分 + 秒）
        time_frame = tk.Frame(self.container, bg=self.bg_color)
        time_frame.pack(pady=(2, 2))

        self.hm_label = tk.Label(
            time_frame,
            text="00:00",
            font=("Segoe UI", 46, "bold"),
            fg=self.time_color,
            bg=self.bg_color,
        )
        self.hm_label.pack(side="left")

        self.sec_label = tk.Label(
            time_frame,
            text=":00",
            font=("Segoe UI", 22, "bold"),
            fg=self.sec_color,
            bg=self.bg_color,
        )
        self.sec_label.pack(side="left", anchor="s", pady=(0, 10))

        # 底部栏：农历信息
        self.lunar_label = tk.Label(
            self.container,
            text="",
            font=("Microsoft YaHei UI", 10),
            fg=self.lunar_color,
            bg=self.bg_color,
        )
        self.lunar_label.pack()

    def build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0, font=("Microsoft YaHei UI", 9))
        self.menu.add_checkbutton(
            label="窗口置顶", variable=self.topmost_var, command=self.toggle_topmost
        )
        self.menu.add_checkbutton(
            label="整点语音报时", variable=self.chime_var, command=self.toggle_chime
        )
        self.menu.add_checkbutton(
            label="夜间免打扰 (23:00-07:00)",
            variable=self.quiet_var,
            command=self.toggle_quiet,
        )
        self.menu.add_command(label="试听当前时间报时", command=self.test_speak)

        # 透明度子菜单
        alpha_menu = tk.Menu(self.menu, tearoff=0, font=("Microsoft YaHei UI", 9))
        for label, val in [("100% (不透明)", 1.0), ("88% (默认)", 0.88), ("75%", 0.75), ("60%", 0.60), ("45%", 0.45)]:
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
        self.root.bind("<ButtonPress-1>", self.start_move)
        self.root.bind("<B1-Motion>", self.do_move)
        self.root.bind("<ButtonRelease-1>", self.stop_move)
        self.root.bind("<Button-3>", self.show_menu)

    def position_window(self):
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()

        x, y = self.config.get("x"), self.config.get("y")
        # 若无保存位置或位置超出屏幕范围，则默认放在右上角
        if x is None or y is None or not (-w // 2 <= x <= sw - 40 and 0 <= y <= sh - 40):
            x = sw - w - 36
            y = 36

        self.root.geometry(f"+{x}+{y}")

    def update_clock(self):
        now = datetime.now()

        # 更新时间
        self.hm_label.config(text=now.strftime("%H:%M"))
        self.sec_label.config(text=now.strftime(":%S"))

        # 日期变化时更新公历与农历（避免重复计算）
        date_key = now.strftime("%Y-%m-%d")
        if date_key != self.last_date_key:
            self.last_date_key = date_key
            weekday = WEEKDAYS[now.weekday()]
            self.date_label.config(text=f"{now.year}年{now.month:02d}月{now.day:02d}日  {weekday}")
            self.lunar_label.config(text=self.get_lunar_text(now))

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
    def get_lunar_text(dt: datetime) -> str:
        lunar = Lunar.fromDate(dt)
        ganzhi = lunar.getYearInGanZhi()
        shengxiao = lunar.getYearShengXiao()
        month_cn = lunar.getMonthInChinese()
        day_cn = lunar.getDayInChinese()

        text = f"农历 {ganzhi}({shengxiao})年 {month_cn}月{day_cn}"

        extras = []
        jieqi = lunar.getJieQi()
        if jieqi:
            extras.append(jieqi)
        festivals = lunar.getFestivals()
        if festivals:
            extras.append(festivals[0])

        if extras:
            text += "  ·  " + " ".join(extras)
        return text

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
        elif m < 10:
            return f"现在是北京时间，{period}{h_str}点零{m}分。"
        else:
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
                        if any(k in desc for k in ("Chinese", "Huihui", "Yaoyao", "Kangkang", "Xiaoxiao")):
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
            self.status_label.config(text="♪ 报时开", fg=self.status_on_color)
        else:
            self.status_label.config(text="♪ 报时关", fg=self.status_off_color)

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