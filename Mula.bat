@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Zuru Remote
where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Python belum dipasang.
  echo  1. Muat turun di https://www.python.org/downloads/
  echo  2. Semasa memasang, TICK "Add python.exe to PATH"
  echo  3. Selepas siap, klik dua kali fail ini semula.
  echo.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Menyediakan buat kali pertama, sila tunggu...
  python -m venv .venv || (echo Gagal. & pause & exit /b 1)
)
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || (echo Pemasangan gagal. Semak sambungan internet. & pause & exit /b 1)
".venv\Scripts\python.exe" server.py
pause
