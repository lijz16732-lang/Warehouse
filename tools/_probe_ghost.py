# -*- coding: utf-8 -*-
"""v1.47.5 resize 残影根治探针：WM_NCCALCSIZE 子类化。

验证：
1. disable_resize_ghosting 在真窗口返回 True；
2. 子类化后 WndProc 确实换成了我们回调（GetWindowLongPtr 变化）；
3. 最大化/还原/尺寸变化不崩、窗口仍响应（能 update、能取尺寸）；
4. 回调强引用挂在 root 上（防 GC）；
5. main 路径接入；
6. 非 Windows/异常静默降级。
"""
import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tkinter as tk
import wm.screen as S

ok = [0, 0]


def check(label, cond):
    ok[0] += 1
    ok[1] += bool(cond)
    print("  %-50s %s" % (label, "OK" if cond else "FAIL"))


root = tk.Tk()
root.geometry("900x600+100+100")
root.update()
hwnd = int(root.frame(), 16)
u = ctypes.windll.user32
g_get = u.GetWindowLongPtrW
g_get.argtypes = [ctypes.c_void_p, ctypes.c_int]
g_get.restype = ctypes.c_ssize_t
before = g_get(hwnd, -4)

check("disable_resize_ghosting 返回 True", S.disable_resize_ghosting(root) is True)
after = g_get(hwnd, -4)
check("WndProc 已换成我们的回调", before != after)
check("回调强引用挂在 root 上", hasattr(root, "_wm_resize_ghost_cb"))

# 尺寸变化 + 最大化/还原：不崩、仍响应
try:
    root.state("zoomed")
    root.update()
    zw = root.winfo_width()
    root.state("normal")
    root.update()
    root.geometry("1000x650+120+90")
    root.update()
    nw = root.winfo_width()
    check("缩放/最大化/还原后窗口仍响应", zw > 0 and nw > 0)
except Exception as e:
    check("缩放/最大化/还原后窗口仍响应", False)
    print("   异常:", e)

root.destroy()
check("窗口销毁不崩溃", True)

# main 路径接入
m = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
check("main.py 调 disable_resize_ghosting", "disable_resize_ghosting" in m)

# 非 Windows 降级
plat = sys.platform
try:
    sys.platform = "linux"
    check("非 Windows 返回 False", S.disable_resize_ghosting(tk.Tk()) is False)
finally:
    sys.platform = plat

print("PROBE GHOST: %d/%d" % (ok[1], ok[0]))
sys.exit(0 if ok[1] == ok[0] else 1)
