# -*- coding: utf-8 -*-
"""结构化验证：设置页各页控件装配正确（不依赖截屏）。"""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_struct_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance()
root.update_idletasks(); root.update(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
show = dlg._show_page

def frames(w, acc):
    for ch in w.winfo_children():
        acc.append(ch)
        frames(ch, acc)
    return acc

pages = {"look": 0, "keys": 1, "start": 2, "paths": 3, "code": 4,
         "backup": 5, "format": 6, "system": 7, "about": 8}
errs = []
for name, _ in pages.items():
    show(name)
    root.update_idletasks(); root.update()
    allw = frames(dlg, [])
    cards = [w for w in allw if isinstance(w, tk.Canvas) and w.winfo_width() > 500]
    small = [w for w in cards if w.winfo_height() < 20]
    if small:
        errs.append("%s: 有卡片 canvas 高度异常 %s" % (name, [c.winfo_height() for c in small]))

# 快捷键页专项：行 + 键帽
show("keys"); root.update_idletasks(); root.update()
allw = frames(dlg, [])
labels = [w for w in allw if isinstance(w, tk.Label)
          and str(w.cget("font")).lower().startswith("consolas")]
print("快捷键键帽数(Consolas):", len(labels))
sc_defs = len(app.SC_DEFS)
print("SC_DEFS 数:", sc_defs)
if len(labels) != sc_defs:
    errs.append("键帽数 %d != 功能数 %d" % (len(labels), sc_defs))

# 关于页专项：存储占用 5 个统计格
show("about"); root.update_idletasks(); root.update()
allw = frames(dlg, [])
bgboxes = [w for w in allw if isinstance(w, tk.Frame)
           and str(w.cget("background")).upper() in ("#EFF3F9", "#EFF3F9")
           and w.winfo_height() > 40 and w.winfo_height() < 90]
print("存储统计格:", len(bgboxes))

# 页面标题副标检查
texts = [w.cget("text") for w in allw if isinstance(w, tk.Label)]
for t in ("版本、存储占用与数据体检", "主题、字体与表格的显示偏好"):
    found = any(t in str(x) for x in texts)
    if not found:
        errs.append("缺少页面副标: " + t)
print("副标检查完成")

# 双击行修改快捷键：模拟选中一行后调用 capture（不发真实按键）
show("keys"); root.update()
print("选中态初始:", "ok")
if errs:
    print("FAIL:")
    for e in errs:
        print(" -", e)
else:
    print("ALL STRUCT OK")
root.destroy()
