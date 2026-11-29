@echo off
setlocal EnableDelayedExpansion
rem Copy Topaz Video AI next to the program, so the whole folder runs from a USB stick.
rem Usage: make-portable-topaz.cmd ["D:\Topaz Labs LLC\Topaz Video AI"]

cd /d "%~dp0"
set "DEST=%~dp0topaz"
set "SRC=%~1"

if "%SRC%"=="" if exist "%ProgramFiles%\Topaz Labs LLC\Topaz Video AI\ffmpeg.exe" set "SRC=%ProgramFiles%\Topaz Labs LLC\Topaz Video AI"
if "%SRC%"=="" for %%D in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
  if "!SRC!"=="" if exist "%%D:\Topaz Labs LLC\Topaz Video AI\ffmpeg.exe" set "SRC=%%D:\Topaz Labs LLC\Topaz Video AI"
)

if "%SRC%"=="" (
  echo Topaz Video AI not found.
  echo Pass its folder: make-portable-topaz.cmd "D:\Topaz Labs LLC\Topaz Video AI"
  exit /b 1
)
if not exist "%SRC%\ffmpeg.exe" (
  echo %SRC% does not look like a Topaz Video AI folder.
  exit /b 1
)

echo === Copying Topaz Video AI from %SRC% ===
rem Lib\ is the Python runtime of the Topaz interface (about 7 GB) and is not
rem needed by its ffmpeg. The root files plus DLLs\ are enough: measured at
rem 873 MB, and tvai_up still works from the copy.
robocopy "%SRC%" "%DEST%" /E /XD Logs Crashpad Lib /XF *.log >nul
if errorlevel 8 (
  echo robocopy failed.
  exit /b 1
)

set "MODELS=%PROGRAMDATA%\Topaz Labs LLC\Topaz Video AI\models"
if not exist "%MODELS%\prob-4.json" set "MODELS=%SRC%\models"

echo === Copying the descriptors, the Proteus weights and the licence ===
if exist "%MODELS%\*.json" copy /y "%MODELS%\*.json" "%DEST%\" >nul
copy /y "%MODELS%\prob-v4-*.tz" "%DEST%\" >nul
if exist "%MODELS%\Topaz.lic" copy /y "%MODELS%\Topaz.lic" "%DEST%\" >nul

echo.
echo === Done: %DEST% ===
echo Copy the whole application folder to the USB stick. The program prefers
echo its own topaz\ folder over the installed Topaz Video AI.
exit /b 0
