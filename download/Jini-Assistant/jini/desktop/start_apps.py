"""Windows Start Menu / Store / Chrome-Brave-Edge PWA discovery & launcher (shell:AppsFolder)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

_CACHE_TTL_S = 300.0

# Canonical EN/BN aliases matched against installed Start Menu / PWA display names.
_START_APP_ALIASES: Dict[str, tuple[str, ...]] = {
    "youtube": ("youtube",),
    "ইউটিউব": ("youtube",),
    "classroom": ("google classroom", "classroom"),
    "google classroom": ("google classroom", "classroom"),
    "ক্লাসরুম": ("google classroom", "classroom"),
    "গুগল ক্লাসরুম": ("google classroom", "classroom"),
    "whatsapp": ("whatsapp", "whatsapp desktop"),
    "হোয়াটসঅ্যাপ": ("whatsapp", "whatsapp desktop"),
    "হোয়াটসঅ্যাপ": ("whatsapp", "whatsapp desktop"),
    "gmail": ("gmail",),
    "জিমেইল": ("gmail",),
    "chrome": ("google chrome",),
    "edge": ("microsoft edge",),
    "brave": ("brave",),
    "spotify": ("spotify",),
    "telegram": ("telegram", "telegram desktop"),
    "discord": ("discord",),
    "vscode": ("visual studio code", "code"),
    "vs code": ("visual studio code", "code"),
    "vs-code": ("visual studio code", "code"),
    "calculator": ("calculator",),
    "calc": ("calculator",),
    "ক্যালকুলেটর": ("calculator",),
    "notepad": ("notepad",),
    "paint": ("paint",),
    "settings": ("settings",),
    "camera": ("camera",),
}


@dataclass(frozen=True)
class InstalledApp:
    name: str
    app_id: str

    @property
    def is_pwa(self) -> bool:
        return "._crx_" in self.app_id.lower()


_cache_lock = threading.Lock()
_cached_apps: Optional[List[InstalledApp]] = None
_cached_at = 0.0


def _is_safe_app_id(app_id: str) -> bool:
    if not app_id or len(app_id) > 260:
        return False
    if any(ord(ch) < 32 or ch in ('"', "'", "`", ";", "&", "|", "<", ">", "\x7f") for ch in app_id):
        return False
    if ".." in app_id or "/" in app_id:
        return False
    return True


def _query_windows_start_apps(timeout_s: float = 4.0) -> List[InstalledApp]:
    if sys.platform != "win32":
        return []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            creationflags=flags,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        raw = json.loads(proc.stdout.strip())
        if isinstance(raw, dict):
            raw = [raw]
        out: List[InstalledApp] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            app_id = str(item.get("AppID") or "").strip()
            if name and _is_safe_app_id(app_id):
                out.append(InstalledApp(name=name, app_id=app_id))
        return out
    except Exception:
        return []


def list_installed_apps(
    *,
    force_refresh: bool = False,
    query_fn: Optional[Callable[[], Sequence[InstalledApp]]] = None,
) -> List[InstalledApp]:
    """Return cached Start Menu / Store / PWA apps (5-minute TTL)."""
    if query_fn is not None:
        return list(query_fn())
    global _cached_apps, _cached_at
    now = time.monotonic()
    with _cache_lock:
        if not force_refresh and _cached_apps is not None and (now - _cached_at) < _CACHE_TTL_S:
            return list(_cached_apps)
    items = _query_windows_start_apps()
    with _cache_lock:
        _cached_apps = list(items)
        _cached_at = time.monotonic()
    return items


def find_installed_app(
    name: str,
    *,
    apps: Optional[Sequence[InstalledApp]] = None,
    query_fn: Optional[Callable[[], Sequence[InstalledApp]]] = None,
) -> Optional[InstalledApp]:
    """Match an EN/BN app or PWA name cleanly (exact match first, then unique prefix)."""
    raw = " ".join(str(name or "").strip().lower().split())
    if not raw:
        return None
    candidates = list(apps) if apps is not None else list_installed_apps(query_fn=query_fn)
    if not candidates:
        return None

    targets = list(_START_APP_ALIASES.get(raw, (raw,)))
    if raw not in targets:
        targets.append(raw)

    # 1. Exact case-insensitive match
    for tgt in targets:
        for item in candidates:
            if item.name.strip().lower() == tgt:
                return item

    # 2. Unique prefix match (avoid ambiguous multi-app launches)
    for tgt in targets:
        if len(tgt) < 4:
            continue
        hits = [item for item in candidates if item.name.strip().lower().startswith(tgt)]
        if len(hits) == 1:
            return hits[0]
    return None


def launch_installed_app(
    name: str,
    *,
    apps: Optional[Sequence[InstalledApp]] = None,
    spawn_fn: Optional[Callable[[List[str]], object]] = None,
) -> Optional[InstalledApp]:
    """Launch a matched Start Menu / Store / PWA app directly via `explorer.exe shell:AppsFolder\\<AppID>`."""
    found = find_installed_app(name, apps=apps)
    if found is None or not _is_safe_app_id(found.app_id):
        return None
    cmd = ["explorer.exe", f"shell:AppsFolder\\{found.app_id}"]
    try:
        if spawn_fn is not None:
            spawn_fn(cmd)
        else:
            if sys.platform != "win32":
                return None
            subprocess.Popen(cmd, shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return found
    except Exception:
        return None
