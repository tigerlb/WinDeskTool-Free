#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
win10方便桌面设置工具 v.2026.11.27（支持 1600×900 / 1K / 2K / 4K）

特性：
  - 一键切换 1600×900 / 1K / 2K / 4K 预设分辨率（自动检测显示器是否支持）
  - 多显示器支持：检测每台显示器，数字标识按钮 + 下拉菜单选择目标显示器
  - 依赖 Python 标准库（ctypes + tkinter）及 Pillow（用于图标显示）

用法：
  python res_switcher.py
  或直接双击「启动切换工具.bat」
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys
import threading
import queue
import winreg
import webbrowser
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk, colorchooser, filedialog, simpledialog
from PIL import Image, ImageTk
import wallpaper_tools as wallpaper
import desktop_icons
import shell_visibility

# 发布版本使用日期 YYYY.MM.DD；每次发布时更新，运行时保持固定。
APP_VERSION = "2026.11.27"
APP_NAME = "win10方便桌面设置工具免费版"
HELP_VIDEO_URL = "https://www.bilibili.com/video/BV1HJW36aEcp/?vd_source=298a4333cdfd872b19204d7f7b912fd3"
AUTHOR_URL = "https://space.bilibili.com/12882636?spm_id_from=333.788.upinfo.head.click"


def _resource_path(rel):
    """兼容 PyInstaller 单文件模式：资源解压在 _MEIPASS 临时目录。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


# 风车图标路径（与脚本同目录）
ICON_PATH = _resource_path("A_colorful_pinwheel_windmill_t_2026-08-18T03-32-02.png")

# ─── 分辨率预设（可自行增删改，工具会自动检测每项是否被显示器支持）───
PRESETS = [
    {"name": "1K (1080P)",     "width": 1920, "height": 1080},
    {"name": "4K (2160P)",     "width": 3840, "height": 2160},
]

# ─── Win32 常量 ─────────────────────────────────────────
ENUM_CURRENT_SETTINGS = -1

DISP_CHANGE_SUCCESSFUL = 0
DISP_CHANGE_RESTART = 1
DISP_CHANGE_FAILED = -1
DISP_CHANGE_BADMODE = -2
DISP_CHANGE_NOTUPDATED = -3
DISP_CHANGE_BADFLAGS = -4
DISP_CHANGE_BADPARAM = -5
DISP_CHANGE_BADDUALVIEW = -6

CDS_UPDATEREGISTRY = 0x00000001
CDS_TEST = 0x00000002
CDS_GLOBAL = 0x00000008

DM_BITSPERPEL = 0x00040000
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000

DISP_CHANGE_MESSAGES = {
    DISP_CHANGE_RESTART: "设置已保存，但需要重启系统才能完全生效",
    DISP_CHANGE_FAILED: "切换失败：显示驱动拒绝了该设置",
    DISP_CHANGE_BADMODE: "切换失败：显示器不支持该分辨率或刷新率",
    DISP_CHANGE_NOTUPDATED: "切换失败：无法更新显示设置",
    DISP_CHANGE_BADFLAGS: "切换失败：内部参数标志无效",
    DISP_CHANGE_BADPARAM: "切换失败：参数无效",
    DISP_CHANGE_BADDUALVIEW: "切换失败：不支持多显示器模式",
}

# ─── DEVMODEW 结构（对齐 Windows 布局）──────────────────
class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wt.WCHAR * 32),
        ("dmSpecVersion", wt.WORD),
        ("dmDriverVersion", wt.WORD),
        ("dmSize", wt.WORD),
        ("dmDriverExtra", wt.WORD),
        ("dmFields", wt.DWORD),
        ("dmPosition", wt.POINTL),
        ("dmDisplayOrientation", wt.DWORD),
        ("dmDisplayFixedOutput", wt.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wt.WCHAR * 32),
        ("dmLogPixels", wt.WORD),
        ("dmBitsPerPel", wt.DWORD),
        ("dmPelsWidth", wt.DWORD),
        ("dmPelsHeight", wt.DWORD),
        ("dmDisplayFlags", wt.DWORD),
        ("dmDisplayFrequency", wt.DWORD),
        ("dmICMMethod", wt.DWORD),
        ("dmICMIntent", wt.DWORD),
        ("dmMediaType", wt.DWORD),
        ("dmDitherType", wt.DWORD),
        ("dmReserved1", wt.DWORD),
        ("dmReserved2", wt.DWORD),
        ("dmPanningWidth", wt.DWORD),
        ("dmPanningHeight", wt.DWORD),
    ]


if ctypes.sizeof(DEVMODEW) != 220:
    # 结构布局异常时给出提示（不影响后续按偏移量访问）
    print(f"[警告] DEVMODEW 结构大小异常: {ctypes.sizeof(DEVMODEW)} != 220")


# ─── DISPLAY_DEVICE 结构（显示器枚举用）────────────────
class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("DeviceName", wt.WCHAR * 32),
        ("DeviceString", wt.WCHAR * 128),
        ("StateFlags", wt.DWORD),
        ("DeviceID", wt.WCHAR * 128),
        ("DeviceKey", wt.WCHAR * 128),
    ]


DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001


user32 = ctypes.windll.user32
try:
    user32.SetProcessDPIAware()
except OSError:
    pass

user32.EnumDisplaySettingsW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.POINTER(DEVMODEW)]
user32.EnumDisplaySettingsW.restype = ctypes.c_bool
user32.EnumDisplayDevicesW.argtypes = [
    ctypes.c_wchar_p, wt.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wt.DWORD,
]
user32.EnumDisplayDevicesW.restype = ctypes.c_bool
user32.ChangeDisplaySettingsExW.argtypes = [
    ctypes.c_wchar_p, ctypes.POINTER(DEVMODEW), wt.HWND, wt.DWORD, ctypes.c_void_p,
]
user32.ChangeDisplaySettingsExW.restype = ctypes.c_long


# ─── Win32 显示接口封装 ─────────────────────────────────
def _new_devmode():
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    return dm


def get_current_mode(device=None):
    """返回当前显示模式 (宽, 高, 刷新率Hz, 位深)，失败返回 None。"""
    dm = _new_devmode()
    if user32.EnumDisplaySettingsW(device, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return (dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency, dm.dmBitsPerPel)
    return None


def enum_modes(device=None):
    """枚举显示器支持的所有模式，去重后返回 [(宽, 高, 刷新率Hz, 位深), ...]。"""
    modes = []
    dm = _new_devmode()
    i = 0
    while user32.EnumDisplaySettingsW(device, i, ctypes.byref(dm)):
        mode = (dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency, dm.dmBitsPerPel)
        if mode not in modes:
            modes.append(mode)
        i += 1
    return modes


def enum_displays():
    """枚举所有已连接到桌面的显示器。

    返回 [{"device", "name", "friendly", "mode"}, ...]，
    device 形如 '\\\\.\\DISPLAY1'，mode 为当前显示模式元组或 None。
    """
    displays = []
    i = 0
    while i < 16:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            break
        if dd.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP:
            friendly = dd.DeviceString.strip()
            mon = DISPLAY_DEVICEW()
            mon.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if user32.EnumDisplayDevicesW(dd.DeviceName, 0, ctypes.byref(mon), 0):
                if mon.DeviceString.strip():
                    friendly = mon.DeviceString.strip()
            displays.append({
                "device": dd.DeviceName.strip(),
                "name": dd.DeviceString.strip(),
                "friendly": friendly,
                "mode": get_current_mode(dd.DeviceName),
            })
        i += 1
    return displays


def find_best_mode(modes, width, height, cur_freq=0):
    """在枚举结果中查找目标分辨率的最优模式（刷新率优先取当前值，否则取最高）。"""
    cand = [m for m in modes if m[0] == width and m[1] == height]
    if not cand:
        return None
    if cur_freq:
        for m in cand:
            if m[2] == cur_freq:
                return m
    return max(cand, key=lambda m: (m[2], m[3]))


def change_resolution(width, height, freq=0, device=None, update_registry=True):
    """
    切换分辨率。先 CDS_TEST 预检避免黑屏，再正式应用。
    返回 DISP_CHANGE_* 代码；0 表示成功。
    """
    dm = _new_devmode()
    # 以当前设置为基底，保留位深等其它字段
    user32.EnumDisplaySettingsW(device, ENUM_CURRENT_SETTINGS, ctypes.byref(dm))
    dm.dmFields |= DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY | DM_BITSPERPEL
    dm.dmPelsWidth = width
    dm.dmPelsHeight = height
    if freq:
        dm.dmDisplayFrequency = freq

    # 预检
    res = user32.ChangeDisplaySettingsExW(device, ctypes.byref(dm), None, CDS_TEST, None)
    if res != DISP_CHANGE_SUCCESSFUL:
        return res

    flags = (CDS_UPDATEREGISTRY | CDS_GLOBAL) if update_registry else 0
    res = user32.ChangeDisplaySettingsExW(device, ctypes.byref(dm), None, flags, None)
    return res


def disp_change_text(code):
    if code == DISP_CHANGE_SUCCESSFUL:
        return "切换成功"
    return DISP_CHANGE_MESSAGES.get(code, f"切换失败（错误码 {code}）")



# 当前用户的 Windows 系统与应用颜色偏好。
THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
THEME_VALUES = ("SystemUsesLightTheme", "AppsUseLightTheme")


def read_theme():
    """返回 (系统浅色, 应用浅色)，不存在的设置按 Windows 默认浅色处理。"""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEME_KEY)
    except FileNotFoundError:
        return (True, True)
    with key:
        values = []
        for name in THEME_VALUES:
            try:
                value, _ = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                value = 1
            values.append(bool(value))
        return tuple(values)


def set_theme(dark):
    """保存当前用户颜色设置；第二次写入失败时恢复原值。"""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, THEME_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        previous = {}
        for name in THEME_VALUES:
            try:
                previous[name] = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                previous[name] = None
        changed = []
        try:
            for name in THEME_VALUES:
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(not dark))
                changed.append(name)
        except OSError as exc:
            for name in reversed(changed):
                try:
                    old = previous[name]
                    if old is None:
                        winreg.DeleteValue(key, name)
                    else:
                        winreg.SetValueEx(key, name, 0, old[1], old[0])
                except OSError as rollback_error:
                    raise OSError(f"写入失败且恢复原设置失败：{rollback_error}") from exc
            raise

    # 有超时的广播在工作线程执行，不阻塞界面，也不重启资源管理器。
    send = user32.SendMessageTimeoutW
    send.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_wchar_p,
                     wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
    send.restype = ctypes.c_ssize_t
    result = ctypes.c_size_t()
    return bool(send(0xFFFF, 0x001A, 0, "ImmersiveColorSet",
                     0x0002, 1000, ctypes.byref(result)))

# ─── 界面 ───────────────────────────────────────────────
class ResSwitcherApp:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        root.geometry("640x780")
        root.minsize(600, 720)
        self.theme_busy = False
        self.theme_results = queue.Queue()
        self.wallpaper_events = queue.Queue()
        self.wallpaper_busy = False
        self.wallpaper_signature = object()
        self.file_drop = None
        self.closing = False

        # 设置窗口图标
        self._set_window_icon()

        self.displays = enum_displays()
        self.current_idx = 0          # 当前选中的显示器下标

        self._build_ui()
        self._refresh()
        self._build_wallpaper_ui()
        self._build_help_ui()
        self._build_icons_ui()
        self.root.after(2000, self._watch_display_state)
        self.root.protocol("WM_DELETE_WINDOW", self._close_app)
        self.root.after(100, self._poll_wallpaper)
        self.root.after(300, self._watch_wallpaper)

    def _set_window_icon(self):
        """设置窗口图标为风车图片。"""
        try:
            if os.path.exists(ICON_PATH):
                img = Image.open(ICON_PATH)
                self.icon_photo = ImageTk.PhotoImage(img)
                self.root.iconphoto(True, self.icon_photo)
        except Exception:
            pass

    # ---------- UI ----------
    def _build_ui(self):
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True)
        self.settings_page = ttk.Frame(self.tabs)
        self.wallpaper_page = ttk.Frame(self.tabs)
        self.tabs.add(self.settings_page, text="界面设置")
        self.tabs.add(self.wallpaper_page, text="桌面壁纸")
        self.icons_page = ttk.Frame(self.tabs)
        self.tabs.add(self.icons_page, text="桌面图标")
        self.help_page = ttk.Frame(self.tabs)
        self.tabs.add(self.help_page, text="关于这个小工具")
        # 顶部：选中显示器状态
        self.top_frame = ttk.LabelFrame(self.settings_page, text="当前显示状态")
        self.top_frame.pack(fill="x", padx=12, pady=6)
        self.lbl_current = ttk.Label(self.top_frame, text="读取中…", wraplength=360)
        self.lbl_current.pack(side="left", fill="x", expand=True, padx=10, pady=8)
        self.lbl_current.bind(
            "<Configure>",
            lambda event: self.lbl_current.configure(wraplength=max(1, event.width)),
        )

        # 显示器展示区
        self.monitor_frame = ttk.LabelFrame(self.settings_page, text="当前检测到的显示器")
        self.monitor_frame.pack(fill="x", padx=12, pady=6)
        self.monitor_btns_frame = ttk.Frame(self.monitor_frame)
        self.monitor_btns_frame.pack(fill="x", padx=8, pady=(8, 4))
        self.monitor_buttons = {}
        self.lbl_monitor_detail = ttk.Label(self.monitor_frame, text="", wraplength=580)
        self.lbl_monitor_detail.pack(anchor="w", padx=10, pady=(0, 4))

        # 下拉菜单：选择要修改的显示器
        self.combo_frame = ttk.Frame(self.monitor_frame)
        self.combo_frame.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Label(self.combo_frame, text="选择显示器修改参数:").pack(side="left")
        self.monitor_combo = ttk.Combobox(self.combo_frame, state="readonly", width=42)
        self.monitor_combo.pack(side="left", padx=8)
        self.monitor_combo.bind("<<ComboboxSelected>>", self._on_combo_selected)

        # 预设按钮
        self.preset_frame = ttk.LabelFrame(self.settings_page, text="分辨率预设（仅经过验证16:9的屏幕）")
        self.preset_frame.pack(fill="x", padx=12, pady=6)
        self.preset_buttons = {}
        for i, p in enumerate(PRESETS):
            row, col = divmod(i, 2)
            btn = ttk.Button(
                self.preset_frame,
                text=f"{p['name']}\n{p['width']} × {p['height']}",
                state="disabled",
            )
            btn.grid(row=row, column=col, padx=10, pady=8, sticky="ew")
            self.preset_frame.columnconfigure(col, weight=1)
            btn.configure(command=lambda i=i: self.switch_preset(i))
            self.preset_buttons[i] = btn

        self.custom_resolutions = [None, None]
        self.custom_resolution_buttons = []
        for i in range(2):
            button = ttk.Button(self.preset_frame, text=f"自定义分辨率 {i + 1}…",
                                command=lambda i=i: self.choose_resolution(i))
            button.grid(row=1, column=i, padx=10, pady=8, sticky="ew")
            self.custom_resolution_buttons.append(button)

        self.theme_frame = ttk.LabelFrame(self.settings_page, text="Windows 颜色模式（当前用户的系统与应用）")
        self.theme_frame.pack(fill="x", padx=12, pady=6)
        self.lbl_theme = ttk.Label(self.theme_frame, text="读取中…")
        self.lbl_theme.pack(anchor="w", padx=10, pady=(8, 4))
        theme_buttons = ttk.Frame(self.theme_frame)
        theme_buttons.pack(fill="x", padx=10, pady=(0, 8))
        self.dark_button = ttk.Button(theme_buttons, text="☀ 深色模式",
                                      command=lambda: self.switch_theme(True))
        self.dark_button.pack(side="left", padx=(0, 8))
        self.light_button = ttk.Button(theme_buttons, text="☼ 浅色模式",
                                       command=lambda: self.switch_theme(False))
        self.light_button.pack(side="left")
        ttk.Label(theme_buttons, text="部分应用需重新打开才会生效").pack(side="left", padx=12)

        colors = ttk.LabelFrame(self.settings_page, text="护眼RGB-软件窗口底色（支持系统颜色的软件）")
        colors.pack(fill="x", padx=12, pady=6)
        self.custom_colors = [None] * 2
        self.custom_color_buttons = []
        for i, rgb in enumerate(((148,197,184),(206,227,208))):
            colors.columnconfigure(i, weight=1, uniform="colors")
            tk.Button(colors, text=",".join(map(str, rgb)), width=1,
                      bg="#%02x%02x%02x" % rgb, fg="black",
                      command=lambda rgb=rgb: self.apply_background(rgb)).grid(
                          row=0, column=i, sticky="ew", padx=4, pady=3)
            button = tk.Button(colors, text=f"自定义 {i + 1}…", width=1,
                               command=lambda i=i: self.choose_background(i))
            button.grid(row=1, column=i, sticky="ew", padx=4, pady=3)
            self.custom_color_buttons.append(button)
        ttk.Label(colors, text="仅影响遵循系统窗口色的软件；网页和自带主题的软件可能不跟随。",
                  wraplength=540).grid(row=2,column=0,columnspan=2,padx=6,pady=3)
        # 日志
        self.log_frame = ttk.LabelFrame(self.settings_page, text="运行日志")
        self.log_frame.pack(fill="both", expand=True, padx=12, pady=6)
        self.log_text = scrolledtext.ScrolledText(self.log_frame, height=6, state="disabled",
                                                  font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

    def _build_wallpaper_ui(self):
        page = self.wallpaper_page
        self.wallpaper_monitors = []
        self.selected_wallpaper_monitor = None
        self.wallpaper_colors = []
        self.wallpaper_background = (255, 255, 255)
        ttk.Label(page, text="桌面壁纸", font=("Microsoft YaHei", 14, "bold")).pack(
            anchor="w", padx=16, pady=(12, 6))
        selector = ttk.Frame(page)
        selector.pack(fill="x", padx=16, pady=4)
        ttk.Label(selector, text="当前显示器").pack(side="left", padx=(0, 10))
        self.wallpaper_monitor_combo = ttk.Combobox(selector, state="readonly", width=42)
        self.wallpaper_monitor_combo.pack(side="left", fill="x", expand=True)
        self.wallpaper_monitor_combo.bind("<<ComboboxSelected>>", self._on_wallpaper_monitor_selected)
        ttk.Label(page, text="仅设置所选屏幕：大图等比缩小，小图原尺寸居中；其他屏幕不变。",
                  wraplength=540).pack(anchor="w", padx=16, pady=3)
        self.drop_area = tk.Label(page, text="将一张图片拖到这里，设置到当前显示器",
                                  relief="groove", borderwidth=2, height=2, bg="#edf3f6")
        self.drop_area.pack(fill="x", padx=16, pady=6)
        actions = ttk.Frame(page)
        actions.pack(fill="x", padx=16)
        self.wallpaper_pick = ttk.Button(actions, text="选择图片…", command=self._pick_wallpaper)
        self.wallpaper_pick.pack(side="left")
        self.wallpaper_refresh = ttk.Button(actions, text="重新读取壁纸",
                                            command=lambda: self._start_wallpaper_job("read"))
        self.wallpaper_refresh.pack(side="left", padx=8)
        self.backup_open = ttk.Button(actions, text="打开备份目录",
                                      command=self._open_backup_directory)
        self.backup_open.pack(side="left")
        self.backup_status = ttk.Label(page, text="原壁纸备份至“图片 / 壁纸备份”，优先保留原格式与文件名。",
                                       wraplength=540)
        self.backup_status.pack(fill="x", padx=16, pady=(6, 0))
        self.wallpaper_status = ttk.Label(page, text="正在读取所选屏幕壁纸…", wraplength=540)
        self.wallpaper_status.pack(fill="x", padx=16, pady=6)
        self.wallpaper_preview = tk.Label(page, text="暂无壁纸", bg="#eeeeee")
        self.wallpaper_preview.pack(fill="x", padx=16, pady=4)
        color_header = ttk.Frame(page)
        color_header.pack(fill="x", padx=16, pady=(8, 4))
        ttk.Label(color_header, text="桌面背景色 · 壁纸主色").pack(side="left")
        self.custom_desktop_color = ttk.Button(color_header, text="自定义背景色…",
                                               command=self._choose_desktop_color)
        self.custom_desktop_color.pack(side="right")
        palette = ttk.Frame(page)
        palette.pack(fill="x", padx=12)
        self.wallpaper_color_buttons = []
        for i in range(8):
            palette.columnconfigure(i % 4, weight=1, uniform="palette")
            button = tk.Button(palette, text="—", width=1, height=2, state="disabled")
            button.grid(row=i // 4, column=i % 4, sticky="ew", padx=4, pady=3)
            self.wallpaper_color_buttons.append(button)
        self.desktop_color_status = ttk.Label(page,
            text="颜色仅作用于当前屏幕的壁纸留白；铺满屏幕时不可见。", wraplength=540)
        self.desktop_color_status.pack(fill="x", padx=16, pady=6)
        ttk.Label(page, text="支持 JPG、PNG、BMP、WebP、TIFF、GIF（首帧）。",
                  wraplength=540).pack(anchor="w", padx=16, pady=4)
        try:
            self.file_drop = wallpaper.FileDrop(self.drop_area, self.wallpaper_events)
        except OSError as exc:
            self.drop_area.config(text="拖放不可用，请使用“选择图片…”")
            self.log(f"启用拖放失败：{exc}")
        try:
            self._refresh_wallpaper_monitors(initial=True)
        except OSError as exc:
            self.wallpaper_status.config(text=f"无法读取显示器：{exc}")
            self._wallpaper_controls()

    def _refresh_wallpaper_monitors(self, initial=False):
        monitors = wallpaper.list_wallpaper_monitors()
        if monitors == self.wallpaper_monitors and not initial:
            return
        self.wallpaper_monitors = monitors
        labels = []
        for i, item in enumerate(monitors):
            device = item.get("device", "")
            number = device.rsplit("DISPLAY", 1)[-1] if "DISPLAY" in device else str(i + 1)
            label = f"显示器 {number} · {item['size'][0]} × {item['size'][1]}"
            labels.append(label + ("（主显示器）" if item["primary"] else ""))
        self.wallpaper_monitor_combo["values"] = labels
        if initial and monitors:
            self.selected_wallpaper_monitor = next(
                (item["id"] for item in monitors if item["primary"]), monitors[0]["id"])
        index = next((i for i, item in enumerate(monitors)
                      if item["id"] == self.selected_wallpaper_monitor), -1)
        if index >= 0:
            self.wallpaper_monitor_combo.current(index)
        else:
            self.selected_wallpaper_monitor = None
            self.wallpaper_monitor_combo.set("")
            self.wallpaper_status.config(text="请选择已连接的显示器")
            self._show_wallpaper_palette([], None)
        self.wallpaper_signature = object()
        self._wallpaper_controls()

    def _on_wallpaper_monitor_selected(self, _event=None):
        if self.wallpaper_busy:
            return
        index = self.wallpaper_monitor_combo.current()
        if index < 0:
            return
        self.selected_wallpaper_monitor = self.wallpaper_monitors[index]["id"]
        self.wallpaper_signature = object()
        self._show_wallpaper_palette([], None)
        self._start_wallpaper_job("read")

    def _wallpaper_controls(self):
        enabled = bool(self.selected_wallpaper_monitor) and not self.wallpaper_busy
        state = "normal" if enabled else "disabled"
        self.wallpaper_pick.config(state=state)
        self.wallpaper_refresh.config(state=state)
        self.custom_desktop_color.config(state=state)
        self.wallpaper_monitor_combo.config(state="disabled" if self.wallpaper_busy else "readonly")
        for i, button in enumerate(self.wallpaper_color_buttons):
            button.config(state="normal" if enabled and i < len(self.wallpaper_colors) else "disabled")

    def _open_backup_directory(self):
        try:
            directory = wallpaper.ensure_backup_directory()
            os.startfile(str(directory))
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"打开壁纸备份目录失败：{exc}")

    def _pick_wallpaper(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择当前屏幕的壁纸",
            filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff *.gif"),
                       ("所有文件", "*.*")])
        if path:
            self._start_wallpaper_job("set", path)

    def _choose_desktop_color(self):
        if self.wallpaper_busy or not self.selected_wallpaper_monitor:
            return
        color, _ = colorchooser.askcolor(self.wallpaper_background, parent=self.root,
                                        title="当前显示器的自定义背景色")
        if color is not None:
            self._set_desktop_color(tuple(int(v) for v in color))

    def _set_desktop_color(self, rgb):
        self._start_wallpaper_job("color", rgb)

    def _start_wallpaper_job(self, action, path=None):
        if self.wallpaper_busy or self.closing:
            return
        monitor_id = self.selected_wallpaper_monitor
        if not monitor_id:
            self.wallpaper_status.config(text="请先选择显示器")
            return
        self.wallpaper_busy = True
        self._wallpaper_controls()
        self.wallpaper_status.config(text="正在读取壁纸…" if action == "read"
                                     else "正在备份原壁纸并设置当前屏幕…")
        def work():
            try:
                if action == "set":
                    result = wallpaper.set_wallpaper(path, monitor_id)
                elif action == "color":
                    result = wallpaper.set_desktop_color(path, monitor_id)
                else:
                    result = wallpaper.read_wallpaper(monitor_id)
                self.wallpaper_events.put(("result", (monitor_id, action, result, None)))
            except Exception as exc:
                self.wallpaper_events.put(("result", (monitor_id, action, None, str(exc))))
        threading.Thread(target=work, daemon=True).start()

    def _poll_wallpaper(self):
        if self.closing:
            return
        try:
            while True:
                event, payload = self.wallpaper_events.get_nowait()
                if event == "drop":
                    if self.wallpaper_busy:
                        self.wallpaper_status.config(text="正在处理，请完成后再拖入。")
                    else:
                        self._start_wallpaper_job("set", payload)
                elif event == "drop_error":
                    self.wallpaper_status.config(text=payload)
                elif event == "result":
                    monitor_id, action, result, error = payload
                    self.wallpaper_busy = False
                    self._wallpaper_controls()
                    if monitor_id != self.selected_wallpaper_monitor:
                        continue
                    if error:
                        self.wallpaper_status.config(text=f"处理失败：{error}")
                        self.log(f"壁纸处理失败：{error}")
                        if action == "read":
                            self._show_wallpaper_palette([], None)
                        continue
                    path, colors, preview = result[:3]
                    self.wallpaper_signature = self._wallpaper_signature()
                    self._show_wallpaper_palette(colors, preview)
                    if action != "read":
                        original, fitted, screen, backup, background = result[3:]
                        if backup:
                            self.backup_status.config(text="所选屏幕的原壁纸已备份，可点击“打开备份目录”查看。")
                            self.log(f"原壁纸备份：{backup}")
                        else:
                            self.backup_status.config(text="所选屏幕原来没有图片壁纸，无需图片备份。")
                        message = (f"已设置当前屏幕：{original[0]}×{original[1]} → "
                                   f"{fitted[0]}×{fitted[1]}（屏幕 {screen[0]}×{screen[1]}）")
                        if action == "color":
                            message = "已更新当前显示器的壁纸背景色"
                    else:
                        background = result[3]
                        message = f"当前壁纸：{os.path.basename(path)}" if path else "当前屏幕没有图片壁纸"
                    self.wallpaper_background = background
                    self.desktop_color_status.config(
                        text=f"当前屏幕背景色：RGB {background}，显示在壁纸留白处。")
                    self.wallpaper_status.config(text=message)
                    self.log(message)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_wallpaper)

    def _show_wallpaper_palette(self, colors, preview):
        self.wallpaper_colors = colors
        if preview is not None:
            preview = preview.copy()
            preview.thumbnail((460, 110), Image.Resampling.LANCZOS)
        self.wallpaper_photo = ImageTk.PhotoImage(preview) if preview is not None else None
        self.wallpaper_preview.config(image=self.wallpaper_photo or "",
                                      text="" if preview is not None else "暂无可读取的壁纸")
        for i, button in enumerate(self.wallpaper_color_buttons):
            if i < len(colors):
                rgb = colors[i]
                color = "#%02x%02x%02x" % rgb
                fg = "black" if sum(v*w for v,w in zip(rgb, (299,587,114))) >= 128000 else "white"
                button.config(text=color.upper(), bg=color, fg=fg,
                              command=lambda rgb=rgb: self._set_desktop_color(rgb))
            else:
                button.config(text="—", bg="#eeeeee", fg="black", command="")
        self._wallpaper_controls()

    def _wallpaper_signature(self):
        if not self.selected_wallpaper_monitor:
            return None
        try:
            path = wallpaper.current_wallpaper(self.selected_wallpaper_monitor)
            stat = os.stat(path) if path else None
            return self.selected_wallpaper_monitor, path, stat.st_mtime_ns if stat else None
        except OSError:
            return None

    def _watch_wallpaper(self):
        if self.closing:
            return
        try:
            if not self.wallpaper_busy:
                self._refresh_wallpaper_monitors()
                signature = self._wallpaper_signature()
                if self.selected_wallpaper_monitor and signature != self.wallpaper_signature:
                    self.wallpaper_signature = signature
                    self._start_wallpaper_job("read")
        except OSError as exc:
            self.wallpaper_status.config(text=f"无法读取显示器：{exc}")
        self.root.after(4000, self._watch_wallpaper)

    def _close_app(self):
        if self.icons_busy:
            self.icons_status.config(text="正在处理图标布局，请完成后再关闭。")
            self.tabs.select(self.icons_page)
            return
        if self.wallpaper_busy:
            self.wallpaper_status.config(text="正在处理壁纸，请完成后再关闭。")
            self.tabs.select(self.wallpaper_page)
            return
        self.closing = True
        if self.file_drop:
            self.file_drop.close()
        self.root.destroy()

    # ---------- 桌面图标 ----------
    def _build_icons_ui(self):
        self.icons_events = queue.Queue()
        self.icons_busy = False
        self.icons_store = None
        page = self.icons_page
        style = ttk.Style(self.root)
        style.configure("Icons.TButton", font=("Microsoft YaHei", 9), padding=(8, 3))
        style.configure("Icons.TLabel", font=("Microsoft YaHei", 9))
        style.configure("Icons.TLabelframe.Label", font=("Microsoft YaHei", 9, "bold"))
        style.configure("Icons.Treeview", font=("Microsoft YaHei", 9), rowheight=25)
        style.configure("Icons.Treeview.Heading", font=("Microsoft YaHei", 9))
        ttk.Label(page, text="桌面图标", font=("Microsoft YaHei", 16, "bold")).pack(
            anchor="w", padx=20, pady=(18, 6))
        ttk.Label(page, text="调整桌面显示方式，保存常用布局，按需一键恢复。",
                  wraplength=520).pack(anchor="w", padx=20, pady=4)
        display_group = ttk.LabelFrame(page, text="桌面显示", padding=12)
        display_group.pack(fill="x", padx=20, pady=(12, 6))
        options = ttk.Frame(display_group)
        options.pack(fill="x")
        self.icons_view_button = ttk.Button(options, text="查看 ▾",
                                             command=lambda: self._show_icons_menu("size"))
        self.icons_view_button.pack(side="left")
        self.icons_sort_button = ttk.Button(options, text="排序方式 ▾",
                                             command=lambda: self._show_icons_menu("sort"))
        self.icons_sort_button.pack(side="left", padx=8)
        self.icons_auto_button = ttk.Button(options, text="自动排列图标：读取中",
                                             command=lambda: self._start_icons_job("toggle_auto"))
        self.icons_auto_button.pack(side="left")
        visibility = ttk.Frame(display_group)
        visibility.pack(fill="x", pady=(10, 0))
        self.icons_arrow_button = ttk.Button(visibility, text="快捷方式角标：读取中",
                                              command=lambda: self._start_icons_job("toggle_arrows"))
        self.icons_arrow_button.pack(side="left")
        self.icons_extension_button = ttk.Button(visibility, text="文件扩展名：读取中",
                                                  command=lambda: self._start_icons_job("toggle_extensions"))
        self.icons_extension_button.pack(side="left", padx=(8, 0))
        ttk.Label(display_group, text="角标设置可能需要管理员确认；若未即时刷新，重新登录后生效。",
                  wraplength=490, foreground="#626a73").pack(anchor="w", pady=(10, 0))
        self.icons_view_menu = tk.Menu(self.root, tearoff=False)
        for key, label in (("large", "大图标"), ("medium", "中图标"), ("small", "小图标")):
            self.icons_view_menu.add_command(label=label,
                command=lambda choice=key: self._start_icons_job("size", choice))
        self.icons_sort_menu = tk.Menu(self.root, tearoff=False)
        for key, label in (("name", "按名称"), ("type", "按类型"), ("time", "按时间")):
            self.icons_sort_menu.add_command(label=label,
                command=lambda choice=key: self._start_icons_job("sort", choice))
        self.icons_status = ttk.Label(page, text="点击“保存当前布局”会自动保存并命名新方案。",
                                     wraplength=520)
        self.icons_status.pack(fill="x", padx=20, pady=(6, 8))
        ttk.Label(page, text="时间排序按修改时间由新到旧；布局仅手动恢复，无需常驻。\n"
                  "恢复布局前请关闭自动排列，并保持原显示配置和图标大小。",
                  wraplength=520, justify="left").pack(side="bottom", fill="x", padx=20, pady=(8, 14))
        plans = ttk.LabelFrame(page, text="图标布局方案")
        plans.pack(fill="both", expand=True, padx=20, pady=6)
        actions = ttk.Frame(plans)
        actions.pack(fill="x", padx=10, pady=(10, 0))
        self.icons_save_button = ttk.Button(actions, text="＋ 保存当前布局",
                                            command=lambda: self._start_icons_job("capture"))
        self.icons_save_button.pack(side="left")
        ttk.Label(actions, text="自动命名 · 可随时重命名", foreground="#626a73").pack(side="left", padx=12)
        table_frame = ttk.Frame(plans)
        table_frame.pack(fill="both", expand=True, padx=10, pady=10)
        self.icons_tree = ttk.Treeview(table_frame, columns=("name", "count", "created"),
                                       show="headings", height=6, selectmode="browse")
        self.icons_tree.heading("name", text="方案名称")
        self.icons_tree.heading("count", text="图标数")
        self.icons_tree.heading("created", text="保存时间")
        self.icons_tree.column("name", width=245, minwidth=150, stretch=True)
        self.icons_tree.column("count", width=55, minwidth=50, stretch=False, anchor="center")
        self.icons_tree.column("created", width=158, minwidth=150, stretch=False)
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.icons_tree.yview)
        self.icons_tree.configure(yscrollcommand=scrollbar.set)
        self.icons_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.icons_tree.bind("<<TreeviewSelect>>", lambda _event: self._icons_controls())
        controls = ttk.Frame(plans)
        controls.pack(side="bottom", before=table_frame, fill="x", padx=10, pady=(0, 10))
        self.icons_apply_button = ttk.Button(controls, text="恢复所选方案",
                                             command=lambda: self._start_icons_job("apply"))
        self.icons_apply_button.pack(side="left")
        self.icons_rename_button = ttk.Button(controls, text="重命名", command=self._rename_icon_layout)
        self.icons_rename_button.pack(side="left", padx=8)
        self.icons_delete_button = ttk.Button(controls, text="删除所选方案", command=self._delete_icon_layout)
        self.icons_delete_button.pack(side="left")
        try:
            self.icons_store = desktop_icons.LayoutStore()
            self._reload_icon_layouts()
        except OSError as exc:
            self.icons_status.config(text=str(exc))
        def style_controls(parent):
            for child in parent.winfo_children():
                if isinstance(child, ttk.Button):
                    child.configure(style="Icons.TButton")
                elif isinstance(child, ttk.Label) and not child.cget("font"):
                    child.configure(style="Icons.TLabel")
                elif isinstance(child, ttk.LabelFrame):
                    child.configure(style="Icons.TLabelframe")
                elif isinstance(child, ttk.Treeview):
                    child.configure(style="Icons.Treeview")
                style_controls(child)
        style_controls(page)
        self._icons_controls()
        self.tabs.bind("<<NotebookTabChanged>>", self._refresh_icons_options, add="+")
        self.root.bind("<FocusIn>", self._icons_focus_in, add="+")

    def _icons_focus_in(self, event):
        if event.widget is self.root:
            self._refresh_icons_options()

    def _refresh_icons_options(self, _event=None):
        if not self.closing and self.tabs.select() == str(self.icons_page):
            self._start_icons_job("read_options")

    def _show_icons_menu(self, kind):
        if self.icons_busy or self.closing:
            return
        button, menu = ((self.icons_view_button, self.icons_view_menu) if kind == "size"
                        else (self.icons_sort_button, self.icons_sort_menu))
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def _show_icons_options(self, state):
        self.icons_auto_button.config(text="自动排列图标：" + ("开" if state["auto_arrange"] else "关"))

    def _show_visibility(self, state):
        if "arrows" in state:
            self.icons_arrow_button.config(text="快捷方式角标：" +
                ({True: "显示", False: "隐藏", None: "自定义"}[state["arrows"]]))
        if "extensions" in state:
            self.icons_extension_button.config(text="文件扩展名：" + ("显示" if state["extensions"] else "隐藏"))

    def _selected_icon_layout(self):
        selected = self.icons_tree.selection()
        if not self.icons_store or not selected:
            return None
        return next((item for item in self.icons_store.layouts if item["id"] == selected[0]), None)

    def _reload_icon_layouts(self, selected=None):
        if selected is None and self.icons_tree.selection():
            selected = self.icons_tree.selection()[0]
        for item in self.icons_tree.get_children():
            self.icons_tree.delete(item)
        for layout in self.icons_store.layouts:
            self.icons_tree.insert("", "end", iid=layout["id"],
                values=(layout["name"], len(layout["items"]), layout["created"]))
        if selected and self.icons_tree.exists(selected):
            self.icons_tree.selection_set(selected)
            self.icons_tree.see(selected)
        self._icons_controls()

    def _icons_controls(self):
        idle = not self.icons_busy and self.icons_store is not None
        for button in (self.icons_view_button, self.icons_sort_button, self.icons_auto_button,
                       self.icons_arrow_button, self.icons_extension_button):
            button.config(state="disabled" if self.icons_busy else "normal")
        self.icons_save_button.config(state="normal" if idle else "disabled")
        selected = idle and self._selected_icon_layout() is not None
        for button in (self.icons_apply_button, self.icons_rename_button, self.icons_delete_button):
            button.config(state="normal" if selected else "disabled")

    def _start_icons_job(self, action, value=None):
        if self.icons_busy or self.closing:
            return
        if action not in ("capture", "apply", "read_options", "size", "sort", "toggle_auto",
                          "toggle_arrows", "toggle_extensions"):
            return
        if action in ("capture", "apply") and not self.icons_store:
            return
        layout = self._selected_icon_layout() if action == "apply" else value
        if action == "apply" and layout is None:
            return
        self.icons_busy = True
        self._icons_controls()
        if action != "read_options":
            self.icons_status.config(text={"capture": "正在读取当前图标布局…",
                "apply": "正在恢复所选方案…", "size": "正在调整图标大小…",
                "sort": "正在排列桌面图标…", "toggle_auto": "正在切换自动排列…",
                "toggle_arrows": "正在切换快捷方式角标，请留意 Windows 管理员确认…",
                "toggle_extensions": "正在切换文件扩展名…"}[action])
        def work():
            try:
                if action == "capture":
                    result = desktop_icons.capture_layout()
                elif action == "apply":
                    result = desktop_icons.restore_layout(layout)
                elif action == "read_options":
                    result = desktop_icons.read_options()
                    result.update(shell_visibility.read_visibility())
                elif action == "toggle_arrows":
                    result = {"arrows": shell_visibility.toggle_arrows()}
                elif action == "toggle_extensions":
                    result = {"extensions": shell_visibility.toggle_extensions()}
                else:
                    result = desktop_icons.change_options(action, value)
                self.icons_events.put((action, layout, result, None))
            except Exception as exc:
                self.icons_events.put((action, layout, None, str(exc)))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll_icons)

    def _poll_icons(self):
        if self.closing:
            return
        try:
            action, layout, result, error = self.icons_events.get_nowait()
        except queue.Empty:
            if self.icons_busy:
                self.root.after(100, self._poll_icons)
            return
        self.icons_busy = False
        try:
            if error:
                raise OSError(error)
            if action in ("read_options", "size", "sort", "toggle_auto"):
                self._show_icons_options(result)
                self._show_visibility(result)
                if action == "size":
                    self.icons_status.config(text="已切换为" + {"large": "大图标", "medium": "中图标", "small": "小图标"}[layout] + "。")
                elif action == "sort":
                    self.icons_status.config(text={"name": "已按名称排序。", "type": "已按类型排序。",
                                                  "time": "已按修改时间从新到旧排序。"}[layout])
                elif action == "toggle_auto":
                    self.icons_status.config(text="已开启自动排列图标（由 Windows 执行）。" if result["auto_arrange"]
                                             else "已关闭自动排列图标，可手动调整位置。")
            elif action == "toggle_arrows":
                self._show_visibility(result)
                self.icons_status.config(text="快捷方式角标已设为" + ("显示" if result["arrows"] else "隐藏")
                    + "。若尚未刷新，重新登录 Windows 后生效。")
            elif action == "toggle_extensions":
                self._show_visibility(result)
                self.icons_status.config(text="文件扩展名已设为" + ("显示" if result["extensions"] else "隐藏") + "。")
            elif action == "capture":
                layout = self.icons_store.add(result)
                self._reload_icon_layouts(layout["id"])
                self.icons_status.config(text=f"已保存：{layout['name']}（{len(layout['items'])} 个图标）")
                self.log(f"已保存图标方案：{layout['name']}")
            elif result["paused"]:
                self.icons_status.config(text=f"无法恢复方案：{result['paused']}")
                messagebox.showwarning(APP_NAME, result["paused"])
            else:
                self.log(f"已恢复图标方案：{layout['name']}")
                self.icons_status.config(text=f"已恢复：{layout['name']}；"
                    f"本次恢复 {result['moved']} 项，跳过缺失图标 {result['missing']} 项。")
        except (OSError, ValueError) as exc:
            self.icons_status.config(text=f"图标操作未完成：{exc}")
            if action in ("read_options", "size", "sort", "toggle_auto"):
                self.icons_auto_button.config(text="自动排列图标：重试")
            if action != "read_options":
                messagebox.showerror(APP_NAME, str(exc))
        finally:
            self._icons_controls()

    def _rename_icon_layout(self):
        layout = self._selected_icon_layout()
        if self.icons_busy or layout is None:
            return
        name = simpledialog.askstring("重命名方案", "方案名称（最多 80 个字符）：",
                                      initialvalue=layout["name"], parent=self.root)
        if name is None:
            return
        try:
            self.icons_store.rename(layout["id"], name)
            self._reload_icon_layouts(layout["id"])
            self.icons_status.config(text=f"方案已重命名：{name.strip()}")
        except (OSError, ValueError) as exc:
            messagebox.showerror(APP_NAME, str(exc))

    def _delete_icon_layout(self):
        layout = self._selected_icon_layout()
        if self.icons_busy or layout is None:
            return
        if not messagebox.askyesno("删除方案", f"删除“{layout['name']}”？\n"
                                  "仅删除保存的布局，不删除任何桌面文件。", parent=self.root):
            return
        try:
            self.icons_store.delete(layout["id"])
            self._reload_icon_layouts()
            self.icons_status.config(text=f"已删除方案：{layout['name']}")
        except OSError as exc:
            messagebox.showerror(APP_NAME, str(exc))

    # ---------- 状态 ----------
    def _display_label(self, idx):
        """生成显示器在下拉菜单中的显示文本。"""
        d = self.displays[idx]
        mode = d["mode"]
        res = f"{mode[0]}×{mode[1]}" if mode else "未知分辨率"
        return f"{d['friendly']} ({res})"

    @staticmethod
    def _display_signature(displays):
        return tuple((d["device"], d["friendly"], d["mode"]) for d in displays)

    def _watch_display_state(self):
        if self.closing:
            return
        try:
            displays = enum_displays()
            if self._display_signature(displays) != self.display_signature:
                self._refresh(displays)
            self._refresh_theme()
        except OSError as exc:
            self.lbl_current.config(text=f"读取显示状态失败：{exc}")
        finally:
            if not self.closing:
                self.root.after(2000, self._watch_display_state)

    def _refresh(self, displays=None):
        self._refresh_theme()
        selected = (self.displays[self.current_idx]["device"]
                    if self.displays and self.current_idx < len(self.displays) else None)
        self.displays = enum_displays() if displays is None else displays
        self.display_signature = self._display_signature(self.displays)
        for child in self.monitor_btns_frame.winfo_children():
            child.destroy()
        self.monitor_buttons = {}
        if not self.displays:
            self.current_idx = 0
            self.lbl_current.config(text="未检测到显示器")
            self.lbl_monitor_detail.config(text="未检测到显示器")
            self.monitor_combo["values"] = []
            self.monitor_combo.set("")
            for button in self.preset_buttons.values():
                button.config(state="disabled")
            self.log("未检测到任何显示器")
            return
        self.current_idx = next((i for i, d in enumerate(self.displays)
                                 if d["device"] == selected), 0)
        for i, d in enumerate(self.displays):
            btn = ttk.Button(self.monitor_btns_frame, text=f"显示器 {i + 1}", width=12,
                             command=lambda i=i: self.select_display(i))
            btn.pack(side="left", padx=4, pady=2)
            self.monitor_buttons[i] = btn
        self.monitor_combo["values"] = [f"{i + 1}. {self._display_label(i)}"
                                        for i in range(len(self.displays))]
        self.monitor_combo.current(self.current_idx)
        self._update_monitor_state()
        self.log(f"已刷新：检测到 {len(self.displays)} 台显示器")

    def select_display(self, idx):
        """点击数字标识按钮选择显示器。"""
        self.current_idx = idx
        self.monitor_combo.current(idx)
        self._update_monitor_state()
        self.log(f"已选择显示器：{self._display_label(idx)}")

    def _on_combo_selected(self, _event):
        idx = self.monitor_combo.current()
        if idx < 0:
            return
        self.current_idx = idx
        self._update_monitor_state()
        self.log(f"已选择显示器：{self._display_label(idx)}")

    def _update_monitor_state(self):
        """刷新选中显示器的详情与预设按钮支持状态。"""
        for i, btn in self.monitor_buttons.items():
            btn.config(state="disabled" if i == self.current_idx else "normal")

        d = self.displays[self.current_idx]
        mode = d["mode"]
        if mode:
            w, h, hz, bpp = mode
            detail = (f"显示器 {self.current_idx + 1}：{d['friendly']}  |  "
                      f"设备: {d['device']}  |  当前 {w} × {h} @ {hz}Hz（{bpp} 位色）")
        else:
            detail = f"显示器 {self.current_idx + 1}：{d['friendly']}  |  设备: {d['device']}"
        self.lbl_current.config(text=detail)
        self.lbl_monitor_detail.config(text=detail)

        # 计算该显示器对预设的支持情况
        d["modes"] = enum_modes(d["device"])
        d["supported"] = {}
        for i, p in enumerate(PRESETS):
            m = find_best_mode(d["modes"], p["width"], p["height"], mode[2] if mode else 0)
            d["supported"][i] = m
            btn = self.preset_buttons[i]
            if m:
                hz_txt = f"  @{m[2]}Hz" if m[2] else ""
                btn.config(text=f"{p['name']}\n{p['width']} × {p['height']}{hz_txt}",
                           state="normal")
            else:
                btn.config(text=f"{p['name']}\n{p['width']} × {p['height']}（不支持）",
                           state="disabled")

    # ---------- 切换 ----------
    def switch_preset(self, idx):
        d = self.displays[self.current_idx]
        p = PRESETS[idx]
        mode = d["supported"].get(idx)
        if not mode:
            self.log(f"无法切换 {p['name']}：显示器 {self.current_idx + 1} 不支持 "
                     f"{p['width']}×{p['height']}")
            return
        label = f"{p['name']}（显示器 {self.current_idx + 1}）"
        self._do_switch(p["width"], p["height"], mode[2], label, d["device"])

    def _do_switch(self, width, height, freq, label, device=None):
        self.log(f"正在将显示器切换至 {width}×{height} @ {freq}Hz ...")

        def work():
            res = change_resolution(width, height, freq, device=device)
            self.root.after(0, lambda: self._on_switch_done(label, res))

        threading.Thread(target=work, daemon=True).start()

    def _on_switch_done(self, label, res):
        self.log(f"{label}: {disp_change_text(res)}")
        if res in (DISP_CHANGE_SUCCESSFUL, DISP_CHANGE_RESTART):
            self._refresh()
        else:
            messagebox.showwarning(APP_NAME, f"{label}：{disp_change_text(res)}")

    def _refresh_theme(self):
        try:
            system_light, apps_light = read_theme()
            name = lambda light: "浅色" if light else "深色"
            self.lbl_theme.config(text=f"当前：系统 {name(system_light)} / 应用 {name(apps_light)}")
        except OSError as exc:
            if self.lbl_theme.cget("text") != "当前颜色模式读取失败":
                self.log(f"读取颜色模式失败：{exc}")
            self.lbl_theme.config(text="当前颜色模式读取失败")

    def switch_theme(self, dark):
        if self.theme_busy:
            return
        self.theme_busy = True
        self.dark_button.config(state="disabled")
        self.light_button.config(state="disabled")
        self.log(f"正在切换至{'深色' if dark else '浅色'}模式…")

        def work():
            try:
                notified = set_theme(dark)
                self.theme_results.put((dark, notified, None))
            except Exception as exc:
                self.theme_results.put((dark, False, str(exc)))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll_theme_result)

    def _poll_theme_result(self):
        try:
            dark, notified, error = self.theme_results.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_theme_result)
            return
        self.theme_busy = False
        self.dark_button.config(state="normal")
        self.light_button.config(state="normal")
        self._refresh_theme()
        if error:
            self.log(f"颜色模式切换失败：{error}")
            messagebox.showerror(APP_NAME, f"颜色模式切换失败：{error}")
        else:
            self.log(f"已保存{'深色' if dark else '浅色'}模式。"
                     + ("部分应用需重新打开才会生效。" if notified else
                        "系统刷新通知未完成；尚未变化的应用请重新打开，必要时注销后登录。"))

    def choose_resolution(self, slot):
        if not self.displays:
            messagebox.showwarning(APP_NAME, "未检测到可用显示器")
            return
        device = self.displays[self.current_idx]["device"]
        current = get_current_mode(device)
        initial = self.custom_resolutions[slot] or (current[:2] if current else (1920, 1080))
        dialog = tk.Toplevel(self.root)
        dialog.title(f"自定义分辨率 {slot + 1}")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        ttk.Label(dialog, text="应用到当前选中的显示器；仅应用显示器支持的模式。").grid(
            row=0, column=0, columnspan=2, padx=16, pady=12)
        width = tk.StringVar(value=str(initial[0]))
        height = tk.StringVar(value=str(initial[1]))
        for row, (label, variable) in enumerate((("宽度（像素）", width), ("高度（像素）", height)), 1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, padx=16, pady=6)
            ttk.Entry(dialog, textvariable=variable, width=16).grid(row=row, column=1, padx=16, pady=6)

        def apply():
            try:
                w, h = int(width.get()), int(height.get())
                if w <= 0 or h <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror(APP_NAME, "宽度和高度必须为正整数。", parent=dialog)
                return
            now = get_current_mode(device)
            mode = find_best_mode(enum_modes(device), w, h, now[2] if now else 0)
            if mode is None:
                messagebox.showwarning(APP_NAME, "所选显示器不支持该分辨率，请输入其他值。", parent=dialog)
                return
            self.custom_resolutions[slot] = (w, h)
            self.custom_resolution_buttons[slot].configure(text=f"自定义 {slot + 1}：{w} × {h}…")
            dialog.destroy()
            self._do_switch(w, h, mode[2], f"自定义 {slot + 1}：{w}×{h}", device)
        ttk.Button(dialog, text="应用", command=apply).grid(row=3, column=0, padx=16, pady=14)
        ttk.Button(dialog, text="取消", command=dialog.destroy).grid(row=3, column=1, padx=16, pady=14)

    def choose_background(self, slot=0):
        value = user32.GetSysColor(5)
        initial = self.custom_colors[slot] or (value & 255, (value >> 8) & 255, (value >> 16) & 255)
        rgb, _ = colorchooser.askcolor(initial, parent=self.root,
                                      title=f"自定义颜色 {slot + 1} / 输入 RGB")
        if rgb is not None:
            rgb = tuple(int(v) for v in rgb)
            self.custom_colors[slot] = rgb
            foreground = "black" if sum(v*w for v,w in zip(rgb,(299,587,114))) >= 128000 else "white"
            self.custom_color_buttons[slot].configure(
                text=",".join(map(str, rgb)), bg="#%02x%02x%02x" % rgb, fg=foreground)
            self.apply_background(rgb)

    def apply_background(self, rgb):
        try:
            if len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb):
                raise ValueError("RGB 必须为三个 0–255 的整数")
            setter = user32.SetSysColors
            setter.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(wt.DWORD)]
            setter.restype = wt.BOOL
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Control Panel\Colors",
                                    0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                try:
                    old = winreg.QueryValueEx(key, "Window")
                except FileNotFoundError:
                    old = None
                winreg.SetValueEx(key, "Window", 0, winreg.REG_SZ, " ".join(map(str, rgb)))
                if not setter(1, (ctypes.c_int * 1)(5),
                              (wt.DWORD * 1)(rgb[0] | rgb[1] << 8 | rgb[2] << 16)):
                    if old is None:
                        winreg.DeleteValue(key, "Window")
                    else:
                        winreg.SetValueEx(key, "Window", 0, old[1], old[0])
                    raise OSError("Windows 未能应用窗口底色，已恢复保存值")
            self.log(f"已设置窗口底色 RGB {rgb}；部分软件不跟随，切换主题后可能需重新应用。")
        except (OSError, ValueError) as exc:
            messagebox.showerror(APP_NAME, str(exc))

    # ---------- 帮助与更新 ----------
    def _open_help_link(self, url):
        try:
            if not webbrowser.open_new_tab(url):
                raise OSError("未能打开默认浏览器")
        except Exception as exc:
            messagebox.showwarning(APP_NAME, f"打开链接失败：{exc}\n链接：{url}")

    def _build_help_ui(self):
        page = self.help_page
        ttk.Label(page, text="关于这个小工具", font=("Microsoft YaHei", 17, "bold")).pack(
            anchor="w", padx=20, pady=(20, 4))
        ttk.Label(page, text="使用教程、作者主页与版本记录").pack(anchor="w", padx=20, pady=(0, 16))
        author = ttk.LabelFrame(page, text="关于作者")
        author.pack(fill="x", padx=20, pady=6)
        try:
            with Image.open(ICON_PATH) as image:
                self.about_photo = ImageTk.PhotoImage(
                    image.resize((112, 112), Image.Resampling.LANCZOS))
            ttk.Label(author, image=self.about_photo).pack(side="left", padx=14, pady=12)
        except (OSError, tk.TclError):
            pass
        info = ttk.Frame(author)
        info.pack(side="left", fill="both", expand=True, padx=10, pady=16)
        ttk.Label(info, text="会做饭的设计", font=("Microsoft YaHei", 14, "bold")).pack(anchor="w")
        self.author_link = ttk.Button(info, text="B站 ID：12882636 · 访问主页",
                                      command=lambda: self._open_help_link(AUTHOR_URL))
        self.author_link.pack(anchor="w", pady=(12, 0))

        guide = ttk.LabelFrame(page, text="使用说明")
        guide.pack(fill="x", padx=20, pady=10)
        self.video_link = ttk.Button(guide, text="使用说明视频  ↗",
                                     command=lambda: self._open_help_link(HELP_VIDEO_URL))
        self.video_link.pack(anchor="w", padx=14, pady=(12, 8))
        ttk.Label(guide, text="界面设置：切换分辨率、深浅色模式与软件窗口底色。\n"
                  "桌面壁纸：选择显示器后拖入图片，主色或自定义色仅设置该屏留白。",
                  wraplength=510, justify="left").pack(anchor="w", padx=14, pady=(0, 12))

        updates = ttk.LabelFrame(page, text="版本与更新")
        updates.pack(fill="x", padx=20, pady=6)
        ttk.Label(updates, text=f"当前版本  v.{APP_VERSION}",
                  font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", padx=14, pady=(12, 8))
        ttk.Label(updates, text="2026.11.27\n"
                  "• 免费版：保留 1K / 4K，新增两个自定义分辨率入口。\n"
                  "• 显示器和主题状态自动刷新，移除顶部操作按钮。\n"
                  "• 壁纸主色扩展为八种，分为两排显示。\n"
                  "• 桌面图标新增角标、扩展名开关，优化显示与布局分区。\n\n"
                  "更新动态可通过上方 B 站主页了解。",
                  wraplength=510, justify="left").pack(anchor="w", padx=14, pady=(0, 14))

    # ---------- 日志 ----------
    def log(self, msg):
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"[{time_str()}] {msg}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")


def time_str():
    import datetime
    return datetime.datetime.now().strftime("%H:%M:%S")


def main():
    root = tk.Tk()
    ResSwitcherApp(root)
    root.mainloop()


if __name__ == "__main__":
    helper_result = shell_visibility.helper_main(sys.argv[1:])
    if helper_result is not None:
        sys.exit(helper_result)
    main()
