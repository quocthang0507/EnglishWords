"""Unit tests for GetPhonetics.py, vocab_tool.py, and repository datasets."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import GetPhonetics
import vocab_tool


class TestGetPhonetics(unittest.TestCase):
    def test_extract_phonetics_dual_and_nested_spans(self) -> None:
        html = (
            '<div>'
            '<span class="phon"><span class="bre">/əˈkɒmədeɪt/</span></span>'
            '<span class="phon">/əˈkɑːmədeɪt/</span>'
            '<span class="other">ignored</span>'
            '</div>'
        )
        self.assertEqual(
            GetPhonetics.extract_phonetics_from_html(html),
            ["/əˈkɒmədeɪt/", "/əˈkɑːmədeɪt/"],
        )

    def test_extract_phonetics_single_and_empty(self) -> None:
        html_single = '<span class="phon">hello</span>'
        self.assertEqual(GetPhonetics.extract_phonetics_from_html(html_single), ["/hello/"])
        self.assertEqual(GetPhonetics.extract_phonetics_from_html("<p>none</p>"), [])

    def test_get_api_normalizes_and_encodes(self) -> None:
        self.assertEqual(
            GetPhonetics.getAPI("  Abide   By  "),
            "https://www.oxfordlearnersdictionaries.com/definition/english/abide-by",
        )
        self.assertEqual(
            GetPhonetics.getAPI("co-operate"),
            "https://www.oxfordlearnersdictionaries.com/definition/english/co-operate",
        )

    def test_get_phonetics_formatting_no_trailing_space(self) -> None:
        self.assertEqual(
            GetPhonetics.getPhonetics(["/əˈbændən/", "/əˈbændən/"]),
            " /əˈbændən/, /əˈbændən/;",
        )
        self.assertEqual(GetPhonetics.getPhonetics(["/test/"]), " /test/;")
        self.assertEqual(
            GetPhonetics.getPhonetics(['<span class="phon">/ˈhɔːlt/</span>']),
            " /ˈhɔːlt/;",
        )
        self.assertEqual(GetPhonetics.getPhonetics([]), ";")

    def test_lookup_exact_substring_and_regex_special_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "words.txt"
            p.write_text(
                "\ufeffability /əˈbɪləti/, /əˈbɪləti/; năng lực\n"
                "c++; ngôn ngữ C++\n"
                "able; có năng lực\n",
                encoding="utf-8",
            )
            self.assertIn("ability", GetPhonetics.lookup(p, "ability", exact=True))
            self.assertEqual(GetPhonetics.lookup(p, "abil", exact=True), "")
            self.assertIn("c++", GetPhonetics.lookup(p, "c++"))
            self.assertIn("able", GetPhonetics.lookup(p, "ABLE", exact=True))

    def test_process_fixes_first_semicolon_dots_headers_and_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "sample.txt"
            out = Path(tmp) / "new_sample.txt"
            src.write_text(
                "\ufeff.\n"
                "1. Contracts; Hợp đồng\n"
                "being; sự tồn tại; sự sống\n"
                "already; đã, rồi, đã... rồi\n"
                "existing /ɪɡˈzɪstɪŋ/, /ɪɡˈzɪstɪŋ/; đang tồn tại\n"
                "unknownword; chưa có\n",
                encoding="utf-8",
            )

            fake_map = {
                "being": ["/ˈbiːɪŋ/", "/ˈbiːɪŋ/"],
                "already": ["/ɔːlˈredi/", "/ɔːlˈredi/"],
            }

            def fake_get_source(url: str, timeout: float = 10.0) -> list[str]:
                word = url.rsplit("/", 1)[-1]
                return fake_map.get(word, [])

            with mock.patch.object(GetPhonetics, "getSource", side_effect=fake_get_source):
                stats = GetPhonetics.process(
                    src, output_filename=out, delay=0, use_local_index=False
                )
                # Running a second time should overwrite, not append/duplicate
                GetPhonetics.process(
                    src, output_filename=out, delay=0, use_local_index=False
                )

            lines = out.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(lines), 6)
            self.assertEqual(lines[1], "1. Contracts; Hợp đồng")
            self.assertEqual(lines[2], "being /ˈbiːɪŋ/, /ˈbiːɪŋ/; sự tồn tại; sự sống")
            self.assertEqual(lines[3], "already /ɔːlˈredi/, /ɔːlˈredi/; đã, rồi, đã... rồi")
            self.assertEqual(lines[4], "existing /ɪɡˈzɪstɪŋ/, /ɪɡˈzɪstɪŋ/; đang tồn tại")
            self.assertEqual(lines[5], "unknownword; chưa có")
            self.assertEqual(stats["fetched"], 2)
            self.assertEqual(stats["missing"], 1)
            self.assertEqual(stats["already_has_phonetics"], 1)

    def test_process_resume_reuses_existing_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "sample.txt"
            out = Path(tmp) / "new_sample.txt"
            src.write_text("alpha; chữ alpha\nbeta; chữ beta\n", encoding="utf-8-sig")
            out.write_text("alpha /ˈælfə/, /ˈælfə/; chữ alpha\n", encoding="utf-8-sig")

            calls: list[str] = []

            def fake_get_source(url: str, timeout: float = 10.0) -> list[str]:
                calls.append(url)
                return ["/ˈbiːtə/", "/ˈbeɪtə/"]

            with mock.patch.object(GetPhonetics, "getSource", side_effect=fake_get_source):
                stats = GetPhonetics.process(
                    src, output_filename=out, resume=True, delay=0, use_local_index=False
                )

            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0].endswith("/beta"))
            self.assertEqual(stats["local_hits"], 1)
            self.assertEqual(stats["fetched"], 1)


class TestVocabTool(unittest.TestCase):
    def test_parsers_cover_all_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "new_toeic.txt").write_text(
                "\ufeff.\n1. Contracts; Hợp đồng\n"
                "agreement /əˈɡriːmənt/, /əˈɡriːmənt/; sự thoả thuận\n"
                "abide by; tôn trọng, tuân theo\n",
                encoding="utf-8",
            )
            (base / "irregverbs.txt").write_text(
                ".\nabide \tabided / abode \tabided ; lưu trú, lưu lại\n"
                "keep \tkept \tkept; \tgiữ\n",
                encoding="utf-8",
            )
            (base / "en-vi.txt").write_text(
                "# License comment\n\nApril  ; Apr\tTháng tư\ttime\n",
                encoding="utf-8",
            )

            toeic = vocab_tool.load_dataset("toeic", base_dir=base)
            self.assertEqual(len(toeic), 2)
            self.assertEqual(toeic[0].word, "agreement")
            self.assertEqual(toeic[0].phonetics_uk, "/əˈɡriːmənt/")
            self.assertEqual(toeic[0].category, "1. Contracts")
            self.assertEqual(toeic[1].word, "abide by")
            self.assertEqual(toeic[1].phonetics, "")

            irreg = vocab_tool.load_dataset("irregverbs", base_dir=base)
            self.assertEqual(len(irreg), 2)
            self.assertEqual(irreg[0].word, "abide")
            self.assertEqual(irreg[0].extra, "abided / abode | abided")
            self.assertEqual(irreg[1].meaning, "giữ")

            envi = vocab_tool.load_dataset("en-vi", base_dir=base)
            self.assertEqual(len(envi), 1)
            self.assertEqual(envi[0].word, "April ; Apr")
            self.assertEqual(envi[0].category, "time")

    def test_search_exact_substring_and_regex(self) -> None:
        entries = [
            vocab_tool.VocabEntry(word="ability", meaning="năng lực", dataset="essential3000"),
            vocab_tool.VocabEntry(word="able", meaning="có tài", dataset="essential3000"),
            vocab_tool.VocabEntry(word="abide by", meaning="tuân theo", dataset="toeic"),
        ]
        self.assertEqual(len(vocab_tool.search_entries(entries, "abl", exact=False)), 1)
        self.assertEqual(len(vocab_tool.search_entries(entries, "able", exact=True)), 1)
        self.assertEqual(len(vocab_tool.search_entries(entries, "năng lực")), 1)
        self.assertEqual(len(vocab_tool.search_entries(entries, r"^ab", regex=True)), 3)

    def test_validate_detects_defects_and_repo_is_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "toefl.txt").write_text("appeal, missing semi\n", encoding="utf-8")
            (base / "new_toefl.txt").write_text(
                "halt /hɔːlt/, /hɒlt/;  cho dừng lại /hɔːlt/, /hɒlt/; bắt dừng lại\n",
                encoding="utf-8",
            )
            report = vocab_tool.validate_datasets(base_dir=base, datasets=["toefl"])
            codes = {issue.code for issue in report.errors}
            self.assertFalse(report.is_clean)
            self.assertIn("missing_semicolon", codes)
            self.assertIn("double_space_after_semicolon", codes)
            self.assertIn("duplicated_phonetics_in_meaning", codes)

        repo_report = vocab_tool.validate_datasets(base_dir=REPO_ROOT)
        self.assertTrue(repo_report.is_clean, msg=f"Repo errors: {repo_report.errors}")

    def test_export_all_formats_and_dedupe(self) -> None:
        entries = [
            vocab_tool.VocabEntry(
                word="abandon",
                phonetics_uk="/əˈbændən/",
                phonetics_us="/əˈbændən/",
                meaning="từ bỏ",
                dataset="ielts",
            ),
            vocab_tool.VocabEntry(
                word="abandon",
                meaning="bỏ rơi",
                dataset="toefl",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            json_path = base / "out.json"
            csv_path = base / "out.csv"
            tsv_path = base / "out.tsv"
            anki_path = base / "out.anki.txt"

            count_json = vocab_tool.export_entries(entries, json_path, "json", dedupe=True)
            self.assertEqual(count_json, 1)
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data[0]["meaning"], "từ bỏ; bỏ rơi")
            self.assertEqual(data[0]["dataset"], "ielts,toefl")

            vocab_tool.export_entries(entries, csv_path, "csv", dedupe=False)
            with open(csv_path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)

            vocab_tool.export_entries(entries, tsv_path, "tsv", dedupe=False)
            self.assertEqual(len(tsv_path.read_text(encoding="utf-8").splitlines()), 3)

            vocab_tool.export_entries(entries, anki_path, "anki", dedupe=True)
            anki_line = anki_path.read_text(encoding="utf-8").strip()
            self.assertIn("abandon<br><small>/əˈbændən/, /əˈbændən/</small>\t", anki_line)

    def test_quiz_generation_and_runner(self) -> None:
        entries = [
            vocab_tool.VocabEntry(word=f"word{i}", meaning=f"nghĩa {i}", dataset="test")
            for i in range(6)
        ]
        q1 = vocab_tool.generate_quiz_questions(entries, count=4, mode="mc", seed=42)
        q2 = vocab_tool.generate_quiz_questions(entries, count=4, mode="mc", seed=42)
        self.assertEqual([q.prompt for q in q1], [q.prompt for q in q2])
        for q in q1:
            self.assertEqual(len(q.choices), 4)
            self.assertEqual(len(set(q.choices)), 4)
            self.assertIn(q.answer, q.choices)

        # Simulate answering first choice for each question in typing mode
        answers = iter([q.answer for q in q1])
        outputs: list[str] = []
        score, total = vocab_tool.run_quiz(
            entries,
            count=4,
            mode="typing",
            seed=42,
            input_fn=lambda _prompt: next(answers),
            output_fn=outputs.append,
        )
        self.assertEqual((score, total), (4, 4))

    def test_backfill_phonetics_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "new_ref.txt").write_text(
                "\ufeffability /əˈbɪləti/, /əˈbɪləti/; năng lực\n", encoding="utf-8"
            )
            target = base / "target.txt"
            target.write_text(
                "ability; khả năng\nmissingword; chưa có\n", encoding="utf-8-sig"
            )

            stats = vocab_tool.backfill_phonetics(target, index_dir=base)
            self.assertEqual(stats, {"updated": 1, "already_present": 0, "still_missing": 1})
            result = target.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(result[0], "ability /əˈbɪləti/, /əˈbɪləti/; khả năng")
            self.assertEqual(result[1], "missingword; chưa có")


if __name__ == "__main__":
    unittest.main()
