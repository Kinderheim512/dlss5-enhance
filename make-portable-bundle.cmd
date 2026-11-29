@echo off
setlocal
rem Build a ready-to-run folder: the program, ComfyUI and the Topaz engine.
rem Usage: make-portable-bundle.cmd ["E:\Comfy\ComfyUI"] ["D:\DLSS 5\portable"]

cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make-portable-bundle.ps1" -Comfy "%~1" -Destination "%~2"
if errorlevel 1 (
  echo.
  echo *** Portable bundle failed ***
  exit /b 1
)
exit /b 0
