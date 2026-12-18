"""Pooled httpx transport, loopback proxy bypass, SSE streaming parser, and error scrubbing."""

from __future__ import annotations

import ipaddress
import json
import threading
from typing import Any, Dict, Iterator, Optional

import httpx

from jini.core.redact import redact
from jini.providers.base import ProviderError, StreamTiming, parse_retry_after

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
LOCAL_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
USER_AGENT = "jinni/3.0"

_pool_lock = threading.Lock()
_clients: Dict[str, httpx.Client] = {}


def is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    h = host.strip().lower().strip("[]")
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def timeout_for(url: str) -> httpx.Timeout:
    try:
        host = httpx.URL(url).host
    except Exception:
        return DEFAULT_TIMEOUT
    return LOCAL_TIMEOUT if is_loopback_host(host) else DEFAULT_TIMEOUT


def _origin(url: str) -> str:
    target = httpx.URL(url)
    return f"{target.scheme}://{target.netloc.decode('ascii')}"


def get_client(base_url: str = "") -> httpx.Client:
    """Return thread-shared pooled httpx.Client keyed by origin; loopback bypasses proxy env."""
    origin = _origin(base_url) if "://" in base_url else str(base_url or "default")
    with _pool_lock:
        c = _clients.get(origin)
        if c is None or c.is_closed:
            host = httpx.URL(origin).host if "://" in origin else None
            c = httpx.Client(
                timeout=timeout_for(origin),
                headers={"user-agent": USER_AGENT},
                trust_env=not is_loopback_host(host),
                follow_redirects=False,
            )
            _clients[origin] = c
        return c


def close_all_clients() -> None:
    with _pool_lock:
        for c in list(_clients.values()):
            try:
                c.close()
            except Exception:
                pass
        _clients.clear()


def safe_error_text(body: bytes, limit: int = 400) -> str:
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, list) and err and isinstance(err[0], dict):
            err = err[0].get("error", err[0])
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or err.get("status") or err)
            code = err.get("code") or err.get("status")
            if isinstance(code, (str, int)) and str(code) not in text:
                text = f"{text} ({code})"
        else:
            text = str(err)
    except (ValueError, AttributeError):
        pass
    return redact(text)[:limit]


def post_json(
    url: str,
    *,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    base_url: str = "",
    timing: Optional[StreamTiming] = None,
) -> Dict[str, Any]:
    c = get_client(base_url or url)
    try:
        resp = c.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ProviderError(f"Network error contacting {httpx.URL(url).host}: {exc}") from exc
    if timing:
        timing.mark_headers()
    if resp.status_code >= 400:
        msg = f"HTTP {resp.status_code} from {httpx.URL(url).host}: {safe_error_text(resp.content)}"
        raise ProviderError(
            msg,
            status=resp.status_code,
            retry_after=parse_retry_after(resp.headers.get("retry-after")),
        )
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderError(f"Invalid JSON reply from {httpx.URL(url).host}") from exc


def iter_sse_json(
    url: str,
    *,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    base_url: str = "",
    timing: Optional[StreamTiming] = None,
) -> Iterator[Dict[str, Any]]:
    """POST `payload` and stream SSE `data:` JSON objects incrementally over pooled httpx."""
    c = get_client(base_url or url)
    try:
        with c.stream("POST", url, headers=headers, json=payload) as resp:
            if timing:
                timing.mark_headers()
            if resp.status_code >= 400:
                body = resp.read()
                msg = f"HTTP {resp.status_code} from {httpx.URL(url).host}: {safe_error_text(body)}"
                raise ProviderError(
                    msg,
                    status=resp.status_code,
                    retry_after=parse_retry_after(resp.headers.get("retry-after")),
                )
            pending: list[str] = []
            saw_data = False
            for line in resp.iter_lines():
                if not line:
                    if pending:
                        raw = "\n".join(pending)
                        pending.clear()
                        try:
                            yield json.loads(raw)
                        except ValueError:
                            pass
                elif line.startswith("data:"):
                    data = line[5:].strip()
                    if not data:
                        continue
                    saw_data = True
                    if data == "[DONE]":
                        break
                    if data.startswith("{") and data.endswith("}"):
                        try:
                            yield json.loads(data)
                            continue
                        except ValueError:
                            pass
                    pending.append(data)
            if pending:
                raw = "\n".join(pending)
                try:
                    yield json.loads(raw)
                except ValueError:
                    pass
            if not saw_data:
                raise ProviderError(f"{httpx.URL(url).host} sent no SSE events")
    except httpx.HTTPError as exc:
        raise ProviderError(f"Stream error contacting {httpx.URL(url).host}: {exc}") from exc
