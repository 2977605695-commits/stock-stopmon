# -*- coding: utf-8 -*-
"""
gui.py - 深色专业版监控界面（左分组导航 + 右个股明细）
================================================================================
布局：
  ┌──────────────────────────────────────────────────┐
  │ 📈 股票止损监控                 ●交易中  14:32:05 │  顶栏：标题+市场徽章+时钟
  ├──────────┬───────────────────────────────────────┤
  │ 📊 全部  │  代码 名称 状态 现价 买入价 浮盈 止损线 │
  │ 📄 未分组│  ……… 个股明细表（按左侧选中过滤）………  │
  │ 📁 白酒组│                                       │
  │ ＋新建   │                                       │
  ├──────────┴───────────────────────────────────────┤
  │ ➕添加持仓  📁归组  🗑移除          🔄立即刷新     │
  │ ● 盘中监控中，每 5 分钟自动检查一次                │  状态栏
  └──────────────────────────────────────────────────┘
交互：点左侧分组 → 右侧只看该组；右键分组可重命名/删除空组。
健壮性：轮询链/调度线程异常不死；全部异常落 error.log；对话框任何路径可关。
"""
import queue
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime, timedelta

import alerts
import data
import store
import tasks

# ----------------------------- 主题 -----------------------------
FONT = "Microsoft YaHei UI"
BG = "#14161B"          # 主背景
PANEL = "#1B1E25"       # 侧栏/顶栏/状态栏
CARD = "#22262F"        # 表格/卡片
LINE = "#2A2E38"        # 分隔线
ACCENT = "#3B82F6"      # 强调蓝
ACCENT_HV = "#2F6FE0"   # 按钮按下/悬停
FG = "#E8EAF0"          # 主文字
FG2 = "#9AA1AD"         # 次文字
UP = "#FF7A7A"          # 涨（红，A股习惯，暗底加亮）
DOWN = "#4ADE80"        # 跌（绿）
STOP_BG = "#4A3A22"     # 已止损行底色（暗琥珀）
AMBER = "#FBBF24"       # 止损状态文字

F_TITLE = (FONT, 16, "bold")
F_CLOCK = (FONT, 12)
F_NAV = (FONT, 13)
F_TABLE = (FONT, 13)
F_HEAD = (FONT, 12, "bold")
F_BTN = (FONT, 13, "bold")
F_STATUS = (FONT, 12)
F_SMALL = (FONT, 10)

STATUS_TEXT = {"ACTIVE": "监控中", "STOPPED": "已止损·等复购"}

COLS = [("code", "代码", 84), ("name", "名称", 120), ("status", "状态", 136),
        ("price", "现价", 96), ("buy", "买入价", 96), ("pnl", "浮盈%", 100),
        ("line", "止损线 / 复购价", 156)]

ERROR_LOG = store.BASE_DIR / "error.log"


def log_error(prefix, detail):
    """异常落 error.log（exe 旁），方便父母电脑上远程排查；超1MB轮转。"""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {prefix}\n{detail}\n")
        if ERROR_LOG.stat().st_size > 1_000_000:
            ERROR_LOG.rename(ERROR_LOG.with_suffix(".old.log"))
    except Exception:
        pass


def dark_button(parent, text, command, primary=False, small=False):
    """统一风格的深色按钮。"""
    btn = tk.Button(
        parent, text=text, command=command, relief="flat", cursor="hand2",
        font=(FONT, 12 if small else 14, "bold"), padx=14,
        pady=4 if small else 7,
        bg=ACCENT if primary else CARD,
        fg="#FFFFFF" if primary else FG,
        activebackground=ACCENT_HV if primary else LINE,
        activeforeground="#FFFFFF")
    return btn


def dark_entry(parent, width=18):
    return tk.Entry(parent, font=(FONT, 13), width=width, relief="flat",
                    bg=CARD, fg=FG, insertbackground=FG,
                    highlightthickness=1, highlightbackground=LINE,
                    highlightcolor=ACCENT, justify="center")


def run():
    app = App()
    app.root.mainloop()


# ===========================================================================
# 通用：深色输入对话框（新建分组 / 重命名用），返回输入串或 None
# ===========================================================================
def ask_string(parent, title, label, initial=""):
    win = tk.Toplevel(parent)
    win.title(title)
    win.configure(bg=BG)
    win.geometry("380x180")
    win.resizable(False, False)
    win.transient(parent)
    try:
        win.grab_set()
    except Exception:
        pass
    tk.Label(win, text=label, font=(FONT, 13), bg=BG, fg=FG).pack(pady=(20, 10))
    var = tk.StringVar(value=initial)
    ent = dark_entry(win)
    ent.configure(textvariable=var, width=16)
    ent.pack(pady=4)
    ent.focus_set()
    result = {"v": None}

    def ok():
        result["v"] = var.get().strip()
        win.destroy()

    dark_button(win, "确 定", ok, primary=True).pack(pady=14)
    win.bind("<Return>", lambda e: ok())
    win.bind("<Escape>", lambda e: win.destroy())
    win.wait_window()
    return result["v"]


# ===========================================================================
# 添加持仓对话框（独立类：自管输入框/防抖/trace，任何路径都能可靠关闭）
# ===========================================================================
class AddDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("添加持仓")
        self.configure(bg=BG)
        self.geometry("560x380")
        self.resizable(False, False)
        self.transient(app.root)
        self._cbname = None
        self._job = None

        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        try:
            self.grab_set()
        except Exception:
            pass
        try:
            self.ent_code.focus_set()
        except Exception:
            pass

    def _build(self):
        rows = [("股票代码", "6位数字，如 600519"),
                ("买入价", "数字，如 1500.5"),
                ("买入日期", "如 2026-08-14")]
        self.ents = {}
        for i, (lbl, hint) in enumerate(rows):
            tk.Label(self, text=lbl, font=(FONT, 13), bg=BG, fg=FG,
                     width=8, anchor="e").grid(row=i, column=0, padx=(16, 6),
                                               pady=10, sticky="e")
            ent = dark_entry(self)
            ent.configure(width=16, justify="left")
            ent.grid(row=i, column=1, padx=4, pady=10, sticky="w")
            tk.Label(self, text=hint, font=F_SMALL, bg=BG, fg=FG2) \
                .grid(row=i, column=2, padx=4, sticky="w")
            self.ents[lbl] = ent

        self.var_code = tk.StringVar(value="", master=self)
        self.ents["股票代码"].configure(textvariable=self.var_code)
        self.ents["买入日期"].insert(0, datetime.now().strftime("%Y-%m-%d"))

        self.var_name = tk.StringVar(value="", master=self)
        tk.Label(self, text="名称", font=(FONT, 13), bg=BG, fg=FG,
                 width=8, anchor="e").grid(row=3, column=0, padx=(16, 6), sticky="e")
        tk.Label(self, textvariable=self.var_name, font=(FONT, 12, "bold"),
                 bg=BG, fg=DOWN).grid(row=3, column=1, columnspan=2,
                                      padx=4, sticky="w")

        self._cbname = self.var_code.trace_add("write", self._on_code_input)

        frm = tk.Frame(self, bg=BG)
        frm.grid(row=4, column=0, columnspan=3, pady=(12, 2))
        dark_button(frm, "✓ 确认添加", self.on_ok, primary=True).pack(side="left", padx=8)
        dark_button(frm, "取 消", self.close).pack(side="left", padx=8)
        tk.Label(self, text="点右上角 × 或按 Esc 也可以关闭", font=(FONT, 9),
                 bg=BG, fg="#5A6270").grid(row=5, column=0, columnspan=3)

    def _on_code_input(self, *_):
        try:
            if self._job is not None:
                try:
                    self.after_cancel(self._job)
                except Exception:
                    pass
                self._job = None
            self._job = self.after(500, self._lookup_name)
        except Exception:
            log_error("代码输入处理异常", traceback.format_exc())

    def _lookup_name(self):
        self._job = None
        code = self.var_code.get().strip()
        if not (len(code) == 6 and code.isdigit()):
            return
        self.var_name.set("查询中…")

        def fetch():
            try:
                q = data.fetch_realtime([code])
                nm = q.get(code, {}).get("name", "")
            except Exception:
                nm = ""
            self.app.q.put(("name", code,
                            f"✓ {nm}" if nm else "✗ 没查到名称（不影响添加）"))
        threading.Thread(target=fetch, daemon=True).start()

    def show_name(self, code, text):
        if self.winfo_exists():
            self.var_name.set(text)

    def on_ok(self):
        code = self.var_code.get().strip()
        if not (len(code) == 6 and code.isdigit()):
            messagebox.showerror("输入有误", "股票代码应为 6 位数字，例如 600519", parent=self)
            return
        try:
            price = float(self.ents["买入价"].get().strip())
            if price <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("输入有误", "买入价请填数字，例如 1500.5", parent=self)
            return
        try:
            bdate = datetime.strptime(self.ents["买入日期"].get().strip(),
                                      "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            messagebox.showerror("输入有误", "买入日期格式：2026-08-14", parent=self)
            return
        if any(p["code"] == code for p in store.load_positions()):
            messagebox.showerror("已存在", f"{code} 已在监控列表中", parent=self)
            return
        name = self.var_name.get()
        name = name[2:].strip() if name.startswith("✓ ") else ""
        name = name or code
        store.add_position(code, name, price, bdate)
        store.save_state(code, store.init_state(code, name, price, bdate))
        self.close()
        self.app.refresh_all()
        threading.Thread(target=self.app._after_add, daemon=True).start()

    def close(self):
        try:
            if self._cbname is not None:
                try:
                    self.var_code.trace_remove("write", self._cbname)
                except Exception:
                    pass
                self._cbname = None
            if self._job is not None:
                try:
                    self.after_cancel(self._job)
                except Exception:
                    pass
                self._job = None
        finally:
            self.app._add_dlg = None
            try:
                self.destroy()
            except Exception:
                pass


# ===========================================================================
# 主窗口
# ===========================================================================
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("股票止损监控")
        self.root.geometry("1100x660")
        self.root.minsize(920, 540)
        self.root.configure(bg=BG)

        self.root.report_callback_exception = lambda exc, val, tb: log_error(
            "界面回调异常", "".join(traceback.format_exception(exc, val, tb)))
        threading.excepthook = lambda a: log_error(
            "线程异常", "".join(traceback.format_exception(
                a.exc_type, a.exc_value, a.exc_traceback)))

        self.q = queue.Queue()
        self.force_now = threading.Event()
        self._add_dlg = None
        self._nav_lock = False            # 导航重建期间屏蔽选择事件

        self._build_style()
        self._build_header()
        self._build_body()
        self._build_footer()
        self.refresh_all()

        threading.Thread(target=self._scheduler, daemon=True).start()
        self.root.after(600, self._poll_queue)
        self.root.after(1000, self._tick_clock)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ----------------------------- 样式 -----------------------------
    def _build_style(self):
        style = ttk.Style()
        style.theme_use("clam")           # clam 最易定制配色
        style.configure("Treeview", background=CARD, fieldbackground=CARD,
                        foreground=FG, rowheight=42, font=F_TABLE,
                        borderwidth=0, relief="flat")
        style.map("Treeview",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", "#FFFFFF")])
        style.configure("Treeview.Heading", background=PANEL, foreground=FG2,
                        font=F_HEAD, relief="flat", padding=(0, 8))
        style.map("Treeview.Heading", background=[("active", LINE)])
        style.configure("Nav.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=FG, rowheight=44, font=F_NAV,
                        borderwidth=0, relief="flat")
        style.map("Nav.Treeview",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", "#FFFFFF")])
        style.configure("TScrollbar", background=PANEL, troughcolor=BG,
                        arrowcolor=FG2, borderwidth=0, relief="flat")

    # ----------------------------- 顶栏 -----------------------------
    def _build_header(self):
        hd = tk.Frame(self.root, bg=PANEL, height=54)
        hd.pack(fill="x")
        hd.pack_propagate(False)
        tk.Label(hd, text="📈 股票止损监控", font=F_TITLE, bg=PANEL,
                 fg=FG).pack(side="left", padx=18)
        self.lbl_badge = tk.Label(hd, text="", font=F_CLOCK, bg=PANEL)
        self.lbl_badge.pack(side="right", padx=(8, 16))
        self.lbl_clock = tk.Label(hd, text="", font=("Consolas", 13),
                                  bg=PANEL, fg=FG2)
        self.lbl_clock.pack(side="right")

    def _tick_clock(self):
        try:
            n = tasks.now()
            self.lbl_clock.config(text=n.strftime("%H:%M:%S"))
            if tasks.is_trading_time(n):
                self.lbl_badge.config(text="● 交易中", fg=DOWN)
            else:
                self.lbl_badge.config(text="○ 休市", fg=FG2)
        except Exception:
            pass
        self.root.after(1000, self._tick_clock)

    # ----------------------------- 主体：左导航 + 右表格 -----------------------------
    def _build_body(self):
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        body.configure(bg=BG)

        # 左侧导航
        side = tk.Frame(body, bg=PANEL, width=210)
        side.pack(side="left", fill="y", padx=(0, 0))
        side.pack_propagate(False)
        tk.Label(side, text="分组", font=F_HEAD, bg=PANEL, fg=FG2,
                 anchor="w").pack(fill="x", padx=16, pady=(12, 4))
        self.nav = ttk.Treeview(side, show="tree", selectmode="browse",
                                style="Nav.Treeview")
        self.nav.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.nav.bind("<<TreeviewSelect>>", self._on_nav_select)
        self.nav.bind("<Button-3>", self._on_nav_rightclick)
        dark_button(side, "＋ 新建分组", self.dlg_new_group, small=True) \
            .pack(fill="x", padx=12, pady=(0, 12))
        tk.Frame(side, bg=PANEL, width=1).place(relx=1, rely=0, relheight=1)  # 右侧分隔

        # 右侧个股表
        frm_table = tk.Frame(body, bg=BG)
        frm_table.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=(10, 2))
        self.tv = ttk.Treeview(frm_table, columns=[c[0] for c in COLS],
                               show="headings", selectmode="browse")
        ysb = ttk.Scrollbar(frm_table, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=ysb.set)
        self.tv.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        for key, head, width in COLS:
            self.tv.heading(key, text=head)
            self.tv.column(key, width=width, anchor="center")
        self.tv.column("name", anchor="w")
        self.tv.tag_configure("stopped", background=STOP_BG, foreground=AMBER)
        self.tv.tag_configure("stripe", background="#1D212A")
        self.tv.tag_configure("up", foreground=UP)
        self.tv.tag_configure("down", foreground=DOWN)
        self.tv.tag_configure("empty", foreground=FG2)

    # ----------------------------- 底栏按钮 + 状态 -----------------------------
    def _build_footer(self):
        frm_btn = tk.Frame(self.root, bg=BG)
        frm_btn.pack(fill="x", padx=12, pady=(6, 2))
        dark_button(frm_btn, "➕ 添加持仓", self.dlg_add, primary=True).pack(side="left")
        tk.Frame(frm_btn, bg=BG, width=8).pack(side="left")
        dark_button(frm_btn, "📁 归组", self.dlg_group).pack(side="left")
        tk.Frame(frm_btn, bg=BG, width=8).pack(side="left")
        dark_button(frm_btn, "🗑 移除", self.do_remove).pack(side="left")
        dark_button(frm_btn, "🔄 立即刷新", self.do_refresh).pack(side="right")

        self.lbl_status = tk.Label(self.root, text="", font=F_STATUS,
                                   bg=PANEL, fg=FG2, anchor="w", pady=8)
        self.lbl_status.pack(fill="x", side="bottom")

    # ----------------------------- 导航栏 -----------------------------
    def refresh_sidebar(self):
        self._nav_lock = True
        try:
            sel = self.nav.selection()
            sel = sel[0] if sel else "__all__"
            self.nav.delete(*self.nav.get_children())
            positions = store.load_positions()
            counts = store.group_counts()
            ungrouped = sum(1 for p in positions
                            if store.position_group(p["code"]) is None)
            self.nav.insert("", "end", iid="__all__",
                            text=f"📊  全部持仓   {len(positions)}")
            self.nav.insert("", "end", iid="__ungrouped__",
                            text=f"📄  未分组   {ungrouped}")
            for g in store.list_groups():
                self.nav.insert("", "end", iid=f"g:{g}",
                                text=f"📁  {g}   {counts.get(g, 0)}")
            if self.nav.exists(sel):
                self.nav.selection_set(sel)
            else:
                self.nav.selection_set("__all__")
        except Exception:
            log_error("刷新导航异常", traceback.format_exc())
        finally:
            self._nav_lock = False

    def _nav_filter(self):
        """当前导航选中项 → 表格过滤条件：None=全部 / '__ungrouped__' / 分组名"""
        sel = self.nav.selection()
        if not sel:
            return None
        iid = sel[0]
        if iid == "__all__":
            return None
        if iid == "__ungrouped__":
            return "__ungrouped__"
        return iid[2:] if iid.startswith("g:") else None

    def _on_nav_select(self, _=None):
        if not self._nav_lock:
            self.refresh_table()

    def _on_nav_rightclick(self, event):
        iid = self.nav.identify_row(event.y)
        if not iid or not iid.startswith("g:"):
            return
        g = iid[2:]
        menu = tk.Menu(self.nav, tearoff=0, bg=PANEL, fg=FG,
                       activebackground=ACCENT, activeforeground="#FFFFFF",
                       font=(FONT, 12))
        menu.add_command(label=f"重命名「{g}」",
                         command=lambda: self.do_rename_group(g))
        menu.add_command(label=f"删除「{g}」（需先移空）",
                         command=lambda: self.do_delete_group(g))
        menu.tk_popup(event.x_root, event.y_root)

    def dlg_new_group(self):
        name = ask_string(self.root, "新建分组", "分组名称（如：白酒组）")
        if not name:
            return
        if store.create_group(name):
            self.refresh_sidebar()
        else:
            messagebox.showerror("输入有误", "名称不能为空，且不能含 \\ / : * ? \" < > |")

    def do_rename_group(self, g):
        new = ask_string(self.root, "重命名分组", f"「{g}」改为：", initial=g)
        if not new or new == g:
            return
        if store.rename_group(g, new):
            self.refresh_sidebar()
        else:
            messagebox.showerror("失败", "新名称不可用（重名或含非法字符）")

    def do_delete_group(self, g):
        if store.delete_group(g):
            self.refresh_sidebar()
            messagebox.showinfo("完成", f"已删除空分组「{g}」")
        else:
            messagebox.showerror("无法删除", f"「{g}」里还有股票，先把它们【归组】移走")

    # ----------------------------- 表格 -----------------------------
    def refresh_table(self):
        self.tv.delete(*self.tv.get_children())
        flt = self._nav_filter()
        positions = store.load_positions()
        rows = []
        for p in positions:
            g = store.position_group(p["code"])
            if flt is None or (flt == "__ungrouped__" and g is None) or g == flt:
                rows.append(p)
        if not rows:
            hint = "此分组暂无股票：选中个股后点【📁 归组】移进来" \
                if flt else "还没有持仓：点【➕ 添加持仓】录入买的股票"
            self.tv.insert("", "end", iid="__empty__", tags=("empty",),
                           values=("", hint, "", "", "", "", ""))
            return
        for i, p in enumerate(rows):
            code = p["code"]
            st = store.load_state(code) or {}
            status = st.get("status", "?")
            price = st.get("last_price")
            buy = st.get("buy_price")
            peak = st.get("peak")
            trail = st.get("trail_pct")
            if status == "ACTIVE" and isinstance(peak, (int, float)) and isinstance(trail, (int, float)):
                line_txt = f"止损 {peak * (1 - trail):.2f}"
            elif status == "STOPPED" and isinstance(st.get("rebuy_price"), (int, float)):
                line_txt = f"复购 {st['rebuy_price']:.2f}"
            else:
                line_txt = "-"
            if isinstance(price, (int, float)) and isinstance(buy, (int, float)) and buy:
                pnl = price / buy - 1
                pnl_txt = f"{pnl * 100:+.2f}%"
                pnl_tag = "up" if pnl >= 0 else "down"
            else:
                pnl_txt, pnl_tag = "-", ""
            tags = (["stopped"] if status == "STOPPED" else ["stripe" if i % 2 else ""]) + \
                   ([pnl_tag] if pnl_tag else [])
            tags = tuple(t for t in tags if t)
            self.tv.insert("", "end", iid=code, tags=tags, values=(
                code, st.get("name", p.get("name", code)),
                STATUS_TEXT.get(status, status),
                f"{price:.2f}" if isinstance(price, (int, float)) else "-",
                f"{buy:.2f}" if isinstance(buy, (int, float)) else "-",
                pnl_txt, line_txt))

    def refresh_all(self):
        self.refresh_sidebar()
        self.refresh_table()
        self.update_status()

    def update_status(self):
        positions = store.load_positions()
        if not positions:
            self.lbl_status.config(
                text="  ●  还没有持仓：点左下角【➕ 添加持仓】，录入买的股票和价格",
                fg=ACCENT)
            return
        n = tasks.now()
        if tasks.is_trading_time(n):
            last = tasks.get_last_trail()
            if last is None:
                nxt = "马上"
            else:
                delta = tasks.TRAIL_INTERVAL_MIN * 60 - (n - last).total_seconds()
                nxt = (n + timedelta(seconds=max(delta, 0))).strftime("%H:%M:%S")
            self.lbl_status.config(
                text=f"  ●  盘中监控中 · 每 {tasks.TRAIL_INTERVAL_MIN} 分钟自动检查（下次约 {nxt}） · 数据：腾讯财经",
                fg=DOWN)
        else:
            self.lbl_status.config(
                text="  ○  现在不是交易时间（工作日 9:30-11:30 / 13:00-15:00），开盘后自动恢复监控",
                fg=FG2)

    # ----------------------------- 后台调度线程 -----------------------------
    def _scheduler(self):
        try:
            tasks.ensure_states()
            tasks.atr_task(force=False)
        except Exception:
            log_error("启动任务异常", traceback.format_exc())
        self.q.put(("refresh",))
        while True:
            try:
                if self.force_now.is_set():
                    self.force_now.clear()
                    for code, ev in tasks.trail_task():
                        self.q.put(("event", code, ev))
                    self.q.put(("refresh",))
                    continue
                n = tasks.now()
                if tasks.is_trading_time(n):
                    last = tasks.get_last_trail()
                    if last is None or (n - last).total_seconds() >= tasks.TRAIL_INTERVAL_MIN * 60:
                        for code, ev in tasks.trail_task():
                            self.q.put(("event", code, ev))
                        self.q.put(("refresh",))
                tasks.atr_task(force=False)
            except Exception:
                log_error("调度异常（自动恢复）", traceback.format_exc())
            for _ in range(30):
                if self.force_now.is_set():
                    break
                time.sleep(1)

    def _after_add(self):
        try:
            tasks.atr_task(force=False)
            tasks.trail_task()
        except Exception:
            log_error("添加后刷新异常", traceback.format_exc())
        self.q.put(("refresh",))

    # ----------------------------- 主线程轮询队列 -----------------------------
    def _poll_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "event":
                    self._handle_event(item[1], item[2])
                elif item[0] == "refresh":
                    self.refresh_table()
                    self.update_status()
                elif item[0] == "name":
                    d = self._add_dlg
                    if d is not None and d.winfo_exists():
                        d.show_name(item[1], item[2])
        except queue.Empty:
            pass
        except Exception:
            log_error("界面轮询异常（自动恢复）", traceback.format_exc())
        try:
            self.update_status()
        except Exception:
            pass
        self.root.after(600, self._poll_queue)

    def _handle_event(self, code, ev):
        st = store.load_state(code) or {}
        name = st.get("name", code)
        if ev["type"] == "stop_hit":
            alerts.alert(
                f"⚠ 止损提醒 — {name}",
                f"{name}（{code}）现价 {ev['price']:.2f}，已跌破止损线 {ev['stop_line']:.2f}。\n\n"
                f"已自动停止跟踪；\n等价格涨回 {ev['stop_line']:.2f} 时会再提醒您复购。",
                warn=True)
        elif ev["type"] == "rebuy":
            peak, trail = st.get("peak"), st.get("trail_pct")
            new_line = f"{peak * (1 - trail):.2f}" if isinstance(peak, (int, float)) and isinstance(trail, (int, float)) else "-"
            alerts.alert(
                f"🔔 复购提醒 — {name}",
                f"{name}（{code}）已涨回复购价 {ev['rebuy_price']:.2f}，现价 {ev['price']:.2f}。\n\n"
                f"已恢复监控，新的止损线为 {new_line}。",
                warn=False)

    # ----------------------------- 按钮 -----------------------------
    def dlg_add(self):
        if self._add_dlg is not None and self._add_dlg.winfo_exists():
            self._add_dlg.lift()
            return
        self._add_dlg = AddDialog(self)

    def _selected_code(self):
        sel = self.tv.selection()
        if not sel or sel[0] == "__empty__":
            messagebox.showinfo("请先选择", "请先在表格中点选一只股票")
            return None
        return sel[0]

    def dlg_group(self):
        code = self._selected_code()
        if code is None:
            return
        st = store.load_state(code) or {}
        groups = store.list_groups()
        win = tk.Toplevel(self.root)
        win.title("归组")
        win.configure(bg=BG)
        win.geometry("420x230")
        win.transient(self.root)
        try:
            win.grab_set()
        except Exception:
            pass
        tk.Label(win, text=f"把 {st.get('name','')}（{code}）移到分组：",
                 font=(FONT, 13), bg=BG, fg=FG).pack(pady=(18, 8))
        e = dark_entry(win, width=16)
        e.pack(pady=4)
        e.focus_set()
        tk.Label(win, text=("现有分组：" + "、".join(groups)) if groups
                 else "还没有分组，直接输入新名称即可；留空则移回未分组",
                 font=F_SMALL, bg=BG, fg=FG2, wraplength=380).pack(pady=4)

        def on_ok():
            dst = store.move_stock(code, e.get().strip())
            win.destroy()
            messagebox.showinfo("完成", f"已移动到：\n{dst}")
            self.refresh_all()

        dark_button(win, "确 定", on_ok, primary=True).pack(pady=12)
        win.bind("<Return>", lambda _: on_ok())

    def do_remove(self):
        code = self._selected_code()
        if code is None:
            return
        st = store.load_state(code) or {}
        name = st.get("name", code)
        if messagebox.askyesno(
                "确认移除",
                f"确定不再监控 {name}（{code}）吗？\n\n"
                f"（全部卖出后用它；历史记录仍保留在 stocks 文件夹）"):
            store.remove_position(code)
            self.refresh_all()

    def do_refresh(self):
        self.force_now.set()

    def _on_close(self):
        if self._add_dlg is not None and self._add_dlg.winfo_exists():
            messagebox.showinfo("提示", "请先关闭【添加持仓】小窗口")
            self._add_dlg.lift()
            return
        if store.load_positions() and tasks.is_trading_time():
            if not messagebox.askyesno(
                    "确认关闭",
                    "现在正在监控中，关闭后今天就不再提醒了。\n确定要关闭吗？"):
                return
        self.root.destroy()


if __name__ == "__main__":
    run()
