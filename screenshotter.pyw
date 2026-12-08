import ctypes
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import messagebox
from PIL import Image
import win32con
import win32gui
import win32ui

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

def get_visible_windows():
    windows = []
    dwmapi = ctypes.windll.dwmapi

    def enum_callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return True
        cloaked = wintypes.DWORD(0)
        res = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), wintypes.DWORD(14), ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        if res == 0 and cloaked.value != 0:
            return True
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if right - left > 0 and bottom - top > 0:
            windows.append((hwnd, title))
        return True

    win32gui.EnumWindows(enum_callback, 0)
    return windows

def get_extended_bounds(hwnd):
    rect = wintypes.RECT()
    res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), wintypes.DWORD(9), ctypes.byref(rect), ctypes.sizeof(rect)
    )
    if res == 0 and rect.right > rect.left and rect.bottom > rect.top:
        return rect.left, rect.top, rect.right, rect.bottom
    return win32gui.GetWindowRect(hwnd)

def trim_edge_black_bars(img):
    bbox = img.getbbox()
    if not bbox:
        return img
    return img.crop((bbox[0], 0, bbox[2], img.height))

def capture_window(hwnd, output_path):
    win_left, win_top, win_right, win_bottom = win32gui.GetWindowRect(hwnd)
    width = win_right - win_left
    height = win_bottom - win_top
    if width <= 0 or height <= 0:
        raise ValueError("Window has invalid dimensions (it may be minimized).")

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(bitmap)

    if ctypes.windll.user32.PrintWindow(wintypes.HWND(hwnd), save_dc.GetSafeHdc(), wintypes.UINT(2)) == 0:
        save_dc.BitBlt((0, 0), (width, height), mfc_dc, (0, 0), win32con.SRCCOPY)

    info = bitmap.GetInfo()
    img = Image.frombuffer(
        "RGB", (info["bmWidth"], info["bmHeight"]), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1
    )

    vis_left, vis_top, vis_right, vis_bottom = get_extended_bounds(hwnd)
    crop_l = max(0, vis_left - win_left)
    crop_t = max(0, vis_top - win_top)
    crop_r = min(img.width, vis_right - win_left)
    crop_b = min(img.height, vis_bottom - win_top)
    if crop_r > crop_l and crop_b > crop_t:
        img = img.crop((crop_l, crop_t, crop_r, crop_b))

    img = trim_edge_black_bars(img)

    if img.width > 2 and img.height > 2:
        img = img.crop((1, 1, img.width - 1, img.height - 1))

    img.save(output_path, format="PNG")

    win32gui.DeleteObject(bitmap.GetHandle())
    save_dc.DeleteDC()
    mfc_dc.DeleteDC()
    win32gui.ReleaseDC(hwnd, hwnd_dc)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Window Screenshotter")
        self.geometry("620x380")
        self.windows = []

        top_bar = tk.Frame(self)
        top_bar.pack(fill="x", padx=8, pady=8)
        tk.Button(top_bar, text="Refresh Windows", command=self.refresh_list).pack(side="left")

        self.delay_var = tk.StringVar(value="0")
        tk.Label(top_bar, text="Delay (s):").pack(side="left", padx=(12, 0))
        tk.Spinbox(top_bar, from_=0, to=10, width=4, textvariable=self.delay_var).pack(side="left", padx=(4, 0))

        self.listbox = tk.Listbox(self, selectmode="browse", font=("Segoe UI", 10))
        self.listbox.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.listbox.bind("<Double-Button-1>", lambda _e: self.on_capture())

        bottom_bar = tk.Frame(self)
        bottom_bar.pack(fill="x", padx=8, pady=(0, 8))
        self.status_var = tk.StringVar(value="Select a window and click Capture.")
        tk.Label(bottom_bar, textvariable=self.status_var).pack(side="left")
        tk.Button(bottom_bar, text="Capture Window", command=self.on_capture).pack(side="right")

        self.refresh_list()

    def refresh_list(self):
        self.listbox.delete(0, tk.END)
        self.windows = [(h, t) for h, t in get_visible_windows() if h != self.winfo_id()]
        for hwnd, title in self.windows:
            l, t, r, b = get_extended_bounds(hwnd)
            self.listbox.insert(tk.END, f"{title}   ({r - l}x{b - t})")
        if self.windows:
            self.listbox.selection_set(0)

    def on_capture(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showwarning("No Selection", "Pick a window from the list first.")
            return
        hwnd, title = self.windows[sel[0]]
        try:
            delay = max(0, int(self.delay_var.get()))
        except ValueError:
            delay = 0
        if delay > 0:
            self.status_var.set(f"Capturing in {delay}s...")
            self.update()
            self.after(delay * 1000, lambda: self._do_capture(hwnd, title))
        else:
            self._do_capture(hwnd, title)

    def _do_capture(self, hwnd, title):
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_name = "".join(c if c.isalnum() or c in (" ", "-", "_") else "_" for c in title)[:40].strip()
            out_file = Path(f"{safe_name or 'window'}_{timestamp}.png")
            capture_window(hwnd, out_file)
            self.status_var.set(f"Saved: {out_file.name}")
            messagebox.showinfo("Saved", f"Saved screenshot to:\n{out_file.resolve()}")
        except Exception as exc:
            self.status_var.set("Capture failed.")
            messagebox.showerror("Error", str(exc))

if __name__ == "__main__":
    App().mainloop()