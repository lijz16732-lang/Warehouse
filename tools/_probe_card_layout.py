# -*- coding: utf-8 -*-
import ctypes, os, sys, tempfile
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_probe_card_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
try:
    app.open_appearance()
    root.update_idletasks(); root.update(); root.update()
    dlg = None
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel) and str(w.title()) == "设置":
            dlg = w
    print("dlg:", dlg)
    # 找外观页面里的卡片 canvas
    canvases = []
    frames = []
    def walk(w, depth=0):
        for ch in w.winfo_children():
            if isinstance(ch, tk.Canvas) and ch.winfo_width() > 300:
                canvases.append((ch.winfo_width(), ch.winfo_height(), ch.winfo_ismapped(), ch.winfo_vieweity() if hasattr(ch,'winfo_vieweity') else ''))
            if isinstance(ch, tk.Frame) and ch.winfo_width() > 300:
                frames.append((ch.winfo_width(), ch.winfo_height(), ch.winfo_ismapped()))
            walk(ch, depth+1)
    walk(dlg)
    print("大 canvas:", len(canvases))
    for c in canvases[:8]:
        print("  cv", c)
    print("大 frame:", len(frames))
    for f in frames[:12]:
        print("  fr", f)
except Exception as e:
    import traceback; traceback.print_exc()
root.destroy()
