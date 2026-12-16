"""Smoke tests for the CustomTkinter DictionaryApp GUI."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from english_words.favorites import UserStateStore  # noqa: E402
from english_words.gui import theme  # noqa: E402
from english_words.gui.app import DictionaryApp  # noqa: E402
from english_words.learning import LearningStore  # noqa: E402
from english_words.speech import SpeechEngine  # noqa: E402


class TestGuiSmoke(unittest.TestCase):
    def test_theme_constants_present(self) -> None:
        self.assertTrue(theme.font_family())
        self.assertIn("essential3000", theme.DATASET_BADGE_COLORS)

    def test_dictionary_app_lifecycle_and_interactions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_store = UserStateStore(path=Path(tmp) / "state.json")
            learning_store = LearningStore(path=Path(tmp) / "learning.json")
            speech = mock.MagicMock(spec=SpeechEngine)
            try:
                app = DictionaryApp(
                    base_dir=REPO_ROOT,
                    state_store=state_store,
                    speech_engine=speech,
                    learning_store=learning_store,
                )
            except Exception as exc:
                self.skipTest(f"Tk display not available in this environment: {exc}")
                return

            try:
                app.update_idletasks()
                self.assertTrue(callable(app.state))
                self.assertIsInstance(app.state(), str)
                self.assertGreater(app.index.total_count(), 90000)

                # Search (English + accent-insensitive Vietnamese) & select
                app.search_var.set("accommodate")
                app.refresh_results()
                self.assertGreaterEqual(len(app.filtered_entries), 1)
                app.select_entry(app.filtered_entries[0], 0)
                self.assertEqual(app.selected_entry.word, "accommodate")

                app.search_var.set("hop dong")
                app.refresh_results()
                self.assertGreaterEqual(app.total_matches, 1)

                # Toggle favorite & speak UK/US + Oxford toggle
                app._toggle_current_favorite()
                self.assertTrue(state_store.is_favorite("accommodate"))
                app._speak_entry(app.selected_entry, "uk")
                app._speak_entry(app.selected_entry, "us")
                self.assertEqual(speech.speak.call_count, 2)
                app.oxford_var.set(False)
                app._on_oxford_toggle()
                self.assertFalse(state_store.prefer_oxford)

                # Enroll in SRS & save note
                app._toggle_srs_enroll(app.selected_entry)
                self.assertTrue(learning_store.is_enrolled("accommodate"))
                learning_store.set_note("accommodate", "mẹo nhớ")
                self.assertEqual(learning_store.get_note("accommodate"), "mẹo nhớ")

                # Switch across all tabs including learning
                for view_name in ("learning", "favorites", "quiz", "stats", "dictionary"):
                    app.show_view(view_name)
                    app.update_idletasks()

                # Start Dictation & Cloze quiz modes cleanly
                app.show_view("quiz")
                for mode_lbl in ("Nghe & Viết", "Điền từ"):
                    app.quiz_mode_var.set(mode_lbl)
                    app._start_quiz()
                    app.update_idletasks()
                    self.assertGreaterEqual(len(app._quiz_questions), 1)
            finally:
                app.destroy()


if __name__ == "__main__":
    unittest.main()
