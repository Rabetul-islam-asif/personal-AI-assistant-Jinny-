"""Safe screenshot saving, identity-pinned file selection, and browser #32770 Open dialog attachment."""

from __future__ import annotations

import base64
import ctypes
import os
import re
import stat
import sys
import time
import uuid
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlencode

ALLOWED_FOLDERS: Tuple[str, ...] = ("pictures", "desktop", "downloads", "documents")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_EMAIL_RE = re.compile(r"^[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,63}$", re.IGNORECASE)
_BAD_NAME_RE = re.compile(r"^[. ]|[\\/:*?\"<>|\x00-\x1f\x7f]|[. ]$")
_BROWSER_EXES_RE = re.compile(r"^(?:chrome|msedge|firefox|brave|opera|vivaldi)\.exe$", re.IGNORECASE)
_OPEN_BTN_RE = re.compile(r"^(?:open|choose|select|খুলুন|খোলো|নির্বাচন)$", re.IGNORECASE)

WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
BM_CLICK = 0x00F5
SMTO_ABORTIFHUNG = 0x0002
GA_ROOTOWNER = 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
IDOK = 1
IDC_FILE_COMBO = 1148
IDC_FILE_EDIT_FALLBACK = 1152


class TaskFileError(ValueError):
    """Raised when a file operation fails validation, identity verification, or dialog checks."""


def default_user_folder(name: str) -> str:
    key = str(name or "").strip().lower()
    if key not in ALLOWED_FOLDERS:
        raise TaskFileError("Use pictures, documents, downloads, or desktop.")
    home = os.path.expanduser("~")
    mapping = {
        "pictures": os.path.join(home, "Pictures"),
        "desktop": os.path.join(home, "Desktop"),
        "downloads": os.path.join(home, "Downloads"),
        "documents": os.path.join(home, "Documents"),
    }
    return mapping[key]


def validate_file_action(action: str, text: Optional[str] = None) -> None:
    act = str(action or "").strip().lower()
    if act == "gmail_compose":
        if not isinstance(text, str) or len(text) > 254 or not _EMAIL_RE.fullmatch(text.strip()):
            raise TaskFileError("Specify one complete email address.")
    elif act == "save_screenshot":
        if text is not None and text != "choose" and str(text).lower() not in ALLOWED_FOLDERS:
            raise TaskFileError("Use choose, pictures, documents, downloads, or desktop.")
    elif act == "select_file":
        if text is not None:
            if not isinstance(text, str) or not text or len(text) > 200 or _BAD_NAME_RE.search(text):
                raise TaskFileError("Choose a file by name only, not a path.")
    elif act == "attach_file":
        if text:
            raise TaskFileError("Choose or save the file before attaching.")
    else:
        raise TaskFileError(f"Unsupported file action: {action!r}")


def build_gmail_compose_url(to: str) -> str:
    clean = str(to or "").strip()
    validate_file_action("gmail_compose", clean)
    return "https://mail.google.com/mail/?" + urlencode({"view": "cm", "fs": "1", "to": clean})


def file_identity(path: str) -> str:
    """Return a symlink-rejecting identity stamp for a regular file."""
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        raise TaskFileError("Select a regular file (symlinks are not allowed).")
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))
    ctime_ns = getattr(st, "st_ctime_ns", int(st.st_ctime * 1e9))
    return f"{st.st_dev}:{st.st_ino}:{st.st_size}:{mtime_ns}:{ctime_ns}"


class TaskFiles:
    """Tracks the single active verified file across save_screenshot -> select_file -> attach_file."""

    def __init__(self, folder_resolver: Optional[Callable[[str], str]] = None) -> None:
        self._folder = folder_resolver or default_user_folder
        self._current: Optional[Tuple[str, str]] = None  # (abs_path, stamp)

    def remember(self, file_path: str) -> str:
        abs_path = os.path.abspath(file_path)
        stamp = file_identity(abs_path)
        self._current = (abs_path, stamp)
        return os.path.basename(abs_path)

    def save_screenshot(
        self,
        png_data: bytes | str,
        folder: Optional[str] = None,
        *,
        directory: Optional[str] = None,
    ) -> str:
        self._current = None
        validate_file_action("save_screenshot", folder)
        if isinstance(png_data, str):
            prefix = "data:image/png;base64,"
            if not png_data.startswith(prefix):
                raise TaskFileError("Invalid screenshot data URL.")
            raw = base64.b64decode(png_data[len(prefix) :])
        else:
            raw = bytes(png_data or b"")
        if not raw.startswith(_PNG_MAGIC):
            raise TaskFileError("Invalid PNG screenshot bytes.")

        if folder == "choose":
            if not directory:
                raise TaskFileError("Choose a destination folder first.")
            target_dir = os.path.abspath(directory)
        elif folder:
            target_dir = self._folder(folder.lower())
        else:
            target_dir = os.path.join(self._folder("pictures"), "Jini")

        os.makedirs(target_dir, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
        fname = f"Jini-{stamp}-{uuid.uuid4().hex[:6]}.png"
        out_path = os.path.join(target_dir, fname)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(out_path, flags, 0o600)
        try:
            os.write(fd, raw)
        finally:
            os.close(fd)
        self.remember(out_path)
        return out_path

    def select_file(
        self,
        name: Optional[str] = None,
        *,
        pick_fn: Optional[Callable[[], Optional[str]]] = None,
    ) -> str:
        self._current = None
        validate_file_action("select_file", name)
        matches = []
        if name:
            for folder_name in ALLOWED_FOLDERS:
                cand = os.path.join(self._folder(folder_name), name)
                try:
                    file_identity(cand)
                    matches.append(os.path.abspath(cand))
                except (OSError, TaskFileError):
                    continue
        if len(matches) == 1:
            chosen = matches[0]
        elif pick_fn is not None:
            picked = pick_fn()
            if not picked:
                raise TaskFileError("File selection cancelled.")
            chosen = os.path.abspath(picked)
        else:
            raise TaskFileError("No unique matching file found in allowed folders.")
        self.remember(chosen)
        return chosen

    def verified_current(self) -> str:
        if self._current is None:
            raise TaskFileError("No file selected or saved yet.")
        path, expected_stamp = self._current
        try:
            actual_stamp = file_identity(path)
        except (OSError, TaskFileError) as exc:
            raise TaskFileError("File is missing or changed. Select it again.") from exc
        if actual_stamp != expected_stamp:
            raise TaskFileError("File changed since selection. Select it again.")
        return path


def _win32_process_basename(hwnd: int) -> str:
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    pid = wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not k32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        k32.CloseHandle(hproc)


def _win32_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = ctypes.windll.user32.GetClassNameW(wintypes.HWND(hwnd), buf, len(buf))
    return buf.value[:n] if n > 0 else ""


def _win32_get_text(hwnd: int, timeout_ms: int = 800) -> str:
    u32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(32768)
    result = ctypes.c_size_t(0)
    ok = u32.SendMessageTimeoutW(
        wintypes.HWND(hwnd),
        WM_GETTEXT,
        len(buf),
        ctypes.cast(buf, ctypes.c_void_p),
        SMTO_ABORTIFHUNG,
        timeout_ms,
        ctypes.byref(result),
    )
    if not ok:
        return ""
    return buf.value[: int(result.value)]


def _win32_set_text(hwnd: int, text: str, timeout_ms: int = 1000) -> bool:
    u32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(text)
    result = ctypes.c_size_t(0)
    ok = u32.SendMessageTimeoutW(
        wintypes.HWND(hwnd),
        WM_SETTEXT,
        0,
        ctypes.cast(buf, ctypes.c_void_p),
        SMTO_ABORTIFHUNG,
        timeout_ms,
        ctypes.byref(result),
    )
    return bool(ok and result.value)


def attach_file_to_browser_dialog(
    file_path: str,
    *,
    chooser: Optional[Callable[[str], None]] = None,
) -> Dict[str, object]:
    """Attach a verified regular file strictly into an active browser `#32770` Open dialog."""
    abs_file = os.path.abspath(file_path)
    file_identity(abs_file)
    if chooser is not None:
        chooser(abs_file)
        return {"ok": True, "file": abs_file, "via": "chooser"}

    if sys.platform != "win32":
        raise TaskFileError("Native browser Open dialog attach requires Windows.")

    u32 = ctypes.windll.user32
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u32.GetAncestor.restype = wintypes.HWND
    u32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.GetDlgItem.restype = wintypes.HWND
    u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    u32.FindWindowExW.restype = wintypes.HWND
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.IsWindowVisible.restype = wintypes.BOOL
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.PostMessageW.restype = wintypes.BOOL

    dlg = int(u32.GetForegroundWindow() or 0)
    browser = _win32_process_basename(dlg) if dlg else ""
    owner = int(u32.GetAncestor(wintypes.HWND(dlg), GA_ROOTOWNER) or 0) if dlg else 0
    if (
        not dlg
        or not _BROWSER_EXES_RE.fullmatch(browser)
        or _win32_class_name(dlg) != "#32770"
        or not owner
        or _win32_process_basename(owner) != browser
    ):
        raise TaskFileError("Click Attach/Upload first and wait for the browser Open dialog.")

    open_btn = int(u32.GetDlgItem(wintypes.HWND(dlg), IDOK) or 0)
    combo = int(u32.GetDlgItem(wintypes.HWND(dlg), IDC_FILE_COMBO) or 0)
    box = (
        int(u32.FindWindowExW(wintypes.HWND(combo), None, "ComboBox", None) or 0)
        if combo and _win32_class_name(combo) == "ComboBoxEx32"
        else combo
    )
    edit = int(u32.FindWindowExW(wintypes.HWND(box), None, "Edit", None) or 0) if box else 0
    if not edit:
        edit = int(u32.GetDlgItem(wintypes.HWND(dlg), IDC_FILE_EDIT_FALLBACK) or 0)

    btn_label = _win32_get_text(open_btn).replace("&", "").strip() if open_btn else ""
    if not open_btn or not edit or _win32_class_name(edit) != "Edit" or not _OPEN_BTN_RE.fullmatch(btn_label):
        raise TaskFileError("Could not verify the browser Open dialog (Save As dialogs are refused).")

    def _recheck() -> None:
        if (
            int(u32.GetForegroundWindow() or 0) != dlg
            or _win32_process_basename(dlg) != browser
            or int(u32.GetDlgItem(wintypes.HWND(dlg), IDOK) or 0) != open_btn
            or int(u32.GetAncestor(wintypes.HWND(dlg), GA_ROOTOWNER) or 0) != owner
            or int(u32.GetAncestor(wintypes.HWND(edit), 2) or 0) != dlg
        ):
            raise TaskFileError("Browser Open dialog changed before attaching.")

    _recheck()
    if not _win32_set_text(edit, abs_file) or _win32_get_text(edit) != abs_file:
        raise TaskFileError("Could not verify file path in browser dialog.")
    _recheck()
    if not u32.PostMessageW(wintypes.HWND(open_btn), BM_CLICK, 0, 0):
        raise TaskFileError("Could not confirm file selection in browser dialog.")

    for _ in range(20):
        if not u32.IsWindowVisible(wintypes.HWND(dlg)):
            return {"ok": True, "file": abs_file, "browser": browser, "via": "win32-dialog"}
        time.sleep(0.1)
    raise TaskFileError("Browser dialog stayed open; please check it before continuing.")
