"""First-run privacy disclosure & remote provider consent registry."""

from __future__ import annotations

import ipaddress
import json
import os
import threading
from pathlib import Path
from typing import Dict
from urllib.parse import urlparse

_LOCAL_VENDORS = frozenset({"local", "local_engine", "ollama", "lmstudio", "vllm", "fake"})


def is_local_endpoint(provider_or_url: str) -> bool:
    """Return True if target stays strictly on loopback / local machine."""
    raw = str(provider_or_url or "").strip().lower()
    if not raw:
        return False
    vendor = raw.split(":", 1)[0]
    if vendor in _LOCAL_VENDORS:
        return True
    if "://" in raw:
        host = (urlparse(raw).hostname or "").strip().lower()
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False
    return False


class ConsentStore:
    """Persists user consent per remote provider without storing any credentials."""

    def __init__(self, path: str | Path | None = None):
        if path is None:
            path = Path.home() / ".jinni" / "consent.json"
        self.path = Path(path)
        self._lock = threading.Lock()
        self._accepted: Dict[str, bool] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._accepted = {str(k): bool(v) for k, v in data.items()}
        except Exception:
            self._accepted = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._accepted, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    def needs_consent(self, provider_spec: str) -> bool:
        if is_local_endpoint(provider_spec):
            return False
        vendor = str(provider_spec or "").strip().lower().split(":", 1)[0]
        with self._lock:
            return not self._accepted.get(vendor, False)

    def grant(self, provider_spec: str) -> None:
        vendor = str(provider_spec or "").strip().lower().split(":", 1)[0]
        if not vendor:
            return
        with self._lock:
            self._accepted[vendor] = True
            self._save()

    def revoke(self, provider_spec: str) -> None:
        vendor = str(provider_spec or "").strip().lower().split(":", 1)[0]
        with self._lock:
            self._accepted.pop(vendor, None)
            self._save()
