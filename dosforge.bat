@echo off
rem dosforge.bat - Run dosforge from project source tree without changing CWD
rem Usage: dosforge.bat [args...]

rem Get the directory of this script (project root)
set "SCRIPT_DIR=%~dp0"
rem Remove trailing backslash
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

rem Run dosforge as module (avoids double-import warning from -m)
rem Add project root to PYTHONPATH so dosforge package is importable from any CWD
setlocal
set "PYTHONPATH=%SCRIPT_DIR%;%PYTHONPATH%"
python -m dosforge %*
endlocal