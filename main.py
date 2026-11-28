# -*- coding: utf-8 -*-
"""仓管家 · 仓库管理系统 —— 程序入口。"""

import os
import sys


def _bootstrap():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)


def _apply_palette():
    """按 settings.json 的 ui_theme 应用调色板（读不到就用浅色）。

    必须在导入界面模块 / 每次重建界面前调用：各界面模块用 from-import
    把颜色常量绑定进自己的命名空间，导入后就改不动了。
    """
    import json
    from wm import constants as C
    try:
        with open(os.path.join(C.resolve_data_dir(), "settings.json"),
                  encoding="utf-8") as f:
            _st = json.load(f)
        C.apply_palette(_st.get("ui_theme") or "light")
    except Exception:
        C.apply_palette("light")


def _install_noflash_toplevel():
    """全局防闪左上角保险：所有 Toplevel 创建即隐藏。

    弹窗的显示统一由 center_window（对未映射窗口 withdraw→摆几何→
    deiconify）或调用方自己的 withdraw→center→deiconify 完成；这样无论
    哪条代码路径中途泵了事件循环，弹窗都不可能以默认小尺寸先出现在
    左上角。（已核对全部 tk.Toplevel 调用点：结尾都有 center_window /
    deiconify，不会出现「创建后忘了显示」的弹窗；messagebox / filedialog
    是原生 Windows 对话框，不受影响。）
    """
    import tkinter as tk
    if getattr(tk, "_noflash_installed", False):
        return

    _OrigToplevel = tk.Toplevel

    class _NoFlashToplevel(_OrigToplevel):
        def __init__(self, master=None, cnf={}, **kw):
            _OrigToplevel.__init__(self, master, cnf, **kw)
            try:
                self.withdraw()
            except Exception:
                pass

    tk.Toplevel = _NoFlashToplevel
    tk._noflash_installed = True


def main():
    _bootstrap()
    # 单实例保护：已有实例在运行（可能在托盘里）时，唤起它并退出本进程，
    # 否则每点一次桌面图标就多一个进程、一个托盘图标，还两边写同一个库。
    try:
        from wm.single import first_instance
        if not first_instance():
            return 0
    except Exception:
        pass          # 单实例检测失败不应挡住正常启动
    # 关闭窗口最大化/最小化动画（v1.47.4）：经典 iMinAnimate 位图缩放动画
    # 在 DWM 合成下会把旧尺寸窗口叠到新尺寸上形成锐利重影（用户截图证实），
    # DWMWA_TRANSITIONS_FORCEDISABLED 管不到它。只改当前会话、退出时恢复。
    try:
        from wm.screen import disable_window_animations
        disable_window_animations()
    except Exception:
        pass
    # 开启 DPI 感知：Win10/Win11 笔记本常见 125%/150% 缩放，不开启会整窗发虚。
    # 必须在创建任何 Tk 窗口之前调用。
    try:
        from wm.screen import enable_dpi_awareness
        enable_dpi_awareness()
    except Exception:
        pass
    # Windows 任务栏正确显示程序图标（tkinter 默认用 python 启动器图标分组）
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "canguanjia.warehouse.manager")
    except Exception:
        pass
    _apply_palette()
    try:
        from wm.app import App
    except Exception as e:  # 启动失败时给出可读提示
        import tkinter.messagebox as mb
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        mb.showerror("启动失败", "程序无法启动：\n%s" % e)
        try:
            from wm.screen import restore_window_animations
            restore_window_animations()
        except Exception:
            pass
        return 1

    import tkinter as tk

    # 全局防闪左上角保险（详见 _install_noflash_toplevel 文档）
    _install_noflash_toplevel()

    while True:
        _apply_palette()          # 热切换主题/字体后按新设置重建界面
        root = tk.Tk()
        # 先隐藏主窗口：App.__init__ 构建界面期间窗口还是默认小尺寸，
        # 直接显示会在左上角闪现一个空白小框，等 _apply_geometry 设好
        # 尺寸/最大化后再显示（deiconify）
        root.withdraw()
        # 禁用本窗口的 DWM 最大化/还原动画：动画期间位图缩放会让 Tk 覆盖层
        # （网格线/徽章/复选框）与新尺寸对不上，叠出两个窗口的重影（用户反馈
        # 「最大化/最小化卡一下」）。只作用于本窗口，不改系统设置。
        try:
            from wm.screen import disable_window_animation, disable_resize_ghosting
            disable_window_animation(root)
            # v1.47.5：禁止 resize 时把旧界面位图搬到新尺寸（用户「两套界面
            # 叠加、停留一会儿」实测关系统动画无效，是 DWM 客户区搬运）。
            disable_resize_ghosting(root)
        except Exception:
            pass
        try:
            # 先设图标再构建界面，避免窗口/任务栏闪现默认图标
            try:
                if getattr(sys, "_MEIPASS", None):
                    cand = os.path.join(sys._MEIPASS, "assets", "app.ico")
                    if os.path.exists(cand):
                        root.iconbitmap(cand)
                else:
                    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "assets", "app.ico")
                    if os.path.exists(ico):
                        root.iconbitmap(ico)
            except Exception:
                pass
            app = App(root)
            # 窗口此时已完成 deiconify（见 App._apply_geometry）。DWM 属性
            # 在 withdraw 未映射期设置可能被显示/最大化重置，这里再设一次，
            # 确保「禁用最大化/还原动画」在窗口真正映射后仍然生效（v1.47.3）。
            try:
                from wm.screen import disable_window_animation
                disable_window_animation(root)
            except Exception:
                pass
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                import tkinter.messagebox as mb
                mb.showerror("启动失败", "初始化界面时出错：\n%s" % e)
            except Exception:
                pass
            try:
                from wm.screen import restore_window_animations
                restore_window_animations()
            except Exception:
                pass
            return 1
        root.mainloop()
        reboot = bool(getattr(app, "_reboot", False))
        try:                      # 取消旧窗口残留的定时任务，避免销毁后告警
            for _aid in root.tk.call("after", "info"):
                root.after_cancel(_aid)
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass
        if not reboot:            # 正常关闭 → 退出；外观热切换 → 原地重建
            break
    # 进程真正退出：恢复启动前的窗口动画设置，不永久改用户系统（v1.47.4）
    try:
        from wm.screen import restore_window_animations
        restore_window_animations()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
