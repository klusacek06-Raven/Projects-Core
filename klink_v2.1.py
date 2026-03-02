# K-Link v2.1 - Phone Link Monitor & Auto-Reconnect
# pip install pystray pillow psutil pywin32

import tkinter as tk
import threading
import time
import datetime
import subprocess
import psutil
import pystray
from PIL import Image, ImageDraw
import winreg
import ctypes
import os
import re

PHONELINK_PROCESS    = "PhoneExperienceHost.exe"
PHONELINK_PATH       = os.path.expandvars(
    r"%LocalAppData%\Microsoft\WindowsApps\PhoneExperienceHost.exe")
FALLBACK_URI         = "ms-phone://"
CHECK_INTERVAL       = 60
RESTART_WAIT         = 8
POST_RESTART_PAUSE   = 10


# ── Theme helpers ─────────────────────────────────────────────────────────────
def get_windows_accent():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\DWM")
        accent, _ = winreg.QueryValueEx(key, "AccentColor")
        winreg.CloseKey(key)
        b = (accent >> 0)  & 0xFF
        g = (accent >> 8)  & 0xFF
        r = (accent >> 16) & 0xFF
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "#0078D4"

def is_dark_mode():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return val == 0
    except Exception:
        return True


# ── Tray icon image ───────────────────────────────────────────────────────────
def make_tray_image(color="#0078D4"):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([4, 4, 60, 60], fill=color)
    return img


# ── Phone Link helpers ────────────────────────────────────────────────────────
def is_phonelink_running():
    for p in psutil.process_iter(["name"]):
        try:
            if p.info["name"] and p.info["name"].lower() == PHONELINK_PROCESS.lower():
                return True
        except Exception:
            pass
    return False


def kill_phonelink():
    for p in psutil.process_iter(["name", "pid"]):
        try:
            if p.info["name"] and p.info["name"].lower() == PHONELINK_PROCESS.lower():
                p.kill()
        except Exception:
            pass


def launch_phonelink():
    if os.path.exists(PHONELINK_PATH):
        subprocess.Popen([PHONELINK_PATH], shell=False,
                         creationflags=subprocess.DETACHED_PROCESS)
    else:
        os.startfile(FALLBACK_URI)


# ── Multi-method status detection ────────────────────────────────────────────
def _check_via_powershell():
    """
    Ask PowerShell to dump all visible text from the Phone Link UWP window
    via UI Automation. Returns raw string or None on failure.
    """
    ps_script = r"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ProcessIdProperty,
    (Get-Process PhoneExperienceHost -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Id)
)
$window = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)
if ($window -eq $null) { Write-Output "NOWINDOW"; exit }
$walker = [System.Windows.Automation.TreeWalker]::ContentViewWalker
function Get-AllText($el) {
    $texts = @()
    try {
        $vp = $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        if ($vp) { $texts += $vp.Current.Value }
    } catch {}
    try { $texts += $el.Current.Name } catch {}
    $child = $walker.GetFirstChild($el)
    while ($child -ne $null) {
        $texts += Get-AllText($child)
        try { $child = $walker.GetNextSibling($child) } catch { break }
    }
    return $texts
}
Get-AllText $window | Where-Object { $_ -ne "" } | Out-String
"""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, timeout=15
        )
        return result.stdout.strip() if result.stdout else None
    except Exception:
        return None


def _check_via_tray_tooltip():
    """
    Scan system tray button tooltips for Phone Link status text.
    Uses win32gui to enumerate toolbar buttons in the tray area.
    """
    try:
        import win32gui
        import win32api
        import win32con
        import win32process
        import ctypes

        PROCESS_ALL_ACCESS = 0x1F0FFF
        tooltips = []

        def enum_windows_cb(hwnd, _):
            cls = win32gui.GetClassName(hwnd)
            if cls in ("Shell_TrayWnd", "NotifyIconOverflowWindow"):
                # Find toolbar children
                def find_toolbar(h, _2):
                    c = win32gui.GetClassName(h)
                    if c == "ToolbarWindow32":
                        _collect_toolbar(h)
                win32gui.EnumChildWindows(hwnd, find_toolbar, None)

        def _collect_toolbar(toolbar_hwnd):
            TB_BUTTONCOUNT = 0x0418
            TB_GETBUTTONINFOW = 0x043F
            TBIF_TEXT = 0x0002
            count = win32gui.SendMessage(toolbar_hwnd, TB_BUTTONCOUNT, 0, 0)
            _, pid = win32process.GetWindowThreadProcessId(toolbar_hwnd)
            hproc = ctypes.windll.kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
            if not hproc:
                return
            buf_size = 1024
            remote_buf = ctypes.windll.kernel32.VirtualAllocEx(
                hproc, 0, buf_size, 0x1000 | 0x2000, 0x04)
            if not remote_buf:
                ctypes.windll.kernel32.CloseHandle(hproc)
                return
            for i in range(count):
                # TBBUTTONINFOW structure
                class TBBUTTONINFOW(ctypes.Structure):
                    _fields_ = [
                        ("cbSize",   ctypes.c_uint),
                        ("dwMask",   ctypes.c_uint),
                        ("idCommand",ctypes.c_int),
                        ("iImage",   ctypes.c_int),
                        ("fsState",  ctypes.c_byte),
                        ("fsStyle",  ctypes.c_byte),
                        ("cx",       ctypes.c_ushort),
                        ("lParam",   ctypes.c_size_t),
                        ("pszText",  ctypes.c_size_t),
                        ("cchText",  ctypes.c_int),
                    ]
                info = TBBUTTONINFOW()
                info.cbSize  = ctypes.sizeof(TBBUTTONINFOW)
                info.dwMask  = TBIF_TEXT
                info.pszText = remote_buf + 512
                info.cchText = 255
                local_buf = ctypes.create_string_buffer(ctypes.sizeof(TBBUTTONINFOW))
                ctypes.memmove(local_buf, ctypes.addressof(info),
                               ctypes.sizeof(TBBUTTONINFOW))
                ctypes.windll.kernel32.WriteProcessMemory(
                    hproc, remote_buf, local_buf, ctypes.sizeof(TBBUTTONINFOW), None)
                win32api.SendMessage(toolbar_hwnd, TB_GETBUTTONINFOW, i, remote_buf)
                text_buf = ctypes.create_string_buffer(512)
                ctypes.windll.kernel32.ReadProcessMemory(
                    hproc, remote_buf + 512, text_buf, 512, None)
                try:
                    text = text_buf.raw.decode("utf-16-le").rstrip("\x00")
                    if text:
                        tooltips.append(text.lower())
                except Exception:
                    pass
            ctypes.windll.kernel32.VirtualFreeEx(hproc, remote_buf, 0, 0x8000)
            ctypes.windll.kernel32.CloseHandle(hproc)

        win32gui.EnumWindows(enum_windows_cb, None)
        combined = " ".join(tooltips)
        if "phone" in combined:
            if "disconnected" in combined or "not connected" in combined or "offline" in combined:
                return "Disconnected"
            if "connected" in combined:
                return "Connected"
        return None
    except Exception:
        return None


def _check_via_uia_direct():
    """
    Direct UIA via comtypes — walk the Phone Link window element tree.
    """
    try:
        import comtypes.client
        import comtypes.gen
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=comtypes.gen.UIAutomationClient.IUIAutomation)
        root = uia.GetRootElement()
        cond = uia.CreatePropertyCondition(30003, "PhoneExperienceHost.exe")
        # Find by name substring instead
        from comtypes.gen.UIAutomationClient import (
            IUIAutomationElement, TreeScope_Descendants)
        true_cond = uia.CreateTrueCondition()

        def walk_text(el, depth=0):
            if depth > 8:
                return []
            texts = []
            try:
                name = el.CurrentName
                if name:
                    texts.append(name.lower())
            except Exception:
                pass
            try:
                walker = uia.ControlViewWalker
                child = walker.GetFirstChildElement(el)
                while child:
                    texts.extend(walk_text(child, depth + 1))
                    child = walker.GetNextSiblingElement(child)
            except Exception:
                pass
            return texts

        # find PhoneExperienceHost window
        cond2 = uia.CreateTrueCondition()
        children = root.FindAll(1, cond2)  # TreeScope_Children = 1
        for i in range(children.Length):
            el = children.GetElement(i)
            try:
                pid_prop = el.GetCurrentPropertyValue(30006)  # ProcessId
                proc = psutil.Process(int(pid_prop))
                if proc.name().lower() == PHONELINK_PROCESS.lower():
                    texts = walk_text(el)
                    combined = " ".join(texts)
                    if "disconnected" in combined or "not connected" in combined:
                        return "Disconnected"
                    if "connected" in combined:
                        return "Connected"
            except Exception:
                continue
        return None
    except Exception:
        return None


def get_phonelink_status():
    """
    Multi-method detection with safe fallback chain:
    1. Process alive check
    2. Tray tooltip scan (win32)
    3. PowerShell UIA text dump
    4. Direct comtypes UIA walk
    5. Conservative fallback: if process alive but no 'connected' confirmed → Disconnected
    """
    if not is_phonelink_running():
        return "Disconnected"

    # Method 1: tray tooltip
    result = _check_via_tray_tooltip()
    if result:
        return result

    # Method 2: PowerShell UIA dump
    ps_text = _check_via_powershell()
    if ps_text and ps_text != "NOWINDOW":
        low = ps_text.lower()
        if "disconnected" in low or "not connected" in low or "offline" in low:
            return "Disconnected"
        if "connected" in low:
            return "Connected"

    # Method 3: direct UIA
    result = _check_via_uia_direct()
    if result:
        return result

    # Fallback: process is running but we cannot confirm 'connected'
    # → treat as Disconnected (conservative / safe for auto-restart)
    return "Disconnected"


# ════════════════════════════════════════════════════════════════════════════
class KLinkApp:
    def __init__(self):
        self.dark    = is_dark_mode()
        self.accent  = get_windows_accent()
        self.resets  = 0
        self.status  = "Checking…"
        self.running = True
        self.paused  = False
        self.tray_icon   = None

        self.BG   = "#1C1C1C" if self.dark else "#F3F3F3"
        self.FG   = "#FFFFFF"  if self.dark else "#1A1A1A"
        self.CARD = "#2D2D2D" if self.dark else "#FFFFFF"
        self.SEP  = "#3A3A3A" if self.dark else "#DDDDDD"
        self.BTN  = self.accent
        self.BTN_FG = "#FFFFFF"

        self._build_gui()
        self._start_monitor()

    def _build_gui(self):
        self.root = tk.Tk()
        self.root.title("K-Link v2.1")
        self.root.resizable(False, False)
        self.root.configure(bg=self.BG)
        self.root.geometry("340x330")
        self.root.protocol("WM_DELETE_WINDOW", self._close_to_tray)

        # Title bar
        title_bar = tk.Frame(self.root, bg=self.accent, height=36)
        title_bar.pack(fill="x")
        tk.Label(title_bar, text="  K-Link v2.1", bg=self.accent,
                 fg="#FFFFFF", font=("Segoe UI", 11, "bold"),
                 anchor="w").pack(side="left", padx=8, pady=6)

        body = tk.Frame(self.root, bg=self.BG, padx=20, pady=16)
        body.pack(fill="both", expand=True)

        # Status row
        sr = tk.Frame(body, bg=self.BG)
        sr.pack(fill="x", pady=(0, 10))
        tk.Label(sr, text="Status", bg=self.BG, fg=self.FG,
                 font=("Segoe UI", 10)).pack(side="left")
        self.led = tk.Canvas(sr, width=16, height=16,
                             bg=self.BG, highlightthickness=0)
        self.led.pack(side="left", padx=(10, 6))
        self._led_oval = self.led.create_oval(2, 2, 14, 14,
                                              fill="#888888", outline="")
        self.status_lbl = tk.Label(sr, text="Checking…",
                                   bg=self.BG, fg=self.FG,
                                   font=("Segoe UI", 10, "bold"))
        self.status_lbl.pack(side="left")

        tk.Frame(body, bg=self.SEP, height=1).pack(fill="x", pady=6)

        def info_row(parent, label):
            row = tk.Frame(parent, bg=self.BG)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, bg=self.BG, fg=self.FG,
                     font=("Segoe UI", 10)).pack(side="left")
            val = tk.Label(row, text="—", bg=self.BG, fg=self.FG,
                           font=("Segoe UI", 10, "bold"))
            val.pack(side="right")
            return val

        self.clock_lbl  = info_row(body, "Time")
        self.resets_lbl = info_row(body, "Resets")
        self.next_lbl   = info_row(body, "Next check")

        tk.Frame(body, bg=self.SEP, height=1).pack(fill="x", pady=8)

        btn_row = tk.Frame(body, bg=self.BG)
        btn_row.pack(fill="x")

        def _btn(parent, text, cmd):
            return tk.Button(parent, text=text, command=cmd,
                             bg=self.BTN, fg=self.BTN_FG,
                             font=("Segoe UI", 9, "bold"),
                             relief="flat", cursor="hand2",
                             padx=12, pady=6, bd=0,
                             activebackground=self.accent,
                             activeforeground="#FFFFFF")

        _btn(btn_row, "⟳  Manual Reset",
             self._manual_reset).pack(side="left", expand=True,
                                      fill="x", padx=(0, 6))
        _btn(btn_row, "⊟  Tray",
             self._close_to_tray).pack(side="left", expand=True, fill="x")

        tk.Frame(body, bg=self.SEP, height=1).pack(fill="x", pady=(8, 4))
        _btn(body, "✕  Quit K-Link", self._quit).pack(fill="x")

        self._tick_clock()

    def _tick_clock(self):
        self.clock_lbl.config(
            text=datetime.datetime.now().strftime("%H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _set_status(self, status):
        self.status = status
        color = {"Connected":    "#22C55E",
                 "Disconnected": "#EF4444",
                 "Restarting…":  "#F59E0B",
                 "Checking…":    "#888888"}.get(status, "#888888")
        self.led.itemconfig(self._led_oval, fill=color)
        self.status_lbl.config(text=status)
        if self.tray_icon:
            self.tray_icon.icon  = make_tray_image(color)
            self.tray_icon.title = f"K-Link v2.1 — {status}"

    def _update_resets(self):
        self.resets_lbl.config(text=str(self.resets))

    def _update_next(self, secs):
        self.next_lbl.config(text=f"{secs}s" if secs >= 0 else "Paused")

    def _start_monitor(self):
        threading.Thread(target=self._monitor_loop, daemon=True).start()

    def _monitor_loop(self):
        countdown = CHECK_INTERVAL
        while self.running:
            if not self.paused:
                self.root.after(0, self._update_next, countdown)
                time.sleep(1)
                countdown -= 1
                if countdown <= 0:
                    countdown = CHECK_INTERVAL
                    self._check_and_restart()
            else:
                self.root.after(0, self._update_next, -1)
                time.sleep(1)

    def _check_and_restart(self):
        self.root.after(0, self._set_status, "Checking…")
        status = get_phonelink_status()
        if status == "Connected":
            self.root.after(0, self._set_status, "Connected")
        else:
            threading.Thread(target=self._do_restart, daemon=True).start()

    def _do_restart(self):
        self.paused = True
        self.root.after(0, self._set_status, "Restarting…")
        kill_phonelink()
        time.sleep(RESTART_WAIT)
        launch_phonelink()
        self.resets += 1
        self.root.after(0, self._update_resets)
        time.sleep(POST_RESTART_PAUSE)
        new_status = get_phonelink_status()
        self.root.after(0, self._set_status,
                        "Connected" if new_status == "Connected" else "Disconnected")
        self.paused = False

    def _manual_reset(self):
        threading.Thread(target=self._do_restart, daemon=True).start()

    def _close_to_tray(self):
        self.root.withdraw()
        if self.tray_icon is None:
            self._create_tray_icon()

    def _create_tray_icon(self):
        color = {"Connected": "#22C55E",
                 "Disconnected": "#EF4444"}.get(self.status, "#0078D4")
        menu = pystray.Menu(
            pystray.MenuItem("Show K-Link", self._show_window, default=True),
            pystray.MenuItem("Manual Reset",
                lambda i, i2: threading.Thread(
                    target=self._do_restart, daemon=True).start()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda i, i2: self._quit()),
        )
        self.tray_icon = pystray.Icon(
            "klink", make_tray_image(color),
            f"K-Link v2.1 — {self.status}", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _show_window(self, icon=None, item=None):
        self.root.after(0, self.root.deiconify)
        self.root.after(0, self.root.lift)

    def _quit(self):
        self.running = False
        if self.tray_icon:
            self.tray_icon.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = KLinkApp()
    app.run()
