# -*- coding: utf-8 -*-
"""
alerts.py - 触发提醒：响铃 + Windows 置顶弹窗（零依赖）
================================================================================
止损/复购触发时调用 alert()。弹窗用 SYSTEMMODAL 强制置顶，确保老人看得到。
两个动作各自开线程，不阻塞监控调度。
"""
import ctypes
import threading
import time

try:
    import winsound
except ImportError:          # 非 Windows 开发环境
    winsound = None

MB_ICONWARNING = 0x30
MB_ICONINFORMATION = 0x40
MB_SYSTEMMODAL = 0x1000      # 置顶弹窗


def _beep(times=3):
    if winsound is None:
        return
    for _ in range(times):
        winsound.Beep(1000, 250)
        winsound.Beep(1400, 250)
        time.sleep(0.15)


def _box(title, msg, flags):
    try:
        ctypes.windll.user32.MessageBoxW(0, msg, title, flags)
    except Exception:
        pass


def alert(title, msg, warn=True):
    """响铃 + 弹窗。warn=True 用警告图标（止损），False 用信息图标（复购）。"""
    threading.Thread(target=_beep, daemon=True).start()
    flags = (MB_ICONWARNING if warn else MB_ICONINFORMATION) | MB_SYSTEMMODAL
    threading.Thread(target=_box, args=(title, msg, flags), daemon=True).start()
