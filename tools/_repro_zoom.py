# -*- coding: utf-8 -*-
"""实地复现最大化/还原残影：真实 App + 全屏 BitBlt 连续抓帧。

用 capture()（BitBlt 全屏）而非 PrintWindow——后者对 DWM 合成窗口会阻塞。
App 置 topmost 保证抓到的是它而不是前台浏览器。
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import tkinter as tk
import wm.app as wapp
from screenshot import capture

TMP = tempfile.mkdtemp(prefix="wm_repro_")
wapp.app_dir = lambda: TMP
wapp.resolve_data_dir = lambda: TMP

OUT = os.path.join(ROOT, ".tmpdbg", "repro")
os.makedirs(OUT, exist_ok=True)

root = tk.Tk()
root.geometry("1180x740+90+70")
root.title("REPRO 仓管家 测试窗")
app = wapp.App(root)
app.nb.select(app.tab_inv)
app.load_data()
# 置顶并抬到最前，确保全屏抓到的是测试窗而不是用户浏览器
root.attributes("-topmost", True)
root.lift()
root.update()
time.sleep(0.4)


def snap(tag):
    p = os.path.join(OUT, "z_%s.png" % tag)
    try:
        capture(p)
    except Exception as e:
        print("抓帧失败", tag, e)
    return p


print("抓正常态")
snap("normal")
print("最大化：连续抓帧")
root.state("zoomed")
for i in range(8):
    snap("max%02d" % i)
    time.sleep(0.05)
time.sleep(0.5)
snap("max_settled")
print("还原：连续抓帧")
root.state("normal")
for i in range(8):
    snap("res%02d" % i)
    time.sleep(0.05)
time.sleep(0.5)
snap("res_settled")

root.destroy()
print("完成，帧目录:", OUT)
