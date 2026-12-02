# -*- coding: utf-8 -*-
"""局域网共享窗口：一台电脑当主机，其他电脑连接；主机逐台授权是否可录入。"""

import os
import tempfile
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog, ttk

try:
    import segno
except ImportError:          # 二维码库缺失时只显示文字地址，不影响其他功能
    segno = None

from .constants import (CLR_ACCENT, guard_combobox, CLR_BG, CLR_BORDER,
                        CLR_BORDER_LT, CLR_CARD, CLR_DANGER, CLR_HEAD_FG,
                        CLR_INPUT, CLR_MUTED, CLR_OK, CLR_TEXT, CLR_WARN,
                        CLR_ACCENT_LT, apply_window_icon, center_window)
from .lan import DEFAULT_PORT, local_ips

ROTATE_LABEL = {"off": "不自动更换", "daily": "每天换一次", "weekly": "每周换一次"}
ROTATE_KEY = {v: k for k, v in ROTATE_LABEL.items()}


def _roundrect(cv, x0, y0, x1, y1, r, fill, outline, tag):
    """在 Canvas 上画圆角矩形（填充+描边），返回 item id 列表。"""
    it = []
    it.append(cv.create_rectangle(x0 + r, y0, x1 - r, y1,
                                  fill=fill, outline="", tags=tag))
    it.append(cv.create_rectangle(x0, y0 + r, x1, y1 - r,
                                  fill=fill, outline="", tags=tag))
    for ox, oy in ((x0, y0), (x1 - 2 * r, y0),
                   (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
        it.append(cv.create_oval(ox, oy, ox + 2 * r, oy + 2 * r,
                                 fill=fill, outline="", tags=tag))
    it.append(cv.create_line(x0 + r, y0, x1 - r, y0,
                             fill=outline, tags=tag))
    it.append(cv.create_line(x0 + r, y1, x1 - r, y1,
                             fill=outline, tags=tag))
    it.append(cv.create_line(x0, y0 + r, x0, y1 - r,
                             fill=outline, tags=tag))
    it.append(cv.create_line(x1, y0 + r, x1, y1 - r,
                             fill=outline, tags=tag))
    for ox, oy, st in ((x0, y0, 90), (x1 - 2 * r, y0, 0),
                       (x0, y1 - 2 * r, 180),
                       (x1 - 2 * r, y1 - 2 * r, 270)):
        it.append(cv.create_arc(ox, oy, ox + 2 * r, oy + 2 * r,
                                start=st, extent=90, style="arc",
                                outline=outline, tags=tag))
    return it


class LanPanel(tk.Frame):
    """局域网共享面板（可嵌入设置窗口，也可由 LanDialog 包成独立窗口）。

    standalone=True 时自带底部「关闭」按钮；嵌入模式下由宿主窗口负责关闭。
    app.lan_dlg 指向本面板或外壳均可 —— refresh() / winfo_viewable() /
    winfo_exists() 两个形态都有（app 轮询就用这三个）。
    """

    def __init__(self, master, app, standalone=True):
        tk.Frame.__init__(self, master, bg=CLR_BG)
        self.app = app
        self.fam = app.fam
        self.standalone = standalone
        self._build()
        # 连接码被自动更换时，设置页里的输入框要跟着变
        try:
            app._lan_code_hook = self._apply_code
        except Exception:
            pass
        self.refresh()

    def _apply_code(self, code):
        try:
            self.var_code.set(str(code or ""))
        except Exception:
            pass

    def on_rotate_change(self, _e=None):
        key = ROTATE_KEY.get(str(self.var_rotate.get()), "off")
        self.app.set_lan_code_rotate(key)
        self.refresh()

    # ------------------------------------------------------------ UI
    def _s(self):
        return getattr(self.app, "ui_scale", 1.0)

    def _card2(self, title, subtitle=None, icon=None, parent=None):
        """设计稿圆角卡片：Canvas 圆角 + 图标 + 标题 + 灰色说明 + 内容区。

        返回 wrap；wrap.inner 内容区、wrap.badge 右上角角色角标。
        """
        s = self._s()
        fam = self.fam
        wrap = tk.Frame(parent if parent is not None else self.body, bg=CLR_BG)
        wrap.pack(fill="x", padx=int(22 * s), pady=(0, int(15 * s)))
        # pad 必须等于圆角半径：白色内容 Frame 是方角的，贴边会盖住圆弧
        pad = int(11 * s)
        # 初始高度必须 > 2*pad，否则嵌入窗口不映射 → 布局死锁（老坑）
        cv = tk.Canvas(wrap, bg=CLR_BG, highlightthickness=0, bd=0,
                       height=2 * pad + int(20 * s))
        cv.pack(fill="x")
        c = tk.Frame(cv, bg=CLR_CARD)
        _win = cv.create_window(pad, pad, window=c, anchor="nw")

        def _fit_width():
            cw = cv.winfo_width()
            if cw > int(8 * s):
                cv.itemconfig(_win, width=cw - 2 * pad)

        def _paint(_e=None):
            w = c.winfo_width()
            h = c.winfo_height()
            if w < int(8 * s) or h < int(8 * s):
                return
            cv.configure(height=h + 2 * pad)
            cv.delete("cardrim")
            _roundrect(cv, 0, 0, w + 2 * pad - 1, h + 2 * pad - 1,
                       pad, CLR_CARD, CLR_BORDER, "cardrim")
            cv.tag_lower("cardrim")

        cv.bind("<Configure>", lambda e: (_fit_width(), _paint()))
        c.bind("<Configure>", _paint)

        head = tk.Frame(c, bg=CLR_CARD)
        head.pack(fill="x", padx=int(8 * s), pady=(int(9 * s), int(6 * s)))
        badge = tk.Label(head, text="", bg=CLR_OK, fg="#FFFFFF",
                         font=(fam, 8))
        if icon:
            tk.Label(head, text=icon, bg=CLR_ACCENT_LT, fg=CLR_ACCENT,
                     font=(fam, 10, "bold"), width=2).pack(
                side="left", padx=(0, int(10 * s)))
        ht = tk.Frame(head, bg=CLR_CARD)
        ht.pack(side="left", fill="x", expand=True)
        tk.Label(ht, text=title, bg=CLR_CARD, fg=CLR_HEAD_FG,
                 font=(fam, 11, "bold")).pack(anchor="w")
        if subtitle:
            tk.Label(ht, text=subtitle, bg=CLR_CARD, fg=CLR_MUTED,
                     font=(fam, 8), justify="left", anchor="w",
                     wraplength=int(560 * s)).pack(anchor="w",
                                                   pady=(int(4 * s), 0))
        tk.Frame(c, bg=CLR_BORDER, height=1).pack(fill="x")
        inner = tk.Frame(c, bg=CLR_CARD)
        inner.pack(fill="x", padx=int(16 * s), pady=(int(8 * s), int(14 * s)))
        wrap.inner = inner
        wrap.badge = badge
        return wrap

    def _srow(self, parent, title, desc=None, st=False, dyn=False):
        """设计稿的设置行：左「标题 + 灰色说明」，右控件区。

        st=True 时控件整行放标题下方（设计稿 .row.st）；
        dyn=True 时说明文字常驻（可为空），挂到返回值的 desc_lbl 供刷新更新。
        """
        s = self._s()
        fam = self.fam
        row = tk.Frame(parent, bg=CLR_CARD)
        row.pack(fill="x", pady=(int(10 * s), int(10 * s)))
        ctl = tk.Frame(row, bg=CLR_CARD)
        if st:
            tk.Label(row, text=title, bg=CLR_CARD, fg=CLR_TEXT,
                     font=(fam, 10)).pack(anchor="w")
            ctl.pack(fill="x", pady=(int(6 * s), 0))
            return ctl
        lab = tk.Frame(row, bg=CLR_CARD)
        lab.pack(side="left", fill="both", expand=True)
        tk.Label(lab, text=title, bg=CLR_CARD, fg=CLR_TEXT,
                 font=(fam, 10)).pack(anchor="w")
        d = tk.Label(lab, text=desc or "", bg=CLR_CARD, fg=CLR_MUTED,
                     font=(fam, 8), justify="left", anchor="w",
                     wraplength=int(380 * s))
        if desc or dyn:
            d.pack(anchor="w", pady=(int(3 * s), 0))
        ctl.pack(side="right", padx=(int(12 * s), 0))
        ctl.desc_lbl = d
        return ctl

    def _hline(self, parent):
        """设计稿行间的细分隔线。"""
        tk.Frame(parent, bg=CLR_BORDER_LT, height=1).pack(fill="x")

    def _addrbox(self, parent, var, width=18):
        """设计稿 .addr：浅灰底圆角地址框（readonly ttk.Entry，可选中复制）。"""
        s = self._s()
        return ttk.Entry(parent, textvariable=var, state="readonly",
                         style="Addr.TEntry", width=width,
                         font=(self.fam, 9))

    def _build(self):
        s = self._s()
        fam = self.fam
        # 页头仅独立窗口形态需要；嵌入设置页时页面标题由设置窗口渲染
        if self.standalone:
            self._head = head = tk.Frame(self, bg=CLR_CARD,
                                         highlightbackground=CLR_BORDER,
                                         highlightthickness=1)
            head.pack(fill="x")
            tk.Label(head, text="局域网共享", bg=CLR_CARD, fg=CLR_TEXT,
                     font=(fam, 13, "bold")).pack(side="left", padx=(16, 8),
                                                  pady=10)
            self.lbl_state = tk.Label(head, text="", bg=CLR_ACCENT,
                                      fg="#FFFFFF", font=(fam, 8))
            self.lbl_state.pack(side="left", pady=12)
            tk.Label(head, text="多台电脑共用同一份数据 · 适合同一局域网内的仓库",
                     bg=CLR_CARD, fg=CLR_MUTED, font=(fam, 8)).pack(
                side="right", padx=16)
        else:
            # 嵌入模式：状态徽标不布局（角色由各卡片右上角角标表达），
            # 保留属性以兼容既有刷新 / 测试引用
            self.lbl_state = tk.Label(self, text="", bg=CLR_ACCENT,
                                      fg="#FFFFFF", font=(fam, 8))

        # ---- 可滚动内容区（小屏时自动出滚动条，底部按钮永远可见）----
        area = tk.Frame(self, bg=CLR_BG)
        area.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(area, bg=CLR_BG, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(area, orient="vertical", command=self.canvas.yview)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.vsb.pack_forget()
        self.body = tk.Frame(self.canvas, bg=CLR_BG)
        self._cw = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._sync_scroll)
        self.canvas.bind("<Configure>", self._sync_scroll)

        # ---- ① 主机 ----
        host = self._card2(
            "本机作为主机（数据放在这台电脑）",
            "主机随时可以录入。其他电脑连上后默认只能查看 / 导出，"
            "勾选「允许录入」后才可以新增、修改、出入库。", icon="①")
        self.host_badge = host.badge
        inner = host.inner

        ctl = self._srow(inner, "本机地址", "其他电脑用这个地址连接")
        self.var_ips = tk.StringVar()
        self._addrbox(ctl, self.var_ips, width=16).pack(side="left")
        self.btn_copy = ttk.Button(ctl, text="复制地址", style="Ghost.TButton",
                                   width=9, command=self.copy_addr)
        self.btn_copy.pack(side="left", padx=(int(8 * s), 0))
        self._hline(inner)

        ctl = self._srow(inner, "端口 / 连接码")
        self.var_port = tk.StringVar(value=str(DEFAULT_PORT))
        ttk.Entry(ctl, textvariable=self.var_port, width=8,
                  font=(fam, 9)).pack(side="left", ipady=int(2 * s))
        self.var_code = tk.StringVar()
        ttk.Entry(ctl, textvariable=self.var_code, width=12,
                  font=(fam, 9)).pack(side="left", padx=(int(8 * s), 0),
                                      ipady=int(2 * s))
        self.btn_newcode = ttk.Button(ctl, text="换一个", style="Ghost.TButton",
                                      width=7, command=self.new_code)
        self.btn_newcode.pack(side="left", padx=(int(8 * s), 0))
        self._hline(inner)

        ctl = self._srow(inner, "自动更换连接码", dyn=True)
        self.lbl_rotate = ctl.desc_lbl
        self.var_rotate = tk.StringVar(value="不自动更换")
        self.cb_rotate = guard_combobox(ttk.Combobox(
            ctl, textvariable=self.var_rotate,
            state="readonly", width=12,
            values=("不自动更换", "每天换一次", "每周换一次")))
        self.cb_rotate.pack(side="left")
        self.cb_rotate.bind("<<ComboboxSelected>>", self.on_rotate_change)
        self._hline(inner)

        ctl = self._srow(inner, "新连接的电脑直接允许录入",
                         "关闭时新连接默认只读，需要主机授权")
        self.var_allow_new = tk.BooleanVar(value=False)
        self.cb_allow = ttk.Checkbutton(ctl, text="",
                                        variable=self.var_allow_new,
                                        style="Card.TCheckbutton",
                                        command=self.toggle_default_allow)
        self.cb_allow.pack(side="left")
        self._hline(inner)

        ctl = self._srow(inner, "共享状态", dyn=True)
        self.lbl_host_msg = ctl.desc_lbl
        self.btn_host = ttk.Button(ctl, text="开启共享", style="Accent.TButton",
                                   width=11, command=self.toggle_host)
        self.btn_host.pack(side="left")

        # 已连接电脑（保持原样：表格 + 行内操作按钮）
        tk.Label(inner, text="已连接的电脑（双击一行切换「允许录入」）",
                 bg=CLR_CARD, fg=CLR_MUTED, font=(fam, 8)).pack(
            anchor="w", pady=(int(2 * s), 0))
        wrap = tk.Frame(inner, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        wrap.pack(fill="x", pady=(2, 4))
        cols = ("name", "ip", "last", "perm", "stage")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", height=3)
        for key, title, w in (("name", "电脑", 130), ("ip", "地址", 108),
                              ("last", "最近活动", 92), ("perm", "录入权限", 78),
                              ("stage", "制作工位", 118)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=w, anchor="center")
        self.tree.pack(fill="x")
        self.tree.bind("<Double-1>", lambda e: self.toggle_client())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._sel_changed())
        self.lbl_clients = tk.Label(inner, text="", bg=CLR_CARD, fg=CLR_MUTED,
                                    font=(fam, 8))
        self.lbl_clients.pack(anchor="w")
        rowt = tk.Frame(inner, bg=CLR_CARD)
        rowt.pack(fill="x", pady=(0, int(2 * s)))
        self.btn_kick = ttk.Button(rowt, text="移除连接", style="Ghost.TButton",
                                   width=9, state="disabled",
                                   command=self.kick_client)
        self.btn_kick.pack(side="right")
        self.btn_rename = ttk.Button(rowt, text="改名", style="Ghost.TButton",
                                     width=6, state="disabled",
                                     command=self.rename_client)
        self.btn_rename.pack(side="right", padx=(0, 6))
        self.btn_blk = ttk.Button(rowt, text="加入黑名单", style="Ghost.TButton",
                                  width=11, state="disabled",
                                  command=self.block_client)
        self.btn_blk.pack(side="right", padx=(0, 6))
        self.btn_blist = ttk.Button(rowt, text="黑名单管理", style="Ghost.TButton",
                                    width=11, state="disabled",
                                    command=self.manage_blocked)
        self.btn_blist.pack(side="left")
        self.btn_sales = ttk.Button(rowt, text="销售统计", style="Ghost.TButton",
                                    width=11, state="disabled",
                                    command=self.show_sales_stats)
        self.btn_sales.pack(side="left", padx=(6, 0))

        # ---- ② 客户端 ----
        cli = self._card2(
            "连接主机（本机作为客户端）",
            "填主机上显示的地址和连接码；本机不存副本，看到的就是主机当前数据。"
            "① 和 ② 选一个用即可。", icon="②")
        self._cli_card = cli
        self.cli_badge = cli.badge
        inner = cli.inner

        ctl = self._srow(inner, "主机地址 / 端口 / 连接码", st=True)
        self.var_host = tk.StringVar()
        ttk.Entry(ctl, textvariable=self.var_host, width=17,
                  font=(fam, 9)).pack(side="left", ipady=int(2 * s))
        self.var_cport = tk.StringVar(value=str(DEFAULT_PORT))
        ttk.Entry(ctl, textvariable=self.var_cport, width=8,
                  font=(fam, 9)).pack(side="left", padx=(int(8 * s), 0),
                                      ipady=int(2 * s))
        self.var_ccode = tk.StringVar()
        ttk.Entry(ctl, textvariable=self.var_ccode, width=12,
                  font=(fam, 9)).pack(side="left", padx=(int(8 * s), 0),
                                      ipady=int(2 * s))
        self._hline(inner)

        # 历史连接：连接成功过的主机会自动记录，下拉选中即一键填入
        ctl = self._srow(inner, "历史连接")
        self.cb_hist = guard_combobox(ttk.Combobox(ctl, state="readonly",
                                                   width=26,
                                                   font=(fam, 9)))
        self.cb_hist.pack(side="left")
        self.cb_hist.bind("<<ComboboxSelected>>", self._pick_history)
        ttk.Button(ctl, text="清空", style="Ghost.TButton", width=6,
                   command=self.clear_history).pack(side="left",
                                                    padx=(int(8 * s), 0))
        self._hline(inner)

        ctl = self._srow(inner, "开机自动连回上次主机",
                         "开机后只要主机在线就自动连上，不用再填地址和连接码")
        self.var_auto = tk.BooleanVar(
            value=bool(self.app.lan_cfg.get("auto_reconnect", True)))
        self.cb_auto = ttk.Checkbutton(ctl, text="", variable=self.var_auto,
                                       style="Card.TCheckbutton",
                                       command=self.toggle_auto_reconnect)
        self.cb_auto.pack(side="left")

        # 状态行 + 连接进度条（连接/测试期间显示流动条，后台线程不卡界面）
        self.lbl_cli_msg = tk.Label(inner, text="", bg=CLR_CARD, fg=CLR_MUTED,
                                    font=(fam, 8), anchor="w", justify="left",
                                    wraplength=int(560 * s))
        self.lbl_cli_msg.pack(fill="x", pady=(int(8 * s), 0))
        self.pb = ttk.Progressbar(inner, mode="indeterminate", maximum=100)
        self._conn_busy = False

        # 按钮行（右对齐，设计稿顺序：测试连接 · 断开 · 连接）
        rowb = tk.Frame(inner, bg=CLR_CARD)
        rowb.pack(fill="x", pady=(int(6 * s), int(2 * s)))
        self.btn_conn = ttk.Button(rowb, text="连接", style="Accent.TButton",
                                   width=9, command=self.connect)
        self.btn_conn.pack(side="right")
        self.btn_disconn = ttk.Button(rowb, text="断开 / 回到本机",
                                      style="Ghost.TButton", width=14,
                                      command=self.disconnect)
        self.btn_disconn.pack(side="right", padx=(0, int(6 * s)))
        self.btn_ask = ttk.Button(rowb, text="请求录入", style="Ghost.TButton",
                                  width=9, command=self.ask_write)
        self.btn_ask.pack(side="right", padx=(0, int(6 * s)))
        self.btn_test = ttk.Button(rowb, text="测试连接", style="Ghost.TButton",
                                   width=9, command=self.test_conn)
        self.btn_test.pack(side="right", padx=(0, int(6 * s)))

        # ---- ③ 手机访问 ----
        ph = self._card2(
            "手机访问（手机 App 数据互通）",
            "手机安装《仓管家》App 后，首次打开把下面的地址填进去即可；"
            "手机和电脑要连同一个 WiFi。", icon="③")
        self._ph_card = ph
        self.ph_badge = ph.badge
        inner = ph.inner

        ctl = self._srow(inner, "手机访问地址", "App 里输入连接码登录")
        self.var_phone_url = tk.StringVar()
        self._addrbox(ctl, self.var_phone_url, width=24).pack(side="left")
        ttk.Button(ctl, text="复制地址", style="Ghost.TButton", width=9,
                   command=self.copy_phone_url).pack(side="left",
                                                     padx=(int(8 * s), 0))
        # 手机访问总开关：关后手机网页 / App 全部 403（共享仍开着，电脑不受影响）
        self.var_phone_access = tk.BooleanVar(value=True)
        self.cb_phone_access = ttk.Checkbutton(
            ctl, text="允许手机访问", style="Card.TCheckbutton",
            variable=self.var_phone_access, command=self.toggle_phone_access)
        self.cb_phone_access.pack(side="left", padx=(int(10 * s), 0))
        self.var_phone_access.trace_add(
            "write", lambda *_a: self.cb_phone_access.configure(
                state="disabled" if self.app.lan_mode == "client" else "normal"))
        self._hline(inner)

        # 右侧二维码必须先 pack：左侧文字先 pack 且不折行时会把它挤到窗口外（老坑）
        rowq = tk.Frame(inner, bg=CLR_CARD)
        rowq.pack(fill="x", pady=(int(2 * s), int(4 * s)))
        self.lbl_qr = tk.Label(rowq, text="", bg=CLR_CARD)
        self.lbl_qr.pack(side="right", padx=(int(6 * s), 0))
        self.lbl_phone_msg = tk.Label(rowq, text="", bg=CLR_CARD, fg=CLR_MUTED,
                                      font=(fam, 8), anchor="w", justify="left",
                                      wraplength=int(420 * s))
        self.lbl_phone_msg.pack(side="left", fill="x", expand=True)
        self._qr_img = None
        self._qr_path = None
        self._hline(inner)

        ctl = self._srow(inner, "在线手机", dyn=True)
        self.lbl_phone_sessions = ctl.desc_lbl
        ttk.Button(ctl, text="手机全部下线", style="Ghost.TButton", width=12,
                   command=self.phones_offline).pack(side="left")

        # 在线手机列表：选中一行可单独下线或拉黑（保持原样）
        pwrap = tk.Frame(inner, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                         highlightthickness=1)
        pwrap.pack(fill="x", pady=(2, 4))
        pcols = ("dev", "ip", "last", "left")
        self.ptree = ttk.Treeview(pwrap, columns=pcols, show="headings", height=3)
        for key, title, w in (("dev", "设备", 150), ("ip", "地址", 130),
                              ("last", "最近活动", 120), ("left", "会话剩余", 100)):
            self.ptree.heading(key, text=title)
            self.ptree.column(key, width=w, anchor="center")
        self.ptree.pack(fill="x")
        self.ptree.bind("<<TreeviewSelect>>", self._psel_changed)
        rowpb = tk.Frame(inner, bg=CLR_CARD)
        rowpb.pack(fill="x", pady=(0, int(2 * s)))
        self.btn_pkick = ttk.Button(rowpb, text="手机下线", style="Ghost.TButton",
                                    width=9, state="disabled",
                                    command=self.kick_phone)
        self.btn_pkick.pack(side="right")
        self.btn_pblk = ttk.Button(rowpb, text="加入黑名单", style="Ghost.TButton",
                                   width=11, state="disabled",
                                   command=self.block_phone)
        self.btn_pblk.pack(side="right", padx=(0, 6))
        # 访问日志：网络安全法第 23 条要求网络日志留存不少于六个月（2025 修正后条号）
        ttk.Button(rowpb, text="访问日志", style="Ghost.TButton", width=9,
                   command=self.show_access_log).pack(side="right", padx=(0, 6))

        # 滚轮绑定放最后：此时全部子控件已创建，递归覆盖（点在卡片/文字上也能滚）
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.body.bind("<MouseWheel>", self._on_wheel)
        self._bind_wheel(self.body)
        # Treeview 被 _bind_wheel 跳过（默认自带滚动），但这里的表格高度固定
        # 3 行且多为空表——自己滚不动也不转发，指针停在上面整页就滚不动了。
        # 行数超出可视高度才让表格自己滚，其余情况转发给页面画布。
        self.tree.bind("<MouseWheel>",
                       lambda e: self._tree_wheel(e, self.tree), add="+")
        self.ptree.bind("<MouseWheel>",
                        lambda e: self._tree_wheel(e, self.ptree), add="+")

        # ---- 底部（仅独立窗口形态）----
        if not self.standalone:
            return
        self._foot = foot = tk.Frame(self, bg=CLR_BG)
        foot.pack(fill="x", padx=16, pady=10)
        ttk.Button(foot, text="关闭", width=10,
                   command=self.winfo_toplevel().destroy).pack(side="right")
        tk.Label(foot, text="提示：主机首次开启共享时，Windows 可能询问是否允许防火墙访问，请选择「允许」。",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 8)).pack(side="left")

    # ------------------------------------------------------------ 滚动
    def _bind_wheel(self, w):
        """递归把滚轮绑到所有子控件；已有绑定/自带滚动的控件跳过。"""
        for c in w.winfo_children():
            if c.winfo_class() in ("Treeview", "Listbox", "Text", "Scrollbar",
                                   "Combobox") or c.bind("<MouseWheel>"):
                continue
            c.bind("<MouseWheel>", self._on_wheel)
            self._bind_wheel(c)
    def _sync_scroll(self, event=None):
        """内容比可视区高时才显示滚动条（小屏笔记本用）。"""
        try:
            self.body.update_idletasks()
            w = max(1, self.canvas.winfo_width())
            h = max(1, self.body.winfo_reqheight())
            self.canvas.itemconfigure(self._cw, width=w)
            self.canvas.configure(scrollregion=(0, 0, w, h))
            need = h > self.canvas.winfo_height() + 1
            shown = bool(self.vsb.winfo_ismapped())
            if need and not shown:
                self.vsb.pack(side="right", fill="y")
            elif not need and shown:
                self.vsb.pack_forget()
                self.canvas.yview_moveto(0)
        except Exception:
            pass

    def _on_wheel(self, event):
        try:
            if self.body.winfo_reqheight() > self.canvas.winfo_height() + 1:
                self.canvas.yview_scroll(int(-event.delta / 120), "units")
                return "break"
        except Exception:
            pass
        return None

    def _tree_wheel(self, event, tree):
        """表格滚轮：行数超可视高度才自己滚，否则转发整页（空表不卡滚轮）。"""
        try:
            if len(tree.get_children()) > int(tree.cget("height")):
                return None          # 放行给 Treeview 类绑定（表格内部滚动）
        except Exception:
            pass
        return self._on_wheel(event)

    # ------------------------------------------------------------ 刷新
    @staticmethod
    def _badge(lbl, text, color):
        """卡片标题右侧的「当前角色」小标签，text 为空就隐藏。"""
        try:
            if text:
                lbl.configure(text=text, bg=color)
                if not lbl.winfo_manager():
                    lbl.pack(side="right", ipadx=6, ipady=1)
            else:
                lbl.pack_forget()
        except Exception:
            pass

    def refresh(self):
        # 防重入：tree.delete 会触发 <<TreeviewSelect>>（清空选中），
        # 不加保护会和 _sel_changed 互相调用、无限递归卡死 Tk
        if getattr(self, "_in_refresh", False):
            return
        self._in_refresh = True
        try:
            self._do_refresh()
        finally:
            self._in_refresh = False

    def _do_refresh(self):
        st = self.app.lan_status()
        mode = st["mode"]
        text, color = {"off": ("本机独立使用", CLR_MUTED),
                       "host": ("正在共享（主机）", CLR_OK),
                       "client": ("已连接主机", CLR_ACCENT)}.get(mode, ("", CLR_MUTED))
        if mode == "client" and not st["can_write"]:
            text = "已连接主机 · 只读"
            color = CLR_WARN
        self.lbl_state.configure(text=text, bg=color)
        self.var_ips.set("、".join(st["ips"]))
        if not self.var_port.get().strip():
            self.var_port.set(str(st["port"]))
        if not self.var_code.get().strip():
            self.var_code.set(st["code"])
        self.var_allow_new.set(bool(st["default_allow"]))
        self.var_phone_access.set(bool(st.get("phone_access", True)))
        # 连接码自动更换状态
        rot = str(st.get("code_rotate") or "off")
        self.var_rotate.set(ROTATE_LABEL.get(rot, "不自动更换"))
        last = float(st.get("last_code_rotate") or 0)
        if rot == "off":
            hint = "连接码长期不变"
        elif last:
            hint = "上次更换：%s" % datetime.fromtimestamp(last).strftime("%m-%d %H:%M")
        else:
            hint = "开启后按设定周期自动更换"
        self.lbl_rotate.configure(text=hint)
        self.cb_rotate.configure(state="disabled" if st["mode"] == "client"
                                 else "readonly")
        # 客户端时「开启共享」直接置灰，防止误点顶掉当前连接（v1.11.2）
        in_client = mode == "client"
        self.btn_host.configure(text="停止共享" if st["running"] else "开启共享",
                                state="disabled" if in_client else "normal")
        self.cb_allow.configure(state="disabled" if in_client else "normal")
        self.cb_phone_access.configure(state="disabled" if in_client
                                       else "normal")
        self.btn_copy.configure(state="disabled" if in_client else "normal")
        self.btn_newcode.configure(state="disabled" if in_client else "normal")
        if mode == "host":
            self._badge(self.host_badge, "● 正在共享（主机）", CLR_OK)
        else:
            self._badge(self.host_badge, "● 本机独立使用", CLR_MUTED)
        if in_client:
            # 引导正确路径：先断开回本机，按钮才会亮起来
            self.lbl_host_msg.configure(
                text="本机当前是客户端（连的是 %s），本机数据暂未对外共享。"
                     "要当主机：请先在下方点「断开 / 回到本机」，再回来点「开启共享」。"
                     % (st.get("host") or "—"), fg=CLR_WARN)
        else:
            self.lbl_host_msg.configure(
                text=("共享中：端口 %s，连接码 %s。其他电脑在这里填：%s:%s"
                      % (st["port"], st["code"], st["ips"][0], st["port"]))
                if st["running"] else "未开启共享（开启后其他电脑才能连接本机）",
                fg=CLR_MUTED)

        # 主机模式下收起②连接主机卡片（当主机时它没有用，给③手机列表腾地方）；
        # 其他模式恢复显示（用 before= 保持卡片原顺序）
        if mode == "host":
            self._cli_card.pack_forget()
        else:
            s = self._s()
            self._cli_card.pack(fill="x", padx=int(22 * s), pady=(0, int(15 * s)),
                                before=self._ph_card)

        # 客户端区回填
        if mode == "client" and st.get("host"):
            if not self.var_host.get().strip():
                self.var_host.set(st["host"])
            if not self.var_cport.get().strip():
                self.var_cport.set(str(st["port"]))
            if not self.var_ccode.get().strip():
                self.var_ccode.set(st["code"])
        self.var_auto.set(bool(self.app.lan_cfg.get("auto_reconnect", True)))
        self.btn_ask.configure(state="normal" if (mode == "client" and not st["can_write"])
                               else "disabled")
        self.btn_disconn.configure(state="normal" if mode != "off" else "disabled")
        if mode == "client":
            self._badge(self.cli_badge,
                        "● 已连接主机" + ("" if st["can_write"] else " · 只读"),
                        CLR_OK if st["can_write"] else CLR_WARN)
            self.lbl_cli_msg.configure(
                text="当前：客户端，连接 %s:%s · %s" % (
                    st["host"], st["port"], "可录入" if st["can_write"] else "只读（未授权）"),
                fg=CLR_OK if st["can_write"] else CLR_WARN)
        elif mode == "host":
            self._badge(self.cli_badge, "", CLR_ACCENT)
            self.lbl_cli_msg.configure(
                text="当前：主机模式（本机数据就是共享数据）。要改连其他主机的数据，"
                     "请先点「停止共享」——直接连接会停掉本机共享，已连上的电脑会断开。",
                fg=CLR_MUTED)
        else:
            self._badge(self.cli_badge, "", CLR_ACCENT)
            self.lbl_cli_msg.configure(text="当前：本机独立使用", fg=CLR_MUTED)

        # 已连接电脑（保留选中行，避免轮询刷新把选中冲掉、按钮莫名变灰）
        sel_keep = list(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        clients = st["clients"]
        import time
        now = time.time()
        try:
            stages = self.app.store.wf_stages()
        except Exception:
            stages = []
        for c in clients:
            ago = int(max(0, now - (c.get("last_seen") or 0)))
            when = "%d 秒前" % ago if ago < 60 else "%d 分钟前" % (ago // 60)
            si = int(c.get("stage", -1) or -1)
            sname = stages[si] if 0 <= si < len(stages) else "不限"
            self.tree.insert("", "end", iid=c["ip"],
                             values=(c.get("name") or "未知电脑", c["ip"], when,
                                     "允许" if c.get("allowed") else "只读", sname))
        if sel_keep:
            self._in_refresh = True
            try:
                keep = [i for i in sel_keep if self.tree.exists(i)]
                if keep:
                    self.tree.selection_set(keep)
            finally:
                self._in_refresh = False
        self.lbl_clients.configure(
            text="暂无电脑连接" if not clients else
            "共 %d 台；双击切换录入权限；「制作工位」是各电脑自己在制作流程页选的"
            % len(clients))
        hosting = mode == "host" and st["running"]
        sel = self.tree.selection()
        self.btn_kick.configure(
            state="normal" if (hosting and sel) else "disabled")
        self.btn_blk.configure(
            state="normal" if (hosting and sel) else "disabled")
        self.btn_blist.configure(state="normal" if hosting else "disabled")
        self.btn_sales.configure(state="normal" if hosting else "disabled")
        self._refresh_phone(st)
        self.refresh_hist()

    # ------------------------------------------------------------ 手机端
    def _phone_url(self):
        ips = self.app.lan_status()["ips"]
        port = self.var_port.get().strip() or str(DEFAULT_PORT)
        return "http://%s:%s/m" % (ips[0], port)

    def _phone_qr_text(self, st=None):
        """二维码内容：地址 + 连接码，手机 App 扫一下就能自动连接（# 后的码不会发给服务器）。

        连接码取主机实际在用的那个（st["code"]），避免用户改了输入框还没重启时
        二维码里是新码、服务器认旧码，扫了登不上。
        """
        url = self._phone_url()
        code = ""
        try:
            code = str((st or {}).get("code") or "").strip()
        except Exception:
            code = ""
        if not code:
            code = self.var_code.get().strip()
        return "%s#c=%s" % (url, code) if code else url

    def _refresh_phone(self, st):
        """③ 手机访问区：地址、二维码、会话数、在线手机列表。"""
        url = self._phone_url()
        self.var_phone_url.set(url)
        srv = self.app.lan_server
        hosting = st["mode"] == "host" and st["running"]
        try:
            infos = srv.mobile.sessions_info() if (hosting and srv) else []
            n = srv.mobile.count() if (hosting and srv) else 0
        except Exception:
            infos, n = [], 0
        self.lbl_phone_sessions.configure(
            text=("手机在线：%d 台（选中一行可下线 / 拉黑）" % n) if hosting
            else "开启共享后手机才能连上")
        self._in_refresh = True
        try:
            psel_keep = [i for i in self.ptree.selection() if self.ptree.exists(i)]
            self.ptree.delete(*self.ptree.get_children())
        finally:
            self._in_refresh = False
        import time
        now = time.time()
        for it in infos:
            ago = int(max(0, now - it["last"]))
            last = "%d 秒前" % ago if ago < 60 else (
                "%d 分钟前" % (ago // 60) if ago < 3600 else "%d 小时前" % (ago // 3600))
            rest = int(max(0, it["expires"] - now))
            left = "%d 小时" % (rest // 3600) if rest >= 3600 else "%d 分钟" % max(1, rest // 60)
            self.ptree.insert("", "end", iid=it["ip"],
                              values=("手机 App" if it["app"] else "浏览器 /m",
                                      it["ip"], last, left))
        if psel_keep:                          # 轮询刷新不冲掉用户选中的行
            self._in_refresh = True
            try:
                keep = [i for i in psel_keep if self.ptree.exists(i)]
                if keep:
                    self.ptree.selection_set(keep)
            finally:
                self._in_refresh = False
        self._psel_changed()
        if hosting:
            self.lbl_phone_msg.configure(
                text="App 里点「扫电脑二维码，自动连接」，对着右边二维码扫一下即可"
                     "（二维码含连接码，别发给外人）。也可以手动填地址 + 连接码。",
                fg=CLR_MUTED)
        else:
            self.lbl_phone_msg.configure(
                text="开启共享后，地址和二维码才会生效。", fg=CLR_MUTED)
        self._render_qr(self._phone_qr_text(st) if hosting else "")

    def _psel_changed(self, _event=None):
        """手机列表选中状态 → 下线/拉黑按钮（只切按钮状态，防事件风暴）。"""
        if getattr(self, "_in_refresh", False):
            return
        hosting = self.app.lan_mode == "host" and self.app.lan_status()["running"]
        state = "normal" if (hosting and self.ptree.selection()) else "disabled"
        for b in (self.btn_pkick, self.btn_pblk):
            if str(b.cget("state")) != state:
                b.configure(state=state)

    def _sel_phone(self):
        sel = self.ptree.selection()
        if not sel:
            return None
        ip = sel[0]
        vals = self.ptree.item(ip, "values")
        return ip, (vals[0] if vals else "手机")

    def kick_phone(self):
        """单台手机下线（App 里要重新输连接码）。"""
        p = self._sel_phone()
        if not p:
            return
        ip, dev = p
        if not messagebox.askyesno(
                "手机下线",
                "让 %s（%s）下线吗？\nApp 里需要重新输入连接码才能登录。"
                % (dev, ip), parent=self, icon="warning"):
            return
        srv = self.app.lan_server
        if srv:
            srv.mobile.drop_ip(ip)
        self.refresh()

    def block_phone(self):
        """单台手机拉黑：下线并加入黑名单（复用电脑黑名单，/m 接口同样拦截）。"""
        p = self._sel_phone()
        if not p:
            return
        ip, dev = p
        if not messagebox.askyesno(
                "加入黑名单",
                "确定把 %s（%s）加入黑名单吗？\n\n"
                "会先让它下线；之后该设备无法再连接本机共享（连接码正确也不行），\n"
                "直到在「黑名单管理」里移出。" % (dev, ip),
                parent=self, icon="warning"):
            return
        srv = self.app.lan_server
        if srv:
            srv.mobile.drop_ip(ip)
        self.app.lan_block_client(ip, dev)
        self.refresh()

    def _render_qr(self, url):
        """手机扫一扫免手输地址（需要 segno；缺失时跳过）。"""
        if not segno or not url:
            self.lbl_qr.configure(text="", image="")
            self._qr_img = None
            return
        try:
            if self._qr_path and os.path.exists(self._qr_path):
                try:
                    os.remove(self._qr_path)
                except OSError:
                    pass
            fd, path = tempfile.mkstemp(prefix="cgm_qr_", suffix=".png")
            os.close(fd)
            qr = segno.make(url)
            # 内容越长模块越多，按模块数收缩 scale，PNG 始终约 150px，
            # 否则 PhotoImage 原尺寸显示会把右侧布局挤爆、二维码被窗口裁掉
            modules = qr.version * 4 + 17
            scale = max(2, min(4, 150 // (modules + 8)))     # border=2 → 左右各 4 模块
            qr.save(path, kind="png", scale=scale, border=2)
            img = tk.PhotoImage(file=path)
            self._qr_img = img          # 防被垃圾回收
            self._qr_path = path
            self.lbl_qr.configure(image=img, text="")
        except Exception:
            self.lbl_qr.configure(text="", image="")
            self._qr_img = None

    def copy_phone_url(self):
        url = self._phone_url()
        try:
            self.clipboard_clear()
            self.clipboard_append(url)
            self.lbl_phone_msg.configure(text="已复制：%s（发给手机填进 App）" % url,
                                         fg=CLR_MUTED)
        except Exception as e:
            messagebox.showerror("复制失败", str(e), parent=self)

    def phones_offline(self):
        """把所有手机的会话踢下线（App 里要重新输连接码）。"""
        srv = self.app.lan_server
        if srv is None:
            return
        n = srv.mobile.count()
        if not n:
            messagebox.showinfo("手机全部下线", "当前没有手机在线", parent=self)
            return
        if messagebox.askyesno("手机全部下线",
                               "让 %d 台手机全部下线？\nApp 里需要重新输入连接码才能登录。" % n,
                               parent=self):
            srv.mobile.clear_all()
            self.refresh()

    # ------------------------------------------------------------ 动作
    def copy_addr(self):
        ips = self.app.lan_status()["ips"]
        port = self.var_port.get().strip() or str(DEFAULT_PORT)
        txt = "%s:%s" % (ips[0], port)
        try:
            self.clipboard_clear()
            self.clipboard_append(txt)
            self.lbl_host_msg.configure(text="已复制：%s（发给其他电脑填写）" % txt)
        except Exception as e:
            messagebox.showerror("复制失败", str(e), parent=self)

    def new_code(self):
        import random
        if self.app.lan_mode == "host":
            self.app.rotate_lan_code(silent=True)   # 主机运行中：换码并重启共享
            self.var_code.set(str(self.app.lan_cfg.get("code") or ""))
            self.refresh()
            return
        self.var_code.set("%06d" % random.randint(0, 999999))

    def toggle_host(self):
        st = self.app.lan_status()
        if st["mode"] == "client":
            # 客户端下按钮已置灰；万一被外部调用也直接拒绝，防止误断连接
            self.refresh()
            self.lbl_cli_msg.configure(
                text="⚠ 本机是客户端，不能直接开启共享。请先点「断开 / 回到本机」。",
                fg=CLR_DANGER)
            return
        if st["running"]:
            self.app.stop_lan_host()
            self.refresh()
            return
        code = self.var_code.get().strip()
        try:
            port = int(self.var_port.get().strip() or DEFAULT_PORT)
        except ValueError:
            messagebox.showwarning("端口", "端口请填数字", parent=self)
            return
        ok, msg = self.app.start_lan_host(port, code)
        if not ok:
            messagebox.showerror("开启共享失败", msg, parent=self)
        self.refresh()

    def toggle_default_allow(self):
        self.app.set_lan_default_allow(bool(self.var_allow_new.get()))

    def toggle_phone_access(self):
        self.app.set_phone_access(bool(self.var_phone_access.get()))
        self.refresh()

    def toggle_auto_reconnect(self):
        """开关「开机自动连回上次主机」。"""
        self.app.lan_cfg["auto_reconnect"] = bool(self.var_auto.get())
        self.app._save_lan_cfg()
        on = bool(self.var_auto.get())
        self.lbl_cli_msg.configure(
            text=("已开启：以后开机只要主机在线就会自动连上，不用再填地址和连接码。"
                  if on else
                  "已关闭：开机后不再自动连接主机，需要时在这里手动连。"),
            fg=CLR_MUTED)

    def toggle_client(self):
        sel = self.tree.selection()
        if not sel:
            return
        ip = sel[0]
        cur = [c for c in self.app.lan_status()["clients"] if c["ip"] == ip]
        flag = not (cur and cur[0].get("explicit"))
        self.app.set_lan_allow(ip, flag)
        self.refresh()

    def _sel_changed(self):
        # 只切换按钮状态，不做全量 refresh——重建列表时 delete 会再触发本事件，
        # 全量 refresh 会引发事件风暴卡死 Tk（v1.11.4 实测）
        if getattr(self, "_in_refresh", False):
            return
        sel = bool(self.tree.selection())
        state = "normal" if sel else "disabled"
        for b in (self.btn_kick, self.btn_blk, self.btn_rename):
            if str(b.cget("state")) != state:
                b.configure(state=state)

    def _sel_client(self):
        """选中的已连接电脑：返回 (ip, name) 或 None。"""
        sel = self.tree.selection()
        if not sel:
            return None
        ip = sel[0]
        vals = self.tree.item(ip, "values")
        return ip, (vals[0] if vals else "")

    def kick_client(self):
        c = self._sel_client()
        if not c:
            return
        ip, name = c
        if not messagebox.askyesno(
                "移除连接",
                "确定移除 %s（%s）的连接吗？\n\n"
                "对方电脑会立即断开、自动回到本机数据，之后仍可重新连接。"
                % (name or "未知电脑", ip), parent=self, icon="warning"):
            return
        self.app.lan_kick_client(ip)
        self.refresh()

    def block_client(self):
        c = self._sel_client()
        if not c:
            return
        ip, name = c
        if not messagebox.askyesno(
                "加入黑名单",
                "确定把 %s（%s）加入黑名单吗？\n\n"
                "加入后这台电脑将无法再连接本机共享（连接码正确也不行），\n"
                "直到在「黑名单管理」里移出。" % (name or "未知电脑", ip),
                parent=self, icon="warning"):
            return
        self.app.lan_block_client(ip, name)
        self.refresh()

    def rename_client(self):
        """主机改选中客户端的显示名（覆盖客户端上报的名字，重启后仍生效）。"""
        c = self._sel_client()
        if not c:
            return
        ip, name = c
        new = simpledialog.askstring(
            "改名", "给 %s（%s）换个显示名：\n\n改名后对方自己上报的电脑名将不再使用。"
            % (name or "未知电脑", ip), initialvalue=name or "", parent=self)
        if new is None:
            return
        new = (new or "").strip()
        if not new:
            messagebox.showwarning("改名", "名字不能为空。", parent=self)
            return
        ok, msg = self.app.lan_rename_client(ip, new)
        if not ok:
            messagebox.showerror("改名", msg, parent=self)
        self.refresh()

    def show_sales_stats(self):
        """按来源（主机 / 各台电脑 / 手机）汇总销售数据。"""
        srv = getattr(self.app, "lan_server", None)
        if srv is None or not srv.running:
            return
        win = tk.Toplevel(self)
        win.title("销售统计（按设备）")
        win.configure(bg=CLR_BG)
        center_window(win, 560, 380)
        win.transient(self.winfo_toplevel())
        win.grab_set()
        apply_window_icon(win)

        top = tk.Frame(win, bg=CLR_BG)
        top.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(top, text="统计范围", bg=CLR_BG, fg=CLR_MUTED,
                 font=(self.fam, 9)).pack(side="left")
        var_days = tk.StringVar(value="全部")
        box = ttk.Combobox(top, textvariable=var_days, state="readonly",
                           width=10, values=("今天", "近7天", "近30天", "全部"))
        box.pack(side="left", padx=(6, 0))
        lbl_total = tk.Label(win, text="", bg=CLR_BG, fg=CLR_TEXT,
                             font=(self.fam, 10, "bold"), anchor="w",
                             justify="left")
        lbl_total.pack(fill="x", padx=14, pady=(2, 4))

        wrap = tk.Frame(win, bg=CLR_BG, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        cols = ("src", "count", "qty", "amount", "cost", "profit")
        tv = ttk.Treeview(wrap, columns=cols, show="headings")
        for key, title, w in (("src", "来源设备", 170), ("count", "笔数", 60),
                              ("qty", "件数", 60), ("amount", "销售额", 90),
                              ("cost", "成本", 80), ("profit", "毛利", 80)):
            tv.heading(key, text=title)
            tv.column(key, width=w, anchor="center")
        tv.pack(fill="both", expand=True)

        DAYS = {"今天": 1, "近7天": 7, "近30天": 30, "全部": 0}

        def fill():
            d = DAYS.get(var_days.get(), 0)
            data = self.app.lan_sales_stats(d)
            tv.delete(*tv.get_children())
            t = data.get("total") or {}
            lbl_total.configure(
                text="合计：销售 %d 笔 / %d 件 · 销售额 ¥%.2f · 毛利 ¥%.2f"
                     % (t.get("count") or 0, t.get("qty") or 0,
                        t.get("amount") or 0.0, t.get("profit") or 0.0))
            rows = data.get("rows") or []
            if not rows:
                tv.insert("", "end", values=("暂无销售记录", "", "", "", "", ""))
                return
            for r in rows:
                tv.insert("", "end", values=(
                    r.get("src") or "未知来源", r.get("count") or 0,
                    r.get("qty") or 0,
                    "%.2f" % (r.get("amount") or 0.0),
                    "%.2f" % (r.get("cost") or 0.0),
                    "%.2f" % (r.get("profit") or 0.0)))

        box.bind("<<ComboboxSelected>>", lambda _e: fill())
        fill()
        # 弹窗打开期间主机端继续卖出 → 3 秒自动刷新
        aid = [None]

        def tick():
            if not win.winfo_exists():
                return
            try:
                fill()
            except Exception:
                pass
            aid[0] = win.after(3000, tick)

        tick()
        win.bind("<Escape>", lambda _e: win.destroy())

    def show_access_log(self):
        """查看局域网访问日志（只读，保留 180 天）。

        只记录时间 / 来源 IP / 接口 / 结果，不记录型号、买家、金额等业务内容 ——
        日志本身不该变成第二份个人信息库。
        """
        srv = getattr(self.app, "lan_server", None)
        log = srv.access_log() if srv is not None else None
        win = tk.Toplevel(self)
        win.title("局域网访问日志")
        win.configure(bg=CLR_BG)
        win.transient(self)
        apply_window_icon(win)
        tk.Label(win,
                 text="记录时间 / 来源地址 / 接口 / 结果，保留 180 天；不含型号、买家等业务内容。",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 9)).pack(
            anchor="w", padx=16, pady=(14, 6))
        wrap = tk.Frame(win, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=16)
        txt = tk.Text(wrap, height=16, width=90, bg=CLR_CARD, fg=CLR_TEXT,
                      font=(self.fam, 9), relief="flat", wrap="none")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        body = log.tail(400) if log is not None else ""
        if not body:
            body = ("暂无访问日志。\n\n"
                    "开启共享、并有电脑或手机访问后，这里会记录：\n"
                    "时间、来源 IP、接口、结果。日志按天分文件保存在数据目录 logs/ 下，\n"
                    "保留 180 天后自动清除。")
        txt.insert("1.0", body)
        txt.configure(state="disabled")
        row = tk.Frame(win, bg=CLR_BG)
        row.pack(fill="x", padx=16, pady=10)
        n = len(log.files()) if log is not None else 0
        tk.Label(row, text=("共 %d 个日志文件" % n) if n else "",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 8)).pack(side="left")
        ttk.Button(row, text="关闭", width=9,
                   command=win.destroy).pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())
        center_window(win, self, size=(700, 520))

    def manage_blocked(self):
        win = tk.Toplevel(self)
        win.title("黑名单管理")
        win.configure(bg=CLR_BG)
        win.transient(self)
        win.resizable(False, False)
        apply_window_icon(win)
        win.grab_set()
        tk.Label(win, text="黑名单里的设备（电脑 / 手机）无法连接本机共享（连接码正确也不行）。",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 9)).pack(
            anchor="w", padx=16, pady=(14, 6))
        cols = ("ip", "name")
        tv = ttk.Treeview(win, columns=cols, show="headings", height=8)
        for key, title, w in (("ip", "地址", 150), ("name", "设备", 180)):
            tv.heading(key, text=title)
            tv.column(key, width=w, anchor="center")
        tv.pack(fill="both", expand=True, padx=16)

        def fill():
            tv.delete(*tv.get_children())
            for b in self.app.lan_blocked():
                tv.insert("", "end", iid=b["ip"],
                          values=(b["ip"], b.get("name") or "未知电脑"))

        fill()
        rowb = tk.Frame(win, bg=CLR_BG)
        rowb.pack(fill="x", padx=16, pady=10)

        def remove_sel():
            sel = tv.selection()
            if not sel:
                messagebox.showinfo("移出黑名单", "请先在列表里选中一台设备。",
                                    parent=win)
                return
            self.app.lan_unblock(sel[0])
            fill()
            self.refresh()

        ttk.Button(rowb, text="移出黑名单", width=11,
                   command=remove_sel).pack(side="left")
        ttk.Button(rowb, text="关闭", width=9,
                   command=win.destroy).pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())
        center_window(win, self, size=(420, 360))

    # -------- 客户端
    def _fields(self):
        host = self.var_host.get().strip()
        try:
            port = int(self.var_cport.get().strip() or DEFAULT_PORT)
        except ValueError:
            return None, "端口请填数字"
        code = self.var_ccode.get().strip()
        if not host:
            return None, "请填写主机地址（如 192.168.1.10）"
        if not code:
            return None, "请填写主机上显示的连接码"
        return (host, port, code), ""

    def _async(self, fn, done):
        box = {}

        def work():
            try:
                box["value"] = fn()
            except Exception as e:
                box["error"] = e
            box["done"] = True
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if box.get("done"):
                done(box)
            else:
                try:
                    self.after(120, poll)
                except tk.TclError:
                    pass
        self.after(120, poll)

    # -------- 进度条
    def _start_progress(self):
        """连接/测试期间显示流动进度条（探测在后台线程，界面保持响应）。"""
        try:
            self.pb.pack(fill="x", padx=14, pady=(0, 2), before=self.lbl_cli_msg)
            self.pb.start(14)
        except Exception:
            pass

    def _stop_progress(self):
        try:
            self.pb.stop()
            self.pb.pack_forget()
        except Exception:
            pass

    def _probe_async(self, f, busy_msg, done):
        """后台探测主机（超时 8 秒），期间锁按钮 + 显示进度条。"""
        if self._conn_busy:
            return
        self._conn_busy = True
        self.btn_conn.configure(state="disabled")
        self.btn_test.configure(state="disabled")
        self.lbl_cli_msg.configure(text=busy_msg, fg=CLR_MUTED)
        self._start_progress()
        from .remote import RemoteStore

        def go():
            rs = RemoteStore(f[0], f[1], f[2], self.app.lan_cfg.get("client_id") or "",
                             self.app.lan_cfg.get("client_name") or "", timeout=8)
            rs.ping()
            return rs

        def finish(box):
            self._conn_busy = False
            self._stop_progress()
            self.btn_conn.configure(state="normal")
            self.btn_test.configure(state="normal")
            done(box)
        self._async(go, finish)

    def _hist_entries(self):
        return [h for h in (self.app.lan_cfg.get("history") or [])
                if isinstance(h, dict) and str(h.get("host") or "")]

    def refresh_hist(self):
        """刷新「历史连接」下拉（最近连过的排最前）。"""
        import time as _t
        ents = self._hist_entries()
        vals = []
        for e in ents:
            try:
                when = _t.strftime("%m-%d %H:%M",
                                   _t.localtime(float(e.get("time") or 0)))
            except Exception:
                when = ""
            vals.append("%s:%s · 上次 %s" % (e.get("host"), e.get("port"), when))
        self.cb_hist["values"] = vals
        if vals:
            try:
                self.cb_hist.current(0)
                return
            except Exception:
                pass
        self.cb_hist.set("（暂无，连接成功后自动记录）")

    def _pick_history(self, event=None):
        idx = self.cb_hist.current()
        ents = self._hist_entries()
        if not (0 <= idx < len(ents)):
            return
        e = ents[idx]
        self.var_host.set(str(e.get("host") or ""))
        self.var_cport.set(str(e.get("port") or DEFAULT_PORT))
        self.var_ccode.set(str(e.get("code") or ""))
        self.lbl_cli_msg.configure(
            text="已填入历史连接 %s:%s，点「连接」即可（拿不准可先「测试连接」）。"
                 % (e.get("host"), e.get("port")), fg=CLR_MUTED)

    def clear_history(self):
        if not messagebox.askyesno("清空历史连接",
                                   "确定清空全部历史连接记录吗？\n\n"
                                   "（不影响当前连接）", parent=self):
            return
        self.app.lan_cfg["history"] = []
        self.app._save_lan_cfg()
        self.refresh_hist()

    def test_conn(self):
        f, err = self._fields()
        if err:
            self.lbl_cli_msg.configure(text="⚠ " + err, fg=CLR_DANGER)
            return

        def done(box):
            if "error" in box:
                self.lbl_cli_msg.configure(text="⚠ %s" % box["error"], fg=CLR_DANGER)
                return
            info = (box.get("value").last_ping if hasattr(box.get("value"),
                                                           "last_ping")
                    else (box.get("value") or {}))
            self.lbl_cli_msg.configure(
                text="连接成功：主机版本 %s · 仓库「%s」 · %s"
                     % (info.get("version"), info.get("warehouse") or "—",
                        "可录入" if info.get("can_write") else "只读（可在主机上授权）"),
                fg=CLR_OK)
        self._probe_async(f, "正在连接 %s:%s …" % (f[0], f[1]), done)

    def connect(self):
        f, err = self._fields()
        if err:
            self.lbl_cli_msg.configure(text="⚠ " + err, fg=CLR_DANGER)
            return
        if self.app.lan_mode == "host":
            # 主机 → 客户端：会停掉对别人的共享，先确认
            n = len(self.app.lan_status()["clients"])
            if not messagebox.askyesno(
                    "切换成客户端",
                    "本机正在作为主机共享%s。\n\n"
                    "连接其他主机会先停止本机共享，已连上的电脑会断开。\n\n"
                    "确定切换成客户端吗？" % ("（当前 %d 台电脑连着）" % n if n else ""),
                    parent=self, icon="warning"):
                return

        def done(box):
            if "error" in box:
                # 探测失败：进度条已收起，给出明确错误，界面不会卡
                self.lbl_cli_msg.configure(text="⚠ %s" % box["error"], fg=CLR_DANGER)
                return
            rs = box["value"]
            # 探测通过，读取主机数据期间继续显示进度条
            self.lbl_cli_msg.configure(text="已连通，正在读取主机数据 …", fg=CLR_MUTED)
            self._start_progress()
            try:
                ok, msg = self.app.connect_lan(f[0], f[1], f[2], probe=rs)
            finally:
                self._stop_progress()
            self.refresh()
            self.lbl_cli_msg.configure(
                text=("已连接：%s" % msg) if ok else ("⚠ %s" % msg),
                fg=CLR_OK if ok else CLR_DANGER)
        self._probe_async(f, "正在连接主机 %s:%s …（最长约 8 秒）" % (f[0], f[1]), done)

    def disconnect(self):
        ok, msg = self.app.disconnect_lan()
        self.refresh()
        self.lbl_cli_msg.configure(text=msg, fg=CLR_MUTED)

    def ask_write(self):
        self.app.ask_write_permission()
        self.refresh()

    def _cleanup(self):
        """临时二维码文件清理（宿主窗口关闭时应显式调用）。"""
        try:
            if self._qr_path and os.path.exists(self._qr_path):
                os.remove(self._qr_path)
        except Exception:
            pass

    def destroy(self):
        self._cleanup()
        try:
            if getattr(self.app, "lan_dlg", None) is self:
                self.app.lan_dlg = None
        except Exception:
            pass
        tk.Frame.destroy(self)


class LanDialog(tk.Toplevel):
    """独立窗口版局域网共享（旧入口 / 测试探针兼容）：内容即 LanPanel。"""

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.fam = app.fam
        self.title("局域网共享")
        self.configure(bg=CLR_BG)
        self.transient(master)
        apply_window_icon(self)
        self.resizable(False, False)
        self.panel = LanPanel(self, app, standalone=True)
        self.panel.pack(fill="both", expand=True)
        # 窗口高度按实际内容计算（头部 + 卡片区 + 底部），1080p 上一屏显示完整；
        # 1366×768 笔记本上被屏幕限制时内容区自动出现滚动条，不会裁掉「关闭」按钮
        # 先隐藏再量尺寸：update_idletasks 会把未映射窗口按默认位置（左上角）显示
        self.withdraw()
        self.update_idletasks()
        need = (self.panel.body.winfo_reqheight()
                + self.panel._head.winfo_reqheight()
                + self.panel._foot.winfo_reqheight() + 24)
        center_window(self, master, size=(760, max(760, need)), force=True)
        self.bind("<Escape>", lambda e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        app.lan_dlg = self
        self.panel.refresh()

    def __getattr__(self, name):
        """透传面板属性（btn_host / var_port / tree / ptree …），
        让既有测试与探针的 dlg.xxx 用法零改动。"""
        if name.startswith("panel") or name in ("app", "fam"):
            raise AttributeError(name)
        try:
            return object.__getattribute__(self, "panel").__getattribute__(name)
        except AttributeError:
            raise AttributeError(
                "'LanDialog' object has no attribute %r" % name) from None

    def refresh(self):
        self.panel.refresh()

    def destroy(self):
        try:
            if getattr(self.app, "lan_dlg", None) is self:
                self.app.lan_dlg = None
        except Exception:
            pass
        self.panel._cleanup()
        super().destroy()
