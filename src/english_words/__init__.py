"""EnglishWords package: vocabulary datasets, CLI tools, phonetics, and GUI dictionary."""

from __future__ import annotations

__version__ = "2.0.0"

from .models import QuizQuestion, ValidationIssue, ValidationReport, VocabEntry

__all__ = [
    "__version__",
    "VocabEntry",
    "ValidationIssue",
    "ValidationReport",
    "QuizQuestion",
]
