"""Launch the EnglishWords desktop dictionary GUI app."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from english_words.gui.app import launch_app  # noqa: E402

if __name__ == "__main__":
    launch_app()
