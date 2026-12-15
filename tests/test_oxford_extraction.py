"""Offline and live tests for extracting IPA phonetics from Oxford Learner's Dictionaries."""

from __future__ import annotations

import io
import json
import ssl
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from english_words import cli, oxford, phonetics  # noqa: E402
from english_words.index import VocabIndex  # noqa: E402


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

    def test_live_fetch_full_oxford_entry_senses_and_examples(self) -> None:
        self._fetch_or_skip("hello")
        for word in ("hello", "accommodate"):
            entry = oxford.fetch_oxford_entry(word, timeout=10.0)
            self.assertIsNotNone(entry, msg=f"Failed to fetch {word}")
            assert entry is not None
            self.assertTrue(entry["pos"])
            self.assertTrue(entry["phonetics_uk"])
            self.assertTrue(entry["phonetics_us"])
            senses = entry["senses"]
            self.assertIsInstance(senses, list)
            self.assertGreaterEqual(len(senses), 1)
            self.assertTrue(senses[0]["definition"])
            self.assertGreaterEqual(len(senses[0]["examples"]), 1)


class TestOxfordFullEntryAndEnricher(unittest.TestCase):
    HELLO_HTML = """
    <div id="entryContent" class="oald"><div class="entry" id="hello">
      <div class="top-container"><div class="top-g"><div class="webtop">
        <h1 class="headword" id="hello_h_1">hello</h1>
        <span class="pos">exclamation<span class="sep">,</span> noun</span>
        <div class="symbols"><a href="#"><span class="ox3ksym_a1">&nbsp;</span></a></div>
        <span class="phonetics">
          <div class="phons_br" geo="br" wd="hello">
            <div class="sound audio_play_button pron-uk icon-audio" data-src-mp3="https://www.oxfordlearnersdictionaries.com/media/english/uk_pron/h/hel/hello/hello__gb_1.mp3">&nbsp;</div>
            <span class="phon">/həˈləʊ/</span>
          </div>
          <div class="phons_n_am" geo="n_am" wd="hello">
            <div class="sound audio_play_button pron-us icon-audio" data-src-mp3="https://www.oxfordlearnersdictionaries.com/media/english/us_pron/h/hel/hello/hello__us_1_rr.mp3">&nbsp;</div>
            <span class="phon">/həˈləʊ/</span>
          </div>
        </span>
        <div class="inflections">(plural <span class="inflected_form">hellos</span>, <span class="inflected_form">hullos</span>, <span class="inflected_form">hallos</span>)</div>
      </div></div></div>
      <ol class="senses_multiple">
        <li class="sense" sensenum="1" cefr="a1" id="hello_sng_1">
          <span class="sensetop"><div class="symbols"><span class="ox3ksym_a1">&nbsp;</span></div></span>
          <span class="def">used as a <a class="Ref" href="#"><span class="ndv">greeting</span></a> when you meet somebody, in an email, when you answer the phone or when you want to attract somebody’s attention</span>
          <ul class="examples">
            <li><span class="x">Hello John, how are you?</span></li>
            <li><span class="x">Hello, is there anybody there?</span></li>
            <li><span class="x"><span class="cl">Say hello</span> to Liz for me.</span></li>
            <li><span class="x">They exchanged hellos <span class="gloss">(= said hello to each other)</span> and forced smiles.</span></li>
          </ul>
          <div class="collapse"><span class="unbox"><span class="box_title">Express Yourself</span>
            <ul class="bullet"><li class="li"><ul class="examples"><li><span class="unx">Hello, how are you?</span></li></ul></li></ul>
          </span></div>
          <div id="ring-links-box"><p>App Store</p></div>
        </li>
        <li class="sense" id="hello_sng_2" sensenum="2">
          <span class="sensetop"><span class="labels">(British English)</span></span>
          <span class="def">used to show that you are surprised by something</span>
          <ul class="examples">
            <li><span class="x">Hello, hello, what's going on here?</span></li>
          </ul>
          <div id="ad_contentslot_1" class="am-entry"><script>var x=1;</script></div>
        </li>
        <li class="sense" id="hello_sng_3" sensenum="3">
          <span class="sensetop"><span class="labels">(informal)</span></span>
          <span class="def">used to show that you think somebody has said something stupid or is not paying attention</span>
          <ul class="examples">
            <li><span class="x">Hello? You didn't really mean that, did you?</span></li>
            <li><span class="x">I'm like, ‘Hello! Did you even listen?’</span></li>
          </ul>
        </li>
        <div class="collapse"><span class="unbox">Word Origin</span></div>
      </ol>
    </div></div>
    """

    def test_extract_full_hello_entry_matches_all_senses_and_examples(self) -> None:
        parsed = oxford.extract_oxford_entry_from_html(self.HELLO_HTML)
        self.assertIsNotNone(parsed)
        assert parsed is not None

        self.assertEqual(parsed["word"], "hello")
        self.assertEqual(parsed["pos"], "exclamation, noun")
        self.assertEqual(parsed["cefr"], "A1")
        self.assertEqual(parsed["phonetics_uk"], "/həˈləʊ/")
        self.assertEqual(parsed["phonetics_us"], "/həˈləʊ/")
        self.assertTrue(str(parsed["audio_uk"]).endswith("hello__gb_1.mp3"))
        self.assertTrue(str(parsed["audio_us"]).endswith("hello__us_1_rr.mp3"))
        self.assertEqual(parsed["inflections"], "(plural hellos, hullos, hallos)")

        senses = parsed["senses"]
        self.assertEqual(len(senses), 3)
        self.assertEqual(senses[0]["num"], 1)
        self.assertEqual(senses[0]["cefr"], "A1")
        self.assertEqual(senses[0]["labels"], "")
        self.assertIn("used as a greeting when you meet somebody", senses[0]["definition"])
        self.assertEqual(len(senses[0]["examples"]), 4)
        self.assertEqual(senses[0]["examples"][2], "Say hello to Liz for me.")

        self.assertEqual(senses[1]["num"], 2)
        self.assertEqual(senses[1]["labels"], "(British English)")
        self.assertEqual(senses[1]["definition"], "used to show that you are surprised by something")
        self.assertEqual(senses[1]["examples"], ["Hello, hello, what's going on here?"])

        self.assertEqual(senses[2]["num"], 3)
        self.assertEqual(senses[2]["labels"], "(informal)")
        self.assertEqual(len(senses[2]["examples"]), 2)

    def test_enrich_dataset_word_by_word_resume_and_index_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data_dir = base / "data"
            phon_dir = data_dir / "phonetics"
            phon_dir.mkdir(parents=True)
            (phon_dir / "new_essential3000.txt").write_text(
                "\ufeffhello /həˈləʊ/, /həˈləʊ/; xin chào\n"
                "ability /əˈbɪləti/, /əˈbɪləti/; năng lực\n"
                "able /ˈeɪbl/, /ˈeɪbl/; có tài\n",
                encoding="utf-8",
            )

            def fake_fetch_status(
                word: str, timeout: float = 10.0
            ) -> tuple[dict[str, object] | None, str]:
                if word == "hello":
                    return oxford.extract_oxford_entry_from_html(self.HELLO_HTML), "ok"
                if word == "able":
                    return None, "error: URLError: simulated network failure"
                return {
                    "word": word,
                    "pos": "noun",
                    "cefr": "A2",
                    "phonetics_uk": "/əˈbɪləti/",
                    "phonetics_us": "/əˈbɪləti/",
                    "audio_uk": "",
                    "audio_us": "",
                    "inflections": "",
                    "senses": [{"num": 1, "cefr": "A2", "labels": "", "definition": "skill", "examples": ["ability to learn"]}],
                }, "ok"

            with mock.patch.object(oxford, "fetch_oxford_entry_status", side_effect=fake_fetch_status):
                st1 = oxford.enrich_dataset_file("essential3000", base_dir=base, limit=1, delay=0)
                self.assertEqual(
                    st1,
                    {"processed": 1, "skipped_existing": 0, "enriched": 1, "not_found": 0, "errors": 0},
                )

                # Resume should skip 'hello', enrich 'ability', and NOT save failed 'able'
                st2 = oxford.enrich_dataset_file("essential3000", base_dir=base, limit=2, delay=0, resume=True)
                self.assertEqual(
                    st2,
                    {"processed": 2, "skipped_existing": 1, "enriched": 1, "not_found": 0, "errors": 1},
                )

            enriched_file = data_dir / "enriched" / "essential3000.jsonl"
            self.assertTrue(enriched_file.exists())
            lines = [json.loads(l) for l in enriched_file.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual([r["word"] for r in lines], ["hello", "ability"])

            # VocabIndex automatically merges enriched senses while keeping all 3 base entries
            with VocabIndex(base_dir=base) as index:
                index.ensure_fresh()
                self.assertEqual(index.total_count(), 3)
                hello_entry = index.get_by_word("hello")
                self.assertIsNotNone(hello_entry)
                assert hello_entry is not None
                self.assertEqual(hello_entry.meaning, "xin chào")
                self.assertEqual(hello_entry.pos, "exclamation, noun")
                self.assertEqual(hello_entry.cefr, "A1")
                self.assertEqual(len(hello_entry.senses), 3)
                self.assertEqual(len(hello_entry.senses[0]["examples"]), 4)

                # English definition is also searchable via FTS5
                found, total = index.search("attract somebody")
                self.assertGreaterEqual(total, 1)
                self.assertEqual(found[0].word, "hello")

    def test_get_ssl_context_returns_ssl_context(self) -> None:
        ctx = phonetics.get_ssl_context()
        self.assertIsInstance(ctx, ssl.SSLContext)

    def test_cli_enrich_all_datasets_and_full_limit(self) -> None:
        self.assertIsNone(cli._parse_limit("full"))
        self.assertIsNone(cli._parse_limit("all"))
        self.assertIsNone(cli._parse_limit("0"))
        self.assertEqual(cli._parse_limit("20"), 20)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            phon_dir = base / "data" / "phonetics"
            phon_dir.mkdir(parents=True)
            (phon_dir / "new_essential3000.txt").write_text(
                "hello; xin chào\n", encoding="utf-8-sig"
            )
            (phon_dir / "new_ielts.txt").write_text(
                "abandon; từ bỏ\n", encoding="utf-8-sig"
            )

            def fake_status(word: str, timeout: float = 10.0) -> tuple[dict[str, object] | None, str]:
                return {
                    "word": word,
                    "pos": "noun",
                    "cefr": "A1",
                    "phonetics_uk": "",
                    "phonetics_us": "",
                    "audio_uk": "",
                    "audio_us": "",
                    "inflections": "",
                    "senses": [{"num": 1, "cefr": "A1", "labels": "", "definition": "def", "examples": ["ex"]}],
                }, "ok"

            with mock.patch.object(oxford, "fetch_oxford_entry_status", side_effect=fake_status):
                rc = cli.main(
                    ["--dir", str(base), "enrich", "--dataset", "all", "--limit", "full", "--delay", "0"]
                )
            self.assertEqual(rc, 0)
            self.assertTrue((base / "data" / "enriched" / "essential3000.jsonl").exists())
            self.assertTrue((base / "data" / "enriched" / "ielts.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
