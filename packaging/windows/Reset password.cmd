@echo off
setlocal
"%~dp0python\python.exe" -I -B -X utf8 "%~dp0entry.py" reset-password %*
set "INKSTAGE_EXIT=%errorlevel%"
if not "%INKSTAGE_EXIT%"=="0" (pause) else if "%~1"=="" (pause)
exit /b %INKSTAGE_EXIT%
