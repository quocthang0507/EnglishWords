"""Dataset parsing, search, statistics, validation, export, and offline phonetic backfill."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Iterable, Iterator, Sequence

from . import phonetics as phon_mod
from .config import (
    ALL_DATASETS,
    PROJECT_ROOT,
    SEMICOLON_DATASETS,
    TAB_DATASETS,
    WORDLIST_DATASET,
    resolve_data_file,
)
from .models import ValidationIssue, ValidationReport, VocabEntry

_SECTION_HEADER_RE = re.compile(r"^\d+\.\s*(.+)$")
_PHON_HEAD_RE = re.compile(r"^(.+?)\s+(/[^/\n]+/)(?:,\s*(/[^/\n]+/))?$")
_DUP_PHON_IN_MEANING_RE = re.compile(r"/[^/\n]+/,\s*/[^/\n]+/|\s/[^/\n]+/;")


def resolve_dataset_path(
    dataset: str,
    base_dir: str | Path = PROJECT_ROOT,
    raw: bool = False,
) -> tuple[str, Path]:
    """Resolve a dataset name or file path to `(canonical_name, Path)`."""
    candidate = Path(dataset)
    if candidate.suffix == ".txt" or candidate.exists():
        resolved = resolve_data_file(candidate, base_dir=base_dir)
        path = resolved if resolved is not None else (Path(base_dir) / candidate)
        name = path.stem.removeprefix("new_")
        return name, path

    norm = dataset.strip().lower()
    if norm in SEMICOLON_DATASETS:
        preferred_name = f"{norm}.txt" if raw else f"new_{norm}.txt"
        preferred = resolve_data_file(preferred_name, base_dir=base_dir)
        if preferred is not None:
            return norm, preferred
        fallback = resolve_data_file(f"{norm}.txt", base_dir=base_dir)
        if fallback is not None:
            return norm, fallback
        return norm, Path(base_dir) / preferred_name

    if norm.startswith("new_") and norm.removeprefix("new_") in SEMICOLON_DATASETS:
        ds_name = norm.removeprefix("new_")
        found = resolve_data_file(f"{norm}.txt", base_dir=base_dir)
        return ds_name, found if found is not None else (Path(base_dir) / f"{norm}.txt")

    if norm == "irregverbs":
        found = resolve_data_file("irregverbs.txt", base_dir=base_dir)
        return "irregverbs", found if found is not None else (Path(base_dir) / "irregverbs.txt")

    if norm in TAB_DATASETS:
        found = resolve_data_file(f"{norm}.txt", base_dir=base_dir)
        return norm, found if found is not None else (Path(base_dir) / f"{norm}.txt")

    if norm in (WORDLIST_DATASET, "wordsennew"):
        found = resolve_data_file("wordsEnNew.txt", base_dir=base_dir)
        return WORDLIST_DATASET, found if found is not None else (Path(base_dir) / "wordsEnNew.txt")

    raise FileNotFoundError(f"Unknown dataset: {dataset}")


def _parse_head_and_phonetics(head: str) -> tuple[str, str, str]:
    cleaned = head.strip()
    match = _PHON_HEAD_RE.match(cleaned)
    if not match:
        return cleaned, "", ""
    word = match.group(1).strip()
    uk = match.group(2).strip()
    us = (match.group(3) or "").strip()
    return word, uk, us


def iter_semicolon_file(path: str | Path, dataset_name: str = "") -> Iterator[VocabEntry]:
    """Stream semicolon-delimited vocabulary entries line-by-line."""
    file_path = Path(path)
    name = dataset_name or file_path.stem.removeprefix("new_")
    current_category = ""

    with open(file_path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped == "." or stripped.startswith("#"):
                continue
            if ";" not in raw_line:
                continue

            head, meaning = raw_line.split(";", 1)
            head_stripped = head.strip()
            if _SECTION_HEADER_RE.match(head_stripped):
                current_category = head_stripped
                continue

            word, uk, us = _parse_head_and_phonetics(head)
            yield VocabEntry(
                word=word,
                phonetics_uk=uk,
                phonetics_us=us,
                meaning=meaning.strip(),
                dataset=name,
                category=current_category,
                line_number=idx,
            )


def parse_semicolon_file(path: str | Path, dataset_name: str = "") -> list[VocabEntry]:
    """Parse semicolon-delimited vocabulary files (raw or `new_*` with phonetics)."""
    return list(iter_semicolon_file(path, dataset_name=dataset_name))


def iter_irregverbs_file(
    path: str | Path, dataset_name: str = "irregverbs"
) -> Iterator[VocabEntry]:
    """Stream `irregverbs.txt` (`base \\t past \\t pp ; meaning`) line-by-line."""
    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped == "." or stripped.startswith("#"):
                continue
            if ";" not in raw_line:
                continue
            forms_part, meaning = raw_line.split(";", 1)
            forms = [p.strip() for p in forms_part.split("\t") if p.strip()]
            if not forms:
                continue
            yield VocabEntry(
                word=forms[0],
                meaning=meaning.strip(),
                dataset=dataset_name,
                extra=" | ".join(forms[1:]),
                line_number=idx,
            )


def parse_irregverbs_file(
    path: str | Path, dataset_name: str = "irregverbs"
) -> list[VocabEntry]:
    """Parse `irregverbs.txt` (`base \\t past \\t pp ; meaning`)."""
    return list(iter_irregverbs_file(path, dataset_name=dataset_name))


def iter_tab_file(path: str | Path, dataset_name: str) -> Iterator[VocabEntry]:
    """Stream tab-delimited bilingual dictionary entries line-by-line."""
    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            cols = raw_line.rstrip("\r\n").split("\t")
            if len(cols) < 2:
                continue
            word = re.sub(r"\s+", " ", cols[0]).strip()
            meaning = re.sub(r"\s+", " ", cols[1]).strip()
            category = cols[2].strip() if len(cols) > 2 else ""
            yield VocabEntry(
                word=word,
                meaning=meaning,
                dataset=dataset_name,
                category=category,
                line_number=idx,
            )


def parse_tab_file(path: str | Path, dataset_name: str) -> list[VocabEntry]:
    """Parse tab-delimited bilingual dictionary files (`en-vi.txt`, `vi-en.txt`)."""
    return list(iter_tab_file(path, dataset_name=dataset_name))


def iter_wordlist_file(
    path: str | Path, dataset_name: str = WORDLIST_DATASET
) -> Iterator[VocabEntry]:
    """Stream plain one-word-per-line English wordlist (`wordsEnNew.txt`)."""
    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            word = raw_line.strip()
            if not word or word.startswith("#"):
                continue
            yield VocabEntry(
                word=word,
                meaning="Từ tiếng Anh (Wordlist 85k)",
                dataset=dataset_name,
                line_number=idx,
            )


def iter_enriched_file(path: str | Path, dataset_name: str = "") -> Iterator[VocabEntry]:
    """Stream enriched JSONL records (`data/enriched/<dataset>.jsonl`) line-by-line."""
    file_path = Path(path)
    fallback_ds = dataset_name or file_path.stem
    with open(file_path, encoding="utf-8") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            word = str(rec.get("word") or "").strip()
            if not word:
                continue
            senses_raw = rec.get("senses")
            senses = list(senses_raw) if isinstance(senses_raw, list) else []
            yield VocabEntry(
                word=word,
                phonetics_uk=str(rec.get("phonetics_uk") or ""),
                phonetics_us=str(rec.get("phonetics_us") or ""),
                meaning=str(rec.get("meaning") or ""),
                dataset=str(rec.get("dataset") or fallback_ds),
                category=str(rec.get("category") or ""),
                extra=str(rec.get("extra") or ""),
                line_number=int(rec.get("line_number") or idx),
                pos=str(rec.get("pos") or ""),
                cefr=str(rec.get("cefr") or ""),
                inflections=str(rec.get("inflections") or ""),
                audio_uk=str(rec.get("audio_uk") or ""),
                audio_us=str(rec.get("audio_us") or ""),
                senses=senses,
            )


def iter_dataset(
    dataset: str,
    base_dir: str | Path = PROJECT_ROOT,
    raw: bool = False,
) -> Iterator[VocabEntry]:
    """Stream a single dataset as `VocabEntry` items without loading all into RAM."""
    name, path = resolve_dataset_path(dataset, base_dir=base_dir, raw=raw)
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    if name == "irregverbs":
        return iter_irregverbs_file(path, dataset_name=name)
    if name in TAB_DATASETS:
        return iter_tab_file(path, dataset_name=name)
    if name == WORDLIST_DATASET:
        return iter_wordlist_file(path, dataset_name=name)
    return iter_semicolon_file(path, dataset_name=name)


def load_dataset(
    dataset: str,
    base_dir: str | Path = PROJECT_ROOT,
    raw: bool = False,
) -> list[VocabEntry]:
    """Load a single dataset into a list of `VocabEntry` objects."""
    return list(iter_dataset(dataset, base_dir=base_dir, raw=raw))


def load_all_datasets(
    base_dir: str | Path = PROJECT_ROOT,
    datasets: Sequence[str] | None = None,
    raw: bool = False,
) -> list[VocabEntry]:
    """Load multiple datasets (defaults to all known repository datasets present)."""
    targets = list(datasets) if datasets is not None else list(ALL_DATASETS)
    all_entries: list[VocabEntry] = []
    for ds in targets:
        try:
            _, path = resolve_dataset_path(ds, base_dir=base_dir, raw=raw)
        except FileNotFoundError:
            continue
        if path.exists():
            all_entries.extend(load_dataset(ds, base_dir=base_dir, raw=raw))
    return all_entries


def search_entries(
    entries: Iterable[VocabEntry],
    query: str,
    exact: bool = False,
    regex: bool = False,
    limit: int | None = None,
) -> list[VocabEntry]:
    """Search vocabulary entries across English word, meaning, and irregular forms."""
    results: list[VocabEntry] = []
    q = query.strip()
    if not q:
        return results

    pattern: re.Pattern[str] | None = None
    if regex:
        pattern = re.compile(q, re.IGNORECASE)
    elif not exact:
        pattern = re.compile(re.escape(q), re.IGNORECASE)

    q_fold = q.casefold()
    for entry in entries:
        haystacks = (entry.word, entry.meaning, entry.extra)
        if exact:
            matched = any(h.casefold() == q_fold for h in haystacks if h)
        else:
            assert pattern is not None
            matched = any(pattern.search(h) for h in haystacks if h)

        if matched:
            results.append(entry)
            if limit is not None and len(results) >= limit:
                break
    return results


def find_related_entries(
    entries: Iterable[VocabEntry],
    word: str,
    exclude_dataset: str = "",
) -> list[VocabEntry]:
    """Return entries sharing the same normalized headword in other datasets."""
    target = word.strip().casefold()
    if not target:
        return []
    related: list[VocabEntry] = []
    for entry in entries:
        if entry.word.strip().casefold() == target:
            if exclude_dataset and entry.dataset == exclude_dataset:
                continue
            related.append(entry)
    return related


def compute_stats(entries: Sequence[VocabEntry], dataset_name: str) -> dict[str, object]:
    """Compute summary statistics for a dataset's entries."""
    total = len(entries)
    with_phonetics = sum(1 for e in entries if e.phonetics_uk or e.phonetics_us)
    missing_phonetics = total - with_phonetics
    coverage = round((with_phonetics / total * 100.0), 2) if total else 0.0
    headword_counts = Counter(e.word.casefold() for e in entries)
    duplicate_headwords = sum(1 for c in headword_counts.values() if c > 1)
    categories = len({e.category for e in entries if e.category})
    return {
        "dataset": dataset_name,
        "total": total,
        "with_phonetics": with_phonetics,
        "missing_phonetics": missing_phonetics,
        "phonetic_coverage_pct": coverage,
        "duplicate_headwords": duplicate_headwords,
        "categories": categories,
    }


def _validate_semicolon_file(path: Path, report: ValidationReport, expect_phonetics: bool) -> None:
    report.files_checked.append(path.name)
    seen_lines: dict[str, int] = {}
    seen_words: dict[str, int] = {}

    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped == "." or stripped.startswith("#"):
                continue

            if ";" not in raw_line:
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="missing_semicolon",
                        message=f"Line is missing ';': {stripped}",
                    )
                )
                continue

            head, meaning = raw_line.split(";", 1)
            head_stripped = head.strip()
            is_section_header = bool(_SECTION_HEADER_RE.match(head_stripped))

            if meaning.startswith("  "):
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="double_space_after_semicolon",
                        message=f"Double space after ';': {stripped}",
                    )
                )

            if _DUP_PHON_IN_MEANING_RE.search(meaning):
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="duplicated_phonetics_in_meaning",
                        message=f"Phonetics leaked into meaning: {stripped}",
                    )
                )

            if not meaning.strip():
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="empty_meaning",
                        message=f"Empty meaning after ';': {stripped}",
                    )
                )

            norm_line = stripped.casefold()
            if norm_line in seen_lines:
                report.warnings.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="warning",
                        code="duplicate_line",
                        message=f"Duplicate of line {seen_lines[norm_line]}: {stripped}",
                    )
                )
            else:
                seen_lines[norm_line] = idx

            if not is_section_header:
                word, uk, _ = _parse_head_and_phonetics(head)
                w_key = word.casefold()
                if w_key in seen_words:
                    report.warnings.append(
                        ValidationIssue(
                            file=path.name,
                            line_number=idx,
                            severity="warning",
                            code="duplicate_headword",
                            message=f"Duplicate headword '{word}' (first seen at line {seen_words[w_key]})",
                        )
                    )
                else:
                    seen_words[w_key] = idx

                if expect_phonetics and not uk:
                    report.warnings.append(
                        ValidationIssue(
                            file=path.name,
                            line_number=idx,
                            severity="warning",
                            code="missing_phonetics",
                            message=f"Missing phonetics for '{word}'",
                        )
                    )


def _validate_irregverbs_file(path: Path, report: ValidationReport) -> None:
    report.files_checked.append(path.name)
    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped == "." or stripped.startswith("#"):
                continue
            if ";" not in raw_line or "\t" not in raw_line:
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="malformed_irregverb",
                        message=f"Expected tab-separated verb forms and ';': {stripped}",
                    )
                )


def _validate_tab_file(path: Path, report: ValidationReport) -> None:
    report.files_checked.append(path.name)
    seen_lines: dict[str, int] = {}
    with open(path, encoding="utf-8-sig") as f:
        for idx, raw_line in enumerate(f, 1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            cols = raw_line.rstrip("\r\n").split("\t")
            if len(cols) < 2 or not cols[0].strip() or not cols[1].strip():
                report.errors.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="error",
                        code="malformed_tab_entry",
                        message=f"Expected at least 2 non-empty tab columns: {stripped}",
                    )
                )
                continue
            norm_line = stripped.casefold()
            if norm_line in seen_lines:
                report.warnings.append(
                    ValidationIssue(
                        file=path.name,
                        line_number=idx,
                        severity="warning",
                        code="duplicate_line",
                        message=f"Duplicate of line {seen_lines[norm_line]}: {stripped}",
                    )
                )
            else:
                seen_lines[norm_line] = idx


def validate_datasets(
    base_dir: str | Path = PROJECT_ROOT,
    datasets: Sequence[str] | None = None,
) -> ValidationReport:
    """Validate formatting integrity across repository vocabulary files."""
    report = ValidationReport()
    targets = list(datasets) if datasets is not None else list(ALL_DATASETS)

    for ds in targets:
        norm = ds.strip().lower()
        if norm in SEMICOLON_DATASETS:
            for prefix, expect_phon in (("", False), ("new_", True)):
                p = resolve_data_file(f"{prefix}{norm}.txt", base_dir=base_dir)
                if p is not None and p.exists():
                    _validate_semicolon_file(p, report, expect_phonetics=expect_phon)
        elif norm.startswith("new_") and norm.removeprefix("new_") in SEMICOLON_DATASETS:
            p = resolve_data_file(f"{norm}.txt", base_dir=base_dir)
            if p is not None and p.exists():
                _validate_semicolon_file(p, report, expect_phonetics=True)
        elif norm == "irregverbs":
            p = resolve_data_file("irregverbs.txt", base_dir=base_dir)
            if p is not None and p.exists():
                _validate_irregverbs_file(p, report)
        elif norm in TAB_DATASETS:
            p = resolve_data_file(f"{norm}.txt", base_dir=base_dir)
            if p is not None and p.exists():
                _validate_tab_file(p, report)
        else:
            p = resolve_data_file(ds, base_dir=base_dir)
            if p is not None and p.exists():
                _validate_semicolon_file(
                    p, report, expect_phonetics=p.name.startswith("new_")
                )
    return report


def dedupe_entries(entries: Sequence[VocabEntry]) -> list[VocabEntry]:
    """Merge duplicate entries sharing the same normalized headword."""
    merged: dict[str, VocabEntry] = {}
    for entry in entries:
        key = entry.word.casefold()
        if key not in merged:
            merged[key] = VocabEntry(**asdict(entry))
            continue

        existing = merged[key]
        if not existing.phonetics_uk and entry.phonetics_uk:
            existing.phonetics_uk = entry.phonetics_uk
        if not existing.phonetics_us and entry.phonetics_us:
            existing.phonetics_us = entry.phonetics_us
        if entry.meaning and entry.meaning not in existing.meaning:
            existing.meaning = (
                f"{existing.meaning}; {entry.meaning}" if existing.meaning else entry.meaning
            )
        if entry.dataset and entry.dataset not in existing.dataset.split(","):
            existing.dataset = f"{existing.dataset},{entry.dataset}"
        if entry.category and entry.category not in existing.category:
            existing.category = (
                f"{existing.category}; {entry.category}"
                if existing.category
                else entry.category
            )
        if entry.extra and entry.extra not in existing.extra:
            existing.extra = (
                f"{existing.extra} | {entry.extra}" if existing.extra else entry.extra
            )
    return list(merged.values())


def export_entries(
    entries: Sequence[VocabEntry],
    output_path: str | Path,
    fmt: str,
    dedupe: bool = False,
) -> int:
    """Export vocabulary entries to `json`, `csv`, `tsv`, or `anki` format."""
    rows = dedupe_entries(entries) if dedupe else list(entries)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt_lower = fmt.lower()

    if fmt_lower == "json":
        payload = [r.to_dict() for r in rows]
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return len(rows)

    if fmt_lower in ("csv", "tsv"):
        delimiter = "," if fmt_lower == "csv" else "\t"
        fieldnames = [
            "word",
            "phonetics_uk",
            "phonetics_us",
            "meaning",
            "dataset",
            "category",
            "extra",
        ]
        with open(out, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
            writer.writeheader()
            for r in rows:
                writer.writerow(
                    {
                        "word": r.word,
                        "phonetics_uk": r.phonetics_uk,
                        "phonetics_us": r.phonetics_us,
                        "meaning": r.meaning,
                        "dataset": r.dataset,
                        "category": r.category,
                        "extra": r.extra,
                    }
                )
        return len(rows)

    if fmt_lower == "anki":
        with open(out, "w", encoding="utf-8", newline="") as f:
            for r in rows:
                front = r.word
                if r.phonetics:
                    front += f"<br><small>{r.phonetics}</small>"
                if r.extra:
                    front += f"<br><small>{r.extra}</small>"
                back = r.meaning
                tags = " ".join(
                    re.sub(r"\s+", "_", t.strip())
                    for t in (r.dataset, r.category)
                    if t.strip()
                )
                f.write(f"{front}\t{back}\t{tags}\n")
        return len(rows)

    raise ValueError(f"Unsupported export format: {fmt}")


def backfill_phonetics(
    target_file: str | Path,
    output_file: str | Path | None = None,
    dry_run: bool = False,
    index_dir: str | Path | None = None,
) -> dict[str, int]:
    """Offline backfill of missing phonetics using existing `new_*.txt` files."""
    target = resolve_data_file(target_file) or Path(target_file)
    out = Path(output_file) if output_file is not None else target
    search_dir = Path(index_dir) if index_dir is not None else target.parent

    local_index = phon_mod.build_local_phonetic_index(search_dir)

    with open(target, encoding="utf-8-sig") as f:
        lines = f.readlines()

    updated = 0
    already_present = 0
    still_missing = 0
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if (
            not stripped
            or stripped == "."
            or stripped.startswith("#")
            or ";" not in line
            or _SECTION_HEADER_RE.match(line.split(";", 1)[0].strip())
        ):
            new_lines.append(line)
            continue

        head, _ = line.split(";", 1)
        if "/" in head:
            already_present += 1
            new_lines.append(line)
            continue

        key = head.strip().lower()
        if key in local_index:
            new_lines.append(line.replace(";", local_index[key], 1))
            updated += 1
        else:
            new_lines.append(line)
            still_missing += 1

    if not dry_run:
        with open(out, "w", encoding="utf-8-sig") as f:
            f.writelines(new_lines)

    return {
        "updated": updated,
        "already_present": already_present,
        "still_missing": still_missing,
    }
