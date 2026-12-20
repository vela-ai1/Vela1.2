"""Launcher for pythonw.exe (no console window). Also used for Start with Windows."""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from vela.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
