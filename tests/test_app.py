"""Automated tests for Kai backend (run: python -m unittest discover -s tests)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
import unittest
import urllib.parse
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# Keep temporary test databases on E: next to the app data.
TMP_ROOT = ROOT / "data" / "tmp"
TMP_ROOT.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TMP_ROOT)

from kai import app as app_module  # noqa: E402
from kai import apkg_import  # noqa: E402
from kai import backup_service  # noqa: E402
from kai.app import (  # noqa: E402
    ALLOWED_CARD_ORDERS,
    ALLOWED_EXAMPLE_RATES,
    ALLOWED_FONTS,
    ALLOWED_THEMES,
    AUDIO_DIR,
    DECKS_AUDIO_DIR,
    HW_CACHE_DIR,
    create_app,
)
from kai.kai_seed_data import load_extra_seeds, load_primary_seed  # noqa: E402
from kai.pinyin_utils import (  # noqa: E402
    apply_tone,
    compare_pinyin,
    display_pinyin,
    normalize_pinyin,
    numeric_pinyin_to_marks,
    pinyin_plain,
)
from kai.settings_store import load_settings  # noqa: E402
from kai.srs import AGAIN, GOOD, apply_review, format_interval, preview  # noqa: E402

DAY_MS = 86_400_000
MIN_MS = 60_000
DEFAULT_SETTINGS = {
    "theme": "violet",
    "font": "bahnschrift",
    "hotkey_again": "q",
    "hotkey_good": "e",
    "hotkey_word": "r",
    "hotkey_sentence": "t",
    "hotkey_undo_rating": "ctrl+z",
    "hotkey_hint": "h",
    "hotkey_undo_stroke": "z",
    "hotkey_clear_strokes": "delete",
    "hotkey_replay_strokes": "p",
    "card_order": "random",
    "example_rate": 0.75,
    "context_spoiler": False,
    "context_spoiler_pinyin": False,
    "auto_pronounce": False,
    "write_zoom": 100,
    "write_fullscreen_size": 0,
    "brush_style": "pen",
    "brush_size": 100,
    "brush_opacity": 100,
    "brush_color": "#ece9f4",
    "draw_sound": False,
    "draw_sound_style": "soft_wood",
    "draw_sound_volume": 80,
    "auto_update": False,
    "new_limit": 0,
    "review_limit": 0,
    "leech_threshold": 8,
}
SRS_QUEUE_KEYS = {"mode", "queue", "settings", "type", "deck", "limits"}


def mode_stats(new_count=0, learning_count=0, review_count=0, due_count=0, suspended_count=0):
    return {
        "new_count": new_count,
        "learning_count": learning_count,
        "review_count": review_count,
        "due_count": due_count,
        "suspended_count": suspended_count,
    }
OVERVIEW_KEYS = {"total_cards", "settings", "deck", "decks"}
SOURCE_DIR = Path(os.environ.get("KAI_SOURCE_DIR") or (ROOT / "source"))
SOURCE_APKG = SOURCE_DIR / "hskstory-hsk1-anki-v11.apkg"
BUNDLED_DECKS = [
    ("hskstory-hsk1", "HSK 1 · HSKStory", 300),
    ("hskstory-hsk2", "HSK 2 · HSKStory", 197),
    ("hskstory-hsk3", "HSK 3 · HSKStory", 493),
    ("hskstory-hsk4", "HSK 4 · HSKStory", 990),
    ("hskstory-hsk5", "HSK 5 · HSKStory", 1579),
    ("hskstory-hsk6", "HSK 6 · HSKStory", 1777),
    ("hskstory-hsk7-9", "HSK 7–9 · HSKStory", 5562),
]
BUNDLED_COUNT = len(BUNDLED_DECKS)
BUNDLED_TOTAL = sum(count for _, _, count in BUNDLED_DECKS)


def make_apkg(notes: list[dict], media: dict[str, bytes] | None = None, deck_name: str = "Test Deck") -> bytes:
    """Build a minimal legacy-format Anki package for import tests.

    Each note: {"fields": [...], "names": [...]} or {"fields": [...], "model": "basic"}.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="kai_mkapkg_", dir=TMP_ROOT))
    try:
        db_path = tmp_dir / "collection.anki2"
        con = sqlite3.connect(db_path)
        with con:
            con.execute("CREATE TABLE col (id INTEGER PRIMARY KEY, models TEXT, decks TEXT)")
            con.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, mid INTEGER, flds TEXT)")
            con.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER, due INTEGER)")
            models = {}
            for mid in {n.get("mid", 1) for n in notes}:
                names = next((n.get("names") for n in notes if n.get("mid", 1) == mid), None) or [
                    "Hanzi", "Pinyin", "Meaning"
                ]
                models[str(mid)] = {"flds": [{"name": name} for name in names]}
            con.execute(
                "INSERT INTO col (id, models, decks) VALUES (1, ?, ?)",
                (json.dumps(models), json.dumps({"1": {"name": deck_name}})),
            )
            for i, note in enumerate(notes, start=1):
                con.execute(
                    "INSERT INTO notes (id, mid, flds) VALUES (?, ?, ?)",
                    (i, note.get("mid", 1), "\x1f".join(note["fields"])),
                )
                con.execute("INSERT INTO cards (id, nid, did, due) VALUES (?, ?, 1, ?)", (i, i, i))
        con.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(db_path, "collection.anki2")
            media_map = {}
            for i, (name, data) in enumerate((media or {}).items()):
                entry = str(i)
                media_map[entry] = name
                zf.writestr(entry, data)
            zf.writestr("media", json.dumps(media_map))
        return buf.getvalue()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unpack_backup_zip(path: Path, dest_dir: Path) -> tuple[dict, Path]:
    """Return (manifest, extracted app.db path) for a Kai backup archive."""
    with zipfile.ZipFile(path) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        db_path = dest_dir / (path.stem + "-app.db")
        db_path.write_bytes(zf.read("app.db"))
    return manifest, db_path


class PinyinTests(unittest.TestCase):
    def test_normalize_basic(self):
        self.assertEqual(normalize_pinyin("  Nǐ   Hǎo "), "nǐhǎo")
        self.assertEqual(normalize_pinyin("ni3 hao3"), "nǐhǎo")
        self.assertEqual(normalize_pinyin("Ni3Hao3"), "nǐhǎo")
        self.assertEqual(normalize_pinyin("xi'an"), "xi'an".replace("'", ""))
        self.assertEqual(normalize_pinyin("lü4"), normalize_pinyin("lv4"))
        self.assertEqual(normalize_pinyin("lv4"), normalize_pinyin("lu:4"))

    def test_numeric_to_marks(self):
        self.assertEqual(numeric_pinyin_to_marks("ni3 hao3"), "nǐ hǎo")
        self.assertEqual(numeric_pinyin_to_marks("zhong1guo2"), "zhōngguó")
        self.assertEqual(numeric_pinyin_to_marks("lv4"), "lǜ")
        self.assertEqual(numeric_pinyin_to_marks("nv3 er2"), "nǚ ér")
        self.assertEqual(numeric_pinyin_to_marks("ma5"), "ma")
        self.assertEqual(numeric_pinyin_to_marks("ma0"), "ma")
        self.assertEqual(numeric_pinyin_to_marks("liu2"), "liú")
        self.assertEqual(numeric_pinyin_to_marks("xue2 xi2"), "xué xí")
        self.assertEqual(numeric_pinyin_to_marks("nǐ hǎo"), "nǐ hǎo")
        self.assertEqual(numeric_pinyin_to_marks("nu:3"), "nǚ")
        # Continuous (no spaces) numeric input.
        self.assertEqual(numeric_pinyin_to_marks("yi1xia4"), "yīxià")
        self.assertEqual(numeric_pinyin_to_marks("zhong1guo2ren2"), "zhōngguórén")
        self.assertEqual(numeric_pinyin_to_marks("yi1dian3r"), "yīdiǎnr")
        self.assertEqual(numeric_pinyin_to_marks("yi1dianr3"), "yīdiǎnr")
        # Neutral-tone syllables merged with the next toned one.
        self.assertEqual(numeric_pinyin_to_marks("zen3meyang4"), "zěnmeyàng")
        self.assertEqual(numeric_pinyin_to_marks("dui4buqi3"), "duìbuqǐ")
        self.assertEqual(numeric_pinyin_to_marks("ma1mashi4"), "māmashì")

    def test_apply_tone_rules(self):
        self.assertEqual(apply_tone("hao", 3), "hǎo")
        self.assertEqual(apply_tone("liu", 2), "liú")
        self.assertEqual(apply_tone("shui", 3), "shuǐ")
        self.assertEqual(apply_tone("xue", 2), "xué")
        self.assertEqual(apply_tone("lv", 4), "lǜ")
        self.assertEqual(apply_tone("ma", 5), "ma")
        self.assertEqual(apply_tone("ma", 0), "ma")
        self.assertEqual(apply_tone("ni", 1), "nī")

    def test_plain_pinyin(self):
        self.assertEqual(pinyin_plain("Nǐ hǎo"), "nihao")
        self.assertEqual(pinyin_plain("lǜ", keep_spaces=True), "lü")
        self.assertEqual(pinyin_plain("ma"), "ma")

    def test_compare_strict_tones(self):
        cases = [
            ("nǐ hǎo", "nǐ hǎo", "correct", "exact"),
            ("nǐ hǎo", "ni3 hao3", "correct", "exact"),
            ("nǐ hǎo", "NI3HAO3", "correct", "exact"),
            ("nǐ hǎo", "nǐhǎo", "correct", "exact"),
            ("nǐ hǎo", "  nǐ   hǎo  ", "correct", "exact"),
            ("xī'ān", "xi1 an1", "correct", "exact"),
            ("lǜ", "lv4", "correct", "exact"),
            ("lǜ", "lu:4", "correct", "exact"),
            ("lǜ", "lü4", "correct", "exact"),
            ("ma", "ma5", "correct", "exact"),
            ("ma", "ma0", "correct", "exact"),
            ("nǐ hǎo", "ni hao", "tone_error", "missing_tones"),
            ("nǐ hǎo", "ni3 hao", "tone_error", "wrong_tones"),
            ("nǐ hǎo", "ni3 hao3", "correct", "exact"),
            ("nǐ hǎo", "nì hǎo", "tone_error", "wrong_tones"),
            ("nǐ hǎo", "ni2 hao3", "tone_error", "wrong_tones"),
            ("nǐ hǎo", "nǐ hǎo ma", "wrong", "letters"),
            ("nǐ hǎo", "nǐ hēi", "wrong", "letters"),
            ("nǐ hǎo", "ni3hao3", "correct", "exact"),
            ("nǐ hǎo", "nǐ, hǎo!", "wrong", "letters"),
            # Continuous input: spaces between syllables are optional.
            ("yī xià", "yīxià", "correct", "exact"),
            ("yī xià", "yi1xia4", "correct", "exact"),
            ("yī xià", "YI1XIA4", "correct", "exact"),
            ("yī xià", "yī xià", "correct", "exact"),
            ("bù kè qi", "bùkèqi", "correct", "exact"),
            ("bù kè qi", "bu4ke4qi", "correct", "exact"),
            ("bù kè qi", "bu4ke4qi5", "correct", "exact"),
            ("yī diǎnr", "yīdiǎnr", "correct", "exact"),
            ("yī diǎnr", "yi1dian3r", "correct", "exact"),
            ("yī diǎnr", "yi1dianr3", "correct", "exact"),
            ("zěn me yàng", "zen3meyang4", "correct", "exact"),
            ("duì bu qǐ", "dui4buqi3", "correct", "exact"),
            ("mā ma shì", "ma1mashi4", "correct", "exact"),
            ("yī xià", "yixia", "tone_error", "missing_tones"),
            ("yī xià", "yi1xia3", "tone_error", "wrong_tones"),
            ("yī xià", "yīxiá", "tone_error", "wrong_tones"),
        ]
        for expected, entered, status, detail in cases:
            with self.subTest(expected=expected, entered=entered):
                res = compare_pinyin(expected, entered)
                self.assertEqual(res["status"], status)
                self.assertEqual(res["detail"], detail)

    def test_compare_umlaut_u_equals_plain_u(self):
        cases = [
            ("nǚ", "nu3", "correct", "exact"),
            ("nǚ", "nǔ", "correct", "exact"),
            ("nǚ", "nv3", "correct", "exact"),
            ("nǚ", "nü3", "correct", "exact"),
            ("nǚ", "nu", "tone_error", "missing_tones"),
            ("nǚ", "nu4", "tone_error", "wrong_tones"),
            ("lǜ", "lu4", "correct", "exact"),
            ("lǜ", "LÜ4", "correct", "exact"),
            ("lǜ", "lu", "tone_error", "missing_tones"),
            ("nüè", "nue4", "correct", "exact"),
            ("nǚ ér", "nu3 er2", "correct", "exact"),
            ("nǚ ér", "nu3er2", "correct", "exact"),
        ]
        for expected, entered, status, detail in cases:
            with self.subTest(expected=expected, entered=entered):
                res = compare_pinyin(expected, entered)
                self.assertEqual(res["status"], status)
                self.assertEqual(res["detail"], detail)
        # Stored keys still keep ü distinct, so DB/audio lookups stay stable.
        self.assertEqual(normalize_pinyin("lǜ"), normalize_pinyin("lü4"))
        self.assertNotEqual(normalize_pinyin("lǜ"), normalize_pinyin("lu4"))
        self.assertEqual(pinyin_plain("lǜ", keep_spaces=True), "lü")

    def test_compare_empty(self):
        res = compare_pinyin("nǐ hǎo", "   ")
        self.assertEqual(res["status"], "empty")
        self.assertFalse(compare_pinyin("nǐ hǎo", "")["status"] == "correct")

    def test_display_pinyin(self):
        self.assertEqual(display_pinyin("  nǐ   ' hǎo "), "nǐ 'hǎo".replace(" '", "'"))


class SrsTests(unittest.TestCase):
    def setUp(self):
        self.t0 = 1_700_000_000_000
        self.fresh = {
            "state": "new", "due_at": 0, "interval_days": 0.0, "ease": 2.5,
            "reps": 0, "lapses": 0, "remaining_steps": 0,
        }

    def _review(self, interval_days, due_at, ease=2.5, reps=3, lapses=0, remaining_steps=0):
        return {
            "state": "review", "due_at": due_at, "interval_days": float(interval_days),
            "ease": ease, "reps": reps, "lapses": lapses, "remaining_steps": remaining_steps,
        }

    def test_again_from_new(self):
        p = apply_review(self.fresh, AGAIN, self.t0)
        self.assertEqual(p["state"], "learning")
        self.assertEqual(p["remaining_steps"], 2)
        self.assertEqual(p["interval_days"], 0.0)
        self.assertEqual(p["due_at"], self.t0 + MIN_MS)
        self.assertEqual(p["ease"], 2.5)
        self.assertEqual(p["reps"], 1)
        self.assertEqual(p["lapses"], 0)
        self.assertEqual(p["last_rating"], AGAIN)
        self.assertEqual(p["last_review_at"], self.t0)

    def test_learning_steps_before_graduation(self):
        # New → Good: 10-minute second step, not graduated yet.
        p = apply_review(self.fresh, GOOD, self.t0)
        self.assertEqual((p["state"], p["remaining_steps"]), ("learning", 1))
        self.assertEqual(p["interval_days"], 0.0)
        self.assertEqual(p["due_at"], self.t0 + 10 * MIN_MS)
        self.assertEqual(p["reps"], 1)
        self.assertEqual(p["ease"], 2.5)
        # Good on the last step graduates with the 1-day graduating interval.
        p2 = apply_review(p, GOOD, self.t0 + 10 * MIN_MS)
        self.assertEqual((p2["state"], p2["remaining_steps"]), ("review", 0))
        self.assertEqual(p2["interval_days"], 1.0)
        self.assertEqual(p2["due_at"], self.t0 + 10 * MIN_MS + DAY_MS)
        self.assertEqual(p2["reps"], 2)
        self.assertEqual(p2["ease"], 2.5)
        # New → Again → Good: Again resets to step 1, Good advances to step 2.
        a = apply_review(self.fresh, AGAIN, self.t0)
        a2 = apply_review(a, GOOD, self.t0 + MIN_MS)
        self.assertEqual((a2["state"], a2["remaining_steps"]), ("learning", 1))
        self.assertEqual(a2["due_at"], self.t0 + 11 * MIN_MS)
        self.assertEqual(a2["reps"], 2)
        a3 = apply_review(a2, GOOD, self.t0 + 11 * MIN_MS)
        self.assertEqual((a3["state"], a3["interval_days"]), ("review", 1.0))
        self.assertEqual(a3["due_at"], self.t0 + 11 * MIN_MS + DAY_MS)
        self.assertEqual(a3["reps"], 3)

    def test_again_from_learning_resets_to_first_step(self):
        # On the last learning step (10 min): Again resets to the 1-minute first step.
        p = apply_review(self.fresh, GOOD, self.t0)
        self.assertEqual((p["state"], p["remaining_steps"]), ("learning", 1))
        p2 = apply_review(p, AGAIN, self.t0 + 2 * MIN_MS)
        self.assertEqual((p2["state"], p2["remaining_steps"]), ("learning", 2))
        self.assertEqual(p2["due_at"], self.t0 + 3 * MIN_MS)
        self.assertEqual(p2["ease"], 2.5)
        self.assertEqual(p2["reps"], 2)
        # On the first learning step: Again resets to the same first step.
        p3 = apply_review(p2, AGAIN, self.t0 + 4 * MIN_MS)
        self.assertEqual((p3["state"], p3["remaining_steps"]), ("learning", 2))
        self.assertEqual(p3["due_at"], self.t0 + 5 * MIN_MS)
        self.assertEqual(p3["reps"], 3)

    def test_review_good_growth_on_time(self):
        p = apply_review(self._review(1.0, self.t0), GOOD, self.t0)  # 1 -> 3 days
        self.assertEqual(p["state"], "review")
        self.assertEqual(p["interval_days"], 3.0)
        self.assertEqual(p["due_at"], self.t0 + 3 * DAY_MS)
        self.assertEqual(p["reps"], 4)
        self.assertEqual(p["remaining_steps"], 0)
        p = apply_review(p, GOOD, self.t0 + 3 * DAY_MS)  # 3 * 2.5 = 7.5 -> 8
        self.assertEqual(p["interval_days"], 8.0)
        self.assertEqual(p["due_at"], self.t0 + 11 * DAY_MS)
        p = apply_review(p, GOOD, self.t0 + 11 * DAY_MS)  # 8 * 2.5 = 20
        self.assertEqual(p["interval_days"], 20.0)
        self.assertEqual(p["due_at"], self.t0 + 31 * DAY_MS)
        self.assertEqual(p["ease"], 2.5)
        self.assertEqual(p["reps"], 6)
        self.assertEqual(p["lapses"], 0)

    def test_review_good_late_and_early(self):
        due = self.t0
        p = self._review(3.0, due, ease=2.5)
        # One full day late: (3 + 1/2) * 2.5 = 8.75 -> 9.
        now = due + DAY_MS + 5 * MIN_MS
        late = apply_review(p, GOOD, now)
        self.assertEqual(late["interval_days"], 9.0)
        self.assertEqual(late["due_at"], now + 9 * DAY_MS)
        # Six days late: (3 + 6/2) * 2.5 = 15.
        self.assertEqual(apply_review(p, GOOD, due + 6 * DAY_MS)["interval_days"], 15.0)
        # One day early (elapsed 2 days): max(2 * 2.5, 3) = 5.
        early = apply_review(p, GOOD, due - DAY_MS)
        self.assertEqual(early["interval_days"], 5.0)
        self.assertEqual(early["due_at"], due - DAY_MS + 5 * DAY_MS)
        self.assertEqual(apply_review(p, GOOD, due - MIN_MS)["interval_days"], 5.0)
        # Far too early: max(0, scheduled) keeps the current interval.
        self.assertEqual(apply_review(p, GOOD, due - 10 * DAY_MS)["interval_days"], 3.0)

    def test_review_good_hard_floor_and_maximum(self):
        # Hard = 3 * 1.2 = 4; Good raw 3 * 1.3 = 4, but must be at least hard + 1.
        p = apply_review(self._review(3.0, self.t0, ease=1.3), GOOD, self.t0)
        self.assertEqual(p["interval_days"], 5.0)
        # 1 day with default ease: 1 * 2.5 = 2.5 -> 3 (hard=2, good >= 3).
        p = apply_review(self._review(1.0, self.t0), GOOD, self.t0)
        self.assertEqual(p["interval_days"], 3.0)
        # The configured maximum interval caps every review result.
        p = apply_review(self._review(20000.0, self.t0), GOOD, self.t0)
        self.assertEqual(p["interval_days"], 36500.0)
        p = apply_review(self._review(36500.0, self.t0), GOOD, self.t0)
        self.assertEqual(p["interval_days"], 36500.0)

    def test_review_again_enters_relearning(self):
        now = self.t0 + 5 * DAY_MS
        p = apply_review(self._review(10.0, self.t0, ease=2.5, reps=4), AGAIN, now)
        self.assertEqual(p["state"], "relearning")
        self.assertEqual(p["remaining_steps"], 1)
        self.assertEqual(p["interval_days"], 1.0)  # reserved review interval
        self.assertEqual(p["due_at"], now + 10 * MIN_MS)
        self.assertEqual(p["ease"], 2.3)
        self.assertEqual(p["lapses"], 1)
        self.assertEqual(p["reps"], 5)
        self.assertEqual(p["last_rating"], AGAIN)
        # Good on the relearning step returns to review with the reserved 1 day.
        g = apply_review(p, GOOD, now + 10 * MIN_MS)
        self.assertEqual((g["state"], g["remaining_steps"]), ("review", 0))
        self.assertEqual(g["interval_days"], 1.0)
        self.assertEqual(g["due_at"], now + 10 * MIN_MS + DAY_MS)
        self.assertEqual(g["ease"], 2.3)
        self.assertEqual(g["lapses"], 1)
        self.assertEqual(g["reps"], 6)
        # Again during relearning keeps the 10-minute step, ease and lapses.
        a2 = apply_review(p, AGAIN, now + 2 * MIN_MS)
        self.assertEqual((a2["state"], a2["remaining_steps"]), ("relearning", 1))
        self.assertEqual(a2["interval_days"], 1.0)
        self.assertEqual(a2["due_at"], now + 12 * MIN_MS)
        self.assertEqual(a2["ease"], 2.3)
        self.assertEqual(a2["lapses"], 1)
        self.assertEqual(a2["reps"], 6)

    def test_ease_penalty_floor(self):
        low = apply_review(self._review(5.0, self.t0, ease=1.4), AGAIN, self.t0)
        self.assertEqual(low["ease"], 1.3)
        minimal = apply_review(self._review(5.0, self.t0, ease=1.3), AGAIN, self.t0)
        self.assertEqual(minimal["ease"], 1.3)
        # Each lapse reduces ease by 0.2; the floor stops further drops.
        p = self._review(5.0, self.t0, ease=2.5)
        p = apply_review(p, AGAIN, self.t0)  # relearning, ease 2.3, reserved 1 day
        p = apply_review(p, GOOD, self.t0 + 10 * MIN_MS)  # review, 1 day
        p = apply_review(p, AGAIN, self.t0 + 10 * MIN_MS + DAY_MS)  # relearning, ease 2.1
        self.assertEqual((p["state"], p["ease"], p["lapses"], p["interval_days"]), ("relearning", 2.1, 2, 1.0))

    def test_preview_uses_same_scheduler_without_mutation(self):
        p = self._review(3.0, self.t0, ease=2.5, reps=2)
        snapshot = dict(p)
        pv = preview(p, self.t0)
        self.assertEqual(p, snapshot)
        expected_again = apply_review(p, AGAIN, self.t0)
        expected_good = apply_review(p, GOOD, self.t0)
        for rating, expected in ((AGAIN, expected_again), (GOOD, expected_good)):
            self.assertEqual(pv[rating]["state"], expected["state"])
            self.assertEqual(pv[rating]["remaining_steps"], expected["remaining_steps"])
            self.assertEqual(pv[rating]["interval_days"], expected["interval_days"])
            self.assertEqual(pv[rating]["due_at"], expected["due_at"])
        self.assertEqual(pv[AGAIN]["label"], "10 мин")
        self.assertEqual(pv[GOOD]["label"], "8 дней")
        self.assertEqual(pv[GOOD]["due_at"], self.t0 + 8 * DAY_MS)

    def test_preview_labels_for_each_state(self):
        fresh = preview(self.fresh, self.t0)
        self.assertEqual(
            (fresh[AGAIN]["state"], fresh[AGAIN]["remaining_steps"], fresh[AGAIN]["interval_days"]),
            ("learning", 2, 0.0),
        )
        self.assertEqual((fresh[AGAIN]["label"], fresh[AGAIN]["due_at"]), ("1 мин", self.t0 + MIN_MS))
        self.assertEqual(
            (fresh[GOOD]["state"], fresh[GOOD]["remaining_steps"], fresh[GOOD]["interval_days"]),
            ("learning", 1, 0.0),
        )
        self.assertEqual((fresh[GOOD]["label"], fresh[GOOD]["due_at"]), ("10 мин", self.t0 + 10 * MIN_MS))

        first_step = apply_review(self.fresh, AGAIN, self.t0)
        pv_first = preview(first_step, self.t0 + MIN_MS)
        self.assertEqual(pv_first[AGAIN]["label"], "1 мин")
        self.assertEqual((pv_first[GOOD]["state"], pv_first[GOOD]["remaining_steps"]), ("learning", 1))
        self.assertEqual(pv_first[GOOD]["label"], "10 мин")

        last_step = apply_review(self.fresh, GOOD, self.t0)
        pv_last = preview(last_step, self.t0 + 10 * MIN_MS)
        self.assertEqual(pv_last[AGAIN]["label"], "1 мин")
        self.assertEqual((pv_last[GOOD]["state"], pv_last[GOOD]["interval_days"]), ("review", 1.0))
        self.assertEqual(pv_last[GOOD]["label"], "1 день")

        relearning = apply_review(self._review(10.0, self.t0), AGAIN, self.t0 + 5 * DAY_MS)
        pv_relearn = preview(relearning, self.t0 + 5 * DAY_MS + 10 * MIN_MS)
        self.assertEqual((pv_relearn[AGAIN]["state"], pv_relearn[AGAIN]["interval_days"]), ("relearning", 1.0))
        self.assertEqual(pv_relearn[AGAIN]["label"], "10 мин")
        self.assertEqual((pv_relearn[GOOD]["state"], pv_relearn[GOOD]["interval_days"]), ("review", 1.0))
        self.assertEqual(pv_relearn[GOOD]["label"], "1 день")

    def test_format_interval(self):
        self.assertEqual(format_interval(0), "0 мин")
        self.assertEqual(format_interval(1 / 1440), "1 мин")
        self.assertEqual(format_interval(10 / 1440), "10 мин")
        self.assertEqual(format_interval(1), "1 день")
        self.assertEqual(format_interval(3), "3 дня")
        self.assertEqual(format_interval(5), "5 дней")
        self.assertEqual(format_interval(11), "11 дней")
        self.assertEqual(format_interval(21), "21 день")
        self.assertEqual(format_interval(65), "2 месяца")
        self.assertEqual(format_interval(400), "1 год")
        self.assertEqual(format_interval(800), "2 года")
        self.assertEqual(format_interval(2000), "5 лет")

    def test_invalid_rating(self):
        with self.assertRaises(ValueError):
            apply_review(self.fresh, "hard", self.t0)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="kai_test_")
        self.db_path = Path(self._tmp.name) / "test.db"
        self.app = create_app(db_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self._deck_dirs: list[int] = []

    def tearDown(self):
        self._tmp.cleanup()
        # Imported deck recordings live under static/audio/decks/<deck id>;
        # remove any that were not deleted by the test itself.
        for deck_id in self._deck_dirs:
            shutil.rmtree(DECKS_AUDIO_DIR / str(deck_id), ignore_errors=True)

    # ---- helpers
    def _cards(self, deck_id=1):
        # Tests work with the original HSK 1 deck unless they ask otherwise;
        # pass deck_id=None to get cards of every deck.
        url = "/api/cards" if deck_id is None else f"/api/cards?deck_id={deck_id}"
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        return res.get_json()["cards"]

    def _import_file(self, blob, filename):
        res = self.client.post(
            "/api/decks/import",
            data={"file": (io.BytesIO(blob), filename)},
            content_type="multipart/form-data",
        )
        if res.status_code == 201:
            self._deck_dirs.append(res.get_json()["deck"]["id"])
        return res

    def _static_file(self, url):
        """Turn /static/audio/... into a path on disk."""
        prefix = "/static/audio/"
        self.assertTrue(url.startswith(prefix), url)
        return AUDIO_DIR / Path(urllib.parse.unquote(url[len(prefix):]))

    def _card(self, single_char=False):
        for card in self._cards():
            if not single_char or len(card["hanzi"]) == 1:
                return card
        self.fail("no suitable card")

    def _top_candidates_for(self, card, rank=1):
        """Candidates whose target is at `rank` (1-based) in each cell."""
        fillers = ["水", "火", "木", "土", "金", "山", "川", "日"]
        cells = []
        for ch in card["hanzi"]:
            distractors = [f for f in fillers if f != ch][: rank - 1]
            cells.append(distractors + [ch])
        return cells

    def _review_row(self, review_id):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone())
        finally:
            conn.close()

    def _review_count(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        finally:
            conn.close()

    def _progress(self, card_id, mode="writing"):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT * FROM progress WHERE card_id = ? AND mode = ?", (card_id, mode)
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def _set_progress(self, card_id, mode="writing", **fields):
        allowed = {
            "state", "due_at", "interval_days", "ease", "reps", "lapses",
            "remaining_steps", "last_review_at", "last_rating", "suspended",
        }
        keys = list(fields)
        if not keys or any(key not in allowed for key in keys):
            raise ValueError("bad progress fields")
        sets = ", ".join(f"{key} = ?" for key in keys)
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    f"UPDATE progress SET {sets} WHERE card_id = ? AND mode = ?",
                    (*[fields[key] for key in keys], card_id, mode),
                )
        finally:
            conn.close()
        return self._progress(card_id, mode)

    def _make_due_review(self, card, mode="writing", lapses=0, due_at=0):
        return self._set_progress(
            card["id"], mode, state="review", due_at=due_at, interval_days=5.0,
            ease=2.5, reps=3, lapses=lapses, remaining_steps=0,
        )

    @staticmethod
    def _local_ms(year, month, day, hour=12, minute=0):
        return int(datetime(year, month, day, hour, minute).timestamp() * 1000)

    def _csv_rows(self, path):
        res = self.client.get(path)
        self.assertEqual(res.status_code, 200)
        raw = res.data
        headers = dict(res.headers)
        res.close()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "CSV starts with a UTF-8 BOM")
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
        return raw, rows, headers

    def test_www_host_redirects_to_apex(self):
        res = self.client.get(
            "/api/overview?deck_id=2",
            base_url="http://www.xn--80aqe.site",
        )
        self.assertEqual(res.status_code, 308)
        self.assertEqual(
            res.headers["Location"],
            "https://xn--80aqe.site/api/overview?deck_id=2",
        )
        res = self.client.get("/", base_url="http://www.xn--80aqe.site")
        self.assertEqual(res.status_code, 308)
        self.assertEqual(res.headers["Location"], "https://xn--80aqe.site/")
        res = self.client.get("/api/overview", base_url="http://xn--80aqe.site")
        self.assertEqual(res.status_code, 200)

    def test_host_and_origin_guard(self):
        backups_dir = Path(self.app.config["BACKUP_DIR"])
        # DNS rebinding / unknown hostnames are rejected for reads and writes.
        for method, path in (("get", "/api/overview"), ("post", "/api/backups")):
            res = getattr(self.client, method)(path, base_url="http://evil.example")
            self.assertEqual(res.status_code, 403, (method, path))
            self.assertIn("недопустимого адреса хоста", res.get_json()["error"])
        self.assertFalse(backups_dir.exists() and any(backups_dir.iterdir()))
        # Local test/tool requests without Origin or Referer are allowed.
        self.assertEqual(self.client.get("/api/overview").status_code, 200)
        # Same-origin mutations are allowed (www/apex and loopback aliases too).
        res = self.client.post(
            "/api/backups",
            base_url="http://localhost:8765",
            headers={"Origin": "http://localhost:8765"},
        )
        self.assertEqual(res.status_code, 201)
        res = self.client.post(
            "/api/backups",
            base_url="http://127.0.0.1:8765",
            headers={"Origin": "http://localhost:8765"},
        )
        self.assertEqual(res.status_code, 201)
        res = self.client.post(
            "/api/backups",
            base_url="http://xn--80aqe.site",
            headers={"Origin": "https://www.xn--80aqe.site"},
        )
        self.assertEqual(res.status_code, 201)
        res = self.client.put(
            "/api/settings",
            json={"theme": "teal"},
            base_url="http://localhost",
            headers={"Referer": "http://localhost/settings"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.put("/api/settings", json={"theme": "violet"}).status_code, 200)
        # Cross-site mutations are refused for Origin, Referer, null origin and Sec-Fetch-Site.
        before = {p.name for p in backups_dir.iterdir()}
        bad_headers = [
            {"Origin": "http://evil.example"},
            {"Origin": "null"},
            {"Origin": "http://localhost:9999"},
            {"Referer": "http://evil.example/page"},
            {"Sec-Fetch-Site": "cross-site"},
        ]
        for headers in bad_headers:
            with self.subTest(headers=headers):
                res = self.client.post(
                    "/api/backups", base_url="http://localhost:8765", headers=headers
                )
                self.assertEqual(res.status_code, 403)
                self.assertIn("отклон", res.get_json()["error"])
        self.assertEqual({p.name for p in backups_dir.iterdir()}, before)
        self.assertEqual(len(before), 3)
        # Cloudflare Tunnel hosts: quick tunnels and proxied custom domains.
        res = self.client.get("/api/overview", base_url="https://demo-name.trycloudflare.com")
        self.assertEqual(res.status_code, 200)
        res = self.client.post(
            "/api/backups",
            base_url="https://demo-name.trycloudflare.com",
            headers={"Origin": "https://demo-name.trycloudflare.com"},
        )
        self.assertEqual(res.status_code, 201)
        res = self.client.get(
            "/api/overview", base_url="http://kai.example", headers={"CF-Ray": "abc123"}
        )
        self.assertEqual(res.status_code, 200)
        res = self.client.post(
            "/api/backups",
            base_url="http://kai.example",
            headers={"CF-Ray": "abc123", "Origin": "https://kai.example"},
        )
        self.assertEqual(res.status_code, 201)
        # Custom reverse-proxy hostnames without Cloudflare headers need KAI_ALLOWED_HOSTS.
        res = self.client.get("/api/overview", base_url="http://kai.example")
        self.assertEqual(res.status_code, 403)
        with mock.patch.dict(os.environ, {"KAI_ALLOWED_HOSTS": "kai.example"}):
            res = self.client.get("/api/overview", base_url="http://kai.example")
            self.assertEqual(res.status_code, 200)
            res = self.client.post(
                "/api/backups",
                base_url="http://kai.example",
                headers={"Origin": "http://kai.example"},
            )
            self.assertEqual(res.status_code, 201)

    # ---- overview & session
    def test_overview_initial(self):
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(set(ov.keys()), OVERVIEW_KEYS)
        self.assertEqual(ov["total_cards"], 300)
        self.assertEqual(ov["settings"], DEFAULT_SETTINGS)
        self.assertEqual(ov["deck"]["cards_count"], 300)
        self.assertEqual(ov["deck"]["title"], "HSK 1 · HSKStory")
        self.assertEqual(ov["deck"]["source_format"], "Anki (.apkg)")
        self.assertEqual(ov["deck"]["source_file"], "hskstory-hsk1-anki-v11.apkg")
        self.assertEqual(ov["deck"]["slug"], "hskstory-hsk1")
        self.assertTrue(ov["deck"]["builtin"])
        self.assertGreater(ov["deck"]["supported_chars"], 9000)
        self.assertEqual(ov["deck"]["supported_chars"], len(self.app.config["SUPPORTED_CHARS"]))
        self.assertEqual(ov["deck"]["new_count"], 300)
        self.assertEqual(ov["deck"]["due_count"], 0)
        all_new = mode_stats(new_count=300)
        self.assertEqual(ov["deck"]["modes"], {"writing": all_new, "anki": all_new})
        self.assertEqual(len(ov["decks"]), BUNDLED_COUNT)
        self.assertEqual(
            [(d["slug"], d["title"], d["cards_count"]) for d in ov["decks"]],
            BUNDLED_DECKS,
        )
        self.assertTrue(all(d["builtin"] for d in ov["decks"]))
        self.assertEqual(ov["decks"][0]["id"], ov["deck"]["id"])
        self.assertEqual(ov["decks"][0]["cards_count"], 300)
        self.assertEqual(ov["decks"][0]["modes"], ov["deck"]["modes"])
        # Removed fields from the old design are not exposed
        for legacy in ("learned", "learned_percent", "new_total", "new_available", "due_reviews",
                       "queue_size", "total_reviews", "accuracy", "streak_days"):
            self.assertNotIn(legacy, ov)

    def test_cards_seed(self):
        cards = self._cards()
        self.assertEqual(len(cards), 300)
        self.assertEqual(cards[0]["idx"], 1)
        self.assertEqual([c["idx"] for c in cards], sorted(c["idx"] for c in cards))
        texts = [c["ru"] for c in cards]
        self.assertEqual(len(set(texts)), 300, "russian prompts should be unique")
        for card in cards:
            self.assertTrue(card["ru"].strip())
            self.assertRegex(card["hanzi"], r"^[\u4e00-\u9fff]+$")
            self.assertTrue(1 <= len(card["hanzi"]) <= 3)
            self.assertTrue(card["pinyin"].strip())
            self.assertEqual(card["pinyin"], display_pinyin(card["pinyin"]))
            self.assertEqual(card["state"], "new")

    def test_session_srs_full_queue(self):
        all_ids = [c["id"] for c in self._cards()]
        res = self.client.get("/api/session")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(set(data.keys()), SRS_QUEUE_KEYS)
        self.assertEqual(data["mode"], "srs")
        self.assertEqual(data["type"], "writing")
        self.assertEqual(data["deck"]["title"], "HSK 1 · HSKStory")
        self.assertTrue(data["deck"]["builtin"])
        self.assertEqual(data["deck"]["cards_count"], 300)
        self.assertEqual(data["settings"], DEFAULT_SETTINGS)
        self.assertEqual(len(data["queue"]), 300, "the whole deck is studied, no daily limit")
        self.assertTrue(all(item["kind"] == "new" for item in data["queue"]))
        self.assertTrue(all(item["char_count"] >= 1 for item in data["queue"]))
        self.assertEqual(sorted(item["id"] for item in data["queue"]), all_ids)
        self.assertNotIn("hanzi", data["queue"][0])
        self.assertNotIn("pinyin", data["queue"][0])
        self.assertNotIn("overview", data)
        self.assertNotIn("stats", data)

        # Legacy daily limit is ignored and not stored.
        res = self.client.put("/api/settings", json={"new_per_day": 5})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), DEFAULT_SETTINGS)
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)

    def test_session_anki_queue_includes_hanzi(self):
        cards = self._cards()
        data = self.client.get("/api/session?type=anki").get_json()
        self.assertEqual(data["type"], "anki")
        self.assertEqual(data["mode"], "srs")
        self.assertEqual(len(data["queue"]), 300)
        self.assertTrue(all(item["char_count"] == len(item["hanzi"]) for item in data["queue"]))
        self.assertEqual(
            {item["id"]: item["hanzi"] for item in data["queue"]},
            {card["id"]: card["hanzi"] for card in cards},
        )
        self.assertNotIn("pinyin", data["queue"][0])
        # Legacy free mode stays available for API callers and also carries hanzi for Anki.
        free = self.client.get("/api/session?type=anki&mode=free").get_json()
        self.assertEqual(free["mode"], "free")
        self.assertTrue(all("hanzi" in item and item["kind"] == "free" for item in free["queue"]))
        # Writing sessions still hide hanzi before the check/reveal.
        writing = self.client.get("/api/session?type=writing").get_json()
        self.assertNotIn("hanzi", writing["queue"][0])
        free_writing = self.client.get("/api/session?type=writing&mode=free").get_json()
        self.assertNotIn("hanzi", free_writing["queue"][0])

    def test_session_free_mode(self):
        all_ids = [c["id"] for c in self._cards()]
        data = self.client.get("/api/session?mode=free").get_json()
        self.assertEqual(set(data.keys()), SRS_QUEUE_KEYS)
        self.assertEqual(data["mode"], "free")
        self.assertEqual(data["type"], "writing")
        self.assertEqual(data["deck"]["id"], 1)
        self.assertEqual(len(data["queue"]), 300)
        self.assertTrue(all(item["kind"] == "free" for item in data["queue"]))
        self.assertEqual(sorted(item["id"] for item in data["queue"]), all_ids)
        self.assertEqual(data["settings"], DEFAULT_SETTINGS)

    def test_card_order_default_is_random(self):
        self.assertEqual(ALLOWED_CARD_ORDERS, ("random", "forward", "reverse"))
        self.assertEqual(self.client.get("/api/settings").get_json()["card_order"], "random")
        all_ids = [c["id"] for c in self._cards()]
        random.seed(20260301)
        expected = all_ids.copy()
        random.shuffle(expected)
        self.assertNotEqual(expected, all_ids)
        random.seed(20260301)
        data = self.client.get("/api/session").get_json()
        self.assertEqual([item["id"] for item in data["queue"]], expected)
        random.seed(20260301)
        free = self.client.get("/api/session?mode=free").get_json()
        self.assertEqual([item["id"] for item in free["queue"]], expected)

    def test_random_card_order_differs_between_writing_sessions(self):
        all_ids = [c["id"] for c in self._cards()]
        first_cards = set()
        orders = []
        for _ in range(6):
            data = self.client.get("/api/session?type=writing").get_json()
            self.assertEqual(data["type"], "writing")
            self.assertEqual(data["settings"]["card_order"], "random")
            order = [item["id"] for item in data["queue"]]
            self.assertEqual(sorted(order), sorted(all_ids))
            self.assertNotEqual(order, all_ids)
            self.assertNotEqual(order, all_ids[::-1])
            first_cards.add(order[0])
            orders.append(tuple(order))
        self.assertGreater(len(set(orders)), 1)
        self.assertGreater(len(first_cards), 1)
        # Explicitly requesting the random order (even with mode=srs) still shuffles.
        explicit = [
            tuple(
                item["id"]
                for item in self.client.get("/api/session?type=writing&mode=srs").get_json()["queue"]
            )
            for _ in range(3)
        ]
        self.assertGreater(len(set(explicit)), 1)
        # Anki/Quizlet also shuffles by default.
        anki_orders = [
            tuple(item["id"] for item in self.client.get("/api/session?type=anki").get_json()["queue"])
            for _ in range(3)
        ]
        self.assertGreater(len(set(anki_orders)), 1)

    def test_card_order_forward_reverse_and_reviews(self):
        all_ids = [c["id"] for c in self._cards()]
        self.assertEqual(len(all_ids), 300)

        res = self.client.put("/api/settings", json={"card_order": "forward"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["card_order"], "forward")
        self.assertEqual([i["id"] for i in self.client.get("/api/session").get_json()["queue"]], all_ids)
        self.assertEqual([i["id"] for i in self.client.get("/api/session?mode=free").get_json()["queue"]], all_ids)

        res = self.client.put("/api/settings", json={"card_order": "reverse"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["card_order"], "reverse")
        self.assertEqual([i["id"] for i in self.client.get("/api/session").get_json()["queue"]], all_ids[::-1])
        self.assertEqual(
            [i["id"] for i in self.client.get("/api/session?mode=free").get_json()["queue"]], all_ids[::-1]
        )

        # Overdue reviews always go first; each group follows the chosen order.
        first_id, last_id = all_ids[0], all_ids[-1]
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE progress SET state = 'review', due_at = 0 WHERE card_id IN (?, ?)", (first_id, last_id))
        conn.close()
        middle = all_ids[1:-1]

        self.client.put("/api/settings", json={"card_order": "forward"})
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual([i["id"] for i in queue], [first_id, last_id] + middle)
        self.assertEqual([i["kind"] for i in queue[:2]], ["review", "review"])
        self.assertTrue(all(i["kind"] == "new" for i in queue[2:]))

        self.client.put("/api/settings", json={"card_order": "reverse"})
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual([i["id"] for i in queue], [last_id, first_id] + middle[::-1])
        self.assertEqual([i["kind"] for i in queue[:2]], ["review", "review"])
        # Free training ignores schedule and simply reverses the whole deck.
        free = self.client.get("/api/session?mode=free").get_json()["queue"]
        self.assertEqual([i["id"] for i in free], all_ids[::-1])
        self.assertTrue(all(i["kind"] == "free" for i in free))

        random.seed(4242)
        self.client.put("/api/settings", json={"card_order": "random"})
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)
        self.assertEqual({i["id"] for i in queue[:2]}, {first_id, last_id})
        self.assertEqual({i["id"] for i in queue[2:]}, set(middle))
        self.assertEqual([i["kind"] for i in queue[:2]], ["review", "review"])
        self.assertTrue(all(i["kind"] == "new" for i in queue[2:]))
        ids = [i["id"] for i in queue]
        self.assertNotEqual(ids, [first_id, last_id] + middle)
        self.assertNotEqual(ids, [last_id, first_id] + middle[::-1])

    def test_card_order_validation(self):
        self.client.put("/api/settings", json={"card_order": "forward"})
        bad = ["backward", "С начала", "", " ", None, 5, ["random"], {"order": "random"}]
        for payload in bad:
            with self.subTest(payload=payload):
                res = self.client.put("/api/settings", json={"card_order": payload})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.get_json(), {"error": "Выберите порядок карточек из списка."})
        self.assertEqual(self.client.get("/api/settings").get_json()["card_order"], "forward")
        # Partial update keeps the other settings.
        res = self.client.put("/api/settings", json={"card_order": "reverse"})
        self.assertEqual(
            res.get_json(),
            dict(DEFAULT_SETTINGS, card_order="reverse"),
        )
        for key in ALLOWED_CARD_ORDERS:
            with self.subTest(order=key):
                self.assertEqual(self.client.put("/api/settings", json={"card_order": key}).status_code, 200)
                self.assertEqual(self.client.get("/api/settings").get_json()["card_order"], key)

    # ---- checking
    def test_check_correct(self):
        card = self._card()
        res = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        ev = data["evaluation"]
        self.assertTrue(ev["hanzi_ok"])
        self.assertTrue(ev["pinyin_ok"])
        self.assertTrue(ev["all_ok"])
        self.assertEqual(len(ev["cells"]), len(card["hanzi"]))
        for cell, ch in zip(ev["cells"], card["hanzi"]):
            self.assertEqual(cell["expected"], ch)
            self.assertEqual(cell["recognized"], ch)
            self.assertEqual(cell["rank"], 1)
            self.assertEqual(cell["status"], "correct")
        self.assertEqual(ev["pinyin"]["status"], "correct")
        self.assertFalse(data["revealed"])
        self.assertEqual(data["answer"]["hanzi"], card["hanzi"])
        self.assertEqual(data["answer"]["pinyin"], card["pinyin"])
        self.assertEqual(set(data["rating_previews"]), {AGAIN, GOOD})
        # Check without tones → tone error
        res = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": pinyin_plain(card["pinyin"]), "candidates": self._top_candidates_for(card)},
        )
        ev = res.get_json()["evaluation"]
        self.assertTrue(ev["hanzi_ok"])
        self.assertFalse(ev["pinyin_ok"])
        self.assertFalse(ev["all_ok"])
        self.assertEqual(ev["pinyin"]["status"], "tone_error")

    def test_check_recognized_rank_handling(self):
        card = self._card()
        # Rank 2..5 → close, not correct
        for rank in (2, 5):
            data = self.client.post(
                f"/api/cards/{card['id']}/check",
                json={"pinyin": card["pinyin"], "candidates": self._top_candidates_for(card, rank)},
            ).get_json()
            cell = data["evaluation"]["cells"][0]
            self.assertEqual(cell["rank"], rank)
            self.assertEqual(cell["status"], "close")
            self.assertEqual(cell["recognized"], "水" if card["hanzi"][0] != "水" else "火")
            self.assertFalse(data["evaluation"]["hanzi_ok"])
            self.assertTrue(data["evaluation"]["pinyin_ok"])
        # Rank 6 (outside top-5) or no candidates → wrong
        for candidates, expected_rank in ((self._top_candidates_for(card, 6), 6), ([], None)):
            data = self.client.post(
                f"/api/cards/{card['id']}/check",
                json={"pinyin": card["pinyin"], "candidates": candidates},
            ).get_json()
            cell = data["evaluation"]["cells"][0]
            self.assertEqual(cell["rank"], expected_rank)
            self.assertEqual(cell["status"], "wrong")
            self.assertFalse(data["evaluation"]["all_ok"])
        # Only the first five candidates are echoed to the client
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": card["pinyin"], "candidates": self._top_candidates_for(card, 7)},
        ).get_json()
        cell = data["evaluation"]["cells"][0]
        self.assertEqual(len(cell["top"]), 5)
        self.assertEqual(cell["status"], "wrong")
        # Garbage candidates are sanitized
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": card["pinyin"], "candidates": [["ab", 42, None, card["hanzi"][0]]]},
        ).get_json()
        self.assertEqual(data["evaluation"]["cells"][0]["status"], "correct")

    def test_check_multi_char_cells(self):
        multi = next(c for c in self._cards() if len(c["hanzi"]) >= 2)
        cells = []
        for i, ch in enumerate(multi["hanzi"]):
            if i == 0:
                cells.append([ch])
            else:
                cells.append(["水" if ch != "水" else "火"])
        data = self.client.post(
            f"/api/cards/{multi['id']}/check",
            json={"pinyin": multi["pinyin"], "candidates": cells},
        ).get_json()
        ev = data["evaluation"]
        self.assertEqual(len(ev["cells"]), len(multi["hanzi"]))
        self.assertEqual(ev["cells"][0]["status"], "correct")
        self.assertEqual(ev["cells"][1]["status"], "wrong")
        self.assertFalse(ev["hanzi_ok"])
        # Fewer candidate cells than characters → remaining cells treated as unrecognized
        data = self.client.post(
            f"/api/cards/{multi['id']}/check",
            json={"pinyin": multi["pinyin"], "candidates": [[multi["hanzi"][0]]]},
        ).get_json()
        self.assertEqual(data["evaluation"]["cells"][1]["status"], "wrong")
        self.assertIsNone(data["evaluation"]["cells"][1]["recognized"])

    def test_check_reveal(self):
        card = self._card()
        data = self.client.post(f"/api/cards/{card['id']}/check", json={"reveal": True}).get_json()
        self.assertTrue(data["revealed"])
        self.assertIsNone(data["evaluation"])
        self.assertEqual(data["answer"]["hanzi"], card["hanzi"])
        self.assertEqual(data["answer"]["ru"], card["ru"])
        self.assertIn("pinyin_plain", data["answer"])

    def test_check_anki_reveal_grades_pinyin(self):
        card = self._card()
        # Correct pinyin: no hanzi check, pinyin marked correct, translation revealed.
        res = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"reveal": True, "pinyin": card["pinyin"]},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["revealed"])
        ev = data["evaluation"]
        self.assertIsNone(ev["hanzi_ok"])
        self.assertTrue(ev["pinyin_ok"])
        self.assertFalse(ev["all_ok"])
        self.assertEqual(ev["cells"], [])
        self.assertEqual(ev["pinyin"]["status"], "correct")
        self.assertEqual(data["answer"]["ru"], card["ru"])
        self.assertEqual(data["answer"]["hanzi"], card["hanzi"])
        self.assertEqual(data["answer"]["pinyin"], card["pinyin"])
        # Missing tones → tone verdict, not correct.
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"reveal": True, "pinyin": pinyin_plain(card["pinyin"], keep_spaces=True)},
        ).get_json()
        ev = data["evaluation"]
        self.assertIsNone(ev["hanzi_ok"])
        self.assertFalse(ev["pinyin_ok"])
        self.assertEqual(ev["pinyin"]["status"], "tone_error")
        # Numeric pinyin is accepted; wrong letters are wrong; empty is empty.
        if len(card["hanzi"]) == 1 and card["pinyin"].isalpha():
            numeric = pinyin_plain(card["pinyin"]) + "1"
            data = self.client.post(
                f"/api/cards/{card['id']}/check",
                json={"reveal": True, "pinyin": numeric},
            ).get_json()
            self.assertTrue(data["evaluation"]["pinyin_ok"])
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"reveal": True, "pinyin": "cuo4"},
        ).get_json()
        self.assertFalse(data["evaluation"]["pinyin_ok"])
        self.assertEqual(data["evaluation"]["pinyin"]["status"], "wrong")
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"reveal": True, "pinyin": ""},
        ).get_json()
        self.assertIsNone(data["evaluation"]["hanzi_ok"])
        self.assertFalse(data["evaluation"]["pinyin_ok"])
        self.assertEqual(data["evaluation"]["pinyin"]["status"], "empty")

    def test_check_continuous_pinyin(self):
        cards = self._cards()
        half = next(c for c in cards if c["hanzi"] == "一半")
        self.assertEqual(half["pinyin"], "yí bàn")
        for entered in ("yíbàn", "yi2ban4", "YI2BAN4", "yí bàn", "yi2 ban4"):
            with self.subTest(entered=entered):
                data = self.client.post(
                    f"/api/cards/{half['id']}/check",
                    json={"reveal": True, "pinyin": entered},
                ).get_json()
                self.assertTrue(data["evaluation"]["pinyin_ok"])
                self.assertEqual(data["evaluation"]["pinyin"]["status"], "correct")
        # Continuous input does not bypass the strict tone check.
        data = self.client.post(
            f"/api/cards/{half['id']}/check",
            json={"reveal": True, "pinyin": "yiban"},
        ).get_json()
        self.assertFalse(data["evaluation"]["pinyin_ok"])
        self.assertEqual(data["evaluation"]["pinyin"]["status"], "tone_error")
        self.assertEqual(data["evaluation"]["pinyin"]["detail"], "missing_tones")
        data = self.client.post(
            f"/api/cards/{half['id']}/check",
            json={"reveal": True, "pinyin": "yi2ban3"},
        ).get_json()
        self.assertFalse(data["evaluation"]["pinyin_ok"])
        self.assertEqual(data["evaluation"]["pinyin"]["detail"], "wrong_tones")

    def test_check_pinyin_umlaut_u_equals_plain_u(self):
        card = next(c for c in self._cards() if c["hanzi"] == "女")
        self.assertEqual(card["pinyin"], "nǚ")
        for entered, ok, status, detail in (
            ("nu3", True, "correct", "exact"),
            ("nǔ", True, "correct", "exact"),
            ("nv3", True, "correct", "exact"),
            ("nu", False, "tone_error", "missing_tones"),
            ("nu4", False, "tone_error", "wrong_tones"),
        ):
            with self.subTest(entered=entered):
                data = self.client.post(
                    f"/api/cards/{card['id']}/check",
                    json={"reveal": True, "pinyin": entered},
                ).get_json()
                ev = data["evaluation"]
                self.assertIsNone(ev["hanzi_ok"])
                self.assertEqual(ev["pinyin_ok"], ok)
                self.assertEqual(ev["pinyin"]["status"], status)
                self.assertEqual(ev["pinyin"]["detail"], detail)
                self.assertEqual(data["answer"]["pinyin"], "nǚ")
        # Writing mode uses the same comparison for the pinyin part.
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": "nu3", "candidates": [["女"]]},
        ).get_json()
        self.assertTrue(data["evaluation"]["hanzi_ok"])
        self.assertTrue(data["evaluation"]["pinyin_ok"])
        self.assertTrue(data["evaluation"]["all_ok"])

    def test_check_unknown_card(self):
        res = self.client.post("/api/cards/999999/check", json={})
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())

    def test_writing_hint_returns_only_hanzi(self):
        cards = self._cards()
        for card in cards[:5] + [cards[-1]]:
            with self.subTest(card=card["idx"]):
                res = self.client.get(f"/api/cards/{card['id']}/hint")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json(), {"hanzi": card["hanzi"]})
        # Writing queue still hides hanzi and pinyin before checking.
        queue = self.client.get("/api/session?type=writing").get_json()["queue"]
        self.assertTrue(all("hanzi" not in item and "pinyin" not in item for item in queue))
        # Anki queue keeps its hanzi (the front is the question).
        anki = self.client.get("/api/session?type=anki").get_json()["queue"]
        self.assertTrue(all("hanzi" in item and "pinyin" not in item for item in anki))
        res = self.client.get("/api/cards/999999/hint")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json(), {"error": "Карточка не найдена."})
        res.close()
        # POST is not allowed for the hint resource.
        res = self.client.post(f"/api/cards/{cards[0]['id']}/hint", json={})
        self.assertEqual(res.status_code, 405)
        res.close()

    # ---- reviewing
    def test_review_again_then_good_flow(self):
        card = self._card()
        before = int(time.time() * 1000)
        res = self.client.post(f"/api/cards/{card['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertNotIn("overview", data)
        self.assertEqual(
            set(data.keys()),
            {
                "card_id", "review_id", "rating", "requeue", "due_in_ms",
                "progress", "next_good_label", "leech", "suspended",
            },
        )
        self.assertFalse(data["leech"])
        self.assertFalse(data["suspended"])
        self.assertIsInstance(data["review_id"], int)
        self.assertTrue(data["requeue"])
        self.assertGreaterEqual(data["due_in_ms"], MIN_MS)
        self.assertLessEqual(data["due_in_ms"], 2 * MIN_MS)
        self.assertEqual(data["rating"], AGAIN)
        prog = data["progress"]
        self.assertEqual(prog["state"], "learning")
        self.assertEqual(prog["remaining_steps"], 2)
        self.assertEqual(prog["interval_days"], 0.0)
        self.assertGreaterEqual(prog["due_at"], before + MIN_MS)
        self.assertLess(prog["due_at"], before + 2 * MIN_MS)
        self.assertEqual(prog["reps"], 1)
        self.assertEqual(prog["lapses"], 0)
        self.assertEqual(prog["ease"], 2.5)
        # Immediately after «Снова» the card is not due; the other 299 new cards stay in the queue.
        queue = self.client.get("/api/session").get_json()["queue"]
        queue_ids = [item["id"] for item in queue]
        self.assertNotIn(card["id"], queue_ids)
        self.assertEqual(len(queue_ids), 299)
        # Make it due and expect it at the front of the SRS queue.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE progress SET due_at = ? WHERE card_id = ?", (before - 1000, card["id"]))
        conn.close()
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)
        self.assertEqual(queue[0]["id"], card["id"])
        self.assertEqual(queue[0]["kind"], "review")
        self.assertEqual(queue[1]["kind"], "new")

        # Good on the first learning step advances to the 10-minute second step;
        # the card is still not graduated, so it stays scheduled to return.
        res = self.client.post(
            f"/api/cards/{card['id']}/review",
            json={"rating": GOOD, "pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertNotIn("overview", data)
        self.assertTrue(data["requeue"])
        self.assertGreaterEqual(data["due_in_ms"], 9 * MIN_MS)
        self.assertLessEqual(data["due_in_ms"], 11 * MIN_MS)
        prog = data["progress"]
        self.assertEqual(prog["state"], "learning")
        self.assertEqual(prog["remaining_steps"], 1)
        self.assertEqual(prog["interval_days"], 0.0)
        self.assertGreaterEqual(prog["due_at"], before + 10 * MIN_MS)
        self.assertLess(prog["due_at"], before + 11 * MIN_MS)
        self.assertEqual(prog["reps"], 2)
        self.assertEqual(prog["lapses"], 0)
        self.assertEqual(prog["ease"], 2.5)
        self.assertEqual(data["next_good_label"], "1 день")
        # The learning card waits for its 10-minute step.
        queue_ids = [item["id"] for item in self.client.get("/api/session").get_json()["queue"]]
        self.assertNotIn(card["id"], queue_ids)
        self.assertEqual(len(queue_ids), 299)

        # Good on the last learning step graduates with a 1-day interval.
        res = self.client.post(
            f"/api/cards/{card['id']}/review",
            json={"rating": GOOD, "pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertNotIn("overview", data)
        self.assertFalse(data["requeue"])
        self.assertGreaterEqual(data["due_in_ms"], DAY_MS)
        self.assertLess(data["due_in_ms"], DAY_MS + 5000)
        prog = data["progress"]
        self.assertEqual(prog["state"], "review")
        self.assertEqual(prog["remaining_steps"], 0)
        self.assertEqual(prog["interval_days"], 1.0)
        self.assertEqual(prog["due_at"] - prog["last_review_at"], DAY_MS)
        self.assertEqual(prog["reps"], 3)
        self.assertEqual(prog["lapses"], 0)
        self.assertEqual(data["next_good_label"], "1 день")
        # Persisted evaluation flags for all three reviews
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM reviews ORDER BY id")]
        conn.close()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["rating"], AGAIN)
        self.assertEqual(rows[0]["was_new"], 1)
        self.assertEqual((rows[0]["hanzi_ok"], rows[0]["pinyin_ok"]), (0, 0))
        for row in rows[1:]:
            self.assertEqual(row["rating"], GOOD)
            self.assertEqual(row["was_new"], 0)
            self.assertEqual((row["hanzi_ok"], row["pinyin_ok"]), (1, 1))
            self.assertEqual(row["revealed"], 0)
        # The card is no longer in the queue until it becomes due.
        queue_ids = [item["id"] for item in self.client.get("/api/session").get_json()["queue"]]
        self.assertNotIn(card["id"], queue_ids)
        self.assertEqual(len(queue_ids), 299)
        # Overview stays minimal after reviews.
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(set(ov.keys()), OVERVIEW_KEYS)
        self.assertEqual(ov["deck"]["review_count"], 1)
        self.assertEqual(ov["deck"]["learning_count"], 0)

    def test_queue_plan_learning_card_returns_at_due_time(self):
        card = self._card()
        res = self.client.post(f"/api/cards/{card['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["requeue"])
        self.assertEqual(body["due_in_ms"], MIN_MS)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            prog = conn.execute(
                "SELECT state, due_at, remaining_steps FROM progress WHERE card_id = ? AND mode = 'writing'",
                (card["id"],),
            ).fetchone()
            self.assertEqual((prog["state"], prog["remaining_steps"]), ("learning", 2))
            self.assertEqual(prog["due_at"], body["progress"]["due_at"])
            # One millisecond before the step ends the card is still waiting.
            before, info_before = app_module.build_queue_plan(
                conn, timestamp_ms=prog["due_at"] - 1, order="forward", deck_id=1, mode="writing",
            )
            self.assertNotIn(card["id"], [item["id"] for item in before])
            self.assertEqual(len(before), 299)
            self.assertEqual(info_before["learning_available"], 0)
            # At the due time it is back in front of the new cards.
            due, info_due = app_module.build_queue_plan(
                conn, timestamp_ms=prog["due_at"], order="forward", deck_id=1, mode="writing",
            )
            self.assertEqual((due[0]["id"], due[0]["kind"]), (card["id"], "review"))
            self.assertEqual(len(due), 300)
            self.assertEqual(info_due["learning_available"], 1)
            # Good on the first step again waits for its 10-minute step.
            conn.close()
            conn = sqlite3.connect(self.db_path)
            res = self.client.post(
                f"/api/cards/{card['id']}/review",
                json={"rating": GOOD, "pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
            )
            data = res.get_json()
            self.assertTrue(data["requeue"])
            self.assertEqual(data["progress"]["state"], "learning")
            self.assertEqual(data["progress"]["remaining_steps"], 1)
            self.assertEqual(data["due_in_ms"], 10 * MIN_MS)
        finally:
            conn.close()

    def test_review_revealed_stores_null_checks(self):
        card = self._card()
        res = self.client.post(
            f"/api/cards/{card['id']}/review", json={"rating": GOOD, "reveal": True, "elapsed_ms": 1234}
        )
        self.assertEqual(res.status_code, 200)
        row = self._review_row(1)
        self.assertEqual(row["revealed"], 1)
        self.assertIsNone(row["hanzi_ok"])
        self.assertIsNone(row["pinyin_ok"])
        self.assertEqual(row["elapsed_ms"], 1234)

    def test_review_anki_reveal_with_pinyin(self):
        cards = self._cards()
        card = cards[0]
        # Anki/Quizlet review: the answer was shown, the typed pinyin is graded,
        # hanzi are not tested.  Its progress is separate from Writing.
        self.client.post(
            f"/api/cards/{card['id']}/review",
            json={"rating": GOOD, "mode": "anki", "reveal": True, "pinyin": card["pinyin"], "elapsed_ms": 4321},
        )
        row = self._review_row(1)
        self.assertEqual(row["mode"], "anki")
        self.assertEqual(row["rating"], GOOD)
        self.assertEqual(row["revealed"], 1)
        self.assertIsNone(row["hanzi_ok"])
        self.assertEqual(row["pinyin_ok"], 1)
        self.assertEqual(row["elapsed_ms"], 4321)
        self.assertEqual(self._progress(card["id"], "anki")["state"], "learning")
        self.assertEqual(self._progress(card["id"], "writing")["state"], "new")
        # Wrong tones → revealed review with pinyin_ok = 0.
        card2 = cards[1]
        self.client.post(
            f"/api/cards/{card2['id']}/review",
            json={"rating": GOOD, "mode": "anki", "reveal": True, "pinyin": pinyin_plain(card2["pinyin"], keep_spaces=True)},
        )
        row = self._review_row(2)
        self.assertEqual(row["mode"], "anki")
        self.assertEqual(row["revealed"], 1)
        self.assertIsNone(row["hanzi_ok"])
        self.assertEqual(row["pinyin_ok"], 0)
        # Empty pinyin → also pinyin_ok = 0.
        card3 = cards[2]
        self.client.post(
            f"/api/cards/{card3['id']}/review",
            json={"rating": AGAIN, "mode": "anki", "reveal": True, "pinyin": ""},
        )
        row = self._review_row(3)
        self.assertEqual(row["revealed"], 1)
        self.assertIsNone(row["hanzi_ok"])
        self.assertEqual(row["pinyin_ok"], 0)
        self.assertEqual(self._review_count(), 3)
        self.assertEqual(self._progress(card["id"], "anki")["state"], "learning")
        self.assertEqual(self._progress(card3["id"], "anki")["state"], "learning")
        # None of the Anki reviews changed the Writing progress rows.
        for c in (card, card2, card3):
            self.assertEqual(self._progress(c["id"], "writing")["state"], "new")

    def test_review_wrong_answer_recorded(self):
        card = self._card()
        res = self.client.post(
            f"/api/cards/{card['id']}/review",
            json={"rating": AGAIN, "pinyin": "cuo4", "candidates": []},
        )
        self.assertEqual(res.status_code, 200)
        row = self._review_row(1)
        self.assertEqual(row["hanzi_ok"], 0)
        self.assertEqual(row["pinyin_ok"], 0)
        self.assertEqual(row["was_new"], 1)

    def test_review_validation(self):
        card = self._card()
        for payload in ({"rating": "easy"}, {}, {"rating": "hard"}, {"rating": None}):
            res = self.client.post(f"/api/cards/{card['id']}/review", json=payload)
            self.assertEqual(res.status_code, 400, payload)
            self.assertIn("error", res.get_json())
        for bad_mode in ("bogus", "all", 1, ["anki"]):
            res = self.client.post(
                f"/api/cards/{card['id']}/review", json={"rating": GOOD, "mode": bad_mode}
            )
            self.assertEqual(res.status_code, 400, bad_mode)
            self.assertEqual(res.get_json(), {"error": "Недопустимый режим тренировки."})
            res = self.client.post(f"/api/cards/{card['id']}/check", json={"mode": bad_mode})
            self.assertEqual(res.status_code, 400, bad_mode)
            self.assertEqual(res.get_json(), {"error": "Недопустимый режим тренировки."})
        res = self.client.post("/api/cards/999999/review", json={"rating": GOOD})
        self.assertEqual(res.status_code, 404)
        # Nothing was recorded by failed requests
        self.assertEqual(self._review_count(), 0)

    def test_review_repeated_again_keeps_schedule(self):
        card = self._card()
        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": AGAIN})
        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": AGAIN})
        prog = self._progress(card["id"])
        self.assertEqual(prog["state"], "learning")
        self.assertEqual(prog["remaining_steps"], 2)
        self.assertEqual(prog["reps"], 2)
        self.assertEqual(prog["ease"], 2.5)
        self.assertEqual(prog["interval_days"], 0.0)
        self.assertEqual(self._review_count(), 2)
        queue_ids = [item["id"] for item in self.client.get("/api/session").get_json()["queue"]]
        self.assertNotIn(card["id"], queue_ids)
        self.assertEqual(len(queue_ids), 299)

    def test_review_again_relearning_and_good_returns_to_review(self):
        card = self._card()
        now = int(time.time() * 1000)
        # A graduated card that is due now (on-time review state).
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                """
                UPDATE progress SET state = 'review', due_at = ?, interval_days = 10.0,
                    ease = 2.5, reps = 4, lapses = 0, remaining_steps = 0,
                    last_review_at = ?, last_rating = 'good'
                WHERE card_id = ? AND mode = 'writing'
                """,
                (now - 1000, now - 10 * DAY_MS, card["id"]),
            )
        conn.close()
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)
        self.assertEqual((queue[0]["id"], queue[0]["kind"]), (card["id"], "review"))
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual((deck["review_count"], deck["learning_count"], deck["due_count"]), (1, 0, 1))

        # Again on a review card: lapse, ease 2.5 → 2.3, 10-minute relearning step,
        # reserved next interval 1 day (lapse multiplier 0.0).
        before = int(time.time() * 1000)
        res = self.client.post(f"/api/cards/{card['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["requeue"])
        self.assertGreaterEqual(data["due_in_ms"], 9 * MIN_MS)
        self.assertLessEqual(data["due_in_ms"], 11 * MIN_MS)
        prog = data["progress"]
        self.assertEqual(prog["state"], "relearning")
        self.assertEqual(prog["remaining_steps"], 1)
        self.assertEqual(prog["interval_days"], 1.0)
        self.assertEqual(prog["ease"], 2.3)
        self.assertEqual(prog["lapses"], 1)
        self.assertEqual(prog["reps"], 5)
        self.assertGreaterEqual(prog["due_at"], before + 10 * MIN_MS)
        self.assertLess(prog["due_at"], before + 10 * MIN_MS + 5000)
        self.assertEqual(data["next_good_label"], "1 день")
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual((deck["review_count"], deck["learning_count"], deck["due_count"]), (0, 1, 0))
        queue_ids = [item["id"] for item in self.client.get("/api/session").get_json()["queue"]]
        self.assertNotIn(card["id"], queue_ids)
        self.assertEqual(len(queue_ids), 299)
        # The other (Anki) mode stayed new.
        anki = self._progress(card["id"], "anki")
        self.assertEqual((anki["state"], anki["reps"], anki["remaining_steps"], anki["interval_days"]), ("new", 0, 0, 0.0))

        # Make the relearning card due; it returns at the front of the SRS queue.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                "UPDATE progress SET due_at = ? WHERE card_id = ? AND mode = 'writing'",
                (int(time.time() * 1000) - 1000, card["id"]),
            )
        conn.close()
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)
        self.assertEqual((queue[0]["id"], queue[0]["kind"]), (card["id"], "review"))
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual((deck["review_count"], deck["learning_count"], deck["due_count"]), (0, 1, 1))

        # Good completes relearning: review with the reserved 1-day interval.
        res = self.client.post(
            f"/api/cards/{card['id']}/review",
            json={"rating": GOOD, "pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertFalse(data["requeue"])
        self.assertGreaterEqual(data["due_in_ms"], DAY_MS)
        self.assertLess(data["due_in_ms"], DAY_MS + 5000)
        prog = data["progress"]
        self.assertEqual((prog["state"], prog["remaining_steps"]), ("review", 0))
        self.assertEqual(prog["interval_days"], 1.0)
        self.assertEqual(prog["due_at"] - prog["last_review_at"], DAY_MS)
        self.assertEqual(prog["ease"], 2.3)
        self.assertEqual(prog["lapses"], 1)
        self.assertEqual(prog["reps"], 6)
        self.assertEqual(data["next_good_label"], "1 день")
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual((deck["review_count"], deck["learning_count"], deck["due_count"]), (1, 0, 0))
        rows = [dict(r) for r in self._all_reviews()]
        self.assertEqual([(r["rating"], r["mode"], r["was_new"]) for r in rows], [(AGAIN, "writing", 0), (GOOD, "writing", 0)])

    def _all_reviews(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute("SELECT * FROM reviews ORDER BY id").fetchall()
        finally:
            conn.close()

    def test_deck_reset_returns_cards_to_new(self):
        builtin = self._cards(deck_id=1)
        # A second deck checks that the reset only touches the chosen deck.
        blob = make_apkg(
            [{"mid": 1, "names": ["Hanzi", "Pinyin", "Russian"], "fields": ["你好", "nǐ hǎo", "привет"]}],
            deck_name="Мини-колода",
        )
        data = self._import_file(blob, "mini.apkg").get_json()
        imported_deck = data["deck"]
        imported_card = self._cards(deck_id=imported_deck["id"])[0]

        c0, c1 = builtin[0], builtin[1]
        self.client.post(f"/api/cards/{c0['id']}/review", json={"rating": GOOD})
        self.client.post(
            f"/api/cards/{c1['id']}/review", json={"rating": AGAIN, "pinyin": "cuo4", "candidates": []}
        )
        self.client.post(f"/api/cards/{imported_card['id']}/review", json={"rating": GOOD})
        self.assertEqual(self._progress(c0["id"])["state"], "learning")
        self.assertEqual(self._progress(c1["id"])["state"], "learning")
        self.assertEqual(self._progress(imported_card["id"])["state"], "learning")
        reviews_before = self._review_count()
        self.assertEqual(reviews_before, 3)

        res = self.client.post("/api/decks/1/reset", json={"mode": "writing"})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(set(body.keys()), {"deck_id", "mode", "reset", "deck"})
        self.assertEqual((body["deck_id"], body["mode"], body["reset"]), (1, "writing", 300))
        self.assertEqual(body["deck"]["cards_count"], 300)
        self.assertEqual(body["deck"]["new_count"], 300)
        self.assertEqual(body["deck"]["learning_count"], 0)
        self.assertEqual(body["deck"]["review_count"], 0)
        self.assertEqual(body["deck"]["due_count"], 0)
        for card in self._cards(deck_id=1):
            with self.subTest(card=card["idx"]):
                prog = self._progress(card["id"])
                self.assertEqual(prog["state"], "new")
                self.assertEqual(prog["due_at"], 0)
                self.assertEqual(prog["interval_days"], 0.0)
                self.assertEqual(prog["ease"], 2.5)
                self.assertEqual(prog["reps"], 0)
                self.assertEqual(prog["lapses"], 0)
                self.assertEqual(prog["remaining_steps"], 0)
                self.assertIsNone(prog["last_review_at"])
                self.assertIsNone(prog["last_rating"])

        # Cards, context and audio stay intact; review history is kept.
        after = self._cards(deck_id=1)
        self.assertEqual(
            [(c["id"], c["ru"], c["hanzi"], c["pinyin"], c["audio"], c["example"]) for c in after],
            [(c["id"], c["ru"], c["hanzi"], c["pinyin"], c["audio"], c["example"]) for c in builtin],
        )
        self.assertEqual(self._review_count(), reviews_before)
        # The imported deck keeps its own progress.
        self.assertEqual(self._progress(imported_card["id"])["state"], "learning")
        self.assertEqual(self._progress(imported_card["id"])["reps"], 1)
        # Overview and the session queue see the built-in deck as all new.
        self.assertEqual(self.client.get("/api/overview").get_json()["deck"]["new_count"], 300)
        queue = self.client.get("/api/session?deck_id=1").get_json()["queue"]
        self.assertEqual(len(queue), 300)
        self.assertTrue(all(item["kind"] == "new" for item in queue))
        # Repeating the reset is harmless (the mode may also come as a query arg).
        res = self.client.post("/api/decks/1/reset?mode=writing")
        self.assertEqual((res.status_code, res.get_json()["reset"]), (200, 300))

        # Resetting the imported deck touches only its card.
        res = self.client.post(f"/api/decks/{imported_deck['id']}/reset", json={"mode": "writing"})
        body = res.get_json()
        self.assertEqual((res.status_code, body["reset"], body["deck"]["new_count"]), (200, 1, 1))
        self.assertEqual(self._progress(imported_card["id"])["state"], "new")
        self.assertEqual(self._progress(imported_card["id"])["reps"], 0)
        self.assertEqual(self._progress(imported_card["id"])["remaining_steps"], 0)
        self.assertEqual(len(self._cards(deck_id=1)), 300)
        self.assertEqual(self._progress(c0["id"])["state"], "new")

        res = self.client.post("/api/decks/999/reset", json={"mode": "writing"})
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json(), {"error": "Колода не найдена."})
        self.assertEqual(self._review_count(), reviews_before)

    def test_deck_reset_is_independent_per_mode(self):
        cards = self._cards()
        a, b, c = cards[0], cards[1], cards[2]
        # a, c in Writing; b, c in Anki (c in both with different states).
        for _ in range(2):  # two learning steps → graduated
            self.client.post(f"/api/cards/{a['id']}/review", json={"rating": GOOD})
            self.client.post(f"/api/cards/{c['id']}/review", json={"rating": GOOD})
            self.client.post(f"/api/cards/{b['id']}/review", json={"rating": GOOD, "mode": "anki"})
        self.client.post(
            f"/api/cards/{c['id']}/review", json={"rating": AGAIN, "mode": "anki", "reveal": True, "pinyin": ""}
        )
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual(
            deck["modes"]["writing"],
            mode_stats(new_count=298, review_count=2),
        )
        self.assertEqual(
            deck["modes"]["anki"],
            mode_stats(new_count=298, learning_count=1, review_count=1),
        )
        # Legacy top-level counters mirror Writing.
        self.assertEqual((deck["new_count"], deck["review_count"], deck["learning_count"]), (298, 2, 0))

        # A mode is required: no body, empty object, unknown mode → 400, nothing changes.
        for payload in (None, {}, {"mode": "all"}, {"mode": 1}, {"mode": " "}):
            kwargs = {} if payload is None else {"json": payload}
            res = self.client.post("/api/decks/1/reset", **kwargs)
            self.assertEqual(res.status_code, 400, payload)
            self.assertEqual(res.get_json(), {"error": "Укажите режим сброса: writing или anki."})
        self.assertEqual(self._progress(a["id"], "writing")["state"], "review")
        self.assertEqual(self._progress(b["id"], "anki")["state"], "review")
        self.assertEqual(self._progress(c["id"], "anki")["state"], "learning")

        # Reset Writing only: Anki statuses must survive untouched.
        res = self.client.post("/api/decks/1/reset", json={"mode": "writing"})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(set(body.keys()), {"deck_id", "mode", "reset", "deck"})
        self.assertEqual((body["deck_id"], body["mode"], body["reset"]), (1, "writing", 300))
        self.assertEqual(
            body["deck"]["modes"]["writing"],
            mode_stats(new_count=300),
        )
        self.assertEqual(body["deck"]["modes"]["anki"], deck["modes"]["anki"])
        for cid in (a["id"], c["id"]):
            prog = self._progress(cid, "writing")
            self.assertEqual(
                (prog["state"], prog["due_at"], prog["interval_days"], prog["reps"], prog["last_rating"]),
                ("new", 0, 0.0, 0, None),
            )
        self.assertEqual((self._progress(b["id"], "anki")["state"], self._progress(b["id"], "anki")["reps"]), ("review", 2))
        self.assertEqual(self._progress(c["id"], "anki")["state"], "learning")
        self.assertEqual(self._progress(c["id"], "anki")["remaining_steps"], 2)
        self.assertEqual(self._progress(c["id"], "anki")["lapses"], 0)
        self.assertEqual(self._review_count(), 7)

        # Reset Anki only (query arg): new Writing progress made meanwhile survives.
        self.client.post(f"/api/cards/{a['id']}/review", json={"rating": GOOD})
        res = self.client.post("/api/decks/1/reset?mode=anki")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual((body["mode"], body["reset"]), ("anki", 300))
        self.assertEqual(
            body["deck"]["modes"]["anki"],
            mode_stats(new_count=300),
        )
        self.assertEqual(
            body["deck"]["modes"]["writing"],
            mode_stats(new_count=299, learning_count=1),
        )
        self.assertEqual((self._progress(a["id"], "writing")["state"], self._progress(a["id"], "writing")["reps"]), ("learning", 1))
        self.assertEqual(self._progress(a["id"], "writing")["remaining_steps"], 1)
        self.assertEqual(self._progress(b["id"], "anki")["state"], "new")
        self.assertEqual(self._progress(c["id"], "anki")["state"], "new")
        self.assertEqual(self._review_count(), 8)
        # The Anki queue is completely new again; Writing skips the reviewed card.
        anki_queue = self.client.get("/api/session?type=anki").get_json()["queue"]
        writing_queue = self.client.get("/api/session?type=writing").get_json()["queue"]
        self.assertEqual(len(anki_queue), 300)
        self.assertTrue(all(item["kind"] == "new" for item in anki_queue))
        self.assertEqual(len(writing_queue), 299)
        self.assertNotIn(a["id"], {item["id"] for item in writing_queue})

    def test_cards_api_exposes_independent_modes(self):
        card = self._cards()[0]
        expected_keys = {
            "state", "due_at", "interval_days", "ease", "reps", "lapses",
            "remaining_steps", "last_review_at", "suspended", "leech",
        }
        self.assertEqual(set(card["modes"]), {"writing", "anki"})
        for mode in ("writing", "anki"):
            self.assertEqual(set(card["modes"][mode]), expected_keys)
            self.assertEqual(card["modes"][mode]["state"], "new")
            self.assertFalse(card["modes"][mode]["suspended"])
            self.assertFalse(card["modes"][mode]["leech"])
        self.assertEqual((card["state"], card["reps"], card["interval_days"]), ("new", 0, 0.0))

        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD})
        item = next(c for c in self._cards() if c["id"] == card["id"])
        self.assertEqual(
            (item["modes"]["writing"]["state"], item["modes"]["writing"]["remaining_steps"],
             item["modes"]["writing"]["reps"], item["modes"]["writing"]["interval_days"]),
            ("learning", 1, 1, 0.0),
        )
        self.assertEqual(item["modes"]["writing"]["last_review_at"] is not None, True)
        self.assertEqual(
            (item["modes"]["anki"]["state"], item["modes"]["anki"]["reps"], item["modes"]["anki"]["due_at"]),
            ("new", 0, 0),
        )
        self.assertIsNone(item["modes"]["anki"]["last_review_at"])
        # Legacy top-level fields mirror Writing.
        self.assertEqual(
            (item["state"], item["reps"], item["interval_days"]),
            (item["modes"]["writing"]["state"], item["modes"]["writing"]["reps"], item["modes"]["writing"]["interval_days"]),
        )

        res = self.client.post("/api/cards", json={"ru": "модовое слово", "hanzi": "你", "pinyin": "ni3"})
        self.assertEqual(res.status_code, 201)
        created = res.get_json()["card"]
        self.assertEqual(created["modes"]["writing"]["state"], "new")
        self.assertEqual(created["modes"]["anki"]["state"], "new")
        self.assertEqual(self._progress(created["id"], "writing")["state"], "new")
        self.assertEqual(self._progress(created["id"], "anki")["state"], "new")

    def test_cards_compact_projection_and_static_cache(self):
        res = self.client.get("/api/cards?deck_id=1&compact=1")
        self.assertEqual(res.status_code, 200)
        cards = res.get_json()["cards"]
        self.assertEqual(len(cards), 300)
        card = cards[0]
        self.assertEqual(
            set(card),
            {
                "id", "idx", "ru", "hanzi", "pinyin", "audio", "char_count", "has_example",
                "deck_id", "deck_title", "modes",
            },
        )
        self.assertEqual(card["deck_id"], 1)
        self.assertEqual(card["deck_title"], "HSK 1 · HSKStory")
        self.assertNotIn("example", card)
        self.assertEqual(set(card["modes"]), {"writing", "anki"})
        full = self.client.get("/api/cards?deck_id=1").get_json()["cards"][0]
        self.assertIn("example", full)
        self.assertIn("state", full)
        self.assertNotIn("deck_title", full)
        self.assertEqual(card["audio"], full["audio"])
        self.assertEqual(card["has_example"], bool(full["example"]["hanzi"]))

        audio = self.client.get("/static/audio/zhonga-001.mp3")
        self.assertEqual(audio.status_code, 200)
        cache_control = audio.headers.get("Cache-Control", "")
        self.assertIn("immutable", cache_control)
        self.assertIn("max-age=31536000", cache_control)
        audio.close()
        js = self.client.get("/static/js/cards.js")
        self.assertEqual(js.status_code, 200)
        self.assertNotIn("immutable", js.headers.get("Cache-Control", ""))
        js.close()

    def test_cards_all_decks_order_and_compact_deck_fields(self):
        # Without deck_id the compact list covers every deck and keeps each
        # deck's own idx order, reporting deck_id/deck_title per card.
        res = self.client.get("/api/cards?compact=1")
        self.assertEqual(res.status_code, 200)
        cards = res.get_json()["cards"]
        self.assertEqual(len(cards), BUNDLED_TOTAL)
        pairs = [(c["deck_id"], c["idx"]) for c in cards]
        self.assertEqual(pairs, sorted(pairs))
        titles = {title for _, title, _ in BUNDLED_DECKS}
        self.assertTrue(all(c["deck_title"] in titles for c in cards))
        self.assertEqual(set(c["deck_title"] for c in cards), titles)
        per_deck = {}
        for c in cards:
            per_deck[c["deck_id"]] = per_deck.get(c["deck_id"], 0) + 1
        self.assertEqual(per_deck, {i + 1: count for i, (_, _, count) in enumerate(BUNDLED_DECKS)})
        expected_pairs = [
            (i + 1, idx)
            for i, (_, _, count) in enumerate(BUNDLED_DECKS)
            for idx in range(1, count + 1)
        ]
        self.assertEqual(pairs, expected_pairs)
        # The deck-filtered compact list keeps idx order and the same fields.
        hsk2 = self.client.get("/api/cards?deck_id=2&compact=1").get_json()["cards"]
        self.assertEqual(len(hsk2), 197)
        self.assertEqual([c["idx"] for c in hsk2], list(range(1, 198)))
        self.assertTrue(all(c["deck_id"] == 2 and c["deck_title"] == "HSK 2 · HSKStory" for c in hsk2))
        self.assertTrue(all("example" not in c for c in hsk2))
        # The full list without deck_id uses the same deck-grouped order.
        full = self._cards(deck_id=None)
        self.assertEqual(len(full), BUNDLED_TOTAL)
        self.assertEqual([(c["deck_id"], c["idx"]) for c in full][:302], expected_pairs[:302])
        # A card without a deck is ordered last and gets the fallback title.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE cards SET deck_id = NULL WHERE deck_id = 7 AND idx = 5562")
        conn.close()
        orphaned = self.client.get("/api/cards?compact=1").get_json()["cards"]
        self.assertEqual(len(orphaned), BUNDLED_TOTAL)
        self.assertEqual(
            (orphaned[-1]["deck_id"], orphaned[-1]["deck_title"], orphaned[-1]["idx"]),
            (None, "Без колоды", 5562),
        )
        full_orphaned = self.client.get("/api/cards?deck_id=7").get_json()["cards"]
        self.assertEqual(len(full_orphaned), 5561)
        self.assertTrue(all("deck_title" not in c for c in full_orphaned))

    def test_rating_previews_use_mode_specific_progress(self):
        card = self._cards()[0]
        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD})
        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD})
        # Make the graduated Writing card due now so the preview shows an on-time review.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                "UPDATE progress SET due_at = ? WHERE card_id = ? AND mode = 'writing'",
                (int(time.time() * 1000) - 1000, card["id"]),
            )
        conn.close()
        writing = self.client.post(
            f"/api/cards/{card['id']}/check", json={"reveal": True, "mode": "writing"}
        ).get_json()
        anki = self.client.post(
            f"/api/cards/{card['id']}/check", json={"reveal": True, "mode": "anki"}
        ).get_json()
        # Writing card graduated with a 1-day interval → good gives 3 days.
        self.assertEqual(writing["rating_previews"][GOOD]["label"], "3 дня")
        self.assertEqual(writing["rating_previews"][AGAIN]["state"], "relearning")
        # The same card is still new in Anki → good gives the 10-minute step.
        self.assertEqual(anki["rating_previews"][GOOD]["label"], "10 мин")
        self.assertEqual(anki["rating_previews"][GOOD]["state"], "learning")
        self.assertEqual(anki["rating_previews"][AGAIN]["label"], "1 мин")
        # Default mode (omitted) is Writing, for backwards compatibility.
        default = self.client.post(f"/api/cards/{card['id']}/check", json={"reveal": True}).get_json()
        self.assertEqual(default["rating_previews"][GOOD]["label"], "3 дня")

    # ---- undo, statistics, fixed hotkeys
    def test_review_undo_restores_progress_snapshot(self):
        card = self._cards()[0]
        cid = card["id"]
        conn = sqlite3.connect(self.db_path)
        try:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(reviews)")]
            indexes = [row[1] for row in conn.execute("PRAGMA index_list(reviews)")]
        finally:
            conn.close()
        self.assertIn("prev_progress", cols)
        self.assertIn("idx_reviews_card_mode", indexes)

        before_writing = self._progress(cid, "writing")
        before_anki = self._progress(cid, "anki")
        res = self.client.post(
            f"/api/cards/{cid}/review",
            json={"rating": GOOD, "reveal": True, "elapsed_ms": 1200},
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        review_id = body["review_id"]
        self.assertIsInstance(review_id, int)
        after_good = self._progress(cid, "writing")
        self.assertEqual(
            (after_good["state"], after_good["reps"], after_good["remaining_steps"], after_good["last_rating"]),
            ("learning", 1, 1, "good"),
        )
        self.assertEqual(self._review_count(), 1)
        saved = self._review_row(review_id)
        self.assertEqual(saved["rating"], "good")
        self.assertIsNotNone(saved["prev_progress"])

        undo = self.client.post(f"/api/reviews/{review_id}/undo")
        self.assertEqual(undo.status_code, 200)
        undone = undo.get_json()
        self.assertTrue(undone["undone"])
        self.assertEqual(undone["progress"]["state"], "new")
        self.assertEqual(self._progress(cid, "writing"), before_writing)
        self.assertEqual(self._review_count(), 0)
        self.assertEqual(self.client.post(f"/api/reviews/{review_id}/undo").status_code, 404)

        # Several ratings on the same card are undone in reverse order.
        first = self.client.post(f"/api/cards/{cid}/review", json={"rating": GOOD, "reveal": True}).get_json()
        after_first = self._progress(cid, "writing")
        second = self.client.post(f"/api/cards/{cid}/review", json={"rating": GOOD, "reveal": True}).get_json()
        after_second = self._progress(cid, "writing")
        self.assertEqual(
            (after_second["state"], after_second["interval_days"], after_second["reps"]),
            ("review", 1.0, 2),
        )
        self.assertEqual(self.client.post(f"/api/reviews/{first['review_id']}/undo").status_code, 409)
        self.assertEqual(self._progress(cid, "writing"), after_second)
        self.assertEqual(self.client.post(f"/api/reviews/{second['review_id']}/undo").status_code, 200)
        self.assertEqual(self._progress(cid, "writing"), after_first)
        self.assertEqual(self.client.post(f"/api/reviews/{first['review_id']}/undo").status_code, 200)
        self.assertEqual(self._progress(cid, "writing"), before_writing)
        self.assertEqual(self._review_count(), 0)

        # Anki/Quizlet progress is independent of Writing undo.
        anki = self.client.post(
            f"/api/cards/{cid}/review",
            json={"rating": AGAIN, "mode": "anki", "reveal": True},
        ).get_json()
        self.assertEqual(self._progress(cid, "anki")["state"], "learning")
        self.assertEqual(self._progress(cid, "writing"), before_writing)
        self.assertEqual(self.client.post(f"/api/reviews/{anki['review_id']}/undo").status_code, 200)
        self.assertEqual(self._progress(cid, "anki"), before_anki)
        self.assertEqual(self.client.post("/api/reviews/999999/undo").status_code, 404)

        # After a deck reset the stale review cannot be undone and progress stays reset.
        third = self.client.post(f"/api/cards/{cid}/review", json={"rating": GOOD, "reveal": True}).get_json()
        reset = self.client.post("/api/decks/1/reset", json={"mode": "writing"})
        self.assertEqual(reset.status_code, 200)
        stale = self.client.post(f"/api/reviews/{third['review_id']}/undo")
        self.assertEqual(stale.status_code, 409)
        self.assertIn("уже изменился", stale.get_json()["error"])
        self.assertEqual(self._progress(cid, "writing")["state"], "new")
        self.assertIsNone(self._progress(cid, "writing")["last_review_at"])
        self.assertEqual(self._review_count(), 1)

        # Legacy reviews without a snapshot cannot be undone.
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO reviews (card_id, mode, reviewed_at, rating, was_new) VALUES (?, 'writing', ?, 'good', 1)",
                    (cid, int(time.time() * 1000)),
                )
            legacy_id = cur.lastrowid
        finally:
            conn.close()
        legacy = self.client.post(f"/api/reviews/{legacy_id}/undo")
        self.assertEqual(legacy.status_code, 409)
        self.assertIn("нельзя отменить", legacy.get_json()["error"])

    def test_undo_snapshot_migration_on_existing_database(self):
        legacy_path = Path(self._tmp.name) / "legacy_undo.db"
        shutil.copy2(self.db_path, legacy_path)
        conn = sqlite3.connect(legacy_path)
        try:
            with conn:
                conn.execute("ALTER TABLE reviews DROP COLUMN prev_progress")
            cols = [row[1] for row in conn.execute("PRAGMA table_info(reviews)")]
        finally:
            conn.close()
        self.assertNotIn("prev_progress", cols)

        app2 = create_app(db_path=legacy_path)
        app2.config["TESTING"] = True
        client2 = app2.test_client()
        card = client2.get("/api/cards?deck_id=1").get_json()["cards"][0]
        res = client2.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD, "reveal": True})
        self.assertEqual(res.status_code, 200)
        review_id = res.get_json()["review_id"]
        self.assertEqual(client2.post(f"/api/reviews/{review_id}/undo").status_code, 200)
        conn = sqlite3.connect(legacy_path)
        conn.row_factory = sqlite3.Row
        try:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(reviews)")]
            row = conn.execute(
                "SELECT state, reps, remaining_steps, last_review_at FROM progress WHERE card_id = ? AND mode = 'writing'",
                (card["id"],),
            ).fetchone()
            count = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        finally:
            conn.close()
        self.assertIn("prev_progress", cols)
        self.assertEqual((row["state"], row["reps"], row["remaining_steps"], row["last_review_at"]), ("new", 0, 0, None))
        self.assertEqual(count, 0)

    def test_statistics_api_aggregates_reviews(self):
        cards = self._cards()
        c1, c2, c3 = cards[0], cards[1], cards[2]
        empty = self.client.get("/api/stats").get_json()
        self.assertEqual(empty["days"], 30)
        self.assertEqual(len(empty["daily"]), 30)
        self.assertEqual(empty["totals"]["reviews"], 0)
        self.assertEqual(empty["today"], 0)
        self.assertEqual((empty["streak"], empty["best_streak"], empty["days_studied"]), (0, 0, 0))
        self.assertEqual(empty["recent"], [])
        self.assertEqual(set(empty["modes"]), {"writing", "anki"})
        self.assertEqual(len(empty["decks"]), 7)
        self.assertTrue(all(deck["reviews"]["writing"]["reviews"] == 0 for deck in empty["decks"]))
        self.assertTrue(all(day["total"] == 0 for day in empty["daily"]))

        ok = self.client.post(
            f"/api/cards/{c1['id']}/review",
            json={
                "rating": GOOD,
                "pinyin": c1["pinyin"],
                "candidates": self._top_candidates_for(c1, 1),
                "elapsed_ms": 2500,
            },
        )
        self.assertEqual(ok.status_code, 200)
        again = self.client.post(
            f"/api/cards/{c2['id']}/review",
            json={"rating": AGAIN, "pinyin": "cuo", "candidates": [], "elapsed_ms": 1500},
        )
        self.assertEqual(again.status_code, 200)
        anki_res = self.client.post(
            f"/api/cards/{c3['id']}/review",
            json={"rating": GOOD, "mode": "anki", "reveal": True, "pinyin": c3["pinyin"], "elapsed_ms": 4000},
        )
        self.assertEqual(anki_res.status_code, 200)
        anki = anki_res.get_json()

        data = self.client.get("/api/stats?days=7").get_json()
        self.assertEqual(data["days"], 7)
        self.assertEqual(len(data["daily"]), 7)
        self.assertEqual(data["today"], 3)
        self.assertEqual(data["range_reviews"], 3)
        self.assertEqual(
            (
                data["totals"]["reviews"], data["totals"]["again"], data["totals"]["good"],
                data["totals"]["unique_cards"], data["totals"]["time_ms"],
            ),
            (3, 1, 2, 3, 8000),
        )
        self.assertEqual(data["totals"]["pinyin"], {"correct": 2, "checked": 3})
        self.assertEqual(data["totals"]["hanzi"], {"correct": 1, "checked": 2})
        self.assertEqual(data["daily"][-1]["total"], 3)
        self.assertEqual((data["daily"][-1]["writing"], data["daily"][-1]["anki"]), (2, 1))
        self.assertTrue(all(day["total"] == 0 for day in data["daily"][:-1]))
        self.assertEqual((data["streak"], data["best_streak"], data["days_studied"]), (1, 1, 1))

        writing, anki_mode = data["modes"]["writing"], data["modes"]["anki"]
        self.assertEqual(
            (writing["reviews"], writing["again"], writing["good"], writing["today"], writing["unique_cards"], writing["time_ms"]),
            (2, 1, 1, 2, 2, 4000),
        )
        self.assertEqual(
            (anki_mode["reviews"], anki_mode["again"], anki_mode["good"], anki_mode["today"], anki_mode["unique_cards"], anki_mode["time_ms"]),
            (1, 0, 1, 1, 1, 4000),
        )
        self.assertEqual(writing["pinyin"], {"correct": 1, "checked": 2})
        self.assertEqual(writing["hanzi"], {"correct": 1, "checked": 2})
        self.assertEqual(anki_mode["pinyin"], {"correct": 1, "checked": 1})
        self.assertEqual(anki_mode["hanzi"], {"correct": 0, "checked": 0})

        deck = data["decks"][0]
        self.assertEqual(deck["id"], 1)
        self.assertEqual(deck["reviews"]["writing"], {"reviews": 2, "again": 1, "good": 1})
        self.assertEqual(deck["reviews"]["anki"], {"reviews": 1, "again": 0, "good": 1})
        self.assertEqual(deck["modes"]["writing"]["new_count"], 298)
        self.assertEqual(deck["modes"]["writing"]["learning_count"], 2)
        self.assertEqual(deck["modes"]["anki"]["new_count"], 299)
        self.assertEqual(deck["modes"]["anki"]["learning_count"], 1)
        self.assertEqual(len(data["recent"]), 3)
        self.assertEqual([row["card_id"] for row in data["recent"]], [c3["id"], c2["id"], c1["id"]])
        self.assertEqual(data["recent"][0]["mode"], "anki")
        self.assertEqual(data["recent"][0]["deck_title"], "HSK 1 · HSKStory")
        self.assertEqual(data["recent"][2]["hanzi"], c1["hanzi"])

        # Undo removes the rating from the statistics and deck review counts.
        self.assertEqual(self.client.post(f"/api/reviews/{anki['review_id']}/undo").status_code, 200)
        after_undo = self.client.get("/api/stats?days=7").get_json()
        self.assertEqual((after_undo["totals"]["reviews"], after_undo["today"]), (2, 2))
        self.assertEqual(after_undo["modes"]["anki"]["reviews"], 0)
        self.assertEqual(after_undo["decks"][0]["reviews"]["anki"]["reviews"], 0)
        self.assertEqual(len(after_undo["recent"]), 2)

        # Days are clamped to [7, 365]; invalid values fall back to 30.
        self.assertEqual(len(self.client.get("/api/stats?days=1").get_json()["daily"]), 7)
        self.assertEqual(len(self.client.get("/api/stats?days=999").get_json()["daily"]), 365)
        self.assertEqual(len(self.client.get("/api/stats?days=abc").get_json()["daily"]), 30)

    def test_all_training_hotkeys_are_configurable(self):
        defaults = self.client.get("/api/settings").get_json()
        self.assertEqual(
            {key: defaults[key] for key in (
                "hotkey_again", "hotkey_good", "hotkey_word", "hotkey_sentence",
                "hotkey_undo_rating", "hotkey_hint", "hotkey_undo_stroke",
                "hotkey_clear_strokes", "hotkey_replay_strokes",
            )},
            {
                "hotkey_again": "q",
                "hotkey_good": "e",
                "hotkey_word": "r",
                "hotkey_sentence": "t",
                "hotkey_undo_rating": "ctrl+z",
                "hotkey_hint": "h",
                "hotkey_undo_stroke": "z",
                "hotkey_clear_strokes": "delete",
                "hotkey_replay_strokes": "p",
            },
        )
        # Previously fixed keys (H and Z) now belong to configurable actions,
        # so assigning them elsewhere is an ordinary duplicate-key error.
        for payload, expected in (
            (
                {"hotkey_good": "H"},
                "Клавиши «Хорошо» и «Подсказка Writing» не должны совпадать.",
            ),
            (
                {"hotkey_sentence": "Z"},
                "Клавиши «Прослушать предложение» и «Отменить последний штрих Writing» не должны совпадать.",
            ),
            (
                {"hotkey_word": "Delete"},
                "Клавиши «Прослушать слово» и «Очистить все клетки Writing» не должны совпадать.",
            ),
            (
                {"hotkey_again": "P"},
                "Клавиши «Снова» и «Повторить порядок черт Writing» не должны совпадать.",
            ),
            (
                {"hotkey_hint": "Ctrl+Z"},
                "Клавиши «Отменить оценку» и «Подсказка Writing» не должны совпадать.",
            ),
        ):
            with self.subTest(payload=payload):
                res = self.client.put("/api/settings", json=payload)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.get_json(), {"error": expected})
        saved = self.client.get("/api/settings").get_json()
        self.assertEqual(saved, defaults)
        # R is no longer fixed: it can move to a rating button once the word
        # audio key gets another free key in the same update.
        res = self.client.put("/api/settings", json={"hotkey_again": "r"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            res.get_json(), {"error": "Клавиши «Снова» и «Прослушать слово» не должны совпадать."}
        )
        # Plain Z now belongs to stroke undo by default, so assigning it to
        # another action is an ordinary duplicate-key error.
        ok = self.client.put("/api/settings", json={"hotkey_word": "z"})
        self.assertEqual(ok.status_code, 400)
        self.assertEqual(
            ok.get_json(),
            {"error": "Клавиши «Прослушать слово» и «Отменить последний штрих Writing» не должны совпадать."},
        )
        ok = self.client.put(
            "/api/settings",
            json={
                "hotkey_again": "r",
                "hotkey_good": "k",
                "hotkey_word": "f",
                "hotkey_sentence": "g",
                "hotkey_undo_rating": "Ctrl + Shift + Z",
                "hotkey_hint": "F2",
                "hotkey_undo_stroke": "Ctrl+Backspace",
                "hotkey_clear_strokes": "Alt+Delete",
                "hotkey_replay_strokes": "Space",
            },
        )
        # Space/Enter cannot be captured as custom hotkeys; everything else
        # canonicalizes to the stored form.
        self.assertEqual(ok.status_code, 400)
        self.assertEqual(
            ok.get_json(),
            {"error": "Клавиша «Повторить порядок черт Writing»: назначьте клавишу или сочетание клавиш (например, Q, Backspace или Ctrl+Z)."},
        )
        ok = self.client.put(
            "/api/settings",
            json={
                "hotkey_again": "r",
                "hotkey_good": "k",
                "hotkey_word": "f",
                "hotkey_sentence": "g",
                "hotkey_undo_rating": "Ctrl + Shift + Z",
                "hotkey_hint": "F2",
                "hotkey_undo_stroke": "Ctrl+Backspace",
                "hotkey_clear_strokes": "Alt+Delete",
                "hotkey_replay_strokes": "Shift+Alt+P",
            },
        )
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertEqual(
            {key: body[key] for key in (
                "hotkey_again", "hotkey_good", "hotkey_word", "hotkey_sentence",
                "hotkey_undo_rating", "hotkey_hint", "hotkey_undo_stroke",
                "hotkey_clear_strokes", "hotkey_replay_strokes",
            )},
            {
                "hotkey_again": "r",
                "hotkey_good": "k",
                "hotkey_word": "f",
                "hotkey_sentence": "g",
                "hotkey_undo_rating": "ctrl+shift+z",
                "hotkey_hint": "f2",
                "hotkey_undo_stroke": "ctrl+backspace",
                "hotkey_clear_strokes": "alt+delete",
                "hotkey_replay_strokes": "alt+shift+p",
            },
        )
        # Once stroke undo moves off Z, plain Z is free for another action.
        ok = self.client.put("/api/settings", json={"hotkey_word": "z"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["hotkey_word"], "z")
        # Canonical duplicates are rejected even when written differently.
        dup = self.client.put("/api/settings", json={"hotkey_hint": "ALT+DELETE"})
        self.assertEqual(dup.status_code, 400)
        self.assertEqual(
            dup.get_json(),
            {"error": "Клавиши «Подсказка Writing» и «Очистить все клетки Writing» не должны совпадать."},
        )
        for payload in (
            {"hotkey_hint": "ctrl+"},
            {"hotkey_hint": "ctrl+ctrl+z"},
            {"hotkey_hint": "meta+z"},
            {"hotkey_hint": "ctrl+escape"},
            {"hotkey_hint": "f13"},
            {"hotkey_hint": "enter"},
            {"hotkey_replay_strokes": "+"},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.put("/api/settings", json=payload).status_code, 400)
        self.assertEqual(self.client.get("/api/settings").get_json()["hotkey_undo_stroke"], "ctrl+backspace")

    # ---- daily limits, suspended cards and leeches
    def test_daily_limits_queue_and_metadata(self):
        cards = self._cards()
        data = self.client.get("/api/session").get_json()
        self.assertEqual(
            data["limits"],
            {
                "new_limit": 0, "review_limit": 0, "new_done": 0, "review_done": 0,
                "new_remaining": None, "review_remaining": None,
                "new_available": 300, "review_available": 0, "learning_available": 0,
                "queue_new": 300, "queue_review": 0,
                "hidden_new": 0, "hidden_review": 0, "hidden_total": 0, "ignored": False,
            },
        )
        free = self.client.get("/api/session?mode=free").get_json()
        self.assertEqual(set(free.keys()), SRS_QUEUE_KEYS)
        self.assertIsNone(free["limits"])
        self.assertEqual(len(free["queue"]), 300)

        # New-card limit only: the queue is capped and the rest is reported hidden.
        self.assertEqual(self.client.put("/api/settings", json={"new_limit": 2}).status_code, 200)
        data = self.client.get("/api/session").get_json()
        limits = data["limits"]
        self.assertEqual(len(data["queue"]), 2)
        self.assertTrue(all(item["kind"] == "new" for item in data["queue"]))
        self.assertEqual(
            (limits["new_limit"], limits["review_limit"], limits["new_done"], limits["review_done"]),
            (2, 0, 0, 0),
        )
        self.assertEqual((limits["new_remaining"], limits["review_remaining"]), (2, None))
        self.assertEqual((limits["queue_new"], limits["queue_review"]), (2, 0))
        self.assertEqual((limits["hidden_new"], limits["hidden_review"], limits["hidden_total"]), (298, 0, 298))
        self.assertEqual(
            (limits["new_available"], limits["review_available"], limits["learning_available"]), (300, 0, 0)
        )
        self.assertFalse(limits["ignored"])
        self.assertEqual(self.client.get("/api/overview").get_json()["settings"]["new_limit"], 2)

        # «Продолжить сверх лимита» lifts the limits for one session only.
        data = self.client.get("/api/session?ignore_limits=1").get_json()
        self.assertEqual(len(data["queue"]), 300)
        self.assertTrue(data["limits"]["ignored"])
        self.assertEqual(data["limits"]["hidden_total"], 0)
        self.assertEqual(data["limits"]["queue_new"], 300)
        self.assertEqual(
            self.client.get("/api/session?ignore_limits=0").get_json()["limits"]["ignored"], False
        )

        # Review limit: due review cards are capped, new cards stay unlimited (0).
        due = cards[:5]
        for card in due:
            self._make_due_review(card)
        self.assertEqual(
            self.client.put("/api/settings", json={"new_limit": 0, "review_limit": 2}).status_code, 200
        )
        data = self.client.get("/api/session?deck_id=1").get_json()
        limits = data["limits"]
        self.assertEqual(
            (limits["review_available"], limits["queue_review"], limits["queue_new"]), (5, 2, 295)
        )
        self.assertEqual(
            (limits["hidden_review"], limits["hidden_new"], limits["hidden_total"]), (3, 0, 3)
        )
        self.assertEqual((limits["review_remaining"], limits["new_remaining"]), (2, None))
        queue = data["queue"]
        self.assertEqual([item["kind"] for item in queue[:2]], ["review", "review"])
        self.assertTrue(all(item["kind"] == "new" for item in queue[2:]))
        due_ids = {card["id"] for card in due}
        self.assertEqual(len({item["id"] for item in queue[:2]} & due_ids), 2)
        self.assertEqual(len([item for item in queue if item["kind"] == "new"]), 295)
        self.assertNotIn("hanzi", queue[0])

        # Anki/Quizlet keeps its own independent daily counters.
        anki = self.client.get("/api/session?type=anki&deck_id=1").get_json()
        self.assertEqual((anki["limits"]["new_done"], anki["limits"]["review_done"]), (0, 0))
        self.assertEqual((anki["limits"]["queue_new"], anki["limits"]["queue_review"]), (300, 0))
        self.assertEqual(anki["limits"]["hidden_total"], 0)

        # Ignoring limits returns all due reviews and all new cards.
        full = self.client.get("/api/session?ignore_limits=1").get_json()
        self.assertEqual(len(full["queue"]), 300)
        self.assertEqual(full["limits"]["queue_review"], 5)
        self.assertEqual(full["limits"]["queue_new"], 295)
        self.assertEqual(full["limits"]["hidden_total"], 0)

    def test_daily_limits_count_reviews_learning_and_undo(self):
        cards = self._cards()
        r1, r2, r3 = cards[0], cards[1], cards[2]
        n1, n2 = cards[3], cards[4]
        l1 = cards[5]
        for card in (r1, r2, r3):
            self._make_due_review(card)
        self._set_progress(
            l1["id"], "writing", state="learning", due_at=0, interval_days=0.0,
            remaining_steps=1, reps=1, lapses=0,
        )
        self.assertEqual(
            self.client.put("/api/settings", json={"new_limit": 2, "review_limit": 1}).status_code, 200
        )
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual(
            (limits["review_available"], limits["learning_available"], limits["new_available"]),
            (3, 1, 296),
        )
        # Learning cards are always included and do not consume the review limit.
        self.assertEqual(
            (limits["queue_review"], limits["hidden_review"], limits["queue_new"], limits["hidden_new"]),
            (2, 2, 2, 294),
        )

        res = self.client.post(f"/api/cards/{r1['id']}/review", json={"rating": GOOD})
        self.assertEqual(res.status_code, 200)
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual((limits["new_done"], limits["review_done"]), (0, 1))
        self.assertEqual((limits["review_remaining"], limits["new_remaining"]), (0, 2))
        self.assertEqual((limits["queue_review"], limits["hidden_review"]), (1, 2))
        self.assertEqual((limits["queue_new"], limits["hidden_new"]), (2, 294))

        res = self.client.post(f"/api/cards/{n1['id']}/review", json={"rating": GOOD})
        self.assertEqual(res.status_code, 200)
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual((limits["new_done"], limits["review_done"]), (1, 1))
        self.assertEqual((limits["new_remaining"], limits["review_remaining"]), (1, 0))
        self.assertEqual((limits["queue_new"], limits["hidden_new"]), (1, 294))

        # A second «Снова» on the same new card today is not counted as a review.
        res = self.client.post(f"/api/cards/{n1['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["progress"]["state"], "learning")
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual((limits["new_done"], limits["review_done"]), (1, 1))

        # Another new card uses the second new-card slot.
        res = self.client.post(f"/api/cards/{n2['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        n2_review_id = res.get_json()["review_id"]
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual((limits["new_done"], limits["review_done"]), (2, 1))
        self.assertEqual((limits["new_remaining"], limits["review_remaining"]), (0, 0))
        # The due learning card stays in the queue; due review cards are capped.
        self.assertEqual((limits["queue_review"], limits["queue_new"]), (1, 0))
        self.assertEqual((limits["hidden_review"], limits["hidden_new"]), (2, 294))
        self.assertEqual(limits["hidden_total"], 296)
        # Ignoring limits restores every card that is not scheduled in the future.
        full = self.client.get("/api/session?ignore_limits=1").get_json()
        self.assertEqual((full["limits"]["queue_review"], full["limits"]["queue_new"]), (3, 294))
        self.assertEqual(len(full["queue"]), 297)

        # Undo frees the new-card slot and returns the card to «new».
        undo = self.client.post(f"/api/reviews/{n2_review_id}/undo")
        self.assertEqual(undo.status_code, 200)
        self.assertFalse(undo.get_json()["progress"]["suspended"])
        self.assertEqual(self._progress(n2["id"], "writing")["state"], "new")
        limits = self.client.get("/api/session").get_json()["limits"]
        self.assertEqual((limits["new_done"], limits["review_done"]), (1, 1))
        self.assertEqual(
            (limits["new_remaining"], limits["queue_new"], limits["hidden_new"], limits["queue_review"]),
            (1, 1, 294, 1),
        )

    def test_daily_limits_are_global_per_mode_and_reset_on_new_day(self):
        cards = self._cards()
        decks = self.client.get("/api/overview").get_json()["decks"]
        hsk2 = next(deck for deck in decks if deck["slug"] == "hskstory-hsk2")
        day1 = self._local_ms(2026, 12, 26, 23, 50)
        day2 = self._local_ms(2026, 12, 27, 0, 10)
        with mock.patch.object(app_module, "now_ms", return_value=day1):
            self.assertEqual(
                self.client.put("/api/settings", json={"new_limit": 1, "review_limit": 1}).status_code, 200
            )
            res = self.client.post(f"/api/cards/{cards[0]['id']}/review", json={"rating": GOOD})
            self.assertEqual(res.status_code, 200)

            # Counters and settings apply to the whole mode, not to a single deck.
            other = self.client.get(f"/api/session?deck_id={hsk2['id']}").get_json()
            self.assertEqual(
                (other["limits"]["new_done"], other["limits"]["queue_new"], other["limits"]["hidden_new"]),
                (1, 0, 197),
            )
            own = self.client.get("/api/session").get_json()
            self.assertEqual(
                (own["limits"]["new_done"], own["limits"]["queue_new"], own["limits"]["hidden_new"]),
                (1, 0, 299),
            )
            self.assertEqual((own["limits"]["queue_review"], own["limits"]["hidden_total"]), (0, 299))
            # «Продолжить сверх лимита» opens the deck without touching the counters.
            over = self.client.get(
                f"/api/session?deck_id={hsk2['id']}&ignore_limits=1"
            ).get_json()
            self.assertEqual(
                (len(over["queue"]), over["limits"]["ignored"], over["limits"]["hidden_total"]),
                (197, True, 0),
            )
            self.assertEqual(over["limits"]["new_done"], 1)

            # Anki/Quizlet has its own counters and is not affected by Writing.
            anki = self.client.get("/api/session?type=anki").get_json()
            self.assertEqual(
                (anki["limits"]["new_done"], anki["limits"]["queue_new"], anki["limits"]["hidden_new"]),
                (0, 1, 299),
            )
            anki_review = self.client.post(
                f"/api/cards/{cards[1]['id']}/review",
                json={"rating": GOOD, "mode": "anki", "reveal": True, "pinyin": ""},
            )
            self.assertEqual(anki_review.status_code, 200)
            anki = self.client.get("/api/session?type=anki").get_json()
            self.assertEqual((anki["limits"]["new_done"], anki["limits"]["queue_new"]), (1, 0))
            writing = self.client.get("/api/session").get_json()
            self.assertEqual((writing["limits"]["new_done"], writing["limits"]["queue_new"]), (1, 0))

        # After the local midnight the daily counters start from zero.
        with mock.patch.object(app_module, "now_ms", return_value=day2):
            writing = self.client.get("/api/session").get_json()
            self.assertEqual(
                (
                    writing["limits"]["new_done"], writing["limits"]["review_done"],
                    writing["limits"]["new_remaining"],
                ),
                (0, 0, 1),
            )
            self.assertEqual(
                (writing["limits"]["queue_new"], writing["limits"]["hidden_new"]),
                (1, 298),
            )
            # The card studied yesterday has reached its 10-minute learning step.
            self.assertEqual(
                (writing["limits"]["learning_available"], writing["limits"]["queue_review"]),
                (1, 1),
            )
            anki = self.client.get("/api/session?type=anki").get_json()
            self.assertEqual((anki["limits"]["new_done"], anki["limits"]["queue_new"]), (0, 1))

    def test_suspend_card_per_mode_and_reset_rules(self):
        cards = self._cards()
        a, b = cards[0], cards[1]
        res = self.client.post(f"/api/cards/{a['id']}/suspend", json={"mode": "writing", "suspended": True})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(
            set(body.keys()), {"card_id", "mode", "suspended", "leech", "progress", "modes"}
        )
        self.assertTrue(body["suspended"])
        self.assertFalse(body["leech"])
        self.assertEqual((body["card_id"], body["mode"]), (a["id"], "writing"))
        self.assertTrue(body["progress"]["suspended"])
        self.assertTrue(body["modes"]["writing"]["suspended"])
        self.assertFalse(body["modes"]["anki"]["suspended"])
        self.assertEqual(set(body["modes"]), {"writing", "anki"})

        # Queue, overview counters and both card payloads reflect the suspension.
        writing = self.client.get("/api/session").get_json()
        anki = self.client.get("/api/session?type=anki").get_json()
        self.assertNotIn(a["id"], {item["id"] for item in writing["queue"]})
        self.assertIn(a["id"], {item["id"] for item in anki["queue"]})
        self.assertEqual((len(writing["queue"]), len(anki["queue"])), (299, 300))
        self.assertEqual(
            (writing["limits"]["new_available"], writing["limits"]["queue_new"], writing["limits"]["hidden_total"]),
            (299, 299, 0),
        )
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual(deck["modes"]["writing"], mode_stats(new_count=299, suspended_count=1))
        self.assertEqual(deck["modes"]["anki"], mode_stats(new_count=300))
        self.assertEqual((deck["new_count"], deck["suspended_count"]), (299, 1))
        for url in ("/api/cards?deck_id=1", "/api/cards?deck_id=1&compact=1"):
            items = {c["id"]: c for c in self.client.get(url).get_json()["cards"]}
            self.assertTrue(items[a["id"]]["modes"]["writing"]["suspended"], url)
            self.assertFalse(items[a["id"]]["modes"]["anki"]["suspended"], url)
            self.assertFalse(items[a["id"]]["modes"]["writing"]["leech"], url)
        full_a = next(c for c in self._cards() if c["id"] == a["id"])
        self.assertTrue(full_a["suspended"])  # legacy top-level mirrors Writing
        self.assertFalse(full_a["leech"])

        # A suspended due review is excluded from due/review counters and the queue.
        self._make_due_review(b)
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual(
            deck["modes"]["writing"],
            mode_stats(new_count=298, review_count=1, due_count=1, suspended_count=1),
        )
        self.assertEqual(
            self.client.post(f"/api/cards/{b['id']}/suspend", json={"mode": "writing", "suspended": True}).status_code,
            200,
        )
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual(deck["modes"]["writing"], mode_stats(new_count=298, suspended_count=2))
        queue = self.client.get("/api/session").get_json()["queue"]
        self.assertNotIn(b["id"], {item["id"] for item in queue})
        self.assertEqual(len(queue), 298)
        anki_limits = self.client.get("/api/session?type=anki").get_json()["limits"]
        self.assertEqual((anki_limits["queue_review"], anki_limits["queue_new"]), (0, 300))

        # Anki suspension is independent from Writing.
        self.client.post(f"/api/cards/{a['id']}/suspend", json={"mode": "writing", "suspended": False})
        res = self.client.post(f"/api/cards/{a['id']}/suspend", json={"mode": "anki"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["modes"]["anki"]["suspended"])
        self.assertFalse(res.get_json()["modes"]["writing"]["suspended"])
        writing = self.client.get("/api/session").get_json()
        anki = self.client.get("/api/session?type=anki").get_json()
        self.assertIn(a["id"], {item["id"] for item in writing["queue"]})
        self.assertNotIn(a["id"], {item["id"] for item in anki["queue"]})
        self.assertEqual((len(writing["queue"]), len(anki["queue"])), (299, 299))
        # Omitting the mode targets Writing and omitting the body suspends.
        self.assertEqual(self.client.post(f"/api/cards/{a['id']}/suspend").status_code, 200)
        self.assertTrue(self._progress(a["id"], "writing")["suspended"])
        res = self.client.post(f"/api/cards/{a['id']}/suspend", json={"mode": "writing", "suspended": False})
        self.assertFalse(res.get_json()["modes"]["writing"]["suspended"])

        # Validation and unknown cards.
        for payload in ({"mode": "free", "suspended": True}, {"mode": 5}, {"mode": "all"}):
            res = self.client.post(f"/api/cards/{a['id']}/suspend", json=payload)
            self.assertEqual(res.status_code, 400, payload)
            self.assertEqual(res.get_json(), {"error": "Недопустимый режим тренировки."})
        for payload in (
            {"mode": "writing", "suspended": "yes"},
            {"mode": "writing", "suspended": 1},
            {"mode": "writing", "suspended": None},
        ):
            res = self.client.post(f"/api/cards/{a['id']}/suspend", json=payload)
            self.assertEqual(res.status_code, 400, payload)
            self.assertEqual(res.get_json(), {"error": "Некорректное значение отложения."})
        res = self.client.post("/api/cards/999999/suspend", json={"mode": "writing", "suspended": True})
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json(), {"error": "Карточка не найдена."})
        res = self.client.get(f"/api/cards/{a['id']}/suspend")
        self.assertEqual(res.status_code, 405)
        res.close()

        # Editing the answer resets progress and returns suspended cards to training;
        # a translation-only edit keeps the suspension.
        created = self.client.post(
            "/api/cards", json={"ru": "отложенная", "hanzi": "好", "pinyin": "hao3"}
        )
        self.assertEqual(created.status_code, 201)
        new_id = created.get_json()["card"]["id"]
        for mode in ("writing", "anki"):
            self.assertEqual(
                self.client.post(
                    f"/api/cards/{new_id}/suspend", json={"mode": mode, "suspended": True}
                ).status_code,
                200,
            )
        res = self.client.put(
            f"/api/cards/{new_id}", json={"ru": "отложенная", "hanzi": "你好", "pinyin": "ni3hao3"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["progress_reset"])
        payload = res.get_json()["card"]
        self.assertFalse(payload["modes"]["writing"]["suspended"])
        self.assertFalse(payload["modes"]["anki"]["suspended"])
        self.assertEqual(
            (self._progress(new_id, "writing")["suspended"], self._progress(new_id, "anki")["suspended"]),
            (0, 0),
        )
        for mode in ("writing", "anki"):
            self.client.post(f"/api/cards/{new_id}/suspend", json={"mode": mode, "suspended": True})
        res = self.client.put(
            f"/api/cards/{new_id}", json={"ru": "отложенная 2", "hanzi": "你好", "pinyin": "ni3hao3"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["progress_reset"])
        self.assertEqual(
            (self._progress(new_id, "writing")["suspended"], self._progress(new_id, "anki")["suspended"]),
            (1, 1),
        )

        # Deck reset clears suspension and only for the requested mode.
        self.assertEqual(self.client.post("/api/decks/1/reset", json={"mode": "writing"}).status_code, 200)
        self.assertEqual(self._progress(new_id, "writing")["suspended"], 0)
        self.assertEqual(self._progress(new_id, "anki")["suspended"], 1)
        self.assertEqual(self.client.post("/api/decks/1/reset", json={"mode": "anki"}).status_code, 200)
        self.assertEqual(self._progress(new_id, "anki")["suspended"], 0)

    def test_leech_threshold_auto_suspend_requeue_and_undo(self):
        cards = self._cards()
        a, b, c, d, e = cards[0], cards[1], cards[2], cards[3], cards[4]
        self.assertEqual(self.client.put("/api/settings", json={"leech_threshold": 2}).status_code, 200)
        self._make_due_review(a, lapses=1)
        self._make_due_review(b, lapses=0)

        # «Снова» on a review card increments lapses; below the threshold it requeues.
        res = self.client.post(f"/api/cards/{b['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        first = res.get_json()
        self.assertEqual((first["progress"]["lapses"], first["progress"]["state"]), (1, "relearning"))
        self.assertFalse(first["leech"])
        self.assertFalse(first["suspended"])
        self.assertFalse(first["progress"]["suspended"])
        self.assertTrue(first["requeue"])

        # Reaching the threshold on «Снова» in review → «Трудная» and auto-suspended.
        res = self.client.post(f"/api/cards/{a['id']}/review", json={"rating": AGAIN})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual((body["progress"]["lapses"], body["progress"]["state"]), (2, "relearning"))
        self.assertTrue(body["leech"])
        self.assertTrue(body["suspended"])
        self.assertTrue(body["progress"]["suspended"])
        self.assertFalse(body["requeue"])
        prog = self._progress(a["id"], "writing")
        self.assertEqual((prog["suspended"], prog["lapses"]), (1, 2))
        self.assertEqual(self._progress(a["id"], "anki")["suspended"], 0)

        queue_ids = {item["id"] for item in self.client.get("/api/session").get_json()["queue"]}
        self.assertNotIn(a["id"], queue_ids)
        self.assertNotIn(b["id"], queue_ids)  # relearning is due in 10 minutes
        self.assertEqual(len(queue_ids), 298)
        anki_ids = {item["id"] for item in self.client.get("/api/session?type=anki").get_json()["queue"]}
        self.assertIn(a["id"], anki_ids)
        deck = self.client.get("/api/overview").get_json()["deck"]
        self.assertEqual(
            deck["modes"]["writing"], mode_stats(new_count=298, learning_count=1, suspended_count=1)
        )
        self.assertEqual(deck["modes"]["anki"]["suspended_count"], 0)
        for url in ("/api/cards?deck_id=1", "/api/cards?deck_id=1&compact=1"):
            items = {card["id"]: card for card in self.client.get(url).get_json()["cards"]}
            self.assertEqual(
                (items[a["id"]]["modes"]["writing"]["leech"], items[a["id"]]["modes"]["writing"]["suspended"]),
                (True, True),
                url,
            )
            self.assertEqual(
                (items[b["id"]]["modes"]["writing"]["leech"], items[b["id"]]["modes"]["writing"]["suspended"]),
                (False, False),
                url,
            )
            self.assertFalse(items[a["id"]]["modes"]["anki"]["leech"], url)
            self.assertFalse(items[a["id"]]["modes"]["anki"]["suspended"], url)

        # Undo returns the card to review, clears the suspension and the badge.
        undo = self.client.post(f"/api/reviews/{body['review_id']}/undo")
        self.assertEqual(undo.status_code, 200)
        undone = undo.get_json()["progress"]
        self.assertEqual((undone["state"], undone["lapses"], undone["suspended"]), ("review", 1, False))
        self.assertEqual(
            (self._progress(a["id"], "writing")["suspended"], self._progress(a["id"], "writing")["lapses"]),
            (0, 1),
        )
        queue_ids = {item["id"] for item in self.client.get("/api/session").get_json()["queue"]}
        self.assertIn(a["id"], queue_ids)
        items = {
            card["id"]: card for card in self.client.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertEqual(
            (items[a["id"]]["modes"]["writing"]["leech"], items[a["id"]]["modes"]["writing"]["suspended"]),
            (False, False),
        )

        # With a higher threshold the same rating stays below it.
        self.assertEqual(self.client.put("/api/settings", json={"leech_threshold": 3}).status_code, 200)
        res = self.client.post(f"/api/cards/{a['id']}/review", json={"rating": AGAIN})
        second = res.get_json()
        self.assertEqual((second["progress"]["lapses"], second["leech"], second["suspended"]), (2, False, False))
        self.assertTrue(second["requeue"])
        # Lowering the threshold marks the card «Трудная» without suspending it retroactively.
        self.assertEqual(self.client.put("/api/settings", json={"leech_threshold": 2}).status_code, 200)
        items = {
            card["id"]: card for card in self.client.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertEqual(
            (items[a["id"]]["modes"]["writing"]["leech"], items[a["id"]]["modes"]["writing"]["suspended"]),
            (True, False),
        )

        # A new card cannot auto-suspend on «Снова» (lapses only grow in review).
        res = self.client.post(f"/api/cards/{c['id']}/review", json={"rating": AGAIN})
        new_again = res.get_json()
        self.assertEqual((new_again["leech"], new_again["suspended"], new_again["requeue"]), (False, False, True))
        # An existing card with enough lapses already shows the badge in the payload.
        self._make_due_review(d, lapses=5)
        items = {
            card["id"]: card for card in self.client.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertEqual(
            (items[d["id"]]["modes"]["writing"]["leech"], items[d["id"]]["modes"]["writing"]["suspended"]),
            (True, False),
        )
        self.assertFalse(items[d["id"]]["modes"]["anki"]["leech"])

        # A threshold of 1 suspends on the very first lapse.
        self.assertEqual(self.client.put("/api/settings", json={"leech_threshold": 1}).status_code, 200)
        self._make_due_review(e, lapses=0)
        res = self.client.post(f"/api/cards/{e['id']}/review", json={"rating": AGAIN})
        last = res.get_json()
        self.assertEqual((last["progress"]["lapses"], last["leech"], last["suspended"], last["requeue"]), (1, True, True, False))
        self.assertEqual(self._progress(e["id"], "writing")["suspended"], 1)

    def test_undo_of_legacy_snapshot_without_suspended(self):
        card = self._cards()[0]
        stamp = int(time.time() * 1000)
        old_snapshot = {
            "state": "review", "due_at": 0, "interval_days": 5.0, "ease": 2.5,
            "reps": 3, "lapses": 1, "remaining_steps": 0,
            "last_review_at": None, "last_rating": None,
        }
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    """
                    UPDATE progress
                    SET state = 'relearning', due_at = ?, interval_days = 1.0, ease = 2.5, reps = 4,
                        lapses = 2, remaining_steps = 1, last_review_at = ?, last_rating = 'again',
                        suspended = 1
                    WHERE card_id = ? AND mode = 'writing'
                    """,
                    (stamp + 10 * MIN_MS, stamp, card["id"]),
                )
                cur = conn.execute(
                    """
                    INSERT INTO reviews (card_id, mode, reviewed_at, rating, was_new, prev_progress)
                    VALUES (?, 'writing', ?, 'again', 0, ?)
                    """,
                    (card["id"], stamp, json.dumps(old_snapshot)),
                )
                review_id = cur.lastrowid
        finally:
            conn.close()
        res = self.client.post(f"/api/reviews/{review_id}/undo")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["progress"]["suspended"])
        prog = self._progress(card["id"], "writing")
        self.assertEqual((prog["state"], prog["lapses"], prog["suspended"]), ("review", 1, 0))
        self.assertEqual(self._review_count(), 0)

    def test_migration_adds_suspended_column(self):
        # Simulate a phase-2 database: modes and remaining_steps exist, suspended does not.
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute("ALTER TABLE progress RENAME TO progress_phase2")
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
                        PRIMARY KEY (card_id, mode)
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO progress (card_id, mode, state, due_at, interval_days, ease, reps, lapses,
                                          remaining_steps, last_review_at, last_rating)
                    SELECT card_id, mode, state, due_at, interval_days, ease, reps, lapses,
                           remaining_steps, last_review_at, last_rating
                    FROM progress_phase2
                    """
                )
                conn.execute("DROP TABLE progress_phase2")
                conn.execute(
                    "UPDATE progress SET state = 'review', due_at = 0, interval_days = 5.0, reps = 3, lapses = 5 "
                    "WHERE card_id = 1 AND mode = 'writing'"
                )
            cols = {row[1] for row in conn.execute("PRAGMA table_info(progress)")}
        finally:
            conn.close()
        self.assertNotIn("suspended", cols)

        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        cards = {
            c["id"]: c for c in client2.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertEqual(cards[1]["modes"]["writing"]["state"], "review")
        self.assertEqual(cards[1]["modes"]["writing"]["lapses"], 5)
        self.assertFalse(cards[1]["modes"]["writing"]["suspended"])
        self.assertFalse(cards[1]["modes"]["writing"]["leech"])
        self.assertEqual(cards[1]["modes"]["anki"]["state"], "new")
        self.assertIn(1, {item["id"] for item in client2.get("/api/session").get_json()["queue"]})
        # Existing rows got suspended = 0 and the default threshold marks them when lowered.
        self.assertEqual(client2.put("/api/settings", json={"leech_threshold": 5}).status_code, 200)
        cards = {
            c["id"]: c for c in client2.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertTrue(cards[1]["modes"]["writing"]["leech"])
        self.assertFalse(cards[1]["modes"]["writing"]["suspended"])
        # Running the migration again changes nothing.
        app3 = create_app(db_path=self.db_path)
        client3 = app3.test_client()
        self.assertEqual(
            (client3.put("/api/settings", json={"new_limit": 5}).status_code, client3.get("/api/settings").get_json()["new_limit"]),
            (200, 5),
        )
        cards3 = {
            c["id"]: c for c in client3.get("/api/cards?deck_id=1&compact=1").get_json()["cards"]
        }
        self.assertTrue(cards3[1]["modes"]["writing"]["leech"])
        self.assertFalse(cards3[1]["modes"]["writing"]["suspended"])

    # ---- cards CRUD
    def test_card_crud_and_reset(self):
        payload = {"ru": "тестовое слово", "hanzi": "你好", "pinyin": "ni3 hao3"}
        res = self.client.post("/api/cards", json=payload)
        self.assertEqual(res.status_code, 201)
        card = res.get_json()["card"]
        self.assertEqual(card["ru"], "тестовое слово")
        self.assertEqual(card["hanzi"], "你好")
        self.assertEqual(card["pinyin"], "nǐ hǎo")
        self.assertEqual(card["pinyin_norm"], "nǐhǎo")
        self.assertEqual(card["idx"], 301)
        self.assertEqual(card["state"], "new")
        self.assertEqual(card["modes"]["writing"]["state"], "new")
        self.assertEqual(card["modes"]["anki"]["state"], "new")
        self.assertEqual(len(self._cards()), 301)
        cid = card["id"]

        # Review it in both modes, then edit only Russian → progress must survive
        for _ in range(2):  # pass both learning steps → review
            self.client.post(f"/api/cards/{cid}/review", json={"rating": GOOD})
            self.client.post(f"/api/cards/{cid}/review", json={"rating": GOOD, "mode": "anki"})
        res = self.client.put(f"/api/cards/{cid}", json={"ru": "новый текст", "hanzi": "你好", "pinyin": "nǐ hǎo"})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["card"]["ru"], "новый текст")
        self.assertEqual(data["card"]["state"], "review")
        self.assertEqual(data["card"]["modes"]["writing"]["state"], "review")
        self.assertEqual(data["card"]["modes"]["anki"]["state"], "review")
        self.assertFalse(data["progress_reset"])
        self.assertEqual(self._progress(cid, "writing")["state"], "review")
        self.assertEqual(self._progress(cid, "anki")["state"], "review")

        # Edit answer → progress resets in both modes
        res = self.client.put(
            f"/api/cards/{cid}", json={"ru": "новый текст", "hanzi": "你们", "pinyin": "ni3 men5"}
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["progress_reset"])
        self.assertEqual(data["card"]["pinyin"], "nǐ men")
        self.assertEqual(data["card"]["state"], "new")
        self.assertEqual(data["card"]["modes"]["writing"]["state"], "new")
        self.assertEqual(data["card"]["modes"]["anki"]["state"], "new")
        for mode in ("writing", "anki"):
            prog = self._progress(cid, mode)
            self.assertEqual((prog["state"], prog["reps"], prog["interval_days"], prog["ease"]), ("new", 0, 0.0, 2.5))
            self.assertIsNone(prog["last_review_at"])

        # Delete (progress rows are removed with the card)
        res = self.client.delete(f"/api/cards/{cid}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), {"deleted": True})
        self.assertIsNone(self._progress(cid, "writing"))
        self.assertIsNone(self._progress(cid, "anki"))
        self.assertEqual(len(self._cards()), 300)
        self.assertEqual(self.client.delete(f"/api/cards/{cid}").status_code, 404)
        self.assertEqual(self.client.put(f"/api/cards/{cid}", json=payload).status_code, 404)

    def test_card_validation(self):
        bad_payloads = [
            {},
            {"ru": " ", "hanzi": "好", "pinyin": "hao3"},
            {"ru": "привет 好", "hanzi": "好", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "hello", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "好a", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "好，好", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "好好好好好好好", "pinyin": "hao3"},
            {"ru": "слово", "hanzi": "好", "pinyin": ""},
            {"ru": "слово", "hanzi": "好", "pinyin": "123"},
            {"ru": "слово", "hanzi": "好", "pinyin": "hao3!"},
            {"ru": "x" * 141, "hanzi": "好", "pinyin": "hao3"},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                res = self.client.post("/api/cards", json=payload)
                self.assertEqual(res.status_code, 400)
                self.assertIn("error", res.get_json())
        # Unsupported simplified character
        unsupported = next(chr(c) for c in range(0x9FFF, 0x4E00, -1) if chr(c) not in self.app.config["SUPPORTED_CHARS"])
        res = self.client.post("/api/cards", json={"ru": "редкое", "hanzi": unsupported, "pinyin": "hao3"})
        self.assertEqual(res.status_code, 400)
        self.assertIn(unsupported, res.get_json()["error"])
        # Not JSON at all
        res = self.client.post("/api/cards", data="oops", content_type="text/plain")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(self._cards()), 300)

    def test_card_create_accepts_marked_and_numeric_pinyin(self):
        cases = [("ni3 hao3", "nǐ hǎo"), ("Nǐ hǎo", "Nǐ hǎo"), ("lv4", "lǜ"), ("nu:3", "nǚ"), ("ma5", "ma")]
        for typed, stored in cases:
            with self.subTest(typed=typed):
                res = self.client.post("/api/cards", json={"ru": "проверка " + typed, "hanzi": "好", "pinyin": typed})
                self.assertEqual(res.status_code, 201)
                self.assertEqual(res.get_json()["card"]["pinyin"], stored)

    # ---- settings
    def test_settings_defaults_and_update(self):
        res = self.client.get("/api/settings")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), DEFAULT_SETTINGS)
        self.assertEqual(len(ALLOWED_FONTS), 14)
        self.assertIn("bahnschrift", ALLOWED_FONTS)
        self.assertEqual(ALLOWED_THEMES, ("violet", "blue", "teal", "green", "rose", "amber"))
        self.assertEqual(ALLOWED_EXAMPLE_RATES, (0.5, 0.75, 1.0))
        self.assertEqual(DEFAULT_SETTINGS["theme"], "violet")
        self.assertEqual(DEFAULT_SETTINGS["example_rate"], 0.75)
        self.assertEqual(self.client.put("/api/settings", json=DEFAULT_SETTINGS).get_json(), DEFAULT_SETTINGS)

        # Theme + font + hotkeys + order + sentence speed update; legacy new_per_day is ignored.
        res = self.client.put(
            "/api/settings",
            json={
                "theme": "Blue",
                "font": "Georgia",
                "hotkey_again": "F",
                "hotkey_good": "D",
                "card_order": "Reverse",
                "example_rate": 0.5,
                "new_per_day": 7,
            },
        )
        self.assertEqual(res.status_code, 200)
        saved = {
            "theme": "blue",
            "font": "georgia",
            "hotkey_again": "f",
            "hotkey_good": "d",
            "hotkey_word": "r",
            "hotkey_sentence": "t",
            "hotkey_undo_rating": "ctrl+z",
            "hotkey_hint": "h",
            "hotkey_undo_stroke": "z",
            "hotkey_clear_strokes": "delete",
            "hotkey_replay_strokes": "p",
            "card_order": "reverse",
            "example_rate": 0.5,
            "context_spoiler": False,
            "context_spoiler_pinyin": False,
            "auto_pronounce": False,
            "write_zoom": 100,
            "write_fullscreen_size": 0,
            "brush_style": "pen",
            "brush_size": 100,
            "brush_opacity": 100,
            "brush_color": "#ece9f4",
            "draw_sound": False,
            "draw_sound_style": "soft_wood",
            "draw_sound_volume": 80,
            "auto_update": False,
            "new_limit": 0,
            "review_limit": 0,
            "leech_threshold": 8,
        }
        self.assertEqual(res.get_json(), saved)
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(ov["settings"], saved)
        self.assertEqual(len(self.client.get("/api/session").get_json()["queue"]), 300)
        self.assertNotIn("new_per_day", self.client.get("/api/session").get_json()["settings"])

        # Rejected updates leave settings untouched.
        res = self.client.put("/api/settings", json={"hotkey_good": " "})
        self.assertEqual(res.status_code, 400)
        bad = [
            {"hotkey_again": "f", "hotkey_good": "f"},
            {"hotkey_word": "d"},
            {"hotkey_sentence": "r"},
            {"hotkey_again": "t"},
            {"hotkey_sentence": "d"},
            {"hotkey_again": "ff"},
            {"hotkey_good": ""},
            {"hotkey_again": 5},
            {"hotkey_good": None},
            {"hotkey_word": " "},
            {"hotkey_word": "rr"},
            {"hotkey_word": ""},
            {"hotkey_word": 7},
            {"hotkey_sentence": None},
            {"hotkey_sentence": "tt"},
            {"hotkey_undo_rating": ""},
            {"hotkey_undo_rating": "ctrl+"},
            {"hotkey_undo_rating": "ctrl+ctrl+z"},
            {"hotkey_undo_rating": "meta+z"},
            {"hotkey_undo_rating": "enter"},
            {"hotkey_hint": 5},
            {"hotkey_hint": "f13"},
            {"hotkey_undo_stroke": None},
            {"hotkey_undo_stroke": "shift+"},
            {"hotkey_undo_stroke": "ctrl+ctrl+backspace"},
            {"hotkey_clear_strokes": []},
            {"hotkey_clear_strokes": "delete+delete"},
            {"hotkey_replay_strokes": 0},
            {"hotkey_replay_strokes": " "},
            {"hotkey_replay_strokes": "pp"},
            {"font": "comic sans"},
            {"font": "Cambria"},
            {"font": ""},
            {"font": None},
            {"font": 42},
            {"font": "bahnschrift; color: red"},
            {"card_order": "sideways"},
            {"card_order": None},
            {"theme": "neon"},
            {"theme": "Тёмная"},
            {"theme": ""},
            {"theme": None},
            {"theme": 3},
            {"theme": "violet; color: red"},
            {"example_rate": 0.9},
            {"example_rate": 2},
            {"example_rate": 0},
            {"example_rate": -0.5},
            {"example_rate": True},
            {"example_rate": None},
            {"example_rate": "0.5"},
            {"example_rate": "fast"},
            {"example_rate": [0.5]},
            {"context_spoiler": "true"},
            {"context_spoiler": "false"},
            {"context_spoiler": 1},
            {"context_spoiler": 0},
            {"context_spoiler": None},
            {"context_spoiler": [True]},
            {"context_spoiler_pinyin": "true"},
            {"context_spoiler_pinyin": "false"},
            {"context_spoiler_pinyin": 1},
            {"context_spoiler_pinyin": 0},
            {"context_spoiler_pinyin": None},
            {"context_spoiler_pinyin": [True]},
            {"auto_pronounce": "true"},
            {"auto_pronounce": "false"},
            {"auto_pronounce": 1},
            {"auto_pronounce": 0},
            {"auto_pronounce": None},
            {"auto_pronounce": [True]},
            {"write_zoom": 0},
            {"write_zoom": 110},
            {"write_zoom": 325},
            {"write_zoom": "125"},
            {"write_zoom": None},
            {"write_zoom": True},
            {"write_zoom": 125.5},
            {"write_fullscreen_size": -1},
            {"write_fullscreen_size": 500},
            {"write_fullscreen_size": 900},
            {"write_fullscreen_size": 1800},
            {"write_fullscreen_size": "1000"},
            {"write_fullscreen_size": None},
            {"write_fullscreen_size": True},
            {"write_fullscreen_size": 1000.5},
            {"brush_style": "fountain"},
            {"brush_style": "standard"},
            {"brush_style": "ordinary"},
            {"brush_style": "pencil"},
            {"brush_style": "marker"},
            {"brush_style": "brush"},
            {"brush_style": "calligraphy"},
            {"brush_style": "airbrush"},
            {"brush_style": "watercolor"},
            {"brush_style": ""},
            {"brush_style": "   "},
            {"brush_style": None},
            {"brush_style": 5},
            {"brush_style": ["pen"]},
            {"brush_style": "pero"},
            {"brush_style": "krita"},
            {"brush_size": 19},
            {"brush_size": 401},
            {"brush_size": 0},
            {"brush_size": -100},
            {"brush_size": 100.5},
            {"brush_size": "100"},
            {"brush_size": None},
            {"brush_size": True},
            {"brush_size": [100]},
            {"brush_opacity": 0},
            {"brush_opacity": 101},
            {"brush_opacity": -1},
            {"brush_opacity": 50.5},
            {"brush_opacity": "50"},
            {"brush_opacity": None},
            {"brush_opacity": True},
            {"brush_opacity": [50]},
            {"brush_color": "black"},
            {"brush_color": "light"},
            {"brush_color": "gold"},
            {"brush_color": "#abc"},
            {"brush_color": "#12345g"},
            {"brush_color": "#1234567"},
            {"brush_color": "#123456; color: red"},
            {"brush_color": "#ece9f4ff"},
            {"brush_color": ""},
            {"brush_color": None},
            {"brush_color": 1},
            {"brush_color": {"light": True}},
            {"draw_sound": "chalk"},
            {"draw_sound": "off"},
            {"draw_sound": "on"},
            {"draw_sound": "true"},
            {"draw_sound": ""},
            {"draw_sound": "   "},
            {"draw_sound": None},
            {"draw_sound": 0},
            {"draw_sound": 1},
            {"draw_sound_style": "wood"},
            {"draw_sound_style": "chalk"},
            {"draw_sound_style": "menu"},
            {"draw_sound_style": "sleep"},
            {"draw_sound_style": ""},
            {"draw_sound_style": "   "},
            {"draw_sound_style": None},
            {"draw_sound_style": 0},
            {"draw_sound_style": True},
            {"draw_sound_style": ["menu_click"]},
            {"draw_sound_style": {"style": "menu_click"}},
            {"draw_sound": ["on"]},
            {"draw_sound": {"on": True}},
            {"draw_sound_volume": -1},
            {"draw_sound_volume": 101},
            {"draw_sound_volume": 50.5},
            {"draw_sound_volume": "50"},
            {"draw_sound_volume": None},
            {"draw_sound_volume": True},
            {"draw_sound_volume": [50]},
            {"draw_sound_volume": {"volume": 50}},
            {"new_limit": -1},
            {"new_limit": 10000},
            {"new_limit": 1.5},
            {"new_limit": "5"},
            {"new_limit": True},
            {"new_limit": None},
            {"review_limit": -1},
            {"review_limit": 10000},
            {"review_limit": "10"},
            {"review_limit": False},
            {"leech_threshold": 0},
            {"leech_threshold": -2},
            {"leech_threshold": 100},
            {"leech_threshold": 2.5},
            {"leech_threshold": "8"},
            {"leech_threshold": True},
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                res = self.client.put("/api/settings", json=payload)
                self.assertEqual(res.status_code, 400)
                self.assertIn("error", res.get_json())
        for payload, message in (
            ({"theme": "neon"}, "Выберите цвет темы из списка."),
            (
                {"hotkey_word": "d"},
                "Клавиши «Хорошо» и «Прослушать слово» не должны совпадать.",
            ),
            (
                {"hotkey_sentence": "r"},
                "Клавиши «Прослушать слово» и «Прослушать предложение» не должны совпадать.",
            ),
            (
                {"hotkey_again": "t"},
                "Клавиши «Снова» и «Прослушать предложение» не должны совпадать.",
            ),
            (
                {"hotkey_word": "H"},
                "Клавиши «Прослушать слово» и «Подсказка Writing» не должны совпадать.",
            ),
            (
                {"hotkey_sentence": "Z"},
                "Клавиши «Прослушать предложение» и «Отменить последний штрих Writing» не должны совпадать.",
            ),
            (
                {"hotkey_undo_rating": "h"},
                "Клавиши «Отменить оценку» и «Подсказка Writing» не должны совпадать.",
            ),
            (
                {"hotkey_clear_strokes": "p"},
                "Клавиши «Очистить все клетки Writing» и «Повторить порядок черт Writing» не должны совпадать.",
            ),
            ({"example_rate": 0.9}, "Выберите скорость озвучки предложений из списка."),
            (
                {"context_spoiler": "true"},
                "Настройка спойлера принимает только значение «включено» или «выключено».",
            ),
            (
                {"context_spoiler_pinyin": "true"},
                "Настройка спойлера пиньиня принимает только значение «включено» или «выключено».",
            ),
            (
                {"auto_pronounce": "true"},
                "Настройка автоозвучки принимает только значение «включено» или «выключено».",
            ),
            (
                {"write_zoom": 110},
                "Масштаб поля для рисования: выберите значение из списка.",
            ),
            (
                {"write_fullscreen_size": 900},
                "Размер поля на весь экран: выберите значение из списка.",
            ),
            ({"brush_style": "fountain"}, "Стиль кисти: выберите значение из списка."),
            ({"brush_style": "standard"}, "Стиль кисти: выберите значение из списка."),
            ({"brush_style": "calligraphy"}, "Стиль кисти: выберите значение из списка."),
            ({"brush_style": "watercolor"}, "Стиль кисти: выберите значение из списка."),
            ({"brush_style": "airbrush"}, "Стиль кисти: выберите значение из списка."),
            ({"brush_size": 19}, "Толщина кисти: целое число от 20 до 400%."),
            ({"brush_size": 401}, "Толщина кисти: целое число от 20 до 400%."),
            ({"brush_size": "100"}, "Толщина кисти: целое число от 20 до 400%."),
            ({"brush_opacity": 0}, "Непрозрачность кисти: целое число от 1 до 100%."),
            ({"brush_opacity": 101}, "Непрозрачность кисти: целое число от 1 до 100%."),
            ({"brush_opacity": "50"}, "Непрозрачность кисти: целое число от 1 до 100%."),
            ({"brush_color": "black"}, "Цвет кисти: укажите цвет в формате #RRGGBB."),
            ({"brush_color": "gold"}, "Цвет кисти: укажите цвет в формате #RRGGBB."),
            ({"draw_sound": "on"}, "Настройка звука рисования принимает только значение «включено» или «выключено»."),
            ({"draw_sound": "off"}, "Настройка звука рисования принимает только значение «включено» или «выключено»."),
            ({"draw_sound": 1}, "Настройка звука рисования принимает только значение «включено» или «выключено»."),
            ({"draw_sound": None}, "Настройка звука рисования принимает только значение «включено» или «выключено»."),
            ({"draw_sound_style": "wood"}, "Звук нажатия: выберите значение из списка."),
            ({"draw_sound_volume": -1}, "Громкость звука рисования: целое число от 0 до 100%."),
            ({"draw_sound_volume": 101}, "Громкость звука рисования: целое число от 0 до 100%."),
            ({"draw_sound_volume": "50"}, "Громкость звука рисования: целое число от 0 до 100%."),
            ({"new_limit": -1}, "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения)."),
            ({"review_limit": 10000}, "Лимит повторений: целое число от 0 до 9999 (0 — без ограничения)."),
            ({"leech_threshold": 0}, "Порог трудных карточек: целое число от 1 до 99."),
        ):
            res = self.client.put("/api/settings", json=payload)
            self.assertEqual(res.get_json(), {"error": message})
        res = self.client.put("/api/settings", data="x", content_type="text/plain")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.get("/api/settings").get_json(), saved)

        # Partial updates keep other values.
        res = self.client.put("/api/settings", json={"font": "candara"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), dict(saved, font="candara"))
        res = self.client.put("/api/settings", json={"hotkey_good": "k"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), dict(saved, font="candara", hotkey_good="k"))
        res = self.client.put("/api/settings", json={"hotkey_word": "j", "hotkey_sentence": "y"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.get_json(),
            dict(saved, font="candara", hotkey_good="k", hotkey_word="j", hotkey_sentence="y"),
        )
        res = self.client.put("/api/settings", json={"card_order": "forward"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.get_json(),
            dict(
                saved, font="candara", hotkey_good="k", hotkey_word="j", hotkey_sentence="y",
                card_order="forward",
            ),
        )
        res = self.client.put("/api/settings", json={"theme": "rose"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["theme"], "rose")
        self.assertEqual(res.get_json()["example_rate"], 0.5)
        res = self.client.put("/api/settings", json={"example_rate": 1})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["example_rate"], 1.0)
        self.assertIsInstance(res.get_json()["example_rate"], float)
        self.assertEqual(res.get_json()["theme"], "rose")
        self.assertEqual(
            (res.get_json()["new_limit"], res.get_json()["review_limit"], res.get_json()["leech_threshold"]),
            (0, 0, 8),
        )
        self.assertEqual(
            (
                res.get_json()["auto_pronounce"],
                res.get_json()["write_zoom"],
                res.get_json()["write_fullscreen_size"],
                res.get_json()["brush_style"],
                res.get_json()["brush_size"],
                res.get_json()["brush_opacity"],
                res.get_json()["brush_color"],
                res.get_json()["draw_sound"],
                res.get_json()["draw_sound_style"],
                res.get_json()["draw_sound_volume"],
            ),
            (False, 100, 0, "pen", 100, 100, "#ece9f4", False, "soft_wood", 80),
        )

        # Writing zoom, fullscreen size, brush style/size/opacity/colour,
        # drawing sound, its style and volume and auto-pronounce are validated and persist.
        res = self.client.put(
            "/api/settings",
            json={
                "auto_pronounce": True,
                "write_zoom": 175,
                "write_fullscreen_size": 1000,
                "brush_style": " Chalk_Soft ",
                "brush_size": 140,
                "brush_opacity": 70,
                "brush_color": "#F2C14E",
                "draw_sound": True,
                "draw_sound_style": " Menu_Click ",
                "draw_sound_volume": 35,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            (
                res.get_json()["auto_pronounce"],
                res.get_json()["write_zoom"],
                res.get_json()["write_fullscreen_size"],
                res.get_json()["brush_style"],
                res.get_json()["brush_size"],
                res.get_json()["brush_opacity"],
                res.get_json()["brush_color"],
                res.get_json()["draw_sound"],
                res.get_json()["draw_sound_style"],
                res.get_json()["draw_sound_volume"],
            ),
            (True, 175, 1000, "chalk_soft", 140, 70, "#f2c14e", True, "menu_click", 35),
        )
        res = self.client.put("/api/settings", json={"write_zoom": 125})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["write_zoom"], 125)
        self.assertTrue(res.get_json()["auto_pronounce"])
        self.assertEqual(res.get_json()["write_fullscreen_size"], 1000)
        self.assertEqual(res.get_json()["brush_style"], "chalk_soft")
        self.assertEqual(res.get_json()["brush_size"], 140)
        self.assertEqual(res.get_json()["brush_opacity"], 70)
        self.assertEqual(res.get_json()["brush_color"], "#f2c14e")
        self.assertIs(res.get_json()["draw_sound"], True)
        self.assertEqual(res.get_json()["draw_sound_style"], "menu_click")
        self.assertEqual(res.get_json()["draw_sound_volume"], 35)
        for zoom in (100, 125, 150, 175, 200, 225, 250, 275, 300):
            res = self.client.put("/api/settings", json={"write_zoom": zoom})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["write_zoom"], zoom)
        for size in (0, 800, 1000, 1200, 1400, 1600):
            res = self.client.put("/api/settings", json={"write_fullscreen_size": size})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["write_fullscreen_size"], size)
        # All ten brush styles are accepted case-insensitively with surrounding spaces.
        for style in (
            "pen", "wet_bristles_rough", "wet_bristles", "charcoal_pencil_thin",
            "chalk_soft", "chalk_grainy", "dry_textured_creases", "dry_brushing",
            "bristles_5_flat", "bristles_4_glaze",
        ):
            with self.subTest(style=style):
                res = self.client.put("/api/settings", json={"brush_style": f"  {style.upper()}  "})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["brush_style"], style)
        res = self.client.put("/api/settings", json={"brush_style": "pen"})
        self.assertEqual(res.status_code, 200)
        # Retired styles from Kai <= 1.4.2 and unknown names are rejected by
        # the API and leave the saved settings untouched.
        for style in (
            "standard", "ordinary", "ink", "fountain", "pencil", "marker",
            "brush", "calligraphy", "airbrush", "watercolor", "Calligraphy",
            "Watercolor", "pero", "", "   ",
        ):
            with self.subTest(retired_style=style):
                res = self.client.put("/api/settings", json={"brush_style": style})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.get_json(), {"error": "Стиль кисти: выберите значение из списка."})
                self.assertEqual(self.client.get("/api/settings").get_json()["brush_style"], "pen")
        for size, stored in ((20, 20), (100, 100), (140, 140), (400, 400)):
            res = self.client.put("/api/settings", json={"brush_size": size})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["brush_size"], stored)
            self.assertEqual(res.get_json()["brush_opacity"], 70)
        for opacity, stored in ((1, 1), (50, 50), (70, 70), (100, 100)):
            res = self.client.put("/api/settings", json={"brush_opacity": opacity})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["brush_opacity"], stored)
            self.assertEqual(res.get_json()["brush_size"], 400)
        for color, stored in (
            ("#ece9f4", "#ece9f4"),
            ("#FFFFFF", "#ffffff"),
            ("#12AbCd", "#12abcd"),
            ("  #5cc8ff  ", "#5cc8ff"),
            ("#000000", "#000000"),
        ):
            res = self.client.put("/api/settings", json={"brush_color": color})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()["brush_color"], stored)
        for sound, stored in (
            (True, True),
            (False, False),
        ):
            with self.subTest(sound=sound):
                res = self.client.put("/api/settings", json={"draw_sound": sound})
                self.assertEqual(res.status_code, 200)
                self.assertIs(res.get_json()["draw_sound"], stored)
        for sound in ("on", "off", "chalk", "music", "true", "", "   ", None, 0, 1, ["on"], {"on": True}):
            with self.subTest(bad_sound=sound):
                res = self.client.put("/api/settings", json={"draw_sound": sound})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(
                    res.get_json(),
                    {"error": "Настройка звука рисования принимает только значение «включено» или «выключено»."},
                )
        for volume, stored in ((0, 0), (1, 1), (50, 50), (80, 80), (100, 100)):
            with self.subTest(volume=volume):
                res = self.client.put("/api/settings", json={"draw_sound_volume": volume})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["draw_sound_volume"], stored)
        for volume in (-1, 101, 50.5, "50", "", None, True, [50], {"volume": 50}):
            with self.subTest(bad_volume=volume):
                res = self.client.put("/api/settings", json={"draw_sound_volume": volume})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(
                    res.get_json(),
                    {"error": "Громкость звука рисования: целое число от 0 до 100%."},
                )
        # Both bundled clicks are accepted case-insensitively with spaces;
        # unknown names are rejected and leave the saved style untouched.
        for style, stored in (("soft_wood", "soft_wood"), ("menu_click", "menu_click"), ("soft_wood", "soft_wood")):
            with self.subTest(sound_style=style):
                res = self.client.put("/api/settings", json={"draw_sound_style": f"  {style.upper()}  "})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["draw_sound_style"], stored)
        for style in ("wood", "chalk", "pencil", "sleep", "menu", "menu_click_2", "", "   "):
            with self.subTest(bad_sound_style=style):
                res = self.client.put("/api/settings", json={"draw_sound_style": style})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.get_json(), {"error": "Звук нажатия: выберите значение из списка."})
                self.assertEqual(self.client.get("/api/settings").get_json()["draw_sound_style"], "soft_wood")
        res = self.client.put(
            "/api/settings",
            json={
                "auto_pronounce": False,
                "write_zoom": 100,
                "write_fullscreen_size": 0,
                "brush_style": "pen",
                "brush_size": 100,
                "brush_opacity": 100,
                "brush_color": "#ece9f4",
                "draw_sound": False,
                "draw_sound_style": "menu_click",
                "draw_sound_volume": 80,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["auto_pronounce"])
        self.assertEqual(res.get_json()["write_zoom"], 100)
        self.assertEqual(res.get_json()["write_fullscreen_size"], 0)
        self.assertEqual(res.get_json()["brush_style"], "pen")
        self.assertEqual(res.get_json()["brush_size"], 100)
        self.assertEqual(res.get_json()["brush_opacity"], 100)
        self.assertEqual(res.get_json()["brush_color"], "#ece9f4")
        self.assertIs(res.get_json()["draw_sound"], False)
        self.assertEqual(res.get_json()["draw_sound_style"], "menu_click")
        self.assertEqual(res.get_json()["draw_sound_volume"], 80)

        # Daily limits and the difficult-card threshold are validated and persist.
        res = self.client.put("/api/settings", json={"new_limit": 15})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            (res.get_json()["new_limit"], res.get_json()["review_limit"], res.get_json()["leech_threshold"]),
            (15, 0, 8),
        )
        # Context translation spoiler is a strict boolean, updates partially and persists.
        self.assertFalse(res.get_json()["context_spoiler"])
        res = self.client.put("/api/settings", json={"context_spoiler": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["context_spoiler"])
        self.assertEqual(res.get_json()["new_limit"], 15)
        res = self.client.put("/api/settings", json={"new_limit": 12})
        self.assertTrue(res.get_json()["context_spoiler"])
        self.assertEqual(res.get_json()["new_limit"], 12)
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        self.assertTrue(client2.get("/api/settings").get_json()["context_spoiler"])
        res = client2.put("/api/settings", json={"context_spoiler": False})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["context_spoiler"])
        # Context pinyin spoiler is an independent strict boolean setting.
        self.assertFalse(res.get_json()["context_spoiler_pinyin"])
        res = self.client.put("/api/settings", json={"context_spoiler": True})
        self.assertTrue(res.get_json()["context_spoiler"])
        self.assertFalse(res.get_json()["context_spoiler_pinyin"])
        res = self.client.put("/api/settings", json={"context_spoiler_pinyin": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["context_spoiler"])
        self.assertTrue(res.get_json()["context_spoiler_pinyin"])
        res = self.client.put("/api/settings", json={"context_spoiler": False})
        self.assertFalse(res.get_json()["context_spoiler"])
        self.assertTrue(res.get_json()["context_spoiler_pinyin"])
        app_pin = create_app(db_path=self.db_path)
        client_pin = app_pin.test_client()
        self.assertTrue(client_pin.get("/api/settings").get_json()["context_spoiler_pinyin"])
        res = client_pin.put("/api/settings", json={"context_spoiler_pinyin": False})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.get_json()["context_spoiler_pinyin"])
        # Put new_limit back to 15 for the following assertions.
        self.client.put("/api/settings", json={"new_limit": 15})
        res = self.client.put("/api/settings", json={"review_limit": 120, "leech_threshold": 3})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            (res.get_json()["new_limit"], res.get_json()["review_limit"], res.get_json()["leech_threshold"]),
            (15, 120, 3),
        )
        for payload, expected in (
            ({"new_limit": 0}, (0, 120, 3)),
            ({"new_limit": 9999}, (9999, 120, 3)),
            ({"review_limit": 9999}, (9999, 9999, 3)),
            ({"leech_threshold": 1}, (9999, 9999, 1)),
            ({"leech_threshold": 99}, (9999, 9999, 99)),
            ({"new_limit": 0, "review_limit": 0, "leech_threshold": 8}, (0, 0, 8)),
        ):
            with self.subTest(limits=payload):
                res = self.client.put("/api/settings", json=payload)
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                self.assertEqual((body["new_limit"], body["review_limit"], body["leech_threshold"]), expected)

        # Every whitelisted font is accepted.
        for key in ALLOWED_FONTS:
            with self.subTest(font=key):
                res = self.client.put("/api/settings", json={"font": key})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["font"], key)
                self.assertEqual(res.get_json()["theme"], "rose")
                self.assertEqual(res.get_json()["hotkey_again"], "f")
                self.assertEqual(res.get_json()["hotkey_good"], "k")
                self.assertEqual(res.get_json()["hotkey_word"], "j")
                self.assertEqual(res.get_json()["hotkey_sentence"], "y")
                self.assertEqual(res.get_json()["card_order"], "forward")
                self.assertEqual(res.get_json()["example_rate"], 1.0)
        # Every whitelisted theme and example rate is accepted.
        for key in ALLOWED_THEMES:
            with self.subTest(theme=key):
                res = self.client.put("/api/settings", json={"theme": key.upper()})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["theme"], key)
        for rate in ALLOWED_EXAMPLE_RATES:
            with self.subTest(rate=rate):
                res = self.client.put("/api/settings", json={"example_rate": rate})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.get_json()["example_rate"], rate)

    def test_legacy_settings_are_cleaned_on_init(self):
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('new_per_day', '20')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('font', 'tahoma')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('card_order', 'sideways')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('theme', 'neon')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('example_rate', '2.5')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('auto_pronounce', 'maybe')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('write_zoom', '999')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('write_fullscreen_size', '999')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_style', 'ink')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_size', '999')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_opacity', 'abc')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_color', 'rainbow')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound', 'music')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_style', 'chalk')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_volume', '999')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('hotkey_undo_stroke', 'backspace')")
        conn.close()
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        self.assertEqual(
            client2.get("/api/settings").get_json(),
            {
                "theme": "violet",
                "font": "tahoma",
                "hotkey_again": "q",
                "hotkey_good": "e",
                "hotkey_word": "r",
                "hotkey_sentence": "t",
                "hotkey_undo_rating": "ctrl+z",
                "hotkey_hint": "h",
                "hotkey_undo_stroke": "z",
                "hotkey_clear_strokes": "delete",
                "hotkey_replay_strokes": "p",
                "card_order": "random",
                "example_rate": 0.75,
                "context_spoiler": False,
                "context_spoiler_pinyin": False,
                "auto_pronounce": False,
                "write_zoom": 100,
                "write_fullscreen_size": 0,
                "brush_style": "pen",
                "brush_size": 100,
                "brush_opacity": 100,
                "brush_color": "#ece9f4",
                "draw_sound": False,
                "draw_sound_style": "soft_wood",
                "draw_sound_volume": 80,
                "auto_update": False,
                "new_limit": 0,
                "review_limit": 0,
                "leech_threshold": 8,
            },
        )
        conn = sqlite3.connect(self.db_path)
        try:
            keys = {row[0] for row in conn.execute("SELECT key FROM settings")}
            raw = {row[0]: row[1] for row in conn.execute("SELECT key, value FROM settings")}
        finally:
            conn.close()
        self.assertEqual(raw["brush_color"], "#ece9f4")
        self.assertEqual(raw["draw_sound"], "False")
        self.assertEqual(raw["draw_sound_style"], "soft_wood")
        self.assertEqual(raw["draw_sound_volume"], "80")
        self.assertEqual(raw["brush_style"], "pen")
        self.assertEqual(raw["brush_size"], "100")
        self.assertEqual(raw["brush_opacity"], "100")
        self.assertEqual(raw["hotkey_undo_stroke"], "z")
        self.assertEqual(
            keys,
            {"theme", "font", "hotkey_again", "hotkey_good", "hotkey_word", "hotkey_sentence",
             "hotkey_undo_rating", "hotkey_hint", "hotkey_undo_stroke",
             "hotkey_clear_strokes", "hotkey_replay_strokes",
             "card_order", "example_rate", "context_spoiler", "context_spoiler_pinyin",
             "auto_pronounce", "write_zoom", "write_fullscreen_size", "brush_style",
             "brush_size", "brush_opacity", "brush_color", "draw_sound", "draw_sound_style",
             "draw_sound_volume", "auto_update", "new_limit", "review_limit", "leech_threshold"},
        )
        # Legacy/garbled raw values for the spoilers fall back to "off".
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('context_spoiler', 'maybe')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('context_spoiler_pinyin', 'maybe')")
        conn.close()
        app3 = create_app(db_path=self.db_path)
        self.assertIs(app3.test_client().get("/api/settings").get_json()["context_spoiler"], False)
        self.assertIs(app3.test_client().get("/api/settings").get_json()["context_spoiler_pinyin"], False)
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('context_spoiler', 'true')")
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('context_spoiler_pinyin', 'true')")
        conn.close()
        app4 = create_app(db_path=self.db_path)
        self.assertIs(app4.test_client().get("/api/settings").get_json()["context_spoiler"], True)
        self.assertIs(app4.test_client().get("/api/settings").get_json()["context_spoiler_pinyin"], True)

    def test_legacy_brush_colors_are_migrated_to_hex(self):
        # Kai 1.4.0 saved fixed palette keys. Loading such a database migrates
        # the key to its equivalent #rrggbb colour and stores it back.
        for legacy, expected in (
            ("light", "#ece9f4"),
            ("white", "#ffffff"),
            ("gold", "#f2c14e"),
            ("amber", "#f59e42"),
            ("coral", "#ff7a6b"),
            ("pink", "#f47bb5"),
            ("violet", "#a78bfa"),
            ("sky", "#5cc8ff"),
            ("mint", "#5fe0c0"),
            ("green", "#6fd67a"),
            ("#A1B2C3", "#a1b2c3"),
        ):
            with self.subTest(legacy=legacy):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_color', ?)", (legacy,))
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertEqual(client2.get("/api/settings").get_json()["brush_color"], expected)
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'brush_color'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, expected)
        # The HTTP API itself accepts only #rrggbb, not legacy palette keys.
        res = self.client.put("/api/settings", json={"brush_color": "gold"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Цвет кисти: укажите цвет в формате #RRGGBB."})
        res = self.client.put("/api/settings", json={"brush_color": "#A1B2C3"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["brush_color"], "#a1b2c3")

    def test_retired_brush_styles_are_migrated_to_pen(self):
        # Kai <= 1.4.1 saved "standard", Kai 1.4.2 briefly saved six extra
        # styles, and older databases may hold invalid text.  The pen is now
        # the only brush: every saved value migrates to "pen" on load and is
        # persisted, so no retired style lingers in the database.
        for legacy in (
            "standard", "STANDARD", "  standard  ", "ink", "fountain",
            "pencil", "Pencil", "marker", "brush", "calligraphy",
            "Calligraphy", "  calligraphy  ", "airbrush", "watercolor",
            "Watercolor", "", "   ", "рen", "перо", "pen\n",
            "pen", " PEN ", "  Pen  ",
        ):
            with self.subTest(legacy=legacy):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_style', ?)", (legacy,))
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertEqual(client2.get("/api/settings").get_json()["brush_style"], "pen")
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'brush_style'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, "pen")
        # load_settings itself normalizes any retired value even when called
        # without init_db (for example on a database opened directly).
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_style', 'watercolor')")
            self.assertEqual(load_settings(conn)["brush_style"], "pen")
        finally:
            conn.close()

    def test_krita_brush_styles_and_size_opacity_load_and_persist(self):
        # Every ported Krita 4 brush is accepted as-is (case-insensitive with
        # surrounding whitespace) and stays in the database across restarts.
        for style in (
            "pen", "wet_bristles_rough", "wet_bristles", "charcoal_pencil_thin",
            "chalk_soft", "chalk_grainy", "dry_textured_creases", "dry_brushing",
            "bristles_5_flat", "bristles_4_glaze",
        ):
            with self.subTest(style=style):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_style', ?)",
                        (f"  {style.upper()}  ",),
                    )
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertEqual(client2.get("/api/settings").get_json()["brush_style"], style)
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'brush_style'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, style)
        # Size (20..400 %) and opacity (1..100 %) are loaded as integers; a
        # missing, garbled or out-of-range stored value falls back to 100.
        for raw_size, raw_opacity, expected_size, expected_opacity in (
            ("140", "70", 140, 70),
            ("20", "1", 20, 1),
            ("400", "100", 400, 100),
            ("19", "0", 100, 100),
            ("401", "101", 100, 100),
            ("abc", "", 100, 100),
            ("100.5", "70.5", 100, 100),
        ):
            with self.subTest(size=raw_size, opacity=raw_opacity):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_size', ?)", (raw_size,))
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_opacity', ?)", (raw_opacity,))
                conn.close()
                app3 = create_app(db_path=self.db_path)
                client3 = app3.test_client()
                loaded = client3.get("/api/settings").get_json()
                self.assertEqual((loaded["brush_size"], loaded["brush_opacity"]), (expected_size, expected_opacity))
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = {row[0]: row[1] for row in conn.execute(
                        "SELECT key, value FROM settings WHERE key IN ('brush_size', 'brush_opacity')"
                    )}
                finally:
                    conn.close()
                self.assertEqual(raw, {"brush_size": str(expected_size), "brush_opacity": str(expected_opacity)})
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_style', ' Chalk_Grainy ')")
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_size', ' 85 ')")
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('brush_opacity', '25')")
            loaded = load_settings(conn)
            self.assertEqual((loaded["brush_style"], loaded["brush_size"], loaded["brush_opacity"]), ("chalk_grainy", 85, 25))
        finally:
            conn.close()

    def test_legacy_backspace_stroke_undo_migrates_to_z(self):
        # Kai <= 1.4.2 stored Backspace as the default undo-stroke hotkey.
        # Upgrading moves it to the new default Z and persists the change.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE settings SET value = 'backspace' WHERE key = 'hotkey_undo_stroke'")
        conn.close()
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        self.assertEqual(client2.get("/api/settings").get_json()["hotkey_undo_stroke"], "z")
        conn = sqlite3.connect(self.db_path)
        try:
            raw = conn.execute("SELECT value FROM settings WHERE key = 'hotkey_undo_stroke'").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(raw, "z")
        # If another action already uses Z, Backspace stays so no duplicate
        # binding is created.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE settings SET value = 'backspace' WHERE key = 'hotkey_undo_stroke'")
            conn.execute("UPDATE settings SET value = 'z' WHERE key = 'hotkey_sentence'")
        conn.close()
        app3 = create_app(db_path=self.db_path)
        settings = app3.test_client().get("/api/settings").get_json()
        self.assertEqual(settings["hotkey_undo_stroke"], "backspace")
        self.assertEqual(settings["hotkey_sentence"], "z")
        values = [settings[key] for key, _label in app_module.HOTKEY_LABELS]
        self.assertEqual(len(values), len(set(values)))

    def test_legacy_audio_hotkeys_pick_free_keys_around_saved_ones(self):
        # Older databases had no word/sentence audio keys, and a rating key
        # could legitimately be T (or S) before those keys existed.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("DELETE FROM settings WHERE key IN ('hotkey_word', 'hotkey_sentence')")
            conn.execute("UPDATE settings SET value = 't' WHERE key = 'hotkey_good'")
        conn.close()
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        settings = client2.get("/api/settings").get_json()
        self.assertEqual(
            (settings["hotkey_again"], settings["hotkey_good"], settings["hotkey_word"], settings["hotkey_sentence"]),
            ("q", "t", "r", "s"),
        )
        # Saving any setting persists the resolved free keys, so they stay
        # stable after another restart.
        res = client2.put("/api/settings", json={"theme": "teal"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["hotkey_sentence"], "s")
        app3 = create_app(db_path=self.db_path)
        client3 = app3.test_client()
        settings3 = client3.get("/api/settings").get_json()
        self.assertEqual(
            (settings3["hotkey_good"], settings3["hotkey_word"], settings3["hotkey_sentence"]),
            ("t", "r", "s"),
        )
        # Two legacy keys occupying both T and S push the sentence key further.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("DELETE FROM settings WHERE key IN ('hotkey_word', 'hotkey_sentence')")
            conn.execute("UPDATE settings SET value = 't' WHERE key = 'hotkey_again'")
            conn.execute("UPDATE settings SET value = 's' WHERE key = 'hotkey_good'")
        conn.close()
        app4 = create_app(db_path=self.db_path)
        settings4 = app4.test_client().get("/api/settings").get_json()
        self.assertEqual(
            (settings4["hotkey_again"], settings4["hotkey_good"], settings4["hotkey_word"], settings4["hotkey_sentence"]),
            ("t", "s", "r", "g"),
        )
        # Explicit values from an API update always win over the fallback.
        ok = app4.test_client().put(
            "/api/settings",
            json={"hotkey_again": "t", "hotkey_good": "s", "hotkey_word": "u", "hotkey_sentence": "i"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(
            (ok.get_json()["hotkey_again"], ok.get_json()["hotkey_good"], ok.get_json()["hotkey_word"], ok.get_json()["hotkey_sentence"]),
            ("t", "s", "u", "i"),
        )

    def test_legacy_new_hotkeys_get_free_defaults_when_occupied(self):
        # Upgrading from 1.2.1 adds five new hotkey rows.  A legacy binding may
        # occupy one of their defaults (e.g. H on Good or P on word audio), so
        # the new actions receive the next free key without duplicates.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                "DELETE FROM settings WHERE key IN ('hotkey_undo_rating', 'hotkey_hint', "
                "'hotkey_undo_stroke', 'hotkey_clear_strokes', 'hotkey_replay_strokes')"
            )
            conn.execute("UPDATE settings SET value = 'h' WHERE key = 'hotkey_good'")
            conn.execute("UPDATE settings SET value = 'p' WHERE key = 'hotkey_word'")
        conn.close()
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        settings = client2.get("/api/settings").get_json()
        self.assertEqual(settings["hotkey_good"], "h")
        self.assertEqual(settings["hotkey_word"], "p")
        self.assertEqual(settings["hotkey_sentence"], "t")
        self.assertEqual(settings["hotkey_undo_rating"], "ctrl+z")
        self.assertEqual(settings["hotkey_hint"], "s")
        self.assertEqual(settings["hotkey_undo_stroke"], "z")
        self.assertEqual(settings["hotkey_clear_strokes"], "delete")
        self.assertEqual(settings["hotkey_replay_strokes"], "g")
        values = [settings[key] for key, _label in app_module.HOTKEY_LABELS]
        self.assertEqual(len(values), len(set(values)))
        # Garbled stored values for new hotkeys fall back to valid defaults.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("UPDATE settings SET value = 'ctrl+ctrl+z' WHERE key = 'hotkey_undo_rating'")
            conn.execute("UPDATE settings SET value = 'enter' WHERE key = 'hotkey_undo_stroke'")
        conn.close()
        app3 = create_app(db_path=self.db_path)
        settings3 = app3.test_client().get("/api/settings").get_json()
        self.assertEqual(settings3["hotkey_undo_rating"], "ctrl+z")
        self.assertEqual(settings3["hotkey_undo_stroke"], "z")
        saved = app3.test_client().put("/api/settings", json={"theme": "teal"}).get_json()
        self.assertEqual(saved["hotkey_hint"], "s")
        self.assertEqual(saved["hotkey_replay_strokes"], "g")
        self.assertEqual(app3.test_client().get("/api/settings").get_json(), saved)

    # ---- statistics tab
    def test_stats_endpoint_and_asset_exist(self):
        res = self.client.get("/api/stats")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["totals"]["reviews"], 0)
        res.close()
        res = self.client.post("/api/stats")
        self.assertEqual(res.status_code, 405)
        res.close()
        res = self.client.get("/static/js/stats.js")
        self.assertEqual(res.status_code, 200)
        self.assertIn("HD.pages.stats", res.get_data(as_text=True))
        res.close()

    def test_card_hanzi_whitespace_is_stripped(self):
        res = self.client.post("/api/cards", json={"ru": "привет", "hanzi": " 你 好 ", "pinyin": "ni3 hao3"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["card"]["hanzi"], "你好")

    # ---- decks, context, components & import
    def test_decks_api_list_and_default(self):
        data = self.client.get("/api/decks").get_json()
        self.assertEqual(set(data.keys()), {"decks", "default_deck_id"})
        self.assertEqual(data["default_deck_id"], 1)
        self.assertEqual(len(data["decks"]), BUNDLED_COUNT)
        self.assertEqual([(d["slug"], d["title"], d["cards_count"]) for d in data["decks"]], BUNDLED_DECKS)
        self.assertTrue(all(d["builtin"] for d in data["decks"]))
        deck = data["decks"][0]
        for key in ("id", "slug", "title", "full_title", "source_format", "source_file",
                    "created_at", "builtin", "cards_count", "new_count", "learning_count",
                    "review_count", "due_count"):
            self.assertIn(key, deck)
        self.assertTrue(deck["builtin"])
        self.assertEqual(deck["cards_count"], 300)
        self.assertEqual(deck["new_count"], 300)
        self.assertGreater(deck["created_at"], 0)
        # Unknown deck ids fall back to the default deck in the overview.
        ov = self.client.get("/api/overview?deck_id=999").get_json()
        self.assertEqual(ov["deck"]["id"], 1)
        self.assertEqual(self.client.get("/api/overview?deck_id=abc").get_json()["deck"]["id"], 1)

    def test_seed_cards_have_sentence_context(self):
        seed = load_primary_seed()
        by_idx = {c["idx"]: c for c in seed["cards"]}
        cards = self._cards()
        for card in cards:
            seed_card = by_idx[card["idx"]]
            ex = card["example"]
            with self.subTest(idx=card["idx"]):
                self.assertEqual(set(ex.keys()), {"hanzi", "pinyin", "ru", "en", "audio"})
                self.assertEqual(card["en"], seed_card["en"])
                self.assertEqual(ex["hanzi"], seed_card["example_hanzi"])
                self.assertEqual(ex["pinyin"], seed_card["example_pinyin"])
                self.assertEqual(ex["en"], seed_card["example_en"])
                self.assertEqual(ex["ru"], seed_card["example_ru"])
                self.assertIn(card["hanzi"], ex["hanzi"])
                self.assertTrue(ex["ru"].strip())
                self.assertEqual(ex["pinyin"], seed_card["example_pinyin"])
                self.assertEqual(ex["audio"], f"/static/audio/examples/example-{card['idx']:03d}.mp3")
                self.assertTrue(self._static_file(ex["audio"]).is_file())
            # The card payload hides internal storage columns.
            self.assertNotIn("example_audio", card)
            self.assertNotIn("word_audio", card)
            self.assertEqual(card["char_count"], len(card["hanzi"]))
        first = cards[0]
        self.assertEqual(first["example"]["hanzi"], "我买了一个苹果。")
        self.assertEqual(first["example"]["ru"], "Я купил одно яблоко.")
        self.assertEqual(first["example"]["audio"], "/static/audio/examples/example-001.mp3")
        # Answer payload (check/reveal) carries the same context.
        data = self.client.post(f"/api/cards/{first['id']}/check", json={"reveal": True}).get_json()
        self.assertEqual(data["answer"]["example"], first["example"])
        # Example recordings are served.
        res = self.client.get("/static/audio/examples/example-001.mp3")
        try:
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.data[:3], b"ID3")
            self.assertEqual(res.mimetype, "audio/mpeg")
        finally:
            res.close()

    def test_examples_and_components_data_are_complete(self):
        files = sorted((AUDIO_DIR / "examples").glob("example-*.mp3"))
        self.assertEqual(len(files), 300)
        self.assertEqual(files[0].name, "example-001.mp3")
        self.assertEqual(files[-1].name, "example-300.mp3")
        for path in files:
            self.assertGreater(path.stat().st_size, 1000, path.name)
        # All characters from words and sentences of the built-in deck have component data.
        comps = self.app.config["COMPONENTS"]
        self.assertGreater(len(comps), 9000)
        seed = load_primary_seed()
        chars = {
            ch
            for card in seed["cards"]
            for ch in card["hanzi"] + card["example_hanzi"]
            if "\u4e00" <= ch <= "\u9fff"
        }
        self.assertEqual([ch for ch in sorted(chars) if ch not in comps], [])
        for ch, entry in comps.items():
            self.assertIsInstance(entry, dict, ch)
            self.assertIn("r", entry)
            self.assertTrue(set(entry) <= {"p", "d", "r", "dec"}, ch)
            for key in ("p", "d", "r", "dec"):
                if key in entry:
                    self.assertTrue(isinstance(entry[key], str) and entry[key], (ch, key))
            meaning = entry.get("d", "")
            tokens = [
                token.strip().casefold().replace("ё", "е")
                for token in re.split(r"[;,]", meaning)
                if token.strip()
            ]
            self.assertEqual(len(tokens), len(set(tokens)), (ch, meaning))
        # A few dozen rare glyphs have no meaning/reading in the source dictionary.
        self.assertGreater(sum(1 for entry in comps.values() if entry.get("p")), 9500)
        self.assertGreater(sum(1 for entry in comps.values() if entry.get("d")), 9500)
        translations = self.app.config["RU_TRANSLATIONS"]
        self.assertGreater(len(translations), 7000)
        self.assertTrue(all(value.strip() for value in translations.values()))

    def test_session_type_and_deck_parameters(self):
        anki = self.client.get("/api/session?type=anki").get_json()
        self.assertEqual(set(anki.keys()), SRS_QUEUE_KEYS)
        self.assertEqual(anki["type"], "anki")
        self.assertEqual(anki["mode"], "srs")
        self.assertEqual(anki["deck"]["id"], 1)
        self.assertEqual(len(anki["queue"]), 300)
        # Anki/Quizlet shows hanzi on the question side; pinyin stays hidden.
        self.assertEqual(len(anki["queue"][0]["hanzi"]), anki["queue"][0]["char_count"])
        self.assertNotIn("pinyin", anki["queue"][0])
        free = self.client.get("/api/session?type=anki&mode=free").get_json()
        self.assertEqual((free["type"], free["mode"]), ("anki", "free"))
        self.assertEqual(len(free["queue"]), 300)
        explicit = self.client.get("/api/session?type=writing&deck_id=1").get_json()
        self.assertEqual((explicit["type"], explicit["deck"]["id"]), ("writing", 1))
        # Unknown / malformed deck ids and unknown types.
        for bad in ("999", "abc", "-1"):
            res = self.client.get(f"/api/session?deck_id={bad}")
            self.assertEqual(res.status_code, 404, bad)
            self.assertEqual(res.get_json(), {"error": "Колода не найдена."})
        other = self.client.get("/api/session?type=quizlet").get_json()
        self.assertEqual(other["type"], "writing")

    def test_cards_by_deck_and_create_in_deck(self):
        first = self._cards(deck_id=1)
        self.assertEqual(len(first), 300)
        for bad in ("999", "abc"):
            res = self.client.get(f"/api/cards?deck_id={bad}")
            self.assertEqual(res.status_code, 404, bad)
            self.assertEqual(res.get_json(), {"error": "Колода не найдена."})
        self.assertEqual(len(self._cards(deck_id="")), BUNDLED_TOTAL)
        # A new card without deck_id goes to the built-in deck and continues its numbering.
        res = self.client.post("/api/cards", json={"ru": "тест колоды", "hanzi": "好", "pinyin": "hao3"})
        self.assertEqual(res.status_code, 201)
        created = res.get_json()["card"]
        self.assertEqual(created["deck_id"], 1)
        self.assertEqual(created["idx"], 301)
        self.assertEqual(created["example"], {"hanzi": "", "pinyin": "", "ru": "", "en": "", "audio": None})
        self.assertIn("audio", created)
        self.assertEqual(len(self._cards(deck_id=1)), 301)
        self.assertEqual(len(self._cards()), 301)
        # Explicit deck id.
        res = self.client.post(
            "/api/cards", json={"ru": "вторая", "hanzi": "你好", "pinyin": "ni3 hao3", "deck_id": 1}
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["card"]["idx"], 302)
        # Unknown or malformed deck ids are rejected on create.
        for bad in (999, "abc", 0, -5, True):
            res = self.client.post(
                "/api/cards", json={"ru": "ошибка", "hanzi": "好", "pinyin": "hao3", "deck_id": bad}
            )
            self.assertEqual(res.status_code, 404, bad)
            self.assertIn("error", res.get_json())
        self.assertEqual(len(self._cards()), 302)

    def test_card_update_clears_context_when_answer_changes(self):
        cards = self._cards()
        card = next(c for c in cards if c["hanzi"] == "苹果")
        self.assertIn(card["hanzi"], card["example"]["hanzi"])
        # Editing only the Russian prompt keeps the context and progress.
        res = self.client.put(
            f"/api/cards/{card['id']}",
            json={"ru": "яблоко (правка)", "hanzi": card["hanzi"], "pinyin": card["pinyin"]},
        )
        data = res.get_json()
        self.assertFalse(data["progress_reset"])
        self.assertEqual(data["card"]["example"], card["example"])
        self.assertEqual(data["card"]["audio"], card["audio"])
        # Changing the word resets progress and clears the sentence and recordings…
        res = self.client.put(
            f"/api/cards/{card['id']}", json={"ru": "другой", "hanzi": "好", "pinyin": "hao4"}
        )
        data = res.get_json()
        self.assertTrue(data["progress_reset"])
        self.assertEqual(data["card"]["example"], {"hanzi": "", "pinyin": "", "ru": "", "en": "", "audio": None})
        self.assertIsNone(data["card"]["audio"])
        # …the stored columns are empty as well…
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = dict(conn.execute("SELECT * FROM cards WHERE id = ?", (card["id"],)).fetchone())
        finally:
            conn.close()
        for col in ("example_hanzi", "example_pinyin", "example_en", "example_ru", "example_audio", "word_audio"):
            self.assertEqual(row[col], "", col)
        # …and restoring the original word does not bring the old sentence back.
        res = self.client.put(
            f"/api/cards/{card['id']}",
            json={"ru": card["ru"], "hanzi": card["hanzi"], "pinyin": card["pinyin"]},
        )
        data = res.get_json()
        self.assertEqual(data["card"]["example"]["hanzi"], "")
        self.assertIsNone(data["card"]["example"]["audio"])
        self.assertEqual(data["card"]["audio"], card["audio"])  # word audio from the seed map works again
        review = self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD}).get_json()
        self.assertEqual(review["progress"]["state"], "learning")
        self.assertEqual(review["progress"]["remaining_steps"], 1)

    def test_components_api(self):
        res = self.client.get("/api/components/" + urllib.parse.quote("好"))
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["char"], "好")
        self.assertEqual(data["pinyin"], "hǎo")
        self.assertIn("хорошо", data["meaning"])
        self.assertEqual(data["radical"], "女")
        self.assertEqual(data["radical_info"]["char"], "女")
        self.assertIn("женщина", data["radical_info"]["meaning"])
        self.assertEqual(data["operator"], "⿰")
        self.assertEqual(data["operator_label"], "слева и справа")
        self.assertEqual(data["decomposition"], "⿰女子")
        self.assertEqual([c["char"] for c in data["components"]], ["女", "子"])
        self.assertEqual(data["unknown_parts"], 0)
        by_char = {c["char"]: c for c in data["components"]}
        self.assertEqual(by_char["女"]["pinyin"], "nǚ")
        self.assertIn("женщина", by_char["女"]["meaning"])
        self.assertFalse(by_char["女"]["decomposable"])
        self.assertTrue(by_char["子"]["decomposable"])
        self.assertEqual(data["components"][1]["radical"], "子")
        # Nested structure: top-level parts are returned, each can be opened further.
        nested_parent = self.client.get("/api/components/" + urllib.parse.quote("你")).get_json()
        self.assertEqual([c["char"] for c in nested_parent["components"]], ["亻", "尔"])
        self.assertTrue(nested_parent["components"][0]["meaning"])
        self.assertEqual(nested_parent["components"][0]["meaning"], "человек; люди")
        self.assertTrue(nested_parent["components"][1]["decomposable"])
        # Duplicate gloss tokens from machine translation are removed while the
        # original sense groups are kept.
        ren = self.client.get("/api/components/" + urllib.parse.quote("亻")).get_json()
        self.assertEqual(ren["meaning"], "человек; люди")
        gu = self.client.get("/api/components/" + urllib.parse.quote("故")).get_json()
        self.assertEqual(gu["meaning"], "причина; событие, пример")
        zuo = self.client.get("/api/components/" + urllib.parse.quote("做")).get_json()
        self.assertEqual(zuo["meaning"], "работать, делать; действовать")
        self.assertEqual([c["char"] for c in zuo["components"]], ["亻", "故"])
        self.assertEqual([c["meaning"] for c in zuo["components"]], ["человек; люди", "причина; событие, пример"])
        self.assertEqual(app_module.dedupe_meaning("  Человек, человек;  ЛЮДИ; человек; ёлка, елка  "), "Человек; ЛЮДИ; ёлка")
        self.assertEqual(app_module.dedupe_meaning(" , ; "), "")
        nested = self.client.get("/api/components/" + urllib.parse.quote("尔")).get_json()
        self.assertEqual([c["char"] for c in nested["components"]], ["⺈", "小"])
        self.assertEqual(nested["operator_label"], "сверху и снизу")
        self.assertTrue(nested["components"][1]["decomposable"])
        # Characters without decomposition are valid atomic glyphs.
        atom = self.client.get("/api/components/" + urllib.parse.quote("一")).get_json()
        self.assertEqual(atom["components"], [])
        self.assertEqual(atom["decomposition"], "")
        self.assertEqual(atom["radical"], "一")
        self.assertEqual(atom["unknown_parts"], 0)
        # Unknown parts in an IDS are counted, known parts still listed.
        water = self.client.get("/api/components/" + urllib.parse.quote("水")).get_json()
        self.assertEqual(water["operator"], "⿻")
        self.assertEqual(water["operator_label"], "наложение")
        self.assertGreaterEqual(water["unknown_parts"], 1)
        self.assertTrue(water["components"])
        self.assertTrue(any(part["meaning"] for part in water["components"]))
        # A radical glyph without decomposition keeps its pinyin and meaning.
        radical = self.client.get("/api/components/" + urllib.parse.quote("亻")).get_json()
        self.assertEqual(radical["components"], [])
        self.assertTrue(radical["pinyin"])
        self.assertTrue(radical["meaning"])
        # Invalid and missing characters.
        for bad in ("ab", "A", "1", "%20", "a", "好a"):
            res = self.client.get(f"/api/components/{bad}")
            self.assertEqual(res.status_code, 400, bad)
            self.assertEqual(set(res.get_json().keys()), {"error"})
        missing = next(chr(c) for c in range(0x4E00, 0x9FFF) if chr(c) not in self.app.config["COMPONENTS"])
        res = self.client.get("/api/components/" + urllib.parse.quote(missing))
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())
        self.assertEqual(self.client.post("/api/components/" + urllib.parse.quote("好")).status_code, 405)

    def test_context_words_for_sentences(self):
        cards = {c["idx"]: c for c in self._cards()}
        # Card 1 (一): each token concatenates back to the sentence; known words
        # carry pinyin/Russian meaning, punctuation is plain, the target word
        # uses the card's own meaning.
        answer = self.client.post(
            f"/api/cards/{cards[1]['id']}/check", json={"reveal": True}
        ).get_json()["answer"]
        words = answer["context_words"]
        self.assertEqual("".join(t["text"] for t in words), "我买了一个苹果。")
        by_text = {t["text"]: t for t in words}
        self.assertEqual(by_text["苹果"], {"text": "苹果", "pinyin": "píng guǒ", "meaning": "яблоко"})
        self.assertEqual(by_text["一"], {"text": "一", "pinyin": "yī", "meaning": "один (число 1)"})
        self.assertEqual(by_text["。"], {"text": "。"})
        self.assertEqual(by_text["我"]["meaning"], "я")
        self.assertTrue(all(set(t) <= {"text", "pinyin", "meaning"} for t in words))
        # Card 247 (老师): 老 in 老师 is part of the word token 老师.
        answer = self.client.post(
            f"/api/cards/{cards[247]['id']}/check", json={"reveal": True}
        ).get_json()["answer"]
        words = answer["context_words"]
        self.assertEqual("".join(t["text"] for t in words), "我们的老师是中国人。")
        by_text = {t["text"]: t for t in words}
        self.assertEqual(by_text["老师"], {"text": "老师", "pinyin": "lǎo shī", "meaning": "учитель, преподаватель"})
        self.assertEqual(by_text["我们"]["pinyin"], "wǒ men")
        self.assertEqual(by_text["中国"]["meaning"], "Китай")
        # Card 147 (家): 后边 is not a card prompt, but the extra dictionary
        # knows it as a word, so it must not fall apart into 后 + 边.
        answer = self.client.post(
            f"/api/cards/{cards[147]['id']}/check", json={"reveal": True}
        ).get_json()["answer"]
        self.assertEqual(answer["example"]["hanzi"], "我家在学校后边。")
        words = answer["context_words"]
        self.assertEqual(
            [t["text"] for t in words],
            ["我", "家", "在", "学校", "后边", "。"],
        )
        by_text = {t["text"]: t for t in words}
        self.assertEqual(
            by_text["后边"],
            {"text": "后边", "pinyin": "hòu bian", "meaning": "задняя сторона; позади, сзади"},
        )
        self.assertEqual(by_text["学校"]["meaning"], "школа (учебное заведение)")
        # Card 101 (哪儿): 买到 is one word in context (not 买 + 到), with
        # its own pinyin and Russian gloss.
        answer = self.client.post(
            f"/api/cards/{cards[101]['id']}/check", json={"reveal": True}
        ).get_json()["answer"]
        self.assertEqual(answer["example"]["hanzi"], "哪儿可以买到苹果和鸡蛋？")
        self.assertEqual(
            [t["text"] for t in answer["context_words"]],
            ["哪儿", "可以", "买到", "苹果", "和", "鸡蛋", "？"],
        )
        by_text = {t["text"]: t for t in answer["context_words"]}
        self.assertEqual(
            by_text["买到"],
            {"text": "买到", "pinyin": "mǎi dào", "meaning": "купить, приобрести"},
        )
        # Without a target the same sentence still keeps multi-char words together.
        segmented = app_module.segment_context_words("我买了一些水果。")
        self.assertEqual([t["text"] for t in segmented], ["我", "买", "了", "一些", "水果", "。"])
        # Other extra dictionary words are grouped too (not only card prompts).
        segmented = app_module.segment_context_words("他每天早上六点起床。")
        self.assertEqual([t["text"] for t in segmented], ["他", "每天", "早上", "六点", "起床", "。"])
        by_text = {t["text"]: t for t in segmented}
        self.assertEqual(
            by_text["每天"],
            {"text": "每天", "pinyin": "měi tiān", "meaning": "каждый день, ежедневно"},
        )
        # Regression guard for words that must stay separate or form one
        # curated word across different sentence contexts.
        expected_segments = {
            "我们都会说中文。": ["我们", "都", "会", "说", "中文", "。"],
            "政府应该为人民服务。": ["政府", "应该", "为", "人民", "服务", "。"],
            "这家店主打平价服装。": ["这家", "店", "主打", "平价", "服装", "。"],
            "这次是我不对，你就饶了我吧。": ["这次", "是", "我", "不对", "，", "你", "就", "饶", "了", "我", "吧", "。"],
            "他先洗手，接着坐下来吃饭。": ["他", "先", "洗手", "，", "接着", "坐下来", "吃饭", "。"],
            "这个问题我琢磨了好几天。": ["这个", "问题", "我", "琢磨", "了", "好几天", "。"],
            "全家人喜洋洋地迎接新年。": ["全家人", "喜洋洋", "地", "迎接", "新年", "。"],
            "记者揭露了工厂偷排污水的行为。": ["记者", "揭露", "了", "工厂", "偷", "排", "污水", "的", "行为", "。"],
            "这家工厂设备落后，生产效率低下。": ["这家", "工厂", "设备", "落后", "，", "生产", "效率", "低下", "。"],
            "妈妈把鱼蒸熟后才端上桌。": ["妈妈", "把", "鱼", "蒸", "熟", "后", "才", "端", "上桌", "。"],
            "他裸着上身，在河边洗衣服。": ["他", "裸", "着", "上身", "，", "在", "河边", "洗", "衣服", "。"],
            "妈妈买了几个气球，准备给孩子过生日。": ["妈妈", "买", "了", "几个", "气球", "，", "准备", "给", "孩子", "过生日", "。"],
            "我买了两斤香蕉，准备带回家。": ["我", "买", "了", "两斤", "香蕉", "，", "准备", "带", "回家", "。"],
            "六点三十分，三个人坐上了长途汽车。": ["六点", "三十分", "，", "三个", "人", "坐上", "了", "长途汽车", "。"],
        }
        for sentence, expected in expected_segments.items():
            segmented = app_module.segment_context_words(sentence)
            self.assertEqual([t["text"] for t in segmented], expected, sentence)
        # A custom target word is forced as one token and uses the card's meaning.
        custom = app_module.segment_context_words(
            "我们的老师是中国人。", "老师", {"pinyin": "CUSTOM", "meaning": "CUSTOM"}
        )
        self.assertEqual(
            [t for t in custom if t["text"] == "老师"],
            [{"text": "老师", "pinyin": "CUSTOM", "meaning": "CUSTOM"}],
        )
        self.assertEqual(app_module.segment_context_words(""), [])
        # Every bundled example segments cleanly and keeps its studied word whole.
        checked = 0
        for seed in [load_primary_seed(), *(seed for _name, seed in load_extra_seeds())]:
            for card in seed["cards"]:
                tokens = app_module.segment_context_words(
                    card["example_hanzi"],
                    card["hanzi"],
                    {"pinyin": card["pinyin"], "meaning": card["ru"]},
                )
                self.assertEqual("".join(t["text"] for t in tokens), card["example_hanzi"])
                if card["hanzi"] in card["example_hanzi"]:
                    self.assertIn(card["hanzi"], [t["text"] for t in tokens])
                for token in tokens:
                    if len(token["text"]) > 1 and app_module.CJK_RE.match(token["text"]):
                        self.assertTrue(token["pinyin"] and token["meaning"], token)
                checked += 1
        self.assertEqual(checked, BUNDLED_TOTAL)
        # A card without a sentence gets an empty token list.
        created = self.client.post("/api/cards", json={"ru": "тест", "hanzi": "好", "pinyin": "hao3"})
        card = created.get_json()["card"]
        answer = self.client.post(
            f"/api/cards/{card['id']}/check", json={"reveal": True}
        ).get_json()["answer"]
        self.assertEqual(answer["context_words"], [])

    @unittest.skipUnless(SOURCE_APKG.is_file(), "нужен исходный .apkg (source/ или KAI_SOURCE_DIR)")
    def test_import_apkg_deck(self):
        blob = SOURCE_APKG.read_bytes()
        res = self._import_file(blob, SOURCE_APKG.name)
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["imported"], 300)
        self.assertEqual(data["skipped_count"], 0)
        self.assertEqual(data["skipped"], [])
        self.assertEqual(data["total_notes"], 300)
        deck = data["deck"]
        deck_id = deck["id"]
        self.assertNotEqual(deck_id, 1)
        self.assertFalse(deck["builtin"])
        self.assertEqual(deck["title"], "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory")
        self.assertEqual(deck["full_title"], deck["title"])
        self.assertEqual(deck["source_format"], "Anki (.apkg)")
        self.assertEqual(deck["source_file"], SOURCE_APKG.name)
        self.assertEqual(deck["cards_count"], 300)
        self.assertEqual(deck["new_count"], 300)
        # Overview and /api/decks list both decks; the built-in remains the default.
        decks = self.client.get("/api/decks").get_json()
        self.assertEqual(decks["default_deck_id"], 1)
        self.assertEqual([d["id"] for d in decks["decks"]], list(range(1, BUNDLED_COUNT + 1)) + [deck_id])
        self.assertTrue(all(d["builtin"] for d in decks["decks"][:BUNDLED_COUNT]))
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(ov["total_cards"], 300)
        self.assertEqual(len(ov["decks"]), BUNDLED_COUNT + 1)
        ov2 = self.client.get(f"/api/overview?deck_id={deck_id}").get_json()
        self.assertEqual(ov2["total_cards"], 300)
        self.assertEqual(ov2["deck"]["id"], deck_id)
        # The added bundled decks keep their own cards and bundled recordings.
        self.assertEqual([d["cards_count"] for d in decks["decks"][:BUNDLED_COUNT]],
                         [count for _, _, count in BUNDLED_DECKS])
        # Cards belong to the new deck and keep their own media recordings.
        imported = self._cards(deck_id=deck_id)
        self.assertEqual(len(imported), 300)
        self.assertEqual(len(self._cards(deck_id=1)), 300)
        self.assertEqual(len(self._cards(deck_id=None)), BUNDLED_TOTAL + 300)
        media_dir = DECKS_AUDIO_DIR / str(deck_id)
        self.assertEqual(len(list(media_dir.glob("*.mp3"))), 596)
        example_files = set()
        for card in imported:
            with self.subTest(idx=card["idx"]):
                self.assertEqual(card["deck_id"], deck_id)
                self.assertEqual(card["audio"], f"/static/audio/decks/{deck_id}/w-{card['idx']:03d}.mp3")
                self.assertTrue(card["example"]["audio"].startswith(f"/static/audio/decks/{deck_id}/e-"))
                self.assertTrue(self._static_file(card["audio"]).is_file())
                self.assertTrue(self._static_file(card["example"]["audio"]).is_file())
                example_files.add(card["example"]["audio"])
                self.assertGreater(self._static_file(card["example"]["audio"]).stat().st_size, 1000)
                self.assertIn(card["hanzi"], card["example"]["hanzi"])
                self.assertTrue(card["ru"].strip())
        # Some notes share the same example recording; identical audio is stored once.
        self.assertLessEqual(len(example_files), 300)
        self.assertEqual(len(list(media_dir.glob("*.mp3"))), 300 + len(example_files))
        first = imported[0]
        self.assertEqual(first["hanzi"], "一")
        self.assertEqual(first["pinyin"], "yī")
        self.assertEqual(first["ru"], "one")  # no Russian fields → English gloss as prompt
        self.assertEqual(first["en"], "one")
        self.assertEqual(first["example"]["hanzi"], "我买了一个苹果。")
        self.assertEqual(first["example"]["en"], "I bought one apple.")
        self.assertEqual(first["example"]["ru"], "Я купил одно яблоко.")
        # Imported example recordings are byte-identical to the bundled ones.
        self.assertEqual(
            self._static_file(first["example"]["audio"]).read_bytes(),
            (AUDIO_DIR / "examples" / "example-001.mp3").read_bytes(),
        )
        # Sessions are scoped to the chosen deck and keep the training type.
        sess = self.client.get(f"/api/session?type=anki&deck_id={deck_id}").get_json()
        self.assertEqual(sess["type"], "anki")
        self.assertEqual(sess["deck"]["id"], deck_id)
        self.assertEqual(len(sess["queue"]), 300)
        self.assertEqual({item["id"] for item in sess["queue"]}, {c["id"] for c in imported})
        builtin_session = self.client.get("/api/session?type=anki").get_json()
        self.assertEqual(
            {item["id"] for item in builtin_session["queue"]}, {c["id"] for c in self._cards(deck_id=1)}
        )
        # Checking an imported card returns its own recordings.
        data = self.client.post(f"/api/cards/{first['id']}/check", json={"reveal": True}).get_json()
        self.assertEqual(data["answer"]["audio"], f"/static/audio/decks/{deck_id}/w-001.mp3")
        self.assertEqual(data["answer"]["example"]["audio"], f"/static/audio/decks/{deck_id}/e-001.mp3")
        res = self.client.get(data["answer"]["audio"])
        try:
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.mimetype, "audio/mpeg")
        finally:
            res.close()
        # Reviewing an imported card only affects that deck.
        self.client.post(f"/api/cards/{first['id']}/review", json={"rating": GOOD})
        self.client.put(f"/api/settings", json={"card_order": "forward"})
        self.assertNotIn(first["id"], [i["id"] for i in self.client.get(f"/api/session?deck_id={deck_id}").get_json()["queue"]])
        self.assertEqual(len(self.client.get("/api/session").get_json()["queue"]), 300)
        self.assertEqual(self.client.get("/api/session").get_json()["deck"]["review_count"], 0)
        # Importing the same package again gets a distinct title.
        res2 = self._import_file(blob, "copy.apkg")
        self.assertEqual(res2.status_code, 201)
        deck2 = res2.get_json()["deck"]
        self.assertNotEqual(deck2["id"], deck_id)
        self.assertEqual(deck2["title"], deck["title"] + " (2)")
        self.assertEqual(deck2["source_file"], "copy.apkg")
        # Deleting an imported deck removes cards, progress and recordings.
        res = self.client.delete(f"/api/decks/{deck2['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), {"deleted": True, "id": deck2["id"]})
        self.assertFalse((DECKS_AUDIO_DIR / str(deck2["id"])).exists())
        self.assertEqual(self.client.get(f"/api/cards?deck_id={deck2['id']}").status_code, 404)
        res = self.client.delete(f"/api/decks/{deck_id}")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(media_dir.exists())
        self.assertEqual(len(self._cards(deck_id=None)), BUNDLED_TOTAL)
        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0], BUNDLED_COUNT)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id = ?", (deck_id,)).fetchone()[0], 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM progress WHERE card_id NOT IN (SELECT id FROM cards)").fetchone()[0], 0
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM reviews WHERE card_id NOT IN (SELECT id FROM cards)").fetchone()[0], 0
            )
        finally:
            conn.close()
        # Built-in decks cannot be deleted; missing deck → 404.
        res = self.client.delete("/api/decks/1")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Встроенную колоду нельзя удалить."})
        res = self.client.delete("/api/decks/2")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Встроенную колоду нельзя удалить."})
        res = self.client.delete("/api/decks/999")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json(), {"error": "Колода не найдена."})

    def test_import_apkg_small_deck_and_skipped_notes(self):
        names = ["Hanzi", "Pinyin", "Russian", "Example", "Example Pinyin", "Example Translation", "Audio", "Example Audio"]
        extra_names = ["Hanzi", "Pinyin", "Meaning"]
        blob = make_apkg(
            [
                {
                    "mid": 1, "names": names,
                    "fields": [
                        "你好", "nǐ hǎo", "привет", "你好，世界！", "nǐ hǎo, shì jiè!", "Привет, мир!",
                        "[sound:w1.mp3]", "[sound:e1.mp3]",
                    ],
                },
                {"mid": 2, "names": extra_names, "fields": ["水", "", "вода"]},
                {"mid": 2, "names": extra_names, "fields": ["你好", "nǐ hǎo", "привет снова"]},
                {"mid": 2, "names": extra_names, "fields": ["好好学习天天向上", "hǎo hǎo xué xí tiān tiān xiàng shàng", "учиться"]},
            ],
            media={"w1.mp3": b"ID3word", "e1.mp3": b"ID3example"},
            deck_name="Мини-колода",
        )
        res = self._import_file(blob, "mini.apkg")
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["imported"], 1)
        self.assertEqual(data["total_notes"], 4)
        self.assertEqual(data["skipped_count"], 3)
        reasons = [item["reason"] for item in data["skipped"]]
        self.assertEqual(reasons, ["не найден пиньинь", "повтор слова", "слово длиннее 6 иероглифов (好好学习天天向上)"])
        self.assertEqual([item["note"] for item in data["skipped"]], [2, 3, 4])
        deck = data["deck"]
        self.assertEqual(deck["title"], "Мини-колода")
        self.assertEqual(deck["cards_count"], 1)
        cards = self._cards(deck_id=deck["id"])
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual((card["idx"], card["hanzi"], card["pinyin"], card["ru"], card["en"]), (1, "你好", "nǐ hǎo", "привет", ""))
        self.assertEqual(card["audio"], f"/static/audio/decks/{deck['id']}/w-001.mp3")
        self.assertEqual(card["example"]["hanzi"], "你好，世界！")
        self.assertEqual(card["example"]["pinyin"], "nǐ hǎo, shì jiè!")
        self.assertEqual(card["example"]["ru"], "Привет, мир!")
        self.assertEqual(card["example"]["en"], "")
        self.assertEqual(card["example"]["audio"], f"/static/audio/decks/{deck['id']}/e-001.mp3")
        self.assertEqual(self._static_file(card["audio"]).read_bytes(), b"ID3word")
        self.assertEqual(self._static_file(card["example"]["audio"]).read_bytes(), b"ID3example")

    def test_import_apkg_errors(self):
        # No file / wrong extension / empty / not an archive.
        res = self.client.post("/api/decks/import", data={}, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Файл не выбран."})
        res = self._import_file(b"x", "deck.txt")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Выберите файл колоды Anki (.apkg)."})
        res = self._import_file(b"", "empty.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Файл пустой."})
        res = self._import_file(b"not a zip", "broken.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Файл не является архивом колоды Anki (.apkg)."})
        # New zstd formats are rejected with a clear message.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("collection.anki21b", b"\x28\xb5\x2f\xfd\x00\x00")
        res = self._import_file(buf.getvalue(), "new.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("anki21b", res.get_json()["error"])
        res = self._import_file(make_apkg([], deck_name="Пустая"), "empty-deck.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "В колоде нет карточек."})
        # Archive without a collection.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("readme.txt", "hello")
        res = self._import_file(buf.getvalue(), "nocoll.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("collection.anki", res.get_json()["error"])
        # Zstd payload hidden in an old-named entry.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("collection.anki21", b"\x28\xb5\x2f\xfd\x00\x00")
        res = self._import_file(buf.getvalue(), "zstd.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("zstd", res.get_json()["error"])
        # A deck with only unusable notes explains why nothing was imported.
        blob = make_apkg([{"fields": ["水", "", "вода"]}], deck_name="Брак")
        res = self._import_file(blob, "bad.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("не найдено подходящих карточек", res.get_json()["error"])
        self.assertIn("не найден пиньинь", res.get_json()["error"])
        # Nothing was created.
        self.assertEqual(len(self.client.get("/api/decks").get_json()["decks"]), BUNDLED_COUNT)
        self.assertEqual(len(self._cards()), 300)

    def test_import_apkg_rejects_oversized_and_anomalous_archives(self):
        names = ["Hanzi", "Pinyin", "Russian", "Audio", "Example Audio"]
        blob = make_apkg(
            [
                {"names": names, "fields": ["水", "shuǐ", "вода", "[sound:w.mp3]", "[sound:e.mp3]"]},
                {"names": names, "fields": ["火", "huǒ", "огонь"]},
                {"names": names, "fields": ["山", "shān", "гора"]},
            ],
            media={"w.mp3": b"ID3word", "e.mp3": b"ID3example"},
            deck_name="Лимиты",
        )
        tmp_before = {p.name for p in TMP_ROOT.glob("kai_import_*")}
        upload_before = {p.name for p in TMP_ROOT.glob("kai_upload_*")}
        cases = [
            ("MAX_ZIP_ENTRIES", 2, "слишком много файлов"),
            ("MAX_ZIP_UNCOMPRESSED_BYTES", 200, "Распакованный размер"),
            ("MAX_COLLECTION_BYTES", 200, "слишком большая"),
            ("MAX_COLLECTION_NOTES", 2, "слишком много заметок"),
            ("MAX_MEDIA_MAP_BYTES", 4, "Слишком большой список медиафайлов"),
            ("MAX_MEDIA_FILES", 1, "слишком много медиафайлов"),
            ("MAX_MEDIA_TOTAL_BYTES", 10, "Общий размер медиафайлов"),
        ]
        for constant, value, needle in cases:
            with self.subTest(constant=constant):
                with mock.patch.object(apkg_import, constant, value):
                    res = self._import_file(blob, "limits.apkg")
                self.assertEqual(res.status_code, 400, res.get_data(as_text=True))
                self.assertIn(needle, res.get_json()["error"])
        # A zip-bomb style archive: a huge highly-compressible entry plus a
        # tiny collection; rejected by declared sizes without unpacking.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("collection.anki2", b"not sqlite")
            zf.writestr("bomb.bin", b"\x00" * (4 * 1024 * 1024))
        self.assertLess(len(buf.getvalue()), 64 * 1024)
        with mock.patch.object(apkg_import, "MAX_ZIP_UNCOMPRESSED_BYTES", 1024 * 1024):
            res = self._import_file(buf.getvalue(), "bomb.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Распакованный размер", res.get_json()["error"])
        # Too many entries in a real archive.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("collection.anki2", b"x")
            for i in range(5):
                zf.writestr(f"extra-{i}.bin", b"x")
        with mock.patch.object(apkg_import, "MAX_ZIP_ENTRIES", 4):
            res = self._import_file(buf.getvalue(), "many.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertIn("слишком много файлов", res.get_json()["error"])
        # Oversized upload stream is rejected and its temporary file removed.
        with mock.patch.object(app_module, "MAX_IMPORT_BYTES", 64):
            res = self._import_file(b"x" * 128, "big.apkg")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.get_json(), {"error": "Файл слишком большой (максимум 150 МБ)."})
        self.assertEqual(len(self.client.get("/api/decks").get_json()["decks"]), BUNDLED_COUNT)
        self.assertEqual(len(self._cards()), 300)
        self.assertEqual({p.name for p in TMP_ROOT.glob("kai_import_*")}, tmp_before)
        self.assertEqual({p.name for p in TMP_ROOT.glob("kai_upload_*")}, upload_before)

    def test_migration_of_old_database_preserves_progress(self):
        old_db = Path(self._tmp.name) / "old.db"
        conn = sqlite3.connect(old_db)
        old_schema = """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT, idx INTEGER NOT NULL, ru TEXT NOT NULL,
            hanzi TEXT NOT NULL, pinyin TEXT NOT NULL, pinyin_norm TEXT NOT NULL,
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
        CREATE TABLE progress (
            card_id INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
            state TEXT NOT NULL DEFAULT 'new', due_at INTEGER NOT NULL DEFAULT 0,
            interval_days REAL NOT NULL DEFAULT 0, ease REAL NOT NULL DEFAULT 2.5,
            reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
            last_review_at INTEGER, last_rating TEXT);
        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            reviewed_at INTEGER NOT NULL, rating TEXT NOT NULL, was_new INTEGER NOT NULL DEFAULT 0,
            hanzi_ok INTEGER, pinyin_ok INTEGER, revealed INTEGER NOT NULL DEFAULT 0, elapsed_ms INTEGER);
        """
        conn.executescript(old_schema)
        deck_meta = {
            "slug": "hskstory-hsk1", "title": "HSK 1 · HSKStory",
            "full_title": "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory",
            "source_file": "hskstory-hsk1-anki-v11.apkg", "source_format": "Anki (.apkg)", "cards_count": 3,
        }
        seed = load_primary_seed()
        apple = next(c for c in seed["cards"] if c["hanzi"] == "苹果")
        stamp = 1700000000000
        future = int(time.time() * 1000) + 5 * DAY_MS
        with conn:
            conn.execute("INSERT INTO meta VALUES ('deck_meta', ?)", (json.dumps(deck_meta, ensure_ascii=False),))
            conn.execute("INSERT INTO meta VALUES ('seeded_at', ?)", (str(stamp),))
            conn.execute("INSERT INTO settings VALUES ('font', 'georgia')")
            # Card 1 matches seed card #1 by index and word.
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (1, 1, 'один', '一', 'yī', 'yī', ?, ?)",
                (stamp, stamp),
            )
            # Card 2 is a seed word moved to another position in the deck.
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (2, 500, ?, ?, ?, ?, ?, ?)",
                (apple["ru"], apple["hanzi"], apple["pinyin"], normalize_pinyin(apple["pinyin"]), stamp, stamp),
            )
            # Card 3 is a custom card with a reading that has no seed context.
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (3, 3, 'любить', '好', 'hào', ?, ?, ?)",
                (normalize_pinyin("hào"), stamp, stamp),
            )
            conn.execute(
                "INSERT INTO progress (card_id, state, due_at, interval_days, ease, reps, lapses, last_review_at, last_rating) VALUES (1, 'review', ?, 3.0, 2.5, 2, 0, ?, 'good')",
                (future, stamp),
            )
            conn.execute("INSERT INTO progress (card_id) VALUES (2)")
            conn.execute("INSERT INTO progress (card_id) VALUES (3)")
            conn.execute(
                "INSERT INTO reviews (card_id, reviewed_at, rating, was_new, hanzi_ok, pinyin_ok, revealed, elapsed_ms) VALUES (1, ?, 'good', 1, 1, 1, 0, 4200)",
                (stamp,),
            )
            conn.execute(
                "INSERT INTO reviews (card_id, reviewed_at, rating, was_new, hanzi_ok, pinyin_ok, revealed, elapsed_ms) VALUES (1, ?, 'good', 0, 1, 1, 0, 3900)",
                (stamp + 1000,),
            )
        conn.close()

        app2 = create_app(db_path=old_db)
        client2 = app2.test_client()
        decks = client2.get("/api/decks").get_json()
        self.assertEqual(decks["default_deck_id"], 1)
        self.assertEqual(len(decks["decks"]), BUNDLED_COUNT)
        self.assertEqual(
            [(d["slug"], d["cards_count"]) for d in decks["decks"]],
            [(slug, count if i else 3) for i, (slug, _title, count) in enumerate(BUNDLED_DECKS)],
        )
        deck = decks["decks"][0]
        self.assertEqual(deck["id"], 1)
        self.assertEqual(deck["slug"], "hskstory-hsk1")
        self.assertEqual(deck["title"], "HSK 1 · HSKStory")
        self.assertEqual(deck["full_title"], deck_meta["full_title"])
        self.assertEqual(deck["source_file"], "hskstory-hsk1-anki-v11.apkg")
        self.assertEqual(deck["source_format"], "Anki (.apkg)")
        self.assertTrue(deck["builtin"])
        self.assertEqual(deck["cards_count"], 3)
        self.assertEqual(deck["review_count"], 1)
        self.assertEqual(deck["new_count"], 2)
        self.assertEqual(deck["due_count"], 0)
        cards = client2.get("/api/cards?deck_id=1").get_json()["cards"]
        by_id = {c["id"]: c for c in cards}
        self.assertEqual(set(by_id), {1, 2, 3})
        self.assertEqual(by_id[1]["example"]["hanzi"], "我买了一个苹果。")
        self.assertEqual(by_id[1]["example"]["ru"], "Я купил одно яблоко.")
        self.assertEqual(by_id[1]["example"]["audio"], "/static/audio/examples/example-001.mp3")
        self.assertEqual(by_id[2]["example"]["hanzi"], apple["example_hanzi"])
        self.assertEqual(by_id[2]["example"]["ru"], apple["example_ru"])
        self.assertEqual(by_id[2]["example"]["audio"], f"/static/audio/examples/example-{apple['idx']:03d}.mp3")
        self.assertEqual(by_id[3]["example"], {"hanzi": "", "pinyin": "", "ru": "", "en": "", "audio": None})
        self.assertEqual(by_id[1]["state"], "review")
        self.assertEqual(by_id[1]["modes"]["writing"]["state"], "review")
        self.assertEqual(by_id[1]["modes"]["anki"]["state"], "review")
        self.assertEqual(by_id[2]["modes"]["writing"]["state"], "new")
        self.assertEqual(by_id[2]["modes"]["anki"]["state"], "new")
        conn = sqlite3.connect(old_db)
        conn.row_factory = sqlite3.Row
        try:
            prog_rows = conn.execute(
                "SELECT * FROM progress WHERE card_id = 1 ORDER BY mode"
            ).fetchall()
            self.assertEqual([row["mode"] for row in prog_rows], ["anki", "writing"])
            for prog in prog_rows:
                self.assertEqual(
                    (prog["state"], prog["interval_days"], prog["reps"], prog["due_at"]),
                    ("review", 3.0, 2, future),
                )
                self.assertEqual(prog["last_rating"], "good")
            legacy_cards = "(SELECT id FROM cards WHERE deck_id = 1)"
            self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM progress WHERE card_id IN {legacy_cards}").fetchone()[0], 6)
            self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM progress WHERE mode = 'writing' AND card_id IN {legacy_cards}").fetchone()[0], 3)
            self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM progress WHERE mode = 'anki' AND card_id IN {legacy_cards}").fetchone()[0], 3)
            # The added bundled decks bring fresh progress rows for both modes;
            # the legacy database's own 3 cards keep their 6 rows.
            added_total = BUNDLED_TOTAL - BUNDLED_DECKS[0][2]
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0], added_total * 2 + 6)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 2)
            self.assertEqual(
                {row["mode"] for row in conn.execute("SELECT mode FROM reviews")}, {"writing"}
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id IS NULL").fetchone()[0], 0)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(cards)")}
            self.assertTrue({"deck_id", "example_hanzi", "example_audio", "word_audio", "en"} <= cols)
            review_cols = {row["name"] for row in conn.execute("PRAGMA table_info(reviews)")}
            self.assertIn("mode", review_cols)
            index_names = {row["name"] for row in conn.execute("PRAGMA index_list(progress)")}
            self.assertIn("idx_progress_mode_due", index_names)
        finally:
            conn.close()
        # Settings are kept alongside the new defaults.
        settings = client2.get("/api/settings").get_json()
        self.assertEqual(settings["font"], "georgia")
        self.assertEqual(settings["hotkey_again"], "q")
        self.assertEqual(settings["theme"], "violet")
        self.assertEqual(settings["example_rate"], 0.75)
        # The reviewed card is scheduled in the future in both modes; only new cards are in the queue.
        queue = client2.get("/api/session").get_json()["queue"]
        self.assertEqual({item["id"] for item in queue}, {2, 3})
        anki_queue = client2.get("/api/session?type=anki").get_json()["queue"]
        self.assertEqual({item["id"] for item in anki_queue}, {2, 3})
        # Running the migration again changes nothing.
        app3 = create_app(db_path=old_db)
        client3 = app3.test_client()
        self.assertEqual(len(client3.get("/api/decks").get_json()["decks"]), BUNDLED_COUNT)
        ov = client3.get("/api/overview").get_json()
        self.assertEqual(ov["total_cards"], 3)
        self.assertEqual(ov["deck"]["review_count"], 1)
        cards_again = {c["id"]: c for c in client3.get("/api/cards?deck_id=1").get_json()["cards"]}
        self.assertEqual(cards_again[1]["example"], by_id[1]["example"])
        self.assertEqual(cards_again[2]["example"], by_id[2]["example"])
        self.assertEqual(cards_again[3]["example"], by_id[3]["example"])
        conn = sqlite3.connect(old_db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0], BUNDLED_COUNT)
            added_total = BUNDLED_TOTAL - BUNDLED_DECKS[0][2]
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], added_total + 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id = 1").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0], added_total * 2 + 6)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 2)
        finally:
            conn.close()

    def test_migration_adds_remaining_steps_and_relearning(self):
        old_db = Path(self._tmp.name) / "old_modes.db"
        conn = sqlite3.connect(old_db)
        old_schema = """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT, idx INTEGER NOT NULL, ru TEXT NOT NULL,
            hanzi TEXT NOT NULL, pinyin TEXT NOT NULL, pinyin_norm TEXT NOT NULL,
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
        CREATE TABLE progress (
            card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            mode TEXT NOT NULL DEFAULT 'writing',
            state TEXT NOT NULL DEFAULT 'new', due_at INTEGER NOT NULL DEFAULT 0,
            interval_days REAL NOT NULL DEFAULT 0, ease REAL NOT NULL DEFAULT 2.5,
            reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
            last_review_at INTEGER, last_rating TEXT, PRIMARY KEY (card_id, mode));
        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            mode TEXT NOT NULL DEFAULT 'writing', reviewed_at INTEGER NOT NULL, rating TEXT NOT NULL,
            was_new INTEGER NOT NULL DEFAULT 0, hanzi_ok INTEGER, pinyin_ok INTEGER,
            revealed INTEGER NOT NULL DEFAULT 0, elapsed_ms INTEGER);
        """
        conn.executescript(old_schema)
        deck_meta = {
            "slug": "hskstory-hsk1", "title": "HSK 1 · HSKStory",
            "full_title": "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory",
            "source_file": "hskstory-hsk1-anki-v11.apkg", "source_format": "Anki (.apkg)", "cards_count": 3,
        }
        seed = load_primary_seed()
        apple = next(c for c in seed["cards"] if c["hanzi"] == "苹果")
        stamp = 1700000000000
        future = int(time.time() * 1000) + 5 * DAY_MS
        with conn:
            conn.execute("INSERT INTO meta VALUES ('deck_meta', ?)", (json.dumps(deck_meta, ensure_ascii=False),))
            conn.execute("INSERT INTO meta VALUES ('seeded_at', ?)", (str(stamp),))
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (1, 1, 'один', '一', 'yī', 'yī', ?, ?)",
                (stamp, stamp),
            )
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (2, 500, ?, ?, ?, ?, ?, ?)",
                (apple["ru"], apple["hanzi"], apple["pinyin"], normalize_pinyin(apple["pinyin"]), stamp, stamp),
            )
            conn.execute(
                "INSERT INTO cards (id, idx, ru, hanzi, pinyin, pinyin_norm, created_at, updated_at) VALUES (3, 3, 'любить', '好', 'hào', ?, ?, ?)",
                (normalize_pinyin("hào"), stamp, stamp),
            )
            # Card 1: Writing review, Anki new.
            conn.execute(
                "INSERT INTO progress (card_id, mode, state, due_at, interval_days, ease, reps, lapses, last_review_at, last_rating) VALUES (1, 'writing', 'review', ?, 3.0, 2.5, 2, 0, ?, 'good')",
                (future, stamp),
            )
            conn.execute("INSERT INTO progress (card_id, mode) VALUES (1, 'anki')")
            # Card 2: Writing plain learning, Anki learning that already lapsed.
            conn.execute(
                "INSERT INTO progress (card_id, mode, state, due_at, interval_days, ease, reps, lapses, last_review_at, last_rating) VALUES (2, 'writing', 'learning', ?, 0.0, 2.5, 1, 0, ?, 'good')",
                (future, stamp),
            )
            conn.execute(
                "INSERT INTO progress (card_id, mode, state, due_at, interval_days, ease, reps, lapses, last_review_at, last_rating) VALUES (2, 'anki', 'learning', ?, 0.0, 2.3, 4, 1, ?, 'again')",
                (future, stamp),
            )
            # Card 3: Writing new, Anki review.
            conn.execute("INSERT INTO progress (card_id, mode) VALUES (3, 'writing')")
            conn.execute(
                "INSERT INTO progress (card_id, mode, state, due_at, interval_days, ease, reps, lapses, last_review_at, last_rating) VALUES (3, 'anki', 'review', ?, 5.0, 2.5, 3, 0, ?, 'good')",
                (future, stamp),
            )
            conn.execute(
                "INSERT INTO reviews (card_id, mode, reviewed_at, rating, was_new, hanzi_ok, pinyin_ok, revealed, elapsed_ms) VALUES (1, 'writing', ?, 'good', 1, 1, 1, 0, 4200)",
                (stamp,),
            )
        conn.close()

        app2 = create_app(db_path=old_db)
        client2 = app2.test_client()
        cards = {c["id"]: c for c in client2.get("/api/cards?deck_id=1").get_json()["cards"]}
        self.assertEqual(set(cards), {1, 2, 3})
        self.assertEqual(
            (cards[1]["modes"]["writing"]["state"], cards[1]["modes"]["writing"]["remaining_steps"],
             cards[1]["modes"]["writing"]["interval_days"]),
            ("review", 0, 3.0),
        )
        self.assertEqual(
            (cards[2]["modes"]["writing"]["state"], cards[2]["modes"]["writing"]["remaining_steps"],
             cards[2]["modes"]["writing"]["interval_days"]),
            ("learning", 1, 0.0),
        )
        self.assertEqual(
            (cards[2]["modes"]["anki"]["state"], cards[2]["modes"]["anki"]["remaining_steps"],
             cards[2]["modes"]["anki"]["interval_days"], cards[2]["modes"]["anki"]["ease"],
             cards[2]["modes"]["anki"]["lapses"], cards[2]["modes"]["anki"]["reps"]),
            ("relearning", 1, 1.0, 2.3, 1, 4),
        )
        self.assertEqual(
            (cards[3]["modes"]["anki"]["state"], cards[3]["modes"]["anki"]["remaining_steps"],
             cards[3]["modes"]["anki"]["interval_days"]),
            ("review", 0, 5.0),
        )
        self.assertEqual((cards[1]["modes"]["anki"]["state"], cards[1]["modes"]["anki"]["remaining_steps"]), ("new", 0))
        ov = client2.get("/api/overview").get_json()["deck"]
        self.assertEqual(
            ov["modes"]["writing"],
            mode_stats(new_count=1, learning_count=1, review_count=1),
        )
        self.assertEqual(
            ov["modes"]["anki"],
            mode_stats(new_count=1, learning_count=1, review_count=1),
        )
        conn = sqlite3.connect(old_db)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(progress)")}
            self.assertIn("remaining_steps", cols)
            self.assertIn("suspended", cols)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress WHERE suspended != 0").fetchone()[0], 0)
            # Every other mode row was given its default remaining_steps = 0.
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM progress WHERE remaining_steps = 0").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0] - 2,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM progress WHERE card_id IN (1, 2, 3) AND remaining_steps = 1").fetchone()[0],
                2,
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
        finally:
            conn.close()
        # Running the migration again is idempotent.
        app3 = create_app(db_path=old_db)
        cards_again = {c["id"]: c for c in app3.test_client().get("/api/cards?deck_id=1").get_json()["cards"]}
        for cid in (1, 2, 3):
            self.assertEqual(cards_again[cid]["modes"], cards[cid]["modes"])
        conn = sqlite3.connect(old_db)
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM progress WHERE card_id IN (1, 2, 3) AND remaining_steps = 1").fetchone()[0],
                2,
            )
        finally:
            conn.close()

    # ---- answer audio
    def test_cards_include_audio(self):
        cards = self._cards()
        for card in cards:
            self.assertEqual(card["audio"], f"/static/audio/zhonga-{card['idx']:03d}.mp3")
        # A new card that reuses a seeded word gets that word's recording…
        known = next(c for c in cards if c["hanzi"] == "你好" and c["pinyin"] == "nǐ hǎo")
        res = self.client.post("/api/cards", json={"ru": "привет (копия)", "hanzi": "你好", "pinyin": "ni3 hao3"})
        self.assertEqual(res.status_code, 201)
        created = res.get_json()["card"]
        self.assertEqual(created["audio"], known["audio"])
        # …and a card with another reading has no recording.
        res = self.client.post("/api/cards", json={"ru": "любить", "hanzi": "好", "pinyin": "hao4"})
        self.assertEqual(res.status_code, 201)
        other = res.get_json()["card"]
        self.assertIsNone(other["audio"])
        # Update responses carry the audio of the new word (or null).
        res = self.client.put(f"/api/cards/{other['id']}", json={"ru": "привет", "hanzi": "你好", "pinyin": "ni3 hao3"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["card"]["audio"], known["audio"])
        res = self.client.put(f"/api/cards/{other['id']}", json={"ru": "любить", "hanzi": "好", "pinyin": "hao4"})
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.get_json()["card"]["audio"])
        listed = {c["id"]: c for c in self._cards()}
        self.assertEqual(listed[created["id"]]["audio"], known["audio"])
        self.assertIsNone(listed[other["id"]]["audio"])

    def test_every_seed_card_has_answer_audio(self):
        self.assertEqual(len(self.app.config["AUDIO_MAP"]), 300)
        cards = self._cards()
        for card in cards:
            data = self.client.post(f"/api/cards/{card['id']}/check", json={"reveal": True}).get_json()
            expected = f"/static/audio/zhonga-{card['idx']:03d}.mp3"
            with self.subTest(idx=card["idx"]):
                self.assertEqual(data["answer"]["audio"], expected)
        # The first and last files are served as MPEG audio frames (zhonga TTS has no ID3 tag).
        for name in ("zhonga-001.mp3", "zhonga-300.mp3"):
            res = self.client.get(f"/static/audio/{name}")
            try:
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.data[0], 0xFF)
                self.assertEqual(res.data[1] & 0xE0, 0xE0)
                self.assertNotEqual(res.data[:3], b"ID3")
                self.assertGreater(len(res.data), 1000)
                self.assertEqual(res.mimetype, "audio/mpeg")
            finally:
                res.close()

    def test_answer_audio_in_check_and_reveal_responses(self):
        card = self._card()  # 一, idx 1
        data = self.client.post(
            f"/api/cards/{card['id']}/check",
            json={"pinyin": card["pinyin"], "candidates": self._top_candidates_for(card)},
        ).get_json()
        self.assertEqual(data["answer"]["audio"], "/static/audio/zhonga-001.mp3")
        # A two-character word gets its own recording.
        multi = next(c for c in self._cards() if c["hanzi"] == "一下")
        data = self.client.post(
            f"/api/cards/{multi['id']}/check",
            json={"pinyin": multi["pinyin"], "candidates": self._top_candidates_for(multi)},
        ).get_json()
        self.assertEqual(data["answer"]["audio"], "/static/audio/zhonga-002.mp3")

    def test_answer_audio_only_for_seeded_words(self):
        # 好 + hào is not a word from the deck: no recording.
        res = self.client.post("/api/cards", json={"ru": "тест без аудио", "hanzi": "好", "pinyin": "hao4"})
        self.assertEqual(res.status_code, 201)
        card = res.get_json()["card"]
        self.assertIsNone(card["audio"])
        for payload in ({"reveal": True}, {"pinyin": "hào", "candidates": [["好"]]}):
            data = self.client.post(f"/api/cards/{card['id']}/check", json=payload).get_json()
            self.assertIsNone(data["answer"]["audio"])
            self.assertEqual(data["answer"]["hanzi"], "好")
        self.assertEqual(self.client.get("/api/overview").get_json()["total_cards"], 301)

        # Editing a seeded card to another seeded word picks up that word's audio…
        first = self._card(single_char=True)
        res = self.client.put(
            f"/api/cards/{first['id']}", json={"ru": "семь", "hanzi": "七", "pinyin": "qi1"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["card"]["audio"], "/static/audio/zhonga-006.mp3")
        data = self.client.post(f"/api/cards/{first['id']}/check", json={"reveal": True}).get_json()
        self.assertEqual(data["answer"]["audio"], "/static/audio/zhonga-006.mp3")
        # …and to a word without recording it disappears.
        res = self.client.put(
            f"/api/cards/{first['id']}", json={"ru": "тест", "hanzi": "好", "pinyin": "hao4"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.get_json()["card"]["audio"])
        data = self.client.post(f"/api/cards/{first['id']}/check", json={"reveal": True}).get_json()
        self.assertIsNone(data["answer"]["audio"])

    def test_audio_seed_and_files_are_complete(self):
        seed = load_primary_seed()
        self.assertEqual(len(seed["cards"]), 300)
        for card in seed["cards"]:
            audio = card["audio"]
            self.assertEqual(audio, f"zhonga-{card['idx']:03d}.mp3")
            path = AUDIO_DIR / audio
            self.assertTrue(path.is_file(), audio)
            with path.open("rb") as fh:
                head = fh.read(2)
            self.assertEqual(head[0], 0xFF, audio)
            self.assertEqual(head[1] & 0xE0, 0xE0, audio)
        files = sorted(p.name for p in AUDIO_DIR.glob("zhonga-*.mp3"))
        self.assertEqual(len(files), 300)
        self.assertEqual(list(AUDIO_DIR.glob("*.mp3")), [AUDIO_DIR / name for name in files])
        self.assertFalse(list(AUDIO_DIR.glob("hskstory-*.mp3")), "old deck audio must be gone")

    # ---- hanzi data & misc
    def test_hanzi_data(self):
        res = self.client.get("/api/hanzi-data/%E4%B8%80")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["strokes"])
        self.assertTrue(data["medians"])
        self.assertEqual(len(data["strokes"]), len(data["medians"]))
        res = self.client.get("/api/hanzi-data/%E5%A5%BD")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.get_json()["medians"]), 6)
        for bad in ("abc", "A", "%20", "1"):
            res = self.client.get(f"/api/hanzi-data/{bad}")
            self.assertEqual(res.status_code, 400, bad)
            self.assertIn("error", res.get_json())

    def test_hanzi_data_offline_mode_never_calls_network(self):
        char = chr(0x9F98)  # in CJK range, no bundled stroke data
        self.assertFalse((HW_CACHE_DIR / f"u{ord(char):04x}.json").exists())
        url = f"/api/hanzi-data/{urllib.parse.quote(char)}"
        with mock.patch.dict(os.environ, {"KAI_OFFLINE": "1"}), \
                mock.patch.object(app_module.urllib.request, "urlopen",
                                  side_effect=AssertionError("network used in offline mode")):
            res = self.client.get(url)
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())

    def test_all_bundled_characters_have_local_stroke_data(self):
        seeds = [load_primary_seed(), *(seed for _name, seed in load_extra_seeds())]
        chars = {
            ch
            for seed in seeds
            for card in seed["cards"]
            for ch in (card.get("hanzi", "") + card.get("example_hanzi", ""))
            if "\u3400" <= ch <= "\u9fff"
        }
        missing = sorted(ch for ch in chars if not (HW_CACHE_DIR / f"u{ord(ch):04x}.json").is_file())
        self.assertEqual(missing, [], "stroke animation data missing for bundled characters")

    def test_hanzi_medians_cover_mmah_database(self):
        mmah = json.loads((ROOT / "static" / "vendor" / "mmah.json").read_text(encoding="utf-8"))
        supported = {
            entry[0]
            for entry in mmah["chars"]
            if isinstance(entry, list) and entry and isinstance(entry[0], str)
        }
        medians_path = ROOT / "static" / "vendor" / "hanzi-writer-medians.json"
        medians = json.loads(medians_path.read_text(encoding="utf-8"))
        self.assertEqual(set(medians), supported)
        self.assertEqual(len(medians["午"]), 4)
        self.assertTrue(
            all(
                strokes and all(stroke and all(len(point) == 2 for point in stroke) for stroke in strokes)
                for strokes in medians.values()
            )
        )
        res = self.client.get("/static/vendor/hanzi-writer-medians.json")
        self.assertEqual(res.status_code, 200)
        self.assertIn("immutable", res.headers.get("Cache-Control", ""))
        res.close()

    def test_unknown_api_is_json_404(self):
        res = self.client.get("/api/does-not-exist")
        self.assertEqual(res.status_code, 404)
        self.assertIsInstance(res.get_json(), dict)
        self.assertIn("error", res.get_json())

    def test_index_page_served(self):
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "windows"}):
            res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("<title>Kai</title>", html)
        self.assertIn('data-font="bahnschrift"', html)
        self.assertIn('data-platform="windows"', html)
        self.assertIn('<meta name="kai-platform" content="windows">', html)
        self.assertIn("/static/icon/kai.svg", html)
        self.assertIn(f'<meta name="kai-version" content="{app_module.APP_VERSION}">', html)
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "android"}):
            res_android = self.client.get("/")
        self.assertEqual(res_android.status_code, 200)
        html_android = res_android.get_data(as_text=True)
        self.assertIn('data-platform="android"', html_android)
        self.assertIn('<meta name="kai-platform" content="android">', html_android)
        self.assertIn(f'<meta name="kai-version" content="{app_module.APP_VERSION}">', html_android)
        self.assertIn("hanzilookup.min.js", html)
        self.assertIn("hanzi-writer.min.js", html)
        self.assertIn("core.js", html)
        self.assertIn("components.js", html)
        self.assertLess(html.index("core.js"), html.index("components.js"))
        self.assertIn('id="help-btn"', html)
        self.assertIn('data-view="home"', html)
        self.assertIn('data-view="train"', html)
        self.assertIn('data-view="cards"', html)
        self.assertIn('data-view="decks"', html)
        self.assertIn('data-view="settings"', html)
        self.assertIn('data-view="stats"', html)
        # The navigation is six icon tabs with tooltips (title/aria-label)
        # and captions that CSS hides on Android and narrow screens, plus the
        # compact help button in the bottom bar. Viewport covers safe areas.
        self.assertIn('viewport-fit=cover', html)
        self.assertEqual(html.count('class="nav-item"'), 6)
        for view, label in (
            ("home", "Главная"),
            ("train", "Тренировка"),
            ("cards", "Карточки"),
            ("decks", "Колоды"),
            ("stats", "Статистика"),
            ("settings", "Настройки"),
        ):
            pattern = (
                r'<button type="button" class="nav-item" data-view="' + view + r'" title="' + label + r'" aria-label="' + label + r'">\s*'
                r'<svg viewBox="0 0 24 24" aria-hidden="true">.+?</svg>\s*'
                r'<span class="nav-label">' + label + r"</span>\s*</button>"
            )
            self.assertRegex(html, pattern, view)
        self.assertRegex(
            html,
            r'<button type="button" class="sidebar-link" id="help-btn" title="Справка" aria-label="Справка">\s*'
            r'<svg viewBox="0 0 24 24" aria-hidden="true">.+?</svg>\s*<span class="nav-label">Справка</span>\s*</button>',
        )
        # Distinct icons: house, sword, card, deck stack, bar chart, gear.
        for view in ("home", "train", "cards", "decks", "stats", "settings"):
            block = re.search(
                r'data-view="' + view + r'"[^>]*>\s*<svg viewBox="0 0 24 24" aria-hidden="true">(.*?)</svg>',
                html,
                re.S,
            )
            self.assertIsNotNone(block, view)
        icons = [
            re.search(r'data-view="' + view + r'"[^>]*>\s*<svg[^>]*>(.*?)</svg>', html, re.S).group(1)
            for view in ("home", "train", "cards", "decks", "stats", "settings")
        ]
        self.assertEqual(len(set(icons)), 6)
        self.assertIn("stats.js", html)
        self.assertLess(html.index("stats.js"), html.index("main.js"))
        self.assertNotIn("HanziDraw", html)
        self.assertNotIn("new_per_day", html)
        self.assertNotIn("plan-list", html)

    def test_brush_engine_offers_pen_and_krita_brushes(self):
        import struct

        brush_js = (ROOT / "static" / "js" / "brush.js").read_text(encoding="utf-8")
        # The default pen stays (perfect-freehand); nine brushes ported from
        # the Krita 4 presets use real tip and pattern PNGs.  Rendering stays
        # deterministic: no Math.random anywhere in the engine.
        self.assertNotIn("Math.random", brush_js)
        self.assertIn('key: "pen",', brush_js)
        self.assertIn('label: "Перо",', brush_js)
        self.assertIn('const DEFAULT_BRUSH_STYLE = "pen";', brush_js)
        self.assertIn("PerfectFreehand", brush_js)
        # Every brush has its own base scale: 100 % on the shared slider means
        # the tuned standard size of that brush (20..400 % multiplies it).
        for key, label, base_size in (
            ("pen", "Перо", 125),
            ("wet_bristles_rough", "Wet Bristles Rough", 20),
            ("wet_bristles", "Wet Bristles", 20),
            ("charcoal_pencil_thin", "Charcoal Pencil Thin", 450),
            ("chalk_soft", "Chalk Soft", 15),
            ("chalk_grainy", "Chalk Grainy", 15),
            ("dry_textured_creases", "Dry Textured Creases", 15),
            ("dry_brushing", "Dry Brushing", 40),
            ("bristles_5_flat", "Bristles-5 Flat", 30),
            ("bristles_4_glaze", "Bristles-4 Glaze", 30),
        ):
            self.assertIn(f'key: "{key}"', brush_js)
            self.assertIn(f'label: "{label}"', brush_js)
            self.assertIn(f"baseSize: {base_size},", brush_js)
        self.assertIn("effectiveBrushSize", brush_js)
        self.assertIn('label: "Перо"', brush_js)
        # Size (20..400 %) and opacity (1..100 %) mirror Krita's controls.
        self.assertIn("const BRUSH_SIZE_MIN = 20;", brush_js)
        self.assertIn("const BRUSH_SIZE_MAX = 400;", brush_js)
        self.assertIn("const BRUSH_OPACITY_MIN = 1;", brush_js)
        self.assertIn("const BRUSH_OPACITY_MAX = 100;", brush_js)
        self.assertIn("normalizeBrushSize", brush_js)
        self.assertIn("normalizeBrushOpacity", brush_js)
        self.assertIn("createStrokeRenderer", brush_js)
        # Every Krita tip and pattern is bundled as an 8-bit greyscale PNG
        # (bit depth 8, colour type 0) and served by the app.
        assets = (
            "tips/chalk_round_hard.png", "tips/chisel_knife.png", "tips/oil_bristle.png",
            "tips/abominable_snowman.png", "tips/random_particles.png", "tips/rake_flat.png",
            "tips/rock_pitted.png", "patterns/dotted.png", "patterns/tex9.png", "patterns/paper.png",
        )
        for rel in assets:
            with self.subTest(asset=rel):
                path = ROOT / "static" / "brushes" / rel
                self.assertTrue(path.is_file(), rel)
                data = path.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                width, height, depth, color_type = struct.unpack(">IIBB", data[16:26])
                self.assertGreater(width, 0)
                self.assertGreater(height, 0)
                self.assertEqual((depth, color_type), (8, 0), rel)
                served = self.client.get("/static/brushes/" + rel)
                self.assertEqual(served.status_code, 200, rel)
                served.close()
        # Settings picks a brush from a minimal <select> styled like the font
        # chooser (not a grid of ten buttons), with thickness/opacity sliders
        # and a preview; the old Krita wording is gone.
        settings_js = (ROOT / "static" / "js" / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="set-brush-style"', settings_js)
        self.assertIn('class="select-input" aria-label="Кисть"', settings_js)
        self.assertNotIn('id="brush-styles"', settings_js)
        self.assertNotIn("data-brush-style", settings_js)
        self.assertNotIn("brush-style-tile", settings_js)
        self.assertNotIn("как Size в Krita", settings_js)
        self.assertNotIn("как Opacity в Krita", settings_js)
        css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn(".brush-style-tile", css)
        self.assertIn(".select-input", css)
        self.assertIn('id="set-brush-size"', settings_js)
        self.assertIn('id="set-brush-opacity"', settings_js)
        self.assertIn('id="brush-preview"', settings_js)
        self.assertIn("Предпросмотр кисти", settings_js)
        # The pen preview is one centred wave: the old detached tick stroke
        # and the off-centre wave were clipped at the bottom of the strip.
        self.assertNotIn("[[222, 55], [228, 49], [231, 42]]", settings_js)
        self.assertIn("const y = 36 + Math.sin(t * Math.PI * 1.55 - 0.45) * 13;", brush_js)
        self.assertIn("function previewPressure(t)", brush_js)
        self.assertIn("function previewLayout(styleKey, size, canvasW, canvasH)", brush_js)
        self.assertIn("const x0 = radius + padLogical;", brush_js)
        self.assertIn('brush_style: pending.brush_style', settings_js)
        self.assertIn("brush_size: pending.brush_size", settings_js)
        self.assertIn("brush_opacity: pending.brush_opacity", settings_js)
        # Training picks the saved brush, its thickness and opacity.
        train_js = (ROOT / "static" / "js" / "train.js").read_text(encoding="utf-8")
        self.assertIn("HD.brushStyleByKey(settings.brush_style).key", train_js)
        self.assertIn("HD.normalizeBrushSize(settings.brush_size)", train_js)
        self.assertIn("HD.normalizeBrushOpacity(settings.brush_opacity)", train_js)
        self.assertIn("hotkeyFor(\"hotkey_undo_stroke\", \"z\")", train_js)

    def test_draw_sound_is_one_bundled_wood_click_toggled_on_off(self):
        # Two bundled taps played once on pointerdown: a soft wood click
        # ("UI Click Soft Wood V04" by zenosounds, CC BY 4.0) and a menu button
        # click ("Videogame Menu BUTTON CLICK" by Christopherderp, CC0 1.0);
        # Settings offers an off-by-default switch, a sound chooser and a
        # 0..100 % volume control.
        self.assertIs(DEFAULT_SETTINGS["draw_sound"], False)
        self.assertEqual(DEFAULT_SETTINGS["draw_sound_style"], "soft_wood")
        self.assertEqual(DEFAULT_SETTINGS["draw_sound_volume"], 80)
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/static/js/sound.js"></script>', html)
        self.assertLess(html.index("sound.js"), html.index("core.js"))
        self.assertLess(html.index("sound.js"), html.index("train.js"))
        sound = self.client.get("/static/js/sound.js")
        self.assertEqual(sound.status_code, 200)
        sound_js = sound.get_data(as_text=True)
        sound.close()
        self.assertIn("const DEFAULT_DRAW_SOUND = false;", sound_js)
        self.assertIn("const DRAW_SOUND_VOLUME_MIN = 0;", sound_js)
        self.assertIn("const DRAW_SOUND_VOLUME_MAX = 100;", sound_js)
        self.assertIn("const DEFAULT_DRAW_SOUND_VOLUME = 80;", sound_js)
        self.assertIn('file: "/static/audio/sounds/soft-wood-tap.wav"', sound_js)
        self.assertIn('file: "/static/audio/sounds/menu-button-click.wav"', sound_js)
        self.assertIn("const DRAW_SOUND_STYLES = {", sound_js)
        self.assertIn('const DEFAULT_DRAW_SOUND_STYLE = "soft_wood";', sound_js)
        self.assertIn("AudioContext", sound_js)
        self.assertIn("window.KaiSound", sound_js)
        self.assertIn("CC BY 4.0", sound_js)
        self.assertIn("CC0 1.0", sound_js)
        self.assertIn("function normalizeDrawSoundVolume", sound_js)
        self.assertIn("function normalizeDrawSoundStyle", sound_js)
        self.assertIn("function playTap(volume, style)", sound_js)
        for retired in (
            "chalk", "pencil", "DRAW_SOUNDS", "drawSoundByKey", "Кисть по бумаге",
            "function move", "TAP_INTERVAL", "setInterval", "drawSoundMove",
        ):
            self.assertNotIn(retired, sound_js)
        for wav_name in ("soft-wood-tap.wav", "menu-button-click.wav"):
            with self.subTest(wav=wav_name):
                wav = self.client.get("/static/audio/sounds/" + wav_name)
                self.assertEqual(wav.status_code, 200)
                wav_bytes = wav.get_data()
                wav.close()
                self.assertTrue(wav_bytes.startswith(b"RIFF"))
                self.assertEqual(wav_bytes[8:12], b"WAVE")
                self.assertLess(len(wav_bytes), 20000)
        self.assertEqual(
            sorted(p.name for p in (ROOT / "static" / "audio" / "sounds").iterdir()),
            ["CREDITS.txt", "menu-button-click.wav", "soft-wood-tap.wav"],
        )
        credits = (ROOT / "static" / "audio" / "sounds" / "CREDITS.txt").read_text(encoding="utf-8")
        self.assertIn("UI Click Soft Wood V04", credits)
        self.assertIn("zenosounds", credits)
        self.assertIn("https://freesound.org/people/zenosounds/sounds/885316/", credits)
        self.assertIn("CC BY 4.0", credits)
        self.assertIn("Videogame Menu BUTTON CLICK", credits)
        self.assertIn("Christopherderp", credits)
        self.assertIn("https://freesound.org/people/Christopherderp/sounds/342200/", credits)
        self.assertIn("CC0 1.0", credits)
        settings_js = (ROOT / "static" / "js" / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="set-draw-sound"', settings_js)
        self.assertIn('id="set-draw-sound" class="switch-input" type="checkbox" role="switch" aria-label="Звук рисования"', settings_js)
        self.assertIn('id="draw-sound-hint"', settings_js)
        self.assertIn("Короткий щелчок при нажатии на клетку", settings_js)
        self.assertIn('id="set-draw-sound-style"', settings_js)
        self.assertIn('id="draw-sound-style-hint"', settings_js)
        self.assertIn("const drawSoundOptions = HD.DRAW_SOUND_STYLES.map", settings_js)
        self.assertIn('aria-label="Звук нажатия при рисовании"', settings_js)
        self.assertIn('id="set-draw-sound-volume"', settings_js)
        self.assertIn('id="set-draw-sound-volume-num"', settings_js)
        self.assertIn("Громкость звука рисования", settings_js)
        self.assertIn("pending.draw_sound = !!drawSoundToggle.checked;", settings_js)
        self.assertIn("draw_sound: pending.draw_sound === true,", settings_js)
        self.assertIn("draw_sound_style: pending.draw_sound_style,", settings_js)
        self.assertIn("draw_sound_volume: pending.draw_sound_volume,", settings_js)
        self.assertIn("pending.draw_sound = DEFAULTS.draw_sound;", settings_js)
        self.assertIn("pending.draw_sound_style = DEFAULTS.draw_sound_style;", settings_js)
        self.assertIn("pending.draw_sound_volume = DEFAULTS.draw_sound_volume;", settings_js)
        self.assertIn("pending.draw_sound = HD.normalizeDrawSound(res.draw_sound);", settings_js)
        self.assertIn("pending.draw_sound_style = HD.normalizeDrawSoundStyle(res.draw_sound_style);", settings_js)
        self.assertIn("pending.draw_sound_volume = HD.normalizeDrawSoundVolume(res.draw_sound_volume);", settings_js)
        self.assertIn('const next = HD.normalizeDrawSoundStyle(drawSoundStyleSelect.value);', settings_js)
        for retired in ("DRAW_SOUNDS", "drawSoundByKey", "<select id=\"set-draw-sound\""):
            self.assertNotIn(retired, settings_js)
        train_js = (ROOT / "static" / "js" / "train.js").read_text(encoding="utf-8")
        self.assertIn("sound: HD.normalizeDrawSound(settings.draw_sound)", train_js)
        self.assertIn("soundStyle: HD.normalizeDrawSoundStyle(settings.draw_sound_style)", train_js)
        self.assertIn("soundVolume: HD.normalizeDrawSoundVolume(settings.draw_sound_volume)", train_js)
        self.assertIn("HD.drawSoundStart(brush.sound, brush.soundVolume, brush.soundStyle)", train_js)
        self.assertIn("HD.drawSoundEnd(soundKey)", train_js)
        self.assertNotIn("HD.drawSoundMove", train_js)
        core_js = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
        self.assertIn("DEFAULT_DRAW_SOUND", core_js)
        self.assertIn("DEFAULT_DRAW_SOUND_VOLUME", core_js)
        self.assertIn("DEFAULT_DRAW_SOUND_STYLE", core_js)
        self.assertIn("DRAW_SOUND_STYLES", core_js)
        self.assertIn("normalizeDrawSoundStyle, drawSoundStyleByKey", core_js)
        self.assertIn("normalizeDrawSoundVolume, drawSoundStart, drawSoundEnd", core_js)
        self.assertNotIn("drawSoundMove", core_js)
        self.assertNotIn("DRAW_SOUNDS", core_js)

        # Stored values: booleans round-trip as "True"/"False"; legacy
        # pre-release named sounds and garbage fall back to the default (off).
        for stored, expected in (
            ("True", True),
            ("False", False),
            ("true", True),
            ("false", False),
            ("1", True),
            ("0", False),
            ("  ON ", True),
            ("off", False),
            ("chalk", False),
            ("pencil", False),
            ("marker", False),
            ("music", False),
            ("", False),
        ):
            with self.subTest(stored=stored):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound', ?)", (stored,))
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertIs(client2.get("/api/settings").get_json()["draw_sound"], expected)
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'draw_sound'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, str(expected))
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            for stored, expected in (("True", True), ("False", False), ("off", False), ("chalk", False), ("junk", False)):
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound', ?)", (stored,))
                self.assertIs(load_settings(conn)["draw_sound"], expected)
        finally:
            conn.close()
        # Volume is an integer 0..100 stored as text; invalid values reset to 80.
        for stored, expected in (
            ("0", 0),
            ("35", 35),
            ("100", 100),
            ("-1", 80),
            ("101", 80),
            ("50.5", 80),
            ("abc", 80),
            ("", 80),
        ):
            with self.subTest(stored_volume=stored):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_volume', ?)", (stored,))
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertEqual(client2.get("/api/settings").get_json()["draw_sound_volume"], expected)
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'draw_sound_volume'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, str(expected))
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            for stored, expected in ((" 0 ", 0), ("55", 55), ("100", 100), ("101", 80), ("x", 80)):
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_volume', ?)", (stored,))
                self.assertEqual(load_settings(conn)["draw_sound_volume"], expected)
        finally:
            conn.close()
        # Sound style is a named bundled click; known names round-trip
        # case-insensitively and legacy/unknown names fall back to soft_wood.
        for stored, expected in (
            ("soft_wood", "soft_wood"),
            ("menu_click", "menu_click"),
            (" Menu_Click ", "menu_click"),
            ("SOFT_WOOD", "soft_wood"),
            ("wood", "soft_wood"),
            ("chalk", "soft_wood"),
            ("sleep", "soft_wood"),
            ("", "soft_wood"),
        ):
            with self.subTest(stored_style=stored):
                conn = sqlite3.connect(self.db_path)
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_style', ?)", (stored,))
                conn.close()
                app2 = create_app(db_path=self.db_path)
                client2 = app2.test_client()
                self.assertEqual(client2.get("/api/settings").get_json()["draw_sound_style"], expected)
                conn = sqlite3.connect(self.db_path)
                try:
                    raw = conn.execute("SELECT value FROM settings WHERE key = 'draw_sound_style'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(raw, expected)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            for stored, expected in (
                (" soft_wood ", "soft_wood"),
                ("menu_click", "menu_click"),
                (" MENU_CLICK ", "menu_click"),
                ("wood", "soft_wood"),
                ("junk", "soft_wood"),
            ):
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('draw_sound_style', ?)", (stored,))
                self.assertEqual(load_settings(conn)["draw_sound_style"], expected)
        finally:
            conn.close()

    def test_android_bottom_navigation_styles(self):
        css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")
        # Android (any width) and narrow screens use a fixed bottom bar with
        # six icon-only tabs + the help button; labels are hidden there.
        self.assertIn('html[data-platform="android"] .sidebar {', css)
        android_block = css[css.index('html[data-platform="android"] .sidebar {'):]
        android_block = android_block[:android_block.index("@media (max-width: 760px)")]
        for needle in (
            "position: fixed;",
            "bottom: 0;",
            "z-index: 80;",
            "grid-template-columns: repeat(6, minmax(0, 1fr)) 46px;",
            "env(safe-area-inset-bottom)",
            "display: contents;",
            ".nav-item .nav-label { display: none; }",
            ".sidebar-status { display: none; }",
            "env(safe-area-inset-bottom)",
        ):
            self.assertIn(needle, android_block, needle)
        # The fullscreen writing area (z-index 90) sits above the bar.
        self.assertRegex(
            css,
            r"\.draw-area\.is-fullscreen \{\s*position: fixed;\s*inset: 0;\s*z-index: 90;",
        )
        mobile_start = css.index("@media (max-width: 760px)")
        mobile_block = css[mobile_start:]
        for needle in (
            "position: fixed;",
            "bottom: 0;",
            "grid-template-columns: repeat(6, minmax(0, 1fr)) 46px;",
            ".nav-item .nav-label { display: none; }",
        ):
            self.assertIn(needle, mobile_block, needle)

    def test_app_version_matches_windows_version_info(self):
        match = re.search(
            r"StringStruct\('FileVersion',\s*'([^']+)'\)",
            (ROOT / "tools" / "kai_version_info.txt").read_text(encoding="utf-8"),
        )
        self.assertIsNotNone(match)
        self.assertEqual(app_module.APP_VERSION, match.group(1))

    def test_static_assets_exist(self):
        for path in ("/static/css/style.css", "/static/js/decks.js", "/static/js/main.js",
                     "/static/js/components.js", "/static/vendor/components.json",
                     "/static/icon/kai.svg", "/static/icon/kai.ico"):
            with self.subTest(path=path):
                res = self.client.get(path)
                self.assertEqual(res.status_code, 200)
                res.close()

    # ---- added bundled HSKStory decks (HSK 2 – HSK 7–9)
    def test_bundled_decks_have_adapted_content(self):
        seed_entries = [("seed_cards.json", load_primary_seed()), *load_extra_seeds()]
        self.assertEqual(len(seed_entries), BUNDLED_COUNT)
        expected_slugs = [slug for slug, _, _ in BUNDLED_DECKS]
        self.assertEqual([seed["deck"]["slug"] for _name, seed in seed_entries], expected_slugs)
        supported = self.app.config["SUPPORTED_CHARS"]
        components = self.app.config["COMPONENTS"]
        for name, seed in seed_entries:
            deck = seed["deck"]
            cards = seed["cards"]
            self.assertEqual(deck["cards_count"], len(cards), name)
            self.assertEqual([c["idx"] for c in cards], list(range(1, len(cards) + 1)), name)
            self.assertEqual(deck["source_format"], "Anki (.apkg)", name)
            if SOURCE_DIR.is_dir():
                self.assertTrue((SOURCE_DIR / deck["source_file"]).is_file(), deck["source_file"])
            for card in cards:
                with self.subTest(deck=deck["slug"], idx=card["idx"]):
                    ru = card["ru"]
                    self.assertTrue(ru.strip())
                    self.assertEqual(ru, unicodedata.normalize("NFC", ru), ru)
                    self.assertRegex(ru, r"[А-Яа-яЁё]")
                    self.assertNotRegex(ru, r"[\u3400-\u9fff]")
                    self.assertIsNone(re.search(r"[A-Za-z]", ru), f"latin letters in prompt: {ru!r}")
                    self.assertIsNone(re.search(r"[\u0300-\u036f]", ru), f"combining marks in prompt: {ru!r}")
                    self.assertNotIn("<", ru)
                    self.assertEqual(ru.count("("), ru.count(")"), ru)
                    self.assertEqual(ru.count("«"), ru.count("»"), ru)
                    hanzi = card["hanzi"]
                    self.assertRegex(hanzi, r"^[\u3400-\u9fff]{1,6}$")
                    self.assertTrue(all(ch in supported for ch in hanzi), hanzi)
                    pinyin = card["pinyin"]
                    self.assertEqual(pinyin, unicodedata.normalize("NFC", pinyin), pinyin)
                    self.assertEqual(pinyin, display_pinyin(pinyin))
                    self.assertTrue(normalize_pinyin(pinyin), pinyin)
                    self.assertTrue(card["en"].strip())
                    self.assertTrue(card["example_hanzi"].strip())
                    self.assertIn(hanzi, card["example_hanzi"])
                    self.assertTrue(card["example_pinyin"].strip())
                    self.assertEqual(card["example_pinyin"], unicodedata.normalize("NFC", card["example_pinyin"]))
                    self.assertIsNone(re.search(r"[，。！？：；、]", card["example_pinyin"]), card["example_pinyin"])
                    self.assertRegex(card["example_ru"], r"[А-Яа-яЁё]")
                    self.assertNotRegex(card["example_ru"], r"[\u3400-\u9fff]")
                    for rel in (card["audio"], card["example_audio"]):
                        audio_path = AUDIO_DIR / rel
                        self.assertTrue(audio_path.is_file(), rel)
                        self.assertGreater(audio_path.stat().st_size, 500, rel)
                    if name == "seed_cards.json":
                        self.assertEqual(card["audio"], f"zhonga-{card['idx']:03d}.mp3")
                        self.assertEqual(card["example_audio"], f"examples/example-{card['idx']:03d}.mp3")
                    else:
                        stem = Path(name).stem
                        self.assertEqual(card["audio"], f"bundled/{stem}/word-{card['idx']:03d}.mp3")
                        self.assertEqual(card["example_audio"], f"bundled/{stem}/example-{card['idx']:03d}.mp3")
                    for ch in hanzi:
                        stroke_file = HW_CACHE_DIR / f"u{ord(ch):04x}.json"
                        self.assertTrue(stroke_file.is_file(), f"no stroke data for {ch} ({stroke_file.name})")
                        strokes = json.loads(stroke_file.read_text(encoding="utf-8"))
                        self.assertTrue(strokes.get("strokes"), ch)
                        self.assertIn(ch, components)

    def test_added_decks_overview_session_and_audio(self):
        expected = {
            "hskstory-hsk2": ("hsk2", "HSK 2 · HSKStory", 197),
            "hskstory-hsk3": ("hsk3", "HSK 3 · HSKStory", 493),
            "hskstory-hsk4": ("hsk4", "HSK 4 · HSKStory", 990),
            "hskstory-hsk5": ("hsk5", "HSK 5 · HSKStory", 1579),
            "hskstory-hsk6": ("hsk6", "HSK 6 · HSKStory", 1777),
            "hskstory-hsk7-9": ("hsk7-9", "HSK 7–9 · HSKStory", 5562),
        }
        # Deterministic queue order: cards 1, 2, 3, ... of every deck.
        self.assertEqual(self.client.put("/api/settings", json={"card_order": "forward"}).status_code, 200)
        ov = self.client.get("/api/overview").get_json()
        by_slug = {deck["slug"]: deck for deck in ov["decks"]}
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            for slug, (key, title, count) in expected.items():
                with self.subTest(deck=slug):
                    deck = by_slug[slug]
                    self.assertTrue(deck["builtin"])
                    self.assertEqual(deck["title"], title)
                    self.assertEqual(deck["cards_count"], count)
                    self.assertEqual(
                        deck["modes"]["writing"],
                        mode_stats(new_count=count),
                    )
                    self.assertEqual(deck["modes"]["anki"], deck["modes"]["writing"])
                    overview = self.client.get(f"/api/overview?deck_id={deck['id']}").get_json()
                    self.assertEqual(overview["deck"]["id"], deck["id"])
                    self.assertEqual(overview["total_cards"], count)
                    anki = self.client.get(f"/api/session?type=anki&deck_id={deck['id']}").get_json()
                    self.assertEqual(anki["deck"]["id"], deck["id"])
                    self.assertEqual(len(anki["queue"]), count)
                    self.assertEqual(anki["queue"][0]["id"], conn.execute(
                        "SELECT id FROM cards WHERE deck_id = ? ORDER BY idx LIMIT 1", (deck["id"],)
                    ).fetchone()[0])
                    self.assertEqual(len(anki["queue"][0]["hanzi"]), anki["queue"][0]["char_count"])
                    writing = self.client.get(f"/api/session?deck_id={deck['id']}").get_json()
                    self.assertEqual(len(writing["queue"]), count)
                    self.assertNotIn("hanzi", writing["queue"][0])
                    # Every card of every bundled deck has its own storage media.
                    rows = conn.execute(
                        "SELECT id, idx, word_audio, example_audio, ru, example_ru FROM cards WHERE deck_id = ? ORDER BY idx",
                        (deck["id"],),
                    ).fetchall()
                    self.assertEqual(len(rows), count)
                    self.assertFalse([r["id"] for r in rows if not r["word_audio"].startswith(f"bundled/{key}/word-")])
                    self.assertFalse([r["id"] for r in rows if not r["example_audio"].startswith(f"bundled/{key}/example-")])
                    for rel in {r["word_audio"] for r in rows[:5]} | {r["example_audio"] for r in rows[:5]}:
                        self.assertTrue((AUDIO_DIR / rel).is_file(), rel)
                    self.assertFalse([r["idx"] for r in rows if not r["ru"].strip() or not r["example_ru"].strip()])
                    first = rows[0]
                    self.assertEqual(first["idx"], 1)
                    check = self.client.post(
                        f"/api/cards/{first['id']}/check", json={"reveal": True}
                    ).get_json()["answer"]
                    self.assertEqual(check["audio"], f"/static/audio/bundled/{key}/word-001.mp3")
                    self.assertEqual(check["example"]["audio"], f"/static/audio/bundled/{key}/example-001.mp3")
                    self.assertEqual(check["example"]["ru"], first["example_ru"])
                    self.assertEqual(check["ru"], first["ru"])
                    for url in (check["audio"], check["example"]["audio"]):
                        res = self.client.get(url)
                        try:
                            self.assertEqual(res.status_code, 200, url)
                            self.assertEqual(res.mimetype, "audio/mpeg")
                            self.assertGreater(len(res.data), 1000)
                        finally:
                            res.close()
        finally:
            conn.close()

    def test_update_adds_new_bundled_decks_to_existing_database(self):
        old_db = Path(self._tmp.name) / "only_hsk1.db"
        # An older database has only the original HSK 1 deck and some progress.
        with mock.patch.object(app_module, "load_extra_seeds", return_value=()):
            app_old = create_app(db_path=old_db)
        client_old = app_old.test_client()
        decks_old = client_old.get("/api/decks").get_json()["decks"]
        self.assertEqual([(d["slug"], d["cards_count"]) for d in decks_old], [("hskstory-hsk1", 300)])
        card = client_old.get("/api/cards?deck_id=1").get_json()["cards"][0]
        res = client_old.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD})
        self.assertEqual(res.status_code, 200)
        # Next launch with bundled decks available appends HSK 2 – HSK 7–9.
        app_new = create_app(db_path=old_db)
        client_new = app_new.test_client()
        data = client_new.get("/api/decks").get_json()
        self.assertEqual(
            [(d["id"], d["slug"], d["title"], d["cards_count"], d["builtin"]) for d in data["decks"]],
            [(i + 1, slug, title, count, True) for i, (slug, title, count) in enumerate(BUNDLED_DECKS)],
        )
        # HSK 1 keeps its progress and review history; the added decks are untouched.
        ov = client_new.get("/api/overview?deck_id=1").get_json()
        self.assertEqual(ov["deck"]["review_count"], 0)
        self.assertEqual(ov["deck"]["learning_count"], 1)
        self.assertEqual(ov["deck"]["modes"]["writing"]["review_count"], 0)
        self.assertEqual(ov["deck"]["modes"]["writing"]["learning_count"], 1)
        self.assertEqual(ov["deck"]["modes"]["writing"]["new_count"], 299)
        self.assertEqual(ov["deck"]["modes"]["anki"]["new_count"], 300)
        cards_old = client_new.get("/api/cards?deck_id=1").get_json()["cards"]
        self.assertEqual(cards_old[0]["state"], "learning")
        self.assertEqual(cards_old[0]["modes"]["writing"]["remaining_steps"], 1)
        self.assertEqual(cards_old[0]["modes"]["anki"]["state"], "new")
        hsk2 = data["decks"][1]
        self.assertEqual(client_new.get(f"/api/overview?deck_id={hsk2['id']}").get_json()["deck"]["new_count"], 197)
        conn = sqlite3.connect(old_db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0], BUNDLED_COUNT)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], BUNDLED_TOTAL)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0], BUNDLED_TOTAL * 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews WHERE mode = 'writing'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id = 1").fetchone()[0], 300)
        finally:
            conn.close()
        # Restarting again is idempotent: same decks, no duplicated cards.
        app_again = create_app(db_path=old_db)
        again = app_again.test_client().get("/api/decks").get_json()["decks"]
        self.assertEqual([(d["id"], d["slug"], d["cards_count"]) for d in again],
                         [(d["id"], d["slug"], d["cards_count"]) for d in data["decks"]])
        conn = sqlite3.connect(old_db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], BUNDLED_TOTAL)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0], BUNDLED_TOTAL * 2)
        finally:
            conn.close()

    def test_persistence_across_restarts(self):
        card = self._card()
        self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD})
        res = self.client.put(
            "/api/settings",
            json={
                "theme": "teal",
                "font": "tahoma",
                "hotkey_again": "a",
                "hotkey_good": "s",
                "hotkey_word": "j",
                "hotkey_sentence": "y",
                "card_order": "reverse",
                "example_rate": 0.5,
                "brush_style": "chalk_grainy",
                "brush_size": 165,
                "brush_opacity": 80,
                "draw_sound": False,
                "draw_sound_style": "menu_click",
                "draw_sound_volume": 35,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.client.post("/api/cards", json={"ru": "сохранится", "hanzi": "好", "pinyin": "hao3"})
        # Simulate an old database that still has the removed daily limit.
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('new_per_day', '20')")
        conn.close()
        # New app object against the same SQLite file
        app2 = create_app(db_path=self.db_path)
        client2 = app2.test_client()
        cards = client2.get("/api/cards?deck_id=1").get_json()["cards"]
        self.assertEqual(len(cards), 301)
        self.assertEqual(cards[0]["state"], "learning")
        self.assertEqual(cards[0]["remaining_steps"], 1)
        self.assertEqual(cards[-1]["ru"], "сохранится")
        self.assertEqual(
            client2.get("/api/settings").get_json(),
            {
                "theme": "teal",
                "font": "tahoma",
                "hotkey_again": "a",
                "hotkey_good": "s",
                "hotkey_word": "j",
                "hotkey_sentence": "y",
                "hotkey_undo_rating": "ctrl+z",
                "hotkey_hint": "h",
                "hotkey_undo_stroke": "z",
                "hotkey_clear_strokes": "delete",
                "hotkey_replay_strokes": "p",
                "card_order": "reverse",
                "example_rate": 0.5,
                "context_spoiler": False,
                "context_spoiler_pinyin": False,
                "auto_pronounce": False,
                "write_zoom": 100,
                "write_fullscreen_size": 0,
                "brush_style": "chalk_grainy",
                "brush_size": 165,
                "brush_opacity": 80,
                "brush_color": "#ece9f4",
                "draw_sound": False,
                "draw_sound_style": "menu_click",
                "draw_sound_volume": 35,
                "auto_update": False,
                "new_limit": 0,
                "review_limit": 0,
                "leech_threshold": 8,
            },
        )
        ov = client2.get("/api/overview").get_json()
        self.assertEqual(ov["total_cards"], 301)
        self.assertEqual(ov["settings"]["font"], "tahoma")
        queue = client2.get("/api/session").get_json()["queue"]
        self.assertEqual(len(queue), 300)  # 299 new seed cards + the added one
        # Saved reverse order: the added card goes first, card 2 (idx 2) closes the queue.
        self.assertEqual(queue[0]["ru"], "сохранится")
        self.assertEqual(queue[-1]["id"], cards[1]["id"])
        self.assertEqual([item["id"] for item in queue], [c["id"] for c in reversed(cards[1:])])
        # The reviewed first card is still excluded until it is due.
        self.assertNotIn(cards[0]["id"], [item["id"] for item in queue])

    # ---- phase 5: backups and CSV export
    def test_backup_create_list_download_delete(self):
        backups_dir = Path(self.app.config["BACKUP_DIR"])
        self.assertEqual(backups_dir, self.db_path.parent / "backups")
        self.assertEqual(Path(self.app.config["EXPORT_DIR"]), self.db_path.parent / "exports")
        res = self.client.get("/api/backups")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), {"backups": [], "dir": str(backups_dir)})

        card = self._cards()[0]
        self.assertEqual(
            self.client.post(f"/api/cards/{card['id']}/review", json={"rating": GOOD}).status_code, 200
        )
        saved = self.client.put(
            "/api/settings",
            json={
                "theme": "blue",
                "font": "georgia",
                "hotkey_again": "a",
                "hotkey_good": "s",
                "card_order": "forward",
                "example_rate": 0.5,
                "new_limit": 5,
                "review_limit": 40,
                "leech_threshold": 3,
            },
        )
        self.assertEqual(saved.status_code, 200)

        created = self.client.post("/api/backups")
        self.assertEqual(created.status_code, 201)
        payload = created.get_json()
        entry = payload["backup"]
        self.assertRegex(entry["name"], r"^kai-backup-\d{8}-\d{6}\.zip$")
        self.assertEqual(entry["kind"], "archive")
        self.assertEqual(payload["backups"], [entry])
        self.assertEqual(payload["dir"], str(backups_dir))
        path = backups_dir / entry["name"]
        self.assertTrue(path.is_file())
        self.assertEqual(entry["size"], path.stat().st_size)
        self.assertGreater(entry["size"], 50_000)
        self.assertIsInstance(entry["created_at"], int)
        self.assertEqual(sorted(p.name for p in backups_dir.iterdir()), [entry["name"]])

        manifest, db_path = unpack_backup_zip(path, Path(self._tmp.name))
        self.assertEqual(manifest["format"], "kai-backup")
        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["app_version"], app_module.APP_VERSION)
        self.assertTrue(manifest["created_at"].endswith("Z"))
        self.assertEqual(manifest["database"]["path"], "app.db")
        self.assertEqual(manifest["database"]["size"], db_path.stat().st_size)
        self.assertEqual(manifest["database"]["sha256"], sha256_bytes(db_path.read_bytes()))
        self.assertEqual(manifest["media"], {"count": 0, "size": 0, "files": []})
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(sorted(zf.namelist()), ["app.db", "manifest.json"])
            self.assertIsNone(zf.testzip())

        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], BUNDLED_TOTAL)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0], BUNDLED_COUNT)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM progress").fetchone()[0], BUNDLED_TOTAL * 2)
            settings = {row[0]: row[1] for row in conn.execute("SELECT key, value FROM settings")}
            self.assertEqual(settings["theme"], "blue")
            self.assertEqual(settings["font"], "georgia")
            self.assertEqual(settings["hotkey_again"], "a")
            self.assertEqual(settings["hotkey_good"], "s")
            self.assertEqual(settings["hotkey_word"], "r")
            self.assertEqual(settings["hotkey_sentence"], "t")
            self.assertEqual(settings["hotkey_undo_rating"], "ctrl+z")
            self.assertEqual(settings["hotkey_hint"], "h")
            self.assertEqual(settings["hotkey_undo_stroke"], "z")
            self.assertEqual(settings["hotkey_clear_strokes"], "delete")
            self.assertEqual(settings["hotkey_replay_strokes"], "p")
            self.assertEqual(settings["new_limit"], "5")
            self.assertEqual(settings["review_limit"], "40")
            self.assertEqual(settings["leech_threshold"], "3")
            progress = conn.execute(
                "SELECT state, last_rating FROM progress WHERE card_id = ? AND mode = 'writing'",
                (card["id"],),
            ).fetchone()
            self.assertEqual(progress, ("learning", "good"))
        finally:
            conn.close()

        download = self.client.get(f"/api/backups/{entry['name']}/download")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.mimetype, "application/octet-stream")
        disposition = download.headers.get("Content-Disposition", "")
        self.assertIn("attachment", disposition)
        self.assertIn(entry["name"], disposition)
        self.assertEqual(download.data, path.read_bytes())
        download.close()

        second = self.client.post("/api/backups")
        self.assertEqual(second.status_code, 201)
        other = second.get_json()["backup"]
        self.assertNotEqual(other["name"], entry["name"])
        self.assertRegex(other["name"], r"^kai-backup-\d{8}-\d{6}(?:-\d+)?\.zip$")
        names = {item["name"] for item in self.client.get("/api/backups").get_json()["backups"]}
        self.assertEqual(names, {entry["name"], other["name"]})

        for bad in ("app.db", "kai-backup-2026.db", "kai-backup-20260101-000000.txt"):
            self.assertEqual(self.client.get(f"/api/backups/{bad}/download").status_code, 404, bad)
            self.assertEqual(self.client.delete(f"/api/backups/{bad}").status_code, 404, bad)
            self.assertEqual(self.client.post(f"/api/backups/{bad}/restore").status_code, 404, bad)

        deleted = self.client.delete(f"/api/backups/{entry['name']}")
        self.assertEqual(deleted.status_code, 200)
        body = deleted.get_json()
        self.assertTrue(body["deleted"])
        self.assertEqual(body["name"], entry["name"])
        self.assertEqual([item["name"] for item in body["backups"]], [other["name"]])
        self.assertEqual(body["dir"], str(backups_dir))
        self.assertFalse(path.exists())
        self.assertEqual(self.client.delete(f"/api/backups/{entry['name']}").status_code, 404)

    def test_backup_and_export_names_avoid_same_second_collisions(self):
        with mock.patch.object(app_module.time, "strftime", return_value="20260102-030405"):
            first = self.client.post("/api/backups").get_json()["backup"]
            second = self.client.post("/api/backups").get_json()["backup"]
            exp1 = self.client.post("/api/exports/cards", json={"deck_id": 1}).get_json()["export"]
            exp2 = self.client.post("/api/exports/cards", json={"deck_id": 1}).get_json()["export"]
            exp3 = self.client.post("/api/exports/cards", json={}).get_json()["export"]
        self.assertEqual(first["name"], "kai-backup-20260102-030405.zip")
        self.assertEqual(second["name"], "kai-backup-20260102-030405-2.zip")
        self.assertEqual(exp1["name"], "kai-cards-deck-1-20260102-030405.csv")
        self.assertEqual(exp2["name"], "kai-cards-deck-1-20260102-030405-2.csv")
        self.assertEqual(exp3["name"], "kai-cards-all-20260102-030405.csv")
        backups_dir = Path(self.app.config["BACKUP_DIR"])
        self.assertEqual(
            sorted(p.name for p in backups_dir.iterdir()),
            ["kai-backup-20260102-030405-2.zip", "kai-backup-20260102-030405.zip"],
        )
        exports_dir = Path(self.app.config["EXPORT_DIR"])
        self.assertEqual(
            sorted(p.name for p in exports_dir.iterdir()),
            [
                "kai-cards-all-20260102-030405.csv",
                "kai-cards-deck-1-20260102-030405-2.csv",
                "kai-cards-deck-1-20260102-030405.csv",
            ],
        )
        # The collision suffix is accepted by download/delete validation.
        self.assertEqual(self.client.delete(f"/api/backups/{second['name']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/exports/{exp2['name']}").status_code, 200)

    def test_backup_restore_reverts_changes_and_keeps_pre_restore_copy(self):
        cards = self._cards()
        first, second = cards[0], cards[1]
        self.client.post(f"/api/cards/{first['id']}/review", json={"rating": GOOD})
        self.assertEqual(
            self.client.put(
                "/api/settings", json={"font": "georgia", "new_limit": 4, "leech_threshold": 3}
            ).status_code,
            200,
        )
        custom = self.client.post("/api/cards", json={"ru": "до копии", "hanzi": "好", "pinyin": "hao3"})
        self.assertEqual(custom.status_code, 201)
        snapshot_settings = self.client.get("/api/settings").get_json()
        backup = self.client.post("/api/backups").get_json()["backup"]
        backups_dir = Path(self.app.config["BACKUP_DIR"])

        self.assertEqual(
            self.client.put(
                "/api/settings", json={"font": "tahoma", "theme": "teal", "new_limit": 9}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/cards/{second['id']}/review", json={"rating": GOOD}).status_code, 200
        )
        self.assertEqual(
            self.client.post("/api/cards", json={"ru": "после копии", "hanzi": "好", "pinyin": "hao3"}).status_code,
            201,
        )
        self.assertEqual(len(self._cards()), 302)
        self.assertEqual(self.client.get("/api/settings").get_json()["font"], "tahoma")

        restored = self.client.post(f"/api/backups/{backup['name']}/restore")
        self.assertEqual(restored.status_code, 200)
        body = restored.get_json()
        self.assertEqual(body["restored"], backup["name"])
        auto_backup = body["auto_backup"]
        self.assertNotEqual(auto_backup["name"], backup["name"])
        self.assertRegex(auto_backup["name"], r"^kai-backup-\d{8}-\d{6}(?:-\d+)?\.zip$")
        self.assertTrue(body["media_restored"])
        self.assertEqual(body["media_files"], 0)
        self.assertEqual(
            {item["name"] for item in body["backups"]}, {backup["name"], auto_backup["name"]}
        )
        self.assertEqual(body["dir"], str(backups_dir))
        auto_path = backups_dir / auto_backup["name"]
        self.assertTrue(auto_path.is_file())

        self.assertEqual(self.client.get("/api/settings").get_json(), snapshot_settings)
        self.assertEqual(self.client.get("/api/settings").get_json()["font"], "georgia")
        cards_after = self._cards()
        self.assertEqual(len(cards_after), 301)
        self.assertEqual(cards_after[-1]["ru"], "до копии")
        self.assertNotIn("после копии", [c["ru"] for c in cards_after])
        self.assertEqual(self._progress(first["id"], "writing")["state"], "learning")
        self.assertEqual(self._progress(second["id"], "writing")["state"], "new")
        self.assertEqual(self._review_count(), 1)
        ov = self.client.get("/api/overview").get_json()
        self.assertEqual(ov["total_cards"], 301)
        self.assertEqual(ov["settings"]["new_limit"], 4)
        session = self.client.get("/api/session?deck_id=1").get_json()
        self.assertEqual(session["settings"]["leech_threshold"], 3)
        self.assertEqual(session["limits"]["new_limit"], 4)
        self.assertEqual(session["limits"]["new_done"], 1)
        self.assertEqual(session["deck"]["cards_count"], 301)
        self.assertEqual(len(session["queue"]), 3)

        # The automatic copy holds the database as it was right before restoring.
        auto_manifest, auto_db = unpack_backup_zip(auto_path, Path(self._tmp.name))
        self.assertEqual(auto_manifest["database"]["sha256"], sha256_bytes(auto_db.read_bytes()))
        conn = sqlite3.connect(auto_db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], BUNDLED_TOTAL + 2)
            settings = {row[0]: row[1] for row in conn.execute("SELECT key, value FROM settings")}
            self.assertEqual(settings["font"], "tahoma")
            self.assertEqual(settings["theme"], "teal")
            self.assertEqual(settings["new_limit"], "9")
        finally:
            conn.close()

    def test_backup_restore_rejects_corrupt_files_and_migrates_older_copies(self):
        backups_dir = Path(self.app.config["BACKUP_DIR"])
        backups_dir.mkdir(parents=True, exist_ok=True)
        self.assertEqual(
            self.client.put(
                "/api/settings", json={"theme": "rose", "font": "georgia", "new_limit": 6}
            ).status_code,
            200,
        )
        good = self.client.post("/api/backups").get_json()["backup"]
        good_path = backups_dir / good["name"]

        alien = backups_dir / "kai-backup-20200102-000000.db"
        alien_conn = sqlite3.connect(alien)
        with alien_conn:
            alien_conn.execute("CREATE TABLE other (id INTEGER)")
        alien_conn.close()
        garbage = backups_dir / "kai-backup-20200101-000000.db"
        garbage.write_bytes(b"this is not a sqlite database")
        tampered = backups_dir / "kai-backup-20200103-000000.zip"
        with zipfile.ZipFile(good_path) as src_zip, zipfile.ZipFile(tampered, "w") as dst_zip:
            for info in src_zip.infolist():
                blob = src_zip.read(info.filename)
                if info.filename == "app.db" and blob:
                    blob = blob[:-1] + bytes([blob[-1] ^ 0xFF])
                dst_zip.writestr(info.filename, blob)
        no_manifest = backups_dir / "kai-backup-20200104-000000.zip"
        with zipfile.ZipFile(good_path) as src_zip, zipfile.ZipFile(no_manifest, "w") as dst_zip:
            dst_zip.writestr("app.db", src_zip.read("app.db"))
        truncated = backups_dir / "kai-backup-20200105-000000.zip"
        truncated.write_bytes(good_path.read_bytes()[: max(64, good_path.stat().st_size // 3)])
        before = {item["name"] for item in self.client.get("/api/backups").get_json()["backups"]}
        for bad in (alien, garbage, tampered, no_manifest, truncated):
            res = self.client.post(f"/api/backups/{bad.name}/restore")
            self.assertEqual(res.status_code, 400, bad.name)
            self.assertIn("повреждена", res.get_json()["error"])
            self.assertEqual(self.client.get("/api/settings").get_json()["theme"], "rose")
        self.assertEqual(
            {item["name"] for item in self.client.get("/api/backups").get_json()["backups"]}, before
        )

        # A legacy .db copy from an older version lacks settings keys added later.
        _manifest, good_db = unpack_backup_zip(good_path, Path(self._tmp.name))
        legacy_path = backups_dir / "kai-backup-20200106-000000.db"
        shutil.copyfile(good_db, legacy_path)
        conn = sqlite3.connect(legacy_path)
        with conn:
            conn.execute(
                "DELETE FROM settings WHERE key IN ('leech_threshold', 'new_limit', 'review_limit', "
                "'hotkey_word', 'hotkey_sentence', 'hotkey_undo_rating', 'hotkey_hint', "
                "'hotkey_undo_stroke', 'hotkey_clear_strokes', 'hotkey_replay_strokes')"
            )
        conn.close()
        listing = {item["name"]: item for item in self.client.get("/api/backups").get_json()["backups"]}
        self.assertEqual(listing[legacy_path.name]["kind"], "legacy")
        self.assertEqual(listing[good["name"]]["kind"], "archive")
        res = self.client.post(f"/api/backups/{legacy_path.name}/restore")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["auto_backup"]["name"].startswith("kai-backup-"))
        self.assertFalse(body["media_restored"])
        self.assertEqual(body["media_files"], 0)
        settings = self.client.get("/api/settings").get_json()
        self.assertEqual(settings["theme"], "rose")
        self.assertEqual(settings["font"], "georgia")
        self.assertEqual(settings["hotkey_word"], "r")
        self.assertEqual(settings["hotkey_sentence"], "t")
        self.assertEqual(settings["hotkey_undo_rating"], "ctrl+z")
        self.assertEqual(settings["hotkey_hint"], "h")
        self.assertEqual(settings["hotkey_undo_stroke"], "z")
        self.assertEqual(settings["hotkey_clear_strokes"], "delete")
        self.assertEqual(settings["hotkey_replay_strokes"], "p")
        self.assertEqual(settings["brush_size"], 100)
        self.assertEqual(settings["brush_opacity"], 100)
        self.assertEqual(settings["new_limit"], 0)
        self.assertEqual(settings["review_limit"], 0)
        self.assertEqual(settings["leech_threshold"], 8)
        self.assertEqual(self.client.get("/api/decks").get_json()["decks"][0]["slug"], "hskstory-hsk1")
        self.assertEqual(self.client.get("/api/overview").get_json()["total_cards"], 300)

    def test_backup_zip_holds_imported_deck_media_and_restores_it(self):
        names = ["Hanzi", "Pinyin", "Russian", "Audio", "Example Audio"]
        blob = make_apkg(
            [{"names": names, "fields": ["你好", "nǐ hǎo", "привет", "[sound:w1.mp3]", "[sound:e1.mp3]"]}],
            media={"w1.mp3": b"ID3word", "e1.mp3": b"ID3example"},
            deck_name="Медиа-колода",
        )
        res = self._import_file(blob, "media.apkg")
        self.assertEqual(res.status_code, 201)
        deck_id = res.get_json()["deck"]["id"]
        deck_media = DECKS_AUDIO_DIR / str(deck_id)
        self.assertEqual(sorted(p.name for p in deck_media.iterdir()), ["e-001.mp3", "w-001.mp3"])

        backup = self.client.post("/api/backups").get_json()["backup"]
        backups_dir = Path(self.app.config["BACKUP_DIR"])
        backup_path = backups_dir / backup["name"]
        self.assertRegex(backup["name"], r"^kai-backup-\d{8}-\d{6}\.zip$")
        manifest, db_path = unpack_backup_zip(backup_path, Path(self._tmp.name))
        self.assertEqual(manifest["media"]["count"], 2)
        self.assertGreater(manifest["media"]["size"], 0)
        entries = {item["path"]: item for item in manifest["media"]["files"]}
        expected = {
            f"media/decks/{deck_id}/w-001.mp3": b"ID3word",
            f"media/decks/{deck_id}/e-001.mp3": b"ID3example",
        }
        self.assertEqual(set(entries), set(expected))
        with zipfile.ZipFile(backup_path) as zf:
            self.assertIsNone(zf.testzip())
            for arcname, payload in expected.items():
                self.assertEqual(zf.read(arcname), payload)
                self.assertEqual(entries[arcname]["size"], len(payload))
                self.assertEqual(entries[arcname]["sha256"], sha256_bytes(payload))
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM cards WHERE deck_id = ?", (deck_id,)).fetchone()[0],
                1,
            )
        finally:
            conn.close()

        # Delete the imported deck (its media folder disappears), leave stale
        # audio around and change a setting, then restore the archive.
        self.assertEqual(self.client.delete(f"/api/decks/{deck_id}").status_code, 200)
        self.assertFalse(deck_media.exists())
        self.assertEqual(self.client.put("/api/settings", json={"theme": "teal"}).status_code, 200)
        deck_media.mkdir(parents=True, exist_ok=True)
        (deck_media / "stale.mp3").write_bytes(b"stale")
        stray = DECKS_AUDIO_DIR / "999999"
        stray.mkdir(parents=True, exist_ok=True)
        (stray / "old.mp3").write_bytes(b"old")
        self.app.config["AUDIO_FILE_CACHE"]["cached.mp3"] = "cached"
        try:
            restored = self.client.post(f"/api/backups/{backup['name']}/restore")
            self.assertEqual(restored.status_code, 200)
            body = restored.get_json()
            self.assertTrue(body["media_restored"])
            self.assertEqual(body["media_files"], 2)
            self.assertEqual(self.app.config["AUDIO_FILE_CACHE"], {})
            self.assertEqual(self.client.get("/api/settings").get_json()["theme"], "violet")
            self.assertEqual(sorted(p.name for p in deck_media.iterdir()), ["e-001.mp3", "w-001.mp3"])
            self.assertEqual((deck_media / "w-001.mp3").read_bytes(), b"ID3word")
            self.assertEqual((deck_media / "e-001.mp3").read_bytes(), b"ID3example")
            self.assertFalse(stray.exists())
            decks = {d["id"]: d for d in self.client.get("/api/decks").get_json()["decks"]}
            self.assertIn(deck_id, decks)
            self.assertEqual(decks[deck_id]["title"], "Медиа-колода")
            self.assertEqual(decks[deck_id]["cards_count"], 1)
            card = self._cards(deck_id=deck_id)[0]
            self.assertEqual(card["audio"], f"/static/audio/decks/{deck_id}/w-001.mp3")
            self.assertEqual(self._static_file(card["audio"]).read_bytes(), b"ID3word")
            self.assertEqual([p.name for p in AUDIO_DIR.glob(".kai-restore*")], [])
        finally:
            self._deck_dirs.append(deck_id)
            shutil.rmtree(stray, ignore_errors=True)

    def test_backup_restore_rolls_back_media_when_database_fails(self):
        names = ["Hanzi", "Pinyin", "Russian", "Audio"]
        blob = make_apkg(
            [{"names": names, "fields": ["水", "shuǐ", "вода", "[sound:w.mp3]"]}],
            media={"w.mp3": b"ID3keep"},
            deck_name="Откат",
        )
        res = self._import_file(blob, "rollback.apkg")
        self.assertEqual(res.status_code, 201)
        deck_id = res.get_json()["deck"]["id"]
        media_root = DECKS_AUDIO_DIR / str(deck_id)
        backup_dir = Path(self._tmp.name) / "rollback-backups"
        conn = sqlite3.connect(self.db_path)
        try:
            backup = backup_service.create_backup(conn, backup_dir, DECKS_AUDIO_DIR)
            manifest, _db = unpack_backup_zip(backup_dir / backup["name"], Path(self._tmp.name))
            self.assertEqual(manifest["media"]["count"], 1)
            (media_root / "w-001.mp3").write_bytes(b"changed")
            (media_root / "new.mp3").write_bytes(b"new")
            with mock.patch.object(
                backup_service,
                "restore_database_backup",
                side_effect=sqlite3.OperationalError("disk I/O error"),
            ):
                with self.assertRaises(sqlite3.OperationalError):
                    backup_service.restore_backup(conn, backup_dir / backup["name"], DECKS_AUDIO_DIR)
            self.assertEqual((media_root / "w-001.mp3").read_bytes(), b"changed")
            self.assertEqual((media_root / "new.mp3").read_bytes(), b"new")
            self.assertEqual([p.name for p in AUDIO_DIR.glob(".kai-restore*")], [])
        finally:
            conn.close()

    def test_cards_csv_export_content_and_progress_columns(self):
        self.assertEqual(self.client.put("/api/settings", json={"leech_threshold": 3}).status_code, 200)
        cards = self._cards()
        c1, c2 = cards[0], cards[1]
        self._set_progress(
            c1["id"], "writing", state="review", due_at=self._local_ms(2026, 12, 31, 9, 5),
            interval_days=12.5, ease=2.36, reps=7, lapses=3, remaining_steps=0, suspended=1,
        )
        self._set_progress(
            c1["id"], "anki", state="learning", due_at=self._local_ms(2026, 12, 26, 14, 0),
            interval_days=0.0, ease=2.5, reps=1, lapses=0, remaining_steps=1, suspended=0,
        )
        self._set_progress(
            c2["id"], "writing", state="relearning", due_at=self._local_ms(2026, 12, 27, 8, 30),
            interval_days=1.0, ease=2.3, reps=4, lapses=2, remaining_steps=1, suspended=0,
        )

        raw, rows, headers = self._csv_rows("/api/export/cards.csv?deck_id=1")
        self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertRegex(
            headers["Content-Disposition"],
            r'^attachment; filename="kai-cards-deck-1-\d{8}-\d{6}\.csv"$',
        )
        self.assertEqual(rows[0], list(app_module.CSV_HEADERS))
        self.assertEqual(len(rows[0]), 24)
        self.assertEqual(
            rows[0][:8],
            ["Колода", "№", "Слово", "Иероглифы", "Пиньинь", "Пример", "Пример (пиньинь)", "Пример (перевод)"],
        )
        self.assertEqual(len(rows), 301)
        self.assertTrue(all(len(row) == 24 for row in rows))
        self.assertEqual(
            rows[1],
            [
                "HSK 1 · HSKStory", "1", "один (число 1)", "一", "yī",
                "我买了一个苹果。", "wǒ mǎi le yí ge píng guǒ.", "Я купил одно яблоко.",
                "Повторение", "2026-12-31 09:05", "12.5", "2.36", "7", "3", "да", "да",
                "Изучается", "2026-12-26 14:00", "0", "2.5", "1", "0", "нет", "нет",
            ],
        )
        self.assertEqual(
            rows[2][8:16],
            ["Повторное изучение", "2026-12-27 08:30", "1", "2.3", "4", "2", "нет", "нет"],
        )
        self.assertEqual(
            rows[2][16:24], ["Новая", "", "0", "2.5", "0", "0", "нет", "нет"]
        )
        self.assertEqual(rows[-1][1:5], ["300", "куриное яйцо", "鸡蛋", "jī dàn"])

        raw_all, rows_all, headers_all = self._csv_rows("/api/export/cards.csv")
        self.assertRegex(
            headers_all["Content-Disposition"],
            r'^attachment; filename="kai-cards-all-\d{8}-\d{6}\.csv"$',
        )
        self.assertEqual(len(rows_all), BUNDLED_TOTAL + 1)
        self.assertTrue(all(len(row) == 24 for row in rows_all))
        data = rows_all[1:]
        counts: dict[str, int] = {}
        for row in data:
            counts[row[0]] = counts.get(row[0], 0) + 1
        self.assertEqual(counts, {title: count for _, title, count in BUNDLED_DECKS})
        self.assertEqual(data[0][:3], ["HSK 1 · HSKStory", "1", "один (число 1)"])
        self.assertEqual(data[300][:3], ["HSK 2 · HSKStory", "1", "момент"])
        self.assertEqual(data[497][:2], ["HSK 3 · HSKStory", "1"])
        self.assertTrue(data[497][2].strip())
        self.assertEqual(data[-1][:3], ["HSK 7–9 · HSKStory", "5562", "черепаха"])

        # Delimiters and quotes inside prompts survive CSV quoting.
        created = self.client.post("/api/cards", json={"ru": 'тест; "кавычки"', "hanzi": "好", "pinyin": "hao3"})
        self.assertEqual(created.status_code, 201)
        _, rows_q, _ = self._csv_rows("/api/export/cards.csv?deck_id=1")
        self.assertEqual(len(rows_q), 302)
        self.assertEqual(rows_q[-1][2], 'тест; "кавычки"')

        for bad in ("999", "abc"):
            res = self.client.get(f"/api/export/cards.csv?deck_id={bad}")
            self.assertEqual(res.status_code, 404)
            self.assertEqual(res.get_json()["error"], "Колода не найдена.")

    def test_saved_exports_create_list_download_delete(self):
        exports_dir = Path(self.app.config["EXPORT_DIR"])
        self.assertEqual(self.client.get("/api/exports").get_json(), {"exports": [], "dir": str(exports_dir)})
        created = self.client.post("/api/exports/cards", json={"deck_id": 2})
        self.assertEqual(created.status_code, 201)
        body = created.get_json()
        entry = body["export"]
        self.assertRegex(entry["name"], r"^kai-cards-deck-2-\d{8}-\d{6}\.csv$")
        self.assertEqual(entry["deck_id"], 2)
        self.assertEqual(entry["deck_title"], "HSK 2 · HSKStory")
        self.assertEqual(entry["rows"], 197)
        self.assertEqual(entry["download_url"], f"/api/exports/{entry['name']}/download")
        self.assertEqual(
            body["exports"],
            [{"name": entry["name"], "size": entry["size"], "created_at": entry["created_at"]}],
        )
        self.assertEqual(body["dir"], str(exports_dir))
        path = exports_dir / entry["name"]
        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_size, entry["size"])
        direct = self.client.get("/api/export/cards.csv?deck_id=2")
        direct_raw = direct.data
        direct.close()
        self.assertEqual(path.read_bytes(), direct_raw)

        all_res = self.client.post("/api/exports/cards", json={})
        self.assertEqual(all_res.status_code, 201)
        all_entry = all_res.get_json()["export"]
        self.assertRegex(all_entry["name"], r"^kai-cards-all-\d{8}-\d{6}\.csv$")
        self.assertEqual(
            (all_entry["deck_id"], all_entry["deck_title"], all_entry["rows"]),
            (None, "Все колоды", BUNDLED_TOTAL),
        )
        self.assertEqual(len(self.client.get("/api/exports").get_json()["exports"]), 2)

        download = self.client.get(entry["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.mimetype, "text/csv")
        disposition = download.headers.get("Content-Disposition", "")
        self.assertIn("attachment", disposition)
        self.assertIn(entry["name"], disposition)
        self.assertEqual(download.data, path.read_bytes())
        download.close()

        for invalid in ({"deck_id": 999}, {"deck_id": "abc"}, {"deck_id": True}, {"deck_id": []}):
            res = self.client.post("/api/exports/cards", json=invalid)
            self.assertEqual(res.status_code, 404, invalid)
            self.assertEqual(res.get_json()["error"], "Колода не найдена.")
        for bad in ("app.db", "kai-cards-deck-2.csv", "missing.db"):
            self.assertEqual(self.client.get(f"/api/exports/{bad}/download").status_code, 404, bad)
            self.assertEqual(self.client.delete(f"/api/exports/{bad}").status_code, 404, bad)

        deleted = self.client.delete(f"/api/exports/{entry['name']}")
        self.assertEqual(deleted.status_code, 200)
        deleted_body = deleted.get_json()
        self.assertTrue(deleted_body["deleted"])
        self.assertEqual([item["name"] for item in deleted_body["exports"]], [all_entry["name"]])
        self.assertEqual(deleted_body["dir"], str(exports_dir))
        self.assertFalse(path.exists())
        self.assertEqual(self.client.delete(f"/api/exports/{entry['name']}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
