# -*- coding: utf-8 -*-
"""
main.py - 个股 ATR+trail 止损监控小程序（精简版）· 命令行入口
================================================================================
命令：
  python main.py gui                       图形界面（推荐，exe 双击默认进这个）
  python main.py add <代码> [名称] <买入价> <买入日>   （名称可省略，自动查询）
  python main.py list                      列出所有持仓及止损状态
  python main.py move <代码> <分组名>      把股票移到 stocks/<分组>/<代码>/
  python main.py once                      只跑一次（建状态+刷新atr+trail检查）
  python main.py run                       常驻：trail 每5分钟 / atr 每周

调度逻辑见 tasks.py（与 gui.py 共用）。数据：腾讯财经 API。仅 A 股个股。
"""
import sys
import time

import data
import store
import tasks


# ----------------------------- 展示（控制台） -----------------------------
def _fmt(v):
    return format(v, ".2f") if isinstance(v, (int, float)) else "-"


def print_list():
    positions = store.load_positions()
    if not positions:
        print("（无持仓，先用 add 录入）")
        return
    now = tasks.now()
    print(f"\n=== 持仓止损监控  {now.strftime('%Y-%m-%d %H:%M:%S')}  "
          f"{'[交易中]' if tasks.is_trading_time(now) else '[非交易时段]'} ===")
    header = f"{'代码':<8}{'名称':<10}{'状态':<8}{'现价':>9}{'买入价':>9}{'peak':>9}{'止损/复购':>11}{'trail%':>7}{'atr%':>7}{'浮盈%':>8}"
    print(header)
    print("-" * len(header.encode('gbk', errors='ignore')))
    for p in positions:
        code = p["code"]
        st = store.load_state(code) or {}
        name = st.get("name", p.get("name", code))[:8]
        status = st.get("status", "?")
        price = st.get("last_price")
        buy = st.get("buy_price")
        peak = st.get("peak")
        trail = st.get("trail_pct")
        atr = st.get("atr_ratio")
        if status == "ACTIVE" and isinstance(peak, (int, float)) and isinstance(trail, (int, float)):
            key_price = peak * (1 - trail)
        else:
            key_price = st.get("rebuy_price")
        pnl = (price / buy - 1) * 100 if isinstance(price, (int, float)) and isinstance(buy, (int, float)) and buy else None
        print(f"{code:<8}{name:<10}{status:<8}"
              f"{_fmt(price):>9}{_fmt(buy):>9}{_fmt(peak):>9}{_fmt(key_price):>11}"
              f"{(trail*100 if trail else 0):>6.1f}{(atr*100 if atr else 0):>6.1f}"
              f"{(_fmt(pnl) if pnl is not None else '-'):>8}")
    print()


# ----------------------------- 命令 -----------------------------
def cmd_add(args):
    # 名称可省略：add <代码> <买入价> <买入日>  → 自动查询名称
    if len(args) == 3:
        code, buy_price, buy_date = args[0], args[1], args[2]
        name = None
    elif len(args) >= 4:
        code, name, buy_price, buy_date = args[0], args[1], args[2], args[3]
    else:
        print("用法: add <代码> [名称] <买入价> <买入日 YYYY-MM-DD>")
        return
    try:
        buy_price = float(buy_price)
    except ValueError:
        print(f"买入价非法: {buy_price}")
        return
    if name is None:
        q = data.fetch_realtime([code])
        name = q.get(code, {}).get("name") or code
        print(f"自动查询名称: {code} = {name}")
    store.add_position(code, name, buy_price, buy_date)
    st = store.init_state(code, name, buy_price, buy_date)
    store.save_state(code, st)
    print(f"已录入 {code} {name}  买入{buy_price} @ {buy_date}  -> {store.ensure_stock_dir(code)}")
    print("(可用 once 立即拉取2年K线并计算 atr；或 run/gui 常驻监控)")


def cmd_list(args):
    print_list()


def cmd_move(args):
    if len(args) < 2:
        print("用法: move <代码> <分组名>  (分组名留空则移回顶层)")
        return
    dst = store.move_stock(args[0], args[1])
    print(f"已移动 {args[0]} -> {dst}" if dst else f"未找到 {args[0]} 的文件夹")


def cmd_once(args):
    tasks.ensure_states()
    print("[1/2] 刷新 ATR ...")
    tasks.atr_task(force=False)
    print("[2/2] trail 检查 ...")
    if tasks.is_trading_time():
        tasks.trail_task()
    else:
        print("  当前非交易时段，跳过实时 trail 检查（atr 仍已刷新）")
    print_list()


def cmd_run(args):
    tasks.ensure_states()
    print("[启动] 检查并刷新 ATR ...")
    tasks.atr_task(force=False)
    print_list()
    print(f"[常驻] trail 每 {tasks.TRAIL_INTERVAL_MIN} 分钟 / atr 每 {tasks.ATR_INTERVAL_DAYS} 天。"
          " Ctrl+C 退出。\n")
    try:
        while True:
            n = tasks.now()
            if tasks.is_trading_time(n):
                last = tasks.get_last_trail()
                if last is None or (n - last).total_seconds() >= tasks.TRAIL_INTERVAL_MIN * 60:
                    evs = tasks.trail_task()
                    if not evs:
                        print(f"  [{n.strftime('%H:%M:%S')}] trail 检查完毕，无事件")
            tasks.atr_task(force=False)
            time.sleep(60)
    except KeyboardInterrupt:
        print("\n已退出。")


def cmd_gui(args):
    import gui          # 延迟导入：控制台模式不加载 tkinter
    gui.run()


USAGE = """个股 ATR+trail 止损监控小程序
用法:
  python main.py gui                                图形界面（推荐）
  python main.py add <代码> [名称] <买入价> <买入日>  名称可省略自动查询
  python main.py list
  python main.py move <代码> <分组名>
  python main.py once
  python main.py run
"""


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    store.STOCKS_DIR.mkdir(parents=True, exist_ok=True)
    args = sys.argv[1:]
    if not args:
        if getattr(sys, "frozen", False):
            cmd_gui([])        # 双击 exe 直接打开图形界面
            return
        print(USAGE)
        return
    cmd, rest = args[0], args[1:]
    commands = {
        "add": cmd_add, "list": cmd_list, "move": cmd_move,
        "once": cmd_once, "run": cmd_run, "gui": cmd_gui,
    }
    fn = commands.get(cmd)
    if fn is None:
        print(USAGE)
        return
    fn(rest)


if __name__ == "__main__":
    main()
