@echo off
rem Cardfight!! Area - your own lobby server. Double-click to start.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
title CFA server
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul || (
  echo Python 3 was not found. Install it from https://www.python.org/downloads/
  echo During install tick "Add python.exe to PATH".
  pause
  exit /b 1
)
%PY% cfa_server.py --auto-register %*
pause
