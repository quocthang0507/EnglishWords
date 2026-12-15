"""Persistent user state store for favorites, lookup history, theme, and speech speed."""

from __future__ import annotations

import json
from pathlib import Path

from .config import DEFAULT_USER_STATE_PATH

MAX_HISTORY_ITEMS = 30


class UserStateStore:
    """Read/write JSON state for GUI preferences, favorites, and search history."""

    def __init__(self, path: str | Path = DEFAULT_USER_STATE_PATH) -> None:
        self.path = Path(path)
        self.favorites: list[str] = []
        self.history: list[str] = []
        self.theme: str = "System"
        self.speech_speed: float = 1.0
        self.prefer_oxford: bool = True
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(data, dict):
            favs = data.get("favorites")
            if isinstance(favs, list):
                self.favorites = [str(w).strip() for w in favs if str(w).strip()]
            hist = data.get("history")
            if isinstance(hist, list):
                self.history = [str(w).strip() for w in hist if str(w).strip()][:MAX_HISTORY_ITEMS]
            theme = data.get("theme")
            if theme in ("System", "Light", "Dark"):
                self.theme = theme
            speed = data.get("speech_speed")
            if isinstance(speed, (int, float)) and 0.5 <= float(speed) <= 2.0:
                self.speech_speed = float(speed)
            pref_ox = data.get("prefer_oxford")
            if isinstance(pref_ox, bool):
                self.prefer_oxford = pref_ox

    def save(self) -> None:
        payload = {
            "favorites": self.favorites,
            "history": self.history[:MAX_HISTORY_ITEMS],
            "theme": self.theme,
            "speech_speed": self.speech_speed,
            "prefer_oxford": self.prefer_oxford,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def is_favorite(self, word: str) -> bool:
        target = word.strip().casefold()
        return any(w.casefold() == target for w in self.favorites)

    def toggle_favorite(self, word: str) -> bool:
        """Toggle favorite status for `word` and persist. Returns new favorite state."""
        cleaned = word.strip()
        if not cleaned:
            return False
        target = cleaned.casefold()
        for idx, existing in enumerate(self.favorites):
            if existing.casefold() == target:
                self.favorites.pop(idx)
                self.save()
                return False
        self.favorites.insert(0, cleaned)
        self.save()
        return True

    def add_history(self, word: str) -> None:
        cleaned = word.strip()
        if not cleaned:
            return
        target = cleaned.casefold()
        self.history = [w for w in self.history if w.casefold() != target]
        self.history.insert(0, cleaned)
        self.history = self.history[:MAX_HISTORY_ITEMS]
        self.save()

    def clear_history(self) -> None:
        self.history = []
        self.save()
