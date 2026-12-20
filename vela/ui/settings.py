"""Settings panel — same black iOS aesthetic, floating and draggable."""

from __future__ import annotations

import os

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, theme as T
from ..api import client as api_client
from ..api.providers import PROVIDERS
from ..config import Config
from ..core import tts, voice
from ..paths import log_path
from ..winapi.hotkeys import HOTKEY_CHOICES
from . import icons
from .widgets import (
    HLine, IconButton, PillButton, ToggleSwitch, font,
)

QSS = """
QLineEdit {
    background: #17171B; border: 1px solid #26262C; border-radius: 8px;
    padding: 6px 9px; color: #F5F5F7; selection-background-color: #0A84FF;
    selection-color: #FFFFFF;
}
QLineEdit:hover { border-color: #33333A; }
QLineEdit:focus { border-color: #0A84FF; }
QLineEdit:disabled { color: #5E5E66; background: #111114; border-color: #1C1C20; }
QComboBox {
    background: #17171B; border: 1px solid #26262C; border-radius: 8px;
    padding: 6px 26px 6px 10px; color: #F5F5F7;
}
QComboBox:hover { border-color: #33333A; }
QComboBox:focus { border-color: #0A84FF; }
QComboBox:disabled { color: #5E5E66; background: #111114; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QAbstractItemView {
    background: #17171B; border: 1px solid #2A2A31; color: #F5F5F7;
    selection-background-color: #0A84FF; selection-color: #FFFFFF;
    outline: 0; padding: 4px;
}
QComboBox QAbstractItemView::item { min-height: 26px; padding: 2px 8px; }
"""


class ChevronComboBox(QComboBox):
    """QComboBox with a crisp vector chevron instead of the native arrow."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        pm = icons.pixmap("chevron-down", T.TEXT_2 if self.isEnabled() else T.TEXT_4, 12, 2.4)
        if not self.isEnabled():
            p.setOpacity(0.5)
        w = pm.width() / pm.devicePixelRatio()
        h = pm.height() / pm.devicePixelRatio()
        p.drawPixmap(int(self.width() - w - 10), int((self.height() - h) / 2), pm)
        p.end()


# --------------------------------------------------------------------- helpers

def _label(text: str, px: int, color: str, weight: QFont.Weight = QFont.Weight.Normal,
           wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setFont(font(px, weight))
    lab.setStyleSheet(f"color: {color}; background: transparent;")
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    return lab


def _section(title: str) -> QLabel:
    lab = QLabel(title.upper())
    f = font(11, QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
    lab.setFont(f)
    lab.setStyleSheet(f"color: {T.TEXT_3}; background: transparent; padding-left: 4px;")
    return lab


def _group(rows: list[QWidget]) -> QFrame:
    frame = QFrame()
    frame.setObjectName("groupCard")
    frame.setStyleSheet(
        "QFrame#groupCard { background: #121215; border: 1px solid #1E1E23; border-radius: 13px; }"
    )
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(0, 3, 0, 3)
    lay.setSpacing(0)
    for i, row in enumerate(rows):
        lay.addWidget(row)
        if i < len(rows) - 1:
            lay.addWidget(HLine("#1C1C21"))
    return frame


def _row(title: str, control: QWidget, hint: str = "", top: int = 10, bottom: int = 10) -> QWidget:
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(14, top, 14, bottom)
    lay.setSpacing(12)
    text_col = QVBoxLayout()
    text_col.setContentsMargins(0, 0, 0, 0)
    text_col.setSpacing(2)
    lbl = _label(title, 14, T.TEXT)
    text_col.addWidget(lbl)
    if hint:
        hint_lbl = _label(hint, 12, T.TEXT_3, wrap=True)
        hint_lbl.setMaximumWidth(300)
        text_col.addWidget(hint_lbl)
    lay.addLayout(text_col, 1)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    row.setProperty("title_label", True)
    return row


def _path_row(title: str, path: str, hint: str = "") -> tuple[QWidget, QLineEdit]:
    """Full-width row for a long path that should stay readable and copyable."""
    row = QWidget()
    lay = QVBoxLayout(row)
    lay.setContentsMargins(14, 10, 14, 10)
    lay.setSpacing(4)
    lay.addWidget(_label(title, 14, T.TEXT))
    edit = QLineEdit(path)
    edit.setReadOnly(True)
    edit.setFont(font(11))
    edit.setCursorPosition(0)
    edit.setToolTip(path)
    lay.addWidget(edit)
    if hint:
        lay.addWidget(_label(hint, 12, T.TEXT_3, wrap=True))
    return row, edit


def _toggle_row(title: str, hint: str, value: bool, on_change, enabled: bool = True) -> QWidget:
    sw = ToggleSwitch(value)
    sw.setEnabled(enabled)
    sw.toggled.connect(on_change)
    row = _row(title, sw, hint)
    if not enabled:
        row.setEnabled(True)
        labels = row.findChildren(QLabel)
        for lab in labels:
            lab.setStyleSheet(f"color: {T.TEXT_3 if lab.font().pixelSize() == 14 else T.TEXT_4}; background: transparent;")
    return row


# ----------------------------------------------------------------- test thread

class _TestThread(QThread):
    done = Signal(bool, str)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg

    def run(self) -> None:
        try:
            pl = api_client.make_planner(self.cfg)
            if not pl.ready:
                raise api_client.PlannerError(
                    "Fill in the model, base URL and API key first, then test again."
                )
            reply = pl.ping()
            self.done.emit(True, f"Connected — the model replied “{reply}”.")
        except api_client.PlannerError as exc:
            self.done.emit(False, str(exc))
        except Exception as exc:  # noqa: BLE001
            self.done.emit(False, f"{type(exc).__name__}: {exc}")


class _DragHeader(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._drag_offset: QPoint | None = None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)


# --------------------------------------------------------------------- window

class SettingsWindow(QWidget):
    WIDTH = 580
    HEIGHT = 720
    SHADOW = 20

    def __init__(self, controller):
        super().__init__(None)
        self.controller = controller
        self.cfg: Config = controller.cfg
        self._test_thread: _TestThread | None = None
        self._syncing = False

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(f"{APP_NAME} Settings")
        self.setWindowIcon(icons.app_icon())
        self.resize(self.WIDTH, self.HEIGHT)

        root = QVBoxLayout(self)
        m = self.SHADOW
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(0)

        self.card = QFrame(self)
        self.card.setObjectName("card")
        self.card.setStyleSheet(QSS + "QFrame#card { background: #0C0C0E; border: 1px solid #26262C; border-radius: 18px; }")
        root.addWidget(self.card)

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        # header
        header = _DragHeader(self.card)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(22, 18, 14, 12)
        hl.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(_label("Settings", 19, T.TEXT, QFont.Weight.Bold))
        sub = _label(f"{APP_NAME} {__version__} · Windows", 12, T.TEXT_3)
        titles.addWidget(sub)
        hl.addLayout(titles, 1)
        close_btn = IconButton("x", T.TEXT_2, 16, 30, "ghost", tooltip="Close")
        close_btn.clicked.connect(self.close)
        hl.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)
        card_lay.addWidget(header)

        # scroll body
        scroll = QScrollArea(self.card)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { width: 7px; background: transparent; margin: 2px 1px 2px 0; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.14); border-radius: 3px; min-height: 28px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.26); }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        self.body_lay = QVBoxLayout(body)
        self.body_lay.setContentsMargins(20, 2, 20, 14)
        self.body_lay.setSpacing(10)
        scroll.setWidget(body)
        card_lay.addWidget(scroll, 1)

        self._build_model_section()
        self._build_voice_section()
        self._build_behaviour_section()
        self._build_general_section()
        self._build_diagnostics_section()
        self.body_lay.addStretch(1)

        # footer
        card_lay.addWidget(HLine("#1E1E23"))
        foot = QWidget(self.card)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(22, 12, 20, 14)
        tip = _label("Changes save automatically", 12, T.TEXT_3)
        fl.addWidget(tip)
        fl.addStretch(1)
        done = PillButton("Done", "primary", height=32, pad=20, font_size=13)
        done.clicked.connect(self.close)
        fl.addWidget(done)
        card_lay.addWidget(foot)

        self._center()

    # -------------------------------------------------------------- layout utils
    def _add_section(self, title: str, rows: list[QWidget], gap_before: int = 10) -> None:
        if self.body_lay.count() > 0:
            self.body_lay.addSpacing(gap_before)
        self.body_lay.addWidget(_section(title))
        self.body_lay.addWidget(_group(rows))

    def _center(self) -> None:
        screen = QApplication.screenAt(self.cursor().pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.x() + (geo.width() - self.width()) // 2,
                  geo.y() + (geo.height() - self.height()) // 2)

    def _save(self, section: str, key: str, value) -> None:
        self.cfg.set(section, key, value)
        self.cfg.save()
        self.controller.on_config_changed(section, key)

    def _line(self, text: str, width: int, placeholder: str = "") -> QLineEdit:
        e = QLineEdit()
        e.setFont(font(13))
        e.setFixedWidth(width)
        e.setFixedHeight(32)
        e.setText(text)
        e.setPlaceholderText(placeholder)
        return e

    def _combo(self, items: list[tuple[str, str]], current: str, width: int = 200) -> ChevronComboBox:
        c = ChevronComboBox()
        c.setFont(font(13))
        c.setFixedWidth(width)
        c.setFixedHeight(32)
        for label, data in items:
            c.addItem(label, data)
        idx = c.findData(current)
        if idx >= 0:
            c.setCurrentIndex(idx)
        return c

    # --------------------------------------------------------------- model section
    def _build_model_section(self) -> None:
        cfg = self.cfg
        info = cfg.provider()

        self.provider_combo = self._combo(
            [(PROVIDERS[k]["label"], k) for k in PROVIDERS], cfg.provider_key(), 210
        )
        self.provider_combo.currentIndexChanged.connect(self._on_provider)

        self.model_edit = self._line(str(cfg.get("model", "model", "")), 230)
        self._update_model_tooltip()
        self.model_edit.editingFinished.connect(self._on_model_edit)

        self.key_edit = self._line("", 200)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste API key")
        self.key_edit.editingFinished.connect(self._on_key_edit)
        self.eye_btn = IconButton("eye", T.TEXT_2, 16, 28, "ghost", tooltip="Show key")
        self.eye_btn.clicked.connect(self._toggle_eye)
        key_wrap = QWidget()
        kw = QHBoxLayout(key_wrap)
        kw.setContentsMargins(0, 0, 0, 0)
        kw.setSpacing(4)
        kw.addWidget(self.key_edit)
        kw.addWidget(self.eye_btn)
        key_wrap.setFixedWidth(232)
        self.key_wrap = key_wrap
        self._refresh_key_placeholder()

        self.base_edit = self._line(str(cfg.get("model", "base_url", "")), 290)
        self.base_edit.setPlaceholderText("https://api.example.com/v1")
        self.base_edit.editingFinished.connect(self._on_base_edit)

        grid = bool(cfg.get("model", "grid", True))
        self.grid_sw = ToggleSwitch(grid)
        self.grid_sw.toggled.connect(lambda v: self._save("model", "grid", bool(v)))

        self.max_steps_combo = self._combo(
            [("6", "6"), ("8", "8"), ("10", "10"), ("12", "12"), ("16", "16"), ("20", "20")],
            str(int(cfg.get("model", "max_steps", 12))), 90,
        )
        self.max_steps_combo.currentIndexChanged.connect(
            lambda _i: self._save("model", "max_steps", int(self.max_steps_combo.currentData()))
        )

        self.test_btn = PillButton("Test connection", "ghost", height=30, pad=14)
        self.test_btn.clicked.connect(self._on_test)
        self.test_result = _label("", 12, T.TEXT_3, wrap=True)
        self.test_result.setMaximumWidth(230)
        test_wrap = QWidget()
        tw = QVBoxLayout(test_wrap)
        tw.setContentsMargins(0, 0, 0, 0)
        tw.setSpacing(4)
        tw.addWidget(self.test_btn, 0, Qt.AlignmentFlag.AlignRight)
        tw.addWidget(self.test_result, 0, Qt.AlignmentFlag.AlignRight)

        key_hint = ("Saved separately for each provider and encrypted with Windows DPAPI. "
                    "Type a new value to replace this provider's key.")
        if not info.get("needs_key", True):
            key_hint = "Not required for Ollama. Keys are saved per provider and encrypted with Windows DPAPI."
        self.key_row = _row("API key", key_wrap, key_hint)
        self._apply_provider_state()

        self._add_section("Model", [
            _row("Provider", self.provider_combo, "Which service plans and clicks for you."),
            _row("Model", self.model_edit, "A vision-capable model works best for screen tasks."),
            self.key_row,
            _row("Base URL", self.base_edit, "OpenAI-compatible endpoint (…/v1)."),
            _row("Show coordinate grid to the model", self.grid_sw,
                 "A faint 10% grid on screenshots makes clicks far more accurate."),
            _row("Max steps per task", self.max_steps_combo, "How many actions before Vela stops."),
            _row("Connection", test_wrap, "Check your key, model and URL."),
        ], gap_before=0)

    def _update_model_tooltip(self) -> None:
        models = self.cfg.provider().get("models") or []
        self.model_edit.setToolTip("Suggested: " + ", ".join(models) if models else "Model id")

    def _apply_provider_state(self) -> None:
        needs = bool(self.cfg.provider().get("needs_key", True))
        self.key_edit.setEnabled(needs)
        self.eye_btn.setEnabled(needs)

    def _refresh_key_placeholder(self) -> None:
        label = str(self.cfg.provider().get("label") or "this provider")
        if self.cfg.stored_api_key():
            self.key_edit.setPlaceholderText(f"Saved for {label} — type to replace")
        else:
            env = self.cfg.provider().get("env") or ""
            if env and os.environ.get(env):
                self.key_edit.setPlaceholderText(f"Using {env} from environment")
            else:
                self.key_edit.setPlaceholderText(f"Paste {label} API key")

    def _on_provider(self, _index: int) -> None:
        if self._syncing:
            return
        key = self.provider_combo.currentData()
        info = PROVIDERS.get(key, PROVIDERS["custom"])
        self.cfg.set("model", "provider", key)
        self.cfg.set("model", "base_url", info["base"])
        self.cfg.set("model", "model", info["model"])
        self.cfg.save()
        self.key_edit.clear()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.eye_btn.set_icon("eye", T.TEXT_2)
        self.base_edit.setText(info["base"])
        self.model_edit.setText(info["model"])
        self._update_model_tooltip()
        self._refresh_key_placeholder()
        self._apply_provider_state()
        self._set_test_result("", None)
        self.controller.on_config_changed("model", "provider")

    def _on_model_edit(self) -> None:
        value = self.model_edit.text().strip()
        if value != self.cfg.get("model", "model", ""):
            self._save("model", "model", value)
            self._set_test_result("", None)

    def _on_base_edit(self) -> None:
        value = self.base_edit.text().strip()
        if value != self.cfg.get("model", "base_url", ""):
            self._save("model", "base_url", value)
            self._set_test_result("", None)

    def _on_key_edit(self) -> None:
        value = self.key_edit.text().strip()
        if not value:
            return
        self.cfg.set_api_key(value)
        self.cfg.save()
        self._refresh_key_placeholder()
        self._set_test_result("", None)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.eye_btn.set_icon("eye", T.TEXT_2)
        self.controller.on_config_changed("model", "api_key")

    def _toggle_eye(self) -> None:
        if self.key_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.eye_btn.set_icon("eye-off", T.TEXT_2)
        else:
            self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.eye_btn.set_icon("eye", T.TEXT_2)

    def _set_test_result(self, text: str, ok: bool | None) -> None:
        color = {True: T.GREEN, False: "#FF6961", None: T.TEXT_3}[ok]
        self.test_result.setText(text)
        self.test_result.setStyleSheet(f"color: {color}; background: transparent;")

    def _on_test(self) -> None:
        if self._test_thread is not None and self._test_thread.isRunning():
            return
        self.test_btn.setEnabled(False)
        self.test_btn.set_label("Testing…")
        self._set_test_result("Contacting the model…", None)
        thread = _TestThread(self.cfg, self)
        thread.done.connect(self._on_test_done)
        self._test_thread = thread
        thread.start()

    def _on_test_done(self, ok: bool, message: str) -> None:
        self.test_btn.setEnabled(True)
        self.test_btn.set_label("Test connection")
        self._set_test_result(message, ok)

    # --------------------------------------------------------------- voice section
    def _build_voice_section(self) -> None:
        cfg = self.cfg
        v = cfg.data.get("voice", {})
        voice_ok, voice_msg = voice.voice_supported()
        tts_ok = tts.tts_supported()

        self.voice_sw = ToggleSwitch(bool(v.get("enabled", False)))
        self.voice_sw.setEnabled(voice_ok)
        if voice_ok:
            self.voice_sw.toggled.connect(lambda x: self._save("voice", "enabled", bool(x)))
        voice_row = _row(
            "Enable voice input", self.voice_sw,
            "Hold Ctrl+Shift+Space to talk." if voice_ok else voice_msg,
        )

        self.stt_combo = self._combo(
            [("On this PC (bundled, offline)", "local"), ("OpenAI Whisper API", "api")],
            str(v.get("engine", "local")), 220,
        )
        self.stt_combo.setEnabled(voice_ok)
        self.stt_combo.currentIndexChanged.connect(self._on_stt_engine)
        self.stt_row = _row("Speech recognition", self.stt_combo,
                            "Runs offline with the bundled model. No API key needed.")

        self.local_model_edit = self._line(str(v.get("local_model", "base.en")), 170, "base.en")
        self.local_model_edit.setEnabled(voice_ok and v.get("engine", "local") == "local")
        self.local_model_edit.editingFinished.connect(self._on_local_model)
        self.local_model_row = _row("Whisper model", self.local_model_edit,
                                    "base.en is bundled (~145 MB). Other names download on first use.")

        self.voice_key_edit = self._line("", 200)
        self.voice_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.voice_key_edit.setPlaceholderText(
            "Saved — type to replace" if v.get("api_key_enc") else "sk-… (OpenAI)"
        )
        self.voice_key_edit.setEnabled(voice_ok and v.get("engine", "local") == "api")
        self.voice_key_edit.editingFinished.connect(self._on_voice_key)
        self.voice_api_row = _row("Whisper API key", self.voice_key_edit,
                                  "Only for OpenAI Whisper API when your chat provider isn't OpenAI.")
        self.voice_key_edit.setFixedWidth(230)

        self.tts_sw = ToggleSwitch(bool(v.get("speak", False)))
        self.tts_sw.setEnabled(tts_ok)
        if tts_ok:
            self.tts_sw.toggled.connect(lambda x: self._save("voice", "speak", bool(x)))
        self.tts_row = _row(
            "Speak replies aloud", self.tts_sw,
            "Reads answers aloud offline with the built-in Windows voice." if tts_ok
            else "Needs pyttsx3: pip install -r requirements-voice.txt",
        )

        self._add_section("Voice", [voice_row, self.stt_row, self.local_model_row,
                                    self.voice_api_row, self.tts_row])

    def _on_stt_engine(self, _index: int) -> None:
        engine = self.stt_combo.currentData()
        self._save("voice", "engine", engine)
        local = engine == "local"
        self.local_model_edit.setEnabled(local)
        self.voice_key_edit.setEnabled(not local)

    def _on_local_model(self) -> None:
        value = self.local_model_edit.text().strip() or "base.en"
        self.local_model_edit.setText(value)
        if value != self.cfg.get("voice", "local_model", "base.en"):
            self._save("voice", "local_model", value)

    def _on_voice_key(self) -> None:
        value = self.voice_key_edit.text().strip()
        if not value:
            return
        self.cfg.set_voice_api_key(value)
        self.cfg.save()
        self.voice_key_edit.setPlaceholderText("Saved — type to replace")
        self.voice_key_edit.clear()
        self.controller.on_config_changed("voice", "api_key")

    # ----------------------------------------------------------- behaviour section
    def _build_behaviour_section(self) -> None:
        cfg = self.cfg
        s = cfg.data.get("safety", {})

        self.confirm_all_sw = ToggleSwitch(bool(s.get("confirm_all", False)))
        self.confirm_all_sw.toggled.connect(lambda x: self._save("safety", "confirm_all", bool(x)))
        self.dry_run_sw = ToggleSwitch(bool(s.get("dry_run", False)))
        self.dry_run_sw.toggled.connect(lambda x: self._save("safety", "dry_run", bool(x)))
        self.ask_risky_sw = ToggleSwitch(bool(s.get("ask_risky", True)))
        self.ask_risky_sw.toggled.connect(lambda x: self._save("safety", "ask_risky", bool(x)))

        self._add_section("Behaviour", [
            _row("Dry run", self.dry_run_sw,
                 "Plan and show steps without moving the mouse or typing."),
            _row("Ask before risky actions", self.ask_risky_sw,
                 "Pauses for your OK on deletes, payments, sending, passwords…"),
            _row("Confirm every action", self.confirm_all_sw,
                 "Strictest: approve each click, key and typed text first."),
        ])

    # --------------------------------------------------------------- general section
    def _build_general_section(self) -> None:
        cfg = self.cfg
        u = cfg.data.get("ui", {})

        self.hotkey_combo = self._combo(
            [(c, c) for c in HOTKEY_CHOICES], str(u.get("hotkey", "Ctrl+Space")), 180
        )
        self.hotkey_combo.currentIndexChanged.connect(self._on_hotkey)
        self.hotkey_note = _label("", 12, T.TEXT_3)
        hotkey_wrap = QWidget()
        hw = QHBoxLayout(hotkey_wrap)
        hw.setContentsMargins(0, 0, 0, 0)
        hw.setSpacing(8)
        hw.addWidget(self.hotkey_note)
        hw.addWidget(self.hotkey_combo)

        self.auto_combo = self._combo(
            [("5 seconds", "5"), ("10 seconds", "10"), ("20 seconds", "20"), ("Never", "0")],
            str(int(u.get("auto_collapse_sec", 10))), 130,
        )
        self.auto_combo.currentIndexChanged.connect(
            lambda _i: self._save("ui", "auto_collapse_sec", int(self.auto_combo.currentData()))
        )

        startup = bool(cfg.get("system", "start_with_windows", False))
        self.startup_sw = ToggleSwitch(startup)
        self.startup_sw.toggled.connect(self._on_startup)
        self.startup_total = None

        self._add_section("General", [
            _row("Summon hotkey", hotkey_wrap, "Opens or hides Vela from any app."),
            _row("Auto-collapse after", self.auto_combo, "Shrinks back to the notch once idle."),
            _row("Start with Windows", self.startup_sw, "Launch Vela quietly when you sign in."),
        ], gap_before=12)

    def _build_diagnostics_section(self) -> None:
        cfg = self.cfg
        d = cfg.data.get("diagnostics", {})
        self.verbose_sw = ToggleSwitch(bool(d.get("verbose_log", False)))
        self.verbose_sw.toggled.connect(
            lambda x: self._save("diagnostics", "verbose_log", bool(x))
        )
        log_file = str(log_path())
        path_row, self.log_path_edit = _path_row(
            "Log file", log_file,
            "Full path (select to copy). Open it with the button below if Explorer stays behind.",
        )
        open_btn = PillButton("Reveal log file", "ghost", height=30, pad=14)
        open_btn.clicked.connect(self._open_logs)
        self._add_section("Diagnostics", [
            _row("Verbose logging", self.verbose_sw,
                 "Write detailed debug events to vela.log. Applies immediately; useful when "
                 "something crashes, misbehaves or a command does nothing."),
            path_row,
            _row("Open logs", open_btn,
                 "Opens Explorer with vela.log selected. Errors and crashes are always logged."),
        ], gap_before=12)

    def _open_logs(self) -> None:
        opener = getattr(self.controller, "reveal_log_file", None)
        if not callable(opener):
            opener = getattr(self.controller, "open_logs_folder", None)
        if callable(opener):
            opener()

    def _on_hotkey(self, _index: int) -> None:
        combo = self.hotkey_combo.currentData()
        if combo == self.cfg.get("ui", "hotkey"):
            return
        self._save("ui", "hotkey", combo)
        ok, msg = self.controller.reregister_hotkey()
        self.hotkey_note.setText("Active" if ok else msg)
        self.hotkey_note.setStyleSheet(
            f"color: {T.GREEN if ok else '#FF6961'}; background: transparent;"
        )

    def _on_startup(self, checked: bool) -> None:
        ok, msg = self.controller.set_startup(bool(checked))
        if not ok:
            self.startup_sw.blockSignals(True)
            self.startup_sw.setChecked(not checked)
            self.startup_sw.update()
            self.startup_sw.blockSignals(False)
            self.controller.tray.show_message("Vela", msg) if hasattr(self.controller, "tray") else None

    # ------------------------------------------------------------------- painting
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Soft layered shadow behind the card
        base = QRectF(self.rect()).adjusted(self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW)
        for i in range(self.SHADOW, 0, -1):
            alpha = int(26 * (1 - i / (self.SHADOW + 1)) ** 1.6)
            if alpha <= 0:
                continue
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            r = base.adjusted(-i * 0.5, -i * 0.3, i * 0.5, i * 0.8)
            p.drawRoundedRect(r, 18 + i * 0.5, 18 + i * 0.5)
        p.end()
