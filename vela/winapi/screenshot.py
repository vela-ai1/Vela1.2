"""Screen capture (mss) with a model-friendly coordinate grid."""

from __future__ import annotations

import io
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..paths import pictures_dir
from . import input as win_input

_local = threading.local()


def _sct():
    sct = getattr(_local, "sct", None)
    if sct is None:
        import mss

        sct = mss.mss()
        _local.sct = sct
    return sct


@dataclass
class Frame:
    image: Image.Image
    bounds: tuple[int, int, int, int]  # left, top, width, height (physical px)
    monitor_index: int


def _monitor_for_cursor(sct) -> dict:
    cx, cy = win_input.get_cursor_pos()
    for mon in sct.monitors[1:]:
        left, top, width, height = mon["left"], mon["top"], mon["width"], mon["height"]
        if left <= cx < left + width and top <= cy < top + height:
            return mon
    return sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]


def grab() -> Frame:
    sct = _sct()
    mon = _monitor_for_cursor(sct)
    shot = sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    return Frame(img, (mon["left"], mon["top"], mon["width"], mon["height"]),
                 sct.monitors.index(mon))


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def add_grid(img: Image.Image) -> Image.Image:
    """Faint 10% grid with labels so the model can estimate normalized coords."""
    out = img.copy()
    draw = ImageDraw.Draw(out, "RGBA")
    w, h = out.size
    font = _font(max(11, int(w / 110)))
    line = (255, 255, 255, 34)
    label = (255, 255, 255, 120)
    for i in range(1, 10):
        x = round(w * i / 10)
        y = round(h * i / 10)
        draw.line([(x, 0), (x, h)], fill=line, width=1)
        draw.line([(0, y), (w, y)], fill=line, width=1)
        text = str(i * 100)
        draw.text((x + 4, 4), text, fill=label, font=font)
        draw.text((4, y + 2), text, fill=label, font=font)
    return out


def capture_for_model(max_width: int = 1280, grid: bool = True,
                      quality: int = 74) -> tuple[bytes, tuple[int, int, int, int], tuple[int, int]]:
    """Return (jpeg_bytes, bounds, (full_w, full_h))."""
    frame = grab()
    img = frame.image
    full_w, full_h = img.size
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, round(img.height * ratio))), Image.LANCZOS)
    if grid:
        img = add_grid(img)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue(), frame.bounds, (full_w, full_h)


def save_screenshot() -> Path:
    frame = grab()
    name = time.strftime("Screenshot %Y-%m-%d %H%M%S.png")
    path = pictures_dir() / name
    frame.image.save(path, format="PNG")
    return path
