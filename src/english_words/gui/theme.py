"""Theme palette, dataset badges, and typography helpers for the GUI."""

from __future__ import annotations

import sys

BG_MAIN = ("#F4F6FB", "#0F172A")
BG_SIDEBAR = ("#FFFFFF", "#111827")
BG_CARD = ("#FFFFFF", "#1E293B")
BG_CARD_ALT = ("#F8FAFC", "#273449")
BG_SELECTED = ("#EFF6FF", "#1D4ED8")
BG_HOVER = ("#F1F5F9", "#334155")
BORDER_SUBTLE = ("#E2E8F0", "#334155")

TEXT_PRIMARY = ("#0F172A", "#F8FAFC")
TEXT_SECONDARY = ("#475569", "#CBD5E1")
TEXT_MUTED = ("#64748B", "#94A3B8")

ACCENT = ("#2563EB", "#3B82F6")
ACCENT_HOVER = ("#1D4ED8", "#2563EB")
SUCCESS = ("#15803D", "#22C55E")
SUCCESS_BG = ("#DCFCE7", "#14532D")
DANGER = ("#B91C1C", "#F87171")
DANGER_BG = ("#FEE2E2", "#7F1D1D")
AMBER = ("#B45309", "#FBBF24")
AMBER_BG = ("#FEF3C7", "#78350F")

DATASET_BADGE_COLORS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "essential3000": (("#DBEAFE", "#1E3A8A"), ("#1D4ED8", "#93C5FD")),
    "ielts": (("#EDE9FE", "#4C1D95"), ("#6D28D9", "#C4B5FD")),
    "toefl": (("#DCFCE7", "#14532D"), ("#15803D", "#86EFAC")),
    "toeic": (("#FEF3C7", "#78350F"), ("#B45309", "#FDE68A")),
    "irregverbs": (("#FCE7F3", "#831843"), ("#BE185D", "#F9A8D4")),
    "en-vi": (("#E0F2FE", "#0C4A6E"), ("#0369A1", "#7DD3FC")),
    "vi-en": (("#F1F5F9", "#334155"), ("#475569", "#CBD5E1")),
}


def font_family() -> str:
    if sys.platform == "darwin":
        return "SF Pro Text"
    if sys.platform.startswith("win"):
        return "Segoe UI"
    return "DejaVu Sans"


def mono_family() -> str:
    if sys.platform == "darwin":
        return "Menlo"
    if sys.platform.startswith("win"):
        return "Consolas"
    return "DejaVu Sans Mono"
