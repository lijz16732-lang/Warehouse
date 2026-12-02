# -*- coding: utf-8 -*-
"""真实渲染验证：置顶窗口 + 按窗口矩形裁剪。"""
import ctypes, os, sys, time, tempfile
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_ind_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
dlg.title("W M 指示器探针 %d" % os.getpid())
dlg.attributes("-topmost", True)
dlg.lift(); dlg.focus_force()
show = dlg._show_page
show("look")
root.update_idletasks(); root.update(); time.sleep(0.4); root.update()
x, y, w, h = dlg.winfo_rootx(), dlg.winfo_rooty(), dlg.winfo_width(), dlg.winfo_height()
img = ImageGrab.grab().crop((x, y, x + w, y + h))
img.save(os.path.join(ROOT, '.tmpdbg', 'look_render.png'))
show("paths")
root.update_idletasks(); root.update(); time.sleep(0.3); root.update()
img2 = ImageGrab.grab().crop((x, y, x + w, y + h))
img2.save(os.path.join(ROOT, '.tmpdbg', 'paths_render.png'))
print('saved', w, h)
root.destroy()
