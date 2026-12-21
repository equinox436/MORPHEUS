@echo off
title MORPHEUS
color 0B
cd /d "%~dp0"

if not exist ".venv\Scripts\morpheus.exe" goto :missing
if "%~1"=="" goto :default
".venv\Scripts\morpheus.exe" %*
exit /b %errorlevel%

:default
".venv\Scripts\morpheus.exe" doctor
rem Keep the window open: double-click users must be able to read the
rem report (pause resets errorlevel, so the real one is kept first).
set "rc=%errorlevel%"
echo.
pause
exit /b %rc%

:missing
echo.
echo   MORPHEUS is not installed yet. Run:
echo.
echo     python -m venv .venv ^&^& .venv\Scripts\pip install -e ".[dev,voice]"
echo.
pause
exit /b 1
