"""Design tokens for the Editorial Porcelain & Brass Maritime Showcase UI.

Completely clean-room light editorial aesthetic: warm porcelain paper canvas,
deep maritime ink masthead, brushed brass accents, and official WG warship renders.
"""
from __future__ import annotations

from pathlib import Path
from PIL import ImageFont

# ---- Canvas Geometry ----
CARD_WIDTH = 1240
OUTER_PAD = 44
MASTHEAD_H = 148
KPI_BAND_H = 88
PODIUM_H = 316
TABLE_HEADER_H = 44
TABLE_ROW_H = 74
FOOTER_H = 64

# ---- Color Palette ----
CANVAS_BG = (243, 245, 248)        # Warm porcelain / alabaster
CANVAS_GRID = (227, 232, 239)      # Subtle drafting gridline

INK_MASTHEAD_TOP = (15, 23, 38)    # Deep maritime charcoal-navy
INK_MASTHEAD_BOT = (23, 36, 56)
BRASS_RULE = (202, 154, 58)        # Brushed brass accent

SURFACE_WHITE = (255, 255, 255)
SURFACE_ALT_ROW = (249, 250, 252)
SURFACE_STAGE = (236, 241, 247)    # Soft stage behind ship renders
BORDER_CARD = (222, 229, 238)
BORDER_DIVIDER = (234, 239, 245)
SHADOW_SOFT = (15, 23, 42, 18)

# Typography Colors
TEXT_INK = (17, 24, 39)            # Primary dark ink
TEXT_BODY = (55, 68, 88)           # Secondary slate ink
TEXT_MUTED = (112, 126, 146)       # Muted editorial caption
TEXT_LIGHT = (244, 247, 251)       # Masthead headline
TEXT_LIGHT_SUB = (172, 188, 210)   # Masthead subtitle
TEXT_PREMIUM_GOLD = (182, 126, 12) # Rich brushed gold for premium/special ships

# Top-3 Metallic Stripes & Badges: (stripe_rgb, badge_bg, badge_fg)
PODIUM_METALS = [
    ((212, 155, 38), (254, 245, 218), (156, 106, 8)),   # #1 Gold
    ((136, 150, 170), (238, 242, 248), (74, 88, 108)),  # #2 Silver
    ((184, 115, 58), (250, 238, 228), (138, 80, 34)),   # #3 Bronze
]

BAR_TRACK = (232, 237, 244)
BAR_FILL_TOP = (196, 145, 42)
BAR_FILL_STD = (36, 88, 138)

# Ship Class Colors (refined editorial tones legible on pure white)
SHIP_TYPE_STYLE: dict[str, tuple[str, tuple[int, int, int]]] = {
    "Battleship": ("战列舰", (198, 92, 46)),
    "Cruiser": ("巡洋舰", (24, 118, 176)),
    "Destroyer": ("驱逐舰", (28, 142, 92)),
    "AirCarrier": ("航空母舰", (118, 76, 186)),
    "Submarine": ("潜艇", (78, 98, 122)),
}

NATION_CN: dict[str, str] = {
    "japan": "日系",
    "usa": "美系",
    "ussr": "苏系",
    "germany": "德系",
    "uk": "英系",
    "france": "法系",
    "italy": "意系",
    "pan_asia": "泛亚",
    "europe": "欧洲",
    "pan_america": "泛美",
    "commonwealth": "英联邦",
    "netherlands": "荷兰",
    "spain": "西班牙",
}

TIER_LABELS: dict[int, str] = {
    1: "I",
    2: "II",
    3: "III",
    4: "IV",
    5: "V",
    6: "VI",
    7: "VII",
    8: "VIII",
    9: "IX",
    10: "X",
    11: "超战",
}

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_BUNDLED_CJK_FONT = str(_PLUGIN_ROOT / "assets" / "fonts" / "NotoSansSC-Regular.otf")

_BOLD_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    _BUNDLED_CJK_FONT,
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)

_REGULAR_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    _BUNDLED_CJK_FONT,
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)

_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (size, bold)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for candidate in (_BOLD_FONT_CANDIDATES if bold else _REGULAR_FONT_CANDIDATES):
        if Path(candidate).exists():
            try:
                font = ImageFont.truetype(candidate, size)
                _FONT_CACHE[key] = font
                return font
            except OSError:
                continue
    fallback = ImageFont.load_default()
    _FONT_CACHE[key] = fallback
    return fallback


def win_rate_color(win_rate: float) -> tuple[int, int, int]:
    """High-contrast win-rate color tuned for light porcelain surfaces."""
    if win_rate >= 60.0:
        return (124, 58, 202)
    if win_rate >= 55.0:
        return (18, 122, 168)
    if win_rate >= 50.0:
        return (22, 138, 86)
    if win_rate >= 46.0:
        return (186, 122, 18)
    return (192, 58, 66)
