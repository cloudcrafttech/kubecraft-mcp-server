"""Premium PNG dashboard renderer for Kubernetes architecture diagrams.

Uses Pillow to generate pixel-perfect dark-mode infographics with
glassmorphism cards, color-coded resource types, connection lines,
and clean sans-serif typography via DejaVu fonts.
"""

from __future__ import annotations

import base64
import io
import math
import os
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFont

# ── Color palette ─────────────────────────────────────────────────────────
BG = (12, 15, 26)
BG_CARD = (24, 33, 50)
BG_STATUS = (17, 24, 39)
BLUE = (59, 130, 246)
BLUE_DIM = (29, 78, 216)
PURPLE = (168, 85, 247)
PURPLE_DIM = (126, 34, 206)
GREEN = (34, 197, 94)
GREEN_DIM = (21, 128, 61)
ORANGE = (249, 115, 22)
ORANGE_DIM = (194, 65, 12)
RED = (239, 68, 68)
CYAN = (34, 211, 238)
PINK = (225, 29, 72)
PVC_PURPLE = (139, 92, 246)
DS_BLUE = (59, 130, 246)
STS_PINK = (236, 72, 153)
ING_TEAL = (20, 184, 166)
JOB_CYAN = (34, 211, 238)
CJ_EMERALD = (52, 211, 153)
NP_ORANGE = (249, 115, 22)
WHITE = (255, 255, 255)
GRAY = (148, 163, 184)
MUTED = (100, 116, 139)
DARK_TEXT = (71, 85, 105)

CARD_RADIUS = 12
PILL_RADIUS = 10
PAD = 16
COL_GAP = 24
ROW_GAP = 10

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
BRAND_COLOR = (80, 227, 194)  # kubecraft teal

_logo_cache: dict[int, Image.Image] = {}


def _load_logo(size: int = 32) -> Image.Image | None:
    """Generate and cache the KubeCraft icon at requested size."""
    if size in _logo_cache:
        return _logo_cache[size]
    try:
        from kubecraft_mcp.k8s.logo_gen import generate_icon
        icon = generate_icon(max(size * 2, 128))
        icon = icon.resize((size, size), Image.LANCZOS)
        _logo_cache[size] = icon
        return icon
    except Exception:
        return None


def _load_fonts() -> dict[str, ImageFont.FreeTypeFont]:
    """Load DejaVu font variants; fall back to Pillow default."""
    fonts: dict[str, ImageFont.FreeTypeFont] = {}
    try:
        fonts["title"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 20)
        fonts["heading"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 15)
        fonts["bold"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 13)
        fonts["regular"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", 12)
        fonts["small"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", 10)
        fonts["tiny"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", 9)
        fonts["mono"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSansMono.ttf", 9)
        fonts["badge"] = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans-Bold.ttf", 10)
    except OSError:
        default = ImageFont.load_default()
        for key in ("title", "heading", "bold", "regular", "small", "tiny", "mono", "badge"):
            fonts[key] = default
    return fonts


# ── Drawing helpers ───────────────────────────────────────────────────────

def _rounded_rect(draw: ImageDraw.ImageDraw, xy, fill, outline=None, radius=12, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _pill(draw: ImageDraw.ImageDraw, x, y, text, bg, fg, fonts, font_key="badge"):
    font = fonts[font_key]
    bbox = font.getbbox(text)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pw, ph = tw + 14, th + 8
    _rounded_rect(draw, [x, y, x + pw, y + ph], fill=bg, radius=PILL_RADIUS)
    draw.text((x + 7, y + 3), text, fill=fg, font=font)
    return pw, ph


def _dot(draw: ImageDraw.ImageDraw, x, y, color, radius=4):
    draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=color)


def _text_width(text: str, font) -> int:
    bbox = font.getbbox(text)
    return bbox[2] - bbox[0]


def _truncate(text: str, font, max_w: int) -> str:
    if _text_width(text, font) <= max_w:
        return text
    while len(text) > 4 and _text_width(text + "...", font) > max_w:
        text = text[:-1]
    return text + "..."


def _dashed_line(draw: ImageDraw.ImageDraw, x1, y1, x2, y2, color, dash=6, gap=4, width=2):
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    pos = 0.0
    while pos < length:
        sx = x1 + ux * pos
        sy = y1 + uy * pos
        end = min(pos + dash, length)
        ex = x1 + ux * end
        ey = y1 + uy * end
        draw.line([(sx, sy), (ex, ey)], fill=color, width=width)
        pos = end + gap


def _arrow_head(draw: ImageDraw.ImageDraw, x, y, dx, dy, color, size=8):
    length = math.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    points = [
        (x, y),
        (x - ux * size + px * size * 0.4, y - uy * size + py * size * 0.4),
        (x - ux * size - px * size * 0.4, y - uy * size - py * size * 0.4),
    ]
    draw.polygon(points, fill=color)


# ── Card renderers ────────────────────────────────────────────────────────

def _draw_service_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    svc: Any, fonts: dict,
) -> int:
    """Draw a service card. Returns card height."""
    name = svc.metadata.name
    svc_type = svc.spec.type or "ClusterIP"
    ports = svc.spec.ports or []
    dns = f"{name}.{svc.metadata.namespace}.svc.cluster.local"

    h = 110 + len(ports) // 4 * 18
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=BLUE, radius=CARD_RADIUS, width=2)

    draw.text((x + PAD, y + PAD), name, fill=WHITE, font=fonts["bold"])
    draw.text((x + PAD, y + PAD + 18), svc_type, fill=BLUE, font=fonts["small"])

    px = x + PAD
    py = y + PAD + 38
    for p in ports[:6]:
        proto = getattr(p, "protocol", "TCP")
        label = f"{p.port}/{proto}"
        pw, _ = _pill(draw, px, py, label, BLUE_DIM, WHITE, fonts, "tiny")
        px += pw + 6
        if px > x + w - 30:
            px = x + PAD
            py += 22

    py += 24
    draw.text((x + PAD, py), "DNS:", fill=MUTED, font=fonts["tiny"])
    draw.text((x + PAD + 28, py), _truncate(dns, fonts["mono"], w - PAD * 2 - 30), fill=GRAY, font=fonts["mono"])

    py += 16
    _dot(draw, x + PAD + 4, py + 4, GREEN)
    draw.text((x + PAD + 12, py - 1), "Active", fill=GREEN, font=fonts["tiny"])

    return h


def _draw_deploy_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    dep: Any, fonts: dict,
) -> int:
    """Draw a deployment card. Returns card height."""
    name = dep.metadata.name
    ready = dep.status.ready_replicas or 0
    desired = dep.spec.replicas or 0
    image = ""
    if dep.spec.template.spec.containers:
        full_img = dep.spec.template.spec.containers[0].image
        image = full_img.split("/")[-1] if full_img else ""
    strategy = "RollingUpdate"
    if dep.spec.strategy and dep.spec.strategy.type:
        strategy = dep.spec.strategy.type

    h = 120
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=PURPLE, radius=CARD_RADIUS, width=2)

    draw.text((x + PAD, y + PAD), name, fill=WHITE, font=fonts["bold"])
    pill_color = GREEN if ready == desired else ORANGE
    _pill(draw, x + PAD + _text_width(name, fonts["bold"]) + 10, y + PAD - 2,
          f"{ready}/{desired}", pill_color, WHITE, fonts, "badge")

    draw.text((x + PAD, y + PAD + 22), f"Strategy: {strategy}", fill=MUTED, font=fonts["small"])
    draw.text((x + PAD, y + PAD + 38), f"Image: {_truncate(image, fonts['mono'], w - 80)}", fill=GRAY, font=fonts["mono"])

    bar_y = y + PAD + 58
    bar_w = w - PAD * 2
    _rounded_rect(draw, [x + PAD, bar_y, x + PAD + bar_w, bar_y + 8], fill=DARK_TEXT, radius=4)
    fill_w = int(bar_w * (ready / max(desired, 1)))
    if fill_w > 0:
        _rounded_rect(draw, [x + PAD, bar_y, x + PAD + fill_w, bar_y + 8], fill=GREEN, radius=4)
    pct = f"{int(100 * ready / max(desired, 1))}% ({ready}/{desired})"
    draw.text((x + PAD, bar_y + 14), pct, fill=GREEN, font=fonts["tiny"])

    return h


def _draw_pod_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    pod: Any, fonts: dict, tag: str | None = None,
) -> int:
    """Draw a compact pod card. Returns card height."""
    name = pod.metadata.name
    phase = pod.status.phase if pod.status else "Unknown"
    color = GREEN if phase == "Running" else RED if phase in ("Failed", "Error") else ORANGE

    short = name
    if len(short) > 22:
        parts = short.split("-")
        if len(parts) > 2:
            short = parts[0] + "-..." + parts[-1][:6]

    h = 62
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=color, radius=10, width=2)

    draw.text((x + PAD, y + 8), _truncate(short, fonts["bold"], w - PAD * 2), fill=WHITE, font=fonts["bold"])

    _dot(draw, x + PAD + 4, y + 30, color, 3)
    draw.text((x + PAD + 12, y + 26), phase, fill=color, font=fonts["small"])

    if tag:
        tw = _text_width(tag, fonts["tiny"])
        _rounded_rect(draw, [x + w - tw - 14, y + 6, x + w - 6, y + 20], fill=DARK_TEXT, radius=6)
        draw.text((x + w - tw - 10, y + 7), tag, fill=GRAY, font=fonts["tiny"])

    ready_str = "1/1"
    if pod.status and pod.status.container_statuses:
        rdy = sum(1 for c in pod.status.container_statuses if c.ready)
        total = len(pod.status.container_statuses)
        ready_str = f"{rdy}/{total}"
    draw.text((x + w - PAD - 20, y + h - 18), f"Ready {ready_str}", fill=MUTED, font=fonts["tiny"])

    return h


def _draw_cm_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    cm: Any, fonts: dict,
) -> int:
    """Draw a compact configmap card. Returns card height."""
    name = cm.metadata.name
    keys = len(cm.data) if cm.data else 0

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=ORANGE, radius=8, width=2)
    draw.text((x + PAD, y + 9), _truncate(name, fonts["regular"], w - 90), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 64, y + 8, f"{keys} keys", ORANGE_DIM, WHITE, fonts, "tiny")
    return h


def _draw_secret_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    sec: Any, fonts: dict,
) -> int:
    """Draw a compact secret card. Returns card height."""
    name = sec.metadata.name
    sec_type = (sec.type or "Opaque").split("/")[-1]

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=PINK, radius=8, width=2)
    draw.text((x + PAD, y + 9), _truncate(name, fonts["regular"], w - 90), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 64, y + 8, sec_type, (159, 18, 57), WHITE, fonts, "tiny")
    return h


def _draw_pvc_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    pvc: Any, fonts: dict,
) -> int:
    """Draw a compact PVC card. Returns card height."""
    name = pvc.metadata.name
    capacity = ""
    if pvc.spec.resources and pvc.spec.resources.requests:
        capacity = pvc.spec.resources.requests.get("storage", "")
    phase = pvc.status.phase if pvc.status else "?"

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=PVC_PURPLE, radius=8, width=2)
    label = f"{name} {capacity}" if capacity else name
    draw.text((x + PAD, y + 9), _truncate(label, fonts["regular"], w - 80), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 56, y + 8, phase, (109, 40, 217), WHITE, fonts, "tiny")
    return h


def _draw_daemonset_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    ds: Any, fonts: dict,
) -> int:
    """Draw a DaemonSet card. Returns card height."""
    name = ds.metadata.name
    desired = ds.status.desired_number_scheduled or 0
    ready = ds.status.number_ready or 0
    image = ""
    if ds.spec.template.spec.containers:
        full_img = ds.spec.template.spec.containers[0].image
        image = full_img.split("/")[-1] if full_img else ""

    h = 90
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=DS_BLUE, radius=CARD_RADIUS, width=2)
    draw.text((x + PAD, y + PAD), name, fill=WHITE, font=fonts["bold"])
    pill_color = GREEN if ready == desired else ORANGE
    _pill(draw, x + PAD + _text_width(name, fonts["bold"]) + 10, y + PAD - 2,
          f"{ready}/{desired}", pill_color, WHITE, fonts, "badge")
    draw.text((x + PAD, y + PAD + 22), "DaemonSet", fill=DS_BLUE, font=fonts["small"])
    draw.text((x + PAD, y + PAD + 38), f"Image: {_truncate(image, fonts['mono'], w - 80)}", fill=GRAY, font=fonts["mono"])

    bar_y = y + PAD + 54
    bar_w = w - PAD * 2
    _rounded_rect(draw, [x + PAD, bar_y, x + PAD + bar_w, bar_y + 8], fill=DARK_TEXT, radius=4)
    fill_w = int(bar_w * (ready / max(desired, 1)))
    if fill_w > 0:
        _rounded_rect(draw, [x + PAD, bar_y, x + PAD + fill_w, bar_y + 8], fill=DS_BLUE, radius=4)
    return h


def _draw_statefulset_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    sts: Any, fonts: dict,
) -> int:
    """Draw a StatefulSet card. Returns card height."""
    name = sts.metadata.name
    desired = sts.spec.replicas or 0
    ready = sts.status.ready_replicas or 0
    image = ""
    if sts.spec.template.spec.containers:
        full_img = sts.spec.template.spec.containers[0].image
        image = full_img.split("/")[-1] if full_img else ""

    h = 90
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=STS_PINK, radius=CARD_RADIUS, width=2)
    draw.text((x + PAD, y + PAD), name, fill=WHITE, font=fonts["bold"])
    pill_color = GREEN if ready == desired else ORANGE
    _pill(draw, x + PAD + _text_width(name, fonts["bold"]) + 10, y + PAD - 2,
          f"{ready}/{desired}", pill_color, WHITE, fonts, "badge")
    draw.text((x + PAD, y + PAD + 22), "StatefulSet", fill=STS_PINK, font=fonts["small"])
    draw.text((x + PAD, y + PAD + 38), f"Image: {_truncate(image, fonts['mono'], w - 80)}", fill=GRAY, font=fonts["mono"])

    bar_y = y + PAD + 54
    bar_w = w - PAD * 2
    _rounded_rect(draw, [x + PAD, bar_y, x + PAD + bar_w, bar_y + 8], fill=DARK_TEXT, radius=4)
    fill_w = int(bar_w * (ready / max(desired, 1)))
    if fill_w > 0:
        _rounded_rect(draw, [x + PAD, bar_y, x + PAD + fill_w, bar_y + 8], fill=STS_PINK, radius=4)
    return h


def _draw_ingress_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    ing: Any, fonts: dict,
) -> int:
    """Draw an Ingress card. Returns card height."""
    name = ing.metadata.name
    rules = ing.spec.rules or []

    h = 60 + len(rules) * 16
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=ING_TEAL, radius=CARD_RADIUS, width=2)
    draw.text((x + PAD, y + PAD), name, fill=WHITE, font=fonts["bold"])
    draw.text((x + PAD, y + PAD + 18), "Ingress", fill=ING_TEAL, font=fonts["small"])

    ry = y + PAD + 36
    for rule in rules[:4]:
        host = getattr(rule, "host", None) or "*"
        paths = []
        if rule.http:
            for p in (rule.http.paths or [])[:3]:
                paths.append(getattr(p, "path", None) or "/")
        label = f"{host} → {', '.join(paths)}" if paths else host
        draw.text((x + PAD, ry), _truncate(label, fonts["mono"], w - PAD * 2), fill=GRAY, font=fonts["mono"])
        ry += 16
    return h


def _draw_job_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    job: Any, fonts: dict,
) -> int:
    """Draw a compact Job card. Returns card height."""
    name = job.metadata.name
    succeeded = job.status.succeeded or 0
    failed = job.status.failed or 0
    active = job.status.active or 0
    color = GREEN if succeeded > 0 else (RED if failed > 0 else ORANGE)

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=JOB_CYAN, radius=8, width=2)
    draw.text((x + PAD, y + 9), _truncate(name, fonts["regular"], w - 120), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 100, y + 8, f"S:{succeeded} F:{failed} A:{active}", color, WHITE, fonts, "tiny")
    return h


def _draw_cronjob_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    cj: Any, fonts: dict,
) -> int:
    """Draw a compact CronJob card. Returns card height."""
    name = cj.metadata.name
    schedule = cj.spec.schedule or "?"
    suspended = bool(cj.spec.suspend)
    color = MUTED if suspended else CJ_EMERALD

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=CJ_EMERALD, radius=8, width=2)
    draw.text((x + PAD, y + 9), _truncate(name, fonts["regular"], w - 120), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 90, y + 8, schedule, color, WHITE, fonts, "tiny")
    return h


def _draw_netpol_card(
    draw: ImageDraw.ImageDraw, x: int, y: int, w: int,
    np: Any, fonts: dict,
) -> int:
    """Draw a compact NetworkPolicy card. Returns card height."""
    name = np.metadata.name
    types = [pt for pt in (np.spec.policy_types or [])] if np.spec else []

    h = 36
    _rounded_rect(draw, [x, y, x + w, y + h], fill=BG_CARD, outline=NP_ORANGE, radius=8, width=2)
    draw.text((x + PAD, y + 9), _truncate(name, fonts["regular"], w - 100), fill=WHITE, font=fonts["regular"])
    _pill(draw, x + w - 80, y + 8, "/".join(types) or "All", NP_ORANGE, WHITE, fonts, "tiny")
    return h


# ── Connection drawing ────────────────────────────────────────────────────

def _draw_connection(
    draw: ImageDraw.ImageDraw, x1, y1, x2, y2,
    color, label: str = "", fonts: dict | None = None, dashed=False,
):
    """Draw a labeled connection line with arrowhead."""
    if dashed:
        _dashed_line(draw, x1, y1, x2, y2, color, width=2)
    else:
        draw.line([(x1, y1), (x2, y2)], fill=color, width=2)
    _arrow_head(draw, x2, y2, x2 - x1, y2 - y1, color)

    if label and fonts:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        tw = _text_width(label, fonts["tiny"])
        _rounded_rect(draw, [mx - tw / 2 - 6, my - 8, mx + tw / 2 + 6, my + 6], fill=BG, radius=4)
        draw.text((mx - tw / 2, my - 7), label, fill=color, font=fonts["tiny"])


# ── Main layout engine ────────────────────────────────────────────────────

def render_architecture(
    namespace: str,
    cluster_version: str,
    node_count: int,
    context_name: str,
    ingresses: list[Any],
    services: list[Any],
    deployments: list[Any],
    pods: list[Any],
    configmaps: list[Any],
    secrets: list[Any],
    pvcs: list[Any],
    daemonsets: list[Any] | None = None,
    statefulsets: list[Any] | None = None,
    jobs: list[Any] | None = None,
    cronjobs: list[Any] | None = None,
    networkpolicies: list[Any] | None = None,
) -> str:
    """Render a premium app architecture PNG and return base64-encoded data."""
    fonts = _load_fonts()
    daemonsets = daemonsets or []
    statefulsets = statefulsets or []
    jobs = jobs or []
    cronjobs = cronjobs or []
    networkpolicies = networkpolicies or []

    # ── Layout calculations ─────────────────────────
    ing_col_w = 200 if ingresses else 0
    svc_col_w = 220
    dep_col_w = 220
    pod_col_w = 360
    cfg_col_w = 240
    margin = 30

    cols = []
    if ingresses:
        cols.append(ing_col_w)
    cols += [svc_col_w, dep_col_w, pod_col_w, cfg_col_w]
    total_w = margin * 2 + sum(cols) + COL_GAP * (len(cols) - 1)
    if total_w < 1200:
        total_w = 1200

    header_h = 60
    col_header_h = 30
    top_y = margin + header_h + 16

    positions: dict[str, tuple[int, int, int, int]] = {}

    # Heights for Row 1 (main pipeline)
    svc_total_h = sum(120 for _ in services) + ROW_GAP * max(len(services) - 1, 0)
    dep_total_h = sum(130 for _ in deployments) + ROW_GAP * max(len(deployments) - 1, 0)
    pod_rows = (len(pods) + 1) // 2
    pod_total_h = pod_rows * 72
    cfg_items = list(configmaps) + list(secrets) + list(pvcs)
    cfg_total_h = len(cfg_items) * 46
    ing_total_h = sum(80 for _ in ingresses) + ROW_GAP * max(len(ingresses) - 1, 0) if ingresses else 0
    row1_h = max(svc_total_h, dep_total_h, pod_total_h, cfg_total_h, ing_total_h, 200)

    # Row 2: supporting workloads (DS, STS, Jobs, CronJobs, NetPol)
    extra_items = list(daemonsets) + list(statefulsets) + list(jobs) + list(cronjobs) + list(networkpolicies)
    has_row2 = len(extra_items) > 0
    row2_section_h = 30
    row2_h = 0
    if has_row2:
        ds_h = sum(100 for _ in daemonsets) + ROW_GAP * max(len(daemonsets) - 1, 0)
        sts_h = sum(100 for _ in statefulsets) + ROW_GAP * max(len(statefulsets) - 1, 0)
        job_h = (len(jobs) + len(cronjobs)) * 46
        np_h = len(networkpolicies) * 46
        row2_h = max(ds_h, sts_h, job_h, np_h, 0) + row2_section_h + 16

    total_h = top_y + col_header_h + 16 + row1_h + (24 + row2_h if has_row2 else 0) + 80

    img = Image.new("RGB", (total_w, total_h), BG)
    draw = ImageDraw.Draw(img)

    # ── Status bar ──────────────────────────────────
    bar_y = margin
    _rounded_rect(draw, [margin, bar_y, total_w - margin, bar_y + header_h], fill=BG_STATUS, radius=12)

    logo = _load_logo(36)
    title_x = margin + PAD
    if logo:
        img.paste(logo, (title_x, bar_y + 12), logo)
        title_x += 42

    draw.text((title_x, bar_y + 10), "KUBECRAFT", fill=BRAND_COLOR, font=fonts["badge"])
    draw.text((title_x, bar_y + 24), f"{namespace} \u2014 Application Architecture",
              fill=WHITE, font=fonts["heading"])

    timestamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())

    px = total_w - margin - PAD
    for label, color in reversed([
        (timestamp, (30, 41, 59)),
        (context_name, MUTED),
        (f"Healthy \u2713", GREEN_DIM),
        (f"{node_count} Node{'s' if node_count != 1 else ''}", BLUE_DIM),
        (cluster_version, DARK_TEXT),
    ]):
        tw = _text_width(label, fonts["badge"])
        pw = tw + 16
        px -= pw + 8
        _pill(draw, px, bar_y + 20, label, color, WHITE, fonts, "badge")

    # ── Row 1 column positions ──────────────────────
    col_y = top_y
    col_x = []
    cx = margin
    if ingresses:
        col_x.append(cx)
        cx += ing_col_w + COL_GAP
    svc_col_idx = len(col_x)
    col_x.append(cx); cx += svc_col_w + COL_GAP
    dep_col_idx = len(col_x)
    col_x.append(cx); cx += dep_col_w + COL_GAP
    pod_col_idx = len(col_x)
    col_x.append(cx); cx += pod_col_w + COL_GAP
    cfg_col_idx = len(col_x)
    col_x.append(cx)

    # ── Row 1 headers ───────────────────────────────
    header_labels = []
    if ingresses:
        header_labels.append(("INGRESS", ING_TEAL, 0))
    header_labels += [
        ("SERVICES", BLUE, svc_col_idx),
        ("DEPLOYMENTS", PURPLE, dep_col_idx),
        ("PODS", GREEN, pod_col_idx),
        ("CONFIG", ORANGE, cfg_col_idx),
    ]
    for label, color, idx in header_labels:
        _pill(draw, col_x[idx], col_y, f"\u25cf  {label}", color, WHITE, fonts, "badge")

    card_y_start = col_y + col_header_h + 8

    # ── Ingresses ───────────────────────────────────
    if ingresses:
        cy = card_y_start
        for ing in ingresses:
            ch = _draw_ingress_card(draw, col_x[0], cy, ing_col_w, ing, fonts)
            positions[f"ing/{ing.metadata.name}"] = (col_x[0], cy, col_x[0] + ing_col_w, cy + ch)
            cy += ch + ROW_GAP

    # ── Services ────────────────────────────────────
    cy = card_y_start
    for svc in services:
        ch = _draw_service_card(draw, col_x[svc_col_idx], cy, svc_col_w, svc, fonts)
        positions[f"svc/{svc.metadata.name}"] = (col_x[svc_col_idx], cy, col_x[svc_col_idx] + svc_col_w, cy + ch)
        cy += ch + ROW_GAP

    # ── Deployments ─────────────────────────────────
    cy = card_y_start
    for dep in deployments:
        ch = _draw_deploy_card(draw, col_x[dep_col_idx], cy, dep_col_w, dep, fonts)
        positions[f"dep/{dep.metadata.name}"] = (col_x[dep_col_idx], cy, col_x[dep_col_idx] + dep_col_w, cy + ch)
        cy += ch + ROW_GAP

    # ── Pods (2-col grid) ───────────────────────────
    all_selectors = {}
    for dep in deployments:
        all_selectors[dep.metadata.name] = ("deploy", dep.spec.selector.match_labels or {})
    for ds in daemonsets:
        all_selectors[ds.metadata.name] = ("ds", (ds.spec.selector.match_labels or {}) if ds.spec.selector else {})
    for sts in statefulsets:
        all_selectors[sts.metadata.name] = ("sts", (sts.spec.selector.match_labels or {}) if sts.spec.selector else {})

    cy = card_y_start
    pod_w = (pod_col_w - 10) // 2
    for i, pod in enumerate(pods):
        col_offset = (i % 2) * (pod_w + 10)
        px_pod = col_x[pod_col_idx] + col_offset

        tag = None
        pod_lbls = pod.metadata.labels or {}
        for owner_name, (owner_type, sel) in all_selectors.items():
            if sel and sel.items() <= pod_lbls.items():
                tag = f"\u25c6 {owner_name}"
                break
        if not tag:
            tag = "static pod"

        ch = _draw_pod_card(draw, px_pod, cy, pod_w, pod, fonts, tag=tag)
        positions[f"pod/{pod.metadata.name}"] = (px_pod, cy, px_pod + pod_w, cy + ch)
        if i % 2 == 1:
            cy += ch + ROW_GAP

    if len(pods) % 2 == 1:
        cy += 62 + ROW_GAP

    # ── Config column: ConfigMaps / Secrets / PVCs ──
    cy = card_y_start
    for cm in configmaps:
        ch = _draw_cm_card(draw, col_x[cfg_col_idx], cy, cfg_col_w, cm, fonts)
        positions[f"cm/{cm.metadata.name}"] = (col_x[cfg_col_idx], cy, col_x[cfg_col_idx] + cfg_col_w, cy + ch)
        cy += ch + ROW_GAP

    for sec in secrets:
        ch = _draw_secret_card(draw, col_x[cfg_col_idx], cy, cfg_col_w, sec, fonts)
        positions[f"sec/{sec.metadata.name}"] = (col_x[cfg_col_idx], cy, col_x[cfg_col_idx] + cfg_col_w, cy + ch)
        cy += ch + ROW_GAP

    for pvc in pvcs:
        ch = _draw_pvc_card(draw, col_x[cfg_col_idx], cy, cfg_col_w, pvc, fonts)
        positions[f"pvc/{pvc.metadata.name}"] = (col_x[cfg_col_idx], cy, col_x[cfg_col_idx] + cfg_col_w, cy + ch)
        cy += ch + ROW_GAP

    # ── Row 1 Connections ───────────────────────────
    # Ingress → Service
    for ing in ingresses:
        ir = positions.get(f"ing/{ing.metadata.name}")
        if not ir:
            continue
        for svc in services:
            sr = positions.get(f"svc/{svc.metadata.name}")
            if sr:
                _draw_connection(draw, ir[2], (ir[1]+ir[3])//2, sr[0], (sr[1]+sr[3])//2,
                                 ING_TEAL, "route", fonts, dashed=True)

    # Service → Deployment
    for svc in services:
        sel = svc.spec.selector or {}
        if not sel:
            continue
        sr = positions.get(f"svc/{svc.metadata.name}")
        if not sr:
            continue
        for dep in deployments:
            dep_sel = dep.spec.selector.match_labels or {}
            if sel.items() <= dep_sel.items():
                dr = positions.get(f"dep/{dep.metadata.name}")
                if dr:
                    _draw_connection(draw, sr[2], (sr[1]+sr[3])//2, dr[0], (dr[1]+dr[3])//2,
                                     BLUE, "selector", fonts, dashed=True)

    # Deployment → Pods
    for dep in deployments:
        dep_sel = dep.spec.selector.match_labels or {}
        if not dep_sel:
            continue
        dr = positions.get(f"dep/{dep.metadata.name}")
        if not dr:
            continue
        for pod in pods:
            pod_lbls = pod.metadata.labels or {}
            if dep_sel.items() <= pod_lbls.items():
                pr = positions.get(f"pod/{pod.metadata.name}")
                if pr:
                    _draw_connection(draw, dr[2], (dr[1]+dr[3])//2, pr[0], (pr[1]+pr[3])//2,
                                     PURPLE, "owns", fonts, dashed=False)

    # ConfigMap → Deployment (volumes)
    for dep in deployments:
        dr = positions.get(f"dep/{dep.metadata.name}")
        if not dr:
            continue
        pod_spec = dep.spec.template.spec
        for vol in (pod_spec.volumes or []):
            cm_name = None
            if vol.config_map:
                cm_name = vol.config_map.name
            if cm_name and f"cm/{cm_name}" in positions:
                cr = positions[f"cm/{cm_name}"]
                _draw_connection(draw, cr[0], (cr[1]+cr[3])//2, dr[2], dr[3]-20,
                                 ORANGE, "volume", fonts, dashed=True)

    # ── Row 2: Supporting workloads ─────────────────
    if has_row2:
        row2_y = top_y + col_header_h + 16 + row1_h + 16

        _rounded_rect(draw, [margin, row2_y, total_w - margin, row2_y + 2], fill=MUTED, radius=1)
        row2_y += 10

        extra_col_w = 220
        r2_cols = []
        r2_headers = []
        if daemonsets:
            r2_headers.append(("DAEMONSETS", DS_BLUE))
            r2_cols.append(("ds", daemonsets))
        if statefulsets:
            r2_headers.append(("STATEFULSETS", STS_PINK))
            r2_cols.append(("sts", statefulsets))
        if jobs or cronjobs:
            r2_headers.append(("JOBS / CRONJOBS", JOB_CYAN))
            r2_cols.append(("jobs", list(jobs) + list(cronjobs)))
        if networkpolicies:
            r2_headers.append(("NETWORK POLICIES", NP_ORANGE))
            r2_cols.append(("np", networkpolicies))

        num_r2_cols = len(r2_cols)
        if num_r2_cols > 0:
            available_w = total_w - margin * 2
            r2_col_w = min(extra_col_w, (available_w - COL_GAP * (num_r2_cols - 1)) // num_r2_cols)

            r2_cx = margin
            for i, (label, color) in enumerate(r2_headers):
                _pill(draw, r2_cx, row2_y, f"\u25cf  {label}", color, WHITE, fonts, "badge")

                cy2 = row2_y + row2_section_h + 4
                col_type, items = r2_cols[i]

                for item in items:
                    if col_type == "ds":
                        ch = _draw_daemonset_card(draw, r2_cx, cy2, r2_col_w, item, fonts)
                        positions[f"ds/{item.metadata.name}"] = (r2_cx, cy2, r2_cx + r2_col_w, cy2 + ch)
                    elif col_type == "sts":
                        ch = _draw_statefulset_card(draw, r2_cx, cy2, r2_col_w, item, fonts)
                        positions[f"sts/{item.metadata.name}"] = (r2_cx, cy2, r2_cx + r2_col_w, cy2 + ch)
                    elif col_type == "jobs":
                        if hasattr(item, "spec") and hasattr(item.spec, "schedule"):
                            ch = _draw_cronjob_card(draw, r2_cx, cy2, r2_col_w, item, fonts)
                        else:
                            ch = _draw_job_card(draw, r2_cx, cy2, r2_col_w, item, fonts)
                    elif col_type == "np":
                        ch = _draw_netpol_card(draw, r2_cx, cy2, r2_col_w, item, fonts)
                    else:
                        ch = 36
                    cy2 += ch + ROW_GAP

                r2_cx += r2_col_w + COL_GAP

    # ── Legend bar ──────────────────────────────────
    legend_y = total_h - 44
    _rounded_rect(draw, [margin, legend_y, total_w - margin, legend_y + 32], fill=BG_STATUS, radius=8)
    lx = margin + PAD
    legend_items = [
        ("Service", BLUE), ("Deployment", PURPLE), ("Pod", GREEN),
        ("DaemonSet", DS_BLUE), ("StatefulSet", STS_PINK), ("Ingress", ING_TEAL),
        ("ConfigMap", ORANGE), ("Secret", PINK), ("PVC", PVC_PURPLE),
        ("Job", JOB_CYAN), ("CronJob", CJ_EMERALD), ("NetPol", NP_ORANGE),
    ]
    for label, color in legend_items:
        _dot(draw, lx + 5, legend_y + 16, color, 4)
        draw.text((lx + 13, legend_y + 10), label, fill=GRAY, font=fonts["tiny"])
        lx += _text_width(label, fonts["tiny"]) + 26
        if lx > total_w - margin - 100:
            break

    brand_text = "kubecraft"
    bw = _text_width(brand_text, fonts["small"])
    small_logo = _load_logo(14)
    bx = total_w - margin - PAD - bw - (20 if small_logo else 0)
    if small_logo:
        img.paste(small_logo, (bx, legend_y + 9), small_logo)
        bx += 18
    draw.text((bx, legend_y + 10), brand_text, fill=BRAND_COLOR, font=fonts["small"])

    # ── Encode ─────────────────────────────────────
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")
