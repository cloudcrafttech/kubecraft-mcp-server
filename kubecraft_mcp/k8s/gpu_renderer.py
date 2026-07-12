"""Pillow-based PNG dashboards for GPU allocation and Prometheus snapshots."""

from __future__ import annotations

import base64
import io
from PIL import Image, ImageDraw, ImageFont

from kubecraft_mcp.k8s.renderer import BG, BG_CARD, BRAND_COLOR, GRAY, GREEN, MUTED, ORANGE, WHITE

FONT_DIR = "/usr/share/fonts/truetype/dejavu"


def _fonts() -> dict[str, ImageFont.FreeTypeFont]:
    try:
        return {
            "title": ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 20),
            "h": ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 13),
            "body": ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", 11),
            "small": ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", 9),
        }
    except OSError:
        d = ImageFont.load_default()
        return {k: d for k in ("title", "h", "body", "small")}


def render_gpu_dashboard_png(
    cluster: str,
    rows: list[list[str]],
) -> str:
    """Return base64 PNG: table of nodes with GPU alloc / requested sums."""
    fonts = _fonts()
    pad = 16
    line_h = 22
    header_h = 28
    w = 920
    h = pad * 2 + 52 + header_h + line_h * max(1, len(rows)) + 24

    img = Image.new("RGB", (w, h), BG)
    dr = ImageDraw.Draw(img)

    dr.text((pad, pad), "KubeCraft — GPU allocation", font=fonts["title"], fill=BRAND_COLOR)
    dr.text((pad, pad + 28), cluster, font=fonts["small"], fill=MUTED)

    y = pad + 52
    hdr = ["NODE", "GPU ALLOCATABLE", "REQUESTED (Σ pods)"]
    xcols = [pad, 260, 520]
    for i, lab in enumerate(hdr):
        dr.text((xcols[i], y), lab, font=fonts["h"], fill=WHITE)
    y += header_h

    for row in rows[:28]:
        cy = y
        for i, cell in enumerate(row[:3]):
            t = str(cell)[:80]
            dr.text((xcols[i], cy), t, font=fonts["body"], fill=GRAY)
        y += line_h

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def render_gpu_metrics_bars_png(
    title: str,
    series: list[tuple[str, float]],
) -> str:
    """Horizontal bar chart for instant Prometheus samples (label, value 0–100 or raw)."""
    fonts = _fonts()
    pad = 16
    row_h = 22
    w = 880
    h = pad * 2 + 44 + row_h * max(1, len(series)) + 20

    img = Image.new("RGB", (w, h), BG)
    dr = ImageDraw.Draw(img)
    dr.text((pad, pad), title, font=fonts["title"], fill=BRAND_COLOR)

    max_v = max((v for _, v in series), default=1.0)
    if max_v <= 0:
        max_v = 1.0
    bar_x = 320
    bar_w = w - bar_x - pad

    y = pad + 44
    for label, val in series[:24]:
        dr.text((pad, y), label[:55], font=fonts["body"], fill=GRAY)
        pct = min(1.0, abs(val) / max_v) if max_v > 0 else 0
        fill = GREEN if val < 95 else ORANGE
        dr.rounded_rectangle([bar_x, y + 2, bar_x + int(bar_w * pct), y + 18], radius=4, fill=fill)
        dr.text((bar_x + bar_w - 72, y), f"{val:.1f}", font=fonts["small"], fill=MUTED)
        y += row_h

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def render_gpu_sparkline_png(
    title: str,
    points: list[tuple[float, float]],
) -> str:
    """Line chart for Prometheus range series: points are (unix_timestamp, value)."""
    fonts = _fonts()
    pad = 16
    w, h = 920, 320
    img = Image.new("RGB", (w, h), BG)
    dr = ImageDraw.Draw(img)
    dr.text((pad, pad), title[:80], font=fonts["title"], fill=BRAND_COLOR)

    if len(points) < 2:
        dr.text((pad, pad + 40), "Not enough samples for sparkline", font=fonts["body"], fill=MUTED)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()

    xs = [p[0] for p in points]
    ys = [float(p[1]) for p in points]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 <= x0:
        x1 = x0 + 1.0
    if y1 <= y0:
        y1 = y0 + 1.0

    chart_x = pad
    chart_y = pad + 44
    chart_w = w - 2 * pad
    chart_h = h - chart_y - pad - 24

    def tx(x: float) -> float:
        return chart_x + (x - x0) / (x1 - x0) * chart_w

    def ty(y: float) -> float:
        return chart_y + chart_h - (y - y0) / (y1 - y0) * chart_h

    for i in range(5):
        gy = chart_y + i * chart_h / 4
        dr.line([(chart_x, gy), (chart_x + chart_w, gy)], fill=(40, 48, 64), width=1)

    poly: list[tuple[float, float]] = []
    for x, y in zip(xs, ys):
        poly.append((tx(x), ty(y)))
    if len(poly) >= 2:
        dr.line(poly, fill=BRAND_COLOR, width=2)

    dr.text(
        (pad, h - pad - 14),
        f"t: {x0:.0f} → {x1:.0f}  min={y0:.2f} max={y1:.2f}",
        font=fonts["small"],
        fill=MUTED,
    )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()
