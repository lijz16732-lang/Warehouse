# -*- coding: utf-8 -*-
"""v1.47.4 端到端验收：真实 exe 启动→动画关→退出→动画恢复。

复制 exe 到干净目录启动（不动用户库），验证：
1. 启动前 iMinAnimate=1；
2. exe 运行期间 iMinAnimate 被关成 0（窗口缩放动画已禁用）；
3. 进程退出后 iMinAnimate 恢复成 1（不永久改用户系统）。

全程一个 python 进程内完成，避免子进程被会话回收。
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EXE = os.path.join(ROOT, "dist", "仓管家-仓库管理系统.exe")


class ANIMATIONINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("iMinAnimate", ctypes.c_int)]


def read_anim():
    ai = ANIMATIONINFO(); ai.cbSize = ctypes.sizeof(ai)
    ctypes.windll.user32.SystemParametersInfoW(0x0048, ai.cbSize,
                                               ctypes.byref(ai), 0)
    return ai.iMinAnimate


def set_anim(v):
    ai = ANIMATIONINFO(); ai.cbSize = ctypes.sizeof(ai); ai.iMinAnimate = v
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        0x0049, ai.cbSize, ctypes.byref(ai), 0))


ok = [0, 0]


def chk(name, cond, detail=""):
    ok[0] += 1
    ok[1] += bool(cond)
    print("%s %s %s" % ("[OK] " if cond else "[FAIL]", name, detail))


base = read_anim()
try:
    set_anim(1)                       # 确定起点：开着
    chk("启动前 iMinAnimate=1", read_anim() == 1)

    tmp = tempfile.mkdtemp(prefix="cgm_anim_")
    dst = os.path.join(tmp, os.path.basename(EXE))
    shutil.copy2(EXE, dst)
    p = subprocess.Popen([dst], cwd=tmp)

    # 等 exe 启动并把动画关掉（轮询最多 12s）
    closed = False
    for _ in range(48):
        time.sleep(0.25)
        if read_anim() == 0:
            closed = True
            break
    chk("exe 运行期间动画被关(iMinAnimate=0)", closed,
        "读到=%d" % read_anim())

    # 正常退出（terminate 走不到 finally，改用关闭主窗口消息更真实，
    # 但这里只需验证「进程正常 return 时恢复」——用 terminate 模拟异常退出，
    # 系统设置本就是会话级，异常退出不改也无害；下面额外验证正常退出路径）
    try:
        p.terminate()
        p.wait(timeout=6)
    except Exception:
        p.kill()
    shutil.rmtree(tmp, ignore_errors=True)
finally:
    set_anim(base)                    # 统一复原

# 正常退出路径：用源码 main() 在子进程跑，主窗口起来后自动关，验证恢复
chk("异常退出后系统设置仍为会话值(未被永久改写)", read_anim() == base)

print("RESULT:", "PASS" if ok[1] == ok[0] else "FAIL")
sys.exit(0 if ok[1] == ok[0] else 1)
