#!/usr/bin/env python3
"""
Rebuilds assets/idle.webm as a 100% forward-only temporal cross-dissolve loop.
Eliminates the previous palindrome ping-pong / boomerang reverse playback.
"""
import math
import os
import shutil
import subprocess

import imageio_ffmpeg
from PIL import Image

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
GENIE_ALPHA = os.path.join(ASSETS_DIR, "genie_alpha.webm")
OUT_IDLE = os.path.join(ASSETS_DIR, "idle.webm")
WORK_DIR = os.path.join(BASE_DIR, "_seamless_idle_work")

FPS = 24
ENC_W = 640

def rebuild_seamless_idle():
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    if os.path.exists(WORK_DIR):
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    raw_dir = os.path.join(WORK_DIR, "raw")
    out_dir = os.path.join(WORK_DIR, "loop_frames")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    print(f"[loop] Extracting forward idle frames from {GENIE_ALPHA}...")
    # Extract 2.0s of forward motion (frames 96-143, 48 frames)
    cmd = [
        ffmpeg, "-y", "-ss", "00:00:04.0", "-t", "00:00:02.0",
        "-i", GENIE_ALPHA, "-pix_fmt", "rgba",
        os.path.join(raw_dir, "f%04d.png")
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    raw_files = sorted([os.path.join(raw_dir, f) for f in os.listdir(raw_dir) if f.endswith(".png")])
    N = len(raw_files)
    print(f"[loop] Loaded {N} raw forward frames")

    K = 12  # 0.5s overlap crossfade window
    M = N - K  # 36 frames loop period (1.5s)
    raw_imgs = [Image.open(f).convert("RGBA") for f in raw_files]

    # Generate the forward-only cross-dissolved loop period
    period_frames = []
    for i in range(M):
        if i < K:
            # Cosine ease: 0.0 to 1.0
            w = 0.5 * (1.0 - math.cos(math.pi * i / K))
            f_tail = raw_imgs[M + i]
            f_head = raw_imgs[i]
            blended = Image.blend(f_tail, f_head, w)
            period_frames.append(blended)
        else:
            period_frames.append(raw_imgs[i])

    # Extend to a 72-frame (3.0s) master loop by repeating the seamless period twice
    # Both transitions (middle and wrap-around) are mathematically continuous
    master_loop = period_frames + period_frames
    print(f"[loop] Generated {len(master_loop)} seamless loop frames (3.0s @ 24fps)")

    # Resize to standard ENC_W (640x363)
    for idx, img in enumerate(master_loop):
        h = int(img.height * ENC_W / img.width)
        scaled = img.resize((ENC_W, h), Image.LANCZOS)
        scaled.save(os.path.join(out_dir, f"frame_{idx:04d}.png"))

    # Encode with VP9 yuva420p transparent alpha
    temp_webm = os.path.join(WORK_DIR, "idle_temp.webm")
    enc_cmd = [
        ffmpeg, "-y", "-framerate", str(FPS),
        "-i", os.path.join(out_dir, "frame_%04d.png"),
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
        "-b:v", "0", "-crf", "30",
        "-auto-alt-ref", "0", "-deadline", "good", "-cpu-used", "5",
        "-threads", "2", "-f", "webm",
        temp_webm
    ]
    print("[loop] Encoding with libvpx-vp9 yuva420p...")
    subprocess.run(enc_cmd, check=True)

    # Backup old idle.webm if needed and replace
    if os.path.exists(OUT_IDLE):
        backup = OUT_IDLE + ".bak"
        if not os.path.exists(backup):
            shutil.copy2(OUT_IDLE, backup)
    shutil.move(temp_webm, OUT_IDLE)
    print(f"[loop] Replaced {OUT_IDLE} with seamless forward-only loop! Size: {os.path.getsize(OUT_IDLE)} bytes")

    # Cleanup work dir
    shutil.rmtree(WORK_DIR, ignore_errors=True)

if __name__ == "__main__":
    rebuild_seamless_idle()
