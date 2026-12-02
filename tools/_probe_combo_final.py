# -*- coding: utf-8 -*-
"""最终验证：真实 theme 下拉框（圆角+框内箭头+readonly值+尺寸）。"""
import ctypes, os, sys, tempfile, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_cf_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
dlg.title("W M 下拉探针 %d" % os.getpid())
dlg.attributes("-topmost", True)
dlg.lift(); dlg.focus_force()
dlg._show_page("format")   # 格式页两个下拉在顶部
root.update_idletasks(); root.update(); time.sleep(0.35); root.update()
x, y, w, h = dlg.winfo_rootx(), dlg.winfo_rooty(), dlg.winfo_width(), dlg.winfo_height()
ImageGrab.grab().crop((x, y, x + w, y + h)).save(
    os.path.join(ROOT, '.tmpdbg', 'combo_final2.png'))
# 顺便量高度
cbs = []
def walk(w_):
    for ch in w_.winfo_children():
        if isinstance(ch, ttk.Combobox):
            cbs.append((ch.winfo_width(), ch.winfo_height()))
        walk(ch)
walk(dlg)
print('combobox 尺寸:', cbs[:6])
root.destroy()
