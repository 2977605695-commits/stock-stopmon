@echo off
rem ============================================================
rem  Build "Stock Stop Monitor" exe.
rem  All logic is in build_exe.py to avoid cmd codepage issues
rem  with the Chinese app name.
rem ============================================================
cd /d "%~dp0"
python build_exe.py
pause
