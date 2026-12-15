"""Tests for the disk-backed SQLite + FTS5 + B-Tree VocabIndex engine."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from english_words.config import WORDLIST_DATASET  # noqa: E402
from english_words.index import VocabIndex  # noqa: E402


class TestVocabIndex(unittest.TestCase):
    def test_streaming_ingestion_freshness_and_incremental_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            toeic_path = base / "new_toeic.txt"
            toeic_path.write_text(
                "\ufeff1. Contracts; Hợp đồng\n"
                "agreement /əˈɡriːmənt/, /əˈɡriːmənt/; sự thỏa thuận\n"
                "accommodate /əˈkɒmədeɪt/, /əˈkɑːmədeɪt/; điều chỉnh, cung cấp chỗ ở\n"
                "c++; ngôn ngữ lập trình\n",
                encoding="utf-8",
            )
            wordlist_path = base / "wordsEnNew.txt"
            wordlist_path.write_text("aardvark\nabacus\nzymurgy\n", encoding="utf-8")

            with VocabIndex(base_dir=base) as index:
                first_build = index.ensure_fresh()
                self.assertEqual(first_build.get("toeic"), 3)
                self.assertEqual(first_build.get(WORDLIST_DATASET), 3)
                self.assertEqual(index.total_count(), 6)

                # Unchanged files -> no rebuild
                self.assertEqual(index.ensure_fresh(), {})

                # Modify toeic file -> only toeic is re-ingested
                time.sleep(0.02)
                toeic_path.write_text(
                    "\ufeff1. Contracts; Hợp đồng\n"
                    "agreement /əˈɡriːmənt/, /əˈɡriːmənt/; sự thỏa thuận\n"
                    "ability /əˈbɪləti/, /əˈbɪləti/; năng lực\n",
                    encoding="utf-8",
                )
                second_build = index.ensure_fresh()
                self.assertEqual(list(second_build.keys()), ["toeic"])
                self.assertEqual(index.total_count(), 5)

    def test_search_ranking_diacritics_trigram_and_pagination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "new_ielts.txt").write_text(
                "\ufeffability /əˈbɪləti/, /əˈbɪləti/; năng lực, khả năng\n"
                "accommodate /əˈkɒmədeɪt/, /əˈkɑːmədeɪt/; có chỗ cho, chứa được\n"
                "contract /ˈkɒntrækt/, /ˈkɑːntrækt/; hợp đồng\n"
                "able /ˈeɪbl/, /ˈeɪbl/; có năng lực\n"
                "c++; ngôn ngữ C++\n",
                encoding="utf-8",
            )

            with VocabIndex(base_dir=base) as index:
                index.ensure_fresh()

                # Accent-insensitive Vietnamese search
                res_vi, total_vi = index.search("nang luc")
                self.assertGreaterEqual(total_vi, 2)
                self.assertTrue({"ability", "able"}.issubset({e.word for e in res_vi}))

                res_hd, total_hd = index.search("hop dong")
                self.assertEqual(total_hd, 1)
                self.assertEqual(res_hd[0].word, "contract")

                # Trigram substring search
                res_sub, total_sub = index.search("commo")
                self.assertEqual(total_sub, 1)
                self.assertEqual(res_sub[0].word, "accommodate")

                # Special FTS operator characters do not crash
                res_sym, total_sym = index.search("c++")
                self.assertEqual(total_sym, 1)
                self.assertEqual(res_sym[0].word, "c++")

                # Exact mode
                res_ex, total_ex = index.search("able", exact=True)
                self.assertEqual(total_ex, 1)
                self.assertEqual(res_ex[0].word, "able")

                # Pagination without overlap
                page1, total_all = index.search("", limit=2, offset=0)
                page2, _ = index.search("", limit=2, offset=2)
                page3, _ = index.search("", limit=2, offset=4)
                self.assertEqual(total_all, 5)
                all_words = [e.word for e in (*page1, *page2, *page3)]
                self.assertEqual(len(all_words), 5)
                self.assertEqual(len(set(all_words)), 5)

    def test_helpers_lookup_related_sample_and_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "new_ielts.txt").write_text(
                "\ufeffabandon /əˈbændən/, /əˈbændən/; từ bỏ\n", encoding="utf-8"
            )
            (base / "new_toefl.txt").write_text(
                "\ufeffabandon /əˈbændən/, /əˈbændən/; bỏ rơi\n", encoding="utf-8"
            )
            (base / "wordsEnNew.txt").write_text("abandon\nabandonment\n", encoding="utf-8")

            with VocabIndex(base_dir=base) as index:
                index.ensure_fresh()
                entry = index.get_by_word("ABANDON")
                self.assertIsNotNone(entry)
                assert entry is not None
                self.assertIn(entry.dataset, ("ielts", "toefl"))

                related = index.find_related("abandon", exclude_dataset="ielts")
                self.assertEqual([r.dataset for r in related], ["toefl", WORDLIST_DATASET])

                batch = index.get_by_words(["abandon", "abandonment"])
                self.assertIn("abandon", batch)
                self.assertIn("abandonment", batch)

                rnd = index.random_entry(datasets=("ielts",), require_phonetics=True)
                self.assertIsNotNone(rnd)

                sampled = index.sample_entries(limit=10)
                self.assertEqual(len(sampled), 2)

                st = index.stats()
                self.assertEqual(len(st), 3)

    def test_repo_index_handles_90k_entries_and_fast_search(self) -> None:
        with VocabIndex(base_dir=REPO_ROOT) as index:
            index.ensure_fresh()
            total = index.total_count()
            self.assertGreater(total, 90000)

            t0 = time.perf_counter()
            matches, match_total = index.search("accommodate", limit=20)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertGreaterEqual(match_total, 2)
            self.assertEqual(matches[0].word, "accommodate")
            self.assertLess(elapsed_ms, 200.0)

            wl_matches, wl_total = index.search("zymurgy", dataset=WORDLIST_DATASET, limit=10)
            self.assertEqual(wl_total, 1)
            self.assertEqual(wl_matches[0].word, "zymurgy")


if __name__ == "__main__":
    unittest.main()
