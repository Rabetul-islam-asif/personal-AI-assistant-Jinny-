"""Jini UI package: transparent HUD, webview, native Win32 window management, and JS bridge."""

from jini.ui.bridge import JiniBridge, Overlay
from jini.ui.window import (
    _cursor_working_area,
    configure_native_window,
    make_window,
    screen_size,
    start_hotkey,
    start_tray,
    window_geometry,
)

__all__ = [
    "JiniBridge",
    "Overlay",
    "_cursor_working_area",
    "configure_native_window",
    "make_window",
    "screen_size",
    "start_hotkey",
    "start_tray",
    "window_geometry",
]
