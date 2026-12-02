# -*- coding: utf-8 -*-
"""主窗口：库存管理 + 数据分析。"""

import json
import math
import os
import queue
import random
import socket
import sqlite3
import sys
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime, timedelta
from tkinter import filedialog, font as tkfont, messagebox, simpledialog, ttk

from . import screen, xlsxio
from .photos import PhotoStrip
from .analysis import AnalysisTab
from .customers import CustomerTab
from .phone import PhoneTab
from .profit import ProfitTab
from .returns import ReturnTab
from .sales import SalesTab, ask_sale
from .stocktake import StocktakeTab
from .workflow import WorkflowTab
from .constants import (APP_NAME, APP_SHORT, APP_VERSION, CLR_ACCENT, CLR_BG,
                        CLR_BORDER, CLR_BORDER_LT, CLR_CARD, CLR_DANGER,
                        CLR_ACCENT_LT, CLR_HEAD_FG, CLR_INPUT, CLR_LOW_BG,
                        CLR_LOW_FG, CLR_MENU_BG, CLR_MUTED, CLR_OK, CLR_ROW_ALT,
                        CLR_TAB_HV, CLR_SIDE_HV,
                        CLR_UNLISTED_BG, CLR_UNLISTED_FG, CLR_TEXT, CLR_WARN,
                        FIELD_ANCHOR, FIELD_KEYS, FIELD_LABEL, FIELD_TYPE,
                        FIELD_WIDTH, FONT_SCALES, LISTED_TEXT, MULTI_SEP,
                        UI_THEME,
                        apply_window_icon, app_dir, center_window,
                        guard_combobox, is_blank_model, resolve_data_dir)
from .editor import ask_record
from .extras import (BatchEditDialog, BuyerDialog, PurchaseListDialog,
                     RecycleBinDialog, ask_name, ask_purchase)
from .gridlines import TreeDecor
from .imgbtn import Chip, ImgBtn, PageBtn, RoundEntry
from .importer import MODE_APPEND, MODE_MERGE, MODE_REPLACE, MODE_TEXT, ask_import
from .xlsxio import normalize_record
from .store import Store, dedupe_records
from .lan import DEFAULT_PORT, LanServer, local_ips
from .remote import HostUnreachable, PermissionDenied, RemoteError, RemoteStore
from .theme import apply_theme, dot_check, style_menu

PAGE_SIZES = ["100", "200", "500", "1000", "全部"]

# 默认排序：(settings 值, 界面文字)。new = 按 id 倒序（最新添加在最前）
SORT_CHOICES = {
    "none": "保持录入顺序",
    "code": "编号（小号在前）",
    "price": "价格（高到低）",
    "qty": "数量（少到多）",
    "new": "最新添加（新到旧）",
}
SORT_DESC = {"code": False, "price": True, "qty": False, "new": True}


def fmt_bytes(n):
    """字节数转成人看的字符串（1.2 MB / 860 KB）。"""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "—"
    if n < 1024:
        return "%d B" % int(n)
    for unit in ("KB", "MB", "GB"):
        n /= 1024.0
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit)
    return "%.1f GB" % n


def shelf_parts(value):
    """把货架值按多货架分隔符拆成单个货架位列表（无分隔符时返回原值单元素）。"""
    return [p.strip() for p in str(value or "").split(MULTI_SEP) if p.strip()]


class App(object):

    def __init__(self, root):
        self.root = root
        self.data_dir = resolve_data_dir()
        self.settings_path = os.path.join(self.data_dir, "settings.json")
        self.settings = self._load_settings()
        self.warehouses = self._normalize_warehouses()
        self.wh_index = self._clamp_wh(self.settings.get("current_wh", 0))
        self.db_path = os.path.join(self.data_dir, self.warehouses[self.wh_index]["file"])

        # ---- 局域网共享（主机 / 客户端）----
        self.lan_cfg = self._load_lan_cfg()
        self.lan_mode = "off"          # off / host / client
        self.lan_server = None
        self._remote_wh = ""
        self._lan_rev = 0
        self._lan_busy = False
        self._lan_pending = False
        self._lan_error = ""           # 启动时连不上主机的提示（界面建好后弹）
        self.can_write = True
        self.store = self._open_store()
        # 自动编号规则（每台电脑自己的习惯；只影响之后新生成的编号）
        try:
            self.store.set_code_rule(self.settings.get("code_prefix"),
                                     self.settings.get("code_digits"))
        except Exception:
            pass                     # 客户端模式连的是主机库，编号由主机生成

        root.title("%s  v%s · %s" % (APP_NAME, APP_VERSION,
                                     self.warehouses[self.wh_index]["name"]))
        # 屏幕自适应（笔记本 / 台式机、Win10 / Win11、高 DPI 全覆盖）
        self.screen_metrics = screen.screen_metrics(root)
        self.ui_scale = screen.ui_scale(self.screen_metrics)
        # 字体大小档位（settings.json font_scale）乘在缩放系数上：
        # 点字号随 tk scaling 放大，行高/内边距随 apply_theme 的像素缩放放大
        self.font_scale = float(self.settings.get("font_scale", 1.0) or 1.0)
        screen.apply_tk_scaling(root, self.ui_scale * self.font_scale)
        self.fam = apply_theme(root, scale=self.ui_scale * self.font_scale)
        self._set_icon()

        # 全局：所有下拉框选完即清除文字选中底色（筛选/编辑/导入映射等）。
        # 顺序很重要：必须先 selection_clear() 再把焦点移走——
        #   · 只 clear 不移焦点 → Windows 上显示文本会消失（渲染 bug）
        #   · 只移焦点 → 残留浅蓝的"未激活选中"底色
        #   · 先 clear 后移焦点 → 文字正常、无任何选中底色
        def _cb_no_sel_highlight(e):
            w = e.widget
            w.selection_clear()
            w.winfo_toplevel().focus_set()
        root.bind_class("TCombobox", "<<ComboboxSelected>>", _cb_no_sel_highlight)

        # 状态
        self.records = []
        self.filtered = []
        self.by_id = {}
        self.page = 1
        self.page_size = self.settings.get("page_size", 200)
        # 默认排序（设置里可选；none = 保持录入顺序）
        self.default_sort = str(self.settings.get("default_sort") or "none")
        if self.default_sort not in SORT_CHOICES:
            self.default_sort = "none"
        self.sort_key = None if self.default_sort == "none" else self.default_sort
        self.sort_desc = bool(SORT_DESC.get(self.sort_key, False))
        # 关键字搜索范围：all = 全部字段，key = 只看编号/型号（大库更快）
        self.search_scope = str(self.settings.get("search_scope") or "all")
        self.visible_cols = list(self.settings.get("visible_cols") or FIELD_KEYS)
        self._cell_col = FIELD_KEYS[0]
        self.low_threshold = int(self.settings.get("low_stock_threshold", 3) or 3)

        # 鼠标拖选区块（表格内划过即选中，松开可自动复制）
        self.var_drag_copy = tk.BooleanVar(value=bool(self.settings.get("drag_copy", True)))
        self._drag_anchor = None      # (行 iid, 列下标)
        self._drag_block = None       # {"rows": [iid...], "c0": 起始列, "c1": 结束列}
        self._block_preview = None    # 详情区正在预览的区块
        # 手动上色：单元格颜色 + 贴片控件（随仓库保存，见 meta.cell_colors）
        self.cell_colors = {}
        self._paint_labels = []
        self._scroll_job = None       # 滚动后重画贴片的 idle 任务
        self._head_h = 0              # 表头高度（内容区上沿，用来裁剪贴片）
        self.hover = None             # 划过整行高亮已移除（v1.45.1，出售页仍保留）
        self.decor = None             # 网格线 + 上架开关覆盖层（v1.31.1）
        self._decor_job = None        # 覆盖层重排的 idle 任务

        self._ui_queue = queue.Queue()
        self._stopped = False
        self._reboot = False          # _soft_reboot 置位 → main() 原地重建界面
        self._busy = False
        self._debounce = None
        self.tray = None              # 托盘图标（按设置延迟创建）
        self._quitting = False        # 正在真正退出（避免关闭时又最小化到托盘）

        # 开关动效（设置里可关）：必须在建界面前同步，弹窗里的开关才会生效
        try:
            from .toggle import set_anim as _set_toggle_anim
            self._toggle_anim = _set_toggle_anim
            _set_toggle_anim(bool(self.settings.get("toggle_anim", True)))
        except Exception:
            self._toggle_anim = None

        self._build_menubar()
        self._build()
        self.load_data(first=True)
        self._apply_geometry()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(80, self._pump)
        self._bind_shortcuts()

        # ---- 局域网：恢复上次的主机状态 / 显示客户端状态条 ----
        root.report_callback_exception = self._report_callback_exception
        if self.lan_mode == "host":
            ok, msg = self.start_lan_host(self.lan_cfg.get("port"),
                                          self.lan_cfg.get("code"))
            if not ok:
                self.lan_mode = "off"
                self.lan_cfg["mode"] = "off"
                self._save_lan_cfg()
                self._status("主机服务启动失败：%s" % msg)
        elif self.lan_mode == "client":
            self._status("已连接主机 %s:%s（%s）"
                         % (self.lan_cfg.get("host"), self.lan_cfg.get("port"),
                            "可录入" if self.can_write else "只读"))
        self._update_lan_ui()
        self._lan_last_ok = True
        root.after(2000, self._lan_tick)
        root.after(2500, self._start_auto_reconnect)
        root.after(1500, self._startup_auto_backup)
        root.after(1800, self._startup_housekeeping)
        root.after(900, self._ensure_tray)
        root.bind("<Unmap>", self._on_unmap)
        if self._lan_error:
            err, self._lan_error = self._lan_error, ""
            root.after(300, lambda: messagebox.showwarning("连不上主机", err,
                                                          parent=self.root))

        # ---- 启动页面（设置里配置：记住上次 / 总是库存列表）----
        if str(self.settings.get("startup_page") or "last") == "last":
            lp = self.settings.get("last_page")
            if isinstance(lp, int) and 0 < lp < self.nb.index("end"):
                self.nb.select(lp)

    # ============================================================ 基础
    def _set_icon(self):
        try:
            ico = os.path.join(app_dir(), "assets", "app.ico")
            if getattr(sys, "_MEIPASS", None):
                cand = os.path.join(sys._MEIPASS, "assets", "app.ico")
                if os.path.exists(cand):
                    ico = cand
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass

    def _load_settings(self):
        try:
            with open(self.settings_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_settings(self):
        try:
            s = dict(self.settings)
            s["page_size"] = getattr(self, "page_size", 200)
            s["visible_cols"] = getattr(self, "visible_cols", list(FIELD_KEYS))
            if getattr(self, "warehouses", None):
                s["warehouses"] = [dict(w) for w in self.warehouses]
                s["current_wh"] = self.wh_index
            if getattr(self, "lan_cfg", None):
                s["lan"] = dict(self.lan_cfg)
            try:
                s["geometry"] = self.root.geometry()
                s["maxed"] = (self.root.state() == "zoomed")
            except Exception:
                pass
            with open(self.settings_path, "w", encoding="utf-8") as f:
                json.dump(s, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ------------------------------------------------------------ 局域网配置
    def _load_lan_cfg(self):
        """局域网设置（存在本机 settings.json 里，每台电脑各用各的）。"""
        cfg = dict(self.settings.get("lan") or {})
        cfg.setdefault("mode", "off")           # off / host / client
        cfg.setdefault("port", DEFAULT_PORT)
        cfg.setdefault("host", "")
        cfg.setdefault("default_allow", False)
        cfg.setdefault("phone_access", True)
        cfg.setdefault("code_rotate", "off")      # off / daily / weekly
        cfg.setdefault("last_code_rotate", 0.0)
        cfg.setdefault("auto_reconnect", True)    # 开机自动连回上次主机
        cfg.setdefault("client_name", socket.gethostname()[:40])
        cfg.setdefault("client_id", "%s-%04d" % (socket.gethostname(),
                                                random.randint(1000, 9999)))
        if not str(cfg.get("code") or "").strip():
            cfg["code"] = "%06d" % random.randint(0, 999999)
        return cfg

    def _save_lan_cfg(self):
        self.settings["lan"] = dict(self.lan_cfg)
        self._save_settings()

    def _add_lan_history(self, host, port, code):
        """连接成功的主机记入历史（同地址去重置顶，最多 8 条），供「历史连接」下拉用。

        存在本机 settings.json 里，不会同步给其他电脑。
        """
        hist = [h for h in (self.lan_cfg.get("history") or [])
                if isinstance(h, dict) and str(h.get("host") or "")]
        hist = [h for h in hist
                if str(h.get("host") or "") != str(host)
                or int(h.get("port") or 0) != int(port)]
        hist.insert(0, {"host": str(host), "port": int(port),
                        "code": str(code or ""), "time": time.time()})
        self.lan_cfg["history"] = hist[:8]

    def _open_store(self):
        """按局域网设置打开数据层：客户端连主机，其余情况用本机数据库。"""
        cfg = self.lan_cfg
        mode = str(cfg.get("mode") or "off")
        if mode == "client" and cfg.get("host"):
            try:
                rs = RemoteStore(cfg.get("host"), cfg.get("port") or DEFAULT_PORT,
                                 cfg.get("code") or "", cfg.get("client_id") or "",
                                 cfg.get("client_name") or "")
                rs.wf_stage = self._wf_my_stage()
                rs.wf_station = str(self.settings.get("wf_my_station") or "")
                info = rs.ping()
            except Exception as e:
                cfg["mode"] = "off"
                self._save_lan_cfg()
                self._lan_error = (
                    "连不上主机 %s:%s\n\n%s\n\n已切回本机数据。主机会被自动重连："
                    "主机开机上线后（约半分钟内）会自动连上，"
                    "不用重新填写地址和连接码。"
                    % (cfg.get("host"), cfg.get("port"), e))
                return Store(self.db_path)
            self.lan_mode = "client"
            self.can_write = bool(info.get("can_write"))
            self._remote_wh = str(info.get("warehouse") or "主机数据")
            self._lan_rev = int(info.get("rev") or 0)
            self.db_path = rs.path
            return rs
        if mode == "host":
            self.lan_mode = "host"
        return Store(self.db_path)

    # ---------------------------------------------------------- 多仓库
    def _normalize_warehouses(self):
        """读取仓库列表；老版本 settings 没有时自动迁移为单一「主仓库」。"""
        out = []
        ws = self.settings.get("warehouses")
        if isinstance(ws, list):
            for w in ws:
                if not isinstance(w, dict):
                    continue
                name = str(w.get("name") or "").strip()[:20]
                if not name:
                    continue
                fname = os.path.basename(str(w.get("file") or "").strip())
                if not fname.lower().endswith(".db"):
                    fname = "warehouse_%d.db" % (len(out) + 1)
                out.append({"name": name, "file": fname})
        if not out:
            out = [{"name": "主仓库", "file": "warehouse.db"}]
        return out

    def _clamp_wh(self, idx):
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            idx = 0
        if not 0 <= idx < len(self.warehouses):
            idx = 0
        return idx

    def wh_names(self):
        if self.lan_mode == "client" and self._remote_wh:
            return [self._remote_wh]
        return [w["name"] for w in self.warehouses]

    def cur_wh(self):
        if self.lan_mode == "client" and self._remote_wh:
            return {"name": self._remote_wh, "file": ""}
        return self.warehouses[self.wh_index]

    def _persist_wh(self):
        self.settings["warehouses"] = [dict(w) for w in self.warehouses]
        self.settings["current_wh"] = self.wh_index
        self._save_settings()

    def _free_wh_file(self):
        """挑一个既不在仓库列表、磁盘上也（连同 -wal/-shm）不存在的文件名。

        移除仓库时文件会保留在磁盘上，新仓库绝不能复用旧文件，
        否则新建的仓会带着被移除仓库的旧数据。
        """
        used = {w["file"] for w in self.warehouses}
        i = 2
        while True:
            f = "warehouse_%d.db" % i
            p = os.path.join(self.data_dir, f)
            if f not in used and not os.path.exists(p) \
                    and not os.path.exists(p + "-wal") \
                    and not os.path.exists(p + "-shm"):
                return f
            i += 1

    def add_warehouse(self, name, copy_from_current=False):
        """新建仓库（独立数据库）。返回 (ok, 提示)。copy=True 时复制当前仓全部数据。"""
        name = (name or "").strip()[:20]
        if not name:
            return False, "仓库名称不能为空"
        if name in self.wh_names():
            return False, "已存在同名仓库：%s" % name
        if self._busy:
            return False, "后台任务进行中，请稍后再试"
        fname = self._free_wh_file()
        path = os.path.join(self.data_dir, fname)
        try:
            if copy_from_current:
                self.store.backup_to(path)
            else:
                Store(path).close()
        except Exception as e:
            return False, "创建失败：%s" % e
        self.warehouses.append({"name": name, "file": fname})
        self._persist_wh()
        self._refresh_wh_ui()
        return True, path

    def rename_warehouse(self, idx, name):
        name = (name or "").strip()[:20]
        if not 0 <= idx < len(self.warehouses):
            return False, "仓库不存在"
        if not name:
            return False, "仓库名称不能为空"
        if name in self.wh_names() and idx != self.wh_index:
            return False, "已存在同名仓库：%s" % name
        self.warehouses[idx]["name"] = name
        self._persist_wh()
        self._refresh_wh_ui()
        return True, name

    def remove_warehouse(self, idx):
        """把仓库从列表移除（数据库文件保留在磁盘上，可手动找回）。"""
        if len(self.warehouses) <= 1:
            return False, "至少要保留一个仓库"
        if not 0 <= idx < len(self.warehouses):
            return False, "仓库不存在"
        if self._busy:
            return False, "后台任务进行中，请稍后再试"
        w = self.warehouses.pop(idx)
        if idx < self.wh_index:
            self.wh_index -= 1
        elif idx == self.wh_index:
            self._apply_warehouse(0)
        self._persist_wh()
        self._refresh_wh_ui()
        return True, os.path.join(self.data_dir, w["file"])

    def switch_warehouse(self, idx):
        """切换到第 idx 个仓库。返回 (ok, 提示)。"""
        if self.lan_mode == "client":
            return False, "客户端不能切换仓库，请在主机上切换（这边会自动跟随）"
        if not 0 <= idx < len(self.warehouses):
            return False, "仓库不存在"
        if idx == self.wh_index:
            return True, self.cur_wh()["name"]
        if self._busy:
            return False, "后台任务进行中，请稍后再试"
        self._apply_warehouse(idx)
        return True, self.cur_wh()["name"]

    def _apply_warehouse(self, idx):
        self.wh_index = idx
        wh = self.warehouses[idx]
        self._persist_wh()
        try:
            self.store.close()
        except Exception:
            pass
        self.db_path = os.path.join(self.data_dir, wh["file"])
        self.store = Store(self.db_path)
        # 换库后清空旧视图状态：筛选、排序、翻页、拖选区块、详情
        for k in self.f_vars:
            self.f_vars[k].set("全部")
        self.var_kw.set("")
        self.var_pmin.set("")
        self.var_pmax.set("")
        # 换库后回到设置里的默认排序（不是"无排序"）
        self.sort_key = None if self.default_sort == "none" else self.default_sort
        self.sort_desc = bool(SORT_DESC.get(self.sort_key, False))
        self.page = 1
        self._drag_anchor = None
        self._drag_block = None
        self._block_preview = None
        self.detail_txt.delete("1.0", "end")
        self.lbl_detail_title.configure(text="未选中记录")
        try:
            self._detail_mode_card(False)   # v1.46.1：换库后回落文本区
        except Exception:
            pass
        try:
            self.photo_strip.set_code(None)
        except Exception:
            pass
        self.load_data()
        self._refresh_wh_ui()
        self._on_sale_changed()

    def _refresh_wh_ui(self):
        try:
            self.var_wh.set(self.cur_wh()["name"])
            self.cb_wh["values"] = self.wh_names()
            self._update_db_label()
        except Exception:
            pass

    def _update_db_label(self):
        """状态栏的数据来源 + 窗口标题（区分本机 / 主机 / 客户端）。"""
        try:
            if self.lan_mode == "client":
                txt = "数据源：%s（主机）" % self.store.path
            elif self.lan_mode == "host":
                txt = "数据文件：%s · 共享主机端口 %s" % (
                    self.db_path, self.lan_cfg.get("port", DEFAULT_PORT))
            else:
                txt = "数据文件：%s" % self.db_path
            self.lbl_db.configure(text=txt)
        except Exception:
            pass
        try:
            suffix = {"host": " · 共享主机", "client": " · 客户端"}.get(self.lan_mode, "")
            self.root.title("%s  v%s · %s%s" % (APP_NAME, APP_VERSION,
                                               self.cur_wh()["name"], suffix))
        except Exception:
            pass

    def _on_wh_selected(self, _ev=None):
        idx = self.wh_names().index(self.var_wh.get()) \
            if self.var_wh.get() in self.wh_names() else self.wh_index
        ok, msg = self.switch_warehouse(idx)
        if not ok:
            messagebox.showwarning("切换仓库", msg, parent=self.root)
            self.var_wh.set(self.cur_wh()["name"])
        else:
            self._status("已切换到仓库「%s」，共 %d 条记录" % (msg, len(self.records)))

    def _wh_count_of(self, fname):
        """快速读某个仓库文件的记录数（只读方式，失败显示 ?）。"""
        try:
            path = os.path.join(self.data_dir, fname)
            conn = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"),
                                   uri=True, timeout=3)
            try:
                return conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            finally:
                conn.close()
        except Exception:
            return None

    def manage_warehouses(self):
        """仓库管理对话框（卡片式）：新建 / 复制 / 切换 / 重命名 / 移除。"""
        if self.lan_mode == "client":
            messagebox.showinfo("仓库管理",
                                "客户端不能新建 / 切换仓库，请在主机上操作。\n"
                                "主机切换仓库后，这边会自动跟随。",
                                parent=self.root)
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("仓库管理")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.configure(bg=CLR_BG)
        apply_window_icon(dlg)
        # rebuild() 里有 update_idletasks（会把未映射窗口按默认位置显示），
        # 先压住显示，等末尾 center_window 摆好位置再出现
        dlg.withdraw()
        W = 470

        # ---- 头部 ----
        head = tk.Frame(dlg, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        head.pack(fill="x", padx=12, pady=(12, 8))
        tk.Label(head, text="仓库管理", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 13, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        tk.Label(head, text="每个仓库一套独立数据、独立编号（各自从 %s 开始）"
                            % self.store.code_sample(),
                 bg=CLR_CARD, fg=CLR_MUTED, font=(self.fam, 9)).pack(anchor="w",
                                                                     padx=16, pady=(2, 10))

        # ---- 新建区 ----
        mk = tk.Frame(dlg, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                      highlightthickness=1)
        mk.pack(fill="x", padx=12)
        row = tk.Frame(mk, bg=CLR_CARD)
        row.pack(fill="x", padx=16, pady=12)
        tk.Label(row, text="新仓库名称", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 10)).pack(side="left", padx=(0, 8))
        var_name = tk.StringVar()
        ent = tk.Entry(row, textvariable=var_name, width=16, font=(self.fam, 10),
                       bg=CLR_INPUT, fg=CLR_TEXT, insertbackground=CLR_ACCENT,
                       relief="flat", highlightbackground=CLR_BORDER,
                       highlightthickness=1)
        ent.pack(side="left", ipady=3)

        def act_add(copy):
            ok, msg = self.add_warehouse(var_name.get(), copy_from_current=copy)
            if not ok:
                messagebox.showerror("新建仓库", msg, parent=dlg)
                return
            var_name.set("")
            rebuild()
            self._status("已新建仓库，数据文件：%s" % os.path.basename(msg))

        ttk.Button(row, text="新建", style="Accent.TButton",
                   command=lambda: act_add(False)).pack(side="left", padx=(10, 0))
        ttk.Button(row, text="复制当前仓新建", style="Ghost.TButton",
                   command=lambda: act_add(True)).pack(side="left", padx=(6, 0))

        # ---- 仓库卡片列表 ----
        listwrap = tk.Frame(dlg, bg=CLR_BG)
        listwrap.pack(fill="both", expand=True, padx=12, pady=8)
        canvas = tk.Canvas(listwrap, bg=CLR_BG, highlightthickness=0)
        vs = ttk.Scrollbar(listwrap, orient="vertical", command=canvas.yview)
        lst = tk.Frame(canvas, bg=CLR_BG)
        lst.bind("<Configure>",
                 lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        win = canvas.create_window((0, 0), window=lst, anchor="nw", width=W - 48)
        canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(win, width=e.width - 0))
        # 滚轮
        def _wheel(e):
            canvas.yview_scroll(-1 * (e.delta // 120), "units")
        canvas.bind_all("<MouseWheel>", _wheel)

        def rebuild():
            for c in lst.winfo_children():
                c.destroy()
            n = len(self.warehouses)
            for i, w in enumerate(self.warehouses):
                card = tk.Frame(lst, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                                highlightthickness=1)
                card.pack(fill="x", pady=(0 if i == 0 else 8, 0))
                inner = tk.Frame(card, bg=CLR_CARD)
                inner.pack(fill="x", padx=14, pady=10)
                is_cur = (i == self.wh_index)
                # 左侧：名称 + 文件信息
                left = tk.Frame(inner, bg=CLR_CARD)
                left.pack(side="left", fill="x", expand=True)
                nrow = tk.Frame(left, bg=CLR_CARD)
                nrow.pack(anchor="w")
                tk.Label(nrow, text=w["name"], bg=CLR_CARD,
                         fg=CLR_ACCENT if is_cur else CLR_TEXT,
                         font=(self.fam, 11, "bold")).pack(side="left")
                if is_cur:
                    tk.Label(nrow, text=" 当前 ", bg=CLR_ACCENT, fg="#FFFFFF",
                             font=(self.fam, 8)).pack(side="left", padx=(8, 0))
                cnt = self._wh_count_of(w["file"])
                cnt_txt = "%d 条记录" % cnt if cnt is not None else "记录数未知"
                tk.Label(left, text="%s · %s" % (cnt_txt, w["file"]),
                         bg=CLR_CARD, fg=CLR_MUTED,
                         font=(self.fam, 8)).pack(anchor="w", pady=(2, 0))
                # 右侧：操作按钮
                right = tk.Frame(inner, bg=CLR_CARD)
                right.pack(side="right")
                if not is_cur:
                    def do_switch(idx=i):
                        ok, msg = self.switch_warehouse(idx)
                        if not ok:
                            messagebox.showwarning("切换仓库", msg, parent=dlg)
                        else:
                            self._status("已切换到仓库「%s」" % msg)
                        rebuild()
                    ttk.Button(right, text="切换", style="Ghost.TButton", width=5,
                               command=do_switch).pack(side="left", padx=2)

                def do_rename(idx=i):
                    name = simpledialog.askstring(
                        "重命名仓库", "新名称：", parent=dlg,
                        initialvalue=self.warehouses[idx]["name"])
                    if name is None:
                        return
                    ok, msg = self.rename_warehouse(idx, name)
                    if not ok:
                        messagebox.showerror("重命名仓库", msg, parent=dlg)
                    else:
                        rebuild()

                def do_remove(idx=i):
                    w2 = self.warehouses[idx]
                    if not messagebox.askyesno(
                            "移除仓库",
                            "把「%s」从仓库列表中移除？\n\n"
                            "数据库文件 %s 会保留在磁盘上，不会删除，"
                            "之后可在数据目录手动找回。"
                            % (w2["name"], w2["file"]), parent=dlg,
                            icon="warning"):
                        return
                    ok, msg = self.remove_warehouse(idx)
                    if not ok:
                        messagebox.showerror("移除仓库", msg, parent=dlg)
                    else:
                        rebuild()

                ttk.Button(right, text="重命名", style="Ghost.TButton", width=6,
                           command=do_rename).pack(side="left", padx=2)
                ttk.Button(right, text="移除", style="Danger.TButton", width=5,
                           command=do_remove).pack(side="left", padx=2)
            dlg.geometry("")  # 让窗口自适应内容高度
            dlg.update_idletasks()

        rebuild()

        foot = tk.Frame(dlg, bg=CLR_BG)
        foot.pack(fill="x", padx=16, pady=(0, 12))
        tk.Label(foot, text="切换也可用顶部工具栏「仓库」下拉；移除只从列表去掉，\n"
                            "数据文件保留在数据目录，可随时手动找回。",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 8),
                 justify="left").pack(side="left")
        ttk.Button(foot, text="关闭", command=dlg.destroy).pack(side="right")
        # 居中显示（跟随主窗口）
        center_window(dlg, self.root)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.grab_set()
        dlg.protocol("WM_DELETE_WINDOW", lambda: (canvas.unbind_all("<MouseWheel>"),
                                                  dlg.destroy()))
        dlg.wait_window()
        try:
            canvas.unbind_all("<MouseWheel>")
        except Exception:
            pass

    def _apply_geometry(self):
        """按当前屏幕自适应窗口尺寸（笔记本小屏直接最大化，大屏居中 1440×900）。

        · 用「桌面工作区」而不是整块屏幕 → 不会被 Win10/Win11 任务栏遮住；
        · 上次保存的尺寸只在当前屏幕放得下时采用，换机器不会跑出屏幕；
        · 最小尺寸随屏幕收缩，1366×768 笔记本也能拉满使用。
        """
        m = getattr(self, "screen_metrics", None) or screen.screen_metrics(self.root)
        fit = screen.fit_window(m, saved=self.settings.get("geometry"))
        self.root.minsize(fit["min_w"], fit["min_h"])
        if fit["maxed"] or ((self.settings.get("maxed")
                             or self.settings.get("start_maximized"))
                            and not fit["compact"]):
            try:
                self.root.state("zoomed")
                # 启动期主窗口被 withdraw 防闪框，几何就绪后再显示
                self.root.deiconify()
                return
            except Exception:
                pass
        self.root.geometry("%dx%d+%d+%d" % (fit["w"], fit["h"],
                                            fit["x"], fit["y"]))
        self.root.deiconify()

    # ============================================================ 菜单
    def _build_menubar(self):
        m = tk.Menu(self.root)
        fm = tk.Menu(m, tearoff=0)
        fm.add_command(label="导入 XLSX…", accelerator="Ctrl+I", command=self.do_import)
        fm.add_command(label="导出 XLSX（当前结果）…", accelerator="Ctrl+S", command=self.do_export)
        fm.add_command(label="导出 XLSX（全部数据）…", command=lambda: self.do_export(all_data=True))
        fm.add_command(label="导出统计报表…", command=self.export_stats)
        fm.add_separator()
        fm.add_command(label="生成导入模板…", command=self.save_template)
        fm.add_command(label="打开数据目录", command=self.open_data_dir)
        fm.add_separator()
        fm.add_command(label="退出", command=self.on_close)
        m.add_cascade(label="文件", menu=fm)

        em = tk.Menu(m, tearoff=0)
        em.add_command(label="新增记录", accelerator="Ctrl+N", command=self.add_record)
        em.add_command(label="编辑选中", accelerator="Ctrl+E", command=self.edit_selected)
        em.add_command(label="删除选中", accelerator="Delete", command=self.delete_selected)
        em.add_separator()
        em.add_command(label="批量修改字段…", accelerator="Ctrl+B", command=self.batch_edit)
        em.add_command(label="批量上架", command=lambda: self.set_listed(1))
        em.add_command(label="批量下架", command=lambda: self.set_listed(0))
        em.add_separator()
        em.add_command(label="采购入库…", accelerator="Ctrl+P", command=self.purchase_in)
        em.add_command(label="登记出售…", accelerator="Ctrl+D", command=self.sell_selected)
        em.add_command(label="登记出库…", accelerator="Ctrl+U", command=self.out_stock_selected)
        em.add_separator()
        em.add_command(label="全选本页", accelerator="Ctrl+A", command=self.select_all)
        em.add_command(label="复制选中行", accelerator="Ctrl+C", command=self.copy_selected)
        m.add_cascade(label="编辑", menu=em)

        vm = tk.Menu(m, tearoff=0)
        self.var_show_detail = tk.BooleanVar(value=bool(self.settings.get("show_detail", True)))
        vm.add_checkbutton(label="显示详情面板", variable=self.var_show_detail,
                           command=self._toggle_detail)
        vm.add_command(label="列显示设置…", command=lambda: self._show_col_menu(
            self.toolbar_anchor_x, 40))
        vm.add_separator()
        for ps in PAGE_SIZES:
            vm.add_command(label="每页 %s 条" % ps, command=lambda p=ps: self._set_page_size(p))
        vm.add_separator()
        vm.add_command(label="刷新数据", accelerator="F5", command=lambda: self.load_data())
        m.add_cascade(label="视图", menu=vm)

        dm = tk.Menu(m, tearoff=0)
        dm.add_command(label="仓库管理…", command=self.manage_warehouses)
        dm.add_command(label="局域网共享（多台电脑共用一份数据）…",
                       command=self.open_lan)
        dm.add_separator()
        dm.add_command(label="导入 XLSX（按型号合并）…", command=self.do_import)
        dm.add_separator()
        dm.add_command(label="按型号检查重复…", command=self.check_duplicates)
        dm.add_command(label="按型号去重（清理库内重复）…", command=self.dedupe_duplicates)
        dm.add_separator()
        dm.add_command(label="采购记录…", command=self.open_purchases)
        dm.add_command(label="买家管理…", command=self.open_buyers)
        dm.add_separator()
        dm.add_command(label="低库存阈值设置…", command=self.set_low_stock)
        self.var_low_hl = tk.BooleanVar(value=False)
        dm.add_checkbutton(label="低库存橙色高亮", variable=self.var_low_hl,
                           command=self.toggle_low_hl)
        # 下架（未上架）行灰显：一眼区分下架货，默认开启
        self.var_unlisted_hl = tk.BooleanVar(value=True)
        dm.add_checkbutton(label="下架行灰显", variable=self.var_unlisted_hl,
                           command=self.toggle_unlisted_hl)
        self.var_low_only = tk.BooleanVar(value=False)
        dm.add_checkbutton(label="只看低库存", variable=self.var_low_only,
                           command=self.apply_filters)
        dm.add_separator()
        dm.add_command(label="清除全部单元格颜色（本仓库）",
                       command=lambda: self.clear_cell_colors(all_rows=True))
        dm.add_separator()
        dm.add_command(label="回收站…", command=self.open_recycle)
        dm.add_separator()
        dm.add_command(label="重新载入数据库", command=lambda: self.load_data())
        dm.add_command(label="清空全部数据…", command=self.clear_all)
        m.add_cascade(label="数据", menu=dm)

        hm = tk.Menu(m, tearoff=0)
        hm.add_command(label="设置…", command=self.open_appearance)
        hm.add_separator()
        hm.add_command(label="使用说明", command=self.show_help)
        hm.add_command(label="关于", command=self.show_about)
        m.add_cascade(label="帮助", menu=hm)

        # v1.47.0：Tk 原生菜单默认白底黑字，深色模式下必须逐个套主题
        for _mm in (m, fm, em, vm, dm, hm):
            style_menu(_mm, self.root)
        self.root.configure(menu=m)

        # Windows 上顶层菜单栏由系统视觉样式绘制，configure(bg) 被忽略——
        # 深色模式下那条白栏无法改色。用自绘菜单条盖住原生菜单栏：
        # 保留全部菜单功能（点 Label 弹出对应子菜单），只是把顶栏换成主题色。
        self._native_menubar = m
        if UI_THEME == "dark":
            self._build_fake_menubar([
                ("文件", fm), ("编辑", em), ("视图", vm),
                ("数据", dm), ("帮助", hm),
            ])
            self.root.configure(menu="")   # 隐藏系统白条

    def _build_fake_menubar(self, items):
        """深色模式自绘菜单条（v1.47.0）。

        Windows Tk 顶层菜单栏白底无法改，用一行 Label 盖住并弹出对应
        子菜单（子菜单已 style_menu 成深色）。功能与原菜单栏完全一致。
        """
        bar = tk.Frame(self.root, bg=CLR_MENU_BG,
                       highlightbackground=CLR_BORDER, highlightthickness=1)
        bar.pack(fill="x", side="top")
        self._fake_menubar = bar
        for label, submenu in items:
            lbl = tk.Label(bar, text="  %s  " % label, bg=CLR_MENU_BG,
                           fg=CLR_TEXT, font=(self.fam, 10), cursor="hand2")
            lbl.pack(side="left")
            lbl.bind("<Button-1>", lambda e, m=submenu, w=lbl: self._popup_menu(m, w))
            lbl.bind("<Enter>", lambda e, w=lbl: w.configure(bg=CLR_ACCENT,
                                                              fg="#FFFFFF"))
            lbl.bind("<Leave>", lambda e, w=lbl: w.configure(bg=CLR_MENU_BG,
                                                              fg=CLR_TEXT))

    def _popup_menu(self, menu, widget):
        """在菜单 Label 正下方弹出子菜单。"""
        try:
            x = widget.winfo_rootx()
            y = widget.winfo_rooty() + widget.winfo_height()
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    # ============================================================ 布局
    def _build(self):
        # v1.31 骨架：左侧功能导航 + 右侧内容区（Notebook 页签条用样式隐藏，
        # 只当页面容器用——select/index 等旧调用全部保持有效）
        # v1.46.0 专业版：右列顶部加一条顶栏（页面标题 + 共享状态 + 版本）
        from .nav import FunctionNav
        wrap = tk.Frame(self.root, bg=CLR_BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=(8, 0))
        self.nav = FunctionNav(wrap, self, self.fam)

        right = tk.Frame(wrap, bg=CLR_BG)
        right.pack(side="left", fill="both", expand=True)

        # ---- 顶栏 ----
        tb = tk.Frame(right, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                      highlightthickness=1)
        tb.pack(fill="x")
        tbi = tk.Frame(tb, bg=CLR_CARD)
        tbi.pack(fill="x", padx=14, pady=7)
        self.lbl_topbar = tk.Label(tbi, text="库存列表", bg=CLR_CARD,
                                   fg=CLR_TEXT, font=(self.fam, 12, "bold"))
        self.lbl_topbar.pack(side="left")
        self.lbl_topbar_crumb = tk.Label(tbi, text="库存管理", bg=CLR_CARD,
                                         fg=CLR_MUTED, font=(self.fam, 9))
        self.lbl_topbar_crumb.pack(side="left", padx=(12, 0))
        # 右侧：共享状态 + 版本（pack 从右往左，窄窗时保住左侧标题）
        self.lbl_topbar_ver = tk.Label(tbi, text="v%s" % APP_VERSION,
                                       bg=CLR_CARD, fg=CLR_MUTED,
                                       font=(self.fam, 8))
        self.lbl_topbar_ver.pack(side="right")
        self.lbl_top_share = tk.Label(tbi, text="○ 共享未开启", bg=CLR_CARD,
                                      fg=CLR_MUTED, font=(self.fam, 9))
        self.lbl_top_share.pack(side="right", padx=(0, 14))

        self.nb = ttk.Notebook(right)
        self.nb.pack(side="left", fill="both", expand=True)

        self.tab_inv = ttk.Frame(self.nb)
        self.tab_ana = AnalysisTab(self.nb, self, self.fam)
        self.tab_sales = SalesTab(self.nb, self, self.fam)
        self.tab_out = SalesTab(self.nb, self, self.fam, mode="out")
        self.tab_phone = PhoneTab(self.nb, self, self.fam)
        self.tab_log = ttk.Frame(self.nb)
        # 顺序：库存管理 | 出售记录 | 出库记录 | 数据分析 | 手机数据 | 操作日志
        self.nb.add(self.tab_inv, text="  库存管理  ")
        self.nb.add(self.tab_sales, text="  出售记录  ")
        self.nb.add(self.tab_out, text="  出库记录  ")
        self.nb.add(self.tab_ana, text="  数据分析  ")
        self.nb.add(self.tab_phone, text="  手机数据  ")
        self.nb.add(self.tab_log, text="  操作日志  ")
        # v1.32.0 业务三件套 + 报表：客户 / 退货 / 利润 / 盘点
        self.tab_customer = CustomerTab(self.nb, self, self.fam)
        self.tab_return = ReturnTab(self.nb, self, self.fam)
        self.tab_profit = ProfitTab(self.nb, self, self.fam)
        self.tab_stocktake = StocktakeTab(self.nb, self, self.fam)
        self.nav_add("销售管理", self.tab_customer, "客户管理")
        self.nav_add("销售管理", self.tab_return, "销售退货")
        self.nav_add("数据报表", self.tab_profit, "销售利润表")
        self.nav_add("库存管理", self.tab_stocktake, "盘点单")
        self.tab_workflow = WorkflowTab(self.nb, self, self.fam)
        self.nav_add("库存管理", self.tab_workflow, "制作流程")
        # v1.46.1：侧栏「系统」组补「设置」入口（设置一直是弹窗，换新侧栏后
        # 没有可见入口，用户找不到了）——点击打开设置窗口，不占 Notebook 页码
        self.nav.add_command("系统", "设置", self.open_appearance)
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._build_toolbar()
        self._build_body()
        self._build_log_tab()
        self._build_statusbar()

    def _sep(self, parent):
        s = ttk.Separator(parent, orient="vertical")
        s.pack(side="left", fill="y", padx=8, pady=10)
        return s

    def _build_toolbar(self):
        bar = tk.Frame(self.tab_inv, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                       highlightthickness=1)
        bar.pack(fill="x")
        inner = tk.Frame(bar, bg=CLR_CARD)
        inner.pack(fill="x", padx=12, pady=8)
        self.toolbar_anchor_x = 40

        # 右侧搜索先 pack（side=right）：窗口不够宽时优先保住搜索框，
        # 被挤掉的是最左侧后 pack 的按钮而不是搜索框。
        # v1.46.3 圆角胶囊搜索框（设计稿同款）+ 占位灰字
        sbox = tk.Frame(inner, bg=CLR_CARD)
        sbox.pack(side="right")
        self.var_kw = tk.StringVar()
        ent = RoundEntry(sbox, self, textvariable=self.var_kw,
                         width=220, height=30,
                         placeholder="搜索编号 / 型号 / 品牌…",
                         on_change=self._debounce_apply,
                         on_return=self.apply_filters)
        ent.pack(side="left")
        ImgBtn(sbox, self, "重置", self.reset_filters, height=28).pack(
            side="left", padx=(8, 0))
        self.entry_search = ent

        # 按钮统一给显式 width：不设 width 时 ttk 在本机会渲染成固定 ~118px，
        # 按钮一多整条工具栏就超出窗口（搜索框被挤没）。
        # 仓库切换（多套数据库，每个仓独立数据与编号）
        tk.Label(inner, text="仓库", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(self.fam, 9)).pack(side="left", padx=(0, 6))
        self.var_wh = tk.StringVar(value=self.cur_wh()["name"])
        self.cb_wh = ttk.Combobox(inner, textvariable=self.var_wh, width=11,
                                  state="readonly", font=(self.fam, 10))
        self.cb_wh["values"] = self.wh_names()
        self.cb_wh.pack(side="left")
        self.cb_wh.bind("<<ComboboxSelected>>", self._on_wh_selected)
        ImgBtn(inner, self, "管理", self.manage_warehouses, height=28).pack(
            side="left", padx=(6, 0))
        self._sep(inner)

        # v1.46.3 工具栏精简（对齐设计稿）：导入/导出/批量/刷新/新增入库
        # 收进「库存明细」标题行右侧，这里只留高频业务动作；按钮统一换
        # 抗锯齿圆角图按钮（带边框轮廓，设计稿同款）
        ImgBtn(inner, self, "编辑", self.edit_selected, height=28).pack(side="left")
        ImgBtn(inner, self, "删除", self.delete_selected, height=28).pack(
            side="left", padx=(8, 0))
        self._sep(inner)
        ImgBtn(inner, self, "采购入库", self.purchase_in, height=28).pack(side="left")
        ImgBtn(inner, self, "登记出售", self.sell_selected, kind="accent",
               height=28).pack(side="left", padx=(8, 0))
        # 「登记出库」不进工具栏（空间不足会挤掉后面的按钮）：
        # 入口在「出库记录」页的「+ 登记出库」按钮、编辑菜单、右键菜单与 Ctrl+U
        # v1.46.3「筛选」开关：左侧筛选面板默认收起（对齐设计稿），点此展开/收起
        self._sep(inner)
        ImgBtn(inner, self, "筛选", self._toggle_filter_panel, height=28).pack(
            side="left")

        # 侧栏筛选 + 表格
    def _build_body(self):
        body = tk.Frame(self.tab_inv, bg=CLR_BG)
        body.pack(fill="both", expand=True, padx=0, pady=8)

        # ---- 侧栏筛选（v1.46.3：默认收起对齐设计稿，工具栏「筛选」开关切换）----
        side = tk.Frame(body, bg=CLR_CARD, width=int(228 * self.ui_scale),
                        highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        self.frm_filter_panel = side
        self._body_main_holder = None     # _toggle_filter_panel 重排 pack 用
        if bool(self.settings.get("filter_panel", False)):
            side.pack(side="left", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="筛选条件", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 11, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Frame(side, bg=CLR_BORDER_LT, height=1).pack(fill="x", padx=16, pady=(6, 10))

        self.f_vars = {}
        self.f_combos = {}
        labels = {"brand": "品牌", "category": "品类", "condition": "成色",
                  "shelf": "货架", "listed": "上架状态"}
        for key in ("brand", "category", "condition", "shelf", "listed"):
            tk.Label(side, text=labels[key], bg=CLR_CARD, fg=CLR_HEAD_FG,
                     font=(self.fam, 9)).pack(anchor="w", padx=16, pady=(6, 2))
            var = tk.StringVar(value="全部")
            # 品牌/品类/成色/货架允许手动输入（输入即筛，包含匹配）；
            # 上架状态是固定枚举，保持只读
            editable = key != "listed"
            cb = ttk.Combobox(side, textvariable=var, values=["全部"],
                              state="normal" if editable else "readonly",
                              font=(self.fam, 9))
            cb.pack(fill="x", padx=16)
            cb.bind("<<ComboboxSelected>>", lambda e: self.apply_filters())
            if editable:
                cb.bind("<KeyRelease>", lambda e: self.apply_filters())
            self.f_vars[key] = var
            self.f_combos[key] = cb

        # 低库存快捷筛选（阈值在「数据 → 低库存阈值设置」里调整）
        low_row = tk.Frame(side, bg=CLR_CARD)
        low_row.pack(fill="x", padx=16, pady=(10, 0))
        dot_check(low_row, "只看低库存", self.var_low_only,
                  command=self.apply_filters, bg=CLR_CARD,
                  fam=self.fam, size=9).pack(side="left")
        self.lbl_low = tk.Label(low_row, text="", bg=CLR_CARD, fg=CLR_WARN,
                                font=(self.fam, 8))
        self.lbl_low.pack(side="left", padx=(4, 0))

        # 低库存提醒是否橙色高亮（关掉后表格保持清爽，筛选/统计仍然可用）
        dot_check(side, "低库存橙色高亮", self.var_low_hl,
                  command=self.toggle_low_hl, bg=CLR_CARD,
                  fam=self.fam, size=9).pack(anchor="w", padx=16, pady=(2, 0))
        # 下架（未上架）行灰显：淡灰底 + 灰字，与「已上架」一眼区分
        dot_check(side, "下架行灰显", self.var_unlisted_hl,
                  command=self.toggle_unlisted_hl, bg=CLR_CARD,
                  fam=self.fam, size=9).pack(anchor="w", padx=16, pady=(2, 0))

        tk.Label(side, text="价格区间（元）", bg=CLR_CARD, fg=CLR_HEAD_FG,
                 font=(self.fam, 9)).pack(anchor="w", padx=16, pady=(12, 2))
        pf = tk.Frame(side, bg=CLR_CARD)
        pf.pack(fill="x", padx=16)
        self.var_pmin = tk.StringVar()
        self.var_pmax = tk.StringVar()
        e1 = ttk.Entry(pf, textvariable=self.var_pmin, width=8, font=(self.fam, 9))
        e1.pack(side="left")
        tk.Label(pf, text="—", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(self.fam, 9)).pack(side="left", padx=4)
        e2 = ttk.Entry(pf, textvariable=self.var_pmax, width=8, font=(self.fam, 9))
        e2.pack(side="left")
        for e in (e1, e2):
            e.bind("<KeyRelease>", lambda ev: self._debounce_apply())
            e.bind("<Return>", lambda ev: self.apply_filters())

        btns = tk.Frame(side, bg=CLR_CARD)
        btns.pack(fill="x", padx=16, pady=(14, 6))
        ttk.Button(btns, text="应用筛选", style="Accent.TButton",
                   command=self.apply_filters).pack(fill="x")
        ttk.Button(btns, text="重置", command=self.reset_filters).pack(fill="x", pady=(6, 0))

        tk.Frame(side, bg=CLR_BORDER_LT, height=1).pack(fill="x", padx=16, pady=(12, 8))
        self.lbl_side = tk.Label(side, text="", bg=CLR_CARD, fg=CLR_MUTED,
                                 font=(self.fam, 9), justify="left", anchor="w")
        self.lbl_side.pack(fill="x", padx=16)

        # ---- 主区 ----
        main = tk.Frame(body, bg=CLR_BG)
        self._body_main_holder = main   # 筛选面板重新展开时 pack 在它之前
        main.pack(side="left", fill="both", expand=True, padx=(10, 0))

        # v1.46.1：KPI 卡片行（当前筛选口径下的核心指标，低库存卡可点击筛选）
        self._build_kpi(main)

        # v1.46.1：详情改为右侧抽屉。先建抽屉再 pack 表格（pack 按顺序分配，
        # 窗口不够宽时被挤的是后 pack 的表格侧，抽屉固定宽度保得住）。
        self._build_detail(main)

        table_card = tk.Frame(main, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                              highlightthickness=1)
        table_card.pack(side="left", fill="both", expand=True)
        self.table_card = table_card   # _toggle_detail 重排 pack 顺序用

        tbar = tk.Frame(table_card, bg=CLR_CARD)
        tbar.pack(fill="x", padx=10, pady=(8, 6))
        self.lbl_table_title = tk.Label(tbar, text="库存明细", bg=CLR_CARD, fg=CLR_TEXT,
                                        font=(self.fam, 10, "bold"))
        self.lbl_table_title.pack(side="left")
        # v1.46.3 筛选回显条挪进标题行（设计稿 panel-head 同款：库存明细 [品牌：xx ✕]…）
        self.frm_chips = tk.Frame(tbar, bg=CLR_CARD)
        self.frm_chips.pack(side="left", padx=(12, 0))
        self._chip_imgs = []
        # v1.46.3 标题行右侧动作组（设计稿 panel-head 同款）：
        # ↥导入 ↧导出 批量修改 ⟳刷新 ＋新增入库 —— 先 pack 的在最右；
        # 统一用抗锯齿圆角图按钮（带边框轮廓）
        acts = tk.Frame(tbar, bg=CLR_CARD)
        acts.pack(side="right")
        ImgBtn(acts, self, "＋ 新增入库", self.add_record, kind="accent",
               height=28).pack(side="right")
        ImgBtn(acts, self, "刷新", self.load_data, height=28).pack(
            side="right", padx=(8, 0))
        ImgBtn(acts, self, "批量修改", self.batch_edit, height=28).pack(
            side="right", padx=(8, 0))
        ImgBtn(acts, self, "导出", self.do_export, height=28).pack(
            side="right", padx=(8, 0))
        ImgBtn(acts, self, "导入", self.do_import, height=28).pack(side="right")
        self.lbl_hint = tk.Label(tbar, text="提示：双击编辑 · Ctrl+A 全选 · Ctrl/Shift 点选多行 · 拖选单元格即复制 · 右键可复制或「区域上色」",
                                 bg=CLR_CARD, fg=CLR_MUTED, font=(self.fam, 8))
        self.lbl_hint.pack(side="right", padx=(0, 12))
        dot_check(tbar, "拖选即复制", self.var_drag_copy,
                  command=self._save_drag_copy, bg=CLR_CARD,
                  fam=self.fam, size=9).pack(side="right")

        tw = tk.Frame(table_card, bg=CLR_CARD)
        self._tw = tw

        tw.pack(fill="both", expand=True, padx=10)
        self._tw = tw                # 筛选回显条 pack before 用
        self.tree = ttk.Treeview(tw, show="headings", selectmode="extended")
        vs = ttk.Scrollbar(tw, orient="vertical", style="Vertical.TScrollbar",
                           command=self._tree_yview)
        hs = ttk.Scrollbar(table_card, orient="horizontal", style="Horizontal.TScrollbar",
                           command=self._tree_xview)
        self.tree.configure(yscrollcommand=self._on_yscroll,
                            xscrollcommand=self._on_xscroll)
        self._vs = vs
        self._hs = hs
        # 先给滚动条占位，再让表格伸展：反过来的话窗口一缩小，
        # 表格会把滚动条挤没（pack 按顺序分配空间）
        vs.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        hs.pack(side="bottom", fill="x", padx=10, pady=(0, 6), before=tw)

        # Treeview 的 tag 优先级由「创建先后」决定（先创建的先胜，与 tags 列表顺序无关）：
        #   下架灰 > 低库存橙 > 斑马纹（划过整行高亮已于 v1.45.1 应用户要求移除）
        # 下架（未上架）：淡灰底 + 灰字，与已上架一眼区分
        self.tree.tag_configure("unlisted", background=CLR_UNLISTED_BG, foreground=CLR_UNLISTED_FG)
        self.tree.tag_configure("low", background=CLR_LOW_BG, foreground=CLR_LOW_FG)
        self.tree.tag_configure("oos", foreground=CLR_LOW_FG)
        self.tree.tag_configure("sold", foreground=CLR_MUTED)
        # 斑马纹放最后：优先级最低，不会压住上面的底色
        self.tree.tag_configure("odd", background=CLR_ROW_ALT)

        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._sync_chk(), add="+")
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<B1-Motion>", self._on_drag)
        self.tree.bind("<ButtonRelease-1>", self._on_drag_end)
        self.tree.bind("<Button-3>", self.on_right_click)
        self.tree.bind("<Delete>", lambda e: self.delete_selected())
        self.tree.bind("<Control-c>", self._on_ctrl_c)
        # Ctrl+A 全选本页（v1.45.1：之前只有菜单入口，按 Ctrl+A 没反应）
        self.tree.bind("<Control-a>", self._on_ctrl_a)
        self.tree.bind("<Control-A>", self._on_ctrl_a)
        # 滚动/键盘上下移动后，上色贴片要重新贴合单元格
        # 滚轮自己做主（见 _on_wheel）；尺寸变化由 TreeDecor._on_configure 统一 debounce
        self.tree.bind("<MouseWheel>", self._on_wheel)
        self.tree.bind("<KeyPress>", lambda e: self._after_scroll_soon(), add="+")
        self.tree.bind("<KeyRelease>", lambda e: self._after_scroll_soon(), add="+")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._after_scroll_soon(), add="+")

        # 网格线 + 「上架状态」拨动开关：Treeview 画不出单元格边框，
        # 用 1px 细线覆盖层补齐；开关用小 Canvas 盖在该列上（v1.31.1）
        self.decor = TreeDecor(self.tree, self)
        # 斑马纹区间（隔行）变了以后线条也要跟着重排
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._decor_soon(), add="+")

        self._build_pager(table_card)
        # v1.46.1：详情抽屉已提前建（见上方 _build_detail 提前调用）
        # v1.45.7 云更新：启动 9 秒后后台静默检查新版本（失败静默不打扰）
        self.root.after(9000, self._auto_update_check)

    def _auto_update_check(self):
        try:
            from . import updater
            updater.check_async(self)
        except Exception:
            pass

    def check_update_manual(self):
        """「设置 → 关于与维护 → 版本更新 → 检查更新」：手动检查并明确告知结果。"""
        from . import updater

        def work():
            info = updater.fetch_update_info()
            if not info:
                self._ui(lambda: messagebox.showinfo(
                    "检查更新", "连不上更新服务器（需要能访问 GitHub）。\n"
                    "当前版本 %s 继续可用。" % updater._cur_version(),
                    parent=self.root))
                return
            exe = updater.new_exe_info(info)
            if exe:
                self._ui(lambda: updater._offer_update(self, exe))
            else:
                self._ui(lambda: messagebox.showinfo(
                    "检查更新", "已是最新版本（%s）。" % updater._cur_version(),
                    parent=self.root))

        self._status("正在检查更新…")
        threading.Thread(target=work, daemon=True).start()

    def _tree_yview(self, *args):
        """滚动条命令：滚动后由 yscrollcommand 同步重排贴片（位置没变不触发）。"""
        self.tree.yview(*args)

    def _tree_xview(self, *args):
        self.tree.xview(*args)

    def _on_yscroll(self, first, last):
        """表格滚动位置变化（含拖动滚动条）→ 同步滚动条并重排覆盖层。

        拖滚动条时 tree 不会给任何绑定事件，只有 yscrollcommand 会被调用，
        不在这里挂钩子的话开关和网格线就停在原地不跟（快速拖动时整列消失）。
        必须同步重排：after_idle 在拖动的事件洪流里会被饿死（idle 只在
        事件队列空时才跑），贴片就停在旧位置看起来"不见了"。

        v1.47.1：窗口尺寸变化时滚动条范围会自动重算，也走这两个回调，
        resize 期间逐帧同步重排会卡住最大化/还原动画——此时贴片已由
        TreeDecor._on_configure 收起，跳过重排，等尺寸稳定后统一恢复。
        """
        try:
            self._vs.set(first, last)
        except Exception:
            pass
        if self._in_window_resize():
            return
        self._after_scroll()

    def _on_xscroll(self, first, last):
        try:
            self._hs.set(first, last)
        except Exception:
            pass
        if self._in_window_resize():
            return
        self._after_scroll()

    def _in_window_resize(self):
        """窗口正在 resize（贴片收起、等 debounce 重排）时为 True。"""
        try:
            return bool(self.decor is not None and
                        getattr(self.decor, "_resize_pending", False))
        except Exception:
            return False

    def _build_pager(self, parent):
        """表尾单行条（v1.46.4，设计稿同款）：左侧汇总统计 + 右侧数字分页。

        原「汇总条 + 首页/上一页/下一页/末页」两行合并为一行：
        已选 N 项 ｜ 命中 x/y 条 · 数量合计 · 货值 ‖ ‹ 1 2 3 … N › 每页。
        数字页钮当前页蓝底白字（PageBtn），render_page 后由 _update_pager 重建。
        """
        s = getattr(self, "ui_scale", 1.0)
        bar = tk.Frame(parent, bg=CLR_CARD,
                       highlightbackground=CLR_BORDER_LT, highlightthickness=1)
        bar.pack(fill="x", padx=10, pady=(6, 8))
        self._pager_frame = bar
        inner = tk.Frame(bar, bg=CLR_CARD)
        inner.pack(fill="x", padx=8, pady=5)
        # ---- 左侧：汇总统计（原 _build_summary_bar，标签名保持不变）----
        self.lbl_sum_sel = tk.Label(inner, text="未选中", bg=CLR_CARD,
                                    fg=CLR_MUTED, font=(self.fam, 9))
        self.lbl_sum_sel.pack(side="left")
        tk.Label(inner, text="｜", bg=CLR_CARD, fg=CLR_BORDER,
                 font=(self.fam, 9)).pack(side="left", padx=8)
        self.lbl_sum_hit = tk.Label(inner, text="", bg=CLR_CARD,
                                    fg=CLR_MUTED, font=(self.fam, 9))
        self.lbl_sum_hit.pack(side="left")
        self.lbl_sum_qty = tk.Label(inner, text="", bg=CLR_CARD,
                                    fg=CLR_MUTED, font=(self.fam, 9))
        self.lbl_sum_qty.pack(side="left", padx=(14, 0))
        self.lbl_sum_val = tk.Label(inner, text="", bg=CLR_CARD,
                                    fg=CLR_TEXT, font=(self.fam, 9, "bold"))
        self.lbl_sum_val.pack(side="left", padx=(14, 0))
        # ---- 右侧：每页条数 + 数字页钮容器 ----
        self.var_psize = tk.StringVar(value=("全部" if not self.page_size else str(self.page_size)))
        cb = ttk.Combobox(inner, textvariable=self.var_psize, values=PAGE_SIZES,
                          width=5, state="readonly", font=(self.fam, 8))
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_page_size(self.var_psize.get()))
        tk.Label(inner, text="每页", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(self.fam, 8)).pack(side="right", padx=(0, 4))
        self._pages_frame = tk.Frame(inner, bg=CLR_CARD)
        self._pages_frame.pack(side="right", padx=(0, 12))

    def _update_pager(self, pages):
        """重建数字分页钮（设计稿同款）：‹ 1 2 3 … 末页 ›，当前页蓝底白字。"""
        f = getattr(self, "_pages_frame", None)
        if f is None:
            return
        for w in f.winfo_children():
            w.destroy()
        pages = max(1, int(pages))
        cur = min(max(1, self.page), pages)

        def add(text, target=None, active=False):
            if target is None:      # 省略号「…」：纯文字不可点
                tk.Label(f, text=text, bg=CLR_CARD, fg=CLR_MUTED,
                         font=(self.fam, 9)).pack(side="left", padx=1)
                return
            PageBtn(f, self, text, lambda t=target: self.goto_page(t),
                    active=active).pack(side="left", padx=2)

        add("‹", max(1, cur - 1) if cur > 1 else None)
        if pages <= 7:
            picked = list(range(1, pages + 1))
        else:
            nums = {1, pages, cur}
            if cur > 1:
                nums.add(cur - 1)
            if cur < pages:
                nums.add(cur + 1)
            picked = sorted(n for n in nums if 1 <= n <= pages)
        prev = 0
        for n in picked:
            if prev and n - prev > 1:
                add("…", None)
            add(str(n), n, active=(n == cur))
            prev = n
        add("›", min(pages, cur + 1) if cur < pages else None)

    def _build_detail(self, parent):
        """详情右抽屉（v1.46.1）：表格右侧固定宽面板，随「显示详情面板」开关。

        展开态 = detail_card（标题 + 复制按钮 + ✕ + 字段文本 + 照片条）；
        收起态 = 右缘一条「详情」竖排细条，点击展开。二者互斥 pack，
        由 _toggle_detail 切换；设置仍存 show_detail（老用户偏好不变）。
        """
        s = getattr(self, "ui_scale", 1.0)
        self.detail_card = tk.Frame(parent, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                                    highlightthickness=1,
                                    width=int(300 * s))
        self.detail_card.pack_propagate(False)
        head = tk.Frame(self.detail_card, bg=CLR_CARD)
        head.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(head, text="记录详情", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 10, "bold")).pack(side="left")
        # 关闭按钮（复制走文本区右键菜单即可，v1.46.1 应用户要求去掉顶排按钮）
        ttk.Button(head, text="✕", style="Ghost.TButton", width=3,
                   command=self._close_detail_drawer).pack(side="right")
        self.lbl_detail_title = tk.Label(head, text="未选中记录", bg=CLR_CARD, fg=CLR_MUTED,
                                         font=(self.fam, 9))
        self.lbl_detail_title.pack(side="left", padx=8)

        self.detail_txt = tk.Text(self.detail_card, relief="flat", bd=0,
                                  bg=CLR_CARD, fg=CLR_TEXT, font=(self.fam, 9),
                                  wrap="word", padx=12, pady=6, cursor="arrow",
                                  selectbackground=CLR_ACCENT, selectforeground="#FFFFFF")
        try:  # 制表位：让框选区块的列对齐显示
            self.detail_txt.configure(tabs=("3c", "13c", "24c", "35c", "45c",
                                            "55c", "65c", "75c"))
        except tk.TclError:
            pass
        self.detail_txt.tag_configure("k", foreground=CLR_MUTED)
        self.detail_txt.tag_configure("v", foreground=CLR_TEXT)
        self.detail_txt.bind("<Key>", self._readonly_key)
        dm = tk.Menu(self.detail_txt, tearoff=0)
        style_menu(dm, self.root)
        dm.add_command(label="复制选中内容", command=self.copy_detail_selection)
        dm.add_command(label="复制全部内容", command=self.copy_detail)
        self._detail_menu = dm
        self.detail_txt.bind("<Button-3>", lambda e: dm.tk_popup(e.x_root, e.y_root))

        # ---- v1.46.1 抽屉卡片化（设计稿同款）----
        # 单条记录：字段卡（detail_rows）+ 照片条 + 动作按钮 + 近 30 天动向；
        # 多选/框选区块/未选中：回落到 detail_txt 文本区。
        self.detail_rows = tk.Frame(self.detail_card, bg=CLR_CARD)
        self.detail_rows.pack(fill="x", padx=10, pady=(2, 4))

        # 记录照片条（v1.25.0）：缩略图一排，点开大图，可添加/删除
        self.photo_strip = PhotoStrip(self.detail_card, self, kind="item",
                                      thumb=52)
        self.photo_strip.pack(fill="x", padx=6)

        self.detail_actions = tk.Frame(self.detail_card, bg=CLR_CARD)
        self.detail_actions.pack(fill="x", padx=10, pady=(8, 0))
        # 设计稿同款 2×2 动作区：¥出售 / 编辑 / 打印标签 / 退回制作
        # 用抗锯齿圆角图片按钮（ttk 方角细边框跟设计稿差距大，v1.46.1 换 ImgBtn）
        _bw = int((300 - 20 - 8) / 2)          # 抽屉内宽 280，列间距 8 → 每列 136
        act_specs = [(0, 0, "¥ 出售", self.sell_selected, "accent"),
                     (0, 1, "编辑", self.edit_selected, "outline"),
                     (1, 0, "打印标签", self.print_label, "outline"),
                     (1, 1, "退回制作", self.goto_workflow_back, "outline")]
        self._act_btns = []
        for r, c, cap, cb, kind in act_specs:
            btn = ImgBtn(self.detail_actions, self, cap, cb, kind=kind,
                         width=_bw, height=int(30 * s))
            kw = {"pady": (8, 0)} if r else {}
            if c:
                kw["padx"] = (8, 0)
            btn.grid(row=r, column=c, sticky="ew", **kw)
            self.detail_actions.columnconfigure(c, weight=1, uniform="act")
            self._act_btns.append(btn)

        self.detail_trend = tk.Frame(self.detail_card, bg=CLR_CARD)
        self.detail_trend.pack(fill="x", padx=10, pady=(10, 0))
        tk.Label(self.detail_trend, text="近 30 天动向", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 9, "bold")).pack(anchor="w")
        self.cv_trend = tk.Canvas(self.detail_trend, height=56, bg=CLR_CARD,
                                  highlightthickness=0)
        self.cv_trend.pack(fill="x", pady=(2, 2))
        # 设计稿同款两行统计：左灰字说明 + 右值
        self.lbl_trend_sale = self._trend_stat_row("近 30 天出售")
        self.lbl_trend_avg = self._trend_stat_row("同类均价")

        self.detail_txt.pack(fill="both", expand=True)
        self._detail_mode_card(False)   # 默认未选中：先显示提示文本区

        # 收起态细条：竖排「详情」二字，点击展开抽屉
        self.detail_rail = tk.Frame(parent, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                                    highlightthickness=1, width=int(30 * s),
                                    cursor="hand2")
        self.detail_rail.pack_propagate(False)
        rl = tk.Label(self.detail_rail, text="详情 ▸", bg=CLR_CARD, fg=CLR_MUTED,
                      font=(self.fam, 9), cursor="hand2")
        rl.pack(expand=True)
        for w in (self.detail_rail, rl):
            w.bind("<Button-1>", self._open_detail_drawer)
            w.bind("<Enter>", lambda e: self._rail_hover(True))
            w.bind("<Leave>", lambda e: self._rail_hover(False))

        self._detail_pack_apply()

    def _detail_mode_card(self, on):
        """抽屉内容模式切换：单条记录走卡片（字段/动作/动向），否则走文本区。"""
        for w in (self.detail_rows, self.photo_strip, self.detail_actions,
                  self.detail_trend, self.detail_txt):
            try:
                w.pack_forget()
            except Exception:
                pass
        if on:
            self.detail_rows.pack(fill="x", padx=10, pady=(2, 4))
            self.photo_strip.pack(fill="x", padx=6)
            self.detail_actions.pack(fill="x", padx=10, pady=(8, 0))
            self.detail_trend.pack(fill="x", padx=10, pady=(10, 0))
        else:
            self.detail_txt.pack(fill="both", expand=True)

    def _render_card_detail(self, r):
        """单条记录的卡片式字段区（v1.46.1，设计稿同款）。"""
        for w in self.detail_rows.winfo_children():
            w.destroy()
        s = getattr(self, "ui_scale", 1.0)
        wrap = int(170 * s)

        def row(caption, value, bold=False, color=None):
            tk.Frame(self.detail_rows, bg=CLR_BORDER_LT, height=1).pack(fill="x")
            line = tk.Frame(self.detail_rows, bg=CLR_CARD)
            line.pack(fill="x", pady=4)
            tk.Label(line, text=caption, bg=CLR_CARD, fg=CLR_MUTED,
                     font=(self.fam, 9)).pack(side="left")
            tk.Label(line, text=value, bg=CLR_CARD, fg=color or CLR_TEXT,
                     font=(self.fam, 9, "bold") if bold else (self.fam, 9),
                     anchor="e", wraplength=wrap,
                     justify="right").pack(side="right")

        price = float(r.get("price") or 0)
        qty = int(r.get("qty") or 0)
        cost = float(r.get("cost") or 0)
        row("编号", r.get("code") or "无编号", bold=True, color=CLR_ACCENT)
        row("品牌 / 型号", "%s %s" % (r.get("brand") or "", r.get("model") or ""),
            bold=True)
        row("成色", r.get("condition") or "—")
        row("价格", "¥{:,.2f} × {}".format(price, qty), bold=True)
        if cost > 0:
            row("成本", "¥{:,.2f}（毛利 ¥{:,.2f}/件）".format(cost, price - cost))
        row("货架", r.get("shelf") or "—")
        if int(r.get("sold_out") or 0):
            row("状态", "已售完", color=CLR_MUTED)
        else:
            listed = int(r.get("listed") or 0)
            row("状态", "已上架" if listed else "未上架",
                color=CLR_OK if listed else CLR_MUTED)
        remark = str(r.get("remark") or "")
        if remark:
            tk.Frame(self.detail_rows, bg=CLR_BORDER_LT, height=1).pack(fill="x")
            line = tk.Frame(self.detail_rows, bg=CLR_CARD)
            line.pack(fill="x", pady=4)
            tk.Label(line, text="备注", bg=CLR_CARD, fg=CLR_MUTED,
                     font=(self.fam, 9)).pack(side="left")
            tk.Label(line, text=remark, bg=CLR_CARD, fg=CLR_TEXT,
                     font=(self.fam, 9), wraplength=wrap,
                     justify="right").pack(side="right")

    def _trend_stat_row(self, caption):
        """动向区统计行（设计稿同款）：左灰字说明 + 右值，返回值 Label。"""
        row = tk.Frame(self.detail_trend, bg=CLR_CARD)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=caption, bg=CLR_CARD, fg=CLR_MUTED,
                 font=(self.fam, 8)).pack(side="left")
        v = tk.Label(row, text="—", bg=CLR_CARD, fg=CLR_TEXT,
                     font=(self.fam, 8, "bold"))
        v.pack(side="right")
        return v

    def _model_recent_sales(self, model, days=30):
        """同型号近 N 天出售：(日桶件数列表, 总件数, 总金额)；无型号/出错返回 None。"""
        if not model:
            return None
        try:
            start = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
            rows = self.store.conn.execute(
                "SELECT sale_date, qty, total FROM sales "
                "WHERE model = ? AND substr(sale_date, 1, 10) >= ?",
                (str(model), start)).fetchall()
        except Exception:
            return None
        buckets = [0] * days
        tot_qty = 0
        tot_amt = 0.0
        d0 = datetime.strptime(start, "%Y-%m-%d")
        for row in rows:
            try:
                idx = (datetime.strptime(str(row["sale_date"])[:10], "%Y-%m-%d")
                       - d0).days
            except (ValueError, TypeError):
                continue
            if 0 <= idx < days:
                buckets[idx] += int(row["qty"] or 0)
            tot_qty += int(row["qty"] or 0)
            tot_amt += float(row["total"] or 0)
        return buckets, tot_qty, tot_amt

    def _render_card_trend(self, r):
        """近 30 天同型号出售迷你折线 + 两行统计（v1.46.1，设计稿同款）。"""
        cv = self.cv_trend
        cv.delete("all")
        data = self._model_recent_sales(r.get("model"))
        w = cv.winfo_width()
        if w <= 20:
            w = int(264 * getattr(self, "ui_scale", 1.0))
        h = int(cv.cget("height"))
        if data is None:
            cv.create_text(w // 2, h // 2, text="—", fill=CLR_MUTED)
            self.lbl_trend_sale.configure(text="—")
        else:
            buckets, tot_qty, tot_amt = data
            if tot_qty:
                self.lbl_trend_sale.configure(
                    text="{} 件 · ¥{:,.2f}".format(tot_qty, tot_amt))
            else:
                self.lbl_trend_sale.configure(text="暂无出售")
            pad = 6
            n = len(buckets)
            mx = max(buckets) if buckets else 0
            pts = []
            for i, v in enumerate(buckets):
                x = pad + i * (w - 2 * pad) / max(1, n - 1)
                y = (h - pad) - (v / mx) * (h - 2 * pad) if mx else (h - pad)
                pts.append((x, y))
            if mx:
                flat = [c for p in pts for c in p]
                cv.create_polygon([pts[0][0], h - pad] + flat + [pts[-1][0], h - pad],
                                  fill=CLR_ACCENT_LT, outline="")
                cv.create_line(*flat, fill=CLR_ACCENT, width=2, smooth=True)
            else:
                cv.create_line(pad, h - pad, w - pad, h - pad, fill=CLR_BORDER)
        # 同类均价：同品牌+品类在售商品的平均价（排除本条）
        same = [float(x.get("price") or 0) for x in (self.records or [])
                if x is not r
                and not int(x.get("sold_out") or 0)
                and (x.get("brand") or "") == (r.get("brand") or "")
                and (x.get("category") or "") == (r.get("category") or "")]
        if same:
            self.lbl_trend_avg.configure(text="¥{:,.2f}".format(sum(same) / len(same)))
        else:
            self.lbl_trend_avg.configure(text="—")

    def print_label(self):
        """打印标签（v1.46.1）：PIL 画一张标签 PNG → 系统「打印」动词。"""
        recs = self._selected_records()
        if len(recs) != 1:
            self._status("选中一条记录后再打印标签")
            return
        r = recs[0]
        import tempfile
        try:
            from PIL import Image, ImageDraw, ImageFont

            def _font(sz):
                for name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
                    try:
                        return ImageFont.truetype(name, sz)
                    except Exception:
                        continue
                return ImageFont.load_default()

            img = Image.new("RGB", (420, 300), "#FFFFFF")
            d = ImageDraw.Draw(img)
            f_big, f_mid, f_s = _font(30), _font(18), _font(15)
            d.text((24, 20), r.get("code") or "无编号", font=f_big, fill="#1F2A37")
            d.text((24, 68), "%s %s" % (r.get("brand") or "", r.get("model") or ""),
                   font=f_mid, fill="#1F2A37")
            d.text((24, 104), "成色：%s" % (r.get("condition") or "—"),
                   font=f_s, fill="#6B7A8F")
            d.text((24, 132), "价格：¥%s × %s" % (self.fmt("price", r),
                                                  r.get("qty") or 0),
                   font=f_s, fill="#1F2A37")
            d.text((24, 160), "货架：%s" % (r.get("shelf") or "—"),
                   font=f_s, fill="#6B7A8F")
            d.line((24, 196, 396, 196), fill="#DCE3ED", width=1)
            d.text((24, 210), datetime.now().strftime("%Y-%m-%d %H:%M"),
                   font=f_s, fill="#6B7A8F")
            d.text((24, 238), "仓管家 · 库存标签", font=f_s, fill="#94A3B8")
            fd, path = tempfile.mkstemp(prefix="cgm_label_", suffix=".png")
            os.close(fd)
            img.save(path)
        except Exception as e:
            self._status("生成标签失败：%s" % e)
            return
        try:
            os.startfile(path, "print")   # 走系统关联的「打印」动词
            self._status("已发送打印：%s" % (r.get("code") or ""))
        except Exception:
            os.startfile(path)            # 兜底：打开图片手动打印
            self._status("已打开标签图片（未找到默认打印机，可手动打印）")

    def goto_workflow_back(self):
        """退回制作（v1.46.1）：跳到制作流程页并按本条编号筛选出对应单据。"""
        recs = self._selected_records()
        if len(recs) != 1:
            self._status("选中一条记录后再退回制作")
            return
        code = recs[0].get("code") or ""
        try:
            self.nb.select(self.tab_workflow)
            self.tab_workflow.var_kw.set(code)
            self.tab_workflow.refresh_rows()
            self._status("已按编号「%s」筛出制作单，选中后点「◂ 退回」" % code)
        except Exception as e:
            self._status("打开制作流程失败：%s" % e)

    def _detail_pack_apply(self):
        """按开关现状 pack 抽屉或细条（建界面与切换共用）。"""
        if self.var_show_detail.get():
            self.detail_card.pack(side="right", fill="y", padx=(10, 0))
        else:
            self.detail_rail.pack(side="right", fill="y")

    def _close_detail_drawer(self):
        self.var_show_detail.set(False)
        self._toggle_detail()

    def _open_detail_drawer(self, _e=None):
        if not self.var_show_detail.get():
            self.var_show_detail.set(True)
            self._toggle_detail()

    def _rail_hover(self, on):
        bg = CLR_SIDE_HV if on else CLR_CARD
        try:
            self.detail_rail.configure(bg=bg)
            for c in self.detail_rail.winfo_children():
                c.configure(bg=bg)
        except Exception:
            pass

    def _build_kpi(self, parent):
        """KPI 卡片行（v1.46.3，设计稿同款 4 卡）。

        在库件数 / 库存货值（成本）/ 低库存预警 / 今日出售（含近 14 天
        出售金额迷你折线）。低库存卡整卡可点 → 切换「只看低库存」。
        """
        row = tk.Frame(parent, bg=CLR_BG)
        row.pack(fill="x", pady=(0, 8))
        self._kpi_row = row
        self.kpi_vals = {}
        self.kpi_units = {}
        self.kpi_subs = {}       # key -> (灰字 Label, 彩色span Label)
        # (key, 标题, 设计稿 --kc 色条颜色)
        specs = [("count", "在库件数", "#2563EB"),
                 ("val", "库存货值（成本）", "#7C3AED"),
                 ("low", "低库存预警", "#D97706"),
                 ("today", "今日出售", "#16A34A")]
        for i, (key, cap, kc) in enumerate(specs):
            card = tk.Frame(row, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                            highlightthickness=1,
                            cursor="hand2" if key == "low" else "arrow")
            card.pack(side="left", fill="both", expand=True,
                      padx=(0 if i == 0 else 8, 0))
            # 设计稿 ::before：左缘 3px 彩色竖条
            tk.Frame(card, bg=kc, width=3).pack(side="left", fill="y")
            body = tk.Frame(card, bg=CLR_CARD)
            body.pack(side="left", fill="both", expand=True)
            tk.Label(body, text=cap, bg=CLR_CARD, fg=CLR_MUTED,
                     font=(self.fam, 9)).pack(anchor="w", padx=14, pady=(9, 0))
            vrow = tk.Frame(body, bg=CLR_CARD)
            vrow.pack(anchor="w", padx=14, pady=(2, 0))
            val = tk.Label(vrow, text="—", bg=CLR_CARD, fg=CLR_TEXT,
                           font=(self.fam, 16, "bold"))
            val.pack(side="left")
            unit = tk.Label(vrow, text="", bg=CLR_CARD, fg=CLR_MUTED,
                            font=(self.fam, 9))
            unit.pack(side="left", padx=(3, 0), pady=(5, 0))
            # 副行（kpi-t）：灰字 + 彩色强调字
            srow = tk.Frame(body, bg=CLR_CARD)
            srow.pack(anchor="w", padx=14, pady=(4, 9))
            sub1 = tk.Label(srow, text="", bg=CLR_CARD, fg=CLR_MUTED,
                            font=(self.fam, 8))
            sub1.pack(side="left")
            sub2 = tk.Label(srow, text="", bg=CLR_CARD, fg=CLR_MUTED,
                            font=(self.fam, 8, "bold"))
            sub2.pack(side="left")
            self.kpi_vals[key] = val
            self.kpi_units[key] = unit
            self.kpi_subs[key] = (sub1, sub2)
        # 「今日出售」卡右侧：近 14 天出售金额迷你折线（设计稿 spark 同款）
        today_card = self.kpi_vals["today"].master.master.master
        self.kpi_spark = tk.Canvas(today_card, width=86, height=30,
                                   bg=CLR_CARD, highlightthickness=0)
        self.kpi_spark.pack(side="right", padx=(0, 10), pady=10)
        # 低库存卡整卡可点 → 切换「只看低库存」（递归挂绑全部子件）
        low_card = self.kpi_vals["low"].master.master.master

        def _bind_all(w):
            w.bind("<Button-1>", self._kpi_low_click)
            for c in w.winfo_children():
                _bind_all(c)

        _bind_all(low_card)

    def _toggle_filter_panel(self):
        """显示/隐藏左侧筛选面板（v1.46.3，默认收起对齐设计稿），记忆偏好。"""
        side = getattr(self, "frm_filter_panel", None)
        if side is None:
            return
        if side.winfo_ismapped():
            side.pack_forget()
            show = False
        else:
            before = getattr(self, "_body_main_holder", None)
            if before is not None and before.winfo_ismapped():
                side.pack(side="left", fill="y", before=before)
            else:
                side.pack(side="left", fill="y")
            show = True
        self.settings["filter_panel"] = show
        self._save_settings()

    def _kpi_low_click(self, _e=None):
        """点 KPI「低库存预警」卡 ⇄ 勾选「只看低库存」并重筛。"""
        self.var_low_only.set(not bool(self.var_low_only.get()))
        self.apply_filters()

    def _today_sales(self):
        """今日出售：(金额, 件数, 毛利)；sales 表无数据/出错返回 (0, 0, 0.0)。"""
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            rows = self.store.conn.execute(
                "SELECT qty, total, cost FROM sales "
                "WHERE substr(sale_date, 1, 10) = ?", (today,)).fetchall()
        except Exception:
            return 0.0, 0, 0.0
        amt = sum(float(r["total"] or 0) for r in rows)
        qty = sum(int(r["qty"] or 0) for r in rows)
        profit = sum(float(r["total"] or 0) - float(r["cost"] or 0) * int(r["qty"] or 0)
                     for r in rows)
        return amt, qty, profit

    def _sales_spark(self, days=14):
        """近 N 天每日出售金额列表（今日为最后一天）；出错返回 None。"""
        try:
            start = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
            rows = self.store.conn.execute(
                "SELECT sale_date, total FROM sales "
                "WHERE substr(sale_date, 1, 10) >= ?", (start,)).fetchall()
        except Exception:
            return None
        buckets = [0.0] * days
        d0 = datetime.strptime(start, "%Y-%m-%d")
        for row in rows:
            try:
                idx = (datetime.strptime(str(row["sale_date"])[:10], "%Y-%m-%d")
                       - d0).days
            except (ValueError, TypeError):
                continue
            if 0 <= idx < days:
                buckets[idx] += float(row["total"] or 0)
        return buckets

    def _update_kpi(self):
        """刷新 KPI 卡片（v1.46.3 设计稿口径：件数/成本货值/低库存/今日出售）。"""
        if not getattr(self, "kpi_vals", None):
            return
        shown = len(getattr(self, "filtered", None) or [])
        total = len(getattr(self, "records", None) or [])
        rows = self.filtered or []
        qty = sum(int(r.get("qty") or 0) for r in rows)
        models = len({str(r.get("model") or "").strip()
                      for r in rows} - {""})
        cost_val = sum(float(r.get("cost") or 0) * int(r.get("qty") or 0)
                       for r in rows)
        price_val = sum(float(r.get("price") or 0) * int(r.get("qty") or 0)
                        for r in rows)
        soldout = sum(1 for r in rows if int(r.get("sold_out") or 0))
        thr = int(getattr(self, "low_threshold", 0) or 0)
        low = sum(1 for r in rows
                  if not int(r.get("sold_out") or 0)
                  and int(r.get("qty") or 0) <= thr) if thr > 0 else 0
        amt, tqty, profit = self._today_sales()
        s1, s2 = self.kpi_subs["count"]
        s1.configure(text="命中 {:,} / 共 {:,} 条".format(shown, total))
        s2.configure(text="", fg=CLR_MUTED)
        self.kpi_vals["count"].configure(text="{:,}".format(qty))
        self.kpi_units["count"].configure(text="件 · {:,} 个型号".format(models))
        v = self.kpi_vals["val"]
        v.configure(text="¥{:,.0f}".format(cost_val))
        self.kpi_units["val"].configure(text="")
        self.kpi_subs["val"][0].configure(text="售价货值 ")
        self.kpi_subs["val"][1].configure(text="¥{:,.0f}".format(price_val),
                                          fg="#7C3AED")
        lv, lu = self.kpi_vals["low"], self.kpi_units["low"]
        l1, l2 = self.kpi_subs["low"]
        l1.configure(text="{:,} 项已售完 · ".format(soldout))
        if low:
            lv.configure(text="{:,}".format(low), fg=CLR_WARN)
            lu.configure(text="项 低于阈值", fg=CLR_WARN)
            l2.configure(text="点击筛选 →", fg=CLR_WARN)
        else:
            lv.configure(text="0", fg=CLR_MUTED)
            lu.configure(text="项 低于阈值", fg=CLR_MUTED)
            l2.configure(text="点击筛选 →", fg=CLR_MUTED)
        t = self.kpi_vals["today"]
        t.configure(text="¥{:,.0f}".format(amt))
        self.kpi_units["today"].configure(text="· {:,} 件".format(tqty))
        t1, t2 = self.kpi_subs["today"]
        t1.configure(text="毛利 ")
        t2.configure(text="¥{:,.0f}（{:.1f}%）".format(profit,
                    profit / amt * 100 if amt else 0.0), fg="#16A34A")
        self._render_kpi_spark()

    def _render_kpi_spark(self):
        """「今日出售」卡右侧近 14 天出售金额折线（设计稿 spark 同款）。"""
        cv = self.kpi_spark
        cv.delete("all")
        data = self._sales_spark(14)
        if data is None:
            return
        w = cv.winfo_width()
        if w <= 20:
            w = 86
        h = 30
        mx = max(data)
        pad = 3
        pts = []
        n = len(data)
        for i, v in enumerate(data):
            x = pad + i * (w - 2 * pad) / max(1, n - 1)
            y = (h - pad) - (v / mx) * (h - 2 * pad) if mx else (h - pad)
            pts.append((x, y))
        flat = [c for p in pts for c in p]
        color = "#16A34A" if mx else CLR_BORDER
        cv.create_line(*flat, fill=color, width=2, smooth=True,
                       capstyle="round")

    def _update_summary(self):
        """刷新表尾汇总条（数据来自 self.filtered 与当前选中行）。"""
        if not getattr(self, "lbl_sum_hit", None):
            return
        shown = len(getattr(self, "filtered", None) or [])
        total = len(getattr(self, "records", None) or [])
        qty = sum(int(r.get("qty") or 0) for r in (self.filtered or []))
        val = sum(float(r.get("price") or 0) * int(r.get("qty") or 0)
                  for r in (self.filtered or []))
        sel = len(self.tree.selection()) if getattr(self, "tree", None) else 0
        if sel:
            self.lbl_sum_sel.configure(text="已选 %d 行" % sel, fg=CLR_ACCENT)
        else:
            self.lbl_sum_sel.configure(text="未选中", fg=CLR_MUTED)
        self.lbl_sum_hit.configure(text="命中 %s / %s 条"
                                   % ("{:,}".format(shown), "{:,}".format(total)))
        self.lbl_sum_qty.configure(text="数量合计 %s 件" % "{:,}".format(qty))
        self.lbl_sum_val.configure(text="货值 ¥%s" % "{:,.2f}".format(val))

    def _build_statusbar(self):
        bar = tk.Frame(self.root, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                       highlightthickness=1)
        bar.pack(fill="x", side="bottom")
        inner = tk.Frame(bar, bg=CLR_CARD)
        inner.pack(fill="x", padx=12, pady=4)
        self.lbl_status = tk.Label(inner, text="就绪", bg=CLR_CARD, fg=CLR_MUTED,
                                   font=(self.fam, 9), anchor="w")
        self.lbl_status.pack(side="left")
        self.pbar = ttk.Progressbar(inner, mode="indeterminate", length=140)
        self.lbl_db = tk.Label(inner, text="数据文件：%s" % self.db_path, bg=CLR_CARD,
                               fg=CLR_MUTED, font=(self.fam, 8))
        self.lbl_db.pack(side="right", padx=(0, 16))

    # ============================================================ 数据
    def load_data(self, first=False):
        try:
            self.records = self.store.all_records()
        except Exception as e:
            messagebox.showerror("读取失败", "无法读取数据库：\n%s" % e, parent=self.root)
            self.records = []
        try:
            self._photo_codes = self.store.photo_codes("item")   # 📷 指示列数据源
        except Exception:
            self._photo_codes = set()
        self._load_prefs()
        self._reload_choices()
        self.apply_filters(keep_page=first)
        self._status("已载入 %d 条记录" % len(self.records))

    def _load_prefs(self):
        """读取随仓库保存的偏好（低库存阈值、高亮开关、月度销售目标）。"""
        self.low_threshold = int(self.store.get_num("low_stock_threshold", 3))
        # 手动上色的单元格（随仓库保存在 meta 里）
        self.cell_colors = self._load_cell_colors()
        try:
            self.var_low_hl.set(bool(int(self.store.get_num("low_stock_highlight", 0))))
        except Exception:
            pass
        try:
            self.var_unlisted_hl.set(bool(int(self.store.get_num("unlisted_shade", 1))))
        except Exception:
            pass
        try:
            self.lbl_low.configure(text="≤%d 件" % self.low_threshold)
        except Exception:
            pass

    def _reload_choices(self):
        mapping = {
            "brand": self.store.distinct("brand"),
            "category": self.store.distinct("category"),
            "condition": self.store.distinct("condition"),
            "shelf": self.store.distinct("shelf"),
        }
        for key, vals in mapping.items():
            cur = self.f_vars[key].get()
            opts = ["全部"] + list(vals)
            self.f_combos[key]["values"] = opts
            if cur not in opts:
                self.f_vars[key].set("全部")
        self.lst_values = ["全部", "已上架", "未上架", "已售完"]
        self.f_combos["listed"]["values"] = self.lst_values

    def _debounce_apply(self):
        if self._debounce:
            try:
                self.root.after_cancel(self._debounce)
            except Exception:
                pass
        self._debounce = self.root.after(320, self.apply_filters)

    def apply_filters(self, keep_page=False):
        kw = (self.var_kw.get() or "").strip().lower()
        f = {k: self.f_vars[k].get() for k in self.f_vars}
        try:
            pmin = float(self.var_pmin.get()) if self.var_pmin.get().strip() else None
        except ValueError:
            pmin = None
        try:
            pmax = float(self.var_pmax.get()) if self.var_pmax.get().strip() else None
        except ValueError:
            pmax = None

        low_only = bool(getattr(self, "var_low_only", None) and self.var_low_only.get())
        thr = int(getattr(self, "low_threshold", 3) or 0)
        # 品牌/品类/成色/货架：手动输入也支持（不区分大小写包含匹配，空或「全部」= 不过滤）
        ftext = {}
        for fkey in ("brand", "category", "condition", "shelf"):
            v = (f[fkey] or "").strip().lower()
            ftext[fkey] = v if v and v != "全部" else None
        out = []
        for r in self.records:
            if low_only:
                if int(r.get("sold_out") or 0):
                    continue
                if thr <= 0 or int(r.get("qty") or 0) > thr:
                    continue
            if ftext["brand"] and ftext["brand"] not in str(r.get("brand") or "").lower():
                continue
            if ftext["category"] and ftext["category"] not in str(r.get("category") or "").lower():
                continue
            if ftext["condition"] and ftext["condition"] not in str(r.get("condition") or "").lower():
                continue
            # 多货架记录（「6排A-3 / 7排A-1」）按拆分后的任一货架位命中
            if ftext["shelf"] and not any(
                    ftext["shelf"] in p.lower() for p in shelf_parts(r.get("shelf"))):
                continue
            if f["listed"] != "全部":
                sold = int(r.get("sold_out") or 0)
                if f["listed"] == "已售完":
                    if not sold:
                        continue
                else:
                    want = 1 if f["listed"] == "已上架" else 0
                    if sold or int(r.get("listed") or 0) != want:
                        continue
            price = float(r.get("price") or 0)
            if pmin is not None and price < pmin:
                continue
            if pmax is not None and price > pmax:
                continue
            if kw:
                if self.search_scope == "key":     # 只看编号与型号（大库时更快）
                    keys = ("code", "model")
                else:
                    keys = ("code", "brand", "category", "model",
                            "condition", "shelf", "remark")
                blob = " ".join(str(r.get(k) or "") for k in keys).lower()
                if kw not in blob:
                    continue
            out.append(r)

        self.filtered = self._sort(out)
        if not keep_page:
            self.page = 1
        self.render_page()
        self._update_side_stats()
        self._update_filter_chips()

    def _update_filter_chips(self):
        """筛选回显条（v1.46.2，设计稿 fchip 同款）：列出激活筛选，点胶囊移除。"""
        if not getattr(self, "frm_chips", None):
            return
        for w in self.frm_chips.winfo_children():
            w.destroy()
        self._chip_imgs = []
        chips = []                                   # (文字, 清除函数)

        def add(label, var, default):
            chips.append((label, lambda v=var, d=default: (v.set(d), self.apply_filters())))

        kw = (self.var_kw.get() or "").strip()
        if kw:
            add("关键词：" + kw, self.var_kw, "")
        names = {"brand": "品牌", "category": "品类",
                 "condition": "成色", "shelf": "货架"}
        for key, cname in names.items():
            v = (self.f_vars[key].get() or "").strip()
            if v and v != "全部":
                add("%s：%s" % (cname, v), self.f_vars[key], "全部")
        lv = self.f_vars["listed"].get()
        if lv != "全部":
            add("状态：" + lv, self.f_vars["listed"], "全部")
        try:
            if self.var_pmin.get().strip():
                add("价格 ≥ " + self.var_pmin.get().strip(), self.var_pmin, "")
        except Exception:
            pass
        try:
            if self.var_pmax.get().strip():
                add("价格 ≤ " + self.var_pmax.get().strip(), self.var_pmax, "")
        except Exception:
            pass
        if getattr(self, "var_low_only", None) and self.var_low_only.get():
            chips.append(("只看低库存", lambda: (self.var_low_only.set(False),
                                                 self.apply_filters())))
        if not chips:
            return
        for text, fn in chips:
            chip = Chip(self.frm_chips, self, text, fn)
            chip.pack(side="left", padx=(0, 6))
            self._chip_imgs.append(chip)

    def _sort(self, rows):
        key = self.sort_key
        if not key:
            return rows
        field = "id" if key == "new" else key
        t = FIELD_TYPE.get(field, "int")

        def kf(r):
            v = r.get(field)
            if t in ("money", "int", "bool"):
                try:
                    return float(v or 0)
                except (TypeError, ValueError):
                    return 0.0
            return str(v or "").lower()

        try:
            return sorted(rows, key=kf, reverse=self.sort_desc)
        except Exception:
            return rows

    def _set_page_size(self, val):
        self.page_size = 0 if str(val) == "全部" else int(val)
        self.var_psize.set(str(val))
        self.page = 1
        self.render_page()

    def goto_page(self, p):
        self.page = max(1, int(p))
        self.render_page()
        self.tree.yview_moveto(0)

    def _goto_last_page(self):
        """跳到最后一页并滚到底部（默认升序时，最新/新增的记录在末尾）。"""
        self.page = 10 ** 9
        self.render_page()          # render_page 内部会把页码钳制到有效范围
        self.tree.yview_moveto(1.0)

    def _focus_record(self, rid):
        """定位到指定记录：必要时翻到它所在的页，然后选中并滚动可见。"""
        iid = str(rid)
        if iid in self.by_id:
            self.tree.selection_set(iid)
            self.tree.see(iid)
            return True
        ids = [str(r["id"]) for r in self.filtered]
        if iid not in ids:
            return False
        if self.page_size:
            self.page = ids.index(iid) // self.page_size + 1
            self.render_page()
        iid = str(rid)
        if iid in self.by_id:
            self.tree.selection_set(iid)
            self.tree.see(iid)
            return True
        return False

    # ------------------------------------------------------------ 渲染
    def _cols(self):
        return [c for c in FIELD_KEYS if c in self.visible_cols]

    def _setup_columns(self):
        cols = self._cols()
        # v1.46.2：首列复选框（设计稿同款），镜像/点选行选中状态
        tree_cols = ["_chk"] + cols + ["_photos"]   # 末尾：照片指示列（📷）
        if list(self.tree["columns"]) != tree_cols:
            self.tree["columns"] = tree_cols
        titles = self.store.col_titles()      # 手机端/电脑端共享的自定义列题
        # v1.46.7：表头字形「☑」去掉，改由 gridlines 覆盖层画设计稿同款
        # 圆角复选框（全选态蓝底白勾），点击仍走 _toggle_check_all
        self.tree.heading("_chk", text="", command=self._toggle_check_all)
        self.tree.column("_chk", width=int(36 * self.ui_scale),
                         minwidth=int(30 * self.ui_scale),
                         anchor="center", stretch=False)
        for c in cols:
            arrow = ""
            if self.sort_key == c:
                arrow = " ▼" if self.sort_desc else " ▲"
            elif self.sort_key == "new" and c == "code":
                arrow = " ⇣"      # 最新添加：编号列给个提示，说明当前按 id 倒序
            self.tree.heading(c, text=(titles.get(c) or FIELD_LABEL[c]) + arrow,
                              command=lambda cc=c: self.sort_column(cc))
            self.tree.column(c, width=int(FIELD_WIDTH[c] * self.ui_scale),
                             minwidth=int(60 * self.ui_scale),
                             anchor=FIELD_ANCHOR[c], stretch=(c in ("remark",)))
        self.tree.heading("_photos", text="📷")
        self.tree.column("_photos", width=int(46 * self.ui_scale),
                         minwidth=int(40 * self.ui_scale),
                         anchor="center", stretch=False)

    @staticmethod
    def fmt(field, rec):
        v = rec.get(field)
        t = FIELD_TYPE[field]
        if t == "bool":
            if int(rec.get("sold_out") or 0):
                return "已售完"
            return LISTED_TEXT.get(int(v or 0), "未上架")
        if t == "money":
            return "%.2f" % float(v or 0)
        if t == "int":
            return str(int(v or 0))
        return "" if v is None else str(v)

    def render_page(self):
        self._setup_columns()
        # 重新渲染后原有的框选区块已失效，清掉避免复制到错行
        self._drag_anchor = None
        self._drag_block = None
        self._block_preview = None
        # 行全部重建（划过高亮已移除，出售页仍有各自的重置逻辑）
        if self.hover:
            self.hover.reset()
        prev_sel = set(self.tree.selection())   # 重建后尽量保住选中（复选框列）
        self.tree.delete(*self.tree.get_children())
        total = len(self.filtered)
        size = self.page_size or total or 1
        pages = max(1, int(math.ceil(total / float(size)))) if total else 1
        self.page = min(max(1, self.page), pages)
        start = 0 if not self.page_size else (self.page - 1) * self.page_size
        end = total if not self.page_size else start + self.page_size
        cols = self._cols()
        self.by_id = {}
        hl = self._low_hl_on()
        un_hl = self._unlisted_hl_on()
        zebra = self._zebra_on()
        for i, rec in enumerate(self.filtered[start:end]):
            rid = str(rec["id"])
            self.by_id[rid] = rec
            tags = ["odd"] if (zebra and i % 2) else []
            if int(rec.get("sold_out") or 0):
                tags.append("sold")          # 已售完：灰显
            else:
                # 下架灰显（后加的 low/oos 会覆盖灰底，低库存橙色优先）
                if un_hl and not int(rec.get("listed") or 0):
                    tags.append("unlisted")
                if hl:
                    q = int(rec.get("qty") or 0)
                    thr = int(getattr(self, "low_threshold", 0) or 0)
                    if q == 0:
                        tags.append("oos")
                    elif 0 < thr and q <= thr:
                        tags.append("low")   # 低库存：橙色底提醒补货
            self.tree.insert("", "end", iid=rid,
                             values=([""]   # v1.46.3 复选框由覆盖层绘制
                                     + [("" if c == "listed" else self.fmt(c, rec))
                                        for c in cols]
                                     + ["📷" if (rec.get("code") or "")
                                        in getattr(self, "_photo_codes", ()) else ""]),
                             tags=tuple(tags))
        if prev_sel:
            self.tree.selection_set([r for r in prev_sel if r in self.by_id])
        # v1.46.4：数字分页钮（替换原「共 x 条 · 第 x/y 页」文字 + 首末页按钮）
        self._update_pager(pages)
        self._update_detail()
        self._paint_overlays()
        self._decor_soon()          # 行重建后重排网格线（等 bbox 稳定）

    def sort_column(self, col):
        if self.sort_key == col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key, self.sort_desc = col, False
        self.filtered = self._sort(self.filtered)
        self.render_page()

    def _update_side_stats(self):
        total = len(self.records)
        shown = len(self.filtered)
        listed = sum(1 for r in self.filtered if int(r.get("listed") or 0))
        qty = sum(int(r.get("qty") or 0) for r in self.filtered)
        val = sum(float(r.get("price") or 0) * int(r.get("qty") or 0) for r in self.filtered)
        thr = int(getattr(self, "low_threshold", 0) or 0)
        # 与「只看低库存」筛选口径一致：排除已售完，数量为 0（缺货）也计入
        low = sum(1 for r in self.filtered
                  if not int(r.get("sold_out") or 0)
                  and int(r.get("qty") or 0) <= thr) if thr > 0 else 0
        self.lbl_side.configure(
            text="命中 %s / %s 条\n已上架 %s 条\n库存合计 %s 件\n货值 ¥%s%s"
                 % ("{:,}".format(shown), "{:,}".format(total), "{:,}".format(listed),
                    "{:,}".format(qty), "{:,.2f}".format(val),
                    ("\n低库存 %d 条" % low) if low else ""))
        # v1.46.0：表尾汇总条 + 侧栏「库存列表」低库存角标
        try:
            self._update_summary()
        except Exception:
            pass
        # v1.46.1：KPI 卡片行
        try:
            self._update_kpi()
        except Exception:
            pass
        # v1.46.4：侧栏数字角标（设计稿同款）：库存总数 / 待转入 / 应收客户 / 进行中流程
        try:
            self._update_nav_badges()
        except Exception:
            pass

    def _update_nav_badges(self):
        """左侧导航数字角标（v1.46.4，设计稿同款）。

        库存列表 = 记录总数；手机数据 = App 未转入库存的条数；
        客户管理 = 有应收挂账的客户数；制作流程 = 进行中的流程数。
        角标为 0 时隐藏（设计稿只给非零项画角标）。
        页码用 nb.index(frame) 现算，避免硬编码页序。
        """
        def _set(frame, n):
            try:
                idx = self.nb.index(frame)
                self.nav.set_badge(idx, str(n) if n else None)
            except Exception:
                pass
        _set(self.tab_inv, len(self.records))
        try:
            n = self.store.conn.execute(
                "SELECT COUNT(*) FROM phone_items "
                "WHERE COALESCE(transferred,0)=0 AND COALESCE(sold_out,0)=0"
            ).fetchone()[0]
            _set(self.tab_phone, n)
        except Exception:
            pass
        try:
            n = len(self.store.sales_unpaid().get("buyers") or [])
            _set(self.tab_customer, n)
        except Exception:
            pass
        try:
            n = self.store.conn.execute(
                "SELECT COUNT(*) FROM workflows "
                "WHERE COALESCE(status,'active')='active'"
            ).fetchone()[0]
            _set(self.tab_workflow, n)
        except Exception:
            pass

    # ------------------------------------------------------------ 选中
    def _selected_records(self):
        out = []
        for iid in self.tree.selection():
            r = self.by_id.get(str(iid))
            if r:
                out.append(r)
        return out

    def on_select(self, _e=None):
        self._update_detail()
        # v1.45.5：多选时状态栏显示计数（选 1 行不打扰，0 行是 refresh 清空不刷）
        n = len(self.tree.selection())
        if n >= 2:
            self._status("已选 %d 行" % n)
        # v1.46.0：表尾汇总条同步已选行数
        try:
            self._update_summary()
        except Exception:
            pass

    def _update_detail(self):
        blk = self._block_preview
        if blk:
            rows = [i for i in blk["rows"] if i in self.by_id]
            if rows:
                blk["rows"] = rows
                self._render_block_detail(blk)
                return
            self._block_preview = None
        recs = self._selected_records()
        self.detail_txt.configure(state="normal")
        self.detail_txt.delete("1.0", "end")
        if not recs:
            self.lbl_detail_title.configure(text="未选中记录")
            try:
                self.photo_strip.set_code(None)
            except Exception:
                pass
            self._detail_mode_card(False)
            self.detail_txt.insert("end", "在上方表格中单击任意一行查看完整字段，内容可直接选中复制。\n",
                                   "k")
            self.detail_txt.insert("end", "在表格里按住鼠标左键划过若干单元格即可框选区块，"
                                          "松开鼠标自动复制，内容同时显示在这里。", "k")
        elif len(recs) == 1:
            # v1.46.1：单条记录走卡片模式（字段卡 + 动作 + 30 天动向）
            r = recs[0]
            self.lbl_detail_title.configure(
                text="%s  ·  %s" % (r.get("code") or "无编号", r.get("brand") or ""))
            try:
                self.photo_strip.set_code(r.get("code") or None)
            except Exception:
                pass
            try:
                self._render_card_detail(r)
                self._render_card_trend(r)
                self._detail_mode_card(True)
            except Exception:
                self._detail_mode_card(False)
        else:
            self.lbl_detail_title.configure(text="已选中 %d 条记录" % len(recs))
            try:
                self._detail_mode_card(False)   # 多选走文本区
            except Exception:
                pass
            try:
                self.photo_strip.set_code(None)
            except Exception:
                pass
            self.detail_txt.insert("end", "多选 %d 条记录：\n" % len(recs), "k")
            for r in recs[:40]:
                self.detail_txt.insert(
                    "end", "· %s | %s | ¥%s × %s\n" % (
                        r.get("code") or "-", r.get("brand") or "-",
                        self.fmt("price", r), self.fmt("qty", r)), "v")
            if len(recs) > 40:
                self.detail_txt.insert("end", "… 其余 %d 条略\n" % (len(recs) - 40), "k")

    def _render_block_detail(self, blk):
        """把鼠标框选的区块显示在详情区（这里的文字同样可以用鼠标拖选复制）。"""
        cols = self._cols()
        sel = cols[blk["c0"]:blk["c1"] + 1]
        recs = [self.by_id[i] for i in blk["rows"] if i in self.by_id]
        self._detail_mode_card(False)   # v1.46.1：区块预览走文本区
        self.detail_txt.configure(state="normal")
        self.detail_txt.delete("1.0", "end")
        try:
            self.photo_strip.set_code(None)
        except Exception:
            pass
        self.lbl_detail_title.configure(
            text="已框选 %d 行 × %d 列（鼠标可在此拖选复制）" % (len(recs), len(sel)))
        self.detail_txt.insert("end", "编号：" + "　".join(
            "%s" % (r.get("code") or "-") for r in recs[:6]) +
            ("　…共 %d 条" % len(recs) if len(recs) > 6 else "") + "\n", "k")
        self.detail_txt.insert("end", "\t".join(FIELD_LABEL[c] for c in sel) + "\n", "k")
        for r in recs[:60]:
            self.detail_txt.insert("end", "\t".join(
                self.fmt(c, r).replace("\t", " ").replace("\n", " ") for c in sel) + "\n", "v")
        if len(recs) > 60:
            self.detail_txt.insert("end", "… 其余 %d 行略\n" % (len(recs) - 60), "k")
        if blk.get("copied"):
            self.detail_txt.insert("end", "内容已复制到剪贴板，可直接粘贴进 Excel。\n", "k")
        else:
            self.detail_txt.insert("end", "按 Ctrl+C 复制整块内容，"
                                          "或直接用鼠标在此拖选后复制。\n", "k")
        self.detail_txt.see("1.0")

    def _readonly_key(self, event):
        if (event.state & 0x4) and event.keysym.lower() in ("c", "a", "x"):
            return None
        if event.keysym in ("Left", "Right", "Up", "Down", "Home", "End",
                            "Prior", "Next", "Shift_L", "Shift_R",
                            "Control_L", "Control_R"):
            return None
        return "break"

    def select_all(self):
        self.tree.selection_set(self.tree.get_children())
        self._update_detail()

    # ============================================================ 复制
    def _clip(self, text, msg="已复制到剪贴板"):
        if not text:
            self._status("没有可复制的内容")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self._status("%s（%d 个字符）" % (msg, len(text)))
        except Exception as e:
            self._status("复制失败：%s" % e)

    def _tsv(self, records, cols=None):
        """复制为 TSV（纯数据，不带表头行，可直接粘贴进 Excel）。"""
        cols = cols or self._cols()
        lines = []
        for r in records:
            lines.append("\t".join(self.fmt(c, r).replace("\t", " ").replace("\n", " ")
                                   for c in cols))
        return "\n".join(lines)

    def copy_selected(self):
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要复制的行")
            return
        self._clip(self._tsv(recs), "已复制 %d 行" % len(recs))

    def copy_cell(self):
        col = self._cell_col if self._cell_col in self._cols() else self._cols()[0]
        iid = self.tree.focus()
        rec = self.by_id.get(str(iid))
        if not rec:
            self._status("请先点击要复制的单元格")
            return
        self._clip(self.fmt(col, rec), "已复制「%s」" % FIELD_LABEL[col])

    def copy_row(self):
        iid = self.tree.focus()
        rec = self.by_id.get(str(iid))
        if not rec:
            recs = self._selected_records()
            rec = recs[0] if recs else None
        if not rec:
            self._status("请先选中一行")
            return
        lines = ["%s：%s" % (FIELD_LABEL[k], self.fmt(k, rec)) for k in FIELD_KEYS]
        self._clip("\n".join(lines), "已复制整行")

    def copy_column(self):
        col = self._cell_col if self._cell_col in self._cols() else self._cols()[0]
        recs = self._selected_records() or self.filtered
        self._clip("\n".join(self.fmt(col, r) for r in recs),
                   "已复制「%s」列 %d 项" % (FIELD_LABEL[col], len(recs)))

    def copy_all(self):
        if not self.filtered:
            self._status("没有可复制的数据")
            return
        self._clip(self._tsv(self.filtered), "已复制全部筛选结果 %d 行" % len(self.filtered))

    def copy_block(self, silent=True):
        """复制鼠标拖选出来的单元格区块（可直接粘贴进 Excel）。"""
        blk = self._drag_block or self._block_preview
        if not blk:
            if not silent:
                self._status("没有选中区块")
            return
        cols = self._cols()
        sel = cols[blk["c0"]:blk["c1"] + 1]
        recs = [self.by_id[i] for i in blk["rows"] if i in self.by_id]
        if not recs:
            self._status("选中的内容已不在当前页")
            return
        self._clip(self._tsv(recs, sel),
                   "已复制选中区块（%d 行 × %d 列）" % (len(recs), len(sel)))
        blk["copied"] = True
        self._block_preview = blk
        self._update_detail()

    def copy_detail(self):
        recs = self._selected_records()
        if not recs:
            self._clip(self.detail_txt.get("1.0", "end").strip(), "已复制详情内容")
            return
        if len(recs) == 1:
            r = recs[0]
            self._clip("\n".join("%s：%s" % (FIELD_LABEL[k], self.fmt(k, r)) for k in FIELD_KEYS),
                       "已复制本条记录")
        else:
            self._clip(self._tsv(recs), "已复制 %d 条记录" % len(recs))

    def copy_detail_json(self):
        recs = self._selected_records()
        if not recs:
            self._status("请先选中一行")
            return
        data = recs[0] if len(recs) == 1 else recs
        payload = {k: data.get(k) for k in FIELD_KEYS} if len(recs) == 1 else \
            [{k: r.get(k) for k in FIELD_KEYS} for r in data]
        self._clip(json.dumps(payload, ensure_ascii=False, indent=2), "已复制 JSON")

    def copy_detail_selection(self):
        try:
            sel = self.detail_txt.get("sel.first", "sel.last")
        except tk.TclError:
            sel = self.detail_txt.get("1.0", "end").strip()
        self._clip(sel, "已复制选中内容")

    # ============================================================ 事件
    def _cell_at(self, x, y):
        """把鼠标坐标换算成 (行 iid, 数据列下标)；不在数据单元格上则返回 (None, None)。

        v1.46.2 起用逐列 bbox 精确判定：identify_column 的列边界含分隔符
        （比列宽多约 10px），加了窄的复选框列后会把编码列开头误判过去。
        """
        if self.tree.identify_region(x, y) != "cell":
            return None, None
        iid = self.tree.identify_row(y)
        if not iid:
            return None, None
        for i, c in enumerate(["_chk"] + self._cols()):
            try:
                bb = self.tree.bbox(str(iid), column=c)
            except Exception:
                bb = None
            if bb and bb[0] <= x < bb[0] + bb[2]:
                if c == "_chk":          # 复选框列不算数据格
                    return None, None
                return str(iid), i - 1
        return None, None

    # ---- v1.46.2 复选框列（设计稿同款）----
    def _sync_chk(self):
        """v1.46.3 复选框改覆盖层绘制，格子不再写字；这里只清旧字形。

        选中态由 gridlines._chkbox 直接读 tree.selection()，选中变化时
        <<TreeviewSelect>> 已挂 _decor_soon 触发重排。
        """
        try:
            for iid in self.tree.get_children():
                if self.tree.set(iid, "_chk"):
                    self.tree.set(iid, "_chk", "")
        except Exception:
            pass

    def _chk_toggle_iid(self, iid):
        """复选框贴片点击：切换该行选中，不清其他行（等价 Ctrl+点行）。"""
        iid = str(iid)
        if iid in self.tree.selection():
            self.tree.selection_remove(iid)
        else:
            self.tree.selection_add(iid)
            self.tree.focus(iid)

    def _toggle_check_all(self):
        """点表头复选框：全不选 ⇄ 全选（当前页全部行）。"""
        kids = list(self.tree.get_children())
        if not kids:
            return
        if len(self.tree.selection()) >= len(kids):
            self.tree.selection_remove(*self.tree.selection())
        else:
            self.tree.selection_set(kids)

    def _on_chk_click(self, event):
        """点复选框格：只切换该行选中，不清空其他行（等价 Ctrl+点行）。

        用复选框单元格的实际 bbox 判定（identify_column 边界偏宽，见
        _cell_at 注释），点编码列开头不会误触。
        """
        try:
            if self.tree.identify_region(event.x, event.y) != "cell":
                return False
            iid = self.tree.identify_row(event.y)
            if not iid:
                return False
            bb = self.tree.bbox(str(iid), column="_chk")
        except Exception:
            return False
        if not bb or not (bb[0] <= event.x < bb[0] + bb[2]):
            return False
        iid = str(iid)
        if iid in self.tree.selection():
            self.tree.selection_remove(iid)
        else:
            self.tree.selection_add(iid)
            self.tree.focus(iid)
        return True

    def _row_span(self, iid_a, iid_b):
        """按表格当前显示顺序返回 a、b 两行之间的全部行 iid。"""
        children = self.tree.get_children()
        try:
            i = children.index(iid_a)
            j = children.index(iid_b)
        except ValueError:
            return [iid_b]
        return list(children[min(i, j):max(i, j) + 1])

    def _on_click(self, event, reset_block=True):
        # 记录拖选起点（每次按下都重置上一次的区块选择）
        # reset_block=False 用于右键：右键坐标落在框选区块内时要保住区块，
        # 否则「框选→右键上色」会退化成只给选中行上色
        if reset_block:
            self._drag_anchor = None
            self._drag_block = None
            self._block_preview = None
        # v1.46.2 复选框列：点勾选格只切换该行选中（break 拦掉原生选择行为）
        if self._on_chk_click(event):
            return "break"
        iid, idx = self._cell_at(event.x, event.y)
        if iid is not None:
            self._drag_anchor = (iid, idx)
        if self.tree.identify_region(event.x, event.y) == "cell":
            cols = self._cols()
            if idx is not None and 0 <= idx < len(cols):
                self._cell_col = cols[idx]
            elif iid is None and idx is None:
                # 📷 指示列（_cell_at 对越界列统一返回 None）：单击选中该行
                # 并直接打开照片查看（#1 是复选框列，📷 在 len(cols)+2）
                row = self.tree.identify_row(event.y)
                try:
                    cidx = int(str(self.tree.identify_column(event.x))
                               .replace("#", "")) - 1 - 1   # 去掉复选框列偏移
                except (TypeError, ValueError):
                    cidx = None
                if row and cidx == len(cols):
                    rec = self.by_id.get(str(row))
                    if rec is not None:
                        self.tree.selection_set(str(row))
                        self.tree.focus(str(row))
                        self._open_record_photos(rec)

    def _in_drag_block(self, x, y):
        """右键坐标是否落在当前框选区块内（是则右键不该打散区块）。"""
        blk = self._drag_block or self._block_preview
        if not blk or not blk.get("rows"):
            return False
        iid, idx = self._cell_at(x, y)
        if iid is None:
            return False
        return (str(iid) in [str(r) for r in blk["rows"]]
                and blk["c0"] <= idx <= blk["c1"])

    def _on_drag(self, event):
        """鼠标按住划过单元格：记录选区（行区间 × 列区间）。"""
        if not self._drag_anchor:
            # 按下时落在贴片等控件上、锚点丢失：用当前格子补一个锚点
            iid0, idx0 = self._cell_at(event.x, event.y)
            if iid0 is None:
                return
            self._drag_anchor = (iid0, idx0)
        iid, idx = self._cell_at(event.x, event.y)
        if iid is None:
            return
        a_iid, a_idx = self._drag_anchor
        if iid == a_iid and idx == a_idx:
            return
        rows = self._row_span(a_iid, iid)
        c0, c1 = min(a_idx, idx), max(a_idx, idx)
        self._drag_block = {"rows": rows, "c0": c0, "c1": c1}
        cols = self._cols()
        self._status("已选中区块：%d 行 × %d 列（%s ~ %s）%s" % (
            len(rows), c1 - c0 + 1, FIELD_LABEL[cols[c0]], FIELD_LABEL[cols[c1]],
            "，松开鼠标即复制" if self.var_drag_copy.get() else "，按 Ctrl+C 复制"))

    def _on_drag_end(self, _event=None):
        self._drag_anchor = None
        if not self._drag_block:
            return
        if self.var_drag_copy.get():
            self.copy_block(silent=False)
        else:
            self._drag_block["copied"] = False
            self._block_preview = self._drag_block
            self._update_detail()

    def _on_ctrl_c(self, _event=None):
        if self._drag_block:
            self.copy_block()
            return "break"
        self.copy_selected()
        return "break"

    def _copy_shortcut(self, _event=None):
        """全局 Ctrl+C：按当前标签页把表格内容复制到剪贴板。

        焦点在输入框 / 文本框里时直接放行（走系统自带的文本复制）。
        库存页表格自己有绑定并会中断事件，不会重复复制。
        """
        try:
            w = self.root.focus_get()
        except Exception:
            w = None
        if isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return None
        try:
            idx = self.nb.index(self.nb.select())
        except Exception:
            return None
        if idx == 1:
            self.tab_sales.copy_shortcut()
        elif idx == 2:
            self.tab_out.copy_shortcut()
        elif idx == 0 and w is not self.tree:
            self._on_ctrl_c()
        return "break"

    def _save_drag_copy(self):
        self.settings["drag_copy"] = bool(self.var_drag_copy.get())
        self._save_settings()

    def on_double(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        rec = self.by_id.get(str(iid))
        if not rec:
            return
        try:
            cidx = int(str(self.tree.identify_column(event.x))
                       .replace("#", "")) - 1
        except (TypeError, ValueError):
            cidx = None
        if cidx == len(self._cols()):     # 📷 指示列：双击直接看照片
            self._open_record_photos(rec)
            return
        col = self._cell_col
        if col == "listed":
            m = tk.Menu(self.root, tearoff=0)
            style_menu(m, self.root)
            for text, val in (("已上架", 1), ("未上架", 0)):
                m.add_command(
                    label=text,
                    command=lambda v=val: self._set_one_listed(rec, v))
            m.tk_popup(event.x_root, event.y_root)
            return
        self.edit_record(rec)

    def _set_one_listed(self, rec, val):
        self.store.set_listed([rec["id"]], val)
        rec["listed"] = val
        iid = str(rec["id"])
        self.render_page()
        if iid in self.tree.get_children():
            self.tree.selection_set(iid)
            self.tree.see(iid)
        self._status("已设为「%s」：%s" % (LISTED_TEXT[val], rec.get("code") or ""))

    def on_right_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region == "heading":
            self._show_col_menu(event.x_root, event.y_root,
                                col=self._heading_col_at(event.x))
            return
        if region != "cell":
            return
        iid = self.tree.identify_row(event.y)
        keep_block = self._in_drag_block(event.x, event.y)
        if iid and str(iid) not in self.tree.selection() and not keep_block:
            self.tree.selection_set(str(iid))
        self.tree.focus(iid)
        self._on_click(event, reset_block=not keep_block)
        self._update_detail()

        recs = self._selected_records()
        n = len(recs)
        one = recs[0] if n == 1 else None
        m = tk.Menu(self.root, tearoff=0)
        style_menu(m, self.root)
        blk = self._drag_block or self._block_preview
        if blk:
            bcols = self._cols()
            bsel = bcols[blk["c0"]:blk["c1"] + 1]
            m.add_command(label="复制框选区块（%d 行 × %d 列）" % (len(blk["rows"]), len(bsel)),
                          command=self.copy_block)
        m.add_command(label="复制单元格（%s）" % FIELD_LABEL.get(self._cell_col, ""),
                      command=self.copy_cell)
        m.add_command(label="复制整行（字段: 值）", command=self.copy_row)
        m.add_command(label="复制选中行（%d 行 · 可直接粘贴 Excel）" % n, command=self.copy_selected)
        m.add_command(label="复制「%s」整列" % FIELD_LABEL.get(self._cell_col, ""),
                      command=self.copy_column)
        m.add_command(label="复制全部筛选结果（%d 行）" % len(self.filtered), command=self.copy_all)
        m.add_separator()
        # ---- 手动上色 / 取消颜色（框选区块优先，否则作用于选中行）----
        targets = self._paint_targets()
        if blk:
            tlabel = "框选区块（%d 行 × %d 列）" % (len(blk["rows"]),
                                                  blk["c1"] - blk["c0"] + 1)
        else:
            tlabel = "选中 %d 行（整行）" % n if n else "请先框选或选中行"
        pm = tk.Menu(m, tearoff=0)
        style_menu(pm, self.root)
        for name, colr in self.PAINT_COLORS:
            pm.add_command(label="■ %s" % name, background=colr, foreground=CLR_TEXT,
                           command=lambda c=colr: self.paint_cells(c))
        pm.add_separator()
        pm.add_command(label="自定义颜色…", command=self.pick_cell_color,
                       state="normal" if targets else "disabled")
        pm.add_separator()
        pm.add_command(label="取消选区颜色（%d 个单元格）" % len(targets),
                       command=self.clear_cell_colors,
                       state="normal" if targets else "disabled")
        pm.add_command(label="取消全部颜色…（本仓库所有页）",
                       command=lambda: self.clear_cell_colors(all_rows=True),
                       state="normal" if self.cell_colors else "disabled")
        m.add_cascade(label="区域上色 · %s" % tlabel, menu=pm,
                      state="normal" if targets else "disabled")
        m.add_separator()
        m.add_command(label="采购入库…", command=self.purchase_in,
                      state="normal" if one else "disabled")
        m.add_command(label="登记出售…", command=self.sell_selected,
                      accelerator="Ctrl+D")
        m.add_command(label="登记出库…", command=self.out_stock_selected,
                      accelerator="Ctrl+U",
                      state="normal" if one else "disabled")
        m.add_command(label="编辑该记录", command=self.edit_selected,
                      state="normal" if one else "disabled")
        m.add_command(label="批量修改字段…（%d 行）" % n, command=self.batch_edit,
                      state="normal" if n else "disabled")
        m.add_command(label="上架", command=lambda: self.set_listed(1))
        m.add_command(label="下架", command=lambda: self.set_listed(0))
        m.add_separator()
        m.add_command(label="删除选中（%d · 可回收）" % n, command=self.delete_selected,
                      state="normal" if n else "disabled")
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    def _heading_col_at(self, x):
        """表头 x 坐标 → 数据列名（点在复选框列/照片列/空白返回 None）。"""
        try:
            cid = self.tree.identify_column(x)
        except Exception:
            return None
        cols = ["_chk"] + self._cols() + ["_photos"]
        if str(cid).startswith("#"):
            i = int(str(cid)[1:]) - 1
            if not (0 <= i < len(cols)) or cols[i] == "_chk":
                return None
            return cols[i]
        return cid if cid in FIELD_KEYS else None

    def _show_col_menu(self, x, y, col=None):
        m = tk.Menu(self.root, tearoff=0)
        style_menu(m, self.root)
        if col and self.settings.get("col_rename", True):
            titles = self.store.col_titles()
            cur = titles.get(col)
            m.add_command(
                label="修改「%s」列标题…" % (cur or FIELD_LABEL.get(col, col)),
                command=lambda c=col: self._rename_col_dialog(c))
            if cur:
                m.add_command(
                    label="恢复「%s」默认标题" % FIELD_LABEL.get(col, col),
                    command=lambda c=col: self._reset_col_title(c))
            m.add_separator()
        m.add_command(label="显示全部列", command=self._show_all_cols)
        m.add_separator()
        for k in FIELD_KEYS:
            v = tk.BooleanVar(value=k in self.visible_cols)
            m.add_checkbutton(label=FIELD_LABEL[k], variable=v,
                              command=lambda kk=k, vv=v: self._toggle_col(kk, vv.get()))
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _toggle_col(self, key, on):
        if on and key not in self.visible_cols:
            self.visible_cols = [c for c in FIELD_KEYS if c in self.visible_cols + [key]]
        elif not on and key in self.visible_cols:
            if len(self.visible_cols) <= 1:
                return
            self.visible_cols = [c for c in self.visible_cols if c != key]
        self.render_page()
        self._save_settings()

    def _show_all_cols(self):
        self.visible_cols = list(FIELD_KEYS)
        self.render_page()
        self._save_settings()

    # ------------------------------------------------------------ 列标题改名
    def _reset_col_title(self, col):
        """恢复某列默认标题（本仓库生效；手机端同步）。"""
        if self._guard_write():
            return
        self.store.set_col_titles({col: ""})
        self._setup_columns()
        self._status("已恢复「%s」默认标题" % FIELD_LABEL.get(col, col))

    def _rename_col_dialog(self, col):
        """修改列标题：右键表头进入；只改本仓库（meta），手机端同步生效。"""
        if self._guard_write():
            return
        titles = self.store.col_titles()
        cur = titles.get(col) or FIELD_LABEL.get(col, "")
        win = tk.Toplevel(self.root)
        win.title("修改列标题")
        win.configure(bg=CLR_CARD)
        win.transient(self.root)
        win.resizable(False, False)
        apply_window_icon(win)
        win.grab_set()
        tk.Label(win, text="修改「%s」列标题" % FIELD_LABEL.get(col, col),
                 bg=CLR_CARD, fg=CLR_HEAD_FG,
                 font=(self.fam, 10, "bold")).pack(anchor="w", padx=16,
                                                   pady=(14, 2))
        tk.Label(win, text="只对本仓库生效（手机端同步）；留空 = 恢复默认标题。\n最长 %d 字。"
                 % self.store.COL_TITLE_MAX,
                 bg=CLR_CARD, fg=CLR_MUTED, font=(self.fam, 8),
                 justify="left").pack(anchor="w", padx=16)
        var = tk.StringVar(value=cur)
        ent = tk.Entry(win, textvariable=var, font=(self.fam, 10),
                       bg=CLR_INPUT, fg=CLR_TEXT, relief="solid", bd=1,
                       highlightthickness=0)
        ent.pack(fill="x", padx=16, pady=(8, 0), ipady=4)
        ent.icursor("end")
        ent.focus_set()

        def save(close=True):
            v = var.get().strip()
            if len(v) > self.store.COL_TITLE_MAX:
                messagebox.showwarning("太长了",
                                       "标题最长 %d 个字，请缩短。"
                                       % self.store.COL_TITLE_MAX, parent=win)
                return False
            self.store.set_col_titles({col: v})
            self._setup_columns()
            self._status("列标题已更新：%s"
                         % (v or ("默认（%s）" % FIELD_LABEL.get(col, col))))
            if close:
                win.destroy()
            return True

        rowb = tk.Frame(win, bg=CLR_CARD)
        rowb.pack(fill="x", padx=16, pady=(10, 14))
        ttk.Button(rowb, text="保存", style="Accent.TButton", width=8,
                   command=lambda: save()).pack(side="left")
        ttk.Button(rowb, text="恢复默认", style="Ghost.TButton", width=8,
                   command=lambda: (var.set(""), save())).pack(side="left",
                                                               padx=(8, 0))
        ttk.Button(rowb, text="取消", style="Ghost.TButton", width=8,
                   command=win.destroy).pack(side="left", padx=(8, 0))

        def on_key(e):
            if e.keysym == "Return":
                if save():
                    win.destroy()
                return "break"
            if e.keysym == "Escape":
                win.destroy()
                return "break"

        win.bind("<Key>", on_key)
        ent.bind("<Return>", on_key)
        center_window(win, self.root, size=(360, 190), force=True)

    def _toggle_detail(self):
        # v1.46.1：详情抽屉 ⇄ 收起细条（右侧），替代原表格下方面板
        self.detail_card.pack_forget()
        self.detail_rail.pack_forget()
        self._detail_pack_apply()
        # 抽屉重新 pack 后会排到 expand 表格之后——表格请求宽度大时
        # 会把抽屉饿死（宽度 1 不显示）。把表格挪回 pack 队尾：
        # 顺序恢复为「抽屉先占位 → 表格吃剩余空间」
        try:
            self.table_card.pack_forget()
            self.table_card.pack(side="left", fill="both", expand=True)
        except Exception:
            pass
        self.settings["show_detail"] = self.var_show_detail.get()
        self._save_settings()

    def show_page(self, idx):
        """左侧导航切页入口（nb.select 会自动触发 _on_tab_changed 刷新）。"""
        self.nb.select(idx)

    def nav_add(self, group, frame, label):
        """注册新功能页：Notebook 追加一页 + 左侧导航挂到分组。"""
        idx = self.nb.index("end")
        self.nb.add(frame, text="  %s  " % label)
        self.nav.add_item(group, idx, label)
        return idx

    def _update_topbar_title(self, idx=None):
        """顶栏标题 = 当前页名 + 所属分组（v1.46.0 专业版顶栏）。"""
        if not getattr(self, "lbl_topbar", None):
            return
        if idx is None:
            try:
                idx = self.nb.index(self.nb.select())
            except Exception:
                return
        title, group = None, None
        for g, items in getattr(self.nav, "groups", []):
            for i, label in items:
                if i == idx:
                    title, group = label, g
                    break
            if title:
                break
        if not title:
            try:
                title = str(self.nb.tab(idx, "text")).strip()
            except Exception:
                title = ""
        self.lbl_topbar.configure(text=title)
        self.lbl_topbar_crumb.configure(text=group or "")

    def _update_topbar_share(self):
        """顶栏共享状态（开/关共享后调用；启动时也刷一次）。"""
        if not getattr(self, "lbl_top_share", None):
            return
        try:
            st = self.lan_status()
        except Exception:
            st = {"running": False}
        if st.get("running"):
            n = len(st.get("clients") or [])
            extra = " · %d 台在线" % n if n else ""
            self.lbl_top_share.configure(
                text="● 共享中%s（端口 %s）" % (extra, st.get("port")),
                fg="#15803D")
            try:
                self.nav.set_lan(True, "共享中%s" % extra)
            except Exception:
                pass
        elif st.get("mode") == "client":
            ro = "" if st.get("can_write") else " · 只读"
            self.lbl_top_share.configure(
                text="● 已连接主机%s" % ro, fg="#15803D")
            try:
                self.nav.set_lan(True, "已连接主机%s" % ro)
            except Exception:
                pass
        else:
            self.lbl_top_share.configure(text="○ 共享未开启", fg=CLR_MUTED)
            try:
                self.nav.set_lan(False, "共享未开启")
            except Exception:
                pass

    def _on_tab_changed(self, _e=None):
        try:
            idx = self.nb.index(self.nb.select())
            self.settings["last_page"] = idx      # 启动行为「记住上次页面」用
            try:
                self.nav.set_active(idx)
            except Exception:
                pass
            self._update_topbar_title(idx)
            # 标签顺序：0 库存 / 1 出售 / 2 出库 / 3 分析 / 4 手机 / 5 日志
            if idx == 1:
                self.tab_sales.refresh_tab()
            elif idx == 2:
                self.tab_out.refresh_tab()
            elif idx == 3:
                self.tab_ana.refresh()
            elif idx == 4:
                self.tab_phone.refresh_tab()
            elif idx == 5:
                self._load_log()
            elif idx == 6:
                self.tab_customer.refresh_tab()
            elif idx == 7:
                self.tab_return.refresh_tab()
            elif idx == 8:
                self.tab_profit.refresh_tab()
            elif idx == 9:
                self.tab_stocktake.refresh_tab()
            elif idx == 10:
                self.tab_workflow.refresh_tab()
        except Exception:
            pass

    # ============================================================ CRUD
    def suggestions(self):
        return {"brand": self.store.distinct("brand"),
                "category": self.store.distinct("category"),
                "condition": self.store.distinct("condition"),
                "shelf": self.store.distinct("shelf")}

    def add_record(self):
        if self._guard_write():
            return
        rec = ask_record(self.root, None, self.suggestions(), "新增记录", self.fam,
                         app=self)
        if not rec:
            return
        pending = rec.pop("_pending_photos", [])
        if not rec.get("code"):
            rec["code"] = self.store.generate_codes(1)[0]
        rid = self.store.insert(rec)
        self._save_pending_photos(rec.get("code"), pending)
        self.load_data()
        # 升序排列时新记录在末尾，主动定位过去让用户看到
        if not self._focus_record(rid):
            self._goto_last_page()
        self._status("已新增记录：%s" % (rec.get("code") or ""))

    def _photo_codes_changed(self, kind, code):
        """照片增删后刷新 📷 指示列（不整表重查，只更新集合+当前页）。"""
        if not code:
            return
        if kind == "phone":
            try:
                pt = self.tab_phone
                pt._fill(pt.tree_items, pt.item_rows, pt.PHONE_ITEM_COLS,
                         pt._item_state,
                         photo_codes=self.store.photo_codes("phone"))
            except Exception:
                pass
            return
        if kind == "wf":                  # 制作单照片：刷新列表的 📷 列
            try:
                self.tab_workflow.refresh_rows()
            except Exception:
                pass
            return
        if kind != "item":
            return
        try:
            has = bool(self.store.photos_list("item", code))
        except Exception:
            return
        codes = getattr(self, "_photo_codes", None)
        if codes is None:
            return
        if has and code not in codes:
            codes.add(code)
            self.render_page()
        elif not has and code in codes:
            codes.discard(code)
            self.render_page()

    def _open_record_photos(self, rec):
        """点表格里的 📷 指示：直接打开这条记录的照片查看窗。"""
        code = rec.get("code") or ""
        if not code:
            return
        try:
            names = list(self.store.photos_list("item", code) or [])
        except Exception:
            names = []
        if not names:
            self._status("「%s」暂无照片：选中后可在下方「照片」区添加" % code)
            return
        self.photo_strip.view(names[0])

    def _save_pending_photos(self, code, pending):
        """编辑弹窗里暂存的照片，记录入库后逐张落盘（带进度）。"""
        if not code or not pending:
            return
        import base64 as _b64
        total = len(pending)
        prog = tk.Toplevel(self.root)
        prog.title("保存照片")
        prog.configure(bg=CLR_BG)
        prog.resizable(False, False)
        prog.transient(self.root)
        apply_window_icon(prog)
        lbl = tk.Label(prog, text="正在保存 1/%d" % total, bg=CLR_BG, fg=CLR_TEXT,
                       font=(self.fam, 10, "bold"))
        lbl.pack(padx=28, pady=(16, 4))
        bar = ttk.Progressbar(prog, length=280, maximum=total, mode="determinate")
        bar.pack(padx=28, pady=(0, 14))
        center_window(prog, self.root, force=True)
        ok = 0
        try:
            for i, rawb in enumerate(pending, 1):
                lbl.configure(text="正在保存 %d/%d" % (i, total))
                bar["value"] = i - 1
                prog.update_idletasks()
                prog.update()
                try:
                    self.store.photo_add("item", code,
                                         _b64.b64encode(rawb).decode("ascii"),
                                         "photo%d.jpg" % (i + 1))
                    ok += 1
                except Exception:
                    pass
        finally:
            prog.destroy()
        if ok:
            self._status("已添加 %d 张照片（完成）" % ok)

    def edit_selected(self):
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要编辑的记录")
            return
        if len(recs) > 1:
            self._status("一次只能编辑一条，请单选")
            return
        self.edit_record(recs[0])

    def edit_record(self, rec):
        out = ask_record(self.root, rec, self.suggestions(), "编辑记录", self.fam,
                         app=self)
        if not out:
            return
        if not out.get("code"):
            out["code"] = self.store.generate_codes(1)[0]
        self.store.update(rec["id"], out)
        cur = self.tree.selection()
        self.load_data()
        if cur:
            self._focus_record(cur[0])      # 排序字段变化时也能定位回原记录
        else:
            self.photo_strip.set_code(out["code"])   # 详情区照片条同步刷新
        self._status("已保存：%s" % (out.get("code") or ""))

    def delete_selected(self):
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要删除的记录")
            return
        names = "、".join((r.get("code") or "无编号") for r in recs[:3])
        if not messagebox.askyesno(
                "确认删除",
                "确定删除选中的 %d 条记录吗？\n\n%s%s\n\n"
                "删除的记录会先进「回收站」，可随时恢复（数据 → 回收站）。"
                % (len(recs), names, "…" if len(recs) > 3 else ""), parent=self.root):
            return
        n = self.store.delete_ids([r["id"] for r in recs])
        self.load_data()
        self._status("已删除 %d 条记录（可在「数据 → 回收站」恢复）" % n)

    def toggle_listed_iid(self, iid):
        """表格「上架状态」列上的开关：单击就地切换。

        不整页重载——重载会丢滚动位置和选中行；这里只改这一行的数据、
        单元格文字与 tag，然后重刷覆盖层。
        """
        iid = str(iid)
        rec = self.by_id.get(iid)
        if rec is None:
            return
        if self._guard_write():
            return
        if int(rec.get("sold_out") or 0):
            self._status("「%s」已售完，不能直接上架" % (rec.get("code") or "该记录"))
            return
        val = 0 if int(rec.get("listed") or 0) else 1
        try:
            self.store.set_listed([rec["id"]], val)
        except Exception as e:
            messagebox.showerror("操作失败", "无法修改上架状态：\n%s" % e,
                                 parent=self.root)
            return
        rec["listed"] = val          # by_id 里存的就是 self.records 的同一个 dict
        # 列里不放文字：状态只由开关表达，否则贴片缺失/延迟的一瞬会露出
        # 「已上架/未上架」字样（复制、导出走 fmt，不受影响）
        try:
            self.tree.set(iid, "listed", "")
        except Exception:
            pass
        try:
            tags = [t for t in self.tree.item(iid, "tags") if t != "unlisted"]
            if self._unlisted_hl_on() and not val:
                tags.append("unlisted")      # 下架灰显（tag 优先级由创建先后定）
            self.tree.item(iid, tags=tuple(tags))
        except Exception:
            pass
        if self.decor is not None:
            self.decor.redraw()
        self._status("已%s：%s" % ("上架" if val else "下架", rec.get("code") or ""))

    def set_listed(self, val):
        recs = self._selected_records()
        if not recs:
            self._status("请先选中记录")
            return
        n = self.store.set_listed([r["id"] for r in recs], val)
        self.load_data()
        self._status("已%s %d 条记录" % ("上架" if val else "下架", n))

    # ------------------------------------------------------------ 登记出库
    def sell_selected(self):
        """登记一笔出库：扣减库存；「销售」计金额，其它类型只扣库存并留痕。"""
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要出库的记录")
            return
        if len(recs) > 1:
            self._status("请只选中一行再登记出库")
            return
        rec = recs[0]
        if int(rec.get("qty") or 0) <= 0:
            messagebox.showinfo("登记出库",
                                "「%s」当前库存为 0，无法出库。"
                                % (rec.get("code") or "无编号"), parent=self.root)
            return
        data = ask_sale(self.root, rec, self.fam, buyers=self.store.buyer_names(),
                        addr_map=self.store.buyer_address_map())
        if not data:
            return
        ok, msg = self.store.add_sale(rec["id"], data["qty"], data["price"],
                                      data["buyer"], data["sale_date"], data["remark"],
                                      data.get("out_type"), data.get("address", ""))
        if not ok:
            messagebox.showerror("登记出库失败", msg, parent=self.root)
            return
        self.load_data()
        self._on_sale_changed()
        self._status(msg)

    def _on_sale_changed(self):
        """出库数据变化后同步出售记录页与出库记录页。"""
        try:
            self.tab_sales.refresh_rows()
        except Exception:
            pass
        try:
            self.tab_out.refresh_rows()
        except Exception:
            pass

    # ------------------------------------------------------------ 登记出库（非销售）
    def out_stock_selected(self):
        """登记一笔非销售出库（报废/损耗/退货/借出/赠送/调拨/其他），只扣库存。"""
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要出库的记录")
            return
        if len(recs) > 1:
            self._status("请只选中一行再登记出库")
            return
        rec = recs[0]
        if int(rec.get("qty") or 0) <= 0:
            messagebox.showinfo("登记出库",
                                "「%s」当前库存为 0，无法出库。"
                                % (rec.get("code") or "无编号"), parent=self.root)
            return
        data = ask_sale(self.root, rec, self.fam, mode="out")
        if not data:
            return
        ok, msg = self.store.add_sale(rec["id"], data["qty"], data["price"],
                                      data["buyer"], data["sale_date"], data["remark"],
                                      data.get("out_type"))
        if not ok:
            messagebox.showerror("登记出库失败", msg, parent=self.root)
            return
        self.load_data()
        self._on_sale_changed()
        self._status(msg)

    # ------------------------------------------------------------ 采购入库
    def purchase_in(self):
        """登记一笔采购入库：增加库存数量并更新成本单价。"""
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要入库的记录")
            return
        if len(recs) > 1:
            self._status("请只选中一行再登记采购")
            return
        rec = recs[0]
        data = ask_purchase(self.root, rec, self.fam)
        if not data:
            return
        ok, msg = self.store.add_purchase(rec["id"], data["qty"], data["unit_cost"],
                                          data["supplier"], data["purchase_date"],
                                          data["remark"])
        if not ok:
            messagebox.showerror("采购入库失败", msg, parent=self.root)
            return
        self.load_data()
        self._status(msg)

    def open_purchases(self):
        PurchaseListDialog(self, self.fam)

    # ------------------------------------------------------------ 买家
    def open_buyers(self):
        BuyerDialog(self, self.fam)

    # ------------------------------------------------------------ 回收站
    def open_recycle(self):
        RecycleBinDialog(self, self.fam)

    # ------------------------------------------------------------ 批量修改
    def batch_edit(self):
        """选中多行后统一修改若干字段。"""
        if self._guard_write():
            return
        recs = self._selected_records()
        if not recs:
            self._status("请先选中要批量修改的记录")
            return
        dlg = BatchEditDialog(self, self.fam)
        self.root.wait_window(dlg.win)
        if not dlg.result:
            return
        ids = [r["id"] for r in recs]
        n = self.store.batch_update(ids, dlg.result)
        keep = list(self.tree.selection())
        self.load_data()
        try:
            self.tree.selection_set([i for i in keep if i in self.by_id])
        except Exception:
            pass
        names = "、".join(FIELD_LABEL.get(k, k) for k in dlg.result)
        self._status("已批量修改 %d 条记录的：%s" % (n, names))

    # ------------------------------------------------------------ 低库存
    def _low_hl_on(self):
        """低库存橙色高亮是否开启（默认不高亮，避免一打开满屏橙色）。"""
        try:
            return bool(self.var_low_hl.get())
        except Exception:
            return False

    def toggle_low_hl(self):
        """切换低库存橙色高亮，选择随仓库保存。关掉后筛选与统计仍然可用。"""
        on = self._low_hl_on()
        val = 1 if on else 0
        self.store.set_meta("low_stock_highlight", val)
        self.settings["low_stock_highlight"] = val
        self._save_settings()
        self.render_page()
        self._status("低库存橙色高亮已%s" % ("开启" if on else "关闭"))

    # ------------------------------------------------- 下架（未上架）灰显
    def _zebra_on(self):
        """斑马纹（隔行浅底）是否开启，默认开启。设置里可关。"""
        try:
            return bool(self.settings.get("zebra", True))
        except Exception:
            return True

    def set_zebra(self, flag):
        self.settings["zebra"] = bool(flag)
        self._save_settings()
        self.render_page()

    def _unlisted_hl_on(self):
        """下架行灰显是否开启（默认开启，方便一眼区分没上架的货）。"""
        try:
            return bool(self.var_unlisted_hl.get())
        except Exception:
            return True

    def toggle_unlisted_hl(self):
        """切换下架行灰显（淡灰底 + 灰字），选择随仓库保存。"""
        on = self._unlisted_hl_on()
        val = 1 if on else 0
        self.store.set_meta("unlisted_shade", val)
        self.settings["unlisted_shade"] = val
        self._save_settings()
        self.render_page()
        self._status("下架行灰显已%s" % ("开启" if on else "关闭"))

    # ------------------------------------------------- 手动区域上色 / 取消颜色
    # 说明：Tk 的 Treeview 只能整行着色（tag 作用于整行），做不到单个单元格上色。
    # 这里用「贴片」方案：对用户上过色的单元格，在表格上方按单元格 bbox 放一个
    # 同位置、同字号的 Label（底色 = 用户选的颜色，文字 = 单元格内容），
    # 于是可以像 Excel 一样给任意「行 × 列」区域上色；表格本身不动，
    # 排序 / 分页 / 拖选复制 / 右键菜单全部照旧。
    PAINT_COLORS = (("淡红", "#FFD9D9"), ("淡橙", "#FFE7CC"), ("淡黄", "#FFF6C2"),
                    ("淡绿", "#D8F2D8"), ("淡青", "#CFF0F5"), ("淡蓝", "#D6E4FF"),
                    ("淡紫", "#E6DBFF"), ("淡灰", "#E9ECF1"))

    def _load_cell_colors(self):
        """读取本仓库保存的单元格颜色：{"记录id": {"列名": "#RRGGBB"}}。"""
        try:
            raw = self.store.get_meta("cell_colors", "") or ""
            data = json.loads(raw) if str(raw).strip() else {}
            if isinstance(data, dict):
                out = {}
                for k, v in data.items():
                    if isinstance(v, dict) and v:
                        out[str(k)] = {str(kk): str(vv) for kk, vv in v.items()}
                return out
        except Exception:
            pass
        return {}

    def _save_cell_colors(self):
        try:
            self.store.set_meta("cell_colors",
                                json.dumps(self.cell_colors, ensure_ascii=False))
        except Exception:
            pass

    def _paint_targets(self):
        """要上色/取消颜色的单元格：优先鼠标框选的区块，否则用选中的整行。"""
        cols = self._cols()
        blk = self._drag_block or self._block_preview
        cells = []
        if blk and blk.get("rows"):
            sel = cols[blk["c0"]:blk["c1"] + 1]
            for iid in blk["rows"]:
                if str(iid) in self.by_id:
                    cells.extend((str(iid), c) for c in sel)
            return cells
        for iid in self.tree.selection():
            if str(iid) in self.by_id:
                cells.extend((str(iid), c) for c in cols)
        return cells

    def paint_cells(self, color):
        """给框选区块（或选中行）上色，颜色随仓库永久保存。"""
        cells = self._paint_targets()
        if not cells:
            self._status("请先用鼠标框选要上色的单元格，或先选中若干行")
            return
        rows, colset = set(), set()
        for iid, key in cells:
            self.cell_colors.setdefault(str(iid), {})[key] = color
            rows.add(iid)
            colset.add(key)
        self._save_cell_colors()
        self._paint_overlays()
        self._update_detail()
        self._status("已给 %d 行 × %d 列（%d 个单元格）上色"
                     % (len(rows), len(colset), len(cells)))

    def clear_cell_colors(self, all_rows=False):
        """取消颜色：默认只清框选区块/选中行；all_rows=True 清空全部。"""
        if all_rows:
            n = sum(len(v) for v in self.cell_colors.values())
            self.cell_colors = {}
            self._save_cell_colors()
            self._paint_overlays()
            self._status("已取消全部单元格颜色（共 %d 个）" % n)
            return
        cells = self._paint_targets()
        if not cells:
            self._status("请先框选要取消颜色的单元格，或先选中若干行")
            return
        n = 0
        for iid, key in cells:
            row = self.cell_colors.get(str(iid))
            if row and key in row:
                row.pop(key, None)
                n += 1
            if row is not None and not row:
                self.cell_colors.pop(str(iid), None)
        self._save_cell_colors()
        self._paint_overlays()
        self._update_detail()
        self._status("已取消 %d 个单元格的颜色" % n)

    def pick_cell_color(self):
        """自定义颜色：打开系统取色器，给框选区块上色。"""
        from tkinter import colorchooser
        cur = "#FFD9D9"
        cells = self._paint_targets()
        if cells:
            cur = self.cell_colors.get(cells[0][0], {}).get(cells[0][1], cur)
        try:
            rgb = colorchooser.askcolor(color=cur, parent=self.root,
                                        title="选择单元格颜色")
        except Exception:
            return
        if rgb and rgb[1]:
            self.paint_cells(rgb[1])

    def _forget_overlays(self):
        for lb in self._paint_labels:
            try:
                lb.destroy()
            except Exception:
                pass
        self._paint_labels = []

    def _on_ctrl_a(self, _event=None):
        """Ctrl+A 全选本页（v1.45.1：之前只有「编辑 → 全选本页」菜单入口）。"""
        self.select_all()
        return "break"

    def _row_has_paint(self, iid):
        return bool(iid and self.cell_colors.get(str(iid)))

    def _on_wheel(self, event):
        """滚轮：自己滚 + 立刻重画贴片（返回 break，避免 Tk 再滚一次）。

        Tk 的类绑定滚动发生在实例绑定之后，只挂重画钩子的话，贴片永远停在
        滚动前的像素位置；上色行滚出可视区后 `_paint_labels` 归零，
        再滚回来也不会重画 → 上色数据"颜色没了"（v1.10.6 修复）。
        """
        try:
            step = -1 if int(getattr(event, "delta", 0) or 0) > 0 else 1
            self.tree.yview_scroll(step, "units")
        except Exception:
            return None
        # 重排由 yscrollcommand 同步完成（位置没变就不需要重排）
        return "break"

    def _after_scroll_soon(self):
        """把重画推迟到本轮事件处理结束（idle）——避开类绑定/选中动作在后的情况。"""
        if self._scroll_job is not None:
            return
        try:
            self._scroll_job = self.root.after_idle(self._do_scroll_job)
        except Exception:
            self._scroll_job = None

    def _do_scroll_job(self):
        self._scroll_job = None
        self._after_scroll()

    # ------------------------------------------------ 网格线覆盖层（v1.31.1）
    def _decor_soon(self):
        """推迟到本轮事件处理完再排线（等 bbox / 列宽定下来）。"""
        if self.decor is None or self._decor_job is not None:
            return
        try:
            self._decor_job = self.root.after_idle(self._do_decor_job)
        except Exception:
            self._decor_job = None

    def _do_decor_job(self):
        self._decor_job = None
        if self.decor is None:
            return
        try:
            self.decor.redraw()
        except Exception:
            pass

    def _has_paintable(self):
        """当前页是否有已上色的单元格（滚出可视区也算，滚回来要能重画）。"""
        if not self.cell_colors or not self.by_id:
            return False
        try:
            cols = self._cols()
        except Exception:
            return False
        for iid, row in self.cell_colors.items():
            if str(iid) in self.by_id and any(k in cols for k in row):
                return True
        return False

    def _after_scroll(self):
        """滚动后重新贴合贴片（尺寸变化走 _on_overlay_resized 的 debounce）。"""
        if self.decor is not None:
            self.decor.redraw()     # 网格线/开关跟着滚动走
        self._sync_paint_overlays()

    def _sync_paint_overlays(self):
        """按"这一页有没有上色单元格"同步上色贴片。

        判据必须是"这一页有没有上色单元格"，不能是"当前有没有贴片"——
        上色行滚出可视区后贴片为 0，用贴片数量当开关会让颜色再也回不来。
        """
        if self._has_paintable():
            self._paint_overlays()
        elif self._paint_labels:
            self._forget_overlays()

    def _on_overlay_resized(self):
        """覆盖层在窗口尺寸稳定后已重排，同步上色贴片。"""
        self._sync_paint_overlays()

    def _head_height(self):
        """表头高度：表格滚到顶时第一行 bbox 的 y 就是内容区上沿。"""
        try:
            if self.tree.yview()[0] <= 0.0:
                kids = self.tree.get_children()
                if kids:
                    bb = self.tree.bbox(kids[0])
                    if bb:
                        self._head_h = int(bb[1])
        except Exception:
            pass
        return int(self._head_h or 0)

    def _paint_overlays(self):
        """把已上色的单元格用同位置贴片画出来（只画当前页）。

        增量复用：滚动时文字/颜色/状态没变的贴片只挪位置，不再整批
        销毁重建（销毁重建正是上色行滚动的闪烁来源）。
        「上架状态」列不创建贴片——那格由开关整格承载（底色跟随用户
        颜色，见 decor._row_bg），贴片会盖住开关还露出「已上架」字样。
        """
        if not self.cell_colors:
            self._forget_overlays()
            if self.decor is not None:
                self.decor.refresh_colors()   # 上过色的「上架」格可能被清掉，底色要跟着回
            return
        try:
            if not self.tree.winfo_exists() or not self.by_id:
                return
            font = ttk.Style().lookup("Treeview", "font") or (self.fam, 10)
        except Exception:
            font = (self.fam, 10)
        bold = None
        cols = self._cols()
        sel = set(self.tree.selection())
        head_h = self._head_height()
        want = {}
        for iid, row in self.cell_colors.items():
            rec = self.by_id.get(str(iid))
            if rec is None:
                continue
            for key, color in row.items():
                if key not in cols or key == "listed":
                    continue
                try:
                    bbox = self.tree.bbox(str(iid), column=key)
                except Exception:
                    bbox = None
                if not bbox or int(bbox[2]) <= 1 or int(bbox[3]) <= 1:
                    continue
                if int(bbox[1]) < head_h:
                    continue   # 半行被表头压住：不画，免得贴片盖到表头上
                want[(str(iid), key)] = (
                    self.fmt(key, rec), color, str(iid) in sel, bbox)
        # 先复用：内容签名一致（文字/颜色/选中）的贴片只挪位置
        keep, stale, used = [], [], set()
        for lb in self._paint_labels:
            k = getattr(lb, "_cell", None)
            info = want.get(k)
            if info is None or k in used:
                stale.append(lb)
                continue
            text, bg, is_sel, bbox = info
            sig = (text, bg, is_sel)
            if getattr(lb, "_sig", None) != sig:
                stale.append(lb)
                continue
            try:
                lb.place(x=int(bbox[0]), y=int(bbox[1]),
                         width=int(bbox[2]), height=int(bbox[3]))
            except Exception:
                stale.append(lb)
                continue
            used.add(k)
            keep.append(lb)
        self._paint_labels = keep
        for lb in stale:
            try:
                lb.destroy()
            except Exception:
                pass
        # 重建复用不了的（新增 / 文字颜色状态变化）
        for k, (text, bg, is_sel, bbox) in want.items():
            if k in used:
                continue
            lb = tk.Label(self.tree, text=text, bg=bg, fg=CLR_TEXT, font=font,
                          anchor=FIELD_ANCHOR.get(k[1], "center"),
                          bd=0, highlightthickness=0)
            if is_sel:
                # 所在行被选中：蓝描边 + 加粗，避免贴片盖住系统选中高亮看不出选中
                if bold is None:
                    bold = tkfont.Font(font=font, weight="bold")
                lb.configure(highlightthickness=2,
                             highlightbackground=CLR_ACCENT,
                             highlightcolor=CLR_ACCENT, font=bold)
            lb.place(x=int(bbox[0]), y=int(bbox[1]),
                     width=int(bbox[2]), height=int(bbox[3]))
            lb._row_iid = k[0]         # 贴片所属行（事件定位用）
            lb._cell = k               # 滚动时按格复用（增量重排）
            lb._sig = (text, bg, is_sel)
            self._bind_overlay_events(lb)
            self._paint_labels.append(lb)
        if self.decor is not None:
            self.decor.refresh_colors()   # 上过色的「上架」格：开关底色跟上用户颜色
            self.decor.restack()          # 开关要盖住贴片、网格线要盖住开关

    def _bind_overlay_events(self, lb):
        """贴片也要能拖选 / 双击 / 右键 / 滚轮，否则鼠标经过上色格子就断了。"""
        def _map(event):
            tree = self.tree
            ev = type("Ev", (), {})()
            ev.x = event.x_root - tree.winfo_rootx()
            ev.y = event.y_root - tree.winfo_rooty()
            ev.x_root = event.x_root
            ev.y_root = event.y_root
            return ev

        def _press(event):
            ev = _map(event)
            # 按下贴片时按修饰键决定选择行为，与 Treeview 原生一致：
            # 普通点击=只选该行；Ctrl=切换该行；Shift=从焦点行加选到该行。
            # （v1.45.1 修复：原来无条件 selection_set，Ctrl/Shift 点上色格
            #  会把已选的多行打散 → 「上色后不能多选」）
            iid, _idx = self._cell_at(ev.x, ev.y)
            if iid:
                state = int(getattr(event, "state", 0) or 0)
                try:
                    if state & 0x0004:                      # Ctrl
                        if str(iid) in self.tree.selection():
                            self.tree.selection_remove(iid)
                        else:
                            self.tree.selection_add(iid)
                        self.tree.focus(iid)
                    elif state & 0x0001:                    # Shift
                        anchor = self.tree.focus()
                        kids = self.tree.get_children()
                        if anchor and str(anchor) in kids and str(iid) in kids:
                            i, j = sorted((kids.index(str(anchor)),
                                           kids.index(str(iid))))
                            self.tree.selection_add(kids[i:j + 1])
                        else:
                            self.tree.selection_add(iid)
                        self.tree.focus(iid)
                    else:
                        self.tree.selection_set(iid)
                        self.tree.focus(iid)
                except Exception:
                    pass
                try:
                    self.tree.focus_set()   # 焦点回到表格，Ctrl+A/Ctrl+C 才有效
                except Exception:
                    pass
            self._on_click(ev)
        lb.bind("<Button-1>", _press)
        lb.bind("<B1-Motion>", lambda e: self._on_drag(_map(e)))
        lb.bind("<ButtonRelease-1>", lambda e: self._on_drag_end(_map(e)))
        lb.bind("<Double-1>", lambda e: self.on_double(_map(e)))
        lb.bind("<Button-3>", lambda e: self.on_right_click(_map(e)))
        # 鼠标停在上色格子上滚轮：由贴片接管，滚动后重画（否则滚不动）
        lb.bind("<MouseWheel>", self._on_wheel)

    def set_low_stock(self):
        cur = int(getattr(self, "low_threshold", 3) or 0)
        v = ask_name(self.root, "低库存阈值设置",
                     "请输入低库存阈值（数量 ≤ 该值的记录可用「低库存」筛出，\n"
                     "开启高亮后还会橙色提醒；高亮开关在左侧筛选区或「数据」菜单）：",
                     str(cur), self.fam)
        if v is None:
            return
        try:
            val = int(float(str(v).strip() or 0))
        except ValueError:
            messagebox.showwarning("低库存阈值", "请填写整数。", parent=self.root)
            return
        if val < 0:
            messagebox.showwarning("低库存阈值", "阈值不能为负数。", parent=self.root)
            return
        self.low_threshold = val
        self.store.set_meta("low_stock_threshold", val)
        self.settings["low_stock_threshold"] = val
        self._save_settings()
        self._load_prefs()
        self.apply_filters()
        self._status("低库存阈值已设为 %d 件" % val)

    def _auto_backup(self, tag):
        """清空/覆盖前自动备份当前数据库，返回备份路径（失败返回 None）。"""
        if self.lan_mode == "client":
            return None        # 客户端没有本地库，备份由主机负责
        try:
            bak_dir = os.path.join(os.path.dirname(self.db_path), "backups")
            os.makedirs(bak_dir, exist_ok=True)
            path = os.path.join(bak_dir, "自动备份_%s_%s_%s.db"
                                % (self.cur_wh()["name"], tag,
                                   datetime.now().strftime("%Y%m%d_%H%M%S")))
            self.store.backup_to(path)
            return path
        except Exception:
            return None

    def _startup_auto_backup(self):
        """启动时按设置的频率静默备份数据库，超出保留份数自动清理旧备份。

        设置项：auto_backup（开关）/ auto_backup_freq（daily/weekly）/
        auto_backup_keep（份数）/ last_auto_backup（上次时间戳）。
        备份文件：<数据目录>/backups/启动备份_时间.db。
        """
        try:
            if not self.settings.get("auto_backup", True):
                return
            if self.lan_mode == "client":
                return            # 客户端没有本地库，备份由主机负责
            freq = str(self.settings.get("auto_backup_freq") or "daily")
            interval = 7 * 86400 if freq == "weekly" else 86400
            last = float(self.settings.get("last_auto_backup") or 0)
            if last and time.time() - last < interval:
                return
            db_dir = os.path.dirname(os.path.abspath(self.db_path))
            bak_dir = os.path.join(db_dir, "backups")
            os.makedirs(bak_dir, exist_ok=True)
            path = os.path.join(bak_dir, "启动备份_%s.db"
                                % datetime.now().strftime("%Y%m%d_%H%M%S"))
            self.store.backup_to(path)
            self.settings["last_auto_backup"] = time.time()
            # 清理旧的启动备份，只保留最近 keep 份
            keep = max(1, int(self.settings.get("auto_backup_keep", 10) or 10))
            olds = sorted(
                (os.path.join(bak_dir, n) for n in os.listdir(bak_dir)
                 if n.startswith("启动备份_") and n.endswith(".db")),
                key=os.path.getmtime)
            for p in olds[:-keep] if len(olds) > keep else []:
                try:
                    os.remove(p)
                except OSError:
                    pass
        except Exception:
            pass

    # ------------------------------------------------------------ 启动维护
    def _startup_housekeeping(self):
        """启动时的后台维护：回收站按天数自动清理 + 连接码定期自动更换。

        两项都在窗口显示后延迟执行，失败静默（不影响正常使用）。
        """
        self._purge_recycle_auto()
        self._rotate_code_auto()

    def _purge_recycle_auto(self):
        """回收站保留天数（0 = 永久保留，默认）。客户端不碰本地库。"""
        if self.lan_mode == "client":
            return 0
        try:
            days = int(self.settings.get("recycle_days", 0) or 0)
        except (TypeError, ValueError):
            days = 0
        if days <= 0:
            return 0
        try:
            n = self.store.purge_trash_older(days)
        except Exception:
            return 0
        if n:
            self._status("已自动清理回收站中超过 %d 天的 %d 条记录" % (days, n))
        return n

    def _rotate_code_auto(self):
        """连接码定期自动更换（off / daily / weekly）；客户端不是主机，跳过。"""
        if self.lan_mode == "client":
            return False
        freq = str(self.lan_cfg.get("code_rotate") or "off")
        interval = {"daily": 86400, "weekly": 7 * 86400}.get(freq, 0)
        if not interval:
            return False
        last = float(self.lan_cfg.get("last_code_rotate") or 0)
        if last and time.time() - last < interval:
            return False
        self.rotate_lan_code()
        return True

    def set_lan_code_rotate(self, key):
        """设置连接码自动更换周期（off / daily / weekly）；从现在起计时。"""
        key = key if key in ("off", "daily", "weekly") else "off"
        self.lan_cfg["code_rotate"] = key
        self.lan_cfg["last_code_rotate"] = time.time()
        self._save_lan_cfg()

    def rotate_lan_code(self, silent=False):
        """换一个新连接码；主机开着就顺手重启主机让新码立即生效。"""
        code = "%06d" % random.randint(0, 999999)
        self.lan_cfg["code"] = code
        self.lan_cfg["last_code_rotate"] = time.time()
        self._save_lan_cfg()
        restarted = False
        if self.lan_mode == "host":
            try:
                self.stop_lan_host()
                ok, msg = self.start_lan_host(self.lan_cfg.get("port"), code)
                restarted = bool(ok)
                if not ok:
                    self._status("换码后重启共享失败：%s" % msg)
            except Exception as e:
                self._status("换码后重启共享失败：%s" % e)
        for fn in ("on_lan_code_changed",):
            cb = getattr(self, fn, None)
            if callable(cb):
                try:
                    cb()
                except Exception:
                    pass
        hook = getattr(self, "_lan_code_hook", None)   # 设置页里的连接码输入框
        if callable(hook):
            try:
                hook(code)
            except Exception:
                pass
        if not silent:
            msg = "连接码已更换为 %s" % code
            if restarted:
                msg += "，已连接的电脑需用新码重新连接"
            self._status(msg)
        return code

    # ------------------------------------------------------------ 托盘
    def _tray_wanted(self):
        """是否需要托盘图标：任一托盘相关开关打开就要有图标。"""
        return bool(self.settings.get("close_to_tray")
                    or self.settings.get("min_to_tray"))

    def _ensure_tray(self):
        """按设置启动/关闭托盘图标（幂等，可在设置里来回切换）。"""
        if self._tray_wanted():
            if getattr(self, "tray", None) is not None:
                return
            try:
                from .tray import TrayIcon
                from .constants import app_icon_path
                tr = TrayIcon(APP_SHORT, app_icon_path(),
                              tooltip="%s · %s" % (APP_SHORT, self.cur_wh()["name"]),
                              on_show=self._tray_show,
                              on_settings=self._tray_settings,
                              on_exit=self._tray_exit, master=self.root)
                if tr.start():
                    self.tray = tr
                else:
                    self.tray = None
                    self._status("托盘图标启动失败，最小化/关闭仍按原方式处理")
            except Exception as e:
                self.tray = None
                self._status("托盘图标不可用：%s" % e)
        else:
            tr, self.tray = getattr(self, "tray", None), None
            if tr is not None:
                try:
                    tr.stop()
                except Exception:
                    pass

    def _tray_show(self):
        """托盘「显示主窗口」/ 左键单击：恢复窗口并置顶。"""
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _tray_settings(self):
        self._tray_show()
        self.open_appearance()

    def _tray_exit(self):
        self._quitting = True
        self.on_close()

    def _on_unmap(self, _e=None):
        """最小化到托盘：窗口被最小化（iconic）时隐藏到托盘。"""
        if self._quitting or not self.settings.get("min_to_tray"):
            return
        try:
            if self.root.state() == "iconic" and self.tray is not None:
                self.root.withdraw()
                self.tray.balloon("程序已最小化到托盘，双击图标可恢复。")
        except Exception:
            pass

    def _hide_to_tray(self):
        try:
            self.root.withdraw()
        except Exception:
            pass
        if self.tray is not None:
            self.tray.balloon("程序仍在后台运行（局域网共享 / 手机访问不受影响），"
                              "双击托盘图标可恢复窗口。")

    def clear_all(self):
        if self._guard_write():
            return
        if not messagebox.askyesno(
                "危险操作",
                "将删除数据库中的全部 %d 条记录（连同出库记录）。\n\n"
                "清空后编号计数器会归零，下一次导入将从 %s 重新开始编号。\n"
                                % self.store.code_sample(),
                "清空前会自动备份一份到 data\\backups（可随时找回）。\n\n确定继续吗？"
                % len(self.records), parent=self.root, icon="warning"):
            return
        if not messagebox.askyesno("再次确认", "真的要清空全部数据吗？", parent=self.root,
                                   icon="warning"):
            return
        bak = self._auto_backup("清空前")
        self.store.clear_all(purge_sales=True)
        self.load_data()
        self._on_sale_changed()
        if bak:
            self._status("已清空全部数据，编号将从 %s 重新开始 · 已备份到 %s"
                         % (self.store.code_sample(), os.path.basename(bak)))
        else:
            self._status("已清空全部数据，编号将从 %s 重新开始"
                             % self.store.code_sample())

    # ============================================================ 重复检查
    def dedupe_duplicates(self):
        """一键清理库中重复：相同型号/相同内容只保留最早一条。"""
        preview = self.store.dedupe_db(dry_run=True)
        if preview["deleted"] == 0:
            messagebox.showinfo("按型号去重", "库中没有重复记录，无需清理。", parent=self.root)
            return
        if not messagebox.askyesno(
                "按型号去重",
                "检测到 %d 条重复记录（%d 组）。\n\n"
                "将只保留每组最早录入的一条，其余删除，此操作不可撤销。\n"
                "建议先「导出 XLSX（全部数据）」备份。\n\n确定继续吗？"
                % (preview["deleted"], preview["groups"]),
                parent=self.root, icon="warning"):
            return
        res = self.store.dedupe_db()
        self.load_data()
        msg = "去重完成：已删除 %d 条重复记录（%d 组），每组保留最早一条。" % (
            res["deleted"], res["groups"])
        messagebox.showinfo("去重完成", msg, parent=self.root)
        self._status("已去重：删除 %d 条重复记录" % res["deleted"])

    def check_duplicates(self):
        """按型号列出库中重复录入的记录（只读，可复制）。"""
        dups = self.store.duplicate_models()
        win = tk.Toplevel(self.root)
        win.title("按型号检查重复")
        win.configure(bg=CLR_BG)
        win.transient(self.root)
        apply_window_icon(win)

        head = tk.Frame(win, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        head.pack(fill="x")
        tk.Label(head, text="按「型号」检查重复", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(self.fam, 12, "bold")).pack(side="left", padx=16, pady=12)
        tk.Label(head,
                 text="共 %d 个型号存在重复（合计 %d 条记录）"
                      % (len(dups), sum(d[1] for d in dups)),
                 bg=CLR_CARD, fg=CLR_MUTED, font=(self.fam, 9)).pack(side="left")

        bar = tk.Frame(win, bg=CLR_BG)
        bar.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(bar, text="可在此手动处理重复项；或用菜单「数据 → 按型号去重」一键清理"
                           "（每组保留最早一条）。",
                 bg=CLR_BG, fg=CLR_MUTED, font=(self.fam, 9)).pack(side="left")

        wrap = tk.Frame(win, bg=CLR_CARD, highlightbackground=CLR_BORDER, highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=14, pady=10)
        cols = ("model", "n", "codes", "brand", "price", "shelf", "listed")
        heads = ("型号", "重复条数", "编号", "品牌", "价格", "货架", "上架状态")
        tree = ttk.Treeview(wrap, columns=cols, show="headings")
        vs = ttk.Scrollbar(wrap, orient="vertical", style="Vertical.TScrollbar",
                           command=tree.yview)
        tree.configure(yscrollcommand=vs.set)
        for c, h, w in zip(cols, heads, (190, 80, 150, 130, 90, 120, 90)):
            tree.heading(c, text=h)
            tree.column(c, width=w, anchor="center" if c != "model" else "w",
                        stretch=(c in ("model", "codes")))
        vs.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)

        lines = []
        for model, n, rows in dups:
            codes = "、".join(str(r.get("code") or "") for r in rows)
            r0 = rows[0]
            tree.insert("", "end", values=(
                model, n, codes, r0.get("brand") or "", "%.2f" % float(r0.get("price") or 0),
                r0.get("shelf") or "", LISTED_TEXT.get(int(r0.get("listed") or 0), "")))
            lines.append("%s\t%d\t%s" % (model, n, codes))

        foot = tk.Frame(win, bg=CLR_BG)
        foot.pack(fill="x", padx=14, pady=(0, 12))
        tk.Label(foot, text="复制内容可直接粘贴进 Excel", bg=CLR_BG, fg=CLR_MUTED,
                 font=(self.fam, 9)).pack(side="left")

        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append("型号\t重复条数\t编号\n" + "\n".join(lines))
            self._status("重复型号列表已复制")

        if not dups:
            tk.Label(wrap, text="没有发现重复型号，数据很干净。", bg=CLR_CARD,
                     fg=CLR_OK, font=(self.fam, 11)).pack(pady=40)
        ttk.Button(foot, text="复制列表", style="Ghost.TButton", command=copy,
                   width=10).pack(side="right", padx=(8, 0))
        ttk.Button(foot, text="关闭", width=10, command=win.destroy).pack(side="right")
        center_window(win, self.root, size=(760, 520))
        win.bind("<Escape>", lambda e: win.destroy())

    # ============================================================ 导入导出
    def _dialog_dir(self):
        """文件对话框初始目录（设置·默认路径）：上次文件夹 > 固定默认路径。"""
        d = ""
        if self.settings.get("remember_dir", True):
            d = str(self.settings.get("last_dir") or "")
        if not d:
            d = str(self.settings.get("default_dir") or "")
        return d if d and os.path.isdir(d) else ""

    def _note_dir(self, path):
        """记住本次使用的文件夹（设置里可关「记住上次使用的文件夹」）。"""
        if not path or not self.settings.get("remember_dir", True):
            return
        p = str(path)
        d = os.path.dirname(p) if os.path.isfile(p) else p
        if d and os.path.isdir(d) and d != self.settings.get("last_dir"):
            self.settings["last_dir"] = d
            self._save_settings()

    def _csv_enc(self):
        """CSV 导出编码（设置·文件格式与兼容性，默认带 BOM 的 Excel 兼容）。"""
        return str(self.settings.get("csv_encoding") or "utf-8-sig")

    def do_import(self):
        if self._guard_write():
            return
        path = filedialog.askopenfilename(
            title="选择要导入的 Excel 文件", parent=self.root,
            initialdir=self._dialog_dir(),
            filetypes=[("Excel 工作簿", "*.xlsx *.xlsm"), ("所有文件", "*.*")])
        if not path:
            return
        self._note_dir(path)
        res = ask_import(self.root, path, self.fam,
                         existing_models=self.store.model_keys(),
                         existing_blank=self.store.blank_content_keys())
        if not res:
            return
        mode = res["mode"]
        records = res["records"]

        def fill_codes(items):
            """给没有编号的行补上自动编号（一次生成，避免重号）。"""
            missing = [r for r in items if not str(r.get("code") or "").strip()]
            if missing:
                codes = iter(self.store.generate_codes(len(missing)))
                for r in missing:
                    r["code"] = next(codes)
            return len(missing)

        self._run_bg(lambda: self._import_work(mode, records),
                     lambda r, e: self._import_done(res, r, e),
                     "正在导入 %d 条数据…" % len(records))

    def _fill_codes(self, store, items):
        """给没有编号的行补上自动编号（一次生成，避免重号）。"""
        missing = [r for r in items if not str(r.get("code") or "").strip()]
        if missing:
            codes = iter(store.generate_codes(len(missing)))
            for r in missing:
                r["code"] = next(codes)
        return len(missing)

    def _import_work(self, mode, records, store=None):
        """执行导入的核心逻辑（后台线程可调用，不弹任何对话框）。

        返回 dict: mode / added / skipped / merged(文件内去重条数) / auto / note
        """
        store = store or self.store
        # 统一类型转换（数量「1+1」→ 2、价格千分位、是否上架等），
        # 否则原始字符串到 _vals 的 int(float(v)) 会异常变 0
        records = [normalize_record(r) for r in records]
        dedup_n = 0
        recs = records
        if mode == MODE_REPLACE:
            # 覆盖导入：文件内按型号去重（相同型号/相同内容只保留一条）
            # 追加导入不去重，原样全部写入
            recs, dedup_n = dedupe_records(records)
        if mode == MODE_MERGE:
            if not any(not is_blank_model(r.get("model")) for r in recs):
                auto = self._fill_codes(store, recs)
                n = store.insert_many(recs)
                return {"mode": MODE_APPEND, "added": n, "skipped": 0,
                        "merged": dedup_n, "auto": auto,
                        "note": "数据中没有「型号」列，已按追加导入处理。"}
            out = store.merge_many(recs, "model")
            out["mode"] = MODE_MERGE
            out["merged"] = out.get("merged", 0) + dedup_n
            return out
        if mode == MODE_REPLACE:
            # 覆盖导入：先备份、再清空数据并重置编号计数器，从 WL-00001 重新编号
            bak = self._auto_backup("覆盖导入前")
            store.clear_all()
            auto = self._fill_codes(store, recs)
            n = store.insert_many(recs)
            return {"mode": mode, "added": n, "skipped": 0,
                    "merged": dedup_n, "auto": auto,
                    "backup": bak}
        auto = self._fill_codes(store, recs)
        n = store.insert_many(recs)
        return {"mode": mode, "added": n, "skipped": 0,
                "merged": dedup_n, "auto": auto}

    def _import_done(self, res, result, err):
        self._end_busy()
        if err:
            messagebox.showerror("导入失败", str(err), parent=self.root)
            return
        self.load_data()
        if result.get("added"):
            # 升序排列时新增记录在末尾，主动翻到最后一页
            self._goto_last_page()
        rm = result["mode"]
        if rm == MODE_MERGE:
            txt = "新增 %d 条，跳过重复 %d 条（库中原记录未改动）" % (
                result["added"], result.get("skipped", 0))
        elif rm == MODE_REPLACE:
            txt = "覆盖导入 %d 条" % result["added"]
        else:
            txt = "追加导入 %d 条" % result["added"]
        msg = "导入完成\n\n工作表：%s\n方式：%s\n结果：%s" % (
            res["sheet"], MODE_TEXT[rm], txt)
        if result.get("merged"):
            msg += ("\n\n文件内共有 %d 条重复数据（相同型号或相同内容），已去重，只保留一条。"
                    % result["merged"])
        if result.get("auto"):
            msg += "\n\n已为 %d 条无编号记录自动生成编号。" % result["auto"]
        if result.get("backup"):
            msg += "\n\n覆盖前已自动备份到：\n%s" % result["backup"]
        if result.get("note"):
            msg += "\n\n提示：%s" % result["note"]
        messagebox.showinfo("导入完成", msg, parent=self.root)
        self._status(txt)

    def _export_fmt(self):
        """默认导出格式（设置里可选 XLSX / CSV），默认 XLSX。"""
        return "csv" if str(self.settings.get("export_format") or "xlsx").lower() == "csv" \
            else "xlsx"

    def do_export(self, all_data=False):
        recs = self.records if all_data else self.filtered
        if not recs:
            messagebox.showinfo("无数据", "当前没有可导出的数据。", parent=self.root)
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        if self._export_fmt() == "csv":
            from . import csvio
            path = filedialog.asksaveasfilename(
                title="导出为 CSV", parent=self.root, defaultextension=".csv",
                initialdir=self._dialog_dir(), initialfile="库存数据_%s.csv" % ts,
                filetypes=[("CSV 表格", "*.csv"), ("所有文件", "*.*")])
            if not path:
                return
            self._note_dir(path)
            enc = self._csv_enc()
            self._run_bg(lambda: csvio.export_records_csv(path, recs, encoding=enc),
                         lambda r, e: self._export_done(r, e, path, len(recs)),
                         "正在导出…")
            return
        path = filedialog.asksaveasfilename(
            title="导出为 XLSX", parent=self.root, defaultextension=".xlsx",
            initialdir=self._dialog_dir(), initialfile="库存数据_%s.xlsx" % ts,
            filetypes=[("Excel 工作簿", "*.xlsx")])
        if not path:
            return
        self._note_dir(path)
        self._run_bg(lambda: xlsxio.export_xlsx(path, recs),
                     lambda r, e: self._export_done(r, e, path, len(recs)),
                     "正在导出…")

    def _export_done(self, _r, err, path, n):
        self._end_busy()
        if err:
            messagebox.showerror("导出失败", str(err), parent=self.root)
            return
        self._status("已导出 %d 条到 %s" % (n, os.path.basename(path)))
        if messagebox.askyesno("导出完成", "已导出 %d 条记录到：\n%s\n\n是否打开所在文件夹？"
                                           % (n, path), parent=self.root):
            self._open_folder(os.path.dirname(path))

    def export_stats(self):
        self.tab_ana.refresh()
        recs = self.records_for_analysis(self.tab_ana._scope.get())
        if not recs:
            messagebox.showinfo("无数据", "当前范围内没有可统计的数据。", parent=self.root)
            return
        default = "库存统计报表_%s_%s.xlsx" % (self.cur_wh()["name"],
                                              datetime.now().strftime("%Y%m%d_%H%M"))
        path = filedialog.asksaveasfilename(
            title="导出统计报表", parent=self.root, defaultextension=".xlsx",
            initialdir=self._dialog_dir(), initialfile=default,
            filetypes=[("Excel 工作簿", "*.xlsx")])
        if not path:
            return
        self._note_dir(path)
        stats = self.store.stats(recs)
        scope = self.tab_ana.scope_text

        def work():
            return xlsxio.export_stats_xlsx(path, recs, stats, scope)

        self._run_bg(work, lambda r, e: self._export_done(r, e, path, len(recs)),
                     "正在生成统计报表…")

    def save_template(self):
        path = filedialog.asksaveasfilename(
            title="保存导入模板", parent=self.root, defaultextension=".xlsx",
            initialdir=self._dialog_dir(), initialfile="仓库导入模板.xlsx",
            filetypes=[("Excel 工作簿", "*.xlsx")])
        if not path:
            return
        self._note_dir(path)
        try:
            xlsxio.write_template(path)
            self._status("模板已保存到 %s" % os.path.basename(path))
            if messagebox.askyesno("模板已生成", "导入模板已保存到：\n%s\n\n是否立即打开？" % path,
                                   parent=self.root):
                self._open_file(path)
        except Exception as e:
            messagebox.showerror("生成失败", str(e), parent=self.root)

    # ============================================================ 分析
    def records_for_analysis(self, scope):
        return self.records if scope == "all" else self.filtered

    # ============================================================ 后台
    def _run_bg(self, work, done, busy_text="处理中…"):
        if self._busy:
            self._status("已有任务在执行，请稍候…")
            return
        self._busy = True
        try:
            self.pbar.pack(side="right", padx=(10, 0))
            self.pbar.start(12)
        except Exception:
            pass
        self._status(busy_text)

        def runner():
            try:
                result = work()
                self._ui(done, result, None)
            except Exception as e:
                self._ui(done, None, e)

        threading.Thread(target=runner, daemon=True).start()

    def _end_busy(self):
        self._busy = False
        try:
            self.pbar.stop()
            self.pbar.pack_forget()
        except Exception:
            pass

    def _ui(self, fn, *args):
        self._ui_queue.put((fn, args))

    def _pump(self):
        if self._stopped:
            return
        for _ in range(200):
            try:
                fn, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                pass
        tr = getattr(self, "tray", None)
        if tr is not None:
            try:
                tr.poll()          # 托盘菜单命令（主线程执行）
            except Exception:
                pass
        try:
            self.root.after(80, self._pump)
        except tk.TclError:
            self._stopped = True

    # ============================================================ 杂项
    def _status(self, text):
        if threading.current_thread() is not threading.main_thread():
            self._ui(self._status, text)
            return
        try:
            self.lbl_status.configure(text="%s  ·  %s" % (datetime.now().strftime("%H:%M:%S"), text))
        except Exception:
            pass

    def reset_filters(self):
        for k in self.f_vars:
            self.f_vars[k].set("全部")
        self.var_kw.set("")
        self.var_pmin.set("")
        self.var_pmax.set("")
        self.apply_filters()

    def _open_folder(self, path):
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)
            elif sys.platform == "darwin":
                os.system('open "%s"' % path)
            else:
                os.system('xdg-open "%s"' % path)
        except Exception:
            pass

    def open_data_dir(self):
        self._open_folder(self.data_dir)

    def _open_file(self, path):
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)
            elif sys.platform == "darwin":
                os.system('open "%s"' % path)
            else:
                os.system('xdg-open "%s"' % path)
        except Exception as e:
            messagebox.showerror("打开失败", str(e), parent=self.root)

    # 快捷键定义：(设置键, 说明, 默认按键, 目标)。目标为方法名 / 页签序号 / 可调用。
    SC_DEFS = [
        ("sc_import",   "导入 XLSX",     "Ctrl+I", "do_import"),
        ("sc_export",   "导出 XLSX",     "Ctrl+S", "do_export"),
        ("sc_new",      "新增记录",       "Ctrl+N", "add_record"),
        ("sc_edit",     "编辑选中",       "Ctrl+E", "edit_selected"),
        ("sc_sell",     "登记出售",       "Ctrl+D", "sell_selected"),
        ("sc_out",      "登记出库",       "Ctrl+U", "out_stock_selected"),
        ("sc_purchase", "采购入库",       "Ctrl+P", "purchase_in"),
        ("sc_batch",    "批量修改字段",   "Ctrl+B", "batch_edit"),
        ("sc_search",   "搜索框聚焦",     "Ctrl+F", "_focus_search"),
        ("sc_refresh",  "刷新数据",       "F5",     "load_data"),
        ("sc_copy",     "复制选中行",     "Ctrl+C", "_copy_shortcut"),
        ("sc_tab1",     "切到库存管理",   "Ctrl+1", 0),
        ("sc_tab2",     "切到出售记录",   "Ctrl+2", 1),
        ("sc_tab3",     "切到出库记录",   "Ctrl+3", 2),
        ("sc_tab4",     "切到数据分析",   "Ctrl+4", 3),
        ("sc_tab5",     "切到手机数据",   "Ctrl+5", 4),
        ("sc_tab6",     "切到操作日志",   "Ctrl+6", 5),
    ]

    def _bind_shortcuts(self):
        """按 settings.json 的 shortcuts 注册全局快捷键（无自定义用默认值）。"""
        self._sc_bound = []
        sc = self.settings.get("shortcuts") or {}
        for sid, label, dflt, target in self.SC_DEFS:
            key = str(sc.get(sid, dflt) or "").strip()
            if not key:
                continue
            try:
                self.root.bind("<%s>" % key, lambda e, t=target: self._sc_run(t))
                self._sc_bound.append(("<%s>" % key, target))
            except Exception:
                pass

    def _sc_run(self, target):
        if self._stopped:
            return "break"
        try:
            if callable(target):
                target()
            elif isinstance(target, int):
                self.nb.select(target)
            else:
                fn = getattr(self, str(target), None)
                if fn:
                    fn(_event=None) if target == "_copy_shortcut" else fn()
        except Exception:
            pass
        return "break"

    def _rebind_shortcuts(self):
        """自定义快捷键后重绑：先解掉旧序列再按新设置注册。"""
        for seq, _t in getattr(self, "_sc_bound", []):
            try:
                self.root.unbind(seq)
            except Exception:
                pass
        self._bind_shortcuts()

    def _focus_search(self):
        try:
            self.entry_search.focus_set()
            self.entry_search.select_range(0, "end")
        except Exception:
            pass

    def open_appearance(self, page="look"):
        """设置：左侧分类导航 + 右侧内容卡片（参考主流设置页样式）。

        分类：外观 / 快捷键 / 局域网共享 / 通用组（启动行为 · 默认路径 ·
        文件格式与兼容性）。除「应用外观」外全部即时保存，无需确认。
        """
        from .constants import UI_THEME
        # 防重入：托盘菜单 / 状态条 / 菜单栏都可能同时要求打开设置，
        # 已有窗口就把它提到最前并切到对应分类，不再开第二个
        old = getattr(self, "_settings_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.deiconify()
                    old.lift()
                    old.focus_force()
                    fn = getattr(old, "_show_page", None)
                    if callable(fn):
                        try:
                            fn(page)
                        except Exception:
                            pass
                    return
            except Exception:
                pass
            self._settings_win = None
        s = getattr(self, "ui_scale", 1.0)
        fam = self.fam
        win = tk.Toplevel(self.root)
        win.title("设置")
        win.configure(bg=CLR_BG)
        win.transient(self.root)
        win.resizable(False, False)
        apply_window_icon(win)
        win.grab_set()

        # ---- 左侧分类导航（加宽 + 品牌区） ----
        side = tk.Frame(win, bg=CLR_CARD, width=int(196 * s),
                        highlightbackground=CLR_BORDER, highlightthickness=1)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        # 品牌区（设计稿：logo + 名称 + SETTINGS 副标）
        brand = tk.Frame(side, bg=CLR_CARD)
        brand.pack(fill="x", padx=int(16 * s), pady=(18 * s, 12 * s))
        bmark = tk.Label(brand, text="仓", bg=CLR_ACCENT, fg="#FFFFFF",
                         font=(fam, 12, "bold"), width=2, height=1)
        bmark.pack(side="left", padx=(0, int(9 * s)))
        btxt = tk.Frame(brand, bg=CLR_CARD)
        btxt.pack(side="left")
        tk.Label(btxt, text="仓管家", bg=CLR_CARD, fg=CLR_TEXT,
                 font=(fam, 12, "bold")).pack(anchor="w")
        tk.Label(btxt, text="SETTINGS · 偏好与系统", bg=CLR_CARD,
                 fg=CLR_MUTED, font=(fam, 7)).pack(anchor="w", pady=(2 * s, 0))
        tk.Frame(side, bg=CLR_BORDER, height=1).pack(fill="x")

        content = tk.Frame(win, bg=CLR_BG)
        content.pack(side="left", fill="both", expand=True)

        # ---- 顶栏：面包屑 + 搜索设置项（设计稿：搜索框收进顶栏） ----
        topbar = tk.Frame(content, bg=CLR_CARD)
        topbar.pack(fill="x")
        tk.Frame(topbar, bg=CLR_BORDER, height=1).pack(fill="x", side="bottom")
        crumb_var = tk.StringVar(value="设置 /  外观")
        tk.Label(topbar, textvariable=crumb_var, bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 9)).pack(side="left", padx=int(22 * s),
                                     pady=int(14 * s))
        PLACEHOLDER = "\U0001f50d  搜索设置项… 按回车跳到第一项"
        search_index = []       # (key, 文本, 卡片Frame)，页面建完后填充
        search_hits = []
        srch_bar = tk.Frame(topbar, bg=CLR_CARD)
        srch_bar.pack(side="right", padx=int(22 * s), pady=int(11 * s))
        var_srch = tk.StringVar()
        srch_ent = ttk.Entry(srch_bar, textvariable=var_srch, width=22,
                             font=(fam, 9))
        try:
            srch_ent.configure(foreground=CLR_MUTED)
        except Exception:
            pass
        srch_ent.pack(fill="x", ipady=int(2 * s))
        srch_ent.insert(0, PLACEHOLDER)
        srch_lb = tk.Listbox(srch_bar, font=(fam, 9), bg=CLR_CARD, fg=CLR_TEXT,
                        relief="flat", highlightthickness=1,
                        highlightbackground=CLR_BORDER, activestyle="none")
        _srch_lb_open = {"n": 0}

        def _placeholder(on):
            if on:
                try:
                    srch_ent.configure(foreground=CLR_MUTED)
                except Exception:
                    pass
                if not var_srch.get():
                    srch_ent.insert(0, PLACEHOLDER)
            else:
                try:
                    srch_ent.configure(foreground=CLR_TEXT)
                except Exception:
                    pass
                if var_srch.get() == PLACEHOLDER:
                    srch_ent.delete(0, "end")

        def _do_search(*_a):
            q = var_srch.get().strip().lower()
            if q == PLACEHOLDER.strip().lower() or not q:
                srch_lb.place_forget()
                return
            srch_lb.delete(0, "end")
            search_hits.clear()
            seen = set()
            pool = []
            for key, txt, card_f in search_index:
                if q in txt.lower() and (key, txt) not in seen:
                    seen.add((key, txt))
                    pool.append((len(txt), key, txt, card_f))
            # 短文本（标题/字段名）排前，长说明句排后
            pool.sort(key=lambda t: t[0])
            search_hits.extend((k, t, c) for _n, k, t, c in pool[:9])
            if not search_hits:
                srch_lb.insert("end", "（没有匹配的设置项）")
                srch_lb.configure(height=1)
            else:
                for key, txt, _c in search_hits:
                    srch_lb.insert("end", "%s ｜ %s" % (page_titles.get(key, key),
                                                   txt[:40]))
                srch_lb.configure(height=len(search_hits))
            _srch_lb_open["n"] += 1
            srch_lb.place(in_=srch_ent, relx=0, rely=1.0, y=2, relwidth=1.0,
                     height=min(len(search_hits) or 1, 9) * int(22 * s) + 6)
            srch_lb.lift()

        def _flash_card(card_f, n=0):
            cols = (CLR_LOW_BG, CLR_CARD)
            try:
                card_f.configure(bg=cols[n % 2])
            except Exception:
                return
            if n < 5:
                win.after(170, lambda: _flash_card(card_f, n + 1))
            else:
                try:
                    card_f.configure(bg=CLR_CARD)
                except Exception:
                    pass

        def _pick(i):
            if not (0 <= i < len(search_hits)):
                return
            key, _txt, card_f = search_hits[i]
            srch_lb.place_forget()
            var_srch.set("")
            _placeholder(True)
            show(key)

            def go():
                cv = canvases.get(key)
                body = bodies.get(key)
                try:
                    if cv and body:
                        frac = card_f.winfo_y() / float(
                            max(1, body.winfo_reqheight()))
                        cv.yview_moveto(max(0.0, frac - 0.04))
                except Exception:
                    pass
                _flash_card(card_f)
            win.after(90, go)

        def _search_key(e):
            if e.keysym == "Return":
                _pick(0)
            elif e.keysym == "Escape":
                srch_lb.place_forget()
                var_srch.set("")
                _placeholder(True)

        def _focus_ent(_e):
            _placeholder(False)
            srch_ent.icursor("end")

        srch_ent.bind("<FocusIn>", _focus_ent)
        srch_ent.bind("<FocusOut>", lambda e: win.after(150, lambda: (
            srch_lb.place_forget(),
            _placeholder(True) if not var_srch.get() else None)))
        srch_ent.bind("<Return>", _search_key)
        srch_ent.bind("<Escape>", _search_key)
        srch_ent.bind("<KeyRelease>", _do_search, add="+")
        srch_lb.bind("<<ListboxSelect>>", lambda e: (
            srch_lb.curselection() and _pick(srch_lb.curselection()[0])))
        srch_lb.bind("<Double-Button-1>", lambda e: (
            srch_lb.nearest(e.y) >= 0 and _pick(srch_lb.nearest(e.y))))

        pages = {}          # key -> 内容页 Frame（顶层，供 show 切换）
        item_cvs = {}       # key -> 导航项 Canvas（圆角胶囊背景）
        icons = {}
        titles = {}
        state = {"cur": "look", "hover": None}
        scroll_bodies = []  # (body_frame, on_wheel) —— 各页滚动内容区
        canvases = {}       # key -> 页面滚动画布（搜索跳转用）
        bodies = {}         # key -> 卡片宿主 Frame
        page_titles = {}    # key -> 分类名（搜索结果显示用）

        _pill_cache = {}

        def _pill_img(color):
            w, h = int(176 * s), int(34 * s)
            ck = (color, w, h)
            img = _pill_cache.get(ck)
            if img is None:
                from . import pillimg
                img = tk.PhotoImage(data=pillimg.roundrect_b64(w, h, color, 8),
                                    master=side)
                _pill_cache[ck] = img
            return img

        def _draw_item(key):
            cv = item_cvs.get(key)
            if cv is None:
                return
            try:
                if not cv.winfo_exists():
                    return
            except Exception:
                return
            on = state["cur"] == key
            hv = state["hover"] == key
            cv.delete("all")
            if on:
                cv.create_image(0, 0, image=_pill_img(CLR_ACCENT_LT),
                                anchor="nw")
            elif hv:
                cv.create_image(0, 0, image=_pill_img(CLR_TAB_HV), anchor="nw")
            label = "%s  %s" % (icons[key], titles[key])
            import tkinter.font as tkfont
            fnt = tkfont.Font(family=fam, size=10,
                              weight="bold" if on else "normal")
            maxw = max(int(130 * s),
                       (cv.winfo_width() or int(176 * s)) - int(14 * s))
            if fnt.measure(label) > maxw:      # 超宽截断，防画布边缘裁字
                while len(label) > 2 and fnt.measure(label + "…") > maxw:
                    label = label[:-1]
                label += "…"
            cv.create_text(int(12 * s), cv.winfo_height() // 2,
                           text=label, anchor="w", font=fnt,
                           fill=CLR_ACCENT if on else CLR_HEAD_FG)

        def _redraw_side():
            for k in item_cvs:
                _draw_item(k)

        def show(key):
            state["cur"] = key
            for f in pages.values():
                f.pack_forget()
            pages[key].pack(fill="both", expand=True)
            try:
                crumb_var.set("设置 /  %s" % titles.get(key,
                                                     page_titles.get(key, key)))
            except Exception:
                pass
            _redraw_side()

        def _side_header(text):
            tk.Label(side, text=text.upper(), bg=CLR_CARD, fg=CLR_MUTED,
                     font=(fam, 8, "bold")).pack(anchor="w",
                                                 padx=int(18 * s),
                                                 pady=(int(16 * s),
                                                       int(6 * s)))

        def _side_item(icon, text, key):
            icons[key] = icon
            titles[key] = text
            cv = tk.Canvas(side, width=int(176 * s), height=int(34 * s),
                           bg=CLR_CARD, highlightthickness=0, bd=0,
                           cursor="hand2")
            cv.pack(padx=int(10 * s), pady=(int(2 * s), 0))
            item_cvs[key] = cv
            cv.bind("<Configure>", lambda e, k=key: _draw_item(k))
            cv.bind("<Button-1>", lambda e, k=key: show(k))
            cv.bind("<Enter>", lambda e, k=key: (
                state.__setitem__("hover", k), _draw_item(k)))
            cv.bind("<Leave>", lambda e, k=key: (
                state.__setitem__("hover", None), _draw_item(k)))

        def _page(key, title=None, desc=None):
            pf = tk.Frame(content, bg=CLR_BG)
            pages[key] = pf
            page_titles[key] = title or key
            if title:
                hd = tk.Frame(pf, bg=CLR_BG)
                hd.pack(fill="x", padx=int(22 * s),
                        pady=(int(16 * s), int(10 * s)))
                tk.Label(hd, text=title, bg=CLR_BG, fg=CLR_TEXT,
                         font=(fam, 13, "bold")).pack(side="left")
                if desc:
                    tk.Label(hd, text=desc, bg=CLR_BG, fg=CLR_MUTED,
                             font=(fam, 9)).pack(side="left",
                                                 padx=(int(10 * s), 0),
                                                 pady=(int(5 * s), 0))
            if key == "lan":
                return pf        # 局域网面板自带滚动体系
            # 其余页包一层可滚动容器：Canvas + 纵向滚动条 + 滚轮
            outer = tk.Frame(pf, bg=CLR_BG)
            outer.pack(fill="both", expand=True)
            cv = tk.Canvas(outer, bg=CLR_BG, highlightthickness=0, bd=0)
            vsb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
            cv.configure(yscrollcommand=vsb.set)
            vsb.pack(side="right", fill="y")
            cv.pack(side="left", fill="both", expand=True)
            body = tk.Frame(cv, bg=CLR_BG)
            _cw = cv.create_window((0, 0), window=body, anchor="nw")
            body.bind("<Configure>",
                      lambda _e: cv.configure(scrollregion=cv.bbox("all")))
            cv.bind("<Configure>",
                    lambda _e: cv.itemconfigure(_cw, width=cv.winfo_width()))

            def _on_wheel(e, _cv=cv):
                f, l = _cv.yview()
                if f <= 0.0 and l >= 1.0:
                    return                       # 内容不满一屏，无需滚
                _cv.yview_scroll(int(-e.delta / 120), "units")
                return "break"

            def _bind_wheel(w, _on=_on_wheel):
                # 已有滚轮绑定 / 自带滚动的控件不动（树、下拉、文本框等）
                for c in w.winfo_children():
                    if c.winfo_class() in ("Treeview", "Listbox", "Text",
                                           "Scrollbar", "Combobox") \
                            or c.bind("<MouseWheel>"):
                        continue
                    c.bind("<MouseWheel>", _on)
                    _bind_wheel(c)

            cv.bind("<MouseWheel>", _on_wheel)
            body.bind("<MouseWheel>", _on_wheel)
            canvases[key] = cv
            bodies[key] = body
            scroll_bodies.append((body, _bind_wheel))
            return body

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

        def card(parent, title, subtitle=None, icon=None, tag=None):
            """一张设置卡片：圆角边框 + 图标方块 + 标题 + 灰色说明 + 内容区。"""
            wrap = tk.Frame(parent, bg=CLR_BG)
            wrap.pack(fill="x", padx=int(22 * s), pady=(0, int(15 * s)))
            # pad 必须等于圆角半径：白色内容 Frame 是方角的，若贴着 Canvas
            # 边缘（旧版 pad=1）会把四角的圆弧整个盖住，卡片看起来仍是直角。
            # 退到弧线内侧后，四角露出 Canvas 画的圆角底。
            pad = int(11 * s)
            # 初始高度必须 > 2*pad：嵌入窗口从 (pad,pad) 起，若 Canvas 太矮
            # 窗口完全落在视口外，Tk 不映射它 → c 拿不到尺寸 → 高度永远撑不开
            cv = tk.Canvas(wrap, bg=CLR_BG, highlightthickness=0, bd=0,
                           height=2 * pad + int(20 * s))
            cv.pack(fill="x")
            c = tk.Frame(cv, bg=CLR_CARD)
            _win = cv.create_window(pad, pad, window=c, anchor="nw")
            _rim = {"ids": []}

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
                _rim["ids"] = _roundrect(
                    cv, 0, 0, w + 2 * pad - 1, h + 2 * pad - 1,
                    pad, CLR_CARD, CLR_BORDER, "cardrim")
                cv.tag_lower("cardrim")

            cv.bind("<Configure>", lambda e: (_fit_width(), _paint()))
            c.bind("<Configure>", _paint)
            # 内容 frame 别名（后续代码仍用 c 装配内容）
            # 内边距减掉 pad 的量，内容到卡片边缘的视觉距离与旧版一致
            head = tk.Frame(c, bg=CLR_CARD)
            head.pack(fill="x", padx=int(8 * s), pady=(int(9 * s),
                                                       int(6 * s)))
            if icon:
                ib = tk.Label(head, text=icon, bg=CLR_ACCENT_LT,
                              fg=CLR_ACCENT, font=(fam, 11, "bold"),
                              width=2, height=1)
                ib.pack(side="left", padx=(0, int(11 * s)))
            ht = tk.Frame(head, bg=CLR_CARD)
            ht.pack(side="left", fill="x", expand=True)
            tl = tk.Frame(ht, bg=CLR_CARD)
            tl.pack(anchor="w")
            tk.Label(tl, text=title, bg=CLR_CARD, fg=CLR_HEAD_FG,
                     font=(fam, 11, "bold")).pack(side="left")
            if tag:
                tk.Label(tl, text=tag, bg=CLR_ACCENT_LT, fg=CLR_ACCENT,
                         font=(fam, 8, "bold"),
                         padx=int(7 * s), pady=int(1 * s)
                         ).pack(side="left", padx=(int(8 * s), 0))
            if subtitle:
                tk.Label(ht, text=subtitle, bg=CLR_CARD, fg=CLR_MUTED,
                         font=(fam, 8), justify="left",
                         anchor="w").pack(anchor="w", pady=(int(4 * s), 0))
            tk.Frame(c, bg=CLR_BORDER, height=1).pack(fill="x")
            inner = tk.Frame(c, bg=CLR_CARD)
            inner.pack(fill="x", padx=int(16 * s), pady=(int(8 * s),
                                                         int(14 * s)))
            return inner

        def hint(parent, text):
            tk.Label(parent, text=text, bg=CLR_CARD, fg=CLR_MUTED,
                     font=(fam, 8), justify="left", anchor="w",
                     wraplength=int(680 * s)).pack(fill="x", anchor="w",
                                                   pady=(int(8 * s), int(2 * s)))

        def hline(parent):
            """设计稿行间的细分隔线（--line 色）。"""
            tk.Frame(parent, bg=CLR_BORDER_LT, height=1).pack(fill="x")

        def srow(parent, title, desc=None, st=False):
            """设计稿的设置行：左「标题 + 灰色说明」，右控件区。

            st=True 时控件整行放标题下方（设计稿 .row.st）。
            """
            row = tk.Frame(parent, bg=CLR_CARD)
            row.pack(fill="x", pady=(int(10 * s), int(10 * s)))
            if st:
                tk.Label(row, text=title, bg=CLR_CARD, fg=CLR_TEXT,
                         font=(fam, 10)).pack(anchor="w")
                ctl = tk.Frame(row, bg=CLR_CARD)
                ctl.pack(fill="x", pady=(int(6 * s), 0))
            else:
                lab = tk.Frame(row, bg=CLR_CARD)
                lab.pack(side="left", fill="both", expand=True)
                tk.Label(lab, text=title, bg=CLR_CARD, fg=CLR_TEXT,
                         font=(fam, 10)).pack(anchor="w")
                if desc:
                    tk.Label(lab, text=desc, bg=CLR_CARD, fg=CLR_MUTED,
                             font=(fam, 8), justify="left",
                             anchor="w").pack(anchor="w",
                                              pady=(int(3 * s), 0))
                ctl = tk.Frame(row, bg=CLR_CARD)
                ctl.pack(side="right", padx=(int(12 * s), 0))
            return ctl

        def brow(parent, pady_top=None):
            """右对齐的按钮行（设计稿 justify-content:flex-end 的 .row）。"""
            f = tk.Frame(parent, bg=CLR_CARD)
            f.pack(fill="x",
                   pady=((pady_top if pady_top is not None
                          else int(4 * s)), int(2 * s)))
            return f

        def kbd_chip(parent, text):
            """键帽（设计稿 .kbd2）：浅底 + 描边 + 底边加粗 + 等宽字体。"""
            f = tk.Frame(parent, bg=CLR_BG,
                         highlightbackground=CLR_BORDER, highlightthickness=1)
            f.pack(side="right")
            tk.Label(f, text=text, bg=CLR_BG, fg=CLR_HEAD_FG,
                     font=("Consolas", 9)).pack(ipadx=int(7 * s),
                                                ipady=int(1 * s))
            tk.Frame(f, bg=CLR_BORDER, height=1).pack(side="bottom", fill="x")
            return f

        # ================================================== 外观
        pf = _page("look", "外观", "主题、字体与表格的显示偏好")
        inner = card(pf, "外观", "选择后点「应用外观」，界面原地刷新（无需重启）", icon="◐")
        var_theme = tk.StringVar(value=str(self.settings.get("ui_theme")
                                           or UI_THEME))
        ctl = srow(inner, "主题", "浅色适合白天，深色适合夜间或弱光环境")
        for val, txt in (("light", "浅色"), ("dark", "深色")):
            tk.Radiobutton(ctl, text=txt, value=val, variable=var_theme,
                           bg=CLR_CARD, fg=CLR_TEXT, selectcolor=CLR_INPUT,
                           activebackground=CLR_CARD, highlightthickness=0,
                           font=(fam, 9)).pack(side="left", padx=(0, int(14 * s)))
        hline(inner)
        var_font = tk.StringVar(
            value=str(float(self.settings.get("font_scale", 1.0) or 1.0)))
        ctl = srow(inner, "字体大小", "按屏幕分辨率选择合适的字号")
        for txt, val in FONT_SCALES:
            tk.Radiobutton(ctl, text=txt, value=str(val), variable=var_font,
                           bg=CLR_CARD, fg=CLR_TEXT, selectcolor=CLR_INPUT,
                           activebackground=CLR_CARD, highlightthickness=0,
                           font=(fam, 9)).pack(side="left", padx=(0, int(14 * s)))
        hline(inner)

        def apply_look():
            self.settings["ui_theme"] = var_theme.get()
            try:
                self.settings["font_scale"] = float(var_font.get())
            except (TypeError, ValueError):
                self.settings["font_scale"] = 1.0
            self._save_settings()
            self._soft_reboot()      # 原地重建界面，主题/字体立即生效

        rb = brow(inner)
        ttk.Button(rb, text="应用外观", style="Accent.TButton",
                   command=apply_look).pack(side="right")

        inner = card(pf, "表格", "每个仓库的列标题各自独立（手机端同步生效）", icon="▤")
        var_colren = tk.BooleanVar(value=bool(self.settings.get("col_rename",
                                                               True)))

        def save_colren(*_a):
            self.settings["col_rename"] = bool(var_colren.get())
            self._save_settings()

        var_colren.trace_add("write", save_colren)
        ctl = srow(inner, "允许手动更改列标题", "右键点表头改名，留空恢复默认")
        tk.Checkbutton(ctl, variable=var_colren, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        hint(inner, "改过的标题按仓库保存：新建仓库也可以按自己的记录习惯改名。")

        inner = card(pf, "表格显示", "这几项只影响本机界面显示，不改变任何数据", icon="◫")
        try:
            if not hasattr(self, "var_show_detail"):
                self.var_show_detail = tk.BooleanVar(
                    value=bool(self.settings.get("show_detail", True)))
        except Exception:
            pass
        ctl = srow(inner, "显示详情面板", "表格下方，选中行即可看完整信息")
        tk.Checkbutton(ctl, variable=self.var_show_detail, bg=CLR_CARD,
                       fg=CLR_TEXT, selectcolor=CLR_INPUT,
                       activebackground=CLR_CARD, highlightthickness=0,
                       font=(fam, 9),
                       command=self._toggle_detail).pack(side="left")
        hline(inner)
        var_zebra = tk.BooleanVar(value=self._zebra_on())
        ctl = srow(inner, "斑马纹", "隔行浅色底，长列表更容易对齐行")
        tk.Checkbutton(ctl, variable=var_zebra, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9),
                       command=lambda: self.set_zebra(var_zebra.get())
                       ).pack(side="left")
        hline(inner)
        var_anim = tk.BooleanVar(
            value=bool(self.settings.get("toggle_anim", True)))

        def save_anim(*_a):
            self.settings["toggle_anim"] = bool(var_anim.get())
            self._save_settings()
            if self._toggle_anim is not None:
                self._toggle_anim(bool(var_anim.get()))

        var_anim.trace_add("write", save_anim)
        ctl = srow(inner, "开关动效", "编辑弹窗里的上架开关滑动动画")
        tk.Checkbutton(ctl, variable=var_anim, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        hint(inner, "关掉后拨动开关瞬间切换，低配电脑上更跟手。")

        inner = card(pf, "显示的列", "只留常用的列，一行能多显示几列（右键点表头也能改）", icon="▦")
        grid = tk.Frame(inner, bg=CLR_CARD)
        grid.pack(fill="x", pady=(int(4 * s), int(4 * s)))
        col_vars = {}

        def on_col(k, v):
            self._toggle_col(k, bool(v.get()))
            if (k in self.visible_cols) != bool(v.get()):
                v.set(k in self.visible_cols)     # 被「至少留一列」挡回时复原

        for i, k in enumerate(FIELD_KEYS):
            cv_ = tk.BooleanVar(value=k in self.visible_cols)
            col_vars[k] = cv_
            tk.Checkbutton(grid, text=FIELD_LABEL[k], variable=cv_,
                           bg=CLR_CARD, fg=CLR_TEXT, selectcolor=CLR_INPUT,
                           activebackground=CLR_CARD, highlightthickness=0,
                           font=(fam, 9),
                           anchor="w",
                           command=lambda kk=k, vv=cv_: on_col(kk, vv)
                           ).grid(row=i // 5, column=i % 5, sticky="w",
                                  padx=(0, int(18 * s)), pady=int(3 * s))

        def all_cols():
            self.visible_cols = list(FIELD_KEYS)
            for k, v in col_vars.items():
                v.set(True)
            self.render_page()
            self._save_settings()

        ttk.Button(inner, text="显示全部列", style="Ghost.TButton",
                   command=all_cols).pack(anchor="e", pady=(int(6 * s), 0))
        hline(inner)
        hint(inner, "至少保留一列；隐藏只影响本机显示，导出的表格仍是全部字段。")

        inner = card(pf, "列表与搜索", "只影响本机的查看习惯，不改动任何数据", icon="⌕")
        ctl = srow(inner, "默认排序")
        var_sort = tk.StringVar(value=SORT_CHOICES.get(self.default_sort,
                                                       SORT_CHOICES["none"]))
        cb_sort = guard_combobox(ttk.Combobox(ctl, textvariable=var_sort,
                                              state="readonly",
                                              width=18, font=(fam, 9),
                                              values=list(SORT_CHOICES.values())))
        cb_sort.pack(side="left")

        def on_sort(*_a):
            val = "none"
            for k, txt in SORT_CHOICES.items():
                if txt == var_sort.get():
                    val = k
            self.default_sort = val
            self.settings["default_sort"] = val
            self.sort_key = None if val == "none" else val
            self.sort_desc = bool(SORT_DESC.get(val, False))
            self._save_settings()
            self.apply_filters()

        cb_sort.bind("<<ComboboxSelected>>", on_sort)
        hline(inner)
        ctl = srow(inner, "搜索范围")
        scope_names = ["全部字段", "仅编号和型号"]
        var_scope = tk.StringVar(value=scope_names[0] if self.search_scope == "all"
                                 else scope_names[1])
        cb_scope = guard_combobox(ttk.Combobox(ctl, textvariable=var_scope,
                                               state="readonly",
                                               width=14, font=(fam, 9),
                                               values=scope_names))
        cb_scope.pack(side="left")

        def on_scope(*_a):
            self.search_scope = "key" if var_scope.get() == scope_names[1] else "all"
            self.settings["search_scope"] = self.search_scope
            self._save_settings()
            self.apply_filters()

        cb_scope.bind("<<ComboboxSelected>>", on_scope)
        hline(inner)
        hint(inner, "「仅编号和型号」搜得更快，也不会被备注里的字误命中；"
                    "「全部字段」还能搜品牌、品类、成色、货架。")

        # ================================================== 快捷键
        pf = _page("keys", "快捷键", "即时生效，输入框里打字不受影响")
        inner = card(pf, "快捷键", "双击一行修改，改完立即生效", icon="⌨")
        sc_cfg = dict(self.settings.get("shortcuts") or {})
        sel_sc = {"sid": None}

        # 设计稿表格：浅底表头（功能左 / 快捷键右）+ 细分隔线行 + 键帽
        tbl = tk.Frame(inner, bg=CLR_CARD)
        tbl.pack(fill="x")
        hd = tk.Frame(tbl, bg=CLR_BG, highlightbackground=CLR_BORDER,
                      highlightthickness=1)
        hd.pack(fill="x")
        tk.Label(hd, text="功能", bg=CLR_BG, fg=CLR_MUTED,
                 font=(fam, 8)).pack(side="left", padx=(int(10 * s), 0),
                                     pady=int(5 * s))
        tk.Label(hd, text="快捷键", bg=CLR_BG, fg=CLR_MUTED,
                 font=(fam, 8)).pack(side="right", padx=(0, int(10 * s)),
                                     pady=int(5 * s))
        rows_box = tk.Frame(tbl, bg=CLR_CARD)
        rows_box.pack(fill="x")

        def fill_sc():
            for w in rows_box.winfo_children():
                w.destroy()
            n = len(self.SC_DEFS)
            for i, (sid, label, dflt, _t) in enumerate(self.SC_DEFS):
                on = sel_sc["sid"] == sid
                bg = CLR_ACCENT_LT if on else CLR_CARD
                r = tk.Frame(rows_box, bg=bg)
                r.pack(fill="x")
                lab = tk.Label(r, text=label, bg=bg, fg=CLR_TEXT,
                               font=(fam, 9))
                lab.pack(side="left", padx=int(10 * s), pady=int(6 * s))
                key_txt = str(sc_cfg.get(sid, dflt) or "（禁用）")
                if key_txt == "（禁用）":
                    tk.Label(r, text=key_txt, bg=bg, fg=CLR_MUTED,
                             font=(fam, 8)).pack(side="right",
                                                 padx=int(10 * s))
                else:
                    kbd_chip(r, key_txt)
                    tk.Frame(r, bg=bg, width=int(10 * s)).pack(side="right")

                def _sel(_e=None, s_=sid):
                    sel_sc["sid"] = s_
                    fill_sc()

                def _dbl(_e=None, s_=sid):
                    capture_key(s_)

                for w in (r, lab):
                    w.bind("<Button-1>", _sel)
                    w.bind("<Double-Button-1>", _dbl)
                if i < n - 1:
                    tk.Frame(rows_box, bg=CLR_BORDER_LT,
                             height=1).pack(fill="x")

        fill_sc()

        def capture_key(sid=None):
            if sid is None:
                sid = sel_sc["sid"]
            if not sid:
                messagebox.showinfo("修改快捷键", "请先在列表里选中一个功能。",
                                    parent=win)
                return
            cw = tk.Toplevel(win)
            cw.title("按下快捷键")
            cw.configure(bg=CLR_CARD)
            cw.transient(win)
            cw.grab_set()
            cw.geometry("280x100")
            center_window(cw, win, size=(280, 100), force=True)
            tk.Label(cw, text="请按下新的快捷键\n（按 Esc 取消）", bg=CLR_CARD,
                     fg=CLR_TEXT, font=(fam, 10),
                     justify="center").pack(expand=True)

            def on_key(e):
                ks = e.keysym
                if ks in ("Control_L", "Control_R", "Shift_L", "Shift_R",
                          "Alt_L", "Alt_R", "Meta_L", "Meta_R"):
                    return
                if ks == "Escape":
                    cw.destroy()
                    return
                parts = []
                if e.state & 0x0004:
                    parts.append("Ctrl")
                if e.state & 0x0001:
                    parts.append("Shift")
                if e.state & 0x20000:
                    parts.append("Alt")
                name = ks[:1].upper() + ks[1:] if len(ks) == 1 else ks
                newkey = "+".join(parts + [name])
                # 冲突检查：同一按键不能绑两个功能
                for osid, _l, odflt, _t in self.SC_DEFS:
                    if osid != sid and str(sc_cfg.get(osid, odflt)) == newkey:
                        messagebox.showwarning("快捷键冲突",
                                               "%s 已被其他功能使用，请换一个。"
                                               % newkey, parent=cw)
                        return "break"
                sc_cfg[sid] = newkey
                self.settings["shortcuts"] = dict(sc_cfg)
                self._save_settings()
                self._rebind_shortcuts()
                fill_sc()
                cw.destroy()
                return "break"

            cw.bind("<Key>", on_key)
            cw.focus_set()

        def reset_sc():
            if messagebox.askyesno("恢复默认", "把所有快捷键恢复为默认设置？",
                                   parent=win):
                sc_cfg.clear()
                sel_sc["sid"] = None
                self.settings.pop("shortcuts", None)
                self._save_settings()
                self._rebind_shortcuts()
                fill_sc()

        rowb = brow(inner, pady_top=int(12 * s))
        ttk.Button(rowb, text="修改选中项的快捷键", style="Accent.TButton",
                   command=lambda: capture_key()).pack(side="right")
        ttk.Button(rowb, text="恢复默认",
                   command=reset_sc).pack(side="right", padx=(0, int(8 * s)))

        # ================================================== 启动行为
        pf = _page("start", "启动行为", "程序打开时的初始状态")
        inner = card(pf, "启动行为", icon="⌂")
        var_page = tk.StringVar(value=str(self.settings.get("startup_page")
                                          or "last"))
        ctl = srow(inner, "启动时打开")
        for val, txt in (("last", "记住上次的页面"), ("home", "库存列表")):
            tk.Radiobutton(ctl, text=txt, value=val, variable=var_page,
                           bg=CLR_CARD, fg=CLR_TEXT, selectcolor=CLR_INPUT,
                           activebackground=CLR_CARD, highlightthickness=0,
                           font=(fam, 9)).pack(side="left", padx=(0, int(14 * s)))
        hline(inner)
        var_maxed = tk.BooleanVar(
            value=bool(self.settings.get("start_maximized", False)))
        ctl = srow(inner, "启动时窗口最大化")
        tk.Checkbutton(ctl, variable=var_maxed, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        hint(inner, "启动行为在下次打开程序时生效")

        def save_page(*_a):
            self.settings["startup_page"] = var_page.get()
            self._save_settings()

        var_page.trace_add("write", save_page)

        def save_maxed():
            self.settings["start_maximized"] = bool(var_maxed.get())
            self._save_settings()

        var_maxed.trace_add("write", lambda *_a: save_maxed())

        # ================================================== 默认路径
        pf = _page("paths", "默认路径", "导入导出与照片对话框的初始目录")
        inner = card(pf, "默认路径",
                     "对导入 XLSX、导出文件、生成模板、添加照片等对话框生效",
                     icon="⚙")
        var_remember = tk.BooleanVar(
            value=bool(self.settings.get("remember_dir", True)))
        var_dir = tk.StringVar(
            value=str(self.settings.get("default_dir") or ""))

        def save_dir():
            self.settings["default_dir"] = var_dir.get().strip()
            self.settings["remember_dir"] = bool(var_remember.get())
            self._save_settings()

        ctl = srow(inner, "固定目录", "留空则使用上次使用的文件夹")
        ent = tk.Entry(ctl, textvariable=var_dir, width=26, font=(fam, 9),
                       bg=CLR_INPUT, fg=CLR_TEXT,
                       relief="solid", bd=1, highlightthickness=0)
        ent.pack(side="left", ipady=int(3 * s))

        def pick_default():
            d = filedialog.askdirectory(parent=win, title="选择默认文件夹",
                                        mustexist=True,
                                        initialdir=var_dir.get().strip()
                                        or self._dialog_dir())
            if d:
                var_dir.set(d)
                save_dir()

        ttk.Button(ctl, text="浏览…", width=6,
                   command=pick_default).pack(side="left", padx=(int(8 * s), 0))

        def clear_default():
            var_dir.set("")
            save_dir()

        ttk.Button(ctl, text="清除", style="Ghost.TButton", width=5,
                   command=clear_default).pack(side="left", padx=(int(8 * s), 0))
        hline(inner)
        ctl = srow(inner, "记住上次使用的文件夹", "优先于固定目录")
        tk.Checkbutton(ctl, variable=var_remember, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9),
                       command=save_dir).pack(side="left")
        ent.bind("<FocusOut>", lambda e=None: save_dir())

        # ================================================== 编号规则
        pf = _page("code", "编号规则", "新记录的自动编号方式")
        inner = card(pf, "自动编号",
                     "只影响之后新生成的编号；已有编号一律原样保留", icon="#")
        cur_prefix = str(self.settings.get("code_prefix") or "WL")
        try:
            cur_digits = int(self.settings.get("code_digits") or 5)
        except (TypeError, ValueError):
            cur_digits = 5
        var_pf = tk.StringVar(value=cur_prefix)
        var_dg = tk.StringVar(value=str(cur_digits))
        lbl_sample = tk.Label(inner, text="", bg=CLR_CARD, fg=CLR_ACCENT,
                              font=(fam, 10, "bold"))

        def sample():
            p = (var_pf.get() or "WL").strip().upper()
            try:
                d = max(3, min(8, int(var_dg.get())))
            except (TypeError, ValueError):
                d = 5
            return "%s-%s" % (p, "0" * (d - 1) + "1")

        def refresh_sample(*_a):
            lbl_sample.configure(text=sample())

        ctl = srow(inner, "前缀与位数", "例如 WL-00001")
        ent_pf = tk.Entry(ctl, textvariable=var_pf, width=8, font=(fam, 10),
                          bg=CLR_INPUT, fg=CLR_TEXT, relief="solid", bd=1,
                          highlightthickness=0)
        ent_pf.pack(side="left", ipady=int(3 * s), padx=(0, int(10 * s)))
        tk.Label(ctl, text="位数", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 9)).pack(side="left", padx=(0, int(6 * s)))
        ttk.Spinbox(ctl, from_=3, to=8, width=4, textvariable=var_dg,
                    font=(fam, 10), command=refresh_sample).pack(side="left")
        var_pf.trace_add("write", lambda *_a: refresh_sample())
        var_dg.trace_add("write", lambda *_a: refresh_sample())
        refresh_sample()
        hline(inner)
        ctl = srow(inner, "新编号示例")
        lbl_sample.pack(side="left")
        hline(inner)

        def save_code_rule():
            p = (var_pf.get() or "").strip().upper()
            p = "".join(ch for ch in p if ch.isalnum() or ch in "_-")[:8]
            try:
                d = max(3, min(8, int(var_dg.get())))
            except (TypeError, ValueError):
                d = 5
            if not p:
                messagebox.showwarning("编号规则", "前缀不能为空，例如 WL、SP、A1。",
                                       parent=win)
                return
            var_pf.set(p)
            var_dg.set(str(d))
            self.settings["code_prefix"] = p
            self.settings["code_digits"] = d
            self._save_settings()

            ok = True
            try:
                self.store.set_code_rule(p, d)      # 立即对下一次新增生效
            except Exception:
                ok = False                         # 客户端模式：编号由主机生成
            self._status("编号规则已改为 %s-%s"
                         % (p, "0" * (d - 1) + "1")
                         + ("" if ok else "（连接主机时以主机规则为准）"))

        def reset_code_rule():
            var_pf.set("WL")
            var_dg.set("5")
            save_code_rule()

        row_b = brow(inner)
        ttk.Button(row_b, text="保存规则", style="Accent.TButton",
                   command=save_code_rule).pack(side="right")
        ttk.Button(row_b, text="恢复 WL-00001", style="Ghost.TButton",
                   command=reset_code_rule).pack(side="right",
                                                 padx=(0, int(8 * s)))
        hline(inner)
        hint(inner, "库里已有编号时，新编号接着「最大尾号」往下排，不会重号；"
                    "改了前缀同理（旧的 WL-00012 之后是新的 SP-00013）。")
        hint(inner, "「覆盖全部」或清空数据后，计数器归零，从 1 号重新开始。")

        # ================================================== 数据安全
        pf = _page("backup", "数据安全", "自动备份与数据文件位置")
        var_ab = tk.BooleanVar(value=bool(self.settings.get("auto_backup",
                                                            True)))
        var_abf = tk.StringVar(value=str(self.settings.get("auto_backup_freq")
                                         or "daily"))
        var_abk = tk.StringVar(value=str(int(self.settings.get("auto_backup_keep",
                                                               10) or 10)))

        def save_ab(*_a):
            self.settings["auto_backup"] = bool(var_ab.get())
            self.settings["auto_backup_freq"] = var_abf.get()
            try:
                self.settings["auto_backup_keep"] = max(1, min(50, int(var_abk.get())))
            except (TypeError, ValueError):
                self.settings["auto_backup_keep"] = 10
            self._save_settings()

        inner = card(pf, "自动备份", "每次打开程序时检查：到了备份周期就静默备份一份，无需手动操作", icon="✦")
        ctl = srow(inner, "开启自动备份", "备份到数据文件夹的 backups 目录")
        tk.Checkbutton(ctl, variable=var_ab, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        ctl = srow(inner, "备份频率与保留份数")
        for val, txt in (("daily", "每天"), ("weekly", "每周")):
            tk.Radiobutton(ctl, text=txt, value=val, variable=var_abf,
                           bg=CLR_CARD, fg=CLR_TEXT, selectcolor=CLR_INPUT,
                           activebackground=CLR_CARD, highlightthickness=0,
                           font=(fam, 9)).pack(side="left", padx=(0, int(10 * s)))
        tk.Label(ctl, text="保留最近", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 9)).pack(side="left", padx=(int(6 * s), int(4 * s)))
        ttk.Spinbox(ctl, from_=1, to=50, width=4, textvariable=var_abk,
                    font=(fam, 9)).pack(side="left")
        tk.Label(ctl, text="份", bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 9)).pack(side="left", padx=(int(4 * s), 0))
        last_ts = float(self.settings.get("last_auto_backup") or 0)
        hline(inner)
        hint(inner, "上次自动备份：%s"
             % (datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d %H:%M")
                if last_ts else "还没有（下次打开程序时进行）"))
        var_ab.trace_add("write", save_ab)
        var_abf.trace_add("write", save_ab)
        var_abk.trace_add("write", save_ab)

        inner = card(pf, "数据文件夹", "备份、照片、日志都存在数据文件夹里", icon="📁")
        ctl = srow(inner, "位置", self.data_dir)

        def _open_dir(d):
            try:
                os.makedirs(d, exist_ok=True)
                os.startfile(d)      # noqa: 只在 Windows 运行
            except Exception as e:
                messagebox.showerror("打开文件夹", "打不开：%s" % e, parent=win)

        ttk.Button(ctl, text="打开数据文件夹",
                   command=lambda: _open_dir(self.data_dir)).pack(side="left")
        ttk.Button(ctl, text="打开备份文件夹", style="Ghost.TButton",
                   command=lambda: _open_dir(os.path.join(self.data_dir,
                                                          "backups"))
                   ).pack(side="left", padx=(int(8 * s), 0))
        hline(inner)
        hint(inner, "移动或拷贝整套数据到别的电脑：把数据文件夹整个复制过去即可。")

        # ================================================== 文件格式与兼容性
        pf = _page("format", "文件格式与兼容性", "CSV 编码与导出格式")
        inner = card(pf, "文件格式与兼容性", icon="⧉")
        ctl = srow(inner, "CSV 导出编码")
        enc_names = [("utf-8-sig", "Excel 兼容（推荐）"),
                     ("gbk", "GBK（旧版简体中文 Excel）"),
                     ("utf-8", "UTF-8（通用）")]
        enc_map = dict(enc_names)
        rev_map = {v: k for k, v in enc_names}
        var_enc = tk.StringVar(
            value=enc_map.get(str(self.settings.get("csv_encoding")
                                  or "utf-8-sig"), enc_map["utf-8-sig"]))
        cb = guard_combobox(ttk.Combobox(
            ctl, textvariable=var_enc, state="readonly",
            width=26, font=(fam, 9),
            values=[v for _k, v in enc_names]))

        def on_enc(*_a):
            self.settings["csv_encoding"] = rev_map.get(var_enc.get(),
                                                        "utf-8-sig")
            self._save_settings()

        cb.bind("<<ComboboxSelected>>", on_enc)
        cb.pack(side="left")
        hline(inner)
        hint(inner, "影响操作日志、销售利润表的 CSV 导出；XLSX 导出不受影响。"
                    "用 Excel 打开乱码时选「Excel 兼容」。")

        inner = card(pf, "默认导出格式",
                     "「导出库存」和「出售 / 出库记录」默认用这种格式，"
                     "统计报表与采购记录仍是 XLSX", icon="⇩")
        ctl = srow(inner, "默认格式")
        fmt_names = ["Excel 工作簿（.xlsx）", "CSV 表格（.csv）"]
        var_fmt = tk.StringVar(value=fmt_names[1] if self._export_fmt() == "csv"
                               else fmt_names[0])

        def on_fmt(*_a):
            self.settings["export_format"] = (
                "csv" if str(var_fmt.get()).startswith("CSV") else "xlsx")
            self._save_settings()

        cb_f = guard_combobox(ttk.Combobox(ctl, textvariable=var_fmt,
                                           state="readonly",
                                           width=24, font=(fam, 9),
                                           values=fmt_names))
        cb_f.bind("<<ComboboxSelected>>", on_fmt)
        cb_f.pack(side="left")
        hline(inner)
        hint(inner, "XLSX 带样式和汇总表；CSV 用 Excel / WPS 都能直接打开，"
                    "适合给别的软件导入。")

        # ================================================== 系统与后台
        pf = _page("system", "系统与后台", "开机启动、托盘、回收站与端口")
        inner = card(pf, "开机与托盘", "托盘功能只在本机生效，可随时关掉", icon="⚡")
        from . import autostart as _autostart
        var_boot = tk.BooleanVar(value=False)
        try:
            var_boot.set(_autostart.is_enabled())
        except Exception:
            pass

        def save_boot(*_a):
            want = bool(var_boot.get())
            try:
                got, msg = _autostart.sync(want)
            except Exception as e:
                got, msg = want, str(e)
            self.settings["autostart"] = bool(got)
            self._save_settings()
            if got != want:
                messagebox.showwarning(
                    "开机自启", "设置失败：%s\n\n可稍后再试，或用管理员身份运行一次本程序。"
                                % msg, parent=win)
                var_boot.set(bool(got))

        var_boot.trace_add("write", save_boot)
        ctl = srow(inner, "开机时自动启动", "登录 Windows 后自动打开仓管家")
        tk.Checkbutton(ctl, variable=var_boot, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        var_tray_min = tk.BooleanVar(
            value=bool(self.settings.get("min_to_tray", False)))

        def save_tray_min(*_a):
            self.settings["min_to_tray"] = bool(var_tray_min.get())
            self._save_settings()
            self._ensure_tray()

        var_tray_min.trace_add("write", save_tray_min)
        ctl = srow(inner, "最小化时隐藏到托盘", "不在任务栏占位置")
        tk.Checkbutton(ctl, variable=var_tray_min, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        var_tray_close = tk.BooleanVar(
            value=bool(self.settings.get("close_to_tray", False)))

        def save_tray_close(*_a):
            self.settings["close_to_tray"] = bool(var_tray_close.get())
            self._save_settings()
            self._ensure_tray()

        var_tray_close.trace_add("write", save_tray_close)
        ctl = srow(inner, "点关闭按钮时最小化到托盘", "共享服务继续运行")
        tk.Checkbutton(ctl, variable=var_tray_close, bg=CLR_CARD, fg=CLR_TEXT,
                       selectcolor=CLR_INPUT, activebackground=CLR_CARD,
                       highlightthickness=0, font=(fam, 9)).pack(side="left")
        hline(inner)
        hint(inner, "开启后右下角托盘会出现图标：左键单击显示窗口，右键可打开设置或真正退出。"
                    "局域网共享、手机访问在托盘状态下照常工作。")

        inner = card(pf, "回收站", "删除的记录先进回收站，超过保留天数的会在启动时自动彻底删除", icon="♻")
        ctl = srow(inner, "保留时间")
        day_names = [("永久保留", 0), ("30 天", 30), ("60 天", 60),
                     ("90 天", 90), ("180 天", 180)]
        day_to_name = {d: n for n, d in day_names}
        name_to_day = {n: d for n, d in day_names}
        try:
            cur_days = int(self.settings.get("recycle_days", 0) or 0)
        except (TypeError, ValueError):
            cur_days = 0
        var_days = tk.StringVar(value=day_to_name.get(cur_days, "永久保留"))

        def on_days(*_a):
            days = name_to_day.get(var_days.get(), 0)
            self.settings["recycle_days"] = days
            self._save_settings()
            if days > 0:
                n = self._purge_recycle_auto()
                messagebox.showinfo("回收站", "已设置保留 %d 天。%s"
                                    % (days, "本次清理了 %d 条旧记录。" % n
                                       if n else "暂无需要清理的旧记录。"),
                                    parent=win)

        cb_d = guard_combobox(ttk.Combobox(ctl, textvariable=var_days,
                                           state="readonly",
                                           width=14, font=(fam, 9),
                                           values=[n for n, _d in day_names]))
        cb_d.bind("<<ComboboxSelected>>", on_days)
        cb_d.pack(side="left")

        def clean_now():
            if name_to_day.get(var_days.get(), 0) <= 0:
                messagebox.showinfo("回收站", "当前是「永久保留」，"
                                              "先选择保留天数再清理。", parent=win)
                return
            n = self._purge_recycle_auto()
            messagebox.showinfo("回收站", "已清理 %d 条超过保留时间的记录。" % n
                                if n else "没有超过保留时间的记录。", parent=win)

        ttk.Button(ctl, text="立即清理", style="Ghost.TButton",
                   command=clean_now).pack(side="left", padx=(int(10 * s), 0))
        hline(inner)
        hint(inner, "回收站里的记录在保留期内随时可以恢复；改成「永久保留」则永不自动删除。")

        inner = card(pf, "局域网端口",
                     "共享服务用的端口；被别的软件占用导致开不了共享时改这里", icon="⚙")
        ctl = srow(inner, "端口", "默认 %d，范围 1024–65535" % DEFAULT_PORT)
        var_port = tk.StringVar(value=str(self.lan_cfg.get("port") or DEFAULT_PORT))
        tk.Entry(ctl, textvariable=var_port, width=8, font=(fam, 10),
                 bg=CLR_INPUT, fg=CLR_TEXT, relief="solid", bd=1,
                 highlightthickness=0).pack(side="left", ipady=int(3 * s))

        def save_port():
            try:
                p = int(str(var_port.get()).strip())
                if not 1024 <= p <= 65535:
                    raise ValueError
            except (TypeError, ValueError):
                messagebox.showwarning("局域网端口",
                                       "请填 1024-65535 之间的数字（常用 8080）。",
                                       parent=win)
                var_port.set(str(self.lan_cfg.get("port") or DEFAULT_PORT))
                return
            self.lan_cfg["port"] = p
            self._save_lan_cfg()
            try:
                self.lan_dlg.var_port.set(str(p))   # 同步到局域网面板的输入框
            except Exception:
                pass
            self._status("局域网端口已设为 %d%s"
                         % (p, "（正在共享，重新开启共享后生效）"
                            if self.lan_server else ""))

        ttk.Button(ctl, text="保存",
                   command=save_port).pack(side="left", padx=(int(8 * s), 0))
        hline(inner)
        hint(inner, "改完如果共享正在运行，需要先停止再开启共享才生效；"
                    "连接主机那一端要填同样的端口。")

        # ================================================== 局域网共享
        # 原独立「局域网共享」窗口整体并入（主机 / 连接主机 / 手机访问三卡片，
        # 自带滚动；app.lan_dlg 指向面板，轮询刷新通道照旧）
        pf = _page("lan")
        from .lanui import LanPanel
        lan_panel = LanPanel(pf, self, standalone=False)
        lan_panel.pack(fill="both", expand=True)
        self.lan_dlg = lan_panel

        # ================================================== 关于与维护
        pf = _page("about", "关于与维护", "版本、存储占用与数据体检")
        inner = card(pf, "关于", "所有数据都保存在本机，不上传任何服务器",
                     icon="ⓘ", tag="v%s" % APP_VERSION)
        ctl = srow(inner, "当前仓库", "%s · %s"
                   % (self.cur_wh()["name"],
                      os.path.basename(self.db_path) or "远程主机"))
        tk.Label(ctl, text=self.data_dir, bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 9)).pack(side="left")
        hline(inner)
        hint(inner, "整个数据文件夹复制到别的电脑，就是一套完整的数据（含照片与备份）。")

        inner = card(pf, "版本更新",
                     "启动约 9 秒后会自动检查一次，发现新版会弹窗询问；"
                     "这里可随时手动检查", icon="⇧")
        ctl = srow(inner, "当前版本", "v%s" % APP_VERSION)
        ttk.Button(ctl, text="检查更新", style="Accent.TButton",
                   command=self.check_update_manual).pack(side="left")
        hline(inner)
        hint(inner, "更新包来自 GitHub，下载完成后自动替换重启，无需手动安装。")

        inner = card(pf, "存储占用", "只统计不清理，数字随正常使用增长", icon="▣")
        store_vars = {}
        statf = tk.Frame(inner, bg=CLR_CARD)
        statf.pack(fill="x", pady=(int(4 * s), int(4 * s)))

        def _kv(label, key, bold=False):
            idx = len(store_vars)
            box = tk.Frame(statf, bg=CLR_BG, highlightbackground=CLR_BORDER_LT,
                           highlightthickness=1)
            box.grid(row=0, column=idx, sticky="nsew",
                     padx=(0 if idx == 0 else int(8 * s), 0))
            statf.columnconfigure(idx, weight=1)
            tk.Label(box, text=label, bg=CLR_BG, fg=CLR_MUTED,
                     font=(fam, 8)).pack(anchor="w", padx=int(10 * s),
                                         pady=(int(9 * s), 0))
            v = tk.StringVar(value="…")
            tk.Label(box, textvariable=v, bg=CLR_BG,
                     fg=CLR_ACCENT if bold else CLR_TEXT,
                     font=(fam, 11, "bold"),
                     anchor="w").pack(anchor="w", padx=int(10 * s),
                                      pady=(int(4 * s), int(9 * s)))
            store_vars[key] = v

        _kv("数据库", "db")
        _kv("记录", "cnt")
        _kv("照片", "photo")
        _kv("备份", "backup")
        _kv("合计", "all", True)

        def _backup_stat():
            d = os.path.join(self.data_dir, "backups")
            n = sz = 0
            try:
                for e in os.scandir(d):
                    try:
                        if not e.is_file() or not e.name.lower().endswith(".db"):
                            continue
                        n += 1
                        sz += e.stat().st_size
                    except OSError:
                        continue
            except OSError:
                pass
            return n, sz

        def refresh_store():
            def work():
                pn, ps = self.store.photo_stats()
                return {"db": self.store.db_size(), "pn": pn, "ps": ps,
                        "bk": _backup_stat(), "cnt": self.store.table_counts()}

            def done(res, err):
                try:
                    if err or not res:
                        store_vars["db"].set("统计失败")
                        return
                    c = res["cnt"]
                    bn, bs = res["bk"]
                    store_vars["db"].set(fmt_bytes(res["db"]))
                    store_vars["cnt"].set("{:,}".format(c["items"]))
                    store_vars["photo"].set("%d 张" % res["pn"])
                    store_vars["backup"].set("%d 份" % bn)
                    store_vars["all"].set(fmt_bytes(res["db"] + res["ps"] + bs))
                finally:
                    self._end_busy()

            self._run_bg(work, done, "正在统计占用…")

        ttk.Button(inner, text="重新统计", style="Ghost.TButton",
                   command=refresh_store).pack(anchor="e",
                                               pady=(int(6 * s), int(2 * s)))

        # ---- 数据体检 ----
        inner = card(pf, "数据体检",
                     "检查导入、出售留下的常见问题；只读，不改动任何数据", icon="✓")
        res_box = tk.Frame(inner, bg=CLR_CARD)
        res_box.pack(fill="x")
        lbl_health = tk.Label(inner, text="点「开始体检」查看当前数据的状况。",
                              bg=CLR_CARD, fg=CLR_MUTED, font=(fam, 8),
                              anchor="w", justify="left")
        health_cache = {"rows": []}

        def show_health_detail(r):
            dlg = tk.Toplevel(win)
            dlg.title(r["title"])
            dlg.configure(bg=CLR_BG)
            dlg.transient(win)
            dlg.grab_set()
            apply_window_icon(dlg)
            tk.Label(dlg, text=r["hint"], bg=CLR_BG, fg=CLR_MUTED,
                     font=(fam, 9), wraplength=520, justify="left",
                     anchor="w").pack(fill="x", padx=14, pady=(12, 6))
            wrap = tk.Frame(dlg, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                            highlightthickness=1)
            wrap.pack(fill="both", expand=True, padx=14)
            txt = tk.Text(wrap, height=min(18, max(5, r["count"])), width=56,
                          bg=CLR_CARD, fg=CLR_TEXT, font=(fam, 9),
                          relief="flat", bd=0, wrap="none")
            sb = ttk.Scrollbar(wrap, orient="vertical", command=txt.yview)
            txt.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            txt.pack(side="left", fill="both", expand=True)
            for line in r["rows"]:
                txt.insert("end", "%s\n" % line)
            txt.configure(state="disabled")
            ttk.Button(dlg, text="关闭", width=6,
                       command=dlg.destroy).pack(pady=12)
            center_window(dlg, win, size=(600, 420), force=True)

        def render_health(rows):
            health_cache["rows"] = rows
            for w in res_box.winfo_children():
                w.destroy()
            bad = 0
            n = len(rows)
            for i, r in enumerate(rows):
                ok = r["count"] == 0
                warn = (not ok) and r["level"] == "warn"
                if warn:
                    bad += 1
                line = tk.Frame(res_box, bg=CLR_CARD)
                line.pack(fill="x")
                tk.Label(line, text="✓" if ok else ("!" if warn else "·"),
                         bg=CLR_CARD,
                         fg=CLR_OK if ok else (CLR_WARN if warn else CLR_MUTED),
                         font=(fam, 10, "bold"), width=2).pack(side="left",
                                                               pady=int(7 * s))
                tk.Label(line, text=r["title"], bg=CLR_CARD, fg=CLR_TEXT,
                         font=(fam, 9)).pack(side="left", padx=(0, int(10 * s)))
                tk.Label(line, text="正常" if ok else "%d 条" % r["count"],
                         bg=CLR_ACCENT_LT,
                         fg=CLR_MUTED if ok else CLR_ACCENT,
                         font=(fam, 8, "bold"),
                         padx=int(7 * s), pady=int(2 * s)).pack(side="left")
                if not ok:
                    ttk.Button(line, text="查看", style="Ghost.TButton",
                               command=lambda rr=r: show_health_detail(rr)
                               ).pack(side="right")
                if i < n - 1:
                    tk.Frame(res_box, bg=CLR_BORDER_LT,
                             height=1).pack(fill="x")
            lbl_health.pack(fill="x", pady=(int(8 * s), 0))
            lbl_health.configure(
                text=("共 %d 项检查，%d 项建议处理。" % (len(rows), bad)) if bad
                else ("共 %d 项检查，全部正常。" % len(rows)))

        def run_health(silent=False):
            lbl_health.configure(text="正在检查…")
            if silent:
                try:
                    render_health(self.store.health_check())
                except Exception as e:
                    lbl_health.configure(text="检查失败：%s" % e)
                return
            def done(r, e):
                try:
                    if r and not e:
                        render_health(r)
                    else:
                        lbl_health.configure(text="检查失败：%s" % e)
                finally:
                    self._end_busy()

            self._run_bg(self.store.health_check, done, "正在体检数据…")

        def clean_orphans():
            orphans = self.store.orphan_photos()
            if not orphans:
                messagebox.showinfo("清理照片", "没有多余的照片文件。", parent=win)
                return
            tot = sum(int(o["n"]) for o in orphans)
            sz = sum(int(o["size"]) for o in orphans)
            lines = "\n".join(
                "· %s %s（%d 张）"
                % ("商品" if o["kind"] == "item" else "手机", o["code"], o["n"])
                for o in orphans[:10])
            if len(orphans) > 10:
                lines += "\n…共 %d 个编号" % len(orphans)
            if not messagebox.askyesno(
                    "清理多余照片",
                    "下面这些编号在库里已经不存在，照片还占着磁盘：\n\n%s\n\n"
                    "合计 %d 张，%s。\n\n删除后无法恢复（不影响任何库存记录）。"
                    "确定删除？" % (lines, tot, fmt_bytes(sz)),
                    parent=win, icon="warning"):
                return
            dirs, freed = self.store.photos_clear_orphans()
            messagebox.showinfo(
                "清理完成",
                "已删除 %d 个编号的照片，释放 %s。" % (dirs, fmt_bytes(freed))
                if dirs else "没有删除任何文件（可能已被占用）。", parent=win)
            refresh_store()
            run_health(silent=True)

        def export_health():
            rows = health_cache["rows"] or self.store.health_check()
            if not rows:
                messagebox.showinfo("导出报告", "先做一次体检。", parent=win)
                return
            default = "数据体检_%s_%s.txt" % (self.cur_wh()["name"],
                                             datetime.now().strftime("%Y%m%d_%H%M"))
            path = filedialog.asksaveasfilename(
                title="导出体检报告", parent=win, defaultextension=".txt",
                initialdir=self._dialog_dir(), initialfile=default,
                filetypes=[("文本文件", "*.txt")])
            if not path:
                return
            self._note_dir(path)
            lines = ["%s  数据体检报告" % APP_SHORT,
                     "时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M"),
                     "版本：%s    仓库：%s" % (APP_VERSION, self.cur_wh()["name"]),
                     "-" * 46]
            for r in rows:
                lines.append("%s  %s：%s"
                             % ("[需处理]" if r["level"] == "warn" and r["count"]
                                else "[检查]", r["title"],
                                "正常" if r["count"] == 0 else "%d 条" % r["count"]))
                if r["count"]:
                    lines.append("    说明：%s" % r["hint"])
                    for s_ in r["rows"][:50]:
                        lines.append("    - %s" % s_)
                    if r["count"] > 50:
                        lines.append("    …共 %d 条" % r["count"])
            try:
                with open(path, "w", encoding="utf-8-sig") as f:
                    f.write("\n".join(lines))
                self._status("体检报告已导出：%s" % os.path.basename(path))
                if messagebox.askyesno("导出完成", "报告已保存到：\n%s\n\n现在打开吗？"
                                       % path, parent=win):
                    self._open_file(path)
            except Exception as e:
                messagebox.showerror("导出失败", str(e), parent=win)

        rowh = brow(inner)
        ttk.Button(rowh, text="开始体检", style="Accent.TButton",
                   command=run_health).pack(side="right")
        ttk.Button(rowh, text="导出报告",
                   command=export_health).pack(side="right", padx=(0, int(8 * s)))
        ttk.Button(rowh, text="清理多余照片", style="Ghost.TButton",
                   command=clean_orphans).pack(side="right", padx=(0, int(8 * s)))

        # ---- 数据库维护 ----
        inner = card(pf, "数据库维护", "偶尔做一次即可，压缩期间请勿关闭程序", icon="🗄")
        lbl_maint = tk.Label(inner, text="", bg=CLR_CARD, fg=CLR_MUTED,
                             font=(fam, 8), anchor="w")

        def do_vacuum():
            if not messagebox.askyesno(
                    "压缩数据库",
                    "将整理数据库文件并回收已删除记录占用的空间。\n"
                    "几千条记录通常一两秒完成，期间不要关闭程序。\n\n现在压缩吗？",
                    parent=win):
                return

            def done(res, err):
                try:
                    if err or not res:
                        messagebox.showerror("压缩失败", "数据库正忙或不支持：%s\n\n"
                                             "如果是局域网主机模式，可先断开所有客户端再试。"
                                             % err, parent=win)
                        return
                    before, after = res
                    freed = max(0, before - after)
                    lbl_maint.configure(
                        text="上次压缩：%s → %s，释放 %s"
                        % (fmt_bytes(before), fmt_bytes(after), fmt_bytes(freed)))
                    messagebox.showinfo("压缩完成",
                                        "数据库从 %s 压缩到 %s，释放 %s。"
                                        % (fmt_bytes(before), fmt_bytes(after),
                                           fmt_bytes(freed)), parent=win)
                finally:
                    self._end_busy()
                    refresh_store()      # 占用数字跟着变（此时 busy 已释放）

            self._run_bg(self.store.vacuum, done, "正在压缩数据库…")

        def do_check():
            ok, msgs = self.store.integrity_check()
            if ok:
                messagebox.showinfo("完整性检查", "数据库结构完好，没有发现问题。",
                                    parent=win)
            else:
                messagebox.showwarning(
                    "完整性检查",
                    "发现异常：\n\n%s\n\n建议先用「数据安全」里的备份复制一份，"
                    "再联系维护人员。" % "\n".join(msgs), parent=win)

        ctl = srow(inner, "数据库文件",
                   "压缩只能回收「删除记录」留下的空洞，不会动任何现有数据。")
        ttk.Button(ctl, text="检查数据库完整性", style="Ghost.TButton",
                   command=do_check).pack(side="left")
        ttk.Button(ctl, text="压缩数据库",
                   command=do_vacuum).pack(side="left", padx=(int(8 * s), 0))
        hline(inner)
        hint(inner, "数据库使用 SQLite 单文件存储；照片与备份不进数据库，单独占用磁盘。")

        # 打开页面时自动统计一次占用（体检等用户主动点，避免每次开设置都扫库）
        try:
            win.after(120, refresh_store)
        except Exception:
            pass

        # ---- 左侧导航装配 ----
        _side_item("\u25d0", "外观", "look")
        _side_item("\u2328", "快捷键", "keys")
        _side_item("\u21c4", "局域网共享", "lan")
        _side_header("通用")
        _side_item("\u2302", "启动行为", "start")
        _side_item("\u2699", "默认路径", "paths")
        _side_item("#", "编号规则", "code")
        _side_item("\u2726", "数据安全", "backup")
        _side_item("\u29c9", "文件格式与兼容性", "format")
        _side_item("\u26a1", "系统与后台", "system")
        _side_item("\u24d8", "关于与维护", "about")
        tk.Frame(side, bg=CLR_CARD).pack(expand=True)   # 底部占位
        tk.Label(side, text="v%s" % APP_VERSION, bg=CLR_CARD, fg=CLR_MUTED,
                 font=(fam, 8)).pack(pady=(0, 10))

        # 滚轮覆盖：页面内容此刻已全部创建，递归绑到每个子控件
        for _body, _bindfn in scroll_bodies:
            _bindfn(_body)

        # ---- 搜索设置项：索引所有页面的文字，指向所属卡片 ----
        for _key, _pf in pages.items():
            _body = bodies.get(_key, _pf)
            _stack = list(_pf.winfo_children())
            while _stack:
                _w = _stack.pop()
                _stack.extend(_w.winfo_children())
                try:
                    _txt = str(_w.cget("text")).strip()
                except Exception:
                    continue
                if not _txt or "\n" in _txt or _txt.startswith("PY_VAR"):
                    continue
                _card = _w
                while _card.master is not None and _card.master not in \
                        (_body, _pf):
                    _card = _card.master
                if _card.master not in (_body, _pf):
                    continue
                search_index.append((_key, _txt, _card))
        win._search_index = search_index      # 探针/测试钩子
        win._search_pick = _pick
        win._search_do = _do_search

        def _close():
            try:
                lan_panel._cleanup()
            except Exception:
                pass
            if getattr(self, "_settings_win", None) is win:
                self._settings_win = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _close)
        win.bind("<Escape>", lambda e: _close())
        self._settings_win = win
        win._show_page = show
        show(page)
        center_window(win, self.root, size=(1040, 700), force=True)

    def _soft_reboot(self):
        """主题 / 字体大小即时生效：收尾后退出 mainloop，由 main() 原地重建界面。

        不再另起新进程（exe 自重启在个别情况下会报错），只在程序内部重建：
        停局域网共享 → 停托盘图标 → 保存设置 → 关数据库 → 退出事件循环；
        main() 检测到 _reboot 标记后按新调色板重建 App（主机模式会在新界面里
        自动恢复）。

        v1.47.1：必须停托盘图标（Shell_NotifyIcon NIM_DELETE）——之前只在
        on_close 里停，reboot 分支漏了，每次切主题都会 NIM_ADD 一个新图标，
        旧图标残留在任务栏，切一次多一个（用户截图反馈）。
        """
        self._stopped = True
        self._reboot = True
        if self.lan_server:
            try:
                self.lan_server.stop()
            except Exception:
                pass
            self.lan_server = None
        tr, self.tray = getattr(self, "tray", None), None
        if tr is not None:
            try:
                tr.stop()
            except Exception:
                pass
        self._save_settings()
        try:
            self.store.close()
        except Exception:
            pass
        try:
            self.root.quit()          # 结束 mainloop，回到 main() 的重建循环
        except Exception:
            pass

    # ---------------------------------------------------------- 操作日志页
    LOG_ACTS = ["新增", "导入", "修改", "批量修改", "上架", "下架", "删除", "恢复",
                "彻底删除", "清空回收站", "出售", "出库", "撤销出售", "修改出售",
                "手动补录出售", "采购入库", "清空全部", "重置编号", "手机上传商品",
                "手机上传出售", "手机删除商品", "手机删除出售", "清空手机数据",
                "转入库存", "添加照片", "删除照片"]

    def _build_log_tab(self):
        tab = self.tab_log
        bar = tk.Frame(tab, bg=CLR_CARD)
        bar.pack(fill="x", padx=10, pady=(8, 4))

        def lbl(text):
            return tk.Label(bar, text=text, bg=CLR_CARD, fg=CLR_MUTED,
                            font=(self.fam, 9))

        lbl("来源").pack(side="left")
        self.var_log_src = tk.StringVar(value="全部")
        self.cb_log_src = guard_combobox(ttk.Combobox(
            bar, textvariable=self.var_log_src,
            state="readonly", width=16, font=(self.fam, 9)))
        self.cb_log_src.pack(side="left", padx=(4, 10))
        lbl("操作").pack(side="left")
        self.var_log_act = tk.StringVar(value="全部")
        guard_combobox(ttk.Combobox(bar, textvariable=self.var_log_act,
                                    state="readonly",
                                    width=12, font=(self.fam, 9),
                                    values=["全部"] + self.LOG_ACTS)
                       ).pack(side="left", padx=(4, 10))
        lbl("范围").pack(side="left")
        self.var_log_days = tk.StringVar(value="近30天")
        guard_combobox(ttk.Combobox(bar, textvariable=self.var_log_days,
                                    state="readonly",
                                    width=8, font=(self.fam, 9),
                                    values=["今天", "近7天", "近30天", "全部"])
                       ).pack(side="left", padx=(4, 10))
        lbl("关键字").pack(side="left")
        self.var_log_kw = tk.StringVar()
        ttk.Entry(bar, textvariable=self.var_log_kw, width=18,
                  font=(self.fam, 9)).pack(side="left", fill="x", expand=True,
                                           padx=(4, 10))
        ttk.Button(bar, text="查询", style="Accent.TButton", width=6,
                   command=self._load_log).pack(side="left")
        ttk.Button(bar, text="导出 CSV", style="Ghost.TButton", width=9,
                   command=self._export_log).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="清空日志", style="Ghost.TButton", width=8,
                   command=self._clear_log).pack(side="left", padx=(6, 0))

        self.lbl_log_stat = tk.Label(tab, text="", bg=CLR_CARD, fg=CLR_MUTED,
                                     font=(self.fam, 8), anchor="w")
        self.lbl_log_stat.pack(fill="x", padx=12)

        wrap = tk.Frame(tab, bg=CLR_CARD, highlightbackground=CLR_BORDER,
                        highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=10, pady=(2, 8))
        cols = ("time", "src", "act", "code", "detail")
        self.tree_log = ttk.Treeview(wrap, columns=cols, show="headings")
        for key, title, w, anch in (("time", "时间", 130, "center"),
                                    ("src", "来源", 130, "center"),
                                    ("act", "操作", 90, "center"),
                                    ("code", "编号", 130, "center"),
                                    ("detail", "明细", 480, "w")):
            self.tree_log.heading(key, text=title)
            self.tree_log.column(key, width=w, anchor=anch)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree_log.yview)
        self.tree_log.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree_log.pack(fill="both", expand=True)
        self.tree_log.tag_configure("odd", background=CLR_ROW_ALT)
        self._log_first = True

    def _load_log(self):
        if getattr(self, "_log_loading", False):
            return
        self._log_loading = True
        try:
            days_map = {"今天": 1, "近7天": 7, "近30天": 30, "全部": 0}
            src = self.var_log_src.get()
            rows = self.store.oplog_list(
                src="" if src == "全部" else src,
                kw=(self.var_log_kw.get() or "").strip(),
                days=days_map.get(self.var_log_days.get(), 0))
            act = self.var_log_act.get()
            if act and act != "全部":
                rows = [r for r in rows if r.get("act") == act]
            self.cb_log_src.configure(values=["全部"] + self.store.oplog_srcs())
            tv = self.tree_log
            tv.delete(*tv.get_children())
            from datetime import datetime as _dt
            for i, r in enumerate(rows):
                t = _dt.fromtimestamp(r["ts"]).strftime("%m-%d %H:%M:%S")
                tv.insert("", "end", values=(
                    t, r.get("src") or "", r.get("act") or "",
                    r.get("code") or "", r.get("detail") or ""),
                    tags=("odd",) if (i % 2 and self._zebra_on()) else ())
            self.lbl_log_stat.configure(
                text="共 %d 条（最多显示最近 2000 条；日志保留 180 天自动清理）" % len(rows))
        except Exception as e:
            self.lbl_log_stat.configure(text="读取日志失败：%s" % e)
        finally:
            self._log_loading = False
        self._log_first = False

    def _export_log(self):
        try:
            items = self.tree_log.get_children()
            if not items:
                messagebox.showinfo("导出日志", "当前没有可导出的日志。", parent=self.root)
                return
            from tkinter import filedialog
            path = filedialog.asksaveasfilename(
                parent=self.root, title="导出操作日志",
                defaultextension=".csv",
                initialdir=self._dialog_dir(),
                initialfile="操作日志_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M"),
                filetypes=[("CSV 文件", "*.csv")])
            if not path:
                return
            self._note_dir(path)
            import csv
            with open(path, "w", newline="", encoding=self._csv_enc()) as f:
                w = csv.writer(f)
                w.writerow(["时间", "来源", "操作", "编号", "明细"])
                for iid in items:
                    w.writerow(self.tree_log.item(iid, "values"))
            self._status("已导出操作日志：%s" % path)
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=self.root)

    def _clear_log(self):
        if not messagebox.askyesno(
                "清空日志", "确定清空本仓库的全部操作日志吗？\n清空后不可恢复。",
                parent=self.root, icon="warning"):
            return
        self.store.oplog_clear()
        self.store.log_op("清空日志", "", "操作日志已清空")
        self._load_log()

    def show_help(self):
        """使用说明：独立窗口（左目录 + 可滚动正文 + 搜索），避免 messagebox 截断。"""
        from .help import HelpDialog, help_sections
        HelpDialog(self.root, help_sections(self.db_path), self.fam, APP_VERSION)

    def show_about(self):
        messagebox.showinfo(
            "关于",
            "%s\n版本 %s\n\n纯本地运行的仓库管理工具，数据保存在本机 SQLite 数据库，\n"
            "不联网、不上传，支持 Excel 导入导出与多维数据分析。\n\n数据目录：\n%s"
            % (APP_NAME, APP_VERSION, self.data_dir), parent=self.root)

    # ============================================================ 局域网共享
    def open_lan(self):
        """局域网共享已并入设置窗口：打开设置并定位到「局域网共享」分类。"""
        self.open_appearance(page="lan")

    def lan_status(self):
        srv = self.lan_server
        return {
            "mode": self.lan_mode,
            "port": int(self.lan_cfg.get("port") or DEFAULT_PORT),
            "code": str(self.lan_cfg.get("code") or ""),
            "host": str(self.lan_cfg.get("host") or ""),
            "ips": local_ips(),
            "running": bool(srv and srv.running),
            "clients": srv.snapshot() if srv else [],
            "default_allow": (srv.default_allow if srv
                              else bool(self.lan_cfg.get("default_allow"))),
            "phone_access": bool(srv.phone_access if srv
                                 else self.lan_cfg.get("phone_access", True)),
            "can_write": bool(self.can_write),
            "client_name": str(self.lan_cfg.get("client_name") or ""),
            "code_rotate": str(self.lan_cfg.get("code_rotate") or "off"),
            "last_code_rotate": float(self.lan_cfg.get("last_code_rotate") or 0),
        }

    # ------------------------------------------------------------ 顶部状态条
    def _lan_bar_widgets(self):
        if getattr(self, "lan_bar", None) is None:
            bar = tk.Frame(self.root, bg=CLR_LOW_BG,
                           highlightbackground=CLR_BORDER, highlightthickness=1)
            lbl = tk.Label(bar, text="", bg=CLR_LOW_BG, fg=CLR_LOW_FG,
                           font=(self.fam, 9), anchor="w")
            lbl.pack(side="left", padx=12, pady=5)
            btn_set = ttk.Button(bar, text="局域网设置", style="Ghost.TButton",
                                 width=11, command=self.open_lan)
            btn_set.pack(side="right", padx=(0, 10), pady=4)
            btn_req = ttk.Button(bar, text="请求录入", style="Ghost.TButton",
                                 width=9, command=self.ask_write_permission)
            btn_req.pack(side="right", padx=(0, 6), pady=4)
            self.lan_bar, self.lan_lbl = bar, lbl
            self.btn_lan_req, self.btn_lan_set = btn_req, btn_set
            bar._shown = False
        return self.lan_bar

    def _update_lan_ui(self, kind="auto", err=""):
        """客户端模式显示顶部状态条：绿色=可录入 / 橙色=只读 / 红色=断线。"""
        try:
            self._update_topbar_share()   # v1.46.0 顶栏共享状态胶囊
        except Exception:
            pass
        self._update_db_label()
        bar = self._lan_bar_widgets()
        if self.lan_mode != "client":
            if getattr(bar, "_shown", False):
                bar.pack_forget()
                bar._shown = False
            return
        if kind == "auto":
            kind = "ok" if self.can_write else "readonly"
        colors = {"ok": (CLR_ACCENT_LT, CLR_OK),
                  "readonly": (CLR_LOW_BG, CLR_LOW_FG),
                  "lost": (CLR_LOW_BG, CLR_DANGER)}
        bg, fg = colors.get(kind, colors["readonly"])
        host = self.lan_cfg.get("host") or ""
        if kind == "lost":
            text = "与主机 %s 断开：%s（当前显示的是最后一次读取的数据）" % (
                host, err or "网络不通")
        elif kind == "ok":
            text = "已连接主机 %s · 仓库「%s」 · 可录入" % (
                host, self.cur_wh()["name"])
        else:
            text = "只读模式 · 已连接主机 %s · 主机未授权本机录入（可查看、导出）" % host
        try:
            bar.configure(bg=bg)
            self.lan_lbl.configure(text=text, bg=bg, fg=fg)
        except Exception:
            pass
        if kind == "readonly":
            self.btn_lan_req.pack(side="right", padx=(0, 6), pady=4)
        else:
            self.btn_lan_req.pack_forget()
        if not getattr(bar, "_shown", False):
            try:
                bar.pack(fill="x", before=self.nb)
                bar._shown = True
            except Exception:
                pass

    def ask_write_permission(self):
        """客户端：请主机授权录入。"""
        if self.lan_mode != "client":
            return
        if self.can_write:
            messagebox.showinfo("录入权限", "本机已经可以录入了。", parent=self.root)
            return
        try:
            self.store.request_write()
        except HostUnreachable as e:
            messagebox.showerror("连接失败", str(e), parent=self.root)
            return
        except Exception as e:
            messagebox.showerror("请求失败", str(e), parent=self.root)
            return
        self._status("已向主机发送录入请求")
        messagebox.showinfo("请求已发送",
                            "已通知主机。\n请在主机电脑上点「允许」，本机随后会自动变为可录入。",
                            parent=self.root)

    # ------------------------------------------------------------ 主机
    def start_lan_host(self, port=None, code=None):
        if self.lan_mode == "client":
            ok, msg = self.disconnect_lan()
            if not ok:
                return False, msg
        port = int(port or self.lan_cfg.get("port") or DEFAULT_PORT)
        code = str(code or self.lan_cfg.get("code") or "").strip()
        if len(code) < 4:
            return False, "连接码至少 4 位"
        if self.lan_server:
            self.stop_lan_host()
        srv = LanServer(lambda: self.store, lambda: self.cur_wh()["name"],
                        code, port, on_event=self._lan_event)
        ok, msg = srv.start()
        if not ok:
            return False, msg
        srv.default_allow = bool(self.lan_cfg.get("default_allow"))
        srv.phone_access = bool(self.lan_cfg.get("phone_access", True))
        srv.set_blocked(self.lan_cfg.get("blocked") or [])
        srv.name_overrides = dict(self.lan_cfg.get("name_overrides") or {})
        self.lan_server = srv
        self.lan_mode = "host"
        self.lan_cfg.update({"mode": "host", "port": port, "code": code})
        self._save_lan_cfg()
        self._update_lan_ui()
        self._refresh_lan_dialog()
        self._status("局域网主机已开启：端口 %d，其他电脑用连接码 %s 连接"
                     % (port, code))
        return True, "主机服务已开启（端口 %d）" % port

    def stop_lan_host(self):
        if self.lan_server:
            self.lan_server.stop()
            self.lan_server = None
        if self.lan_mode == "host":
            self.lan_mode = "off"
            self.lan_cfg["mode"] = "off"
            self._save_lan_cfg()
        self._update_lan_ui()
        self._refresh_lan_dialog()
        return True, "已停止共享"

    def set_lan_allow(self, ip, flag):
        if self.lan_server:
            self.lan_server.allow(ip, flag)
        self._refresh_lan_dialog()

    def _wf_my_stage(self):
        """本机在制作流程里选的工位（-1 = 不限）；客户端模式下随请求上报。"""
        try:
            return int(self.settings.get("wf_my_stage", -1))
        except (TypeError, ValueError):
            return -1

    def set_lan_default_allow(self, flag):
        self.lan_cfg["default_allow"] = bool(flag)
        self._save_lan_cfg()
        if self.lan_server:
            self.lan_server.set_default_allow(flag)

    def set_phone_access(self, flag):
        """允许/禁止手机访问（总开关，关后手机网页与 App 都连不上）。"""
        self.lan_cfg["phone_access"] = bool(flag)
        self._save_lan_cfg()
        if self.lan_server:
            self.lan_server.set_phone_access(flag)

    # ---- 主机：移除连接 / 黑名单（v1.11.4）
    def lan_kick_client(self, ip):
        """移除连接：踢下线，对方之后仍可重新连接。"""
        if self.lan_server:
            self.lan_server.kick(ip)
            self._refresh_lan_dialog()
        return True, "已移除该电脑的连接"

    def lan_block_client(self, ip, name=""):
        """加入黑名单：持久拒绝该电脑连接（直到移出黑名单）。"""
        if self.lan_server:
            self.lan_server.block(ip, name)
        else:
            lst = [b for b in (self.lan_cfg.get("blocked") or [])
                   if b.get("ip") != ip]
            lst.append({"ip": ip, "name": name or "", "time": time.time()})
            self.lan_cfg["blocked"] = lst
        self.lan_cfg["blocked"] = (
            self.lan_server.blocked_snapshot() if self.lan_server
            else self.lan_cfg.get("blocked") or [])
        self._save_lan_cfg()
        return True, "已加入黑名单"

    def lan_rename_client(self, ip, name):
        """主机给某台客户端改显示名（覆盖客户端上报的名字，重启后仍生效）。"""
        if not self.lan_server:
            return False, "当前不是主机模式"
        ok = self.lan_server.rename_client(ip, name)
        if not ok:
            return False, "该电脑已断开，请刷新后再试"
        self.lan_cfg["name_overrides"] = dict(self.lan_server.name_overrides)
        self._save_lan_cfg()
        self._refresh_lan_dialog()
        return True, "已改名"

    def lan_sales_stats(self, days=0):
        """按来源汇总各台设备（主机/电脑/手机）的销售数据。"""
        return self.store.sales_stats_by_src(days)

    def lan_unblock(self, ip):
        """移出黑名单。"""
        if self.lan_server:
            self.lan_server.unblock(ip)
        self.lan_cfg["blocked"] = [b for b in (self.lan_cfg.get("blocked") or [])
                                   if b.get("ip") != ip]
        self._save_lan_cfg()
        self._refresh_lan_dialog()
        return True, "已移出黑名单"

    def lan_blocked(self):
        srv = self.lan_server
        return srv.blocked_snapshot() if srv else list(self.lan_cfg.get("blocked") or [])

    # ------------------------------------------------------------ 客户端
    def _start_auto_reconnect(self):
        """开机自动连回上次主机（v1.42.7）。

        客户端电脑第二天开机后不用再填地址和连接码：后台线程每 20 秒探测
        最近连过的主机，主机一上线就自动连上。手动「断开 / 回到本机」
        或手动连了别的目标后，本会话不再自动连。
        """
        self._auto_stop = False
        threading.Thread(target=self._auto_reconnect_work, daemon=True,
                         name="lan-auto").start()

    def _auto_reconnect_work(self):
        time.sleep(5.0)                # 先给界面一点启动时间再第一次探测
        while not self._stopped and not getattr(self, "_auto_stop", True):
            try:
                hist = [h for h in (self.lan_cfg.get("history") or [])
                        if isinstance(h, dict) and str(h.get("host") or "")
                        and str(h.get("code") or "")]
                if (self.lan_mode == "off"
                        and bool(self.lan_cfg.get("auto_reconnect", True))
                        and hist):
                    tgt = hist[0]
                    host = str(tgt.get("host"))
                    port = int(tgt.get("port") or DEFAULT_PORT)
                    code = str(tgt.get("code") or "")
                    rs = RemoteStore(host, port, code,
                                     self.lan_cfg.get("client_id") or "",
                                     self.lan_cfg.get("client_name") or "",
                                     timeout=5)
                    try:
                        rs.ping()
                    except Exception:
                        rs = None
                    # ping 成功后再核对一次（期间用户可能已手动连上/断开）
                    if rs is not None and self.lan_mode == "off" \
                            and not self._auto_stop:
                        box, evt = {}, threading.Event()
                        self._ui(self._auto_connect_done,
                                 host, port, code, rs, box, evt)
                        evt.wait(20)   # 连接（含读全量数据）最多等 20 秒
                        if box.get("ok"):
                            return     # 连上了，线程收工
            except Exception as e:
                # 自动重连线程不允许无声失效：出错打印到 stderr 便于排查
                try:
                    sys.stderr.write("[lan-auto] %s: %s\n"
                                     % (type(e).__name__, e))
                except Exception:
                    pass
            time.sleep(20.0)

    def _auto_connect_done(self, host, port, code, rs, box, evt):
        """后台线程 ping 通主机后，回到界面线程执行真正的热切换。"""
        try:
            if self.lan_mode == "off" and not self._auto_stop:
                ok, _msg = self.connect_lan(host, port, code, probe=rs)
                box["ok"] = bool(ok)
                if ok:
                    self._status("已自动连回主机 %s:%d（上次连接的主机，"
                                 "无需重新填写）" % (host, port))
            else:
                box["ok"] = False
        except Exception:
            box["ok"] = False
        finally:
            evt.set()

    def connect_lan(self, host, port=None, code="", probe=None):
        """连接到主机（热切换，不用重启程序）。

        probe：可选。弹窗里已在后台线程 ping 成功的 RemoteStore，
        直接复用，避免在界面线程再做一次网络探测（那会卡住窗口）。
        """
        host = str(host or "").strip()
        host = host.replace("http://", "").replace("/", "")
        if ":" in host:
            host, _, p = host.partition(":")
            port = port or p
        port = int(port or DEFAULT_PORT)
        code = str(code or "").strip()
        if not host:
            return False, "请填写主机地址（如 192.168.1.10）"
        if not code:
            return False, "请填写主机上显示的连接码"
        try:
            if probe is not None:
                rs = probe
                info = getattr(rs, "last_ping", None) or rs.ping()
            else:
                rs = RemoteStore(host, port, code,
                                 self.lan_cfg.get("client_id") or "",
                                 self.lan_cfg.get("client_name") or "")
                rs.wf_stage = self._wf_my_stage()
                rs.wf_station = str(self.settings.get("wf_my_station") or "")
                info = rs.ping()
        except Exception as e:
            return False, str(e)
        old = self.store
        if self.lan_server:
            self.lan_server.stop()
            self.lan_server = None
        try:
            old.close()
        except Exception:
            pass
        self.store = rs
        self.lan_mode = "client"
        self.can_write = bool(info.get("can_write"))
        self._remote_wh = str(info.get("warehouse") or "主机数据")
        self._lan_rev = int(info.get("rev") or 0)
        self.db_path = rs.path
        self.lan_cfg.update({"mode": "client", "host": host,
                             "port": port, "code": code})
        self._add_lan_history(host, port, code)
        self._auto_stop = True         # 手动连接成功后，自动重连线程收工
        self._save_lan_cfg()
        self._reload_all()
        self._update_lan_ui()
        self._refresh_lan_dialog()
        self._status("已连接主机 %s:%d（%s）"
                     % (host, port, "可录入" if self.can_write else "只读"))
        return True, "已连接主机 %s:%d" % (host, port)

    def disconnect_lan(self):
        """断开主机/停止共享，切回本机数据。"""
        if self.lan_mode == "off":
            return True, "当前已经是本机模式"
        if self.lan_server:
            self.lan_server.stop()
            self.lan_server = None
        try:
            self.store.close()
        except Exception:
            pass
        self.lan_mode = "off"
        self.can_write = True
        self._auto_stop = True         # 用户手动断开：本会话不再自动连回
        self._remote_wh = ""
        self._lan_rev = 0
        self.lan_cfg["mode"] = "off"
        self._save_lan_cfg()
        self.db_path = os.path.join(self.data_dir,
                                    self.warehouses[self.wh_index]["file"])
        self.store = Store(self.db_path)
        self._reload_all()
        self._update_lan_ui()
        self._refresh_lan_dialog()
        self._status("已切回本机数据")
        return True, "已切回本机数据"

    # ------------------------------------------------------------ 客户端轮询
    def _lan_tick(self):
        if self._stopped:
            return
        if self.lan_mode == "host" and getattr(self, "lan_dlg", None) is not None:
            try:
                if self.lan_dlg.winfo_viewable():
                    self._refresh_lan_dialog()   # 主机模式弹窗也轮询（在线列表/最近活动保鲜）
            except Exception:
                pass
        # 主机端：别的工位推进了制作单，本机停留在制作流程页时自动刷新
        if self.lan_mode == "host" and self.lan_server is not None:
            try:
                if self.nb.index(self.nb.select()) == 10:
                    st = self.store.wf_stamp()
                    if st != getattr(self, "_wf_stamp", None):
                        self._wf_stamp = st
                        self.tab_workflow.refresh_rows()
            except Exception:
                pass
        if self.lan_mode == "client" and not self._lan_busy:
            self._lan_busy = True

            def work():
                try:
                    info = self.store.ping()
                    self._ui(self._on_lan_info, info)
                except Exception as e:
                    self._ui(self._on_lan_error, str(e))
                finally:
                    self._lan_busy = False
            threading.Thread(target=work, daemon=True,
                             name="lan-poll").start()
        elif self.lan_mode == "client" and self._lan_pending:
            if self.root.grab_current() is None:
                self._lan_pending = False
                self._reload_from_host()
        try:
            self.root.after(4000, self._lan_tick)
        except tk.TclError:
            pass

    def _on_lan_info(self, info):
        if self.lan_mode != "client":
            return
        self._lan_kick_seen = False     # 连接恢复正常，被踢标记复位
        wh = str(info.get("warehouse") or "")
        if wh and wh != self._remote_wh:
            self._remote_wh = wh
            self._refresh_wh_ui()
        was = self.can_write
        self.can_write = bool(info.get("can_write"))
        if was != self.can_write:
            self._status("主机已%s本机录入权限" % ("授予" if self.can_write else "收回"))
        self._lan_last_ok = True
        rev = int(info.get("rev") or 0)
        if rev and rev != self._lan_rev:
            self._lan_rev = rev
            if self.root.grab_current() is not None:
                self._lan_pending = True
            else:
                self._reload_from_host()
        self._update_lan_ui("ok" if self.can_write else "readonly")

    def _on_lan_error(self, err):
        if self.lan_mode != "client":
            return
        # 断线时不要刷屏：状态条一直显示红字，状态栏只在第一次提示
        if getattr(self, "_lan_last_ok", True):
            self._status("与主机断开：%s" % err)
        self._lan_last_ok = False
        self._update_lan_ui("lost", err)
        # 被主机移除连接 / 加入黑名单：本机自动断开回本地模式，只弹一次
        if ("黑名单" in err or "移除本机的连接" in err) \
                and not getattr(self, "_lan_kick_seen", False):
            self._lan_kick_seen = True
            self._status(err)
            try:
                messagebox.showwarning("与主机断开", err, parent=self.root)
            except Exception:
                pass
            self._ui(self._on_lan_kicked)

    def _on_lan_kicked(self):
        if self.lan_mode != "client":
            return
        self.disconnect_lan()
        messagebox.showinfo("已回到本机数据",
                            "主机已移除本机的连接，已自动切回本机数据。\n"
                            "如需再次共享，请重新连接主机。", parent=self.root)

    def _reload_from_host(self):
        """主机数据变了：重新读一遍（保留筛选与页码）。"""
        if self.lan_mode != "client":
            return
        try:
            self.load_data()
            self.tab_sales.refresh_rows()
            self.tab_out.refresh_rows()
            self.tab_phone.refresh_rows()
            try:
                self.tab_workflow.refresh_rows()
            except Exception:
                pass
            self._status("已同步主机最新数据")
        except Exception as e:
            self._status("同步失败：%s" % e)
        self._update_lan_ui("ok" if self.can_write else "readonly")

    def _reload_all(self):
        """整体重载（切换本机/主机后）：清掉旧视图状态再读。"""
        for k in getattr(self, "f_vars", {}):
            try:
                self.f_vars[k].set("全部")
            except Exception:
                pass
        try:
            self.var_kw.set("")
            self.var_pmin.set("")
            self.var_pmax.set("")
        except Exception:
            pass
        self.sort_key = None
        self.sort_desc = False
        self.page = 1
        self._drag_anchor = None
        self._drag_block = None
        self._block_preview = None
        self.load_data(first=True)
        try:
            self.tab_sales.refresh_tab()
            self.tab_out.refresh_tab()
        except Exception:
            pass
        try:
            self.tab_ana.refresh()
        except Exception:
            pass

    # ------------------------------------------------------------ 主机事件
    def _lan_event(self, kind, payload):
        """由主机服务线程调用：转到 UI 线程处理。"""
        if kind == "request" and payload:
            self._ui(self._on_lan_write_request, payload)
        elif kind == "stage_req" and payload:
            self._ui(self._on_lan_stage_request, payload)
        else:
            self._ui(self._refresh_lan_dialog)

    def _on_lan_stage_request(self, payload):
        """某台电脑申请改制作工位：主机点头才生效。"""
        srv = self.lan_server
        if srv is None:
            return
        ip = payload.get("ip") or ""
        name = payload.get("name") or "未知电脑"
        try:
            stages = self.store.wf_stages()
        except Exception:
            stages = []
        to = int(payload.get("stage", -1))
        new = stages[to] if 0 <= to < len(stages) else "不限"
        ans = messagebox.askyesno(
            "工位变更申请",
            "%s 想把它的制作工位改成「%s」。\n\n"
            "同意后这台电脑只能推进停在该工位的制作单。\n"
            "要同意吗？" % (name, new), parent=self.root)
        srv.answer_stage(ip, bool(ans))

    def _on_lan_write_request(self, payload):
        name = payload.get("name") or "未知电脑"
        ip = payload.get("ip") or ""
        ans = messagebox.askyesno(
            "局域网录入请求",
            "%s（%s）请求录入权限。\n\n"
            "允许后，这台电脑可以新增 / 修改 / 出入库（数据仍然是这一份）。\n"
            "是否允许？" % (name, ip), parent=self.root, icon="question")
        if self.lan_server:
            self.lan_server.allow(ip, ans)
        self._status("已%s %s 的录入请求" % ("允许" if ans else "拒绝", name))
        self._refresh_lan_dialog()

    def _refresh_lan_dialog(self):
        dlg = getattr(self, "lan_dlg", None)
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.refresh()
            except Exception:
                pass

    # ------------------------------------------------------------ 只读保护
    def _guard_write(self):
        """客户端且未授权时，写入动作先给个明确提示。返回 True = 已拦下。"""
        if self.lan_mode != "client" or self.can_write:
            return False
        messagebox.showwarning(
            "只读模式",
            "本机当前是只读模式：主机没有授权本机录入。\n\n"
            "可以查看、筛选、导出；如果要录入，点顶部「请求录入」，\n"
            "或请主机在「局域网共享」窗口里勾选本机「允许录入」。",
            parent=self.root)
        return True

    def _report_callback_exception(self, exc, val, tb):
        """兜底：写操作被主机拒绝时给出人话提示，而不是一堆 traceback。"""
        if isinstance(val, PermissionDenied):
            messagebox.showwarning(
                "只读模式",
                "主机拒绝了这次操作：未授权本机录入。\n\n"
                "点顶部「请求录入」，或请主机在「局域网共享」里授权。",
                parent=self.root)
            return
        traceback.print_exception(exc, val, tb)
        # 打包成 exe 后没有控制台，用户只能看到一句 "TypeError: xxx"，
        # 定位不到哪一行。这里把最内层位置写进对话框，并落盘到 error.log。
        where, detail = "", ""
        try:
            frames = traceback.extract_tb(tb)
            if frames:
                f = frames[-1]
                where = "\n\n位置：%s 第 %d 行" % (os.path.basename(f.filename),
                                                 f.lineno)
                detail = "%s:%d" % (f.filename, f.lineno)
        except Exception:
            pass
        try:
            with open(os.path.join(self.data_dir, "error.log"), "a",
                      encoding="utf-8") as fp:
                fp.write("\n[%s]\n" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                traceback.print_exception(exc, val, tb, file=fp)
        except Exception:
            pass
        try:
            messagebox.showerror("操作失败", "%s: %s%s"
                                 % (exc.__name__, val, where),
                                 parent=self.root)
        except Exception:
            pass

    def on_close(self):
        # 关闭按钮：设置了「关闭时最小化到托盘」就只隐藏，真正退出走托盘菜单
        if (not self._quitting and self.tray is not None
                and bool(self.settings.get("close_to_tray"))):
            self._hide_to_tray()
            return
        self._quitting = True
        self._stopped = True
        tr, self.tray = getattr(self, "tray", None), None
        if tr is not None:
            try:
                tr.stop()
            except Exception:
                pass
        if self.lan_server:
            try:
                self.lan_server.stop()
            except Exception:
                pass
            self.lan_server = None
        self._save_settings()
        try:
            self.store.close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    while True:
        root = tk.Tk()
        try:
            from .screen import disable_window_animation
            disable_window_animation(root)
        except Exception:
            pass
        app = App(root)
        root.mainloop()
        reboot = bool(getattr(app, "_reboot", False))
        try:
            root.destroy()
        except Exception:
            pass
        if not reboot:
            break
    return 0
