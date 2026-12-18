@echo off
rem Guandan trainer local launcher (ASCII only to avoid codepage issues)
cd /d "%~dp0"
if exist "ui\package.json" (
  where npm >nul 2>nul
  if errorlevel 1 (
    echo npm not found, using existing ui/dist.
  ) else (
    pushd "ui"
    npm run build
    if errorlevel 1 (
      popd
      echo UI build failed.
      pause
      exit /b 1
    )
    popd
  )
)
start "" http://127.0.0.1:8002
"C:\Users\zhangwx\.workbuddy\binaries\python\envs\default\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8002
