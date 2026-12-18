"""Execution modes and consent-checked transitions."""

from __future__ import annotations

import threading
from enum import Enum


class ExecutionMode(str, Enum):
    DRY_RUN = "dry-run"
    BACKGROUND = "background"
    DRIVE = "drive"
    GUIDE = "guide"


class ModeManager:
    """Thread-safe execution mode controller enforcing drive opt-in."""

    def __init__(
        self,
        initial_mode: ExecutionMode | str = ExecutionMode.BACKGROUND,
        *,
        drive_consent: bool = False,
    ):
        self._lock = threading.Lock()
        self._drive_consent = bool(drive_consent)
        parsed = self.parse_mode(initial_mode)
        if parsed == ExecutionMode.DRIVE and not self._drive_consent:
            parsed = ExecutionMode.DRY_RUN
        self._mode = parsed

    @staticmethod
    def parse_mode(value: ExecutionMode | str) -> ExecutionMode:
        if isinstance(value, ExecutionMode):
            return value
        norm = str(value or "").strip().lower()
        for member in ExecutionMode:
            if member.value == norm:
                return member
        raise ValueError(f"Unknown execution mode: {value!r}")

    @property
    def mode(self) -> ExecutionMode:
        with self._lock:
            return self._mode

    @property
    def drive_consent(self) -> bool:
        with self._lock:
            return self._drive_consent

    def set_drive_consent(self, allowed: bool) -> None:
        with self._lock:
            self._drive_consent = bool(allowed)
            if not self._drive_consent and self._mode == ExecutionMode.DRIVE:
                self._mode = ExecutionMode.BACKGROUND

    def set_mode(
        self,
        new_mode: ExecutionMode | str,
        *,
        grant_drive_consent: bool | None = None,
    ) -> ExecutionMode:
        target = self.parse_mode(new_mode)
        with self._lock:
            if grant_drive_consent is not None:
                self._drive_consent = bool(grant_drive_consent)
            if target == ExecutionMode.DRIVE and not self._drive_consent:
                raise PermissionError("Drive mode requires explicit user consent (drive_consent=True)")
            self._mode = target
            return self._mode
