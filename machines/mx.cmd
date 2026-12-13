@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mx.ps1" %*
exit /b %ERRORLEVEL%
