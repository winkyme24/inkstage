@echo off
setlocal
if exist "%~dp0python\python.exe" goto run
chcp 65001 >nul
echo 请先把压缩包解压到一个文件夹，再双击启动
echo Extract the ZIP to a folder first, then double-click 启动墨台 (Start Inkstage).cmd.
pause
exit /b 1
:run
"%~dp0python\python.exe" -I -B -X utf8 "%~dp0entry.py" start %*
set "INKSTAGE_EXIT=%errorlevel%"
if not "%INKSTAGE_EXIT%"=="0" pause
exit /b %INKSTAGE_EXIT%
