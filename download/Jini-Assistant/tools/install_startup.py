#!/usr/bin/env python3
"""
Project Jini — boot-start installer (Phase 4, plan 4.5 step 3).

Creates a shortcut to start_jini.bat in the current user's Windows Startup
folder, so Jini appears (silently) after every reboot and answers the wake
word. The plan's antivirus caveat applies: prefer this pythonw shortcut
route over PyInstaller packaging.

Usage:
    python tools/install_startup.py            -> install the shortcut
    python tools/install_startup.py --remove   -> remove it
"""

import argparse
import os
import sys

# prefer the silent launcher; fall back to the console one
_CANDIDATES = ["start_jini_silent.bat", "start_jini.bat"]
TARGET = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..",
                 next((c for c in _CANDIDATES
                       if os.path.exists(os.path.join(
                           os.path.dirname(__file__), "..", c))),
                      _CANDIDATES[0])))


def startup_dir():
    return os.path.join(os.environ["APPDATA"],
                        "Microsoft", "Windows", "Start Menu",
                        "Programs", "Startup")


def shortcut_path():
    return os.path.join(startup_dir(), "Jini Assistant.lnk")


def install():
    try:
        import winreg
        from win32com.client import Dispatch  # needs pywin32
    except ImportError:
        print("pywin32 is required:  pip install pywin32")
        sys.exit(1)
    if not os.path.exists(TARGET):
        print(f"launcher not found: {TARGET}")
        sys.exit(1)
    shell = Dispatch("WScript.Shell")
    lnk = shell.CreateShortCut(shortcut_path())
    lnk.Targetpath = TARGET
    lnk.WorkingDirectory = os.path.dirname(TARGET)
    lnk.Description = "Project Jini - personal AI assistant"
    lnk.WindowStyle = 7  # minimized
    lnk.save()
    print(f"installed: {shortcut_path()}")
    print(f"target: {TARGET}")
    print("Jini will now start automatically after every reboot (pythonw, no console).")
    print("First boot needs one successful run of start_jini.bat for the setup to exist.")


def remove():
    p = shortcut_path()
    if os.path.exists(p):
        os.remove(p)
        print(f"removed: {p}")
    else:
        print("no startup shortcut found")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args()
    remove() if args.remove else install()
