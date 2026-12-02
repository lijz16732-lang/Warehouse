# -*- coding: utf-8 -*-
"""探针：圆角 field 贴图下 readonly Combobox 值是否正常显示。"""
import ctypes, os, sys, base64, io, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageGrab
from wm import theme

root = tk.Tk(); root.geometry("420x220+100+80")
theme.apply_theme(root, 1.0)
s = ttk.Style(root)

# 手动造一个圆角 field 元素替换 Combobox.field
rad, ss = 7, 4
sz = rad * 2 + 6
W = sz * ss
def mk(outline):
    im = Image.new("RGB", (W, W), theme.CLR_CARD)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, W-1, W-1], radius=rad*ss, fill=theme.CLR_INPUT,
                        outline=outline, width=ss)
    im = im.resize((sz, sz), Image.LANCZOS)
    b = io.BytesIO(); im.save(b, "PNG")
    return tk.PhotoImage(data=base64.b64encode(b.getvalue()).decode(), master=root)
IMG = [mk(theme.CLR_BORDER)]
s.element_create("ZZ.field", "image", IMG[0], border=rad, sticky="nsew")
s.layout("ZZ.TCombobox", [
    ("ZZ.field", {"sticky": "nswe", "children": [
        ("Combobox.padding", {"sticky": "nswe", "children": [
            ("RndCombo.arrow", {"side": "right", "sticky": ""}),
            ("Combobox.textarea", {"sticky": "nswe"}),
        ]}),
    ]}),
])
f = tk.Frame(root, bg=theme.CLR_CARD); f.pack(fill="both", expand=True, padx=12, pady=12)
c1 = ttk.Combobox(f, values=["保持录入顺序", "全部字段"], state="readonly", width=16,
                  style="ZZ.TCombobox")
c1.set("保持录入顺序"); c1.pack(anchor="w", pady=4)
c2 = ttk.Combobox(f, values=["x"], state="readonly", width=16)
c2.set("全部字段"); c2.pack(anchor="w", pady=4)
c1.focus_set()
root.attributes("-topmost", True)
root.lift(); root.focus_force()
root.update_idletasks(); root.update(); time.sleep(0.35); root.update()
x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
ImageGrab.grab().crop((x, y, x+w, y+h)).save(os.path.join(ROOT, '.tmpdbg', 'combo_field.png'))
print('c1 value:', repr(c1.get()), 'height:', c1.winfo_height())
root.destroy()
