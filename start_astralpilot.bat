@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=py -3"
where py >nul 2>nul
if errorlevel 1 set "PYTHON=python"
%PYTHON% -m astralpilot.launcher %*
if errorlevel 1 (
    echo.
    echo AstralPilot failed to start. See the message above.
    pause
    exit /b 1
)
endlocal
