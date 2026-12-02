# -*- coding: utf-8 -*-
"""验证：焦点虚线框已去除、下拉箭头在框内且 readonly 值正常显示。"""
import ctypes, os, sys, tempfile, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab
from wm import theme

root = tk.Tk(); root.geometry("420x260+100+80")
theme.apply_theme(root, 1.0)
f = tk.Frame(root, bg=theme.CLR_CARD); f.pack(fill="both", expand=True, padx=12, pady=12)
v1 = tk.StringVar(value="标准")
rb1 = ttk.Radiobutton(f, text="小", value="小", variable=v1, style="Card.TRadiobutton")
rb2 = ttk.Radiobutton(f, text="标准", value="标准", variable=v1, style="Card.TRadiobutton")
cb1 = ttk.Checkbutton(f, text="斑马纹", style="Card.TCheckbutton")
cb1.state(["selected"])
cbx = ttk.Combobox(f, values=["保持录入顺序", "全部字段"], state="readonly", width=16)
cbx.set("保持录入顺序")
for w in (rb1, rb2, cb1, cbx):
    w.pack(anchor="w", pady=4)
rb2.focus_set()          # 模拟点选后留在单选上的键盘焦点（旧版会画虚线）
cb1.focus_set()
cbx.focus_set()
root.update_idletasks(); root.update(); time.sleep(0.4); root.update()
x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
ImageGrab.grab().crop((x, y, x + w, y + h)).save(
    os.path.join(ROOT, '.tmpdbg', 'focus_check.png'))
print('cbx value:', cbx.get())
root.destroy()
