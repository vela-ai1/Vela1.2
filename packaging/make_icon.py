"""Render Vela's app icon to assets/vela.ico (run once before packaging).

Usage:  .venv\\Scripts\\python.exe packaging\\make_icon.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from PIL import Image

    app = QApplication.instance() or QApplication([])
    from vela.ui import icons

    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    images: list[Image.Image] = []
    for size in sizes:
        pm = icons._draw_app_icon(size)  # noqa: SLF001 - build-time asset
        img = pm.toImage().convertToFormat(pm.toImage().Format.Format_RGBA8888)
        data = bytes(img.constBits())
        im = Image.frombuffer("RGBA", (size, size), data, "raw", "RGBA", img.bytesPerLine(), 1)
        images.append(im.copy())
    out_dir = ROOT / "assets"
    out_dir.mkdir(exist_ok=True)
    ico = out_dir / "vela.ico"
    images[-1].save(ico, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])
    png = out_dir / "vela-256.png"
    images[-1].save(png, format="PNG")
    print(f"wrote {ico} ({ico.stat().st_size} bytes) and {png}")
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
