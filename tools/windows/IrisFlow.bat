@echo off
rem Starts IrisFlow and opens it in the default browser.
rem Closing this window stops IrisFlow. If IrisFlow is already running, only the browser opens.
chcp 65001 >nul
title IrisFlow
set "PYTHONNOUSERSITE=1"
set "PYTHONIOENCODING=utf-8"
set "CYTOWB_RSCRIPT=none"
cd /d "%~dp0app"
"%~dp0python\python.exe" -m cytowb.app --app %*
if errorlevel 1 (
  echo.
  echo IrisFlow could not start. / IrisFlow を起動できませんでした。
  pause
)
