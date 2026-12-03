@echo off
:loop
if "%~1"=="" goto done
if "%~1"=="-c" call %~2
shift
goto loop
:done
exit /b 0
