"""CLI utility for searching, validating, analyzing, exporting, and quizzing EnglishWords datasets.

Uses Python's standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

import GetPhonetics

SEMICOLON_DATASETS = ("essential3000", "ielts", "toefl", "toeic")
TAB_DATASETS = ("en-vi", "vi-en")
ALL_DATASETS = (*SEMICOLON_DATASETS, "irregverbs", *TAB_DATASETS)

_SECTION_HEADER_RE = re.compile(r"^\d+\.\s*(.+)$")
_PHON_HEAD_RE = re.compile(r"^(.+?)\s+(/[^/\n]+/)(?:,\s*(/[^/\n]+/))?$")
_DUP_PHON_IN_MEANING_RE = re.compile(r"/[^/\n]+/,\s*/[^/\n]+/|\s/[^/\n]+/;")


@dataclass
class VocabEntry:
    """Normalized vocabulary entry across all repository file formats."""

    word: str
    phonetics_uk: str = ""
    phonetics_us: str = ""
    meaning: str = ""
    dataset: str = ""
    category: str = ""
    extra: str = ""
    line_number: int = 0

    @property
    def phonetics(self) -> str:
        parts = [p for p in (self.phonetics_uk, self.phonetics_us) if p]
        return ", ".join(parts)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ValidationIssue:
    file: str
    line_number: int
    severity: str  # "error" | "warning"
    code: str
    message: str


@dataclass
class ValidationReport:
    files_checked: list[str] = field(default_factory=list)
    errors: list[ValidationIssue] = field(default_factory=list)
    warnings: list[ValidationIssue] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return len(self.errors) == 0


@dataclass
class QuizQuestion:
    entry: VocabEntry
    prompt: str
    hint: str
    answer: str
    choices: list[str] = field(default_factory=list)


def resolve_dataset_path(
    dataset: str,
    base_dir: str | Path = ".",
    raw: bool = False,
) -> tuple[str, Path]:
    """Resolve a dataset name or file path to `(canonical_name, Path)`."""
    base = Path(base_dir)
    candidate = Path(dataset)
    if candidate.suffix == ".txt" or candidate.exists():
        path = candidate if candidate.exists() else base / candidate
        name = path.stem.removeprefix("new_")
        return name, path

    norm = dataset.strip().lower()
    if norm in SEMICOLON_DATASETS:
        preferred = base / (f"{norm}.txt" if raw else f"new_{norm}.txt")
        fallback = base / f"{norm}.txt"
        return norm, preferred if preferred.exists() else fallback

    if norm.startswith("new_") and norm.removeprefix("new_") in SEMICOLON_DATASETS:
        return norm.removeprefix("new_"), base / f"{norm}.txt"

    if norm == "irregverbs":
        return "irregverbs", base / "irregverbs.txt"

    if norm in TAB_DATASETS:
        return norm, base / f"{norm}.txt"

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


def parse_semicolon_file(path: str | Path, dataset_name: str = "") -> list[VocabEntry]:
    """Parse semicolon-delimited vocabulary files (raw or `new_*` with phonetics)."""
    file_path = Path(path)
    name = dataset_name or file_path.stem.removeprefix("new_")
    entries: list[VocabEntry] = []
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
            sec_match = _SECTION_HEADER_RE.match(head_stripped)
            if sec_match:
                current_category = head_stripped
                continue

            word, uk, us = _parse_head_and_phonetics(head)
            entries.append(
                VocabEntry(
                    word=word,
                    phonetics_uk=uk,
                    phonetics_us=us,
                    meaning=meaning.strip(),
                    dataset=name,
                    category=current_category,
                    line_number=idx,
                )
            )
    return entries


def parse_irregverbs_file(
    path: str | Path, dataset_name: str = "irregverbs"
) -> list[VocabEntry]:
    """Parse `irregverbs.txt` (`base \\t past \\t pp ; meaning`)."""
    entries: list[VocabEntry] = []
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
            word = forms[0]
            extra = " | ".join(forms[1:])
            entries.append(
                VocabEntry(
                    word=word,
                    meaning=meaning.strip(),
                    dataset=dataset_name,
                    extra=extra,
                    line_number=idx,
                )
            )
    return entries


def parse_tab_file(path: str | Path, dataset_name: str) -> list[VocabEntry]:
    """Parse tab-delimited bilingual dictionary files (`en-vi.txt`, `vi-en.txt`)."""
    entries: list[VocabEntry] = []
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
            entries.append(
                VocabEntry(
                    word=word,
                    meaning=meaning,
                    dataset=dataset_name,
                    category=category,
                    line_number=idx,
                )
            )
    return entries


def load_dataset(
    dataset: str,
    base_dir: str | Path = ".",
    raw: bool = False,
) -> list[VocabEntry]:
    """Load a single dataset into a list of `VocabEntry` objects."""
    name, path = resolve_dataset_path(dataset, base_dir=base_dir, raw=raw)
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    if name == "irregverbs":
        return parse_irregverbs_file(path, dataset_name=name)
    if name in TAB_DATASETS:
        return parse_tab_file(path, dataset_name=name)
    return parse_semicolon_file(path, dataset_name=name)


def load_all_datasets(
    base_dir: str | Path = ".",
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
    base_dir: str | Path = ".",
    datasets: Sequence[str] | None = None,
) -> ValidationReport:
    """Validate formatting integrity across repository vocabulary files."""
    base = Path(base_dir)
    report = ValidationReport()
    targets = list(datasets) if datasets is not None else list(ALL_DATASETS)

    for ds in targets:
        norm = ds.strip().lower()
        if norm in SEMICOLON_DATASETS:
            for prefix, expect_phon in (("", False), ("new_", True)):
                p = base / f"{prefix}{norm}.txt"
                if p.exists():
                    _validate_semicolon_file(p, report, expect_phonetics=expect_phon)
        elif norm.startswith("new_") and norm.removeprefix("new_") in SEMICOLON_DATASETS:
            p = base / f"{norm}.txt"
            if p.exists():
                _validate_semicolon_file(p, report, expect_phonetics=True)
        elif norm == "irregverbs":
            p = base / "irregverbs.txt"
            if p.exists():
                _validate_irregverbs_file(p, report)
        elif norm in TAB_DATASETS:
            p = base / f"{norm}.txt"
            if p.exists():
                _validate_tab_file(p, report)
        else:
            p = Path(ds) if Path(ds).exists() else base / ds
            if p.exists():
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


def generate_quiz_questions(
    entries: Sequence[VocabEntry],
    count: int = 10,
    mode: str = "mc",
    direction: str = "en-vi",
    seed: int | None = None,
) -> list[QuizQuestion]:
    """Generate quiz questions without side effects (unit-testable)."""
    valid = [e for e in entries if e.word.strip() and e.meaning.strip()]
    if not valid:
        return []

    rng = random.Random(seed)
    sample_size = min(max(1, count), len(valid))
    selected = rng.sample(valid, sample_size)

    def _prompt_and_answer(entry: VocabEntry) -> tuple[str, str, str]:
        if direction == "vi-en":
            return entry.meaning, entry.phonetics, entry.word
        hint = " | ".join(p for p in (entry.phonetics, entry.extra) if p)
        return entry.word, hint, entry.meaning

    all_answers = list(
        dict.fromkeys(_prompt_and_answer(e)[2] for e in valid if _prompt_and_answer(e)[2])
    )
    questions: list[QuizQuestion] = []

    for entry in selected:
        prompt, hint, answer = _prompt_and_answer(entry)
        choices: list[str] = []
        if mode == "mc":
            distractor_pool = [a for a in all_answers if a != answer]
            k = min(3, len(distractor_pool))
            choices = [answer, *rng.sample(distractor_pool, k)]
            rng.shuffle(choices)
        questions.append(
            QuizQuestion(
                entry=entry,
                prompt=prompt,
                hint=hint,
                answer=answer,
                choices=choices,
            )
        )
    return questions


def run_quiz(
    entries: Sequence[VocabEntry],
    count: int = 10,
    mode: str = "mc",
    direction: str = "en-vi",
    seed: int | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> tuple[int, int]:
    """Run an interactive vocabulary quiz in the terminal."""
    questions = generate_quiz_questions(
        entries, count=count, mode=mode, direction=direction, seed=seed
    )
    if not questions:
        output_fn("No valid entries available for quiz.")
        return 0, 0

    score = 0
    missed: list[QuizQuestion] = []

    for idx, q in enumerate(questions, 1):
        output_fn(f"\n[{idx}/{len(questions)}] {q.prompt}" + (f" ({q.hint})" if q.hint else ""))
        if mode == "mc":
            for opt_idx, choice in enumerate(q.choices, 1):
                output_fn(f"  {opt_idx}. {choice}")
            raw = input_fn("Your choice (1-4): ").strip()
            correct = False
            if raw.isdigit():
                pos = int(raw) - 1
                if 0 <= pos < len(q.choices) and q.choices[pos] == q.answer:
                    correct = True
            if correct:
                score += 1
                output_fn("Correct!")
            else:
                missed.append(q)
                output_fn(f"Incorrect. Answer: {q.answer}")
        elif mode == "flashcard":
            input_fn("Press Enter to reveal answer...")
            output_fn(f"Answer: {q.answer}")
            resp = input_fn("Did you know it? [y/N]: ").strip().lower()
            if resp in ("y", "yes"):
                score += 1
            else:
                missed.append(q)
        elif mode == "typing":
            typed = input_fn("Type answer: ").strip().casefold()
            acceptable = {part.strip().casefold() for part in re.split(r"[;,]", q.answer) if part.strip()}
            acceptable.add(q.answer.strip().casefold())
            if typed in acceptable:
                score += 1
                output_fn("Correct!")
            else:
                missed.append(q)
                output_fn(f"Incorrect. Answer: {q.answer}")
        else:
            raise ValueError(f"Unsupported quiz mode: {mode}")

    total = len(questions)
    pct = round(score / total * 100.0, 1)
    output_fn(f"\nScore: {score}/{total} ({pct}%)")
    if missed:
        output_fn("Missed words:")
        for q in missed:
            output_fn(f"  - {q.entry.word} {q.entry.phonetics}: {q.entry.meaning}")
    return score, total


def backfill_phonetics(
    target_file: str | Path,
    output_file: str | Path | None = None,
    dry_run: bool = False,
    index_dir: str | Path | None = None,
) -> dict[str, int]:
    """Offline backfill of missing phonetics using existing `new_*.txt` files."""
    target = Path(target_file)
    out = Path(output_file) if output_file is not None else target
    search_dir = Path(index_dir) if index_dir is not None else target.parent

    local_index = GetPhonetics.build_local_phonetic_index(search_dir)
    if not local_index and search_dir != Path("."):
        local_index = GetPhonetics.build_local_phonetic_index(".")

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


def _cmd_search(args: argparse.Namespace) -> int:
    datasets = [args.dataset] if args.dataset and args.dataset != "all" else None
    entries = load_all_datasets(base_dir=args.dir, datasets=datasets, raw=args.raw)
    matches = search_entries(
        entries,
        args.query,
        exact=args.exact,
        regex=args.regex,
        limit=args.limit,
    )
    if not matches:
        print("No matching entries found.")
        return 0

    for entry in matches:
        phon = f" {entry.phonetics}" if entry.phonetics else ""
        extra = f" [{entry.extra}]" if entry.extra else ""
        cat = f" ({entry.category})" if entry.category else ""
        print(f"[{entry.dataset}]{cat} {entry.word}{phon}{extra} ; {entry.meaning}")
    print(f"\nFound {len(matches)} result(s).")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    datasets = [args.dataset] if args.dataset and args.dataset != "all" else list(ALL_DATASETS)
    rows: list[dict[str, object]] = []
    for ds in datasets:
        try:
            entries = load_dataset(ds, base_dir=args.dir, raw=args.raw)
        except FileNotFoundError:
            continue
        rows.append(compute_stats(entries, ds))

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    header = f"{'Dataset':<15} {'Total':>7} {'Phonetics':>10} {'Missing':>8} {'Cov%':>7} {'Dups':>6} {'Cats':>6}"
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['dataset']:<15} {r['total']:>7} {r['with_phonetics']:>10} "
            f"{r['missing_phonetics']:>8} {r['phonetic_coverage_pct']:>6.1f}% "
            f"{r['duplicate_headwords']:>6} {r['categories']:>6}"
        )
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    datasets = [args.dataset] if args.dataset and args.dataset != "all" else None
    report = validate_datasets(base_dir=args.dir, datasets=datasets)
    print(f"Checked {len(report.files_checked)} file(s): {', '.join(report.files_checked)}")
    print(f"Errors: {len(report.errors)} | Warnings: {len(report.warnings)}")

    for issue in report.errors:
        print(f"  [ERROR] {issue.file}:{issue.line_number} ({issue.code}): {issue.message}")
    if args.verbose:
        for issue in report.warnings:
            print(f"  [WARN]  {issue.file}:{issue.line_number} ({issue.code}): {issue.message}")
    elif report.warnings:
        counts = Counter(w.code for w in report.warnings)
        summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        print(f"Warning breakdown (use -v to list): {summary}")

    return 0 if report.is_clean else 1


def _cmd_export(args: argparse.Namespace) -> int:
    datasets = None if args.dataset == "all" else [args.dataset]
    entries = load_all_datasets(base_dir=args.dir, datasets=datasets, raw=args.raw)
    written = export_entries(entries, args.output, args.format, dedupe=args.dedupe)
    print(f"Exported {written} entries to {args.output} ({args.format}).")
    return 0


def _cmd_quiz(args: argparse.Namespace) -> int:
    datasets = None if args.dataset == "all" else [args.dataset]
    entries = load_all_datasets(base_dir=args.dir, datasets=datasets, raw=args.raw)
    run_quiz(
        entries,
        count=args.count,
        mode=args.mode,
        direction=args.direction,
        seed=args.seed,
    )
    return 0


def _cmd_backfill(args: argparse.Namespace) -> int:
    stats = backfill_phonetics(
        args.target_file,
        output_file=args.output,
        dry_run=args.dry_run,
        index_dir=args.dir,
    )
    mode_tag = " (dry-run)" if args.dry_run else ""
    print(
        f"Backfill complete{mode_tag}: updated={stats['updated']}, "
        f"already_present={stats['already_present']}, still_missing={stats['still_missing']}"
    )
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Vocabulary CLI tool for EnglishWords datasets."
    )
    parser.add_argument(
        "--dir",
        default=".",
        help="Repository directory containing vocabulary files (default: current directory)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # search
    p_search = sub.add_parser("search", help="Search words and Vietnamese meanings")
    p_search.add_argument("query", help="Search keyword or pattern")
    p_search.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_search.add_argument("--exact", action="store_true", help="Exact match")
    p_search.add_argument("--regex", action="store_true", help="Treat query as regex")
    p_search.add_argument("--limit", type=int, default=25, help="Max results (default: 25)")
    p_search.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_search.set_defaults(func=_cmd_search)

    # stats
    p_stats = sub.add_parser("stats", help="Show dataset statistics")
    p_stats.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_stats.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_stats.add_argument("--json", action="store_true", help="Output JSON")
    p_stats.set_defaults(func=_cmd_stats)

    # validate
    p_val = sub.add_parser("validate", help="Validate formatting and data quality")
    p_val.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_val.add_argument("-v", "--verbose", action="store_true", help="Show all warnings")
    p_val.set_defaults(func=_cmd_validate)

    # export
    p_exp = sub.add_parser("export", help="Export datasets to JSON, CSV, TSV, or Anki")
    p_exp.add_argument("--dataset", required=True, help="Dataset name or 'all'")
    p_exp.add_argument(
        "--format", required=True, choices=["json", "csv", "tsv", "anki"], help="Output format"
    )
    p_exp.add_argument("-o", "--output", required=True, help="Output file path")
    p_exp.add_argument("--dedupe", action="store_true", help="Merge duplicate headwords")
    p_exp.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_exp.set_defaults(func=_cmd_export)

    # quiz
    p_quiz = sub.add_parser("quiz", help="Interactive terminal vocabulary quiz")
    p_quiz.add_argument("--dataset", default="essential3000", help="Dataset name or 'all'")
    p_quiz.add_argument("-n", "--count", type=int, default=10, help="Number of questions")
    p_quiz.add_argument(
        "--mode", choices=["mc", "flashcard", "typing"], default="mc", help="Quiz mode"
    )
    p_quiz.add_argument(
        "--direction",
        choices=["en-vi", "vi-en"],
        default="en-vi",
        help="Prompt direction",
    )
    p_quiz.add_argument("--seed", type=int, default=None, help="Random seed")
    p_quiz.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_quiz.set_defaults(func=_cmd_quiz)

    # backfill-phonetics
    p_bf = sub.add_parser(
        "backfill-phonetics",
        help="Offline backfill of missing phonetics using local new_*.txt files",
    )
    p_bf.add_argument("target_file", help="Target vocabulary file to backfill")
    p_bf.add_argument("-o", "--output", help="Output file path (default: overwrite target)")
    p_bf.add_argument("--dry-run", action="store_true", help="Report counts without writing")
    p_bf.set_defaults(func=_cmd_backfill)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
