#!/usr/bin/env python3
"""
Project Jini — Phase 0 asset pipeline (per Optimized Build Plan, chapter 4.1 / 5).

Turns the raw 10-second genie video into the six transparent state clips the
six-layer overlay needs:

    assets/summon.webm     video 0:00-0:04   (sliced, alpha)
    assets/idle.webm       video 0:04-0:05.8 (sliced, ping-pong loop -> seamless)
    assets/talking.webm    video 0:06-0:09.5 (sliced, alpha)
    assets/listening.webm  generated from the pinned 0:05 pose (procedural sway)
    assets/magic.webm      generated from the pinned 0:05 pose (glow pulse)
    assets/dismiss.webm    reverse of summon  (visual symmetry, free)
    assets/pose.png        the neutral pose with alpha (kept for Phase 4 lip sync)
    assets/genie_alpha.webm  full alpha export (archive, per plan chapter 5)

Background removal strategy: the generated video sits on a flat light-gray
backdrop, so a soft color key with border-connected flood fill gives clean
edges and keeps white highlights inside the character. If you later regenerate
the video on a busy background, key it with CapCut auto-cutout or Rembg first,
export with an alpha channel, and re-run only the slicing stage.

Usage:
    python tools/build_assets.py [--src PATH] [--outdir PATH]

Requires: numpy, pillow, scipy, ffmpeg on PATH.
Windows:  pip install numpy pillow scipy
          winget install Gyan.FFmpeg   (or download ffmpeg-release-essentials)
"""
import argparse
import math
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

FPS = 24
# ---- keying thresholds (tuned for a grainy flat ~rgb(237,237,237) backdrop) ----
# The generated video sits on a light gray sheet with heavy film grain (+/-10..15),
# so a strict flood-fill seed is useless: alpha is driven by colour distance
# everywhere, subject regions are found as whole components, and a component-size
# filter plus hole filling keeps highlights inside the character while grain goes.
T_NEAR = 35.0     # colour distance under this = fully transparent
T_FAR = 75.0      # colour distance over this = fully opaque subject colour
MIN_SPECK = 30    # subject islands smaller than this are grain -> removed
GRAY_CUT = 210    # desaturated pixels darker than this (shadows, dust) -> transparent

parser = argparse.ArgumentParser()
parser.add_argument("--src", default=os.path.join(os.path.dirname(__file__), "..", "assets", "genie.mp4"),
                    help="source video (default: assets/genie.mp4)")
parser.add_argument("--outdir", default=os.path.join(os.path.dirname(__file__), "..", "assets"),
                    help="output directory")
args = parser.parse_args()
SRC = os.path.abspath(args.src)
OUT = os.path.abspath(args.outdir)
WORK = os.path.join(os.path.dirname(OUT), "_asset_work")  # scratch space
RAW = os.path.join(WORK, "raw")       # extracted frames
KEY = os.path.join(WORK, "keyed")     # alpha-keyed frames
os.makedirs(RAW, exist_ok=True)
os.makedirs(KEY, exist_ok=True)
os.makedirs(OUT, exist_ok=True)


def run(cmd):
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, capture_output=True)


def log(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------ 1. extract
def count_frames():
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                               "-count_frames", "-show_entries", "stream=nb_read_frames",
                               "-of", "csv=p=0", SRC], check=True, capture_output=True, text=True)
    return int(probe.stdout.strip())


log("[1/7] extracting frames at 24 fps ...")
expected = count_frames()
frames = sorted(os.listdir(RAW))
if len(frames) != expected:  # resumable: extract only if missing/incomplete
    run(["ffmpeg", "-y", "-v", "error", "-i", SRC,
         "-vf", "scale=1280:720:force_original_aspect_ratio=decrease",
         "-vsync", "0", os.path.join(RAW, "f%04d.png")])
    frames = sorted(os.listdir(RAW))
N = len(frames)
log(f"      {N} frames extracted")

# background color: median of the four corner patches across sampled frames
samples = [frames[i] for i in range(0, N, max(1, N // 12))]
corner_px = []
for name in samples:
    im = np.asarray(Image.open(os.path.join(RAW, name)).convert("RGB"))
    for patch in (im[:48, :48], im[:48, -48:], im[-48:, :48], im[-48:, -48:]):
        corner_px.append(patch.reshape(-1, 3))
BG = np.median(np.concatenate(corner_px), axis=0)
log(f"[2/7] background color = rgb({BG[0]:.0f},{BG[1]:.0f},{BG[2]:.0f})")


# ------------------------------------------------------------------ 2. keying
def key_frame(path_in, path_out):
    rgb = np.asarray(Image.open(path_in).convert("RGB")).astype(np.float32)
    d = np.sqrt(((rgb - BG) ** 2).sum(axis=2))

    # colour-based soft alpha everywhere (grain lives below T_NEAR, subject above T_FAR)
    a_color = np.clip((d - T_NEAR) / (T_FAR - T_NEAR), 0.0, 1.0)

    # subject = whole components of definite subject colour, big enough not to be grain
    cand = a_color > 0.5
    lbl, _ = ndimage.label(cand)
    sizes = np.bincount(lbl.ravel())
    keep = sizes >= MIN_SPECK
    keep[0] = False
    in_subject = keep[lbl]
    # interior highlights (teeth, eyes, blown-out rims) sit inside subject blobs;
    # hole filling keeps them opaque while nothing open to the border gets filled
    in_subject = ndimage.binary_fill_holes(in_subject)

    alpha = np.where(in_subject, 1.0, a_color)

    # shadows and gray dust: desaturated mid/dark grays go transparent even inside
    # subject regions; the saturated blue genie and golden trinkets survive this
    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    gray = ((mx - mn) < 25) & (mx < GRAY_CUT)
    alpha[gray] = 0.0

    # residual grain specks: tiny semi-opaque islands -> 0
    solid = alpha > 0.35
    lbl2, n2 = ndimage.label(solid)
    if n2 > 1:
        sizes2 = np.bincount(lbl2.ravel())
        big2 = sizes2 >= MIN_SPECK
        big2[0] = False
        alpha[~big2[lbl2]] = 0.0

    # feather the edge by ~1 px, then clip invisible grain haze
    alpha = ndimage.uniform_filter(alpha, 3)
    alpha[alpha < 0.12] = 0.0

    out = np.dstack([rgb.astype(np.uint8), (alpha * 255).astype(np.uint8)])
    tmp = path_out + ".tmp.png"
    Image.fromarray(out, "RGBA").save(tmp)
    os.replace(tmp, path_out)
    return alpha


log("[3/7] removing background (soft key + flood fill) ...")
BOX = [10 ** 9, 10 ** 9, -1, -1]
for i, name in enumerate(frames):
    dst = os.path.join(KEY, name)
    done = False
    if os.path.exists(dst):
        try:  # resumable: trust only verified frames
            Image.open(dst).verify()
            done = True
        except Exception:
            os.remove(dst)
    if not done:
        a = key_frame(os.path.join(RAW, name), dst)
        ys, xs = np.where(a > 12)
        if len(xs):
            BOX[0], BOX[1] = min(BOX[0], int(xs.min())), min(BOX[1], int(ys.min()))
            BOX[2], BOX[3] = max(BOX[2], int(xs.max())), max(BOX[3], int(ys.max()))
    if (i + 1) % 60 == 0:
        log(f"      {i + 1}/{N} frames keyed")


# ------------------------------------------------- 3. frame the six states alike
if BOX[2] < 0:  # resumable run: bbox tracked while keying; rebuild if missing
    for name in frames:
        a = np.asarray(Image.open(os.path.join(KEY, name))).astype(np.uint8)[:, :, 3]
        ys, xs = np.where(a > 12)
        if len(xs):
            BOX[0], BOX[1] = min(BOX[0], int(xs.min())), min(BOX[1], int(ys.min()))
            BOX[2], BOX[3] = max(BOX[2], int(xs.max())), max(BOX[3], int(ys.max()))
pad = 14
X0, Y0 = max(0, BOX[0] - pad), max(0, BOX[1] - pad)
X1, Y1 = min(1280, BOX[2] + 1 + pad), min(720, BOX[3] + 1 + pad)
CW, CH = X1 - X0, Y1 - Y0
log(f"[4/7] subject framing: {CW}x{CH} at ({X0},{Y0})")

# upscale modestly if the crop is small, so the overlay stays crisp
SCALE = 1.0 if CH >= 560 else min(1.6, 620.0 / CH)


def load_keyed(i):
    im = Image.open(os.path.join(KEY, frames[i])).convert("RGBA")
    im = im.crop((X0, Y0, X1, Y1))
    if SCALE != 1.0:
        im = im.resize((int(CW * SCALE), int(CH * SCALE)), Image.LANCZOS)
    return im


W, H = load_keyed(120).size
log(f"      clip size {W}x{H}")

# neutral pose (kept for Phase 4 lip-sync and for procedural clips)
POSE = load_keyed(120)
POSE.save(os.path.join(OUT, "pose.png"))


ENC_W = 640  # clips ship at 640x360; the overlay window is ~440 px wide, so this is above display resolution


def encode(name, seq):
    """seq: list of PIL frames -> assets/<name>.webm (VP9 + alpha); resumable"""
    out = os.path.join(OUT, name + ".webm")
    if os.path.exists(out):
        log(f"      {name}.webm exists, skipping")
        return
    seq_dir = os.path.join(WORK, "seq_" + name)
    have = len([f for f in os.listdir(seq_dir) if f.endswith(".png")]) if os.path.isdir(seq_dir) else 0
    if have != len(seq):
        shutil.rmtree(seq_dir, ignore_errors=True)
        os.makedirs(seq_dir)
        for i, im in enumerate(seq):
            if im.width > ENC_W:  # one shared downscale keeps all clips identical
                im = im.resize((ENC_W, int(im.height * ENC_W / im.width)), Image.LANCZOS)
            im.save(os.path.join(seq_dir, "f%05d.png" % i))
    tmp = out.replace(".webm", "") + ".part.webm"  # must end .webm so ffmpeg picks the right muxer
    run(["ffmpeg", "-y", "-v", "error", "-framerate", str(FPS),
         "-i", os.path.join(seq_dir, "f%05d.png"),
         "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "32",
         "-auto-alt-ref", "0", "-deadline", "good", "-cpu-used", "5",
         "-threads", "2", "-f", "webm",
         tmp])
    os.replace(tmp, out)
    log(f"      {name}.webm  ({len(seq)} frames)")


log("[5/7] slicing states ...")
summon_ids = list(range(0, 96))          # 0:00-0:04
idle_ids = list(range(96, 140))          # 0:04-0:05.8
talking_ids = list(range(144, 229))       # 0:06-0:09.5

encode("summon", [load_keyed(i) for i in summon_ids])
# seamless idle: palindrome loop -> ends exactly where it starts
encode("idle", [load_keyed(i) for i in idle_ids + idle_ids[-2:0:-1]])
encode("talking", [load_keyed(i) for i in talking_ids])
encode("dismiss", [load_keyed(i) for i in reversed(summon_ids)])


# ------------------------------------------- 4. procedural LISTENING and MAGIC
def transform(pose, scale, dy, rot=0.0):
    im = pose.rotate(rot, resample=Image.BICUBIC) if abs(rot) > 0.01 else pose
    w, h = im.size
    im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2 + int(dy)), im)
    return canvas


log("[6/7] generating LISTENING (attention sway) and THINKING-MAGIC (glow) ...")
M = 72  # 3 s at 24 fps, whole sine cycles -> perfect loops
listening = [transform(POSE, 1.0 + 0.012 * math.sin(2 * math.pi * 2 * k / M),
                      7 * math.sin(2 * math.pi * 2 * k / M)) for k in range(M)]

glow_src = POSE.convert("RGB").filter(ImageFilter.GaussianBlur(14))
glow_src = Image.merge("RGBA", (*glow_src.split(), POSE.split()[3].filter(ImageFilter.GaussianBlur(14))))
glow_r, glow_g, glow_b, _ = glow_src.split()
glow_tint = Image.merge("RGBA", (glow_r.point(lambda v: min(255, int(v * 0.55 + 110))),
                                glow_g.point(lambda v: int(v * 0.35)),
                                glow_b.point(lambda v: min(255, int(v * 0.85 + 70))),
                                POSE.split()[3]))
magic = []
for k in range(M):
    base = transform(POSE, 1.0 + 0.02 * math.sin(2 * math.pi * 2 * k / M),
                     5 * math.sin(2 * math.pi * 2 * k / M),
                     1.4 * math.sin(2 * math.pi * 2 * k / M))
    amp = 0.30 + 0.70 * (0.5 + 0.5 * math.sin(2 * math.pi * 3 * k / M))
    magic.append(Image.blend(base, glow_tint, 0.28 * amp))

encode("listening", listening)
encode("magic", magic)


# ------------------------------------------------------------- 5. archive alpha
log("[7/7] writing full alpha export (archive for Phase 4) ...")
archive = os.path.join(OUT, "genie_alpha.webm")
if not os.path.exists(archive):
    run(["ffmpeg", "-y", "-v", "error", "-framerate", str(FPS),
         "-i", os.path.join(KEY, "f%04d.png"), "-vf", "scale=854:-2",
         "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "34",
         "-auto-alt-ref", "0", "-deadline", "good", "-cpu-used", "5",
         "-threads", "2", "-f", "webm", archive])

total = sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT)) / 1e6
log(f"done. assets folder = {total:.1f} MB")
log("verify with test_page.html in any browser before wiring anything (plan phase 0 acceptance).")
