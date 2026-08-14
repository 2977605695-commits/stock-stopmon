# -*- coding: utf-8 -*-
"""
tasks.py - 调度核心（控制台 main.py 与图形界面 gui.py 共用）
================================================================================
  is_trading_time()  A股交易时段判断
  ensure_states()    为 positions 中每只股票补初始 state
  atr_task()         刷新过期/缺失的 2年ATR（每只独立判断 7 天）
  trail_task()       拉实时价跑状态机一步，内部记录 last_trail_check
"""
import json
from datetime import datetime

import data
import engine
import store

TRAIL_INTERVAL_MIN = 5     # trail 每 5 分钟一次
ATR_INTERVAL_DAYS = 7      # atr 每 7 天重算一次

META_FILE = store.BASE_DIR / "meta.json"


def now():
    return datetime.now()


def is_trading_time(now_dt=None):
    """A 股交易时段：工作日 9:30-11:30 / 13:00-15:00。"""
    now_dt = now_dt or now()
    if now_dt.weekday() >= 5:        # 周六、周日
        return False
    t = now_dt.hour * 60 + now_dt.minute
    return (570 <= t <= 690) or (780 <= t <= 900)   # 9:30-11:30, 13:00-15:00


def load_meta():
    if not META_FILE.exists():
        return {}
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_meta(meta):
    META_FILE.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_dt(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def get_last_trail():
    return parse_dt(load_meta().get("last_trail_check", ""))


def ensure_states():
    """为 positions 中每只股票建立初始 state（已存在则跳过）。"""
    for p in store.load_positions():
        code = p["code"]
        if store.load_state(code) is None:
            st = store.init_state(code, p.get("name", code),
                                  p["buy_price"], p["buy_date"])
            store.save_state(code, st)


def atr_task(force=False):
    """检查所有持仓，刷新过期/缺失的 atr。返回事件列表 [(code, ev)]。"""
    today = now().date()
    refreshed = []
    for p in store.load_positions():
        code = p["code"]
        st = store.load_state(code)
        if st is None:
            continue
        upd = st.get("atr_last_update")
        need = force or upd is None
        if not need:
            try:
                need = (today - datetime.strptime(upd, "%Y-%m-%d").date()).days >= ATR_INTERVAL_DAYS
            except Exception:
                need = True
        if not need:
            continue
        bars = data.fetch_history_2y(code)
        if not bars:
            print(f"  [atr] {code} 拉取2年K线失败，跳过")
            continue
        store.save_kline(code, bars)
        ev = engine.refresh_atr(st, bars, today.strftime("%Y-%m-%d"))
        store.save_state(code, st)
        if ev:
            store.append_event(code, ev)
            refreshed.append((code, ev))
            print(f"  [atr] {code} {st.get('name','')}  "
                  f"atr={ev['atr_ratio']*100:.2f}%  trail={ev['trail_pct']*100:.2f}%")
    return refreshed


def trail_task():
    """拉实时价，对每只跑状态机一步。返回事件列表 [(code, ev)]。

    内部记录 meta.last_trail_check（调用方无需再写）。
    """
    positions = store.load_positions()
    if not positions:
        return []
    codes = [p["code"] for p in positions]
    quotes = data.fetch_realtime(codes)
    events = []
    for p in positions:
        code = p["code"]
        q = quotes.get(code)
        if not q or q.get("price", 0) <= 0:
            continue
        st = store.load_state(code)
        if st is None:
            continue
        ev = engine.step_trail(st, q["price"])
        store.save_state(code, st)
        if ev:
            store.append_event(code, ev)
            events.append((code, ev))
            name = st.get("name", "")
            if ev["type"] == "stop_hit":
                print(f"  *** [止损] {code} {name}  价{ev['price']}  "
                      f"止损线{ev['stop_line']}  (peak{ev['peak']} trail{ev['trail_pct']*100:.1f}%)")
            elif ev["type"] == "rebuy":
                print(f"  +++ [复购] {code} {name}  价{ev['price']}  复购价{ev['rebuy_price']}")
    meta = load_meta()
    meta["last_trail_check"] = now().strftime("%Y-%m-%d %H:%M:%S")
    save_meta(meta)
    return events
