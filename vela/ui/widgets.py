"""Small hand-painted widgets that give Vela its iOS-like dark look."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import QAbstractButton, QPushButton, QWidget

from .. import theme as T
from . import icons

_FAMILY: str | None = None


def family() -> str:
    global _FAMILY
    if _FAMILY is None:
        try:
            available = set(QFontDatabase.families())
        except Exception:
            available = set()
        for cand in ("Segoe UI Variable Text", "Segoe UI Variable Display", "Segoe UI", "Inter"):
            if cand in available:
                _FAMILY = cand
                break
        else:
            _FAMILY = "Segoe UI"
    return _FAMILY


def font(px: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(family())
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def qc(hex_color: str, alpha: int = 255) -> QColor:
    c = QColor(hex_color)
    c.setAlpha(alpha)
    return c


# ---------------------------------------------------------------- IconButton

class IconButton(QAbstractButton):
    """Round icon button. Variants: ghost | primary | recording | subtle."""

    def __init__(self, icon_name: str, color: str = T.TEXT_2, icon_size: int = 18,
                 btn_size: int = 32, variant: str = "ghost", stroke: float = 2.1,
                 tooltip: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._color = color
        self._icon_size = icon_size
        self._stroke = stroke
        self._variant = variant
        self._pm = icons.pixmap(icon_name, color, icon_size, stroke)
        self.setFixedSize(btn_size, btn_size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if tooltip:
            self.setToolTip(tooltip)

    def set_icon(self, icon_name: str, color: str | None = None) -> None:
        self._icon_name = icon_name
        if color is not None:
            self._color = color
        self._pm = icons.pixmap(self._icon_name, self._color, self._icon_size, self._stroke)
        self.update()

    def set_variant(self, variant: str, color: str | None = None) -> None:
        self._variant = variant
        if color is not None:
            self._color = color
        self._pm = icons.pixmap(self._icon_name, self._color, self._icon_size, self._stroke)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.3)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = r.width() / 2
        hovered = self.underMouse()
        down = self.isDown()
        variant = self._variant
        bg: QColor | None = None
        if variant == "ghost":
            if down:
                bg = QColor(255, 255, 255, 34)
            elif hovered:
                bg = QColor(255, 255, 255, 17)
        elif variant == "subtle":
            bg = QColor(255, 255, 255, 30 if (down or hovered) else 12)
        elif variant == "primary":
            bg = qc(T.ACCENT_PRESSED if down else (T.ACCENT_HOVER if hovered else T.ACCENT))
        elif variant == "recording":
            bg = qc("#D9362B" if hovered else T.RED)
        elif variant == "quiet":
            bg = QColor(255, 255, 255, 10) if (down or hovered) else None
        if bg is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(r, radius, radius)
        w = self._pm.width() / self._pm.devicePixelRatio()
        h = self._pm.height() / self._pm.devicePixelRatio()
        p.drawPixmap(QPointF((self.width() - w) / 2.0, (self.height() - h) / 2.0), self._pm)
        p.end()


# ---------------------------------------------------------------- PillButton

_KIND_COLORS = {
    # kind: (bg, hover, pressed, text)
    "ghost": (T.SURFACE, T.SURFACE_HOVER, T.SURFACE_ACTIVE, "#BDBDC6"),
    "primary": (T.ACCENT, T.ACCENT_HOVER, T.ACCENT_PRESSED, "#FFFFFF"),
    "danger": (T.rgba(T.RED, 0.16), T.rgba(T.RED, 0.26), T.rgba(T.RED, 0.34), "#FF6961"),
    "warning": (T.ORANGE, "#FFAD33", "#E68F09", "#1A1200"),
    "plain": (T.rgba("#FFFFFF", 0.0), T.rgba("#FFFFFF", 0.08), T.rgba("#FFFFFF", 0.14), T.TEXT_2),
}


class PillButton(QPushButton):
    """Compact pill button with hand-painted background + optional leading icon."""

    def __init__(self, text: str, kind: str = "ghost", icon_name: str | None = None,
                 icon_color: str | None = None, height: int = 28, pad: int = 12,
                 font_size: int = 12, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._kind = kind
        self._pad = pad
        self._icon_name = icon_name
        self._icon_color = icon_color if icon_color is not None else _KIND_COLORS[kind][3]
        self._pm = icons.pixmap(icon_name, self._icon_color, 13, 2.4) if icon_name else None
        self.setFixedHeight(height)
        self.setFont(font(font_size, QFont.Weight.DemiBold))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._refit()

    def _refit(self) -> None:
        self.setFixedWidth(self.sizeHint().width())
        self.updateGeometry()

    def set_label(self, text: str) -> None:
        self.setText(text)
        self._refit()

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text()) + self._pad * 2
        if self._pm is not None:
            w += 13 + 5
        return QSize(max(w, self.height()), self.height())

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg, hover, pressed, text = _KIND_COLORS.get(self._kind, _KIND_COLORS["ghost"])
        if not self.isEnabled():
            p.setOpacity(0.4)
        down = self.isDown()
        hovered = self.underMouse()
        color = QColor(pressed if down else (hover if hovered else bg))
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        fm = QFontMetrics(self.font())
        tw = fm.horizontalAdvance(self.text())
        icon_w = 13 if self._pm is not None else 0
        gap = 5 if self._pm is not None else 0
        total = icon_w + gap + tw
        x = (self.width() - total) / 2.0
        if self._pm is not None:
            p.drawPixmap(QPointF(x, (self.height() - 13) / 2.0), self._pm)
            x += icon_w + gap
        p.setPen(QColor(text))
        p.setFont(self.font())
        p.drawText(QRectF(x, 0, tw + 2, self.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text())
        p.end()


# ------------------------------------------------------------------ KbdHint

class KbdHint(QWidget):
    """Small keyboard-cap hint, e.g. “Ctrl Space”."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def setText(self, text: str) -> None:  # noqa: N802
        self._text = text
        self._font = font(11, QFont.Weight.Medium)
        fm = QFontMetrics(self._font)
        width = fm.horizontalAdvance(text) + 14
        self.setFixedSize(width, 20)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.setBrush(QColor(255, 255, 255, 12))
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(T.TEXT_2))
        p.setFont(self._font)
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self._text)
        p.end()


# ------------------------------------------------------------------ StatusDot

class StatusDot(QWidget):
    """Glowing status dot; pulses while Vela is listening or working."""

    def __init__(self, color: str = T.ACCENT, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = color
        self._pulsing = False
        self._phase = 0.0
        self.setFixedSize(14, 14)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_state(self, color: str, pulsing: bool) -> None:
        self._color = color
        if pulsing and not self._pulsing:
            self._phase = 0.0
            self._timer.start()
        elif not pulsing:
            self._timer.stop()
        self._pulsing = pulsing
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        col = QColor(self._color)
        if self._pulsing:
            radius = 3.5 + self._phase * 3.6
            ring = QColor(col)
            ring.setAlphaF(max(0.0, 0.45 * (1.0 - self._phase)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ring)
            p.drawEllipse(c, radius, radius)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(c, 3.5, 3.5)
        p.end()


# --------------------------------------------------------------- ToggleSwitch

class ToggleSwitch(QAbstractButton):
    """iOS-style switch: green when on, animated knob."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(42, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._pos = 1.0 if checked else 0.0
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._on_toggled)

    def _on_anim(self, value) -> None:
        self._pos = float(value)
        self.update()

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.35)
        w, h = float(self.width()), float(self.height())
        track = QRectF(0, 0, w, h)
        off = QColor("#39393D")
        on = QColor(T.GREEN)
        # Blend track colour during the slide.
        t = self._pos
        col = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(track, h / 2, h / 2)
        knob_d = h - 4
        kx = 2 + t * (w - knob_d - 4)
        ky = 2
        # knob shadow + knob
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawEllipse(QRectF(kx, ky + 1.2, knob_d, knob_d))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(kx, ky, knob_d, knob_d))
        p.end()


# ------------------------------------------------------------------- StepIcon

class StepIcon(QWidget):
    """18px status glyph for a step: running spinner, green check, red x, amber !."""

    def __init__(self, state: str = "running", parent: QWidget | None = None):
        super().__init__(parent)
        self._state = state
        self._angle = 0
        self._pm_check = icons.pixmap("check", "#07130A", 12, 3.4)
        self.setFixedSize(18, 18)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        if state == "running":
            self._timer.start()

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        if state == "running":
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._angle = (self._angle + 14) % 360
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        if self._state == "running":
            pen = QPen(QColor(T.ACCENT), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(r.adjusted(2.5, 2.5, -2.5, -2.5), int(-self._angle * 16), int(250 * 16))
        elif self._state in ("ok", "error", "warn"):
            color = {"ok": T.GREEN, "error": T.RED, "warn": T.ORANGE}[self._state]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(r.adjusted(1, 1, -1, -1))
            if self._state == "ok":
                p.drawPixmap(QPointF(3, 3), self._pm_check)
            elif self._state == "error":
                pen = QPen(QColor("#1A0806"), 2.1)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(6.3, 6.3), QPointF(11.7, 11.7))
                p.drawLine(QPointF(11.7, 6.3), QPointF(6.3, 11.7))
            else:
                pen = QPen(QColor("#1D1300"), 2.2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(9, 5.4), QPointF(9, 9.8))
                p.drawPoint(QPointF(9, 12.6))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.TEXT_4))
            p.drawEllipse(r.adjusted(4, 4, -4, -4))
        p.end()


class HLine(QWidget):
    def __init__(self, color: str = T.HAIRLINE, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedHeight(1)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy().Expanding,
                           self.sizePolicy().verticalPolicy().Fixed)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), self._color)
        p.end()


class Starfield:
    """Tiny decorative helper (unused placeholder to keep module cohesive)."""

    @staticmethod
    def ease_out(t: float) -> float:
        return 1.0 - math.pow(1.0 - t, 3)
