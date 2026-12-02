# -*- coding: utf-8 -*-
"""用无头 Chrome 逐页截图（390 宽 iframe 模拟手机），并裁掉两侧留白。
用法：python tools/_shot.py inv "" rec "?tab=rec" ...
"""
import os
import subprocess
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, ".shots")
CH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BASE = "http://127.0.0.1:8899/_frame.html"

os.makedirs(OUT, exist_ok=True)
args = sys.argv[1:]
pairs = list(zip(args[0::2], args[1::2]))
for name, q in pairs:
    raw = os.path.join(OUT, name + ".png")
    subprocess.run([
        CH, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--window-size=500,844", "--virtual-time-budget=4000",
        "--screenshot=" + raw, BASE + q,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    if not os.path.exists(raw):
        print("MISS", name)
        continue
    im = Image.open(raw)
    w, h = im.size
    left = max(0, (w - 390) // 2)
    im.crop((left, 0, left + 390, min(h, 844))).save(os.path.join(OUT, name + "_c.png"))
    print("OK", name, im.size)
