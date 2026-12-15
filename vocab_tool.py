"""Backward-compatible CLI entry point and re-exports for `english_words`."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from english_words.cli import build_arg_parser, main  # noqa: E402
from english_words.config import ALL_DATASETS, SEMICOLON_DATASETS, TAB_DATASETS  # noqa: E402
from english_words.models import (  # noqa: E402
    QuizQuestion,
    ValidationIssue,
    ValidationReport,
    VocabEntry,
)
from english_words.quiz import generate_quiz_questions, run_quiz  # noqa: E402
from english_words.repository import (  # noqa: E402
    backfill_phonetics,
    compute_stats,
    dedupe_entries,
    export_entries,
    find_related_entries,
    load_all_datasets,
    load_dataset,
    parse_irregverbs_file,
    parse_semicolon_file,
    parse_tab_file,
    resolve_dataset_path,
    search_entries,
    validate_datasets,
)

__all__ = [
    "ALL_DATASETS",
    "SEMICOLON_DATASETS",
    "TAB_DATASETS",
    "QuizQuestion",
    "ValidationIssue",
    "ValidationReport",
    "VocabEntry",
    "backfill_phonetics",
    "build_arg_parser",
    "compute_stats",
    "dedupe_entries",
    "export_entries",
    "find_related_entries",
    "generate_quiz_questions",
    "load_all_datasets",
    "load_dataset",
    "main",
    "parse_irregverbs_file",
    "parse_semicolon_file",
    "parse_tab_file",
    "resolve_dataset_path",
    "run_quiz",
    "search_entries",
    "validate_datasets",
]

if __name__ == "__main__":
    sys.exit(main())
