"""Phase 0 acceptance checks for the built Jini assets (correct VPX alpha decode)."""
import subprocess, os
import numpy as np
from PIL import Image

A = "/home/z/my-project/download/Jini-Assistant/assets"
FF = "ffmpeg"
ok = True


def probe(name):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                       "stream=width,height:format=duration", "-of", "csv=p=0",
                       f"{A}/{name}.webm"], check=True, capture_output=True, text=True)
    lines = r.stdout.strip().split("\n")
    w, h = lines[0].replace('"', "").split(",")
    dur = lines[1] if len(lines) > 1 else "?"
    return w, h, dur


def frame(name, which, n=None):
    """Decode first ('first') or last ('last') frame via the VPX decoder (alpha-capable)."""
    out = f"/tmp/jini_work/acc_{name}_{which}.png"
    if which == "first":
        subprocess.run([FF, "-v", "error", "-c:v", "libvpx-vp9", "-i", f"{A}/{name}.webm",
                        "-vf", "select=eq(n\\,0)", "-frames:v", "1", "-pix_fmt", "rgba",
                        "-update", "1", "-y", out], check=True)
    else:
        subprocess.run([FF, "-v", "error", "-c:v", "libvpx-vp9", "-i", f"{A}/{name}.webm",
                        "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", "-pix_fmt", "rgba",
                        "-update", "1", "-y", out], check=True)
    return np.asarray(Image.open(out).convert("RGBA"))


def count(name):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                        "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0",
                        f"{A}/{name}.webm"], check=True, capture_output=True, text=True)
    return int(r.stdout.strip())


print(f"{'clip':11s} {'size':10s} {'dur':5s} {'cornerA':8s} {'opaque%':8s} notes")
for name, seam in [("summon", False), ("idle", True), ("talking", False),
                   ("listening", True), ("magic", True), ("dismiss", False)]:
    w, h, dur = probe(name)
    f = frame(name, "first")
    corner = f[:10, :10, 3].mean()
    frac = (f[..., 3] > 128).mean() * 100
    notes = []
    if corner > 15:
        notes.append("CORNER NOT TRANSPARENT")
        ok = False
    if seam:
        n = count(name)
        l = frame(name, "last", n=n - 1)
        diff = np.abs(f.astype(int)[..., 3] - l.astype(int)[..., 3]).mean()
        notes.append(f"seam Δ {diff:.2f} (frame {n - 1} vs 0, wraps to source 96)")
        if diff > 12:
            notes.append("SEAM VISIBLE?")
            ok = False
    if frac < 1 and name != "summon":
        notes.append("EMPTY FRAME?")
    print(f"{name:11s} {w}x{h:7s} {float(dur[:5]):5.1f} {corner:8.1f} {frac:8.1f} {' '.join(notes)}")

f0 = frame("summon", "first")
print(f"\nsummon frame 0 (fade-in start): transparent {(f0[...,3]<10).mean()*100:.0f}%")
p = np.asarray(Image.open(f"{A}/pose.png").convert("RGBA"))
print(f"pose.png {p.shape[1]}x{p.shape[0]}  opaque {(p[...,3]>128).mean()*100:.0f}%  "
      f"corner {p[:10,:10,3].mean():.0f}")
print("\nVERDICT:", "PASS" if ok else "FAIL")
