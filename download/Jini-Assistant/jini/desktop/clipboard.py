"""In-place clipboard-preserving paste with UUID ownership marker and timeout guards."""

from __future__ import annotations

import ctypes
import sys
import time
import uuid
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_OEMTEXT = 7
CF_DIB = 8
CF_PALETTE = 9
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_HDROP = 15
CF_LOCALE = 16
CF_DIBV5 = 17
GMEM_MOVEABLE = 0x0002

_MARKER_FORMAT_NAME = "JiniPasteMarker"
_SYNTHESIZED_FORMATS = frozenset({CF_TEXT, CF_OEMTEXT})
_SAFE_GLOBAL_FORMATS = frozenset({CF_UNICODETEXT, CF_HDROP, CF_LOCALE, CF_DIB, CF_DIBV5})
_UNSAVEABLE_GDI_FORMATS = frozenset({CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE})


class ClipboardError(RuntimeError):
    """Raised when the clipboard cannot be opened, saved, or verified safely."""


@dataclass(frozen=True)
class ClipboardPasteResult:
    ok: bool
    error_code: str = ""
    message: str = ""
    restored: bool = False
    skipped_restore_user_copy: bool = False


class _Win32Api:
    """Lazy 64-bit-safe ctypes binding for Win32 clipboard functions."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise ClipboardError("Win32 clipboard backend requires Windows")
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.CloseClipboard.argtypes = []
        u32.CloseClipboard.restype = wintypes.BOOL
        u32.EmptyClipboard.argtypes = []
        u32.EmptyClipboard.restype = wintypes.BOOL
        u32.EnumClipboardFormats.argtypes = [wintypes.UINT]
        u32.EnumClipboardFormats.restype = wintypes.UINT
        u32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        u32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        u32.GetClipboardData.argtypes = [wintypes.UINT]
        u32.GetClipboardData.restype = wintypes.HANDLE
        u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u32.SetClipboardData.restype = wintypes.HANDLE
        u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        u32.RegisterClipboardFormatW.restype = wintypes.UINT
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = wintypes.HANDLE
        k32.GlobalLock.argtypes = [wintypes.HANDLE]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        k32.GlobalUnlock.restype = wintypes.BOOL
        k32.GlobalSize.argtypes = [wintypes.HANDLE]
        k32.GlobalSize.restype = ctypes.c_size_t
        k32.GlobalFree.argtypes = [wintypes.HANDLE]
        k32.GlobalFree.restype = wintypes.HANDLE
        self.u32 = u32
        self.k32 = k32
        self.marker_fmt = int(u32.RegisterClipboardFormatW(_MARKER_FORMAT_NAME))
        if not self.marker_fmt:
            raise ClipboardError("Could not register clipboard marker format")


class Win32ClipboardBackend:
    """Win32 clipboard snapshot/marker/restore backend."""

    def __init__(self, timeout_s: float = 1.0) -> None:
        self._timeout_s = max(0.05, float(timeout_s))
        self._api: Optional[_Win32Api] = None

    def _get_api(self) -> _Win32Api:
        if self._api is None:
            self._api = _Win32Api()
        return self._api

    def _open(self, timeout_s: Optional[float] = None) -> _Win32Api:
        api = self._get_api()
        deadline = time.monotonic() + (self._timeout_s if timeout_s is None else max(0.05, float(timeout_s)))
        while True:
            if api.u32.OpenClipboard(None):
                return api
            if time.monotonic() >= deadline:
                raise ClipboardError("Clipboard timed out")
            time.sleep(0.01)

    @staticmethod
    def _read_hglobal(api: _Win32Api, fmt: int) -> bytes:
        handle = api.u32.GetClipboardData(fmt)
        if not handle:
            raise ClipboardError(f"Clipboard format {fmt} unreadable")
        size = int(api.k32.GlobalSize(handle))
        if size <= 0:
            return b""
        ptr = api.k32.GlobalLock(handle)
        if not ptr:
            raise ClipboardError(f"Clipboard format {fmt} lock failed")
        try:
            return ctypes.string_at(ptr, size)
        finally:
            api.k32.GlobalUnlock(handle)

    @staticmethod
    def _write_hglobal(api: _Win32Api, fmt: int, raw: bytes) -> None:
        alloc_size = max(1, len(raw))
        handle = api.k32.GlobalAlloc(GMEM_MOVEABLE, alloc_size)
        if not handle:
            raise ClipboardError("GlobalAlloc failed for clipboard write")
        ptr = api.k32.GlobalLock(handle)
        if not ptr:
            api.k32.GlobalFree(handle)
            raise ClipboardError("GlobalLock failed for clipboard write")
        try:
            if raw:
                ctypes.memmove(ptr, raw, len(raw))
            else:
                ctypes.memset(ptr, 0, alloc_size)
        finally:
            api.k32.GlobalUnlock(handle)
        if not api.u32.SetClipboardData(fmt, handle):
            api.k32.GlobalFree(handle)
            raise ClipboardError(f"SetClipboardData failed for format {fmt}")

    def read_snapshot(self) -> Dict[int, bytes]:
        api = self._open()
        try:
            formats: list[int] = []
            fmt = api.u32.EnumClipboardFormats(0)
            while fmt:
                formats.append(int(fmt))
                fmt = api.u32.EnumClipboardFormats(fmt)
            if not formats:
                return {}
            has_dib = (CF_DIB in formats) or (CF_DIBV5 in formats)
            snapshot: Dict[int, bytes] = {}
            for fmt_id in formats:
                if fmt_id == api.marker_fmt or fmt_id in _SYNTHESIZED_FORMATS:
                    continue
                if fmt_id in _UNSAVEABLE_GDI_FORMATS:
                    if fmt_id == CF_BITMAP and has_dib:
                        continue
                    raise ClipboardError("Clipboard contains non-text media that cannot be safely preserved")
                if fmt_id in _SAFE_GLOBAL_FORMATS or fmt_id >= 0xC000:
                    snapshot[fmt_id] = self._read_hglobal(api, fmt_id)
            return snapshot
        finally:
            api.u32.CloseClipboard()

    def write_marked(self, text: str, token: str) -> None:
        api = self._open()
        try:
            if not api.u32.EmptyClipboard():
                raise ClipboardError("EmptyClipboard failed")
            text_bytes = (str(text) + "\x00").encode("utf-16-le")
            self._write_hglobal(api, CF_UNICODETEXT, text_bytes)
            token_bytes = str(token).encode("utf-8")
            self._write_hglobal(api, api.marker_fmt, token_bytes)
        finally:
            api.u32.CloseClipboard()

    def has_marker(self, token: str) -> bool:
        api = self._open()
        try:
            if not api.u32.IsClipboardFormatAvailable(api.marker_fmt):
                return False
            raw = self._read_hglobal(api, api.marker_fmt)
            return raw.rstrip(b"\x00").decode("utf-8", errors="ignore") == str(token)
        finally:
            api.u32.CloseClipboard()

    def restore_snapshot(self, snapshot: Dict[int, bytes]) -> None:
        api = self._open()
        try:
            if not api.u32.EmptyClipboard():
                raise ClipboardError("EmptyClipboard failed during restore")
            for fmt_id, raw in (snapshot or {}).items():
                self._write_hglobal(api, int(fmt_id), bytes(raw))
        finally:
            api.u32.CloseClipboard()


def paste_preserving_clipboard(
    text: str,
    send_fn: Callable[[], Any],
    *,
    backend: Any = None,
    before_send: Optional[Callable[[], Any]] = None,
    timeout_s: float = 1.0,
) -> ClipboardPasteResult:
    """Save clipboard, write text + UUID marker, verify ownership, call send_fn, and restore if still owned."""
    clip = backend if backend is not None else Win32ClipboardBackend(timeout_s=timeout_s)
    try:
        snapshot = clip.read_snapshot()
    except Exception as exc:
        return ClipboardPasteResult(
            ok=False,
            error_code="clipboard_save_failed",
            message=f"Could not save clipboard; nothing was pasted ({exc}).",
        )

    token = str(uuid.uuid4())
    restored = False
    skipped_user_copy = False
    result: ClipboardPasteResult
    try:
        clip.write_marked(text, token)
        if before_send is not None:
            before_send()
        try:
            owned_before = bool(clip.has_marker(token))
        except Exception:
            owned_before = False
        if not owned_before:
            result = ClipboardPasteResult(
                ok=False,
                error_code="clipboard_changed",
                message="Clipboard changed before paste; nothing was pasted.",
            )
        else:
            send_fn()
            result = ClipboardPasteResult(ok=True)
    except Exception as exc:
        result = ClipboardPasteResult(
            ok=False,
            error_code="paste_failed",
            message=str(exc),
        )
    finally:
        try:
            if clip.has_marker(token):
                clip.restore_snapshot(snapshot)
                restored = True
            else:
                skipped_user_copy = True
        except Exception:
            restored = False

    return ClipboardPasteResult(
        ok=result.ok,
        error_code=result.error_code,
        message=result.message,
        restored=restored,
        skipped_restore_user_copy=skipped_user_copy,
    )
