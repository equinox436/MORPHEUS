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
exit /b %errorlevel%

:missing
echo.
echo   MORPHEUS is not installed yet. Run:
echo.
echo     python -m venv .venv ^&^& .venv\Scripts\pip install -e ".[dev,voice]"
echo.
pause
exit /b 1
