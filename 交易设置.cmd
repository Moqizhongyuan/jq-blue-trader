@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python -B -X utf8 -m trader gui
) else (
  py -3 -B -X utf8 -m trader gui
)
if errorlevel 1 pause
