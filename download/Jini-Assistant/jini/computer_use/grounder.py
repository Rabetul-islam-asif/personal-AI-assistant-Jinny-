"""Warm low-resolution pointer grounder backends (Dexter / OpenAI-compatible / Gemini point)."""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import re
import socket
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

from jini.core.config import CONFIG
from jini.core.logging_setup import log
from jini.desktop.frame_ring import Frame
from jini.safety.consent import is_local_endpoint

try:
    from google import genai
    from google.genai import types as gtypes
except Exception:
    genai = None
    gtypes = None

try:
    from PIL import Image
except Exception:
    Image = None

DEFAULT_GROUNDER_QUALITY = 50
DEFAULT_GROUNDER_MAX_EDGE = 1280
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def encode_grounding_jpeg(
    frame: Frame,
    *,
    max_edge: int = DEFAULT_GROUNDER_MAX_EDGE,
    quality: int = DEFAULT_GROUNDER_QUALITY,
) -> Tuple[bytes, int, int]:
    """Return compact low-res JPEG bytes (default q=50, <=1280px) plus original desktop (width, height)."""
    orig_w = max(1, int(frame.width or 1))
    orig_h = max(1, int(frame.height or 1))
    img = frame.image
    if img is None and Image is not None and frame.jpeg_bytes:
        try:
            img = Image.open(io.BytesIO(frame.jpeg_bytes))
        except Exception:
            img = None
    if img is None or Image is None:
        return bytes(frame.jpeg_bytes or b""), orig_w, orig_h

    w, h = img.size
    if w <= 0 or h <= 0:
        return bytes(frame.jpeg_bytes or b""), orig_w, orig_h

    long_edge = max(w, h)
    if long_edge <= max_edge and frame.jpeg_bytes and quality >= 70:
        return bytes(frame.jpeg_bytes), orig_w, orig_h

    work = img
    if long_edge > max_edge:
        scale = float(max_edge) / float(long_edge)
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        work = img.resize((nw, nh), Image.Resampling.BILINEAR)
    if work.mode != "RGB":
        work = work.convert("RGB")
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=max(20, min(90, int(quality))))
    return buf.getvalue(), orig_w, orig_h


def _scale_pair(
    fx: float,
    fy: float,
    w: int,
    h: int,
    *,
    coord_space: str = "auto",
) -> Optional[Tuple[int, int]]:
    if fx != fx or fy != fy:  # NaN guard
        return None
    if coord_space == "norm1000":
        if not (0.0 <= fx <= 1000.0 and 0.0 <= fy <= 1000.0):
            return None
        px = int(round((fx / 1000.0) * float(max(1, w - 1))))
        py = int(round((fy / 1000.0) * float(max(1, h - 1))))
    elif coord_space == "norm1":
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            return None
        px = int(round(fx * float(max(1, w - 1))))
        py = int(round(fy * float(max(1, h - 1))))
    elif 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0:
        px = int(round(fx * float(max(1, w - 1))))
        py = int(round(fy * float(max(1, h - 1))))
    elif 0.0 <= fx <= float(w) and 0.0 <= fy <= float(h):
        px = int(round(fx))
        py = int(round(fy))
    else:
        return None
    return max(0, min(w - 1, px)), max(0, min(h - 1, py))


def _valid_box_numbers(box: Any) -> Optional[Tuple[float, float, float, float]]:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in box):
        return None
    a, b, c, d = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
    if any(v != v for v in (a, b, c, d)):  # NaN guard
        return None
    return a, b, c, d


def _parse_box_center(
    box: Any,
    *,
    yx_order: bool,
    w: int,
    h: int,
    coord_space: str,
) -> Optional[Tuple[int, int]]:
    vals = _valid_box_numbers(box)
    if vals is None:
        return None
    a, b, c, d = vals
    if yx_order:
        y1, x1, y2, x2 = a, b, c, d
    else:
        x1, y1, x2, y2 = a, b, c, d
    if x1 < 0.0 or y1 < 0.0 or x2 < x1 or y2 < y1:
        return None
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    max_v = max(x1, y1, x2, y2)
    eff_space = coord_space
    if eff_space == "auto":
        if max_v <= 1.0:
            eff_space = "norm1"
        elif max_v <= 1000.0 and yx_order:
            eff_space = "norm1000"
        elif max_v <= 1000.0 and (w > 1000 or h > 1000):
            eff_space = "norm1000"
    return _scale_pair(cx, cy, w, h, coord_space=eff_space)


def parse_grounded_point(
    raw: Any,
    width: int,
    height: int,
    *,
    coord_space: str = "auto",
) -> Optional[Tuple[int, int]]:
    """Parse normalized [0..1], Gemini/Qwen [0..1000] point/box_2d, or pixel coords into clamped (px, py)."""
    w = max(1, int(width))
    h = max(1, int(height))
    obj: Any = raw
    if isinstance(raw, str):
        cleaned = raw.strip()
        m = _JSON_FENCE_RE.search(cleaned)
        if m:
            cleaned = m.group(1).strip()
        try:
            obj = json.loads(cleaned)
        except Exception:
            brace = re.search(r"\{[^{}]+\}", cleaned)
            if not brace:
                return None
            try:
                obj = json.loads(brace.group(0))
            except Exception:
                return None

    # Unwrap single-item list responses (common Gemini box_2d output: [{"box_2d": [...]}])
    if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
        obj = obj[0]

    if isinstance(obj, dict):
        if obj.get("found") is False or obj.get("visible") is False:
            return None

        eff_space = coord_space
        if obj.get("scale") == 1000 or obj.get("normalized_1000") is True:
            eff_space = "norm1000"

        if "box_2d" in obj:
            return _parse_box_center(obj["box_2d"], yx_order=True, w=w, h=h, coord_space=eff_space)
        for xyxy_key in ("box_xyxy", "bbox", "box"):
            if xyxy_key in obj:
                return _parse_box_center(obj[xyxy_key], yx_order=False, w=w, h=h, coord_space=eff_space)

        if "point_2d" in obj:
            pt2 = obj["point_2d"]
            if isinstance(pt2, (list, tuple)) and len(pt2) == 2:
                if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt2):
                    return None
                py_raw, px_raw = float(pt2[0]), float(pt2[1])
                p_space = eff_space if eff_space != "auto" else ("norm1" if max(py_raw, px_raw) <= 1.0 else "norm1000")
                return _scale_pair(px_raw, py_raw, w, h, coord_space=p_space)
            return None

        if "point_1000" in obj:
            pt1k = obj["point_1000"]
            if isinstance(pt1k, (list, tuple)) and len(pt1k) == 2:
                if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt1k):
                    return None
                return _scale_pair(float(pt1k[0]), float(pt1k[1]), w, h, coord_space="norm1000")
            return None

        pt = obj.get("point") or obj.get("pt") or obj.get("xy")
        x_val: Any = None
        y_val: Any = None
        if isinstance(pt, (list, tuple)) and len(pt) == 2:
            x_val, y_val = pt[0], pt[1]
        elif "x" in obj and "y" in obj:
            x_val, y_val = obj["x"], obj["y"]
    elif isinstance(obj, (list, tuple)) and len(obj) == 2:
        eff_space = coord_space
        x_val, y_val = obj[0], obj[1]
    else:
        return None

    if isinstance(x_val, bool) or isinstance(y_val, bool):
        return None
    if not isinstance(x_val, (int, float)) or not isinstance(y_val, (int, float)):
        return None
    return _scale_pair(float(x_val), float(y_val), w, h, coord_space=eff_space)


class PointerGrounder:
    """Fast persistent visual target grounder supporting Dexter HTTP, OpenAI-compatible vision, & Gemini."""

    def __init__(
        self,
        *,
        backend: str = "auto",
        endpoint_url: str = "",
        model: str = "gemini-3.5-flash",
        api_key: Optional[str] = None,
        jpeg_quality: int = DEFAULT_GROUNDER_QUALITY,
        max_edge: int = DEFAULT_GROUNDER_MAX_EDGE,
        timeout_s: float = 4.0,
        client_fn: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.backend = (backend or "auto").strip().lower()
        self.endpoint_url = (endpoint_url or "").strip()
        self.model = (model or "gemini-3.5-flash").strip()
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "").strip()
        self.jpeg_quality = max(20, min(90, int(jpeg_quality)))
        self.max_edge = max(320, int(max_edge))
        self.timeout_s = float(timeout_s)
        self.client_fn = client_fn
        self.last_latency_ms: float = 0.0
        self.last_backend_used: Optional[str] = None
        self._conn_lock = threading.Lock()
        self._conn: Optional[http.client.HTTPConnection] = None
        self._conn_key: Optional[Tuple[str, str]] = None

    def _resolve_openai_config(self) -> Optional[Tuple[str, str, str]]:
        """Resolve `(endpoint_url, api_key, model)` for OpenAI-compatible vision grounding."""
        if self.backend == "openai-grounding" and self.endpoint_url:
            key = (
                self.api_key
                or os.environ.get("OPENROUTER_API_KEY", "").strip()
                or os.environ.get("OPENAI_API_KEY", "").strip()
            )
            return self.endpoint_url, key, (self.model or "grounder")
        or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if or_key:
            model = self.model if "/" in self.model else "google/gemini-2.5-flash"
            return "https://openrouter.ai/api/v1/chat/completions", or_key, model
        oa_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if oa_key:
            model = self.model if (self.model and not self.model.startswith("gemini-")) else "gpt-4o-mini"
            return "https://api.openai.com/v1/chat/completions", oa_key, model
        return None

    def resolved_backends(self) -> list[str]:
        """Return ordered grounding backend chain (`dexter -> gemini-flash-point -> openai-grounding` for `auto`)."""
        if self.backend == "none":
            return []
        if self.backend == "auto":
            chain: list[str] = []
            if self.endpoint_url:
                chain.append("dexter")
            if (self.client_fn is not None or genai is not None) and self.api_key:
                chain.append("gemini-flash-point")
            if self._resolve_openai_config() is not None:
                chain.append("openai-grounding")
            return chain
        if self.backend == "dexter":
            return ["dexter"] if self.endpoint_url else []
        if self.backend == "openai-grounding":
            return ["openai-grounding"] if self._resolve_openai_config() is not None else []
        if self.backend == "gemini-flash-point":
            return ["gemini-flash-point"] if (self.client_fn is not None or (genai is not None and bool(self.api_key))) else []
        return []

    def resolved_backend(self) -> Optional[str]:
        chain = self.resolved_backends()
        return chain[0] if chain else None

    def health_check(self, timeout_s: float = 1.0) -> Dict[str, Any]:
        """Lightweight reachability check (zero screen pixels sent) for Settings Diagnostics."""
        chain = self.resolved_backends()
        primary = chain[0] if chain else None
        t0 = time.perf_counter()
        if primary is None:
            return {
                "backend": self.backend,
                "resolved_backend": None,
                "fallback_chain": [],
                "reachable": False,
                "latency_ms": 0.0,
                "error": "No grounder backend configured",
            }
        if primary == "dexter" or (primary == "openai-grounding" and self.endpoint_url):
            parsed = urlparse(self.endpoint_url)
            host = parsed.hostname
            port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
            if not host:
                return {
                    "backend": self.backend,
                    "resolved_backend": primary,
                    "fallback_chain": chain,
                    "reachable": False,
                    "latency_ms": 0.0,
                    "error": f"Invalid URL: {self.endpoint_url}",
                }
            try:
                with socket.create_connection((host, port), timeout=max(0.1, float(timeout_s))):
                    pass
                return {
                    "backend": self.backend,
                    "resolved_backend": primary,
                    "fallback_chain": chain,
                    "reachable": True,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "error": "",
                }
            except Exception as exc:
                return {
                    "backend": self.backend,
                    "resolved_backend": primary,
                    "fallback_chain": chain,
                    "reachable": False,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "error": f"{exc.__class__.__name__}: {exc}",
                }
        return {
            "backend": self.backend,
            "resolved_backend": primary,
            "fallback_chain": chain,
            "reachable": True,
            "latency_ms": 0.0,
            "error": "",
        }

    def _post_json_keepalive(
        self,
        payload: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
        *,
        endpoint_url: Optional[str] = None,
    ) -> Any:
        target_url = (endpoint_url or self.endpoint_url).strip()
        parsed = urlparse(target_url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid grounder endpoint URL: {target_url!r}")
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        body = json.dumps(payload).encode("utf-8")
        req_headers = {"Content-Type": "application/json", "Connection": "keep-alive"}
        if headers:
            req_headers.update(headers)

        with self._conn_lock:
            key = (scheme, parsed.netloc)
            if self._conn is None or self._conn_key != key:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
                self._conn = cls(parsed.netloc, timeout=self.timeout_s)
                self._conn_key = key

            try:
                if self._conn.sock is None:
                    self._conn.connect()
                    if self._conn.sock is not None:
                        try:
                            self._conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        except OSError:
                            pass
                self._conn.request("POST", path, body=body, headers=req_headers)
                resp = self._conn.getresponse()
                raw = resp.read()
            except Exception:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
                raise
            if resp.status < 200 or resp.status >= 300:
                raise RuntimeError(f"Grounder HTTP {resp.status}")
            return json.loads(raw.decode("utf-8", errors="replace"))

    def _locate_with_backend(
        self,
        mode: str,
        clean_target: str,
        jpg: bytes,
        w: int,
        h: int,
    ) -> Tuple[Optional[Tuple[int, int]], bool]:
        """Run one backend; returns `(point_or_none, explicit_not_found)`."""
        if mode == "dexter":
            headers: Dict[str, str] = {}
            if self.api_key and not is_local_endpoint(self.endpoint_url):
                headers["Authorization"] = f"Bearer {self.api_key}"
            data = self._post_json_keepalive(
                {
                    "target": clean_target,
                    "width": w,
                    "height": h,
                    "image_b64": base64.b64encode(jpg).decode("ascii"),
                },
                headers=headers,
                endpoint_url=self.endpoint_url,
            )
            explicit_miss = isinstance(data, dict) and (data.get("found") is False or data.get("visible") is False)
            return parse_grounded_point(data, w, h), explicit_miss

        if mode == "openai-grounding":
            oa_cfg = self._resolve_openai_config()
            if oa_cfg is None:
                return None, False
            oa_url, oa_key, oa_model = oa_cfg
            b64 = base64.b64encode(jpg).decode("ascii")
            prompt = (
                f"Locate UI element: {clean_target!r}. "
                'Reply ONLY JSON: {"x": float_0_to_1, "y": float_0_to_1} or {"found": false}.'
            )
            headers = {"Authorization": f"Bearer {oa_key}"} if oa_key else {}
            data = self._post_json_keepalive(
                {
                    "model": oa_model,
                    "temperature": 0.0,
                    "max_tokens": 48,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                            ],
                        }
                    ],
                },
                headers=headers,
                endpoint_url=oa_url,
            )
            content = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content", "")
            explicit_miss = '"found": false' in str(content).lower() or '"found":false' in str(content).lower()
            return parse_grounded_point(content, w, h), explicit_miss

        if mode == "gemini-flash-point":
            client = self.client_fn() if self.client_fn is not None else None
            if client is None:
                from jini.brain.client import genai_client

                client = genai_client()
            prompt = (
                f"Locate the center of UI element {clean_target!r}. "
                'Reply strictly with JSON {"x": float_0_to_1, "y": float_0_to_1} or {"found": false}.'
            )
            img_part = (
                gtypes.Part.from_bytes(data=jpg, mime_type="image/jpeg")
                if gtypes is not None
                else {"mime_type": "image/jpeg", "data": jpg}
            )
            resp = client.models.generate_content(
                model=self.model or "gemini-3.5-flash",
                contents=[img_part, prompt],
            )
            text = getattr(resp, "text", "") or ""
            explicit_miss = '"found": false' in text.lower() or '"found":false' in text.lower()
            return parse_grounded_point(text, w, h), explicit_miss

        return None, False

    def locate(self, target: str, frame: Frame) -> Optional[Tuple[int, int]]:
        """Locate visual target in `frame` across configured fallback chain, returning (px, py) or None."""
        chain = self.resolved_backends()
        clean_target = str(target or "").strip()
        if not chain or not clean_target or frame is None:
            return None

        t0 = time.perf_counter()
        jpg, w, h = encode_grounding_jpeg(frame, max_edge=self.max_edge, quality=self.jpeg_quality)
        if not jpg:
            return None

        self.last_backend_used = None
        try:
            for mode in chain:
                try:
                    pt, explicit_miss = self._locate_with_backend(mode, clean_target, jpg, w, h)
                except Exception as exc:
                    log(f"pointer grounder ({mode}) error: {exc.__class__.__name__}: {exc}")
                    continue
                if pt is not None:
                    self.last_backend_used = mode
                    return pt
                if explicit_miss:
                    self.last_backend_used = mode
                    return None
        finally:
            self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
        return None

    def close(self) -> None:
        with self._conn_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None


def build_default_grounder_fn(
    *,
    client_fn: Optional[Callable[[], Any]] = None,
) -> Optional[Callable[[str, Frame], Optional[Tuple[int, int]]]]:
    """Build a reusable HybridResolver `grounder_fn` from `CONFIG`, or return None when unconfigured."""
    grounder = PointerGrounder(
        backend=str(CONFIG.get("pointer_grounder_backend", "auto") or "auto"),
        endpoint_url=str(CONFIG.get("pointer_grounder_url", "") or ""),
        model=str(CONFIG.get("pointer_grounder_model", "gemini-3.5-flash") or "gemini-3.5-flash"),
        jpeg_quality=int(CONFIG.get("pointer_grounder_jpeg_quality", DEFAULT_GROUNDER_QUALITY)),
        max_edge=int(CONFIG.get("pointer_grounder_max_edge", DEFAULT_GROUNDER_MAX_EDGE)),
        client_fn=client_fn,
    )
    if grounder.resolved_backend() is None:
        return None
    return grounder.locate
