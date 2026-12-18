"""Python-JS bridge for resizing window and sending UI states to the HTML/WebM HUD."""

import atexit
import ctypes
import json
import os
import sys
import threading
import time
import weakref

from jini.audio.stt import list_input_microphones, resolve_microphone_index
from jini.core.config import CONFIG, save_config_file, save_env_secrets
from jini.core.logging_setup import log
from jini.desktop.rust_client import find_rust_driver_binary
from jini.safety.gate import ConfirmRegistry
from jini.safety.killswitch import KillSwitch
from jini.safety.modes import ExecutionMode, ModeManager
from jini.ui.robot_window import RobotLayeredWindow
from jini.ui.settings_helpers import (
    apply_mode_transition,
    apply_skydive_preset,
    build_diagnostics_payload,
    build_settings_response,
    process_save_settings,
)
from jini.ui.window import (
    _cursor_working_area,
    apply_robot_region_rects,
    get_cursor_pos,
    get_dpi_scale,
    get_hwnd,
    get_window_rect,
    has_active_hotkey,
    is_host_parked,
    park_host_window,
    probe_capture_exclusion,
    reload_hotkey,
    set_form_topmost,
    set_robot_window_visuals,
    set_window_pos,
    window_geometry,
)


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

    def play_envelope(self, levels, fps=25):
        if self.win is None or not levels:
            return
        try:
            payload = json.dumps([round(float(v), 3) for v in levels])
            self.win.evaluate_js(
                f"if(window.jini && typeof window.jini.playEnvelope==='function') window.jini.playEnvelope({payload}, {int(fps)});"
            )
        except Exception as e:
            log(f"overlay play_envelope failed: {e.__class__.__name__}")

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

    def show_confirmation(self, confirm_id, summary, timeout_s=30, reason: str = ""):
        if self.win is None:
            return
        try:
            display = str(summary or "")
            if reason and str(reason) not in display:
                display = f"{display} — {reason}" if display else str(reason)
            cid = json.dumps(str(confirm_id))
            msg = json.dumps(display, ensure_ascii=False)
            self.win.evaluate_js(
                f"if(window.jini && typeof window.jini.showConfirmation==='function') "
                f"window.jini.showConfirmation({cid}, {msg}, {int(timeout_s)});"
            )
        except Exception as e:
            log(f"overlay show_confirmation failed: {e.__class__.__name__}")

    def hide_confirmation(self):
        if self.win is None:
            return
        try:
            self.win.evaluate_js(
                "if(window.jini && typeof window.jini.hideConfirmation==='function') window.jini.hideConfirmation();"
            )
        except Exception as e:
            log(f"overlay hide_confirmation failed: {e.__class__.__name__}")

    def set_execution_mode(self, mode, active=False):
        if self.win is None:
            return
        try:
            m = json.dumps(str(mode))
            act = "true" if active else "false"
            self.win.evaluate_js(
                f"if(window.jini && typeof window.jini.onExecutionModeUpdated==='function') "
                f"window.jini.onExecutionModeUpdated({m}, {act});"
            )
        except Exception as e:
            log(f"overlay set_execution_mode failed: {e.__class__.__name__}")


class JiniBridge:
    """Python-JS bridge for resizing window between Siri Orb and full Genie."""

    def __init__(
        self,
        wake_event=None,
        session_active=None,
        *,
        mode_manager: ModeManager | None = None,
        killswitch: KillSwitch | None = None,
        confirm_registry: ConfirmRegistry | None = None,
        on_text_command=None,
    ):
        self._window = None
        self._wake_event = wake_event
        self._session_active = session_active
        self._on_text_command = on_text_command
        self._mode_manager = mode_manager or ModeManager(
            initial_mode=str(CONFIG.get("execution_mode", "background")),
            drive_consent=bool(CONFIG.get("drive_consent", False)),
        )
        self._killswitch = killswitch or KillSwitch()
        self._confirm_registry = confirm_registry or ConfirmRegistry(
            default_ttl_s=float(CONFIG.get("confirm_timeout_s", 30))
        )
        self._mode = "expanded"
        self._pre_minimize_mode = "expanded"
        self._is_large = False
        self._drag_origin = None
        self._dragging_native = False
        self._resize_origin = None
        self._resizing_native = False
        self._saved_genie_rect = None
        self._robot_win: RobotLayeredWindow | None = None
        self._saved_robot_pos: tuple[int, int] | None = None

        self_ref = weakref.ref(self)

        def _cleanup():
            inst = self_ref()
            if inst is not None:
                inst.destroy()

        atexit.register(_cleanup)

    def _eval_js_safe(self, script: str) -> None:
        win = self._window
        if not win:
            return
        try:
            win.evaluate_js(script)
        except Exception:
            pass

    def _on_robot_hover(self, is_hovered: bool) -> None:
        if self._mode != "robot":
            return
        val = "true" if is_hovered else "false"
        self._eval_js_safe(
            f"if(window.jini && typeof window.jini.setRobotHovered==='function') window.jini.setRobotHovered({val});"
        )

    def _on_robot_cursor(self, nx: float, ny: float, inside: bool) -> None:
        if self._mode != "robot":
            return
        in_val = "true" if inside else "false"
        self._eval_js_safe(
            f"if(window.jini && typeof window.jini.setRobotCursor==='function') window.jini.setRobotCursor({nx:.3f}, {ny:.3f}, {in_val});"
        )

    def _on_robot_drag_state(self, dragging: bool, vx: float, vy: float) -> None:
        if self._mode != "robot":
            return
        d_val = "true" if dragging else "false"
        self._eval_js_safe(
            f"if(window.jini && typeof window.jini.setRobotDragging==='function') window.jini.setRobotDragging({d_val}, {vx:.1f}, {vy:.1f});"
        )

    def _on_robot_moved(self, x: int, y: int) -> None:
        self._saved_robot_pos = (int(x), int(y))

    def _ensure_robot_window(self) -> RobotLayeredWindow:
        if self._robot_win is None:
            self._robot_win = RobotLayeredWindow(
                on_click=self.on_mic_clicked,
                on_double_click=self.to_genie_mode,
                on_right_click=self.hide_mascot,
                on_hover=self._on_robot_hover,
                on_cursor=self._on_robot_cursor,
                on_drag_state=self._on_robot_drag_state,
                on_moved=self._on_robot_moved,
            )
            self._robot_win.start()
        return self._robot_win

    def destroy(self):
        """Release native layered sprite window and loopback frame server resources cleanly."""
        self._eval_js_safe(
            "if(window.jini && typeof window.jini.stopRobotStream==='function') window.jini.stopRobotStream();"
        )
        if self._robot_win is not None:
            rw = self._robot_win
            self._robot_win = None
            try:
                rw.close()
            except Exception:
                pass
        hwnd = self._get_hwnd()
        if hwnd and is_host_parked(hwnd):
            park_host_window(self._window, hwnd, False)

    def set_window(self, win):
        self._window = win

    def _get_hwnd(self) -> int:
        return get_hwnd(self._window)

    def get_window_bounds(self):
        """Return current window rect and DPI scale in physical pixels."""
        hwnd = self._get_hwnd()
        rect = get_window_rect(hwnd)
        scale = get_dpi_scale(hwnd)
        if rect:
            return {"x": rect[0], "y": rect[1], "w": rect[2], "h": rect[3], "scale": scale}
        return {
            "x": 100,
            "y": 100,
            "w": CONFIG["window"]["w"],
            "h": CONFIG["window"]["h"],
            "scale": scale,
        }

    def bring_to_front(self):
        if not self._window:
            return False
        restore_mode = getattr(self, "_pre_minimize_mode", "expanded")
        if self._mode == "robot" or (self._mode == "minimized" and restore_mode == "robot"):
            return self.to_robot_mode()
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                if is_host_parked(hwnd):
                    park_host_window(self._window, hwnd, False)
                user32 = ctypes.windll.user32
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                topmost = bool(CONFIG.get("always_on_top", True))
                set_robot_window_visuals(self._window, hwnd, False)
                set_window_pos(hwnd, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040, topmost=topmost)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                self._mode = restore_mode if restore_mode in ("compact", "expanded") else "expanded"
                log(f"window brought to foreground ({self._mode})")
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
            if self._mode != "minimized":
                self._pre_minimize_mode = self._mode
            if self._mode == "robot":
                self._eval_js_safe(
                    "if(window.jini && typeof window.jini.stopRobotStream==='function') window.jini.stopRobotStream();"
                )
                if self._robot_win is not None:
                    self._robot_win.hide()
                self._mode = "minimized"
                if self._session_active:
                    self._session_active.clear()
                log("robot mascot hidden")
                return True
            hwnd = self._get_hwnd()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            else:
                try:
                    self._window.minimize()
                except Exception:
                    pass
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
            hwnd = self._get_hwnd()
            wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
            scale = get_dpi_scale(hwnd)
            eff_scale = min(scale, 1.35) if scale > 1.0 else 1.0

            if not getattr(self, "_is_large", False):
                new_w = min(int(640 * eff_scale), wa_w - 24)
                new_h = min(int(840 * eff_scale), wa_h - 24)
                self._is_large = True
            else:
                new_w = min(int(CONFIG["window"]["w"] * eff_scale), wa_w - 24)
                new_h = min(int(CONFIG["window"]["h"] * eff_scale), wa_h - 24)
                self._is_large = False

            cur_rect = get_window_rect(hwnd)
            if cur_rect:
                cur_x, cur_y, cur_w, cur_h = cur_rect
                # Keep top-right corner anchored around user's current position, clamped to working area
                anchor_right = cur_x + cur_w
                new_x = max(wa_x + 10, min(anchor_right - new_w, wa_x + wa_w - new_w - 10))
                new_y = max(wa_y + 10, min(cur_y, wa_y + wa_h - new_h - 10))
            else:
                new_x = max(10, wa_x + wa_w - new_w - 24)
                new_y = max(10, wa_y + wa_h - new_h - 16)

            topmost = bool(CONFIG.get("always_on_top", True))
            if hwnd:
                set_window_pos(hwnd, new_x, new_y, new_w, new_h, 0x0040, topmost=topmost)
            else:
                try:
                    self._window.resize(new_w, new_h)
                except Exception:
                    pass

            self._saved_genie_rect = (new_x, new_y, new_w, new_h)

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
        if self._mode == "robot" and self._robot_win is not None:
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.setState==='function') window.jini.setState('listening', 'শুনছি...');"
            )
            if self._wake_event:
                self._wake_event.set()
            return True
        self.bring_to_front()
        if self._wake_event:
            self._wake_event.set()
        return True

    def on_minimize_clicked(self):
        log("Minimize clicked on genie -> minimizing to taskbar")
        self.minimize()
        return True

    def start_drag(self):
        """Native Win32 cursor-tracking frameless window drag triggered on mousedown."""
        if not self._window:
            return False
        try:
            hwnd = self._get_hwnd()
            if not hwnd:
                return False
            cx0, cy0 = get_cursor_pos()
            rect = get_window_rect(hwnd)
            if not rect:
                return False
            wx0, wy0, w0, h0 = rect
            self._drag_origin = (cx0, cy0, wx0, wy0, w0, h0)

            user32 = ctypes.windll.user32
            topmost = bool(CONFIG.get("always_on_top", True))
            # SWP_NOSIZE (0x0001) | SWP_NOZORDER (0x0004) | SWP_NOACTIVATE (0x0010) | SWP_SHOWWINDOW (0x0040)
            flags = 0x0001 | 0x0004 | 0x0010 | 0x0040

            # If physical left mouse button is held down, run a 120Hz cursor tracker until release
            if (user32.GetAsyncKeyState(0x01) & 0x8000) and not self._dragging_native:
                self._dragging_native = True

                def _track_cursor():
                    try:
                        last_x, last_y = wx0, wy0
                        while self._dragging_native and (user32.GetAsyncKeyState(0x01) & 0x8000):
                            cx, cy = get_cursor_pos()
                            nx = wx0 + (cx - cx0)
                            ny = wy0 + (cy - cy0)
                            if nx != last_x or ny != last_y:
                                set_window_pos(hwnd, nx, ny, 0, 0, flags, topmost=topmost)
                                last_x, last_y = nx, ny
                            time.sleep(0.008)
                    finally:
                        self._dragging_native = False

                threading.Thread(target=_track_cursor, daemon=True).start()
            return True
        except Exception as e:
            log(f"start_drag error: {e}")
        return False

    def drag_step(self, dx=0, dy=0):
        """JS mousemove fallback for touchpad tap-to-drag or synthetic drag events."""
        if not self._window or self._dragging_native:
            return True
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not self._drag_origin:
                return False
            cx0, cy0, wx0, wy0, _w0, _h0 = self._drag_origin
            cx, cy = get_cursor_pos()
            if cx != cx0 or cy != cy0:
                nx = wx0 + (cx - cx0)
                ny = wy0 + (cy - cy0)
            else:
                scale = get_dpi_scale(hwnd)
                nx = int(wx0 + float(dx) * scale)
                ny = int(wy0 + float(dy) * scale)
            topmost = bool(CONFIG.get("always_on_top", True))
            return set_window_pos(hwnd, nx, ny, 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x0040, topmost=topmost)
        except Exception as e:
            log(f"drag_step error: {e}")
            return False

    def end_drag(self):
        """Ends any active window drag operation."""
        self._dragging_native = False
        self._drag_origin = None
        if self._mode == "expanded":
            hwnd = self._get_hwnd()
            rect = get_window_rect(hwnd)
            if rect:
                self._saved_genie_rect = rect
        return True

    def move_window(self, x, y):
        """Direct window movement to physical screen coordinates (x, y)."""
        if not self._window:
            return False
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                SWP_NOSIZE = 0x0001
                SWP_NOZORDER = 0x0004
                SWP_SHOWWINDOW = 0x0040
                topmost = bool(CONFIG.get("always_on_top", True))
                set_window_pos(
                    hwnd, int(x), int(y), 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW,
                    topmost=topmost,
                )
                return True
        except Exception as e:
            log(f"move_window error: {e}")
        return False

    def _compute_resized_rect(self, direction, wx0, wy0, w0, h0, dx, dy, min_w, min_h, max_w, max_h):
        d = (direction or "se").lower()
        nx, ny, nw, nh = wx0, wy0, w0, h0
        if "e" in d:
            nw = max(min_w, min(max_w, w0 + dx))
        if "s" in d:
            nh = max(min_h, min(max_h, h0 + dy))
        if "w" in d:
            nw = max(min_w, min(max_w, w0 - dx))
            nx = wx0 + (w0 - nw)
        if "n" in d:
            nh = max(min_h, min(max_h, h0 - dy))
            ny = wy0 + (h0 - nh)
        return int(nx), int(ny), int(nw), int(nh)

    def start_resize(self, direction="se"):
        """Native Win32 cursor-tracking edge/corner resize triggered on mousedown."""
        if not self._window:
            return False
        try:
            hwnd = self._get_hwnd()
            if not hwnd:
                return False
            cx0, cy0 = get_cursor_pos()
            rect = get_window_rect(hwnd)
            if not rect:
                return False
            wx0, wy0, w0, h0 = rect
            scale = get_dpi_scale(hwnd)
            eff_scale = min(scale, 1.35) if scale > 1.0 else 1.0
            min_w = int(320 * eff_scale)
            min_h = int(420 * eff_scale)
            _wa_x, _wa_y, wa_w, wa_h = _cursor_working_area()
            max_w = max(min_w, wa_w - 16)
            max_h = max(min_h, wa_h - 16)

            self._resize_origin = (direction, cx0, cy0, wx0, wy0, w0, h0, min_w, min_h, max_w, max_h)

            user32 = ctypes.windll.user32
            topmost = bool(CONFIG.get("always_on_top", True))
            flags = 0x0004 | 0x0010 | 0x0040

            if (user32.GetAsyncKeyState(0x01) & 0x8000) and not self._resizing_native:
                self._resizing_native = True

                def _track_resize():
                    try:
                        last_rect = (wx0, wy0, w0, h0)
                        while self._resizing_native and (user32.GetAsyncKeyState(0x01) & 0x8000):
                            cx, cy = get_cursor_pos()
                            nr = self._compute_resized_rect(
                                direction, wx0, wy0, w0, h0,
                                cx - cx0, cy - cy0,
                                min_w, min_h, max_w, max_h,
                            )
                            if nr != last_rect:
                                set_window_pos(
                                    hwnd, nr[0], nr[1], nr[2], nr[3],
                                    flags, topmost=topmost, shape_mode=self._mode
                                )
                                last_rect = nr
                            time.sleep(0.010)
                    finally:
                        self._resizing_native = False
                        self._saved_genie_rect = get_window_rect(hwnd)
                        try:
                            self._window.evaluate_js("if(typeof fitLayers==='function') fitLayers();")
                        except Exception:
                            pass

                threading.Thread(target=_track_resize, daemon=True).start()
            return True
        except Exception as e:
            log(f"start_resize error: {e}")
            return False

    def resize_step(self, dx=0, dy=0):
        """JS mousemove fallback for edge/corner window resizing."""
        if not self._window or self._resizing_native:
            return True
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not self._resize_origin:
                return False
            direction, cx0, cy0, wx0, wy0, w0, h0, min_w, min_h, max_w, max_h = self._resize_origin
            cx, cy = get_cursor_pos()
            if cx != cx0 or cy != cy0:
                ddx, ddy = cx - cx0, cy - cy0
            else:
                scale = get_dpi_scale(hwnd)
                ddx, ddy = int(float(dx) * scale), int(float(dy) * scale)
            nx, ny, nw, nh = self._compute_resized_rect(
                direction, wx0, wy0, w0, h0, ddx, ddy, min_w, min_h, max_w, max_h
            )
            topmost = bool(CONFIG.get("always_on_top", True))
            return set_window_pos(
                hwnd, nx, ny, nw, nh, 0x0004 | 0x0010 | 0x0040,
                topmost=topmost, shape_mode=self._mode
            )
        except Exception as e:
            log(f"resize_step error: {e}")
            return False

    def end_resize(self):
        """Completes an interactive resize gesture and updates canvas layers."""
        self._resizing_native = False
        self._resize_origin = None
        hwnd = self._get_hwnd()
        rect = get_window_rect(hwnd)
        if rect:
            self._saved_genie_rect = rect
        try:
            if self._window:
                self._window.evaluate_js("if(typeof fitLayers==='function') fitLayers();")
        except Exception:
            pass
        return True

    def resize_window(self, w, h, x=None, y=None):
        """Direct window resize (and optional move) from JS or tests."""
        if not self._window:
            return False
        try:
            hwnd = self._get_hwnd()
            if not hwnd:
                return False
            rect = get_window_rect(hwnd) or (100, 100, int(w), int(h))
            nx = int(rect[0] if x is None else x)
            ny = int(rect[1] if y is None else y)
            nw = max(120, int(w))
            nh = max(120, int(h))
            topmost = bool(CONFIG.get("always_on_top", True))
            ok = set_window_pos(
                hwnd, nx, ny, nw, nh, 0x0040, topmost=topmost, shape_mode=self._mode
            )
            try:
                self._window.evaluate_js("if(typeof fitLayers==='function') fitLayers();")
            except Exception:
                pass
            return ok
        except Exception as e:
            log(f"resize_window error: {e}")
            return False

    def _calc_robot_geometry(self, hwnd: int):
        scale = get_dpi_scale(hwnd)
        eff_scale = max(1.0, min(scale, 2.0))
        robot_scale = float(CONFIG.get("robot_scale", 1.0) or 1.0)
        robot_scale = max(0.65, min(2.0, robot_scale))
        base_w = CONFIG.get("robot_window", {}).get("w", 220)
        base_h = CONFIG.get("robot_window", {}).get("h", 260)
        rw = max(120, min(640, int(round(base_w * robot_scale * eff_scale))))
        rh = max(142, min(640, int(round(base_h * robot_scale * eff_scale))))
        return rw, rh

    def to_robot_mode(self):
        """Switches to the frameless Win32 layered Cyber Robot Mascot."""
        if not self._window:
            return False
        try:
            hwnd = self._get_hwnd()
            rw, rh = self._calc_robot_geometry(hwnd)
            wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
            topmost = bool(CONFIG.get("always_on_top", True))

            if hwnd:
                if self._mode == "expanded" and not is_host_parked(hwnd):
                    cur_rect = get_window_rect(hwnd)
                    if cur_rect and cur_rect[2] > 20 and cur_rect[3] > 20:
                        self._saved_genie_rect = cur_rect
                elif self._mode == "robot" and self._robot_win is not None and self._robot_win.hwnd:
                    try:
                        cur_robot = self._robot_win.get_rect()
                        if cur_robot:
                            self._saved_robot_pos = (cur_robot[0], cur_robot[1])
                    except Exception:
                        pass

                if self._saved_robot_pos is not None:
                    rx0, ry0 = self._saved_robot_pos
                elif self._saved_genie_rect:
                    gx, gy, gw, gh = self._saved_genie_rect
                    rx0 = gx + (gw - rw) // 2
                    ry0 = gy + (gh - rh) // 2
                else:
                    rx0 = wa_x + wa_w - rw - CONFIG.get("robot_window", {}).get("margin", 36)
                    ry0 = wa_y + wa_h - rh - 36

                target_x = max(wa_x, min(int(rx0), wa_x + max(0, wa_w - rw)))
                target_y = max(wa_y, min(int(ry0), wa_y + max(0, wa_h - rh)))

                robot_win = self._ensure_robot_window()
                robot_win.show(target_x, target_y, rw, rh, topmost=topmost)
                park_host_window(self._window, hwnd, True)
                self._mode = "robot"
                self._pre_minimize_mode = "robot"
                self._eval_js_safe(
                    f"if(window.jini){{"
                    f"if(typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('robot');"
                    f"if(typeof window.jini.startRobotStream==='function') window.jini.startRobotStream({json.dumps(robot_win.url)}, {json.dumps(robot_win.token)}, {rw}, {rh});"
                    f"}}"
                )
            else:
                self._mode = "robot"
                self._pre_minimize_mode = "robot"
                self._eval_js_safe(
                    "if(window.jini && typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('robot');"
                )
            log(f"switched to frameless layered robot mascot mode ({rw}x{rh})")
            return True
        except Exception as e:
            log(f"to_robot_mode error: {e}")
            return False

    def set_robot_region(self, rects, gw=45, gh=55):
        """Legacy region setter; ULW_ALPHA layered sprite handles per-pixel alpha natively."""
        if not self._window or self._mode != "robot":
            return False
        if self._robot_win is not None and self._robot_win.hwnd:
            return True
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                return apply_robot_region_rects(hwnd, rects, int(gw), int(gh))
        except Exception:
            pass
        return False

    def get_cursor_pos_normalized(self):
        """Returns cursor position normalized relative to robot center [-1, 1] for eye look-at."""
        try:
            if self._mode == "robot" and self._robot_win is not None and self._robot_win.hwnd:
                rect = self._robot_win.get_rect()
            else:
                hwnd = self._get_hwnd()
                if not hwnd:
                    return {"nx": 0.0, "ny": 0.0, "inside": False}
                rect = get_window_rect(hwnd)
            if not rect:
                return {"nx": 0.0, "ny": 0.0, "inside": False}
            rx, ry, rw, rh = rect
            cx, cy = get_cursor_pos()
            center_x = rx + rw * 0.5
            center_y = ry + rh * 0.42
            nx = max(-1.0, min(1.0, (cx - center_x) / max(80.0, rw * 1.4)))
            ny = max(-1.0, min(1.0, (cy - center_y) / max(80.0, rh * 1.4)))
            inside = (rx <= cx <= rx + rw) and (ry <= cy <= ry + rh)
            return {"nx": round(nx, 3), "ny": round(ny, 3), "inside": inside}
        except Exception:
            return {"nx": 0.0, "ny": 0.0, "inside": False}

    def to_genie_mode(self):
        """Stops the layered robot sprite and restores the full 3D Genie HUD."""
        if not self._window:
            return False
        try:
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.stopRobotStream==='function') window.jini.stopRobotStream();"
            )
            robot_rect = None
            if self._robot_win is not None:
                try:
                    robot_rect = self._robot_win.get_rect()
                    self._saved_robot_pos = (robot_rect[0], robot_rect[1])
                except Exception:
                    pass
                self._robot_win.hide()

            hwnd = self._get_hwnd()
            scale = get_dpi_scale(hwnd)
            eff_scale = min(scale, 1.35) if scale > 1.0 else 1.0
            wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
            if self._saved_genie_rect and self._saved_genie_rect[2] > 100 and self._saved_genie_rect[3] > 100:
                gx, gy, w, h = self._saved_genie_rect
            else:
                w = min(int(CONFIG["window"]["w"] * eff_scale), wa_w - 40)
                h = min(int(CONFIG["window"]["h"] * eff_scale), wa_h - 40)
                gx = wa_x + wa_w - w - 36
                gy = wa_y + wa_h - h - 16
            if hwnd:
                park_host_window(self._window, hwnd, False)
                target_x = max(wa_x + 10, min(gx, wa_x + wa_w - w - 10))
                target_y = max(wa_y + 10, min(gy, wa_y + wa_h - h - 10))
                topmost = bool(CONFIG.get("always_on_top", True))
                set_window_pos(
                    hwnd, target_x, target_y, w, h, 0x0040,
                    topmost=topmost, shape_mode="expanded"
                )
                try:
                    ctypes.windll.user32.BringWindowToTop(hwnd)
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            self._mode = "expanded"
            self._pre_minimize_mode = "expanded"
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('expanded');"
            )
            log(f"switched to genie mode ({w}x{h})")
            return True
        except Exception as e:
            log(f"to_genie_mode error: {e}")
            return False

    def to_compact_orb(self):
        """Switches the overlay to the floating circular Siri Orb (86x86)."""
        if not self._window:
            return False
        try:
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.stopRobotStream==='function') window.jini.stopRobotStream();"
            )
            if self._robot_win is not None:
                try:
                    robot_rect = self._robot_win.get_rect()
                    self._saved_robot_pos = (robot_rect[0], robot_rect[1])
                except Exception:
                    pass
                self._robot_win.hide()

            hwnd = self._get_hwnd()
            if hwnd:
                if not is_host_parked(hwnd):
                    cur_rect = get_window_rect(hwnd)
                    if cur_rect and cur_rect[2] > 120 and cur_rect[3] > 120:
                        self._saved_genie_rect = cur_rect
                park_host_window(self._window, hwnd, False)
                scale = get_dpi_scale(hwnd)
                eff_scale = min(scale, 1.35) if scale > 1.0 else 1.0
                _, _, base_w, base_h = window_geometry("compact")
                w = max(72, int(round(base_w * eff_scale)))
                h = max(72, int(round(base_h * eff_scale)))
                wa_x, wa_y, wa_w, wa_h = _cursor_working_area()
                margin = int(round(CONFIG.get("compact_window", {}).get("margin", 36) * eff_scale))
                target_x = max(wa_x + 10, wa_x + wa_w - w - margin)
                target_y = max(wa_y + 10, wa_y + wa_h - h - margin)
                topmost = bool(CONFIG.get("always_on_top", True))
                set_window_pos(
                    hwnd, target_x, target_y, w, h, 0x0040,
                    topmost=topmost, shape_mode="compact"
                )
            self._mode = "compact"
            self._pre_minimize_mode = "compact"
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.onModeChanged==='function') window.jini.onModeChanged('compact');"
            )
            log("switched to compact orb mode")
            return True
        except Exception as e:
            log(f"to_compact_orb error: {e}")
            return False

    def hide_mascot(self):
        """Hides/minimizes the floating robot mascot on right click."""
        log("Robot mascot right clicked -> hiding mascot")
        return self.minimize()

    def get_settings(self):
        """Returns structured dictionary of configuration, devices, and engine status."""
        return build_settings_response(
            mode_manager=self._mode_manager,
            list_mics_fn=lambda: list_input_microphones(),
        )

    def get_execution_mode(self) -> str:
        """Return current Skydive computer-use execution mode string."""
        return self._mode_manager.mode.value

    def _sync_hud_mode(self, mode: str, active: bool = False) -> None:
        self._eval_js_safe(
            f"if(window.jini && typeof window.jini.onExecutionModeUpdated==='function') "
            f"window.jini.onExecutionModeUpdated({json.dumps(mode)}, {'true' if active else 'false'});"
        )

    def set_execution_mode(self, mode: str, drive_consent: bool = False) -> dict:
        """Switch execution mode (dry-run | background | drive | guide) safely."""
        try:
            res = apply_mode_transition(
                mode,
                drive_consent=drive_consent,
                mode_manager=self._mode_manager,
                save_config_fn=lambda upd: save_config_file(upd),
                sync_ui_mode_fn=self._sync_hud_mode,
            )
            log(f"execution mode switched -> {res['mode']}")
            return res
        except Exception as e:
            return {"ok": False, "error": str(e), "mode": self.get_execution_mode()}

    def enable_skydive_preset(
        self,
        enable: bool = True,
        confirmed: bool = False,
        confirm_id: str | None = None,
        source: str = "local_hud",
        synthetic: bool = False,
    ) -> dict:
        """Enable or disable full Skydive control preset safely after local opt-in."""
        try:
            res = apply_skydive_preset(
                enable=bool(enable),
                confirmed=bool(confirmed),
                confirm_id=confirm_id,
                source=source,
                synthetic=bool(synthetic),
                mode_manager=self._mode_manager,
                confirm_registry=self._confirm_registry,
                save_config_fn=lambda upd: save_config_file(upd),
                sync_ui_mode_fn=self._sync_hud_mode,
                find_rust_bin_fn=lambda: find_rust_driver_binary(),
                show_confirm_fn=lambda item: self._eval_js_safe(
                    f"if(window.jini && typeof window.jini.showConfirmation==='function') "
                    f"window.jini.showConfirmation({json.dumps(item.confirm_id)}, {json.dumps(item.summary)}, 30);"
                ),
            )
            log(f"skydive preset updated -> ok={res.get('ok')} mode={res.get('mode')}")
            return res
        except Exception as e:
            return {"ok": False, "error": str(e), "mode": self.get_execution_mode()}

    def emergency_stop(self) -> dict:
        """Immediately trigger hardware/software KillSwitch and release all held inputs."""
        self._killswitch.trigger("HUD Stop button clicked")
        if self._session_active is not None:
            try:
                self._session_active.clear()
            except Exception:
                pass
        self._eval_js_safe(
            f"if(window.jini && typeof window.jini.onExecutionModeUpdated==='function') "
            f"window.jini.onExecutionModeUpdated({json.dumps(self.get_execution_mode())}, false);"
        )
        self._eval_js_safe(
            "if(window.jini && typeof window.jini.hideConfirmation==='function') window.jini.hideConfirmation();"
        )
        log("emergency stop triggered via HUD")
        return {"ok": True, "stopped": True, "reason": self._killswitch.reason}

    def get_pending_confirmation(self):
        """Return earliest pending destructive confirmation item for local HUD rendering."""
        pending = self._confirm_registry.list_pending()
        if not pending:
            return None
        first = pending[0]
        return {
            "confirm_id": first.confirm_id,
            "summary": first.summary,
            "tier": first.tier,
            "reason": first.reason,
            "remaining_s": max(0, int(round(first.expires_at - time.monotonic()))),
        }

    def confirm_pending_action(self, confirm_id: str, approved: bool) -> dict:
        """Resolve a pending local confirmation prompt strictly from local HUD interaction."""
        try:
            res = self._confirm_registry.resolve(
                confirm_id,
                bool(approved),
                source="local_hud",
                synthetic=False,
            )
            self._killswitch.mark_confirm_answered()
            self._eval_js_safe(
                "if(window.jini && typeof window.jini.hideConfirmation==='function') window.jini.hideConfirmation();"
            )
            return {"ok": True, "confirm_id": res.confirm_id, "approved": res.approved}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def submit_text_command(self, text: str) -> dict:
        """Route a typed command from the floating command bar to instant/live/queued execution."""
        cleaned = str(text or "").strip()
        if not cleaned:
            return {"ok": False, "error": "empty_command"}
        if callable(self._on_text_command):
            return dict(self._on_text_command(cleaned) or {"ok": True})
        for mod_name in ("jini_assistant", "__main__"):
            mod = sys.modules.get(mod_name)
            fn = getattr(mod, "submit_command_text", None) if mod is not None else None
            if callable(fn):
                return dict(fn(cleaned) or {"ok": True})
        return {"ok": False, "error": "command_handler_unavailable"}

    def get_safety_status(self) -> dict:
        """Report safety harness state for HUD and diagnostics."""
        return {
            "mode": self.get_execution_mode(),
            "drive_consent": self._mode_manager.drive_consent,
            "stopped": self._killswitch.stopped,
            "taken_over": self._killswitch.taken_over,
            "reason": self._killswitch.reason,
            "pending_count": len(self._confirm_registry.list_pending()),
        }

    def _apply_always_on_top(self, on_top: bool):
        if not self._window:
            return
        try:
            target = bool(on_top)
            set_form_topmost(self._window, target)
            if self._robot_win is not None and self._robot_win.hwnd:
                self._robot_win.set_topmost(target)
            hwnd = self._get_hwnd()
            if hwnd and not is_host_parked(hwnd):
                set_window_pos(hwnd, 0, 0, 0, 0, 0x0001 | 0x0002, topmost=target)
        except Exception:
            pass

    def _apply_after_settings_save(self, updates: dict) -> None:
        if "always_on_top" in updates:
            self._apply_always_on_top(bool(updates["always_on_top"]))

        if "robot_scale" in updates and self._mode == "robot":
            need_resize = True
            if self._robot_win is not None and self._robot_win.hwnd:
                try:
                    cur_rect = self._robot_win.get_rect()
                    target_size = self._calc_robot_geometry(self._get_hwnd())
                    if cur_rect and tuple(cur_rect[2:4]) == tuple(target_size):
                        need_resize = False
                except Exception:
                    pass
            if need_resize:
                self.to_robot_mode()

    def save_settings(self, settings_data):
        """Persists settings updates into config.json and API secrets into .env."""
        try:
            res = process_save_settings(
                settings_data,
                mode_manager=self._mode_manager,
                has_hotkey_fn=lambda: has_active_hotkey(),
                reload_hotkey_fn=lambda hk: reload_hotkey(hk),
                save_config_fn=lambda upd: save_config_file(upd),
                save_env_fn=lambda env: save_env_secrets(env),
                sync_ui_mode_fn=self._sync_hud_mode,
                after_save_fn=self._apply_after_settings_save,
            )
            saved_updates = res.pop("_updates", {})
            env_keys = res.pop("_env_keys", [])
            log(
                f"saved settings via bridge: ok={res.get('success')}, "
                f"keys={list(saved_updates.keys())}, secrets={env_keys}"
            )
            return res
        except Exception as e:
            log(f"save_settings error: {e}")
            return {"success": False, "error": str(e)}

    def run_diagnostics(self):
        """Runs quick health check on Mic, Brain, Driver, Live Pipeline, and Grounder."""
        return build_diagnostics_payload(
            mode_manager=self._mode_manager,
            list_mics_fn=lambda: list_input_microphones(),
            resolve_mic_fn=lambda name: resolve_microphone_index(name),
            has_hotkey_fn=lambda: has_active_hotkey(),
            find_rust_bin_fn=lambda: find_rust_driver_binary(),
            probe_capture_excl_fn=lambda: probe_capture_exclusion(),
        )
