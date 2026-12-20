"""Logging setup (rotating file under %APPDATA%\\Vela\\logs) + crash hooks."""

from __future__ import annotations

import logging
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler

from .paths import log_path

_configured = False
_cli_debug = False
_verbose = False
_crash_notify = None


def setup_logging(debug: bool = False, verbose: bool = False) -> None:
    """Configure file logging (always on) and optional console debug output.

    ``debug`` comes from the ``--debug`` flag; ``verbose`` comes from the
    Diagnostics setting and can be toggled at runtime via :func:`set_verbose`.
    """
    global _configured, _cli_debug, _verbose
    _cli_debug = bool(debug)
    _verbose = bool(verbose)
    root = logging.getLogger("vela")
    root.setLevel(logging.DEBUG if (debug or verbose) else logging.INFO)
    if _configured:
        return
    _configured = True
    fmt = logging.Formatter(
        "%(asctime)s  %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    try:
        fh = RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        pass
    if debug:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)


def set_verbose(enabled: bool) -> None:
    """Turn detailed debug logging on/off at runtime (Settings › Diagnostics)."""
    global _verbose
    _verbose = bool(enabled)
    logging.getLogger("vela").setLevel(
        logging.DEBUG if (_cli_debug or _verbose) else logging.INFO
    )


def is_verbose() -> bool:
    return bool(_cli_debug or _verbose)


def set_crash_notifier(callback) -> None:
    """Register a callable shown when an uncaught main-thread error is logged."""
    global _crash_notify
    _crash_notify = callback


def log_exception(exc_type, exc, tb, *, context: str = "unhandled exception",
                  notify: bool = True) -> None:
    logger = logging.getLogger("vela.crash")
    if isinstance(exc_type, type) and issubclass(exc_type, KeyboardInterrupt):
        return
    text = "".join(traceback.format_exception(exc_type, exc, tb)).rstrip()
    try:
        logger.critical("Crash (%s):\n%s", context, text)
    except Exception:
        pass
    cb = _crash_notify if notify else None
    if cb is not None:
        try:
            cb(f"{getattr(exc_type, '__name__', 'Error')}: {exc}")
        except Exception:
            pass


def install_crash_hooks() -> None:
    """Log uncaught errors (GUI slots, main thread, worker threads) to vela.log."""
    previous_hook = sys.excepthook

    def _hook(exc_type, exc, tb):
        log_exception(exc_type, exc, tb, context="main thread", notify=True)
        if previous_hook is not None:
            try:
                previous_hook(exc_type, exc, tb)
            except Exception:
                pass

    sys.excepthook = _hook

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = getattr(args.thread, "name", "worker")
        # Notify only for main-thread errors; a tray balloon from a worker
        # thread would not be thread-safe. Worker crashes are still logged.
        log_exception(args.exc_type, args.exc_value, args.exc_traceback,
                      context=f"thread {name}", notify=False)

    threading.excepthook = _thread_hook
