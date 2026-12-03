@echo off
rem Compile the C launch stub (main.c -> main_s.obj) inside DOSBox-X.
rem Usage (from DOSBox): call compile-stub.bat
rem Assumes Turbo C is at C:\TC and this script's dir is C:\TOOLS
set TC=C:\TC
%TC%\TCC.EXE -ms -c -IC:\TOOLS -nC:\TOOLS main.c
if errorlevel 1 goto fail
rem rename main.obj -> main_s.obj (the §8.1 small-model stub)
if exist C:\TOOLS\main.obj copy /y C:\TOOLS\main.obj C:\TOOLS\main_s.obj >nul
if exist C:\TOOLS\main_s.obj goto ok
:fail
echo STUB-COMPILE-FAILED
exit /b 1
:ok
echo STUB-COMPILE-OK
dir C:\TOOLS\main_s.obj
exit /b 0
