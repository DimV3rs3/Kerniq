@echo off
rem Kerniq Windows installer. Passes every argument through to install.ps1.
rem   install.bat A     CLI, MCP, and the four base plugins
rem   install.bat B     choose plugins (or set KERNIQ_PLUGINS)
rem   install.bat C     CLI and MCP only
rem Does not request administrator rights.
setlocal
cd /d "%~dp0.." || exit /b 1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo Install failed with code %RC%.
  pause
  exit /b %RC%
)
pause
endlocal
