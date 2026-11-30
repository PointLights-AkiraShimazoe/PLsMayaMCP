@echo off
rem ============================================================================
rem  PLsMayaMCP setup (entry point).  ASCII only on purpose - do not add
rem  non-ASCII text to this file; all messages come from install.py.
rem
rem    setup.bat                 normal setup (double-click is fine)
rem    setup.bat --check         diagnose only, change nothing
rem    setup.bat --yes           no prompts (also restarts Claude Desktop)
rem    setup.bat --no-restart    never restart Claude Desktop
rem    setup.bat --help          all options
rem
rem  Result is written to setup_report.txt next to this file.
rem  The window stays open at the end only when started without arguments.
rem ============================================================================
setlocal EnableExtensions
title PLsMayaMCP setup
cd /d "%~dp0"

set "UV="
for %%I in (uv.exe) do set "UV=%%~$PATH:I"
if not defined UV if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if defined UV goto have_uv

echo [setup] uv was not found. Installing uv from https://astral.sh/uv ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if defined UV goto have_uv
echo [setup] NG: uv could not be installed automatically.
echo [setup]     Install it by hand, then run setup.bat again:
echo [setup]     https://docs.astral.sh/uv/getting-started/installation/
set "RC=1"
goto done

:have_uv
echo [setup] uv: %UV%
echo [setup] Resolving server dependencies (uv sync) ...
pushd "%~dp0server"
"%UV%" sync
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" (
  echo [setup] NG: uv sync failed. See the messages above.
  goto done
)

"%~dp0server\.venv\Scripts\python.exe" "%~dp0install.py" %*
set "RC=%ERRORLEVEL%"

:done
echo.
if "%~1"=="" pause
exit /b %RC%
