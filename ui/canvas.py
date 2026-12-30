"""Drawing helpers for the Editorial Porcelain & Brass Maritime Showcase UI."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from . import theme


def measure_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return int(box[2] - box[0]), int(box[3] - box[1])


def truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    if not text or max_width <= 0:
        return ""
    width, _ = measure_text(draw, text, font)
    if width <= max_width:
        return text

    ellipsis = "…"
    ell_w, _ = measure_text(draw, ellipsis, font)
    if ell_w >= max_width:
        return ellipsis

    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        w, _ = measure_text(draw, text[:mid], font)
        if w + ell_w <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def build_editorial_canvas(width: int, height: int) -> Image.Image:
    """Create a warm porcelain drafting canvas with a crisp dark maritime masthead."""
    img = Image.new("RGB", (width, height), theme.CANVAS_BG)
    draw = ImageDraw.Draw(img)

    # Subtle architectural drafting dots across the porcelain body
    for x in range(32, width, 40):
        for y in range(theme.MASTHEAD_H + 24, height - 16, 40):
            draw.point((x, y), fill=(214, 221, 230))

    # Deep maritime charcoal-navy masthead band
    mh = theme.MASTHEAD_H
    grad = Image.new("RGB", (1, mh))
    for y in range(mh):
        t = y / max(1, mh - 1)
        c = tuple(
            int(theme.INK_MASTHEAD_TOP[i] + (theme.INK_MASTHEAD_BOT[i] - theme.INK_MASTHEAD_TOP[i]) * t)
            for i in range(3)
        )
        grad.putpixel((0, y), c)
    img.paste(grad.resize((width, mh)), (0, 0))

    # Fine diagonal brass-tinted drafting accents inside right edge of masthead
    md = ImageDraw.Draw(img, "RGBA")
    for offset in range(0, 260, 28):
        md.line(
            [(width - 260 + offset, mh), (width - 140 + offset, 0)],
            fill=(255, 255, 255, 10),
            width=1,
        )

    # Brushed brass rule separating masthead from body
    draw.rectangle([0, mh - 4, width, mh], fill=theme.BRASS_RULE)
    return img


def draw_elevated_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    radius: int = 16,
    top_stripe: tuple[int, int, int] | None = None,
) -> None:
    """Draw a crisp pure-white elevated card with subtle drop shadow & optional top bar."""
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(
        [x0, y0 + 4, x1, y1 + 4],
        radius=radius,
        fill=theme.SHADOW_SOFT,
    )
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=theme.SURFACE_WHITE,
        outline=theme.BORDER_CARD,
        width=1,
    )
    if top_stripe is not None:
        draw.rounded_rectangle(
            [x0 + 1, y0 + 1, x1 - 1, y0 + 7],
            radius=3,
            fill=top_stripe,
        )


def paste_ship_render(
    canvas_img: Image.Image,
    icon_path: str | None,
    box: tuple[int, int, int, int],
    *,
    fallback_type: str | None = None,
) -> bool:
    """Alpha-composite an official WG warship PNG centered & aspect-fitted inside box."""
    x0, y0, x1, y1 = box
    box_w, box_h = max(1, x1 - x0), max(1, y1 - y0)

    if icon_path:
        p = Path(icon_path)
        if p.is_file():
            try:
                with Image.open(p) as raw:
                    ship = raw.convert("RGBA")
                # Trim empty transparent margins so every warship fills the stage nicely
                bbox = ship.getbbox()
                if bbox is not None:
                    ship = ship.crop(bbox)
                sw, sh = ship.size
                scale = min(box_w / max(1, sw), box_h / max(1, sh))
                nw = max(1, int(round(sw * scale)))
                nh = max(1, int(round(sh * scale)))
                resized = ship.resize((nw, nh), Image.Resampling.LANCZOS)
                px = x0 + (box_w - nw) // 2
                py = y0 + (box_h - nh) // 2
                canvas_img.paste(resized, (px, py), resized)
                return True
            except Exception:
                pass

    # Clean minimalist silhouette fallback when offline or icon unavailable
    draw = ImageDraw.Draw(canvas_img, "RGBA")
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    hw = min(box_w // 2 - 8, 52)
    hull = [
        (cx - hw, cy + 4),
        (cx - hw + 10, cy + 12),
        (cx + hw - 10, cy + 12),
        (cx + hw, cy + 2),
        (cx + hw - 18, cy + 2),
        (cx + hw - 24, cy - 8),
        (cx - hw + 28, cy - 8),
        (cx - hw + 20, cy + 4),
    ]
    _, col = theme.SHIP_TYPE_STYLE.get(fallback_type or "", ("", theme.TEXT_MUTED))
    draw.polygon(hull, fill=col + (55,), outline=col + (120,))
    return False


def draw_slim_bar(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    width: int,
    height: int,
    fraction: float,
    *,
    fill: tuple[int, int, int],
) -> None:
    """Draw a refined razor-slim horizontal progress indicator."""
    r = height // 2
    draw.rounded_rectangle([x0, y0, x0 + width, y0 + height], radius=r, fill=theme.BAR_TRACK)
    clamped = max(0.0, min(1.0, fraction))
    fw = int(round(width * clamped))
    if fw > 0:
        fw = max(height, fw)
        draw.rounded_rectangle([x0, y0, x0 + min(width, fw), y0 + height], radius=r, fill=fill)
