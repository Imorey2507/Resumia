@echo off
setlocal DisableDelayedExpansion
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\windows\service.ps1" -Action Start
set "AFI_EXIT_CODE=%ERRORLEVEL%"
if not "%AFI_EXIT_CODE%"=="0" pause
exit /b %AFI_EXIT_CODE%
