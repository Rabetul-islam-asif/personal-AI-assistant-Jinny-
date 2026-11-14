#!/usr/bin/env python3
"""
Rebuilds all Project Jini video assets with:
1. Edge defringing (unmixing light-gray background to eliminate the milky halo against dark UI).
2. 100% forward-only cosine cross-dissolve loops on both IDLE and TALKING (no jumps, no seams).
3. Uniform pixel dimensions (640x360) across all six states (no resize jitter).
4. Full VP9 yuva420p alpha transparency on every clip.
"""
import math
import os
import shutil
import subprocess

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
SRC_MP4 = os.path.join(ASSETS_DIR, "genie.mp4")
WORK = os.path.join(BASE_DIR, "_asset_perfect_work")
RAW = os.path.join(WORK, "raw")
KEY = os.path.join(WORK, "keyed")

FFMPEG = os.path.join(BASE_DIR, ".venv", "Lib", "site-packages", "imageio_ffmpeg", "binaries", "ffmpeg-win-x86_64-v9.0.2.exe")
if not os.path.exists(FFMPEG):
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

FPS = 24
ENC_W = 640
ENC_H = 360

T_NEAR = 35.0
T_FAR = 75.0
MIN_SPECK = 30
GRAY_CUT = 210

def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)

def log(msg):
    print(msg, flush=True)

def main():
    os.makedirs(RAW, exist_ok=True)
    os.makedirs(KEY, exist_ok=True)

    log("[1/6] Extracting 240 frames from genie.mp4 ...")
    raw_files = sorted([f for f in os.listdir(RAW) if f.endswith(".png")])
    if len(raw_files) < 240:
        run([FFMPEG, "-y", "-i", SRC_MP4,
             "-vf", "scale=1280:720:force_original_aspect_ratio=decrease",
             "-fps_mode", "passthrough", os.path.join(RAW, "f%04d.png")])
        raw_files = sorted([f for f in os.listdir(RAW) if f.endswith(".png")])
    N = len(raw_files)
    log(f"      Extracted {N} frames")

    log("[2/6] Sampling background color ...")
    samples = [raw_files[i] for i in range(0, N, max(1, N // 12))]
    corner_px = []
    for name in samples:
        im = np.asarray(Image.open(os.path.join(RAW, name)).convert("RGB"))
        for patch in (im[:48, :48], im[:48, -48:], im[-48:, :48], im[-48:, -48:]):
            corner_px.append(patch.reshape(-1, 3))
    BG = np.median(np.concatenate(corner_px), axis=0)
    log(f"      Background RGB = rgb({BG[0]:.1f}, {BG[1]:.1f}, {BG[2]:.1f})")

    log("[3/6] Keying and de-fringing frames ...")
    box = [10 ** 9, 10 ** 9, -1, -1]
    for i, name in enumerate(raw_files):
        dst = os.path.join(KEY, name)
        if not os.path.exists(dst):
            rgb = np.asarray(Image.open(os.path.join(RAW, name)).convert("RGB")).astype(np.float32)
            d = np.sqrt(((rgb - BG) ** 2).sum(axis=2))
            a_color = np.clip((d - T_NEAR) / (T_FAR - T_NEAR), 0.0, 1.0)

            cand = a_color > 0.5
            lbl, _ = ndimage.label(cand)
            sizes = np.bincount(lbl.ravel())
            keep = sizes >= MIN_SPECK
            keep[0] = False
            in_subject = keep[lbl]
            in_subject = ndimage.binary_fill_holes(in_subject)

            alpha = np.where(in_subject, 1.0, a_color)
            mx = rgb.max(axis=2)
            mn = rgb.min(axis=2)
            gray = ((mx - mn) < 25) & (mx < GRAY_CUT)
            alpha[gray] = 0.0

            solid = alpha > 0.35
            lbl2, n2 = ndimage.label(solid)
            if n2 > 1:
                sizes2 = np.bincount(lbl2.ravel())
                big2 = sizes2 >= MIN_SPECK
                big2[0] = False
                alpha[~big2[lbl2]] = 0.0

            alpha = ndimage.uniform_filter(alpha, 3)
            alpha[alpha < 0.12] = 0.0

            # DE-FRINGE: unmix background from edge pixels to kill gray matte halo
            clean_rgb = np.zeros_like(rgb)
            for ch in range(3):
                clean_rgb[..., ch] = (rgb[..., ch] - (1.0 - alpha) * BG[ch]) / np.maximum(alpha, 0.05)
            clean_rgb = np.clip(clean_rgb, 0, 255)
            clean_rgb[alpha < 0.12] = 0.0

            out = np.dstack([clean_rgb.astype(np.uint8), (alpha * 255).astype(np.uint8)])
            Image.fromarray(out, "RGBA").save(dst)

        # Track bounding box
        a_map = np.asarray(Image.open(dst).convert("RGBA"))[..., 3]
        ys, xs = np.where(a_map > 15)
        if len(xs):
            box[0], box[1] = min(box[0], int(xs.min())), min(box[1], int(ys.min()))
            box[2], box[3] = max(box[2], int(xs.max())), max(box[3], int(ys.max()))

        if (i + 1) % 60 == 0:
            log(f"      {i + 1}/{N} frames processed")

    pad = 14
    X0, Y0 = max(0, box[0] - pad), max(0, box[1] - pad)
    X1, Y1 = min(1280, box[2] + 1 + pad), min(720, box[3] + 1 + pad)
    CW, CH = X1 - X0, Y1 - Y0
    log(f"[4/6] Subject framing crop: {CW}x{CH} at ({X0}, {Y0})")

    def load_frame(i):
        im = Image.open(os.path.join(KEY, raw_files[i])).convert("RGBA")
        im = im.crop((X0, Y0, X1, Y1))
        return im.resize((ENC_W, ENC_H), Image.LANCZOS)

    # Save neutral pose
    pose_img = load_frame(120)
    pose_img.save(os.path.join(ASSETS_DIR, "pose.png"))
    log("      Saved clean neutral pose.png")

    def encode_clip(name, pil_frames):
        seq_dir = os.path.join(WORK, "seq_" + name)
        shutil.rmtree(seq_dir, ignore_errors=True)
        os.makedirs(seq_dir, exist_ok=True)
        for idx, img in enumerate(pil_frames):
            img.save(os.path.join(seq_dir, f"f{idx:05d}.png"))
        out_path = os.path.join(ASSETS_DIR, f"{name}.webm")
        tmp_path = os.path.join(WORK, f"{name}_tmp.webm")
        cmd = [
            FFMPEG, "-y", "-framerate", str(FPS),
            "-i", os.path.join(seq_dir, "f%05d.png"),
            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
            "-b:v", "0", "-crf", "30",
            "-auto-alt-ref", "0", "-deadline", "good", "-cpu-used", "5",
            "-threads", "4", "-f", "webm",
            tmp_path
        ]
        run(cmd)
        shutil.move(tmp_path, out_path)
        log(f"      -> {name}.webm ({len(pil_frames)} frames, {os.path.getsize(out_path)} bytes)")

    log("[5/6] Building states with seamless cosine loops ...")

    # 1. Summon (0:00 to 0:04, 96 frames)
    summon_frames = [load_frame(i) for i in range(0, 96)]
    encode_clip("summon", summon_frames)

    # 2. Idle (96 to 144, 48 frames, crossfaded with cosine window into 72 frames seamless loop)
    raw_idle = [load_frame(i) for i in range(96, 144)]
    K_idle = 12
    M_idle = len(raw_idle) - K_idle # 36 frames
    idle_period = []
    for i in range(M_idle):
        if i < K_idle:
            w = 0.5 * (1.0 - math.cos(math.pi * i / K_idle))
            idle_period.append(Image.blend(raw_idle[M_idle + i], raw_idle[i], w))
        else:
            idle_period.append(raw_idle[i])
    idle_loop = idle_period + idle_period # 72 frames (~3.0s)
    encode_clip("idle", idle_loop)

    # 3. Talking (144 to 229, 85 frames, crossfaded with cosine window into 71 frames seamless loop)
    raw_talk = [load_frame(i) for i in range(144, 229)]
    K_talk = 14
    M_talk = len(raw_talk) - K_talk # 71 frames (~3.0s)
    talk_period = []
    for i in range(M_talk):
        if i < K_talk:
            w = 0.5 * (1.0 - math.cos(math.pi * i / K_talk))
            talk_period.append(Image.blend(raw_talk[M_talk + i], raw_talk[i], w))
        else:
            talk_period.append(raw_talk[i])
    encode_clip("talking", talk_period)

    # 4. Dismiss (reversed summon)
    encode_clip("dismiss", list(reversed(summon_frames)))

    log("[6/6] Building procedural listening and magic states ...")
    # Procedural listening (gentle attention sway, 72 frames)
    M_proc = 72
    listening = []
    for k in range(M_proc):
        scale = 1.0 + 0.012 * math.sin(2 * math.pi * 2 * k / M_proc)
        dy = 7 * math.sin(2 * math.pi * 2 * k / M_proc)
        sw = int(ENC_W * scale)
        sh = int(ENC_H * scale)
        im = pose_img.resize((sw, sh), Image.LANCZOS)
        canvas = Image.new("RGBA", (ENC_W, ENC_H), (0, 0, 0, 0))
        canvas.paste(im, ((ENC_W - sw) // 2, (ENC_H - sh) // 2 + int(dy)), im)
        listening.append(canvas)
    encode_clip("listening", listening)

    # Procedural magic / thinking (ethereal pulse + gentle float, 72 frames)
    glow_src = pose_img.convert("RGB").filter(ImageFilter.GaussianBlur(14))
    glow_src = Image.merge("RGBA", (*glow_src.split(), pose_img.split()[3].filter(ImageFilter.GaussianBlur(14))))
    gr, gg, gb, _ = glow_src.split()
    glow_tint = Image.merge("RGBA", (
        gr.point(lambda v: min(255, int(v * 0.55 + 110))),
        gg.point(lambda v: int(v * 0.35)),
        gb.point(lambda v: min(255, int(v * 0.85 + 70))),
        pose_img.split()[3]
    ))
    magic = []
    for k in range(M_proc):
        scale = 1.0 + 0.02 * math.sin(2 * math.pi * 2 * k / M_proc)
        dy = 5 * math.sin(2 * math.pi * 2 * k / M_proc)
        rot = 1.4 * math.sin(2 * math.pi * 2 * k / M_proc)
        base = pose_img.rotate(rot, resample=Image.BICUBIC)
        sw = int(ENC_W * scale)
        sh = int(ENC_H * scale)
        base = base.resize((sw, sh), Image.LANCZOS)
        canvas = Image.new("RGBA", (ENC_W, ENC_H), (0, 0, 0, 0))
        canvas.paste(base, ((ENC_W - sw) // 2, (ENC_H - sh) // 2 + int(dy)), base)
        amp = 0.30 + 0.70 * (0.5 + 0.5 * math.sin(2 * math.pi * 3 * k / M_proc))
        magic.append(Image.blend(canvas, glow_tint, 0.28 * amp))
    encode_clip("magic", magic)

    log("ALL 6 ASSETS SUCCESSFULLY REBUILT!")

if __name__ == "__main__":
    main()
