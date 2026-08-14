# -*- coding: utf-8 -*-
"""
engine.py - ATR 计算 + trail 止损 + 复购状态机核心
================================================================================
仅依赖 Python 标准库。算法摘自：
  - etf_top1_lib.py:261-262        ATR (TrueRange 三式最大值 / 收盘价)
  - etf_top1_sweep40.py:46-110     trail 状态机 (peak 高水位 + clip(2.5*atr,2%,8%))
  - etf_d1rebuy_sweep_36pool.py    复购逻辑 (记止损价 → 涨回止损价买回)

ATR 用【过去2年全窗口】TrueRange 均值 / 最新收盘价（非14日），每周重算。
trail 判定用实时价，盘中跌破即触发。

state 字典约定（见 store.init_state）：
  status: ACTIVE | STOPPED
  peak          买入至今最高价（ACTIVE 时维护）
  trail_pct     = clip(2.5×atr, 2%, 8%)
  atr_ratio     2年ATR比率
  atr_last_update  最近一次 atr 刷新日期
  stop_price    触发止损时的止损线（STOPPED 用）
  rebuy_price   复购价 = 止损价（STOPPED 时盯这个价）
"""
from datetime import datetime

# trail% 映射参数
ATR_MULT = 2.5          # trail% = 2.5 × atr比率
TRAIL_MIN = 0.02        # 下限 2%
TRAIL_MAX = 0.08        # 上限 8%


def compute_atr_ratio_2y(bars):
    """过去2年日K的 ATR 比率（TrueRange 均值 / 最新收盘价）。

    bars: [{"date","open","close","high","low","volume"}, ...] 升序
    返回 atr_ratio（float）或 None（数据不足）。
    """
    if not bars or len(bars) < 2:
        return None
    trs = []
    for i in range(1, len(bars)):
        h, l = bars[i]["high"], bars[i]["low"]
        pc = bars[i - 1]["close"]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
    if not trs:
        return None
    last_close = bars[-1]["close"]
    if last_close <= 0:
        return None
    return sum(trs) / len(trs) / last_close


def trail_pct_from_atr(atr_ratio):
    """trail% = clip(2.5 × atr比率, 2%, 8%)。波动率越大止损越宽。"""
    if atr_ratio is None:
        return None
    return min(TRAIL_MAX, max(TRAIL_MIN, ATR_MULT * atr_ratio))


def refresh_atr(state, bars, today=None):
    """重算 2 年 ATR 与 trail%，写回 state。返回事件 dict 或 None。"""
    today = today or datetime.today().strftime("%Y-%m-%d")
    atr = compute_atr_ratio_2y(bars)
    if atr is None:
        return None
    old_atr = state.get("atr_ratio")
    state["atr_ratio"] = round(atr, 6)
    state["trail_pct"] = round(trail_pct_from_atr(atr), 6)
    state["atr_last_update"] = today
    return {"type": "atr_refresh",
            "atr_ratio": state["atr_ratio"],
            "trail_pct": state["trail_pct"],
            "prev_atr": old_atr,
            "date": today}


def step_trail(state, price, now=None):
    """状态机前进一步（5分钟 trail 任务）。

    ACTIVE : 更新 peak，跌破 peak×(1−trail%) 则止损 → STOPPED。
    STOPPED: 仅比较 price ≥ rebuy_price，满足则复购 → ACTIVE
             （需求4：止损后停止计算，不算 trail / 不更新 peak）。

    返回事件 dict 或 None。state 原地更新。
    """
    if price is None or price <= 0:
        return None
    now = now or datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    today = now.strftime("%Y-%m-%d")
    state["last_price"] = round(price, 4)
    state["last_check"] = now_str
    status = state.get("status", "ACTIVE")

    if status == "ACTIVE":
        peak = max(state.get("peak", price), price)
        state["peak"] = round(peak, 4)
        trail_pct = state.get("trail_pct")
        if trail_pct is None:
            return None
        stop_line = peak * (1.0 - trail_pct)
        if price <= stop_line:
            # 触发止损 → 进入休眠，复购价 = 止损价
            state["status"] = "STOPPED"
            state["stop_price"] = round(stop_line, 4)
            state["rebuy_price"] = round(stop_line, 4)
            return {"type": "stop_hit", "price": round(price, 4),
                    "stop_line": round(stop_line, 4), "peak": round(peak, 4),
                    "trail_pct": trail_pct, "time": now_str}
        return None

    if status == "STOPPED":
        rebuy = state.get("rebuy_price")
        if rebuy is None:
            return None
        if price >= rebuy:
            # 涨回复购价 → 复购，重启监控（trail% / atr 沿用）
            state["status"] = "ACTIVE"
            state["buy_price"] = rebuy
            state["peak"] = rebuy                            # 从复购价重计高点
            state["buy_date"] = today
            return {"type": "rebuy", "price": round(price, 4),
                    "rebuy_price": rebuy, "time": now_str}
        return None

    return None
