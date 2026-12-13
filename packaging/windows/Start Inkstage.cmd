@echo off
setlocal
"%~dp0python\python.exe" -I -B -X utf8 "%~dp0entry.py" start %*
set "INKSTAGE_EXIT=%errorlevel%"
if not "%INKSTAGE_EXIT%"=="0" pause
exit /b %INKSTAGE_EXIT%
