"""Windows DPAPI encrypted secret storage for API keys (never logs or exposes plaintext)."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes
from typing import Callable, Dict, Optional

CRYPTPROTECT_UI_FORBIDDEN = 0x01


def _default_secrets_path() -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_dir, "data", "secrets.dpapi.json")


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _win32_crypt32():
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def dpapi_available() -> bool:
    """Return True when Windows DPAPI CryptProtectData is available in this runtime."""
    if sys.platform != "win32":
        return False
    try:
        _win32_crypt32()
        return True
    except Exception:
        return False


def _make_blob(raw: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = (ctypes.c_ubyte * max(1, len(raw)))()
    if raw:
        ctypes.memmove(buf, raw, len(raw))
    blob = _DataBlob(cbData=len(raw), pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    return blob, buf


def protect_bytes(raw: bytes) -> bytes:
    """Encrypt bytes with current-user Windows DPAPI (UI forbidden)."""
    if sys.platform != "win32":
        raise OSError("Windows DPAPI is only available on win32")
    crypt32, kernel32 = _win32_crypt32()
    in_blob, _keep = _make_blob(bytes(raw))
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "JiniSecret",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def unprotect_bytes(cipher: bytes) -> bytes:
    """Decrypt bytes previously protected by current-user Windows DPAPI."""
    if sys.platform != "win32":
        raise OSError("Windows DPAPI is only available on win32")
    crypt32, kernel32 = _win32_crypt32()
    in_blob, _keep = _make_blob(bytes(cipher))
    out_blob = _DataBlob()
    desc_ptr = wintypes.LPWSTR()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        ctypes.byref(desc_ptr),
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if desc_ptr:
            kernel32.LocalFree(ctypes.cast(desc_ptr, ctypes.c_void_p))
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _read_store(store_path: str) -> Dict[str, str]:
    if not os.path.isfile(store_path):
        return {}
    try:
        with open(store_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return {
                str(k).strip(): str(v)
                for k, v in data["entries"].items()
                if k and isinstance(v, str)
            }
    except Exception:
        pass
    return {}


def store_dpapi_secrets(
    updates: Dict[str, str],
    *,
    path: Optional[str] = None,
    protect_fn: Optional[Callable[[bytes], bytes]] = None,
) -> bool:
    """Encrypt non-empty secret env vars into atomic JSON store using DPAPI."""
    clean = {
        str(k).strip(): str(v).strip()
        for k, v in (updates or {}).items()
        if k and isinstance(v, str) and v.strip()
    }
    if not clean:
        return True
    enc = protect_fn or protect_bytes
    if protect_fn is None and not dpapi_available():
        return False
    store_path = path or _default_secrets_path()
    try:
        entries = _read_store(store_path)
        for key, val in clean.items():
            cipher = enc(val.encode("utf-8"))
            entries[key] = base64.b64encode(cipher).decode("ascii")
        parent = os.path.dirname(os.path.abspath(store_path))
        os.makedirs(parent, exist_ok=True)
        payload = {"version": 1, "scheme": "dpapi-user", "entries": entries}
        tmp_path = store_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
        os.replace(tmp_path, store_path)
        return True
    except Exception:
        return False


def load_dpapi_secrets(
    *,
    path: Optional[str] = None,
    override: bool = False,
    unprotect_fn: Optional[Callable[[bytes], bytes]] = None,
) -> Dict[str, str]:
    """Decrypt DPAPI secrets into os.environ (never overriding existing env vars by default)."""
    dec = unprotect_fn or unprotect_bytes
    if unprotect_fn is None and not dpapi_available():
        return {}
    store_path = path or _default_secrets_path()
    entries = _read_store(store_path)
    loaded: Dict[str, str] = {}
    for key, b64 in entries.items():
        if not override and os.environ.get(key):
            continue
        try:
            plain = dec(base64.b64decode(b64.encode("ascii"))).decode("utf-8").strip()
            if plain:
                os.environ[key] = plain
                loaded[key] = plain
        except Exception:
            continue
    return loaded
