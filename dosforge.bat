@echo off
rem dosforge.bat - Run dosforge from project source tree without changing CWD
rem Usage: dosforge.bat [args...]

rem Get the directory of this script (project root)
set "SCRIPT_DIR=%~dp0"
rem Remove trailing backslash
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

rem Run dosforge __main__.py directly (avoids double-import warning from -m)
setlocal
set "PYTHONPATH=%SCRIPT_DIR%;%PYTHONPATH%"
python "%SCRIPT_DIR%\dosforge\__main__.py" %*
endlocal