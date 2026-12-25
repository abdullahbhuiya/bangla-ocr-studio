@echo off
rem Builds BanglaOCRStudio_Setup_x64.exe. Options are passed on, for example: build_windows.bat -SkipTests
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1" %*
exit /b %ERRORLEVEL%
