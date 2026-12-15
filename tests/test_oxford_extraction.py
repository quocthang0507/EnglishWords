"""Offline and live tests for extracting IPA phonetics from Oxford Learner's Dictionaries."""

from __future__ import annotations

import io
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from english_words import phonetics  # noqa: E402


class _FakeHTTPResponse(io.BytesIO):
    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class TestOxfordExtractionOffline(unittest.TestCase):
    """Deterministic unit tests using realistic Oxford HTML snippets."""

    def test_extracts_uk_and_us_from_realistic_oxford_html(self) -> None:
        html = (
            '<span class="phonetics">'
            '<div class="phons_br" geo="br" wd="schedule">'
            '<div class="sound audio_play_button pron-uk icon-audio">&nbsp;</div>'
            '<span class="phon">/ˈʃedjuːl/</span></div>'
            '<div class="phons_n_am" geo="n_am" wd="schedule">'
            '<div class="sound audio_play_button pron-us icon-audio">&nbsp;</div>'
            '<span class="phon">/ˈskedʒuːl/</span></div>'
            "</span>"
        )
        self.assertEqual(
            phonetics.extract_phonetics_from_html(html),
            ["/ˈʃedjuːl/", "/ˈskedʒuːl/"],
        )

    def test_get_source_truncates_inflection_phonetics_to_headword_pair(self) -> None:
        html = (
            '<span class="phon">/əˈkɒmədeɪt/</span>'
            '<span class="phon">/əˈkɑːmədeɪt/</span>'
            '<span class="phon">/əˈkɒmədeɪts/</span>'
            '<span class="phon">/əˈkɑːmədeɪts/</span>'
            '<span class="phon">/əˈkɒmədeɪtɪd/</span>'
            '<span class="phon">/əˈkɑːmədeɪtɪd/</span>'
        )
        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(html.encode("utf-8")),
        ):
            result = phonetics.getSource(phonetics.getAPI("accommodate"))
        self.assertEqual(result, ["/əˈkɒmədeɪt/", "/əˈkɑːmədeɪt/"])

    def test_nested_spans_html_entities_and_slash_normalization(self) -> None:
        html = (
            '<span class="phon"><span class="inner">//&#x2c8;h&#x259;l&#x259;&#x28a;//</span></span>'
            '<span class="phon">   </span>'
            '<span class="phon">/həˈloʊ/</span>'
        )
        self.assertEqual(
            phonetics.extract_phonetics_from_html(html),
            ["/ˈhələʊ/", "/həˈloʊ/"],
        )

    def test_single_and_missing_phonetic_spans_do_not_raise(self) -> None:
        html_one = '<div class="phons_br"><span class="phon">/ˈtest/</span></div>'
        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(html_one.encode("utf-8")),
        ):
            spans = phonetics.getSource(phonetics.getAPI("test"))
        self.assertEqual(spans, ["/ˈtest/"])
        self.assertEqual(phonetics.getPhonetics(spans), " /ˈtest/;")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(b"<html><body>No phonetics</body></html>"),
        ):
            empty_spans = phonetics.getSource(phonetics.getAPI("missing"))
        self.assertEqual(empty_spans, [])
        self.assertEqual(phonetics.getPhonetics(empty_spans), ";")

    def test_get_api_url_formatting(self) -> None:
        self.assertEqual(
            phonetics.getAPI("  Accommodate "),
            "https://www.oxfordlearnersdictionaries.com/definition/english/accommodate",
        )
        self.assertEqual(
            phonetics.getAPI("abide   by"),
            "https://www.oxfordlearnersdictionaries.com/definition/english/abide-by",
        )
        self.assertEqual(
            phonetics.getAPI("co-operate"),
            "https://www.oxfordlearnersdictionaries.com/definition/english/co-operate",
        )
        self.assertEqual(
            phonetics.getAPI("café"),
            "https://www.oxfordlearnersdictionaries.com/definition/english/caf%C3%A9",
        )

    def test_http_and_network_errors_return_empty_and_semicolon(self) -> None:
        http_404 = urllib.error.HTTPError(
            url="https://example.com", code=404, msg="Not Found", hdrs=None, fp=None
        )
        for exc in (http_404, urllib.error.URLError("offline"), TimeoutError("timed out")):
            with mock.patch("urllib.request.urlopen", side_effect=exc):
                self.assertEqual(phonetics.getSource("https://example.com"), [])
                self.assertEqual(phonetics.getPhoneticsFromWord("word"), ";")

    def test_get_phonetics_from_word_uses_memory_cache(self) -> None:
        cache: dict[str, str] = {}
        with mock.patch.object(
            phonetics, "getSource", return_value=["/ˈælfə/", "/ˈælfə/"]
        ) as mocked:
            first = phonetics.getPhoneticsFromWord("Alpha", cache=cache)
            second = phonetics.getPhoneticsFromWord("ALPHA", cache=cache)

        self.assertEqual(first, " /ˈælfə/, /ˈælfə/;")
        self.assertEqual(second, " /ˈælfə/, /ˈælfə/;")
        mocked.assert_called_once()

    def test_extracts_uk_and_us_audio_mp3_urls_from_html(self) -> None:
        html = (
            '<div class="phons_br">'
            '<div class="sound audio_play_button pron-uk icon-audio" '
            'data-src-mp3="https://www.oxfordlearnersdictionaries.com/media/uk/schedule.mp3"></div>'
            "</div>"
            '<div class="phons_n_am">'
            '<div class="sound audio_play_button pron-us icon-audio" '
            'data-src-mp3="https://www.oxfordlearnersdictionaries.com/media/us/schedule.mp3"></div>'
            "</div>"
        )
        urls = phonetics.extract_audio_urls_from_html(html)
        self.assertEqual(
            urls,
            {
                "uk": "https://www.oxfordlearnersdictionaries.com/media/uk/schedule.mp3",
                "us": "https://www.oxfordlearnersdictionaries.com/media/us/schedule.mp3",
            },
        )


class TestOxfordExtractionLive(unittest.TestCase):
    """Live integration tests against oxfordlearnersdictionaries.com."""

    def _fetch_or_skip(self, word: str) -> list[str]:
        spans = phonetics.getSource(phonetics.getAPI(word), timeout=10.0)
        if not spans:
            # Distinguish genuine 404 from network/block by probing a known common word
            probe = phonetics.getSource(phonetics.getAPI("hello"), timeout=10.0)
            if not probe:
                self.skipTest("Oxford Learner's Dictionaries is unreachable in this environment")
        return spans

    def test_live_accommodate_uk_and_us(self) -> None:
        spans = self._fetch_or_skip("accommodate")
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0], "/əˈkɒmədeɪt/")
        self.assertEqual(spans[1], "/əˈkɑːmədeɪt/")
        formatted = phonetics.getPhonetics(spans)
        self.assertEqual(formatted, " /əˈkɒmədeɪt/, /əˈkɑːmədeɪt/;")
        self.assertNotIn("//", formatted)

    def test_live_schedule_distinct_uk_us_accents(self) -> None:
        spans = self._fetch_or_skip("schedule")
        self.assertEqual(len(spans), 2)
        self.assertIn("ʃ", spans[0])
        self.assertIn("sk", spans[1])

    def test_live_abandon_and_hello(self) -> None:
        for word in ("abandon", "hello"):
            spans = self._fetch_or_skip(word)
            self.assertEqual(len(spans), 2, msg=f"Unexpected spans for {word}: {spans}")
            for sp in spans:
                self.assertTrue(sp.startswith("/") and sp.endswith("/"))
                self.assertGreater(len(sp), 2)

    def test_live_nonexistent_word_returns_semicolon(self) -> None:
        self._fetch_or_skip("hello")
        result = phonetics.getPhoneticsFromWord("nonexistentwordxyz99999")
        self.assertEqual(result, ";")

    def test_live_oxford_audio_urls_for_uk_and_us(self) -> None:
        self._fetch_or_skip("schedule")
        for word in ("schedule", "accommodate"):
            urls = phonetics.get_oxford_audio_urls(word, timeout=10.0)
            self.assertIn("uk", urls)
            self.assertIn("us", urls)
            self.assertTrue(urls["uk"].endswith(".mp3"))
            self.assertTrue(urls["us"].endswith(".mp3"))


if __name__ == "__main__":
    unittest.main()
