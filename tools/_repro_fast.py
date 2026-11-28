# -*- coding: utf-8 -*-
"""高频复现：连续抓 maximize 瞬间帧，确认本机能否触发残影。"""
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

OUT = os.path.join(ROOT, ".tmpdbg", "fast")
os.makedirs(OUT, exist_ok=True)

root = tk.Tk()
root.geometry("1180x740+90+70")
app = wapp.App(root)
app.nb.select(app.tab_inv)
app.load_data()
root.attributes("-topmost", True)
root.lift()
root.update()
time.sleep(0.3)

# 用 after 让抓帧跟着事件循环走，尽量少打断
frames = []
idx = [0]


def snap(tag):
    p = os.path.join(OUT, "f%02d_%s.png" % (idx[0], tag))
    try:
        capture(p)
        frames.append(p)
    except Exception:
        pass
    idx[0] += 1


# 分线程抓帧：主线程触发 maximize，抓帧线程高频截图
import threading
stop = threading.Event()


def grabber():
    while not stop.is_set():
        snap("live")
        time.sleep(0.008)


t = threading.Thread(target=grabber, daemon=True)
t.start()
time.sleep(0.15)
root.state("zoomed")
time.sleep(0.5)
root.state("normal")
time.sleep(0.5)
stop.set()
t.join(timeout=2)

print("抓到 %d 帧" % len(frames))
# 分析相邻帧差异，找出"尺寸突变"附近是否有两套边框
from PIL import Image, ImageChops
prev = None
jumps = []
for p in frames:
    im = Image.open(p).convert("L")
    if prev is not None:
        diff = ImageChops.difference(im, prev)
        bbox = diff.getbbox()
        # 统计差异像素量
        hist = diff.histogram()
        changed = sum(hist[30:])
        if changed > 50000:
            jumps.append((os.path.basename(p), changed))
    prev = im
print("大变化帧数:", len(jumps))
for j in jumps[:20]:
    print("  ", j)
root.destroy()
