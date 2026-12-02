# -*- coding: utf-8 -*-
"""局域网页截图：嵌入设置页形态 + 独立窗口形态。"""
import ctypes, os, sys, tempfile, time
ctypes.windll.user32.SetProcessDPIAware()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tkinter as tk
from PIL import ImageGrab
from wm import app as wapp
from wm.store import Store

tmp = tempfile.mkdtemp(prefix="wm_lanshot_")
wapp.resolve_data_dir = lambda: tmp
Store(os.path.join(tmp, "data", "warehouse.db")).close()
root = tk.Tk()
app = wapp.App(root)
root.update()
app.open_appearance("lan")
root.update_idletasks(); root.update()
dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)
       and str(w.title()) == "设置"][0]
dlg.attributes("-topmost", True)
dlg.lift(); dlg.focus_force()
root.update_idletasks(); root.update(); time.sleep(0.4); root.update()
x, y, w, h = dlg.winfo_rootx(), dlg.winfo_rooty(), dlg.winfo_width(), dlg.winfo_height()
ImageGrab.grab().crop((x, y, x + w, y + h)).save(
    os.path.join(ROOT, '.tmpdbg', 'lan_embedded.png'))
print("embedded saved", w, h)

# 独立窗口形态（先收起设置窗口，避免置顶窗口互相遮挡）
dlg.withdraw()
from wm.lanui import LanDialog
ld = LanDialog(root, app)
ld.attributes("-topmost", True)
ld.lift(); ld.focus_force()
root.update_idletasks(); root.update(); time.sleep(0.4); root.update()
x, y, w, h = ld.winfo_rootx(), ld.winfo_rooty(), ld.winfo_width(), ld.winfo_height()
ImageGrab.grab().crop((x, y, x + w, y + h)).save(
    os.path.join(ROOT, '.tmpdbg', 'lan_standalone.png'))
print("standalone saved", w, h)
ld.destroy()
root.destroy()
