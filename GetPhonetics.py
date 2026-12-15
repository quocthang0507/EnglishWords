"""Backward-compatible entry point and shim for `english_words.phonetics`."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from english_words import phonetics as _phonetics  # noqa: E402
from english_words.phonetics import (  # noqa: E402
    build_local_phonetic_index,
    extract_phonetics_from_html,
    getAPI,
    getPhonetics,
    getPhoneticsFromWord,
    getSource,
    lookup,
    main,
    process,
)

__all__ = [
    "build_local_phonetic_index",
    "extract_phonetics_from_html",
    "getAPI",
    "getPhonetics",
    "getPhoneticsFromWord",
    "getSource",
    "lookup",
    "main",
    "process",
]

if __name__ == "__main__":
    sys.exit(main())
else:
    sys.modules[__name__] = _phonetics
