"""Kai — local app for drawing Chinese characters from Russian prompts.

Backend: Flask + SQLite.  Recognition happens in the browser (HanziLookupJS);
the server stores cards, grades answers strictly (tones included), and keeps
spaced-repetition progress.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from flask import Flask, Response, current_app, g, has_app_context, jsonify, redirect, render_template, request, send_file
from flask.config import Config

from .apkg_import import ApkgError, parse_apkg
from .backup_service import (
    BACKUP_NAME_RE,
    BackupError,
    create_backup,
    list_backups,
    restore_backup,
    verify_backup_file,
)
from .context_words import (
    CJK_ANY_RE,
    CJK_RE,
    UNKNOWN_CHAR_COST,
    WORD_JOIN_COST,
    build_word_data,
    segment_context_words as _segment_context_words,
)
from .kai_dictionary import load_extra_words, load_word_costs
from .kai_seed_data import (
    load_extra_seeds,
    load_primary_seed,
    load_translations as load_embedded_translations,
)
from .pinyin_utils import (
    compare_pinyin,
    display_pinyin,
    normalize_pinyin,
    numeric_pinyin_to_marks,
    pinyin_plain,
)
from .settings_store import (
    ALLOWED_BRUSH_STYLES,
    ALLOWED_CARD_ORDERS,
    ALLOWED_EXAMPLE_RATES,
    ALLOWED_FONTS,
    ALLOWED_THEMES,
    ALLOWED_WRITE_FULLSCREEN_SIZES,
    ALLOWED_WRITE_ZOOMS,
    BRUSH_OPACITY_MAX,
    BRUSH_OPACITY_MIN,
    BRUSH_SIZE_MAX,
    BRUSH_SIZE_MIN,
    DAILY_LIMIT_MAX,
    DEFAULT_BRUSH_OPACITY,
    DEFAULT_BRUSH_SIZE,
    DEFAULT_SETTINGS,
    HOTKEY_LABELS,
    LEECH_THRESHOLD_MAX,
    LEECH_THRESHOLD_MIN,
    SETTING_KEYS,
    DEFAULT_BRUSH_COLOR,
    DEFAULT_BRUSH_STYLE,
    DEFAULT_DRAW_SOUND,
    DEFAULT_DRAW_SOUND_STYLE,
    DEFAULT_DRAW_SOUND_VOLUME,
    DRAW_SOUND_STYLES,
    DRAW_SOUND_VOLUME_MAX,
    DRAW_SOUND_VOLUME_MIN,
    canonical_hotkey,
    load_settings,
    normalize_brush_color,
    normalize_brush_style,
    normalize_draw_sound,
    normalize_draw_sound_style,
    parse_hex_color,
    parse_int_setting,
    parse_stored_int,
    save_setting,
    validate_hotkey,
)
from .srs import (
    AGAIN,
    GOOD,
    RATINGS,
    STATE_LEARNING,
    STATE_RELEARNING,
    apply_review,
    preview as srs_preview,
)
from .updater import UpdateError, UpdateService, detect_platform

# In a PyInstaller one-file build only code and libraries live inside the
# bundle; templates, static files, audio and the database stay next to
# Kai.exe on E: (and can be edited/updated without rebuilding the exe).
# The bundled HSKStory decks and Russian translations are packed into
# kai_seed_data.py, so no seed/translation files are needed on disk.
_ENV_BASE_DIR = (os.environ.get("KAI_BASE_DIR") or "").strip()
BASE_DIR = (
    Path(_ENV_BASE_DIR).resolve()
    if _ENV_BASE_DIR
    else (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent
    )
)
APP_VERSION = (os.environ.get("KAI_VERSION") or "1.4.3").strip()
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB = DATA_DIR / "app.db"
VENDOR_DIR = BASE_DIR / "static" / "vendor"
AUDIO_DIR = BASE_DIR / "static" / "audio"
EXAMPLES_DIR = AUDIO_DIR / "examples"
DECKS_AUDIO_DIR = AUDIO_DIR / "decks"
HW_CACHE_DIR = VENDOR_DIR / "hanzi-writer-data"
MMAH_PATH = VENDOR_DIR / "mmah.json"
COMPONENTS_PATH = VENDOR_DIR / "components.json"
HW_CDN = "https://cdn.jsdelivr.net/npm/hanzi-writer-data@2.0/{}.json"
MAX_IMPORT_BYTES = 150 * 1024 * 1024

PROGRESS_MODES = ("writing", "anki")
PINYIN_CHARS_RE = re.compile(
    r"^[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜńňǹḿ\s'’\-]+$"
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    full_title TEXT NOT NULL DEFAULT '',
    source_format TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    builtin INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id INTEGER REFERENCES decks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    ru TEXT NOT NULL,
    hanzi TEXT NOT NULL,
    pinyin TEXT NOT NULL,
    pinyin_norm TEXT NOT NULL,
    en TEXT NOT NULL DEFAULT '',
    example_hanzi TEXT NOT NULL DEFAULT '',
    example_pinyin TEXT NOT NULL DEFAULT '',
    example_en TEXT NOT NULL DEFAULT '',
    example_ru TEXT NOT NULL DEFAULT '',
    example_audio TEXT NOT NULL DEFAULT '',
    word_audio TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS progress (
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'writing',
    state TEXT NOT NULL DEFAULT 'new',
    due_at INTEGER NOT NULL DEFAULT 0,
    interval_days REAL NOT NULL DEFAULT 0,
    ease REAL NOT NULL DEFAULT 2.5,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    remaining_steps INTEGER NOT NULL DEFAULT 0,
    last_review_at INTEGER,
    last_rating TEXT,
    suspended INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (card_id, mode)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'writing',
    reviewed_at INTEGER NOT NULL,
    rating TEXT NOT NULL,
    was_new INTEGER NOT NULL DEFAULT 0,
    hanzi_ok INTEGER,
    pinyin_ok INTEGER,
    revealed INTEGER NOT NULL DEFAULT 0,
    elapsed_ms INTEGER,
    prev_progress TEXT
);
CREATE INDEX IF NOT EXISTS idx_cards_idx ON cards(idx, id);
CREATE INDEX IF NOT EXISTS idx_progress_due ON progress(state, due_at);
CREATE INDEX IF NOT EXISTS idx_reviews_time ON reviews(reviewed_at);
CREATE INDEX IF NOT EXISTS idx_reviews_card ON reviews(card_id);
"""

# Columns added to the cards table after the first release.  Older databases
# are upgraded in place with ALTER TABLE so that progress and reviews survive.
CARD_COLUMN_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("deck_id", "INTEGER REFERENCES decks(id) ON DELETE CASCADE"),
    ("en", "TEXT NOT NULL DEFAULT ''"),
    ("example_hanzi", "TEXT NOT NULL DEFAULT ''"),
    ("example_pinyin", "TEXT NOT NULL DEFAULT ''"),
    ("example_en", "TEXT NOT NULL DEFAULT ''"),
    ("example_ru", "TEXT NOT NULL DEFAULT ''"),
    ("example_audio", "TEXT NOT NULL DEFAULT ''"),
    ("word_audio", "TEXT NOT NULL DEFAULT ''"),
)

# Ideographic description characters used by the Make Me a Hanzi dictionary.
IDS_OPS: dict[str, tuple[int, str]] = {
    "⿰": (2, "слева и справа"),
    "⿱": (2, "сверху и снизу"),
    "⿲": (3, "слева, в центре и справа"),
    "⿳": (3, "сверху, в центре и снизу"),
    "⿴": (2, "со всех сторон"),
    "⿵": (2, "обрамление сверху"),
    "⿶": (2, "обрамление снизу"),
    "⿷": (2, "обрамление слева"),
    "⿸": (2, "обрамление слева сверху"),
    "⿹": (2, "обрамление справа сверху"),
    "⿺": (2, "обрамление слева снизу"),
    "⿻": (2, "наложение"),
}
UNKNOWN_PARTS = {"？", "?"}
COMPONENT_CHAR_RE = re.compile(r"^[\u2e80-\u2eff\u3400-\u4dbf\u4e00-\u9fff]$")


# --------------------------------------------------------------------------
# Time helpers
# --------------------------------------------------------------------------

def now_ms() -> int:
    return int(time.time() * 1000)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

def connect_db(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -8000")
    conn.execute("PRAGMA temp_store = MEMORY")
    try:
        conn.execute("PRAGMA mmap_size = 268435456")
    except sqlite3.Error:
        pass
    return conn


class LazyConfig(Config):
    """Flask config that loads heavy read-only indexes only on first access."""

    def __init__(self, initial: Config, loaders: dict[str, Any]):
        super().__init__(getattr(initial, "root_path", "") or os.getcwd(), defaults=dict(initial))
        self._lazy_loaders = dict(loaders)

    def _load_lazy(self, key: str) -> None:
        loaders = getattr(self, "_lazy_loaders", None)
        if loaders and key in loaders and not dict.__contains__(self, key):
            dict.__setitem__(self, key, loaders[key]())

    def __getitem__(self, key: str) -> Any:
        self._load_lazy(key)
        return dict.__getitem__(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        self._load_lazy(key)
        return dict.get(self, key, default)


def normalize_progress_mode(value: Any, default: str | None = None) -> str | None:
    """Return a valid progress mode ('writing' or 'anki'), or default/None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, str) and value.strip().lower() in PROGRESS_MODES:
        return value.strip().lower()
    return None


def _insert_progress_modes(conn: sqlite3.Connection, card_id: int) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO progress (card_id, mode) VALUES (?, ?)",
        [(card_id, mode) for mode in PROGRESS_MODES],
    )


def bundled_seeds() -> list[dict[str, Any]]:
    """All bundled seeds in deck order: HSK 1 first, then HSK 2 - HSK 7-9."""
    return [load_primary_seed(), *(seed for _name, seed in load_extra_seeds())]


def _insert_seed_deck(conn: sqlite3.Connection, seed: dict[str, Any], stamp: int) -> int:
    """Insert one bundled deck with its cards and fresh progress rows."""
    deck = seed["deck"]
    cards = seed["cards"]
    cur = conn.execute(
        """INSERT INTO decks (slug, title, full_title, source_format, source_file, created_at, builtin)
           VALUES (?, ?, ?, ?, ?, ?, 1)""",
        (
            str(deck.get("slug") or "builtin"),
            str(deck.get("title") or "Колода"),
            str(deck.get("full_title") or deck.get("title") or "Колода"),
            str(deck.get("source_format") or ""),
            str(deck.get("source_file") or ""),
            stamp,
        ),
    )
    deck_id = int(cur.lastrowid)
    rows = [
        (
            deck_id,
            int(card["idx"]),
            str(card["ru"]).strip(),
            str(card["hanzi"]).strip(),
            display_pinyin(str(card["pinyin"])),
            normalize_pinyin(str(card["pinyin"])),
            str(card.get("en") or ""),
            str(card.get("example_hanzi") or ""),
            str(card.get("example_pinyin") or ""),
            str(card.get("example_en") or ""),
            str(card.get("example_ru") or ""),
            str(card.get("example_audio") or ""),
            str(card.get("word_audio") or card.get("audio") or ""),
            stamp,
            stamp,
        )
        for card in cards
    ]
    conn.executemany(
        """INSERT INTO cards (deck_id, idx, ru, hanzi, pinyin, pinyin_norm, en,
                              example_hanzi, example_pinyin, example_en, example_ru,
                              example_audio, word_audio, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.execute(
        """INSERT OR IGNORE INTO progress (card_id, mode)
           SELECT id, 'writing' FROM cards WHERE deck_id = ?""",
        (deck_id,),
    )
    conn.execute(
        """INSERT OR IGNORE INTO progress (card_id, mode)
           SELECT id, 'anki' FROM cards WHERE deck_id = ?""",
        (deck_id,),
    )
    return deck_id


def _seed_database(conn: sqlite3.Connection) -> None:
    seeds = bundled_seeds()
    deck = seeds[0]["deck"]
    stamp = now_ms()
    with conn:
        for seed in seeds:
            _insert_seed_deck(conn, seed, stamp)
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('deck_meta', ?)",
            (json.dumps(deck, ensure_ascii=False),),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded_at', ?)",
            (str(stamp),),
        )


def _ensure_bundled_decks(conn: sqlite3.Connection) -> None:
    """Add bundled decks that are missing from an existing database.

    Older databases contain only the original HSK 1 deck; the added HSK levels
    are appended as built-in decks on the first start after the update.
    Existing decks, cards and progress are left untouched.
    """
    extra_seeds = load_extra_seeds()
    # All bundled decks are already present on a normal start: avoid decoding
    # the embedded seed blobs just to discover that nothing is new.
    builtin_count = int(conn.execute("SELECT COUNT(*) FROM decks WHERE builtin = 1").fetchone()[0])
    if builtin_count >= 1 + len(extra_seeds):
        return
    stamp = now_ms()
    for _name, seed in extra_seeds:
        deck = seed.get("deck") or {}
        slug = str(deck.get("slug") or "").strip()
        if not slug or not seed.get("cards"):
            continue
        if conn.execute("SELECT 1 FROM decks WHERE slug = ?", (slug,)).fetchone():
            continue
        with conn:
            _insert_seed_deck(conn, seed, stamp)


def _migrate_database(conn: sqlite3.Connection) -> None:
    """Upgrade databases created before decks and sentence context existed.

    Existing cards, progress and reviews are kept; the original deck becomes
    the built-in deck and each untouched card receives its example sentence
    and example recording from the bundled seed.
    """
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(cards)")}
    with conn:
        for name, ddl in CARD_COLUMN_MIGRATIONS:
            if name not in columns:
                conn.execute(f"ALTER TABLE cards ADD COLUMN {name} {ddl}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_deck ON cards(deck_id, idx, id)")

        builtin = conn.execute("SELECT * FROM decks WHERE builtin = 1 ORDER BY id LIMIT 1").fetchone()
        if builtin is None:
            meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
            deck_meta: dict[str, Any] = {}
            if "deck_meta" in meta:
                try:
                    parsed_meta = json.loads(meta["deck_meta"])
                    if isinstance(parsed_meta, dict):
                        deck_meta = parsed_meta
                except ValueError:
                    deck_meta = {}
            try:
                created = int(meta.get("seeded_at", "0"))
            except ValueError:
                created = 0
            if created <= 0:
                created = now_ms()
            title = str(deck_meta.get("title") or "Колода")
            slug = str(deck_meta.get("slug") or "builtin")
            existing = conn.execute("SELECT id FROM decks WHERE slug = ?", (slug,)).fetchone()
            if existing is not None:
                conn.execute("UPDATE decks SET builtin = 1 WHERE id = ?", (existing["id"],))
                builtin_id = int(existing["id"])
            else:
                cur = conn.execute(
                    """INSERT INTO decks (slug, title, full_title, source_format, source_file, created_at, builtin)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (
                        slug,
                        title,
                        str(deck_meta.get("full_title") or title),
                        str(deck_meta.get("source_format") or ""),
                        str(deck_meta.get("source_file") or ""),
                        created,
                    ),
                )
                builtin_id = int(cur.lastrowid)
        else:
            builtin_id = int(builtin["id"])

        conn.execute("UPDATE cards SET deck_id = ? WHERE deck_id IS NULL", (builtin_id,))

        old_rows = conn.execute(
            "SELECT id, idx, hanzi, pinyin_norm FROM cards WHERE deck_id = ? AND example_hanzi = ''",
            (builtin_id,),
        ).fetchall()
        if not old_rows:
            return
        seed = load_primary_seed()
        by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for card in seed.get("cards", []):
            key = (str(card.get("hanzi", "")).strip(), normalize_pinyin(str(card.get("pinyin", ""))))
            by_key.setdefault(key, []).append(card)
        for row in old_rows:
            candidates = by_key.get((row["hanzi"], row["pinyin_norm"]))
            if not candidates:
                continue
            card = next((c for c in candidates if int(c.get("idx", -1)) == row["idx"]), candidates[0])
            conn.execute(
                """UPDATE cards SET example_hanzi = ?, example_pinyin = ?, example_en = ?,
                                    example_ru = ?, example_audio = ?
                   WHERE id = ?""",
                (
                    str(card.get("example_hanzi") or ""),
                    str(card.get("example_pinyin") or ""),
                    str(card.get("example_en") or ""),
                    str(card.get("example_ru") or ""),
                    str(card.get("example_audio") or ""),
                    row["id"],
                ),
            )


def _migrate_progress_modes(conn: sqlite3.Connection) -> None:
    """Split the old single progress row into independent Writing and Anki rows.

    Before modes existed, one ``progress`` row per card was shared by both
    training variants.  The migration copies that row to both modes, adds
    ``reviews.mode`` (old reviews stay as 'writing'), and creates the
    mode-aware index.

    The same migration adds ``progress.remaining_steps`` for the Anki-style
    learning steps.  Rows from the old scheduler only knew one learning step:
    a card that had lapsed (``lapses > 0``) becomes ``relearning`` with its
    1-day reserved interval; other learning rows become the last learning step
    (``remaining_steps = 1``).  It also adds ``progress.suspended`` (cards put
    aside per mode).  Running it again is a no-op.
    """
    progress_cols = {row["name"] for row in conn.execute("PRAGMA table_info(progress)")}
    review_cols = {row["name"] for row in conn.execute("PRAGMA table_info(reviews)")}
    with conn:
        if "mode" not in progress_cols:
            conn.execute("ALTER TABLE progress RENAME TO progress_legacy")
            conn.execute(
                """
                CREATE TABLE progress (
                    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
                    mode TEXT NOT NULL DEFAULT 'writing',
                    state TEXT NOT NULL DEFAULT 'new',
                    due_at INTEGER NOT NULL DEFAULT 0,
                    interval_days REAL NOT NULL DEFAULT 0,
                    ease REAL NOT NULL DEFAULT 2.5,
                    reps INTEGER NOT NULL DEFAULT 0,
                    lapses INTEGER NOT NULL DEFAULT 0,
                    remaining_steps INTEGER NOT NULL DEFAULT 0,
                    last_review_at INTEGER,
                    last_rating TEXT,
                    suspended INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (card_id, mode)
                )
                """
            )
            for mode in PROGRESS_MODES:
                conn.execute(
                    """
                    INSERT INTO progress
                        (card_id, mode, state, due_at, interval_days, ease, reps, lapses,
                         remaining_steps, last_review_at, last_rating, suspended)
                    SELECT card_id, ?,
                           CASE WHEN state = 'learning' AND lapses > 0 THEN 'relearning' ELSE state END,
                           due_at,
                           CASE WHEN state = 'learning' AND lapses > 0 THEN 1.0 ELSE interval_days END,
                           ease, reps, lapses,
                           CASE WHEN state = 'learning' THEN 1 ELSE 0 END,
                           last_review_at, last_rating, 0
                    FROM progress_legacy
                    """,
                    (mode,),
                )
            conn.execute("DROP TABLE progress_legacy")
        else:
            if "remaining_steps" not in progress_cols:
                conn.execute("ALTER TABLE progress ADD COLUMN remaining_steps INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    """
                    UPDATE progress
                    SET state = 'relearning', interval_days = 1.0, remaining_steps = 1
                    WHERE state = 'learning' AND lapses > 0
                    """
                )
                conn.execute("UPDATE progress SET remaining_steps = 1 WHERE state = 'learning'")
            if "suspended" not in progress_cols:
                conn.execute("ALTER TABLE progress ADD COLUMN suspended INTEGER NOT NULL DEFAULT 0")
        if "mode" not in review_cols:
            conn.execute("ALTER TABLE reviews ADD COLUMN mode TEXT NOT NULL DEFAULT 'writing'")
        if "prev_progress" not in review_cols:
            # Snapshot of the progress row before the rating, used by undo.
            conn.execute("ALTER TABLE reviews ADD COLUMN prev_progress TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_progress_due ON progress(state, due_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_progress_mode_due ON progress(mode, state, due_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_card_mode ON reviews(card_id, mode, id)")


def _ensure_progress_rows(conn: sqlite3.Connection) -> None:
    """Every card always has a progress row for each training mode."""
    cards_count = int(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0])
    if cards_count == 0:
        return
    counts = {
        row["mode"]: int(row["cnt"])
        for row in conn.execute("SELECT mode, COUNT(*) AS cnt FROM progress GROUP BY mode")
    }
    if all(counts.get(mode, 0) >= cards_count for mode in PROGRESS_MODES):
        return
    with conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO progress (card_id, mode)
            SELECT c.id, m.mode FROM cards c
            CROSS JOIN (SELECT 'writing' AS mode UNION ALL SELECT 'anki' AS mode) m
            """
        )


def init_db(db_path: str | Path) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect_db(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate_progress_modes(conn)
        with conn:
            placeholders = ", ".join("?" for _ in SETTING_KEYS)
            conn.execute(f"DELETE FROM settings WHERE key NOT IN ({placeholders})", SETTING_KEYS)
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, str(value)),
                )
            # Kai 1.4.0 stored palette keys such as "gold"; persist the
            # migrated #rrggbb value so older databases become canonical.
            row = conn.execute("SELECT value FROM settings WHERE key = 'brush_color'").fetchone()
            migrated = normalize_brush_color(row["value"]) if row is not None else None
            conn.execute(
                "UPDATE settings SET value = ? WHERE key = 'brush_color'",
                (migrated or DEFAULT_BRUSH_COLOR,),
            )
            # Retired brush styles from earlier versions ("standard" and the
            # extra 1.4.2 styles) and any invalid value are migrated to a
            # supported style and persisted; size and opacity are canonical
            # integers (20..400 % and 1..100 %).
            row = conn.execute("SELECT value FROM settings WHERE key = 'brush_style'").fetchone()
            migrated_style = normalize_brush_style(row["value"]) if row is not None else DEFAULT_BRUSH_STYLE
            conn.execute(
                "UPDATE settings SET value = ? WHERE key = 'brush_style'",
                (migrated_style,),
            )
            row = conn.execute("SELECT value FROM settings WHERE key = 'draw_sound'").fetchone()
            migrated_sound = normalize_draw_sound(row["value"]) if row is not None else DEFAULT_DRAW_SOUND
            conn.execute(
                "UPDATE settings SET value = ? WHERE key = 'draw_sound'",
                (str(migrated_sound),),
            )
            row = conn.execute("SELECT value FROM settings WHERE key = 'draw_sound_style'").fetchone()
            migrated_sound_style = (
                normalize_draw_sound_style(row["value"]) if row is not None else DEFAULT_DRAW_SOUND_STYLE
            )
            conn.execute(
                "UPDATE settings SET value = ? WHERE key = 'draw_sound_style'",
                (migrated_sound_style,),
            )
            for int_key, low, high, fallback in (
                ("brush_size", BRUSH_SIZE_MIN, BRUSH_SIZE_MAX, DEFAULT_BRUSH_SIZE),
                ("brush_opacity", BRUSH_OPACITY_MIN, BRUSH_OPACITY_MAX, DEFAULT_BRUSH_OPACITY),
                ("draw_sound_volume", DRAW_SOUND_VOLUME_MIN, DRAW_SOUND_VOLUME_MAX, DEFAULT_DRAW_SOUND_VOLUME),
            ):
                row = conn.execute("SELECT value FROM settings WHERE key = ?", (int_key,)).fetchone()
                migrated_int = parse_stored_int(row["value"], low, high, fallback) if row is not None else fallback
                conn.execute(
                    "UPDATE settings SET value = ? WHERE key = ?",
                    (str(migrated_int), int_key),
                )
            # Kai 1.4.3 changes the default undo-stroke hotkey from Backspace
            # to plain Z.  Older databases keep the persisted Backspace row,
            # so move it to Z unless another action already uses Z.
            stroke_row = conn.execute("SELECT value FROM settings WHERE key = 'hotkey_undo_stroke'").fetchone()
            stroke_value = canonical_hotkey(stroke_row["value"]) if stroke_row is not None else None
            if stroke_value == "backspace":
                z_taken = False
                for hkey, _label in HOTKEY_LABELS:
                    if hkey == "hotkey_undo_stroke":
                        continue
                    hrow = conn.execute("SELECT value FROM settings WHERE key = ?", (hkey,)).fetchone()
                    if hrow is not None and canonical_hotkey(hrow["value"]) == "z":
                        z_taken = True
                        break
                if not z_taken:
                    conn.execute("UPDATE settings SET value = 'z' WHERE key = 'hotkey_undo_stroke'")
        seeded = conn.execute("SELECT value FROM meta WHERE key = 'seeded_at'").fetchone()
        if seeded is None:
            _seed_database(conn)
        _migrate_database(conn)
        _ensure_bundled_decks(conn)
        _ensure_progress_rows(conn)
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect_db(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def get_deck(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()


def default_deck(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM decks ORDER BY builtin DESC, id ASC LIMIT 1").fetchone()


def mode_stats_empty() -> dict[str, int]:
    return {
        "new_count": 0,
        "learning_count": 0,
        "review_count": 0,
        "due_count": 0,
        "suspended_count": 0,
    }


def deck_modes_summary(conn: sqlite3.Connection, deck_id: int, now: int | None = None) -> dict[str, dict[str, int]]:
    now = now_ms() if now is None else now
    stats = {mode: mode_stats_empty() for mode in PROGRESS_MODES}
    rows = conn.execute(
        """
        SELECT p.mode,
               COALESCE(SUM(CASE WHEN p.state = 'new' AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS new_count,
               COALESCE(SUM(CASE WHEN p.state IN ('learning', 'relearning') AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS learning_count,
               COALESCE(SUM(CASE WHEN p.state = 'review' AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS review_count,
               COALESCE(SUM(CASE WHEN p.state IN ('learning', 'relearning', 'review') AND p.due_at <= ? AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS due_count,
               COALESCE(SUM(CASE WHEN p.suspended != 0 THEN 1 ELSE 0 END), 0) AS suspended_count
        FROM cards c JOIN progress p ON p.card_id = c.id
        WHERE c.deck_id = ?
        GROUP BY p.mode
        """,
        (now, deck_id),
    ).fetchall()
    for row in rows:
        mode = row["mode"]
        if mode in stats:
            stats[mode] = {
                "new_count": int(row["new_count"]),
                "learning_count": int(row["learning_count"]),
                "review_count": int(row["review_count"]),
                "due_count": int(row["due_count"]),
                "suspended_count": int(row["suspended_count"]),
            }
    return stats


def _deck_payload(row: sqlite3.Row, total: int, modes: dict[str, dict[str, int]]) -> dict[str, Any]:
    writing = modes["writing"]
    return {
        "id": int(row["id"]),
        "slug": row["slug"],
        "title": row["title"],
        "full_title": row["full_title"] or row["title"],
        "source_format": row["source_format"] or "",
        "source_file": row["source_file"] or "",
        "created_at": int(row["created_at"]),
        "builtin": bool(row["builtin"]),
        "cards_count": int(total),
        "new_count": writing["new_count"],
        "learning_count": writing["learning_count"],
        "review_count": writing["review_count"],
        "due_count": writing["due_count"],
        "suspended_count": writing["suspended_count"],
        "modes": modes,
    }


def deck_summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    deck_id = int(row["id"])
    total = conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id = ?", (deck_id,)).fetchone()[0]
    modes = deck_modes_summary(conn, deck_id)
    return _deck_payload(row, total, modes)


def list_decks(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM decks ORDER BY builtin DESC, id ASC").fetchall()
    if not rows:
        return []
    now = now_ms()
    totals = {
        int(row["deck_id"]): int(row["cnt"])
        for row in conn.execute("SELECT deck_id, COUNT(*) AS cnt FROM cards GROUP BY deck_id")
    }
    stats: dict[int, dict[str, dict[str, int]]] = {}
    for row in conn.execute(
        """
        SELECT c.deck_id, p.mode,
               COALESCE(SUM(CASE WHEN p.state = 'new' AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS new_count,
               COALESCE(SUM(CASE WHEN p.state IN ('learning', 'relearning') AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS learning_count,
               COALESCE(SUM(CASE WHEN p.state = 'review' AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS review_count,
               COALESCE(SUM(CASE WHEN p.state IN ('learning', 'relearning', 'review') AND p.due_at <= ? AND p.suspended = 0 THEN 1 ELSE 0 END), 0) AS due_count,
               COALESCE(SUM(CASE WHEN p.suspended != 0 THEN 1 ELSE 0 END), 0) AS suspended_count
        FROM cards c JOIN progress p ON p.card_id = c.id
        GROUP BY c.deck_id, p.mode
        """,
        (now,),
    ):
        mode = row["mode"]
        if mode not in PROGRESS_MODES:
            continue
        stats.setdefault(int(row["deck_id"]), {})[mode] = {
            "new_count": int(row["new_count"]),
            "learning_count": int(row["learning_count"]),
            "review_count": int(row["review_count"]),
            "due_count": int(row["due_count"]),
            "suspended_count": int(row["suspended_count"]),
        }
    result: list[dict[str, Any]] = []
    for row in rows:
        deck_id = int(row["id"])
        deck_stats = stats.get(deck_id, {})
        modes = {
            mode: dict(deck_stats.get(mode) or mode_stats_empty())
            for mode in PROGRESS_MODES
        }
        result.append(_deck_payload(row, totals.get(deck_id, 0), modes))
    return result


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

def _day_start_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day).timestamp() * 1000)


def _local_date_from_ms(ms: int) -> date:
    return datetime.fromtimestamp(int(ms) / 1000).date()


def _accuracy_counts(correct: Any, checked: Any) -> dict[str, int]:
    return {"correct": int(correct or 0), "checked": int(checked or 0)}


def _stats_mode_empty() -> dict[str, Any]:
    return {
        "reviews": 0,
        "again": 0,
        "good": 0,
        "today": 0,
        "unique_cards": 0,
        "time_ms": 0,
        "hanzi": _accuracy_counts(0, 0),
        "pinyin": _accuracy_counts(0, 0),
    }


def get_statistics(conn: sqlite3.Connection, days: int = 30, timestamp_ms: int | None = None) -> dict[str, Any]:
    """Aggregate review history for the Statistics tab (local calendar days)."""
    days = max(7, min(365, int(days)))
    now = now_ms() if timestamp_ms is None else int(timestamp_ms)
    today = _local_date_from_ms(now)
    today_start = _day_start_ms(today)
    tomorrow_start = _day_start_ms(today + timedelta(days=1))
    range_start_day = today - timedelta(days=days - 1)
    range_start = _day_start_ms(range_start_day)

    row = conn.execute(
        """
        SELECT COUNT(*) AS reviews,
               COALESCE(SUM(CASE WHEN rating = 'again' THEN 1 ELSE 0 END), 0) AS again,
               COALESCE(SUM(CASE WHEN rating = 'good' THEN 1 ELSE 0 END), 0) AS good,
               COUNT(DISTINCT card_id) AS unique_cards,
               COALESCE(SUM(COALESCE(elapsed_ms, 0)), 0) AS time_ms,
               COALESCE(SUM(CASE WHEN hanzi_ok IS NOT NULL THEN 1 ELSE 0 END), 0) AS hanzi_checked,
               COALESCE(SUM(CASE WHEN hanzi_ok = 1 THEN 1 ELSE 0 END), 0) AS hanzi_correct,
               COALESCE(SUM(CASE WHEN pinyin_ok IS NOT NULL THEN 1 ELSE 0 END), 0) AS pinyin_checked,
               COALESCE(SUM(CASE WHEN pinyin_ok = 1 THEN 1 ELSE 0 END), 0) AS pinyin_correct
        FROM reviews
        """
    ).fetchone()
    totals = {
        "reviews": int(row["reviews"]),
        "again": int(row["again"]),
        "good": int(row["good"]),
        "unique_cards": int(row["unique_cards"]),
        "time_ms": int(row["time_ms"]),
        "hanzi": _accuracy_counts(row["hanzi_correct"], row["hanzi_checked"]),
        "pinyin": _accuracy_counts(row["pinyin_correct"], row["pinyin_checked"]),
    }

    modes = {mode: _stats_mode_empty() for mode in PROGRESS_MODES}
    for row in conn.execute(
        """
        SELECT mode, COUNT(*) AS reviews,
               COALESCE(SUM(CASE WHEN rating = 'again' THEN 1 ELSE 0 END), 0) AS again,
               COALESCE(SUM(CASE WHEN rating = 'good' THEN 1 ELSE 0 END), 0) AS good,
               COUNT(DISTINCT card_id) AS unique_cards,
               COALESCE(SUM(COALESCE(elapsed_ms, 0)), 0) AS time_ms,
               COALESCE(SUM(CASE WHEN hanzi_ok IS NOT NULL THEN 1 ELSE 0 END), 0) AS hanzi_checked,
               COALESCE(SUM(CASE WHEN hanzi_ok = 1 THEN 1 ELSE 0 END), 0) AS hanzi_correct,
               COALESCE(SUM(CASE WHEN pinyin_ok IS NOT NULL THEN 1 ELSE 0 END), 0) AS pinyin_checked,
               COALESCE(SUM(CASE WHEN pinyin_ok = 1 THEN 1 ELSE 0 END), 0) AS pinyin_correct
        FROM reviews
        GROUP BY mode
        """
    ):
        mode = row["mode"]
        if mode not in modes:
            continue
        modes[mode] = {
            "reviews": int(row["reviews"]),
            "again": int(row["again"]),
            "good": int(row["good"]),
            "today": 0,
            "unique_cards": int(row["unique_cards"]),
            "time_ms": int(row["time_ms"]),
            "hanzi": _accuracy_counts(row["hanzi_correct"], row["hanzi_checked"]),
            "pinyin": _accuracy_counts(row["pinyin_correct"], row["pinyin_checked"]),
        }
    for row in conn.execute(
        "SELECT mode, COUNT(*) AS cnt FROM reviews WHERE reviewed_at >= ? AND reviewed_at < ? GROUP BY mode",
        (today_start, tomorrow_start),
    ):
        if row["mode"] in modes:
            modes[row["mode"]]["today"] = int(row["cnt"])
    today_reviews = sum(modes[mode]["today"] for mode in PROGRESS_MODES)

    daily_buckets: dict[date, dict[str, int]] = {}
    for row in conn.execute(
        "SELECT reviewed_at, mode FROM reviews WHERE reviewed_at >= ? AND reviewed_at < ?",
        (range_start, tomorrow_start),
    ):
        day = _local_date_from_ms(row["reviewed_at"])
        bucket = daily_buckets.setdefault(day, {mode: 0 for mode in PROGRESS_MODES})
        if row["mode"] in bucket:
            bucket[row["mode"]] += 1
    daily: list[dict[str, Any]] = []
    range_reviews = 0
    for offset in range(days):
        day = range_start_day + timedelta(days=offset)
        bucket = daily_buckets.get(day) or {mode: 0 for mode in PROGRESS_MODES}
        total = sum(bucket[mode] for mode in PROGRESS_MODES)
        range_reviews += total
        daily.append({
            "date": day.isoformat(),
            "label": day.strftime("%d.%m"),
            "day": day.day,
            "writing": bucket["writing"],
            "anki": bucket["anki"],
            "total": total,
        })

    studied: set[date] = set()
    for row in conn.execute("SELECT reviewed_at FROM reviews"):
        studied.add(_local_date_from_ms(row["reviewed_at"]))
    streak = 0
    cursor = today if today in studied else today - timedelta(days=1)
    while cursor in studied:
        streak += 1
        cursor -= timedelta(days=1)
    best_streak = 0
    run = 0
    previous: date | None = None
    for day in sorted(studied):
        run = run + 1 if previous is not None and (day - previous).days == 1 else 1
        best_streak = max(best_streak, run)
        previous = day

    deck_reviews: dict[int, dict[str, dict[str, int]]] = {}
    for row in conn.execute(
        """
        SELECT c.deck_id AS deck_id, r.mode AS mode, COUNT(*) AS reviews,
               COALESCE(SUM(CASE WHEN r.rating = 'again' THEN 1 ELSE 0 END), 0) AS again,
               COALESCE(SUM(CASE WHEN r.rating = 'good' THEN 1 ELSE 0 END), 0) AS good
        FROM reviews r JOIN cards c ON c.id = r.card_id
        GROUP BY c.deck_id, r.mode
        """
    ):
        mode = row["mode"]
        if row["deck_id"] is None or mode not in PROGRESS_MODES:
            continue
        deck_reviews.setdefault(int(row["deck_id"]), {})[mode] = {
            "reviews": int(row["reviews"]),
            "again": int(row["again"]),
            "good": int(row["good"]),
        }
    decks: list[dict[str, Any]] = []
    for deck in list_decks(conn):
        per_mode = deck_reviews.get(int(deck["id"]), {})
        decks.append({
            "id": deck["id"],
            "slug": deck["slug"],
            "title": deck["title"],
            "builtin": deck["builtin"],
            "cards_count": deck["cards_count"],
            "modes": deck["modes"],
            "reviews": {
                mode: dict(per_mode.get(mode) or {"reviews": 0, "again": 0, "good": 0})
                for mode in PROGRESS_MODES
            },
        })

    recent: list[dict[str, Any]] = []
    for row in conn.execute(
        """
        SELECT r.id, r.card_id, r.mode, r.reviewed_at, r.rating, r.was_new, r.hanzi_ok, r.pinyin_ok,
               r.revealed, r.elapsed_ms, c.hanzi, c.ru, c.pinyin, c.deck_id,
               COALESCE(d.title, '') AS deck_title
        FROM reviews r
        JOIN cards c ON c.id = r.card_id
        LEFT JOIN decks d ON d.id = c.deck_id
        ORDER BY r.reviewed_at DESC, r.id DESC
        LIMIT 15
        """
    ):
        recent.append({
            "id": int(row["id"]),
            "card_id": int(row["card_id"]),
            "mode": row["mode"],
            "reviewed_at": int(row["reviewed_at"]),
            "rating": row["rating"],
            "was_new": bool(row["was_new"]),
            "hanzi_ok": row["hanzi_ok"],
            "pinyin_ok": row["pinyin_ok"],
            "revealed": bool(row["revealed"]),
            "elapsed_ms": row["elapsed_ms"],
            "hanzi": row["hanzi"],
            "ru": row["ru"],
            "pinyin": row["pinyin"],
            "deck_id": row["deck_id"],
            "deck_title": row["deck_title"],
        })

    return {
        "generated_at": now,
        "days": days,
        "today_start": today_start,
        "today": today_reviews,
        "range_reviews": range_reviews,
        "days_studied": len(studied),
        "streak": streak,
        "best_streak": best_streak,
        "totals": totals,
        "modes": modes,
        "daily": daily,
        "decks": decks,
        "recent": recent,
    }


def _meta_ints(conn: sqlite3.Connection) -> tuple[int, int]:
    meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
    try:
        supported = int(meta.get("supported_count", "0"))
    except ValueError:
        supported = 0
    try:
        seeded_at = int(meta.get("seeded_at", "0"))
    except ValueError:
        seeded_at = 0
    return supported, seeded_at


def get_deck_meta(conn: sqlite3.Connection) -> dict[str, Any]:
    """Facts about the built-in deck (kept for backwards compatibility)."""
    row = conn.execute("SELECT * FROM decks WHERE builtin = 1 ORDER BY id LIMIT 1").fetchone()
    if row is None:
        row = default_deck(conn)
    if row is None:
        return {"slug": "deck", "title": "Колода", "full_title": "Колода", "cards_count": 0,
                "supported_chars": 0, "seeded_at": 0, "id": None}
    deck = deck_summary(conn, row)
    supported, seeded_at = _meta_ints(conn)
    deck["supported_chars"] = supported
    deck["seeded_at"] = seeded_at
    return deck


def load_supported_chars() -> set[str]:
    data = json.loads(MMAH_PATH.read_text(encoding="utf-8"))
    return {entry[0] for entry in data["chars"]}


def load_audio_map() -> dict[tuple[str, str], str]:
    """Map (hanzi, pinyin_norm) of seeded words to their pronunciation MP3s.

    Word recordings are a property of the word itself, so a card keeps its audio
    as long as its hanzi and pinyin still match a seeded word.  Custom or edited
    cards with other answers simply have no audio.
    """
    seed = load_primary_seed()
    mapping: dict[tuple[str, str], str] = {}
    for card in seed.get("cards", []):
        audio = card.get("audio")
        if not isinstance(audio, str) or not audio:
            continue
        name = Path(audio).name
        if name != audio or not (AUDIO_DIR / name).is_file():
            continue
        key = (str(card.get("hanzi", "")).strip(), normalize_pinyin(str(card.get("pinyin", ""))))
        mapping[key] = name
    return mapping


# --------------------------------------------------------------------------
# Overview / queue
# --------------------------------------------------------------------------

def get_overview(conn: sqlite3.Connection, deck_id: int | None = None) -> dict[str, Any]:
    decks = list_decks(conn)
    supported, seeded_at = _meta_ints(conn)
    active: dict[str, Any] | None = None
    if decks:
        if deck_id is not None:
            active = next((deck for deck in decks if deck["id"] == deck_id), None)
        if active is None:
            active = decks[0]
        active = dict(active)
        active["supported_chars"] = supported
        active["seeded_at"] = seeded_at
    else:
        active = {"id": None, "slug": "deck", "title": "Колода", "full_title": "Колода",
                  "source_format": "", "source_file": "", "created_at": 0, "builtin": False,
                  "cards_count": 0, "new_count": 0, "learning_count": 0, "review_count": 0,
                  "due_count": 0, "suspended_count": 0, "modes": {mode: mode_stats_empty() for mode in PROGRESS_MODES},
                  "supported_chars": supported, "seeded_at": seeded_at}
    return {
        "total_cards": active["cards_count"],
        "settings": load_settings(conn),
        "deck": active,
        "decks": decks,
    }


def order_rows(rows: list[Any], order: str) -> list[Any]:
    """Apply the training card order to rows already sorted by idx ascending."""
    result = list(rows)
    if order == "reverse":
        result.reverse()
    elif order == "random":
        random.shuffle(result)
    return result


def daily_review_counts(conn: sqlite3.Connection, mode: str, timestamp_ms: int | None = None) -> tuple[int, int]:
    """Return (new cards introduced today, review cards studied today) for a mode.

    A new card consumes one new-card slot on its first rating of the day.  Its
    later learning steps today are not counted as reviews.  Review-state cards
    (and older learning cards) count once per card per day, so pressing
    «Снова» and seeing the card again does not consume a second review slot.
    """
    now = now_ms() if timestamp_ms is None else int(timestamp_ms)
    today = _local_date_from_ms(now)
    start = _day_start_ms(today)
    end = _day_start_ms(today + timedelta(days=1))
    new_done = int(conn.execute(
        """
        SELECT COUNT(*) FROM reviews
        WHERE mode = ? AND reviewed_at >= ? AND reviewed_at < ? AND was_new = 1
        """,
        (mode, start, end),
    ).fetchone()[0])
    review_done = int(conn.execute(
        """
        SELECT COUNT(DISTINCT r.card_id) FROM reviews r
        WHERE r.mode = ? AND r.reviewed_at >= ? AND r.reviewed_at < ? AND r.was_new = 0
          AND NOT EXISTS (
              SELECT 1 FROM reviews rn
              WHERE rn.card_id = r.card_id AND rn.mode = r.mode
                AND rn.reviewed_at >= ? AND rn.reviewed_at < ? AND rn.was_new = 1
          )
        """,
        (mode, start, end, start, end),
    ).fetchone()[0])
    return new_done, review_done


def build_queue_plan(
    conn: sqlite3.Connection,
    timestamp_ms: int | None = None,
    order: str = "random",
    deck_id: int | None = None,
    include_hanzi: bool = False,
    mode: str = "writing",
    new_limit: int = 0,
    review_limit: int = 0,
    ignore_limits: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build the SRS queue together with daily-limit metadata.

    Learning/relearning cards that are due are always included.  Due review
    cards are bounded by ``review_limit`` and new cards by ``new_limit`` (0
    means unlimited).  Limits are global per mode and local calendar day;
    ``ignore_limits`` lifts them for one session («Продолжить сверх лимита»).
    """
    now = now_ms() if timestamp_ms is None else int(timestamp_ms)
    mode = normalize_progress_mode(mode, "writing") or "writing"
    deck_clause = " AND c.deck_id = ?" if deck_id is not None else ""
    deck_params: tuple[Any, ...] = (deck_id,) if deck_id is not None else ()
    due_rows = conn.execute(
        f"""
        SELECT c.id, c.ru, c.hanzi, p.state
        FROM progress p JOIN cards c ON c.id = p.card_id
        WHERE p.mode = ? AND p.suspended = 0 AND p.state IN ('learning', 'relearning', 'review')
          AND p.due_at <= ?{deck_clause}
        ORDER BY c.idx ASC, c.id ASC
        """,
        (mode, now, *deck_params),
    ).fetchall()
    new_rows = conn.execute(
        f"""
        SELECT c.id, c.ru, c.hanzi, p.state
        FROM progress p JOIN cards c ON c.id = p.card_id
        WHERE p.mode = ? AND p.suspended = 0 AND p.state = 'new'{deck_clause}
        ORDER BY c.idx ASC, c.id ASC
        """,
        (mode, *deck_params),
    ).fetchall()

    new_done, review_done = daily_review_counts(conn, mode, now)
    new_limit = max(0, int(new_limit or 0))
    review_limit = max(0, int(review_limit or 0))
    remaining_new = None if new_limit == 0 else max(0, new_limit - new_done)
    remaining_review = None if review_limit == 0 else max(0, review_limit - review_done)
    allow_new = None if ignore_limits else remaining_new
    allow_review = None if ignore_limits else remaining_review

    learning_rows = [row for row in due_rows if row["state"] in ("learning", "relearning")]
    review_rows = [row for row in due_rows if row["state"] == "review"]
    ordered_due = order_rows(learning_rows + review_rows, order)

    selected_due: list[sqlite3.Row] = []
    hidden_review = 0
    reviews_kept = 0
    for row in ordered_due:
        if row["state"] in ("learning", "relearning"):
            selected_due.append(row)
        elif allow_review is None or reviews_kept < allow_review:
            selected_due.append(row)
            reviews_kept += 1
        else:
            hidden_review += 1

    ordered_new = order_rows(new_rows, order)
    if allow_new is None:
        selected_new = ordered_new
    else:
        selected_new = ordered_new[:allow_new]
    hidden_new = len(ordered_new) - len(selected_new)

    def queue_item(row: sqlite3.Row, kind: str) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": row["id"],
            "ru": row["ru"],
            "char_count": len(row["hanzi"]),
            "kind": kind,
        }
        if include_hanzi:
            # Anki/Quizlet shows the hanzi on the question side (Writing must not
            # receive the answer before the check/reveal).
            item["hanzi"] = row["hanzi"]
        return item

    queue = [queue_item(row, "review") for row in selected_due]
    queue.extend(queue_item(row, "new") for row in selected_new)
    info: dict[str, Any] = {
        "new_limit": new_limit,
        "review_limit": review_limit,
        "new_done": new_done,
        "review_done": review_done,
        "new_remaining": remaining_new,
        "review_remaining": remaining_review,
        "new_available": len(ordered_new),
        "review_available": len(review_rows),
        "learning_available": len(learning_rows),
        "queue_new": len(selected_new),
        "queue_review": len(selected_due),
        "hidden_new": hidden_new,
        "hidden_review": hidden_review,
        "hidden_total": hidden_new + hidden_review,
        "ignored": bool(ignore_limits),
    }
    return queue, info


def build_queue(
    conn: sqlite3.Connection,
    timestamp_ms: int | None = None,
    order: str = "random",
    deck_id: int | None = None,
    include_hanzi: bool = False,
    mode: str = "writing",
    new_limit: int = 0,
    review_limit: int = 0,
    ignore_limits: bool = False,
) -> list[dict[str, Any]]:
    queue, _info = build_queue_plan(
        conn,
        timestamp_ms=timestamp_ms,
        order=order,
        deck_id=deck_id,
        include_hanzi=include_hanzi,
        mode=mode,
        new_limit=new_limit,
        review_limit=review_limit,
        ignore_limits=ignore_limits,
    )
    return queue


# --------------------------------------------------------------------------
# Grading
# --------------------------------------------------------------------------

def sanitize_candidates(raw: Any, length: int, limit: int = 8) -> list[list[str]]:
    result: list[list[str]] = []
    raw_list = raw if isinstance(raw, list) else []
    for index in range(length):
        cell = raw_list[index] if index < len(raw_list) else []
        if isinstance(cell, str):
            cell = [cell]
        if not isinstance(cell, list):
            cell = []
        clean: list[str] = []
        for item in cell:
            if not isinstance(item, str):
                continue
            char = unicodedata.normalize("NFC", item).strip()
            if len(char) == 1 and char not in clean:
                clean.append(char)
            if len(clean) >= limit:
                break
        result.append(clean)
    return result


def fetch_card(conn: sqlite3.Connection, card_id: int, mode: str = "writing") -> sqlite3.Row | None:
    mode = normalize_progress_mode(mode, "writing") or "writing"
    return conn.execute(
        """
        SELECT c.*,
               COALESCE(p.state, 'new') AS state,
               COALESCE(p.due_at, 0) AS due_at,
               COALESCE(p.interval_days, 0) AS interval_days,
               COALESCE(p.ease, 2.5) AS ease,
               COALESCE(p.reps, 0) AS reps,
               COALESCE(p.lapses, 0) AS lapses,
               COALESCE(p.remaining_steps, 0) AS remaining_steps,
               COALESCE(p.suspended, 0) AS suspended,
               p.last_review_at AS last_review_at,
               p.last_rating AS last_rating
        FROM cards c LEFT JOIN progress p ON p.card_id = c.id AND p.mode = ?
        WHERE c.id = ?
        """,
        (mode, card_id),
    ).fetchone()


def is_leech_card(lapses: Any, threshold: Any = None) -> bool:
    try:
        limit = int(DEFAULT_SETTINGS["leech_threshold"] if threshold is None else threshold)
        return int(lapses or 0) >= max(1, limit)
    except (TypeError, ValueError):
        return False


def default_progress_mode_payload() -> dict[str, Any]:
    return {
        "state": "new",
        "due_at": 0,
        "interval_days": 0.0,
        "ease": 2.5,
        "reps": 0,
        "lapses": 0,
        "remaining_steps": 0,
        "last_review_at": None,
        "suspended": False,
        "leech": False,
    }


def progress_mode_payload(row: sqlite3.Row | None, leech_threshold: Any = None) -> dict[str, Any]:
    if row is None:
        return default_progress_mode_payload()
    return {
        "state": row["state"],
        "due_at": row["due_at"],
        "interval_days": row["interval_days"],
        "ease": row["ease"],
        "reps": row["reps"],
        "lapses": row["lapses"],
        "remaining_steps": row["remaining_steps"],
        "last_review_at": row["last_review_at"],
        "suspended": bool(row["suspended"]),
        "leech": is_leech_card(row["lapses"], leech_threshold),
    }


def public_progress_payload(progress: dict[str, Any]) -> dict[str, Any]:
    return {
        "state": progress.get("state", "new"),
        "due_at": progress.get("due_at", 0),
        "interval_days": progress.get("interval_days", 0.0),
        "ease": progress.get("ease", 2.5),
        "reps": progress.get("reps", 0),
        "lapses": progress.get("lapses", 0),
        "remaining_steps": progress.get("remaining_steps", 0),
        "last_review_at": progress.get("last_review_at"),
        "suspended": bool(progress.get("suspended", 0)),
    }


def card_modes_payload(conn: sqlite3.Connection, card_id: int, leech_threshold: Any = None) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT mode, state, due_at, interval_days, ease, reps, lapses, remaining_steps, suspended, last_review_at FROM progress WHERE card_id = ?",
        (card_id,),
    ).fetchall()
    by_mode = {row["mode"]: progress_mode_payload(row, leech_threshold) for row in rows}
    return {mode: by_mode.get(mode, default_progress_mode_payload()) for mode in PROGRESS_MODES}


def progress_dict(card: sqlite3.Row) -> dict[str, Any]:
    keys = card.keys()
    return {
        "state": card["state"],
        "due_at": card["due_at"],
        "interval_days": card["interval_days"],
        "ease": card["ease"],
        "reps": card["reps"],
        "lapses": card["lapses"],
        "remaining_steps": card["remaining_steps"],
        "last_review_at": card["last_review_at"],
        "last_rating": card["last_rating"] if "last_rating" in keys else None,
        "suspended": int(card["suspended"]) if "suspended" in keys and card["suspended"] is not None else 0,
    }


def parse_progress_snapshot(raw: Any) -> dict[str, Any] | None:
    """Parse the ``prev_progress`` JSON stored with a review for undo."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    state = data.get("state")
    if state not in ("new", "learning", "review", "relearning"):
        return None
    try:
        due_at = max(0, int(data.get("due_at") or 0))
        interval_days = max(0.0, float(data.get("interval_days") or 0.0))
        ease = max(1.3, float(data.get("ease") or 2.5))
        reps = max(0, int(data.get("reps") or 0))
        lapses = max(0, int(data.get("lapses") or 0))
        remaining_steps = max(0, int(data.get("remaining_steps") or 0))
        last_review_at = data.get("last_review_at")
        last_review_at = None if last_review_at is None else int(last_review_at)
    except (TypeError, ValueError):
        return None
    last_rating = data.get("last_rating")
    if last_rating not in RATINGS:
        last_rating = None
    return {
        "state": state,
        "due_at": due_at,
        "interval_days": interval_days,
        "ease": ease,
        "reps": reps,
        "lapses": lapses,
        "remaining_steps": remaining_steps,
        "last_review_at": last_review_at,
        "last_rating": last_rating,
        "suspended": 1 if data.get("suspended") else 0,
    }


def evaluate_answer(card: sqlite3.Row, pinyin_text: Any, raw_candidates: Any) -> dict[str, Any]:
    expected = card["hanzi"]
    candidates = sanitize_candidates(raw_candidates, len(expected))
    cells: list[dict[str, Any]] = []
    for index, expected_char in enumerate(expected):
        top = candidates[index]
        rank = top.index(expected_char) + 1 if expected_char in top else None
        if rank == 1:
            status = "correct"
        elif rank is not None and rank <= 5:
            status = "close"
        else:
            status = "wrong"
        cells.append(
            {
                "expected": expected_char,
                "recognized": top[0] if top else None,
                "top": top[:5],
                "rank": rank,
                "status": status,
            }
        )
    pinyin_input = pinyin_text if isinstance(pinyin_text, str) else ""
    pinyin_result = compare_pinyin(card["pinyin"], pinyin_input)
    hanzi_ok = all(cell["status"] == "correct" for cell in cells)
    pinyin_ok = pinyin_result["status"] == "correct"
    return {
        "hanzi_ok": hanzi_ok,
        "pinyin_ok": pinyin_ok,
        "all_ok": hanzi_ok and pinyin_ok,
        "cells": cells,
        "pinyin": pinyin_result,
    }


def evaluate_pinyin_only(card: sqlite3.Row, pinyin_text: Any) -> dict[str, Any]:
    """Anki/Quizlet check: the user typed pinyin, hanzi are not tested."""
    pinyin_input = pinyin_text if isinstance(pinyin_text, str) else ""
    pinyin_result = compare_pinyin(card["pinyin"], pinyin_input)
    pinyin_ok = pinyin_result["status"] == "correct"
    return {
        "hanzi_ok": None,
        "pinyin_ok": pinyin_ok,
        "all_ok": False,
        "cells": [],
        "pinyin": pinyin_result,
    }


def audio_url_for(hanzi: str, pinyin_norm: str) -> str | None:
    """Return the public URL of a word's pronunciation recording, if any."""
    audio_map: dict[tuple[str, str], str] = current_app.config.get("AUDIO_MAP", {})
    audio = audio_map.get((hanzi, pinyin_norm))
    return f"/static/audio/{audio}" if audio else None


def audio_file_url(rel: str | None) -> str | None:
    """Public URL of a recording stored under static/audio, if the file exists."""
    if not rel:
        return None
    path = Path(str(rel))
    if path.is_absolute() or ".." in path.parts:
        return None
    key = "/".join(path.parts)
    # Imported decks are immutable between import/delete, so cache the many
    # per-card existence checks (the cards list can contain thousands of rows).
    cache = current_app.config.get("AUDIO_FILE_CACHE") if has_app_context() else None
    if cache is not None and key in cache:
        exists = cache[key]
    else:
        exists = (AUDIO_DIR / path).is_file()
        if cache is not None:
            cache[key] = exists
    if not exists:
        return None
    return "/static/audio/" + "/".join(urllib.parse.quote(part) for part in path.parts)


def _row_value(card: Any, key: str) -> str:
    try:
        value = card[key]
    except (KeyError, IndexError, TypeError):
        return ""
    return "" if value is None else str(value)


def card_audio_url(card: Any) -> str | None:
    """Word pronunciation: per-deck recording first, bundled seed recording second."""
    url = audio_file_url(_row_value(card, "word_audio"))
    if url:
        return url
    return audio_url_for(card["hanzi"], card["pinyin_norm"])


def example_payload(card: Any) -> dict[str, Any]:
    return {
        "hanzi": _row_value(card, "example_hanzi"),
        "pinyin": _row_value(card, "example_pinyin"),
        "ru": _row_value(card, "example_ru"),
        "en": _row_value(card, "example_en"),
        "audio": audio_file_url(_row_value(card, "example_audio")),
    }


def card_payload(card: Any) -> dict[str, Any]:
    payload = dict(card)
    payload.pop("word_audio", None)
    payload.pop("example_audio", None)
    payload["audio"] = card_audio_url(card)
    payload["char_count"] = len(card["hanzi"])
    payload["example"] = example_payload(card)
    return payload


def answer_payload(card: sqlite3.Row) -> dict[str, Any]:
    example = example_payload(card)
    return {
        "ru": card["ru"],
        "hanzi": card["hanzi"],
        "pinyin": card["pinyin"],
        "pinyin_plain": pinyin_plain(card["pinyin"], keep_spaces=True),
        "audio": card_audio_url(card),
        "example": example,
        "context_words": segment_context_words(
            example["hanzi"],
            target=str(card["hanzi"] or ""),
            target_entry={
                "pinyin": str(card["pinyin"] or ""),
                "meaning": str(card["ru"] or ""),
            },
        ),
    }


def validate_card_payload(data: Any, supported_chars: set[str]) -> tuple[dict[str, str] | None, str | None]:
    if not isinstance(data, dict):
        return None, "Некорректные данные карточки."
    ru = re.sub(r"\s+", " ", str(data.get("ru") or "")).strip()
    hanzi = re.sub(r"\s+", "", unicodedata.normalize("NFC", str(data.get("hanzi") or ""))).strip()
    pinyin_raw = str(data.get("pinyin") or "").strip()

    if not ru:
        return None, "Введите слово или фразу на русском."
    if len(ru) > 140:
        return None, "Русский текст слишком длинный (максимум 140 символов)."
    if CJK_ANY_RE.search(ru):
        return None, "В русском промпте не должно быть иероглифов — иначе ответ будет виден."
    if not hanzi:
        return None, "Введите иероглифы."
    if not CJK_RE.match(hanzi) or len(hanzi) > 6:
        return None, "Иероглифы: только китайские символы, от 1 до 6 штук (без пробелов и знаков)."
    missing = [ch for ch in hanzi if ch not in supported_chars]
    if missing:
        return None, "Эти иероглифы не поддерживаются распознаванием: " + " ".join(missing)
    if not pinyin_raw:
        return None, "Введите пиньинь."
    if len(pinyin_raw) > 120:
        return None, "Пиньинь слишком длинный."
    pinyin = numeric_pinyin_to_marks(pinyin_raw)
    if not pinyin or not re.search(r"[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]", pinyin):
        return None, "Пиньинь должен содержать латинские буквы (можно с цифрами тонов 1–5)."
    if not PINYIN_CHARS_RE.match(pinyin):
        return None, "Пиньинь может содержать только латинские буквы, знаки тонов, пробелы и апострофы."
    norm = normalize_pinyin(pinyin)
    if not re.search(r"[a-zü]", norm):
        return None, "Пиньинь должен содержать хотя бы одну гласную."
    return {"ru": ru, "hanzi": hanzi, "pinyin": display_pinyin(pinyin), "pinyin_norm": norm}, None


# --------------------------------------------------------------------------
# Character components (Make Me a Hanzi + cached Russian glosses)
# --------------------------------------------------------------------------

def dedupe_meaning(value: Any) -> str:
    """Remove repeated Russian glosses from a component meaning string.

    Glosses are separated by commas inside a sense group and by semicolons
    between groups; the first spelling of each token wins.  Tokens are compared
    case-insensitively with ё/е unified so "человек, человек; люди" becomes
    "человек; люди" while the original grouping stays readable.
    """
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", str(value or ""))
    text = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
    if not text:
        return ""
    groups: list[str] = []
    seen: set[str] = set()
    for group in text.split(";"):
        items: list[str] = []
        for item in group.split(","):
            item = re.sub(r"\s+", " ", item).strip()
            if not item:
                continue
            key = item.casefold().replace("ё", "е")
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
        if items:
            groups.append(", ".join(items))
    return "; ".join(groups)


def load_components() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(COMPONENTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    chars = data.get("chars") if isinstance(data, dict) else None
    if not isinstance(chars, dict):
        return {}
    for entry in chars.values():
        if isinstance(entry, dict) and "d" in entry:
            entry["d"] = dedupe_meaning(entry.get("d"))
    return chars


def load_translations() -> dict[str, str]:
    """Russian translations for Chinese glosses and example sentences."""
    return load_embedded_translations()


def parse_ids(seq: str, pos: int = 0) -> tuple[Any, int]:
    """Parse an ideographic description sequence into nested tuples.

    Returns ``(char, pos)`` for a single glyph, ``(None, pos)`` for an unknown
    part (``？``) and ``((operator, [children...]), pos)`` for a structure.
    """
    if pos >= len(seq):
        return None, pos
    ch = seq[pos]
    if ch in IDS_OPS:
        arity = IDS_OPS[ch][0]
        pos += 1
        children = []
        for _ in range(arity):
            child, pos = parse_ids(seq, pos)
            children.append(child)
        return (ch, children), pos
    if ch in UNKNOWN_PARTS:
        return None, pos + 1
    return ch, pos + 1


def _ids_leaves(node: Any) -> list[str]:
    if node is None:
        return []
    if isinstance(node, str):
        return [node]
    leaves: list[str] = []
    for child in node[1]:
        leaves.extend(_ids_leaves(child))
    return leaves


def _ids_unknown(node: Any) -> int:
    if node is None:
        return 1
    if isinstance(node, str):
        return 0
    return sum(_ids_unknown(child) for child in node[1])


def describe_component(ch: str, components: dict[str, Any]) -> dict[str, Any]:
    entry = components.get(ch) or {}
    return {
        "char": ch,
        "pinyin": str(entry.get("p") or ""),
        "meaning": dedupe_meaning(entry.get("d")),
        "radical": str(entry.get("r") or ""),
        "decomposable": bool(entry.get("dec")),
    }


def components_payload(ch: str, components: dict[str, Any]) -> dict[str, Any] | None:
    """Describe a character and the parts it is built from."""
    entry = components.get(ch)
    if entry is None:
        return None
    decomposition = str(entry.get("dec") or "")
    operator = ""
    operator_label = ""
    parts: list[dict[str, Any]] = []
    unknown_parts = 0
    effective_dec = ""
    if decomposition:
        node, pos = parse_ids(decomposition, 0)
        if pos != len(decomposition):
            node = None
            unknown_parts = 1
        if isinstance(node, tuple):
            operator = node[0]
            operator_label = IDS_OPS.get(operator, ("", ""))[1]
            for leaf in _ids_leaves(node):
                if leaf in components:
                    parts.append(describe_component(leaf, components))
                else:
                    unknown_parts += 1
            unknown_parts += _ids_unknown(node)
            effective_dec = decomposition
        else:
            for leaf in decomposition:
                if leaf in components:
                    parts.append(describe_component(leaf, components))
                elif leaf not in UNKNOWN_PARTS:
                    unknown_parts += 1
            effective_dec = decomposition if parts else ""
    radical = str(entry.get("r") or "")
    return {
        "char": ch,
        "pinyin": str(entry.get("p") or ""),
        "meaning": dedupe_meaning(entry.get("d")),
        "radical": radical,
        "radical_info": describe_component(radical, components) if radical else None,
        "decomposition": effective_dec,
        "operator": operator,
        "operator_label": operator_label,
        "components": parts,
        "unknown_parts": unknown_parts,
    }


# --------------------------------------------------------------------------
# Word segmentation for context sentences
# --------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_word_data() -> dict[str, Any]:
    """Dictionary of card words, extra dictionary words and segmentation costs.

    The card word meanings are the curated Russian prompts from the bundled
    HSKStory decks.  Additional common words from ``kai_dictionary.py`` (for
    example 后边 or 买到, which are not card prompts) bring their pinyin and
    Russian gloss.  Segmentation uses the unified jieba-frequency cost table
    bundled in ``kai_dictionary.py`` (single CJK characters plus allowed
    multi-character words); single characters absent from that table fall
    back to components.json for display and ``UNKNOWN_CHAR_COST`` for DP.
    """
    cards: list[dict[str, Any]] = []
    for seed in bundled_seeds():
        cards.extend(seed.get("cards") or ())
    return build_word_data(cards, load_components(), load_extra_words(), load_word_costs())


def segment_context_words(
    text: str,
    target: str = "",
    target_entry: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Split a context sentence into words with pinyin and Russian meanings.

    Thin wrapper around :func:`context_words.segment_context_words` that
    supplies the cached dictionary data.
    """
    return _segment_context_words(text, target, target_entry, data=load_word_data())


# --------------------------------------------------------------------------
# Decks & import helpers
# --------------------------------------------------------------------------

def unique_deck_title(conn: sqlite3.Connection, base: str) -> str:
    base = re.sub(r"\s+", " ", base or "").strip()[:120] or "Импортированная колода"
    title = base
    n = 2
    while conn.execute("SELECT 1 FROM decks WHERE title = ?", (title,)).fetchone():
        title = f"{base} ({n})"
        n += 1
    return title


def _new_deck_slug() -> str:
    return f"imported-{now_ms()}-{random.randrange(1 << 30):08x}"


def import_apkg_into_db(
    conn: sqlite3.Connection,
    app: Flask,
    source: bytes | str | Path,
    filename: str,
) -> dict[str, Any]:
    """Parse an Anki package, store it as a new deck and write its media.

    ``source`` is either the raw archive bytes or a path to a temporary file
    with the uploaded package.  Raises ApkgError for user-facing problems;
    raises OSError when the media cannot be written to disk (the transaction
    is rolled back by the caller).
    """
    parsed = parse_apkg(
        source,
        filename,
        translations=app.config.get("RU_TRANSLATIONS") or {},
        supported_chars=app.config["SUPPORTED_CHARS"],
        tmp_root=DATA_DIR / "tmp",
    )
    stamp = now_ms()
    media_dir: Path | None = None
    try:
        with conn:
            title = unique_deck_title(conn, parsed.deck_name or Path(filename).stem or "Импортированная колода")
            cur = conn.execute(
                """INSERT INTO decks (slug, title, full_title, source_format, source_file, created_at, builtin)
                   VALUES (?, ?, ?, ?, ?, ?, 0)""",
                (_new_deck_slug(), title, title, "Anki (.apkg)", filename, stamp),
            )
            deck_id = int(cur.lastrowid)
            if parsed.media:
                media_dir = DECKS_AUDIO_DIR / str(deck_id)
                media_dir.mkdir(parents=True, exist_ok=True)
                for rel, staged in parsed.media.items():
                    name = Path(rel).name
                    if not name or name != rel or ".." in Path(rel).parts:
                        continue
                    shutil.copyfile(staged, media_dir / name)
            for card in parsed.cards:
                word_name = card.get("audio_name")
                example_name = card.get("example_audio_name")
                word_rel = f"decks/{deck_id}/{word_name}" if word_name else ""
                example_rel = f"decks/{deck_id}/{example_name}" if example_name else ""
                inserted = conn.execute(
                    """INSERT INTO cards (deck_id, idx, ru, hanzi, pinyin, pinyin_norm, en,
                                          example_hanzi, example_pinyin, example_en, example_ru,
                                          example_audio, word_audio, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        deck_id,
                        int(card["idx"]),
                        card["ru"],
                        card["hanzi"],
                        card["pinyin"],
                        card["pinyin_norm"],
                        str(card.get("en") or ""),
                        str(card.get("example_hanzi") or ""),
                        str(card.get("example_pinyin") or ""),
                        str(card.get("example_en") or ""),
                        str(card.get("example_ru") or ""),
                        example_rel,
                        word_rel,
                        stamp,
                        stamp,
                    ),
                )
                _insert_progress_modes(conn, int(inserted.lastrowid))
    except Exception:
        if media_dir is not None and media_dir.exists():
            shutil.rmtree(media_dir, ignore_errors=True)
        raise
    finally:
        parsed.cleanup()
    row = get_deck(conn, deck_id)
    cache = app.config.get("AUDIO_FILE_CACHE")
    if isinstance(cache, dict):
        cache.clear()
    return {
        "deck": deck_summary(conn, row),
        "imported": len(parsed.cards),
        "skipped_count": len(parsed.skipped),
        "skipped": parsed.skipped[:25],
        "total_notes": parsed.total_notes,
    }


# --------------------------------------------------------------------------
# Backups and CSV export
# --------------------------------------------------------------------------

EXPORT_NAME_RE = re.compile(r"^kai-cards-(?:all|deck-\d+)-\d{8}-\d{6}(?:-\d+)?\.csv$")
CSV_DELIMITER = ";"
CSV_HEADERS = (
    "Колода",
    "№",
    "Слово",
    "Иероглифы",
    "Пиньинь",
    "Пример",
    "Пример (пиньинь)",
    "Пример (перевод)",
    "Writing: статус",
    "Writing: срок",
    "Writing: интервал (дни)",
    "Writing: лёгкость",
    "Writing: повторов",
    "Writing: срывов",
    "Writing: отложена",
    "Writing: трудная",
    "Anki/Quizlet: статус",
    "Anki/Quizlet: срок",
    "Anki/Quizlet: интервал (дни)",
    "Anki/Quizlet: лёгкость",
    "Anki/Quizlet: повторов",
    "Anki/Quizlet: срывов",
    "Anki/Quizlet: отложена",
    "Anki/Quizlet: трудная",
)
CSV_STATE_LABELS = {
    "new": "Новая",
    "learning": "Изучается",
    "relearning": "Повторное изучение",
    "review": "Повторение",
}


def _unique_dated_path(directory: Path, prefix: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = directory / f"{prefix}-{stamp}{suffix}"
    index = 2
    while candidate.exists():
        candidate = directory / f"{prefix}-{stamp}-{index}{suffix}"
        index += 1
    return candidate


def _file_entry(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": path.name,
        "size": int(stat.st_size),
        "created_at": int(stat.st_mtime * 1000),
    }


def _list_dated_files(directory: str | Path, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    folder = Path(directory)
    if not folder.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in folder.iterdir():
        if not path.is_file() or not pattern.match(path.name):
            continue
        try:
            entries.append(_file_entry(path))
        except OSError:
            continue
    entries.sort(key=lambda item: (item["created_at"], item["name"]), reverse=True)
    return entries


def list_exports(directory: str | Path) -> list[dict[str, Any]]:
    return _list_dated_files(directory, EXPORT_NAME_RE)


def _dated_file_path(directory: str | Path, name: str, pattern: re.Pattern[str]) -> Path | None:
    if not isinstance(name, str) or not pattern.match(name):
        return None
    path = Path(directory) / name
    return path if path.is_file() else None


def _csv_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return text if text and text != "-0" else "0"


def _csv_due(value: Any) -> str:
    try:
        ms = int(value or 0)
    except (TypeError, ValueError):
        return ""
    if ms <= 0:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M")


def _csv_yes_no(flag: Any) -> str:
    return "да" if flag else "нет"


def build_cards_csv(conn: sqlite3.Connection, deck_id: int | None = None) -> tuple[bytes, int]:
    """Build a UTF-8 (BOM) semicolon-separated CSV of cards and both modes."""
    threshold = load_settings(conn)["leech_threshold"]
    sql = """
        SELECT c.id, c.deck_id, c.idx, c.ru, c.hanzi, c.pinyin,
               c.example_hanzi, c.example_pinyin, c.example_ru,
               COALESCE(d.title, 'Без колоды') AS deck_title,
               pw.state AS w_state, pw.due_at AS w_due_at, pw.interval_days AS w_interval_days,
               pw.ease AS w_ease, pw.reps AS w_reps, pw.lapses AS w_lapses, pw.suspended AS w_suspended,
               pa.state AS a_state, pa.due_at AS a_due_at, pa.interval_days AS a_interval_days,
               pa.ease AS a_ease, pa.reps AS a_reps, pa.lapses AS a_lapses, pa.suspended AS a_suspended
        FROM cards c
        LEFT JOIN decks d ON d.id = c.deck_id
        LEFT JOIN progress pw ON pw.card_id = c.id AND pw.mode = 'writing'
        LEFT JOIN progress pa ON pa.card_id = c.id AND pa.mode = 'anki'
    """
    params: tuple[Any, ...] = ()
    if deck_id is not None:
        sql += " WHERE c.deck_id = ? ORDER BY c.idx ASC, c.id ASC"
        params = (deck_id,)
    else:
        sql += " ORDER BY (c.deck_id IS NULL) ASC, c.deck_id ASC, c.idx ASC, c.id ASC"
    buffer = io.StringIO()
    writer = csv.writer(
        buffer, delimiter=CSV_DELIMITER, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
    )
    writer.writerow(CSV_HEADERS)
    count = 0
    for row in conn.execute(sql, params):
        w_state = row["w_state"] or "new"
        a_state = row["a_state"] or "new"
        w_lapses = int(row["w_lapses"] or 0)
        a_lapses = int(row["a_lapses"] or 0)
        writer.writerow(
            [
                row["deck_title"] if row["deck_id"] is not None else "Без колоды",
                int(row["idx"]),
                row["ru"],
                row["hanzi"],
                row["pinyin"],
                row["example_hanzi"] or "",
                row["example_pinyin"] or "",
                row["example_ru"] or "",
                CSV_STATE_LABELS.get(w_state, w_state),
                _csv_due(row["w_due_at"]),
                _csv_number(row["w_interval_days"]),
                _csv_number(row["w_ease"] if row["w_ease"] is not None else 2.5),
                int(row["w_reps"] or 0),
                w_lapses,
                _csv_yes_no(row["w_suspended"]),
                _csv_yes_no(is_leech_card(w_lapses, threshold)),
                CSV_STATE_LABELS.get(a_state, a_state),
                _csv_due(row["a_due_at"]),
                _csv_number(row["a_interval_days"]),
                _csv_number(row["a_ease"] if row["a_ease"] is not None else 2.5),
                int(row["a_reps"] or 0),
                a_lapses,
                _csv_yes_no(row["a_suspended"]),
                _csv_yes_no(is_leech_card(a_lapses, threshold)),
            ]
        )
        count += 1
    return ("\ufeff" + buffer.getvalue()).encode("utf-8"), count


def create_cards_export(
    conn: sqlite3.Connection, export_dir: str | Path, deck_id: int | None = None
) -> dict[str, Any]:
    folder = Path(export_dir)
    prefix = "kai-cards-all" if deck_id is None else f"kai-cards-deck-{deck_id}"
    data, rows = build_cards_csv(conn, deck_id)
    target = _unique_dated_path(folder, prefix, ".csv")
    try:
        target.write_bytes(data)
    except OSError:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    entry = _file_entry(target)
    entry["rows"] = rows
    return entry


# --------------------------------------------------------------------------
# Host / Origin guard for the local API
# --------------------------------------------------------------------------

PUBLIC_HOSTS = {"xn--80aqe.site", "www.xn--80aqe.site", "каи.site", "www.каи.site"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS"}


def _configured_allowed_hosts() -> set[str]:
    raw = os.environ.get("KAI_ALLOWED_HOSTS") or ""
    return {item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()}


def _host_only(value: str | None) -> str:
    text = (value or "").strip().lower()
    if not text:
        return ""
    try:
        parsed = urllib.parse.urlsplit(text if "://" in text else "//" + text)
        return (parsed.hostname or "").rstrip(".")
    except ValueError:
        return ""


def _host_port(value: str | None) -> int | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = urllib.parse.urlsplit(text if "://" in text else "//" + text)
        return parsed.port
    except ValueError:
        return None


def _proxy_requested(headers) -> bool:
    # Cloudflare Tunnel and similar reverse proxies add their own headers;
    # a browser page doing DNS rebinding cannot forge them without a CORS
    # preflight, which this server never approves.
    return bool(headers.get("CF-Ray") or headers.get("CF-Connecting-IP") or headers.get("X-Forwarded-Host"))


def _allowed_request_host(hostname: str, headers) -> bool:
    if not hostname:
        return False
    if hostname in LOCAL_HOSTS or hostname in PUBLIC_HOSTS or hostname in _configured_allowed_hosts():
        return True
    # Cloudflare quick tunnels use random *.trycloudflare.com hostnames.
    if hostname.endswith(".trycloudflare.com"):
        return True
    return _proxy_requested(headers)


def _same_site_host(origin_host: str, request_host: str, origin_port: int | None, request_port: int | None) -> bool:
    if not origin_host or not request_host:
        return False
    # Explicit ports on both sides must match; a missing port usually means a
    # default port or a proxy that terminated HTTPS, so it is not compared.
    if origin_port is not None and request_port is not None and origin_port != request_port:
        return False
    if origin_host == request_host:
        return True
    if origin_host.removeprefix("www.") == request_host.removeprefix("www."):
        return True
    if origin_host in LOCAL_HOSTS and request_host in LOCAL_HOSTS:
        return True
    return False


def guard_host_and_origin(req) -> str | None:
    """Return a Russian error for a forbidden Host/Origin, or None.

    Host must be loopback, the canonical public domain, a Cloudflare tunnel
    hostname or listed in ``KAI_ALLOWED_HOSTS``.  State-changing requests
    with Origin/Referer must come from the same site; local tools that send
    neither header (tests, curl) and same-origin app requests pass.
    """
    request_host = _host_only(req.host)
    if not _allowed_request_host(request_host, req.headers):
        return "Запрос с недопустимого адреса хоста отклонён."
    if req.method.upper() in SAFE_HTTP_METHODS:
        return None
    fetch_site = (req.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if fetch_site == "cross-site":
        return "Межсайтовый запрос отклонён."
    source = (req.headers.get("Origin") or req.headers.get("Referer") or "").strip()
    if not source:
        return None
    if source.lower() == "null":
        return "Запрос из неизвестного источника отклонён."
    try:
        parsed = urllib.parse.urlsplit(source)
    except ValueError:
        return "Некорректный источник запроса."
    if parsed.scheme not in ("http", "https"):
        return "Недопустимый источник запроса."
    origin_host = (parsed.hostname or "").lower().rstrip(".")
    if _same_site_host(origin_host, request_host, parsed.port, _host_port(req.host)):
        return None
    # Proxies that rewrite Host: allow our public hostnames when the request
    # actually passed through a tunnel/reverse proxy.
    if _proxy_requested(req.headers) and origin_host in (PUBLIC_HOSTS | _configured_allowed_hosts()):
        return None
    return "Запрос с чужого сайта отклонён."


# --------------------------------------------------------------------------
# App factory & routes
# --------------------------------------------------------------------------

def create_app(db_path: str | Path | None = None) -> Flask:
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR / "static"),
        template_folder=str(BASE_DIR / "templates"),
    )
    app.config["DB_PATH"] = str(
        db_path or os.environ.get("KAI_DB") or os.environ.get("HANZIDRAW_DB") or DEFAULT_DB
    )
    app.config["BACKUP_DIR"] = str(Path(app.config["DB_PATH"]).resolve().parent / "backups")
    app.config["EXPORT_DIR"] = str(Path(app.config["DB_PATH"]).resolve().parent / "exports")
    app.config["UPDATE_DIR"] = str(Path(app.config["DB_PATH"]).resolve().parent / "updates")
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config["SUPPORTED_CHARS"] = load_supported_chars()
    app.config["AUDIO_FILE_CACHE"] = {}
    # Heavy indexes and dictionaries (Russian translations, component data,
    # seed audio map) are loaded on first use instead of slowing every start.
    app.config = LazyConfig(app.config, {
        "AUDIO_MAP": load_audio_map,
        "COMPONENTS": load_components,
        "RU_TRANSLATIONS": load_translations,
    })
    app.json.ensure_ascii = False
    app.config["UPDATE_SERVICE"] = UpdateService(
        APP_VERSION,
        updates_dir=app.config["UPDATE_DIR"],
        app_dir=BASE_DIR,
        repo=(os.environ.get("KAI_UPDATE_REPO") or "kayamaraja/Kai").strip(),
        feed_url=(os.environ.get("KAI_UPDATE_FEED_URL") or "").strip() or None,
    )

    HW_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    init_db(app.config["DB_PATH"])
    conn = connect_db(app.config["DB_PATH"])
    try:
        supported_value = str(len(app.config["SUPPORTED_CHARS"]))
        row = conn.execute("SELECT value FROM meta WHERE key = 'supported_count'").fetchone()
        if row is None or row["value"] != supported_value:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('supported_count', ?)",
                    (supported_value,),
                )
    finally:
        conn.close()
    app.teardown_appcontext(close_db)

    @app.before_request
    def redirect_www_to_apex():
        # The canonical public address is the bare Cyrillic/IDN domain:
        # www.xn--80aqe.site (or www.каи.site) -> xn--80aqe.site, 308.
        host = (request.host or "").split(":", 1)[0].lower()
        if host.startswith("www."):
            target = "https://" + host[4:] + request.full_path.rstrip("?")
            return redirect(target, code=308)

    @app.before_request
    def protect_local_api():
        problem = guard_host_and_origin(request)
        if problem:
            return jsonify({"error": problem}), 403

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return render_template("index.html", app_version=APP_VERSION, platform=detect_platform())

    # ------------------------------------------------------------------- api
    @app.get("/api/overview")
    def api_overview():
        conn = get_db()
        deck_id = None
        raw = request.args.get("deck_id")
        if raw not in (None, ""):
            try:
                deck_id = int(raw)
            except ValueError:
                deck_id = None
        return jsonify(get_overview(conn, deck_id))

    @app.get("/api/decks")
    def api_decks_list():
        conn = get_db()
        decks = list_decks(conn)
        return jsonify({
            "decks": decks,
            "default_deck_id": decks[0]["id"] if decks else None,
        })

    @app.post("/api/decks/import")
    def api_decks_import():
        upload = request.files.get("file")
        if upload is None or not (upload.filename or "").strip():
            return jsonify({"error": "Файл не выбран."}), 400
        filename = Path(upload.filename).name.strip()
        if not filename.lower().endswith(".apkg"):
            return jsonify({"error": "Выберите файл колоды Anki (.apkg)."}), 400
        # Stream the upload to a temporary file instead of keeping the whole
        # (up to 150 MB) archive in memory.
        upload_dir = DATA_DIR / "tmp"
        upload_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="kai_upload_", suffix=".apkg", dir=upload_dir)
        tmp_path = Path(tmp_name)
        try:
            total = 0
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = upload.stream.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_IMPORT_BYTES:
                        return jsonify({"error": "Файл слишком большой (максимум 150 МБ)."}), 400
                    out.write(chunk)
            if total == 0:
                return jsonify({"error": "Файл пустой."}), 400
            conn = get_db()
            try:
                result = import_apkg_into_db(conn, app, tmp_path, filename)
            except ApkgError as exc:
                return jsonify({"error": str(exc)}), 400
            except OSError:
                app.logger.exception("Не удалось сохранить файлы импортированной колоды")
                return jsonify({"error": "Не удалось сохранить файлы колоды на диск."}), 500
            return jsonify(result), 201
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    @app.delete("/api/decks/<int:deck_id>")
    def api_decks_delete(deck_id: int):
        conn = get_db()
        row = get_deck(conn, deck_id)
        if row is None:
            return jsonify({"error": "Колода не найдена."}), 404
        if row["builtin"]:
            return jsonify({"error": "Встроенную колоду нельзя удалить."}), 400
        with conn:
            conn.execute("DELETE FROM cards WHERE deck_id = ?", (deck_id,))
            conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
        media_dir = (DECKS_AUDIO_DIR / str(deck_id)).resolve()
        try:
            if media_dir.is_dir() and DECKS_AUDIO_DIR.resolve() in media_dir.parents:
                shutil.rmtree(media_dir)
        except OSError:
            app.logger.warning("Не удалось удалить файлы колоды %s", deck_id)
        cache = app.config.get("AUDIO_FILE_CACHE")
        if isinstance(cache, dict):
            cache.clear()
        return jsonify({"deleted": True, "id": deck_id})

    @app.post("/api/decks/<int:deck_id>/reset")
    def api_decks_reset(deck_id: int):
        conn = get_db()
        row = get_deck(conn, deck_id)
        if row is None:
            return jsonify({"error": "Колода не найдена."}), 404
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            body = {}
        raw_mode = request.args.get("mode")
        if raw_mode is None:
            raw_mode = body.get("mode")
        mode = normalize_progress_mode(raw_mode)
        if mode is None:
            return jsonify({"error": "Укажите режим сброса: writing или anki."}), 400
        with conn:
            cur = conn.execute(
                """
                UPDATE progress
                SET state = 'new', due_at = 0, interval_days = 0, ease = 2.5, reps = 0, lapses = 0,
                    remaining_steps = 0, last_review_at = NULL, last_rating = NULL, suspended = 0
                WHERE mode = ? AND card_id IN (SELECT id FROM cards WHERE deck_id = ?)
                """,
                (mode, deck_id),
            )
        return jsonify({
            "deck_id": deck_id,
            "mode": mode,
            "reset": cur.rowcount,
            "deck": deck_summary(conn, row),
        })

    # ------------------------------------------------- backups and exports
    @app.get("/api/backups")
    def api_backups_list():
        folder = Path(current_app.config["BACKUP_DIR"])
        return jsonify({"backups": list_backups(folder), "dir": str(folder)})

    @app.post("/api/backups")
    def api_backups_create():
        folder = Path(current_app.config["BACKUP_DIR"])
        try:
            entry = create_backup(get_db(), folder, DECKS_AUDIO_DIR, app_version=APP_VERSION)
        except (OSError, sqlite3.Error):
            app.logger.exception("Не удалось создать резервную копию базы")
            return jsonify({"error": "Не удалось создать резервную копию базы."}), 500
        return jsonify({"backup": entry, "backups": list_backups(folder), "dir": str(folder)}), 201

    @app.get("/api/backups/<name>/download")
    def api_backup_download(name: str):
        path = _dated_file_path(current_app.config["BACKUP_DIR"], name, BACKUP_NAME_RE)
        if path is None:
            return jsonify({"error": "Резервная копия не найдена."}), 404
        return send_file(
            path,
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=path.name,
            max_age=0,
        )

    @app.delete("/api/backups/<name>")
    def api_backup_delete(name: str):
        folder = Path(current_app.config["BACKUP_DIR"])
        path = _dated_file_path(folder, name, BACKUP_NAME_RE)
        if path is None:
            return jsonify({"error": "Резервная копия не найдена."}), 404
        try:
            path.unlink()
        except OSError:
            app.logger.exception("Не удалось удалить резервную копию %s", name)
            return jsonify({"error": "Не удалось удалить резервную копию."}), 500
        return jsonify({
            "deleted": True,
            "name": name,
            "backups": list_backups(folder),
            "dir": str(folder),
        })

    @app.post("/api/backups/<name>/restore")
    def api_backup_restore(name: str):
        folder = Path(current_app.config["BACKUP_DIR"])
        path = _dated_file_path(folder, name, BACKUP_NAME_RE)
        if path is None:
            return jsonify({"error": "Резервная копия не найдена."}), 404
        problem = verify_backup_file(path)
        if problem:
            return jsonify({
                "error": "Резервная копия повреждена или не является базой Kai: " + problem
            }), 400
        conn = get_db()
        try:
            auto_backup = create_backup(conn, folder, DECKS_AUDIO_DIR, app_version=APP_VERSION)
        except (OSError, sqlite3.Error):
            app.logger.exception("Не удалось сохранить базу перед восстановлением")
            return jsonify({"error": "Не удалось сохранить текущую базу перед восстановлением."}), 500
        try:
            restored = restore_backup(conn, path, DECKS_AUDIO_DIR)
        except BackupError as exc:
            return jsonify({
                "error": "Резервная копия повреждена или не является базой Kai: " + str(exc)
            }), 400
        except (OSError, sqlite3.Error):
            app.logger.exception("Не удалось восстановить базу из копии %s", name)
            return jsonify({"error": "Не удалось восстановить базу и медиафайлы из резервной копии."}), 500
        close_db()
        cache = app.config.get("AUDIO_FILE_CACHE")
        if isinstance(cache, dict):
            cache.clear()
        try:
            init_db(current_app.config["DB_PATH"])
        except Exception:
            app.logger.exception("Не удалось применить миграции после восстановления")
            return jsonify({
                "error": "База восстановлена, но не удалось применить миграции. Перезапустите Kai."
            }), 500
        return jsonify({
            "restored": name,
            "auto_backup": auto_backup,
            "media_restored": restored["media_restored"],
            "media_files": restored["media_files"],
            "backups": list_backups(folder),
            "dir": str(folder),
        })

    @app.get("/api/export/cards.csv")
    def api_export_cards_csv():
        conn = get_db()
        deck_id = None
        raw_deck = request.args.get("deck_id")
        if raw_deck not in (None, ""):
            try:
                deck_id = int(raw_deck)
            except ValueError:
                return jsonify({"error": "Колода не найдена."}), 404
            if get_deck(conn, deck_id) is None:
                return jsonify({"error": "Колода не найдена."}), 404
        data, _rows = build_cards_csv(conn, deck_id)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        filename = "kai-cards-" + ("all" if deck_id is None else f"deck-{deck_id}") + f"-{stamp}.csv"
        response = Response(data, mimetype="text/csv")
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/exports")
    def api_exports_list():
        folder = Path(current_app.config["EXPORT_DIR"])
        return jsonify({"exports": list_exports(folder), "dir": str(folder)})

    @app.post("/api/exports/cards")
    def api_exports_cards():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            body = {}
        raw_deck = body.get("deck_id")
        conn = get_db()
        deck_id = None
        deck_title = "Все колоды"
        if raw_deck not in (None, ""):
            if isinstance(raw_deck, bool):
                return jsonify({"error": "Колода не найдена."}), 404
            try:
                deck_id = int(raw_deck)
            except (TypeError, ValueError):
                return jsonify({"error": "Колода не найдена."}), 404
            deck_row = get_deck(conn, deck_id)
            if deck_row is None:
                return jsonify({"error": "Колода не найдена."}), 404
            deck_title = deck_row["title"]
        folder = Path(current_app.config["EXPORT_DIR"])
        try:
            entry = create_cards_export(conn, folder, deck_id)
        except OSError:
            app.logger.exception("Не удалось сохранить экспорт CSV")
            return jsonify({"error": "Не удалось сохранить файл экспорта на диск."}), 500
        entry["deck_id"] = deck_id
        entry["deck_title"] = deck_title
        entry["download_url"] = f"/api/exports/{entry['name']}/download"
        return jsonify({
            "export": entry,
            "exports": list_exports(folder),
            "dir": str(folder),
        }), 201

    @app.get("/api/exports/<name>/download")
    def api_export_download(name: str):
        path = _dated_file_path(current_app.config["EXPORT_DIR"], name, EXPORT_NAME_RE)
        if path is None:
            return jsonify({"error": "Файл экспорта не найден."}), 404
        return send_file(
            path,
            mimetype="text/csv",
            as_attachment=True,
            download_name=path.name,
            max_age=0,
        )

    @app.delete("/api/exports/<name>")
    def api_export_delete(name: str):
        folder = Path(current_app.config["EXPORT_DIR"])
        path = _dated_file_path(folder, name, EXPORT_NAME_RE)
        if path is None:
            return jsonify({"error": "Файл экспорта не найден."}), 404
        try:
            path.unlink()
        except OSError:
            app.logger.exception("Не удалось удалить файл экспорта %s", name)
            return jsonify({"error": "Не удалось удалить файл экспорта."}), 500
        return jsonify({
            "deleted": True,
            "name": name,
            "exports": list_exports(folder),
            "dir": str(folder),
        })

    @app.get("/api/components/<char>")
    def api_components(char: str):
        if len(char) != 1 or not COMPONENT_CHAR_RE.match(char):
            return jsonify({"error": "Некорректный иероглиф."}), 400
        data = components_payload(char, app.config.get("COMPONENTS") or {})
        if data is None:
            return jsonify({"error": "Нет данных о составе этого иероглифа."}), 404
        return jsonify(data)

    # ------------------------------------------------------------------ updates
    def _update_service() -> UpdateService:
        return app.config["UPDATE_SERVICE"]

    @app.get("/api/update/status")
    def api_update_status():
        return jsonify(_update_service().status())

    @app.post("/api/update/check")
    def api_update_check():
        return jsonify(_update_service().check())

    @app.post("/api/update/download")
    def api_update_download():
        try:
            return jsonify(_update_service().start_download())
        except UpdateError as exc:
            return jsonify({"error": str(exc), "status": _update_service().status()}), 409

    @app.post("/api/update/install")
    def api_update_install():
        try:
            return jsonify(_update_service().install())
        except UpdateError as exc:
            return jsonify({"error": str(exc), "status": _update_service().status()}), 409

    @app.get("/api/settings")
    def api_settings_get():
        return jsonify(load_settings(get_db()))

    @app.put("/api/settings")
    def api_settings_put():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Некорректные данные."}), 400
        conn = get_db()
        current = load_settings(conn)

        theme = current["theme"]
        if "theme" in data:
            value = data["theme"]
            if not isinstance(value, str) or value.strip().lower() not in ALLOWED_THEMES:
                return jsonify({"error": "Выберите цвет темы из списка."}), 400
            theme = value.strip().lower()

        font = current["font"]
        if "font" in data:
            value = data["font"]
            if not isinstance(value, str) or value.strip().lower() not in ALLOWED_FONTS:
                return jsonify({"error": "Выберите шрифт из списка."}), 400
            font = value.strip().lower()

        hotkeys = {key: current[key] for key, _label in HOTKEY_LABELS}
        for key, label in HOTKEY_LABELS:
            if key in data:
                validated, error = validate_hotkey(data[key], f"Клавиша «{label}»")
                if error:
                    return jsonify({"error": error}), 400
                hotkeys[key] = validated
        for index, (key_a, label_a) in enumerate(HOTKEY_LABELS):
            for key_b, label_b in HOTKEY_LABELS[index + 1:]:
                if hotkeys[key_a] == hotkeys[key_b]:
                    return jsonify({"error": f"Клавиши «{label_a}» и «{label_b}» не должны совпадать."}), 400

        card_order = current["card_order"]
        if "card_order" in data:
            value = data["card_order"]
            if not isinstance(value, str) or value.strip().lower() not in ALLOWED_CARD_ORDERS:
                return jsonify({"error": "Выберите порядок карточек из списка."}), 400
            card_order = value.strip().lower()

        example_rate = current["example_rate"]
        if "example_rate" in data:
            value = data["example_rate"]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return jsonify({"error": "Выберите скорость озвучки предложений из списка."}), 400
            match = next((rate for rate in ALLOWED_EXAMPLE_RATES if abs(float(value) - rate) < 1e-6), None)
            if match is None:
                return jsonify({"error": "Выберите скорость озвучки предложений из списка."}), 400
            example_rate = match

        context_spoiler = current["context_spoiler"]
        if "context_spoiler" in data:
            value = data["context_spoiler"]
            if not isinstance(value, bool):
                return jsonify({"error": "Настройка спойлера принимает только значение «включено» или «выключено»."}), 400
            context_spoiler = value

        context_spoiler_pinyin = current["context_spoiler_pinyin"]
        if "context_spoiler_pinyin" in data:
            value = data["context_spoiler_pinyin"]
            if not isinstance(value, bool):
                return jsonify({"error": "Настройка спойлера пиньиня принимает только значение «включено» или «выключено»."}), 400
            context_spoiler_pinyin = value

        auto_pronounce = current["auto_pronounce"]
        if "auto_pronounce" in data:
            value = data["auto_pronounce"]
            if not isinstance(value, bool):
                return jsonify({"error": "Настройка автоозвучки принимает только значение «включено» или «выключено»."}), 400
            auto_pronounce = value

        write_zoom = current["write_zoom"]
        if "write_zoom" in data:
            value = parse_int_setting(data["write_zoom"], 100, 300)
            if value is None or value not in ALLOWED_WRITE_ZOOMS:
                return jsonify({"error": "Масштаб поля для рисования: выберите значение из списка."}), 400
            write_zoom = value

        write_fullscreen_size = current["write_fullscreen_size"]
        if "write_fullscreen_size" in data:
            value = parse_int_setting(data["write_fullscreen_size"], 0, 1600)
            if value is None or value not in ALLOWED_WRITE_FULLSCREEN_SIZES:
                return jsonify({"error": "Размер поля на весь экран: выберите значение из списка."}), 400
            write_fullscreen_size = value

        brush_style = current["brush_style"]
        if "brush_style" in data:
            value = data["brush_style"]
            if not isinstance(value, str) or value.strip().lower() not in ALLOWED_BRUSH_STYLES:
                return jsonify({"error": "Стиль кисти: выберите значение из списка."}), 400
            brush_style = value.strip().lower()

        brush_size = current["brush_size"]
        if "brush_size" in data:
            value = parse_int_setting(data["brush_size"], BRUSH_SIZE_MIN, BRUSH_SIZE_MAX)
            if value is None:
                return jsonify({"error": "Толщина кисти: целое число от 20 до 400%."}), 400
            brush_size = value

        brush_opacity = current["brush_opacity"]
        if "brush_opacity" in data:
            value = parse_int_setting(data["brush_opacity"], BRUSH_OPACITY_MIN, BRUSH_OPACITY_MAX)
            if value is None:
                return jsonify({"error": "Непрозрачность кисти: целое число от 1 до 100%."}), 400
            brush_opacity = value

        brush_color = current["brush_color"]
        if "brush_color" in data:
            value = parse_hex_color(data["brush_color"])
            if value is None:
                return jsonify({"error": "Цвет кисти: укажите цвет в формате #RRGGBB."}), 400
            brush_color = value

        draw_sound = current["draw_sound"]
        if "draw_sound" in data:
            value = data["draw_sound"]
            if not isinstance(value, bool):
                return jsonify({"error": "Настройка звука рисования принимает только значение «включено» или «выключено»."}), 400
            draw_sound = value

        draw_sound_style = current["draw_sound_style"]
        if "draw_sound_style" in data:
            value = data["draw_sound_style"]
            if not isinstance(value, str) or value.strip().lower() not in DRAW_SOUND_STYLES:
                return jsonify({"error": "Звук нажатия: выберите значение из списка."}), 400
            draw_sound_style = value.strip().lower()

        draw_sound_volume = current["draw_sound_volume"]
        if "draw_sound_volume" in data:
            value = parse_int_setting(data["draw_sound_volume"], DRAW_SOUND_VOLUME_MIN, DRAW_SOUND_VOLUME_MAX)
            if value is None:
                return jsonify({"error": "Громкость звука рисования: целое число от 0 до 100%."}), 400
            draw_sound_volume = value

        auto_update = current["auto_update"]
        if "auto_update" in data:
            value = data["auto_update"]
            if not isinstance(value, bool):
                return jsonify({"error": "Настройка автообновления принимает только значение «включено» или «выключено»."}), 400
            auto_update = value

        new_limit = current["new_limit"]
        if "new_limit" in data:
            value = parse_int_setting(data["new_limit"], 0, DAILY_LIMIT_MAX)
            if value is None:
                return jsonify({"error": "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения)."}), 400
            new_limit = value

        review_limit = current["review_limit"]
        if "review_limit" in data:
            value = parse_int_setting(data["review_limit"], 0, DAILY_LIMIT_MAX)
            if value is None:
                return jsonify({"error": "Лимит повторений: целое число от 0 до 9999 (0 — без ограничения)."}), 400
            review_limit = value

        leech_threshold = current["leech_threshold"]
        if "leech_threshold" in data:
            value = parse_int_setting(data["leech_threshold"], LEECH_THRESHOLD_MIN, LEECH_THRESHOLD_MAX)
            if value is None:
                return jsonify({"error": "Порог трудных карточек: целое число от 1 до 99."}), 400
            leech_threshold = value

        with conn:
            save_setting(conn, "theme", theme)
            save_setting(conn, "font", font)
            for key, _label in HOTKEY_LABELS:
                save_setting(conn, key, hotkeys[key])
            save_setting(conn, "card_order", card_order)
            save_setting(conn, "example_rate", example_rate)
            save_setting(conn, "context_spoiler", context_spoiler)
            save_setting(conn, "context_spoiler_pinyin", context_spoiler_pinyin)
            save_setting(conn, "auto_pronounce", auto_pronounce)
            save_setting(conn, "write_zoom", write_zoom)
            save_setting(conn, "write_fullscreen_size", write_fullscreen_size)
            save_setting(conn, "brush_style", brush_style)
            save_setting(conn, "brush_size", brush_size)
            save_setting(conn, "brush_opacity", brush_opacity)
            save_setting(conn, "brush_color", brush_color)
            save_setting(conn, "draw_sound", draw_sound)
            save_setting(conn, "draw_sound_style", draw_sound_style)
            save_setting(conn, "draw_sound_volume", draw_sound_volume)
            save_setting(conn, "auto_update", auto_update)
            save_setting(conn, "new_limit", new_limit)
            save_setting(conn, "review_limit", review_limit)
            save_setting(conn, "leech_threshold", leech_threshold)
        return jsonify(load_settings(conn))

    @app.get("/api/session")
    def api_session():
        conn = get_db()
        settings = load_settings(conn)
        order = settings["card_order"]
        deck_row = None
        raw_deck = request.args.get("deck_id")
        if raw_deck not in (None, ""):
            try:
                deck_id = int(raw_deck)
            except ValueError:
                return jsonify({"error": "Колода не найдена."}), 404
            deck_row = get_deck(conn, deck_id)
            if deck_row is None:
                return jsonify({"error": "Колода не найдена."}), 404
        else:
            deck_row = default_deck(conn)
            if deck_row is None:
                return jsonify({"error": "Колода не найдена."}), 404
        deck = deck_summary(conn, deck_row)
        train_type = "anki" if request.args.get("type") == "anki" else "writing"
        include_hanzi = train_type == "anki"
        if request.args.get("mode") == "free":
            rows = conn.execute(
                "SELECT id, ru, hanzi FROM cards WHERE deck_id = ? ORDER BY idx ASC, id ASC",
                (deck_row["id"],),
            ).fetchall()
            queue = []
            for row in order_rows(rows, order):
                item = {"id": row["id"], "ru": row["ru"], "char_count": len(row["hanzi"]), "kind": "free"}
                if include_hanzi:
                    item["hanzi"] = row["hanzi"]
                queue.append(item)
            return jsonify({
                "mode": "free",
                "type": train_type,
                "deck": deck,
                "queue": queue,
                "settings": settings,
                "limits": None,
            })
        ignore_limits = request.args.get("ignore_limits") in ("1", "true", "yes")
        queue, limits = build_queue_plan(
            conn,
            order=order,
            deck_id=deck_row["id"],
            include_hanzi=include_hanzi,
            mode=train_type,
            new_limit=settings["new_limit"],
            review_limit=settings["review_limit"],
            ignore_limits=ignore_limits,
        )
        return jsonify({
            "mode": "srs",
            "type": train_type,
            "deck": deck,
            "queue": queue,
            "settings": settings,
            "limits": limits,
        })

    @app.get("/api/cards/<int:card_id>/hint")
    def api_card_hint(card_id: int):
        # Writing hint: only the hanzi to trace, never pinyin, translation or context.
        conn = get_db()
        row = conn.execute("SELECT hanzi FROM cards WHERE id = ?", (card_id,)).fetchone()
        if row is None:
            return jsonify({"error": "Карточка не найдена."}), 404
        return jsonify({"hanzi": row["hanzi"]})

    @app.post("/api/cards/<int:card_id>/check")
    def api_check(card_id: int):
        conn = get_db()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        mode = normalize_progress_mode(data.get("mode"), "writing")
        if mode is None:
            return jsonify({"error": "Недопустимый режим тренировки."}), 400
        card = fetch_card(conn, card_id, mode)
        if card is None:
            return jsonify({"error": "Карточка не найдена."}), 404
        now = now_ms()
        ratings = srs_preview(progress_dict(card), now)
        if data.get("reveal") is True:
            # Anki/Quizlet also sends the typed pinyin: it is still checked
            # (hanzi are not), so the user sees a pinyin verdict on reveal.
            evaluation = evaluate_pinyin_only(card, data.get("pinyin")) if "pinyin" in data else None
            return jsonify(
                {
                    "card_id": card_id,
                    "revealed": True,
                    "evaluation": evaluation,
                    "answer": answer_payload(card),
                    "rating_previews": ratings,
                }
            )
        evaluation = evaluate_answer(card, data.get("pinyin", ""), data.get("candidates"))
        return jsonify(
            {
                "card_id": card_id,
                "revealed": False,
                "evaluation": evaluation,
                "answer": answer_payload(card),
                "rating_previews": ratings,
            }
        )

    @app.post("/api/cards/<int:card_id>/review")
    def api_review(card_id: int):
        conn = get_db()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        rating = data.get("rating")
        if rating not in RATINGS:
            return jsonify({"error": "Недопустимая оценка."}), 400
        mode = normalize_progress_mode(data.get("mode"), "writing")
        if mode is None:
            return jsonify({"error": "Недопустимый режим тренировки."}), 400
        revealed = data.get("reveal") is True or bool(data.get("revealed"))

        try:
            elapsed = data.get("elapsed_ms")
            elapsed_ms = None if elapsed is None else max(0, min(3_600_000, int(elapsed)))
        except (TypeError, ValueError):
            elapsed_ms = None

        with conn:
            card = fetch_card(conn, card_id, mode)
            if card is None:
                return jsonify({"error": "Карточка не найдена."}), 404
            now = now_ms()
            old_progress = progress_dict(card)
            was_new = 1 if old_progress["state"] == "new" else 0
            if revealed:
                hanzi_ok = None
                if "pinyin" in data:
                    # Anki/Quizlet: the prompt is Chinese, the typed pinyin is
                    # checked, the Russian translation is shown on reveal.
                    pinyin_ok = 1 if evaluate_pinyin_only(card, data.get("pinyin"))["pinyin_ok"] else 0
                else:
                    pinyin_ok = None
            else:
                evaluation = evaluate_answer(card, data.get("pinyin", ""), data.get("candidates"))
                hanzi_ok = 1 if evaluation["hanzi_ok"] else 0
                pinyin_ok = 1 if evaluation["pinyin_ok"] else 0
            settings = load_settings(conn)
            leech_threshold = settings["leech_threshold"]
            updated = apply_review(old_progress, rating, now)
            leech = is_leech_card(updated["lapses"], leech_threshold)
            updated["suspended"] = 1 if old_progress["suspended"] else 0
            if old_progress["state"] == "review" and rating == AGAIN and leech:
                # Difficult card: reaching the lapse threshold suspends it in
                # this mode until the user explicitly resumes it.
                updated["suspended"] = 1
            conn.execute(
                """
                UPDATE progress
                SET state = ?, due_at = ?, interval_days = ?, ease = ?, reps = ?, lapses = ?,
                    remaining_steps = ?, last_review_at = ?, last_rating = ?, suspended = ?
                WHERE card_id = ? AND mode = ?
                """,
                (
                    updated["state"],
                    updated["due_at"],
                    updated["interval_days"],
                    updated["ease"],
                    updated["reps"],
                    updated["lapses"],
                    updated["remaining_steps"],
                    updated["last_review_at"],
                    updated["last_rating"],
                    updated["suspended"],
                    card_id,
                    mode,
                ),
            )
            cur = conn.execute(
                """
                INSERT INTO reviews
                    (card_id, mode, reviewed_at, rating, was_new, hanzi_ok, pinyin_ok, revealed, elapsed_ms, prev_progress)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    card_id,
                    mode,
                    now,
                    rating,
                    was_new,
                    hanzi_ok,
                    pinyin_ok,
                    1 if revealed else 0,
                    elapsed_ms,
                    json.dumps(old_progress, ensure_ascii=False),
                ),
            )
            review_id = int(cur.lastrowid)
        next_preview = srs_preview(updated, now)
        # Learning and relearning steps («Снова» 1m/10m, «Хорошо» 10m) come
        # back to the session when their due time arrives. A card suspended by
        # this rating (difficult card) is never requeued.
        scheduled_for_return = (
            updated["state"] in (STATE_LEARNING, STATE_RELEARNING)
            and not updated["suspended"]
        )
        return jsonify(
            {
                "card_id": card_id,
                "review_id": review_id,
                "rating": rating,
                "requeue": scheduled_for_return,
                # Delay relative to the server's grading time, so the browser
                # does not depend on its clock matching the server clock.
                "due_in_ms": max(0, int(updated["due_at"]) - now),
                "progress": public_progress_payload(updated),
                "leech": leech,
                "suspended": bool(updated["suspended"]),
                "next_good_label": next_preview[GOOD]["label"],
            }
        )

    @app.post("/api/reviews/<int:review_id>/undo")
    def api_review_undo(review_id: int):
        conn = get_db()
        review = conn.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
        if review is None:
            return jsonify({"error": "Оценка не найдена."}), 404
        card_id = int(review["card_id"])
        mode = normalize_progress_mode(review["mode"], "writing") or "writing"
        latest = conn.execute(
            "SELECT id FROM reviews WHERE card_id = ? AND mode = ? ORDER BY id DESC LIMIT 1",
            (card_id, mode),
        ).fetchone()
        if latest is None or int(latest["id"]) != review_id:
            return jsonify({"error": "Отменить можно только последнюю оценку карточки."}), 409
        snapshot = parse_progress_snapshot(review["prev_progress"])
        if snapshot is None:
            return jsonify({"error": "Эту оценку нельзя отменить."}), 409
        progress = conn.execute(
            "SELECT * FROM progress WHERE card_id = ? AND mode = ?",
            (card_id, mode),
        ).fetchone()
        if progress is None:
            return jsonify({"error": "Карточка не найдена."}), 404
        if progress["last_review_at"] != review["reviewed_at"] or progress["last_rating"] != review["rating"]:
            return jsonify({"error": "Прогресс карточки уже изменился — отмена недоступна."}), 409
        with conn:
            conn.execute(
                """
                UPDATE progress
                SET state = ?, due_at = ?, interval_days = ?, ease = ?, reps = ?, lapses = ?,
                    remaining_steps = ?, last_review_at = ?, last_rating = ?, suspended = ?
                WHERE card_id = ? AND mode = ?
                """,
                (
                    snapshot["state"],
                    snapshot["due_at"],
                    snapshot["interval_days"],
                    snapshot["ease"],
                    snapshot["reps"],
                    snapshot["lapses"],
                    snapshot["remaining_steps"],
                    snapshot["last_review_at"],
                    snapshot["last_rating"],
                    snapshot["suspended"],
                    card_id,
                    mode,
                ),
            )
            conn.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
        return jsonify(
            {
                "undone": True,
                "review_id": review_id,
                "card_id": card_id,
                "mode": mode,
                "rating": review["rating"],
                "progress": public_progress_payload(snapshot),
            }
        )

    @app.post("/api/cards/<int:card_id>/suspend")
    def api_card_suspend(card_id: int):
        conn = get_db()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        mode = normalize_progress_mode(data.get("mode"), "writing")
        if mode is None:
            return jsonify({"error": "Недопустимый режим тренировки."}), 400
        suspended_value = data.get("suspended", True)
        if not isinstance(suspended_value, bool):
            return jsonify({"error": "Некорректное значение отложения."}), 400
        suspended = 1 if suspended_value else 0
        with conn:
            card = fetch_card(conn, card_id, mode)
            if card is None:
                return jsonify({"error": "Карточка не найдена."}), 404
            conn.execute(
                "UPDATE progress SET suspended = ? WHERE card_id = ? AND mode = ?",
                (suspended, card_id, mode),
            )
        settings = load_settings(conn)
        threshold = settings["leech_threshold"]
        row = conn.execute(
            """
            SELECT state, due_at, interval_days, ease, reps, lapses, remaining_steps,
                   suspended, last_review_at
            FROM progress WHERE card_id = ? AND mode = ?
            """,
            (card_id, mode),
        ).fetchone()
        payload = progress_mode_payload(row, threshold)
        return jsonify({
            "card_id": card_id,
            "mode": mode,
            "suspended": bool(suspended),
            "leech": payload["leech"],
            "progress": payload,
            "modes": card_modes_payload(conn, card_id, threshold),
        })

    @app.get("/api/stats")
    def api_stats():
        raw_days = request.args.get("days")
        try:
            days = int(raw_days) if raw_days not in (None, "") else 30
        except (TypeError, ValueError):
            days = 30
        return jsonify(get_statistics(get_db(), days))

    @app.get("/api/cards")
    def api_cards_list():
        conn = get_db()
        compact = request.args.get("compact") in ("1", "true", "yes")
        deck_id = None
        raw_deck = request.args.get("deck_id")
        if raw_deck not in (None, ""):
            try:
                deck_id = int(raw_deck)
            except ValueError:
                return jsonify({"error": "Колода не найдена."}), 404
            if get_deck(conn, deck_id) is None:
                return jsonify({"error": "Колода не найдена."}), 404
        leech_threshold = load_settings(conn)["leech_threshold"]
        sql = """
            SELECT c.*,
                   COALESCE(d.title, 'Без колоды') AS deck_title,
                   pw.state AS w_state, pw.due_at AS w_due_at, pw.interval_days AS w_interval_days,
                   pw.ease AS w_ease, pw.reps AS w_reps, pw.lapses AS w_lapses,
                   pw.remaining_steps AS w_remaining_steps, pw.suspended AS w_suspended,
                   pw.last_review_at AS w_last_review_at,
                   pa.state AS a_state, pa.due_at AS a_due_at, pa.interval_days AS a_interval_days,
                   pa.ease AS a_ease, pa.reps AS a_reps, pa.lapses AS a_lapses,
                   pa.remaining_steps AS a_remaining_steps, pa.suspended AS a_suspended,
                   pa.last_review_at AS a_last_review_at
            FROM cards c
            LEFT JOIN decks d ON d.id = c.deck_id
            LEFT JOIN progress pw ON pw.card_id = c.id AND pw.mode = 'writing'
            LEFT JOIN progress pa ON pa.card_id = c.id AND pa.mode = 'anki'
        """
        params: tuple[Any, ...] = ()
        if deck_id is not None:
            sql += " WHERE c.deck_id = ?"
            params = (deck_id,)
            sql += " ORDER BY c.idx ASC, c.id ASC"
        else:
            # No deck filter: keep each deck together (bundled decks first,
            # imported ones after them) and the deck's own idx order inside.
            sql += " ORDER BY (c.deck_id IS NULL) ASC, c.deck_id ASC, c.idx ASC, c.id ASC"
        rows = conn.execute(sql, params).fetchall()

        def pick(prefix: str, name: str, default: Any) -> Any:
            value = row[prefix + name]
            return default if value is None else value

        cards = []
        for row in rows:
            writing = {
                "state": pick("w_", "state", "new"),
                "due_at": pick("w_", "due_at", 0),
                "interval_days": pick("w_", "interval_days", 0.0),
                "ease": pick("w_", "ease", 2.5),
                "reps": pick("w_", "reps", 0),
                "lapses": pick("w_", "lapses", 0),
                "remaining_steps": pick("w_", "remaining_steps", 0),
                "last_review_at": row["w_last_review_at"],
                "suspended": bool(pick("w_", "suspended", 0)),
                "leech": is_leech_card(pick("w_", "lapses", 0), leech_threshold),
            }
            anki = {
                "state": pick("a_", "state", "new"),
                "due_at": pick("a_", "due_at", 0),
                "interval_days": pick("a_", "interval_days", 0.0),
                "ease": pick("a_", "ease", 2.5),
                "reps": pick("a_", "reps", 0),
                "lapses": pick("a_", "lapses", 0),
                "remaining_steps": pick("a_", "remaining_steps", 0),
                "last_review_at": row["a_last_review_at"],
                "suspended": bool(pick("a_", "suspended", 0)),
                "leech": is_leech_card(pick("a_", "lapses", 0), leech_threshold),
            }
            if compact:
                # The Cards table only needs these fields; skip the full
                # example payload and legacy top-level duplicates.
                cards.append({
                    "id": row["id"],
                    "idx": row["idx"],
                    "ru": row["ru"],
                    "hanzi": row["hanzi"],
                    "pinyin": row["pinyin"],
                    "audio": card_audio_url(row),
                    "char_count": len(row["hanzi"]),
                    "has_example": bool((row["example_hanzi"] or "").strip()),
                    "deck_id": row["deck_id"],
                    "deck_title": row["deck_title"],
                    "modes": {"writing": writing, "anki": anki},
                })
                continue
            item = card_payload(row)
            for key in list(item):
                if key.startswith("w_") or key.startswith("a_"):
                    item.pop(key, None)
            item.pop("pinyin_norm", None)
            # deck_title is only an alias added for the compact projection;
            # keep the full card payload unchanged.
            item.pop("deck_title", None)
            item["modes"] = {"writing": writing, "anki": anki}
            # Legacy top-level status fields mirror Writing; use ``modes`` for Anki.
            item.update(writing)
            cards.append(item)
        return jsonify({"cards": cards, "supported_count": len(app.config["SUPPORTED_CHARS"])})

    @app.post("/api/cards")
    def api_cards_create():
        data = request.get_json(silent=True)
        clean, error = validate_card_payload(data, current_app.config["SUPPORTED_CHARS"])
        if error:
            return jsonify({"error": error}), 400
        conn = get_db()
        if isinstance(data, dict) and data.get("deck_id") not in (None, ""):
            raw_deck = data["deck_id"]
            if isinstance(raw_deck, bool):
                return jsonify({"error": "Колода не найдена."}), 404
            try:
                deck_id = int(raw_deck)
            except (TypeError, ValueError):
                return jsonify({"error": "Колода не найдена."}), 404
            deck_row = get_deck(conn, deck_id)
            if deck_row is None:
                return jsonify({"error": "Колода не найдена."}), 404
        else:
            deck_row = default_deck(conn)
            if deck_row is None:
                return jsonify({"error": "Колода не найдена."}), 404
            deck_id = int(deck_row["id"])
        stamp = now_ms()
        with conn:
            next_idx = conn.execute(
                "SELECT COALESCE(MAX(idx), 0) + 1 FROM cards WHERE deck_id = ?", (deck_id,)
            ).fetchone()[0]
            cur = conn.execute(
                """INSERT INTO cards (deck_id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (deck_id, next_idx, clean["ru"], clean["hanzi"], clean["pinyin"], clean["pinyin_norm"], stamp, stamp),
            )
            card_id = cur.lastrowid
            _insert_progress_modes(conn, int(card_id))
        threshold = load_settings(conn)["leech_threshold"]
        card = fetch_card(conn, card_id)
        payload = card_payload(card)
        payload["modes"] = card_modes_payload(conn, card_id, threshold)
        return jsonify({"card": payload}), 201

    @app.put("/api/cards/<int:card_id>")
    def api_cards_update(card_id: int):
        data = request.get_json(silent=True)
        clean, error = validate_card_payload(data, current_app.config["SUPPORTED_CHARS"])
        if error:
            return jsonify({"error": error}), 400
        conn = get_db()
        existing = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if existing is None:
            return jsonify({"error": "Карточка не найдена."}), 404
        answer_changed = existing["hanzi"] != clean["hanzi"] or existing["pinyin_norm"] != clean["pinyin_norm"]
        stamp = now_ms()
        with conn:
            if answer_changed:
                # A sentence and recordings belong to the old word, so they are
                # cleared together with the progress when the answer changes.
                conn.execute(
                    """UPDATE cards
                       SET ru = ?, hanzi = ?, pinyin = ?, pinyin_norm = ?, updated_at = ?,
                           example_hanzi = '', example_pinyin = '', example_en = '', example_ru = '',
                           example_audio = '', word_audio = ''
                       WHERE id = ?""",
                    (clean["ru"], clean["hanzi"], clean["pinyin"], clean["pinyin_norm"], stamp, card_id),
                )
                conn.execute(
                    """
                    UPDATE progress
                    SET state = 'new', due_at = 0, interval_days = 0, ease = 2.5, reps = 0, lapses = 0,
                        remaining_steps = 0, last_review_at = NULL, last_rating = NULL, suspended = 0
                    WHERE card_id = ?
                    """,
                    (card_id,),
                )
            else:
                conn.execute(
                    "UPDATE cards SET ru = ?, updated_at = ? WHERE id = ?",
                    (clean["ru"], stamp, card_id),
                )
        threshold = load_settings(conn)["leech_threshold"]
        card = fetch_card(conn, card_id)
        payload = card_payload(card)
        payload["modes"] = card_modes_payload(conn, card_id, threshold)
        return jsonify({"card": payload, "progress_reset": answer_changed})

    @app.delete("/api/cards/<int:card_id>")
    def api_cards_delete(card_id: int):
        conn = get_db()
        with conn:
            cur = conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        if cur.rowcount == 0:
            return jsonify({"error": "Карточка не найдена."}), 404
        return jsonify({"deleted": True})

    @app.get("/api/hanzi-data/<char>")
    def api_hanzi_data(char: str):
        if len(char) != 1 or not CJK_RE.match(char):
            return jsonify({"error": "Некорректный иероглиф."}), 400
        cache_file = HW_CACHE_DIR / f"u{ord(char):04x}.json"
        if cache_file.exists():
            try:
                return jsonify(json.loads(cache_file.read_text(encoding="utf-8")))
            except Exception:
                pass
        if os.environ.get("KAI_OFFLINE") == "1":
            # Offline builds (Android APK) must never wait on a CDN request.
            return jsonify({"error": "Нет данных о порядке черт для этого иероглифа."}), 404
        url = HW_CDN.format(urllib.parse.quote(char))
        req = urllib.request.Request(url, headers={"User-Agent": "Kai/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                raw = response.read()
            data = json.loads(raw.decode("utf-8"))
            if not data.get("strokes"):
                raise ValueError("empty strokes")
            tmp = cache_file.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(cache_file)
            return jsonify(data)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            app.logger.warning("Hanzi Writer data unavailable for %s: %s", char, exc)
            return jsonify({"error": "Нет данных о порядке черт для этого иероглифа."}), 404

    @app.after_request
    def add_static_cache_headers(response):  # noqa: ANN001
        # Audio recordings and Hanzi Writer data never change in place.
        path = request.path
        if (
            path.startswith("/static/audio/")
            or path.startswith("/static/vendor/hanzi-writer-data/")
            or path == "/static/vendor/hanzi-writer-medians.json"
        ):
            if response.status_code in (200, 304):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    @app.errorhandler(404)
    def handle_404(error):  # noqa: ANN001
        if request.path.startswith("/api/"):
            return jsonify({"error": "Не найдено."}), 404
        return error

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Kai local server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("KAI_PORT") or os.environ.get("HANZIDRAW_PORT") or "8765"),
    )
    parser.add_argument("--db", default=None, help="path to SQLite database")
    args = parser.parse_args()
    # The default database is opened only when the server actually starts, so
    # importing ``create_app`` (tests, tools) never touches data/app.db.
    flask_app = create_app(args.db)
    flask_app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
