# -*- coding: utf-8 -*-
"""局域网页新版式探针：打开设置并切到 lan 页，收集异常。"""
import os, sys, tempfile, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_lan_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
errs = []
def report(e, v, tb):
    errs.append("".join(traceback.format_exception(e, v, tb)))
tk.Tk.report_callback_exception = report
try:
    app = wapp.App(root)
except Exception:
    traceback.print_exc(); sys.exit(1)
root.update()
app.open_appearance("lan")
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
fn = getattr(dlg, "_show_page", None)
if fn: fn("lan")
root.update_idletasks(); root.update()
panel = app.lan_dlg
print("panel:", type(panel).__name__)
print("widgets:", sorted(k for k in ("btn_host","tree","ptree","cb_hist","lbl_rotate","lbl_host_msg","lbl_phone_sessions") if hasattr(panel, k)))
panel.refresh()
root.update()
print("errors:", len(errs))
for e in errs: print(e)
root.destroy()
