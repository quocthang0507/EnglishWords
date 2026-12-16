"""Unit tests for the SM-2 SRS engine, LearningStore, streaks, notes, and cloze builders."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from english_words.learning import (  # noqa: E402
    LearningStore,
    SRSCard,
    build_cloze_prompt,
    build_word_hint,
)
from english_words.models import VocabEntry  # noqa: E402


class TestSRSAndLearning(unittest.TestCase):
    def test_sm2_card_transitions_mastery_and_bounds(self) -> None:
        day0 = date(2026, 12, 1)
        card = SRSCard(word="accommodate", dataset="ielts")
        self.assertEqual(card.mastery, "new")

        # Good -> 1 day, then 6 days, then ~15 days, then >= 21 days (mastered)
        self.assertEqual(card.apply_review(4, today=day0), 1)
        self.assertEqual(card.due_date, "2026-12-02")
        self.assertEqual(card.mastery, "learning")

        self.assertEqual(card.apply_review(4, today=day0 + timedelta(days=1)), 6)
        self.assertEqual(card.mastery, "learning")

        iv3 = card.apply_review(4, today=day0 + timedelta(days=7))
        self.assertGreaterEqual(iv3, 10)
        self.assertEqual(card.mastery, "review")

        iv4 = card.apply_review(5, today=day0 + timedelta(days=22))
        self.assertGreaterEqual(iv4, 21)
        self.assertEqual(card.mastery, "mastered")

        # Lapse resets repetitions and interval to 1, lowers ease (clamped >= 1.3)
        self.assertEqual(card.apply_review(1, today=day0 + timedelta(days=23)), 1)
        self.assertEqual(card.repetitions, 0)
        self.assertEqual(card.lapses, 1)
        for _ in range(10):
            card.apply_review(1, today=day0 + timedelta(days=24))
        self.assertGreaterEqual(card.ease_factor, 1.3)

    def test_learning_store_persistence_due_cards_streaks_and_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "learning.json"
            store = LearningStore(path=path)
            d1 = date(2026, 12, 10)
            d2 = date(2026, 12, 11)
            d3 = date(2026, 12, 12)

            store.set_daily_goal(15)
            store.enroll("ability", dataset="essential3000", today=d1)
            store.enroll("abandon", dataset="ielts", today=d1)
            store.record_review("ability", quality=4, dataset="essential3000", today=d1)
            store.record_review("abandon", quality=5, dataset="ielts", today=d2)
            store.record_review("ability", quality=4, dataset="essential3000", today=d3)

            store.set_note("ability", "Năng lực bẩm sinh / kỹ năng")

            reloaded = LearningStore(path=path)
            self.assertEqual(reloaded.daily_goal, 15)
            self.assertEqual(reloaded.get_note("ABILITY"), "Năng lực bẩm sinh / kỹ năng")
            self.assertEqual(reloaded.current_streak(today=d3), 3)
            self.assertEqual(reloaded.longest_streak(), 3)

            # On d3: 'ability' is due d3+6 = 2026-12-18 (not due), 'abandon' is due d2+4 = 2026-12-15 (not due)
            self.assertEqual(len(reloaded.get_due_cards(today=d3)), 0)
            due_later = reloaded.get_due_cards(today=date(2026, 12, 16))
            self.assertEqual([c.word for c in due_later], ["abandon"])

            summary = reloaded.summary(today=d3)
            self.assertEqual(summary["reviewed_today"], 1)
            self.assertEqual(summary["streak_days"], 3)
            self.assertEqual(summary["total_tracked"], 2)
            self.assertEqual(summary["accuracy_pct"], 100.0)

    def test_cloze_prompt_and_word_hint(self) -> None:
        entry = VocabEntry(
            word="hello",
            meaning="xin chào",
            senses=[
                {
                    "num": 1,
                    "definition": "greeting",
                    "examples": ["They exchanged hellos and forced smiles."],
                }
            ],
        )
        masked, original = build_cloze_prompt(entry)
        self.assertEqual(masked, "They exchanged ______ and forced smiles.")
        self.assertEqual(original, "They exchanged hellos and forced smiles.")

        no_match = VocabEntry(
            word="zephyr",
            meaning="gió nhẹ",
            senses=[{"num": 1, "definition": "wind", "examples": ["A gentle breeze blew."]}],
        )
        self.assertEqual(build_cloze_prompt(no_match), ("", ""))
        self.assertEqual(build_word_hint("accommodate"), "a _ _ _ _ _ _ _ _ _ e")
        self.assertEqual(build_word_hint("act"), "a _ _")


if __name__ == "__main__":
    unittest.main()
