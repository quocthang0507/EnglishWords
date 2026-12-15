"""Dataclasses shared across repository parsing, validation, and quiz modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class OxfordSense:
    """Single sense/definition and examples extracted from Oxford Learner's Dictionaries."""

    num: int
    definition: str
    examples: list[str] = field(default_factory=list)
    labels: str = ""
    cefr: str = ""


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
    pos: str = ""
    cefr: str = ""
    inflections: str = ""
    audio_uk: str = ""
    audio_us: str = ""
    senses: list[dict[str, object]] = field(default_factory=list)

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
