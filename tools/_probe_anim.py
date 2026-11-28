# -*- coding: utf-8 -*-
"""v1.47.4 窗口动画开关探针（iMinAnimate 关/开/恢复）。

用户截图证实：最大化/还原时的锐利重影 = 经典 minimize/maximize 位图缩放
动画（iMinAnimate=1），DWMWA_TRANSITIONS_FORCEDISABLED 管不到。本方案启动
时 SPI_SETANIMATION 关掉、退出恢复，不写注册表、不留痕。

验证：
1. SPI_GETANIMATION 能读到开关（0/1）；
2. disable_window_animations 把 iMinAnimate 置 0 并返回原值；
3. restore_window_animations 恢复原值；
4. 进程内缓存正确清理；
5. 非 Windows 平台上两个函数静默降级（monkeypatch sys.platform）；
6. main.py 启动/退出路径都接入了恢复。

注意：本探针会临时改当前会话的窗口动画开关，try/finally 保证恢复。
"""
import ctypes
import os
import sys
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import wm.screen as S

ok = [0, 0]


def check(label, cond):
    ok[0] += 1
    ok[1] += bool(cond)
    print("  %-52s %s" % (label, "OK" if cond else "FAIL"))


def read_anim():
    class ANIMATIONINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("iMinAnimate", ctypes.c_int)]
    ai = ANIMATIONINFO(); ai.cbSize = ctypes.sizeof(ai)
    ctypes.windll.user32.SystemParametersInfoW(0x0048, ai.cbSize,
                                               ctypes.byref(ai), 0)
    return ai.iMinAnimate


class ANIMATIONINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("iMinAnimate", ctypes.c_int)]


def set_anim(v):
    ai = ANIMATIONINFO(); ai.cbSize = ctypes.sizeof(ai); ai.iMinAnimate = v
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        0x0049, ai.cbSize, ctypes.byref(ai), 0))


# ---- 1 能读到开关 ----
before = read_anim()
check("SPI_GETANIMATION 读到 0/1 开关", before in (0, 1))

try:
    # 固定置 1 做确定测试（探针结束统一恢复 before）
    check("先设 iMinAnimate=1 成功", set_anim(1))
    # ---- 2 关闭 ----
    orig = S.disable_window_animations()
    check("disable 返回原值 1", orig == 1)
    check("关闭后实际读到 0", read_anim() == 0)
    # ---- 3 恢复 ----
    check("restore 成功", S.restore_window_animations() is True)
    check("恢复后实际读到 1", read_anim() == 1)
    check("恢复后进程内缓存清空", S._orig_min_animate is None)

    # 本来就是 0 时不改（幂等）
    check("先设 0", set_anim(0))
    orig0 = S.disable_window_animations()
    check("本来关闭时 disable 返回 0", orig0 == 0)
    check("本来关闭时 restore 无操作返回 False",
          S.restore_window_animations() is False)
finally:
    # 无论断言如何，恢复探针启动前的系统设置
    set_anim(before)
    S._orig_min_animate = None

check("探针结束时系统开关已复原", read_anim() == before)

# ---- 5 非 Windows 平台静默降级 ----
plat = sys.platform
try:
    sys.platform = "linux"
    check("非 Windows disable 返回 None", S.disable_window_animations() is None)
    check("非 Windows restore 返回 False", S.restore_window_animations() is False)
finally:
    sys.platform = plat

# ---- 6 main.py 接入 ----
m = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
check("main.py 启动时调 disable_window_animations",
      "disable_window_animations()" in m)
check("main.py 退出时调 restore_window_animations（含首次启动失败路径）",
      m.count("restore_window_animations()") >= 3)

print("PROBE ANIM: %d/%d" % (ok[1], ok[0]))
sys.exit(0 if ok[1] == ok[0] else 1)
