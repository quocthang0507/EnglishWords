"""Fetch and insert UK/US IPA phonetics for English vocabulary lists."""

from __future__ import annotations

import argparse
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Sequence

from .config import PHONETICS_DIR, resolve_data_file

_SYSTEM_CA_CANDIDATES = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


@lru_cache(maxsize=1)
def get_ssl_context() -> ssl.SSLContext:
    """Return an SSLContext that works on macOS Python builds lacking default CA paths."""
    defaults = ssl.get_default_verify_paths()
    if defaults.cafile or defaults.capath:
        return ssl.create_default_context()
    try:
        import certifi  # type: ignore[import-not-found]

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    for ca_path in _SYSTEM_CA_CANDIDATES:
        if Path(ca_path).is_file():
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()

OXFORD_BASE_URL = "https://www.oxfordlearnersdictionaries.com/definition/english/"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
_SECTION_HEADER_RE = re.compile(r"^\d+\.\s")
_PHON_PAIR_RE = re.compile(r"^(.+?)\s+(/[^/\n]+/(?:,\s*/[^/\n]+/)?)$")


class _PhoneticHTMLParser(HTMLParser):
    """Extract text inside `<span class="phon">...</span>` elements."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.phonetics: list[str] = []
        self._in_phon = False
        self._span_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "span":
            return
        if self._in_phon:
            self._span_depth += 1
            return
        attr_dict = dict(attrs)
        classes = (attr_dict.get("class") or "").split()
        if "phon" in classes:
            self._in_phon = True
            self._span_depth = 1
            self._chunks = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "span" or not self._in_phon:
            return
        self._span_depth -= 1
        if self._span_depth == 0:
            raw = "".join(self._chunks).strip()
            cleaned = _normalize_phonetic_token(raw)
            if cleaned:
                self.phonetics.append(cleaned)
            self._in_phon = False
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_phon:
            self._chunks.append(data)


def _normalize_phonetic_token(token: str) -> str:
    """Normalize a phonetic string into `/.../` without empty or double slashes."""
    text = re.sub(r"<[^>]+>", "", token).strip()
    text = text.strip("/").strip()
    if not text:
        return ""
    return f"/{text}/"


def extract_phonetics_from_html(html: str) -> list[str]:
    """Parse HTML and return all extracted `/.../` phonetic transcriptions."""
    parser = _PhoneticHTMLParser()
    parser.feed(html)
    parser.close()
    return parser.phonetics


class _AudioURLHTMLParser(HTMLParser):
    """Extract first UK and US `data-src-mp3` URLs from Oxford dictionary HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.urls: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_dict = dict(attrs)
        mp3_url = (attr_dict.get("data-src-mp3") or "").strip()
        if not mp3_url:
            return
        classes = (attr_dict.get("class") or "").split()
        if "pron-uk" in classes and "uk" not in self.urls:
            self.urls["uk"] = mp3_url
        elif "pron-us" in classes and "us" not in self.urls:
            self.urls["us"] = mp3_url


def extract_audio_urls_from_html(html: str) -> dict[str, str]:
    """Parse Oxford HTML and return available `{'uk': mp3_url, 'us': mp3_url}`."""
    parser = _AudioURLHTMLParser()
    parser.feed(html)
    parser.close()
    return parser.urls


def get_oxford_audio_urls(word: str, timeout: float = 8.0) -> dict[str, str]:
    """Fetch an Oxford Learner's Dictionaries page and extract UK/US MP3 URLs."""
    if not word.strip():
        return {}
    req = urllib.request.Request(getAPI(word), headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=get_ssl_context()
        ) as response:
            content = response.read().decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return {}
    return extract_audio_urls_from_html(content)


def download_audio_file(url: str, dest: str | Path, timeout: float = 10.0) -> bool:
    """Download an audio file atomically into `dest`. Returns True on success."""
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=get_ssl_context()
        ) as response:
            data = response.read()
        if not data:
            return False
        tmp_path.write_bytes(data)
        tmp_path.replace(dest_path)
        return True
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        return False


def lookup(filename: str | Path, word: str, exact: bool = False) -> str:
    """Look up a word in a vocabulary file and return the first matching line."""
    target = word.strip()
    if not target:
        return ""

    resolved = resolve_data_file(filename) or Path(filename)
    pattern = re.compile(re.escape(target), re.IGNORECASE)
    with open(resolved, encoding="utf-8-sig") as f:
        for line in f:
            if exact:
                head = re.split(r"[;\t/]", line, maxsplit=1)[0].strip()
                if head.casefold() == target.casefold():
                    return line
            elif pattern.search(line):
                return line
    return ""


def getAPI(word: str) -> str:
    """Build the Oxford Learner's Dictionaries URL for a word or phrase."""
    slug = re.sub(r"\s+", "-", word.strip().lower())
    return OXFORD_BASE_URL + urllib.parse.quote(slug, safe="-")


def getSource(url: str, timeout: float = 10.0) -> list[str]:
    """Fetch a dictionary page and return up to two extracted phonetics."""
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=get_ssl_context()
        ) as response:
            content = response.read().decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return []
    return extract_phonetics_from_html(content)[:2]


def getPhonetics(spans: Sequence[str]) -> str:
    """Format 1 or 2 phonetic spans/strings as `' /uk/, /us/;'` or `';'` if empty."""
    normalized: list[str] = []
    for item in spans[:2]:
        if "<" in item and ">" in item:
            extracted = extract_phonetics_from_html(item)
            if extracted:
                normalized.append(extracted[0])
                continue
        token = _normalize_phonetic_token(item)
        if token:
            normalized.append(token)

    if not normalized:
        return ";"
    return " " + ", ".join(normalized) + ";"


def _extract_phonetic_map_from_file(path: Path) -> dict[str, str]:
    """Read `word /uk/, /us/; meaning` lines into a `{word_lower: ' /uk/, /us/;'}` map."""
    mapping: dict[str, str] = {}
    if not path.exists():
        return mapping
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            if ";" not in line:
                continue
            head = line.split(";", 1)[0].strip()
            match = _PHON_PAIR_RE.match(head)
            if match:
                word = match.group(1).strip().lower()
                phon = match.group(2).strip()
                if word and word not in mapping:
                    mapping[word] = f" {phon};"
    return mapping


def build_local_phonetic_index(directory: str | Path | None = None) -> dict[str, str]:
    """Build an offline word-to-phonetics lookup index from `new_*.txt` files."""
    search_dirs: list[Path] = []
    if directory is None:
        search_dirs.append(PHONETICS_DIR)
    else:
        base = Path(directory)
        search_dirs.extend([base, base / "data" / "phonetics"])
        if PHONETICS_DIR not in search_dirs and not any(base.glob("new_*.txt")):
            search_dirs.append(PHONETICS_DIR)

    index: dict[str, str] = {}
    seen_files: set[Path] = set()
    for folder in search_dirs:
        if not folder.exists():
            continue
        for path in sorted(folder.glob("new_*.txt")):
            resolved = path.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            for word, phon in _extract_phonetic_map_from_file(path).items():
                index.setdefault(word, phon)
    return index


def getPhoneticsFromWord(
    word: str,
    cache: dict[str, str] | None = None,
    local_index: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> str:
    """Return formatted phonetics for `word` from cache, local index, or Oxford."""
    key = word.strip().lower()
    if not key:
        return ";"

    if cache is not None and key in cache:
        return cache[key]
    if local_index is not None and key in local_index:
        result = local_index[key]
        if cache is not None:
            cache[key] = result
        return result

    spans = getSource(getAPI(word), timeout=timeout)
    result = getPhonetics(spans) if spans else ";"
    if cache is not None:
        cache[key] = result
    return result


def _is_skippable_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or stripped == "." or stripped.startswith("#"):
        return True
    if _SECTION_HEADER_RE.match(stripped):
        return True
    return ";" not in line


def process(
    filename: str | Path,
    output_filename: str | Path | None = None,
    resume: bool = False,
    delay: float = 0.2,
    use_local_index: bool = True,
    timeout: float = 10.0,
) -> dict[str, int]:
    """Add phonetics to a semicolon-separated vocabulary file."""
    input_path = resolve_data_file(filename) or Path(filename)
    output_path = (
        Path(output_filename)
        if output_filename is not None
        else input_path.with_name(f"new_{input_path.name}")
    )

    local_index: dict[str, str] = {}
    if use_local_index:
        local_index = build_local_phonetic_index(input_path.parent)
    if resume and output_path.exists():
        for word, phon in _extract_phonetic_map_from_file(output_path).items():
            local_index[word] = phon

    cache: dict[str, str] = {}
    stats = {
        "total_lines": 0,
        "skipped": 0,
        "already_has_phonetics": 0,
        "local_hits": 0,
        "fetched": 0,
        "missing": 0,
    }
    output_lines: list[str] = []

    with open(input_path, encoding="utf-8-sig") as f:
        lines = f.readlines()

    for line in lines:
        stats["total_lines"] += 1
        if _is_skippable_line(line):
            stats["skipped"] += 1
            output_lines.append(line)
            continue

        head, _ = line.split(";", 1)
        if "/" in head:
            stats["already_has_phonetics"] += 1
            output_lines.append(line)
            continue

        word = head.strip()
        key = word.lower()
        if key in cache:
            phonetics = cache[key]
        elif key in local_index:
            phonetics = local_index[key]
            cache[key] = phonetics
            stats["local_hits"] += 1
        else:
            phonetics = getPhoneticsFromWord(word, cache=cache, timeout=timeout)
            if phonetics != ";":
                stats["fetched"] += 1
            else:
                stats["missing"] += 1
            if delay > 0:
                time.sleep(delay)

        output_lines.append(line.replace(";", phonetics, 1))

    with open(output_path, "w", encoding="utf-8-sig") as f:
        f.writelines(output_lines)

    return stats


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch UK/US IPA phonetics for English vocabulary files."
    )
    parser.add_argument("filename", nargs="?", help="Input vocabulary file (e.g. toeic.txt)")
    parser.add_argument("-o", "--output", help="Output file path (default: new_<filename>)")
    parser.add_argument("-w", "--word", help="Look up phonetics for a single English word")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse already-fetched phonetics from an existing output file",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Delay in seconds between network requests (default: 0.2)",
    )
    parser.add_argument(
        "--no-local-index",
        action="store_true",
        help="Do not use local new_*.txt files as an offline phonetic cache",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.word:
        local_index = None if args.no_local_index else build_local_phonetic_index()
        phon = getPhoneticsFromWord(args.word, local_index=local_index)
        print(f"{args.word}{phon}" if phon != ";" else f"{args.word}: not found")
        return 0 if phon != ";" else 1

    if not args.filename:
        parser.print_help()
        return 2

    stats = process(
        args.filename,
        output_filename=args.output,
        resume=args.resume,
        delay=args.delay,
        use_local_index=not args.no_local_index,
    )
    print(
        f"Done: {stats['total_lines']} lines | "
        f"local_hits={stats['local_hits']} | fetched={stats['fetched']} | "
        f"missing={stats['missing']} | skipped={stats['skipped']}"
    )
    return 0
