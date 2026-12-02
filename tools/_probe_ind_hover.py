# -*- coding: utf-8 -*-
"""验证指示器 hover 态：程序置 state，裁剪控件区域检查像素。"""
import ctypes, os, sys, time, tempfile
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_indh_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update()

dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
dlg.attributes("-topmost", True)
dlg.lift(); dlg.focus_force()

# 找到设置页里的单选/复选按钮
radios, checks = [], []

def walk(w):
    if isinstance(w, ttk.Radiobutton):
        radios.append(w)
    elif isinstance(w, ttk.Checkbutton):
        checks.append(w)
    for c in w.winfo_children():
        walk(c)

walk(dlg)
print("radios=%d checks=%d" % (len(radios), len(checks)))
assert radios and checks, "页面上找不到单选/复选控件"

ACCENT = (37, 99, 235)   # #2563EB
MUTED = (107, 122, 143)  # #6B7A8F

def shot_pixels(w):
    x, y = w.winfo_rootx(), w.winfo_rooty()
    ww, hh = w.winfo_width(), w.winfo_height()
    root.update_idletasks(); root.update(); time.sleep(0.15); root.update()
    im = ImageGrab.grab().crop((x, y, x + ww, y + hh))
    return im

def near(p, q, tol=28):
    return all(abs(a - b) <= tol for a, b in zip(p[:3], q))

def region_has(im, x0, x1, color):
    px = im.load()
    for xx in range(x0, min(x1, im.width)):
        for yy in range(im.height):
            if near(px[xx, yy], color):
                return True
    return False

def ind_zone(w):
    """指示器大致在控件最左侧 26px。"""
    return 0, min(26, w.winfo_width() // 2)

fails = []

# 1) 未选中 + hover：应出现明显描边（MUTED 灰），不应一片空白
r = radios[0]
r.state(["!selected", "hover"])
im = shot_pixels(r)
x0, x1 = ind_zone(r)
ok1 = region_has(im, x0, x1, MUTED)
print("radio hover-off 可见描边:", ok1)
if not ok1:
    fails.append("radio hover-off")
    im.save(os.path.join(ROOT, '.tmpdbg', 'ind_radio_hoveroff.png'))

# 2) 选中 + hover：指示器区应有 ACCENT 蓝色（不回归空心圈）
r2 = radios[0]
r2.state(["selected", "hover"])
im = shot_pixels(r2)
ok2 = region_has(im, x0, x1, ACCENT)
print("radio selected+hover 蓝点保留:", ok2)
if not ok2:
    fails.append("radio selected+hover")
    im.save(os.path.join(ROOT, '.tmpdbg', 'ind_radio_selhover.png'))

# 3) 复选框选中 + hover：同上
c = checks[0]
c.state(["selected", "hover"])
im = shot_pixels(c)
x0, x1 = ind_zone(c)
ok3 = region_has(im, x0, x1, ACCENT)
print("check selected+hover 蓝勾保留:", ok3)
if not ok3:
    fails.append("check selected+hover")
    im.save(os.path.join(ROOT, '.tmpdbg', 'ind_check_selhover.png'))

# 4) 复选框未选中 + hover：可见描边
c2 = checks[0]
c2.state(["!selected", "hover"])
im = shot_pixels(c2)
ok4 = region_has(im, x0, x1, MUTED)
print("check hover-off 可见描边:", ok4)
if not ok4:
    fails.append("check hover-off")
    im.save(os.path.join(ROOT, '.tmpdbg', 'ind_check_hoveroff.png'))

root.destroy()
if fails:
    print("FAIL:", ",".join(fails)); sys.exit(1)
print("ALL PASS")
