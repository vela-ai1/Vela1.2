"""The notch: a frameless, always-on-top black pill at the top of the screen.

Collapsed it is a slim notch pill; summoned (Ctrl+Space) it springs open into
a minimal panel with an ask field, quick chips and a live activity feed.
"""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize,
    Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPalette,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .. import theme as T
from ..core import commands
from ..winapi import windows as win_windows
from . import icons
from .widgets import (
    HLine, IconButton, KbdHint, PillButton, StatusDot, StepIcon, ToggleSwitch, font, qc,
)

log = logging.getLogger("vela.ui")

CHIPS = ["What's on my screen?", "Take a screenshot", "Open Notepad", "Show desktop"]
PLACEHOLDER = "Ask Vela to do anything…"
CONFIRM_TIMEOUT = 60


def notch_path(rect: QRectF, radius: float) -> QPainterPath:
    """Rectangle with only the bottom corners rounded (macOS-notch style)."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    r = max(0.0, min(radius, w / 2.0, h))
    p = QPainterPath()
    p.moveTo(x, y)
    p.lineTo(x + w, y)
    p.lineTo(x + w, y + h - r)
    p.quadTo(x + w, y + h, x + w - r, y + h)
    p.lineTo(x + r, y + h)
    p.quadTo(x, y + h, x, y + h - r)
    p.closeSubpath()
    return p


# ------------------------------------------------------------------ feed widgets

class _HFW(QWidget):
    """A widget whose height depends on its width (wrapping content)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        sp = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        lay = self.layout()
        if lay is None:
            return super().heightForWidth(w)
        h = lay.heightForWidth(w)
        return h if h > 0 else lay.sizeHint().height()

    def sizeHint(self) -> QSize:  # noqa: N802
        lay = self.layout()
        return lay.sizeHint() if lay is not None else super().sizeHint()


def _wrap_label(text: str, fnt: QFont, color: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setFont(fnt)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setStyleSheet(f"color: {color}; background: transparent;")
    lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    # Let the label ask for the height it needs once the width is known.
    sp = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    sp.setHeightForWidth(True)
    lab.setSizePolicy(sp)
    return lab


class _BubbleBody(_HFW):
    """User message bubble. Width is fixed at creation time so the wrapped
    height is exact and the panel never mis-sizes or shows a stray scrollbar."""

    MAX_LABEL_W = 480
    PAD_X = 14
    PAD_TOP = 8
    PAD_BOTTOM = 9
    MIN_W = 44

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._f = font(14)
        natural = QFontMetrics(self._f).horizontalAdvance(text.split("\n", 1)[0])
        if "\n" in text:
            natural = self.MAX_LABEL_W
        label_w = max(self.MIN_W, min(self.MAX_LABEL_W, natural + 2))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(self.PAD_X, self.PAD_TOP, self.PAD_X, self.PAD_BOTTOM)
        self._label = _wrap_label(text, self._f, T.TEXT)
        self._label.setFixedWidth(label_w)
        lay.addWidget(self._label)
        text_h = max(int(self._label.heightForWidth(label_w)), QFontMetrics(self._f).height())
        self._h = self.PAD_TOP + text_h + self.PAD_BOTTOM
        self.setFixedSize(label_w + self.PAD_X * 2, self._h)

    def heightForWidth(self, _w: int) -> int:  # noqa: N802
        return self._h

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), self._h)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#202024"))
        p.drawRoundedRect(r, 15, 15)
        p.end()


class UserBubble(_HFW):
    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(46, 3, 2, 3)
        lay.addStretch(1)
        self.body = _BubbleBody(text)
        lay.addWidget(self.body, 0)


class SayRow(_HFW):
    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 5, 10, 3)
        lay.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(icons.pixmap("sparkle", T.ACCENT, 15, 2.0))
        icon.setFixedSize(16, 18)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet("background: transparent;")
        lay.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        self.label = _wrap_label(text, font(14), "#ECECF2")
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.label, 1)

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        lw = max(60, w - (3 + 10 + 16 + 10))
        th = int(self.label.heightForWidth(lw))
        if th <= 0:
            th = QFontMetrics(self.label.font()).height()
        return 5 + 3 + max(18, th)


class StepRow(_HFW):
    def __init__(self, title: str, detail: str = "", state: str = "running",
                 parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 2, 8, 2)
        lay.setSpacing(10)
        self.icon = StepIcon(state)
        self.title = QLabel(title)
        self.title.setFont(font(13, QFont.Weight.Medium))
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setStyleSheet("background: transparent;")
        self.detail = QLabel("")
        self.detail.setFont(font(12))
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setStyleSheet(f"color: {T.TEXT_3}; background: transparent;")
        self.detail.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch(1)
        lay.addWidget(self.detail, 0, Qt.AlignmentFlag.AlignVCenter)
        self._apply_state(state, detail)

    def heightForWidth(self, _w: int) -> int:  # noqa: N802
        # Single-line row; leave room for the label's real font metrics.
        return max(26, QFontMetrics(self.title.font()).height() + 10)

    def _apply_state(self, state: str, detail: str) -> None:
        self.icon.set_state(state)
        if state == "running":
            self.title.setStyleSheet(f"color: {T.TEXT}; background: transparent;")
        elif state == "error":
            self.title.setStyleSheet("color: #FF8E88; background: transparent;")
        else:
            self.title.setStyleSheet(f"color: #C6C6CF; background: transparent;")
        detail = (detail or "").strip()
        if detail:
            fm = QFontMetrics(self.detail.font())
            detail = fm.elidedText(detail, Qt.TextElideMode.ElideRight, 300)
        self.detail.setText(detail)
        self.title.setMinimumWidth(fm_width(self.title) + 2)

    def update_state(self, state: str, detail: str) -> None:
        self._apply_state(state, detail)


def fm_width(label: QLabel) -> int:
    return QFontMetrics(label.font()).horizontalAdvance(label.text())


class DoneRow(_HFW):
    def __init__(self, summary: str, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 6, 10, 2)
        lay.setSpacing(10)
        icon = StepIcon("ok")
        self.label = _wrap_label(summary, font(13, QFont.Weight.DemiBold), T.TEXT)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.label, 1)

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        lw = max(60, w - (3 + 10 + 18 + 10))
        th = int(self.label.heightForWidth(lw))
        if th <= 0:
            th = QFontMetrics(self.label.font()).height()
        return 6 + 2 + max(18, th)


class ErrorCard(_HFW):
    def __init__(self, message: str, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 4, 6, 4)
        self._card = _CardFrame("#2A1513", T.rgba(T.RED, 0.30))
        lay = QHBoxLayout(self._card)
        lay.setContentsMargins(13, 10, 14, 10)
        lay.setSpacing(10)
        icon = StepIcon("error")
        self.label = _wrap_label(message, font(13), "#FFB6B0")
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.label, 1)
        outer.addWidget(self._card)

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        lw = max(120, w - 63)  # outer + card + icon + spacings
        th = int(self.label.heightForWidth(lw))
        if th <= 0:
            th = QFontMetrics(self.label.font()).height()
        return 4 + 4 + 10 + 10 + max(18, th)


class _CardFrame(QWidget):
    """Rounded card background."""

    def __init__(self, bg: str, border: str, radius: int = 14, parent: QWidget | None = None):
        super().__init__(parent)
        self._bg = QColor(bg)
        self._border = QColor(border)
        self._radius = radius

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(self._bg)
        p.setPen(self._border)
        p.drawRoundedRect(r, self._radius, self._radius)
        p.end()


class ConfirmCard(_HFW):
    allow = Signal()
    deny = Signal()

    def __init__(self, text: str, reason: str, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = _CardFrame("#1B1408", T.rgba(T.ORANGE, 0.34))
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 11, 12, 11)
        lay.setSpacing(10)
        icon = StepIcon("warn")
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        self.title = _wrap_label(text, font(13, QFont.Weight.DemiBold), T.TEXT)
        self.reason = _wrap_label(reason, font(12), "#FFB340")
        text_col.addWidget(self.title)
        text_col.addWidget(self.reason)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        btns = QHBoxLayout()
        btns.setSpacing(6)
        self.cancel_btn = PillButton("Cancel", "ghost", height=28, pad=11)
        self.allow_btn = PillButton("Allow", "warning", height=28, pad=13)
        self.cancel_btn.clicked.connect(self.deny.emit)
        self.allow_btn.clicked.connect(self.allow.emit)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.allow_btn)
        right.addLayout(btns)
        self.countdown = QLabel("")
        self.countdown.setFont(font(11))
        self.countdown.setStyleSheet(f"color: {T.TEXT_3}; background: transparent;")
        self.countdown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        right.addWidget(self.countdown)
        lay.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(text_col, 1)
        lay.addLayout(right, 0)
        outer.addWidget(card)
        self._text_col = text_col

    def set_countdown(self, seconds: int) -> None:
        self.countdown.setText(f"Auto-cancel in {max(0, seconds)}s")

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        right_w = max(self.cancel_btn.width() + self.allow_btn.width() + 6,
                      QFontMetrics(self.countdown.font()).horizontalAdvance("Auto-cancel in 60s"))
        text_w = max(120, w - 14 - 12 - 18 - 10 - 10 - right_w)
        th = int(self.title.heightForWidth(text_w)) + 2 + int(self.reason.heightForWidth(text_w))
        if th <= 2:
            th = 40
        rhs = self.allow_btn.height() + 5 + QFontMetrics(self.countdown.font()).height()
        return 11 + 11 + max(th, rhs) + 2


# ---------------------------------------------------------------- collapsed pill

class _CollapsedView(QWidget):
    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._text = "Ask Vela"
        self._hover = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_hover)
        self._dot = StatusDot(T.ACCENT, self)
        self._kbd = KbdHint("Ctrl Space", self)
        self._f_text = font(13, QFont.Weight.DemiBold)
        self._f_kbd = font(11, QFont.Weight.Medium)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_state(self, text: str, color: str, pulsing: bool) -> None:
        self._text = text
        self._dot.set_state(color, pulsing)
        self.update()

    def set_hotkey(self, combo: str) -> None:
        self._kbd.setText(combo.replace("+", " "))
        self._layout_children()

    def preferred_width(self) -> int:
        fm = QFontMetrics(self._f_text)
        tw = max(fm.horizontalAdvance(s) for s in ("Ask Vela", "Working…", "Listening…", "Transcribing…"))
        return max(T.COLLAPSED_W, 37 + tw + 10 + self._kbd.width() + 14)

    def _on_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._layout_children()
        super().resizeEvent(event)

    def _layout_children(self) -> None:
        h = self.height()
        self._dot.move(16, (h - 14) // 2 + 1)
        kw = self._kbd.width()
        self._kbd.move(self.width() - 14 - kw, (h - 20) // 2)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, -1.0, -0.5, -0.5)
        if self._hover > 0.01:
            path = notch_path(r, T.COLLAPSED_R)
            p.fillPath(path, QColor(255, 255, 255, int(18 * self._hover)))
        # label
        base = QColor("#B9B9C4")
        hot = QColor(T.TEXT)
        t = self._hover
        col = QColor(
            int(base.red() + (hot.red() - base.red()) * t),
            int(base.green() + (hot.green() - base.green()) * t),
            int(base.blue() + (hot.blue() - base.blue()) * t),
        )
        p.setPen(col)
        p.setFont(self._f_text)
        text_rect = QRectF(37, 0, self._kbd.x() - 37 - 8, self.height())
        p.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._text)
        p.end()


# ------------------------------------------------------------------ suggestions

class SuggestionRow(QAbstractButton):
    """One suggestion row: a command, an app, or a file/folder to open."""

    def __init__(self, item, parent: QWidget | None = None):
        super().__init__(parent)
        if isinstance(item, str):
            self._value = item
            raw = item.rstrip()
            self._label = raw + " …" if item.endswith(" ") else item
            self._hint = ""
            self._template = item.endswith(" ")
        else:
            self._value = str(getattr(item, "value", ""))
            self._label = str(getattr(item, "label", "") or self._value)
            self._hint = str(getattr(item, "hint", "") or "")
            self._template = bool(getattr(item, "template", False))
        if self._template and not self._label.rstrip().endswith("…"):
            self._label = self._label.rstrip() + " …"
        self._selected = False
        self._f = font(13)
        self._fh = font(11)
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if self._hint:
            self.setToolTip(f"{self._label}\n{self._hint}")
        else:
            self.setToolTip(self._label)

    def value(self) -> str:
        return self._value

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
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
        hot = self._selected or self.underMouse() or self.isDown()
        if hot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("#FFFFFF", 26 if self.isDown() else 15))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        pm = icons.pixmap("corner-down-left", T.ACCENT if self._selected else T.TEXT_3, 14, 2.1)
        w = pm.width() / pm.devicePixelRatio()
        h = pm.height() / pm.devicePixelRatio()
        p.drawPixmap(QPointF(11.0, (self.height() - h) / 2.0), pm)

        hint = self._hint
        hint_w = 0.0
        if hint:
            fmh = QFontMetrics(self._fh)
            hint_w = min(float(fmh.horizontalAdvance(hint)), max(60.0, self.width() * 0.42))
            hint = fmh.elidedText(hint, Qt.TextElideMode.ElideLeft, int(hint_w))
        label_right = self.width() - 12.0 - (hint_w + 12.0 if hint else 0.0)
        label_w = max(24.0, label_right - 34.0)
        fml = QFontMetrics(self._f)
        label = fml.elidedText(self._label, Qt.TextElideMode.ElideRight, int(label_w))
        p.setPen(QColor(T.TEXT if hot else "#C9C9D2"))
        p.setFont(self._f)
        p.drawText(QRectF(34.0, 0.0, label_w, float(self.height())),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)
        if hint:
            p.setPen(QColor(T.TEXT_3))
            p.setFont(self._fh)
            p.drawText(QRectF(self.width() - 12.0 - hint_w, 0.0, hint_w, float(self.height())),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), hint)
        p.end()


class SuggestionsPanel(QWidget):
    """Compact list of command + local-index suggestions shown while typing."""

    picked = Signal(str)
    ROW_H = 32
    GAP = 4
    TOP = 6
    BOTTOM = 8

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(16, self.TOP, 16, self.BOTTOM)
        self._lay.setSpacing(self.GAP)
        self._rows: list[SuggestionRow] = []
        self.hide()

    def set_items(self, items: list) -> None:
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._rows = []
        for entry in items:
            row = SuggestionRow(entry, self)
            value = row.value()
            row.clicked.connect(lambda _checked=False, v=value: self.picked.emit(v))
            self._lay.addWidget(row)
            self._rows.append(row)
        if not items:
            self.setFixedHeight(0)
            return
        count = len(items)
        self.setFixedHeight(self.TOP + self.BOTTOM + count * self.ROW_H + (count - 1) * self.GAP)

    def set_selected(self, index: int) -> None:
        for i, row in enumerate(self._rows):
            row.set_selected(i == index)


# -------------------------------------------------------------- expanded panel

class ExpandedView(QWidget):
    def __init__(self, controller, notch: "NotchWindow"):
        super().__init__(notch)
        self.controller = controller
        self.notch_ref = notch
        self._rows: dict[str, StepRow] = {}
        self._feed_count = 0
        self._locked = False
        self._chips_visible = True
        self._confirm_card: ConfirmCard | None = None
        self._sug_items: list[str] = []
        self._sug_data: list[commands.Suggestion] = []
        self._sug_sel = -1
        self._sug_timer = QTimer(self)
        self._sug_timer.setSingleShot(True)
        self._sug_timer.setInterval(110)
        self._sug_timer.timeout.connect(self._refresh_index_suggestions)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- header ---------------------------------------------------------
        header = QWidget(self)
        header.setFixedHeight(T.HEADER_H)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 13, 14, 11)
        hl.setSpacing(10)
        self.glyph = QLabel(header)
        self.glyph.setPixmap(icons.pixmap("sparkle", T.ACCENT, 19, 2.0))
        self.glyph.setFixedSize(22, 32)
        self.glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.glyph.setStyleSheet("background: transparent;")
        self.spinner = StepIcon("running", header)
        self.spinner.setFixedSize(20, 20)
        self.spinner.hide()
        self.input = QLineEdit(header)
        self.input.setFont(font(16))
        self.input.setPlaceholderText(PLACEHOLDER)
        self.input.setStyleSheet(
            "QLineEdit { background: transparent; border: none; padding: 0px; "
            f"color: {T.TEXT}; selection-background-color: {T.ACCENT}; selection-color: #FFFFFF; }}"
        )
        pal = self.input.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#5D5D66"))
        pal.setColor(QPalette.ColorRole.Text, QColor(T.TEXT))
        self.input.setPalette(pal)
        self.input.setClearButtonEnabled(False)
        self.mic = IconButton("mic", T.TEXT_2, 18, 32, "ghost", tooltip="Voice input")
        self.send = IconButton("arrow-up", "#FFFFFF", 17, 32, "primary", stroke=2.5, tooltip="Run")
        self.send.setEnabled(False)
        hl.addWidget(self.glyph)
        hl.addWidget(self.spinner)
        hl.addWidget(self.input, 1)
        hl.addWidget(self.mic)
        hl.addWidget(self.send)
        root.addWidget(header)

        root.addWidget(HLine(T.HAIRLINE))

        # --- live command suggestions (replace quick chips while typing) -------
        self.suggestions = SuggestionsPanel(self)
        root.addWidget(self.suggestions)

        # --- quick chips ------------------------------------------------------
        self.chips = QWidget(self)
        self.chips.setFixedHeight(T.CHIPS_H)
        cl = QHBoxLayout(self.chips)
        cl.setContentsMargins(20, 8, 20, 8)
        cl.setSpacing(8)
        for label in CHIPS:
            b = PillButton(label, "ghost", height=28, pad=13, font_size=12)
            b.clicked.connect(lambda _checked=False, s=label: self._run_text(s))
            cl.addWidget(b)
        cl.addStretch(1)
        root.addWidget(self.chips)

        # --- activity feed ------------------------------------------------------
        self.feed_scroll = QScrollArea(self)
        self.feed_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.feed_scroll.setWidgetResizable(True)
        self.feed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.feed_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.feed_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { width: 6px; background: transparent; margin: 2px 0 2px 0; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.16); border-radius: 3px; min-height: 24px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.28); }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        self.feed_scroll.viewport().setAutoFillBackground(False)
        self.feed_host = QWidget(self.feed_scroll)
        self.feed_host.setStyleSheet("background: transparent;")
        self.feed = QVBoxLayout(self.feed_host)
        self.feed.setContentsMargins(18, 6, 18, 8)
        self.feed.setSpacing(6)
        self.feed_scroll.setWidget(self.feed_host)
        self.feed_scroll.hide()
        root.addWidget(self.feed_scroll)

        # --- confirm area --------------------------------------------------------
        self.confirm_wrap = QWidget(self)
        self.confirm_layout = QVBoxLayout(self.confirm_wrap)
        self.confirm_layout.setContentsMargins(18, 4, 18, 6)
        self.confirm_wrap.hide()
        root.addWidget(self.confirm_wrap)

        # --- footer ---------------------------------------------------------------
        footer = QWidget(self)
        footer.setFixedHeight(T.FOOTER_H)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 6, 16, 10)
        fl.setSpacing(8)
        self.status = QLabel("Ready", footer)
        self.status.setFont(font(12))
        self.status.setStyleSheet(f"color: {T.TEXT_3}; background: transparent;")
        self.stop_btn = PillButton("Stop", "danger", icon_name="stop", height=28, pad=11)
        self.stop_btn.hide()
        self.settings_btn = IconButton("gear", T.TEXT_2, 16, 28, "ghost", tooltip="Settings")
        self.quit_btn = IconButton("power", T.TEXT_2, 16, 28, "ghost", tooltip="Quit Vela")
        self.esc_hint = KbdHint("Esc", footer)
        fl.addWidget(self.status)
        fl.addStretch(1)
        fl.addWidget(self.stop_btn)
        fl.addWidget(self.settings_btn)
        fl.addWidget(self.quit_btn)
        fl.addWidget(self.esc_hint)
        root.addWidget(footer)
        self.footer = footer

        # --- wiring ---------------------------------------------------------------
        self.input.returnPressed.connect(self._submit)
        self.input.textChanged.connect(self._on_text)
        self.suggestions.picked.connect(self._on_suggestion_picked)
        self.send.clicked.connect(self._submit)
        self.mic.clicked.connect(self.controller.toggle_listening)
        self.settings_btn.clicked.connect(self.controller.open_settings)
        self.quit_btn.clicked.connect(self.controller.quit)
        self.stop_btn.clicked.connect(self.controller.stop_current)
        self.input.installEventFilter(self)

    # ------------------------------------------------------------------ events
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.notch_ref.handle_escape()
                return True
            if self._sug_items and not self._locked:
                n = len(self._sug_items)
                if key == Qt.Key.Key_Down:
                    self._sug_sel = 0 if self._sug_sel < 0 else min(n - 1, self._sug_sel + 1)
                    self.suggestions.set_selected(self._sug_sel)
                    return True
                if key == Qt.Key.Key_Up:
                    self._sug_sel = n - 1 if self._sug_sel < 0 else max(0, self._sug_sel - 1)
                    self.suggestions.set_selected(self._sug_sel)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._sug_sel >= 0:
                    self._pick_suggestion(self._sug_items[self._sug_sel])
                    return True
                if key == Qt.Key.Key_Tab and not (
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                ):
                    idx = self._sug_sel if self._sug_sel >= 0 else 0
                    self._complete_suggestion(self._sug_items[idx])
                    return True
        return super().eventFilter(obj, event)

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text or self._locked:
            return
        self._run_text(text)

    def _run_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text or self._locked:
            return
        self.input.clear()
        self.controller.submit(text)

    def _on_text(self, text: str) -> None:
        self.send.setEnabled(bool(text.strip()) and not self._locked)
        self._sug_sel = -1
        if self._locked:
            self._sug_timer.stop()
            self._set_suggestions([])
        else:
            # Instant command completions first; indexed files/apps/folders are
            # appended once typing pauses briefly so the field stays snappy.
            self._set_suggestions(commands.suggest_all(text, limit=4, include_index=False))
            self._sug_timer.start()
        self.notch_ref.on_user_typing()

    def _refresh_index_suggestions(self) -> None:
        if self._locked:
            return
        text = self.input.text()
        self._set_suggestions(commands.suggest_all(text, limit=4))

    def apply_transcript(self, text: str) -> None:
        """Show a finished transcript with its full suggestions immediately."""
        self._sug_timer.stop()
        self._sug_sel = -1
        self.input.blockSignals(True)
        self.input.setText(text)
        self.input.blockSignals(False)
        self._set_suggestions(commands.suggest_all(text, limit=4))
        self.set_send_enabled(bool(text.strip()))

    # -------------------------------------------------------------- suggestions
    def _set_suggestions(self, items: list[commands.Suggestion]) -> None:
        values = [s.value for s in items]
        if values == self._sug_items:
            if self._sug_sel != -1:
                self._sug_sel = -1
                self.suggestions.set_selected(-1)
            return
        self._sug_items = values
        self._sug_data = list(items)
        self._sug_sel = -1
        self.suggestions.set_items(self._sug_data)
        self._apply_quick_visibility()
        self.notch_ref.on_content_changed()

    def _apply_quick_visibility(self) -> None:
        show_sug = bool(self._sug_items) and not self._locked
        self.suggestions.setVisible(show_sug)
        self.chips.setVisible(self._chips_visible and not show_sug)

    def _on_suggestion_picked(self, text: str) -> None:
        if self._locked:
            return
        self._pick_suggestion(text)

    def _pick_suggestion(self, text: str) -> None:
        item = next((s for s in self._sug_data if s.value == text), None)
        is_template = bool(item.template) if item is not None else text.endswith(" ")
        if is_template or text.endswith(" "):
            self._complete_suggestion(text)
        else:
            self._run_text(text)

    def _complete_suggestion(self, text: str) -> None:
        self.input.setText(text)
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)
        self.input.setCursorPosition(len(text))

    # --------------------------------------------------------------- public API
    def set_send_enabled(self, enabled: bool) -> None:
        self.send.setEnabled(enabled and bool(self.input.text().strip()) and not self._locked)

    def set_input_enabled(self, enabled: bool, placeholder: str | None = None) -> None:
        self.input.setEnabled(enabled)
        if placeholder is not None:
            self.input.setPlaceholderText(placeholder)
        self._locked = not enabled
        self._sug_sel = -1
        self._sug_timer.stop()
        if enabled:
            self._set_suggestions(
                commands.suggest_all(self.input.text(), limit=4, include_index=False)
            )
            if self.input.text().strip():
                self._sug_timer.start()
        else:
            self._set_suggestions([])
        self._apply_quick_visibility()
        self.set_send_enabled(enabled and bool(self.input.text().strip()))

    def has_suggestions(self) -> bool:
        return bool(self._sug_items) and not self._locked

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_hotkey_hint_visible(self, visible: bool) -> None:
        self.esc_hint.setVisible(visible)

    def set_thinking(self, thinking: bool) -> None:
        self.glyph.setVisible(not thinking)
        self.spinner.setVisible(thinking)

    def set_chips_visible(self, visible: bool) -> None:
        self._chips_visible = visible
        self._apply_quick_visibility()

    # -------------------------------------------------------------------- feed
    def clear_feed(self) -> None:
        while self.feed.count():
            item = self.feed.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._rows.clear()
        self._feed_count = 0
        self.feed_scroll.hide()

    def add_feed(self, widget: QWidget) -> None:
        self.feed.addWidget(widget)
        self._feed_count += 1
        if not self.feed_scroll.isVisible():
            self.feed_scroll.show()
        self.notch_ref.on_content_changed()
        QTimer.singleShot(0, self.scroll_bottom)

    def add_user(self, text: str) -> None:
        self.add_feed(UserBubble(text))

    def add_say(self, text: str) -> None:
        self.add_feed(SayRow(text))

    def add_done(self, summary: str) -> None:
        self.add_feed(DoneRow(summary))

    def add_error(self, message: str) -> None:
        self.add_feed(ErrorCard(message))

    def add_step(self, step_id: str, title: str) -> None:
        if step_id in self._rows:
            return
        row = StepRow(title, state="running")
        self._rows[step_id] = row
        self.add_feed(row)

    def update_step(self, step_id: str, state: str, detail: str) -> None:
        row = self._rows.get(step_id)
        if row is not None:
            row.update_state(state, detail)
            self.notch_ref.on_content_changed()

    def scroll_bottom(self) -> None:
        bar = self.feed_scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ---------------------------------------------------------------- confirm UI
    def show_confirm(self, text: str, reason: str) -> ConfirmCard:
        self.hide_confirm()
        card = ConfirmCard(text, reason)
        card.allow.connect(self.controller.allow_confirm)
        card.deny.connect(self.controller.deny_confirm)
        self._confirm_card = card
        self.confirm_layout.addWidget(card)
        self.confirm_wrap.show()
        self.notch_ref.on_content_changed()
        return card

    def hide_confirm(self) -> None:
        while self.confirm_layout.count():
            item = self.confirm_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._confirm_card = None
        self.confirm_wrap.hide()

    @property
    def has_confirm(self) -> bool:
        return self.confirm_wrap.isVisible() and self._confirm_card is not None

    # ----------------------------------------------------------------- geometry
    def _apply_row_heights(self, width: int) -> int:
        """Pin every feed row to its measured height for this width and return
        the total feed height. Fixed rows can't be stretched by the layout, so
        the panel height and the real content height always agree."""
        if self._feed_count == 0:
            return 0
        inner = max(140, width - 36 - 8)  # feed margins + scrollbar gutter
        total = 6 + 8
        n = self.feed.count()
        for i in range(n):
            item = self.feed.itemAt(i)
            w = item.widget() if item is not None else None
            if w is None:
                continue
            h = int(w.heightForWidth(inner)) if w.hasHeightForWidth() else -1
            if h <= 0:
                h = w.sizeHint().height()
            h = max(h, 20)
            if w.minimumHeight() != h or w.maximumHeight() != h:
                w.setFixedHeight(h)
            total += h
            if i < n - 1:
                total += self.feed.spacing()
        return min(total, T.FEED_MAX_H)

    def feed_height(self, width: int) -> int:
        if self._feed_count == 0:
            return 0
        # Measured heights are already pinned by target_height(); just sum them.
        inner = max(140, width - 36 - 8)
        total = 6 + 8
        n = self.feed.count()
        for i in range(n):
            item = self.feed.itemAt(i)
            w = item.widget() if item is not None else None
            if w is None:
                continue
            h = w.minimumHeight() if w.minimumHeight() == w.maximumHeight() else (
                int(w.heightForWidth(inner)) if w.hasHeightForWidth() else w.sizeHint().height())
            total += max(int(h), 20)
            if i < n - 1:
                total += self.feed.spacing()
        return min(total, T.FEED_MAX_H)

    def target_height(self, width: int) -> int:
        feed_h = self._apply_row_heights(width) if self._feed_count else 0
        h = T.HEADER_H + 1
        if self.suggestions.isVisible():
            h += self.suggestions.height()
        elif self.chips.isVisible():
            h += T.CHIPS_H
        h += feed_h
        if self.confirm_wrap.isVisible() and self._confirm_card is not None:
            h += self.confirm_layout.contentsMargins().top() + \
                self.confirm_layout.contentsMargins().bottom() + \
                self._confirm_card.heightForWidth(width - 36)
        h += T.FOOTER_H + 8
        return int(h)


# ------------------------------------------------------------------ notch window

class NotchWindow(QWidget):
    def __init__(self, controller):
        super().__init__(None)
        self.controller = controller
        self._expanded = False
        self._busy = False
        self._listening = False
        self._transcribing = False
        self._answer_mode = False
        self._done_flash = False
        self._confirm_sid: str | None = None
        self._confirm_remaining = 0
        self._hotkey = "Ctrl+Space"
        self.preview_mode = False  # pinned-open for --preview screenshots
        self._anim: QPropertyAnimation | None = None
        self._anim_mode: str | None = None
        self._pending_reconcile = False
        self._ew = T.EXPANDED_W
        self._tx = 0
        self._ty = 0
        self._ever_active = False
        self._focus_grace = 0.0
        self._quitting = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Vela")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.collapsed = _CollapsedView(self)
        self.collapsed.clicked.connect(self.summon)
        self.expanded = ExpandedView(controller, self)
        self.expanded.hide()

        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._auto_collapse)
        self._confirm_timer = QTimer(self)
        self._confirm_timer.setInterval(1000)
        self._confirm_timer.timeout.connect(self._confirm_tick)
        self._done_timer = QTimer(self)
        self._done_timer.setSingleShot(True)
        self._done_timer.timeout.connect(self._clear_done_flash)
        # Backup for outside-click detection: Qt's ActivationChange can be
        # missed on frameless tool windows, so also watch the Win32 foreground.
        self._focus_poll = QTimer(self)
        self._focus_poll.setInterval(180)
        self._focus_poll.timeout.connect(self._poll_focus)
        self._focus_poll.start()

        self.set_hotkey(self._hotkey)
        self._place_collapsed_initial()
        self._sync_collapsed()

    # ------------------------------------------------------------------ helpers
    def _screen_geo(self) -> QRect:
        screen = None
        try:
            screen = QApplication.screenAt(self.cursor().pos())
        except Exception:
            screen = None
        if screen is None:
            try:
                screen = QApplication.primaryScreen()
            except Exception:
                screen = None
        return screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)

    def _collapsed_rect(self, geo: QRect) -> QRect:
        w = self.collapsed.preferred_width()
        x = geo.x() + (geo.width() - w) // 2
        return QRect(x, geo.y(), w, T.COLLAPSED_H)

    def _expanded_rect(self) -> QRect:
        geo = self._screen_geo()
        ew = max(360, min(T.EXPANDED_W, geo.width() - 32))
        self._ew = ew
        x = geo.x() + (geo.width() - ew) // 2
        self._tx, self._ty = x, geo.y()
        h = self.expanded.target_height(ew)
        return QRect(x, geo.y(), ew, h)

    def _place_collapsed_initial(self) -> None:
        self.setGeometry(self._collapsed_rect(self._screen_geo()))

    # ------------------------------------------------------------------- state
    def set_hotkey(self, combo: str) -> None:
        self._hotkey = combo
        self.collapsed.set_hotkey(combo)
        if not self._expanded and self._anim_mode is None and self.isVisible():
            self.setGeometry(self._collapsed_rect(self._screen_geo()))

    def refresh_status(self) -> None:
        if self._busy:
            if self._answer_mode:
                text = "Waiting for your answer"
            elif self._listening:
                text = "Listening… click the mic to stop"
            elif self._transcribing:
                text = "Transcribing…"
            else:
                text = "Working…"
        elif self._listening:
            text = "Listening… click the mic to stop"
        elif self._transcribing:
            text = "Transcribing…"
        else:
            text = self.controller.ready_text()
        self.expanded.status.setText(text)
        self._sync_collapsed()

    def _sync_collapsed(self) -> None:
        if self._listening:
            state = ("Listening…", T.RED, True)
        elif self._transcribing:
            state = ("Transcribing…", T.ORANGE, True)
        elif self._busy:
            state = ("Working…", T.ACCENT, True)
        elif self._done_flash:
            state = ("Done", T.GREEN, False)
        else:
            state = ("Ask Vela", T.ACCENT, False)
        self.collapsed.set_state(*state)

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def is_answering(self) -> bool:
        return self._answer_mode

    # ---------------------------------------------------------------- animation
    def resizeEvent(self, event) -> None:  # noqa: N802
        w, h = self.width(), self.height()
        self.collapsed.setGeometry(0, 0, w, h)
        self.expanded.setGeometry(0, 0, w, h)
        super().resizeEvent(event)

    def _animate_to(self, end: QRect, ms: int, mode: str) -> None:
        if self._anim is not None:
            self._anim.stop()
        anim = QPropertyAnimation(self, b"geometry", self)
        anim.setDuration(ms)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(self.geometry())
        anim.setEndValue(end)
        anim.finished.connect(self._anim_finished)
        self._anim = anim
        self._anim_mode = mode
        self._pending_reconcile = False
        anim.start()

    def _anim_finished(self) -> None:
        mode = self._anim_mode
        self._anim = None
        self._anim_mode = None
        if mode == "collapse":
            self._expanded = False
            self._ever_active = False
            self.expanded.hide()
            self.setGeometry(self._collapsed_rect(self._screen_geo()))
            self.collapsed.setGeometry(0, 0, self.width(), self.height())
            self.collapsed.show()
            self.collapsed.raise_()
            self._sync_collapsed()
            self.controller.on_notch_collapsed()
            return
        if mode == "expand":
            end = self._expanded_rect()
            if self.geometry() != end:
                self._animate_to(end, 170, "resize")
            return
        if self._pending_reconcile:
            self._reconcile(True)

    def _reconcile(self, animate: bool = True) -> None:
        if not self._expanded:
            return
        if self._anim_mode is not None:
            self._pending_reconcile = True
            return
        end = self._expanded_rect()
        if self.geometry() == end:
            return
        if animate and self.isVisible():
            self._animate_to(end, 180, "resize")
        else:
            self.setGeometry(end)

    def on_content_changed(self) -> None:
        self._reconcile(True)

    # -------------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        radius = T.COLLAPSED_R if (self._anim_mode == "collapse" or not self._expanded) else T.BOTTOM_R
        r = QRectF(self.rect()).adjusted(0.5, -1.0, -0.5, -0.5)
        path = notch_path(r, radius)
        grad = QLinearGradient(0, 0, 0, max(1, self.height()))
        grad.setColorAt(0.0, QColor(T.NOTCH_BG_TOP))
        grad.setColorAt(1.0, QColor(T.NOTCH_BG_BOTTOM))
        p.fillPath(path, grad)
        p.setPen(qc("#FFFFFF", 22))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._auto_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.on_user_typing()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ actions
    def summon(self) -> None:
        """Open the notch on the screen the mouse is on."""
        self._auto_timer.stop()
        if self._anim_mode == "expand":
            return
        self._expanded = True
        self._ever_active = False
        self._focus_grace = time.monotonic() + 0.6
        end = self._expanded_rect()
        self._done_flash = False
        self._done_timer.stop()
        self.collapsed.hide()
        # Prepare expanded content clipped inside the window's current size.
        self.expanded.setGeometry(0, 0, max(self.width(), end.width()), self.expanded.target_height(end.width()))
        self.expanded.show()
        self.expanded.raise_()
        if not self.isVisible():
            self.setGeometry(self._collapsed_rect(self._screen_geo()))
        self._animate_to(end, T.EASE_MS, "expand")
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            win_windows.force_foreground(int(self.winId()))
        except Exception:
            pass
        QTimer.singleShot(30, self.expanded.focus_input)
        if self.isActiveWindow() or self._foreground_is_self():
            self._ever_active = True
        self._sync_collapsed()
        self.refresh_status()
        self._arm_auto()

    def show_collapsed(self) -> None:
        """Show the idle notch pill without expanding it (used at startup)."""
        if self._expanded or self._anim_mode is not None:
            return
        self._ever_active = False
        self.setGeometry(self._collapsed_rect(self._screen_geo()))
        self.collapsed.setGeometry(0, 0, self.width(), self.height())
        self.expanded.hide()
        self.collapsed.show()
        self.collapsed.raise_()
        self.show()
        self.raise_()
        self._sync_collapsed()
        self.refresh_status()

    def toggle(self) -> None:
        if self._expanded and self._anim_mode != "collapse":
            self.collapse()
        else:
            self.summon()

    def collapse(self) -> None:
        if not self._expanded and self._anim_mode != "expand":
            return
        log.debug("collapse requested (expanded=%s anim=%s busy=%s)",
                  self._expanded, self._anim_mode, self._busy)
        self._auto_timer.stop()
        self._ever_active = False
        self._done_flash = False
        self._done_timer.stop()
        if self._confirm_sid is not None:
            self._answer_confirm(False)
        if self.expanded.has_confirm:
            self.expanded.hide_confirm()
        if self._answer_mode:
            self._answer_mode = False
            self.controller.stop_current()
        if self._listening:
            self.controller.cancel_listening()
        # Keep the expanded content visible while the window shrinks; it gets
        # clipped naturally by the animating window and is hidden when done.
        self._expanded = False
        geo = self._screen_geo()
        end = self._collapsed_rect(geo)
        self._animate_to(end, 210, "collapse")

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.handle_escape()
            event.accept()
            return
        super().keyPressEvent(event)

    def allow_quit(self) -> None:
        """Let the next close event through (Vela is really quitting)."""
        self._quitting = True

    def closeEvent(self, event) -> None:  # noqa: N802
        # Alt+F4 on the notch should only tuck it away, never quit Vela —
        # unless Vela itself is quitting (tray Quit, --quit, uninstall/update).
        if self._quitting:
            event.accept()
            return
        event.ignore()
        self.collapse()

    def handle_escape(self) -> None:
        if self._listening:
            self.controller.cancel_listening()
        elif self._confirm_sid is not None:
            self._answer_confirm(False)
        elif self._busy:
            self.controller.stop_current()
        else:
            self.collapse()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange:
            if not self.isActiveWindow() and self._expanded and self._anim_mode is None:
                QTimer.singleShot(70, self._on_blur)
        super().changeEvent(event)

    def _own_hwnd(self) -> int:
        try:
            return int(self.winId())
        except Exception:
            return 0

    def _foreground_is_self(self) -> bool:
        try:
            fg = win_windows.foreground_hwnd()
        except Exception:
            fg = 0
        return bool(fg) and fg == self._own_hwnd()

    def _poll_focus(self) -> None:
        """Collapse when another window takes the foreground (click outside)."""
        if self.preview_mode or not self._expanded or self._anim_mode is not None:
            return
        if self._foreground_is_self() or self.isActiveWindow():
            self._ever_active = True
            return
        if not self._ever_active or time.monotonic() < self._focus_grace:
            return
        log.debug("collapse: foreground left the notch (fg=%s own=%s)",
                  win_windows.foreground_hwnd(), self._own_hwnd())
        self.collapse()

    def _on_blur(self) -> None:
        if not self._expanded or self._anim_mode is not None or self.preview_mode:
            return
        if QApplication.activeWindow() is self or self._foreground_is_self():
            return
        log.debug("collapse: activation lost (fg=%s own=%s)",
                  win_windows.foreground_hwnd(), self._own_hwnd())
        self.collapse()

    def on_user_typing(self) -> None:
        if self._expanded and not self._busy:
            self._arm_auto()

    def _arm_auto(self, seconds: float | None = None) -> None:
        if self.preview_mode:
            return
        if not self._expanded or self._busy or self._listening or self._transcribing:
            return
        if self._confirm_sid is not None or self._answer_mode:
            return
        if seconds is None:
            seconds = float(self.controller.cfg.get("ui", "auto_collapse_sec", 10) or 10)
        if seconds > 0:
            self._auto_timer.start(int(seconds * 1000))

    def _auto_collapse(self) -> None:
        if self.preview_mode:
            return
        if not self._expanded or self._busy or self._listening or self._transcribing:
            return
        if self._confirm_sid is not None or self._answer_mode:
            return
        if self.expanded.input.text().strip():
            self._arm_auto()
            return
        log.debug("collapse: idle timeout")
        self.collapse()

    def _clear_done_flash(self) -> None:
        self._done_flash = False
        self._sync_collapsed()

    # ------------------------------------------------------- controller callbacks
    def begin_task(self, text: str) -> None:
        self._answer_mode = False
        self._done_flash = False
        self._done_timer.stop()
        self.expanded.input.clear()
        self.expanded.clear_feed()
        self.expanded.add_user(text)
        self._set_busy(True)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        ex = self.expanded
        ex.set_thinking(busy)
        ex.stop_btn.setVisible(busy)
        if busy:
            ex.set_chips_visible(False)
            ex.set_input_enabled(False, "Vela is working…")
            self._auto_timer.stop()
        else:
            ex.set_chips_visible(True)
            ex.set_input_enabled(True, PLACEHOLDER)
            ex.set_send_enabled(False)
        self.refresh_status()

    def task_say(self, text: str) -> None:
        self.expanded.add_say(text)
        self._auto_timer.stop()

    def task_step_added(self, step_id: str, title: str) -> None:
        self.expanded.add_step(step_id, title)
        self._auto_timer.stop()

    def task_step_updated(self, step_id: str, state: str, detail: str) -> None:
        self.expanded.update_step(step_id, state, detail)

    def task_ask(self, _question: str) -> None:
        # The question is already shown through task_say.
        self._answer_mode = True
        if not self._expanded:
            self.summon()
        ex = self.expanded
        ex.set_input_enabled(True, "Type your answer…")
        ex.set_send_enabled(False)
        self.refresh_status()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(30, ex.focus_input)

    def answer_submitted(self, text: str) -> None:
        self._answer_mode = False
        self.expanded.add_user(text)
        self.expanded.set_input_enabled(False, "Vela is working…")
        self.refresh_status()

    def task_confirm(self, step_id: str, text: str, reason: str) -> None:
        if not self._expanded:
            self.summon()
        self._confirm_sid = step_id
        self._confirm_remaining = CONFIRM_TIMEOUT
        card = self.expanded.show_confirm(text, reason)
        card.set_countdown(CONFIRM_TIMEOUT)
        self._confirm_timer.start()
        self._auto_timer.stop()
        self.raise_()
        self.activateWindow()
        try:
            win_windows.force_foreground(int(self.winId()))
        except Exception:
            pass

    def _answer_confirm(self, allow: bool) -> None:
        if self._confirm_sid is None:
            return
        self._confirm_sid = None
        self._confirm_timer.stop()
        self.expanded.hide_confirm()
        self.controller.answer_confirm(allow)
        self.on_content_changed()

    def _confirm_tick(self) -> None:
        if self._confirm_sid is None:
            self._confirm_timer.stop()
            return
        self._confirm_remaining -= 1
        card = self.expanded._confirm_card
        if self._confirm_remaining <= 0:
            if card is not None:
                card.set_countdown(0)
            self._answer_confirm(False)
            return
        if card is not None:
            card.set_countdown(self._confirm_remaining)

    def task_finished(self, ok: bool, message: str) -> None:
        self._confirm_sid = None
        self._confirm_timer.stop()
        self.expanded.hide_confirm()
        self._set_busy(False)
        if ok and message:
            self.expanded.add_done(message)
        elif not ok and message:
            self.expanded.add_error(message)
        if ok:
            self._done_flash = True
            self._done_timer.start(14000)
        self._sync_collapsed()
        self.on_content_changed()
        QTimer.singleShot(40, lambda: self._expanded and self.expanded.focus_input())
        self._arm_auto()
        if ok is False and self._expanded:
            # Make sure the user can read an error before auto-collapse.
            self._auto_timer.start(15000)

    # ------------------------------------------------------------- voice states
    def set_listening(self, listening: bool) -> None:
        self._listening = listening
        ex = self.expanded
        if listening:
            ex.mic.set_variant("recording", "#FFFFFF")
            if not self._busy:
                ex.set_input_enabled(True, "Listening…")
            self._auto_timer.stop()
        else:
            ex.mic.set_variant("ghost", T.TEXT_2)
            if not self._busy and not self._answer_mode:
                ex.set_input_enabled(True, PLACEHOLDER)
            self._arm_auto()
        self.refresh_status()

    def set_transcribing(self, transcribing: bool) -> None:
        self._transcribing = transcribing
        if transcribing:
            self.expanded.set_input_enabled(False, "Transcribing…")
            self._auto_timer.stop()
        elif not self._busy and not self._answer_mode:
            self.expanded.set_input_enabled(True, PLACEHOLDER)
        self.refresh_status()

    def set_mic_available(self, available: bool, tooltip: str = "") -> None:
        self.expanded.mic.setEnabled(available)
        self.expanded.mic.setToolTip(tooltip or "Voice input")

    def set_input_text(self, text: str) -> None:
        self.expanded.input.setText(text)

    def show_transcript(self, text: str) -> bool:
        """Put spoken text into the input with suggestions; returns if any show."""
        text = (text or "").strip()
        if not self._expanded:
            self.summon()
        ex = self.expanded
        if self._busy:
            return False
        ex.apply_transcript(text)
        ex.input.setFocus(Qt.FocusReason.OtherFocusReason)
        ex.input.setCursorPosition(len(text))
        self.on_content_changed()
        return ex.has_suggestions()

    def show_voice_error(self, message: str) -> None:
        if not self._expanded:
            self.summon()
        self.expanded.add_error(message)
        self._arm_auto(12)
        self.on_content_changed()
