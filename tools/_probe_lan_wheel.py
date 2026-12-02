# -*- coding: utf-8 -*-
"""验证：指针在表格上滚轮能滚动整页；表格行数超可视高度时表格自己滚。"""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_wl_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance("lan")
root.update_idletasks(); root.update()
panel = app.lan_dlg
fails = []

def check(name, cond, info=""):
    print("[PASS]" if cond else "[FAIL]", name, info)
    if not cond:
        fails.append(name)

# 前置：页面内容必须比可视区高（小窗口才可滚），先把设置窗口压矮
top = panel.winfo_toplevel()
top.geometry("680x460+80+60")
root.update_idletasks(); root.update()
f, l = panel.canvas.yview()
check("前置：页面可滚动（内容高于可视区）", f <= 0.01 and l < 0.999,
      "yview=%.2f,%.2f" % (f, l))

def yview():
    return panel.canvas.yview()[0]

# 1) 指针在空表格上滚动 → 整页应向下滚
y0 = yview()
panel.tree.event_generate("<MouseWheel>", delta=-120)
root.update_idletasks(); root.update()
y1 = yview()
check("空表格上滚轮滚动整页", y1 > y0, "top %.3f -> %.3f" % (y0, y1))

# 2) 反方向滚回
panel.tree.event_generate("<MouseWheel>", delta=120)
root.update_idletasks(); root.update()
check("表格上反向滚轮回页面顶部", yview() < y1 or yview() <= 0.001,
      "top -> %.3f" % yview())

# 3) 行数超过可视高度（height=3）→ 表格自己滚，页面不动
for i in range(5):
    panel.tree.insert("", "end", iid="10.0.0.%d" % i,
                      values=("电脑%d" % i, "10.0.0.%d" % i, "刚刚", "只读", "不限"))
root.update_idletasks(); root.update()
y0 = yview()
panel.tree.event_generate("<MouseWheel>", delta=-120)
root.update_idletasks(); root.update()
tv = panel.tree.yview()
check("多行时表格内部自己滚（页面不动）",
      tv[1] > 0.01 and abs(yview() - y0) < 0.02,
      "tree yview=%.2f page %.3f->%.3f" % (tv[1], y0, yview()))

root.destroy()
sys.exit(1 if fails else 0)
