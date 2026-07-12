"""Generate the KubeCraft logo programmatically using Pillow.

Produces two files in the same directory:
  - logo.png         (icon only, transparent background, 256x256)
  - logo_full.png    (icon + "KubeCraft" text, transparent background)

Design: A rounded hexagon with a 3D cube wireframe inside,
evoking Kubernetes + "craft" (building blocks). Teal brand palette.
"""

from __future__ import annotations

import math
import os
from PIL import Image, ImageDraw, ImageFont

BRAND_TEAL = (80, 227, 194)
BRAND_TEAL_DARK = (40, 140, 110)
BRAND_TEAL_LIGHT = (140, 255, 225)
BG_DARK = (12, 15, 26)
WHITE = (255, 255, 255)
TRANSPARENT = (0, 0, 0, 0)

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
OUT_DIR = os.path.dirname(__file__)


def _hex_points(cx: float, cy: float, r: float, flat_top: bool = True) -> list[tuple[float, float]]:
    """Return 6 vertices of a regular hexagon."""
    offset = 0 if flat_top else math.pi / 6
    return [
        (cx + r * math.cos(math.pi / 3 * i + offset),
         cy + r * math.sin(math.pi / 3 * i + offset))
        for i in range(6)
    ]


def _draw_cube(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float,
               edge_color, fill_top=None, fill_left=None, fill_right=None, width=3):
    """Draw an isometric 3D cube centered at (cx, cy)."""
    s = size
    h = s * math.sin(math.pi / 6)
    w = s * math.cos(math.pi / 6)

    top = (cx, cy - s)
    right = (cx + w, cy - h)
    bottom = (cx, cy)
    left = (cx - w, cy - h)

    top_back = (cx, cy - s)
    right_back = (cx + w, cy + h)
    bottom_back = (cx, cy + s)
    left_back = (cx - w, cy + h)

    # Top face
    top_face = [top, right, bottom, left]
    if fill_top:
        draw.polygon(top_face, fill=fill_top)
    draw.polygon(top_face, outline=edge_color, width=width)

    # Left face
    left_face = [left, bottom, (cx, cy + s), left_back]
    if fill_left:
        draw.polygon(left_face, fill=fill_left)
    draw.polygon(left_face, outline=edge_color, width=width)

    # Right face
    right_face = [right, bottom, (cx, cy + s), right_back]
    if fill_right:
        draw.polygon(right_face, fill=fill_right)
    draw.polygon(right_face, outline=edge_color, width=width)


def generate_icon(size: int = 256) -> Image.Image:
    """Generate the KubeCraft icon (hexagon + cube)."""
    img = Image.new("RGBA", (size, size), TRANSPARENT)
    draw = ImageDraw.Draw(img)

    cx, cy = size / 2, size / 2
    hex_r = size * 0.44

    # Outer hexagon (flat-top)
    outer = _hex_points(cx, cy, hex_r, flat_top=False)
    draw.polygon(outer, fill=(20, 40, 50, 240), outline=BRAND_TEAL + (255,), width=4)

    # Inner glow ring
    inner = _hex_points(cx, cy, hex_r * 0.85, flat_top=False)
    draw.polygon(inner, outline=BRAND_TEAL_DARK + (120,), width=2)

    # 3D cube in center
    cube_size = size * 0.22
    _draw_cube(
        draw, cx, cy, cube_size,
        edge_color=BRAND_TEAL + (255,),
        fill_top=(40, 120, 100, 160),
        fill_left=(25, 80, 70, 160),
        fill_right=(55, 160, 130, 160),
        width=3,
    )

    # Small accent dots at hex vertices
    for pt in outer:
        draw.ellipse(
            [pt[0] - 4, pt[1] - 4, pt[0] + 4, pt[1] + 4],
            fill=BRAND_TEAL_LIGHT + (200,),
        )

    return img


def generate_full_logo(icon_size: int = 128) -> Image.Image:
    """Generate the full KubeCraft logo (icon + text)."""
    icon = generate_icon(icon_size)

    try:
        font_large = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", int(icon_size * 0.34))
        font_small = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", int(icon_size * 0.14))
    except OSError:
        font_large = ImageFont.load_default()
        font_small = ImageFont.load_default()

    title = "KubeCraft"
    bbox_t = font_large.getbbox(title)
    title_w = bbox_t[2] - bbox_t[0]
    title_h = bbox_t[3] - bbox_t[1]

    subtitle = "Kubernetes MCP Server"
    bbox_s = font_small.getbbox(subtitle)
    sub_w = bbox_s[2] - bbox_s[0]
    sub_h = bbox_s[3] - bbox_s[1]

    text_block_w = max(title_w, sub_w)
    text_block_h = title_h + 8 + sub_h
    gap = 20
    pad = 16
    total_w = pad + icon_size + gap + text_block_w + pad
    total_h = max(icon_size, text_block_h) + pad * 2

    img = Image.new("RGBA", (total_w, total_h), TRANSPARENT)
    draw = ImageDraw.Draw(img)

    iy = (total_h - icon_size) // 2
    img.paste(icon, (pad, iy), icon)

    tx = pad + icon_size + gap
    ty = (total_h - text_block_h) // 2

    draw.text((tx, ty), title, fill=WHITE + (255,), font=font_large)
    draw.text((tx + 2, ty + title_h + 6), subtitle, fill=BRAND_TEAL + (220,), font=font_small)

    return img


def main():
    """Generate and save both logo variants."""
    icon = generate_icon(256)
    icon.save(os.path.join(OUT_DIR, "logo.png"), "PNG")
    print(f"Saved logo.png ({icon.size})")

    full = generate_full_logo(128)
    full.save(os.path.join(OUT_DIR, "logo_full.png"), "PNG")
    print(f"Saved logo_full.png ({full.size})")


if __name__ == "__main__":
    main()
