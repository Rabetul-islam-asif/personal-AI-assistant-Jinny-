"""Numeric analysis of genie video frames: background color clusters, subject mask sanity."""
import glob
import numpy as np
from PIL import Image

files = sorted(glob.glob("/tmp/jini_work/frames/sample_*.png"))
print(f"{len(files)} frames\n")

for f in files:
    img = np.asarray(Image.open(f).convert("RGB")).astype(np.float32)
    h, w, _ = img.shape
    # corners: 60x60 patches
    patches = {
        "TL": img[:60, :60], "TR": img[:60, -60:],
        "BL": img[-60:, :60], "BR": img[-60:, -60:],
    }
    print(f.split('/')[-1], "corners:", {k: f"rgb({v[...,0].mean():.0f},{v[...,1].mean():.0f},{v[...,2].mean():.0f})"
                                          for k, v in patches.items()})
    # saturation & luminance stats
    mx = img.max(axis=2); mn = img.min(axis=2)
    sat = np.where(mx > 0, (mx - mn), 0)
    desat = (sat < 18) & (mx > 120)   # light gray-white pixels
    print(f"   desaturated-light fraction: {desat.mean()*100:.1f}%")
    # center region color (subject)
    c = img[h//4:3*h//4, w//4:3*w//4]
    print(f"   center avg rgb({c[...,0].mean():0f},{c[...,1].mean():0f},{c[...,2].mean():0f})  "
          f"center blue-dominant frac: {((c[...,2]-c[...,0] > 40)).mean()*100:.0f}%")
    # border strip color histogram top rows
    top = img[:20].reshape(-1, 3)
    uniq = np.unique((top // 32).astype(np.uint8), axis=0)
    print(f"   top-strip quantized colors: {len(uniq)}")
    print()
