"""Application controller + entry point for Vela."""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import winreg
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication

from . import APP_NAME, __version__, theme as T
from .config import Config
from .core import commands, tts, voice
from .core.agent import TaskRunner
from .log import install_crash_hooks, set_crash_notifier, set_verbose, setup_logging
from .paths import ensure_dirs
from .ui import icons, widgets
from .ui.notch import NotchWindow
from .ui.tray import Tray
from .winapi import dpi, single_instance
from .winapi import windows as win_windows
from .winapi.hotkeys import HotkeyThread, KeyboardHook

log = logging.getLogger("vela.app")

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "Vela"


# --------------------------------------------------------------- auto-start

def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    root = Path(__file__).resolve().parent.parent
    entry = root / "run_vela.pyw"
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    return f'"{exe}" "{entry}"'


def write_startup_registry(enabled: bool) -> tuple[bool, str]:
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, _RUN_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, f"Couldn't update the startup setting: {exc}"


# ------------------------------------------------------------- transcription

class TranscribeThread(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, samples, cfg: Config, parent=None):
        super().__init__(parent)
        self.samples = samples
        self.cfg = cfg

    def run(self) -> None:
        try:
            text = voice.transcribe(self.samples, self.cfg)
            self.done.emit(text)
        except voice.VoiceError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("Transcription failed")
            self.failed.emit(f"Transcription failed: {exc}")


# ------------------------------------------------------------------ controller

class VelaController(QObject):
    def __init__(self, app: QApplication, cfg: Config, args: argparse.Namespace):
        super().__init__()
        self.app = app
        self.cfg = cfg
        self.args = args
        self.runner: TaskRunner | None = None
        self.recorder: voice.Recorder | None = None
        self._ptt = False
        self._transcribing = False
        self.settings_win = None
        self._hotkey_thread: HotkeyThread | None = None
        self._hook: KeyboardHook | None = None
        self._hotkey_ok = True
        self._last_say = ""
        self._index_timer: QTimer | None = None

        self.voice_ok, self.voice_msg = voice.voice_supported()
        self.speaker = tts.Speaker()

        # --- UI
        self.notch = NotchWindow(self)
        self.notch.set_hotkey(cfg.get("ui", "hotkey", "Ctrl+Space"))
        self.notch.set_mic_available(
            self.voice_ok,
            "Voice input (hold Ctrl+Shift+Space)" if self.voice_ok else self.voice_msg,
        )

        self.tray = Tray(self)
        self.tray.set_hotkey_label(cfg.get("ui", "hotkey", "Ctrl+Space"))
        self.tray.set_startup_checked(bool(cfg.get("system", "start_with_windows", False)))
        self.tray.openRequested.connect(self.toggle)
        self.tray.settingsRequested.connect(self.open_settings)
        self.tray.startupToggled.connect(self._on_tray_startup)
        self.tray.quitRequested.connect(self.quit)
        set_crash_notifier(self._on_crash)

        # --- global input
        self._start_hook()
        self._register_hotkey()
        self.notch.show_collapsed()
        self._start_system_index()

    def _start_system_index(self) -> None:
        """Warm the whole-system app/file/folder index in the background."""
        try:
            from .core import indexer

            indexer.refresh_async()
            timer = QTimer(self)
            timer.setInterval(300_000)
            timer.timeout.connect(lambda: indexer.refresh_async())
            timer.start()
            self._index_timer = timer
        except Exception:  # noqa: BLE001
            log.exception("could not start system index")

    # ------------------------------------------------------------ hotkey + hook
    def _start_hook(self) -> None:
        hook = KeyboardHook(self)
        hook.esc_double.connect(self._on_esc_double)
        hook.ptt_down.connect(self._on_ptt_down)
        hook.ptt_up.connect(self._on_ptt_up)
        hook.failed.connect(lambda msg: log.warning("hook: %s", msg))
        hook.start()
        self._hook = hook

    def _register_hotkey(self) -> tuple[bool, str]:
        combo = str(self.cfg.get("ui", "hotkey", "Ctrl+Space"))
        if self._hotkey_thread is not None:
            try:
                self._hotkey_thread.stop()
                self._hotkey_thread.wait(1000)
            except Exception:
                pass
        th = HotkeyThread(combo, self)
        th.triggered.connect(self.toggle)
        th.start()
        ok, msg = th.wait_result(1.5)
        if not ok:
            log.warning("hotkey registration failed: %s", msg)
            try:
                th.stop()
                th.wait(500)
            except Exception:
                pass
            self._hotkey_thread = None
            self._hotkey_ok = False
            return False, msg
        self._hotkey_thread = th
        self._hotkey_ok = True
        return True, ""

    def reregister_hotkey(self) -> tuple[bool, str]:
        ok, msg = self._register_hotkey()
        if ok:
            combo = str(self.cfg.get("ui", "hotkey", "Ctrl+Space"))
            self.notch.set_hotkey(combo)
            self.tray.set_hotkey_label(combo)
        else:
            self.tray.show_message("Vela", msg)
        return ok, msg

    def _on_esc_double(self) -> None:
        if self.runner is not None and self.runner.isRunning():
            self.stop_current()
        elif self.recorder is not None:
            self.cancel_listening()
        elif self._transcribing:
            pass
        else:
            return

    def _on_ptt_down(self) -> None:
        if not self.cfg.get("voice", "enabled", False):
            return
        if self.recorder is not None or self._transcribing:
            return
        if self.runner is not None and self.runner.isRunning():
            return
        self._start_listening(ptt=True)

    def _on_ptt_up(self) -> None:
        if self._ptt and self.recorder is not None:
            self._finish_listening()

    # ------------------------------------------------------------------ status
    def ready_text(self) -> str:
        if self.cfg.is_model_ready():
            return f"Ready · {self.cfg.model_label()}"
        return "Instant commands only · add a model in Settings"

    def toggle(self) -> None:
        self.notch.toggle()

    def on_notch_collapsed(self) -> None:
        # Safety: never leave the worker hanging on a hidden question.
        if self.notch.is_answering and self.runner is not None and self.runner.isRunning():
            self.runner.answer_ask("")
            self.stop_current()

    # ------------------------------------------------------------------- tasks
    def submit(self, text: str) -> None:
        text = (text or "").strip()
        log.debug("submit: %d chars", len(text))
        if not text:
            return
        if self.notch.is_answering and self.runner is not None and self.runner.isRunning():
            self.runner.answer_ask(text)
            self.notch.answer_submitted(text)
            return
        if self.runner is not None and self.runner.isRunning():
            return
        self.start_task(text)

    def start_task(self, text: str) -> None:
        self.speaker.stop()
        self._last_say = ""
        cfg = Config(self.cfg.snapshot())
        runner = TaskRunner(text, cfg, self)
        runner.sig_say.connect(self._on_say)
        runner.sig_step_added.connect(self.notch.task_step_added)
        runner.sig_step_updated.connect(self.notch.task_step_updated)
        runner.sig_confirm.connect(self.notch.task_confirm)
        runner.sig_ask.connect(self._on_ask)
        runner.sig_finished.connect(self._on_finished)
        self.runner = runner
        self.notch.begin_task(text)
        log.info("task started")
        runner.start()

    def _on_say(self, text: str) -> None:
        log.debug("say: %d chars", len(text))
        if not text:
            return
        self._last_say = text
        self.notch.task_say(text)
        if self.cfg.get("voice", "speak", False):
            self.speaker.speak(text)

    def _on_ask(self, question: str) -> None:
        self.notch.task_ask(question)

    def _on_finished(self, ok: bool, message: str) -> None:
        log.info("task finished: ok=%s", ok)
        log.debug("task message: %r", message[:200])
        runner, self.runner = self.runner, None
        self.notch.task_finished(ok, message)
        if (
            message
            and message != "Stopped."
            and message != self._last_say
            and self.cfg.get("voice", "speak", False)
        ):
            self.speaker.speak(message)
        if runner is not None:
            runner.wait(1500)
            runner.deleteLater()

    def answer_confirm(self, allow: bool) -> None:
        if self.runner is not None and self.runner.isRunning():
            self.runner.answer_confirm(allow)

    def allow_confirm(self) -> None:
        self.answer_confirm(True)

    def deny_confirm(self) -> None:
        self.answer_confirm(False)

    def stop_current(self) -> None:
        log.debug("stop requested")
        self.speaker.stop()
        if self.runner is not None and self.runner.isRunning():
            self.runner.cancel()

    # ------------------------------------------------------------------- voice
    def toggle_listening(self) -> None:
        if self.recorder is not None:
            self._finish_listening()
        else:
            self._start_listening(ptt=False)

    def _start_listening(self, ptt: bool) -> None:
        if self.runner is not None and self.runner.isRunning():
            return
        if not self.voice_ok:
            self.notch.show_voice_error(self.voice_msg)
            return
        ok, msg = voice.stt_supported(self.cfg)
        if not ok:
            self.notch.show_voice_error(msg)
            return
        if not self.notch.is_expanded:
            self.notch.summon()
        try:
            rec = voice.Recorder()
            rec.start()
        except voice.VoiceError as exc:
            self.notch.set_listening(False)
            self.notch.show_voice_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            log.exception("could not start recorder")
            self.notch.set_listening(False)
            self.notch.show_voice_error(f"Couldn't start the microphone: {exc}")
            return
        self.recorder = rec
        self._ptt = ptt
        self.notch.set_listening(True)

    def _finish_listening(self) -> None:
        rec, self.recorder = self.recorder, None
        self._ptt = False
        if rec is None:
            return
        try:
            samples = rec.stop()
        except Exception:  # noqa: BLE001
            samples = None
        self.notch.set_listening(False)
        if samples is None or len(samples) == 0:
            return
        self._transcribe(samples)

    def cancel_listening(self) -> None:
        rec, self.recorder = self.recorder, None
        self._ptt = False
        if rec is not None:
            rec.cancel()
        self.notch.set_listening(False)

    def _transcribe(self, samples) -> None:
        cfg = Config(self.cfg.snapshot())
        self._transcribing = True
        self.notch.set_transcribing(True)
        th = TranscribeThread(samples, cfg, self)
        th.done.connect(self._on_transcribed)
        th.failed.connect(self._on_transcribe_failed)
        th.finished.connect(th.deleteLater)
        th.start()

    def _open_confident(self, target: str) -> bool:
        """True when a spoken “open …” target is a known app (not an index guess)."""
        try:
            from .winapi import apps

            apps.resolve(str(target), use_index=False)
            return True
        except Exception:
            return False

    def _instant_speech_ready(self, instant: commands.Instant) -> bool:
        if instant.reply is not None:
            return True
        for act in instant.actions:
            if str(act.get("type", "")) == "open" and not self._open_confident(act.get("target", "")):
                return False
        return True

    def _on_transcribed(self, text: str) -> None:
        self._transcribing = False
        self.notch.set_transcribing(False)
        text = (text or "").strip()
        if not text:
            self.notch.show_voice_error("I didn't catch any speech. Try again a little closer to the mic.")
            return
        if self.runner is not None and self.runner.isRunning():
            return
        instant = commands.parse_instant(text)
        # Show what was heard in the input with matching suggestions. Complete
        # instant commands run hands-free; things that need a choice (files,
        # apps, partial phrases) stay visible so the user can pick a suggestion.
        has_suggestions = self.notch.show_transcript(text)
        if has_suggestions:
            auto_run = instant is not None and self._instant_speech_ready(instant)
        else:
            auto_run = True
        if auto_run:
            self.start_task(text)

    def _on_transcribe_failed(self, message: str) -> None:
        self._transcribing = False
        self.notch.set_transcribing(False)
        self.notch.show_voice_error(message)

    # ---------------------------------------------------------------- settings
    def open_settings(self) -> None:
        if self.notch.is_expanded:
            self.notch.collapse()
        if self.settings_win is not None:
            try:
                self.settings_win.show()
                self.settings_win.raise_()
                self.settings_win.activateWindow()
                return
            except RuntimeError:
                self.settings_win = None
        from .ui.settings import SettingsWindow

        win = SettingsWindow(self)
        win.destroyed.connect(self._on_settings_destroyed)
        self.settings_win = win
        win.show()
        win.raise_()
        win.activateWindow()
        try:
            win_windows.force_foreground(int(win.winId()))
        except Exception:
            pass

    def _on_settings_destroyed(self, *_args) -> None:
        self.settings_win = None

    def _on_crash(self, _message: str) -> None:
        try:
            self.tray.show_message(
                "Vela hit an unexpected error",
                "Details were saved to vela.log — open Settings › Diagnostics to view them.",
            )
        except Exception:
            pass

    def reveal_log_file(self) -> None:
        """Open Explorer with vela.log selected; fall back to the logs folder."""
        try:
            from .paths import LOG_DIR, log_path

            LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = log_path()
            path.touch(exist_ok=True)
            try:
                subprocess.Popen(["explorer.exe", "/select,", str(path)])
            except Exception:
                os.startfile(str(LOG_DIR))  # type: ignore[attr-defined]
            log.info("revealed log file: %s", path)
        except Exception as exc:  # noqa: BLE001
            log.warning("couldn't reveal log file: %s", exc)
            self.tray.show_message("Vela", f"Couldn't open the log file: {exc}")

    # Backwards-compatible name used by older settings builds.
    def open_logs_folder(self) -> None:
        self.reveal_log_file()

    def on_config_changed(self, section: str, key: str) -> None:
        if section == "diagnostics" and key == "verbose_log":
            enabled = bool(self.cfg.get("diagnostics", "verbose_log", False))
            set_verbose(enabled)
            log.info("verbose logging %s", "enabled" if enabled else "disabled")
        self.notch.refresh_status()
        self.tray.set_hotkey_label(str(self.cfg.get("ui", "hotkey", "Ctrl+Space")))
        self.tray.set_startup_checked(bool(self.cfg.get("system", "start_with_windows", False)))

    # ----------------------------------------------------------------- startup
    def _apply_startup(self, enabled: bool) -> tuple[bool, str]:
        ok, msg = write_startup_registry(bool(enabled))
        if ok:
            self.cfg.set("system", "start_with_windows", bool(enabled))
            self.cfg.save()
            self.tray.set_startup_checked(bool(enabled))
        return ok, msg

    def set_startup(self, enabled: bool) -> tuple[bool, str]:
        ok, msg = self._apply_startup(bool(enabled))
        if not ok:
            self.tray.show_message("Vela", msg)
        return ok, msg

    def _on_tray_startup(self, enabled: bool) -> None:
        ok, msg = self._apply_startup(bool(enabled))
        if not ok:
            self.tray.set_startup_checked(not enabled)
            self.tray.show_message("Vela", msg)

    # -------------------------------------------------------------------- quit
    def quit(self) -> None:
        self.shutdown()
        self.app.quit()

    def shutdown(self) -> None:
        log.info("Vela shutting down")
        try:
            # Allow the quit's close event through (the notch normally ignores
            # close events so Alt+F4 only hides it and Qt's quit() would hang).
            self.notch.allow_quit()
        except Exception:
            pass
        try:
            self.speaker.stop()
        except Exception:
            pass
        if self.recorder is not None:
            try:
                self.recorder.cancel()
            except Exception:
                pass
            self.recorder = None
        if self.runner is not None and self.runner.isRunning():
            self.runner.cancel()
            self.runner.wait(1500)
        if self._hook is not None:
            try:
                self._hook.stop()
                self._hook.wait(800)
            except Exception:
                pass
        if self._hotkey_thread is not None:
            try:
                self._hotkey_thread.stop()
                self._hotkey_thread.wait(800)
            except Exception:
                pass
        try:
            self.tray.icon.hide()
        except Exception:
            pass
        if self._index_timer is not None:
            try:
                self._index_timer.stop()
            except Exception:
                pass
            self._index_timer = None
        try:
            from .core import indexer

            indexer.stop_background(timeout=0.8)
        except Exception:
            pass
        try:
            self.cfg.save()
        except Exception:
            pass

    # ------------------------------------------------------------- welcome/demo
    def show_welcome(self) -> None:
        self.notch.summon()
        self.notch.task_say(
            "Hi, I'm Vela. Ask me to do something on your PC — try “open notepad” or "
            "“take a screenshot”. Add a model key in Settings (gear icon) for anything smarter."
        )
        self.cfg.data["onboarding_done"] = True
        self.cfg.save()
        if hasattr(self.notch, "_arm_auto"):
            self.notch._arm_auto(14)

    def run_preview(self, state: str = "done") -> None:
        """Populate the notch with sample content (for UI previews / QA)."""
        log.info("preview: %s", state)
        n = self.notch
        n.preview_mode = True
        if state == "collapsed":
            n.show_collapsed()
            return
        n.summon()
        if state == "idle":
            return
        if state == "welcome":
            self.show_welcome()
            return
        n.begin_task("Open Notepad and write a haiku about rain")
        n.task_say("On it — opening Notepad and typing the haiku.")
        n.task_step_added("p1", "Open")
        n.task_step_updated("p1", "ok", "Opened Notepad")
        n.task_step_added("p2", "Click")
        n.task_step_updated("p2", "ok", "Click at 512, 340")
        n.task_step_added("p3", "Type")
        n.task_step_updated("p3", "ok", "Typed 64 characters")
        if state == "confirm":
            n.task_confirm("p4", "Click “Delete file”", "It mentions “delete”.")
            return
        if state == "error":
            n.task_finished(False, "The API key was rejected (401). Check the key in Settings.")
            return
        n.task_step_added("p4", "Press")
        n.task_step_updated("p4", "ok", "Pressed Ctrl+S")
        n.task_finished(True, "Done — wrote the haiku in Notepad and saved it.")


# ------------------------------------------------------------------- entry

def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="vela", description=f"{APP_NAME} — notch AI agent for Windows")
    p.add_argument("--debug", action="store_true", help="verbose logging to console + file")
    p.add_argument("--version", action="store_true", help="print version and exit")
    p.add_argument("--preview", nargs="?", const="done", default=None,
                   choices=["idle", "done", "confirm", "error", "welcome", "collapsed"],
                   help="show the notch with sample content (done|confirm|error|idle|welcome|collapsed)")
    p.add_argument("--settings", action="store_true", help="open the Settings panel on launch")
    p.add_argument("--self-test", action="store_true", help="run offline backend self-tests and exit")
    p.add_argument("--voice-check", metavar="OUT", default=None, help=argparse.SUPPRESS)
    p.add_argument("--quit", action="store_true", help="ask a running Vela instance to quit and exit")
    p.add_argument("--allow-multiple", action="store_true", help=argparse.SUPPRESS)
    return p.parse_args(argv)


def _ensure_std_streams() -> None:
    """Windowed (no-console) builds may have no stdout/stderr objects."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            try:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.version:
        print(f"{APP_NAME} {__version__}")
        return 0
    ensure_dirs()
    setup_logging(args.debug)
    install_crash_hooks()
    dpi.enable_per_monitor_dpi()

    if args.voice_check:
        return voice.run_voice_check(args.voice_check)

    if args.self_test:
        from .selftest import run_self_test

        return run_self_test()

    if sys.platform != "win32":
        print("Vela runs on Windows only.")
        return 1

    if args.quit:
        if single_instance.QuitSignal.request():
            log.info("Asked the running Vela instance to quit.")
            return 0
        log.info("--quit: no running Vela instance answered.")
        return 1

    instance = None
    if not args.allow_multiple:
        instance = single_instance.SingleInstance()
        if not instance.acquire():
            log.info("Another Vela instance is already running — exiting.")
            return 0

    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setWindowIcon(icons.app_icon())
    app.setQuitOnLastWindowClosed(False)
    app.setFont(widgets.font(13))

    cfg = Config.load()
    verbose = bool(cfg.get("diagnostics", "verbose_log", False))
    set_verbose(verbose)
    log.info("Vela %s starting (verbose logging %s)", __version__, "on" if verbose else "off")
    controller = VelaController(app, cfg, args)

    quit_signal = None
    if not args.allow_multiple:
        quit_signal = single_instance.QuitSignal()
        if quit_signal.create():
            def _poll_quit() -> None:
                if quit_signal is not None and quit_signal.poll():
                    log.info("Quit requested by another process.")
                    controller.quit()

            quit_timer = QTimer(app)
            quit_timer.setInterval(250)
            quit_timer.timeout.connect(_poll_quit)
            quit_timer.start()
            app._vela_quit_timer = quit_timer  # type: ignore[attr-defined]

    if args.preview:
        QTimer.singleShot(450, lambda: controller.run_preview(args.preview))
    elif not bool(cfg.data.get("onboarding_done", False)):
        QTimer.singleShot(500, controller.show_welcome)
    else:
        # A tiny non-intrusive hint that Vela is awake.
        if not controller._hotkey_ok:
            controller.tray.show_message(
                "Vela", "The summon hotkey is already in use. Open Settings › General to pick another."
            )
    if args.settings:
        QTimer.singleShot(650, controller.open_settings)

    try:
        return int(app.exec())
    finally:
        controller.shutdown()
        if quit_signal is not None:
            quit_signal.close()
        if instance is not None:
            instance.release()
