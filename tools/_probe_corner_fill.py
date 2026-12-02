# -*- coding: utf-8 -*-
"""验证：ttk image element 吞 alpha；四角填父容器色后按钮是否呈现圆角。"""
import ctypes, os, sys, time, tkinter as tk
ctypes.windll.user32.SetProcessDPIAware()
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk, ImageGrab
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from wm import theme

def corner_round_png(w, h, fill, rad, corner):
    SS = 4
    W, H = w*SS, h*SS
    im = Image.new("RGB", (W, H), corner)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0,0,W-1,H-1], radius=rad*SS, fill=fill)
    return im.resize((w,h), Image.LANCZOS)

root = tk.Tk(); root.geometry("400x220+120+120")
theme.apply_theme(root, 1.0)
style = ttk.Style(root)
CARD = "#FFFFFF"   # 父容器白色

def corner_img(fill):
    im = corner_round_png(33, 33, fill, 9, CARD)
    import io
    from wm import pillimg
    import base64, zlib, struct
    # 直接转 PhotoImage：用 PIL 存 PNG 再 base64
    buf = io.BytesIO(); im.save(buf, "PNG")
    return tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode(), master=root)

IMGS = []
def elem(name, fill):
    IMGS.append(corner_img(fill))
    style.element_create(name, "image", IMGS[-1], border=9, sticky="nsew")

def lay(sname, ename):
    style.layout(sname, [(ename, {"sticky":"nsew","children":[
        ("Button.padding", {"sticky":"nsew","children":[("Button.label",{"sticky":"nsew"})]})]})])

elem("CF_Accent.button", theme.CLR_ACCENT); lay("Accent.TButton","CF_Accent.button")
elem("CF_Default.button", CARD); lay("TButton","CF_Default.button")

f = tk.Frame(root, bg=CARD); f.pack(fill="both", expand=True, padx=14, pady=14)
b1 = ttk.Button(f, text="应用外观", style="Accent.TButton"); b1.pack(pady=8)
b2 = ttk.Button(f, text="普通按钮"); b2.pack(pady=8)
root.update_idletasks(); root.update(); time.sleep(0.25); root.update()
img = ImageGrab.grab()
img.save(os.path.join(ROOT,'.tmpdbg','corner_fill.png'))
for b,nm in [(b1,'accent'),(b2,'default')]:
    x,y,w,h = b.winfo_rootx(),b.winfo_rooty(),b.winfo_width(),b.winfo_height()
    print(nm,'pos',x,y,w,h)
    for dx,dy,lab in [(0,0,'左上角'),(2,2,'内2'),(5,5,'内5'),(w//2,0,'上中')]:
        print('  ',lab,img.getpixel((x+dx,y+dy)))
root.destroy()
