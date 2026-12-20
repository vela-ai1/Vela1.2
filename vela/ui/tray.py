"""System tray icon with a compact dark menu."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import icons

_MENU_QSS = """
QMenu {
    background-color: #121215;
    border: 1px solid #2A2A31;
    padding: 6px;
    color: #F5F5F7;
}
QMenu::item {
    padding: 7px 30px 7px 12px;
    border-radius: 6px;
    background: transparent;
}
QMenu::item:selected { background-color: #232328; }
QMenu::item:disabled { color: #5E5E66; }
QMenu::separator { height: 1px; background: #26262B; margin: 5px 8px; }
QMenu::indicator { width: 14px; height: 14px; }
"""


class Tray(QObject):
    openRequested = Signal()
    settingsRequested = Signal()
    startupToggled = Signal(bool)
    quitRequested = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.icon = QSystemTrayIcon(icons.app_icon(), self)
        self.icon.setToolTip("Vela — AI agent for Windows")

        self.menu = QMenu()
        self.menu.setStyleSheet(_MENU_QSS)
        self.act_open = QAction("Open Vela", self.menu)
        self.act_open.triggered.connect(self.openRequested.emit)
        self.menu.addAction(self.act_open)

        self.act_settings = QAction("Settings…", self.menu)
        self.act_settings.triggered.connect(self.settingsRequested.emit)
        self.menu.addAction(self.act_settings)
        self.menu.addSeparator()

        self.act_startup = QAction("Start with Windows", self.menu)
        self.act_startup.setCheckable(True)
        self.act_startup.toggled.connect(self._on_startup_action)
        self.menu.addAction(self.act_startup)
        self.menu.addSeparator()

        self.act_quit = QAction("Quit Vela", self.menu)
        self.act_quit.triggered.connect(self.quitRequested.emit)
        self.menu.addAction(self.act_quit)

        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._on_activated)
        self.icon.show()

    def set_hotkey_label(self, combo: str) -> None:
        self.act_open.setText(f"Open Vela    {combo.replace('+', ' ')}")

    def set_startup_checked(self, checked: bool) -> None:
        self.act_startup.blockSignals(True)
        self.act_startup.setChecked(bool(checked))
        self.act_startup.blockSignals(False)

    def _on_startup_action(self, checked: bool) -> None:
        self.startupToggled.emit(bool(checked))

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.openRequested.emit()

    def show_message(self, title: str, text: str, ms: int = 4500) -> None:
        try:
            self.icon.showMessage(title, text, icons.app_icon(), ms)
        except Exception:
            pass
