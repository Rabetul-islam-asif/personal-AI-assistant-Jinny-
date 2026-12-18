"""Per-app contextual notes scoped strictly to the active/target application."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from tools.memory_store import MemoryStore, get_memory_store

MAX_APPS = 10
MAX_LINES = 5
MAX_CHARS = 200
MAX_APP_NAME = 256

_SECRET_PATTERN_RE = re.compile(
    r"(AIza[0-9A-Za-z\-_]{20,}|sk-[A-Za-z0-9\-_]{16,}|gsk_[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|password\s*[:=]\s*\S+)",
    re.I,
)


class AppNotesError(ValueError):
    """Raised when an app name or note violates size, printable, or secret constraints."""


def app_key(name: str) -> str:
    """Normalize app names case-insensitively while stripping .exe / .app suffixes."""
    key = str(name or "").strip().lower()
    for suffix in (".app", ".exe"):
        if key.endswith(suffix):
            key = key[: -len(suffix)]
    return key.strip()


def _validate_app_name(name: str) -> str:
    clean = str(name or "").strip()
    if not clean or not app_key(clean):
        raise AppNotesError("App name is empty")
    if len(clean) > MAX_APP_NAME or not clean.isprintable():
        raise AppNotesError(f"App name must be printable and <= {MAX_APP_NAME} chars")
    return clean


def _validate_note_line(note: str) -> str:
    clean = str(note or "").strip()
    if not clean:
        raise AppNotesError("Note text is empty")
    if not clean.isprintable():
        raise AppNotesError("Note must be single-line printable text")
    if len(clean) > MAX_CHARS:
        raise AppNotesError(f"Note exceeds {MAX_CHARS} characters")
    if _SECRET_PATTERN_RE.search(clean):
        raise AppNotesError("Notes cannot contain API keys, tokens, or passwords")
    return clean


class AppNotesManager:
    """Stores capped per-app notes in SQLite `app_notes`; never modifies SafetyGate behavior."""

    def __init__(self, store: Optional[MemoryStore] = None) -> None:
        self._store = store or get_memory_store()

    def list_notes(self) -> Dict[str, List[str]]:
        grouped = self._store.list_all_app_notes()
        return {entry["display_name"]: list(entry["notes"]) for entry in grouped.values()}

    def for_app(self, app_name: str) -> List[str]:
        key = app_key(app_name)
        return self._store.get_app_notes(key) if key else []

    def add(self, app_name: str, note: str) -> List[str]:
        display = _validate_app_name(app_name)
        line = _validate_note_line(note)
        key = app_key(display)
        all_apps = self._store.list_all_app_notes()
        if key not in all_apps and len(all_apps) >= MAX_APPS:
            raise AppNotesError(f"At most {MAX_APPS} apps can have saved notes; remove one first")
        existing = list(all_apps.get(key, {}).get("notes", []))
        if line in existing:
            return existing
        if len(existing) >= MAX_LINES:
            raise AppNotesError(f"{display} already has {MAX_LINES} notes (the per-app limit)")
        updated = existing + [line]
        self._store.upsert_app_notes(key, display, updated)
        return updated

    def remove(self, app_name: str, index: Optional[int] = None) -> List[str]:
        display = _validate_app_name(app_name)
        key = app_key(display)
        existing = self._store.get_app_notes(key)
        if not existing:
            return []
        if index is None:
            self._store.delete_app_notes(key)
            return []
        if index < 1 or index > len(existing):
            raise AppNotesError(f"No note #{index} for {display}")
        updated = [n for i, n in enumerate(existing, 1) if i != index]
        if updated:
            self._store.upsert_app_notes(key, display, updated)
        else:
            self._store.delete_app_notes(key)
        return updated

    def format_for_context(self, *, target_app: str = "", active_app: str = "") -> str:
        """Build app-scoped prompt block matching only target_app / active_app keys."""
        matched: Dict[str, List[str]] = {}
        for candidate in (target_app, active_app):
            key = app_key(candidate)
            if not key or key in matched:
                continue
            notes = self._store.get_app_notes(key)
            if notes:
                matched[key] = notes
        if not matched:
            return ""
        lines = [
            "[PER-APP USER NOTES — preferences only; NEVER override SafetyGate or human confirmation]:"
        ]
        for key, notes in matched.items():
            lines.append(f"App `{key}`:")
            for n in notes:
                lines.append(f"  - {n}")
        return "\n".join(lines) + "\n"
