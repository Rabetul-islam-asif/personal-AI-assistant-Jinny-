@echo off
rem ============================================================
rem  Project Jini - silent launcher (no console window)
rem  Use this ONLY after start_jini.bat worked at least once.
rem  This is the file tools/install_startup.py points at, so
rem  Jini boots quietly with Windows.
rem ============================================================
cd /d "%~dp0"
if not exist ".jini_doctor_ok" (
  echo [Jini] Run start_jini.bat once first - it installs everything.
  pause
  exit /b 1
)
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" jini_assistant.py
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw jini_assistant.py
  exit /b 0
)
echo [Jini] pythonw not found. Run start_jini.bat first.
pause
