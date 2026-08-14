# -*- coding: utf-8 -*-
"""
store.py - 状态读写 + 每股文件夹组织
================================================================================
目录约定：
  stock-stopmon/
    positions.json              持仓清单
    stocks/
      <code>/                   默认位置
        state.json              状态快照
        kline.json              过去2年日K缓存
        events.log              事件日志
      <group>/<code>/           归组后位置（move 命令）

读写均通过 find_stock_dir(code) 动态定位文件夹，move 后无需改动调用方。
"""
import json
import sys
from datetime import datetime
from pathlib import Path

# PyInstaller 打包后取 exe 所在目录（数据落在 exe 旁边）；源码运行取脚本目录
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
STOCKS_DIR = BASE_DIR / "stocks"
POSITIONS_FILE = BASE_DIR / "positions.json"


# ----------------------------- 持仓清单 -----------------------------
def load_positions():
    if not POSITIONS_FILE.exists():
        return []
    try:
        return json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_positions(positions):
    POSITIONS_FILE.write_text(
        json.dumps(positions, ensure_ascii=False, indent=2), encoding="utf-8")


def add_position(code, name, buy_price, buy_date):
    code = str(code).strip()
    positions = load_positions()
    for p in positions:
        if p.get("code") == code:
            p.update({"name": name, "buy_price": buy_price,
                      "buy_date": buy_date})
            save_positions(positions)
            return p
    rec = {"code": code, "name": name or code,
           "buy_price": float(buy_price), "buy_date": buy_date}
    positions.append(rec)
    save_positions(positions)
    return rec


def remove_position(code):
    """从持仓清单移除（停止监控）。股票文件夹保留作历史记录。"""
    code = str(code).strip()
    positions = [p for p in load_positions() if p.get("code") != code]
    save_positions(positions)


# ----------------------------- 文件夹定位 -----------------------------
def default_stock_dir(code):
    return STOCKS_DIR / str(code).strip()


def find_stock_dir(code):
    """在 stocks/ 下查找 <code> 文件夹（最多两层：stocks/code 或 stocks/group/code）。"""
    code = str(code).strip()
    direct = STOCKS_DIR / code
    if direct.is_dir():
        return direct
    if STOCKS_DIR.is_dir():
        for child in STOCKS_DIR.iterdir():
            if child.is_dir():
                sub = child / code
                if sub.is_dir():
                    return sub
    return None


def ensure_stock_dir(code):
    """返回股票文件夹（存在则定位，不存在则在默认位置创建）。"""
    code = str(code).strip()
    d = find_stock_dir(code)
    if d is not None:
        return d
    d = default_stock_dir(code)
    d.mkdir(parents=True, exist_ok=True)
    return d


# ----------------------------- 状态 state.json -----------------------------
def init_state(code, name, buy_price, buy_date):
    return {
        "code": str(code).strip(),
        "name": name or code,
        "buy_price": float(buy_price),
        "buy_date": buy_date,
        "status": "ACTIVE",
        "peak": float(buy_price),          # 买入价作为初始高点
        "trail_pct": None,                 # 首次 atr 任务后填充
        "atr_ratio": None,
        "atr_last_update": None,
        "stop_price": None,
        "rebuy_price": None,
        "last_price": None,
        "last_check": None,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def load_state(code):
    d = find_stock_dir(code)
    if d is None:
        return None
    p = d / "state.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_state(code, state):
    d = ensure_stock_dir(code)
    (d / "state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ----------------------------- K线缓存 kline.json -----------------------------
def load_kline(code):
    d = find_stock_dir(code)
    if d is None:
        return None
    p = d / "kline.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_kline(code, bars):
    d = ensure_stock_dir(code)
    (d / "kline.json").write_text(
        json.dumps(bars, ensure_ascii=False), encoding="utf-8")


# ----------------------------- 事件日志 events.log -----------------------------
def append_event(code, event):
    d = ensure_stock_dir(code)
    line = json.dumps(event, ensure_ascii=False)
    with open(d / "events.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ----------------------------- 分组管理 -----------------------------
def is_stock_dir(d):
    """股票文件夹：内含 state.json 的目录。"""
    return d.is_dir() and (d / "state.json").exists()


def list_groups():
    """stocks/ 下的分组文件夹名（不含股票文件夹本身），按名称排序。"""
    groups = []
    if STOCKS_DIR.is_dir():
        for child in STOCKS_DIR.iterdir():
            if child.is_dir() and not (child / "state.json").exists():
                groups.append(child.name)
    return sorted(groups)


def position_group(code):
    """返回股票所在分组名；在顶层或找不到返回 None。"""
    d = find_stock_dir(code)
    if d is None or d.parent == STOCKS_DIR:
        return None
    return d.parent.name


def group_counts():
    """{分组名: 股票数}（只统计当前持仓里的股票）。"""
    counts = {g: 0 for g in list_groups()}
    for p in load_positions():
        g = position_group(p["code"])
        if g is not None:
            counts[g] = counts.get(g, 0) + 1
    return counts


def create_group(name):
    name = (name or "").strip()
    if not name or any(c in name for c in '\\/:*?"<>|'):
        return False
    (STOCKS_DIR / name).mkdir(parents=True, exist_ok=True)
    return True


def delete_group(name):
    """删除空分组文件夹；非空或不存在返回 False。"""
    d = STOCKS_DIR / name
    if not d.is_dir():
        return False
    if any(d.iterdir()):
        return False
    d.rmdir()
    return True


def rename_group(old, new):
    new = (new or "").strip()
    if not new or any(c in new for c in '\\/:*?"<>|'):
        return False
    src, dst = STOCKS_DIR / old, STOCKS_DIR / new
    if not src.is_dir() or dst.exists():
        return False
    src.rename(dst)
    return True


# ----------------------------- 归组 move -----------------------------
def move_stock(code, group):
    """把股票文件夹移到 stocks/<group>/<code>/。group 为空则移回顶层。"""
    code = str(code).strip()
    src = find_stock_dir(code)
    if src is None:
        src = default_stock_dir(code)
        if not src.is_dir():
            return None
    group = (group or "").strip()
    dst = (STOCKS_DIR / group / code) if group else (STOCKS_DIR / code)
    if src.resolve() == dst.resolve():
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        # 目标已存在：合并文件后删源目录
        for f in src.iterdir():
            if f.is_file():
                f.replace(dst / f.name)
        src.rmdir()
    else:
        src.rename(dst)
    return dst
