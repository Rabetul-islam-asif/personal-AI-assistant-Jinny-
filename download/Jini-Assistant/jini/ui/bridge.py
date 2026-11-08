"""Python-JS bridge for resizing window and sending UI states to the HTML/WebM HUD."""

import ctypes
import json

from jini.core.logging_setup import log


class Overlay:
    def __init__(self, window, bridge=None):
        self.win = window
        self.bridge = bridge

    def set_state(self, state, subtitle=None):
        if self.win is None:
            return
        try:
            sub = json.dumps(subtitle if subtitle is not None else "", ensure_ascii=False)
            self.win.evaluate_js(f"window.jini.setState({json.dumps(state)}, {sub})")
        except Exception as e:
            log(f"overlay set_state failed: {e.__class__.__name__}")

    def to_expanded(self, trigger_summon=True):
        if self.win is None:
            return
        try:
            arg = "true" if trigger_summon else "false"
            self.win.evaluate_js(f"window.jini.toExpanded({arg})")
        except Exception as e:
            log(f"overlay to_expanded failed: {e.__class__.__name__}")

    def to_compact(self):
        if self.win is None:
            return
        try:
            self.win.evaluate_js("window.jini.toCompact()")
        except Exception as e:
            log(f"overlay to_compact failed: {e.__class__.__name__}")


class JiniBridge:
    """Python-JS bridge for resizing window between Siri Orb and full Genie."""

    def __init__(self, wake_event=None, session_active=None):
        self._window = None
        self._wake_event = wake_event
        self._session_active = session_active
        self._mode = "expanded"

    def set_window(self, win):
        self._window = win

    def bring_to_front(self):
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                user32 = ctypes.windll.user32
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                self._mode = "expanded"
                log("window brought to foreground")
                return True
        except Exception as e:
            log(f"bring_to_front error: {e}")
            return False

    def expand(self):
        return self.bring_to_front()

    def minimize(self):
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            self._mode = "minimized"
            if self._session_active:
                self._session_active.clear()
            log("window minimized to taskbar")
            return True
        except Exception as e:
            log(f"minimize error: {e}")
            return False

    def toggle_size(self):
        if not self._window:
            return False
        try:
            import clr
            clr.AddReference('System.Windows.Forms')
            import System.Windows.Forms as WinForms
            wa = WinForms.Screen.PrimaryScreen.WorkingArea
            if not getattr(self, "_is_large", False):
                new_w = min(640, wa.Width - 30)
                new_h = min(840, wa.Height - 30)
                self._is_large = True
            else:
                new_w = min(470, wa.Width - 30)
                new_h = min(620, wa.Height - 30)
                self._is_large = False

            new_x = max(10, wa.X + wa.Width - new_w - 24)
            new_y = max(10, wa.Y + wa.Height - new_h - 16)

            try:
                self._window.resize(new_w, new_h)
            except Exception:
                pass

            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                ctypes.windll.user32.SetWindowPos(hwnd, -1, new_x, new_y, new_w, new_h, 0x0040)

            try:
                self._window.evaluate_js("if(typeof fitLayers==='function') fitLayers();")
            except Exception:
                pass

            log(f"window toggled ({'large' if self._is_large else 'standard'}): {new_w}x{new_h} at ({new_x}, {new_y})")
            return True
        except Exception as e:
            log(f"toggle_size error: {e}")
            return False

    def on_orb_clicked(self):
        log("Siri orb clicked -> waking Jini")
        self.bring_to_front()
        if self._wake_event:
            self._wake_event.set()
        return True

    def on_mic_clicked(self):
        log("Mic clicked on GUI -> waking Jini & starting listening session")
        self.bring_to_front()
        if self._wake_event:
            self._wake_event.set()
        return True

    def on_minimize_clicked(self):
        log("Minimize clicked on genie -> minimizing to taskbar")
        self.minimize()
        return True
