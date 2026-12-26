@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "runtime\python.exe" (
    echo Please extract the entire ZIP first. Do not run from the archive.
    popd
    pause
    exit /b 1
)
"runtime\python.exe" -I -B -X utf8 "app\compare.py" --open
set "status=%errorlevel%"
popd
pause
exit /b %status%
