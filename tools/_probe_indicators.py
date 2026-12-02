# -*- coding: utf-8 -*-
"""验证自定义单选/复选/下拉箭头贴图渲染。"""
import ctypes, os, sys, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab
from wm import theme

root = tk.Tk(); root.geometry("420x200+100+80")
theme.apply_theme(root, 1.0)
f = tk.Frame(root, bg=theme.CLR_CARD); f.pack(fill="both", expand=True, padx=12, pady=12)
v1 = tk.StringVar(value="标准")
rb1 = ttk.Radiobutton(f, text="小", value="小", variable=v1, style="Card.TRadiobutton")
rb2 = ttk.Radiobutton(f, text="标准", value="标准", variable=v1, style="Card.TRadiobutton")
cb1 = ttk.Checkbutton(f, text="显示详情面板", style="Card.TCheckbutton")
cb2 = ttk.Checkbutton(f, text="斑马纹", style="Card.TCheckbutton")
cb2.state(["selected"])
cb1.pack(anchor="w", pady=3); cb2.pack(anchor="w", pady=3)
rb1.pack(anchor="w", pady=3); rb2.pack(anchor="w", pady=3)
cbx = ttk.Combobox(f, values=["保持录入顺序", "全部字段"], state="readonly", width=16)
cbx.set("保持录入顺序"); cbx.pack(anchor="w", pady=3)
ph = tk.StringVar(); pe = ttk.Entry(f, textvariable=ph, width=18, style="Ph.TEntry")
pe.pack(anchor="w", pady=3)
root.update_idletasks(); root.update(); time.sleep(0.3); root.update()
img = ImageGrab.grab()
img.save(os.path.join(ROOT, '.tmpdbg', 'indicators.png'))
for w, nm in ((cb2, 'check_on'), (rb2, 'radio_on'), (rb1, 'radio_off')):
    x, y = w.winfo_rootx(), w.winfo_rooty()
    print(nm, 'at', x, y, 'size', w.winfo_width(), w.winfo_height())
cb2x, cb2y = cb2.winfo_rootx(), cb2.winfo_rooty()
print('check中心(约指示器):', img.getpixel((cb2x+7, cb2y+8)))
root.destroy()
