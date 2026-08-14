# -*- coding: utf-8 -*-
"""
data.py - 腾讯财经数据层（个股止损监控用）
================================================================================
仅依赖 Python 标准库。摘取自：
  - stock-120pool-rotation/02_数据/fetch_stock_prices.py  (历史日K)
  - etf-36pool-research/02_核心代码/etf_strategy_app.py    (实时报价)

数据源：
  历史: http://ifzq.gtimg.cn/appstock/app/fqkline/get  (前复权日线, UTF-8)
  实时: http://qt.gtimg.cn/q=...                        (最新价, GBK)

仅支持 A 股个股：
  6xx / 688 / 9xx → sh ；0xx / 3xx → sz
"""
import json
import time
import urllib.request
from datetime import datetime, timedelta

KLINE_API = ("http://ifzq.gtimg.cn/appstock/app/fqkline/get?"
             "param={prefix}{code},day,{s},{e},640,qfq")
QUOTE_API = "http://qt.gtimg.cn/q={codes}"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
RETRIES = 3

TWO_YEAR_DAYS = 730   # 2年日历日 ≈ 500 交易日，ATR 窗口


def prefix(code):
    """A 股个股交易所前缀：0xx/3xx→sz，其余(6xx/688/9xx)→sh。"""
    code = str(code).strip()
    return "sz" if code.startswith(("0", "3")) else "sh"


def _strip_prefix(code):
    """剥离腾讯返回字段里可能带的前缀，统一为 6 位纯代码。"""
    code = str(code).strip()
    for p in ("s_sh", "s_sz", "sh", "sz", "hk", "us"):
        if code.startswith(p):
            return code[len(p):]
    return code


def fetch_window(code, s, e):
    """拉 [s, e] (YYYY-MM-DD) 区间前复权日线；失败返回 []。

    返回 [{"date","open","close","high","low","volume"}, ...] 升序。
    """
    url = KLINE_API.format(prefix=prefix(code), code=code, s=s, e=e)
    for _ in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read().decode("utf-8"))
            days = None
            if "data" in raw:
                for k in raw["data"]:
                    if isinstance(raw["data"][k], dict):
                        for f in ("qfqday", "day"):
                            if f in raw["data"][k]:
                                days = raw["data"][k][f]
                                break
                        if days:
                            break
            if days:
                return [{"date": str(d[0]), "open": float(d[1]),
                         "close": float(d[2]), "high": float(d[3]),
                         "low": float(d[4]), "volume": float(d[5])}
                        for d in days if len(d) >= 6 and d[1] and d[2]]
        except Exception:
            time.sleep(0.7)
    return []


def merge_unique(old_bars, new_bars):
    """按 date 去重合并，新覆盖旧，升序。"""
    by_date = {b["date"]: b for b in (old_bars or [])}
    for b in (new_bars or []):
        by_date[b["date"]] = b
    return [by_date[d] for d in sorted(by_date)]


def fetch_history_2y(code):
    """拉过去 2 年（≈730 日历日）前复权日线。返回 bars 列表。"""
    e = datetime.today().strftime("%Y-%m-%d")
    s = (datetime.today() - timedelta(days=TWO_YEAR_DAYS)).strftime("%Y-%m-%d")
    return fetch_window(code, s, e)


def fetch_realtime(codes):
    """批量拉实时报价。返回 {code(6位): {"name","price","prev_close","time","pct"}}。

    qt.gtimg.cn 一次最多约 50 只，按 40 分批。
    """
    codes = [str(c).strip() for c in codes if c]
    out = {}
    for i in range(0, len(codes), 40):
        batch = codes[i:i + 40]
        qstr = ",".join(f"{prefix(c)}{c}" for c in batch)
        url = QUOTE_API.format(codes=qstr)
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=10) as r:
                txt = r.read().decode("gbk")
        except Exception:
            continue
        for line in txt.strip().split(";"):
            line = line.strip()
            if not line or "=" not in line:
                continue
            try:
                body = line.split('"')[1]
                f = body.split("~")
                if len(f) < 35:
                    continue
                code = _strip_prefix(f[2])
                out[code] = {
                    "name": f[1],
                    "price": float(f[3]) if f[3] else 0.0,
                    "prev_close": float(f[4]) if f[4] else 0.0,
                    "time": f[30] if len(f) > 30 else "",
                    "pct": float(f[32]) if len(f) > 32 and f[32] else 0.0,
                }
            except (IndexError, ValueError):
                continue
        time.sleep(0.05)
    return out


if __name__ == "__main__":
    # 快速自检：python data.py 600519
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    code = sys.argv[1] if len(sys.argv) > 1 else "600519"
    bars = fetch_history_2y(code)
    print(f"[历史2年] {code}: {len(bars)} 根  "
          f"首{bars[0]['date'] if bars else '-'}  末{bars[-1]['date'] if bars else '-'}")
    q = fetch_realtime([code])
    print(f"[实时] {code}: {q.get(code)}")
