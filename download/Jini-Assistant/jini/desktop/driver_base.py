"""Abstract DesktopDriver contract and deterministic FakeDesktopDriver for offline tests."""

from __future__ import annotations

import io
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from jini.desktop.commands import Command, parse_command
from jini.desktop.elements import AxElement, AxElementTable
from jini.desktop.frame_ring import Frame, FrameRing
from jini.safety.modes import ExecutionMode

try:
    from PIL import Image
except Exception:
    Image = None


@dataclass(frozen=True)
class DisplayInfo:
    id: str
    bounds: Tuple[int, int, int, int]  # (x, y, w, h) physical pixels
    scale_factor: float = 1.0
    primary: bool = False


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    process_name: str = ""
    bounds: Tuple[int, int, int, int] = (0, 0, 0, 0)


@dataclass(frozen=True)
class OverlayShape:
    kind: str  # "circle" | "box" | "arrow" | "step" | "label" | "cursor" | "ripple" | "drag" | "scroll" | "typing" | "keycap" | "clear"
    bounds: Optional[Tuple[int, int, int, int]] = None
    point: Optional[Tuple[int, int]] = None
    end_point: Optional[Tuple[int, int]] = None
    radius: int = 24
    text: str = ""
    step_num: int = 0
    color: str = "#00f0ff"


@dataclass(frozen=True)
class DriverCapabilities:
    backend: str
    capture_api: str
    wda_excluded: bool
    uia_available: bool
    hooks_available: bool
    private_mode: bool = False
    background_mode: bool = True


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    via: str
    elapsed_ms: float = 0.0
    error_code: str = ""
    message: str = ""
    active_window: Optional[WindowInfo] = None


class DesktopDriver(ABC):
    """Swappable desktop driver interface implemented by PythonDesktopDriver and RustDriverClient."""

    def __init__(self) -> None:
        self.frame_ring = FrameRing(maxlen=8)
        self._hook_callbacks: List[Callable[[Dict[str, Any]], None]] = []

    def subscribe_hooks(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        if callback not in self._hook_callbacks:
            self._hook_callbacks.append(callback)

    def _emit_hook(self, event: Dict[str, Any]) -> None:
        for cb in list(self._hook_callbacks):
            try:
                cb(event)
            except Exception:
                pass

    @abstractmethod
    def start(self) -> bool:
        """Initialize driver resources and start input monitors if supported."""

    @abstractmethod
    def stop(self) -> None:
        """Release all held inputs and cleanly stop hooks/threads."""

    @abstractmethod
    def capabilities(self) -> DriverCapabilities:
        """Report driver backend capabilities."""

    @abstractmethod
    def displays(self) -> List[DisplayInfo]:
        """Enumerate physical monitor bounds and DPI scale factors."""

    @abstractmethod
    def active_window(self) -> Optional[WindowInfo]:
        """Return currently focused top-level window info."""

    @abstractmethod
    def list_windows(self) -> List[WindowInfo]:
        """Return visible top-level windows."""

    @abstractmethod
    def focus_window(self, title_substr: str) -> bool:
        """Bring a window matching title_substr to foreground."""

    @abstractmethod
    def capture_snapshot(
        self,
        *,
        capture_scope: str = "screen",
        target_app: Optional[str] = None,
        exclude_hwnds: Sequence[int] = (),
    ) -> Frame:
        """Capture a HUD-excluded desktop or target-app frame into FrameRing."""

    @abstractmethod
    def read_ax_tree(self, target_app: Optional[str] = None) -> AxElementTable:
        """Read cached UIA accessibility elements (with IsPassword stripped)."""

    def cursor_pos(self) -> Tuple[float, float]:
        """Return current OS pointer position in normalized [0..1] virtual-screen coords."""
        return (0.5, 0.5)

    @abstractmethod
    def execute(
        self,
        command: Command | Dict[str, Any] | str,
        *,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        target_el: Optional[AxElement] = None,
        ax_table: Optional[AxElementTable] = None,
        target_app: Optional[str] = None,
    ) -> CommandResult:
        """Execute a validated Command under the requested ExecutionMode."""


def pixel_to_norm(driver: DesktopDriver, px: int, py: int) -> Tuple[float, float]:
    """Convert virtual-desktop physical pixel coordinates to clamped normalized [0.0, 1.0]."""
    displays = driver.displays()
    if displays:
        vx, vy, vw, vh = displays[0].bounds
        for d in displays[1:]:
            dx, dy, dw, dh = d.bounds
            x0, y0 = min(vx, dx), min(vy, dy)
            x1, y1 = max(vx + vw, dx + dw), max(vy + vh, dy + dh)
            vx, vy, vw, vh = x0, y0, max(1, x1 - x0), max(1, y1 - y0)
    else:
        vx, vy, vw, vh = 0, 0, 1920, 1080
    nx = min(1.0, max(0.0, (float(px) - vx) / max(1.0, float(vw - 1))))
    ny = min(1.0, max(0.0, (float(py) - vy) / max(1.0, float(vh - 1))))
    return (nx, ny)

    @abstractmethod
    def draw_overlay(self, shapes: Sequence[OverlayShape]) -> bool:
        """Render click-through overlay shapes."""

    @abstractmethod
    def clear_overlay(self) -> bool:
        """Clear overlay shapes."""

    @abstractmethod
    def release_all(self) -> None:
        """Immediately release any held keys or mouse buttons."""


class FakeDesktopDriver(DesktopDriver):
    """Deterministic in-memory driver for offline unit & integration testing."""

    def __init__(
        self,
        *,
        displays: Optional[List[DisplayInfo]] = None,
        windows: Optional[List[WindowInfo]] = None,
        elements: Optional[List[AxElement]] = None,
    ) -> None:
        super().__init__()
        self._started = False
        self._displays = displays or [
            DisplayInfo(id="FAKE1", bounds=(0, 0, 1920, 1080), scale_factor=1.0, primary=True)
        ]
        self._windows = windows or [
            WindowInfo(hwnd=1001, pid=4242, title="FixtureApp", process_name="fixture.exe", bounds=(100, 100, 800, 600))
        ]
        self._active = self._windows[0] if self._windows else None
        self._elements = elements or [
            AxElement(
                index=1,
                role="field",
                name="Search box",
                automation_id="search_input",
                rect=(200, 200, 240, 32),
                enabled=True,
                is_password=False,
                hwnd=1001,
                patterns=("value", "focus"),
            ),
            AxElement(
                index=2,
                role="button",
                name="Go",
                automation_id="go_btn",
                rect=(450, 200, 80, 32),
                enabled=True,
                is_password=False,
                hwnd=1001,
                patterns=("invoke",),
            ),
        ]
        self.executed: List[Tuple[Command, ExecutionMode]] = []
        self.overlays: List[OverlayShape] = []
        self.released_count = 0
        self._cursor_norm: Tuple[float, float] = (0.5, 0.5)

    def cursor_pos(self) -> Tuple[float, float]:
        return self._cursor_norm

    def start(self) -> bool:
        self._started = True
        return True

    def stop(self) -> None:
        self.release_all()
        self._started = False

    def capabilities(self) -> DriverCapabilities:
        return DriverCapabilities(
            backend="fake",
            capture_api="memory",
            wda_excluded=True,
            uia_available=True,
            hooks_available=True,
            private_mode=True,
            background_mode=True,
        )

    def displays(self) -> List[DisplayInfo]:
        return list(self._displays)

    def active_window(self) -> Optional[WindowInfo]:
        return self._active

    def list_windows(self) -> List[WindowInfo]:
        return list(self._windows)

    def focus_window(self, title_substr: str) -> bool:
        q = (title_substr or "").strip().lower()
        if not q:
            return False
        for win in self._windows:
            if q in win.title.lower():
                self._active = win
                return True
        return False

    def capture_snapshot(
        self,
        *,
        capture_scope: str = "screen",
        target_app: Optional[str] = None,
        exclude_hwnds: Sequence[int] = (),
    ) -> Frame:
        w, h = 640, 360
        pil_img = None
        if Image is not None:
            pil_img = Image.new("RGB", (w, h), color=(18, 24, 38))
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=75)
            jpg = buf.getvalue()
        else:
            jpg = b"\xff\xd8\xff\xe0FAKEJPEG\xff\xd9"
        return self.frame_ring.push(
            ts=time.monotonic(),
            width=w,
            height=h,
            scale=1.0,
            jpeg_bytes=jpg,
            image=pil_img,
            active_window_title=self._active.title if self._active else "",
            active_window_pid=self._active.pid if self._active else 0,
        )

    def read_ax_tree(self, target_app: Optional[str] = None) -> AxElementTable:
        return AxElementTable(self._elements)

    def execute(
        self,
        command: Command | Dict[str, Any] | str,
        *,
        mode: ExecutionMode = ExecutionMode.BACKGROUND,
        target_el: Optional[AxElement] = None,
        ax_table: Optional[AxElementTable] = None,
        target_app: Optional[str] = None,
    ) -> CommandResult:
        cmd = parse_command(command)
        if mode == ExecutionMode.GUIDE and cmd.mutating:
            return CommandResult(ok=False, via="guide-refused", error_code="bad_command", message="Guide never acts")
        if target_el is not None and target_el.is_password:
            return CommandResult(ok=False, via="blocked", error_code="password_protected", message="Password field protected")

        self.executed.append((cmd, mode))
        if mode not in (ExecutionMode.DRY_RUN, ExecutionMode.GUIDE):
            tgt = cmd.args.get("to_target") if cmd.verb == "drag" else cmd.args.get("target")
            if isinstance(tgt, dict):
                if "norm" in tgt:
                    nx, ny = tgt["norm"]
                    self._cursor_norm = (float(nx), float(ny))
                elif "rel" in tgt and self._displays:
                    dx, dy = tgt["rel"]
                    vw, vh = max(1, self._displays[0].bounds[2]), max(1, self._displays[0].bounds[3])
                    self._cursor_norm = (
                        min(1.0, max(0.0, self._cursor_norm[0] + float(dx) / float(vw))),
                        min(1.0, max(0.0, self._cursor_norm[1] + float(dy) / float(vh))),
                    )
        if mode == ExecutionMode.DRY_RUN:
            return CommandResult(ok=True, via="dry-run", elapsed_ms=0.2, active_window=self._active)
        if mode == ExecutionMode.GUIDE:
            return CommandResult(ok=True, via="overlay", elapsed_ms=0.2, active_window=self._active)
        via = "ax-press" if (mode == ExecutionMode.BACKGROUND and cmd.verb.startswith("el_")) else "hid-events"
        return CommandResult(ok=True, via=via, elapsed_ms=0.5, active_window=self._active)

    def draw_overlay(self, shapes: Sequence[OverlayShape]) -> bool:
        self.overlays.extend(shapes)
        return True

    def clear_overlay(self) -> bool:
        self.overlays.clear()
        return True

    def release_all(self) -> None:
        self.released_count += 1
