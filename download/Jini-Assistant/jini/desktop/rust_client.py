"""IPC client managing native Rust `jinni-driver.exe` over authenticated loopback WebSocket."""

from __future__ import annotations

import io
import json
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from jini.core.logging_setup import log
from jini.desktop.commands import Command, parse_command
from jini.desktop.driver_base import (
    CommandResult,
    DesktopDriver,
    DisplayInfo,
    DriverCapabilities,
    OverlayShape,
    WindowInfo,
)
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.frame_ring import Frame
from jini.desktop.protocol import (
    compute_owner_proof,
    make_envelope,
    parse_envelope,
    unpack_media_frame,
    verify_owner_proof,
)
from jini.safety.modes import ExecutionMode

try:
    from PIL import Image
except Exception:
    Image = None

try:
    from websockets.sync.client import connect as ws_connect
except Exception:
    ws_connect = None

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def find_rust_driver_binary() -> Optional[str]:
    """Locate compiled native `jinni-driver.exe` (release first, then debug)."""
    env_bin = os.environ.get("JINNI_DRIVER_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin):
        return env_bin
    for rel in (
        os.path.join("native", "jinni-driver", "target", "release", "jinni-driver.exe"),
        os.path.join("native", "jinni-driver", "target", "debug", "jinni-driver.exe"),
    ):
        cand = os.path.join(_REPO_ROOT, rel)
        if os.path.isfile(cand):
            return cand
    return None


def find_fixture_binary() -> Optional[str]:
    """Locate compiled offline Win32 test window `jinni-fixture.exe`."""
    for rel in (
        os.path.join("native", "jinni-driver", "target", "release", "jinni-fixture.exe"),
        os.path.join("native", "jinni-driver", "target", "debug", "jinni-fixture.exe"),
    ):
        cand = os.path.join(_REPO_ROOT, rel)
        if os.path.isfile(cand):
            return cand
    return None


class RustDesktopDriver(DesktopDriver):
    """Native Rust DesktopDriver client (`WGC`, `CUIAutomation`, `SendInput`/`PostMessageW`, `tiny-skia`)."""

    def __init__(
        self,
        *,
        binary_path: Optional[str] = None,
        port: int = 0,
        request_timeout_s: float = 12.0,
        auto_fallback: bool = True,
        enable_hooks: bool = True,
        target_app: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._binary_path = binary_path if binary_path is not None else find_rust_driver_binary()
        self._requested_port = int(port)
        self._timeout_s = float(request_timeout_s)
        self._auto_fallback = bool(auto_fallback)
        self._enable_hooks = bool(enable_hooks)
        self._default_target_app = target_app
        self._proc: Optional[subprocess.Popen] = None
        self._ws = None
        self._token: str = ""
        self._send_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: Dict[str, queue.Queue] = {}
        self._media_queue: queue.Queue = queue.Queue(maxsize=16)
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_flag = threading.Event()
        self._caps: Optional[DriverCapabilities] = None
        self._fallback: Optional[DesktopDriver] = None
        self._started = False
        self._ax_cache: Optional[Tuple[Optional[str], float, AxElementTable]] = None
        self._ax_cache_ttl_s = 0.15

    def _use_fallback(self, reason: str) -> bool:
        if not self._auto_fallback:
            log(f"rust driver unavailable ({reason}); auto_fallback=False")
            return False
        from jini.desktop.python_driver import PythonDesktopDriver

        if self._fallback is None:
            log(f"rust driver unavailable ({reason}); falling back to PythonDesktopDriver")
            self._fallback = PythonDesktopDriver(enable_hooks=self._enable_hooks)
            for cb in list(self._hook_callbacks):
                self._fallback.subscribe_hooks(cb)
        return self._fallback.start()

    def subscribe_hooks(self, callback) -> None:
        super().subscribe_hooks(callback)
        if self._fallback is not None:
            self._fallback.subscribe_hooks(callback)

    def start(self) -> bool:
        if self._started:
            return True
        if self._fallback is not None:
            return self._fallback.start()
        if not self._binary_path or not os.path.isfile(self._binary_path):
            return self._use_fallback("binary not found")
        if ws_connect is None:
            return self._use_fallback("websockets.sync.client unavailable")

        self._stop_flag.clear()
        self._token = secrets.token_hex(32)
        env = dict(os.environ)
        env["JINNI_DRIVER_TOKEN"] = self._token

        try:
            self._proc = subprocess.Popen(
                [
                    self._binary_path,
                    "--port",
                    str(self._requested_port),
                    "--parent-pid",
                    str(os.getpid()),
                    "--token-env",
                    "JINNI_DRIVER_TOKEN",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                env=env,
            )
            assert self._proc.stdout is not None
            listen_line = self._proc.stdout.readline()
            if not listen_line:
                self._cleanup_process()
                return self._use_fallback("driver exited before emitting listening port")
            info = json.loads(listen_line)
            bound_port = int(info["port"])

            self._ws = ws_connect(
                f"ws://127.0.0.1:{bound_port}/v1/driver",
                open_timeout=5.0,
                close_timeout=2.0,
                max_size=32 << 20,
            )
            try:
                sock = getattr(self._ws, "socket", None)
                if sock is not None:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                daemon=True,
                name="JinniRustDriverReader",
            )
            self._reader_thread.start()

            owner_nonce = secrets.token_hex(16)
            proof = compute_owner_proof(self._token, owner_nonce)
            resp = self._rpc(
                "session.init",
                {"owner_nonce": owner_nonce, "owner_proof": proof},
            )
            if resp.get("type") != "session.ready":
                self.stop()
                return self._use_fallback(f"unexpected handshake reply: {resp.get('type')}")

            data = resp.get("data") or {}
            d_nonce = str(data.get("driver_nonce") or "")
            d_proof = str(data.get("driver_proof") or "")
            if not verify_owner_proof(self._token, d_nonce, d_proof):
                self.stop()
                return self._use_fallback("invalid driver_proof HMAC")

            caps = data.get("capabilities") or {}
            self._caps = DriverCapabilities(
                backend=str(caps.get("backend") or "rust"),
                capture_api=str(caps.get("capture_api") or "wgc-d3d11"),
                wda_excluded=bool(caps.get("wda_excluded", True)),
                uia_available=bool(caps.get("uia_available", True)),
                hooks_available=bool(caps.get("hooks_available", False)),
                private_mode=bool(caps.get("private_mode", True)),
                background_mode=bool(caps.get("background_mode", True)),
            )
            self._started = True
            return True
        except Exception as exc:
            self.stop()
            return self._use_fallback(exc.__class__.__name__)

    def _cleanup_process(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def stop(self) -> None:
        if self._fallback is not None:
            self._fallback.stop()
            self._started = False
            return
        self._stop_flag.set()
        if self._ws is not None:
            try:
                env = make_envelope("driver.shutdown", {})
                with self._send_lock:
                    self._ws.send(json.dumps(env))
            except Exception:
                pass
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None
        self._cleanup_process()
        self._started = False

    def _reader_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        while not self._stop_flag.is_set():
            try:
                raw = ws.recv(timeout=0.5)
            except TimeoutError:
                continue
            except Exception:
                break
            if isinstance(raw, (bytes, bytearray)):
                try:
                    unpacked = unpack_media_frame(raw)
                    if self._media_queue.full():
                        try:
                            self._media_queue.get_nowait()
                        except queue.Empty:
                            pass
                    self._media_queue.put_nowait(unpacked)
                except Exception:
                    pass
                continue
            try:
                env = parse_envelope(raw)
            except Exception:
                continue
            if env.get("type") == "hook.event":
                self._emit_hook(dict(env.get("data") or {}))
                continue
            msg_id = str(env.get("id") or "")
            with self._pending_lock:
                q = self._pending.pop(msg_id, None)
            if q is not None:
                q.put(env)

        # Unblock any waiting callers on disconnect
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for q in pending:
            q.put(RuntimeError("Rust driver disconnected"))

    def _rpc(self, msg_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
        if self._ws is None:
            raise RuntimeError("Rust driver not connected")
        env = make_envelope(msg_type, data)
        req_id = env["id"]
        wait_q: queue.Queue = queue.Queue(maxsize=1)
        with self._pending_lock:
            self._pending[req_id] = wait_q
        try:
            with self._send_lock:
                self._ws.send(json.dumps(env))
            reply = wait_q.get(timeout=self._timeout_s)
        except Exception:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise
        if isinstance(reply, Exception):
            raise reply
        return reply

    def _ensure_started(self) -> None:
        if not self._started and self._fallback is None:
            if not self.start():
                raise RuntimeError("Failed to start desktop driver")

    def capabilities(self) -> DriverCapabilities:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.capabilities()
        return self._caps or DriverCapabilities("rust", "wgc-d3d11", True, True, False, True, True)

    def displays(self) -> List[DisplayInfo]:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.displays()
        resp = self._rpc("ax.refresh", {"op": "displays"})
        out: List[DisplayInfo] = []
        for item in (resp.get("data") or {}).get("displays") or []:
            b = item.get("bounds") or [0, 0, 1920, 1080]
            out.append(
                DisplayInfo(
                    id=str(item.get("id") or "DISPLAY"),
                    bounds=(int(b[0]), int(b[1]), int(b[2]), int(b[3])),
                    scale_factor=float(item.get("scale") or 1.0),
                    primary=bool(item.get("primary", False)),
                )
            )
        return out

    def list_windows(self) -> List[WindowInfo]:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.list_windows()
        resp = self._rpc("ax.refresh", {"op": "windows"})
        out: List[WindowInfo] = []
        for w in (resp.get("data") or {}).get("windows") or []:
            b = w.get("bounds") or [0, 0, 0, 0]
            out.append(
                WindowInfo(
                    hwnd=int(w.get("hwnd") or 0),
                    pid=int(w.get("pid") or 0),
                    title=str(w.get("title") or ""),
                    process_name=str(w.get("process_name") or ""),
                    bounds=(int(b[0]), int(b[1]), int(b[2]), int(b[3])),
                )
            )
        return out

    def active_window(self) -> Optional[WindowInfo]:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.active_window()
        resp = self._rpc("ax.refresh", {"op": "active_window"})
        d = resp.get("data") or {}
        title = str(d.get("active_window_title") or "")
        pid = int(d.get("active_window_pid") or 0)
        hwnd = int(d.get("hwnd") or 0)
        pname = str(d.get("process_name") or "")
        if not title and not pid:
            return None
        return WindowInfo(hwnd=hwnd, pid=pid, title=title, process_name=pname)

    def cursor_pos(self) -> Tuple[float, float]:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.cursor_pos()
        resp = self._rpc("cursor.get", {})
        norm = (resp.get("data") or {}).get("norm")
        if isinstance(norm, (list, tuple)) and len(norm) == 2:
            return (float(norm[0]), float(norm[1]))
        return (0.5, 0.5)

    def focus_window(self, title_substr: str) -> bool:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.focus_window(title_substr)
        resp = self._rpc("ax.refresh", {"op": "focus_window", "title": title_substr})
        return bool((resp.get("data") or {}).get("ok", False))

    def capture_snapshot(
        self,
        *,
        capture_scope: str = "screen",
        target_app: Optional[str] = None,
        exclude_hwnds: Sequence[int] = (),
    ) -> Frame:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.capture_snapshot(
                capture_scope=capture_scope,
                target_app=target_app,
                exclude_hwnds=exclude_hwnds,
            )
        with self._send_lock:
            while not self._media_queue.empty():
                try:
                    self._media_queue.get_nowait()
                except queue.Empty:
                    break
        priv = (capture_scope or "screen").strip().lower() == "private"
        eff_target = target_app or self._default_target_app
        resp = self._rpc(
            "capture.snapshot",
            {"target_app": eff_target, "private_mode": priv, "quality": 0.72},
        )
        if resp.get("type") == "error":
            err = resp.get("data") or {}
            raise RuntimeError(f"{err.get('error_code', 'error')}: {err.get('message', '')}")
        meta = resp.get("data") or {}
        _kind, m_ts, _seq, jpeg_bytes = self._media_queue.get(timeout=self._timeout_s)
        img = None
        if Image is not None and jpeg_bytes:
            try:
                # Pillow lazy-parses JPEG headers (~0.1ms) so ROI crop/diff work cleanly on demand
                img = Image.open(io.BytesIO(jpeg_bytes))
            except Exception:
                img = None
        raw_dirty = meta.get("dirty_box")
        dirty_tuple = None
        if isinstance(raw_dirty, (list, tuple)) and len(raw_dirty) == 4:
            x, y, w, h = (int(raw_dirty[0]), int(raw_dirty[1]), int(raw_dirty[2]), int(raw_dirty[3]))
            dirty_tuple = (x, y, x + max(1, w), y + max(1, h))
        return self.frame_ring.push(
            ts=m_ts or time.time(),
            width=int(meta.get("width") or 1),
            height=int(meta.get("height") or 1),
            scale=float(meta.get("scale") or 1.0),
            jpeg_bytes=jpeg_bytes,
            image=img,
            active_window_title=str(meta.get("active_window_title") or ""),
            active_window_pid=int(meta.get("active_window_pid") or 0),
            digest=str(meta.get("digest") or ""),
            dirty_box=dirty_tuple,
        )

    def read_ax_tree(self, target_app: Optional[str] = None, *, force_refresh: bool = False) -> AxElementTable:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.read_ax_tree(target_app=target_app)
        eff_target = target_app or self._default_target_app
        now = time.monotonic()
        if not force_refresh and self._ax_cache is not None:
            cached_target, cached_ts, cached_table = self._ax_cache
            if cached_target == eff_target and (now - cached_ts) < self._ax_cache_ttl_s:
                return cached_table
        resp = self._rpc("ax.refresh", {"op": "tree", "target_app": eff_target})
        if resp.get("type") == "error":
            err = resp.get("data") or {}
            raise RuntimeError(f"{err.get('error_code', 'error')}: {err.get('message', '')}")
        raw_els = (resp.get("data") or {}).get("elements") or []
        els: List[AxElement] = []
        for item in raw_els:
            b = item.get("bounds") or [0, 0, 0, 0]
            els.append(
                AxElement(
                    index=int(item.get("index") or 0),
                    role=str(item.get("role") or "group"),
                    name=str(item.get("name") or ""),
                    automation_id=str(item.get("automation_id") or ""),
                    rect=(int(b[0]), int(b[1]), int(b[2]), int(b[3])),
                    enabled=bool(item.get("enabled", True)),
                    is_password=bool(item.get("is_password", False)),
                    in_dialog=bool(item.get("in_dialog", False)),
                    hwnd=int(item.get("hwnd") or 0),
                    patterns=tuple(str(p) for p in (item.get("patterns") or ())),
                    value=str(item["value"]) if item.get("value") else None,
                    has_focus=bool(item.get("has_focus", False)),
                )
            )
        table = AxElementTable(els)
        self._ax_cache = (eff_target, time.monotonic(), table)
        return table

    def execute(
        self,
        command: Command | Dict[str, Any] | str,
        *,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        target_el: Optional[AxElement] = None,
        ax_table: Optional[AxElementTable] = None,
        target_app: Optional[str] = None,
    ) -> CommandResult:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.execute(
                command,
                mode=mode,
                target_el=target_el,
                ax_table=ax_table,
                target_app=target_app,
            )

        t0 = time.perf_counter()
        cmd = parse_command(command)
        if mode == ExecutionMode.GUIDE and cmd.mutating:
            return CommandResult(ok=False, via="guide-refused", error_code="bad_command", message="Guide mode never acts")
        if target_el is not None and target_el.is_password:
            return CommandResult(ok=False, via="blocked", error_code="password_protected", message="Password field blocked")
        if target_el is not None and ax_table is not None:
            ok_live, reason = ax_table.verify_still_valid(target_el)
            if not ok_live:
                return CommandResult(ok=False, via="blocked", error_code=reason, message=f"Element check failed: {reason}")
        if mode == ExecutionMode.DRY_RUN:
            return CommandResult(ok=True, via="dry-run", elapsed_ms=(time.perf_counter() - t0) * 1000.0)
        if mode == ExecutionMode.GUIDE and not cmd.mutating:
            return CommandResult(ok=True, via="overlay", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        if cmd.verb == "wait":
            time.sleep(float(cmd.args.get("ms", 100)) / 1000.0)
            return CommandResult(ok=True, via="noop", elapsed_ms=(time.perf_counter() - t0) * 1000.0)

        resp = self._rpc(
            "command.exec",
            {
                "verb": cmd.verb,
                "args": dict(cmd.args),
                "mode": mode.value,
                "target_app": target_app or self._default_target_app,
            },
        )
        if cmd.mutating:
            self._ax_cache = None
        d = resp.get("data") or {}
        return CommandResult(
            ok=bool(d.get("ok", False)),
            via=str(d.get("via") or ""),
            elapsed_ms=float(d.get("elapsed_ms") or ((time.perf_counter() - t0) * 1000.0)),
            error_code=str(d.get("error_code") or ""),
            message=str(d.get("detail") or ""),
        )

    def draw_overlay(self, shapes: Sequence[OverlayShape]) -> bool:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.draw_overlay(shapes)
        payload = [
            {
                "kind": s.kind,
                "rect": list(s.bounds) if s.bounds is not None else None,
                "point": list(s.point) if s.point is not None else None,
                "to_point": list(s.end_point) if s.end_point is not None else None,
                "radius": float(s.radius),
                "text": s.text,
                "color": s.color,
            }
            for s in shapes
        ]
        resp = self._rpc("overlay.draw", {"shapes": payload})
        return bool((resp.get("data") or {}).get("ok", False))

    def clear_overlay(self) -> bool:
        self._ensure_started()
        if self._fallback is not None:
            return self._fallback.clear_overlay()
        resp = self._rpc("overlay.clear", {})
        return bool((resp.get("data") or {}).get("ok", False))

    def release_all(self) -> None:
        if self._fallback is not None:
            self._fallback.release_all()
            return
        if self._ws is None:
            return
        try:
            self._rpc("input.release_all", {})
        except Exception:
            pass


def create_desktop_driver(*, prefer_native: bool = True, enable_hooks: bool = True) -> DesktopDriver:
    """Create native RustDesktopDriver when compiled binary starts cleanly, else PythonDesktopDriver."""
    from jini.desktop.python_driver import PythonDesktopDriver

    if prefer_native and os.environ.get("JINNI_FORCE_PYTHON_DRIVER", "") != "1":
        bin_path = find_rust_driver_binary()
        if bin_path is not None and ws_connect is not None:
            drv = RustDesktopDriver(binary_path=bin_path, auto_fallback=True, enable_hooks=enable_hooks)
            if drv.start():
                return drv
    return PythonDesktopDriver(enable_hooks=enable_hooks)
