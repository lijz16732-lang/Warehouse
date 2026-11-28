# -*- coding: utf-8 -*-
"""诊断 Tk 顶层窗口的窗口类样式是否含 CS_HREDRAW/CS_VREDRAW。"""
import ctypes
import tkinter as tk

root = tk.Tk()
root.geometry("800x600+100+100")
root.update()
hwnd = int(root.frame(), 16)
u = ctypes.windll.user32

GetClassLongPtr = u.GetClassLongPtrW
GetClassLongPtr.argtypes = [ctypes.c_void_p, ctypes.c_int]
GetClassLongPtr.restype = ctypes.c_size_t

GCL_STYLE = -26
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
style = GetClassLongPtr(hwnd, GCL_STYLE)
print("Tk窗口类 style = %#x" % (style & 0xffffffff))
print("  CS_HREDRAW =", bool(style & CS_HREDRAW))
print("  CS_VREDRAW =", bool(style & CS_VREDRAW))
buf = ctypes.create_unicode_buffer(256)
u.GetClassNameW(hwnd, buf, 256)
print("  类名:", buf.value)
root.destroy()
