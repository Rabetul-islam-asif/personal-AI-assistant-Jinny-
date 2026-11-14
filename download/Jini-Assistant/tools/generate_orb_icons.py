import math
import os

from PIL import Image, ImageDraw, ImageFilter

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")


def generate_siri_glass_orb(size=256):
    """Procedurally renders a photorealistic 3D Siri-style crystal glass orb with iridescent light."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    center = size / 2.0
    radius = (size / 2.0) - 14

    # 1. Outer ambient bloom/glow
    glow_radius = radius + 10
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    for r in range(int(glow_radius), int(radius - 5), -1):
        alpha = int(120 * (1.0 - (r - radius) / 15.0)) if r > radius else 120
        alpha = max(0, min(140, alpha))
        glow_draw.ellipse(
            [center - r, center - r, center + r, center + r],
            fill=(0, 210, 255, alpha // 3)
        )
    glow = glow.filter(ImageFilter.GaussianBlur(8))
    img.paste(glow, (0, 0), glow)

    # 2. Base crystal glass sphere (multi-stop spherical gradient)
    sphere = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pixels = sphere.load()

    for y in range(size):
        for x in range(size):
            dx = (x - center) / radius
            dy = (y - center) / radius
            dist_sq = dx * dx + dy * dy

            if dist_sq <= 1.0:
                dist = math.sqrt(dist_sq)
                # 3D spherical normal
                dz = math.sqrt(max(0.0, 1.0 - dist_sq))

                # Light ribbon color blending (Cyan, Violet, Magenta, Blue)
                angle = math.atan2(dy, dx)
                wave1 = math.sin(angle * 2.0 + dist * 3.0) * 0.5 + 0.5
                wave2 = math.cos(angle * 3.0 - dist * 4.0) * 0.5 + 0.5

                # Blend iridescent hues:
                # Cyan (0, 240, 255), Violet (120, 40, 220), Magenta (255, 0, 130), Deep Blue (10, 25, 70)
                r_col = int(10 * (1 - wave1) + 255 * wave1 * wave2 + 120 * (1 - wave2))
                g_col = int(30 * (1 - wave1) + 220 * wave2 + 40 * (1 - wave2))
                b_col = int(90 * (1 - wave1) + 255 * (1 - wave2) + 240 * wave1)

                # Core luminescence boost at center
                core = max(0.0, 1.0 - dist * 1.5) ** 2
                r_col = min(255, int(r_col + 255 * core * 0.8))
                g_col = min(255, int(g_col + 255 * core * 0.85))
                b_col = min(255, int(b_col + 255 * core * 0.95))

                # Fresnel rim glow (edges glow brighter)
                fresnel = (1.0 - dz) ** 2.2
                r_col = min(255, int(r_col + 100 * fresnel))
                g_col = min(255, int(g_col + 220 * fresnel))
                b_col = min(255, int(b_col + 255 * fresnel))

                # Anti-aliased outer edge
                edge_alpha = 1.0
                if dist > 0.96:
                    edge_alpha = max(0.0, (1.0 - dist) / 0.04)

                alpha = int(255 * edge_alpha)
                pixels[x, y] = (r_col, g_col, b_col, alpha)

    img.paste(sphere, (0, 0), sphere)

    # 3. Specular crescent highlight on top-left (3D glass reflection)
    specular = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    spec_draw = ImageDraw.Draw(specular)
    spec_box = [
        center - radius * 0.72,
        center - radius * 0.75,
        center + radius * 0.25,
        center - radius * 0.15
    ]
    spec_draw.ellipse(spec_box, fill=(255, 255, 255, 180))
    specular = specular.rotate(25, center=(int(center), int(center)))
    specular = specular.filter(ImageFilter.GaussianBlur(size // 36))
    img.paste(specular, (0, 0), specular)

    # 4. Tiny magical sparkle star in center
    star = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    star_draw = ImageDraw.Draw(star)
    star_draw.ellipse(
        [center - 5, center - 5, center + 5, center + 5],
        fill=(255, 255, 255, 240)
    )
    star = star.filter(ImageFilter.GaussianBlur(2))
    img.paste(star, (0, 0), star)

    return img


def generate_all_icons():
    os.makedirs(ASSETS_DIR, exist_ok=True)
    orb_img = generate_siri_glass_orb(256)

    # 1. Save high-res PNG
    png_path = os.path.join(ASSETS_DIR, "jini_icon.png")
    orb_img.save(png_path, "PNG")
    print(f"Saved: {png_path}")

    # 2. Save multi-resolution Windows .ico
    ico_path = os.path.join(ASSETS_DIR, "jini.ico")
    icon_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    orb_img.save(ico_path, format="ICO", sizes=icon_sizes)
    print(f"Saved: {ico_path}")

    # 3. Save tray icon (64x64)
    tray_img = orb_img.resize((64, 64), Image.Resampling.LANCZOS)
    tray_path = os.path.join(ASSETS_DIR, "tray_orb.png")
    tray_img.save(tray_path, "PNG")
    print(f"Saved: {tray_path}")

    return {
        "png": png_path,
        "ico": ico_path,
        "tray": tray_path
    }


if __name__ == "__main__":
    generate_all_icons()
