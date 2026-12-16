@echo off
chcp 65001 >nul
title 教室模式 · 蓝牙语音控制（免 API Key）
cd /d "%~dp0"
echo.
echo   ============================================================
echo    教室模式 · 蓝牙语音控制（W4/W5/W6，免 API Key）
echo   ============================================================
echo.
echo   启动后浏览器会打开 http://127.0.0.1:8765/
echo   关闭本窗口 = 停止教室模式
echo.

set "PYEXE="
where python >nul 2>&1 && set "PYEXE=python"
if "%PYEXE%"=="" (
  where py >nul 2>&1 && set "PYEXE=py"
)
if "%PYEXE%"=="" (
  echo [错误] 没找到 Python。请先安装 Python 3，或把本文件放到有 Python 的电脑上。
  pause
  exit /b 1
)

%PYEXE% classroom_mode.py
pause
