@echo off
rem Starts Irisflow and opens it in the default browser.
rem Closing this window stops Irisflow. If Irisflow is already running, only the browser opens.
chcp 65001 >nul
title Irisflow
set "PYTHONNOUSERSITE=1"
set "PYTHONIOENCODING=utf-8"
set "CYTOWB_RSCRIPT=none"
cd /d "%~dp0app"
"%~dp0python\python.exe" -m cytowb.app --app %*
if errorlevel 1 (
  echo.
  echo Irisflow could not start. / Irisflow を起動できませんでした。
  pause
)
