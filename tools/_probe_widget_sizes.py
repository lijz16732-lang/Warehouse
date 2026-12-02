# -*- coding: utf-8 -*-
"""实测设置页按钮/输入框渲染尺寸。"""
import ctypes, os, sys, tempfile
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_m_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children()
       if isinstance(w, tk.Toplevel) and str(w.title()) == "设置"][0]
btns = []


def walk(w):
    for ch in w.winfo_children():
        if isinstance(ch, ttk.Button):
            btns.append((str(ch.cget("text")), ch.winfo_width(),
                         ch.winfo_height()))
        walk(ch)


walk(dlg)
for t, w_, h_ in btns[:14]:
    print(repr(t), w_, "x", h_)
ents = []


def walk2(w):
    for ch in w.winfo_children():
        if isinstance(ch, tk.Entry):
            ents.append((ch.winfo_width(), ch.winfo_height()))
        walk2(ch)


walk2(dlg)
print("Entry:", ents[:8])
root.destroy()
