@echo off
REM Weekday morning ingest: SunSirs spots then China BBG (cracks/arb/guided).
REM Prefer Coding\.venv (blpapi). Optional if china_fuels\run_daily.bat already refreshes.

cd /d "%~dp0.."

set "PY="
REM Prefer shared Coding venv — local .venv often lacks blpapi / desk_core.
if exist "%~dp0..\..\.venv\Scripts\python.exe" set "PY=%~dp0..\..\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
if not defined PY set "PY=python"

echo [%DATE% %TIME%] Using: %PY%
echo [%DATE% %TIME%] SunSirs fetch...
"%PY%" scripts\fetch_sunsirs.py
set ERR1=%ERRORLEVEL%

echo [%DATE% %TIME%] China BBG fetch (cracks / export arb / guided)...
"%PY%" scripts\fetch_jlc_cracks.py
set ERR2=%ERRORLEVEL%

if %ERR1% NEQ 0 (
  echo [%DATE% %TIME%] SunSirs failed with %ERR1%
  exit /b %ERR1%
)
if %ERR2% NEQ 0 (
  echo [%DATE% %TIME%] China BBG fetch failed with %ERR2%
  exit /b %ERR2%
)
echo [%DATE% %TIME%] Morning ingest OK
exit /b 0
