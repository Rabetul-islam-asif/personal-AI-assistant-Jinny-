@echo off
rem ============================================================
rem  Project Jini launcher (local-load fix)
rem  - finds Python, builds a private environment on first run
rem  - installs dependencies ONE AT A TIME (a failure never
rem    blocks the rest)
rem  - runs with a visible console so you can SEE what Jini does
rem  - first run auto-summons a demo so you know it works
rem ============================================================
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
title Project Jini
cd /d "%~dp0"

rem ---------- 1. find a Python (venv first, then py launcher, then PATH)
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY (where py >nul 2>nul && set "PY=py -3")
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo [Jini] Python was not found.
  echo [Jini] Install Python 3.10 - 3.13 from https://www.python.org/downloads/
  echo [Jini] and tick "Add python.exe to PATH" during setup, then run this file again.
  pause
  exit /b 1
)

rem ---------- 2. first run: private environment + tolerant dependency install
if exist ".jini_doctor_ok" goto start

:first_run
if exist ".venv\Scripts\python.exe" goto install
echo [Jini] First run: creating a private Python environment, about 20 seconds...
%PY% -m venv .venv
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not exist ".venv\Scripts\python.exe" (
  echo [Jini] Could not create .venv - using the system Python instead.
)

:install
echo [Jini] Checking dependencies, one at a time. A failure never blocks the rest.
echo        ^(This takes a few minutes the very first time only.^)
%PY% doctor.py --fix

:start
set "EXTRA="
if not exist ".jini_ran_once" (
  set "EXTRA=--demo"
  type nul > ".jini_ran_once"
  echo [Jini] First run: Jini will summon himself once so you can see he works.
)
echo [Jini] Starting Jini...  ^(say 'Hey Jini', press Ctrl+Alt+J, or just watch^)
%PY% jini_assistant.py %EXTRA%
set "RC=%errorlevel%"
echo.
echo [Jini] Jini exited with code %RC%.
if not "%RC%"=="0" (
  echo [Jini] Something failed. Scroll up for BLOCKER lines, then run:
  echo        %PY% doctor.py --fix
)
pause
endlocal
