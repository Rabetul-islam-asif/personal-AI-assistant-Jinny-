"""Driver wire protocol codecs: JSON envelopes, >BdI binary frames, and HMAC owner proof."""

from __future__ import annotations

import hashlib
import hmac
import json
import struct
import time
import uuid
from typing import Any, Dict, Tuple

MEDIA_HEADER_FMT = ">BdI"
MEDIA_HEADER_SIZE = struct.calcsize(MEDIA_HEADER_FMT)  # 13 bytes
MEDIA_KIND_SCREEN_FRAME = 1
MEDIA_KIND_ROI_DELTA = 2

_PROOF_DOMAIN = b"jinni driver\n"

VALID_MESSAGE_TYPES = frozenset(
    {
        "session.init",
        "session.ready",
        "capture.snapshot",
        "capture.frame.meta",
        "ax.refresh",
        "ax.elements",
        "cursor.get",
        "command.exec",
        "command.result",
        "overlay.draw",
        "overlay.clear",
        "input.release_all",
        "hook.event",
        "driver.shutdown",
        "error",
    }
)


def compute_owner_proof(driver_token: str, owner_nonce: str) -> str:
    """Compute hex HMAC-SHA256(driver_token, 'jinni driver\\n' + owner_nonce)."""
    if not isinstance(driver_token, str) or not driver_token:
        raise ValueError("driver_token must be a non-empty string")
    if not isinstance(owner_nonce, str) or not (16 <= len(owner_nonce) <= 128):
        raise ValueError("owner_nonce must be 16..128 characters")
    mac = hmac.new(
        driver_token.encode("utf-8"),
        _PROOF_DOMAIN + owner_nonce.encode("utf-8"),
        hashlib.sha256,
    )
    return mac.hexdigest()


def verify_owner_proof(driver_token: str, owner_nonce: str, proof_hex: str) -> bool:
    """Constant-time verification of driver HMAC proof."""
    if not isinstance(proof_hex, str) or len(proof_hex) != 64:
        return False
    try:
        expected = compute_owner_proof(driver_token, owner_nonce)
    except ValueError:
        return False
    return hmac.compare_digest(expected, proof_hex.lower())


def pack_media_frame(kind: int, ts: float, seq: int, payload: bytes) -> bytes:
    """Pack a binary media frame with 13-byte big-endian (>BdI) header + payload."""
    if kind not in (MEDIA_KIND_SCREEN_FRAME, MEDIA_KIND_ROI_DELTA):
        raise ValueError(f"Unsupported media kind: {kind}")
    if ts < 0 or seq < 0 or seq > 0xFFFFFFFF:
        raise ValueError("Invalid media frame timestamp or sequence number")
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    return struct.pack(MEDIA_HEADER_FMT, int(kind), float(ts), int(seq)) + bytes(payload)


def unpack_media_frame(packet: bytes) -> Tuple[int, float, int, bytes]:
    """Unpack a >BdI binary media frame into (kind, ts, seq, payload)."""
    if not isinstance(packet, (bytes, bytearray, memoryview)):
        raise TypeError("packet must be bytes-like")
    raw = bytes(packet)
    if len(raw) < MEDIA_HEADER_SIZE:
        raise ValueError(f"Binary frame too short ({len(raw)} < {MEDIA_HEADER_SIZE})")
    kind, ts, seq = struct.unpack(MEDIA_HEADER_FMT, raw[:MEDIA_HEADER_SIZE])
    if kind not in (MEDIA_KIND_SCREEN_FRAME, MEDIA_KIND_ROI_DELTA):
        raise ValueError(f"Unknown binary media kind: {kind}")
    return int(kind), float(ts), int(seq), raw[MEDIA_HEADER_SIZE:]


def make_envelope(
    msg_type: str,
    data: Dict[str, Any] | None = None,
    *,
    msg_id: str | None = None,
    ts: float | None = None,
) -> Dict[str, Any]:
    """Construct a validated driver wire JSON envelope."""
    if msg_type not in VALID_MESSAGE_TYPES:
        raise ValueError(f"Unknown driver message type: {msg_type!r}")
    payload = {} if data is None else dict(data)
    return {
        "id": msg_id or str(uuid.uuid4()),
        "type": msg_type,
        "ts": float(time.time() if ts is None else ts),
        "data": payload,
    }


def parse_envelope(raw: str | bytes | Dict[str, Any]) -> Dict[str, Any]:
    """Parse and validate a driver wire JSON envelope."""
    if isinstance(raw, (bytes, bytearray)):
        obj = json.loads(raw.decode("utf-8"))
    elif isinstance(raw, str):
        obj = json.loads(raw)
    elif isinstance(raw, dict):
        obj = dict(raw)
    else:
        raise TypeError(f"Unsupported envelope type: {type(raw).__name__}")

    if not isinstance(obj, dict):
        raise ValueError("Envelope must be a JSON object")
    msg_type = obj.get("type")
    if msg_type not in VALID_MESSAGE_TYPES:
        raise ValueError(f"Invalid envelope type: {msg_type!r}")
    data = obj.get("data")
    if not isinstance(data, dict):
        raise ValueError("Envelope 'data' must be an object")
    return obj
