"""Window reuse, Chrome site-tab reuse, foreground verification, and graceful Win32 window control."""

from __future__ import annotations

import ctypes
import re
import sys
import time
from ctypes import wintypes
from typing import Any, Callable, Dict, Optional, Sequence, Tuple
from urllib.parse import urlparse

from jini.desktop.driver_base import DesktopDriver, WindowInfo

WM_SYSCOMMAND = 0x0112
SC_CLOSE = 0xF060
SW_MAXIMIZE = 3
SW_MINIMIZE = 6
SW_RESTORE = 9
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

WINDOW_OPERATIONS = frozenset(
    {
        "close_window",
        "minimize_window",
        "maximize_window",
        "restore_window",
        "snap_left",
        "snap_right",
    }
)

APP_EXES: Dict[str, Tuple[str, ...]] = {
    "chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "brave": ("brave.exe",),
    "firefox": ("firefox.exe",),
    "notepad": ("notepad.exe",),
    "paint": ("mspaint.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "files": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "vscode": ("code.exe", "code - insiders.exe"),
    "word": ("winword.exe",),
    "excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "slack": ("slack.exe",),
    "spotify": ("spotify.exe",),
    "discord": ("discord.exe",),
    "telegram": ("telegram.exe",),
    "whatsapp": ("whatsapp.root.exe", "whatsapp.exe"),
    "teams": ("ms-teams.exe", "teams.exe"),
    "settings": ("systemsettings.exe",),
    "camera": ("windowscamera.exe",),
    "terminal": ("windowsterminal.exe", "wt.exe", "powershell.exe", "pwsh.exe", "cmd.exe"),
    "powershell": ("powershell.exe", "pwsh.exe", "windowsterminal.exe"),
    "cmd": ("cmd.exe", "windowsterminal.exe"),
}

APP_ALIASES: Dict[str, str] = {
    "google chrome": "chrome",
    "ক্রোম": "chrome",
    "গুগল ক্রোম": "chrome",
    "microsoft edge": "edge",
    "এজ": "edge",
    "file explorer": "explorer",
    "files": "explorer",
    "ফাইল এক্সপ্লোরার": "explorer",
    "নোটপ্যাড": "notepad",
    "note pad": "notepad",
    "calc": "calculator",
    "ক্যালকুলেটর": "calculator",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "microsoft word": "word",
    "microsoft excel": "excel",
    "microsoft teams": "teams",
    "সেটিংস": "settings",
    "পেইন্ট": "paint",
    "ব্রেভ": "brave",
    "ফায়ারফক্স": "firefox",
    "ফায়ারফক্স": "firefox",
    "স্পটিফাই": "spotify",
    "হোয়াটসঅ্যাপ": "whatsapp",
    "হোয়াটসঅ্যাপ": "whatsapp",
    "ইউটিউব": "youtube",
    "ক্লাসরুম": "google classroom",
    "গুগল ক্লাসরুম": "google classroom",
    "classroom": "google classroom",
}

_UWP_HOSTS = frozenset({"applicationframehost.exe", "explorer.exe"})
_UWP_TITLE_PATTERNS: Dict[str, re.Pattern[str]] = {
    "calculator": re.compile(r"^(?:calculator|ক্যালকুলেটর)$", re.IGNORECASE),
    "settings": re.compile(r"^settings$", re.IGNORECASE),
    "camera": re.compile(r"^camera$", re.IGNORECASE),
    "whatsapp": re.compile(r"^whatsapp$", re.IGNORECASE),
    "teams": re.compile(r"teams", re.IGNORECASE),
}
_BROWSER_EXES = frozenset({"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "vivaldi.exe", "opera.exe"})
_SITE_TAB_ENDINGS: Dict[str, re.Pattern[str]] = {
    "www.youtube.com": re.compile(r"(?:^|\s[-–—]\s)youtube$|^youtube$", re.IGNORECASE),
    "youtube.com": re.compile(r"(?:^|\s[-–—]\s)youtube$|^youtube$", re.IGNORECASE),
    "www.google.com": re.compile(r"(?:^|\s[-–—]\s)google search$|^google$", re.IGNORECASE),
    "google.com": re.compile(r"(?:^|\s[-–—]\s)google search$|^google$", re.IGNORECASE),
    "classroom.google.com": re.compile(r"(?:google\s+)?classroom|^home$|^to-?do$", re.IGNORECASE),
    "mail.google.com": re.compile(r"gmail|inbox", re.IGNORECASE),
    "www.daraz.com.bd": re.compile(r"daraz", re.IGNORECASE),
    "daraz.com.bd": re.compile(r"daraz", re.IGNORECASE),
    "www.startech.com.bd": re.compile(r"star\s*tech", re.IGNORECASE),
    "startech.com.bd": re.compile(r"star\s*tech", re.IGNORECASE),
    "www.ryans.com": re.compile(r"ryans", re.IGNORECASE),
    "ryans.com": re.compile(r"ryans", re.IGNORECASE),
    "www.pickaboo.com": re.compile(r"pickaboo", re.IGNORECASE),
    "pickaboo.com": re.compile(r"pickaboo", re.IGNORECASE),
    "www.amazon.com": re.compile(r"amazon", re.IGNORECASE),
    "amazon.com": re.compile(r"amazon", re.IGNORECASE),
    "www.facebook.com": re.compile(r"facebook", re.IGNORECASE),
    "facebook.com": re.compile(r"facebook", re.IGNORECASE),
    "www.instagram.com": re.compile(r"instagram", re.IGNORECASE),
    "instagram.com": re.compile(r"instagram", re.IGNORECASE),
    "www.linkedin.com": re.compile(r"linkedin", re.IGNORECASE),
    "linkedin.com": re.compile(r"linkedin", re.IGNORECASE),
    "www.reddit.com": re.compile(r"reddit", re.IGNORECASE),
    "x.com": re.compile(r"(?:^|\s[-–—]\s)(?:x|twitter)$| / x$", re.IGNORECASE),
    "www.messenger.com": re.compile(r"messenger", re.IGNORECASE),
}
_BROWSER_SUFFIX_RE = re.compile(
    r"\s[-–—]\s(?:google chrome|microsoft\s*edge|brave|mozilla firefox|opera|vivaldi)$",
    re.IGNORECASE,
)


def canonical_app_name(raw: str) -> str:
    """Map EN/BN app aliases onto canonical lowercase key."""
    norm = " ".join(str(raw or "").strip().lower().split())
    norm = re.sub(r"\.(?:exe|app)$", "", norm)
    return APP_ALIASES.get(norm, norm)


def _win_proc(win: WindowInfo) -> str:
    return str(getattr(win, "process_name", "") or "").strip().lower()


def _strip_browser_suffix(title: str) -> str:
    return _BROWSER_SUFFIX_RE.sub("", str(title or "").strip()).strip()


def _window_class_name(win: WindowInfo) -> str:
    cls = str(getattr(win, "class_name", "") or "")
    if cls:
        return cls
    if sys.platform != "win32" or not win.hwnd:
        return ""
    try:
        u32 = ctypes.windll.user32
        u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetClassNameW.restype = ctypes.c_int
        buf = ctypes.create_unicode_buffer(128)
        n = u32.GetClassNameW(wintypes.HWND(win.hwnd), buf, 128)
        return buf.value if n > 0 else ""
    except Exception:
        return ""


def find_app_window(windows: Sequence[WindowInfo], app_name: str) -> Optional[WindowInfo]:
    """Return top-most matching open window (incl. minimized & UWP hosts) for `app_name`."""
    canon = canonical_app_name(app_name)
    exes = APP_EXES.get(canon)
    if not exes:
        return None
    title_pat = _UWP_TITLE_PATTERNS.get(canon)
    direct_exes = tuple(e for e in exes if e not in _UWP_HOSTS)
    for win in windows:
        proc = _win_proc(win)
        title = str(win.title or "").strip()
        if canon in ("explorer", "files") and proc == "explorer.exe":
            cls = _window_class_name(win)
            if cls in ("CabinetWClass", "ExploreWClass"):
                return win
            if not cls and title and title.lower() not in ("program manager", "taskbar"):
                return win
            continue
        if direct_exes and proc in direct_exes:
            return win
        if title_pat is not None and proc == "applicationframehost.exe" and title_pat.match(title):
            return win
    return None


def find_site_window(windows: Sequence[WindowInfo], url: str) -> Optional[WindowInfo]:
    """Find an already-open browser tab or standalone PWA window matching `url`'s site."""
    try:
        host = (urlparse(str(url or "")).hostname or "").lower()
    except Exception:
        return None
    ending = _SITE_TAB_ENDINGS.get(host)
    if ending is None:
        return None
    for win in windows:
        if _win_proc(win) not in _BROWSER_EXES:
            continue
        tab = _strip_browser_suffix(win.title)
        if ending.search(tab):
            return win
    return None


def is_browser_window(win: Optional[WindowInfo]) -> bool:
    return win is not None and _win_proc(win) in _BROWSER_EXES


def format_open_windows_for_prompt(windows: Sequence[WindowInfo], max_items: int = 10) -> str:
    """Compact front-first open-windows context block (untrusted labels)."""
    lines: list[str] = []
    for win in list(windows or ()):
        title = " ".join(str(win.title or "").split())[:90]
        if not title:
            continue
        proc = _win_proc(win) or "app"
        lines.append(f"{len(lines) + 1}. {proc}: {title}")
        if len(lines) >= max_items:
            break
    if not lines:
        return ""
    return "Open windows (front first, untrusted labels):\n" + "\n".join(lines)


def verify_app_opened(
    app_name: str,
    driver: DesktopDriver,
    *,
    before_proc: str = "",
    exclude_hwnds: Sequence[int] = (),
    timeout_s: float = 2.5,
    interval_s: float = 0.15,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> Optional[Dict[str, Any]]:
    """Poll active foreground app after launch; returns None if unknown, or `{ok, found}`."""
    canon = canonical_app_name(app_name)
    want_exes = APP_EXES.get(canon)
    if not want_exes:
        return None
    deadline = clock_fn() + max(0.05, float(timeout_s))
    prev = str(before_proc or "").strip().lower()
    excl = set(int(h) for h in exclude_hwnds if h)
    last_wrong: Optional[str] = None
    title_pat = _UWP_TITLE_PATTERNS.get(canon)

    while True:
        try:
            active = driver.active_window()
        except Exception:
            active = None
        if active is not None and active.hwnd not in excl:
            proc = _win_proc(active)
            title = str(active.title or "").strip()
            if proc in want_exes and (proc != "applicationframehost.exe" or (title_pat and title_pat.match(title))):
                return {"ok": True, "found": proc, "title": title}
            if proc and proc != prev and proc not in _UWP_HOSTS:
                last_wrong = title or proc
        if clock_fn() >= deadline:
            break
        sleep_fn(max(0.01, float(interval_s)))

    if last_wrong:
        return {"ok": False, "found": last_wrong}
    return None


def compute_snap_rect(op: str, work_area: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    """Return `(x, y, width, height)` for `snap_left` or `snap_right` within work area."""
    wx, wy, ww, wh = (int(v) for v in work_area)
    half = max(100, ww // 2)
    if op == "snap_left":
        return wx, wy, half, max(100, wh)
    if op == "snap_right":
        return wx + half, wy, max(100, ww - half), max(100, wh)
    return wx, wy, max(100, ww), max(100, wh)


def _default_work_area() -> Tuple[int, int, int, int]:
    if sys.platform != "win32":
        return 0, 0, 1920, 1080
    rect = wintypes.RECT()
    ok = ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
    if ok:
        return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    return 0, 0, int(ctypes.windll.user32.GetSystemMetrics(0)), int(ctypes.windll.user32.GetSystemMetrics(1))


class _Win32Ops:
    """Thin 64-bit-safe Win32 wrapper for window lifecycle ops."""

    def __init__(self) -> None:
        u32 = ctypes.windll.user32
        u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.PostMessageW.restype = wintypes.BOOL
        u32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.ShowWindowAsync.restype = wintypes.BOOL
        u32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        u32.SetWindowPos.restype = wintypes.BOOL
        u32.IsWindow.argtypes = [wintypes.HWND]
        u32.IsWindow.restype = wintypes.BOOL
        u32.IsIconic.argtypes = [wintypes.HWND]
        u32.IsIconic.restype = wintypes.BOOL
        u32.IsZoomed.argtypes = [wintypes.HWND]
        u32.IsZoomed.restype = wintypes.BOOL
        u32.SetForegroundWindow.argtypes = [wintypes.HWND]
        u32.SetForegroundWindow.restype = wintypes.BOOL
        self._u32 = u32

    def post_close(self, hwnd: int) -> bool:
        return bool(self._u32.PostMessageW(wintypes.HWND(hwnd), WM_SYSCOMMAND, SC_CLOSE, 0))

    def show(self, hwnd: int, cmd: int) -> bool:
        return bool(self._u32.ShowWindowAsync(wintypes.HWND(hwnd), int(cmd)))

    def set_pos(self, hwnd: int, x: int, y: int, w: int, h: int) -> bool:
        return bool(
            self._u32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(0),
                int(x),
                int(y),
                int(w),
                int(h),
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        )

    def focus(self, hwnd: int) -> bool:
        if self._u32.IsIconic(wintypes.HWND(hwnd)):
            self._u32.ShowWindowAsync(wintypes.HWND(hwnd), SW_RESTORE)
        return bool(self._u32.SetForegroundWindow(wintypes.HWND(hwnd)))

    def is_window(self, hwnd: int) -> bool:
        return bool(self._u32.IsWindow(wintypes.HWND(hwnd)))

    def is_iconic(self, hwnd: int) -> bool:
        return bool(self._u32.IsIconic(wintypes.HWND(hwnd)))

    def is_zoomed(self, hwnd: int) -> bool:
        return bool(self._u32.IsZoomed(wintypes.HWND(hwnd)))


def restore_and_focus_window(
    app_name: str,
    driver: DesktopDriver,
    *,
    win32_ops: Any = None,
) -> Optional[WindowInfo]:
    """Restore & focus an already-open window for `app_name`; returns the WindowInfo or None."""
    try:
        windows = driver.list_windows()
    except Exception:
        return None
    hit = find_app_window(windows, app_name)
    if hit is None or not hit.hwnd:
        return None
    ops = win32_ops if win32_ops is not None else (_Win32Ops() if sys.platform == "win32" else None)
    if ops is not None and ops.focus(hit.hwnd):
        return hit
    try:
        if driver.focus_window(hit.title):
            return hit
    except Exception:
        pass
    return None


def execute_window_op(
    app_name: str,
    op: str,
    *,
    driver: Optional[DesktopDriver] = None,
    hwnd: Optional[int] = None,
    work_area: Optional[Tuple[int, int, int, int]] = None,
    win32_ops: Any = None,
) -> Dict[str, Any]:
    """Execute graceful close (`SC_CLOSE`), minimize, maximize, restore, or snap left/right."""
    if op not in WINDOW_OPERATIONS:
        return {"ok": False, "error": f"Unsupported window op: {op!r}"}
    canon = canonical_app_name(app_name)
    target_hwnd = int(hwnd or 0)
    if not target_hwnd and driver is not None:
        hit = find_app_window(driver.list_windows(), canon)
        if hit is not None:
            target_hwnd = int(hit.hwnd or 0)
    if not target_hwnd:
        return {"ok": False, "app": canon, "op": op, "error": f"No open window found for {canon}"}

    ops = win32_ops if win32_ops is not None else (_Win32Ops() if sys.platform == "win32" else None)
    if ops is None:
        return {"ok": False, "app": canon, "op": op, "error": "Win32 window control unavailable"}

    if op == "close_window":
        if not ops.post_close(target_hwnd):
            return {"ok": False, "app": canon, "op": op, "error": "Windows blocked the close request"}
        time.sleep(0.25)
        still_open = ops.is_window(target_hwnd)
        return {
            "ok": True,
            "app": canon,
            "op": op,
            "still_open": still_open,
            "message": "Close requested. Check for a save prompt." if still_open else "Window closed",
        }

    cmd_map = {
        "minimize_window": SW_MINIMIZE,
        "maximize_window": SW_MAXIMIZE,
        "restore_window": SW_RESTORE,
    }
    if op in cmd_map:
        ok = ops.show(target_hwnd, cmd_map[op])
        return {
            "ok": bool(ok),
            "app": canon,
            "op": op,
            "message": f"{canon} {op.replace('_window', '')}d" if ok else "Window state change blocked",
        }

    if ops.is_iconic(target_hwnd) or ops.is_zoomed(target_hwnd):
        ops.show(target_hwnd, SW_RESTORE)
        time.sleep(0.12)
    area = work_area if work_area is not None else _default_work_area()
    x, y, w, h = compute_snap_rect(op, area)
    ok = ops.set_pos(target_hwnd, x, y, w, h)
    if ok:
        ops.focus(target_hwnd)
    return {
        "ok": bool(ok),
        "app": canon,
        "op": op,
        "bounds": [x, y, w, h],
        "message": f"{canon} snapped {'left' if op == 'snap_left' else 'right'}" if ok else "Windows blocked resize",
    }
