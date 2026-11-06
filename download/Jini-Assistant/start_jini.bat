@echo off
rem Project Jini launcher - runs the assistant with no console window.
rem Place this file next to jini_assistant.py, or run it from anywhere:
rem the script switches to its own folder first.

cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" /min pythonw jini_assistant.py
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        start "" /min py -w jini_assistant.py
    ) else (
        echo Python not found. Install Python 3.10+ from python.org first.
        pause
    )
)
