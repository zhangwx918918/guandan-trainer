@echo off
setlocal
set "BASE=%GUANDAN_TRAINER%"
if not defined BASE if exist "%~dp0..\..\work\table\main.py" set "BASE=%~dp0..\..\work\table"
if not defined BASE if exist "%~dp0..\guandan-trainer\main.py" set "BASE=%~dp0..\guandan-trainer"
if not defined BASE if exist "%~dp0..\main.py" set "BASE=%~dp0.."
if "%~1"=="partner" goto partner
set "SEATS=RightBot LeftBot"
goto ready
:partner
set "SEATS=PartnerBot"
:ready
if not defined BASE (
  echo Could not find guandan-trainer. Set GUANDAN_TRAINER to its folder.
  pause
  exit /b 1
)
if /I not "%~1"=="duel" if not exist "%BASE%\ui\dist\index.html" (
  echo Build the UI first. See README.md.
  pause
  exit /b 1
)
set "PY=%GUANDAN_PYTHON%"
if not defined PY if exist "%BASE%\.venv\Scripts\python.exe" set "PY=%BASE%\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\..\work\env\Scripts\python.exe" set "PY=%~dp0..\..\work\env\Scripts\python.exe"
if not defined PY set "PY=python"
set "PYTHONUTF8=1"
set "GUANDAN_LOG_LEVEL=WARNING"
if /I "%~1"=="duel" (
  "%PY%" -B "%~dp0duel.py" --base "%BASE%"
  pause
  exit /b
)
echo Polaris seats %SEATS%
echo Open http://127.0.0.1:8016/ after the server starts. Press Ctrl+C to stop.
"%PY%" -B "%~dp0serve.py" --base "%BASE%" --roles %SEATS% --port 8016 --strength max
if errorlevel 1 pause
