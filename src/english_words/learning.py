"""Spaced Repetition (SM-2) engine, study streaks, personal notes, and cloze/hint builders."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

from .models import VocabEntry

DEFAULT_LEARNING_STATE_PATH = Path.home() / ".english_words_learning.json"


def _compute_sm2(
    repetitions: int,
    interval_days: int,
    ease_factor: float,
    quality: int,
) -> tuple[int, int, float]:
    """Pure SM-2 transition returning `(new_reps, new_interval_days, new_ease_factor)`."""
    q = max(1, min(5, int(quality)))
    if q < 3:
        return 0, 1, round(max(1.3, ease_factor - 0.2), 4)

    new_reps = repetitions + 1
    if q == 3:
        new_interval = 1 if new_reps == 1 else max(2, round(interval_days * 1.2))
        new_ease = max(1.3, ease_factor - 0.15)
    elif q == 4:
        if new_reps == 1:
            new_interval = 1
        elif new_reps == 2:
            new_interval = 6
        else:
            new_interval = max(1, round(interval_days * ease_factor))
        new_ease = ease_factor
    else:  # q == 5
        if new_reps == 1:
            new_interval = 4
        elif new_reps == 2:
            new_interval = 10
        else:
            new_interval = max(1, round(interval_days * ease_factor * 1.3))
        new_ease = min(3.0, ease_factor + 0.15)

    return new_reps, new_interval, round(new_ease, 4)


@dataclass
class SRSCard:
    """Single vocabulary card tracked by the SM-2 Spaced Repetition scheduler."""

    word: str
    dataset: str = ""
    repetitions: int = 0
    interval_days: int = 0
    ease_factor: float = 2.5
    due_date: str = ""
    lapses: int = 0
    total_reviews: int = 0
    correct_reviews: int = 0
    last_reviewed: str = ""

    @property
    def mastery(self) -> str:
        if self.total_reviews == 0:
            return "new"
        if self.interval_days >= 21:
            return "mastered"
        if self.interval_days >= 7:
            return "review"
        return "learning"

    def preview_next_interval(self, quality: int) -> int:
        """Preview next interval in days for a given SM-2 quality (1..5)."""
        _, interval, _ = _compute_sm2(
            self.repetitions, self.interval_days, self.ease_factor, quality
        )
        return interval

    def apply_review(self, quality: int, today: date | None = None) -> int:
        """Apply an SM-2 review rating (`1..5`) and update due date & counters."""
        ref_day = today or date.today()
        q = max(1, min(5, int(quality)))
        new_reps, new_interval, new_ease = _compute_sm2(
            self.repetitions, self.interval_days, self.ease_factor, q
        )
        self.repetitions = new_reps
        self.interval_days = new_interval
        self.ease_factor = new_ease
        if q < 3:
            self.lapses += 1
        else:
            self.correct_reviews += 1
        self.total_reviews += 1
        self.last_reviewed = ref_day.isoformat()
        self.due_date = (ref_day + timedelta(days=new_interval)).isoformat()
        return new_interval


class LearningStore:
    """Persistent JSON store for SRS cards, personal notes, daily goal, and study log."""

    def __init__(self, path: str | Path = DEFAULT_LEARNING_STATE_PATH) -> None:
        self.path = Path(path)
        self.cards: dict[str, SRSCard] = {}
        self.notes: dict[str, str] = {}
        self.daily_goal: int = 20
        self.daily_log: dict[str, int] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return

        goal = data.get("daily_goal")
        if isinstance(goal, int) and 1 <= goal <= 500:
            self.daily_goal = goal

        raw_log = data.get("daily_log")
        if isinstance(raw_log, dict):
            self.daily_log = {
                str(k): int(v)
                for k, v in raw_log.items()
                if isinstance(v, int) and v > 0
            }

        raw_notes = data.get("notes")
        if isinstance(raw_notes, dict):
            self.notes = {
                str(k).strip().casefold(): str(v).strip()
                for k, v in raw_notes.items()
                if str(k).strip() and str(v).strip()
            }

        raw_cards = data.get("cards")
        if isinstance(raw_cards, dict):
            for k, item in raw_cards.items():
                if not isinstance(item, dict) or not item.get("word"):
                    continue
                self.cards[str(k).casefold()] = SRSCard(
                    word=str(item["word"]),
                    dataset=str(item.get("dataset", "")),
                    repetitions=int(item.get("repetitions", 0)),
                    interval_days=int(item.get("interval_days", 0)),
                    ease_factor=float(item.get("ease_factor", 2.5)),
                    due_date=str(item.get("due_date", "")),
                    lapses=int(item.get("lapses", 0)),
                    total_reviews=int(item.get("total_reviews", 0)),
                    correct_reviews=int(item.get("correct_reviews", 0)),
                    last_reviewed=str(item.get("last_reviewed", "")),
                )

    def save(self) -> None:
        payload = {
            "daily_goal": self.daily_goal,
            "daily_log": self.daily_log,
            "notes": self.notes,
            "cards": {k: asdict(card) for k, card in self.cards.items()},
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def set_daily_goal(self, goal: int) -> None:
        self.daily_goal = max(1, min(500, int(goal)))
        self.save()

    def is_enrolled(self, word: str) -> bool:
        return word.strip().casefold() in self.cards

    def get_card(self, word: str) -> SRSCard | None:
        return self.cards.get(word.strip().casefold())

    def enroll(
        self,
        word: str,
        dataset: str = "",
        today: date | None = None,
    ) -> SRSCard:
        cleaned = word.strip()
        key = cleaned.casefold()
        if key in self.cards:
            card = self.cards[key]
            if dataset and not card.dataset:
                card.dataset = dataset
                self.save()
            return card
        ref_day = (today or date.today()).isoformat()
        card = SRSCard(word=cleaned, dataset=dataset, due_date=ref_day)
        self.cards[key] = card
        self.save()
        return card

    def record_review(
        self,
        word: str,
        quality: int,
        dataset: str = "",
        today: date | None = None,
    ) -> SRSCard:
        ref_day = today or date.today()
        card = self.enroll(word, dataset=dataset, today=ref_day)
        card.apply_review(quality, today=ref_day)
        day_key = ref_day.isoformat()
        self.daily_log[day_key] = self.daily_log.get(day_key, 0) + 1
        self.save()
        return card

    def get_due_cards(
        self,
        today: date | None = None,
        limit: int | None = None,
    ) -> list[SRSCard]:
        ref_str = (today or date.today()).isoformat()
        due = [
            card
            for card in self.cards.values()
            if not card.due_date or card.due_date <= ref_str
        ]
        due.sort(key=lambda c: (c.due_date or "", c.word.casefold()))
        return due[:limit] if limit is not None else due

    def get_note(self, word: str) -> str:
        return self.notes.get(word.strip().casefold(), "")

    def set_note(self, word: str, note: str) -> None:
        key = word.strip().casefold()
        if not key:
            return
        cleaned = note.strip()
        if cleaned:
            self.notes[key] = cleaned
        else:
            self.notes.pop(key, None)
        self.save()

    def current_streak(self, today: date | None = None) -> int:
        ref_day = today or date.today()
        active_days = {d for d, cnt in self.daily_log.items() if cnt > 0}
        if not active_days:
            return 0
        cursor = ref_day if ref_day.isoformat() in active_days else (ref_day - timedelta(days=1))
        streak = 0
        while cursor.isoformat() in active_days:
            streak += 1
            cursor -= timedelta(days=1)
        return streak

    def longest_streak(self) -> int:
        active_days = sorted(date.fromisoformat(d) for d, cnt in self.daily_log.items() if cnt > 0)
        if not active_days:
            return 0
        best = 1
        cur = 1
        for idx in range(1, len(active_days)):
            if active_days[idx] == active_days[idx - 1] + timedelta(days=1):
                cur += 1
                best = max(best, cur)
            else:
                cur = 1
        return best

    def summary(self, today: date | None = None) -> dict[str, object]:
        ref_day = today or date.today()
        due_count = len(self.get_due_cards(today=ref_day))
        reviewed_today = self.daily_log.get(ref_day.isoformat(), 0)
        mastered = sum(1 for c in self.cards.values() if c.mastery == "mastered")
        review = sum(1 for c in self.cards.values() if c.mastery == "review")
        learning = sum(1 for c in self.cards.values() if c.mastery == "learning")
        total_reviews = sum(c.total_reviews for c in self.cards.values())
        correct_reviews = sum(c.correct_reviews for c in self.cards.values())
        accuracy = round((correct_reviews / total_reviews * 100.0), 1) if total_reviews else 0.0
        return {
            "due_today": due_count,
            "reviewed_today": reviewed_today,
            "daily_goal": self.daily_goal,
            "streak_days": self.current_streak(today=ref_day),
            "longest_streak": self.longest_streak(),
            "total_tracked": len(self.cards),
            "mastered": mastered,
            "review": review,
            "learning": learning,
            "accuracy_pct": accuracy,
        }


def build_cloze_prompt(entry: VocabEntry) -> tuple[str, str]:
    """Find an Oxford example containing `entry.word` and return `(masked, original)`."""
    target = entry.word.strip()
    if not target or not entry.senses:
        return "", ""

    stem = re.escape(target)
    pattern = re.compile(rf"\b{stem}\w*\b", re.IGNORECASE)
    for sense in entry.senses:
        if not isinstance(sense, dict):
            continue
        examples = sense.get("examples") or []
        if not isinstance(examples, list):
            continue
        for ex in examples:
            ex_str = str(ex).strip()
            if ex_str and pattern.search(ex_str):
                masked = pattern.sub("______", ex_str, count=1)
                return masked, ex_str
    return "", ""


def build_word_hint(word: str) -> str:
    """Build a progressive letter hint (e.g. `accommodate` -> `a _ _ _ _ _ _ _ _ _ e`)."""
    cleaned = word.strip()
    if len(cleaned) <= 2:
        return " ".join("_" for _ in cleaned)
    if len(cleaned) <= 4:
        return cleaned[0] + " " + " ".join("_" for _ in cleaned[1:])
    middle = " ".join("_" if ch != " " else "  " for ch in cleaned[1:-1])
    return f"{cleaned[0]} {middle} {cleaned[-1]}"
