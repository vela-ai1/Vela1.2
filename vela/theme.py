"""Design tokens for Vela — iOS dark palette on a true-black notch."""

# Core surfaces (true black family)
NOTCH_BG_TOP = "#0B0B0D"
NOTCH_BG_BOTTOM = "#070708"
BG = "#08080A"
BG_ELEVATED = "#0E0E11"
SURFACE = "#17171A"
SURFACE_HOVER = "#222227"
SURFACE_ACTIVE = "#2C2C31"
CARD = "#131316"
BORDER = "#26262B"
BORDER_SOFT = "#1C1C20"
HAIRLINE = "#1E1E22"

# Type
TEXT = "#F5F5F7"
TEXT_2 = "#A1A1AA"
TEXT_3 = "#6E6E76"
TEXT_4 = "#55555C"

# iOS system colours (dark appearance)
ACCENT = "#0A84FF"
ACCENT_HOVER = "#3D9BFF"
ACCENT_PRESSED = "#0060DF"
GREEN = "#30D158"
ORANGE = "#FF9F0A"
RED = "#FF453A"
PURPLE = "#BF5AF2"
YELLOW = "#FFD60A"
TEAL = "#64D2FF"

# Geometry
COLLAPSED_W = 232
COLLAPSED_H = 36
EXPANDED_W = 700
HEADER_H = 62
CHIPS_H = 44
FOOTER_H = 46
FEED_MAX_H = 312
BOTTOM_R = 24
COLLAPSED_R = 17

# Motion
EASE_MS = 260
FAST_MS = 140


def rgba(hex_color: str, alpha: float) -> str:
    """'#RRGGBB' + alpha 0..1 -> CSS rgba() string."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.3f})"
