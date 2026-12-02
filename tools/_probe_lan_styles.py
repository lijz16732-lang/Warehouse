# -*- coding: utf-8 -*-
"""结构化验证：局域网页输入框全部为圆角 ttk 样式。"""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from tkinter import ttk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_lansty_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance("lan")
root.update_idletasks(); root.update()
panel = app.lan_dlg
fails = []

def check(name, cond):
    print("[PASS]" if cond else "[FAIL]", name)
    if not cond:
        fails.append(name)

# 全部输入框都是 ttk.Entry（圆角贴图来自 theme）
ents = []
def walk(w):
    if isinstance(w, ttk.Entry):
        ents.append(w)
    for c in w.winfo_children():
        walk(c)
walk(panel)
print("ttk.Entry 数量:", len(ents))
check("面板内无 tk.Entry（全部换成圆角 ttk.Entry）",
      not any(type(w) is tk.Entry for w in panel.winfo_children()))

def find_style(panel, style_name):
    found = []
    def walk(w):
        if isinstance(w, ttk.Entry) and str(w.cget("style")) == style_name:
            found.append(w)
        for c in w.winfo_children():
            walk(c)
    walk(panel)
    return found

addr = find_style(panel, "Addr.TEntry")
check("地址框用 Addr.TEntry 圆角灰底样式（2 个）", len(addr) == 2)
for e in addr:
    st = str(e.state())
    check("地址框 readonly 可选中复制", "readonly" in st)
# 布局真实存在性
lay = root.tk.eval("ttk::style layout Addr.TEntry")
check("Addr.TEntry 布局含 RndAddr.field", "RndAddr.field" in lay)
lay_e = root.tk.eval("ttk::style layout TEntry")
check("TEntry 布局含 RndEntry.field", "RndEntry.field" in lay_e)
# 普通输入框（端口/连接码/主机等）用默认 TEntry
plain = [w for w in ents if str(w.cget("style")) in ("", "TEntry", "Ph.TEntry")]
check("普通输入框走圆角 TEntry（>=5 个）", len(plain) >= 5)
check("无异常状态", not getattr(app, "_probe_err", False))
root.destroy()
sys.exit(1 if fails else 0)
