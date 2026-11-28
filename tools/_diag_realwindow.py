# -*- coding: utf-8 -*-
"""决定性诊断：在真实 App 窗口上验证 DWM 动画禁用是否生效。

之前探针用的是空测试窗口，真实 App 窗口（含 topmost/withdraw/deiconify
/zoomed 等）句柄链可能不同。若 disable_window_animation 在真实窗口返回
False，即为根因。
"""
import ctypes
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tkinter as tk
import wm.app as wapp
from wm.screen import disable_window_animation, disable_window_animations

TMP = tempfile.mkdtemp(prefix="wm_diag_")
wapp.app_dir = lambda: TMP
wapp.resolve_data_dir = lambda: TMP

root = tk.Tk()
root.geometry("1180x740+90+70")
app = wapp.App(root)
app.nb.select(app.tab_inv)
app.load_data()
root.update()

hwnd = int(root.frame(), 16)
u = ctypes.windll.user32
GA_ROOT = 2
top = u.GetAncestor(hwnd, GA_ROOT)

print("root.winfo_id()  =", root.winfo_id())
print("root.frame()     =", root.frame(), "-> int", hwnd)
print("GetAncestor(GA_ROOT) =", top)
print("frame==top ?", hwnd == top)

# 直接 DwmSet 在真实顶层窗口上看 hr
val = ctypes.c_int(1)
hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
    top, 3, ctypes.byref(val), ctypes.sizeof(val))
print("DwmSetWindowAttribute(top) hr = %#x" % (hr & 0xffffffff))

# 测试函数返回值
print("disable_window_animation(root) =", disable_window_animation(root))

# 窗口类名 / style
GetClassLongPtr = u.GetClassLongPtrW
GetClassLongPtr.argtypes = [ctypes.c_void_p, ctypes.c_int]
GetClassLongPtr.restype = ctypes.c_size_t
buf = ctypes.create_unicode_buffer(256)
u.GetClassNameW(top, buf, 256)
print("窗口类:", buf.value, " style=%#x" % (GetClassLongPtr(top, -26) & 0xffffffff))

# iMinAnimate
class A(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("iMinAnimate", ctypes.c_int)]
ai = A(); ai.cbSize = ctypes.sizeof(ai)
u.SystemParametersInfoW(0x0048, ai.cbSize, ctypes.byref(ai), 0)
print("当前 iMinAnimate =", ai.iMinAnimate)

root.destroy()
