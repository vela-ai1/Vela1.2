"""Vector icons (Feather-style, MIT) rendered through QtSvg — crisp at any DPI."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
    'stroke-linejoin="round">{body}</svg>'
)

_BODIES: dict[str, str] = {
    "sparkle": (
        '<path d="M10.6 3.4c.66 4.9 2.7 7.2 8.1 8.1-5.4.9-7.44 3.2-8.1 8.1-.66-4.9-2.7-7.2-8.1-8.1 5.4-.9 7.44-3.2 8.1-8.1z" '
        'fill="{color}" stroke="none"/>'
        '<path d="M18.9 2.3c.22 1.7.86 2.34 2.7 2.7-1.84.36-2.48 1-2.7 2.7-.22-1.7-.86-2.34-2.7-2.7 1.84-.36 2.48-1 2.7-2.7z" '
        'fill="{color}" stroke="none"/>'
    ),
    "mic": (
        '<rect x="9" y="2" width="6" height="11.5" rx="3" fill="{color}" stroke="none"/>'
        '<path d="M5.2 10.6a6.8 6.8 0 0 0 13.6 0"/>'
        '<line x1="12" y1="17.4" x2="12" y2="21"/>'
        '<line x1="8.4" y1="21" x2="15.6" y2="21"/>'
    ),
    "arrow-up": '<line x1="12" y1="19" x2="12" y2="5"/><polyline points="6 11 12 5 18 11"/>',
    "gear": (
        '<circle cx="12" cy="12" r="3.1"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83'
        'l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82'
        'l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9'
        'a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "alert": (
        '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
        '<line x1="12" y1="9" x2="12" y2="13.4"/><line x1="12" y1="17" x2="12.01" y2="17"/>'
    ),
    "stop": '<rect x="6.5" y="6.5" width="11" height="11" rx="2.4" fill="{color}" stroke="none"/>',
    "corner-down-left": (
        '<polyline points="9 10 4 15 9 20"/>'
        '<path d="M20 4v7a4 4 0 0 1-4 4H4"/>'
    ),
    "power": (
        '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/>'
        '<line x1="12" y1="2" x2="12" y2="12"/>'
    ),
    "eye": (
        '<path d="M1 12s4-7.5 11-7.5S23 12 23 12s-4 7.5-11 7.5S1 12 1 12z"/>'
        '<circle cx="12" cy="12" r="3"/>'
    ),
    "eye-off": (
        '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 19.5c-7 0-11-7.5-11-7.5a18.45 18.45 0 0 1 5.06-5.94"/>'
        '<path d="M9.9 4.24A9.12 9.12 0 0 1 12 4.5c7 0 11 7.5 11 7.5a18.5 18.5 0 0 1-2.16 3.19"/>'
        '<line x1="1" y1="1" x2="23" y2="23"/>'
    ),
    "chevron-down": '<polyline points="6 9 12 15 18 9"/>',
    "plus": '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
}


@lru_cache(maxsize=512)
def pixmap(name: str, color: str, size: int, stroke: float = 2.0, dpr: float = 2.0) -> QPixmap:
    body = _BODIES[name].replace("{color}", color)
    svg = _TEMPLATE.format(color=color, stroke=stroke, body=body)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    phys = max(1, int(round(size * dpr)))
    pm = QPixmap(phys, phys)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, phys, phys))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str, size: int, stroke: float = 2.0) -> QIcon:
    ic = QIcon()
    for dpr in (1.0, 1.5, 2.0):
        ic.addPixmap(pixmap(name, color, size, stroke, dpr))
    return ic


# --------------------------------------------------------------------- app icon

def _draw_app_icon(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = QRectF(0, 0, size, size)
    radius = size * 0.225
    grad = QLinearGradient(0, 0, 0, size)
    grad.setColorAt(0.0, QColor("#1B1B20"))
    grad.setColorAt(0.55, QColor("#0B0B0D"))
    grad.setColorAt(1.0, QColor("#050506"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(r, radius, radius)
    # subtle inner rim
    pen = QPen(QColor(255, 255, 255, 34), max(1.0, size * 0.008))
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    inset = pen.widthF() / 2
    p.drawRoundedRect(r.adjusted(inset, inset, -inset, -inset), radius - inset, radius - inset)
    # white sparkle
    spark = QSvgRenderer(QByteArray(
        _TEMPLATE.format(color="#F5F5F7", stroke=2.0, body=_BODIES["sparkle"].replace("{color}", "#F5F5F7")).encode("utf-8")
    ))
    pad = size * 0.20
    spark.render(p, QRectF(pad, pad * 0.92, size - pad * 2, size - pad * 2))
    p.end()
    return pm


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        ic.addPixmap(_draw_app_icon(s))
    return ic
