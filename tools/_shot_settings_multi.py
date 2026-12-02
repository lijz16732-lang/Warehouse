# -*- coding: utf-8 -*-
"""多页截图：设置页各卡片/按钮/输入框圆角抽查。"""
import ctypes, os, sys, tempfile, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
import screenshot
from wm import app as wapp
from wm.store import Store

OUT = os.path.join(ROOT, ".shots_round")
os.makedirs(OUT, exist_ok=True)
tmp = tempfile.mkdtemp(prefix="wm_shot_multi_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
ctypes.windll.user32.SetCursorPos(2, 2)

root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()
dlg = None
for w in root.winfo_children():
    if isinstance(w, tk.Toplevel) and str(w.title()) == "设置":
        dlg = w
assert dlg is not None
dlg.title("W M 多页探针 %d" % os.getpid())
dlg.attributes("-topmost", True)
root.update()

navs = []
def walk(w):
    for ch in w.winfo_children():
        if isinstance(ch, tk.Canvas) and 140 <= ch.winfo_width() <= 200 \
                and 24 <= ch.winfo_height() <= 44:
            navs.append(ch)
        walk(ch)
walk(dlg)
print("导航项:", len(navs))
for i, cv in enumerate(navs):
    cv.event_generate("<Button-1>", x=int(cv.winfo_width()/2), y=int(cv.winfo_height()/2))
    root.update_idletasks(); root.update(); root.update()
    time.sleep(0.15); root.update()
    try:
        screenshot.capture_window("W M 多页探针", os.path.join(OUT, "page_%02d.png" % i))
        print(i, "saved")
    except Exception as e:
        print(i, "FAIL", e)
root.destroy()
