# -*- coding: utf-8 -*-
"""ttk 主题：现代化浅色配色与控件样式。"""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from .constants import *          # noqa: F401,F403 —— CLR_* 全量（随调色板切换）
from .constants import FONT_FALLBACK


class RowHover:
    """鼠标划过整行高亮（Treeview 没有 hover 概念，用 tag 现挂现摘）。

    - 划过数据行 → 给该行追加 "hover" tag（保留原有斑马纹/下架/低库存 tag）
    - 表头、空白处、窗口外 → 不挂
    - 离开表格延迟 20ms 按鼠标真实位置判定（贴片之间移动会连环触发 Leave）
    - 滚动/重排后调用 sync()/reset() 跟上

    用法：
        self.hover = RowHover(self.tree, self.root)
        self.hover.on_change = self._on_hover_change   # 可选，行变化时通知
        self.hover.sync()   # 滚动后
        self.hover.reset()  # 行全部重建后
    """
    TAG = "hover"

    def __init__(self, tree, root, bg=None, edge=None):
        # 默认色不能写成参数默认值（导入时绑死，热切换主题后仍是旧色），
        # 必须在调用时再取一次模块全局（apply_palette 会同步这些副本）
        bg = bg or CLR_HOVER_BG
        edge = edge or CLR_HOVER_EDGE
        self.tree = tree
        self.root = root
        self.bg = bg
        self.edge = edge
        self.row = None            # 当前划过的行 iid
        self.on_change = None      # fn(old, new)
        self._job = None
        # 注意：Treeview 的 tag 优先级是「先创建的胜」，所以 RowHover 要在
        # 其他 tag（斑马纹/下架灰/低库存橙）之前创建，hover 才盖得住它们
        tree.tag_configure(self.TAG, background=bg)
        # 鼠标直接"跳"进控件时不产生 Motion（只有 Enter），所以两个都要挂
        tree.bind("<Motion>", self._on_motion, add="+")
        tree.bind("<Enter>", self._on_motion, add="+")
        tree.bind("<Leave>", self._on_leave, add="+")

    # ------------------------------------------------ 内部
    def row_at(self, x_root, y_root):
        """屏幕坐标 → 鼠标下方的数据行 iid（不在数据行上返回 None）。"""
        t = self.tree
        try:
            x = x_root - t.winfo_rootx()
            y = y_root - t.winfo_rooty()
            if x < 0 or y < 0 or x >= t.winfo_width() or y >= t.winfo_height():
                return None
            if t.identify_region(x, y) != "cell":
                return None            # 表头 / 空白处不高亮
            iid = t.identify_row(y)
        except Exception:
            return None
        return str(iid) if iid else None

    def _on_motion(self, event):
        self.set(self.row_at(event.x_root, event.y_root))

    def _on_leave(self, event=None):
        if self._job is not None:
            return
        try:
            self._job = self.root.after(20, self._after_leave)
        except Exception:
            self._job = None

    def _after_leave(self):
        self._job = None
        self.sync()

    # ------------------------------------------------ 对外
    def set(self, iid):
        """切换高亮行（保留行上原有的 tag）。"""
        if iid == self.row:
            return
        old, self.row = self.row, iid
        for r in (old, iid):
            if not r:
                continue
            try:
                if not self.tree.exists(r):
                    continue
                tags = [t for t in self.tree.item(r, "tags") if t != self.TAG]
                if r == iid:
                    tags.append(self.TAG)
                self.tree.item(r, tags=tuple(tags))
            except Exception:
                pass
        if self.on_change:
            try:
                self.on_change(old, iid)
            except Exception:
                pass

    def sync(self):
        """按鼠标当前真实位置重新认行（滚动/离开后行位置变了）。"""
        self._cancel_job()
        try:
            px, py = self.root.winfo_pointerxy()
        except Exception:
            return
        self.set(self.row_at(px, py))

    def reset(self):
        """行全部重建后调用：旧行 iid 作废，只清状态不动 tag。"""
        self._cancel_job()
        self.row = None

    def _cancel_job(self):
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
            self._job = None


def pick_font(root):
    fams = set(tkfont.families(root))
    for f in FONT_FALLBACK:
        if f in fams:
            return f
    return "TkDefaultFont"


# 圆角九宫格贴片用的 PhotoImage 必须由模块级列表持有，否则被 GC 后圆角消失
_ROUND_IMAGES = []


def _apply_round_style(root, style, scale):
    """给 ttk 按钮/输入框套圆角贴片（clam 主题）。

    重要实测（tools/_probe_corner_fill.py）：ttk 的 image element 会忽略
    PNG 的 alpha 通道，把四角透明区填成实色 → 纯透明圆角贴图失效。
    因此贴图改为「不透明」：四角直接填父容器背景色（CLR_CARD），圆角
    效果由颜色拼接形成，不依赖 alpha。控件必须放在 CLR_CARD 底色的容器
    上（卡片/弹窗/工具栏均是）。
    每次 apply_theme（含主题热切换重建 root）都会创建全新 Style，element 不冲突。
    """
    import base64
    import io
    from PIL import Image, ImageDraw
    f = float(scale or 1.0)
    rad = max(4, int(round(6 * f)))        # 圆角半径随缩放
    sz = rad * 2 + 4                        # 贴图正方形边长
    bd = rad                                # 九宫格不拉伸边距
    parent = CLR_CARD                       # 四角填充＝父容器底色

    def elem(name, normal, active=None, pressed=None, disabled=None,
             outline=None, focus_outline=None, thin=False):
        # thin：输入框专用小贴图——ttk image element 的请求高度 = 贴图边长
        # + 2×border，同一套贴图会把输入框撑得比按钮还高，故单独缩小
        sz2, bd2 = (sz - 2, bd - 1) if thin else (sz, bd)

        def mk(fill, outline_):
            ss = 4                          # 超采样抗锯齿
            W, H = sz2 * ss, sz2 * ss
            im = Image.new("RGB", (W, H), parent)
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([0, 0, W - 1, H - 1],
                                radius=(rad - 1 if thin else rad) * ss,
                                fill=fill,
                                outline=outline_, width=ss if outline_ else 0)
            im = im.resize((sz2, sz2), Image.LANCZOS)   # 必须缩回 sz2：否则
            # 圆角半径是 rad*ss，九宫格 border 只切到弧线一小段，弧线被拉伸
            buf = io.BytesIO()
            im.save(buf, "PNG")
            ph = tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode(
                "ascii"), master=root)
            _ROUND_IMAGES.append(ph)        # 持有引用防 GC
            return ph

        spec = [name, "image", mk(normal, outline)]
        if active is not None:
            spec += [("active", mk(active, outline))]
        if pressed is not None:
            spec += [("pressed", mk(pressed, outline))]
        if disabled is not None:
            spec += [("disabled", mk(disabled, outline))]
        if focus_outline is not None:
            spec += [("focus", mk(normal, focus_outline))]
        try:
            style.element_create(*spec, border=bd2, sticky="nsew")
        except tk.TclError:
            pass

    def btn_layout(sname, ename):
        style.layout(sname, [
            (ename, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})
                ]})
            ]})
        ])

    # ---- 按钮：保留原配色的圆角版（描边画进贴图） ----
    elem("RndAccent.button", CLR_ACCENT, "#3B76F0", CLR_ACCENT_DK, "#A9C1F2")
    btn_layout("Accent.TButton", "RndAccent.button")
    elem("RndDefault.button", CLR_CARD, CLR_TAB_HV, CLR_HEADER_HV, CLR_CARD,
         outline=CLR_BORDER)
    btn_layout("TButton", "RndDefault.button")
    elem("RndGhost.button", CLR_CARD, CLR_ACCENT_LT, CLR_ACCENT_LT, CLR_CARD)
    btn_layout("Ghost.TButton", "RndGhost.button")
    elem("RndDanger.button", CLR_CARD, CLR_HOVER_BG, CLR_ROW_ALT, CLR_CARD,
         outline=CLR_DANGER)
    btn_layout("Danger.TButton", "RndDanger.button")
    elem("RndOk.button", CLR_CARD, CLR_HOVER_BG, CLR_ROW_ALT, CLR_CARD,
         outline=CLR_OK)
    btn_layout("Ok.TButton", "RndOk.button")
    elem("RndLink.button", CLR_CARD, CLR_ACCENT_LT, CLR_ACCENT_LT, CLR_CARD)
    btn_layout("Link.TButton", "RndLink.button")

    # ---- 输入框：描边 1px，聚焦变品牌蓝 ----
    elem("RndEntry.field", CLR_INPUT, outline=CLR_BORDER,
         focus_outline=CLR_ACCENT, thin=True)
    style.layout("TEntry", [
        ("RndEntry.field", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [
                ("Entry.textarea", {"sticky": "nsew"})
            ]})
        ]})
    ])
    # 地址展示框（设计稿 .addr：浅灰底圆角，只读展示本机地址 / 手机地址）
    elem("RndAddr.field", CLR_BG, outline=CLR_BORDER, thin=True)
    style.layout("Addr.TEntry", [
        ("RndAddr.field", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [
                ("Entry.textarea", {"sticky": "nsew"})
            ]})
        ]})
    ])
    # 占位符输入框：与 TEntry 同布局，仅文字变灰（ttk 样式名层级继承，
    # "Ph.TEntry" 自动继承 "TEntry" 的配置，这里只显式拷贝布局兜底）
    try:
        style.layout("Ph.TEntry", style.layout("TEntry"))
    except tk.TclError:
        pass

    # ---- 单选/复选指示器：设计稿样式（蓝色圆点 / 蓝底白勾） ----
    # 同按钮贴图的道理：不依赖 PNG alpha，四角直接填父容器底色。
    def _mk_photo(im):
        buf = io.BytesIO()
        im.save(buf, "PNG")
        ph = tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode(
            "ascii"), master=root)
        _ROUND_IMAGES.append(ph)
        return ph

    isz = max(13, int(round(15 * f)))
    iss = 4
    IW = isz * iss

    def _ind_img(kind, state, parent_bg):
        im = Image.new("RGB", (IW, IW), parent_bg)
        d = ImageDraw.Draw(im)
        if kind == "radio":
            if state == "on":
                d.ellipse([1, 1, IW - 2, IW - 2], fill=CLR_ACCENT)
                c = IW / 2.0
                r = IW * 0.17
                d.ellipse([c - r, c - r, c + r, c + r], fill="#FFFFFF")
            else:
                oc = CLR_MUTED if state == "hover" else CLR_BORDER
                d.ellipse([1, 1, IW - 2, IW - 2], fill=CLR_INPUT,
                          outline=oc, width=iss)
        else:
            rr = IW * 0.26
            if state == "on":
                d.rounded_rectangle([1, 1, IW - 2, IW - 2], radius=rr,
                                    fill=CLR_ACCENT)
                lw = max(2, int(IW * 0.11))
                d.line([(IW * 0.24, IW * 0.52), (IW * 0.42, IW * 0.70),
                        (IW * 0.77, IW * 0.30)],
                       fill="#FFFFFF", width=lw, joint="curve")
            else:
                oc = CLR_MUTED if state == "hover" else CLR_BORDER
                d.rounded_rectangle([1, 1, IW - 2, IW - 2], radius=rr,
                                    fill=CLR_INPUT, outline=oc, width=iss)
        return _mk_photo(im.resize((isz, isz), Image.LANCZOS))

    def ind_elem(name, kind, parent_bg):
        on = _ind_img(kind, "on", parent_bg)
        hv = _ind_img(kind, "hover", parent_bg)
        off = _ind_img(kind, "off", parent_bg)
        try:
            # 注意：ttk image 元素的 stateSpec 按“最具体匹配”取图，
            # hover+selected 同时成立时 ("hover",) 与 ("selected",) 权重
            # 相同会平局误选，必须显式给出组合态且放在前面。
            style.element_create(
                name, "image",
                off,
                ("hover selected", on),
                ("pressed selected", on),
                ("disabled selected", on),
                ("selected", on),
                ("hover", hv),
                ("pressed", hv),
                ("disabled", off),
                sticky="")
        except tk.TclError:
            pass

    def swap_indicator(style_name, ename, suffix=".indicator"):
        """把 clam 布局里的 *.indicator 换成自定义图片元素，其余结构不动。

        layout 节点形如 (元素名, opts)，opts["children"] 是下层节点列表。
        """
        try:
            lay = style.layout(style_name)
        except tk.TclError:
            return

        def fix(node):
            # 单个节点：(元素名, opts)
            if (isinstance(node, (list, tuple)) and len(node) == 2
                    and isinstance(node[0], str)):
                name, opts = node
                if name.endswith(suffix):
                    name = ename
                if isinstance(opts, dict) and opts.get("children"):
                    opts = dict(opts)
                    opts["children"] = [fix(c) for c in opts["children"]]
                return (name, opts)
            # 节点列表
            if isinstance(node, (list, tuple)):
                return [fix(x) for x in node]
            return node

        style.layout(style_name, fix(lay))

    ind_elem("RndRadioC.ind", "radio", CLR_CARD)
    ind_elem("RndCheckC.ind", "check", CLR_CARD)
    ind_elem("RndRadioB.ind", "radio", CLR_BG)
    ind_elem("RndCheckB.ind", "check", CLR_BG)
    swap_indicator("Card.TRadiobutton", "RndRadioC.ind")
    swap_indicator("Card.TCheckbutton", "RndCheckC.ind")
    swap_indicator("TRadiobutton", "RndRadioB.ind")
    swap_indicator("TCheckbutton", "RndCheckB.ind")

    # ---- 下拉箭头：小灰色尖角（设计稿样式） ----
    # 只换 downarrow 箭头元素、不动 field 布局——之前实测整换 field 会让
    # readonly Combobox 值文字变空白，箭头替换没有这个坑。
    asz = max(11, int(round(13 * f)))
    aW = asz * iss

    def _arrow_img(state):
        im = Image.new("RGB", (aW, aW), CLR_INPUT)
        d = ImageDraw.Draw(im)
        col = CLR_TEXT if state in ("pressed", "active") else CLR_MUTED
        ym = aW * 0.47
        d.line([(aW * 0.22, ym - aW * 0.10),
                (aW / 2.0, ym + aW * 0.10),
                (aW * 0.78, ym - aW * 0.10)],
               fill=col, width=max(2, int(aW * 0.10)), joint="curve")
        return _mk_photo(im.resize((asz, asz), Image.LANCZOS))

    try:
        style.element_create("RndCombo.arrow", "image", _arrow_img("normal"),
                             ("active", _arrow_img("active")),
                             ("pressed", _arrow_img("pressed")), sticky="")
        # 设计稿 sel-ct：白底 1px 浅边 7px 圆角、聚焦不变色。field 换成
        # 圆角贴图（readonly+focus 下值显示正常，探针 tools/_probe_combo_field.py
        # 实测——旧「readonly 空白」实为 fg 映射问题，已由 foreground map 修复）。
        # 箭头同时挪进 field 右缘（clam 原布局箭头是框外独立元素）。
        elem("RndCombo.fld", CLR_INPUT, disabled=CLR_BORDER_LT,
             outline=CLR_BORDER)
        style.layout("TCombobox", [
            ("RndCombo.fld", {"sticky": "nswe", "children": [
                ("Combobox.padding", {"sticky": "nswe", "children": [
                    ("RndCombo.arrow", {"side": "right", "sticky": ""}),
                    ("Combobox.textarea", {"sticky": "nswe"}),
                ]}),
            ]}),
        ])
    except tk.TclError:
        pass

    # ---- 键盘焦点虚线框去掉：点选后 Tk 会绕着文字画一圈虚线
    # （*.focus 元素），设计稿没有这种虚线。把 focus 元素换成不
    # 画东西的 padding 元素即可（children 结构原样保留）。
    def drop_focus_ring(style_name, focus_name, padding_name):
        try:
            lay = style.layout(style_name)
        except tk.TclError:
            return

        def fix(node):
            if (isinstance(node, (list, tuple)) and len(node) == 2
                    and isinstance(node[0], str)):
                name, opts = node
                if name == focus_name:
                    name = padding_name
                if isinstance(opts, dict) and opts.get("children"):
                    opts = dict(opts)
                    opts["children"] = [fix(c) for c in opts["children"]]
                return (name, opts)
            if isinstance(node, (list, tuple)):
                return [fix(x) for x in node]
            return node

        style.layout(style_name, fix(lay))

    for _sname in ("TRadiobutton", "Card.TRadiobutton"):
        drop_focus_ring(_sname, "Radiobutton.focus", "Radiobutton.padding")
    for _sname in ("TCheckbutton", "Card.TCheckbutton"):
        drop_focus_ring(_sname, "Checkbutton.focus", "Checkbutton.padding")


def apply_theme(root, scale=1.0):
    """应用全局主题，返回选中的字体族名。

    scale：界面缩放系数（高 DPI 笔记本 1.25 / 1.5）。
    字号用「点」会自动跟随 DPI，而行高、内边距这些像素值必须手动按比例放大，
    否则 150% 缩放下行高不够、文字会被裁掉。
    """
    fam = pick_font(root)
    root.configure(bg=CLR_BG)

    def s(v):
        return int(round(float(v) * float(scale or 1.0)))

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=fam, size=10)
        except Exception:
            pass
    try:
        tkfont.nametofont("TkFixedFont").configure(size=10)
    except Exception:
        pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    def cfg(name, **kw):
        style.configure(name, **kw)

    base = dict(font=(fam, 10), background=CLR_BG, foreground=CLR_TEXT)

    cfg(".", **base)
    cfg("TFrame", background=CLR_BG)
    cfg("Card.TFrame", background=CLR_CARD)
    cfg("Toolbar.TFrame", background=CLR_CARD)
    cfg("Side.TFrame", background=CLR_CARD)
    cfg("Status.TFrame", background=CLR_CARD)

    cfg("TLabel", background=CLR_BG, foreground=CLR_TEXT, font=(fam, 10))
    cfg("Card.TLabel", background=CLR_CARD, foreground=CLR_TEXT)
    cfg("Muted.TLabel", background=CLR_CARD, foreground=CLR_MUTED, font=(fam, 9))
    cfg("SideMuted.TLabel", background=CLR_CARD, foreground=CLR_MUTED, font=(fam, 9))
    cfg("SideTitle.TLabel", background=CLR_CARD, foreground=CLR_TEXT, font=(fam, 10, "bold"))
    cfg("KpiTitle.TLabel", background=CLR_CARD, foreground=CLR_MUTED, font=(fam, 9))
    cfg("KpiValue.TLabel", background=CLR_CARD, foreground=CLR_TEXT, font=(fam, 19, "bold"))
    cfg("KpiSub.TLabel", background=CLR_CARD, foreground=CLR_MUTED, font=(fam, 8))

    # ---- 按钮 ----
    cfg("TButton", padding=(s(9), s(3)), font=(fam, 9), relief="flat",
        background=CLR_CARD, foreground=CLR_TEXT, borderwidth=1)
    style.map("TButton",
              background=[("pressed", CLR_HEADER_HV), ("active", CLR_TAB_HV)],
              bordercolor=[("!disabled", CLR_BORDER)])

    cfg("Accent.TButton", padding=(s(11), s(3)), font=(fam, 9, "bold"),
        background=CLR_ACCENT, foreground="#FFFFFF", borderwidth=0)
    style.map("Accent.TButton",
              background=[("pressed", CLR_ACCENT_DK), ("active", "#3B76F0"),
                          ("disabled", "#A9C1F2")],
              foreground=[("disabled", "#F3F6FF")])

    cfg("Ghost.TButton", padding=(s(8), s(3)), font=(fam, 9),
        background=CLR_CARD, foreground=CLR_ACCENT, borderwidth=0)
    style.map("Ghost.TButton",
              background=[("pressed", CLR_ACCENT_LT), ("active", CLR_ACCENT_LT)],
              foreground=[("disabled", "#9DB5E8")])

    cfg("Danger.TButton", padding=(s(9), s(3)), font=(fam, 9),
        background=CLR_CARD, foreground=CLR_DANGER, borderwidth=1)
    style.map("Danger.TButton",
              background=[("pressed", CLR_HOVER_BG), ("active", CLR_ROW_ALT)],
              bordercolor=[("!disabled", CLR_DANGER)])

    cfg("Ok.TButton", padding=(s(9), s(3)), font=(fam, 9),
        background=CLR_CARD, foreground=CLR_OK, borderwidth=1)
    style.map("Ok.TButton",
              background=[("pressed", CLR_HOVER_BG), ("active", CLR_ROW_ALT)],
              bordercolor=[("!disabled", CLR_OK)])

    cfg("Link.TButton", padding=(s(4), s(2)), font=(fam, 9), background=CLR_CARD,
        foreground=CLR_ACCENT, borderwidth=0)
    style.map("Link.TButton", background=[("active", CLR_ACCENT_LT)])

    # ---- 输入控件 ----
    cfg("TEntry", padding=(s(5), s(1)), fieldbackground=CLR_INPUT, foreground=CLR_TEXT,
        bordercolor=CLR_BORDER, lightcolor=CLR_BORDER, darkcolor=CLR_BORDER,
        insertcolor=CLR_ACCENT)
    style.map("TEntry", bordercolor=[("focus", CLR_ACCENT)])
    cfg("Ph.TEntry", foreground=CLR_MUTED)

    cfg("TCombobox", padding=(s(6), s(1)), fieldbackground=CLR_INPUT, background=CLR_INPUT,
        foreground=CLR_TEXT, arrowcolor=CLR_MUTED, bordercolor=CLR_BORDER,
        lightcolor=CLR_BORDER, darkcolor=CLR_BORDER)
    style.map("TCombobox",
              fieldbackground=[("readonly", CLR_INPUT), ("disabled", CLR_BORDER_LT)],
              # clam 主题默认给 readonly+focus 状态的 fg 是白色：弹层关闭
              # 不选择时焦点留在下拉框上，就会「白字白底变空白」——
              # 显式映射回正常文字色
              foreground=[("readonly", CLR_TEXT)])
    root.option_add("*TCombobox*Listbox.font", (fam, 10))
    root.option_add("*TCombobox*Listbox.background", CLR_INPUT)
    root.option_add("*TCombobox*Listbox.foreground", CLR_TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", CLR_ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

    cfg("TCheckbutton", background=CLR_BG, foreground=CLR_TEXT, font=(fam, 10))
    style.map("TCheckbutton", background=[("active", CLR_BG)],
              indicatorcolor=[("selected", CLR_ACCENT), ("!selected", CLR_CARD)])
    cfg("Card.TCheckbutton", background=CLR_CARD, foreground=CLR_TEXT, font=(fam, 10))
    style.map("Card.TCheckbutton", background=[("active", CLR_CARD)],
              indicatorcolor=[("selected", CLR_ACCENT), ("!selected", CLR_CARD)])
    cfg("Card.TRadiobutton", background=CLR_CARD, foreground=CLR_TEXT, font=(fam, 10))
    style.map("Card.TRadiobutton", background=[("active", CLR_CARD)],
              indicatorcolor=[("selected", CLR_ACCENT), ("!selected", CLR_CARD)])

    # v1.31 骨架：页签条整体隐藏——导航交给左侧 FunctionNav，Notebook 只当页面容器。
    # 页签由 ttk 核心用 TNotebook.Tab 元素绘制（不走 TNotebook 布局），
    # 所以要清空的是 Tab 元素的布局，而非 Notebook 本身
    cfg("TNotebook", background=CLR_BG, borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.layout("TNotebook.Tab", [])
    cfg("TNotebook.Tab", padding=(s(22), s(9)), font=(fam, 10), background=CLR_HEADER,
        foreground=CLR_MUTED, borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", CLR_CARD), ("active", CLR_TAB_HV)],
              foreground=[("selected", CLR_ACCENT), ("active", CLR_TEXT)],
              expand=[("selected", (0, 0, 0, 0))])

    # ---- 表格 ----
    cfg("Treeview", background=CLR_INPUT, fieldbackground=CLR_INPUT, foreground=CLR_TEXT,
        rowheight=s(30), font=(fam, 10), borderwidth=0)
    cfg("Treeview.Heading", background=CLR_HEADER, foreground=CLR_HEAD_FG,
        font=(fam, 10, "bold"), relief="flat", padding=(s(6), s(8)), borderwidth=0)
    style.map("Treeview.Heading",
              background=[("active", CLR_HEADER_HV)], relief=[("active", "flat")])
    style.map("Treeview",
              background=[("selected", CLR_SEL)],
              foreground=[("selected", CLR_TEXT)])
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    cfg("TSeparator", background=CLR_BORDER)
    cfg("TProgressbar", background=CLR_ACCENT, troughcolor=CLR_TROUGH,
        bordercolor=CLR_TROUGH, lightcolor=CLR_ACCENT, darkcolor=CLR_ACCENT, thickness=6)

    cfg("TPanedwindow", background=CLR_BG)
    cfg("Sash", sashthickness=6, gripcount=0, background=CLR_BG)

    # 滚动条
    for orient in ("Vertical", "Horizontal"):
        cfg("%s.TScrollbar" % orient, background=CLR_SB, troughcolor=CLR_SB_TR,
            bordercolor=CLR_SB_TR, arrowcolor=CLR_MUTED, relief="flat", borderwidth=0)
        style.map("%s.TScrollbar" % orient,
                  background=[("active", CLR_SB_HV), ("pressed", CLR_SB_PR)])

    cfg("TSpinbox", padding=s(4), fieldbackground=CLR_INPUT, bordercolor=CLR_BORDER,
        arrowcolor=CLR_MUTED)

    root.option_add("*Font", (fam, 10))
    root.option_add("*Menu.font", (fam, 10))
    root.option_add("*Menu.background", CLR_MENU_BG)
    root.option_add("*Menu.foreground", CLR_TEXT)
    root.option_add("*Menu.activeBackground", CLR_ACCENT)
    root.option_add("*Menu.activeForeground", "#FFFFFF")
    root.option_add("*Menu.borderWidth", 0)
    root.option_add("*Menu.relief", "solid")
    root.option_add("*Menu.activeBorderWidth", 0)
    root.option_add("*Menu.selectColor", CLR_INPUT)

    # 圆角九宫格贴片（按钮/输入框/下拉）——最后应用，覆盖 clam 默认直角元素
    try:
        _apply_round_style(root, style, scale)
    except Exception:
        pass                      # 圆角是纯视觉增强，失败也不能拖垮主题
    return fam


def dot_check(parent, text, variable, command=None, bg=None, fam=None, size=10):
    """圆点复选框：选中显示实心黑点 ●，未选中空心 ○。

    替代 ttk.Checkbutton 的「×」选中样式。点击切换 variable 并触发 command；
    variable 被程序修改时文字自动刷新（不触发 command）。返回 Label 控件。
    """
    bg = bg or CLR_BG
    dot_on, dot_off = "\u25CF", "\u25CB"   # ● ○
    lbl = tk.Label(parent, text=text, bg=bg, fg=CLR_MUTED,
                   font=(fam, size), cursor="hand2")

    def refresh(*_):
        on = bool(variable.get())
        lbl.configure(text=(dot_on if on else dot_off) + " " + text,
                      fg=CLR_TEXT if on else CLR_MUTED)

    def toggle(_e=None):
        variable.set(not variable.get())   # 触发 trace 自动刷新文字
        if command:
            command()

    variable.trace_add("write", refresh)
    lbl.bind("<Button-1>", toggle)
    refresh()
    return lbl


def style_menu(m, root=None):
    """给 Tk 原生 Menu 套主题配色（v1.47.0 深色模式）。

    Tk 原生菜单不跟 ttk 主题，默认永远是白底黑字——深色模式下极刺眼。
    这里在菜单创建后统一 configure 成当前调色板。颜色必须在调用时读模块
    全局（apply_palette 会同步副本），不能写成参数默认值。

    注意：有些平台（macOS）Menu 不支持 bg/fg 选项，用 try 兜住不报错。
    """
    try:
        m.configure(bg=CLR_MENU_BG, fg=CLR_TEXT,
                    activebackground=CLR_ACCENT, activeforeground="#FFFFFF",
                    selectcolor=CLR_ACCENT,
                    disabledforeground=CLR_MUTED,
                    bordercolor=CLR_BORDER,
                    font=(pick_font(root) if root is not None else
                          (FONT_FALLBACK, 10)))
    except tk.TclError:
        # 平台不支持某些选项时退而求其次，只设最通用的三项
        try:
            m.configure(bg=CLR_MENU_BG, fg=CLR_TEXT,
                        activebackground=CLR_ACCENT)
        except tk.TclError:
            pass
    return m


def make_menu(root, items):
    """构建右键菜单。items: [(label, command_or_None, 'sep')]"""
    m = tk.Menu(root, tearoff=0, font=(pick_font(root), 10))
    style_menu(m, root)
    for it in items:
        if it == "sep" or (isinstance(it, tuple) and it[0] == "sep"):
            m.add_separator()
            continue
        label, cmd = it[0], it[1]
        if cmd is None:
            m.add_command(label=label, state="disabled")
        else:
            m.add_command(label=label, command=cmd)
    return m


class CellHover:
    """鼠标划过单元格 → "文本选中"式高亮（蓝底白字贴片盖在该格上）。

    Treeview 的 tag 是行级的，没法只染一个格子；用同字号 Label 贴片模拟
    文本划选效果，配合 Ctrl+C / 右键复制使用。

    - 划到数据单元格 → 贴片盖上去（文字 = 该格内容）
    - 表头 / 空白 / 📷 指示列 / 空内容 → 不显示
    - 按住鼠标（框选 / 拖动）与点击后 350ms 冷却内不显示，避免贴片
      拦截第二次点击（双击开照片会被吞）
    - 滚动时隐藏（鼠标一动会重新出现）

    v1.27.5 关键修复：贴片是个 Label，一旦盖在指针下面，tree 的
    Motion/Enter/点击/右键/滚轮全会被它吃掉（实测症状：贴片不跟随、
    右键菜单失灵、Ctrl+C 失灵）。两个手段：
      1) 贴片收到的事件用 event_generate 原样转发生成到 tree 上，
         页面处理器照常工作（同 wm.app._bind_overlay_events 思路）；
      2) 指针在表格内时 150ms 轮询按真实指针位置刷新贴片，滚动条
         拖动 / 事件丢失后也能自动归位。
    """

    BG = "#3584E4"
    FG = "#FFFFFF"

    # 需要转发回 tree 的事件（指针类事件都带 x_root/y_root）
    _FWD = ("<Motion>", "<Enter>", "<Leave>", "<Button-1>", "<B1-Motion>",
            "<ButtonRelease-1>", "<Button-3>", "<MouseWheel>")

    def __init__(self, tree, style=None):
        self.tree = tree
        try:
            font = (style or ttk.Style()).lookup("Treeview", "font") or None
        except Exception:
            font = None
        self.lbl = tk.Label(tree, bg=self.BG, fg=self.FG, font=font,
                            anchor="w", padx=5, bd=0, highlightthickness=0)
        self.cell = None              # (row_iid, col_index) or None
        self._pressed = False
        self._cool = None
        tree.bind("<Motion>", self._on_motion, add="+")
        tree.bind("<Enter>", self._on_motion, add="+")
        tree.bind("<Leave>", lambda e: self.hide(), add="+")
        tree.bind("<Button-1>", self._on_press, add="+")
        tree.bind("<ButtonRelease-1>", self._on_release, add="+")
        tree.bind("<MouseWheel>", lambda e: self.hide(), add="+")
        # 贴片事件转发回 tree + 指针位置轮询兜底
        self._poll_job = None
        for seq in self._FWD:
            self.lbl.bind(seq, lambda e, s=seq: self._forward(s, e), add="+")
        self._ensure_poll()

    # ----------------------------------------------------------------
    def _forward(self, seq, e):
        """把贴片收到的事件在 tree 上原样再生成一次（坐标换算成相对 tree）。

        v1.45.2 关键修复：必须把 state（修饰键）一起转发——贴片盖住格子时
        Ctrl+点击 / Shift+点击 会被当成普通点击（extended 多选被冲掉）。
        Windows 下 Tk 把 <Control-Button-1> 映射成 <<ToggleSelection>>，
        Treeview 原生按 state 做 toggle / extend，所以带上 state 即可。
        """
        t = self.tree
        try:
            kw = {"x": int(e.x_root) - t.winfo_rootx(),
                  "y": int(e.y_root) - t.winfo_rooty(),
                  "rootx": int(e.x_root), "rooty": int(e.y_root),
                  "state": int(getattr(e, "state", 0) or 0)}
            d = int(getattr(e, "delta", 0) or 0)
            if d:
                kw["delta"] = d
            t.event_generate(seq, **kw)
        except Exception:
            pass
        return "break"

    def _ensure_poll(self):
        if self._poll_job is not None:
            return
        try:
            self._poll_job = self.tree.after(150, self._poll)
        except Exception:
            self._poll_job = None

    def _poll(self):
        """指针在表格内时按真实指针位置刷新贴片（不依赖事件是否可达）。"""
        self._poll_job = None
        t = self.tree
        try:
            if not t.winfo_exists():
                return
        except Exception:
            return
        try:
            px, py = t.winfo_pointerxy()
            x = px - t.winfo_rootx()
            y = py - t.winfo_rooty()
            inside = (0 <= x < t.winfo_width() and 0 <= y < t.winfo_height())
            if inside or self.cell:
                ev = type("Ev", (), {})()
                ev.x = x
                ev.y = y
                self._on_motion(ev)
                self._ensure_poll()      # 指针还在表格里：继续盯
            # 指针已离开且贴片已藏：停止轮询，等下次 Motion/Enter 重启
        except Exception:
            pass

    # ----------------------------------------------------------------
    def hide(self, _e=None):
        self.cell = None
        try:
            self.lbl.place_forget()
        except Exception:
            pass

    def _on_press(self, _e):
        self._pressed = True
        self.hide()

    def _on_release(self, _e):
        self._pressed = False
        if self._cool is not None:
            try:
                self.tree.after_cancel(self._cool)
            except Exception:
                pass
        try:
            self._cool = self.tree.after(350, lambda: setattr(self, "_cool", None))
        except Exception:
            self._cool = None

    def _on_motion(self, e):
        self._ensure_poll()
        if self._pressed or self._cool is not None:
            return
        t = self.tree
        try:
            if t.identify_region(e.x, e.y) != "cell":
                self.hide()
                return
            row = t.identify_row(e.y)
            cidx = int(str(t.identify_column(e.x)).replace("#", "")) - 1
        except (TypeError, ValueError):
            self.hide()
            return
        if not row or cidx < 0:
            self.hide()
            return
        # v1.46.2 主库存表首列是复选框（☑/☐），悬浮放大没意义
        if cidx == 0 and str(t["columns"][0]) == "_chk":
            self.hide()
            return
        vals = t.item(row, "values")
        if cidx >= len(vals) or not str(vals[cidx]):
            self.hide()
            return
        bbox = t.bbox(row, "#%d" % (cidx + 1))
        if not bbox:
            self.hide()
            return
        bx, by, bw, bh = bbox
        self.lbl.configure(text=str(vals[cidx]))
        self.lbl.place(x=bx, y=by, width=bw, height=bh)
        self.cell = (row, cidx)
