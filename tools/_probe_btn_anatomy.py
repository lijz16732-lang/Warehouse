# -*- coding: utf-8 -*-
"""分解按钮高度构成：贴图元素 vs 文本行高 vs padding。"""
import ctypes, os, sys, time, base64, io
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFont


def mk_img(sz, rad, fill, corner):
    ss = 4
    W = sz * ss
    im = Image.new("RGB", (W, W), corner)
    ImageDraw.Draw(im).rounded_rectangle([0, 0, W - 1, W - 1], radius=rad * ss,
                                         fill=fill)
    im = im.resize((sz, sz), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "PNG")
    return tk.PhotoImage(data=base64.b64encode(b.getvalue()).decode(),
                         master=root)


root = tk.Tk()
root.geometry("420x400+80+60")
root.configure(bg="#FFFFFF")
s = ttk.Style(root)
s.theme_use("clam")
IMGS = []
f = tk.Frame(root, bg="#FFFFFF")
f.pack(fill="both", expand=True, padx=12, pady=12)

fam = "Microsoft YaHei"
ft = tkfont = None
import tkinter.font as tkfont
real = tkfont.nametofont("TkDefaultFont")
real.configure(family=fam, size=9)
print("tk scaling:", root.tk.call("tk", "scaling"))
print("9pt linespace:", tkfont.Font(family=fam, size=9).metrics("linespace"))
print("10pt linespace:", tkfont.Font(family=fam, size=10).metrics("linespace"))

for tag, sz, rad, txt in [("r6s14", 14, 6, "保存规则"), ("r6s16", 16, 6, "保存规则"),
                          ("r5s12", 12, 5, "保存规则")]:
    im = mk_img(sz, rad, "#2563EB", "#FFFFFF")
    IMGS.append(im)
    ename = "E_%s" % tag
    s.element_create(ename, "image", im, border=rad, sticky="nsew")
    sname = "S_%s.TButton" % tag
    s.layout(sname, [(ename, {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [
            ("Button.label", {"sticky": "nsew"})]})]})])
    s.configure(sname, padding=(10, 3), font=(fam, 9))
    b = ttk.Button(f, text=txt, style=sname)
    b.pack(pady=4, anchor="w")
root.update_idletasks()
root.update()
for w in f.winfo_children():
    print(w.cget("style"), "->", w.winfo_width(), "x", w.winfo_height())
root.destroy()
