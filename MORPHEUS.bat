@echo off
title MORPHEUS
color 0B
cd /d "%~dp0"

if not exist ".venv\Scripts\morpheus.exe" goto :missing
if "%~1"=="" goto :default
".venv\Scripts\morpheus.exe" %*
exit /b %errorlevel%

:default
echo.
set "TASK="
set /p "TASK=  What should Morpheus do? (Enter = health report) "
echo.
if not defined TASK goto :doctor
".venv\Scripts\morpheus.exe" run --live --text "%TASK%"
goto :keepopen

:doctor
".venv\Scripts\morpheus.exe" doctor

:keepopen
rem Keep the window open: double-click users must be able to read the
rem report or what the run did (pause resets errorlevel, so the real
rem one is kept first).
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
