@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
".\python\python.exe" -I -B -X utf8 ".\onlinepbx.py" compare
set "result=%errorlevel%"
popd
echo.
pause
exit /b %result%
