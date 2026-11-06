"""Quick validation of the new colour-key algorithm on a few frames."""
import numpy as np
from PIL import Image
from scipy import ndimage

T_NEAR, T_FAR, MIN_SPECK, GRAY_CUT = 35.0, 75.0, 30, 210
RAW = "/home/z/my-project/download/Jini-Assistant/_asset_work/raw"

# bg estimate same as pipeline
corner_px = []
for n in range(0, 240, 20):
    im = np.asarray(Image.open(f"{RAW}/f{n+1:04d}.png").convert("RGB"))
    for p in (im[:48, :48], im[:48, -48:], im[-48:, :48], im[-48:, -48:]):
        corner_px.append(p.reshape(-1, 3))
BG = np.median(np.concatenate(corner_px), axis=0)
print("BG =", BG)

for n in [0, 48, 96, 120, 168, 200, 239]:
    rgb = np.asarray(Image.open(f"{RAW}/f{n+1:04d}.png").convert("RGB")).astype(np.float32)
    d = np.sqrt(((rgb - BG) ** 2).sum(axis=2))
    a_color = np.clip((d - T_NEAR) / (T_FAR - T_NEAR), 0.0, 1.0)
    cand = a_color > 0.5
    lbl, _ = ndimage.label(cand)
    sizes = np.bincount(lbl.ravel())
    keep = sizes >= MIN_SPECK
    keep[0] = False
    in_subject = ndimage.binary_fill_holes(keep[lbl])
    alpha = np.where(in_subject, 1.0, a_color)
    mx, mn = rgb.max(axis=2), rgb.min(axis=2)
    alpha[((mx - mn) < 25) & (mx < GRAY_CUT)] = 0.0
    solid = alpha > 0.35
    lbl2, n2 = ndimage.label(solid)
    if n2 > 1:
        s2 = np.bincount(lbl2.ravel())
        b2 = s2 >= MIN_SPECK
        b2[0] = False
        alpha[~b2[lbl2]] = 0.0
    alpha = ndimage.uniform_filter(alpha, 3)
    c = alpha[:10, :10].mean()
    frac = (alpha > 0.5).mean()
    # bbox
    ys, xs = np.where(alpha > 0.05)
    bb = f"({xs.min()},{ys.min()})-({xs.max()},{ys.max()})" if len(xs) else "empty"
    print(f"frame {n:3d}: corner alpha {c:6.2f}  opaque {frac*100:5.1f}%  bbox {bb}")
