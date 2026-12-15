"""Full Oxford Learner's Dictionaries entry extractor and incremental JSONL enricher."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

from . import phonetics as phon_mod
from .config import ENRICHED_DIR, PROJECT_ROOT
from .models import VocabEntry
from .repository import iter_dataset, resolve_dataset_path

_CEFR_CLASS_RE = re.compile(r"^ox3ksym_([abc][12])$", re.IGNORECASE)
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class _OxfordEntryHTMLParser(HTMLParser):
    """Parse headword, POS, CEFR, UK/US phonetics & MP3s, inflections, senses, and examples."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headword: str = ""
        self.pos: str = ""
        self.cefr: str = ""
        self.phonetics_uk: str = ""
        self.phonetics_us: str = ""
        self.audio_uk: str = ""
        self.audio_us: str = ""
        self.inflections: str = ""
        self.senses: list[dict[str, object]] = []

        self._ignore_depth: int = 0
        self._geo_stack: list[str] = []

        self._in_headword = False
        self._headword_chunks: list[str] = []

        self._in_pos = False
        self._pos_depth = 0
        self._pos_chunks: list[str] = []

        self._in_phon = False
        self._phon_depth = 0
        self._phon_chunks: list[str] = []

        self._in_infl = False
        self._infl_depth = 0
        self._infl_chunks: list[str] = []

        self._current_sense: dict[str, object] | None = None
        self._sense_depth = 0
        self._in_sensetop = False
        self._sensetop_depth = 0
        self._in_sense_labels = False
        self._sense_label_depth = 0
        self._sense_label_chunks: list[str] = []

        self._in_def = False
        self._def_depth = 0
        self._def_chunks: list[str] = []

        self._in_examples_ul = False
        self._examples_ul_depth = 0
        self._in_x = False
        self._x_depth = 0
        self._x_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            return
        attr_dict = dict(attrs)
        classes = set((attr_dict.get("class") or "").split())
        elem_id = attr_dict.get("id") or ""

        if self._ignore_depth > 0:
            self._ignore_depth += 1
            return

        if (
            tag_l in ("script", "style")
            or "collapse" in classes
            or "am-entry" in classes
            or elem_id == "ring-links-box"
        ):
            self._ignore_depth = 1
            return

        # CEFR symbol
        if not self.cefr:
            for cls in classes:
                m = _CEFR_CLASS_RE.match(cls)
                if m:
                    self.cefr = m.group(1).upper()
                    break

        # Geo / audio URLs
        if "phons_br" in classes or attr_dict.get("geo") == "br":
            self._geo_stack.append("uk")
        elif "phons_n_am" in classes or attr_dict.get("geo") == "n_am":
            self._geo_stack.append("us")
        else:
            self._geo_stack.append(self._geo_stack[-1] if self._geo_stack else "")

        mp3_url = (attr_dict.get("data-src-mp3") or "").strip()
        if mp3_url:
            if "pron-uk" in classes and not self.audio_uk:
                self.audio_uk = mp3_url
            elif "pron-us" in classes and not self.audio_us:
                self.audio_us = mp3_url

        if tag_l == "h1" and "headword" in classes and not self.headword:
            self._in_headword = True
            self._headword_chunks = []

        if tag_l == "span" and "pos" in classes and not self.pos and self._current_sense is None:
            self._in_pos = True
            self._pos_depth = 1
            self._pos_chunks = []
        elif self._in_pos and tag_l == "span":
            self._pos_depth += 1

        if tag_l == "span" and "phon" in classes:
            self._in_phon = True
            self._phon_depth = 1
            self._phon_chunks = []
        elif self._in_phon and tag_l == "span":
            self._phon_depth += 1

        if tag_l == "div" and "inflections" in classes and not self.inflections:
            self._in_infl = True
            self._infl_depth = 1
            self._infl_chunks = []
        elif self._in_infl and tag_l == "div":
            self._infl_depth += 1

        # Sense tracking
        if tag_l == "li" and "sense" in classes and self._current_sense is None:
            raw_num = (attr_dict.get("sensenum") or "").strip()
            num = int(raw_num) if raw_num.isdigit() else (len(self.senses) + 1)
            cefr = (attr_dict.get("cefr") or "").strip().upper()
            if cefr and not self.cefr:
                self.cefr = cefr
            self._current_sense = {
                "num": num,
                "cefr": cefr,
                "labels": "",
                "definition": "",
                "examples": [],
            }
            self._sense_depth = 1
            return

        if self._current_sense is not None:
            if tag_l == "li":
                self._sense_depth += 1

            if tag_l == "span" and "sensetop" in classes:
                self._in_sensetop = True
                self._sensetop_depth = 1
            elif self._in_sensetop and tag_l == "span":
                self._sensetop_depth += 1

            if self._in_sensetop and tag_l == "span" and "labels" in classes:
                self._in_sense_labels = True
                self._sense_label_depth = 1
                self._sense_label_chunks = []
            elif self._in_sense_labels and tag_l == "span":
                self._sense_label_depth += 1

            if tag_l == "span" and "def" in classes and not self._in_def:
                self._in_def = True
                self._def_depth = 1
                self._def_chunks = []
            elif self._in_def and tag_l == "span":
                self._def_depth += 1

            if tag_l == "ul" and "examples" in classes and not self._in_examples_ul:
                self._in_examples_ul = True
                self._examples_ul_depth = 1
            elif self._in_examples_ul and tag_l == "ul":
                self._examples_ul_depth += 1

            if self._in_examples_ul and tag_l == "span" and "x" in classes and not self._in_x:
                self._in_x = True
                self._x_depth = 1
                self._x_chunks = []
            elif self._in_x and tag_l == "span":
                self._x_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            return
        if self._ignore_depth > 0:
            self._ignore_depth -= 1
            return

        if self._geo_stack:
            self._geo_stack.pop()

        if self._in_headword and tag_l == "h1":
            self.headword = _clean_ws("".join(self._headword_chunks))
            self._in_headword = False

        if self._in_pos and tag_l == "span":
            self._pos_depth -= 1
            if self._pos_depth == 0:
                self.pos = _clean_ws("".join(self._pos_chunks))
                self._in_pos = False

        if self._in_phon and tag_l == "span":
            self._phon_depth -= 1
            if self._phon_depth == 0:
                token = phon_mod._normalize_phonetic_token("".join(self._phon_chunks))
                if token:
                    geo = self._geo_stack[-1] if self._geo_stack else ""
                    if geo == "uk" and not self.phonetics_uk:
                        self.phonetics_uk = token
                    elif geo == "us" and not self.phonetics_us:
                        self.phonetics_us = token
                    elif not self.phonetics_uk:
                        self.phonetics_uk = token
                    elif not self.phonetics_us:
                        self.phonetics_us = token
                self._in_phon = False

        if self._in_infl and tag_l == "div":
            self._infl_depth -= 1
            if self._infl_depth == 0:
                self.inflections = _clean_ws("".join(self._infl_chunks))
                self._in_infl = False

        if self._current_sense is not None:
            if self._in_sense_labels and tag_l == "span":
                self._sense_label_depth -= 1
                if self._sense_label_depth == 0:
                    lbl = _clean_ws("".join(self._sense_label_chunks))
                    if lbl:
                        prev = str(self._current_sense["labels"])
                        self._current_sense["labels"] = f"{prev} {lbl}".strip() if prev else lbl
                    self._in_sense_labels = False

            if self._in_sensetop and tag_l == "span":
                self._sensetop_depth -= 1
                if self._sensetop_depth == 0:
                    self._in_sensetop = False

            if self._in_def and tag_l == "span":
                self._def_depth -= 1
                if self._def_depth == 0:
                    self._current_sense["definition"] = _clean_ws("".join(self._def_chunks))
                    self._in_def = False

            if self._in_x and tag_l == "span":
                self._x_depth -= 1
                if self._x_depth == 0:
                    ex = _clean_ws("".join(self._x_chunks))
                    if ex:
                        examples = self._current_sense["examples"]
                        assert isinstance(examples, list)
                        examples.append(ex)
                    self._in_x = False

            if self._in_examples_ul and tag_l == "ul":
                self._examples_ul_depth -= 1
                if self._examples_ul_depth == 0:
                    self._in_examples_ul = False

            if tag_l == "li":
                self._sense_depth -= 1
                if self._sense_depth == 0:
                    if self._current_sense["definition"] or self._current_sense["examples"]:
                        self.senses.append(self._current_sense)
                    self._current_sense = None

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        if self._in_headword:
            self._headword_chunks.append(data)
        if self._in_pos:
            self._pos_chunks.append(data)
        if self._in_phon:
            self._phon_chunks.append(data)
        if self._in_infl:
            self._infl_chunks.append(data)
        if self._in_sense_labels:
            self._sense_label_chunks.append(data)
        if self._in_def:
            self._def_chunks.append(data)
        if self._in_x:
            self._x_chunks.append(data)


def extract_oxford_entry_from_html(
    html: str, fallback_word: str = ""
) -> dict[str, object] | None:
    """Extract structured Oxford dictionary entry data from HTML."""
    parser = _OxfordEntryHTMLParser()
    parser.feed(html)
    parser.close()

    headword = parser.headword or fallback_word.strip()
    if not headword:
        return None
    if not (parser.senses or parser.phonetics_uk or parser.phonetics_us or parser.pos):
        return None

    return {
        "word": headword,
        "pos": parser.pos,
        "cefr": parser.cefr,
        "phonetics_uk": parser.phonetics_uk,
        "phonetics_us": parser.phonetics_us,
        "audio_uk": parser.audio_uk,
        "audio_us": parser.audio_us,
        "inflections": parser.inflections,
        "senses": parser.senses,
    }


def fetch_oxford_entry_status(
    word: str, timeout: float = 10.0
) -> tuple[dict[str, object] | None, str]:
    """Fetch an Oxford Learner's Dictionaries page and return `(data, status)`.

    `status` is `"ok"`, `"not_found"`, or `"error: <reason>"`.
    """
    cleaned = word.strip()
    if not cleaned:
        return None, "not_found"
    req = urllib.request.Request(
        phon_mod.getAPI(cleaned),
        headers={"User-Agent": phon_mod.DEFAULT_USER_AGENT},
    )
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=phon_mod.get_ssl_context()
        ) as response:
            html = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "not_found"
        return None, f"error: HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, f"error: {type(exc).__name__}: {exc}"

    parsed = extract_oxford_entry_from_html(html, fallback_word=cleaned)
    if parsed is None:
        return None, "not_found"
    return parsed, "ok"


def fetch_oxford_entry(word: str, timeout: float = 10.0) -> dict[str, object] | None:
    """Fetch an Oxford Learner's Dictionaries page and extract full entry details."""
    data, _status = fetch_oxford_entry_status(word, timeout=timeout)
    return data


def merge_oxford_data(entry: VocabEntry, oxford_data: dict[str, object]) -> VocabEntry:
    """Return a new `VocabEntry` enriched with Oxford metadata, senses, and examples."""
    senses_raw = oxford_data.get("senses")
    senses = list(senses_raw) if isinstance(senses_raw, list) else list(entry.senses)
    return VocabEntry(
        word=entry.word,
        phonetics_uk=str(oxford_data.get("phonetics_uk") or entry.phonetics_uk),
        phonetics_us=str(oxford_data.get("phonetics_us") or entry.phonetics_us),
        meaning=entry.meaning,
        dataset=entry.dataset,
        category=entry.category,
        extra=entry.extra,
        line_number=entry.line_number,
        pos=str(oxford_data.get("pos") or entry.pos),
        cefr=str(oxford_data.get("cefr") or entry.cefr),
        inflections=str(oxford_data.get("inflections") or entry.inflections),
        audio_uk=str(oxford_data.get("audio_uk") or entry.audio_uk),
        audio_us=str(oxford_data.get("audio_us") or entry.audio_us),
        senses=senses,
    )


def default_enriched_path(dataset_name: str, base_dir: str | Path = PROJECT_ROOT) -> Path:
    base = Path(base_dir)
    data_dir = base / "data"
    if data_dir.is_dir():
        return data_dir / "enriched" / f"{dataset_name}.jsonl"
    if base.resolve() == PROJECT_ROOT:
        return ENRICHED_DIR / f"{dataset_name}.jsonl"
    return base / "enriched" / f"{dataset_name}.jsonl"


def _load_existing_enriched_words(path: Path) -> set[str]:
    seen: set[str] = set()
    if not path.exists():
        return seen
    with open(path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            w = str(rec.get("word") or "").strip().casefold()
            has_content = bool(rec.get("senses") or rec.get("pos"))
            if w and has_content:
                seen.add(w)
    return seen


def enrich_dataset_file(
    dataset: str,
    base_dir: str | Path = PROJECT_ROOT,
    output_path: str | Path | None = None,
    limit: int | None = None,
    delay: float = 0.25,
    resume: bool = True,
    timeout: float = 10.0,
    on_progress: Callable[[int, str, str], None] | None = None,
) -> dict[str, int]:
    """Stream a dataset word-by-word, fetch Oxford data, and append to JSONL."""
    canonical_name, _ = resolve_dataset_path(dataset, base_dir=base_dir)
    out = (
        Path(output_path)
        if output_path is not None
        else default_enriched_path(canonical_name, base_dir=base_dir)
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    existing_words = _load_existing_enriched_words(out) if resume else set()
    mode = "a" if (resume and out.exists()) else "w"

    stats = {
        "processed": 0,
        "skipped_existing": 0,
        "enriched": 0,
        "not_found": 0,
        "errors": 0,
    }
    fetched_this_run = 0

    with open(out, mode, encoding="utf-8") as f_out:
        for entry in iter_dataset(dataset, base_dir=base_dir):
            if limit is not None and fetched_this_run >= limit:
                break

            key = entry.word.strip().casefold()
            if key in existing_words:
                stats["skipped_existing"] += 1
                continue

            stats["processed"] += 1
            fetched_this_run += 1
            oxford_data, fetch_status = fetch_oxford_entry_status(
                entry.word, timeout=timeout
            )
            if oxford_data is not None and fetch_status == "ok":
                enriched = merge_oxford_data(entry, oxford_data)
                stats["enriched"] += 1
                status = f"ok ({len(enriched.senses)} senses)"
                f_out.write(json.dumps(enriched.to_dict(), ensure_ascii=False) + "\n")
                f_out.flush()
                existing_words.add(key)
            elif fetch_status.startswith("error:"):
                stats["errors"] += 1
                status = fetch_status
            else:
                stats["not_found"] += 1
                status = "not_found"

            if on_progress is not None:
                on_progress(stats["processed"], entry.word, status)
            if delay > 0:
                time.sleep(delay)

    return stats


def save_single_enriched_entry(
    entry: VocabEntry,
    oxford_data: dict[str, object],
    base_dir: str | Path = PROJECT_ROOT,
) -> tuple[VocabEntry, Path]:
    """Merge and persist a single enriched entry into `data/enriched/<dataset>.jsonl`."""
    enriched = merge_oxford_data(entry, oxford_data)
    out = default_enriched_path(enriched.dataset, base_dir=base_dir)
    out.parent.mkdir(parents=True, exist_ok=True)

    target_key = enriched.word.strip().casefold()
    records: list[dict[str, object]] = []
    replaced = False

    if out.exists():
        with open(out, encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    rec = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if str(rec.get("word") or "").strip().casefold() == target_key:
                    records.append(enriched.to_dict())
                    replaced = True
                else:
                    records.append(rec)

    if not replaced:
        records.append(enriched.to_dict())

    with open(out, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return enriched, out
