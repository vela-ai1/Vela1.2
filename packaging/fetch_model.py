"""Download the offline speech model (Systran/faster-whisper-base.en).

Usage:  .venv\\Scripts\\python.exe packaging\\fetch_model.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "models" / "base.en"
FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]
REPO = "Systran/faster-whisper-base.en"


def main() -> int:
    if (TARGET / "model.bin").is_file() and (TARGET / "tokenizer.json").is_file():
        print(f"Offline speech model already present in {TARGET}")
        return 0
    try:
        from huggingface_hub import snapshot_download
    except Exception as exc:  # noqa: BLE001
        print(f"huggingface_hub is not installed: {exc}")
        print("Run: .venv\\Scripts\\python.exe -m pip install -r requirements-voice.txt")
        return 1
    TARGET.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {REPO} to {TARGET} (~145 MB)...")
    snapshot_download(repo_id=REPO, local_dir=str(TARGET), allow_patterns=FILES)
    ok = (TARGET / "model.bin").is_file()
    print("Done." if ok else "Download finished but model.bin is missing.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
