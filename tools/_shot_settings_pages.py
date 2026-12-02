# -*- coding: utf-8 -*-
"""设置页多页渲染截图：置顶窗口 + 窗口矩形裁剪。"""
import ctypes, os, sys, tempfile, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
from PIL import ImageGrab
from wm import app as wapp
from wm.store import Store

OUT = os.path.join(ROOT, ".tmpdbg")
tmp = tempfile.mkdtemp(prefix="wm_pg_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
dlg.title("W M 页面探针 %d" % os.getpid())
dlg.attributes("-topmost", True)
dlg.lift(); dlg.focus_force()
show = dlg._show_page
for key in ("keys", "start", "code", "backup", "format", "system", "about"):
    show(key)
    root.update_idletasks(); root.update(); time.sleep(0.35); root.update()
    x, y, w, h = dlg.winfo_rootx(), dlg.winfo_rooty(), dlg.winfo_width(), dlg.winfo_height()
    ImageGrab.grab().crop((x, y, x + w, y + h)).save(
        os.path.join(OUT, "pg_%s.png" % key))
    print(key, "ok")
root.destroy()
