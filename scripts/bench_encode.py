"""Benchmark vp9/vp8 alpha encode settings on a 12-frame sample."""
import subprocess, time, os, shutil

SRC = "/home/z/my-project/download/Jini-Assistant/_asset_work/seq_summon"
SAMPLE = "/tmp/jini_work/bench"
shutil.rmtree(SAMPLE, ignore_errors=True)
os.makedirs(SAMPLE)
for i in range(12):
    shutil.copy(os.path.join(SRC, "f%05d.png" % i), os.path.join(SAMPLE, "f%05d.png" % i))

tests = {
    "vp9 good cu5": ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "5"],
    "vp9 good cu8": ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "8"],
    "vp9 realtime cu8": ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-rt", "1"],
    "vp8 cu5": ["-c:v", "libvpx", "-deadline", "good", "-cpu-used", "5", "-auto-alt-ref", "0"],
    "vp8 realtime cu8": ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-auto-alt-ref", "0", "-rt", "1"],
}
for name, opts in tests.items():
    out = f"/tmp/jini_work/bench_{name.replace(' ', '_')}.webm"
    t = time.time()
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", "24", "-i", f"{SAMPLE}/f%05d.png",
                        *opts, "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "32",
                        "-threads", "2", out], capture_output=True, text=True)
    dt = time.time() - t
    size = os.path.getsize(out) if os.path.exists(out) else 0
    print(f"{name:18s} rc={r.returncode:3d} {dt:6.1f}s for 12f  size={size/1024:6.0f}KB  {r.stderr.strip()[:120]}")
