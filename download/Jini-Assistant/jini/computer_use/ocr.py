"""Local $0 OCR text grounding fallback: Tesseract TSV or warm persistent WinRT OcrEngine worker."""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from jini.desktop.frame_ring import Frame

try:
    from PIL import Image
except Exception:
    Image = None

DEFAULT_OCR_TIMEOUT_S = 0.7
DEFAULT_OCR_IDLE_S = 120.0


@dataclass(frozen=True)
class OcrWord:
    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> Tuple[int, int]:
        return int(self.x + max(0, self.w) // 2), int(self.y + max(0, self.h) // 2)


_WORD_CLEAN_RE = re.compile(r"[^\w\u0980-\u09ff]+", re.UNICODE)


def _norm_tokens(text: str) -> List[str]:
    return [t for t in _WORD_CLEAN_RE.split(str(text or "").lower()) if t]


def _write_frame_png(frame: Frame) -> str:
    fd, path = tempfile.mkstemp(prefix="jini_ocr_", suffix=".png")
    os.close(fd)
    if frame.image is not None and hasattr(frame.image, "save"):
        frame.image.save(path, format="PNG")
        return path
    if Image is not None and frame.jpeg_bytes:
        import io

        img = Image.open(io.BytesIO(frame.jpeg_bytes))
        img.save(path, format="PNG")
        return path
    raise RuntimeError("No image pixels available for OCR")


def _run_tesseract_ocr(png_path: str, timeout_s: float = 5.0) -> List[OcrWord]:
    exe = shutil.which("tesseract")
    if not exe:
        return []
    proc = subprocess.run(
        [exe, png_path, "stdout", "--psm", "11", "tsv"],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return []
    words: List[OcrWord] = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 12:
            continue
        txt = parts[11].strip()
        if not txt:
            continue
        try:
            conf = float(parts[10])
            x, y, w, h = int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9])
        except ValueError:
            continue
        if conf < 20.0 or w <= 0 or h <= 0:
            continue
        words.append(OcrWord(text=txt, x=x, y=y, w=w, h=h))
    return words


_WINRT_WORKER_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
[Console]::Out.WriteLine('{"ready":true}')
[Console]::Out.Flush()
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if (-not $line) { continue }
    $req = $line | ConvertFrom-Json
    $id = $req.id
    $imgPath = [string]$req.path
    try {
        if ($null -eq $engine) {
            $resp = @{ id = $id; words = @() }
        } else {
            $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
            $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
            $out = @()
            foreach ($ln in $res.Lines) {
                foreach ($wd in $ln.Words) {
                    $r = $wd.BoundingRect
                    $cleanTxt = ($wd.Text -replace '[\x00-\x1f\x7f]', ' ').Trim()
                    if ($cleanTxt) {
                        $out += @{ text = $cleanTxt; x = [int][Math]::Round($r.X); y = [int][Math]::Round($r.Y); w = [int][Math]::Round($r.Width); h = [int][Math]::Round($r.Height) }
                    }
                }
            }
            $stream.Dispose()
            $resp = @{ id = $id; words = @($out) }
        }
    } catch {
        $resp = @{ id = $id; words = @(); error = $_.Exception.Message }
    }
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $resp -Compress -Depth 4))
    [Console]::Out.Flush()
}
"""


def _parse_words(raw_words: object) -> List[OcrWord]:
    if isinstance(raw_words, dict):
        raw_words = [raw_words]
    if not isinstance(raw_words, list):
        return []
    words: List[OcrWord] = []
    for item in raw_words:
        if not isinstance(item, dict):
            continue
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        x = int(item.get("x", 0))
        y = int(item.get("y", 0))
        w = int(item.get("w", 0))
        h = int(item.get("h", 0))
        if w > 0 and h > 0:
            words.append(OcrWord(text=txt, x=x, y=y, w=w, h=h))
    return words


class WinRtOcrWorker:
    """Warm persistent PowerShell WinRT OCR worker (id-correlated, idle TTL, hard timeout)."""

    def __init__(
        self,
        *,
        idle_ttl_s: float = DEFAULT_OCR_IDLE_S,
        timeout_s: float = DEFAULT_OCR_TIMEOUT_S,
    ) -> None:
        self._idle_ttl_s = max(5.0, float(idle_ttl_s))
        self._timeout_s = max(0.1, float(timeout_s))
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._next_id = 0
        self._idle_timer: Optional[threading.Timer] = None

    @property
    def is_alive(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _cancel_idle_locked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _schedule_idle_locked(self) -> None:
        self._cancel_idle_locked()
        t = threading.Timer(self._idle_ttl_s, self.stop)
        t.daemon = True
        t.start()
        self._idle_timer = t

    def _kill_locked(self) -> None:
        self._cancel_idle_locked()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass

    def _read_line_timeout(self, proc: subprocess.Popen[str], timeout_s: float) -> Optional[str]:
        result: List[Optional[str]] = [None]

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                result[0] = proc.stdout.readline()
            except Exception:
                result[0] = None

        thr = threading.Thread(target=_reader, daemon=True)
        thr.start()
        thr.join(timeout=timeout_s)
        if thr.is_alive():
            return None
        return result[0]

    def _ensure_started_locked(self) -> Optional[subprocess.Popen[str]]:
        if sys.platform != "win32":
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._kill_locked()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINRT_WORKER_PS],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
            ready = self._read_line_timeout(proc, 4.0)
            if not ready or '"ready":true' not in ready:
                try:
                    proc.kill()
                except Exception:
                    pass
                return None
            self._proc = proc
            return proc
        except Exception:
            return None

    def recognize(self, png_path: str, *, timeout_s: Optional[float] = None) -> List[OcrWord]:
        eff_timeout = self._timeout_s if timeout_s is None else max(0.1, float(timeout_s))
        with self._lock:
            self._cancel_idle_locked()
            proc = self._ensure_started_locked()
            if proc is None or proc.stdin is None:
                return []
            self._next_id += 1
            req_id = self._next_id
            payload = json.dumps({"id": req_id, "path": png_path})
            try:
                proc.stdin.write(payload + "\n")
                proc.stdin.flush()
            except Exception:
                self._kill_locked()
                return []

            raw_line = self._read_line_timeout(proc, eff_timeout)
            if not raw_line:
                # Timed out or pipe died: kill worker so later requests never stall behind stale work.
                self._kill_locked()
                return []
            try:
                resp = json.loads(raw_line.strip(), strict=False)
            except Exception:
                self._kill_locked()
                return []
            if resp.get("id") != req_id:
                self._kill_locked()
                return []
            self._schedule_idle_locked()
            return _parse_words(resp.get("words"))

    def stop(self) -> None:
        with self._lock:
            self._kill_locked()


_shared_worker = WinRtOcrWorker()
atexit.register(_shared_worker.stop)

# Short cache for repeated misses on the exact same unchanged frame digest.
_miss_cache_lock = threading.Lock()
_digest_misses: dict[str, int] = {}
_word_cache: dict[str, List[OcrWord]] = {}


def shutdown_ocr_worker() -> None:
    """Stop the shared warm WinRT OCR worker cleanly."""
    _shared_worker.stop()


def recognize_frame_words(
    frame: Frame,
    *,
    timeout_s: float = DEFAULT_OCR_TIMEOUT_S,
    worker: Optional[WinRtOcrWorker] = None,
) -> List[OcrWord]:
    """Extract word bounding boxes from `frame` via Tesseract TSV or warm WinRT OCR worker."""
    digest = str(getattr(frame, "digest", "") or "")
    if digest:
        with _miss_cache_lock:
            if digest in _word_cache:
                return list(_word_cache[digest])
            if _digest_misses.get(digest, 0) >= 2:
                return []

    png_path = ""
    words: List[OcrWord] = []
    try:
        png_path = _write_frame_png(frame)
        if shutil.which("tesseract"):
            words = _run_tesseract_ocr(png_path, timeout_s=min(2.0, max(0.2, timeout_s)))
        if not words and sys.platform == "win32":
            eff_worker = worker if worker is not None else _shared_worker
            words = eff_worker.recognize(png_path, timeout_s=timeout_s)
    except Exception:
        words = []
    finally:
        if png_path and os.path.exists(png_path):
            try:
                os.remove(png_path)
            except Exception:
                pass

    if digest:
        with _miss_cache_lock:
            if words:
                if len(_word_cache) >= 8:
                    _word_cache.pop(next(iter(_word_cache)))
                _word_cache[digest] = list(words)
                _digest_misses.pop(digest, None)
            else:
                if len(_digest_misses) >= 16:
                    _digest_misses.pop(next(iter(_digest_misses)))
                _digest_misses[digest] = _digest_misses.get(digest, 0) + 1
    return words


def find_text_center(query: str, words: Sequence[OcrWord]) -> Optional[Tuple[int, int]]:
    """Find best matching single word or contiguous multi-word phrase center in OCR output."""
    q_tokens = _norm_tokens(query)
    if not q_tokens or not words:
        return None
    normed = [_norm_tokens(w.text) for w in words]
    flat: List[Tuple[str, OcrWord]] = []
    for toks, wd in zip(normed, words):
        for tok in toks:
            flat.append((tok, wd))
    if not flat:
        return None

    q_len = len(q_tokens)
    best_span: Optional[Tuple[float, List[OcrWord]]] = None
    for i in range(len(flat) - q_len + 1):
        window = [flat[i + j][0] for j in range(q_len)]
        if window == q_tokens:
            span_words = [flat[i + j][1] for j in range(q_len)]
            score = 1.0 + (0.01 * q_len)
            if best_span is None or score > best_span[0]:
                best_span = (score, span_words)
            break

    if best_span is None:
        matched_words: List[OcrWord] = []
        for q_tok in q_tokens:
            hit = next(
                (
                    wd
                    for tok, wd in flat
                    if tok == q_tok or (len(q_tok) >= 3 and (tok.startswith(q_tok) or q_tok.startswith(tok)))
                ),
                None,
            )
            if hit is not None:
                matched_words.append(hit)
        if len(matched_words) >= max(1, int((q_len * 3 + 3) // 4)):
            best_span = (len(matched_words) / float(q_len), matched_words)

    if best_span is None:
        return None
    span = best_span[1]
    x0 = min(w.x for w in span)
    y0 = min(w.y for w in span)
    x1 = max(w.x + w.w for w in span)
    y1 = max(w.y + w.h for w in span)
    return int((x0 + x1) // 2), int((y0 + y1) // 2)


def build_local_ocr_grounder(
    ocr_words_fn: Optional[Callable[[Frame], Sequence[OcrWord]]] = None,
) -> Callable[[str, Frame], Optional[Tuple[int, int]]]:
    """Return a HybridResolver-compatible local OCR grounder `(target, frame) -> (px, py) | None`."""
    reader = ocr_words_fn or recognize_frame_words

    def _locate(target: str, frame: Frame) -> Optional[Tuple[int, int]]:
        if not target or frame is None:
            return None
        words = reader(frame)
        return find_text_center(target, words)

    return _locate
