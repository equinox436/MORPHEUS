@echo off
rem Morpheus (the Start menu entry): start the bundled brain in its own window
rem unless one already answers, then ask for tasks and run each one with the
rem Windows client in its default mode, dry-run: nothing is clicked or typed.
rem No program of its own: cmd.exe runs this, and the brain runs through
rem morpheus-brain.cmd (python.exe -I -B).
setlocal EnableExtensions DisableDelayedExpansion
title Morpheus
set "HERE=%~dp0"
set "CLIENT=%HERE%bin\morpheus-windows.exe"

echo Windows preview: Morpheus plans each task and shows what it would do.
echo It does not click or type yet.
echo.

rem Is a brain answering? --fake: fake backends, so the check installs no
rem input hooks and captures nothing from the screen; without --text it only
rem connects, and exits 0 when the brain answers and 1 when none does. Any
rem other code (2, 4 and up, or negative when Windows cannot load or stops the
rem client) means the client itself failed: stop and say so, never "ready".
rem An ERRORLEVEL variable in the environment would hide the real code.
set "ERRORLEVEL="
rem The owner token of the brain this launcher starts (below). One left in
rem the environment from elsewhere would make the client refuse every brain.
set "MORPHEUS_OWNER_TOKEN="
set "MORPHEUS_OWNER_BRAIN="
if not exist "%CLIENT%" goto no_client
"%CLIENT%" --fake >nul 2>&1
set "CODE=%errorlevel%"
if "%CODE%"=="0" goto ready
rem 3: another Morpheus's brain answers and serves only the Morpheus that
rem started it. A second brain could not get the port: say so instead.
if "%CODE%"=="3" goto other_morpheus
if not "%CODE%"=="1" goto client_failed
rem No brain answers: start one, but only when its files are there. A brain
rem that already answers needs none of them.
set "MISSING=%HERE%morpheus-brain.cmd"
if not exist "%MISSING%" goto missing
set "MISSING=%HERE%brain\python\python.exe"
if not exist "%MISSING%" goto missing
rem A fresh 32-byte owner token for the brain started here. The brain reads
rem it once (MORPHEUS_OWNER_TOKEN) and every client run below proves it holds
rem the same token and checks the brain's answer before anything is sent, so
rem a program that only holds the port gets nothing (same handshake as the
rem Mac app). The check below waits for that proof, not for any reply.
for /f "delims=" %%t in ('call "%MISSING%" -I -B -c "import secrets; print(secrets.token_hex(32))"') do set "MORPHEUS_OWNER_TOKEN=%%t"
if not defined MORPHEUS_OWNER_TOKEN goto no_token
set "MORPHEUS_OWNER_BRAIN=ws://127.0.0.1:8765/v1/session"
echo Starting the Morpheus brain in its own window...
rem --only-named-hosted: a key in the environment alone never picks a hosted
rem safety checker or speech-to-text (as the client's own brain start).
start "Morpheus brain" /min "%HERE%morpheus-brain.cmd" --only-named-hosted
for /l %%i in (1,1,60) do (
  timeout /t 1 /nobreak >nul
  "%CLIENT%" --fake >nul 2>&1 && goto ready
)
echo The brain did not answer within a minute. Open the "Morpheus brain"
echo window on the taskbar to see why.
pause
exit /b 1

:other_morpheus
echo Morpheus is already running: its brain serves only the Morpheus that
echo started it. Close the "Morpheus brain" window on the taskbar (and the
echo other Morpheus window), then start Morpheus again.
goto stop

:no_token
echo Morpheus cannot start its brain: the bundled Python made no owner token:
echo   "%MISSING%"
echo Reinstall Morpheus to put it back.
goto stop

:no_client
echo Morpheus cannot start: the Windows client is missing:
echo   "%CLIENT%"
echo Reinstall Morpheus to put it back.
goto stop

:client_failed
echo Morpheus cannot start: the Windows client exited with code %CODE%:
echo   "%CLIENT%"
echo Run that file in a terminal to see the error, or reinstall Morpheus.
goto stop

:missing
echo Morpheus cannot start its brain: this file is missing:
echo   "%MISSING%"
echo Reinstall Morpheus to put it back.
goto stop

:stop
pause
exit /b 1

:ready
echo Morpheus is ready. Esc twice stops a task.
echo The brain keeps running in its own window; close that window to stop it.
echo.

:ask
set "TASK="
set /p "TASK=What should Morpheus do? "
if not defined TASK goto ask
rem Delayed expansion keeps & | < > ^ in the task as text; quotes are dropped
rem so the task stays one argument.
setlocal EnableDelayedExpansion
set "TASK=!TASK:"=!"
"!CLIENT!" --text "!TASK!"
endlocal
echo.
goto ask
