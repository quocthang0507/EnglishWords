"""Path configuration and dataset file resolution for EnglishWords."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PHONETICS_DIR = DATA_DIR / "phonetics"
ENRICHED_DIR = DATA_DIR / "enriched"
DEFAULT_USER_STATE_PATH = Path.home() / ".english_words_state.json"

SEMICOLON_DATASETS = ("essential3000", "ielts", "toefl", "toeic")
TAB_DATASETS = ("en-vi", "vi-en")
WORDLIST_DATASET = "words_en"
DEFAULT_INDEX_DB_NAME = ".vocab_index.db"
ALL_DATASETS = (*SEMICOLON_DATASETS, "irregverbs", *TAB_DATASETS)

DATASET_DISPLAY_NAMES = {
    "essential3000": "Essential 3000",
    "ielts": "IELTS",
    "toefl": "TOEFL",
    "toeic": "TOEIC",
    "irregverbs": "Động từ BQT",
    "en-vi": "Anh–Việt",
    "vi-en": "Việt–Anh",
    "words_en": "Kho 85k từ Anh",
}


def resolve_data_file(
    filename: str | Path,
    base_dir: str | Path | None = None,
) -> Path | None:
    """Resolve a dataset filename across flat directories and the `data/` layout.

    Checks in order:
    1. Direct path if `filename` exists as given.
    2. `base_dir / filename`, `base_dir / data / filename`,
       `base_dir / data / phonetics / filename`, `base_dir / data / raw / filename`.
    3. Package defaults (`DATA_DIR`, `PHONETICS_DIR`, `RAW_DIR`) when `base_dir` is None
       or points to `PROJECT_ROOT`.
    """
    direct = Path(filename)
    if direct.is_absolute() or direct.exists():
        return direct if direct.exists() else None

    name = direct.name
    candidates: list[Path] = []
    if base_dir is not None:
        base = Path(base_dir)
        candidates.extend(
            [
                base / direct,
                base / name,
                base / "data" / name,
                base / "data" / "phonetics" / name,
                base / "data" / "raw" / name,
            ]
        )
    if base_dir is None or Path(base_dir).resolve() == PROJECT_ROOT:
        candidates.extend(
            [
                DATA_DIR / name,
                PHONETICS_DIR / name,
                RAW_DIR / name,
                PROJECT_ROOT / name,
            ]
        )

    for cand in candidates:
        if cand.exists():
            return cand
    return None
