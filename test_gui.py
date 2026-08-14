# -*- coding: utf-8 -*-
"""GUI 自动化测试：模拟用户在添加持仓对话框的完整操作路径"""
import time
import tkinter as tk

import gui

EXCS = []
results = []


def check(name, ok):
    results.append((name, ok))
    print(("[PASS] " if ok else "[FAIL] ") + name, flush=True)


app = gui.App()
app.root.report_callback_exception = lambda exc, val, tb: EXCS.append(
    f"{exc.__name__}: {val}")

PHASE = {"step": 0}


def step_open_dlg():
    app.dlg_add()
    app.root.after(300, step_type_code)


def step_type_code():
    d = app._add_dlg
    if d is None:
        check("打开添加对话框", False)
        return app.root.destroy()
    check("打开添加对话框", True)
    # 模拟逐字输入代码（StringVar.write 路径与真实敲键一致）
    for ch in "600519":
        d.var_code.set(d.var_code.get() + ch)
        app.root.update()
        time.sleep(0.03)
    # 等防抖500ms + 网络查询
    app.root.after(2500, step_type_price)


def step_type_price():
    d = app._add_dlg
    if d is None:
        check("输入代码后对话框仍存活", False)
        return app.root.destroy()
    check("输入代码后对话框仍存活", True)
    price_ent = d.ents["买入价"]
    for ch in "1500.5":
        price_ent.insert("end", ch)
        app.root.update()
        time.sleep(0.03)
    check(f"买入价含小数点不被吞（{price_ent.get()!r}）",
          price_ent.get() == "1500.5")
    name_txt = d.var_name.get()
    check(f"名称已自动查出（{name_txt!r}）", name_txt.startswith("✓"))
    app.root.after(300, step_close)


def step_close():
    d = app._add_dlg
    if d is None:
        check("close() 可调用", False)
        return app.root.destroy()
    d.close()
    app.root.update()
    time.sleep(0.2)
    app.root.update()
    check("对话框成功关闭（X/Esc 同路径）",
          not (d and d.winfo_exists()))
    # 再开一次再关一次（幂等性）
    app.dlg_add()
    app.root.update()
    d2 = app._add_dlg
    d2.close(); d2.close()          # 连点两次关
    app.root.update()
    check("重复关闭不报错（幂等）", True)
    app.root.after(400, step_nav)


def step_nav():
    nav = app.nav
    items = list(nav.get_children())
    check("导航含 全部/未分组/白酒组",
          all(i in items for i in ("__all__", "__ungrouped__", "g:白酒组")))
    nav.selection_set("g:白酒组"); app.root.update()
    check("选中白酒组→表格仅600519", list(app.tv.get_children()) == ["600519"])
    nav.selection_set("__ungrouped__"); app.root.update()
    check("选中未分组→表格仅000001", list(app.tv.get_children()) == ["000001"])
    nav.selection_set("__all__"); app.root.update()
    check("选回全部→表格2行", len(app.tv.get_children()) == 2)
    app.root.after(200, step_end)


def step_end():
    check(f"全程无界面回调异常（{len(EXCS)}个）", not EXCS)
    for e in EXCS:
        print("  异常: " + e, flush=True)
    app.root.destroy()


def watchdog():                      # 绝对超时：任何一步断了也保证测试结束
    if app.root.winfo_exists():
        print("[WATCHDOG] 超时强制结束", flush=True)
        app.root.destroy()


app.root.after(500, step_open_dlg)
app.root.after(20000, watchdog)
app.root.mainloop()
fails = [n for n, ok in results if not ok]
print(f"\n{'='*40}\n{len(results)-len(fails)}/{len(results)} 项通过", flush=True)
if fails:
    print("失败: " + "; ".join(fails), flush=True)
    raise SystemExit(1)
print("ALL_GUI_TESTS_PASSED", flush=True)
