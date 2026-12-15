"""Disk-backed SQLite + FTS5 + B-Tree vocabulary index with streaming ingestion."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Iterable, Sequence

from .config import (
    ALL_DATASETS,
    DEFAULT_INDEX_DB_NAME,
    PROJECT_ROOT,
    WORDLIST_DATASET,
)
from .models import VocabEntry
from .repository import iter_dataset, iter_enriched_file, resolve_dataset_path

BATCH_SIZE = 2000
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA cache_size = -16000;

CREATE TABLE IF NOT EXISTS meta_files (
    dataset TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    word TEXT NOT NULL,
    word_lower TEXT NOT NULL,
    word_fold TEXT NOT NULL,
    phonetics_uk TEXT NOT NULL,
    phonetics_us TEXT NOT NULL,
    meaning TEXT NOT NULL,
    meaning_fold TEXT NOT NULL,
    dataset TEXT NOT NULL,
    category TEXT NOT NULL,
    extra TEXT NOT NULL,
    extra_fold TEXT NOT NULL,
    line_number INTEGER NOT NULL,
    pos TEXT NOT NULL DEFAULT '',
    cefr TEXT NOT NULL DEFAULT '',
    inflections TEXT NOT NULL DEFAULT '',
    audio_uk TEXT NOT NULL DEFAULT '',
    audio_us TEXT NOT NULL DEFAULT '',
    senses_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_entries_word_lower
    ON entries(word_lower);

CREATE INDEX IF NOT EXISTS idx_entries_dataset_word
    ON entries(dataset, word_lower);

CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
    word_fold,
    meaning_fold,
    extra_fold,
    content='entries',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS entries_trigram USING fts5(
    word,
    meaning,
    content='entries',
    content_rowid='id',
    tokenize='trigram'
);
"""


def _default_db_path(base_dir: Path) -> Path:
    data_dir = base_dir / "data"
    if data_dir.is_dir():
        return data_dir / DEFAULT_INDEX_DB_NAME
    return base_dir / DEFAULT_INDEX_DB_NAME


def _fold_vi(text: str) -> str:
    """Fold Unicode text to accent-insensitive lowercase (including Vietnamese đ/Đ -> d)."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).casefold()


def _fts_prefix_query(query: str) -> str:
    """Build a safe FTS5 prefix query from folded Unicode word tokens."""
    tokens = _TOKEN_RE.findall(_fold_vi(query.strip()))
    if not tokens:
        return ""
    escaped = [tok.replace('"', '""') for tok in tokens]
    return " ".join(f'"{tok}"*' for tok in escaped)


def _fts_trigram_query(query: str) -> str:
    """Build a safe FTS5 trigram substring query for 3+ char queries."""
    cleaned = query.strip()
    if len(cleaned) < 3:
        return ""
    return '"' + cleaned.replace('"', '""') + '"'


def _prefix_bounds(prefix_lower: str) -> tuple[str, str]:
    """Return `[lower, upper)` bounds for an indexed UTF-8 prefix range scan."""
    if not prefix_lower:
        return "", "\uffff"
    upper = prefix_lower[:-1] + chr(ord(prefix_lower[-1]) + 1)
    return prefix_lower, upper


def _row_to_entry(row: sqlite3.Row) -> VocabEntry:
    senses_raw = row["senses_json"]
    try:
        senses = json.loads(senses_raw) if senses_raw and senses_raw != "[]" else []
    except json.JSONDecodeError:
        senses = []
    return VocabEntry(
        word=row["word"],
        phonetics_uk=row["phonetics_uk"],
        phonetics_us=row["phonetics_us"],
        meaning=row["meaning"],
        dataset=row["dataset"],
        category=row["category"],
        extra=row["extra"],
        line_number=row["line_number"],
        pos=row["pos"],
        cefr=row["cefr"],
        inflections=row["inflections"],
        audio_uk=row["audio_uk"],
        audio_us=row["audio_us"],
        senses=senses if isinstance(senses, list) else [],
    )


def _entry_meaning_fold(entry: VocabEntry) -> str:
    parts = [entry.meaning]
    for sense in entry.senses:
        if isinstance(sense, dict):
            defn = str(sense.get("definition") or "")
            if defn:
                parts.append(defn)
    return _fold_vi(" ".join(p for p in parts if p))


class VocabIndex:
    """Disk-backed SQLite + FTS5 search index that avoids loading datasets into RAM."""

    def __init__(
        self,
        base_dir: str | Path = PROJECT_ROOT,
        db_path: str | Path | None = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.db_path = Path(db_path) if db_path is not None else _default_db_path(self.base_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._migrate_if_needed()
        self._conn.executescript(_SCHEMA_SQL)

    def _migrate_if_needed(self) -> None:
        cols = {
            row[1] for row in self._conn.execute("PRAGMA table_info(entries)").fetchall()
        }
        if cols and ("word_fold" not in cols or "senses_json" not in cols):
            self._conn.executescript(
                """
                DROP TABLE IF EXISTS entries_fts;
                DROP TABLE IF EXISTS entries_trigram;
                DROP TABLE IF EXISTS entries;
                DROP TABLE IF EXISTS meta_files;
                """
            )

    def __enter__(self) -> "VocabIndex":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()

    def _discover_sources(self) -> dict[str, Path]:
        sources: dict[str, Path] = {}
        for ds in (*ALL_DATASETS, WORDLIST_DATASET):
            try:
                name, path = resolve_dataset_path(ds, base_dir=self.base_dir)
            except FileNotFoundError:
                continue
            if path.exists():
                sources[name] = path
        return sources

    def _discover_enriched(self) -> dict[str, Path]:
        enriched: dict[str, Path] = {}
        data_dir = self.base_dir / "data"
        candidates = (
            [data_dir / "enriched", self.base_dir / "enriched"]
            if data_dir.is_dir()
            else [self.base_dir / "enriched"]
        )
        for folder in candidates:
            if not folder.is_dir():
                continue
            for p in sorted(folder.glob("*.jsonl")):
                enriched.setdefault(p.stem, p)
        return enriched

    @staticmethod
    def _merge_enriched(base: VocabEntry, overlay: VocabEntry) -> VocabEntry:
        return VocabEntry(
            word=base.word,
            phonetics_uk=overlay.phonetics_uk or base.phonetics_uk,
            phonetics_us=overlay.phonetics_us or base.phonetics_us,
            meaning=base.meaning or overlay.meaning,
            dataset=base.dataset,
            category=base.category or overlay.category,
            extra=base.extra or overlay.extra,
            line_number=base.line_number,
            pos=overlay.pos or base.pos,
            cefr=overlay.cefr or base.cefr,
            inflections=overlay.inflections or base.inflections,
            audio_uk=overlay.audio_uk or base.audio_uk,
            audio_us=overlay.audio_us or base.audio_us,
            senses=overlay.senses or base.senses,
        )

    @staticmethod
    def _entry_to_row(entry: VocabEntry) -> tuple[object, ...]:
        senses_json = (
            json.dumps(entry.senses, ensure_ascii=False) if entry.senses else "[]"
        )
        return (
            entry.word,
            entry.word.casefold(),
            _fold_vi(entry.word),
            entry.phonetics_uk,
            entry.phonetics_us,
            entry.meaning,
            _entry_meaning_fold(entry),
            entry.dataset,
            entry.category,
            entry.extra,
            _fold_vi(entry.extra),
            entry.line_number,
            entry.pos,
            entry.cefr,
            entry.inflections,
            entry.audio_uk,
            entry.audio_us,
            senses_json,
        )

    def ensure_fresh(self, force: bool = False) -> dict[str, int]:
        """Incrementally ingest any new or modified datasets using streaming batches.

        Merges any `data/enriched/<dataset>.jsonl` overlays automatically.
        Returns `{dataset: ingested_count}` for datasets that were rebuilt.
        """
        sources = self._discover_sources()
        enriched_files = self._discover_enriched()
        existing_meta = {
            row["dataset"]: (row["file_path"], row["mtime_ns"], row["size"])
            for row in self._conn.execute(
                "SELECT dataset, file_path, mtime_ns, size FROM meta_files"
            )
        }

        stale_set: set[str] = set()
        for ds, path in sources.items():
            st = path.stat()
            meta = existing_meta.get(ds)
            if force or meta is None or meta != (str(path), st.st_mtime_ns, st.st_size):
                stale_set.add(ds)

        for ds, e_path in enriched_files.items():
            e_st = e_path.stat()
            e_meta = existing_meta.get(f"enriched:{ds}")
            if force or e_meta is None or e_meta != (str(e_path), e_st.st_mtime_ns, e_st.st_size):
                stale_set.add(ds)

        # Also rebuild if an enriched file was deleted
        for key in existing_meta:
            if key.startswith("enriched:"):
                ds = key.removeprefix("enriched:")
                if ds not in enriched_files and ds in sources:
                    stale_set.add(ds)

        all_known_ds = set(sources) | set(enriched_files)
        removed_datasets = [
            ds for ds in existing_meta if not ds.startswith("enriched:") and ds not in all_known_ds
        ]
        removed_enriched_keys = [
            k for k in existing_meta if k.startswith("enriched:") and k.removeprefix("enriched:") not in enriched_files
        ]

        if not stale_set and not removed_datasets and not removed_enriched_keys:
            return {}

        rebuilt: dict[str, int] = {}
        with self._conn:
            for ds in removed_datasets:
                self._conn.execute("DELETE FROM entries WHERE dataset = ?", (ds,))
                self._conn.execute("DELETE FROM meta_files WHERE dataset = ?", (ds,))
            for ek in removed_enriched_keys:
                self._conn.execute("DELETE FROM meta_files WHERE dataset = ?", (ek,))

            for ds in sorted(stale_set):
                self._conn.execute("DELETE FROM entries WHERE dataset = ?", (ds,))
                overlay_map: dict[str, VocabEntry] = {}
                e_path = enriched_files.get(ds)
                if e_path is not None:
                    for e_item in iter_enriched_file(e_path, dataset_name=ds):
                        overlay_map[e_item.word.casefold()] = e_item

                used_keys: set[str] = set()
                count = 0
                batch: list[tuple[object, ...]] = []

                if ds in sources:
                    for entry in iter_dataset(ds, base_dir=self.base_dir):
                        key = entry.word.casefold()
                        if key in overlay_map:
                            entry = self._merge_enriched(entry, overlay_map[key])
                            used_keys.add(key)
                        batch.append(self._entry_to_row(entry))
                        count += 1
                        if len(batch) >= BATCH_SIZE:
                            self._insert_batch(batch)
                            batch.clear()

                # Append any enriched entries not present in the base file
                for key, extra_item in overlay_map.items():
                    if key not in used_keys:
                        batch.append(self._entry_to_row(extra_item))
                        count += 1
                        if len(batch) >= BATCH_SIZE:
                            self._insert_batch(batch)
                            batch.clear()

                if batch:
                    self._insert_batch(batch)
                    batch.clear()

                if ds in sources:
                    st = sources[ds].stat()
                    self._conn.execute(
                        """
                        INSERT OR REPLACE INTO meta_files(dataset, file_path, mtime_ns, size)
                        VALUES (?, ?, ?, ?)
                        """,
                        (ds, str(sources[ds]), st.st_mtime_ns, st.st_size),
                    )
                if e_path is not None:
                    e_st = e_path.stat()
                    self._conn.execute(
                        """
                        INSERT OR REPLACE INTO meta_files(dataset, file_path, mtime_ns, size)
                        VALUES (?, ?, ?, ?)
                        """,
                        (f"enriched:{ds}", str(e_path), e_st.st_mtime_ns, e_st.st_size),
                    )
                rebuilt[ds] = count

            self._conn.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
            self._conn.execute("INSERT INTO entries_trigram(entries_trigram) VALUES('rebuild')")

        return rebuilt

    def upsert_enriched_entry(self, entry: VocabEntry) -> None:
        """Update or insert a single enriched entry in SQLite without full rebuild."""
        row_data = self._entry_to_row(entry)
        with self._conn:
            existing = self._conn.execute(
                "SELECT id FROM entries WHERE word_lower = ? AND dataset = ? LIMIT 1",
                (entry.word.casefold(), entry.dataset),
            ).fetchone()
            if existing is not None:
                row_id = int(existing["id"])
                self._conn.execute(
                    """
                    UPDATE entries SET
                        word = ?, word_lower = ?, word_fold = ?,
                        phonetics_uk = ?, phonetics_us = ?,
                        meaning = ?, meaning_fold = ?,
                        dataset = ?, category = ?, extra = ?, extra_fold = ?,
                        line_number = ?, pos = ?, cefr = ?, inflections = ?,
                        audio_uk = ?, audio_us = ?, senses_json = ?
                    WHERE id = ?
                    """,
                    (*row_data, row_id),
                )
            else:
                self._insert_batch([row_data])
            self._conn.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")

    def _insert_batch(self, batch: Sequence[tuple[object, ...]]) -> None:
        self._conn.executemany(
            """
            INSERT INTO entries(
                word, word_lower, word_fold, phonetics_uk, phonetics_us,
                meaning, meaning_fold, dataset, category, extra, extra_fold,
                line_number, pos, cefr, inflections, audio_uk, audio_us, senses_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )

    @staticmethod
    def _dataset_clause(
        dataset: str | None,
        exclude_datasets: Sequence[str] | None,
        alias: str = "e",
    ) -> tuple[str, list[object]]:
        clauses: list[str] = []
        params: list[object] = []
        if dataset and dataset not in ("all", "all_bilingual"):
            clauses.append(f"{alias}.dataset = ?")
            params.append(dataset)
        if exclude_datasets:
            placeholders = ", ".join("?" for _ in exclude_datasets)
            clauses.append(f"{alias}.dataset NOT IN ({placeholders})")
            params.extend(exclude_datasets)
        if not clauses:
            return "", []
        return " AND ".join(clauses), params

    def total_count(self, exclude_datasets: Sequence[str] | None = None) -> int:
        where_sql, params = self._dataset_clause(None, exclude_datasets, alias="entries")
        sql = "SELECT COUNT(*) FROM entries" + (f" WHERE {where_sql}" if where_sql else "")
        row = self._conn.execute(sql, params).fetchone()
        return int(row[0]) if row else 0

    def search(
        self,
        query: str = "",
        dataset: str | None = None,
        exclude_datasets: Sequence[str] | None = None,
        exact: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[VocabEntry], int]:
        """Search indexed entries with ranking and `LIMIT/OFFSET` pagination."""
        q = query.strip()
        ds_cond, ds_params = self._dataset_clause(dataset, exclude_datasets, alias="e")

        if not q:
            where = f"WHERE {ds_cond}" if ds_cond else ""
            total = int(
                self._conn.execute(
                    f"SELECT COUNT(*) FROM entries e {where}", ds_params
                ).fetchone()[0]
            )
            rows = self._conn.execute(
                f"""
                SELECT e.* FROM entries e
                {where}
                ORDER BY e.id ASC
                LIMIT ? OFFSET ?
                """,
                [*ds_params, limit, offset],
            ).fetchall()
            return [_row_to_entry(r) for r in rows], total

        q_lower = q.casefold()
        ds_and = f"AND {ds_cond}" if ds_cond else ""

        if exact:
            total = int(
                self._conn.execute(
                    f"""
                    SELECT COUNT(*) FROM entries e
                    WHERE (e.word_lower = ? OR LOWER(e.meaning) = ?)
                    {ds_and}
                    """,
                    [q_lower, q_lower, *ds_params],
                ).fetchone()[0]
            )
            rows = self._conn.execute(
                f"""
                SELECT e.* FROM entries e
                WHERE (e.word_lower = ? OR LOWER(e.meaning) = ?)
                {ds_and}
                ORDER BY
                    CASE WHEN e.word_lower = ? THEN 0 ELSE 1 END,
                    CASE WHEN e.dataset = ? THEN 1 ELSE 0 END,
                    e.id ASC
                LIMIT ? OFFSET ?
                """,
                [q_lower, q_lower, *ds_params, q_lower, WORDLIST_DATASET, limit, offset],
            ).fetchall()
            return [_row_to_entry(r) for r in rows], total

        # Ranked hybrid query: B-Tree exact/prefix + FTS5 unicode61 + FTS5 trigram / LIKE
        branches: list[str] = []
        branch_params: list[object] = []

        # Tier 0: exact headword
        branches.append("SELECT id AS row_id, 0 AS tier FROM entries WHERE word_lower = ?")
        branch_params.append(q_lower)

        # Tier 1: B-Tree prefix headword
        low, high = _prefix_bounds(q_lower)
        branches.append(
            "SELECT id AS row_id, 1 AS tier FROM entries WHERE word_lower >= ? AND word_lower < ?"
        )
        branch_params.extend([low, high])

        # Tier 2: FTS5 unicode61 (diacritic-insensitive Vietnamese & word tokens)
        has_special_punct = bool(re.search(r"[^\w\s-]", q))
        fts_q = "" if has_special_punct else _fts_prefix_query(q)
        if fts_q:
            branches.append(
                "SELECT rowid AS row_id, 2 AS tier FROM entries_fts WHERE entries_fts MATCH ?"
            )
            branch_params.append(fts_q)

        # Tier 3: FTS5 trigram substring (>=3 chars) or LIKE fallback (<3 chars or symbols)
        tri_q = _fts_trigram_query(q)
        if tri_q and not has_special_punct:
            branches.append(
                "SELECT rowid AS row_id, 3 AS tier FROM entries_trigram WHERE entries_trigram MATCH ?"
            )
            branch_params.append(tri_q)
        else:
            like_pat = f"%{q_lower}%"
            branches.append(
                "SELECT id AS row_id, 3 AS tier FROM entries "
                "WHERE word_lower LIKE ? OR LOWER(meaning) LIKE ? OR LOWER(extra) LIKE ?"
            )
            branch_params.extend([like_pat, like_pat, like_pat])

        union_sql = "\nUNION ALL\n".join(branches)
        cte_sql = f"""
        WITH ranked AS (
            SELECT row_id, MIN(tier) AS best_tier
            FROM (
                {union_sql}
            )
            GROUP BY row_id
        ),
        filtered AS (
            SELECT e.*, r.best_tier
            FROM ranked r
            JOIN entries e ON e.id = r.row_id
            WHERE 1=1 {ds_and}
        )
        """
        total = int(
            self._conn.execute(
                cte_sql + "SELECT COUNT(*) FROM filtered",
                [*branch_params, *ds_params],
            ).fetchone()[0]
        )
        rows = self._conn.execute(
            cte_sql
            + """
            SELECT * FROM filtered
            ORDER BY
                best_tier ASC,
                CASE WHEN dataset = ? THEN 1 ELSE 0 END ASC,
                length(word) ASC,
                word_lower ASC
            LIMIT ? OFFSET ?
            """,
            [*branch_params, *ds_params, WORDLIST_DATASET, limit, offset],
        ).fetchall()
        return [_row_to_entry(r) for r in rows], total

    def get_by_word(self, word: str, prefer_bilingual: bool = True) -> VocabEntry | None:
        key = word.strip().casefold()
        if not key:
            return None
        order = (
            f"ORDER BY CASE WHEN dataset = '{WORDLIST_DATASET}' THEN 1 ELSE 0 END, id ASC"
            if prefer_bilingual
            else "ORDER BY id ASC"
        )
        row = self._conn.execute(
            f"SELECT * FROM entries WHERE word_lower = ? {order} LIMIT 1",
            (key,),
        ).fetchone()
        return _row_to_entry(row) if row else None

    def get_by_words(
        self, words: Sequence[str], prefer_bilingual: bool = True
    ) -> dict[str, VocabEntry]:
        keys = list(dict.fromkeys(w.strip().casefold() for w in words if w.strip()))
        if not keys:
            return {}
        placeholders = ", ".join("?" for _ in keys)
        order = (
            f"ORDER BY CASE WHEN dataset = '{WORDLIST_DATASET}' THEN 1 ELSE 0 END, id ASC"
            if prefer_bilingual
            else "ORDER BY id ASC"
        )
        rows = self._conn.execute(
            f"SELECT * FROM entries WHERE word_lower IN ({placeholders}) {order}",
            keys,
        ).fetchall()
        mapping: dict[str, VocabEntry] = {}
        for r in rows:
            wl = r["word_lower"]
            if wl not in mapping:
                mapping[wl] = _row_to_entry(r)
        return mapping

    def find_related(
        self, word: str, exclude_dataset: str = "", limit: int = 8
    ) -> list[VocabEntry]:
        key = word.strip().casefold()
        if not key:
            return []
        if exclude_dataset:
            rows = self._conn.execute(
                """
                SELECT * FROM entries
                WHERE word_lower = ? AND dataset != ?
                ORDER BY CASE WHEN dataset = ? THEN 1 ELSE 0 END, id ASC
                LIMIT ?
                """,
                (key, exclude_dataset, WORDLIST_DATASET, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM entries
                WHERE word_lower = ?
                ORDER BY CASE WHEN dataset = ? THEN 1 ELSE 0 END, id ASC
                LIMIT ?
                """,
                (key, WORDLIST_DATASET, limit),
            ).fetchall()
        return [_row_to_entry(r) for r in rows]

    def random_entry(
        self,
        datasets: Sequence[str] | None = ("essential3000", "ielts", "toefl", "toeic"),
        require_phonetics: bool = True,
    ) -> VocabEntry | None:
        clauses: list[str] = []
        params: list[object] = []
        if datasets:
            placeholders = ", ".join("?" for _ in datasets)
            clauses.append(f"dataset IN ({placeholders})")
            params.extend(datasets)
        if require_phonetics:
            clauses.append("(phonetics_uk != '' OR phonetics_us != '')")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        row = self._conn.execute(
            f"SELECT * FROM entries {where} ORDER BY RANDOM() LIMIT 1",
            params,
        ).fetchone()
        if row is None and require_phonetics:
            return self.random_entry(datasets=datasets, require_phonetics=False)
        return _row_to_entry(row) if row else None

    def sample_entries(
        self,
        dataset: str | None = None,
        words: Sequence[str] | None = None,
        exclude_datasets: Sequence[str] | None = (WORDLIST_DATASET,),
        limit: int = 200,
    ) -> list[VocabEntry]:
        if words is not None:
            found = self.get_by_words(words)
            return list(found.values())[:limit]
        where_sql, params = self._dataset_clause(dataset, exclude_datasets, alias="entries")
        where = f"WHERE {where_sql}" if where_sql else ""
        rows = self._conn.execute(
            f"""
            SELECT * FROM entries
            {where}
            ORDER BY RANDOM()
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [_row_to_entry(r) for r in rows]

    def stats(self, datasets: Iterable[str] | None = None) -> list[dict[str, object]]:
        """Compute per-dataset statistics via SQL aggregation."""
        target_list = list(datasets) if datasets is not None else [*ALL_DATASETS, WORDLIST_DATASET]
        agg_rows = self._conn.execute(
            """
            SELECT
                dataset,
                COUNT(*) AS total,
                SUM(CASE WHEN phonetics_uk != '' OR phonetics_us != '' THEN 1 ELSE 0 END) AS with_phon,
                COUNT(DISTINCT CASE WHEN category != '' THEN category END) AS categories,
                COUNT(*) - COUNT(DISTINCT word_lower) AS dup_headwords
            FROM entries
            GROUP BY dataset
            """
        ).fetchall()
        by_ds = {r["dataset"]: r for r in agg_rows}
        results: list[dict[str, object]] = []
        for ds in target_list:
            r = by_ds.get(ds)
            if r is None:
                continue
            total = int(r["total"])
            with_phon = int(r["with_phon"] or 0)
            missing = total - with_phon
            coverage = round((with_phon / total * 100.0), 2) if total else 0.0
            results.append(
                {
                    "dataset": ds,
                    "total": total,
                    "with_phonetics": with_phon,
                    "missing_phonetics": missing,
                    "phonetic_coverage_pct": coverage,
                    "duplicate_headwords": int(r["dup_headwords"] or 0),
                    "categories": int(r["categories"] or 0),
                }
            )
        return results
