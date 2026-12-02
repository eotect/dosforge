@echo off
rem fake assembler: creates the output file
if "%~2"=="" exit /b 2
type nul > "%~2"
exit /b 0
