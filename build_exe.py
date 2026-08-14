# -*- coding: utf-8 -*-
"""
build_exe.py - PyInstaller 打包（由 build_exe.bat 调用，bat 只放 ASCII 避开 cmd 编码坑）
生成 dist\股票止损监控.exe（单文件、无黑窗口、无需装 Python 即可运行）
"""
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
APP_NAME = "股票止损监控"


def main():
    for d in ("build", "dist"):
        shutil.rmtree(BASE / d, ignore_errors=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm",
           "--onefile", "--windowed",
           "--name", APP_NAME,
           "--hidden-import", "tkinter",
           "--hidden-import", "tkinter.font",
           "gui.py"]
    r = subprocess.run(cmd, cwd=BASE)
    exe = BASE / "dist" / f"{APP_NAME}.exe"
    if r.returncode != 0 or not exe.exists():
        print("\n打包失败，请检查上面的错误信息")
        sys.exit(1)
    shutil.rmtree(BASE / "build", ignore_errors=True)
    print(f"\n打包成功: {exe}")
    print(f"大小: {exe.stat().st_size / 1024 / 1024:.1f} MB")
    print("\n部署到父母电脑:")
    print("  1. 新建文件夹（如 D:\\股票监控），把 exe 放进去")
    print("  2. 右键 exe - 发送到 - 桌面快捷方式")
    print("  3. 双击桌面图标即可（数据保存在 exe 旁的 stocks 文件夹）")


if __name__ == "__main__":
    main()
