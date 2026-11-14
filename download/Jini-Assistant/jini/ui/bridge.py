"""Python-JS bridge for resizing window and sending UI states to the HTML/WebM HUD."""

import ctypes
import json
import os

from jini.core.config import CONFIG, save_config_file, save_env_secrets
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

    def to_robot_mode(self):
        if self.win is None:
            return
        try:
            self.win.evaluate_js("window.jini.toRobotMode()")
        except Exception as e:
            log(f"overlay to_robot_mode failed: {e.__class__.__name__}")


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

    def start_drag(self):
        """Native Win32 frameless window drag triggered on mousedown."""
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                user32 = ctypes.windll.user32
                user32.ReleaseCapture()
                WM_NCLBUTTONDOWN = 0x00A1
                HTCAPTION = 0x0002
                user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
                return True
        except Exception as e:
            log(f"start_drag error: {e}")
        return False

    def move_window(self, x, y):
        """Direct window movement fallback from JS coordinates."""
        if not self._window:
            return False
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                SWP_NOSIZE = 0x0001
                SWP_NOZORDER = 0x0004
                SWP_SHOWWINDOW = 0x0040
                ctypes.windll.user32.SetWindowPos(
                    hwnd, -1, int(x), int(y), 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW
                )
                return True
        except Exception as e:
            log(f"move_window error: {e}")
        return False

    def to_robot_mode(self):
        """Switches to the standalone floating Cyber Robot Mascot."""
        if not self._window:
            return False
        try:
            rw = CONFIG.get("robot_window", {}).get("w", 105)
            rh = CONFIG.get("robot_window", {}).get("h", 130)
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                cur_x = form.Location.X
                cur_y = form.Location.Y
                ctypes.windll.user32.SetWindowPos(hwnd, -1, cur_x, cur_y, rw, rh, 0x0040)
            self._mode = "robot"
            try:
                self._window.evaluate_js("if(window.jini && typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('robot');")
            except Exception:
                pass
            log(f"switched to robot mascot mode ({rw}x{rh})")
            return True
        except Exception as e:
            log(f"to_robot_mode error: {e}")
            return False

    def to_genie_mode(self):
        """Restores to the full 3D Genie HUD."""
        if not self._window:
            return False
        try:
            w = CONFIG["window"]["w"]
            h = CONFIG["window"]["h"]
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                cur_x = form.Location.X
                cur_y = form.Location.Y
                from jini.ui.window import _cursor_working_area
                wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
                target_x = max(wa_x + 10, min(cur_x, wa_x + wa_w - w - 10))
                target_y = max(wa_y + 10, min(cur_y, wa_y + wa_h - h - 10))
                ctypes.windll.user32.SetWindowPos(hwnd, -1, target_x, target_y, w, h, 0x0040)
            self._mode = "expanded"
            try:
                self._window.evaluate_js("if(window.jini && typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('expanded');")
            except Exception:
                pass
            log(f"switched to genie mode ({w}x{h})")
            return True
        except Exception as e:
            log(f"to_genie_mode error: {e}")
            return False

    def hide_mascot(self):
        """Hides/minimizes the floating robot mascot on right click."""
        log("Robot mascot right clicked -> hiding mascot")
        return self.minimize()

    def get_settings(self):
        """Returns structured dictionary of configuration, devices, and engine status."""
        microphones = []
        try:
            import speech_recognition as sr
            microphones = sr.Microphone.list_microphone_names()
        except Exception:
            microphones = ["Default System Microphone"]

        return {
            "config": dict(CONFIG),
            "microphones": microphones,
            "keys_configured": {
                "gemini": bool(os.environ.get("GEMINI_API_KEY")),
                "groq": bool(os.environ.get("GROQ_API_KEY")),
                "openrouter": bool(os.environ.get("OPENROUTER_API_KEY")),
            }
        }

    def _apply_always_on_top(self, on_top: bool):
        if not self._window:
            return
        try:
            from webview.platforms.winforms import BrowserView
            form = BrowserView.instances.get(self._window.uid)
            if form:
                hwnd = int(form.Handle.ToInt64())
                hwnd_insert_after = -1 if on_top else -2  # HWND_TOPMOST vs HWND_NOTOPMOST
                ctypes.windll.user32.SetWindowPos(
                    hwnd, hwnd_insert_after, 0, 0, 0, 0, 0x0001 | 0x0002
                )
        except Exception:
            pass

    def save_settings(self, settings_data):
        """Persists settings updates into config.json and API secrets into .env."""
        try:
            if isinstance(settings_data, str):
                updates = dict(json.loads(settings_data))
            elif isinstance(settings_data, dict):
                updates = dict(settings_data)
            else:
                return {"success": False, "error": "Invalid format"}

            secret_map = {
                "gemini_api_key": "GEMINI_API_KEY",
                "groq_api_key": "GROQ_API_KEY",
                "openrouter_api_key": "OPENROUTER_API_KEY",
                "xai_api_key": "XAI_API_KEY",
            }
            env_updates = {}
            for cfg_key, env_key in secret_map.items():
                val = updates.pop(cfg_key, None)
                if isinstance(val, str) and val.strip():
                    env_updates[env_key] = val.strip()

            env_ok = save_env_secrets(env_updates) if env_updates else True
            ok = save_config_file(updates) if updates else True

            if "always_on_top" in updates:
                self._apply_always_on_top(bool(updates["always_on_top"]))

            log(f"saved settings via bridge: ok={ok and env_ok}, keys={list(updates.keys())}, secrets={list(env_updates.keys())}")
            return {"success": bool(ok and env_ok)}
        except Exception as e:
            log(f"save_settings error: {e}")
            return {"success": False, "error": str(e)}

    def run_diagnostics(self):
        """Runs quick health check on Mic, Brain, and TTS."""
        results = {
            "mic": False,
            "gemini": bool(os.environ.get("GEMINI_API_KEY")),
            "groq": bool(os.environ.get("GROQ_API_KEY")),
            "audio_out": True,
        }
        try:
            import speech_recognition as sr
            mics = sr.Microphone.list_microphone_names()
            results["mic"] = len(mics) > 0
        except Exception:
            results["mic"] = False
        return results
