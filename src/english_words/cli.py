"""Unified CLI entry point for EnglishWords."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from typing import Sequence

from . import oxford as oxford_mod
from . import phonetics as phon_mod
from .config import ALL_DATASETS, PROJECT_ROOT, SEMICOLON_DATASETS, WORDLIST_DATASET
from .index import VocabIndex
from .learning import LearningStore
from .quiz import run_quiz
from .repository import (
    backfill_phonetics,
    compute_stats,
    export_entries,
    load_all_datasets,
    load_dataset,
    resolve_dataset_path,
    search_entries,
    validate_datasets,
)


def _cmd_search(args: argparse.Namespace) -> int:
    if args.regex or args.raw:
        datasets = [args.dataset] if args.dataset and args.dataset != "all" else None
        entries = load_all_datasets(base_dir=args.dir, datasets=datasets, raw=args.raw)
        matches = search_entries(
            entries,
            args.query,
            exact=args.exact,
            regex=args.regex,
            limit=args.limit,
        )
        total = len(matches)
    else:
        with VocabIndex(base_dir=args.dir) as index:
            index.ensure_fresh()
            ds_arg = None if args.dataset in ("all", "all_bilingual") else args.dataset
            exclude = (WORDLIST_DATASET,) if args.dataset == "all" else None
            matches, total = index.search(
                query=args.query,
                dataset=ds_arg,
                exclude_datasets=exclude,
                exact=args.exact,
                limit=args.limit,
                offset=0,
            )

    if not matches:
        print("No matching entries found.")
        return 0

    for entry in matches:
        phon = f" {entry.phonetics}" if entry.phonetics else ""
        extra = f" [{entry.extra}]" if entry.extra else ""
        cat = f" ({entry.category})" if entry.category else ""
        print(f"[{entry.dataset}]{cat} {entry.word}{phon}{extra} ; {entry.meaning}")
    print(f"\nShowing {len(matches)} of {total:,} result(s).")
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

    header = (
        f"{'Dataset':<15} {'Total':>7} {'Phonetics':>10} {'Missing':>8} "
        f"{'Cov%':>7} {'Dups':>6} {'Cats':>6}"
    )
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


def _cmd_gui(args: argparse.Namespace) -> int:
    from .gui.app import launch_app

    launch_app(base_dir=args.dir)
    return 0


def _cmd_phonetics(args: argparse.Namespace) -> int:
    return phon_mod.main(args.phonetics_args)


def _cmd_rebuild_index(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    with VocabIndex(base_dir=args.dir) as index:
        rebuilt = index.ensure_fresh(force=True)
        total = index.total_count()
        db_path = index.db_path
    elapsed = time.perf_counter() - t0
    print(
        f"Index rebuilt in {elapsed:.2f}s: {total:,} entries across "
        f"{len(rebuilt)} dataset(s) -> {db_path}"
    )
    return 0


def _parse_limit(value: str | None) -> int | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if cleaned in ("", "0", "all", "full"):
        return None
    try:
        parsed = int(cleaned)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid limit {value!r}: expected positive integer, 'full', or '0'"
        ) from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("--limit must be >= 0 (use 'full' or '0' for unlimited)")
    return parsed


def _resolve_enrich_datasets(dataset_arg: str, base_dir: str) -> list[str]:
    norm = dataset_arg.strip().lower()
    if norm == "all":
        candidates = [*SEMICOLON_DATASETS, "irregverbs"]
    elif norm == "all_with_85k":
        candidates = [*SEMICOLON_DATASETS, "irregverbs", WORDLIST_DATASET]
    else:
        return [dataset_arg]

    present: list[str] = []
    for ds in candidates:
        try:
            _, path = resolve_dataset_path(ds, base_dir=base_dir)
        except FileNotFoundError:
            continue
        if path.exists():
            present.append(ds)
    return present


def _cmd_enrich(args: argparse.Namespace) -> int:
    targets = _resolve_enrich_datasets(args.dataset, args.dir)
    if not targets:
        print("No matching datasets found to enrich.")
        return 1

    totals = {"processed": 0, "enriched": 0, "not_found": 0, "errors": 0, "skipped_existing": 0}
    interrupted = False

    try:
        for ds in targets:
            if len(targets) > 1:
                print(f"\n=== Enriching {ds} ===", flush=True)

            def _progress(idx: int, word: str, status: str, ds_name: str = ds) -> None:
                prefix = f"[{ds_name}:{idx}]" if len(targets) > 1 else f"[{idx}]"
                print(f"{prefix} {word}: {status}", flush=True)

            stats = oxford_mod.enrich_dataset_file(
                dataset=ds,
                base_dir=args.dir,
                output_path=args.output if len(targets) == 1 else None,
                limit=args.limit,
                delay=args.delay,
                resume=not args.no_resume,
                on_progress=_progress,
            )
            for k in totals:
                totals[k] += int(stats.get(k, 0))
    except KeyboardInterrupt:
        interrupted = True
        print("\nInterrupted by user; saving progress and updating index...", flush=True)
    finally:
        with VocabIndex(base_dir=args.dir) as index:
            index.ensure_fresh()

    print(
        f"Enrich complete: processed={totals['processed']}, "
        f"enriched={totals['enriched']}, not_found={totals['not_found']}, "
        f"errors={totals['errors']}, skipped_existing={totals['skipped_existing']}"
    )
    return 130 if interrupted else 0


def _cmd_srs(args: argparse.Namespace) -> int:
    store = LearningStore()
    if args.stats or not args.review:
        s = store.summary()
        print(
            f"SRS Summary | Streak: {s['streak_days']}d (best {s['longest_streak']}d) | "
            f"Today: {s['reviewed_today']}/{s['daily_goal']} | Due: {s['due_today']}"
        )
        print(
            f"Cards: total={s['total_tracked']} (mastered={s['mastered']}, "
            f"review={s['review']}, learning={s['learning']}) | Accuracy: {s['accuracy_pct']}%"
        )
        if not args.review:
            return 0

    with VocabIndex(base_dir=args.dir) as index:
        index.ensure_fresh()
        due = store.get_due_cards(limit=args.count)
        if not due:
            sampled = index.sample_entries(dataset=args.dataset, limit=args.count * 3)
            for entry in sampled:
                if not store.is_enrolled(entry.word):
                    due.append(store.enroll(entry.word, dataset=entry.dataset))
                if len(due) >= args.count:
                    break
        if not due:
            print("No cards available for SRS review.")
            return 0
        by_word = index.get_by_words([c.word for c in due])

    grade_map = {"1": 1, "2": 3, "3": 4, "4": 5}
    for idx, card in enumerate(due, 1):
        entry = by_word.get(card.word.casefold())
        phon = f" {entry.phonetics}" if entry and entry.phonetics else ""
        print(f"\n[{idx}/{len(due)}] {card.word}{phon}")
        input("Press Enter to reveal meaning...")
        print(f"Meaning: {entry.meaning if entry else '(N/A)'}")
        choice = input("Rate [1=Again, 2=Hard, 3=Good, 4=Easy] (default 3): ").strip()
        q = grade_map.get(choice, 4)
        updated = store.record_review(card.word, q, dataset=card.dataset)
        print(f"Scheduled in {updated.interval_days} day(s) (due {updated.due_date}).")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Vocabulary CLI & GUI tool for EnglishWords datasets."
    )
    parser.add_argument(
        "--dir",
        default=str(PROJECT_ROOT),
        help="Project directory containing data/ or vocabulary files",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gui = sub.add_parser("gui", help="Launch the desktop dictionary GUI app")
    p_gui.set_defaults(func=_cmd_gui)

    p_search = sub.add_parser("search", help="Search words and Vietnamese meanings")
    p_search.add_argument("query", help="Search keyword or pattern")
    p_search.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_search.add_argument("--exact", action="store_true", help="Exact match")
    p_search.add_argument("--regex", action="store_true", help="Treat query as regex")
    p_search.add_argument("--limit", type=int, default=25, help="Max results (default: 25)")
    p_search.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_search.set_defaults(func=_cmd_search)

    p_stats = sub.add_parser("stats", help="Show dataset statistics")
    p_stats.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_stats.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_stats.add_argument("--json", action="store_true", help="Output JSON")
    p_stats.set_defaults(func=_cmd_stats)

    p_val = sub.add_parser("validate", help="Validate formatting and data quality")
    p_val.add_argument("--dataset", default="all", help="Dataset name or 'all'")
    p_val.add_argument("-v", "--verbose", action="store_true", help="Show all warnings")
    p_val.set_defaults(func=_cmd_validate)

    p_exp = sub.add_parser("export", help="Export datasets to JSON, CSV, TSV, or Anki")
    p_exp.add_argument("--dataset", required=True, help="Dataset name or 'all'")
    p_exp.add_argument(
        "--format", required=True, choices=["json", "csv", "tsv", "anki"], help="Output format"
    )
    p_exp.add_argument("-o", "--output", required=True, help="Output file path")
    p_exp.add_argument("--dedupe", action="store_true", help="Merge duplicate headwords")
    p_exp.add_argument("--raw", action="store_true", help="Use raw files without phonetics")
    p_exp.set_defaults(func=_cmd_export)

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

    p_bf = sub.add_parser(
        "backfill-phonetics",
        help="Offline backfill of missing phonetics using local new_*.txt files",
    )
    p_bf.add_argument("target_file", help="Target vocabulary file to backfill")
    p_bf.add_argument("-o", "--output", help="Output file path (default: overwrite target)")
    p_bf.add_argument("--dry-run", action="store_true", help="Report counts without writing")
    p_bf.set_defaults(func=_cmd_backfill)

    p_ph = sub.add_parser("phonetics", help="Run IPA phonetics fetcher")
    p_ph.add_argument("phonetics_args", nargs=argparse.REMAINDER)
    p_ph.set_defaults(func=_cmd_phonetics)

    p_idx = sub.add_parser(
        "rebuild-index",
        help="Rebuild the disk-backed SQLite FTS5 search index",
    )
    p_idx.set_defaults(func=_cmd_rebuild_index)

    p_enr = sub.add_parser(
        "enrich",
        help="Fetch full Oxford definitions & examples word-by-word into data/enriched/",
    )
    p_enr.add_argument(
        "--dataset",
        required=True,
        help="Dataset name, 'all' (essential3000/ielts/toefl/toeic/irregverbs), 'all_with_85k', or .txt path",
    )
    p_enr.add_argument("-o", "--output", help="Output JSONL path (single dataset only)")
    p_enr.add_argument(
        "--limit",
        type=_parse_limit,
        default=None,
        help="Max new words per dataset ('full' or '0' for unlimited)",
    )
    p_enr.add_argument("--delay", type=float, default=0.25, help="Delay between requests (default: 0.25s)")
    p_enr.add_argument("--no-resume", action="store_true", help="Overwrite instead of resuming")
    p_enr.set_defaults(func=_cmd_enrich)

    p_srs = sub.add_parser("srs", help="Spaced Repetition (SM-2) learning stats and review")
    p_srs.add_argument("--stats", action="store_true", help="Show SRS progress & streak")
    p_srs.add_argument("--review", action="store_true", help="Start interactive SM-2 review")
    p_srs.add_argument("--dataset", default="essential3000", help="Dataset for new cards")
    p_srs.add_argument("-n", "--count", type=int, default=10, help="Max cards to review")
    p_srs.set_defaults(func=_cmd_srs)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))
