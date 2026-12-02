# -*- coding: utf-8 -*-
import ctypes, os, sys, tempfile
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import tkinter as tk
import screenshot
from wm import app as wapp
from wm.store import Store
tmp = tempfile.mkdtemp(prefix="wm_shot_main_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
ctypes.windll.user32.SetCursorPos(2, 2)
root = tk.Tk()
app = wapp.App(root)
root.update_idletasks(); root.update(); root.update()
screenshot.capture_window("仓管家", os.path.join(ROOT, ".tmpdbg", "main_new.png"))
root.destroy()
print("saved main")
