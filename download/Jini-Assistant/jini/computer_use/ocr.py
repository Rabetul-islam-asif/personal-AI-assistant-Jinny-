"""Local $0 OCR text grounding fallback (Tesseract TSV or built-in Windows WinRT OcrEngine)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from jini.desktop.frame_ring import Frame

try:
    from PIL import Image
except Exception:
    Image = None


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
    lines = proc.stdout.splitlines()
    for line in lines[1:]:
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


_WINRT_OCR_PS = r"""
param([string]$ImgPath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0].MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { Write-Output '[]'; exit 0 }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$out = @()
foreach ($ln in $res.Lines) {
    foreach ($wd in $ln.Words) {
        $r = $wd.BoundingRect
        $out += @{ text = $wd.Text; x = [int][Math]::Round($r.X); y = [int][Math]::Round($r.Y); w = [int][Math]::Round($r.Width); h = [int][Math]::Round($r.Height) }
    }
}
$stream.Dispose()
ConvertTo-Json -InputObject @($out) -Compress
"""


def _run_winrt_ocr(png_path: str, timeout_s: float = 8.0) -> List[OcrWord]:
    if sys.platform != "win32":
        return []
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINRT_OCR_PS, "-ImgPath", png_path],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    raw = json.loads(proc.stdout.strip())
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    words: List[OcrWord] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        x, y, w, h = int(item.get("x", 0)), int(item.get("y", 0)), int(item.get("w", 0)), int(item.get("h", 0))
        if w > 0 and h > 0:
            words.append(OcrWord(text=txt, x=x, y=y, w=w, h=h))
    return words


def recognize_frame_words(frame: Frame, *, timeout_s: float = 8.0) -> List[OcrWord]:
    """Extract word bounding boxes from `frame` via Tesseract TSV or Windows WinRT OCR."""
    png_path = ""
    try:
        png_path = _write_frame_png(frame)
        if shutil.which("tesseract"):
            words = _run_tesseract_ocr(png_path, timeout_s=min(5.0, timeout_s))
            if words:
                return words
        if sys.platform == "win32":
            return _run_winrt_ocr(png_path, timeout_s=timeout_s)
        return []
    except Exception:
        return []
    finally:
        if png_path and os.path.exists(png_path):
            try:
                os.remove(png_path)
            except Exception:
                pass


def find_text_center(query: str, words: Sequence[OcrWord]) -> Optional[Tuple[int, int]]:
    """Find best matching single word or contiguous multi-word phrase center in OCR output."""
    q_tokens = _norm_tokens(query)
    if not q_tokens or not words:
        return None
    normed = [_norm_tokens(w.text) for w in words]
    # Flatten word tokens -> parent OcrWord index for multi-word phrase matching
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
        # Token prefix/exact best-hit fallback (requires >= 75% query token coverage)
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
