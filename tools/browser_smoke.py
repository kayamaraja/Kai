"""End-to-end browser smoke test for Kai (optional dev tool).

Drives the real UI in headless Microsoft Edge through Playwright:
  * Obsidian-style dark theme, Bahnschrift default font, 6 accent theme colours,
    minimal sidebar,
  * home flow: Anki/Quizlet or Writing -> deck / import (2 steps, no mode
    choice), with 7 bundled HSKStory decks (HSK 1 – HSK 7–9) and digit hotkeys 1..9,
    Esc/back navigation,
  * Anki/Quizlet training: Chinese hanzi front with a padlock toggle (hanzi
    composition clicks blocked until unlocked), compact pinyin input, reveal
    (button with a plain Space/Enter helper / Enter / Space in or outside the
    input), spaces never enter the pinyin fields so Space stays a reveal key,
    pinyin verdict, side-by-side comparison of the typed answer and the correct
    reading on the back (empty input shows «не введён»), continuous pinyin input
    without spaces, Russian translation on the back, two-column answer/context
    layout with the rating row underneath (single column on narrow screens),
    clickable hanzi, context sentence whose characters open the meaning of their
    word in the sentence plus the character's own composition (and a link to
    the whole-word composition), including dictionary words that are not deck
    prompts (后边 in «我家在学校后边。»), translation and example audio (playbackRate),
    word audio, Q/E ratings, components modal with drill-down and back,
  * Writing training: drawing with mouse and touch, the "Подсказка" hint action
    (fetched on demand, exactly one next stroke per click, no auto-play timer,
    button inactive after the last stroke, layers cleared after checking),
    continuous live pinyin tones with spaces blocked, the Check button enabled
    even with an empty pinyin field, no separate reveal button, Space reveals
    the answer, strict checking, Q/E ratings, stroke orders and the balanced
    answer panel (identity + verdicts beside the stroke-order card, full-width
    context and ratings, stacked on mobile), context sentence, audio,
    fullscreen drawing field (button toggles, Escape leaves on desktop, word
    prompt shown only in fullscreen; the cells fill the viewport as a grid and
    can be pinned to an exact size in Settings), drawing zoom moved to Settings
    («Письмо», 100–300%), ten brushes picked from a font-style <select>
    (the default pressure-sensitive pen on vendored perfect-freehand plus nine
    Krita 4 dab brushes), a per-brush thickness scale 20–400% where 100 % is
    each brush's tuned standard size, opacity 1–100%, four base brush colours
    plus a free colour palette with a live brush preview,
  * auto-pronounce setting (off by default): revealing the answer plays the
    word once immediately, the next card's front stays silent,
  * rating undo: Ctrl+Z (plus the legacy plain Z only while rating undo keeps
    its default and plain Z is unassigned; by default plain Z belongs to
    Writing stroke undo), the always-visible «Отменить оценку» button with
    Ctrl+Z in the train bar (disabled while there is nothing to undo), plus the
    «Отменить последнюю оценку» Ctrl+Z button on the summary screens,
  * icon-only audio buttons (speaker icon + keycap, no text) with configurable
    word / sentence hotkeys (defaults R and T) replayed on the revealed card
    (sentence at the saved example_rate), and an icon-only zhonga.ru button,
  * Writing hotkeys for hint (H), undo of the last drawn stroke (Z, outside
    the pinyin field; inside the pinyin field Z is a pinyin letter and
    Backspace edits text), clear all cells (Delete) and replay stroke order
    (P), each shown as a keycap on its button,
  * context translation spoiler setting: hidden until clicked in Anki and
    Writing, toggles back, auto-saved,
  * plain Writing reveal has no verdict row and no «Ответ показан» label,
  * Writing random card order: successive fresh sessions start with different
    cards, not the deck order,
  * tab switching keeps the running session: leaving and returning to
    «Тренировка» restores the same card, phase, typed pinyin, strokes and hint;
    only explicitly opening another variant/deck starts a new session,
  * settings: auto-save on every change (no manual Save button), immediate
    theme/font application, theme colour, sentence speed, font switching
    (Georgia), spoiler switch, nine hotkey fields for every training button
    action (Снова, Хорошо, Прослушать слово, Прослушать предложение, Отменить
    оценку, Подсказка Writing, Отменить последний штрих Writing, Очистить все
    клетки Writing, Повторить порядок черт Writing) with duplicate validation,
    named keys, modifiers and key capture, card order, defaults that save
    themselves, limits validation,
  * help modal with all reference sections,
  * Android profile (--focus android): data-platform android, fixed bottom
    bar with six icon-only tabs (house, sword, card, deck stack, bar chart,
    gear) plus a help icon and no top panel on any width (also on narrow
    desktop windows), hidden keycaps and hotkey fields, Android help overrides,
    disabled keydown shortcuts, touch drawing, fullscreen button, delta update
    panel with partial download size,
  * desktop sidebar keeps captions and gets the new icons; Windows update
    scripts clean stale staging/rollback copies and prune removed release files
    by manifest (covered by unit tests in tests/test_updater.py),
  * cards page: deck selector (including «Все колоды» with its deck column),
    meta line with only the right-aligned counter (no duplicate deck title or
    built-in badge),
    multi-token search with quoted phrases, ё/е folding, pinyin digits/tones and
    <mark>/is-hit highlighting, status filter, clear button, / and Ctrl+F focus,
    Esc clear/reset, toolbar and column-header sorting, badge tooltips, speaker,
    clickable hanzi, CRUD, two independent status columns (Writing / Anki/Quizlet)
    and separate "Сбросить Writing" / "Сбросить Anki" resets with confirmation,
  * decks page: 7 bundled deck cards with per-mode stats, details modal with
    per-mode facts, .apkg import via the page and via the home hotkey (with media
    on disk and imported-deck training), deletion of imported decks from the list,
    from the details modal and from the home deck step (confirmation / cancel),
  * added bundled decks: HSK 2 Cards selector/list/audio, home hotkey training in
    Anki/Quizlet with the bundled recordings and Russian translations,
  * persistence across a server restart, reverse order and a word without
    recordings.

Requires: pip install playwright (uses the installed msedge.exe, no download).

Run:  .venv\\Scripts\\python.exe -X utf8 tools\\browser_smoke.py
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PY = sys.executable
PORT = 8793
BASE = f"http://127.0.0.1:{PORT}"
DB = ROOT / "data" / "tmp" / "ui_smoke.db"
BACKUP_DIR = DB.parent / "backups"
BACKUP_CHECK_DB = DB.parent / "ui_smoke_backup_check.db"
EXPORT_DIR = DB.parent / "exports"
SERVER_LOG = ROOT / "data" / "smoke_server.log"
TMP_DIR = ROOT / "data" / "tmp"
DECKS_AUDIO_DIR = ROOT / "static" / "audio" / "decks"
SOURCE_DIR = Path(os.environ.get("KAI_SOURCE_DIR") or (ROOT / "source"))
SOURCE_APKG = SOURCE_DIR / "hskstory-hsk1-anki-v11.apkg"
IMPORTED_TITLE = "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory"
BUNDLED_DECKS = [
    (1, "hskstory-hsk1", "HSK 1 · HSKStory", 300),
    (2, "hskstory-hsk2", "HSK 2 · HSKStory", 197),
    (3, "hskstory-hsk3", "HSK 3 · HSKStory", 493),
    (4, "hskstory-hsk4", "HSK 4 · HSKStory", 990),
    (5, "hskstory-hsk5", "HSK 5 · HSKStory", 1579),
    (6, "hskstory-hsk6", "HSK 6 · HSKStory", 1777),
    (7, "hskstory-hsk7-9", "HSK 7–9 · HSKStory", 5562),
]
BUNDLED_COUNT = len(BUNDLED_DECKS)
BUNDLED_TOTAL = sum(deck[3] for deck in BUNDLED_DECKS)
BUNDLED_FULL_TITLES = {
    1: "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory",
    2: "HSK 3.0 (2026) – HSK 2 Vocabulary · HSKStory",
    3: "HSK 3.0 (2026) – HSK 3 Vocabulary · HSKStory",
    4: "HSK 3.0 (2026) – HSK 4 Vocabulary · HSKStory",
    5: "HSK 3.0 (2026) – HSK 5 Vocabulary · HSKStory",
    6: "HSK 3.0 (2026) – HSK 6 Vocabulary · HSKStory",
    7: "HSK 3.0 (2026) – HSK 7–9 Advanced Vocabulary · HSKStory",
}
SAMPLE_DECK_ID = 2
BUNDLED_SOURCES = {
    1: "hskstory-hsk1-anki-v11.apkg",
    2: "hskstory-hsk2-anki-v10.apkg",
    3: "hskstory-hsk3-anki-v9.apkg",
    4: "hskstory-hsk4-anki-v10.apkg",
    5: "hskstory-hsk5-anki-v8.apkg",
    6: "hskstory-hsk6-anki-v9.apkg",
    7: "hskstory-hsk7-9-anki-v8.apkg",
}


def cards_deck_options(hsk1_count=300):
    """Expected <option> list of the Cards deck selector (bundled decks only)."""
    total = BUNDLED_TOTAL - 300 + hsk1_count
    total_text = f"{total:,}".replace(",", " ")
    return [
        {"v": "all", "t": f"Все колоды · {total_text}"},
        *[
            {"v": str(deck_id), "t": f"{title} · {count if deck_id != 1 else hsk1_count}"}
            for deck_id, _slug, title, count in BUNDLED_DECKS
        ],
    ]


def cards_deck_option_texts(hsk1_count=300):
    return [option["t"] for option in cards_deck_options(hsk1_count)]


os.environ["TEMP"] = str(TMP_DIR)
os.environ["TMP"] = str(TMP_DIR)
TMP_DIR.mkdir(parents=True, exist_ok=True)

FONT_KEYS = [
    "bahnschrift", "segoe", "calibri", "candara", "corbel", "franklin", "trebuchet",
    "verdana", "tahoma", "arial", "georgia", "palatino", "consolas", "lucida",
]
HELP_TITLES = [
    "Главная", "Anki/Quizlet", "Writing", "Контекст", "Состав иероглифа", "Пиньинь",
    "Оценки", "Статистика", "Колоды и импорт", "Карточки", "Распознавание", "Настройки",
    "Обновления", "Данные",
]
CSV_HEADERS = [
    "Колода", "№", "Слово", "Иероглифы", "Пиньинь", "Пример", "Пример (пиньинь)", "Пример (перевод)",
    "Writing: статус", "Writing: срок", "Writing: интервал (дни)", "Writing: лёгкость",
    "Writing: повторов", "Writing: срывов", "Writing: отложена", "Writing: трудная",
    "Anki/Quizlet: статус", "Anki/Quizlet: срок", "Anki/Quizlet: интервал (дни)", "Anki/Quizlet: лёгкость",
    "Anki/Quizlet: повторов", "Anki/Quizlet: срывов", "Anki/Quizlet: отложена", "Anki/Quizlet: трудная",
]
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

UPDATE_FEED_DIR = TMP_DIR / "ui_update_feed"
UPDATE_FEED_FILE = UPDATE_FEED_DIR / "release.json"
UPDATE_FEED_VERSION = "9.9.9"
UPDATE_FEED_RELEASE_URL = f"https://github.com/kayamaraja/Kai/releases/tag/v{UPDATE_FEED_VERSION}"
UPDATE_FEED_ASSET_NAME = f"Kai-{UPDATE_FEED_VERSION}-win64.zip"


def update_feed_payload(version=UPDATE_FEED_VERSION, with_asset=True):
    payload = {
        "tag_name": "v" + version,
        "name": "Kai " + version,
        "html_url": f"https://github.com/kayamaraja/Kai/releases/tag/v{version}",
        "published_at": "2026-12-29T10:00:00Z",
        "body": "Smoke test update fixture",
        "assets": [],
    }
    if with_asset:
        asset_name = f"Kai-{version}-win64.zip"
        payload["assets"].append({
            "name": asset_name,
            "size": 12345678,
            "browser_download_url": (
                f"https://github.com/kayamaraja/Kai/releases/download/v{version}/{asset_name}"
            ),
            "digest": "sha256:" + "a" * 64,
        })
    return payload


def write_update_feed(raw=None, payload=None) -> None:
    UPDATE_FEED_DIR.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        UPDATE_FEED_FILE.write_text(raw, encoding="utf-8")
    else:
        UPDATE_FEED_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def reset_update_feed() -> None:
    write_update_feed(payload=update_feed_payload())


def prepare_update_feed(platform: str = "windows") -> None:
    """Local file:// release feed so the update panel never touches the network in smoke tests."""
    reset_update_feed()
    os.environ["KAI_UPDATE_FEED_URL"] = UPDATE_FEED_FILE.resolve().as_uri()
    os.environ["KAI_PLATFORM"] = platform
    os.environ.pop("KAI_UPDATE_CAN_INSTALL", None)


ANDROID_FEED_DIR = TMP_DIR / "ui_update_feed_android"
ANDROID_BASE_APK = TMP_DIR / "ui_android_base.apk"


def prepare_android_fixture() -> dict:
    """Local Android release feed with a full APK and a delta patch from 1.4.3."""
    ANDROID_FEED_DIR.mkdir(parents=True, exist_ok=True)
    ANDROID_BASE_APK.write_bytes(b"Kai-Android-installed-APK-fixture\n" * 400)
    apk_name = f"Kai-{UPDATE_FEED_VERSION}-android.apk"
    patch_name = f"Kai-{UPDATE_FEED_VERSION}-from-1.4.3-android.patch"
    payload = update_feed_payload(with_asset=False)
    payload["assets"] = [
        {
            "name": apk_name,
            "size": 25_000_000,
            "browser_download_url": f"https://github.com/kayamaraja/Kai/releases/download/v{UPDATE_FEED_VERSION}/{apk_name}",
            "digest": "sha256:" + "b" * 64,
        },
        {
            "name": patch_name,
            "size": 1_200_000,
            "browser_download_url": f"https://github.com/kayamaraja/Kai/releases/download/v{UPDATE_FEED_VERSION}/{patch_name}",
            "digest": "sha256:" + "c" * 64,
        },
    ]
    feed = ANDROID_FEED_DIR / "release.json"
    feed.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return {
        "KAI_UPDATE_FEED_URL": feed.resolve().as_uri(),
        "KAI_ANDROID_APK_PATH": str(ANDROID_BASE_APK),
        "KAI_PLATFORM": "android",
    }


def check_update_panel_states(page, tag: str) -> None:
    """Error, retry and up-to-date states of the update panel via the local feed."""
    bad = page.evaluate(
        """async () => {
            const res = await fetch('/api/settings', {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({auto_update: 'yes'}),
            });
            return {status: res.status, data: await res.json()};
        }"""
    )
    check(
        bad["status"] == 400
        and bad["data"].get("error") == "Настройка автообновления принимает только значение «включено» или «выключено».",
        f"{tag}: non-boolean auto_update value is rejected and not saved",
        bad,
    )
    status = api("/api/update/status")
    check(
        status.get("platform") == "windows"
        and status.get("can_install") is False
        and status.get("current_version") == "1.4.3"
        and status.get("state") == "available"
        and "auto_blocked" in status,
        f"{tag}: source-mode update status reports Windows, version 1.4.3, no in-app install",
        status,
    )

    # Broken feed -> readable error state with a retry button and enabled check button.
    write_update_feed(raw="{not valid json")
    page.click("#update-check-btn")
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('Не удалось проверить обновления')",
        timeout=15000,
    )
    check(
        norm(text(page, "#update-status")) == "Не удалось проверить обновления."
        and norm(text(page, "#update-message")) == "GitHub вернул некорректный ответ."
        and page.locator("#update-message.is-error").count() == 1
        and page.locator('#update-actions [data-update-action="check"]').count() == 1
        and page.locator('#update-actions [data-update-action="download"]').count() == 0
        and not page.locator("#update-check-btn").is_disabled(),
        f"{tag}: broken release feed shows the error state and a retry button",
        (norm(text(page, "#update-status")), norm(text(page, "#update-message"))),
    )

    # Restored feed + retry button -> available again.
    reset_update_feed()
    page.click('#update-actions [data-update-action="check"]')
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('Доступна новая версия Kai 9.9.9')",
        timeout=15000,
    )
    check(
        norm(text(page, "#update-status")) == "Доступна новая версия Kai 9.9.9 · 2026-12-29."
        and "Автоматическая установка доступна в приложении" in norm(text(page, "#update-message"))
        and page.locator("#update-message.is-error").count() == 0,
        f"{tag}: retry after an error checks the feed again and clears the error",
        (norm(text(page, "#update-status")), norm(text(page, "#update-message"))),
    )

    # Release equal to the current version -> up-to-date state without action buttons.
    write_update_feed(payload=update_feed_payload(version="1.4.3", with_asset=False))
    page.click("#update-check-btn")
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('У вас последняя версия Kai')",
        timeout=15000,
    )
    check(
        norm(text(page, "#update-status")) == "У вас последняя версия Kai (1.4.3)."
        and page.locator("#update-actions").inner_text().strip() == ""
        and page.locator("#update-message").is_hidden()
        and page.locator("#update-progress").is_hidden(),
        f"{tag}: release equal to the current version reports up-to-date without actions",
        norm(text(page, "#update-status")),
    )
    reset_update_feed()


def settings_with(**overrides):
    merged = dict(DEFAULT_SETTINGS)
    merged.update(overrides)
    return merged


def mode_stats(new_count=0, learning_count=0, review_count=0, due_count=0, suspended_count=0):
    return {
        "new_count": new_count,
        "learning_count": learning_count,
        "review_count": review_count,
        "due_count": due_count,
        "suspended_count": suspended_count,
    }


THEMES = ["violet", "blue", "teal", "green", "rose", "amber"]
THEME_LABELS = ["Фиолетовый", "Синий", "Бирюзовый", "Зелёный", "Розовый", "Янтарный"]
RATES = ["0.5", "0.75", "1"]
RATE_LABELS = ["0,5× — медленно", "0,75× — спокойно", "1× — обычная"]


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------- server
def start_server(platform: str = "windows", extra_env: dict | None = None) -> subprocess.Popen:
    prepare_update_feed(platform)
    if extra_env:
        os.environ.update(extra_env)
    logf = open(SERVER_LOG, "ab")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            [PY, "-X", "utf8", "-m", "kai.app", "--port", str(PORT), "--db", str(DB)],
            cwd=str(ROOT),
            stdout=logf,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    finally:
        logf.close()
        if extra_env:
            for key in extra_env:
                os.environ.pop(key, None)
    deadline = time.time() + 25
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("server exited early, see " + str(SERVER_LOG))
        try:
            with urllib.request.urlopen(BASE + "/api/overview", timeout=2) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("server did not start in time")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    time.sleep(0.4)


def api_raw(path: str, method: str = "GET", body=None):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = raw
            return r.status, payload
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw
        return exc.code, payload


def api_error_status(path: str, method: str = "GET", body=None):
    status, payload = api_raw(path, method, body)
    return status if status >= 400 else None


def api_error(path: str, method: str = "GET", body=None):
    status, payload = api_raw(path, method, body)
    return (status, payload) if status >= 400 else (None, payload)


def api(path: str, method: str = "GET", body=None):
    status, payload = api_raw(path, method, body)
    if status >= 400:
        raise urllib.error.HTTPError(BASE + path, status, str(payload), None, None)
    return payload


def wait_settings(expected, timeout=5.0):
    """Poll /api/settings until it equals expected (auto-save is asynchronous)."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = api("/api/settings")
        except Exception as err:  # pragma: no cover - only surfaces in failure detail
            last = {"error": str(err)}
        if last == expected:
            return last
        time.sleep(0.05)
    return last


def http_download(path: str):
    """GET a binary/file response and return (status, bytes, content type, disposition)."""
    with urllib.request.urlopen(BASE + path, timeout=20) as resp:
        return (
            resp.status,
            resp.read(),
            resp.headers.get("Content-Type", ""),
            resp.headers.get("Content-Disposition", ""),
        )


def sqlite_ro(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def parse_cards_csv(raw: bytes):
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))


def fmt_spaces(value) -> str:
    return f"{int(value):,}".replace(",", " ")


def db_query(sql: str, params=()):
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def db_exec(sql: str, params=()):
    conn = sqlite3.connect(DB)
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def set_progress(card_id: int, mode: str, **fields) -> None:
    cols = ", ".join(f"{key} = ?" for key in fields)
    db_exec(
        f"UPDATE progress SET {cols} WHERE card_id = ? AND mode = ?",
        (*fields.values(), card_id, mode),
    )


def freeze_kai_clock(page) -> None:
    page.evaluate("() => window.__kaiClock.freeze()")


def advance_kai_clock(page, ms: int) -> None:
    page.evaluate("(ms) => window.__kaiClock.advance(ms)", ms)


def extend_learning_deadlines(deck_id: int, minutes: int = 30) -> None:
    """Push learning/relearning deadlines into the future on the test DB.

    The smoke run can outlast Anki's 1- and 10-minute learning steps; without
    this, learning cards would become due mid-run and change training queues
    and deck counters depending on how long the browser test took.
    """
    future_ms = int(time.time() * 1000) + minutes * 60 * 1000
    db_exec(
        "UPDATE progress SET due_at = ? WHERE state IN ('learning', 'relearning') "
        "AND card_id IN (SELECT id FROM cards WHERE deck_id = ?)",
        (future_ms, deck_id),
    )


CHECK_TOTAL = 0


def check(cond: bool, msg: str, detail="") -> None:
    global CHECK_TOTAL
    if not cond:
        raise AssertionError(msg + ((" :: " + str(detail)) if detail != "" else ""))
    CHECK_TOTAL += 1
    log("  ok  " + msg)


# ------------------------------------------------------------------ geometry
def medians_to_strokes(medians):
    """Hanzi Writer medians (y-up 1024) -> Kai grid (0..256, y down)."""
    return [[[x * 0.25, 256.0 - y * 0.25] for x, y in stroke] for stroke in medians]


def sample_stroke(points, step=7.0):
    if len(points) == 1:
        return [points[0], [points[0][0] + 1.5, points[0][1] + 1.5]]
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist = (dx * dx + dy * dy) ** 0.5
        n = max(1, int(dist / step + 0.999))
        for i in range(1, n + 1):
            out.append([a[0] + dx * i / n, a[1] + dy * i / n])
    return out


def get_medians(page, ch):
    return page.evaluate(
        """async (ch) => {
            const res = await fetch('/api/hanzi-data/' + encodeURIComponent(ch));
            if (!res.ok) throw new Error('no hanzi data for ' + ch + ': ' + res.status);
            return (await res.json()).medians;
        }""",
        ch,
    )


def canvas_box(page, cell_idx):
    canvas = page.locator(f'.cell-box[data-cell="{cell_idx}"] canvas.cell-canvas')
    canvas.scroll_into_view_if_needed()
    page.wait_for_timeout(60)
    box = canvas.bounding_box()
    check(bool(box), f"cell {cell_idx} canvas has a bounding box", box)
    return box


def to_screen(box, p):
    gx = max(0.0, min(256.0, p[0]))
    gy = max(0.0, min(256.0, p[1]))
    return (box["x"] + gx / 256.0 * box["width"], box["y"] + gy / 256.0 * box["height"])


def draw_with_mouse(page, cell_idx, strokes):
    box = canvas_box(page, cell_idx)
    for stroke in strokes:
        pts = sample_stroke(stroke)
        x, y = to_screen(box, pts[0])
        page.mouse.move(x, y)
        page.mouse.down()
        for p in pts[1:]:
            page.mouse.move(*to_screen(box, p), steps=2)
        page.mouse.up()
        page.wait_for_timeout(30)
    page.wait_for_timeout(80)


def draw_with_touch(page, cell_idx, strokes):
    box = canvas_box(page, cell_idx)
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
        for stroke in strokes:
            pts = sample_stroke(stroke)
            x, y = to_screen(box, pts[0])
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y, "id": 1}]})
            for p in pts[1:]:
                sx, sy = to_screen(box, p)
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": sx, "y": sy, "id": 1}]})
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            page.wait_for_timeout(40)
    finally:
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
        cdp.detach()
    page.wait_for_timeout(120)


def draw_char(page, cell_idx, ch, touch=False):
    medians = get_medians(page, ch)
    strokes = medians_to_strokes(medians)
    if touch:
        draw_with_touch(page, cell_idx, strokes)
    else:
        draw_with_mouse(page, cell_idx, strokes)
    return strokes


def reveal_writing(page):
    """Reveal the Writing answer with Space (the visible reveal button was removed)."""
    page.locator(".prompt-text").click()
    page.keyboard.press("Space")


# ------------------------------------------------------------------- waiting
def wait_text(page, selector, text, timeout=15000):
    page.wait_for_function(
        "([sel, text]) => { const el = document.querySelector(sel); return !!el && el.textContent.includes(text); }",
        arg=[selector, text],
        timeout=15000 if timeout == 15000 else timeout,
    )


def wait_exact(page, selector, text, timeout=15000):
    page.wait_for_function(
        "([sel, text]) => { const el = document.querySelector(sel); return !!el && el.textContent.trim() === text; }",
        arg=[selector, text],
        timeout=timeout,
    )


def wait_visible(page, selector, timeout=15000):
    page.locator(selector).first.wait_for(state="visible", timeout=timeout)


def wait_hidden(page, selector, timeout=10000):
    page.locator(selector).first.wait_for(state="hidden", timeout=timeout)


def text(page, selector):
    loc = page.locator(selector)
    return loc.first.inner_text().strip()


def wait_modal_closed(page):
    page.wait_for_function("() => document.querySelector('#modal-root').children.length === 0", timeout=10000)


def wait_modal_focus(page):
    """Wait for mountModal's delayed autofocus so typing cannot be stolen by it."""
    page.wait_for_function(
        "() => { const root = document.querySelector('#modal-root'); return !!root && root.contains(document.activeElement); }",
        timeout=5000,
    )


def wait_home(page):
    wait_visible(page, ".home-title")
    wait_exact(page, ".home-title", "Kai")


def nav(page, view):
    page.click(f'.nav-item[data-view="{view}"]')


def norm(s: str) -> str:
    return " ".join(s.replace("\xa0", " ").split())


def toast_text(page, expected, timeout=8000):
    page.wait_for_function(
        "(t) => Array.from(document.querySelectorAll('#toast-stack .toast')).some(el => el.textContent.includes(t))",
        arg=expected,
        timeout=timeout,
    )


def hook_audio(page):
    """Record every Audio object created by the app (survives nothing: re-hook after reload)."""
    page.evaluate(
        """() => {
            window.__audios = [];
            const OriginalAudio = window.Audio;
            window.Audio = function (src) {
                const el = new OriginalAudio(src);
                window.__audios.push(el);
                return el;
            };
            window.Audio.prototype = OriginalAudio.prototype;
        }"""
    )


def audio_count(page) -> int:
    return page.evaluate("() => window.__audios.length")


def wait_audio_new(page, before, suffix, timeout=15000):
    page.wait_for_function(
        "([n, suffix]) => window.__audios.length > n && window.__audios[n].currentSrc.endsWith(suffix)",
        arg=[before, suffix],
        timeout=timeout,
    )


def wait_audio_ended(page, idx, timeout=20000):
    page.wait_for_function("(i) => window.__audios[i].ended", arg=idx, timeout=timeout)


def sound_button_meta(page, selector):
    return page.evaluate(
        """(sel) => {
            const b = document.querySelector(sel);
            if (!b) return null;
            const key = b.querySelector('kbd.say-key');
            return {
                text: b.innerText.replace(/\\s+/g, ' ').trim(),
                spans: b.querySelectorAll('span').length,
                svg: b.querySelectorAll('svg').length,
                key: key ? key.textContent.trim() : '',
                title: b.getAttribute('title') || '',
                aria: b.getAttribute('aria-label') || '',
                tag: b.tagName,
            };
        }""",
        selector,
    )


def zhonga_link_meta(page):
    return page.evaluate(
        """() => {
            const link = document.querySelector('#example-zhonga-link');
            if (!link) return null;
            const url = new URL(link.getAttribute('href'));
            const svg = link.querySelector('svg');
            const rect = svg ? svg.querySelector('rect') : null;
            const path = svg ? svg.querySelector('path') : null;
            return {
                href: link.getAttribute('href'),
                q: url.searchParams.get('q'),
                target: link.getAttribute('target'),
                rel: link.getAttribute('rel') || '',
                text: link.textContent.trim(),
                spans: link.querySelectorAll('span').length,
                svg: link.querySelectorAll('svg').length,
                svgClass: svg ? (svg.getAttribute('class') || '') : '',
                rectFill: rect ? rect.getAttribute('fill') : '',
                pathStroke: path ? path.getAttribute('stroke') : '',
                title: link.getAttribute('title') || '',
                aria: link.getAttribute('aria-label') || '',
            };
        }"""
    )


def btn_state(page, idx, selector=".say-btn"):
    return page.evaluate(
        """([i, sel]) => {
            const a = window.__audios[i];
            const b = document.querySelector(sel);
            return { src: a.currentSrc, paused: a.paused, ended: a.ended, rate: a.playbackRate, cls: b ? b.classList.contains('is-playing') : null };
        }""",
        [idx, selector],
    )


def facts(page, root=".modal"):
    """Read label -> value pairs from the facts grid of a modal."""
    return page.evaluate(
        """(root) => {
            const out = {};
            document.querySelectorAll(root + ' .facts > div').forEach((row) => {
                const label = row.querySelector('.fact-label');
                const value = row.querySelector('.fact-value');
                if (label && value) out[label.textContent.trim()] = value.textContent.trim();
            });
            return out;
        }""",
        root,
    )


def comp_cards(page):
    return page.eval_on_selector_all(".components-modal .comp-card-char", "els => els.map(e => e.textContent)")


def comp_badges(page, ch):
    return page.eval_on_selector_all(
        f'.components-modal .comp-card[data-hz="{ch}"] .comp-badge', "els => els.map(e => e.textContent.trim())"
    )


IDS_OPS = "⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻"


def check_formula(page, ids, label):
    """The composition formula is drawn as an SVG operator pictogram + parts (IDS glyphs are tofu in system fonts)."""
    info = page.evaluate(
        """() => {
            const f = document.querySelector('.components-modal .comp-formula');
            if (!f) return null;
            const icon = f.querySelector('svg.ids-op');
            return {
                ids: f.dataset.ids || '',
                text: Array.from(f.querySelectorAll('.comp-formula-part')).map(e => e.textContent).join(''),
                parts: f.querySelectorAll('.comp-formula-part').length,
                op: icon ? icon.dataset.op || '' : '',
                shapes: icon ? icon.querySelectorAll('rect, path').length : 0,
                raw: f.textContent,
            };
        }"""
    )
    if not info:
        check(False, label, info)
        return
    op = ids[0] if ids and ids[0] in IDS_OPS else ""
    parts = "".join(ch for ch in ids if ch not in IDS_OPS and ch not in "？?")
    ok = (
        info["ids"] == ids
        and info["text"] == parts
        and info["parts"] == len(parts)
        and info["op"] == op
        and info["shapes"] >= (1 if op else 0)
        and (bool(op) == (info["shapes"] > 0))
        and not any(ch in IDS_OPS for ch in info["raw"])
    )
    check(ok, label, info)


# ---------------------------------------------------------------------- main
def run_flow(page, state):
    # ------------------------------------------------- 1. home & theme
    log("[1] Theme, sidebar and home flow: variant -> deck (2 steps) with digit hotkeys, no mode choice")
    page.goto(BASE + "/", wait_until="domcontentloaded")
    page.wait_for_selector('#top-status[data-state="ready"]', timeout=30000)
    page.wait_for_timeout(250)
    hook_audio(page)
    wait_home(page)
    check(page.locator(".home-mark").count() == 1 and text(page, ".home-mark") == "开", "home shows the 开 mark")
    check(text(page, ".home-title") == "Kai", "home title is Kai")
    check(page.locator(".home-step").count() == 0, "home has no step counter")
    check(text(page, ".home-question") == "Выберите вариант тренировки", "home asks for the training variant", text(page, ".home-question"))
    check(page.locator("#home-back").count() == 0 and page.locator(".home-crumbs").count() == 0, "no back button or crumbs on the variant step")

    # Variant step: just the two variants with digit badges, no descriptions or note.
    check(page.locator("#home-type-anki").count() == 1 and text(page, "#home-type-anki .home-option-title") == "Anki/Quizlet", "Anki/Quizlet option on the home page")
    check(text(page, "#home-type-anki .home-option-key") == "1", "Anki/Quizlet option has hotkey 1")
    check(page.locator("#home-type-writing").count() == 1 and text(page, "#home-type-writing .home-option-title") == "Writing", "Writing option on the home page")
    check(text(page, "#home-type-writing .home-option-key") == "2", "Writing option has hotkey 2")
    check(page.locator("#home-type-anki .home-option-key").get_attribute("title") == "Горячая клавиша 1", "hotkey badge tooltip")
    check(page.locator(".home-options-type .home-option-desc").count() == 0, "variant buttons have no description text")
    check(page.locator(".home-options-type .home-option-sub").count() == 0, "variant buttons have no subtext")
    check(page.locator(".home-options-type .home-option-title").count() == 2, "only the two variant titles are inside the variant buttons")
    check(page.locator(".home-note, .home-note-writing").count() == 0, "home has no extra notes or hotkey captions")
    check(page.locator("#home-mode-srs, #home-mode-free").count() == 0, "home has no regular/free mode choice")
    page_text = norm(page.locator("#view").inner_text())
    page_cf = page_text.casefold()
    for forbidden in (
        "шаг", "из 3", "клавишами", "по номеру", "обычная", "свободная", "режим",
        "план", "точност", "серия", "новых на сегодня", "к повторению", "сегодня есть",
        "статистик", "осталось", "изучено",
    ):
        check(forbidden not in page_cf, f"home has no '{forbidden}'", page_text)

    theme = page.evaluate(
        """() => ({
            bodyBg: getComputedStyle(document.body).backgroundColor,
            bodyColor: getComputedStyle(document.body).color,
            sidebarBg: getComputedStyle(document.querySelector('.sidebar')).backgroundColor,
            colorScheme: getComputedStyle(document.documentElement).colorScheme,
            font: getComputedStyle(document.body).fontFamily,
            dataFont: document.documentElement.dataset.font,
            accent: getComputedStyle(document.querySelector('.brand-mark')).backgroundColor,
            savedFont: localStorage.getItem('kai-font'),
            dataTheme: document.documentElement.dataset.theme,
            savedTheme: localStorage.getItem('kai-theme'),
        })"""
    )
    check(theme["bodyBg"] == "rgb(30, 30, 30)" and theme["bodyColor"] == "rgb(218, 218, 218)", "Obsidian dark body colors", theme)
    check(theme["sidebarBg"] == "rgb(24, 24, 24)", "Obsidian sidebar color", theme["sidebarBg"])
    check("dark" in theme["colorScheme"], "color-scheme dark", theme["colorScheme"])
    check(theme["accent"] == "rgb(139, 115, 240)", "purple accent on brand mark", theme["accent"])
    check(theme["dataTheme"] == "violet" and theme["savedTheme"] == "violet", "default violet theme applied and stored in localStorage", theme)
    check("Bahnschrift" in theme["font"] and theme["dataFont"] == "bahnschrift", "default font is Bahnschrift", theme)
    check(theme["savedFont"] == "bahnschrift", "font saved to localStorage", theme["savedFont"])

    views = page.eval_on_selector_all(".nav-item", "els => els.map(e => e.dataset.view)")
    check(views == ["home", "train", "cards", "decks", "stats", "settings"], "sidebar has 6 sections including stats", views)
    check(page.locator(".nav-item", has_text="Статистика").count() == 1, "sidebar has the 'Статистика' nav item")
    check(page.locator('.nav-item[data-view="home"].is-active').count() == 1, "home nav item is active")
    check(page.locator("#help-btn").count() == 1, "sidebar has the help button")
    desktop_nav = page.evaluate(
        """() => ({
            position: getComputedStyle(document.querySelector('.sidebar')).position,
            brandVisible: !!document.querySelector('.sidebar .brand') && document.querySelector('.sidebar .brand').getBoundingClientRect().width > 0,
            items: Array.from(document.querySelectorAll('.nav-item')).map(el => {
                const label = el.querySelector('.nav-label');
                const svg = el.querySelector('svg');
                return {
                    view: el.dataset.view, title: el.title, aria: el.getAttribute('aria-label'),
                    label: label ? label.textContent.trim() : '',
                    labelShown: !!label && getComputedStyle(label).display !== 'none' && label.getBoundingClientRect().width > 0,
                    iconShown: !!svg && getComputedStyle(svg).display !== 'none' && svg.getBoundingClientRect().width >= 14,
                };
            }),
            helpLabelShown: (() => {
                const label = document.querySelector('#help-btn .nav-label');
                return !!label && getComputedStyle(label).display !== 'none' && label.getBoundingClientRect().width > 0;
            })(),
        })"""
    )
    check(
        desktop_nav["position"] != "fixed" and desktop_nav["brandVisible"] and desktop_nav["helpLabelShown"]
        and [(item["view"], item["title"], item["aria"], item["label"]) for item in desktop_nav["items"]] == [
            ("home", "Главная", "Главная", "Главная"),
            ("train", "Тренировка", "Тренировка", "Тренировка"),
            ("cards", "Карточки", "Карточки", "Карточки"),
            ("decks", "Колоды", "Колоды", "Колоды"),
            ("stats", "Статистика", "Статистика", "Статистика"),
            ("settings", "Настройки", "Настройки", "Настройки"),
        ]
        and all(item["labelShown"] and item["iconShown"] for item in desktop_nav["items"]),
        "desktop sidebar keeps the brand, six captioned sections with tooltips and the new icons",
        desktop_nav,
    )
    check(page.locator("#status-text").text_content() == "Распознавание готово", "recognition status ready", page.locator("#status-text").text_content())
    check(text(page, ".sidebar .brand-name") == "Kai", "sidebar brand name is Kai")
    check("Kai" in page.title(), "page title is Kai", page.title())
    for gone in (".hero", ".tiles", ".plan-list", ".stats-tiles", "#overview-stats", "#start-train", "#start-free"):
        check(page.locator(gone).count() == 0, f"old home element {gone} is gone")
    check(api("/api/stats")["totals"]["reviews"] == 0 and api("/api/stats")["today"] == 0, "/api/stats starts empty")
    check("stats" not in api("/api/overview"), "overview API has no stats fields")

    # Default settings include the random card order, violet theme and 0.75x sentence audio.
    check(
        api("/api/settings") == DEFAULT_SETTINGS,
        "default settings: violet, Bahnschrift, nine default training hotkeys, random order, 0.75x audio, spoiler off, limits 0/0, leech threshold 8",
        api("/api/settings"),
    )
    all_card_ids = sorted(c["id"] for c in api("/api/cards?deck_id=1")["cards"])
    ov0 = api("/api/overview")
    d0 = ov0["decks"][0]
    check(
        [(d["id"], d["slug"], d["title"], d["cards_count"], d["builtin"]) for d in ov0["decks"]]
        == [(deck_id, slug, title, count, True) for deck_id, slug, title, count in BUNDLED_DECKS],
        "overview lists all 7 bundled decks with their card counts",
        [(d["id"], d["title"], d["cards_count"]) for d in ov0["decks"]],
    )
    check(
        ov0["total_cards"] == 300 and d0["cards_count"] == 300,
        "overview total_cards follows the default HSK 1 deck", (ov0["total_cards"], d0["cards_count"]),
    )
    check(
        d0["modes"]["writing"] == mode_stats(new_count=300)
        and d0["modes"]["anki"] == mode_stats(new_count=300)
        and (d0["new_count"], d0["learning_count"], d0["review_count"], d0["due_count"], d0["suspended_count"]) == (300, 0, 0, 0, 0),
        "initial overview exposes independent Writing and Anki stats (all new)",
        d0.get("modes"),
    )
    check(
        all(
            c["modes"]["writing"]["state"] == "new" and c["modes"]["anki"]["state"] == "new"
            and c["state"] == "new"
            for c in api("/api/cards?deck_id=1")["cards"][:5]
        ),
        "cards API exposes modes.writing and modes.anki (legacy fields = Writing)",
    )
    q1 = [item["id"] for item in api("/api/session")["queue"]]
    q2 = [item["id"] for item in api("/api/session")["queue"]]
    check(len(q1) == 300 and sorted(q1) == all_card_ids and q1 != q2, "default random order shuffles all 300 cards")

    # Variant -> Writing deck step via hotkey 2 (two steps total).
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "crumbs show the chosen variant Writing", text(page, ".home-crumbs"))
    check(text(page, ".home-question") == "Выберите колоду", "Writing immediately asks for a deck", text(page, ".home-question"))
    check(page.locator("#home-back").count() == 1 and text(page, "#home-back") == "← Назад", "back button appears on the deck step")
    check(page.locator(".home-deck-option").count() == BUNDLED_COUNT, "Writing deck step lists all 7 bundled decks", page.locator(".home-deck-option").count())
    check(norm(text(page, "#home-deck-1 .home-option-title")) == "HSK 1 · HSKStory ВСТРОЕННАЯ", "built-in deck option", text(page, "#home-deck-1 .home-option-title"))
    check(norm(text(page, "#home-deck-1 .home-option-desc")) == "300 карточек · новых 300", "deck option shows card stats", text(page, "#home-deck-1 .home-option-desc"))
    check(norm(text(page, "#home-deck-1 .home-option-sub")) == "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory", "deck option shows the full source title")
    check(text(page, "#home-deck-1 .home-option-key") == "1", "deck button hotkey 1")
    check(page.locator("#home-deck-1").get_attribute("data-deck-id") == "1", "deck button carries the deck id")
    check(page.locator("#home-import").count() == 0, "Writing deck step has no import button")
    check(page.locator(".home-option-desc").count() == BUNDLED_COUNT and page.locator(".home-option-sub").count() == BUNDLED_COUNT, "Writing deck step shows only the 7 deck rows")
    check(page.locator(".home-note, .home-note-writing").count() == 0, "Writing deck step has no extra note")
    check(page.locator(".home-deck-row").count() == 0, "bundled decks have no delete button on the home deck step")
    for deck_id, _slug, title, count in BUNDLED_DECKS[1:]:
        option_desc = norm(text(page, f"#home-deck-{deck_id} .home-option-desc"))
        check(
            norm(text(page, f"#home-deck-{deck_id} .home-option-title")) == title + " ВСТРОЕННАЯ"
            and text(page, f"#home-deck-{deck_id} .home-option-key") == str(deck_id)
            and page.locator(f"#home-deck-{deck_id}").get_attribute("data-deck-id") == str(deck_id)
            and option_desc.startswith(f"{count} ") and option_desc.endswith(f"новых {count}")
            and norm(text(page, f"#home-deck-{deck_id} .home-option-sub")) == BUNDLED_FULL_TITLES[deck_id],
            f"home Writing deck option {title}: hotkey {deck_id}, {count} new cards, full title",
            (text(page, f"#home-deck-{deck_id} .home-option-title"), text(page, f"#home-deck-{deck_id} .home-option-key"), option_desc, norm(text(page, f"#home-deck-{deck_id} .home-option-sub"))),
        )

    # Random card order in Writing works end-to-end: fresh sessions from the
    # Writing deck step start with different cards instead of the deck order.
    writing_first_cards = []
    for attempt in range(5):
        page.keyboard.press("1")
        wait_visible(page, ".prompt-text")
        writing_first_cards.append(norm(text(page, ".prompt-text")))
        if attempt == 0:
            check(
                norm(text(page, ".train-count")) == "Осталось: 300"
                and page.locator(".type-badge.is-writing").count() == 1,
                "Writing random-order session contains all 300 cards",
                text(page, ".train-count"),
            )
        page.click("#exit-session")
        wait_home(page)
        wait_visible(page, "#home-deck-1")
    first_deck_ru = api("/api/cards?deck_id=1")["cards"][0]["ru"]
    check(
        len(set(writing_first_cards)) > 1 and writing_first_cards != [first_deck_ru] * 5,
        "Writing random order: successive sessions start with different cards",
        writing_first_cards,
    )

    # Back navigation: Esc and the back button go straight to the variant step.
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    check(page.locator(".home-crumbs").count() == 0 and page.locator("#home-back").count() == 0, "Esc goes back from deck to the variant step")
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check(page.locator("#home-type-anki").is_visible() and page.locator(".home-crumbs").count() == 0, "Esc on the variant step keeps it")
    page.click("#home-type-writing")
    wait_visible(page, "#home-deck-1")
    page.click("#home-back")
    wait_visible(page, "#home-type-anki")
    check(norm(text(page, ".home-question")) == "Выберите вариант тренировки", "back button returns to the variant step")

    # Variant -> Anki/Quizlet deck step via hotkey 1: import button as hotkey 8.
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "crumbs show Anki/Quizlet", text(page, ".home-crumbs"))
    check(text(page, ".home-question") == "Выберите колоду", "Anki/Quizlet immediately asks for a deck", text(page, ".home-question"))
    check(page.locator("#home-import").count() == 1, "Anki/Quizlet deck step has the import button")
    check(page.locator(".home-deck-option").count() == BUNDLED_COUNT, "Anki/Quizlet deck step lists all 7 bundled decks")
    check(text(page, "#home-import .home-option-title") == "Импортировать колоду" and text(page, "#home-import .home-option-key") == "8", "import button with hotkey 8")
    check(".apkg" in text(page, "#home-import .home-option-desc"), "import button mentions .apkg", text(page, "#home-import .home-option-desc"))
    check(page.locator("#home-import").get_attribute("data-home-hotkey") == "8", "import button carries its digit hotkey")
    check(page.locator(".home-option[data-home-hotkey]").count() == BUNDLED_COUNT + 1, "seven deck buttons and the import button carry hotkeys 1–8")
    check(text(page, "#home-deck-7 .home-option-key") == "7" and norm(text(page, "#home-deck-7 .home-option-title")) == "HSK 7–9 · HSKStory ВСТРОЕННАЯ", "HSK 7–9 deck button has hotkey 7")

    # Fix the order to "forward" for the deterministic checks below; the order
    # select in Settings is exercised in sections [4] and [10].
    res = api("/api/settings", "PUT", {"card_order": "forward"})
    check(
        res == settings_with(card_order="forward"),
        "card order set to forward for deterministic checks",
        res,
    )

    # ------------------------------------------- 2. Anki SRS: cards 1-3
    log("[2] Anki/Quizlet: hanzi front, lock toggle, compact pinyin + Space/Enter, reveal verdict, Russian translation, context word block, audio rates, Q/E")
    # Freeze Date.now() so learning steps scheduled below do not become due
    # just because the smoke run takes longer than 1 or 10 minutes.
    freeze_kai_clock(page)
    page.keyboard.press("1")
    wait_visible(page, "#flashcard")
    cards_builtin = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}
    c1, c2, c3, c300 = cards_builtin[1], cards_builtin[2], cards_builtin[3], cards_builtin[300]
    wait_exact(page, ".flash-hanzi-front", c1["hanzi"])
    check(page.locator(".type-badge.is-anki").count() == 1 and text(page, ".type-badge") == "Anki/Quizlet", "type badge Anki/Quizlet")
    check(page.locator(".mode-badge").count() == 0, "no schedule/mode badge in the train bar")
    train_bar_text = norm(text(page, ".train-bar"))
    check("По расписанию" not in train_bar_text and "Свободная" not in train_bar_text, "train bar has no mode words", train_bar_text)
    check(norm(text(page, ".train-count")) == "Осталось: 300", "full Anki SRS queue has 300 cards", text(page, ".train-count"))
    check(text(page, ".train-deck") == "HSK 1 · HSKStory", "train bar shows the deck title", text(page, ".train-deck"))
    undo_bar = page.evaluate(
        """() => {
            const bar = document.querySelector('.train-bar-actions');
            const btn = document.querySelector('#undo-rating');
            const key = btn ? btn.querySelector('kbd') : null;
            return {
                exists: !!btn,
                disabled: !!(btn && btn.disabled),
                label: btn && btn.querySelector('span:not(.undo-icon)') ? btn.querySelector('span:not(.undo-icon)').textContent.trim() : null,
                key: key ? key.textContent.trim() : null,
                keyClass: key ? key.className : null,
                actions: bar ? Array.from(bar.children).map(e => e.id) : [],
                title: btn ? btn.title : '',
            };
        }"""
    )
    check(
        undo_bar["exists"] and undo_bar["disabled"] and undo_bar["label"] == "Отменить оценку"
        and undo_bar["key"] == "Ctrl+Z" and undo_bar["keyClass"] == "undo-key"
        and undo_bar["actions"] == ["undo-rating", "exit-session"]
        and "Пока нечего отменять" in undo_bar["title"],
        "train bar shows a visible disabled «Отменить оценку» button with Ctrl+Z next to Завершить",
        undo_bar,
    )
    front_text = norm(text(page, "#flashcard"))
    check(text(page, ".flash-hanzi-front") == c1["hanzi"], "flashcard front shows the hanzi", text(page, ".flash-hanzi-front"))
    check(c1["ru"].casefold() not in front_text.casefold(), "Russian translation is hidden on the front", front_text)
    check(page.locator(".flash-label, .flash-hint, .flash-actions, .flash-prompt").count() == 0, "no extra label, hint or actions text on the flashcard")
    check(page.locator("#anki-pinyin").count() == 1 and page.locator("#anki-pinyin").get_attribute("placeholder") == "Пиньинь", "pinyin input with short placeholder")
    check(page.locator("#anki-answer-form #show-answer").count() == 1, "show-answer button submits the pinyin form")
    show_text = norm(text(page, "#show-answer"))
    check(
        text(page, "#show-answer .btn-main") == "Показать ответ" and text(page, "#show-answer .btn-sub") == "Space/Enter",
        "show-answer button labels the shortcut Space/Enter",
        show_text,
    )
    check(
        "Показать ответ" in show_text and show_text.endswith("Space/Enter")
        and page.locator("#show-answer .btn-sub").count() == 1 and page.locator("#show-answer kbd").count() == 0,
        "Space/Enter is plain text inside the show-answer button, not a keycap",
        show_text,
    )
    show_layout = page.evaluate(
        """() => {
            const btn = document.querySelector('#show-answer');
            const main = btn.querySelector('.btn-main').getBoundingClientRect();
            const sub = btn.querySelector('.btn-sub');
            const key = sub.getBoundingClientRect();
            const keyStyle = getComputedStyle(sub);
            const form = document.querySelector('#anki-answer-form').getBoundingClientRect();
            const input = document.querySelector('#anki-pinyin');
            return {
                stacked: key.top >= main.bottom - 0.5 && key.left >= main.left - 0.5 && key.right <= main.right + 0.5,
                btnDir: getComputedStyle(btn).flexDirection,
                subBorder: keyStyle.borderTopWidth,
                subBg: keyStyle.backgroundColor,
                subFont: keyStyle.fontFamily,
                subSize: keyStyle.fontSize,
                subOpacity: parseFloat(keyStyle.opacity),
                subMono: /mono|cascadia|consolas|courier/i.test(keyStyle.fontFamily),
                formW: form.width,
                formH: form.height,
                inputFont: getComputedStyle(input).fontSize,
            };
        }"""
    )
    check(show_layout["stacked"] and show_layout["btnDir"] == "column", "Space/Enter helper is on its own line under «Показать ответ»", show_layout)
    check(
        show_layout["subBorder"] == "0px" and show_layout["subBg"] == "rgba(0, 0, 0, 0)"
        and not show_layout["subMono"] and show_layout["subSize"] == "11px" and 0.5 <= show_layout["subOpacity"] <= 0.8,
        "Space/Enter helper is plain small unboxed text (not a bordered keycap)",
        show_layout,
    )
    check(show_layout["formW"] <= 401 and show_layout["formH"] <= 48 and show_layout["inputFont"] == "16px", "Anki pinyin field is compact (narrow row, 16px text)", show_layout)
    check(page.locator(".cell-canvas").count() == 0, "Anki mode has no drawing cells")
    check(page.locator(".flash-back").count() == 0 and page.locator("#answer-panel").count() == 0, "answer is hidden on the front side")
    check(page.locator(".rate-btn").count() == 0, "no rating buttons before the answer is shown")

    # Front hanzi are locked by default: the padlock button unlocks them.
    check(page.locator('.flash-hanzi-front[data-hz-locked] .hz-char[data-hz="一"]').count() == 1, "front hanzi is rendered but locked by default")
    lock_btn = page.locator("#hz-lock-btn")
    check(
        lock_btn.count() == 1 and lock_btn.get_attribute("aria-pressed") == "false" and lock_btn.locator("svg").count() == 1
        and "заблокирован" in (lock_btn.get_attribute("title") or ""),
        "padlock button sits next to the front hanzi and shows a closed lock",
        lock_btn.get_attribute("title"),
    )
    page.click('.flash-hanzi-front .hz-char[data-hz="一"]')
    page.wait_for_timeout(120)
    check(page.locator(".components-modal").count() == 0, "clicking the locked front hanzi does not open the composition modal")
    page.click("#hz-lock-btn")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 0 and lock_btn.get_attribute("aria-pressed") == "true"
        and lock_btn.evaluate("e => e.classList.contains('is-unlocked')"),
        "padlock button unlocks the front hanzi",
    )
    page.click('.flash-hanzi-front .hz-char[data-hz="一"]')
    wait_exact(page, ".components-modal .comp-hero-char", "一")
    check(text(page, "#components-title") == "Состав иероглифа" and text(page, ".comp-hero-pinyin") == "yī", "unlocked front hanzi opens its composition before the answer")
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").count() == 0 and page.locator("#anki-pinyin").count() == 1, "closing the modal keeps the question side with the input")
    page.click("#hz-lock-btn")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 1 and lock_btn.get_attribute("aria-pressed") == "false",
        "padlock button locks the front hanzi again",
    )
    page.click('.flash-hanzi-front .hz-char[data-hz="一"]')
    page.wait_for_timeout(120)
    check(page.locator(".components-modal").count() == 0, "re-locked front hanzi ignores clicks again")

    # Spaces can never enter the Anki pinyin field (even when inserted at once);
    # live tone conversion still works. Enter in the field reveals the answer.
    pin_anki = page.locator("#anki-pinyin")
    pin_anki.click()
    page.keyboard.insert_text("ni3 hao3")
    check(
        pin_anki.input_value() == "nǐhǎo" and " " not in pin_anki.input_value(),
        "Anki pinyin strips inserted spaces: 'ni3 hao3' -> nǐhǎo",
        pin_anki.input_value(),
    )
    pin_anki.fill("")
    pin_anki.click()
    page.keyboard.type("yi1")
    check(pin_anki.input_value() == "yī", "Anki live tone: yi1 -> yī", pin_anki.input_value())
    page.keyboard.press("Enter")
    wait_visible(page, "#flash-back")
    verdicts = norm(text(page, "#flash-back .verdict-row"))
    check(verdicts == "Пиньинь: верно ✓" and page.locator("#flash-back .verdict.ok").count() == 1, "correct typed pinyin is graded as correct", verdicts)
    back_text = norm(text(page, "#flash-back"))
    check(text(page, "#flash-back .answer-label") == "ПЕРЕВОД", "back label is translation", text(page, "#flash-back .answer-label"))
    check(text(page, ".flash-ru") == c1["ru"], "back shows the Russian translation", text(page, ".flash-ru"))
    check(c1["ru"] in back_text, "translation is on the revealed side")
    check(text(page, ".flash-hanzi-front") == "一" and page.locator('.flash-hanzi-front .hz-char[data-hz="一"]').count() == 1, "front hanzi 一 stays visible after reveal")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 0 and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "true"
        and page.locator("#hz-lock-btn").evaluate("el => el.classList.contains('is-unlocked')"),
        "the lock unlocks automatically after the answer is revealed",
    )
    hz = page.locator('.flash-hanzi-front .hz-char[data-hz="一"]')
    check(
        hz.count() == 1 and hz.get_attribute("title") == "Состав иероглифа 一" and hz.get_attribute("aria-label") == "Иероглиф 一: состав",
        "answer hanzi is a clickable component button",
    )
    check(text(page, ".answer-pinyin") == "yī", "answer pinyin yī")
    check(page.locator("#show-answer").count() == 0 and page.locator("#anki-pinyin").count() == 0 and page.locator(".anki-answer").count() == 0, "pinyin form hidden after reveal")

    # #1: the typed pinyin stays on the back next to the correct reading.
    compare = page.evaluate(
        """() => {
            const box = document.querySelector('#flash-back .answer-compare');
            if (!box) return null;
            const user = box.querySelector('.compare-item.is-user');
            const correct = box.querySelector('.compare-item.is-correct');
            const value = (el, sel) => (el && el.querySelector(sel) ? el.querySelector(sel).textContent.trim() : null);
            return {
                userStatus: user ? user.dataset.status : null,
                userLabel: value(user, '.compare-label'),
                userValue: value(user, '.answer-mine'),
                userEmpty: !!(user && user.querySelector('.answer-mine.is-empty')),
                userColor: user && user.querySelector('.answer-mine') ? getComputedStyle(user.querySelector('.answer-mine')).color : '',
                correctLabel: value(correct, '.compare-label'),
                correctValue: value(correct, '.answer-pinyin'),
                inMain: !!document.querySelector('.flash-main .answer-compare'),
                beforeVerdict: (() => {
                    const v = document.querySelector('.flash-main .verdict-row');
                    return !!(v && (box.compareDocumentPosition(v) & Node.DOCUMENT_POSITION_FOLLOWING));
                })(),
                text: box.innerText.replace(/\\s+/g, ' ').trim(),
            };
        }"""
    )
    good_color = page.evaluate(
        "() => { const p = document.createElement('span'); p.style.color = 'var(--good)'; document.body.appendChild(p); const c = getComputedStyle(p).color; p.remove(); return c; }"
    )
    check(
        compare is not None and compare["inMain"] and compare["beforeVerdict"]
        and compare["userLabel"] == "Ваш ответ" and compare["userValue"] == "yī"
        and not compare["userEmpty"] and compare["userStatus"] == "ok" and compare["userColor"] == good_color
        and compare["correctLabel"] == "Правильный ответ" and compare["correctValue"] == "yī",
        "answer back keeps the typed answer next to the correct one (status ok, green)",
        compare,
    )

    # #2: translated answer and context sit in two balanced columns with the
    # rating row underneath; no empty trailing column and no overflow.
    layout = page.evaluate(
        """() => {
            const grid = document.querySelector('#flash-back .flash-back-grid');
            const main = grid && grid.querySelector('.flash-main');
            const ctx = grid && grid.querySelector('#context-block');
            const rating = document.querySelector('#flash-back .rating-row');
            const card = document.querySelector('#flashcard');
            const back = document.querySelector('#flash-back');
            const head = main && main.querySelector('.flash-main-head');
            const rect = (el) => {
                if (!el) return null;
                const r = el.getBoundingClientRect();
                return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
            };
            return {
                gridClass: grid ? grid.className : '',
                hasMain: !!main, hasCtxInGrid: !!(grid && grid.contains(ctx)),
                grid: rect(grid), main: rect(main), ctx: rect(ctx), rating: rect(rating),
                card: rect(card), back: rect(back), head: rect(head),
                cols: grid ? getComputedStyle(grid).gridTemplateColumns : '',
                gap: grid ? getComputedStyle(grid).columnGap : '',
                ctxMaxWidth: ctx ? getComputedStyle(ctx).maxWidth : '',
                ctxMarginTop: ctx ? getComputedStyle(ctx).marginTop : '',
                headLabel: head && head.querySelector('.answer-label') ? head.querySelector('.answer-label').textContent.trim() : null,
                headSay: !!(head && head.querySelector('#say-btn')),
                gridOverflow: grid ? grid.scrollWidth - grid.clientWidth : null,
                cardOverflow: card ? card.scrollWidth - card.clientWidth : null,
                backOverflow: back ? back.scrollWidth - back.clientWidth : null,
            };
        }"""
    )
    check(
        layout["hasMain"] and layout["hasCtxInGrid"] and "has-context" in layout["gridClass"]
        and len(layout["cols"].split()) == 2,
        "revealed Anki back uses the two-column .flash-back-grid.has-context layout",
        layout,
    )
    check(
        layout["main"]["right"] <= layout["ctx"]["left"] + 1 and layout["main"]["width"] > 150
        and layout["ctx"]["width"] > 150 and layout["ctx"]["top"] < layout["main"]["bottom"]
        and abs(layout["main"]["top"] - layout["ctx"]["top"]) < 2
        and layout["ctxMaxWidth"] == "none" and layout["ctxMarginTop"] == "0px"
        and layout["gridOverflow"] <= 1 and layout["cardOverflow"] <= 1 and layout["backOverflow"] <= 1,
        "answer and context are filled side-by-side columns without blank space or overflow",
        layout,
    )
    check(
        layout["rating"]["top"] >= layout["main"]["bottom"] - 1
        and layout["rating"]["top"] >= layout["ctx"]["bottom"] - 1
        and layout["rating"]["left"] >= layout["grid"]["left"] - 1
        and layout["rating"]["right"] <= layout["grid"]["right"] + 1
        and layout["headLabel"] == "Перевод" and layout["headSay"] and layout["head"]["height"] < 64,
        "rating row spans the full width below both columns; translation head holds the label and audio",
        layout,
    )
    # Narrow viewport: the same back collapses into one clean column.
    page.set_viewport_size({"width": 720, "height": 900})
    page.wait_for_timeout(120)
    narrow = page.evaluate(
        """() => {
            const grid = document.querySelector('#flash-back .flash-back-grid');
            const main = grid.querySelector('.flash-main').getBoundingClientRect();
            const ctx = grid.querySelector('#context-block').getBoundingClientRect();
            return {
                cols: getComputedStyle(grid).gridTemplateColumns,
                main: { left: main.left, right: main.right, bottom: main.bottom, top: main.top, width: main.width },
                ctx: { left: ctx.left, right: ctx.right, top: ctx.top, width: ctx.width },
                ctxMaxWidth: getComputedStyle(grid.querySelector('#context-block')).maxWidth,
                docOverflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        }"""
    )
    check(
        len(narrow["cols"].split()) == 1 and narrow["ctx"]["top"] >= narrow["main"]["bottom"] - 1
        and abs(narrow["ctx"]["left"] - narrow["main"]["left"]) < 2 and narrow["ctx"]["width"] > 200
        and narrow["ctxMaxWidth"] == "none" and narrow["docOverflow"] <= 1,
        "on a narrow screen the Anki back stacks into one column without horizontal scroll",
        narrow,
    )
    narrow_nav = page.evaluate(
        """() => {
            const sidebar = document.querySelector('.sidebar');
            const r = sidebar.getBoundingClientRect();
            const items = Array.from(document.querySelectorAll('.nav-item, #help-btn'));
            return {
                position: getComputedStyle(sidebar).position,
                atBottom: Math.abs(r.bottom - window.innerHeight) < 1.5 && r.top > window.innerHeight - 90,
                sidebarWidth: Math.round(r.width),
                viewportWidth: window.innerWidth,
                labelsHidden: Array.from(document.querySelectorAll('.nav-item .nav-label, #help-btn .nav-label')).every(el => getComputedStyle(el).display === 'none'),
                brandHidden: getComputedStyle(document.querySelector('.brand')).display === 'none',
                statusHidden: getComputedStyle(document.querySelector('.sidebar-status')).display === 'none',
                itemsVisible: items.length === 7 && items.every(el => {
                    const b = el.getBoundingClientRect();
                    return getComputedStyle(el).display !== 'none' && b.width >= 30 && b.height >= 40 && b.top >= r.top - 1 && b.bottom <= r.bottom + 1;
                }),
                iconsVisible: Array.from(document.querySelectorAll('.nav-item svg, #help-btn svg')).every(el => {
                    const b = el.getBoundingClientRect();
                    return getComputedStyle(el).display !== 'none' && b.width >= 18;
                }),
                sameRow: items.every(el => {
                    const a = el.getBoundingClientRect();
                    const b = items[0].getBoundingClientRect();
                    return Math.abs((a.top + a.height / 2) - (b.top + b.height / 2)) < 1.5;
                }),
                docOverflow: document.documentElement.scrollWidth - window.innerWidth,
                viewPadBottom: parseFloat(getComputedStyle(document.querySelector('#view')).paddingBottom),
            };
        }"""
    )
    check(
        narrow_nav["position"] == "fixed" and narrow_nav["atBottom"] and narrow_nav["sidebarWidth"] == narrow_nav["viewportWidth"]
        and narrow_nav["labelsHidden"] and narrow_nav["brandHidden"] and narrow_nav["statusHidden"]
        and narrow_nav["itemsVisible"] and narrow_nav["iconsVisible"] and narrow_nav["sameRow"]
        and narrow_nav["docOverflow"] <= 1 and narrow_nav["viewPadBottom"] >= 70,
        "narrow desktop windows also get the fixed bottom bar with six icon tabs + help instead of the top panel",
        narrow_nav,
    )
    page.set_viewport_size({"width": 1400, "height": 950})
    page.wait_for_timeout(120)
    check(
        len(page.evaluate("() => getComputedStyle(document.querySelector('#flash-back .flash-back-grid')).gridTemplateColumns").split()) == 2,
        "desktop two-column Anki back is restored after the narrow check",
    )

    # Context sentence from the original Anki deck, next to the answer.
    check(page.locator("#context-block").count() == 1, "context block is shown next to the answer")
    check(text(page, "#context-block .context-label") == "КОНТЕКСТ", "context label")
    check(text(page, ".context-hanzi") == "我买了一个苹果。", "context hanzi from the original deck", text(page, ".context-hanzi"))
    hz_chars = page.eval_on_selector_all(
        ".context-hanzi .hz-char", "els => els.map(e => ({ch: e.dataset.hz, target: e.classList.contains('is-target')}))"
    )
    check("".join(x["ch"] for x in hz_chars) == "我买了一个苹果" and len(hz_chars) == 7, "every hanzi in the example is a clickable button", hz_chars)
    check([x["ch"] for x in hz_chars if x["target"]] == ["一"], "the studied word is highlighted in the example", hz_chars)
    check(page.locator(".context-hanzi .hz-plain").count() == 1 and text(page, ".context-hanzi .hz-plain") == "。", "punctuation stays plain text")
    check(text(page, ".context-pinyin") == c1["example"]["pinyin"], "context pinyin from the original deck", text(page, ".context-pinyin"))
    check(text(page, ".context-ru") == "Я купил одно яблоко.", "context translation in Russian", text(page, ".context-ru"))
    ex_meta = sound_button_meta(page, "#example-say-btn")
    check(
        ex_meta == {
            "text": "T", "spans": 0, "svg": 1, "key": "T",
            "title": "Прослушать предложение", "aria": "Прослушать предложение", "tag": "BUTTON",
        },
        "example sentence audio button is icon-only (speaker + T keycap, no text) with an accessible tooltip",
        ex_meta,
    )
    zhonga = zhonga_link_meta(page)
    check(
        zhonga is not None
        and zhonga["href"] == "https://zhonga.ru/search?q=" + urllib.parse.quote("我买了一个苹果。", safe="-_.!~*'()")
        and zhonga["q"] == "我买了一个苹果。"
        and zhonga["target"] == "_blank"
        and "noopener" in zhonga["rel"] and "noreferrer" in zhonga["rel"]
        and zhonga["text"] == "" and zhonga["spans"] == 0 and zhonga["svg"] == 1
        and "zhonga-icon" in zhonga["svgClass"]
        and zhonga["rectFill"] == "#B3261E" and zhonga["pathStroke"] == "#fff"
        and zhonga["title"] == "Найти это предложение на zhonga.ru"
        and zhonga["aria"] == "Найти это предложение на zhonga.ru",
        "zhonga.ru button shows only the small site icon (no text) and searches the whole sentence",
        zhonga,
    )

    # Clicking 苹 in 苹果: the meaning of the word in the sentence first, then 苹's composition.
    word_meta = page.evaluate(
        """() => {
            const btn = document.querySelector('.context-hanzi .hz-char[data-hz="苹"]');
            if (!btn) return null;
            return {
                word: btn.dataset.word || '', pinyin: btn.dataset.wordPinyin || '',
                meaning: btn.dataset.wordMeaning || '', title: btn.getAttribute('title') || '',
                text: btn.textContent,
            };
        }"""
    )
    check(
        word_meta == {
            "word": "苹果", "pinyin": "píng guǒ", "meaning": "яблоко",
            "title": "Состав иероглифа 苹", "text": "苹",
        },
        "a hanzi in a multi-character context word carries the word's pinyin and meaning",
        word_meta,
    )
    page.click('.context-hanzi .hz-char[data-hz="苹"]')
    wait_exact(page, "#components-title", "Слово 苹果")
    wait_exact(page, ".components-modal .comp-hero-char", "苹")
    check(
        text(page, ".comp-word-card-label") == "СЛОВО В ПРЕДЛОЖЕНИИ"
        and text(page, ".comp-word-card-hanzi") == "苹果"
        and text(page, ".comp-word-card-pinyin") == "píng guǒ"
        and text(page, ".comp-word-card-meaning") == "яблоко",
        "clicking 苹 shows the meaning of the context word 苹果 first",
        (text(page, ".comp-word-card-label"), text(page, ".comp-word-card-hanzi"), text(page, ".comp-word-card-meaning")),
    )
    check(
        norm(text(page, ".comp-char-label")).casefold() == "иероглиф 苹"
        and text(page, ".comp-hero-char") == "苹"
        and text(page, ".comp-hero-pinyin") == "píng"
        and "яблоко" in text(page, ".comp-hero-meaning"),
        "below the word block the clicked character 苹 keeps its own pinyin and meaning",
        (text(page, ".comp-char-label"), text(page, ".comp-hero-char"), text(page, ".comp-hero-pinyin")),
    )
    check_formula(page, "⿱艹平", "苹 keeps its own composition formula below the word")
    check(comp_cards(page) == ["艹", "平"], "苹 composition parts are shown below the word block", comp_cards(page))
    check(page.locator("#comp-back").count() == 0, "word+character modal opened from the sentence has no back link")
    page.click("#comp-word-all")
    wait_exact(page, "#components-title", "Состав слова 苹果")
    wait_exact(page, ".components-modal .comp-word-item .comp-hero-char", "苹")
    apple_heroes = page.eval_on_selector_all(
        ".components-modal .comp-word-item .comp-hero-char", "els => els.map(e => e.textContent)"
    )
    check(apple_heroes == ["苹", "果"], "«Состав всех иероглифов слова» opens the whole-word composition view", apple_heroes)
    apple_labels = page.eval_on_selector_all(
        ".components-modal .comp-word-label", "els => els.map(e => e.textContent.trim())"
    )
    check(apple_labels == ["Иероглиф 1 из 2", "Иероглиф 2 из 2"], "whole-word view labels both characters", apple_labels)
    check(text(page, ".comp-word-card-meaning") == "яблоко", "whole-word view keeps the word meaning at the top")
    check(norm(text(page, "#comp-back")) == "← Назад к «苹»", "whole-word view links back to the clicked character", text(page, "#comp-back"))
    page.click("#comp-back")
    wait_exact(page, "#components-title", "Слово 苹果")
    wait_exact(page, ".components-modal .comp-hero-char", "苹")
    check(
        text(page, ".comp-word-card-meaning") == "яблоко" and norm(text(page, ".comp-char-label")).casefold() == "иероглиф 苹"
        and page.locator("#comp-back").count() == 0,
        "back returns to the word 苹果 + character 苹 view",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible(), "closing the context-word modal keeps the flashcard")

    # Rating buttons: labels, keys, no interval hints.
    check(text(page, '.rate-btn[data-rating="again"] .rate-title') == "Снова" and text(page, '.rate-btn[data-rating="good"] .rate-title') == "Хорошо", "rating button titles")
    check(text(page, '.rate-btn[data-rating="again"] kbd') == "Q" and text(page, '.rate-btn[data-rating="good"] kbd') == "E", "default rating hotkeys Q/E")
    check(page.locator(".rate-sub, .rating-hint").count() == 0, "no interval hints or extra rating text")
    rate_again = norm(text(page, '.rate-btn[data-rating="again"]'))
    rate_good = norm(text(page, '.rate-btn[data-rating="good"]'))
    check(rate_again == "Снова Q" and rate_good == "Хорошо E", "rating buttons contain only label and key", (rate_again, rate_good))
    check(page.locator("#answer-panel").count() == 0 and page.locator(".writer-box").count() == 0, "Anki reveal has no writing answer panel")

    # The revealed front hanzi unlocked automatically, so clicking opens the composition (atomic glyph here).
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 0
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "true",
        "revealed front hanzi stays unlocked without a manual padlock click",
    )
    page.click('.flash-hanzi-front .hz-char[data-hz="一"]')
    wait_exact(page, ".components-modal .comp-hero-char", "一")
    check(text(page, "#components-title") == "Состав иероглифа", "components modal title")
    check(text(page, ".comp-hero-pinyin") == "yī" and "один" in text(page, ".comp-hero-meaning"), "components hero: pinyin and meaning")
    check(norm(text(page, ".comp-atomic")) == "Иероглиф не делится на части — это цельный знак.", "atomic glyph explained", text(page, ".comp-atomic"))
    check(page.locator(".comp-card").count() == 0 and page.locator("#comp-back").count() == 0, "atomic glyph has no component cards or back button")
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible(), "closing the components modal keeps the revealed flashcard")

    # Word pronunciation plays the seeded MP3 and shows a playing state.
    check(page.locator("#say-btn").count() == 1, "answer has the pronunciation button")
    say_meta = sound_button_meta(page, "#say-btn")
    check(
        say_meta == {
            "text": "R", "spans": 0, "svg": 1, "key": "R",
            "title": "Прослушать произношение", "aria": "Прослушать произношение", "tag": "BUTTON",
        },
        "pronunciation button is icon-only (speaker + default R keycap, no text) with an accessible tooltip",
        say_meta,
    )
    n0 = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, n0, "/static/audio/zhonga-001.mp3")
    st = btn_state(page, n0, "#say-btn")
    check(not st["paused"] and st["cls"], "click plays zhonga-001.mp3, button marked playing", st)
    wait_audio_ended(page, n0)
    page.wait_for_function("() => !document.querySelector('#say-btn').classList.contains('is-playing')", timeout=5000)
    check(page.locator("#toast-stack .toast", has_text="Не удалось воспроизвести аудио").count() == 0, "no audio error toast")

    # Example sentence recording: its own MP3 and its own button state.
    n1 = audio_count(page)
    check(n1 == n0 + 1, "one Audio object per recording")
    page.click("#example-say-btn")
    wait_audio_new(page, n1, "/static/audio/examples/example-001.mp3")
    ex_state = page.evaluate(
        """([i]) => ({
            paused: window.__audios[i].paused,
            rate: window.__audios[i].playbackRate,
            ex: document.querySelector('#example-say-btn').classList.contains('is-playing'),
            word: document.querySelector('#say-btn').classList.contains('is-playing'),
        })""",
        [n1],
    )
    check(not ex_state["paused"] and ex_state["ex"] and not ex_state["word"], "example audio plays example-001.mp3 with its own playing state", ex_state)
    check(abs(ex_state["rate"] - 0.75) < 1e-9, "example sentence plays at the default 0.75x speed", ex_state)
    wait_audio_ended(page, n1)
    page.wait_for_function("() => !document.querySelector('#example-say-btn').classList.contains('is-playing')", timeout=5000)

    # Replay the word, then press Q while it is playing.
    n2 = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, n2, "/static/audio/zhonga-001.mp3")
    page.evaluate("(i) => { window.__audios[i].playbackRate = 0.25; }", n2)
    st = btn_state(page, n2, "#say-btn")
    check(not st["paused"] and st["cls"], "word audio replays and is marked as playing", st)
    page.keyboard.press("q")
    wait_exact(page, ".flash-hanzi-front", c2["hanzi"])
    stopped = page.evaluate(
        """([i]) => ({
            paused: window.__audios[i].paused, ended: window.__audios[i].ended,
            say: document.querySelectorAll('#say-btn').length, ctx: document.querySelectorAll('#context-block').length,
        })""",
        [n2],
    )
    check(stopped["paused"] and not stopped["ended"] and stopped["say"] == 0 and stopped["ctx"] == 0, "rating Q stops the pronunciation and advances to the next card", stopped)
    check(
        page.locator("#undo-rating").is_enabled()
        and "(Ctrl+Z)" in (page.locator("#undo-rating").get_attribute("title") or ""),
        "after the first rating the visible undo button becomes enabled with a Ctrl+Z tooltip",
        page.locator("#undo-rating").get_attribute("title"),
    )
    check(text(page, ".flash-hanzi-front") == "一下" and page.locator(".flash-hanzi-front .hz-char").count() == 2, "next card starts from the question side with hanzi 一下")
    check(page.locator(".flash-back").count() == 0 and page.locator("#anki-answer-form").count() == 1, "rating returns to the pinyin question side")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked] .hz-char').count() == 2 and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "false",
        "the hanzi lock resets to locked on the next card",
    )
    check(page.locator("#anki-pinyin").input_value() == "", "pinyin input is empty for the next card")
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Again requeues the card (counter stays 300)", text(page, ".train-count"))
    c1_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[1]
    c1_w, c1_a = c1_db["modes"]["writing"], c1_db["modes"]["anki"]
    check(
        c1_w["state"] == "new" and c1_w["reps"] == 0 and c1_w["due_at"] == 0,
        "DB modes: card 1 Writing stays new after an Anki rating",
        c1_w,
    )
    check(
        c1_a["state"] == "learning" and c1_a["reps"] == 1 and c1_a["remaining_steps"] == 2
        and c1_a["interval_days"] == 0 and abs(c1_a["ease"] - 2.5) < 1e-9,
        "DB: Anki card 1 is on the first learning step after Again (reps 1)",
        c1_a,
    )
    delta = c1_a["due_at"] - int(time.time() * 1000)
    check(20 * 1000 < delta <= 60 * 1000, "DB: Anki card 1 due in ~1 minute", delta)
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 1 and revs[0]["card_id"] == c1["id"] and revs[0]["mode"] == "anki"
        and revs[0]["rating"] == "again" and revs[0]["was_new"] == 1 and revs[0]["revealed"] == 1,
        "DB: review 1 = again via Anki flashcard (mode anki, revealed)",
        revs,
    )
    check(revs[0]["hanzi_ok"] is None and revs[0]["pinyin_ok"] == 1, "DB: flashcard review stores hanzi NULL and correct pinyin_ok=1", revs[0])

    # Card 2: Space from the focused pinyin field never types a space; it reveals
    # the answer (no pinyin -> the single "не введён" state lives in the comparison).
    pin_anki = page.locator("#anki-pinyin")
    pin_anki.click()
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    check(text(page, ".flash-hanzi-front") == "一下" and page.locator(".flash-hanzi-front .hz-char").count() == 2, "card 2 hanzi 一下 with two clickable chars")
    check(text(page, ".flash-ru") == c2["ru"], "card 2 Russian translation on the back", text(page, ".flash-ru"))
    check(text(page, ".answer-pinyin") == "yī xià", "card 2 answer pinyin yī xià")
    check(
        page.locator("#flash-back .verdict-row").count() == 0
        and page.locator("#flash-back .verdict").count() == 0
        and norm(page.locator("#flash-back").inner_text()).count("не введён") == 1,
        "empty Anki pinyin has no duplicate verdict chip next to the comparison",
        norm(page.locator("#flash-back").inner_text()),
    )
    compare2 = page.evaluate(
        """() => {
            const user = document.querySelector('#flash-back .answer-compare .compare-item.is-user');
            const correct = document.querySelector('#flash-back .answer-compare .compare-item.is-correct');
            const mine = user && user.querySelector('.answer-mine');
            return {
                status: user ? user.dataset.status : null,
                label: user && user.querySelector('.compare-label') ? user.querySelector('.compare-label').textContent.trim() : null,
                mine: mine ? mine.textContent.trim() : null,
                empty: !!(mine && mine.classList.contains('is-empty')),
                correct: correct && correct.querySelector('.answer-pinyin') ? correct.querySelector('.answer-pinyin').textContent.trim() : null,
            };
        }"""
    )
    check(
        compare2 == {"status": "bad", "label": "Ваш ответ", "mine": "не введён", "empty": True, "correct": "yī xià"},
        "empty Anki answer stays visible as «не введён» with the bad status next to the correct reading",
        compare2,
    )
    check(text(page, ".context-hanzi") == c2["example"]["hanzi"], "card 2 context sentence", text(page, ".context-hanzi"))
    targets2 = page.eval_on_selector_all(
        ".context-hanzi .hz-char.is-target",
        "els => els.map(e => ({ch: e.dataset.hz, word: e.dataset.word, text: e.textContent}))",
    )
    check(
        targets2 == [
            {"ch": "一", "word": "一下", "text": "一"},
            {"ch": "下", "word": "一下", "text": "下"},
        ],
        "both characters of the studied word 一下 are separate highlighted buttons carrying the word",
        targets2,
    )
    check(text(page, ".context-hanzi") == c2["example"]["hanzi"], "context sentence text is unchanged by the individual word buttons")
    check(text(page, ".context-pinyin") == c2["example"]["pinyin"] and text(page, ".context-ru") == c2["example"]["ru"], "card 2 context pinyin and translation")
    page.keyboard.press("e")
    wait_exact(page, ".flash-hanzi-front", c3["hanzi"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good keeps card 2 on its learning step (counter stays 300)", text(page, ".train-count"))
    c2_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[2]
    c2_w, c2_a = c2_db["modes"]["writing"], c2_db["modes"]["anki"]
    check(
        c2_a["state"] == "learning" and c2_a["reps"] == 1 and c2_a["remaining_steps"] == 1
        and c2_a["interval_days"] == 0
        and c2_w["state"] == "new" and c2_w["reps"] == 0,
        "DB modes: Anki card 2 moved to the 10-minute learning step after Good, Writing card 2 stays new",
        (c2_w["state"], c2_a),
    )
    c2_delta = c2_a["due_at"] - int(time.time() * 1000)
    check(8 * 60 * 1000 < c2_delta <= 10 * 60 * 1000, "DB: Anki card 2 due in ~10 minutes", c2_delta)
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 2 and revs[1]["card_id"] == c2["id"] and revs[1]["mode"] == "anki"
        and revs[1]["rating"] == "good" and revs[1]["revealed"] == 1,
        "DB: review 2 = good via Anki flashcard (mode anki)",
        revs[-1],
    )
    check(revs[1]["hanzi_ok"] is None and revs[1]["pinyin_ok"] == 0, "DB: review 2 stores hanzi NULL, empty pinyin = 0", revs[1])

    # Card 3: pasted spaces are stripped (yi4 xie1 -> yìxiē, wrong tone);
    # then context-drilldown into 果 -> 田 and back.
    pin_anki = page.locator("#anki-pinyin")
    pin_anki.fill("yi4 xie1")
    check(
        pin_anki.input_value() == "yìxiē" and " " not in pin_anki.input_value(),
        "card 3 strips inserted spaces and converts yi4 xie1 -> yìxiē (no spaces)",
        pin_anki.input_value(),
    )
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    check(text(page, ".flash-hanzi-front") == "一些" and text(page, ".flash-ru") == c3["ru"], "card 3 answer 一些 / translation shown by the button")
    check(text(page, ".answer-pinyin") == "yī xiē", "card 3 correct pinyin yī xiē")
    verdicts = norm(text(page, "#flash-back .verdict-row"))
    check(verdicts == "Пиньинь: неверный тон" and page.locator("#flash-back .verdict.warn").count() == 1, "wrong tone gets the tone verdict", verdicts)
    compare3 = page.evaluate(
        """() => {
            const user = document.querySelector('#flash-back .answer-compare .compare-item.is-user');
            const correct = document.querySelector('#flash-back .answer-compare .compare-item.is-correct');
            const mine = user && user.querySelector('.answer-mine');
            return {
                status: user ? user.dataset.status : null,
                mine: mine ? mine.textContent.trim() : null,
                empty: !!(mine && mine.classList.contains('is-empty')),
                correct: correct && correct.querySelector('.answer-pinyin') ? correct.querySelector('.answer-pinyin').textContent.trim() : null,
            };
        }"""
    )
    check(
        compare3 == {"status": "warn", "mine": "yìxiē", "empty": False, "correct": "yī xiē"},
        "wrong-tone Anki answer is kept in the comparison with the warn status",
        compare3,
    )
    check(text(page, ".context-hanzi") == c3["example"]["hanzi"] and text(page, ".context-ru") == c3["example"]["ru"], "card 3 context")
    targets3 = page.eval_on_selector_all(
        ".context-hanzi .hz-char.is-target",
        "els => els.map(e => ({ch: e.dataset.hz, word: e.dataset.word, text: e.textContent}))",
    )
    check(
        targets3 == [
            {"ch": "一", "word": "一些", "text": "一"},
            {"ch": "些", "word": "一些", "text": "些"},
        ],
        "card 3 studied word 一些 is two highlighted clickable characters carrying the word",
        targets3,
    )
    # Clicking 一 inside 一些 shows the meaning of 一些 first, then 一's own composition.
    page.click('.context-hanzi .hz-char.is-target[data-hz="一"]')
    wait_exact(page, "#components-title", "Слово 一些")
    wait_exact(page, ".components-modal .comp-hero-char", "一")
    check(
        text(page, ".comp-word-card-hanzi") == "一些"
        and text(page, ".comp-word-card-pinyin") == "yī xiē"
        and "немного, несколько" in text(page, ".comp-word-card-meaning")
        and norm(text(page, ".comp-char-label")).casefold() == "иероглиф 一",
        "clicking 一 inside the studied word 一些 shows the word meaning above 一's composition",
        (text(page, ".comp-word-card-meaning"), text(page, ".comp-char-label")),
    )
    check(
        page.locator(".comp-hero-pinyin").count() == 1 and text(page, ".comp-hero-pinyin") == "yī"
        and "один" in text(page, ".comp-hero-meaning")
        and norm(text(page, ".comp-atomic")) == "Иероглиф не делится на части — это цельный знак.",
        "below the word 一些 the character 一 keeps its own pinyin, meaning and atomic note",
    )
    check(page.locator("#comp-back").count() == 0, "word+character modal opened from the sentence has no back link")
    page.click("#comp-word-all")
    wait_exact(page, "#components-title", "Состав слова 一些")
    wait_exact(page, ".components-modal .comp-word-item .comp-hero-char", "一")
    word_heroes = page.eval_on_selector_all(
        ".components-modal .comp-word-item .comp-hero-char", "els => els.map(e => e.textContent)"
    )
    check(word_heroes == ["一", "些"], "word modal shows the composition of both characters at once", word_heroes)
    check(page.locator(".components-modal .comp-word-item").count() == 2, "word modal has two character sections")
    labels = page.eval_on_selector_all(".components-modal .comp-word-label", "els => els.map(e => e.textContent.trim())")
    check(labels == ["Иероглиф 1 из 2", "Иероглиф 2 из 2"], "word modal labels each character section", labels)
    word_pinyins = page.eval_on_selector_all(
        ".components-modal .comp-word-item .comp-hero-pinyin", "els => els.map(e => e.textContent)"
    )
    check(word_pinyins == ["yī", "xiē"], "both characters in the word modal have pinyin", word_pinyins)
    check_formula(page, "⿱此二", "second character in the word modal shows its own composition formula")
    check(norm(text(page, "#comp-back")) == "← Назад к «一»", "word modal opened from 一 links back to the context character", text(page, "#comp-back"))
    # Drilling into a part from the word modal and coming back to the word.
    first_part = page.locator(".components-modal .comp-card").first
    first_part_ch = first_part.get_attribute("data-hz")
    first_part.click()
    wait_exact(page, ".components-modal .comp-hero-char", first_part_ch)
    check(text(page, "#components-title") == "Состав иероглифа", "a part of the word opens its own single-character composition")
    check(norm(text(page, "#comp-back")) == "← Назад к «一些»", "part opened from the word modal links back to the word", text(page, "#comp-back"))
    page.click("#comp-back")
    wait_exact(page, "#components-title", "Состав слова 一些")
    wait_exact(page, ".components-modal .comp-word-item .comp-hero-char", "一")
    check(page.locator(".comp-word-item").count() == 2 and comp_cards(page) == ["此", "二"], "back returns to the word view with both characters")
    check(norm(text(page, "#comp-back")) == "← Назад к «一»", "word view keeps the link back to the context character")
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible() and text(page, ".flash-hanzi-front") == "一些", "closing the word modal keeps the flashcard")
    page.click('.context-hanzi .hz-char[data-hz="果"]')
    wait_exact(page, "#components-title", "Слово 水果")
    wait_exact(page, ".components-modal .comp-hero-char", "果")
    check(
        text(page, ".comp-word-card-hanzi") == "水果"
        and text(page, ".comp-word-card-pinyin") == "shuǐ guǒ"
        and text(page, ".comp-word-card-meaning") == "фрукты"
        and norm(text(page, ".comp-char-label")).casefold() == "иероглиф 果",
        "clicking 果 shows the meaning of the context word 水果 above 果's composition",
        (text(page, ".comp-word-card-meaning"), text(page, ".comp-char-label")),
    )
    check(text(page, ".comp-hero-pinyin") == "guǒ" and "фрукты" in text(page, ".comp-hero-meaning"), "果 hero: pinyin and Russian meaning")
    rad = norm(text(page, ".comp-hero-radical"))
    check("Ключ (радикал): 木" in rad and "дерево" in rad, "hero shows the radical with its meaning", rad)
    check(text(page, ".comp-section-title") == "ИЗ ЧЕГО СОСТОИТ", "components section title")
    check_formula(page, "⿱田木", "composition formula of 果 shows the top-bottom pictogram and parts 田 木")
    check(text(page, ".comp-op") == "сверху и снизу", "structure operator explained in Russian", text(page, ".comp-op"))
    check(comp_cards(page) == ["田", "木"], "top-level components of 果", comp_cards(page))
    tian_card = norm(text(page, '.comp-card[data-hz="田"]'))
    mu_card = norm(text(page, '.comp-card[data-hz="木"]'))
    check("tián" in tian_card and "поле" in tian_card, "田 card shows pinyin and Russian meaning", tian_card)
    check("mù" in mu_card and "дерево" in mu_card, "木 card shows pinyin and Russian meaning", mu_card)
    check(comp_badges(page, "木") == ["ключ", "состоит из частей"], "木 is marked as the radical and as decomposable", comp_badges(page, "木"))
    check(comp_badges(page, "田") == ["состоит из частей"], "田 is marked as decomposable only", comp_badges(page, "田"))
    check("Нажмите на часть" in text(page, ".comp-hint"), "modal hints that parts can be opened")
    page.click('.comp-card[data-hz="田"]')
    wait_exact(page, ".components-modal .comp-hero-char", "田")
    check_formula(page, "⿵冂土", "drill-down shows the composition of 田")
    check(text(page, ".comp-op") == "обрамление сверху", "drill-down operator label", text(page, ".comp-op"))
    check(comp_cards(page) == ["冂", "土"], "田 consists of 冂 and 土", comp_cards(page))
    check(norm(text(page, "#comp-back")) == "← Назад к «果»", "drill-down shows a back link to the previous character", text(page, "#comp-back"))
    back_card = norm(text(page, '.comp-card[data-hz="冂"]'))
    check("jiōng" in back_card and "широкий" in back_card, "rare component 冂 has pinyin and meaning", back_card)
    page.click("#comp-back")
    wait_exact(page, ".components-modal .comp-hero-char", "果")
    check(
        page.locator("#comp-back").count() == 0 and comp_cards(page) == ["田", "木"]
        and text(page, ".comp-word-card-hanzi") == "水果",
        "back link returns to 果 in the context word 水果",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible() and text(page, ".flash-hanzi-front") == "一些", "closing the drill-down modal keeps the flashcard")
    page.keyboard.press("e")
    wait_exact(page, ".flash-hanzi-front", cards_builtin[4]["hanzi"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good keeps card 3 on its learning step (counter stays 300)", text(page, ".train-count"))
    c3_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[3]
    check(
        c3_db["modes"]["anki"]["state"] == "learning" and c3_db["modes"]["anki"]["reps"] == 1
        and c3_db["modes"]["anki"]["remaining_steps"] == 1 and c3_db["modes"]["anki"]["interval_days"] == 0
        and c3_db["modes"]["writing"]["state"] == "new",
        "DB modes: Anki card 3 is on the 10-minute learning step, Writing card 3 is still new",
        c3_db["modes"],
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 3 and revs[2]["card_id"] == c3["id"] and revs[2]["mode"] == "anki"
        and revs[2]["rating"] == "good" and revs[2]["revealed"] == 1,
        "DB: review 3 = good via Anki flashcard (mode anki)",
        revs[-1],
    )
    check(revs[2]["hanzi_ok"] is None and revs[2]["pinyin_ok"] == 0, "DB: review 3 stores hanzi NULL and wrong-tone pinyin_ok=0", revs[2])
    # The visible undo button in the Anki/Quizlet train bar brings the rated
    # card back revealed; Good repeats the rating and returns to card 4.
    check(page.locator("#undo-rating").is_enabled(), "undo button is enabled after rating card 3 in Anki/Quizlet")
    page.click("#undo-rating")
    wait_exact(page, ".flash-hanzi-front", c3["hanzi"])
    wait_visible(page, "#flash-back")
    anki_btn_undo = {
        "count": norm(text(page, ".train-count")),
        "pinyin": text(page, ".answer-pinyin"),
        "reviews": db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"],
        "undoEnabled": page.locator("#undo-rating").is_enabled(),
    }
    check(
        anki_btn_undo["count"] == "Осталось: 300" and anki_btn_undo["pinyin"] == "yī xiē"
        and anki_btn_undo["reviews"] == 2 and anki_btn_undo["undoEnabled"],
        "clicking the visible undo button in Anki/Quizlet brings card 3 back revealed, deletes its review and keeps earlier undo entries",
        anki_btn_undo,
    )
    page.keyboard.press("e")
    wait_exact(page, ".flash-hanzi-front", cards_builtin[4]["hanzi"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good on the restored Anki card returns to card 4 (counter 300)", text(page, ".train-count"))
    revs_again = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs_again) == 3 and revs_again[2]["card_id"] == c3["id"] and revs_again[2]["mode"] == "anki"
        and revs_again[2]["rating"] == "good" and revs_again[2]["revealed"] == 1,
        "DB: card 3 is re-rated Good via Anki/Quizlet after the button undo",
        revs_again[-1],
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet" and norm(text(page, ".home-question")) == "Выберите колоду",
        "Завершить returns to home with the last chosen variant (Anki/Quizlet) and its deck step",
        text(page, ".home-flow"),
    )

    # ------------------------------------------- 3. Writing SRS: cards 4-6
    log("[3] Writing SRS: own queue, Space reveal, draw 一半, live tones, strict check, context, audio, Q/E, reveal, hanzi modal")
    c4, c5, c6 = cards_builtin[4], cards_builtin[5], cards_builtin[6]
    # Leaving the Anki session kept home on the Anki deck step; Esc goes back
    # to the variant step so Writing can be chosen explicitly.
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    check(page.locator("#home-deck-1").count() == 0, "Esc returns from the Anki deck step to the variant step")
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "Writing deck step crumbs", text(page, ".home-crumbs"))
    check(page.locator("#home-import").count() == 0, "Writing deck step has no import button")
    page.keyboard.press("1")
    wait_exact(page, ".prompt-text", c1["ru"])
    check(page.locator(".type-badge.is-writing").count() == 1 and text(page, ".type-badge") == "Writing", "type badge Writing")
    check(page.locator(".mode-badge").count() == 0, "no mode badge in Writing")
    train_bar_w = norm(text(page, ".train-bar"))
    check("По расписанию" not in train_bar_w and "Свободная" not in train_bar_w, "Writing train bar has no mode words", train_bar_w)
    check(
        norm(text(page, ".train-count")) == "Осталось: 300",
        "Writing has its own queue: 300 cards despite Anki progress on cards 1-3",
        text(page, ".train-count"),
    )
    check(text(page, ".train-deck") == "HSK 1 · HSKStory", "Writing train bar shows the deck title")
    check(page.locator("#undo-rating").is_disabled(), "a fresh Writing session starts with the undo button disabled")
    check(page.locator(".cell-canvas").count() == 1, "Writing card 1 一 has one cell")
    check(
        page.locator("#reveal-btn").count() == 0
        and page.locator("#check-btn").is_visible()
        and page.locator("#check-btn").is_enabled()
        and page.locator("#pinyin-input").input_value() == "",
        "Writing has no «Показать ответ» button and «Проверить» is enabled with empty pinyin",
    )
    # Spy on HanziWriter.animateCharacter so the P replay hotkey can be
    # verified by an actual animation call later.
    page.evaluate(
        """() => {
            if (!window.HanziWriter || window.__kaiReplaySpy) return;
            const orig = window.HanziWriter.create;
            window.__kaiReplayCalls = 0;
            window.HanziWriter.create = function () {
                const writer = orig.apply(this, arguments);
                if (writer && typeof writer.animateCharacter === 'function') {
                    const animate = writer.animateCharacter.bind(writer);
                    writer.animateCharacter = function () {
                        window.__kaiReplayCalls += 1;
                        return animate.apply(null, arguments);
                    };
                }
                return writer;
            };
            window.__kaiReplaySpy = true;
        }"""
    )
    check(
        text(page, "#hint-btn .tool-key") == "H"
        and page.locator("#hint-btn").get_attribute("title") == "Показать подсказку по штрихам (H)"
        and text(page, "#undo-stroke .tool-key") == "Z"
        and page.locator("#undo-stroke").get_attribute("title") == "Отменить последний штрих (Z)"
        and text(page, "#clear-all .tool-key") == "Delete"
        and page.locator("#clear-all").get_attribute("title") == "Очистить все клетки (Delete)",
        "Writing tool buttons show their default hotkey keycaps and tooltips H / Z / Delete",
    )
    # The Delete hotkey clears every drawn cell during the answer step.
    draw_char(page, 0, "一")
    check(page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1 and page.locator("#clear-all").is_enabled(), "stroke drawn before testing the Delete hotkey")
    page.keyboard.press("Delete")
    check(
        page.locator(".cell-box.has-strokes").count() == 0
        and page.locator("#undo-stroke").is_disabled() and page.locator("#clear-all").is_disabled(),
        "Delete hotkey clears all drawn cells in Writing",
    )

    # Writing: Space in the focused pinyin field does not insert a space and reveals the answer.
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.press("Space")
    wait_visible(page, "#answer-panel")
    check(pin.input_value() == "", "Space is not inserted into the Writing pinyin field", pin.input_value())
    check(
        page.locator(".verdict-row").count() == 0
        and "Ответ показан" not in norm(page.locator("#answer-panel").inner_text()),
        "Space in the Writing pinyin field reveals the answer with no verdict row and no «Ответ показан» label",
    )
    check(text(page, ".answer-hanzi") == "一" and text(page, ".answer-pinyin") == "yī", "Writing card 1 revealed answer 一 / yī")
    # R plays the revealed word recording (same recording as «Прослушать»).
    r_n = audio_count(page)
    page.keyboard.press("r")
    wait_audio_new(page, r_n, "/static/audio/zhonga-001.mp3")
    r_state = btn_state(page, r_n, "#say-btn")
    check(not r_state["paused"] and r_state["cls"], "R shortcut plays the revealed word recording", r_state)
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c2["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Writing counter stays 300 after card 1 Good (card 1 on learning step)", text(page, ".train-count"))
    check(r_state["src"].endswith("/static/audio/zhonga-001.mp3") and page.locator("#say-btn").count() == 0, "rating with E stops the R playback and moves to the next card")
    check(
        page.locator("#undo-rating").is_enabled() and text(page, "#undo-rating kbd.undo-key") == "Ctrl+Z",
        "after card 1 Good the visible undo button in the Writing train bar is enabled",
    )

    # Ctrl+Z undoes the last rating: card 1 comes back revealed, progress and
    # reviews are restored. Clicking the prompt moves focus out of the
    # auto-focused pinyin field. Plain Z now belongs to Writing stroke undo, so
    # it must not undo the rating.
    page.locator(".prompt-text").click()
    page.keyboard.press("z")
    page.wait_for_timeout(150)
    check(
        norm(text(page, ".prompt-text")) == c2["ru"]
        and page.locator("#answer-panel").count() == 0
        and page.locator("#undo-rating").is_enabled(),
        "Z outside the pinyin field no longer undoes the Writing rating (Z is the stroke-undo key)",
    )
    page.keyboard.press("Control+z")
    wait_exact(page, ".prompt-text", c1["ru"])
    wait_visible(page, "#answer-panel")
    undo_state = page.evaluate(
        """() => ({
            count: document.querySelector('.train-count').textContent.replace(/\\s+/g, ' ').trim(),
            answer: document.querySelector('.answer-hanzi') ? document.querySelector('.answer-hanzi').textContent.trim() : null,
            disabled: Array.from(document.querySelectorAll('[data-rating]')).map(b => b.disabled),
            undoDisabled: document.querySelector('#undo-rating').disabled,
        })"""
    )
    writing_reviews_after_undo = db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"]
    check(
        undo_state["count"] == "Осталось: 300" and undo_state["answer"] == "一"
        and undo_state["disabled"] == [False, False] and undo_state["undoDisabled"]
        and writing_reviews_after_undo == 0,
        "Ctrl+Z undoes the Writing rating: card 1 is back revealed with 300 left, no Writing review row and the undo button disabled again",
        (undo_state, writing_reviews_after_undo),
    )
    c1_after_undo = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[1]
    check(
        c1_after_undo["modes"]["writing"]["state"] == "new" and c1_after_undo["modes"]["writing"]["reps"] == 0
        and c1_after_undo["modes"]["writing"]["last_review_at"] is None,
        "undo restores card 1 Writing progress to new",
        c1_after_undo["modes"]["writing"],
    )
    # With an empty undo stack Ctrl+Z does nothing and keeps the revealed card.
    page.keyboard.press("Control+z")
    page.wait_for_timeout(150)
    check(
        norm(text(page, ".prompt-text")) == c1["ru"] and page.locator("#answer-panel").count() == 1
        and norm(text(page, ".train-count")) == "Осталось: 300",
        "Ctrl+Z with nothing left to undo keeps the current revealed card",
    )
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c2["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good again advances to card 2 with the counter at 300", text(page, ".train-count"))
    # The visible undo button does the same: card 1 comes back revealed and the
    # button disables itself while the undo stack is empty; Good repeats the rating.
    check(page.locator("#undo-rating").is_enabled(), "undo button is enabled again after re-rating card 1")
    page.click("#undo-rating")
    wait_exact(page, ".prompt-text", c1["ru"])
    wait_visible(page, "#answer-panel")
    btn_undo = {
        "count": norm(text(page, ".train-count")),
        "answer": text(page, ".answer-hanzi"),
        "undoDisabled": page.locator("#undo-rating").is_disabled(),
        "reviews": db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"],
    }
    check(
        btn_undo == {"count": "Осталось: 300", "answer": "一", "undoDisabled": True, "reviews": 0},
        "clicking «Отменить оценку» returns card 1 revealed, removes its review and disables the button on an empty stack",
        btn_undo,
    )
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c2["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good after the button undo returns to card 2 (counter 300)", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c3["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Writing counter stays 300 after card 2 Good (card 2 on learning step)", text(page, ".train-count"))
    # Ctrl+Z also undoes while the auto-focused pinyin field is empty:
    # card 2 returns revealed, then Good repeats the same path.
    page.wait_for_function("() => document.activeElement && document.activeElement.id === 'pinyin-input'", timeout=3000)
    page.keyboard.press("Control+z")
    wait_exact(page, ".prompt-text", c2["ru"])
    wait_visible(page, "#answer-panel")
    writing_after_ctrl_z = db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"]
    check(
        norm(text(page, ".train-count")) == "Осталось: 300" and writing_after_ctrl_z == 1,
        "Ctrl+Z undoes card 2 Good and brings card 2 back revealed (counter 300)",
        (norm(text(page, ".train-count")), writing_after_ctrl_z),
    )
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c3["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good on the restored card 2 returns to card 3 (counter 300)", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c4["ru"])
    check(page.locator(".mode-badge").count() == 0, "no mode badge in Writing card 4")
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Writing queue reaches card 4 with cards 1-3 on learning steps (300 left)", text(page, ".train-count"))
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 6
        and [(r["card_id"], r["mode"], r["rating"], r["revealed"], r["was_new"]) for r in revs[3:]]
        == [(c1["id"], "writing", "good", 1, 1), (c2["id"], "writing", "good", 1, 1), (c3["id"], "writing", "good", 1, 1)],
        "DB: reviews 4-6 are revealed Writing passes for cards 1-3 (mode writing)",
        revs[3:],
    )
    check(
        all(r["hanzi_ok"] is None and r["pinyin_ok"] is None for r in revs[3:]),
        "DB: revealed Writing passes store no per-skill verdicts",
        revs[3:],
    )
    c3_w = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[3]
    check(
        c3_w["modes"]["writing"]["state"] == "learning" and c3_w["modes"]["writing"]["reps"] == 1
        and c3_w["modes"]["writing"]["remaining_steps"] == 1 and c3_w["modes"]["writing"]["interval_days"] == 0
        and c3_w["modes"]["anki"]["state"] == "learning" and c3_w["modes"]["anki"]["reps"] == 1
        and c3_w["modes"]["anki"]["remaining_steps"] == 1,
        "DB modes: card 3 has independent Writing and Anki learning progress",
        c3_w["modes"],
    )
    check(page.locator(".cell-canvas").count() == 2, "card 4 一半 has two cells")
    check(text(page, ".cell-badge") == "", "no cell badge before checking")
    cell = page.evaluate(
        """() => {
            const c = document.querySelector('.cell');
            const cs = getComputedStyle(c);
            return { bg: cs.backgroundColor, border: cs.borderTopColor };
        }"""
    )
    check(cell["bg"] == "rgb(36, 36, 36)", "drawing cell is dark", cell)

    # 1.4.3: no inline zoom controls in the Writing field; zoom is chosen in
    # Settings → «Письмо» and applied to the cells on return; the fullscreen
    # button expands the drawing area and toggles back.
    zoom_ui_js = """() => {
        const cells = Array.from(document.querySelectorAll('#cells .cell'));
        const rects = cells.map(c => c.getBoundingClientRect());
        const word = document.querySelector('.draw-fullscreen-word');
        return {
            count: cells.length,
            widths: rects.map(r => Math.round(r.width * 100) / 100),
            heights: rects.map(r => Math.round(r.height * 100) / 100),
            inlineControls: document.querySelectorAll('#zoom-out, #zoom-in, #zoom-value').length,
            fullscreen: !!document.querySelector('#write-fullscreen'),
            wordVisible: !!(word && getComputedStyle(word).display !== 'none' && word.getBoundingClientRect().height > 0),
        };
    }"""
    zoom_100 = page.evaluate(zoom_ui_js)
    check(
        zoom_100["count"] == 2 and zoom_100["inlineControls"] == 0 and zoom_100["fullscreen"]
        and not zoom_100["wordVisible"]
        and zoom_100["widths"][0] == zoom_100["widths"][1]
        and abs(zoom_100["widths"][0] - zoom_100["heights"][0]) < 0.5,
        "Writing has no inline zoom controls: 100% by default, both cells square, fullscreen button present",
        zoom_100,
    )
    page.click("#write-fullscreen")
    fs_state = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const rect = area.getBoundingClientRect();
            const word = document.querySelector('.draw-fullscreen-word');
            const cellRects = Array.from(document.querySelectorAll('#cells .cell')).map(c => {
                const r = c.getBoundingClientRect();
                const cv = c.querySelector('canvas');
                return {w: Math.round(r.width * 100) / 100, h: Math.round(r.height * 100) / 100,
                        left: Math.round(r.left), top: Math.round(r.top), bottom: Math.round(r.bottom),
                        canvas: cv ? cv.width : 0};
            });
            return {
                active: area.classList.contains('is-fullscreen'),
                body: document.body.classList.contains('write-fullscreen-open'),
                fixed: getComputedStyle(area).position,
                full: Math.round(rect.width) === window.innerWidth && Math.round(rect.height) === window.innerHeight,
                wordVisible: getComputedStyle(word).display !== 'none' && word.getBoundingClientRect().height > 0,
                word: word.textContent.trim(),
                pressed: document.querySelector('#write-fullscreen').getAttribute('aria-pressed'),
                cellRects,
                scrollW: area.scrollWidth, clientW: area.clientWidth,
                scrollH: area.scrollHeight, clientH: area.clientHeight,
                vw: window.innerWidth, vh: window.innerHeight,
            };
        }"""
    )
    fs_cells = fs_state["cellRects"]
    check(
        fs_state["active"] and fs_state["body"] and fs_state["fixed"] == "fixed" and fs_state["full"]
        and fs_state["wordVisible"] and fs_state["word"] == c4["ru"] and fs_state["pressed"] == "true"
        and len(fs_cells) == 2
        and fs_cells[0]["w"] == fs_cells[1]["w"] and fs_cells[0]["top"] == fs_cells[1]["top"]
        and all(abs(c["w"] - c["h"]) < 0.5 for c in fs_cells)
        and fs_cells[0]["w"] > zoom_100["widths"][0] * 2.5
        and all(c["left"] >= 0 and c["bottom"] <= fs_state["vh"] + 1 for c in fs_cells)
        and fs_state["scrollH"] <= fs_state["clientH"] + 1
        and fs_state["scrollW"] <= fs_state["clientW"] + 1
        and all(c["canvas"] >= 1024 for c in fs_cells),
        "fullscreen button fills the viewport with a grid of maximized crisp square cells and the word prompt",
        fs_state,
    )
    page.click("#write-fullscreen")
    fs_closed = page.evaluate(zoom_ui_js)
    check(
        page.evaluate(
            "() => !document.querySelector('#draw-area').classList.contains('is-fullscreen')"
            " && !document.body.classList.contains('write-fullscreen-open')"
            " && Array.from(document.querySelectorAll('.cell-canvas')).every(c => c.width === 512 && c.height === 512)"
        )
        and not fs_closed["wordVisible"]
        and abs(fs_closed["widths"][0] - zoom_100["widths"][0]) < 0.5,
        "second click on the fullscreen button restores the normal Writing layout and 512px canvases",
        fs_closed,
    )
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    page.select_option("#set-write-zoom", "150")
    zoom_settings = settings_with(card_order="forward", write_zoom=150)
    check(
        wait_settings(zoom_settings) == zoom_settings,
        "Settings → «Письмо» changes the Writing zoom to 150%",
        api("/api/settings"),
    )
    nav(page, "train")
    wait_visible(page, "#cells")
    zoom_150 = page.evaluate(zoom_ui_js)
    check(
        zoom_150["count"] == 2
        and abs(zoom_150["widths"][0] / zoom_100["widths"][0] - 1.5) < 0.01
        and abs(zoom_150["widths"][0] - zoom_150["heights"][0]) < 0.5,
        "150% from Settings enlarges both Writing cells and keeps them square",
        zoom_150,
    )
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    page.select_option("#set-write-zoom", "100")
    zoom_back_settings = settings_with(card_order="forward")
    check(
        wait_settings(zoom_back_settings) == zoom_back_settings,
        "Writing zoom reset to 100% in Settings",
        api("/api/settings"),
    )
    nav(page, "train")
    wait_visible(page, "#cells")
    zoom_reset = page.evaluate(zoom_ui_js)
    check(
        abs(zoom_reset["widths"][0] - zoom_100["widths"][0]) < 0.5
        and abs(zoom_reset["heights"][0] - zoom_100["heights"][0]) < 0.5,
        "returning to Writing applies 100% zoom again",
        zoom_reset,
    )

    # Writing hint: not a mode and without an auto-play timer — every click on
    # "Подсказка" reveals exactly one next stroke in pale SVG layers behind the
    # ink, fetched on demand on the first click.
    hint_btn = page.locator("#hint-btn")
    check(
        hint_btn.count() == 1 and norm(text(page, "#hint-btn")).startswith("Подсказка")
        and text(page, "#hint-btn .tool-key") == "H"
        and hint_btn.is_enabled() and hint_btn.get_attribute("aria-pressed") is None
        and not hint_btn.evaluate("el => el.classList.contains('is-active')")
        and hint_btn.get_attribute("title") == "Показать подсказку по штрихам (H)",
        "Writing has a hint action button (not a toggle), ready by default with its H keycap",
    )
    hint_initial = page.evaluate(
        """() => ({
            htmls: Array.from(document.querySelectorAll('.cell-hint')).map(e => e.innerHTML),
            display: getComputedStyle(document.querySelector('.cell-hint')).display,
            hasHint: document.querySelector('#cells').classList.contains('has-hint'),
            hintRequests: performance.getEntriesByType('resource').filter(r => r.name.includes('/api/cards/') && r.name.endsWith('/hint')).length,
            hintDataNames: performance.getEntriesByType('resource')
                .filter(r => r.name.includes('/api/hanzi-data/'))
                .map(r => decodeURIComponent(r.name.split('/api/hanzi-data/')[1])),
        })"""
    )
    check(
        hint_initial["htmls"] == ["", ""] and hint_initial["display"] == "none" and not hint_initial["hasHint"]
        and hint_initial["hintRequests"] == 0 and "半" not in hint_initial["hintDataNames"],
        "cells have empty hidden hint layers and no hint request or hint data for card 4 before asking",
        hint_initial,
    )
    with page.expect_response(lambda r: r.url.endswith(f"/api/cards/{c4['id']}/hint")) as hint_info:
        hint_btn.click()
    hint_response = hint_info.value
    page.wait_for_selector("#cells.has-hint", timeout=5000)
    check(hint_response.status == 200 and hint_response.json() == {"hanzi": "一半"}, "hint endpoint returns only the target hanzi", hint_response.json())
    hint_snap_js = """() => {
        const layers = Array.from(document.querySelectorAll('.cell-hint'));
        const cs = getComputedStyle(layers[0]);
        const m = cs.color.match(/rgba?\\(([^)]+)\\)/);
        const parts = m ? m[1].split(',').map(s => parseFloat(s)) : [];
        const counts = layers.map(l => l.querySelectorAll('svg.hint-svg path').length);
        const btn = document.querySelector('#hint-btn');
        return {
            counts,
            total: counts.reduce((a, b) => a + b, 0),
            svgs: layers.map(l => l.querySelectorAll('svg.hint-svg').length),
            texts: layers.map(l => l.textContent.trim()),
            display: cs.display,
            alpha: parts.length === 4 ? parts[3] : 1,
            layerPE: cs.pointerEvents,
            title: btn.title,
            disabled: btn.disabled,
            pressed: btn.getAttribute('aria-pressed'),
            active: btn.classList.contains('is-active'),
        };
    }"""
    hint_first = page.evaluate(hint_snap_js)
    check(hint_first["counts"] == [1, 0] and hint_first["total"] == 1, "first click shows exactly one stroke in the first cell", hint_first)
    check(hint_first["svgs"] == [1, 1] and hint_first["texts"] == ["", ""], "both cells hold empty stroke layers (no full-glyph text)", hint_first)
    check(
        hint_first["display"] == "flex" and hint_first["disabled"] is False and hint_first["pressed"] is None
        and hint_first["active"] is False and hint_first["title"] == "Показать следующую черту (H)",
        "hint layers become visible, while the button stays an enabled action offering the next stroke",
        hint_first,
    )
    check(hint_first["layerPE"] == "none", "hint layer does not intercept pointer input", hint_first)
    check(0 < hint_first["alpha"] < 0.3, "hint strokes are pale so own ink stays readable", hint_first["alpha"])
    # No auto-play: waiting longer than the old 600 ms step adds nothing.
    page.wait_for_timeout(900)
    hint_wait = page.evaluate(hint_snap_js)
    check(hint_wait["counts"] == [1, 0] and hint_wait["total"] == 1, "hint does not auto-play: waiting after a click adds no strokes", hint_wait)
    # The H hotkey reveals the next stroke just like clicking «Подсказка».
    page.keyboard.press("h")
    hint_second = page.evaluate(hint_snap_js)
    check(hint_second["counts"] == [1, 1] and hint_second["total"] == 2, "H hotkey shows the second stroke (first stroke of the second cell)", hint_second)
    page.wait_for_timeout(900)
    hint_second_wait = page.evaluate(hint_snap_js)
    check(hint_second_wait["counts"] == [1, 1] and hint_second_wait["total"] == 2, "waiting after the H step adds no strokes either", hint_second_wait)
    # Four more clicks reveal the remaining strokes of 半 one per click: 1 + 5 = 6.
    for _ in range(4):
        hint_btn.click()
    hint_done = page.evaluate(hint_snap_js)
    check(hint_done["counts"] == [1, 5] and hint_done["total"] == 6 and hint_done["texts"] == ["", ""], "each click adds one stroke: 1 + 5 = 6 strokes of 一半 after six clicks", hint_done)
    check(
        hint_done["disabled"] is True and hint_done["title"] == "Все черты подсказки показаны",
        "after the last stroke the hint button becomes inactive and says all strokes are shown",
        hint_done,
    )
    page.evaluate("() => document.querySelector('#hint-btn').click()")
    page.wait_for_timeout(200)
    hint_clicks_after_done = page.evaluate(hint_snap_js)
    check(hint_clicks_after_done["counts"] == [1, 5] and hint_clicks_after_done["total"] == 6, "extra clicks after all strokes are shown do not change the layers", hint_clicks_after_done)
    hint_requests_once = page.evaluate(
        "() => performance.getEntriesByType('resource').filter(r => r.name.includes('/api/cards/') && r.name.endsWith('/hint')).length"
    )
    check(hint_requests_once == 1, "hint data is requested once on the first click, not on every stroke", hint_requests_once)
    draw_char(page, 0, "一")
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1 and page.locator("#cells.has-hint").count() == 1,
        "drawing works over the hint layer and keeps it visible",
    )
    # The test stroke was drawn over the hint: "Очистить" clears only the ink,
    # the revealed hint strokes stay in place.
    check(page.locator("#clear-all").is_enabled(), "clear-all is enabled after drawing over the hint")
    page.click("#clear-all")
    check(page.locator(".cell-box.has-strokes").count() == 0, "clear-all removes strokes drawn over the hint")
    hint_after_clear = page.evaluate(hint_snap_js)
    check(
        page.locator("#cells.has-hint").count() == 1 and hint_after_clear["counts"] == [1, 5]
        and hint_after_clear["disabled"] is True,
        "clear-all keeps the revealed hint strokes and the inactive hint button",
        hint_after_clear,
    )

    check(
        page.locator("#undo-stroke kbd.tool-key").count() == 1
        and text(page, "#undo-stroke kbd.tool-key") == "Z"
        and page.locator("#undo-stroke").get_attribute("title") == "Отменить последний штрих (Z)",
        "undo-stroke button shows the Z hotkey in its label and tooltip",
    )
    draw_char(page, 0, "一")
    check(page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1, "cell 0 marked as having strokes")
    check(page.locator("#undo-stroke").is_enabled() and page.locator("#clear-all").is_enabled(), "undo and clear enabled after drawing")
    page.click("#undo-stroke")
    check(page.locator('.cell-box[data-cell="0"].has-strokes').count() == 0 and page.locator("#undo-stroke").is_disabled(), "undo removed the stroke")
    # Z hotkey removes the last drawn stroke (focus is outside the pinyin input).
    draw_char(page, 0, "一")
    check(page.locator("#undo-stroke").is_enabled(), "stroke redrawn before testing the Z hotkey")
    page.keyboard.press("z")
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 0
        and page.locator("#undo-stroke").is_disabled() and page.locator("#clear-all").is_disabled(),
        "Z undoes the last drawn stroke in Writing",
    )
    # Z is a pinyin letter: in the focused empty pinyin field it is typed as
    # text and does not undo the stroke.
    draw_char(page, 0, "一")
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.press("z")
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled()
        and pin.input_value() == "z"
        and page.evaluate("() => document.activeElement.id") == "pinyin-input",
        "Z typed into the focused empty pinyin input enters the letter and keeps the stroke",
    )
    pin.fill("")
    draw_char(page, 1, "半")
    check(page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1 and page.locator('.cell-box[data-cell="1"].has-strokes').count() == 1, "stroke redrawn in cell 0 and cell 1 drawn")
    # A non-empty pinyin field keeps native Backspace text editing; strokes stay.
    pin.click()
    page.keyboard.type("ni")
    check(pin.input_value() == "ni", "typing ni into the Writing pinyin field")
    page.keyboard.press("Backspace")
    check(
        pin.input_value() == "n"
        and page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator('.cell-box[data-cell="1"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "Backspace in a non-empty pinyin field deletes text and leaves drawn strokes intact",
    )
    pin.fill("")

    check(pin.get_attribute("placeholder") == "nǐ hǎo", "pinyin placeholder is the neutral example")
    pin.fill("ni3 hao3")
    check(
        pin.input_value() == "nǐhǎo" and " " not in pin.input_value(),
        "Writing pinyin strips spaces even when filled/inserted at once: ni3 hao3 -> nǐhǎo",
        pin.input_value(),
    )
    pin.fill("")
    pin.click()
    page.keyboard.insert_text("yi2ban4")
    check(pin.input_value() == "yíbàn", "continuous numeric pinyin inserted at once converts live: yi2ban4 -> yíbàn", pin.input_value())
    pin.fill("")
    pin.click()
    page.keyboard.type("yi2ban4")
    check(pin.input_value() == "yíbàn", "continuous live tone input without spaces: yi2ban4 -> yíbàn", pin.input_value())
    check(page.locator("#check-btn").is_enabled(), "check button enabled")
    hint_before_check = page.evaluate(hint_snap_js)
    check(
        hint_before_check["counts"] == [1, 5] and hint_before_check["total"] == 6
        and hint_before_check["disabled"] is True,
        "all six revealed strokes stay visible before checking",
        hint_before_check,
    )
    pin.click()
    page.keyboard.press("Enter")  # submit via Enter inside the input
    wait_visible(page, "#answer-panel")
    page.wait_for_timeout(300)
    hint_after_check = page.evaluate(
        """() => ({
            hasHint: document.querySelector('#cells').classList.contains('has-hint'),
            locked: document.querySelector('#cells').classList.contains('is-locked'),
            display: getComputedStyle(document.querySelector('.cell-hint')).display,
            disabled: document.querySelector('#hint-btn').disabled,
            title: document.querySelector('#hint-btn').title,
            paths: document.querySelectorAll('.cell-hint svg.hint-svg path').length,
            svgs: document.querySelectorAll('.cell-hint svg.hint-svg').length,
        })"""
    )
    check(
        hint_after_check == {
            "hasHint": False, "locked": True, "display": "none", "disabled": True,
            "title": "Показать подсказку по штрихам (H)", "paths": 0, "svgs": 0,
        },
        "hint hides, clears and locks its button after checking",
        hint_after_check,
    )
    check(text(page, ".answer-hanzi") == "一半" and text(page, ".answer-pinyin") == "yí bàn", "answer 一半 / yí bàn")
    check(page.locator('.answer-hanzi .hz-char[data-hz="半"]').count() == 1, "Writing answer hanzi is clickable")
    verdicts = norm(text(page, ".verdict-row"))
    check("Иероглифы: верно ✓" in verdicts and "Пиньинь: верно ✓" in verdicts and "Всё верно" in verdicts, "verdict: all ok", verdicts)
    check("!" not in verdicts, "verdict has no exclamation mark", verdicts)
    badge = norm(text(page, '.cell-box[data-cell="0"] .cell-badge'))
    check(badge == "✓ Распознано: 一", "cell 0 badge is a single line", badge)
    check(norm(text(page, '.cell-box[data-cell="1"] .cell-badge')) == "✓ Распознано: 半", "cell 1 badge is a single line")
    check(page.locator(".cell-box.is-correct").count() == 2, "both cells marked correct")
    page.wait_for_selector(".writer-box svg", timeout=15000)
    check(page.locator(".writer-box svg").count() == 2, "two Hanzi Writer stroke-order animations mounted")
    check(page.locator(".cell-badge .cell-sub").count() == 0, "no candidate list text in badge")
    # The answer panel uses the available width: the identity block and
    # verdicts sit beside the stroke-order card, while context and ratings
    # span the full panel underneath.
    panel_layout = page.evaluate(
        """() => {
            const panel = document.querySelector('#answer-panel');
            const rect = (el) => {
                const b = el.getBoundingClientRect();
                return {x: b.x, y: b.y, w: b.width, h: b.height, right: b.right, bottom: b.bottom};
            };
            const top = panel.querySelector('.answer-top');
            const main = panel.querySelector('.answer-main');
            const anim = panel.querySelector('.answer-anim');
            const ctx = panel.querySelector(':scope > .context-block');
            const rating = panel.querySelector(':scope > .rating-row');
            const identity = panel.querySelector('.answer-identity');
            return {
                display: getComputedStyle(top).display,
                columns: getComputedStyle(top).gridTemplateColumns,
                top: rect(top), main: rect(main), anim: rect(anim),
                context: rect(ctx), rating: rect(rating), identity: rect(identity),
                verdictInMain: !!panel.querySelector('.answer-main .verdict-row'),
                pinyinInIdentity: !!identity.querySelector('.answer-pinyin'),
                sayInIdentity: !!identity.querySelector('#say-btn'),
                replayKey: panel.querySelector('#replay-strokes .tool-key') ? panel.querySelector('#replay-strokes .tool-key').textContent.trim() : null,
                replayTitle: panel.querySelector('#replay-strokes') ? panel.querySelector('#replay-strokes').title : null,
                animBg: getComputedStyle(anim).backgroundColor,
            };
        }"""
    )
    check(
        panel_layout["display"] == "grid" and len(panel_layout["columns"].split()) == 2
        and panel_layout["anim"]["x"] >= panel_layout["main"]["right"] - 1
        and abs(panel_layout["anim"]["y"] - panel_layout["main"]["y"]) <= 1
        and abs(panel_layout["anim"]["h"] - panel_layout["main"]["h"]) <= 1
        and panel_layout["verdictInMain"] and panel_layout["pinyinInIdentity"] and panel_layout["sayInIdentity"]
        and abs(panel_layout["context"]["x"] - panel_layout["top"]["x"]) <= 1
        and abs(panel_layout["context"]["w"] - panel_layout["top"]["w"]) <= 1
        and panel_layout["context"]["y"] >= panel_layout["top"]["bottom"] - 1
        and abs(panel_layout["rating"]["w"] - panel_layout["top"]["w"]) <= 1
        and panel_layout["rating"]["y"] >= panel_layout["context"]["bottom"] - 1
        and panel_layout["replayKey"] == "P"
        and panel_layout["replayTitle"] == "Повторить порядок черт (P)",
        "Writing answer panel: identity + verdicts beside the stroke-order card, full-width context and ratings, replay keycap P",
        panel_layout,
    )

    # Context block, word audio and example audio in Writing.
    check(page.locator("#context-block").count() == 1, "Writing answer shows the context block")
    check(text(page, ".context-hanzi") == "我吃了一半的面包。" and text(page, ".context-ru") == "Я съел половину хлеба.", "Writing context sentence and translation")
    targets4 = page.eval_on_selector_all(".context-hanzi .hz-char.is-target", "els => els.map(e => e.dataset.hz).join('')")
    check(targets4 == "一半", "both characters of 一半 are highlighted in the context", targets4)
    check(text(page, ".context-pinyin") == c4["example"]["pinyin"], "Writing context pinyin")
    w_say_meta = sound_button_meta(page, "#say-btn")
    check(
        w_say_meta == {
            "text": "R", "spans": 0, "svg": 1, "key": "R",
            "title": "Прослушать произношение", "aria": "Прослушать произношение", "tag": "BUTTON",
        },
        "Writing pronunciation button is icon-only (speaker + default R keycap, no text)",
        w_say_meta,
    )
    w_ex_meta = sound_button_meta(page, "#example-say-btn")
    check(
        w_ex_meta == {
            "text": "T", "spans": 0, "svg": 1, "key": "T",
            "title": "Прослушать предложение", "aria": "Прослушать предложение", "tag": "BUTTON",
        },
        "Writing example audio button is icon-only (speaker + default T keycap, no text)",
        w_ex_meta,
    )
    zhonga4 = zhonga_link_meta(page)
    check(
        zhonga4 is not None
        and zhonga4["href"] == "https://zhonga.ru/search?q=" + urllib.parse.quote("我吃了一半的面包。", safe="-_.!~*'()")
        and zhonga4["q"] == "我吃了一半的面包。" and zhonga4["target"] == "_blank"
        and zhonga4["text"] == "" and zhonga4["spans"] == 0 and zhonga4["svg"] == 1
        and zhonga4["rectFill"] == "#B3261E"
        and zhonga4["title"] == "Найти это предложение на zhonga.ru",
        "Writing context sentence has an icon-only zhonga.ru button with the whole sentence as q",
        zhonga4,
    )
    check(text(page, '.rate-btn[data-rating="again"] kbd') == "Q" and text(page, '.rate-btn[data-rating="good"] kbd') == "E", "default rating hotkeys Q/E in Writing")

    n0 = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, n0, "/static/audio/zhonga-004.mp3")
    st = btn_state(page, n0, "#say-btn")
    check(not st["paused"] and st["cls"], "Writing pronunciation plays zhonga-004.mp3", st)
    wait_audio_ended(page, n0)
    page.wait_for_function("() => !document.querySelector('#say-btn').classList.contains('is-playing')", timeout=5000)
    check(page.locator("#toast-stack .toast", has_text="Не удалось воспроизвести аудио").count() == 0, "no audio error toast")
    n1 = audio_count(page)
    page.click("#example-say-btn")
    wait_audio_new(page, n1, "/static/audio/examples/example-004.mp3")
    st = btn_state(page, n1, "#example-say-btn")
    check(not st["paused"] and st["cls"], "example sentence plays example-004.mp3", st)
    check(abs(st["rate"] - 0.75) < 1e-9, "Writing sentence audio plays at the default 0.75x speed", st)
    wait_audio_ended(page, n1)
    page.wait_for_function("() => !document.querySelector('#example-say-btn').classList.contains('is-playing')", timeout=5000)

    page.keyboard.press("q")
    wait_exact(page, ".prompt-text", c5["ru"])
    check(page.locator("#answer-panel").count() == 0, "answer panel removed after rating")
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Again keeps card 4 on its 1-minute learning step (counter stays 300)", text(page, ".train-count"))
    check(page.locator(".cell-canvas").count() == 3, "card 5 一点儿 has three cells")
    check(page.locator("#pinyin-input").input_value() == "", "pinyin input reset for next card")
    c4_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[4]
    c4_w, c4_a = c4_db["modes"]["writing"], c4_db["modes"]["anki"]
    check(
        c4_w["state"] == "learning" and c4_w["reps"] == 1 and c4_w["remaining_steps"] == 2
        and c4_w["interval_days"] == 0
        and c4_a["state"] == "new" and c4_a["reps"] == 0,
        "DB modes: Writing card 4 is on the first learning step after Again; Anki card 4 stays new",
        (c4_w, c4_a),
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 7 and revs[6]["card_id"] == c4["id"] and revs[6]["mode"] == "writing"
        and revs[6]["rating"] == "again" and revs[6]["revealed"] == 0,
        "DB: review 7 = again with a drawn Writing answer (mode writing)",
        revs[-1],
    )
    check(revs[6]["hanzi_ok"] == 1 and revs[6]["pinyin_ok"] == 1 and revs[6]["was_new"] == 1, "DB: review 7 stored hanzi_ok=1, pinyin_ok=1", revs[6])

    # Card 5 (一点儿): continuous pinyin without spaces (wrong tone yi1dian1r), rate Good while audio plays.
    draw_char(page, 0, "一")
    draw_char(page, 1, "点")
    draw_char(page, 2, "儿")
    check(page.locator(".cell-box.has-strokes").count() == 3, "all three cells have strokes")
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.type("yi1dian1r")
    check(pin.input_value() == "yīdiānr", "live tone without spaces: yi1dian1r -> yīdiānr", pin.input_value())
    page.click("#check-btn")
    wait_visible(page, "#answer-panel")
    check(text(page, ".answer-hanzi") == "一点儿" and text(page, ".answer-pinyin") == "yī diǎnr", "card 5 answer 一点儿 / yī diǎnr")
    verdicts = norm(text(page, ".verdict-row"))
    check("Иероглифы: верно ✓" in verdicts and "Пиньинь: неверный тон" in verdicts and "Всё верно" not in verdicts, "verdict: hanzi correct, wrong tone reported", verdicts)
    check(page.locator(".cell-box.is-correct").count() == 3, "all three cells marked correct")
    check(text(page, ".context-hanzi") == c5["example"]["hanzi"], "card 5 context sentence in Writing", text(page, ".context-hanzi"))
    check(page.locator("#say-btn").count() == 1, "card 5 answer panel has the pronunciation button")
    n2 = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, n2, "/static/audio/zhonga-005.mp3")
    page.evaluate("(i) => { window.__audios[i].playbackRate = 0.25; }", n2)
    st = btn_state(page, n2, "#say-btn")
    check(not st["paused"] and st["cls"], "card 5 plays zhonga-005.mp3", st)
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", c6["ru"])
    stopped = page.evaluate(
        "([i]) => ({ paused: window.__audios[i].paused, ended: window.__audios[i].ended, say: document.querySelectorAll('#say-btn').length })",
        [n2],
    )
    check(stopped["paused"] and not stopped["ended"] and stopped["say"] == 0, "rating stops the pronunciation mid-playback", stopped)
    check(norm(text(page, ".train-count")) == "Осталось: 300", "counter stays 300 after Good on card 5 (learning step)", text(page, ".train-count"))
    c5_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[5]
    c5_w, c5_a = c5_db["modes"]["writing"], c5_db["modes"]["anki"]
    check(
        c5_w["state"] == "learning" and c5_w["reps"] == 1 and c5_w["remaining_steps"] == 1
        and c5_w["interval_days"] == 0 and c5_a["state"] == "new",
        "DB modes: Writing card 5 moved to the 10-minute learning step after Good, Anki card 5 stays new",
        (c5_w, c5_a["state"]),
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 8 and revs[7]["card_id"] == c5["id"] and revs[7]["mode"] == "writing"
        and revs[7]["rating"] == "good" and revs[7]["revealed"] == 0,
        "DB: review 8 = good with a drawn Writing answer (mode writing)",
        revs[-1],
    )
    check(revs[7]["hanzi_ok"] == 1 and revs[7]["pinyin_ok"] == 0, "DB: review 8 = hanzi_ok 1, pinyin_ok 0", revs[7])

    # Card 6 (七): reveal without grading knowledge, replay audio, open the components modal.
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    check(text(page, ".answer-hanzi") == "七" and text(page, ".answer-pinyin") == "qī", "revealed answer 七 / qī")
    check(
        page.locator("#answer-panel .verdict-row").count() == 0
        and "Ответ показан" not in norm(page.locator("#answer-panel").inner_text()),
        "plain reveal has no verdict row and no «Ответ показан» label",
    )
    check(norm(text(page, ".cell-badge")) == "", "no per-cell badges on plain reveal")
    check(page.locator("#check-btn").is_hidden(), "check button hidden after reveal")
    check(page.locator(".writer-box").count() == 1, "one stroke-order writer for 七")
    check(page.locator("#say-btn").count() == 1, "revealed answer also has the pronunciation button")
    check(text(page, ".context-hanzi") == c6["example"]["hanzi"] and text(page, ".context-ru") == c6["example"]["ru"], "card 6 context in Writing")
    # P replays the stroke-order animation via HanziWriter.animateCharacter.
    page.wait_for_timeout(650)
    replay_before = page.evaluate("() => window.__kaiReplayCalls || 0")
    page.keyboard.press("p")
    page.wait_for_timeout(200)
    replay_after = page.evaluate("() => window.__kaiReplayCalls || 0")
    check(
        page.evaluate("() => !!window.__kaiReplaySpy") and replay_after == replay_before + 1
        and page.locator("#answer-panel").is_visible() and norm(text(page, ".prompt-text")) == c6["ru"],
        "P hotkey replays the stroke-order animation on the revealed Writing card",
        (replay_before, replay_after),
    )

    n3 = audio_count(page)
    replay = page.evaluate(
        """() => new Promise((resolve) => {
            const btn = document.querySelector('#say-btn');
            const before = window.__audios.length;
            btn.click();
            setTimeout(() => {
                const first = window.__audios[window.__audios.length - 1];
                const mid = { created: window.__audios.length - before, paused: first.paused, cls: btn.classList.contains('is-playing'), src: first.currentSrc };
                btn.click();
                setTimeout(() => {
                    const second = window.__audios[window.__audios.length - 1];
                    resolve({ mid, created: window.__audios.length - before, reused: first === second, paused: second.paused, cls: btn.classList.contains('is-playing') });
                }, 60);
            }, 140);
        })"""
    )
    check(
        replay["mid"]["created"] == 1 and not replay["mid"]["paused"] and replay["mid"]["cls"] and replay["mid"]["src"].endswith("/static/audio/zhonga-006.mp3"),
        "reveal audio plays zhonga-006.mp3", replay["mid"],
    )
    check(replay["created"] == 1 and replay["reused"] and not replay["paused"] and replay["cls"], "second click restarts the same recording", replay)
    wait_audio_ended(page, n3)
    page.wait_for_function("() => !document.querySelector('#say-btn').classList.contains('is-playing')", timeout=5000)

    # Clickable answer hanzi opens the composition modal; answers stay intact.
    page.click('.answer-hanzi .hz-char[data-hz="七"]')
    wait_exact(page, ".components-modal .comp-hero-char", "七")
    check_formula(page, "⿻一乚", "clicking a hanzi in the Writing answer opens its composition")
    check(text(page, ".comp-op") == "наложение", "overlay operator label in the Writing answer modal", text(page, ".comp-op"))
    check(comp_cards(page) == ["一", "乚"], "七 consists of 一 and 乚", comp_cards(page))
    check(comp_badges(page, "一") == ["ключ"], "一 is the radical of 七", comp_badges(page, "一"))
    check(text(page, ".comp-hero-pinyin") == "qī" and text(page, ".comp-hero-meaning") == "семь", "components modal shows pinyin and Russian meaning")
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#answer-panel").is_visible() and text(page, ".answer-hanzi") == "七", "closing the components modal keeps the answer panel")

    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", cards_builtin[7]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 300", "counter stays 300 after Good on card 6 (learning step)", text(page, ".train-count"))
    c6_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[6]
    check(
        c6_db["modes"]["writing"]["state"] == "learning" and c6_db["modes"]["writing"]["reps"] == 1
        and c6_db["modes"]["writing"]["remaining_steps"] == 1 and c6_db["modes"]["writing"]["interval_days"] == 0
        and c6_db["modes"]["anki"]["state"] == "new",
        "DB modes: Writing card 6 is on the 10-minute learning step, Anki card 6 stays new",
        c6_db["modes"],
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 9 and revs[8]["card_id"] == c6["id"] and revs[8]["mode"] == "writing"
        and revs[8]["rating"] == "good" and revs[8]["revealed"] == 1,
        "DB: review 9 = revealed (good) in Writing",
        revs[-1],
    )
    check(revs[8]["hanzi_ok"] is None and revs[8]["pinyin_ok"] is None, "DB: review 9 has no per-skill verdict", revs[8])
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing" and text(page, ".home-question") == "Выберите колоду",
        "Завершить after Writing returns to home on the Writing deck step",
        text(page, ".home-flow"),
    )

    # ------------------------------------- 3b. tabs keep the current training
    log("[3b] Tab switching keeps the same card, phase, typed pinyin, strokes and hint (Anki + Writing)")
    # Cards 2-3 (Anki) and 1-6 (Writing) now sit on 10-minute learning steps;
    # push their server-side deadlines out so fresh sessions below do not pick
    # them up depending on how long the smoke run has taken so far.
    extend_learning_deadlines(1)
    # Anki: card 4 一半 is the next new Anki card (Anki cards 1-3 are done, Writing does not leak).
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "Anki deck step before the tab-switch check", text(page, ".home-crumbs"))
    page.keyboard.press("1")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", c4["hanzi"])
    check(norm(text(page, ".train-count")) == "Осталось: 297", "Anki queue starts on card 4 一半 with 297 cards", text(page, ".train-count"))
    pin_anki = page.locator("#anki-pinyin")
    pin_anki.click()
    page.keyboard.type("yi2ban4")
    check(pin_anki.input_value() == "yíbàn", "typed Anki pinyin on card 4: yíbàn", pin_anki.input_value())
    for view in ("cards", "settings", "home", "decks"):
        nav(page, view)
        if view == "cards":
            wait_visible(page, "#cards-deck")
            page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
        elif view == "settings":
            wait_visible(page, "#settings-form")
        elif view == "home":
            wait_home(page)
            check(
                norm(text(page, ".home-crumbs")) == "Anki/Quizlet" and text(page, ".home-question") == "Выберите колоду",
                "home keeps the last chosen Anki/Quizlet variant and its deck step",
                text(page, ".home-flow"),
            )
        else:
            wait_visible(page, ".deck-card")
    nav(page, "train")
    wait_visible(page, "#flashcard")
    page.wait_for_timeout(80)
    restored_anki = page.evaluate(
        """() => ({
            front: document.querySelector('.flash-hanzi-front') ? document.querySelector('.flash-hanzi-front').textContent.trim() : null,
            input: document.querySelector('#anki-pinyin') ? document.querySelector('#anki-pinyin').value : null,
            hasForm: !!document.querySelector('#anki-answer-form'),
            back: !!document.querySelector('#flash-back'),
            count: document.querySelector('.train-count') ? document.querySelector('.train-count').textContent.replace(/\\s+/g, ' ').trim() : null,
            badge: document.querySelector('.type-badge') ? document.querySelector('.type-badge').textContent.trim() : null,
        })"""
    )
    check(
        restored_anki == {"front": "一半", "input": "yíbàn", "hasForm": True, "back": False, "count": "Осталось: 297", "badge": "Anki/Quizlet"},
        "returning to Тренировка restores the same Anki card and typed pinyin on the question side",
        restored_anki,
    )
    # Space outside the input still reveals the answer; then switch tabs again on the revealed side.
    page.click(".train-count")
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    check(text(page, ".flash-hanzi-front") == "一半", "Space outside the input reveals the same card 4")
    verdicts = norm(text(page, "#flash-back .verdict-row"))
    check(verdicts == "Пиньинь: верно ✓", "continuous yíbàn is graded correct against yí bàn", verdicts)
    compare_persist = page.evaluate(
        """() => ({
            user: document.querySelector('#flash-back .compare-item.is-user .answer-mine').textContent.trim(),
            status: document.querySelector('#flash-back .compare-item.is-user').dataset.status,
            correct: document.querySelector('#flash-back .compare-item.is-correct .answer-pinyin').textContent.trim(),
        })"""
    )
    check(
        compare_persist == {"user": "yíbàn", "status": "ok", "correct": "yí bàn"},
        "comparison shows typed yíbàn and correct yí bàn",
        compare_persist,
    )
    nav(page, "cards")
    wait_visible(page, "#cards-deck")
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    nav(page, "train")
    wait_visible(page, "#flash-back")
    page.wait_for_timeout(80)
    restored_back = page.evaluate(
        """() => ({
            front: document.querySelector('.flash-hanzi-front') ? document.querySelector('.flash-hanzi-front').textContent.trim() : null,
            back: !!document.querySelector('#flash-back'),
            user: document.querySelector('#flash-back .compare-item.is-user .answer-mine') ? document.querySelector('#flash-back .compare-item.is-user .answer-mine').textContent.trim() : null,
            correct: document.querySelector('#flash-back .compare-item.is-correct .answer-pinyin') ? document.querySelector('#flash-back .compare-item.is-correct .answer-pinyin').textContent.trim() : null,
            ratings: document.querySelectorAll('#flash-back [data-rating]').length,
        })"""
    )
    check(
        restored_back == {"front": "一半", "back": True, "user": "yíbàn", "correct": "yí bàn", "ratings": 2},
        "returning to Тренировка restores the same revealed Anki card, comparison and ratings",
        restored_back,
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "Завершить after the tab-switch check keeps home on Anki/Quizlet")
    # Завершить ends the session: opening Тренировка again starts a fresh one.
    nav(page, "train")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", c4["hanzi"])
    page.wait_for_timeout(80)
    fresh = page.evaluate(
        """() => ({
            input: document.querySelector('#anki-pinyin') ? document.querySelector('#anki-pinyin').value : null,
            back: !!document.querySelector('#flash-back'),
            count: document.querySelector('.train-count') ? document.querySelector('.train-count').textContent.replace(/\\s+/g, ' ').trim() : null,
        })"""
    )
    check(
        fresh == {"input": "", "back": False, "count": "Осталось: 297"},
        "after Завершить the side-bar Тренировка tab starts a fresh session from the last mode",
        fresh,
    )
    page.click("#exit-session")
    wait_home(page)

    # Writing: card 7 三 is first in the forward Writing queue; strokes, pinyin and hint survive tab switches.
    extend_learning_deadlines(1)
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    page.keyboard.press("1")
    wait_exact(page, ".prompt-text", cards_builtin[7]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 294", "Writing queue starts on card 7 三 with 294 cards", text(page, ".train-count"))
    check(page.locator(".cell-canvas").count() == 1, "Writing card 7 三 has one cell")
    draw_char(page, 0, "三")
    check(page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1, "card 7 strokes drawn before switching tabs")
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.type("san1")
    check(pin.input_value() == "sān", "typed Writing pinyin on card 7: sān", pin.input_value())
    page.click("#hint-btn")
    page.wait_for_selector("#cells.has-hint", timeout=5000)
    page.wait_for_function("() => document.querySelectorAll('.cell-hint svg.hint-svg path').length === 1", timeout=3000)
    hint_before = page.locator(".cell-hint svg.hint-svg path").count()
    check(hint_before == 1, "first hint click shows one stroke of 三 before switching tabs", hint_before)
    page.wait_for_timeout(800)
    hint_before_still = page.locator(".cell-hint svg.hint-svg path").count()
    check(hint_before_still == 1, "waiting before a tab switch does not auto-reveal more hint strokes", hint_before_still)
    page.click("#hint-btn")
    hint_before = page.locator(".cell-hint svg.hint-svg path").count()
    check(
        hint_before == 2 and page.locator("#hint-btn").get_attribute("title") == "Показать следующую черту (H)",
        "second hint click shows the second stroke of 三 before switching tabs",
        hint_before,
    )
    for view in ("cards", "settings", "home", "decks"):
        nav(page, view)
        if view == "cards":
            wait_visible(page, "#cards-deck")
        elif view == "settings":
            wait_visible(page, "#settings-form")
        elif view == "home":
            wait_home(page)
            check(
                norm(text(page, ".home-crumbs")) == "Writing" and text(page, ".home-question") == "Выберите колоду",
                "home keeps the last chosen Writing variant and its deck step",
                text(page, ".home-flow"),
            )
        else:
            wait_visible(page, ".deck-card")
    nav(page, "train")
    wait_visible(page, ".cell-canvas")
    page.wait_for_timeout(80)
    restored_writing = page.evaluate(
        """() => {
            const canvas = document.querySelector('.cell-box[data-cell="0"] canvas.cell-canvas');
            let ink = 0;
            if (canvas) {
                const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
                for (let i = 3; i < data.length; i += 4 * 8) if (data[i] > 0) ink += 1;
            }
            const paths = document.querySelectorAll('.cell-hint svg.hint-svg path').length;
            return {
                prompt: document.querySelector('.prompt-text') ? document.querySelector('.prompt-text').textContent.trim() : null,
                input: document.querySelector('#pinyin-input') ? document.querySelector('#pinyin-input').value : null,
                hasStrokes: !!document.querySelector('.cell-box[data-cell="0"].has-strokes'),
                ink,
                hasHintClass: !!document.querySelector('#cells.has-hint'),
                hintTitle: document.querySelector('#hint-btn') ? document.querySelector('#hint-btn').title : null,
                hintDisabled: document.querySelector('#hint-btn') ? document.querySelector('#hint-btn').disabled : null,
                hintPaths: paths,
                hasCheck: !!document.querySelector('#answer-form') && !!document.querySelector('#check-btn'),
                answerPanel: !!document.querySelector('#answer-panel'),
                count: document.querySelector('.train-count') ? document.querySelector('.train-count').textContent.replace(/\\s+/g, ' ').trim() : null,
            };
        }"""
    )
    check(
        restored_writing["prompt"] == cards_builtin[7]["ru"] and restored_writing["input"] == "sān"
        and restored_writing["hasStrokes"] and restored_writing["ink"] > 0
        and restored_writing["hasHintClass"] and restored_writing["hintPaths"] == 2
        and restored_writing["hintTitle"] == "Показать следующую черту (H)" and restored_writing["hintDisabled"] is False
        and restored_writing["hasCheck"] and not restored_writing["answerPanel"]
        and restored_writing["count"] == "Осталось: 294",
        "returning to Тренировка restores the same Writing card, drawn strokes, pinyin and two revealed hint strokes",
        restored_writing,
    )
    page.click("#hint-btn")
    page.wait_for_function("() => document.querySelectorAll('.cell-hint svg.hint-svg path').length === 3", timeout=5000)
    check(
        page.locator("#hint-btn").is_disabled() and page.locator("#hint-btn").get_attribute("title") == "Все черты подсказки показаны",
        "after returning, one more click adds the third stroke of 三 and inactivates the hint button",
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "Завершить after Writing keeps home on Writing")

    # ------------------------------------------------------- 4. settings
    log("[4] Settings: auto-save on every change, 14 fonts, theme, speed, order, spoiler switch, defaults, limits validation, nine hotkeys (conflicts, special keys, combos) -> blue + Georgia + 0.5x + forward + A/D/G/Y")
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(page.locator('meta[name="kai-version"]').get_attribute("content") == "1.4.3", "page meta carries app version 1.4.3", page.locator('meta[name="kai-version"]').get_attribute("content"))
    check(text(page, "#settings-version") == "Kai · версия 1.4.3", "settings shows app version", text(page, "#settings-version"))
    check(
        page.locator("#settings-save").count() == 0
        and page.locator("#settings-defaults").count() == 1
        and norm(text(page, "#settings-auto-note")) == "Изменения сохраняются автоматически",
        "settings have no manual Save button and explain that changes are saved automatically",
        page.locator(".settings-actions").inner_text() if page.locator(".settings-actions").count() else "",
    )
    check(page.locator("#set-font option").count() == 14, "font select lists 14 fonts")
    font_values = page.eval_on_selector_all("#set-font option", "els => els.map(e => e.value)")
    check(font_values == FONT_KEYS, "font select keys match the whitelist", font_values)
    check(page.locator("#set-font").input_value() == "bahnschrift", "default selected font is Bahnschrift")
    check(page.locator("#set-theme").count() == 1, "settings has the theme color select")
    check(text(page, 'label[for="set-theme"]') == "Цвет темы", "theme color label")
    theme_values = page.eval_on_selector_all("#set-theme option", "els => els.map(e => e.value)")
    theme_labels = page.eval_on_selector_all("#set-theme option", "els => els.map(e => e.textContent.trim())")
    check(theme_values == THEMES, "theme option keys", theme_values)
    check(theme_labels == THEME_LABELS, "theme option labels", theme_labels)
    check(page.locator("#set-theme").input_value() == "violet", "default selected theme is violet")
    theme_dot = page.evaluate("getComputedStyle(document.querySelector('#theme-dot')).backgroundColor")
    check(theme_dot == "rgb(139, 115, 240)", "theme dot shows the violet accent", theme_dot)
    check(page.locator("#set-example-rate").count() == 1, "settings has the sentence speed select")
    check(text(page, 'label[for="set-example-rate"]') == "Скорость озвучки предложений", "sentence speed label")
    rate_values = page.eval_on_selector_all("#set-example-rate option", "els => els.map(e => e.value)")
    rate_labels = page.eval_on_selector_all("#set-example-rate option", "els => els.map(e => e.textContent.trim())")
    check(rate_values == RATES, "sentence speed option keys", rate_values)
    check(rate_labels == RATE_LABELS, "sentence speed option labels", rate_labels)
    check(page.locator("#set-example-rate").input_value() == "0.75", "default sentence speed is 0.75x")
    check(
        page.locator("#set-context-spoiler").count() == 1
        and page.locator("#set-context-spoiler").get_attribute("type") == "checkbox"
        and page.locator("#set-context-spoiler").get_attribute("role") == "switch"
        and not page.locator("#set-context-spoiler").is_checked(),
        "settings have the context translation spoiler switch, off by default",
    )
    check(
        page.locator("#set-context-spoiler-pinyin").count() == 1
        and page.locator("#set-context-spoiler-pinyin").get_attribute("type") == "checkbox"
        and page.locator("#set-context-spoiler-pinyin").get_attribute("role") == "switch"
        and not page.locator("#set-context-spoiler-pinyin").is_checked(),
        "settings have a separate context pinyin spoiler switch, off by default",
    )
    spoiler_label = norm(text(page, 'label[for="set-context-spoiler"]'))
    check(
        "Скрывать перевод предложения под спойлером" in spoiler_label
        and "Перевод в блоке «Контекст»" in spoiler_label
        and "откроется только после нажатия на спойлер" in spoiler_label,
        "spoiler switch label and hint explain what is hidden and how to reveal it",
        spoiler_label,
    )
    pinyin_spoiler_label = norm(text(page, 'label[for="set-context-spoiler-pinyin"]'))
    check(
        "Скрывать пиньинь предложения под спойлером" in pinyin_spoiler_label
        and "Пиньинь в блоке «Контекст»" in pinyin_spoiler_label
        and "откроется только после нажатия на спойлер" in pinyin_spoiler_label,
        "pinyin spoiler switch label and hint explain what is hidden and how to reveal it",
        pinyin_spoiler_label,
    )
    # In-app updates: auto-update switch, update panel, release check via local feed.
    check(
        page.locator("#set-auto-update").count() == 1
        and page.locator("#set-auto-update").get_attribute("type") == "checkbox"
        and page.locator("#set-auto-update").get_attribute("role") == "switch"
        and not page.locator("#set-auto-update").is_checked(),
        "settings have the auto-update switch, off by default",
    )
    auto_update_label = norm(text(page, 'label[for="set-auto-update"]'))
    check(
        "Автообновление" in auto_update_label and "При запуске" in auto_update_label
        and "Windows и Android" in auto_update_label,
        "auto-update label explains automatic updates at startup",
        auto_update_label,
    )
    check(
        page.locator("#update-panel").count() == 1
        and page.locator("#update-title").count() == 1
        and text(page, "#update-current") == "1.4.3"
        and text(page, "#update-platform") == "Windows"
        and page.locator("#update-check-btn").count() == 1
        and norm(text(page, "#update-status")) == "Нажмите «Проверить обновления», чтобы узнать о новой версии.",
        "settings show the update panel with the current version, platform and check button",
        ("", text(page, "#update-current"), text(page, "#update-platform"), norm(text(page, "#update-status"))),
    )
    update_note = norm(text(page, "#update-panel .data-panel-note"))
    check(
        "SHA-256" in update_note and "прогресс и настройки сохраняются" in update_note,
        "update panel explains SHA-256 verification and that user data is kept",
        update_note,
    )
    page.click("#update-check-btn")
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('Доступна новая версия Kai 9.9.9')",
        timeout=15000,
    )
    check(
        norm(text(page, "#update-status")) == "Доступна новая версия Kai 9.9.9 · 2026-12-29.",
        "checking for updates reports the newer release from the feed",
        norm(text(page, "#update-status")),
    )
    update_actions = page.evaluate(
        """() => {
            const link = document.querySelector('#update-actions a[data-update-action="release"]');
            return {
                text: link ? link.textContent.trim() : '',
                href: link ? link.getAttribute('href') : '',
                target: link ? link.getAttribute('target') : '',
                downloadButton: !!document.querySelector('#update-actions [data-update-action="download"]'),
            };
        }"""
    )
    check(
        update_actions["text"] == "Открыть релиз на GitHub"
        and update_actions["href"] == UPDATE_FEED_RELEASE_URL
        and update_actions["target"] == "_blank"
        and not update_actions["downloadButton"],
        "in browser/source mode the update panel links to the GitHub release instead of in-app install",
        update_actions,
    )
    check(
        "Автоматическая установка доступна в приложении для Windows и Android" in norm(text(page, "#update-message")),
        "update panel explains where automatic installation is available",
        norm(text(page, "#update-message")),
    )
    check_update_panel_states(page, "settings")
    hk_defaults = {
        "hotkey_again": "Q",
        "hotkey_good": "E",
        "hotkey_word": "R",
        "hotkey_sentence": "T",
        "hotkey_undo_rating": "Ctrl+Z",
        "hotkey_hint": "H",
        "hotkey_undo_stroke": "Z",
        "hotkey_clear_strokes": "Delete",
        "hotkey_replay_strokes": "P",
    }
    check(
        all(text(page, f'[data-capture="{key}"]') == label for key, label in hk_defaults.items()),
        "settings shows all nine default hotkeys: Q / E / R / T / Ctrl+Z / H / Z / Delete / P",
        {key: text(page, f'[data-capture="{key}"]') for key in hk_defaults},
    )
    hk_fields = page.evaluate(
        """() => Array.from(document.querySelectorAll('.hotkey-field')).map(f => ({
            key: f.dataset.key,
            label: f.querySelector('.setting-label').childNodes[0].textContent.trim(),
            aria: f.querySelector('.hotkey-btn').getAttribute('aria-label'),
        }))"""
    )
    check(
        hk_fields == [
            {"key": "hotkey_again", "label": "Снова", "aria": "Клавиша оценки «Снова»: Q. Нажмите, чтобы изменить"},
            {"key": "hotkey_good", "label": "Хорошо", "aria": "Клавиша оценки «Хорошо»: E. Нажмите, чтобы изменить"},
            {"key": "hotkey_word", "label": "Прослушать слово", "aria": "Клавиша «Прослушать слово»: R. Нажмите, чтобы изменить"},
            {"key": "hotkey_sentence", "label": "Прослушать предложение", "aria": "Клавиша «Прослушать предложение»: T. Нажмите, чтобы изменить"},
            {"key": "hotkey_undo_rating", "label": "Отменить оценку", "aria": "Клавиша «Отменить оценку»: Ctrl+Z. Нажмите, чтобы изменить"},
            {"key": "hotkey_hint", "label": "Подсказка Writing", "aria": "Клавиша «Подсказка Writing»: H. Нажмите, чтобы изменить"},
            {"key": "hotkey_undo_stroke", "label": "Отменить последний штрих Writing", "aria": "Клавиша «Отменить последний штрих Writing»: Z. Нажмите, чтобы изменить"},
            {"key": "hotkey_clear_strokes", "label": "Очистить все клетки Writing", "aria": "Клавиша «Очистить все клетки Writing»: Delete. Нажмите, чтобы изменить"},
            {"key": "hotkey_replay_strokes", "label": "Повторить порядок черт Writing", "aria": "Клавиша «Повторить порядок черт Writing»: P. Нажмите, чтобы изменить"},
        ]
        and page.locator(".hotkey-field.is-conflict").count() == 0,
        "settings lists nine configurable hotkeys for every training button action",
        hk_fields,
    )
    check(page.locator("#set-order").count() == 1, "settings has the card order select")
    check(text(page, 'label[for="set-order"]') == "Порядок карточек", "card order label")
    order_values = page.eval_on_selector_all("#set-order option", "els => els.map(e => e.value)")
    order_labels = page.eval_on_selector_all("#set-order option", "els => els.map(e => e.textContent.trim())")
    check(order_values == ["random", "forward", "reverse"], "card order option keys", order_values)
    check(order_labels == ["В случайном порядке", "С начала", "С конца"], "card order option labels", order_labels)
    check(page.locator("#set-order").input_value() == "forward", "order select shows the stored 'forward' value")
    preview_font = page.evaluate("getComputedStyle(document.querySelector('#font-preview')).fontFamily")
    check("Bahnschrift" in preview_font, "preview uses Bahnschrift by default", preview_font)
    hanzi_font = page.evaluate("getComputedStyle(document.querySelector('.fp-hanzi')).fontFamily")
    check("YaHei" in hanzi_font or "CJK" in hanzi_font, "preview hanzi keeps the hanzi font", hanzi_font)

    # Daily limits and leech threshold: inputs, defaults, bounds and hints.
    check(
        page.locator("#set-new-limit").count() == 1 and page.locator("#set-review-limit").count() == 1
        and page.locator("#set-leech-threshold").count() == 1,
        "settings form has daily new/review limit inputs and the leech threshold input",
    )
    check(
        page.locator("#set-new-limit").input_value() == "0" and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8",
        "numeric limit inputs show defaults 0 / 0 / 8",
        (
            page.locator("#set-new-limit").input_value(),
            page.locator("#set-review-limit").input_value(),
            page.locator("#set-leech-threshold").input_value(),
        ),
    )
    limit_attrs = page.evaluate(
        """() => {
            const read = (id) => {
                const el = document.querySelector(id);
                return [el.type, el.min, el.max, el.step, el.getAttribute('inputmode')];
            };
            return {newLimit: read('#set-new-limit'), reviewLimit: read('#set-review-limit'), leech: read('#set-leech-threshold')};
        }"""
    )
    check(
        limit_attrs["newLimit"] == ["number", "0", "9999", "1", "numeric"]
        and limit_attrs["reviewLimit"] == ["number", "0", "9999", "1", "numeric"]
        and limit_attrs["leech"] == ["number", "1", "99", "1", "numeric"],
        "limit inputs are numeric with bounds 0..9999 and 1..99",
        limit_attrs,
    )
    new_limit_label = norm(text(page, 'label[for="set-new-limit"]'))
    review_limit_label = norm(text(page, 'label[for="set-review-limit"]'))
    leech_label = norm(text(page, 'label[for="set-leech-threshold"]'))
    check(
        "Новых карточек в день" in new_limit_label and "0 — без ограничения" in new_limit_label
        and "лимит общий для всех колод режима" in new_limit_label,
        "new-card limit label explains 0 = unlimited and the global per-mode limit",
        new_limit_label,
    )
    check(
        "Повторений в день" in review_limit_label and "0 — без ограничения" in review_limit_label
        and "лимит общий для всех колод режима" in review_limit_label,
        "review limit label explains 0 = unlimited and the global per-mode limit",
        review_limit_label,
    )
    check(
        "Порог трудных карточек" in leech_label and "«Трудная»" in leech_label and "откладывается" in leech_label,
        "leech threshold label explains the «Трудная» badge and automatic suspension",
        leech_label,
    )

    # Font, theme, sentence speed and order apply immediately and auto-save on change.
    page.select_option("#set-font", "georgia")
    preview_font = page.evaluate("getComputedStyle(document.querySelector('#font-preview')).fontFamily")
    check("Georgia" in preview_font, "preview switches to Georgia on select", preview_font)
    check(
        "Georgia" in page.evaluate("getComputedStyle(document.body).fontFamily")
        and page.evaluate("localStorage.getItem('kai-font')") == "georgia",
        "font applies to the whole app immediately on select (no manual save step)",
    )
    expected_font = settings_with(card_order="forward", font="georgia")
    check(
        wait_settings(expected_font) == expected_font,
        "changing the font auto-saves it via PUT /api/settings",
        api("/api/settings"),
    )
    wait_visible(page, "#settings-success")
    check(text(page, "#settings-success") == "Сохранено.", "auto-save shows the saved status", text(page, "#settings-success"))
    page.select_option("#set-theme", "rose")
    theme_dot = page.evaluate("getComputedStyle(document.querySelector('#theme-dot')).backgroundColor")
    check(theme_dot == "rgb(217, 100, 154)", "theme dot follows the picked rose color", theme_dot)
    check(
        page.evaluate("document.documentElement.dataset.theme") == "rose"
        and page.evaluate("localStorage.getItem('kai-theme')") == "rose",
        "theme is applied to the page immediately on select",
    )
    expected_theme = settings_with(card_order="forward", font="georgia", theme="rose")
    check(wait_settings(expected_theme) == expected_theme, "changing the theme auto-saves it", api("/api/settings"))
    page.select_option("#set-example-rate", "1")
    expected_rate = settings_with(card_order="forward", font="georgia", theme="rose", example_rate=1)
    check(wait_settings(expected_rate) == expected_rate, "changing the sentence speed auto-saves it", api("/api/settings"))
    page.select_option("#set-order", "reverse")
    expected_order = settings_with(card_order="reverse", font="georgia", theme="rose", example_rate=1)
    check(wait_settings(expected_order) == expected_order, "changing the card order auto-saves it", api("/api/settings"))
    page.fill("#set-new-limit", "5")
    page.fill("#set-review-limit", "4")
    page.fill("#set-leech-threshold", "7")
    page.check("#set-context-spoiler")
    page.check("#set-context-spoiler-pinyin")
    page.check("#set-auto-update")
    check(
        page.locator("#set-context-spoiler").is_checked() and page.locator("#set-context-spoiler-pinyin").is_checked()
        and page.locator("#set-auto-update").is_checked(),
        "both spoiler switches and the auto-update switch turn on in the UI",
    )
    page.click('[data-capture="hotkey_word"]')
    wait_exact(page, '[data-capture="hotkey_word"]', "Нажмите клавишу…")
    page.keyboard.press("g")
    wait_exact(page, '[data-capture="hotkey_word"]', "G")
    page.click('[data-capture="hotkey_sentence"]')
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Нажмите клавишу…")
    page.keyboard.press("y")
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Y")
    pre_defaults = settings_with(
        theme="rose", font="georgia", hotkey_again="q", hotkey_good="e", hotkey_word="g", hotkey_sentence="y",
        card_order="reverse", example_rate=1, context_spoiler=True, context_spoiler_pinyin=True,
        auto_update=True, new_limit=5, review_limit=4, leech_threshold=7,
    )
    check(
        wait_settings(pre_defaults) == pre_defaults,
        "limits, spoiler toggles, auto-update switch and hotkeys auto-save without pressing any Save button",
        api("/api/settings"),
    )
    # Defaults button resets all controls AND saves the defaults automatically.
    page.click("#settings-defaults")
    check(
        wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS,
        "«По умолчанию» resets all settings and saves them automatically",
        api("/api/settings"),
    )
    toast_text(page, "Настройки сброшены по умолчанию.")
    wait_exact(page, "#settings-success", "Сохранено.")
    check(
        page.locator("#set-font").input_value() == "bahnschrift" and page.locator("#set-theme").input_value() == "violet"
        and page.locator("#set-example-rate").input_value() == "0.75"
        and page.locator("#set-order").input_value() == "random"
        and not page.locator("#set-context-spoiler").is_checked()
        and not page.locator("#set-context-spoiler-pinyin").is_checked()
        and not page.locator("#set-auto-update").is_checked(),
        "defaults button resets font, theme, speed, order, both spoiler switches and auto-update",
    )
    theme_dot = page.evaluate("getComputedStyle(document.querySelector('#theme-dot')).backgroundColor")
    check(theme_dot == "rgb(139, 115, 240)", "defaults button resets the theme dot", theme_dot)
    preview_font = page.evaluate("getComputedStyle(document.querySelector('#font-preview')).fontFamily")
    check("Bahnschrift" in preview_font, "defaults button resets preview")
    check(
        "Bahnschrift" in page.evaluate("getComputedStyle(document.body).fontFamily")
        and page.evaluate("document.documentElement.dataset.theme") == "violet"
        and page.evaluate("localStorage.getItem('kai-font')") == "bahnschrift"
        and page.evaluate("localStorage.getItem('kai-theme')") == "violet",
        "defaults button applies the default font and theme immediately",
    )
    check(
        page.locator("#set-new-limit").input_value() == "0" and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8",
        "defaults button resets limits to 0/0 and the leech threshold to 8",
        (
            page.locator("#set-new-limit").input_value(),
            page.locator("#set-review-limit").input_value(),
            page.locator("#set-leech-threshold").input_value(),
        ),
    )
    check(
        all(text(page, f'[data-capture="{key}"]') == label for key, label in hk_defaults.items())
        and page.locator(".hotkey-field.is-conflict").count() == 0,
        "defaults button resets all nine hotkeys to Q / E / R / T / Ctrl+Z / H / Z / Delete / P",
        {key: text(page, f'[data-capture="{key}"]') for key in hk_defaults},
    )

    # Numeric validation runs before saving and keeps the stored settings.
    limit_new_error = "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения)."
    limit_review_error = "Лимит повторений: целое число от 0 до 9999 (0 — без ограничения)."
    leech_error = "Порог трудных карточек: целое число от 1 до 99."

    def try_invalid_limits(new_value, review_value, leech_value, expected_error, label):
        page.fill("#set-new-limit", new_value)
        page.fill("#set-review-limit", review_value)
        page.fill("#set-leech-threshold", leech_value)
        wait_visible(page, "#settings-error")
        shown = norm(text(page, "#settings-error"))
        check(shown == expected_error, label, shown)
        check(
            api("/api/settings") == DEFAULT_SETTINGS,
            "invalid limits are rejected automatically and not saved: " + label,
            api("/api/settings"),
        )

    try_invalid_limits("-1", "0", "8", limit_new_error, "new limit -1 is rejected in settings UI")
    try_invalid_limits("10000", "0", "8", limit_new_error, "new limit 10000 is rejected in settings UI")
    try_invalid_limits("2.5", "0", "8", limit_new_error, "fractional new limit is rejected in settings UI")
    try_invalid_limits("", "0", "8", limit_new_error, "empty new limit is rejected in settings UI")
    try_invalid_limits("0", "-1", "8", limit_review_error, "review limit -1 is rejected in settings UI")
    try_invalid_limits("0", "10000", "8", limit_review_error, "review limit 10000 is rejected in settings UI")
    try_invalid_limits("0", "0", "0", leech_error, "leech threshold 0 is rejected in settings UI")
    try_invalid_limits("0", "0", "100", leech_error, "leech threshold 100 is rejected in settings UI")
    try_invalid_limits("0", "0", "5.5", leech_error, "fractional leech threshold is rejected in settings UI")
    page.fill("#set-new-limit", "0")
    page.fill("#set-review-limit", "0")
    page.fill("#set-leech-threshold", "8")
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(
        api("/api/settings") == DEFAULT_SETTINGS and page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0" and page.locator("#set-leech-threshold").input_value() == "8",
        "invalid limit attempts left the stored settings unchanged; valid values restore the inputs",
        api("/api/settings"),
    )

    # Conflict: set Again to E (same as Good) — both fields are highlighted.
    page.click('[data-capture="hotkey_again"]')
    wait_exact(page, '[data-capture="hotkey_again"]', "Нажмите клавишу…")
    page.keyboard.press("e")
    wait_exact(page, '[data-capture="hotkey_again"]', "E")
    conflict_state = page.evaluate(
        """() => ({
            fields: Array.from(document.querySelectorAll('.hotkey-field.is-conflict')).map(f => f.dataset.key),
            notes: Array.from(document.querySelectorAll('.hotkey-field.is-conflict .conflict-note')).map(n => n.textContent.trim()),
        })"""
    )
    check(
        conflict_state["fields"] == ["hotkey_again", "hotkey_good"]
        and conflict_state["notes"] == ["— клавиши совпадают", "— клавиши совпадают"],
        "duplicate E on Again/Good highlights both fields with the «клавиши совпадают» note",
        conflict_state,
    )
    wait_visible(page, "#settings-error")
    check(
        text(page, "#settings-error") == "Клавиши «Снова» и «Хорошо» не должны совпадать.",
        "duplicate E is rejected automatically with an error naming «Снова» and «Хорошо»",
        text(page, "#settings-error"),
    )
    check(
        api("/api/settings") == DEFAULT_SETTINGS,
        "conflicting hotkeys are not saved automatically",
        api("/api/settings"),
    )
    # Restore Again = Q before the next checks, so the pending set has no duplicates.
    page.click('[data-capture="hotkey_again"]')
    wait_exact(page, '[data-capture="hotkey_again"]', "Нажмите клавишу…")
    page.keyboard.press("q")
    wait_exact(page, '[data-capture="hotkey_again"]', "Q")
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)

    # H is no longer pinned: it belongs to the Writing hint, so assigning it to
    # Good now highlights both fields as a duplicate pair.
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("h")
    wait_exact(page, '[data-capture="hotkey_good"]', "H")
    conflict_state = page.evaluate(
        """() => ({
            fields: Array.from(document.querySelectorAll('.hotkey-field.is-conflict')).map(f => f.dataset.key),
            notes: Array.from(document.querySelectorAll('.hotkey-field.is-conflict .conflict-note')).map(n => n.textContent.trim()),
        })"""
    )
    check(
        conflict_state["fields"] == ["hotkey_good", "hotkey_hint"]
        and conflict_state["notes"] == ["— клавиши совпадают", "— клавиши совпадают"],
        "H on Good highlights Good and Writing hint as a duplicate pair (H is no longer reserved)",
        conflict_state,
    )
    wait_visible(page, "#settings-error")
    check(
        text(page, "#settings-error") == "Клавиши «Хорошо» и «Подсказка Writing» не должны совпадать.",
        "duplicate H with Writing hint is rejected automatically with an error naming both actions",
        text(page, "#settings-error"),
    )
    check(api("/api/settings") == DEFAULT_SETTINGS, "duplicate H with Writing hint is not saved", api("/api/settings"))
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("e")
    wait_exact(page, '[data-capture="hotkey_good"]', "E")
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)

    # Plain Z now belongs to stroke undo by default, so assigning it to
    # sentence audio highlights both fields and is rejected.
    page.click('[data-capture="hotkey_sentence"]')
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Нажмите клавишу…")
    page.keyboard.press("z")
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Z")
    conflict_state = page.evaluate(
        """() => ({
            fields: Array.from(document.querySelectorAll('.hotkey-field.is-conflict')).map(f => f.dataset.key),
            notes: Array.from(document.querySelectorAll('.hotkey-field.is-conflict .conflict-note')).map(n => n.textContent.trim()),
        })"""
    )
    check(
        conflict_state["fields"] == ["hotkey_sentence", "hotkey_undo_stroke"]
        and conflict_state["notes"] == ["— клавиши совпадают", "— клавиши совпадают"],
        "Z on sentence audio highlights sentence audio and Writing stroke undo as a duplicate pair",
        conflict_state,
    )
    wait_visible(page, "#settings-error")
    check(
        text(page, "#settings-error") == "Клавиши «Прослушать предложение» и «Отменить последний штрих Writing» не должны совпадать."
        and api("/api/settings") == DEFAULT_SETTINGS,
        "Z on sentence audio is rejected automatically and not saved",
        text(page, "#settings-error"),
    )
    page.click('[data-capture="hotkey_sentence"]')
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Нажмите клавишу…")
    page.keyboard.press("t")
    wait_exact(page, '[data-capture="hotkey_sentence"]', "T")
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS, "sentence hotkey restored to T", api("/api/settings"))

    # Duplicate validation covers the Writing/undo actions too: Z (undo
    # stroke), Ctrl+Z (rating undo) and Delete (clear cells) on Good are
    # rejected with an error naming the colliding pair.
    for key_name, shown, other_key, other_label, error_text in (
        ("z", "Z", "hotkey_undo_stroke", "Отменить последний штрих Writing",
         "Клавиши «Хорошо» и «Отменить последний штрих Writing» не должны совпадать."),
        ("Control+z", "Ctrl+Z", "hotkey_undo_rating", "Отменить оценку",
         "Клавиши «Хорошо» и «Отменить оценку» не должны совпадать."),
        ("Delete", "Delete", "hotkey_clear_strokes", "Очистить все клетки Writing",
         "Клавиши «Хорошо» и «Очистить все клетки Writing» не должны совпадать."),
    ):
        page.click('[data-capture="hotkey_good"]')
        wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
        page.keyboard.press(key_name)
        wait_exact(page, '[data-capture="hotkey_good"]', shown)
        conflict_state = page.evaluate(
            """() => ({
                fields: Array.from(document.querySelectorAll('.hotkey-field.is-conflict')).map(f => f.dataset.key),
                notes: Array.from(document.querySelectorAll('.hotkey-field.is-conflict .conflict-note')).map(n => n.textContent.trim()),
            })"""
        )
        check(
            conflict_state["fields"] == ["hotkey_good", other_key]
            and conflict_state["notes"] == ["— клавиши совпадают", "— клавиши совпадают"],
            shown + " on Good highlights Good and «" + other_label + "» as a duplicate pair",
            conflict_state,
        )
        wait_visible(page, "#settings-error")
        check(
            text(page, "#settings-error") == error_text,
            "duplicate " + shown + " is rejected automatically with an error naming «Хорошо» and «" + other_label + "»",
            text(page, "#settings-error"),
        )
        check(api("/api/settings") == DEFAULT_SETTINGS, "duplicate " + shown + " is not saved", api("/api/settings"))
        page.click('[data-capture="hotkey_good"]')
        wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
        page.keyboard.press("e")
        wait_exact(page, '[data-capture="hotkey_good"]', "E")
        page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(
        page.locator(".hotkey-field.is-conflict").count() == 0
        and text(page, '[data-capture="hotkey_good"]') == "E",
        "no conflict after restoring Good = E in the UI",
    )

    # Capture accepts named keys, function keys and modifier combos (canonical
    # modifier order Ctrl, Alt, Shift), including the new Writing/undo actions.
    combo_cases = [
        ("hotkey_hint", "F2", "f2", "F2"),
        ("hotkey_undo_rating", "Control+Shift+u", "ctrl+shift+u", "Ctrl+Shift+U"),
        ("hotkey_undo_stroke", "Control+Backspace", "ctrl+backspace", "Ctrl+Backspace"),
        ("hotkey_clear_strokes", "Alt+Delete", "alt+delete", "Alt+Delete"),
        ("hotkey_replay_strokes", "Shift+Control+z", "ctrl+shift+z", "Ctrl+Shift+Z"),
    ]
    expected_combos = {}
    for field, press, stored, shown in combo_cases:
        page.click(f'[data-capture="{field}"]')
        wait_exact(page, f'[data-capture="{field}"]', "Нажмите клавишу…")
        page.keyboard.press(press)
        wait_exact(page, f'[data-capture="{field}"]', shown)
        expected_combos[field] = stored
        expected_now = settings_with(**expected_combos)
        check(
            page.locator(".hotkey-field.is-conflict").count() == 0 and wait_settings(expected_now) == expected_now,
            f"{field} captures {press} as {stored} and auto-saves it",
            api("/api/settings"),
        )
    check(
        page.locator("#settings-success").is_visible() and text(page, "#settings-success") == "Сохранено.",
        "combo hotkeys show the saved status",
    )
    page.click("#settings-defaults")
    check(
        wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS
        and all(text(page, f'[data-capture="{key}"]') == label for key, label in hk_defaults.items())
        and page.locator(".hotkey-field.is-conflict").count() == 0,
        "defaults resets the named keys and combos back to Q/E/R/T/Ctrl+Z/H/Z/Delete/P",
        api("/api/settings"),
    )

    # Capture UX: a bare modifier keeps listening, Escape cancels even with
    # modifiers, Tab cancels without modifiers, and the error clears on edit.
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("Shift")
    check(
        page.evaluate("() => document.querySelector('[data-capture=\"hotkey_good\"]').classList.contains('is-listening')")
        and text(page, '[data-capture="hotkey_good"]') == "Нажмите клавишу…",
        "a bare Shift keeps the key capture listening",
    )
    page.keyboard.press("Control+Escape")
    wait_exact(page, '[data-capture="hotkey_good"]', "E")
    check(
        page.evaluate("() => !document.querySelector('[data-capture=\"hotkey_good\"]').classList.contains('is-listening')")
        and api("/api/settings") == DEFAULT_SETTINGS,
        "Escape cancels capture even when pressed with Control and keeps E",
    )
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("Tab")
    wait_exact(page, '[data-capture="hotkey_good"]', "E")
    check(
        page.evaluate("() => !document.querySelector('[data-capture=\"hotkey_good\"]').classList.contains('is-listening')")
        and api("/api/settings") == DEFAULT_SETTINGS,
        "Tab cancels capture without modifiers and keeps E",
    )
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("Escape")
    wait_exact(page, '[data-capture="hotkey_good"]', "E")
    check(page.locator("#settings-error").is_hidden(), "error cleared after editing")

    # Actual change: blue theme + 0.5x sentence speed + Georgia + order "forward" + Again = A, Good = D,
    # word audio = G, sentence audio = Y, plus non-default daily limits (3 new, 4 reviews) and leech threshold 5.
    page.select_option("#set-theme", "blue")
    page.select_option("#set-example-rate", "0.5")
    page.select_option("#set-font", "georgia")
    page.select_option("#set-order", "forward")
    page.fill("#set-new-limit", "3")
    page.fill("#set-review-limit", "4")
    page.fill("#set-leech-threshold", "5")
    page.click('[data-capture="hotkey_again"]')
    wait_exact(page, '[data-capture="hotkey_again"]', "Нажмите клавишу…")
    page.keyboard.press("a")
    wait_exact(page, '[data-capture="hotkey_again"]', "A")
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("d")
    wait_exact(page, '[data-capture="hotkey_good"]', "D")
    page.click('[data-capture="hotkey_word"]')
    wait_exact(page, '[data-capture="hotkey_word"]', "Нажмите клавишу…")
    page.keyboard.press("g")
    wait_exact(page, '[data-capture="hotkey_word"]', "G")
    page.click('[data-capture="hotkey_sentence"]')
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Нажмите клавишу…")
    page.keyboard.press("y")
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Y")
    check(page.locator(".hotkey-field.is-conflict").count() == 0, "no conflict for A/D/G/Y")
    final_with_limits = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="forward", example_rate=0.5, new_limit=3, review_limit=4, leech_threshold=5,
    )
    check(
        wait_settings(final_with_limits) == final_with_limits,
        "every control auto-saved: blue, Georgia, A/D/G/Y, forward, 0.5x, limits 3/4, leech threshold 5",
        api("/api/settings"),
    )
    wait_exact(page, "#settings-success", "Сохранено.")
    toast_text(page, "Настройки сохранены.")
    check(
        text(page, '[data-capture="hotkey_word"]') == "G" and text(page, '[data-capture="hotkey_sentence"]') == "Y",
        "settings UI keeps the saved G/Y audio hotkeys after saving",
        (text(page, '[data-capture="hotkey_word"]'), text(page, '[data-capture="hotkey_sentence"]')),
    )
    check(
        page.locator("#set-new-limit").input_value() == "3" and page.locator("#set-review-limit").input_value() == "4"
        and page.locator("#set-leech-threshold").input_value() == "5",
        "saved limits and leech threshold stay in the settings inputs",
        (
            page.locator("#set-new-limit").input_value(),
            page.locator("#set-review-limit").input_value(),
            page.locator("#set-leech-threshold").input_value(),
        ),
    )
    # Put the limits back to "unlimited" (0/0) and the default threshold (8)
    # through the same form (auto-saved), so the following sections run without limits.
    page.fill("#set-new-limit", "0")
    page.fill("#set-review-limit", "0")
    page.fill("#set-leech-threshold", "8")
    base_blue = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="forward", example_rate=0.5,
    )
    check(
        wait_settings(base_blue) == base_blue,
        "daily limits auto-save back to 0/0 and threshold 8",
        api("/api/settings"),
    )
    applied = page.evaluate(
        """() => ({
            dataFont: document.documentElement.dataset.font,
            saved: localStorage.getItem('kai-font'),
            bodyFont: getComputedStyle(document.body).fontFamily,
            dataTheme: document.documentElement.dataset.theme,
            savedTheme: localStorage.getItem('kai-theme'),
            accent: getComputedStyle(document.querySelector('.brand-mark')).backgroundColor,
            themeDot: getComputedStyle(document.querySelector('#theme-dot')).backgroundColor,
            themeVar: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),
        })"""
    )
    check(applied["dataFont"] == "georgia" and applied["saved"] == "georgia", "Georgia applied and stored in localStorage", applied)
    check("Georgia" in applied["bodyFont"], "body now renders in Georgia", applied["bodyFont"])
    check(applied["dataTheme"] == "blue" and applied["savedTheme"] == "blue", "blue theme applied and stored in localStorage", applied)
    check(applied["accent"] == "rgb(91, 141, 239)" and applied["themeDot"] == "rgb(91, 141, 239)" and applied["themeVar"] == "#5b8def", "accent switches to blue", applied)

    # ------------------------------------------- 4a. context translation and pinyin spoilers
    log("[4a] Context spoilers: auto-save, hide translation and pinyin independently in Anki and Writing until clicked")
    spoiler_probe_js = """(root) => {
        const panel = document.querySelector(root);
        const trans = panel ? panel.querySelector('#context-spoiler') : null;
        const pin = panel ? panel.querySelector('#context-pinyin-spoiler') : null;
        const ru = panel ? panel.querySelector('.context-ru') : null;
        const py = panel ? panel.querySelector('.context-pinyin') : null;
        const read = (btn, shown) => btn ? {
            aria: btn.getAttribute('aria-expanded'),
            hint: btn.innerText.replace(/\\s+/g, ' ').trim(),
            title: btn.title,
            text: btn.dataset.text || '',
            shown: shown ? shown.textContent.trim() : null,
        } : null;
        return {
            trans: read(trans, ru),
            pinyin: read(pin, py),
            ruText: ru ? ru.textContent.trim() : null,
            pyText: py ? py.textContent.trim() : null,
            fullText: panel ? panel.innerText : '',
            contextHanzi: panel && panel.querySelector('.context-hanzi') ? panel.querySelector('.context-hanzi').innerText.trim() : '',
        };
    }"""

    def check_both_spoilers(root, prefix):
        hidden = page.evaluate(spoiler_probe_js, root)
        trans, pin = hidden["trans"], hidden["pinyin"]
        check(
            trans is not None and pin is not None and bool(trans["text"]) and bool(pin["text"])
            and hidden["ruText"] is None and hidden["pyText"] is None
            and trans["aria"] == "false" and pin["aria"] == "false"
            and trans["hint"] == "Перевод скрыт · нажмите, чтобы показать"
            and pin["hint"] == "Пиньинь скрыт · нажмите, чтобы показать"
            and trans["title"] == "Нажмите, чтобы показать перевод"
            and pin["title"] == "Нажмите, чтобы показать пиньинь"
            and trans["text"] not in hidden["fullText"]
            and pin["text"] not in hidden["fullText"]
            and bool(hidden["contextHanzi"]),
            prefix + ": both spoilers hide translation and pinyin while the sentence and hints stay visible",
            hidden,
        )
        page.click(root + " #context-pinyin-spoiler")
        py_open = page.evaluate(spoiler_probe_js, root)
        check(
            py_open["pinyin"]["aria"] == "true" and py_open["pinyin"]["shown"] == pin["text"]
            and py_open["pinyin"]["title"] == "Нажмите, чтобы скрыть пиньинь"
            and py_open["pyText"] == pin["text"] and py_open["pinyin"]["text"] in py_open["fullText"]
            and py_open["trans"]["aria"] == "false" and py_open["ruText"] is None
            and trans["text"] not in py_open["fullText"],
            prefix + ": pinyin spoiler opens on its own while the translation stays hidden",
            py_open,
        )
        page.click(root + " #context-pinyin-spoiler")
        py_closed = page.evaluate(spoiler_probe_js, root)
        check(
            py_closed["pyText"] is None and py_closed["pinyin"]["aria"] == "false"
            and pin["text"] not in py_closed["fullText"]
            and py_closed["pinyin"]["hint"] == "Пиньинь скрыт · нажмите, чтобы показать",
            prefix + ": clicking the pinyin spoiler again hides the pinyin",
            py_closed,
        )
        page.click(root + " #context-spoiler")
        tr_open = page.evaluate(spoiler_probe_js, root)
        check(
            tr_open["trans"]["aria"] == "true" and tr_open["trans"]["shown"] == trans["text"]
            and tr_open["trans"]["title"] == "Нажмите, чтобы скрыть перевод"
            and tr_open["ruText"] == trans["text"] and tr_open["trans"]["text"] in tr_open["fullText"]
            and tr_open["pinyin"]["aria"] == "false" and tr_open["pyText"] is None
            and pin["text"] not in tr_open["fullText"],
            prefix + ": translation spoiler opens on its own while the pinyin stays hidden",
            tr_open,
        )
        page.click(root + " #context-spoiler")
        closed = page.evaluate(spoiler_probe_js, root)
        check(
            closed["ruText"] is None and closed["pyText"] is None
            and closed["trans"]["aria"] == "false" and closed["pinyin"]["aria"] == "false"
            and trans["text"] not in closed["fullText"] and pin["text"] not in closed["fullText"],
            prefix + ": clicking the translation spoiler again hides it again",
            closed,
        )

    spoiler_on = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="forward", example_rate=0.5, context_spoiler=True, context_spoiler_pinyin=True,
    )
    page.check("#set-context-spoiler")
    page.check("#set-context-spoiler-pinyin")
    check(
        page.locator("#set-context-spoiler").is_checked() and page.locator("#set-context-spoiler-pinyin").is_checked(),
        "both context spoiler switches can be checked on",
    )
    check(
        wait_settings(spoiler_on) == spoiler_on,
        "enabling the context spoilers auto-saves context_spoiler=true and context_spoiler_pinyin=true",
        api("/api/settings"),
    )
    nav(page, "home")
    wait_home(page)
    if page.locator("#home-type-anki").count():
        page.keyboard.press("1")
    elif norm(text(page, ".home-crumbs")) != "Anki/Quizlet":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-anki")
        page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "home switched to Anki/Quizlet for the spoiler check")
    page.keyboard.press("1")
    wait_visible(page, "#flashcard")
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    wait_visible(page, "#flash-back #context-spoiler")
    wait_visible(page, "#flash-back #context-pinyin-spoiler")
    check_both_spoilers("#flash-back", "Anki")
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    page.keyboard.press("1")
    wait_visible(page, ".prompt-text")
    check(
        page.locator(".type-badge.is-writing").count() == 1,
        "entered Writing for the spoiler check",
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    wait_visible(page, "#answer-panel #context-spoiler")
    wait_visible(page, "#answer-panel #context-pinyin-spoiler")
    check_both_spoilers("#answer-panel", "Writing")
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "spoiler check leaves home on the Writing deck step")
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(
        page.locator("#set-context-spoiler").is_checked() and page.locator("#set-context-spoiler-pinyin").is_checked(),
        "settings page reloads both saved spoiler switches as checked",
    )
    # Only the pinyin spoiler stays on: the translation is visible, the pinyin is still hidden.
    page.uncheck("#set-context-spoiler")
    pinyin_only = dict(base_blue, context_spoiler_pinyin=True)
    check(
        wait_settings(pinyin_only) == pinyin_only,
        "disabling only the translation spoiler auto-saves context_spoiler=false while pinyin stays true",
        api("/api/settings"),
    )
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    page.keyboard.press("1")
    wait_visible(page, ".prompt-text")
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    wait_visible(page, "#answer-panel #context-pinyin-spoiler")
    p_only = page.evaluate(spoiler_probe_js, "#answer-panel")
    check(
        p_only["trans"] is None and p_only["ruText"]
        and p_only["pinyin"] is not None and p_only["pinyin"]["aria"] == "false"
        and p_only["pyText"] is None and bool(p_only["pinyin"]["text"])
        and p_only["pinyin"]["text"] not in p_only["fullText"]
        and p_only["pinyin"]["hint"] == "Пиньинь скрыт · нажмите, чтобы показать",
        "with only the pinyin spoiler on, Writing shows the translation and hides the pinyin",
        p_only,
    )
    page.click("#answer-panel #context-pinyin-spoiler")
    p_only_open = page.evaluate(spoiler_probe_js, "#answer-panel")
    check(
        p_only_open["pyText"] == p_only["pinyin"]["text"]
        and p_only_open["pinyin"]["aria"] == "true"
        and p_only_open["pinyin"]["shown"] == p_only["pinyin"]["text"],
        "pinyin-only spoiler reveals the pinyin in Writing",
        p_only_open,
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    page.uncheck("#set-context-spoiler-pinyin")
    check(
        wait_settings(base_blue) == base_blue,
        "disabling the pinyin spoiler auto-saves context_spoiler_pinyin=false",
        api("/api/settings"),
    )

    # ---------------------------------------------------------- 4b. help
    log("[4b] Help modal with all reference sections (stats, undo button + Ctrl+Z, icon-only audio/zhonga buttons, spoilers, nine configurable hotkeys, Z undo, ten brushes, auto-save)")
    page.click("#help-btn")
    wait_visible(page, ".help-modal")
    check(text(page, ".help-modal .modal-head h2") == "Справка", "help modal title")
    wait_exact(page, ".help-modal .help-section:first-child h3", "Главная")
    titles = page.eval_on_selector_all(".help-modal .help-section h3", "els => els.map(e => e.textContent.trim())")
    check(titles == HELP_TITLES, "help modal lists 14 reference sections", titles)
    help_text = norm(page.locator(".help-modal").inner_text()).casefold()
    check("ni3" in help_text and "nǐ" in help_text, "help explains numeric pinyin input")
    check(
        "вместо ü можно писать u" in help_text and "приравнена к ü" in help_text
        and "nu3" in help_text and "nǚ" in help_text,
        "help explains that plain u is accepted in place of ü",
    )
    check("прослушать" in help_text and "порядок карточек" in help_text and "в случайном порядке" in help_text, "help documents pronunciation playback and card order")
    check("zhonga.ru" in help_text and "динамика" in help_text, "help names the audio source and the Cards speaker button")
    check("клавишами 1–9" in help_text and "esc" in help_text, "help explains home hotkeys 1–9 and Esc")
    check("anki/quizlet" in help_text and "флеш-карточки" in help_text and "показать ответ" in help_text, "help explains Anki/Quizlet flashcards")
    check("контекст" in help_text and "предложени" in help_text and "озвучка предложения" in help_text, "help explains the context sentence and its audio")
    check("состав" in help_text and "графем" in help_text and "make me a hanzi" in help_text and "lgplv3" in help_text, "help explains character composition and its source")
    check(
        ".apkg" in help_text and "collection.anki21b" in help_text and "zstd" in help_text
        and "файл до 150 мб" in help_text and "аномальные архивы отклоняются" in help_text,
        "help explains .apkg import, size/archive limits and the zstd limitation",
    )
    check("для writing импорт пока недоступен" in help_text, "help notes that Writing has no import")
    check(
        "два независимых статуса" in help_text and "в состояние «новая»" in help_text
        and "кнопки «сбросить writing» и «сбросить anki»" in help_text and "статусы второго режима" in help_text,
        "help documents independent Writing/Anki statuses and separate resets",
    )
    check(
        "«ваш ответ»" in help_text and "«правильный ответ»" in help_text and "не пропадает" in help_text
        and "пробел в поле пиньиня не вводится" in help_text,
        "help explains the kept typed answer comparison and that Space never enters the field",
    )
    check("пробел в поле не вводится" in help_text and "показывают ответ" in help_text, "help explains Space reveals the Writing answer")
    check(
        "не сбрасывает текущую тренировку" in help_text and "последний выбранный режим" in help_text,
        "help explains that tab switching keeps the current card and only the last chosen mode matters",
    )
    check("space/enter" in help_text and "замочек" in help_text and "только после нажатия" in help_text, "help explains the hanzi lock and Space/Enter hint on the Anki face")
    check(
        "после показа правильного ответа замочек открывается автоматически" in help_text
        and "на следующей карточке иероглифы снова заблокированы" in help_text,
        "help explains that the hanzi lock unlocks automatically after the answer is shown",
    )
    check(
        "«подсказка»" in help_text and "по одной черте" in help_text
        and "каждое нажатие открывает ровно одну следующую черту" in help_text
        and "автопоказа по таймеру нет" in help_text and "становится неактивной" in help_text
        and "бледный образец" in help_text and "гаснет" in help_text,
        "help explains the Writing hint action: one next stroke per click, no auto-play, inactive at the end",
    )
    check(
        "слитно, без пробелов" in help_text and "yi1xia4" in help_text and "yīxià" in help_text,
        "help explains continuous pinyin input without spaces",
    )
    check("одним общим кликабельным блоком" in help_text and "состав сразу всех его иероглифов" in help_text, "help explains the merged context word block")
    check(
        "сортировкой по статусу" in help_text and "writing" in help_text and "anki/quizlet" in help_text
        and "новые → повторение" in help_text,
        "help explains Cards sorting by Writing/Anki status",
    )
    check(
        "масштаб клеток (от 100% до 300%)" in help_text
        and "размер клеток в полноэкранном режиме (по размеру экрана или 800–1600 px)" in help_text
        and "выбираются в «настройках» в разделе «письмо» и сразу применяются к тренировке" in help_text
        and "там же выбирается кисть — «перо»" in help_text
        and "одна из девяти кистей, перенесённых из krita 4" in help_text
        and "её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%)" in help_text
        and "а также цвет кисти — один из четырёх базовых или любой свой через палитру" in help_text
        and "звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено); для него выбирается один из двух звуков («мягкий деревянный клик» или «щелчок кнопки меню») и громкость (от 0% до 100%)" in help_text
        and "кнопка с иконкой разворачивания открывает поле для письма на весь экран" in help_text
        and "клетки максимально увеличиваются под размер экрана" in help_text,
        "help documents Writing zoom (to 300%), fullscreen size, the pen and nine Krita brushes with size/opacity, pen colour choices, the off-by-default drawing sound with volume and the maximized fullscreen field",
    )
    check(
        "стиль кисти" not in help_text
        and all(word not in help_text for word in ("каллиграф", "аэрограф", "акварел")),
        "help no longer mentions the removed generic brush styles",
    )
    check(
        "автоматически озвучивать слово после показа ответа" in help_text
        and "по умолчанию выключен" in help_text
        and "загружаются только изменения между установленной и новой версией apk" in help_text
        and "старые загруженные обновления и устаревшие файлы веб-интерфейса удаляются" in help_text
        and "в версии для windows при запуске и после обновления также удаляются временные копии и недокачанные архивы" in help_text
        and "файлы прошлых версий, которых больше нет в новом релизе, вычищаются по списку файлов релиза" in help_text
        and "импортированное аудио колод, загруженные данные иероглифов и папка data сохраняются" in help_text,
        "help documents auto-pronounce, Android delta updates and Windows cleanup/prune",
    )
    check("цвет темы" in help_text and "скорость озвучки предложений" in help_text and "0,5×" in help_text and "0,75×" in help_text and "1×" in help_text, "help documents theme color and sentence speed settings")
    check("свободная" not in help_text, "help no longer mentions free training")
    check(
        "вкладка «статистика»" in help_text and "серию дней подряд" in help_text and "последних оценок" in help_text,
        "help documents the Statistics tab",
    )
    check(
        "ctrl+z" in help_text and "отменить" in help_text and "удаляется из истории" in help_text
        and "на экране «готово»" in help_text
        and "видимая кнопка «отменить оценку» в верхней панели тренировки" in help_text
        and "отменить последнюю оценку" in help_text
        and "пока отмена оценки не переназначена, также работает z, если клавиша z не назначена другому действию" in help_text
        and "в пустом поле пиньиня ctrl+z (или другая назначенная клавиша или сочетание отмены оценки, кроме обычной буквы)" in help_text
        and "обычные буквы в поле просто вводятся" in help_text,
        "help explains rating undo with the visible train-bar button, legacy Z alias, empty-field rule and the summary button",
    )
    check(
        "по умолчанию r — слово, t — предложение" in help_text
        and "по умолчанию r и t" in help_text and "по умолчанию t, меняется в «настройках»" in help_text
        and "показывают только иконку и свою горячую клавишу" in help_text
        and "без текста" in help_text and "текстовой подписи у кнопки нет" in help_text
        and "указана прямо на кнопке" in help_text
        and "показывают свои горячие клавиши" not in help_text,
        "help explains icon-only audio buttons: speaker icon + configurable R/T keycaps, no text labels",
    )
    check(
        "маленькая кнопка с иконкой zhonga.ru" in help_text
        and "открывает поиск этого предложения на zhonga.ru" in help_text,
        "help explains the icon-only zhonga.ru search button",
    )
    check(
        "скрывать перевод предложения под спойлером" in help_text
        and "пока не нажать на спойлер" in help_text
        and "повторное нажатие снова прячет перевод" in help_text,
        "help explains the context translation spoiler setting",
    )
    check(
        "отдельный переключатель «скрывать пиньинь предложения под спойлером»" in help_text
        and "прячет пиньинь контекста до нажатия на его спойлер" in help_text
        and "оба спойлера работают независимо" in help_text,
        "help explains the separate pinyin context spoiler setting",
    )
    check(
        "отменить последнюю нарисованную черту" in help_text
        and "клавишей z" in help_text
        and "пока поле пиньиня в фокусе, z вводится как обычная буква, а backspace удаляет символы" in help_text,
        "help explains Z undo for the last drawn Writing stroke and that Z stays a pinyin letter in the field",
    )
    check(
        "все изменения сохраняются автоматически сразу после изменения настройки" in help_text
        and "кнопка «сохранить» не нужна" in help_text
        and "сбрасывает все настройки к исходным значениям и сразу сохраняет их" in help_text,
        "help explains automatic settings saving and that «По умолчанию» saves defaults immediately",
    )
    check(
        "переназначаются все действия тренировки" in help_text
        and "«отменить оценку» (по умолчанию ctrl+z)" in help_text
        and "«подсказка writing» (h)" in help_text
        and "«отменить последний штрих writing» (z)" in help_text
        and "«очистить все клетки writing» (delete)" in help_text
        and "«повторить порядок черт writing» (p)" in help_text
        and "сочетание с ctrl, alt, shift" in help_text
        and "учитывается физическая клавиша, поэтому русская раскладка не мешает" in help_text
        and "две настройки не могут совпадать" in help_text
        and "назначенные клавиши показываются прямо на кнопках тренировки" in help_text,
        "help explains all nine configurable training hotkeys, combos, physical-key matching, uniqueness and key labels on buttons",
    )
    check(
        "закреплены за тренировкой" not in help_text and "все четыре клавиши не должны совпадать" not in help_text
        and "для горячих клавиш оценок и прослушивания" not in help_text,
        "help no longer describes pinned H/Z/Backspace keys or only four configurable hotkeys",
    )
    check(
        "new_per_day" not in help_text
        and "дневные лимиты" in help_text
        and "новых карточек в день" in help_text and "повторений в день" in help_text
        and "0 — без ограничения" in help_text
        and "лимиты общие для всех колод внутри режима" in help_text
        and "действуют на локальный календарный день" in help_text
        and "изучаемые и повторно изучаемые карточки всегда доступны сверх лимита" in help_text,
        "help explains daily limits: names, 0 = unlimited, global per mode, local day, learning exempt",
    )
    check(
        "экран «на сегодня всё»" in help_text and "продолжить сверх лимита" in help_text
        and "открывает тренировку без ограничений до конца сессии" in help_text,
        "help explains the «На сегодня всё» screen and «Продолжить сверх лимита»",
    )
    check(
        "порог трудных карточек" in help_text and "по умолчанию 8" in help_text
        and "бейдж «трудная»" in help_text and "автоматически откладывается" in help_text
        and "снова получает «снова» в состоянии повторения" in help_text,
        "help explains the difficult-card threshold and automatic suspension",
    )
    check(
        "кнопка «отложить»" in help_text and "бейдж «отложена»" in help_text
        and "кнопка «вернуть»" in help_text and "возвращают отложенные карточки" in help_text,
        "help explains suspending and returning cards in the Cards tab",
    )
    check(
        "«новых карточек в день» и «повторений в день»" in help_text
        and "порог трудных карточек" in help_text and "отложенные" in help_text,
        "help documents the new limits/threshold settings and suspended counts in stats",
    )
    check(
        "есть «все колоды»" in help_text and "колонкой «колода»" in help_text
        and "доступны только для выбранной колоды" in help_text,
        "help explains the «Все колоды» scope and its column / disabled actions",
    )
    check(
        "несколько слов через пробел должны совпасть все" in help_text
        and "фраза в кавычках ищется целиком" in help_text
        and "буквы ё и е не различаются" in help_text
        and "совпадения подсвечиваются" in help_text,
        "help explains multi-token search, quoted phrases, ё/е folding and highlighting",
    )
    check(
        "фильтр оставляет карточки с выбранным статусом" in help_text
        and "новые, изучается, повторение, отложенные или трудные" in help_text,
        "help explains the status filter",
    )
    check(
        "клавиша / или ctrl+f" in help_text and "esc очищает поиск и фильтр" in help_text
        and "крестик в поле очищает поиск" in help_text,
        "help explains Cards search hotkeys (/ and Ctrl+F), Esc and the clear button",
    )
    check(
        "подсказка при наведении на бейдж статуса" in help_text
        and "срок, интервал, число оценок, срывов и лёгкость" in help_text,
        "help explains badge tooltips with due, interval, reps, lapses and ease",
    )
    check(
        "резервные копии и экспорт карточек" in help_text and "kai-backup" in help_text
        and "аудио импортированных колод" in help_text
        and "контрольными суммами sha-256" in help_text
        and "проверяет архив (пути, манифест, контрольные суммы, целостность sqlite)" in help_text
        and "автоматически сохраняет текущие базу и медиа" in help_text
        and "старые копии .db" in help_text,
        "help documents full backups (DB + media + manifest), archive verification and the automatic pre-restore copy",
    )
    check(
        "экспортировать в csv" in help_text and "utf-8" in help_text and "разделителем «;»" in help_text
        and "24 колонки" in help_text and "отложена" in help_text and "трудная" in help_text
        and "файлы экспорта можно скачать или удалить" in help_text,
        "help documents CSV export: UTF-8, semicolon, 24 columns, progress flags, download/delete",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)

    # ---------------------------------------------------------- 5. cards
    log("[5] Cards: deck selector, list, search, speaker, clickable hanzi, CRUD")
    nav(page, "cards")
    wait_visible(page, "#cards-tbody tr")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    check(text(page, ".page-head h1") == "Карточки", "cards heading")
    check(page.locator("#cards-deck").count() == 1 and page.locator("#cards-deck").input_value() == "1", "deck selector defaults to the built-in deck")
    deck_opts = page.eval_on_selector_all("#cards-deck option", "els => els.map(e => ({v: e.value, t: e.textContent.trim()}))")
    check(deck_opts == cards_deck_options(300), "deck selector lists all 7 bundled decks with card counts", deck_opts)
    meta_state = page.evaluate(
        """() => {
            const meta = document.querySelector('.cards-meta');
            const cs = getComputedStyle(meta);
            const count = meta.querySelector('#cards-count');
            const metaRect = meta.getBoundingClientRect();
            const countRect = count.getBoundingClientRect();
            return {
                children: Array.from(meta.children).map(e => e.id),
                text: meta.textContent.replace(/\\s+/g, ' ').trim(),
                justify: cs.justifyContent,
                titleNodes: document.querySelectorAll('#cards-deck-title, .cards-deck-title, .cards-meta .deck-tag').length,
                leftGap: Math.round(countRect.left - metaRect.left),
                rightGap: Math.round(metaRect.right - countRect.right),
            };
        }"""
    )
    check(
        meta_state["children"] == ["cards-count"] and meta_state["text"] == "Карточек: 300"
        and meta_state["justify"] in ("flex-end", "flow-end")
        and meta_state["titleNodes"] == 0
        and meta_state["rightGap"] <= 40 and meta_state["leftGap"] >= 200
        and meta_state["rightGap"] < meta_state["leftGap"],
        "Cards meta shows only the right-aligned counter: no duplicate deck title or built-in badge (the deck is in the selector)",
        meta_state,
    )
    check(norm(text(page, "#cards-count")) == "Карточек: 300", "cards counter shows 300", text(page, "#cards-count"))
    footnote = norm(text(page, ".cards-footnote"))
    check(
        "состав" in footnote and "динамика" in footnote and "независимые статусы" in footnote
        and "Writing" in footnote and "Anki/Quizlet" in footnote,
        "cards footnote explains clickable hanzi, the speaker and independent statuses",
        footnote,
    )
    check(
        "«Отложить»" in footnote and "«Отложена»" in footnote and "«Вернуть»" in footnote and "«Трудная»" in footnote,
        "cards footnote explains «Отложить»/«Вернуть», the «Отложена» badge and the «Трудная» badge",
        footnote,
    )
    check(page.locator(".cards-page .sub").count() == 0, "no page subtitle")
    check(page.locator("#cards-tbody tr").first.inner_text().strip().startswith("1"), "first row starts with idx 1")
    headers = page.eval_on_selector_all(".cards-table thead th", "els => els.map(e => e.textContent.trim())")
    check(headers == ["№", "Слово", "Иероглифы", "Пиньинь", "Writing", "Anki/Quizlet", ""], "cards table has separate Writing and Anki/Quizlet status columns", headers)
    check(
        page.locator('#cards-tbody .status-cell[data-mode="writing"]').count() == 300
        and page.locator('#cards-tbody .status-cell[data-mode="anki"]').count() == 300,
        "every cards row carries two independent status cells (writing and anki)",
    )
    first_status = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            return {
                writing: row.querySelector('.status-cell[data-mode="writing"] .status-badges').textContent.trim(),
                anki: row.querySelector('.status-cell[data-mode="anki"] .status-badges').textContent.trim(),
            };
        }"""
    )
    check(first_status == {"writing": "Изучается", "anki": "Изучается"}, "card 1 shows Writing and Anki both Изучается independently", first_status)
    dist_before = page.evaluate(
        """() => {
            const cols = (mode) => Array.from(document.querySelectorAll('#cards-tbody .status-cell[data-mode="' + mode + '"] .status-badges')).map(e => e.textContent.trim());
            const summary = (list) => ({len: list.length, new: list.filter(x => x === 'Новая').length, learning: list.filter(x => x === 'Изучается').length, review: list.filter(x => x === 'Повторение').length});
            return {writing: summary(cols('writing')), anki: summary(cols('anki'))};
        }"""
    )
    check(
        dist_before["writing"] == {"len": 300, "new": 294, "learning": 6, "review": 0}
        and dist_before["anki"] == {"len": 300, "new": 297, "learning": 3, "review": 0},
        "cards table before any reset: Writing 294 new / 6 learning / 0 review; Anki 297 / 3 / 0",
        dist_before,
    )

    # Each status cell holds badges plus its own suspend/resume toggle.
    check(
        page.locator("#cards-tbody .status-badges").count() == 600
        and page.locator("#cards-tbody button.status-toggle").count() == 600
        and page.locator("#cards-tbody .badge-suspended, #cards-tbody .badge-leech").count() == 0,
        "all 600 status cells start with plain status badges and an «Отложить» toggle, without suspended/leech badges",
    )
    first_toggles = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const info = (mode) => {
                const cell = row.querySelector('.status-cell[data-mode="' + mode + '"]');
                const btn = cell.querySelector('button.status-toggle');
                return {
                    text: btn.textContent.trim(),
                    action: btn.dataset.action,
                    mode: btn.dataset.mode,
                    id: btn.dataset.id,
                    badges: Array.from(cell.querySelectorAll('.status-badges .badge')).map(e => e.textContent.trim()),
                    title: btn.getAttribute('title'),
                };
            };
            return {writing: info('writing'), anki: info('anki')};
        }"""
    )
    check(
        first_toggles["writing"] == {
            "text": "Отложить", "action": "suspend", "mode": "writing", "id": str(cards_builtin[1]["id"]),
            "badges": ["Изучается"], "title": "Отложить карточку и не показывать в тренировке (Writing)",
        }
        and first_toggles["anki"] == {
            "text": "Отложить", "action": "suspend", "mode": "anki", "id": str(cards_builtin[1]["id"]),
            "badges": ["Изучается"], "title": "Отложить карточку и не показывать в тренировке (Anki/Quizlet)",
        },
        "card 1 status cells carry «Отложить» toggles targeting Writing and Anki/Quizlet independently",
        first_toggles,
    )
    # Suspend card 1 in Writing through the UI: only Writing changes.
    page.locator('#cards-tbody tr').first.locator('.status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка отложена (Writing).")
    page.wait_for_function(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            if (!row) return false;
            const w = row.querySelector('.status-cell[data-mode="writing"]');
            const a = row.querySelector('.status-cell[data-mode="anki"]');
            if (!w || !a) return false;
            return !!w.querySelector('.badge-suspended')
                && w.querySelector('button.status-toggle').textContent.trim() === 'Вернуть'
                && !a.querySelector('.badge-suspended')
                && a.querySelector('button.status-toggle').textContent.trim() === 'Отложить';
        }"""
    )
    suspended_cell = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const read = (mode) => {
                const cell = row.querySelector('.status-cell[data-mode="' + mode + '"]');
                const btn = cell.querySelector('button.status-toggle');
                return {
                    badges: Array.from(cell.querySelectorAll('.status-badges .badge')).map(e => e.textContent.trim()),
                    text: btn.textContent.trim(),
                    title: btn.getAttribute('title'),
                };
            };
            return {writing: read('writing'), anki: read('anki')};
        }"""
    )
    check(
        suspended_cell["writing"] == {
            "badges": ["Изучается", "Отложена"], "text": "Вернуть",
            "title": "Вернуть карточку в тренировку (Writing)",
        }
        and suspended_cell["anki"] == {
            "badges": ["Изучается"], "text": "Отложить",
            "title": "Отложить карточку и не показывать в тренировке (Anki/Quizlet)",
        },
        "«Отложить» in Writing adds the «Отложена» badge and turns the button into «Вернуть» only for Writing",
        suspended_cell,
    )
    c1_suspended = {c["id"]: c for c in api("/api/cards?deck_id=1")["cards"]}[cards_builtin[1]["id"]]
    check(
        c1_suspended["modes"]["writing"]["suspended"] is True and c1_suspended["modes"]["anki"]["suspended"] is False
        and c1_suspended["suspended"] is True and c1_suspended["leech"] is False
        and c1_suspended["modes"]["writing"]["state"] == "learning",
        "API: card 1 is suspended in Writing only, its learning state is kept",
        c1_suspended["modes"],
    )
    ov_suspended = api("/api/overview")
    d_suspended = ov_suspended["deck"]
    check(
        d_suspended["modes"]["writing"] == mode_stats(new_count=294, learning_count=5, suspended_count=1)
        and d_suspended["modes"]["anki"] == mode_stats(new_count=297, learning_count=3)
        and (d_suspended["learning_count"], d_suspended["suspended_count"]) == (5, 1),
        "overview while card 1 is suspended: Writing 294 new / 5 learning / 1 suspended, Anki unchanged",
        d_suspended["modes"],
    )
    card1_due = {
        row["mode"]: row["due_at"]
        for row in db_query(
            "SELECT mode, due_at FROM progress WHERE card_id = ? AND mode IN ('writing', 'anki')",
            (cards_builtin[1]["id"],),
        )
    }
    db_exec(
        "UPDATE progress SET due_at = 0 WHERE card_id = ? AND mode IN ('writing', 'anki')",
        (cards_builtin[1]["id"],),
    )
    q_w_susp = api("/api/session?deck_id=1")
    q_a_susp = api("/api/session?deck_id=1&type=anki")
    check(
        len(q_w_susp["queue"]) == 294 and cards_builtin[1]["id"] not in {item["id"] for item in q_w_susp["queue"]}
        and len(q_a_susp["queue"]) == 298 and cards_builtin[1]["id"] in {item["id"] for item in q_a_susp["queue"]},
        "Writing queue excludes the due suspended card 1 (294 new left) while the Anki queue still has 298 cards including card 1",
        (len(q_w_susp["queue"]), len(q_a_susp["queue"])),
    )
    # Return it through the UI: badges and sessions come back.
    page.locator('#cards-tbody tr').first.locator('.status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка возвращена в тренировку (Writing).")
    page.wait_for_function(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            if (!row) return false;
            const w = row.querySelector('.status-cell[data-mode="writing"]');
            return !!w && !w.querySelector('.badge-suspended')
                && w.querySelector('button.status-toggle').textContent.trim() === 'Отложить'
                && Array.from(w.querySelectorAll('.status-badges .badge')).map(e => e.textContent.trim()).join(',') === 'Изучается';
        }"""
    )
    c1_resumed = {c["id"]: c for c in api("/api/cards?deck_id=1")["cards"]}[cards_builtin[1]["id"]]
    check(
        c1_resumed["modes"]["writing"]["suspended"] is False and c1_resumed["modes"]["writing"]["state"] == "learning"
        and api("/api/overview")["deck"]["modes"]["writing"] == mode_stats(new_count=294, learning_count=6, due_count=1),
        "«Вернуть» clears card 1 suspension in Writing only and restores overview counts",
        c1_resumed["modes"]["writing"],
    )
    q_w_resumed = api("/api/session?deck_id=1")
    check(
        len(q_w_resumed["queue"]) == 295
        and cards_builtin[1]["id"] in {item["id"] for item in q_w_resumed["queue"]},
        "returned card 1 is back in the Writing queue as a due learning card (294 new + 1 = 295 cards)",
        len(q_w_resumed["queue"]),
    )
    for due_mode, due_value in card1_due.items():
        set_progress(cards_builtin[1]["id"], due_mode, due_at=due_value)

    # Sorting the Cards list by status (Writing or Anki/Quizlet, both directions).
    sort_opts = page.eval_on_selector_all("#cards-sort option", "els => els.map(e => ({v: e.value, t: e.textContent.trim()}))")
    check(
        sort_opts == [
            {"v": "default", "t": "По порядку (№)"},
            {"v": "writing-asc", "t": "Writing: новые → повторение"},
            {"v": "writing-desc", "t": "Writing: повторение → новые"},
            {"v": "anki-asc", "t": "Anki/Quizlet: новые → повторение"},
            {"v": "anki-desc", "t": "Anki/Quizlet: повторение → новые"},
        ],
        "cards toolbar has a status sort selector with all modes",
        sort_opts,
    )
    check(page.locator("#cards-sort").input_value() == "default", "cards sort defaults to deck order")
    sort_js = """(mode) => {
        const rank = { "Новая": 0, "Изучается": 1, "Повторение": 2 };
        const rows = Array.from(document.querySelectorAll("#cards-tbody tr"));
        const vals = rows.map(r => ({
            idx: Number(r.querySelector(".col-idx").textContent),
            st: rank[r.querySelector('.status-cell[data-mode="' + mode + '"] .status-badges').textContent.trim()],
        }));
        const seq = vals.map(v => v.st);
        return {
            n: vals.length,
            first: vals[0],
            last: vals[vals.length - 1],
            asc: seq.every((v, i) => i === 0 || seq[i - 1] <= v),
            desc: seq.every((v, i) => i === 0 || seq[i - 1] >= v),
            stable: vals.every((v, i) => i === 0 || vals[i - 1].st !== v.st || vals[i - 1].idx <= v.idx),
        };
    }"""
    page.select_option("#cards-sort", "writing-asc")
    w_asc = page.evaluate(sort_js, "writing")
    check(
        w_asc["n"] == 300 and w_asc["asc"] and w_asc["stable"]
        and w_asc["first"]["st"] == 0 and w_asc["last"]["st"] == 1,
        "sort by Writing status (new → learning) groups statuses and keeps idx order inside a group",
        w_asc,
    )
    page.select_option("#cards-sort", "writing-desc")
    w_desc = page.evaluate(sort_js, "writing")
    check(
        w_desc["n"] == 300 and w_desc["desc"] and w_desc["stable"]
        and w_desc["first"]["st"] == 1 and w_desc["last"]["st"] == 0,
        "reverse Writing status sort puts learning cards first and new cards last",
        w_desc,
    )
    page.select_option("#cards-sort", "anki-asc")
    a_asc = page.evaluate(sort_js, "anki")
    check(
        a_asc["n"] == 300 and a_asc["asc"] and a_asc["stable"]
        and a_asc["first"]["st"] == 0 and a_asc["last"]["st"] == 1,
        "sort by Anki/Quizlet status (new → learning) uses the second independent status column",
        a_asc,
    )
    page.select_option("#cards-sort", "anki-desc")
    a_desc = page.evaluate(sort_js, "anki")
    check(
        a_desc["n"] == 300 and a_desc["desc"] and a_desc["stable"]
        and a_desc["first"]["st"] == 1 and a_desc["last"]["st"] == 0,
        "reverse Anki/Quizlet status sort puts its learning cards first",
        a_desc,
    )
    page.select_option("#cards-sort", "writing-asc")
    page.fill("#cards-search", "y")
    page.wait_for_function(
        "() => { const rows = document.querySelectorAll('#cards-tbody tr'); return rows.length >= 1 && document.querySelector('#cards-count').textContent.startsWith('Найдено '); }"
    )
    y_sorted = page.evaluate(sort_js, "writing")
    y_count = norm(text(page, "#cards-count"))
    check(
        y_sorted["n"] >= 1 and y_sorted["asc"] and y_sorted["stable"]
        and y_count == f"Найдено {y_sorted['n']} из 300",
        "search results keep the selected status sort and filtered counter",
        (y_count, y_sorted["n"]),
    )
    page.fill("#cards-search", "")
    page.select_option("#cards-sort", "default")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    reset_sort = page.evaluate(
        """() => {
            const cols = (mode) => Array.from(document.querySelectorAll('#cards-tbody .status-cell[data-mode="' + mode + '"] .status-badges')).map(e => e.textContent.trim());
            const summary = (list) => ({len: list.length, new: list.filter(x => x === 'Новая').length, learning: list.filter(x => x === 'Изучается').length, review: list.filter(x => x === 'Повторение').length});
            const first = document.querySelector('#cards-tbody tr');
            return {
                firstIdx: first.querySelector('.col-idx').textContent.trim(),
                writing: summary(cols('writing')),
                anki: summary(cols('anki')),
                sort: document.querySelector('#cards-sort').value,
            };
        }"""
    )
    check(
        reset_sort == {"firstIdx": "1", "writing": dist_before["writing"], "anki": dist_before["anki"], "sort": "default"},
        "sort «По порядку (№)» restores deck order and status columns",
        reset_sort,
    )

    # Every seeded row has a speaker button that plays the zhonga recording.
    check(page.locator("#cards-tbody .row-say").count() == 300, "every built-in card row has a pronunciation button")
    first_say = page.locator("#cards-tbody tr").first.locator('.row-say[data-action="say"]')
    check(
        first_say.count() == 1 and first_say.locator("svg").count() == 1
        and first_say.get_attribute("aria-label") == "Прослушать: 一" and first_say.get_attribute("title") == "Прослушать",
        "first row has an icon speaker button labelled Прослушать: 一",
    )
    before_say = audio_count(page)
    first_say.click()
    wait_audio_new(page, before_say, "/static/audio/zhonga-001.mp3")
    row_play = page.evaluate(
        "(n) => ({paused: window.__audios[n].paused, cls: document.querySelector('#cards-tbody tr .row-say').classList.contains('is-playing')})",
        before_say,
    )
    check(not row_play["paused"] and row_play["cls"], "Cards speaker plays zhonga-001.mp3 and marks the row button", row_play)
    # A second click restarts the same recording instead of creating another Audio.
    first_say.click()
    page.wait_for_timeout(60)
    row_replay = page.evaluate(
        "(n) => ({count: window.__audios.length, paused: window.__audios[n].paused, time: window.__audios[n].currentTime, cls: document.querySelector('#cards-tbody tr .row-say').classList.contains('is-playing')})",
        before_say,
    )
    check(
        row_replay["count"] == before_say + 1 and not row_replay["paused"] and row_replay["cls"] and row_replay["time"] < 0.35,
        "second click in Cards restarts the same recording", row_replay,
    )
    # Slow it down so it is still playing when the search re-renders the list.
    page.evaluate("(n) => { window.__audios[n].playbackRate = 0.25; }", before_say)
    page.fill("#cards-search", "鸡蛋")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 1")
    row_stopped = page.evaluate(
        "(n) => ({paused: window.__audios[n].paused, ended: window.__audios[n].ended, playing: document.querySelectorAll('#cards-tbody .row-say.is-playing').length})",
        before_say,
    )
    check(row_stopped["paused"] and not row_stopped["ended"] and row_stopped["playing"] == 0, "searching stops the Cards audio", row_stopped)
    check(page.locator("#cards-tbody tr .row-say").count() == 1, "filtered seed row keeps its speaker button")
    check(norm(text(page, "#cards-count")) == "Найдено 1 из 300", "search shows the filtered counter", text(page, "#cards-count"))
    page.fill("#cards-search", "")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    check(page.locator("#cards-tbody .row-say").count() == 300, "clearing search restores all speaker buttons")
    page.fill("#cards-search", "ni3hao3")
    page.wait_for_function(
        "() => { const rows = document.querySelectorAll('#cards-tbody tr'); return rows.length === 1 && rows[0].textContent.includes('你好'); }"
    )
    check(norm(text(page, "#cards-count")) == "Найдено 1 из 300", "numeric pinyin search finds 你好 without spaces", text(page, "#cards-count"))
    page.fill("#cards-search", "nihao")
    page.wait_for_function(
        "() => { const rows = document.querySelectorAll('#cards-tbody tr'); return rows.length === 1 && rows[0].textContent.includes('你好'); }"
    )
    check(norm(text(page, "#cards-count")) == "Найдено 1 из 300", "tone-less pinyin search finds 你好", text(page, "#cards-count"))
    page.fill("#cards-search", "")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")

    # Clicking a hanzi in the table opens the composition modal.
    page.fill("#cards-search", "苹果")
    page.wait_for_function(
        "() => { const rows = document.querySelectorAll('#cards-tbody tr'); return rows.length >= 1 && rows.length < 50 && !!document.querySelector('#cards-tbody .hz-char[data-hz=\"果\"]'); }"
    )
    apple_rows = page.locator("#cards-tbody tr").count()
    check(1 <= apple_rows < 300, "search 苹果 filters the table", apple_rows)
    page.locator('#cards-tbody .hz-char[data-hz="果"]').first.click()
    wait_exact(page, ".components-modal .comp-hero-char", "果")
    check_formula(page, "⿱田木", "clicking 果 in the Cards table shows its composition formula")
    check(comp_cards(page) == ["田", "木"], "clicking 果 in the Cards table lists 田 and 木", comp_cards(page))
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator('#cards-tbody .hz-char[data-hz="果"]').count() >= 1, "closing the modal keeps the filtered table")
    page.fill("#cards-search", "")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")

    # Create a card in the built-in deck.
    page.click("#add-card")
    wait_visible(page, "#card-form")
    wait_modal_focus(page)
    check(norm(text(page, ".card-deck-note")) == "Колода: HSK 1 · HSKStory", "new card modal names the target deck", text(page, ".card-deck-note"))
    check(page.locator("#cf-hanzi-hint").count() == 0, "no inline hanzi hint in card modal")
    check(page.locator("#cf-ru").get_attribute("placeholder") == "привет", "ru placeholder is short")
    page.fill("#cf-ru", "тестовая карточка")
    page.fill("#cf-hanzi", "你好")
    pinyin_modal = page.locator("#cf-pinyin")
    pinyin_modal.click()
    page.keyboard.type("ni3 hao3")
    check(pinyin_modal.input_value() == "nǐ hǎo", "modal live tone: ni3 hao3 -> nǐ hǎo", pinyin_modal.input_value())
    page.click("#card-submit")
    wait_modal_closed(page)
    toast_text(page, "Карточка добавлена.")
    wait_visible(page, '#cards-tbody tr:has-text("тестовая карточка")')
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    check(norm(text(page, "#cards-count")) == "Карточек: 301", "cards counter updates after create", text(page, "#cards-count"))
    deck_opts = page.eval_on_selector_all("#cards-deck option", "els => els.map(e => e.textContent.trim())")
    check(deck_opts == cards_deck_option_texts(301), "deck selector count refreshes after create", deck_opts)
    row = page.locator("#cards-tbody tr", has_text="тестовая карточка")
    check(row.count() == 1, "new card row visible")
    row_text = norm(row.first.inner_text())
    check("你好" in row_text and "nǐ hǎo" in row_text and "Новая" in row_text, "new row contains hanzi, pinyin, status", row_text)
    check(row.first.locator('.hz-char[data-hz="你"]').count() == 1 and row.first.locator('.hz-char[data-hz="好"]').count() == 1, "new row hanzi are clickable buttons")
    created = [c for c in api("/api/cards?deck_id=1")["cards"] if c["ru"] == "тестовая карточка"]
    check(
        len(created) == 1 and created[0]["pinyin"] == "nǐ hǎo" and created[0]["idx"] == 301 and created[0]["deck_id"] == 1
        and created[0]["modes"]["writing"]["state"] == "new" and created[0]["modes"]["anki"]["state"] == "new",
        "API: created card idx 301 in the built-in deck, pinyin nǐ hǎo, both modes new",
        created[0],
    )
    # 你好 / nǐ hǎo is a seeded word (card 52), so its pronunciation comes from the shared audio map.
    check(
        created[0]["audio"] == "/static/audio/zhonga-052.mp3"
        and created[0]["example"] == {"hanzi": "", "pinyin": "", "ru": "", "en": "", "audio": None},
        "new card matching a seeded word gets its recording but no context", created[0],
    )
    state["created_id"] = created[0]["id"]

    # Edit the card through search.
    search = page.locator("#cards-search")
    search.fill("тестовая")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 1")
    check(page.locator("#cards-tbody tr").count() == 1, "search narrows to 1 row")
    page.click('#cards-tbody button[data-action="edit"]')
    wait_visible(page, "#card-form")
    wait_modal_focus(page)
    check(page.locator("#cf-ru").input_value() == "тестовая карточка", "edit modal prefilled ru")
    check(page.locator("#cf-hanzi").input_value() == "你好", "edit modal prefilled hanzi")
    check(page.locator("#cf-pinyin").input_value() == "nǐ hǎo", "edit modal prefilled pinyin")
    page.fill("#cf-ru", "тестовая карточка (изм.)")
    page.click("#card-submit")
    wait_modal_closed(page)
    toast_text(page, "Сохранено.")
    wait_text(page, "#cards-tbody", "тестовая карточка (изм.)")
    check(page.locator("#cards-tbody tr").count() == 1, "search result updated after edit")
    edited = [c for c in api("/api/cards?deck_id=1")["cards"] if c["id"] == state["created_id"]][0]
    check(edited["ru"] == "тестовая карточка (изм.)" and edited["hanzi"] == "你好", "API: card edited", edited)

    # Validation error inside modal (short, no hint above the field).
    page.fill("#cards-search", "")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    page.click("#add-card")
    wait_visible(page, "#card-form")
    wait_modal_focus(page)
    page.fill("#cf-ru", "Плохая карточка")
    page.fill("#cf-hanzi", "abc")
    page.locator("#cf-pinyin").click()
    page.keyboard.type("hao3")
    check(page.locator("#cf-pinyin").input_value() == "hǎo", "modal live tone hao3 -> hǎo")
    page.click("#card-submit")
    wait_visible(page, "#card-form-error")
    err = text(page, "#card-form-error")
    check("иероглиф" in err.lower() or "китай" in err.lower(), "server validation error shown in modal", err)
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(api("/api/overview")["total_cards"] == 301, "invalid card was not created")
    check(page.locator("#cards-tbody tr").count() == 301, "table unchanged after the rejected card")
    # A deliberate 400 response from the API logs "Failed to load resource" in Chromium.
    state["console_errors"] = [e for e in state["console_errors"] if "Failed to load resource" not in e]

    # Delete the created card.
    page.fill("#cards-search", "тестовая")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 1")
    check(page.locator("#cards-tbody tr").count() == 1, "search finds the edited card")
    page.click('#cards-tbody button[data-action="delete"]')
    wait_visible(page, "#confirm-delete")
    check("Удалить карточку?" in text(page, ".modal-head h2"), "delete confirmation modal")
    confirm_card = norm(text(page, ".modal-quote"))
    check("你好" in confirm_card and "тестовая карточка (изм.)" in confirm_card, "delete confirmation quotes the card", confirm_card)
    page.click("#confirm-delete")
    wait_modal_closed(page)
    toast_text(page, "Карточка удалена.")
    wait_text(page, "#cards-tbody", "Ничего не найдено")
    check("Ничего не найдено" in text(page, "#cards-tbody"), "empty search message after delete")
    check(page.locator("#cards-tbody tr").count() == 1, "empty state is one row")
    page.fill("#cards-search", "")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    check(page.locator("#cards-tbody tr").count() == 300, "back to 300 cards")
    check(norm(text(page, "#cards-count")) == "Карточек: 300", "cards counter back to 300")
    deck_opts = page.eval_on_selector_all("#cards-deck option", "els => els.map(e => e.textContent.trim())")
    check(deck_opts == cards_deck_option_texts(300), "deck selector count refreshes after delete", deck_opts)
    check(all(c["id"] != state["created_id"] for c in api("/api/cards?deck_id=1")["cards"]), "deleted card gone from API")
    revs_all = db_query("SELECT COUNT(*) AS n FROM reviews WHERE card_id = ?", (state["created_id"],))
    check(revs_all[0]["n"] == 0, "no stray reviews for the deleted card")

    # Separate reset buttons ask for confirmation for their own mode; cancel keeps both modes.
    check(page.locator("#reset-cards").count() == 0, "the old shared reset button is gone")
    check(
        page.locator("#reset-cards-writing").count() == 1 and text(page, "#reset-cards-writing") == "Сбросить Writing"
        and page.locator("#reset-cards-anki").count() == 1 and text(page, "#reset-cards-anki") == "Сбросить Anki",
        "cards page has separate reset buttons for Writing and Anki",
    )
    check(text(page, ".page-head-actions #add-card") == "Новая карточка", "add card button stays in the page head actions")
    page.click("#reset-cards-writing")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Writing?", "Writing reset confirmation modal title", text(page, ".modal #modal-title"))
    reset_warn = norm(text(page, ".modal .modal-text"))
    check(
        "HSK 1 · HSKStory" in reset_warn and "300" in reset_warn and "Writing" in reset_warn
        and "«Новая»" in reset_warn and "Anki/Quizlet" in reset_warn and "сохранятся" in reset_warn,
        "Writing reset confirmation names the deck, mode, card count and that Anki statuses are kept",
        reset_warn,
    )
    check(
        text(page, ".modal #confirm-reset-cards") == "Сбросить Writing" and text(page, ".modal .modal-actions .btn-ghost") == "Отмена",
        "Writing reset modal has cancel and its own confirm button",
    )
    page.click(".modal .modal-actions .btn-ghost")
    wait_modal_closed(page)
    cards_after_cancel = api("/api/cards?deck_id=1")["cards"]
    writing_after_cancel = {c["idx"]: (c["modes"]["writing"]["state"], c["modes"]["writing"]["reps"]) for c in cards_after_cancel}
    anki_after_cancel = {c["idx"]: (c["modes"]["anki"]["state"], c["modes"]["anki"]["reps"]) for c in cards_after_cancel}
    check(
        writing_after_cancel[1] == ("learning", 1) and writing_after_cancel[2] == ("learning", 1)
        and writing_after_cancel[3] == ("learning", 1) and writing_after_cancel[4] == ("learning", 1)
        and writing_after_cancel[5] == ("learning", 1) and writing_after_cancel[6] == ("learning", 1)
        and anki_after_cancel[1] == ("learning", 1) and anki_after_cancel[2] == ("learning", 1)
        and anki_after_cancel[3] == ("learning", 1) and anki_after_cancel[4] == ("new", 0),
        "cancelling the Writing reset leaves both Writing and Anki progress unchanged",
        (writing_after_cancel, anki_after_cancel),
    )
    check(db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"] == 9, "cancelling the reset writes no reviews")
    # Missing/invalid mode is rejected by the reset API.
    missing_status, missing_body = api_error("/api/decks/1/reset", "POST", {})
    check(
        missing_status == 400 and missing_body == {"error": "Укажите режим сброса: writing или anki."},
        "reset API without mode returns 400",
        (missing_status, missing_body),
    )
    bad_status, bad_body = api_error("/api/decks/1/reset", "POST", {"mode": "free"})
    check(
        bad_status == 400 and bad_body == {"error": "Укажите режим сброса: writing или anki."},
        "reset API rejects an unknown mode with 400",
        (bad_status, bad_body),
    )
    check(db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"] == 9, "rejected reset API calls write nothing")
    # Anki reset modal opens with its own wording and can be cancelled with Esc.
    page.click("#reset-cards-anki")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Anki?", "Anki reset confirmation modal title", text(page, ".modal #modal-title"))
    anki_warn = norm(text(page, ".modal .modal-text"))
    check(
        "HSK 1 · HSKStory" in anki_warn and "300" in anki_warn and "Anki/Quizlet" in anki_warn
        and "«Новая»" in anki_warn and "Writing" in anki_warn and "сохранятся" in anki_warn
        and text(page, ".modal #confirm-reset-cards") == "Сбросить Anki",
        "Anki reset confirmation names the Anki/Quizlet mode and that Writing statuses are kept",
        anki_warn,
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    after_modal_cancel = {c["idx"]: (c["modes"]["writing"]["reps"], c["modes"]["anki"]["reps"]) for c in api("/api/cards?deck_id=1")["cards"]}
    check(
        after_modal_cancel[1] == (1, 1) and after_modal_cancel[2] == (1, 1) and after_modal_cancel[4] == (1, 0),
        "closing the Anki reset modal keeps both modes' progress",
        after_modal_cancel,
    )

    # --------------------------------- 5b. added bundled deck (HSK 2)
    log("[5b] Added bundled HSK 2 deck: Cards selector, adapted content, bundled audio, Anki training")
    hsk2_cards = api("/api/cards?deck_id=2")["cards"]
    hsk2_first = hsk2_cards[0]
    check(
        len(hsk2_cards) == 197
        and hsk2_first["idx"] == 1 and hsk2_first["hanzi"] == "一会儿" and hsk2_first["pinyin"] == "yí huìr"
        and hsk2_first["en"] == "a moment" and bool(re.search(r"[А-Яа-яЁё]", hsk2_first["ru"]))
        and hsk2_first["example"]["hanzi"] == "我们休息一会儿吧。"
        and hsk2_first["example"]["en"] == "Let's rest for a moment."
        and bool(re.search(r"[А-Яа-яЁё]", hsk2_first["example"]["ru"]))
        and hsk2_first["audio"] == "/static/audio/bundled/hsk2/word-001.mp3"
        and hsk2_first["example"]["audio"] == "/static/audio/bundled/hsk2/example-001.mp3",
        "API: HSK 2 has 197 cards with adapted card 1 (一会儿, yí huìr, Russian prompt/example, bundled audio)",
        hsk2_first,
    )
    check(
        all(c["audio"] == f"/static/audio/bundled/hsk2/word-{c['idx']:03d}.mp3" for c in hsk2_cards)
        and all(c["example"]["audio"] == f"/static/audio/bundled/hsk2/example-{c['idx']:03d}.mp3" for c in hsk2_cards),
        "every HSK 2 card points to its own bundled word and example recording",
    )
    page.select_option("#cards-deck", str(SAMPLE_DECK_ID))
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 197")
    check(
        page.locator("#cards-deck").input_value() == "2" and page.locator("#cards-deck-title").count() == 0,
        "Cards deck selector switches to HSK 2 without a duplicate title row",
    )
    check(norm(text(page, "#cards-count")) == "Карточек: 197", "Cards counter shows 197 for HSK 2", text(page, "#cards-count"))
    h2_row = page.locator("#cards-tbody tr").first
    h2_row_text = norm(h2_row.inner_text())
    check(
        h2_row_text.startswith("1 ") and "一会儿" in h2_row_text and hsk2_first["ru"] in h2_row_text
        and "yí huìr" in h2_row_text
        and norm(h2_row.locator('.status-cell[data-mode="writing"] .status-badges').inner_text()) == "Новая"
        and norm(h2_row.locator('.status-cell[data-mode="anki"] .status-badges').inner_text()) == "Новая",
        "HSK 2 first row shows idx 1, 一会儿, yí huìr, Russian prompt and both statuses new",
        h2_row_text,
    )
    h2_cells = page.eval_on_selector_all("#cards-tbody .status-cell .status-badges", "els => els.map(e => e.textContent.trim())")
    check(h2_cells == ["Новая"] * (197 * 2), "HSK 2 table has 197 rows with both status columns new", {s: h2_cells.count(s) for s in set(h2_cells)})
    check(page.locator("#cards-tbody .row-say").count() == 197, "every HSK 2 row has a pronunciation button")
    h2_audio_n = audio_count(page)
    h2_row.locator(".row-say").click()
    wait_audio_new(page, h2_audio_n, "/static/audio/bundled/hsk2/word-001.mp3")
    page.evaluate("(n) => { window.__audios[n].playbackRate = 0.25; }", h2_audio_n)
    h2_playing = page.evaluate("(n) => ({paused: window.__audios[n].paused, cls: document.querySelector('#cards-tbody tr .row-say').classList.contains('is-playing')})", h2_audio_n)
    check(not h2_playing["paused"] and h2_playing["cls"], "HSK 2 Cards speaker plays bundled word-001.mp3 and marks the row", h2_playing)
    # Switching the Cards deck stops the recording and restores HSK 1.
    page.select_option("#cards-deck", "1")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    h2_stopped = page.evaluate(
        "(n) => ({paused: window.__audios[n].paused, ended: window.__audios[n].ended, playing: document.querySelectorAll('#cards-tbody .row-say.is-playing').length})",
        h2_audio_n,
    )
    check(h2_stopped["paused"] and not h2_stopped["ended"] and h2_stopped["playing"] == 0, "switching the Cards deck stops the HSK 2 recording", h2_stopped)
    check(
        page.locator("#cards-deck").input_value() == "1" and norm(text(page, "#cards-count")) == "Карточек: 300"
        and page.locator("#cards-deck-title").count() == 0,
        "Cards selector switches back to HSK 1 without a duplicate deck title",
        (page.locator("#cards-deck").input_value(), text(page, "#cards-count")),
    )
    # The largest deck is rendered in batches instead of all 5562 rows at once.
    page.select_option("#cards-deck", "7")
    page.wait_for_function(
        "() => document.querySelectorAll('#cards-tbody tr:not(.cards-more-row)').length === 500 && !!document.querySelector('#cards-more')"
    )
    check(
        norm(text(page, "#cards-count")) == "Карточек: 5 562" and "Показать ещё 500" in norm(text(page, "#cards-more")),
        "HSK 7–9 table paginates the first 500 rows with a Показать ещё button",
        (norm(text(page, "#cards-count")), norm(text(page, "#cards-more"))),
    )
    page.click("#cards-more")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr:not(.cards-more-row)').length === 1000")
    check(True, "Показать ещё adds the next 500 rows")
    page.select_option("#cards-deck", "1")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")

    # Train HSK 2 straight from the home deck step (hotkey 2) without rating.
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "home keeps the last chosen Writing deck step after Cards", text(page, ".home-crumbs"))
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-2")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "home deck step: Anki/Quizlet crumbs", text(page, ".home-crumbs"))
    page.keyboard.press("2")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", "一会儿")
    check(
        text(page, ".train-deck") == "HSK 2 · HSKStory" and norm(text(page, ".train-count")) == "Осталось: 197",
        "home hotkey 2 starts HSK 2 Anki training with 197 cards",
        (text(page, ".train-deck"), text(page, ".train-count")),
    )
    check(
        page.locator(".type-badge.is-anki").count() == 1 and page.locator("#anki-pinyin").count() == 1 and page.locator("#show-answer").count() == 1,
        "HSK 2 starts in Anki/Quizlet with the compact pinyin input and show-answer button",
    )
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    check(
        text(page, ".flash-ru") == hsk2_first["ru"] and text(page, ".answer-pinyin") == "yí huìr",
        "HSK 2 card 1 back shows the Russian prompt and yí huìr",
        (text(page, ".flash-ru"), text(page, ".answer-pinyin")),
    )
    check(
        page.locator("#flash-back .verdict-row").count() == 0
        and norm(text(page, "#flash-back .answer-compare .answer-mine")) == "не введён"
        and norm(page.locator("#flash-back").inner_text()).count("не введён") == 1,
        "HSK 2 card 1 revealed empty shows «не введён» only once, in the comparison",
        norm(page.locator("#flash-back").inner_text()),
    )
    check(
        text(page, ".context-hanzi") == hsk2_first["example"]["hanzi"] and text(page, ".context-ru") == hsk2_first["example"]["ru"],
        "HSK 2 card 1 context shows the sentence and Russian translation",
        (text(page, ".context-hanzi"), text(page, ".context-ru")),
    )
    h2_n1 = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, h2_n1, "/static/audio/bundled/hsk2/word-001.mp3")
    wait_audio_ended(page, h2_n1)
    h2_n2 = audio_count(page)
    page.click("#example-say-btn")
    wait_audio_new(page, h2_n2, "/static/audio/bundled/hsk2/example-001.mp3")
    h2_ex_state = btn_state(page, h2_n2, "#example-say-btn")
    check(not h2_ex_state["paused"] and abs(h2_ex_state["rate"] - 0.5) < 1e-9, "HSK 2 example audio uses the saved 0.5x speed", h2_ex_state)
    wait_audio_ended(page, h2_n2)
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "exiting HSK 2 returns home on the Anki/Quizlet deck step", text(page, ".home-crumbs"))
    check(
        norm(text(page, "#home-deck-2 .home-option-desc")) == "197 карточек · новых 197",
        "HSK 2 progress stays untouched after training without ratings",
        text(page, "#home-deck-2 .home-option-desc"),
    )
    nav(page, "cards")
    wait_visible(page, "#cards-deck")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    check(
        page.locator("#cards-deck").input_value() == "1" and norm(text(page, "#cards-count")) == "Карточек: 300",
        "Cards returns to HSK 1 with 300 rows after HSK 2 checks",
        (page.locator("#cards-deck").input_value(), text(page, "#cards-count")),
    )

    # --------------------------- 5c. all decks, search, filters, sort, tooltips
    log("[5c] All decks scope, multi-token search/highlighting, filters, toolbar sort, badge tooltips, suspend/leech")
    page.select_option("#cards-deck", "all")
    page.wait_for_function(
        """() => document.querySelectorAll('#cards-tbody tr .deck-chip').length === 500
            && (document.querySelector('#cards-count').textContent || '').trim() === 'Карточек: 10 898'"""
    )
    check(
        page.locator("#cards-deck").input_value() == "all" and page.locator("#cards-deck-title").count() == 0
        and norm(text(page, "#cards-count")) == "Карточек: 10 898",
        "all-decks scope keeps only the counter (no deck title row) and shows 10 898 cards",
        (page.locator("#cards-deck").input_value(), text(page, "#cards-count")),
    )
    deck_opts = page.eval_on_selector_all("#cards-deck option", "els => els.map(e => ({v: e.value, t: e.textContent.trim()}))")
    check(deck_opts == cards_deck_options(300), "deck selector starts with Все колоды · 10 898 followed by all 7 decks", deck_opts)
    check(
        page.locator("#reset-cards-writing").is_disabled()
        and page.locator("#reset-cards-anki").is_disabled()
        and page.locator("#add-card").is_disabled(),
        "all-decks scope disables the reset and add-card buttons",
    )
    check(
        all("Выберите колоду" in (page.locator(sel).get_attribute("title") or "")
            for sel in ("#reset-cards-writing", "#reset-cards-anki", "#add-card")),
        "disabled all-decks buttons explain that a deck must be selected",
    )
    headers = page.eval_on_selector_all(".cards-table thead th", "els => els.map(e => e.textContent.trim())")
    check(
        headers == ["№", "Колода", "Слово", "Иероглифы", "Пиньинь", "Writing", "Anki/Quizlet", ""],
        "all-decks table adds the Колода column (8 headers)",
        headers,
    )
    first_all_row = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const chip = row.querySelector('.deck-chip');
            return {
                idx: row.querySelector('.col-idx').textContent.trim(),
                chip: chip ? chip.textContent.trim() : null,
                title: chip ? chip.getAttribute('title') : null,
                cells: row.children.length,
            };
        }"""
    )
    check(
        first_all_row == {"idx": "1", "chip": "HSK 1", "title": "HSK 1 · HSKStory", "cells": 8},
        "first all-decks row is HSK 1 #1 with a short deck chip and full title",
        first_all_row,
    )
    row_301 = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr:nth-child(301)');
            const chip = row.querySelector('.deck-chip');
            return {
                idx: row.querySelector('.col-idx').textContent.trim(),
                hanzi: row.querySelector('.hanzi-cell').textContent.trim(),
                chip: chip ? chip.textContent.trim() : null,
                title: chip ? chip.getAttribute('title') : null,
            };
        }"""
    )
    check(
        row_301["idx"] == "1" and "一会儿" in row_301["hanzi"]
        and row_301["chip"] == "HSK 2" and row_301["title"] == "HSK 2 · HSKStory",
        "row 301 starts HSK 2 inside the all-decks list",
        row_301,
    )
    check(
        "Показано 500 из 10 898" in norm(text(page, ".cards-more-note"))
        and norm(text(page, "#cards-more")) == "Показать ещё 500",
        "all-decks first page shows 500 of 10 898 with a «Показать ещё 500» button",
        (text(page, ".cards-more-note"), text(page, "#cards-more")),
    )
    page.click("#cards-more")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr .deck-chip').length === 1000")
    row_1000 = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr:nth-child(1000)');
            const chip = row.querySelector('.deck-chip');
            return {
                idx: row.querySelector('.col-idx').textContent.trim(),
                chip: chip ? chip.textContent.trim() : null,
                title: chip ? chip.getAttribute('title') : null,
            };
        }"""
    )
    check(
        row_1000 == {"idx": "10", "chip": "HSK 4", "title": "HSK 4 · HSKStory"},
        "1000th all-decks row continues into HSK 4 at its own idx 10",
        row_1000,
    )

    def p4_rows():
        return page.evaluate(
            "() => Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty')).length"
        )

    def p4_wait_rows(n):
        page.wait_for_function(
            "(n) => Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty')).length === n",
            arg=n,
        )

    def p4_wait_count(expected):
        page.wait_for_function(
            "(t) => { const el = document.querySelector('#cards-count'); return !!el && el.textContent.trim() === t; }",
            arg=expected,
        )

    def p4_wait_search(n, count_text=None, idx=None, chip=None, contains=None):
        page.wait_for_function(
            """(arg) => {
                const rows = Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty'));
                if (rows.length !== arg.n) return false;
                if (arg.count && document.querySelector('#cards-count').textContent.trim() !== arg.count) return false;
                if (arg.idx && rows[0].querySelector('.col-idx').textContent.trim() !== arg.idx) return false;
                if (arg.chip) {
                    const chip = rows[0].querySelector('.deck-chip');
                    if (!chip || chip.textContent.trim() !== arg.chip) return false;
                }
                if (arg.contains && !rows[0].textContent.includes(arg.contains)) return false;
                return true;
            }""",
            arg={"n": n, "count": count_text, "idx": idx, "chip": chip, "contains": contains},
        )

    def p4_search(value, n, count_text=None, idx=None, chip=None, contains=None):
        page.fill("#cards-search", value)
        page.wait_for_timeout(200)
        p4_wait_search(n, count_text, idx, chip, contains)

    def p4_cell_marks():
        return page.evaluate(
            """() => {
                const row = document.querySelector('#cards-tbody tr');
                return {
                    ruMarks: Array.from(row.querySelectorAll('.ru-cell mark.search-hit')).map(e => e.textContent),
                    pyMarks: Array.from(row.querySelectorAll('.pinyin-cell mark.search-hit')).map(e => e.textContent),
                    hitChars: Array.from(row.querySelectorAll('.hz-char.is-hit')).map(e => e.dataset.hz),
                };
            }"""
        )

    # Cross-deck search with hanzi highlighting and the deck chip.
    p4_search("一会儿", 1, "Найдено 1 из 10 898", idx="1", chip="HSK 2", contains="一会儿")
    cross_search = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const chip = row.querySelector('.deck-chip');
            return {
                idx: row.querySelector('.col-idx').textContent.trim(),
                chip: chip.textContent.trim(),
                chipTitle: chip.getAttribute('title'),
                ru: row.querySelector('.ru-cell').textContent.trim(),
                pinyin: row.querySelector('.pinyin-cell').textContent.trim(),
                chars: Array.from(row.querySelectorAll('.hz-char')).map(e => ({ch: e.dataset.hz, hit: e.classList.contains('is-hit')})),
                ruMarks: row.querySelectorAll('.ru-cell mark.search-hit').length,
                pyMarks: row.querySelectorAll('.pinyin-cell mark.search-hit').length,
            };
        }"""
    )
    check(
        cross_search == {
            "idx": "1", "chip": "HSK 2", "chipTitle": "HSK 2 · HSKStory", "ru": "момент", "pinyin": "yí huìr",
            "chars": [{"ch": "一", "hit": True}, {"ch": "会", "hit": True}, {"ch": "儿", "hit": True}],
            "ruMarks": 0, "pyMarks": 0,
        },
        "search finds HSK 2 card 1 across all decks, shows its deck chip and highlights all 3 hanzi",
        cross_search,
    )

    # All tokens must match, in any fields; matches are highlighted.
    p4_search("здравствуйте привет", 1, "Найдено 1 из 10 898", idx="52", chip="HSK 1")
    multi_marks = p4_cell_marks()
    check(
        multi_marks == {"ruMarks": ["привет", "здравствуйте"], "pyMarks": [], "hitChars": []},
        "multi-token Russian search requires both words and highlights them in Слово",
        multi_marks,
    )

    p4_search("снова еще", 5, "Найдено 5 из 10 898", idx="62", chip="HSK 1")
    yo_rows = page.evaluate(
        """() => {
            const rows = Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty'));
            return {
                order: rows.map(r => r.querySelector('.deck-chip').textContent.trim() + '#' + r.querySelector('.col-idx').textContent.trim()),
                firstRu: rows[0].querySelector('.ru-cell').textContent,
                firstMarks: Array.from(rows[0].querySelectorAll('.ru-cell mark.search-hit')).map(e => e.textContent),
            };
        }"""
    )
    check(
        yo_rows["order"] == ["HSK 1#62", "HSK 3#102", "HSK 4#150", "HSK 4#927", "HSK 7–9#665"]
        and yo_rows["firstRu"] == "снова, ещё раз (в будущем)"
        and yo_rows["firstMarks"] == ["снова", "ещё"],
        "search folds ё→е, requires all tokens and highlights the original «ещё»",
        yo_rows,
    )

    p4_search("дешевый", 2, "Найдено 2 из 10 898", idx="53", chip="HSK 1")
    desh_rows = page.evaluate(
        """() => Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty')).map(r => ({
            key: r.querySelector('.deck-chip').textContent.trim() + '#' + r.querySelector('.col-idx').textContent.trim(),
            marks: Array.from(r.querySelectorAll('.ru-cell mark.search-hit')).map(e => e.textContent),
        }))"""
    )
    check(
        desh_rows == [
            {"key": "HSK 1#53", "marks": ["дешёвый"]},
            {"key": "HSK 7–9#878", "marks": ["дешёвый"]},
        ],
        "ё/е folding finds cards in different decks and highlights «дешёвый» in both",
        desh_rows,
    )

    p4_search("nihao привет", 1, "Найдено 1 из 10 898", idx="52", chip="HSK 1")
    mixed_marks = p4_cell_marks()
    check(
        mixed_marks == {"ruMarks": ["привет"], "pyMarks": ["nǐ hǎo"], "hitChars": []},
        "tokens can match different fields: pinyin without tones + Russian prompt",
        mixed_marks,
    )

    p4_search("ni3hao3", 1, "Найдено 1 из 10 898", idx="52", chip="HSK 1")
    check(p4_cell_marks() == {"ruMarks": [], "pyMarks": ["nǐ hǎo"], "hitChars": []}, "numeric pinyin token finds and highlights 你好 across all decks", p4_cell_marks())

    p4_search("nihao 你好", 1, "Найдено 1 из 10 898", idx="52", chip="HSK 1")
    check(
        p4_cell_marks() == {"ruMarks": [], "pyMarks": ["nǐ hǎo"], "hitChars": ["你", "好"]},
        "pinyin and hanzi tokens combine and both are highlighted",
        p4_cell_marks(),
    )

    p4_search("ni hao", 3, "Найдено 3 из 10 898", idx="52", chip="HSK 1")
    ni_hao_state = page.evaluate(
        """() => {
            const rows = Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty'));
            return {
                keys: rows.map(r => r.querySelector('.deck-chip').textContent.trim() + '#' + r.querySelector('.col-idx').textContent.trim()),
                marks: Array.from(rows[0].querySelectorAll('.pinyin-cell mark.search-hit')).map(e => e.textContent),
            };
        }"""
    )
    check(
        ni_hao_state["keys"] == ["HSK 1#52", "HSK 4#360", "HSK 7–9#5535"]
        and ni_hao_state["marks"] == ["nǐ", "hǎo"],
        "space-separated pinyin syllables are separate AND tokens and highlighted",
        ni_hao_state,
    )

    p4_search("привет школа", 0, "Найдено 0 из 10 898")
    check(
        "Ничего не найдено" in text(page, "#cards-tbody")
        and page.locator("#cards-reset-filters").count() == 1
        and norm(text(page, "#cards-reset-filters")) == "Сбросить поиск и фильтр",
        "zero-result search shows the empty state and reset button",
        text(page, "#cards-tbody"),
    )
    p4_search('"снова ещё"', 0, "Найдено 0 из 10 898")
    check("Ничего не найдено" in text(page, "#cards-tbody"), "quoted phrase needs contiguous words (снова, ещё has a comma)")
    p4_search('"снова, ещё"', 1, "Найдено 1 из 10 898", idx="62", chip="HSK 1")
    quoted_marks = p4_cell_marks()
    check(quoted_marks == {"ruMarks": ["снова, ещё"], "pyMarks": [], "hitChars": []}, "quoted phrase matches and highlights as one contiguous token", quoted_marks)

    check(page.locator("#cards-search-clear").is_visible(), "clear × appears when the search has text")
    page.click("#cards-search-clear")
    p4_wait_rows(500)
    p4_wait_count("Карточек: 10 898")
    clear_state = page.evaluate(
        "() => ({value: document.querySelector('#cards-search').value, active: document.activeElement.id, hidden: document.querySelector('#cards-search-clear').hidden})"
    )
    check(clear_state == {"value": "", "active": "cards-search", "hidden": True}, "clear × empties the search, hides itself and keeps focus in the input", clear_state)

    # Status filter: all 11 choices against compact API data.
    p4_filter_labels = [
        ("all", "Все карточки"),
        ("writing-new", "Writing: новые"),
        ("writing-learning", "Writing: изучается"),
        ("writing-review", "Writing: повторение"),
        ("writing-suspended", "Writing: отложенные"),
        ("writing-leech", "Writing: трудные"),
        ("anki-new", "Anki/Quizlet: новые"),
        ("anki-learning", "Anki/Quizlet: изучается"),
        ("anki-review", "Anki/Quizlet: повторение"),
        ("anki-suspended", "Anki/Quizlet: отложенные"),
        ("anki-leech", "Anki/Quizlet: трудные"),
    ]
    filter_opts = page.eval_on_selector_all("#cards-filter option", "els => els.map(e => ({v: e.value, t: e.textContent.trim()}))")
    check(
        filter_opts == [{"v": value, "t": label} for value, label in p4_filter_labels],
        "cards filter lists all 11 choices for both modes",
        filter_opts,
    )
    p4_all_cards = api("/api/cards?compact=1")["cards"]
    check(len(p4_all_cards) == BUNDLED_TOTAL, "compact API returns all 10 898 cards across the bundled decks", len(p4_all_cards))
    p4_expected = {"all": len(p4_all_cards)}
    for mode in ("writing", "anki"):
        p4_modes = [c["modes"][mode] for c in p4_all_cards]
        p4_expected[f"{mode}-new"] = sum(1 for s in p4_modes if s["state"] == "new")
        p4_expected[f"{mode}-learning"] = sum(1 for s in p4_modes if s["state"] in ("learning", "relearning"))
        p4_expected[f"{mode}-review"] = sum(1 for s in p4_modes if s["state"] == "review")
        p4_expected[f"{mode}-suspended"] = sum(1 for s in p4_modes if s["suspended"])
        p4_expected[f"{mode}-leech"] = sum(1 for s in p4_modes if s["leech"])
    p4_badge_cls = {
        "new": "badge-new", "learning": "badge-learning", "review": "badge-review",
        "suspended": "badge-suspended", "leech": "badge-leech",
    }
    for p4_value, _p4_label in p4_filter_labels:
        page.select_option("#cards-filter", p4_value)
        p4_n = p4_expected[p4_value]
        p4_expected_text = (
            "Карточек: 10 898" if p4_value == "all"
            else f"Найдено {format(p4_n, ',').replace(',', ' ')} из 10 898"
        )
        p4_wait_count(p4_expected_text)
        p4_wait_rows(min(p4_n, 500))
        check(norm(text(page, "#cards-count")) == p4_expected_text, f"filter {p4_value}: counter matches API count ({p4_n})", text(page, "#cards-count"))
        if p4_value != "all":
            p4_mode, p4_kind = p4_value.split("-", 1)
            if p4_n == 0:
                check(
                    "Ничего не найдено" in text(page, "#cards-tbody")
                    and page.locator("#cards-reset-filters").count() == 1,
                    f"filter {p4_value}: empty result shows the reset button",
                )
            else:
                p4_bad = page.evaluate(
                    """([mode, cls]) => {
                        const rows = Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty'));
                        return rows.filter(r => !r.querySelector('.status-cell[data-mode="' + mode + '"] .status-badges .' + cls)).length;
                    }""",
                    [p4_mode, p4_badge_cls[p4_kind]],
                )
                check(p4_bad == 0, f"filter {p4_value}: every rendered row has the {p4_kind} badge in {p4_mode}", p4_bad)
            check(
                page.locator("#cards-more").count() == (1 if p4_n > 500 else 0),
                f"filter {p4_value}: more button is shown iff more than 500 rows match",
            )

    # Filter AND search intersection + reset button.
    page.select_option("#cards-filter", "writing-new")
    p4_search("一会儿", 1, "Найдено 1 из 10 898", idx="1", chip="HSK 2", contains="一会儿")
    check(page.locator("#cards-filter").input_value() == "writing-new", "filter and search work together")
    page.select_option("#cards-filter", "writing-learning")
    p4_wait_rows(0)
    p4_wait_count("Найдено 0 из 10 898")
    check(
        "Ничего не найдено" in text(page, "#cards-tbody")
        and page.locator("#cards-reset-filters").count() == 1,
        "filter ∩ search with no matches shows the empty state and reset button",
    )
    page.click("#cards-reset-filters")
    p4_wait_rows(500)
    p4_wait_count("Карточек: 10 898")
    reset_state = page.evaluate(
        "() => ({q: document.querySelector('#cards-search').value, f: document.querySelector('#cards-filter').value, clearHidden: document.querySelector('#cards-search-clear').hidden})"
    )
    check(reset_state == {"q": "", "f": "all", "clearHidden": True}, "reset button clears both search and filter", reset_state)

    # Hotkeys: /, Ctrl+F, Esc in search / on page.
    page.locator(".page-head h1").click()
    page.keyboard.press("/")
    slash_state = page.evaluate("() => ({id: document.activeElement.id, tag: document.activeElement.tagName})")
    check(slash_state == {"id": "cards-search", "tag": "INPUT"}, "/ focuses the Cards search input", slash_state)
    page.keyboard.insert_text("一会儿")
    page.wait_for_timeout(200)
    p4_wait_search(1, "Найдено 1 из 10 898", idx="1", chip="HSK 2", contains="一会儿")
    page.keyboard.press("Escape")
    p4_wait_rows(500)
    p4_wait_count("Карточек: 10 898")
    esc_in_search = page.evaluate("() => ({id: document.activeElement.id, value: document.querySelector('#cards-search').value})")
    check(esc_in_search == {"id": "cards-search", "value": ""}, "Esc in a non-empty search clears it and keeps focus", esc_in_search)
    page.keyboard.press("Escape")
    esc_blur = page.evaluate("() => document.activeElement.id")
    check(esc_blur != "cards-search", "Esc in an empty search blurs the input", esc_blur)

    page.locator(".page-head h1").click()
    page.keyboard.press("Control+f")
    check(page.evaluate("() => document.activeElement.id") == "cards-search", "Ctrl+F focuses the Cards search from the page")
    page.keyboard.insert_text("一会儿")
    page.wait_for_timeout(200)
    p4_wait_search(1, "Найдено 1 из 10 898", idx="1", chip="HSK 2", contains="一会儿")
    page.locator(".page-head h1").click()
    page.keyboard.press("Control+f")
    ctrl_f_state = page.evaluate(
        "() => { const el = document.activeElement; return {id: el.id, value: el.value, start: el.selectionStart, end: el.selectionEnd}; }"
    )
    check(
        ctrl_f_state == {"id": "cards-search", "value": "一会儿", "start": 0, "end": 3},
        "Ctrl+F focuses and selects the existing search text",
        ctrl_f_state,
    )
    page.select_option("#cards-filter", "writing-new")
    page.locator(".page-head h1").click()
    page.keyboard.press("Escape")
    p4_wait_rows(500)
    p4_wait_count("Карточек: 10 898")
    esc_page = page.evaluate(
        "() => ({q: document.querySelector('#cards-search').value, f: document.querySelector('#cards-filter').value})"
    )
    check(esc_page == {"q": "", "f": "all"}, "Esc on the Cards page resets both search and filter", esc_page)

    # Toolbar status sort synced with Writing / Anki/Quizlet column header clicks.
    def p4_sort_state(mode):
        return page.evaluate(
            """(mode) => {
                const th = document.querySelector('.cards-table thead .status-head[data-mode="' + mode + '"]');
                const btn = th.querySelector('button.th-sort');
                const after = getComputedStyle(btn, '::after');
                return {
                    select: document.querySelector('#cards-sort').value,
                    cls: th.className,
                    aria: th.getAttribute('aria-sort'),
                    label: btn.textContent.trim(),
                    btnMode: btn.dataset.sortMode,
                    borderTop: after.borderTopWidth,
                    borderBottom: after.borderBottomWidth,
                };
            }""",
            mode,
        )

    def p4_ranks(mode):
        return page.evaluate(
            """(mode) => {
                const rows = Array.from(document.querySelectorAll('#cards-tbody tr')).filter(r => !r.classList.contains('cards-more-row') && !r.querySelector('.cards-empty'));
                return rows.map(r => {
                    const badge = r.querySelector('.status-cell[data-mode="' + mode + '"] .status-badges .badge');
                    if (!badge) return 9;
                    if (badge.classList.contains('badge-new')) return 0;
                    if (badge.classList.contains('badge-learning')) return 1;
                    if (badge.classList.contains('badge-review')) return 2;
                    return 9;
                });
            }""",
            mode,
        )

    def p4_click_head(mode):
        page.click('.cards-table thead .status-head[data-mode="' + mode + '"] button.th-sort')

    check(page.locator(".cards-table thead button.th-sort").count() == 2, "Writing and Anki/Quizlet headers are sort buttons")
    w_default = p4_sort_state("writing")
    a_default = p4_sort_state("anki")
    check(
        w_default["select"] == "default" and w_default["aria"] == "none" and w_default["cls"] == "status-head"
        and w_default["label"] == "Writing" and w_default["btnMode"] == "writing"
        and a_default["label"] == "Anki/Quizlet" and a_default["btnMode"] == "anki" and a_default["aria"] == "none",
        "column headers start without a sort direction",
        (w_default, a_default),
    )

    p4_click_head("writing")
    w_asc_s = p4_sort_state("writing")
    w_asc_r = p4_ranks("writing")
    check(
        w_asc_s["select"] == "writing-asc" and w_asc_s["aria"] == "ascending"
        and "is-sorted-asc" in w_asc_s["cls"]
        and w_asc_s["borderBottom"] == "5px" and w_asc_s["borderTop"] == "0px",
        "clicking Writing header once sorts ascending, syncs #cards-sort and shows the up arrow",
        w_asc_s,
    )
    check(len(w_asc_r) == 500 and all(a <= b for a, b in zip(w_asc_r, w_asc_r[1:])), "ascending Writing sort keeps visible rows new → review", w_asc_r[:12])

    p4_click_head("writing")
    w_desc_s = p4_sort_state("writing")
    w_desc_r = p4_ranks("writing")
    check(
        w_desc_s["select"] == "writing-desc" and w_desc_s["aria"] == "descending"
        and "is-sorted-desc" in w_desc_s["cls"]
        and w_desc_s["borderTop"] == "5px" and w_desc_s["borderBottom"] == "0px",
        "clicking Writing header twice sorts descending, syncs #cards-sort and shows the down arrow",
        w_desc_s,
    )
    check(
        len(w_desc_r) == 500 and all(a >= b for a, b in zip(w_desc_r, w_desc_r[1:]))
        and w_desc_r[0] > 0 and w_desc_r[-1] == 0,
        "descending Writing sort puts learning cards before new cards",
        w_desc_r[:12],
    )

    p4_click_head("writing")
    w_back = p4_sort_state("writing")
    w_back_first = page.evaluate(
        "() => { const r = document.querySelector('#cards-tbody tr'); return r.querySelector('.deck-chip').textContent.trim() + '#' + r.querySelector('.col-idx').textContent.trim(); }"
    )
    check(
        w_back["select"] == "default" and w_back["aria"] == "none" and w_back["cls"] == "status-head"
        and w_back_first == "HSK 1#1",
        "third click on Writing header returns to default deck order",
        (w_back, w_back_first),
    )

    p4_click_head("anki")
    a_asc_s = p4_sort_state("anki")
    a_asc_r = p4_ranks("anki")
    check(
        a_asc_s["select"] == "anki-asc" and a_asc_s["aria"] == "ascending"
        and "is-sorted-asc" in a_asc_s["cls"]
        and len(a_asc_r) == 500 and all(a <= b for a, b in zip(a_asc_r, a_asc_r[1:])),
        "clicking Anki/Quizlet header sorts ascending by the second status column",
        (a_asc_s, a_asc_r[:12]),
    )
    p4_click_head("anki")
    a_desc_s = p4_sort_state("anki")
    a_desc_r = p4_ranks("anki")
    check(
        a_desc_s["select"] == "anki-desc" and a_desc_s["aria"] == "descending"
        and "is-sorted-desc" in a_desc_s["cls"]
        and all(a >= b for a, b in zip(a_desc_r, a_desc_r[1:]))
        and a_desc_r[0] > 0 and a_desc_r[-1] == 0,
        "clicking Anki/Quizlet header twice sorts descending",
        (a_desc_s, a_desc_r[:12]),
    )
    p4_click_head("anki")
    a_back = p4_sort_state("anki")
    a_back_first = page.evaluate(
        "() => { const r = document.querySelector('#cards-tbody tr'); return r.querySelector('.deck-chip').textContent.trim() + '#' + r.querySelector('.col-idx').textContent.trim(); }"
    )
    check(
        a_back["select"] == "default" and a_back["aria"] == "none" and a_back["cls"] == "status-head"
        and a_back_first == "HSK 1#1",
        "third click on Anki/Quizlet header returns to default deck order",
        (a_back, a_back_first),
    )

    # Badge tooltips on the all-decks rows.
    badge_all = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const all = Array.from(document.querySelectorAll('#cards-tbody .status-badges .badge'));
            const read = (mode) => Array.from(row.querySelectorAll('.status-cell[data-mode="' + mode + '"] .status-badges .badge')).map(b => ({
                text: b.textContent.trim(),
                title: b.getAttribute('title') || '',
            }));
            return {
                total: all.length,
                missing: all.filter(b => !(b.getAttribute('title') || '').trim()).length,
                writing: read('writing'),
                anki: read('anki'),
            };
        }"""
    )
    w_tip = badge_all["writing"][0]["title"]
    a_tip = badge_all["anki"][0]["title"]
    check(
        badge_all["total"] == 1000 and badge_all["missing"] == 0,
        "every status badge on the 500 all-decks rows has a title tooltip",
        (badge_all["total"], badge_all["missing"]),
    )
    check(
        badge_all["writing"][0]["text"] == "Изучается" and badge_all["anki"][0]["text"] == "Изучается"
        and all(part in w_tip for part in ("Изучается", "оценок:", "срывов:", "лёгкость:"))
        and ("пора повторить" in w_tip or "следующий показ:" in w_tip)
        and all(part in a_tip for part in ("Изучается", "оценок:", "срывов:", "лёгкость:")),
        "learning badges explain state, next show/due, reps, lapses and ease in their tooltip",
        (w_tip, a_tip),
    )
    p4_search("一会儿", 1, "Найдено 1 из 10 898", idx="1", chip="HSK 2", contains="一会儿")
    new_badge_tips = page.eval_on_selector_all(
        "#cards-tbody .status-badges .badge",
        "els => els.map(e => ({text: e.textContent.trim(), title: e.getAttribute('title')}))",
    )
    check(
        new_badge_tips == [
            {"text": "Новая", "title": "Новая карточка — ещё не изучалась"},
            {"text": "Новая", "title": "Новая карточка — ещё не изучалась"},
        ],
        "new badges explain that the card has not been studied yet",
        new_badge_tips,
    )

    # Suspend / return in all-decks scope + suspended filter.
    page.locator('#cards-tbody .status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка отложена (Writing).")
    page.wait_for_function(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const w = row && row.querySelector('.status-cell[data-mode="writing"]');
            return !!w && !!w.querySelector('.badge-suspended')
                && w.querySelector('button.status-toggle').textContent.trim() === 'Вернуть';
        }"""
    )
    susp_ui = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const read = (mode) => {
                const cell = row.querySelector('.status-cell[data-mode="' + mode + '"]');
                const btn = cell.querySelector('button.status-toggle');
                return {
                    badges: Array.from(cell.querySelectorAll('.status-badges .badge')).map(b => ({
                        text: b.textContent.trim(), cls: b.className, title: b.getAttribute('title') || '',
                    })),
                    button: btn.textContent.trim(),
                    buttonTitle: btn.getAttribute('title'),
                };
            };
            return {writing: read('writing'), anki: read('anki')};
        }"""
    )
    check(
        [b["text"] for b in susp_ui["writing"]["badges"]] == ["Новая", "Отложена"]
        and [b["cls"] for b in susp_ui["writing"]["badges"]] == ["badge badge-new", "badge badge-suspended"]
        and susp_ui["writing"]["badges"][1]["title"] == "Карточка отложена в этом режиме и не попадает в тренировку"
        and susp_ui["writing"]["button"] == "Вернуть"
        and susp_ui["writing"]["buttonTitle"] == "Вернуть карточку в тренировку (Writing)"
        and [b["text"] for b in susp_ui["anki"]["badges"]] == ["Новая"]
        and susp_ui["anki"]["button"] == "Отложить",
        "suspending HSK 2 #1 in Writing adds the «Отложена» tooltip and «Вернуть» only in Writing",
        susp_ui,
    )
    susp_api = next(c for c in api("/api/cards?deck_id=2&compact=1")["cards"] if c["idx"] == 1)
    check(
        susp_api["modes"]["writing"]["suspended"] is True
        and susp_api["modes"]["anki"]["suspended"] is False
        and susp_api["deck_id"] == 2 and susp_api["deck_title"] == "HSK 2 · HSKStory",
        "API compact card from HSK 2 is suspended in Writing only and names its deck",
        susp_api["modes"],
    )
    page.click("#cards-search-clear")
    p4_wait_rows(500)
    page.select_option("#cards-filter", "writing-suspended")
    p4_wait_rows(1)
    p4_wait_count("Найдено 1 из 10 898")
    susp_row = page.evaluate(
        """() => {
            const row = document.querySelector('#cards-tbody tr');
            const btn = row.querySelector('.status-cell[data-mode="writing"] button.status-toggle');
            return {
                key: row.querySelector('.deck-chip').textContent.trim() + '#' + row.querySelector('.col-idx').textContent.trim(),
                badges: Array.from(row.querySelectorAll('.status-cell[data-mode="writing"] .status-badges .badge')).map(b => b.textContent.trim()),
                button: btn.textContent.trim(),
            };
        }"""
    )
    check(
        susp_row == {"key": "HSK 2#1", "badges": ["Новая", "Отложена"], "button": "Вернуть"},
        "«Writing: отложенные» filter across all decks shows only HSK 2 #1 with «Вернуть»",
        susp_row,
    )
    page.locator('#cards-tbody .status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка возвращена в тренировку (Writing).")
    p4_wait_rows(0)
    p4_wait_count("Найдено 0 из 10 898")
    check(
        "Ничего не найдено" in text(page, "#cards-tbody")
        and page.locator("#cards-reset-filters").count() == 1,
        "returning the only suspended card empties the suspended filter with a reset button",
    )
    resumed_api = next(c for c in api("/api/cards?deck_id=2&compact=1")["cards"] if c["idx"] == 1)
    check(
        resumed_api["modes"]["writing"]["suspended"] is False
        and resumed_api["modes"]["writing"]["state"] == "new",
        "«Вернуть» clears the Writing suspension and keeps the card new",
        resumed_api["modes"],
    )
    page.click("#cards-reset-filters")
    p4_wait_rows(500)
    p4_wait_count("Карточек: 10 898")

    # Back to a single deck: toolbar/columns/buttons return; temporary review+leech tooltip and filters.
    page.select_option("#cards-deck", "1")
    p4_wait_rows(300)
    p4_wait_count("Карточек: 300")
    single_state = page.evaluate(
        """() => ({
            deck: document.querySelector('#cards-deck').value,
            titleNodes: document.querySelectorAll('#cards-deck-title, .cards-deck-title, .cards-meta .deck-tag').length,
            headers: Array.from(document.querySelectorAll('.cards-table thead th')).map(e => e.textContent.trim()),
            chips: document.querySelectorAll('#cards-tbody .deck-chip').length,
            writingDisabled: document.querySelector('#reset-cards-writing').disabled,
            ankiDisabled: document.querySelector('#reset-cards-anki').disabled,
            addDisabled: document.querySelector('#add-card').disabled,
        })"""
    )
    check(
        single_state == {
            "deck": "1",
            "titleNodes": 0,
            "headers": ["№", "Слово", "Иероглифы", "Пиньинь", "Writing", "Anki/Quizlet", ""],
            "chips": 0, "writingDisabled": False, "ankiDisabled": False, "addDisabled": False,
        },
        "selecting HSK 1 restores the 7-column table, no deck chip, no duplicate title and enabled action buttons",
        single_state,
    )

    p4_card201 = next(c for c in api("/api/cards?deck_id=1")["cards"] if c["idx"] == 201)
    p4_orig201 = db_query(
        "SELECT * FROM progress WHERE card_id = ? AND mode = 'writing'", (p4_card201["id"],)
    )[0]
    p4_cols201 = [key for key in p4_orig201 if key not in ("card_id", "mode")]

    def p4_restore_201():
        db_exec(
            "UPDATE progress SET " + ", ".join(f"{key} = ?" for key in p4_cols201)
            + " WHERE card_id = ? AND mode = 'writing'",
            (*[p4_orig201[key] for key in p4_cols201], p4_card201["id"]),
        )

    try:
        p4_now = int(time.time() * 1000)
        set_progress(
            p4_card201["id"], "writing",
            state="review", due_at=p4_now + 5 * 86400 * 1000, interval_days=12, ease=2.15,
            reps=7, lapses=8, remaining_steps=0, suspended=0,
            last_review_at=p4_now - 86400 * 1000, last_rating="good",
        )
        # Reload Cards data through the deck selector, then isolate card 201.
        page.select_option("#cards-deck", "2")
        p4_wait_rows(197)
        page.select_option("#cards-deck", "1")
        p4_wait_rows(300)
        p4_search("杯子", 1, "Найдено 1 из 300", idx="201", contains="杯子")
        p4_review_ui = page.evaluate(
            """() => {
                const row = document.querySelector('#cards-tbody tr');
                const read = (mode) => Array.from(row.querySelectorAll('.status-cell[data-mode="' + mode + '"] .status-badges .badge')).map(b => ({
                    text: b.textContent.trim(), cls: b.className, title: b.getAttribute('title') || '',
                }));
                return {writing: read('writing'), anki: read('anki')};
            }"""
        )
        p4_w_badges = p4_review_ui["writing"]
        p4_a_badges = p4_review_ui["anki"]
        check(
            [b["text"] for b in p4_w_badges] == ["Повторение", "Трудная"]
            and [b["cls"] for b in p4_w_badges] == ["badge badge-review", "badge badge-leech"]
            and [b["text"] for b in p4_a_badges] == ["Новая"],
            "temporary review/leech card 201 shows «Повторение» + «Трудная» in Writing only",
            p4_review_ui,
        )
        p4_rev_title = p4_w_badges[0]["title"]
        p4_leech_title = p4_w_badges[1]["title"]
        check(
            "Повторение" in p4_rev_title and "следующее повторение: " in p4_rev_title
            and "интервал: 12 дней" in p4_rev_title and "оценок: 7" in p4_rev_title
            and "срывов: 8" in p4_rev_title and "лёгкость: 2.15" in p4_rev_title,
            "review badge tooltip shows the due date, interval, reps, lapses and ease",
            p4_rev_title,
        )
        check(
            p4_leech_title == "Трудная карточка: число срывов достигло порога"
            and p4_a_badges[0]["title"] == "Новая карточка — ещё не изучалась",
            "leech and new badges carry their tooltips",
            (p4_leech_title, p4_a_badges[0]["title"]),
        )
        page.select_option("#cards-filter", "writing-review")
        p4_wait_rows(1)
        check(norm(text(page, "#cards-count")) == "Найдено 1 из 300", "review filter keeps the temporary review card with search active")
        page.select_option("#cards-filter", "writing-leech")
        p4_wait_rows(1)
        check(norm(text(page, "#cards-count")) == "Найдено 1 из 300", "leech filter keeps the temporary leech card with search active")
        page.select_option("#cards-filter", "anki-leech")
        p4_wait_rows(0)
        p4_wait_count("Найдено 0 из 300")
        check(
            "Ничего не найдено" in text(page, "#cards-tbody")
            and page.locator("#cards-reset-filters").count() == 1,
            "leech filter in the other mode finds nothing and offers a reset button",
        )
        page.click("#cards-reset-filters")
        p4_wait_rows(300)
        p4_wait_count("Карточек: 300")
        page.select_option("#cards-filter", "writing-leech")
        p4_wait_rows(1)
        check(
            norm(text(page, "#cards-count")) == "Найдено 1 из 300"
            and norm(text(page, "#cards-tbody tr .col-idx")) == "201",
            "leech filter without search finds card 201 in HSK 1",
        )
    finally:
        p4_restore_201()

    p4_restored_api = next(c for c in api("/api/cards?deck_id=1")["cards"] if c["idx"] == 201)
    check(
        p4_restored_api["modes"]["writing"]["state"] == p4_orig201["state"]
        and p4_restored_api["modes"]["writing"]["lapses"] == p4_orig201["lapses"]
        and p4_restored_api["modes"]["writing"]["leech"] is False
        and p4_restored_api["modes"]["writing"]["suspended"] is False
        and p4_restored_api["modes"]["anki"]["state"] == "new",
        "temporary review/leech fields of card 201 are restored (new, no leech/suspension)",
        p4_restored_api["modes"],
    )
    page.select_option("#cards-filter", "all")
    p4_wait_rows(300)
    page.select_option("#cards-deck", "2")
    p4_wait_rows(197)
    page.select_option("#cards-deck", "1")
    p4_wait_rows(300)
    p4_search("杯子", 1, "Найдено 1 из 300", idx="201", contains="杯子")
    restored_tips = page.eval_on_selector_all(
        "#cards-tbody .status-badges .badge",
        "els => els.map(e => ({text: e.textContent.trim(), title: e.getAttribute('title')}))",
    )
    check(
        restored_tips == [
            {"text": "Новая", "title": "Новая карточка — ещё не изучалась"},
            {"text": "Новая", "title": "Новая карточка — ещё не изучалась"},
        ],
        "reloaded Cards shows restored card 201 as new in both modes",
        restored_tips,
    )
    page.fill("#cards-search", "")
    page.wait_for_timeout(200)
    p4_wait_rows(300)
    p4_wait_count("Карточек: 300")
    final_cards_state = page.evaluate(
        """() => ({
            deck: document.querySelector('#cards-deck').value,
            filter: document.querySelector('#cards-filter').value,
            sort: document.querySelector('#cards-sort').value,
            query: document.querySelector('#cards-search').value,
            count: document.querySelector('#cards-count').textContent.trim(),
            searchClearHidden: document.querySelector('#cards-search-clear').hidden,
        })"""
    )
    check(
        final_cards_state == {
            "deck": "1", "filter": "all", "sort": "default", "query": "",
            "count": "Карточек: 300", "searchClearHidden": True,
        }
        and page.locator("#cards-deck-title, .cards-deck-title, .cards-meta .deck-tag").count() == 0,
        "Cards is back to HSK 1, all filters reset, default sort, 300 rows and no duplicate deck title before leaving",
        final_cards_state,
    )

    # Audio started in Cards stops when leaving the section.
    before_leave = audio_count(page)
    page.locator("#cards-tbody tr").first.locator(".row-say").click()
    wait_audio_new(page, before_leave, "/static/audio/zhonga-001.mp3")
    page.evaluate("(n) => { window.__audios[n].playbackRate = 0.25; }", before_leave)
    leave_playing = page.evaluate("(n) => ({paused: window.__audios[n].paused, cls: document.querySelector('#cards-tbody .row-say.is-playing') !== null})", before_leave)
    check(not leave_playing["paused"] and leave_playing["cls"], "Cards audio is playing before navigating away", leave_playing)

    # ------------------------------------------------------- 6. decks page
    log("[6] Decks page: deck cards, details modal, .apkg import, imported deck training, deletion")
    # Keep the learning steps of the built-in deck in the future so its stats below
    # («изучается 6 / 3», «к повторению 0») do not depend on how long the smoke took.
    extend_learning_deadlines(1)
    nav(page, "decks")
    wait_visible(page, '.deck-card[data-deck-id="1"]')
    stopped_leave = page.evaluate(
        "(n) => ({ paused: window.__audios[n].paused, ended: window.__audios[n].ended })",
        before_leave,
    )
    check(stopped_leave["paused"] and not stopped_leave["ended"], "leaving Cards stops the playing audio", stopped_leave)
    check(text(page, ".page-head h1") == "Колоды", "decks page heading")
    check(page.locator("#import-deck").count() == 1 and text(page, "#import-deck") == "Импортировать колоду", "decks page has the import button")
    check(page.locator(".deck-card").count() == BUNDLED_COUNT, "all 7 bundled deck cards are listed before import")
    c1_sel = '.deck-card[data-deck-id="1"]'
    check(norm(text(page, c1_sel + " .deck-card-title")) == "HSK 1 · HSKStory ВСТРОЕННАЯ", "built-in deck card title and tag", text(page, c1_sel + " .deck-card-title"))
    check(norm(text(page, c1_sel + " .deck-card-sub")) == "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory", "built-in deck card full title", text(page, c1_sel + " .deck-card-sub"))
    stats = norm(text(page, c1_sel + " .deck-card-stats"))
    stat_w = norm(text(page, c1_sel + " .deck-mode-stat:nth-child(1)"))
    stat_a = norm(text(page, c1_sel + " .deck-mode-stat:nth-child(2)"))
    check(
        "300 карточек" in stats
        and stat_w == "Writing: новых 294 · изучается 6 · повторение 0 · к повторению 0"
        and stat_a == "Anki/Quizlet: новых 297 · изучается 3 · повторение 0 · к повторению 0",
        "built-in deck card stats show independent Writing and Anki/Quizlet progress",
        (stats, stat_w, stat_a),
    )
    check(norm(text(page, c1_sel + " .deck-card-source")) == "Anki (.apkg) · hskstory-hsk1-anki-v11.apkg", "deck card shows source format and file", text(page, c1_sel + " .deck-card-source"))
    check(text(page, c1_sel + ' [data-deck-action="train"]') == "Тренироваться", "deck card has Train")
    check(text(page, c1_sel + ' [data-deck-action="details"]') == "Подробнее", "deck card has Details")
    check(page.locator(c1_sel + ' [data-deck-action="delete"]').count() == 0, "built-in deck cannot be deleted from the UI")
    footnote = norm(text(page, ".decks-footnote"))
    check(
        "Встроенные колоды HSKStory" in footnote and "HSK 7–9" in footnote and "кэша переводов" in footnote,
        "decks footnote explains all built-in HSKStory decks and imported decks",
        footnote,
    )
    for deck_id, _slug, title, count in BUNDLED_DECKS[1:]:
        sel = f'.deck-card[data-deck-id="{deck_id}"]'
        check(
            norm(text(page, sel + " .deck-card-title")) == title + " ВСТРОЕННАЯ"
            and norm(text(page, sel + " .deck-card-sub")) == BUNDLED_FULL_TITLES[deck_id]
            and norm(text(page, sel + " .deck-card-stats")).startswith(f"{count} ")
            and "карточ" in norm(text(page, sel + " .deck-card-stats"))
            and norm(text(page, sel + " .deck-mode-stat:nth-child(1)")) == f"Writing: новых {count} · изучается 0 · повторение 0 · к повторению 0"
            and norm(text(page, sel + " .deck-mode-stat:nth-child(2)")) == f"Anki/Quizlet: новых {count} · изучается 0 · повторение 0 · к повторению 0"
            and norm(text(page, sel + " .deck-card-source")) == f"Anki (.apkg) · {BUNDLED_SOURCES[deck_id]}",
            f"bundled deck card {title}: full title, {count} all-new cards in both modes, source file",
            (text(page, sel + " .deck-card-title"), text(page, sel + " .deck-card-sub"), text(page, sel + " .deck-card-stats"), text(page, sel + " .deck-card-source")),
        )
        check(
            page.locator(sel + ' [data-deck-action="train"]').count() == 1
            and page.locator(sel + ' [data-deck-action="details"]').count() == 1
            and page.locator(sel + ' [data-deck-action="delete"]').count() == 0,
            f"bundled deck {title} has Train and Details but no Delete button",
        )

    # Details modal: facts and the link into Cards for that deck.
    page.click(c1_sel + ' [data-deck-action="details"]')
    wait_visible(page, ".deck-modal")
    wait_exact(page, ".deck-modal #modal-title", "HSK 1 · HSKStory")
    page.wait_for_function("() => !!document.querySelector('.deck-modal .facts')")
    check(norm(text(page, ".deck-modal .modal-text")) == "HSK 3.0 (2026) – HSK 1 Vocabulary · HSKStory", "details modal full title")
    f = {k: norm(v) for k, v in facts(page, ".deck-modal").items()}
    check(
        f.get("Карточек в колоде") == "300"
        and f.get("Writing") == "новых 294 · изучается 6 · в повторении 0 · к повторению 0"
        and f.get("Anki/Quizlet") == "новых 297 · изучается 3 · в повторении 0 · к повторению 0",
        "details facts show independent Writing and Anki/Quizlet stats", f,
    )
    check(f.get("База распознавания") == "9 507 иероглифов", "details facts: recognition base", f)
    check(f.get("Формат исходника") == "Anki (.apkg)" and f.get("Исходный файл") == "hskstory-hsk1-anki-v11.apkg", "details facts: source", f)
    check(bool(f.get("Добавлена")), "details facts: added date", f)
    note = norm(text(page, ".deck-modal .modal-note"))
    check("Свои слова можно добавлять" in note and "Карточки" in note, "built-in details note explains adding cards", note)
    check(page.locator("#deck-details-delete").count() == 0, "built-in deck details modal has no delete button")
    check(page.locator('.deck-modal [data-goto="cards"]').count() == 1, "details modal links to Cards")
    page.click('.deck-modal [data-goto="cards"]')
    wait_modal_closed(page)
    wait_visible(page, "#cards-deck")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 300")
    check(
        page.locator("#cards-deck").input_value() == "1" and page.locator("#cards-tbody tr").count() == 300
        and page.locator("#cards-deck-title").count() == 0,
        "details link opens Cards for that deck without a duplicate deck title",
        (page.locator("#cards-deck").input_value(), page.locator("#cards-tbody tr").count()),
    )

    # The first added deck's details modal has its own facts and no delete button.
    c2_sel = '.deck-card[data-deck-id="2"]'
    nav(page, "decks")
    wait_visible(page, c2_sel)
    page.click(c2_sel + ' [data-deck-action="details"]')
    wait_visible(page, ".deck-modal")
    wait_exact(page, ".deck-modal #modal-title", "HSK 2 · HSKStory")
    page.wait_for_function("() => !!document.querySelector('.deck-modal .facts')")
    check(norm(text(page, ".deck-modal .modal-text")) == BUNDLED_FULL_TITLES[2], "HSK 2 details modal full title")
    f2 = {k: norm(v) for k, v in facts(page, ".deck-modal").items()}
    check(
        f2.get("Карточек в колоде") == "197"
        and f2.get("Writing") == "новых 197 · изучается 0 · в повторении 0 · к повторению 0"
        and f2.get("Anki/Quizlet") == "новых 197 · изучается 0 · в повторении 0 · к повторению 0"
        and f2.get("Формат исходника") == "Anki (.apkg)" and f2.get("Исходный файл") == "hskstory-hsk2-anki-v10.apkg"
        and f2.get("База распознавания") == "9 507 иероглифов",
        "HSK 2 details facts: 197 cards, both modes all new, source file, recognition base", f2,
    )
    check(page.locator("#deck-details-delete").count() == 0, "HSK 2 built-in details modal has no delete button")
    check(page.locator('.deck-modal [data-goto="cards"]').count() == 1, "HSK 2 details modal links to Cards")
    page.keyboard.press("Escape")
    wait_modal_closed(page)

    # Import a real Anki package.
    nav(page, "decks")
    wait_visible(page, c1_sel)
    page.click("#import-deck")
    wait_visible(page, ".import-modal")
    wait_visible(page, "#import-form")
    wait_modal_focus(page)
    check(text(page, ".import-modal #modal-title") == "Импорт колоды Anki", "import modal title")
    check(text(page, ".import-modal .file-drop-title") == "Выберите файл колоды", "import file label")
    sub = norm(text(page, ".import-modal .file-drop-sub"))
    check(".apkg" in sub and "collection.anki21" in sub and "150 МБ" in sub, "import file hint mentions .apkg, formats and limit", sub)
    note = norm(text(page, ".import-modal .modal-note"))
    check("collection.anki21b" in note and "zstd" in note and "пропускаются" in note, "import note explains skipped notes and zstd limitation", note)
    check(text(page, "#import-submit") == "Импортировать" and page.locator("#import-submit").is_enabled(), "import submit button")
    page.click("#import-submit")
    wait_visible(page, "#import-error")
    check(text(page, "#import-error") == "Выберите файл колоды Anki (.apkg).", "empty import shows an error", text(page, "#import-error"))
    # The input is visually hidden inside the drop zone; set files directly.
    page.set_input_files("#import-file", str(SOURCE_APKG))
    wait_visible(page, "#import-file-name")
    fname = norm(text(page, "#import-file-name"))
    check(fname.startswith("Выбран файл: hskstory-hsk1-anki-v11.apkg (") and "МБ" in fname, "chosen file is shown with its size", fname)
    check(page.locator("#import-error").is_hidden(), "error hidden after choosing a file")
    page.click("#import-submit")
    wait_exact(page, ".import-modal #modal-title", "Колода импортирована", timeout=60000)
    wait_visible(page, "#import-start")
    res_facts = {k: norm(v) for k, v in facts(page, ".import-modal").items()}
    check(res_facts.get("Колода") == IMPORTED_TITLE, "import result names the deck", res_facts)
    check(res_facts.get("Импортировано карточек") == "300" and res_facts.get("Пропущено заметок") == "0", "import result: 300 imported, 0 skipped", res_facts)
    check(page.locator(".import-modal .import-skipped").count() == 0, "no skipped-notes block when nothing was skipped")
    check(text(page, "#import-done") == "К списку колод" and text(page, "#import-start") == "Тренироваться", "import result buttons")
    check("Колода добавлена в список" in norm(text(page, ".import-modal .modal-note")), "import result note")
    decks_now = api("/api/decks")
    check(
        len(decks_now["decks"]) == BUNDLED_COUNT + 1 and decks_now["default_deck_id"] == 1,
        "API lists 8 decks (7 built-in + 1 imported) with the built-in as default",
        decks_now["decks"],
    )
    imported = [d for d in decks_now["decks"] if not d["builtin"]][0]
    state["imported_id"] = imported["id"]
    check(
        imported["title"] == IMPORTED_TITLE and imported["cards_count"] == 300 and imported["new_count"] == 300
        and imported["modes"]["writing"] == mode_stats(new_count=300)
        and imported["modes"]["anki"] == mode_stats(new_count=300)
        and imported["source_format"] == "Anki (.apkg)" and imported["source_file"] == "hskstory-hsk1-anki-v11.apkg",
        "API: imported deck summary with both modes all new", imported,
    )
    media_dir = DECKS_AUDIO_DIR / str(imported["id"])
    media_files = sorted(p.name for p in media_dir.iterdir()) if media_dir.is_dir() else []
    check(
        len(media_files) == 596 and "w-001.mp3" in media_files and "w-300.mp3" in media_files and "e-001.mp3" in media_files,
        "imported media written to static/audio/decks/<id> (596 unique files)", len(media_files),
    )

    # Train the freshly imported deck straight from the result modal.
    page.click("#import-start")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", "一")
    check(text(page, ".train-deck") == IMPORTED_TITLE, "training the imported deck shows its title", text(page, ".train-deck"))
    check(norm(text(page, ".train-count")) == "Осталось: 300", "imported deck has 300 cards", text(page, ".train-count"))
    check(page.locator(".type-badge.is-anki").count() == 1 and page.locator(".mode-badge").count() == 0, "imported deck starts in Anki SRS without a mode badge")
    check(page.locator("#anki-pinyin").count() == 1 and page.locator("#show-answer").count() == 1, "imported deck starts with the pinyin input and show-answer button")
    page.keyboard.press("Enter")
    wait_visible(page, "#flash-back")
    check(text(page, ".flash-hanzi-front") == "一" and text(page, ".answer-pinyin") == "yī", "imported card 1 front 一 / answer pinyin yī", (text(page, ".flash-hanzi-front"), text(page, ".answer-pinyin")))
    check(text(page, ".flash-ru") == "one", "imported card 1 Russian translation on the back", text(page, ".flash-ru"))
    check(
        page.locator("#flash-back .verdict-row").count() == 0
        and page.locator("#flash-back .verdict").count() == 0
        and norm(page.locator("#flash-back").inner_text()).count("не введён") == 1,
        "imported card revealed without pinyin shows no duplicate empty verdict",
        norm(page.locator("#flash-back").inner_text()),
    )
    check(
        page.locator("#flash-back .answer-compare .compare-item.is-user[data-status='bad'] .answer-mine.is-empty").count() == 1
        and text(page, "#flash-back .answer-compare .compare-item.is-user .answer-mine") == "не введён"
        and text(page, "#flash-back .answer-compare .compare-item.is-correct .answer-pinyin") == "yī",
        "imported Anki card shows the empty comparison next to the correct yī",
    )
    check(text(page, ".context-hanzi") == "我买了一个苹果。" and text(page, ".context-ru") == "Я купил одно яблоко.", "imported card 1 context from the package", (text(page, ".context-hanzi"), text(page, ".context-ru")))
    check(text(page, ".flash-main .answer-label") == "ПЕРЕВОД" and text(page, ".flash-main .flash-ru") == "one", "imported answer translation sits in the left column")
    nb = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, nb, f"/static/audio/decks/{imported['id']}/w-001.mp3")
    wait_audio_ended(page, nb)
    nb2 = audio_count(page)
    page.click("#example-say-btn")
    wait_audio_new(page, nb2, f"/static/audio/decks/{imported['id']}/e-001.mp3")
    ex_imp = btn_state(page, nb2, "#example-say-btn")
    check(not ex_imp["paused"] and abs(ex_imp["rate"] - 0.5) < 1e-9, "imported sentence audio uses the saved 0.5x speed", ex_imp)
    wait_audio_ended(page, nb2)
    page.click("#exit-session")
    wait_home(page)

    # Back on the Decks page: list both, then delete the imported deck.
    nav(page, "decks")
    wait_visible(page, f'.deck-card[data-deck-id="{imported["id"]}"]')
    check(page.locator(".deck-card").count() == BUNDLED_COUNT + 1, "decks page lists 7 built-in decks and the imported one")
    imp_sel = f'.deck-card[data-deck-id="{imported["id"]}"]'
    check(norm(text(page, imp_sel + " .deck-card-title")) == IMPORTED_TITLE + " ИМПОРТИРОВАННАЯ", "imported deck title with tag", text(page, imp_sel + " .deck-card-title"))
    imp_stats = norm(text(page, imp_sel + " .deck-card-stats"))
    imp_w = norm(text(page, imp_sel + " .deck-mode-stat:nth-child(1)"))
    imp_a = norm(text(page, imp_sel + " .deck-mode-stat:nth-child(2)"))
    check(
        "300 карточек" in imp_stats
        and imp_w == "Writing: новых 300 · изучается 0 · повторение 0 · к повторению 0"
        and imp_a == "Anki/Quizlet: новых 300 · изучается 0 · повторение 0 · к повторению 0",
        "imported deck stats show both modes all new", (imp_stats, imp_w, imp_a),
    )
    check(norm(text(page, imp_sel + " .deck-card-source")) == "Anki (.apkg) · hskstory-hsk1-anki-v11.apkg", "imported deck source line")
    check(page.locator(imp_sel + ' [data-deck-action="delete"]').count() == 1 and text(page, imp_sel + ' [data-deck-action="delete"]') == "Удалить", "imported deck has a delete button")
    # The imported deck can also be deleted from its details modal.
    page.click(imp_sel + ' [data-deck-action="details"]')
    wait_visible(page, ".deck-modal")
    wait_exact(page, ".deck-modal #modal-title", IMPORTED_TITLE)
    check(
        page.locator("#deck-details-delete").count() == 1 and text(page, "#deck-details-delete") == "Удалить колоду",
        "imported deck details modal has its own delete button",
        text(page, "#deck-details-delete") if page.locator("#deck-details-delete").count() else None,
    )
    imp_note = norm(text(page, ".deck-modal .modal-note"))
    check("можно удалить" in imp_note and "аудиофайлами" in imp_note, "imported details note explains deletion", imp_note)
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    page.click(imp_sel + ' [data-deck-action="delete"]')
    wait_visible(page, ".modal.is-small")
    wait_exact(page, ".modal #modal-title", "Удалить колоду?")
    warn = norm(text(page, ".modal .modal-text"))
    check(IMPORTED_TITLE in warn and "300 карточек" in warn and "нельзя отменить" in warn, "delete deck confirmation explains consequences", warn)
    page.click("#confirm-deck-delete")
    wait_modal_closed(page)
    toast_text(page, "Колода удалена.")
    page.wait_for_function(f"() => document.querySelectorAll('.deck-card').length === {BUNDLED_COUNT}")
    decks_after = api("/api/decks")["decks"]
    check(
        len(decks_after) == BUNDLED_COUNT and all(d["builtin"] for d in decks_after)
        and [(d["id"], d["cards_count"]) for d in decks_after] == [(deck_id, count) for deck_id, _slug, _title, count in BUNDLED_DECKS],
        "API: imported deck deleted, all 7 built-in decks intact", decks_after,
    )
    check(not media_dir.exists() and len(api("/api/cards?deck_id=1")["cards"]) == 300, "imported media directory removed and built-in cards kept")
    state["imported_id"] = None

    # ------------------------------------- 7. Import from home (Anki SRS)
    log("[7] Home Anki: import via hotkey 8, new deck in the list with hotkeys 1–9, imported deck SRS with pinyin input")
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet" and page.locator("#home-deck-1").count() == 1
        and page.locator(".home-deck-option").count() == BUNDLED_COUNT,
        "home is on the last chosen Anki/Quizlet deck step with the 7 bundled decks",
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "home deck step: Anki/Quizlet crumbs", text(page, ".home-crumbs"))
    check(page.locator(".home-deck-option").count() == BUNDLED_COUNT, "seven deck options before importing from home")
    check(
        text(page, "#home-deck-1 .home-option-key") == "1" and text(page, "#home-import .home-option-key") == "8",
        "home deck hotkey 1, import hotkey 8",
        (text(page, "#home-deck-1 .home-option-key"), text(page, "#home-import .home-option-key")),
    )
    page.keyboard.press("8")
    wait_visible(page, "#import-form")
    check(text(page, ".import-modal #modal-title") == "Импорт колоды Anki", "hotkey 8 opens the import modal")
    page.set_input_files("#import-file", str(SOURCE_APKG))
    wait_visible(page, "#import-file-name")
    page.click("#import-submit")
    wait_exact(page, ".import-modal #modal-title", "Колода импортирована", timeout=60000)
    wait_visible(page, "#import-done")
    page.wait_for_function(f"() => document.querySelectorAll('.home .home-deck-option').length === {BUNDLED_COUNT + 1}")
    page.click("#import-done")
    wait_modal_closed(page)
    decks_home = api("/api/decks")["decks"]
    imported2 = [d for d in decks_home if not d["builtin"]][0]
    state["imported2_id"] = imported2["id"]
    check(page.locator(".home-deck-option").count() == BUNDLED_COUNT + 1, "home deck list shows 7 bundled and the imported deck after import")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet" and text(page, ".home-question") == "Выберите колоду", "home stays on the Anki deck step after import")
    check(page.locator(f"#home-deck-{imported2['id']}").count() == 1, "imported deck button appears on home")
    check(norm(text(page, f"#home-deck-{imported2['id']} .home-option-title")) == IMPORTED_TITLE + " ИМПОРТИРОВАННАЯ", "imported deck title and imported tag on home", text(page, f"#home-deck-{imported2['id']} .home-option-title"))
    check(norm(text(page, f"#home-deck-{imported2['id']} .home-option-desc")) == "300 карточек · новых 300", "imported deck stats on home", text(page, f"#home-deck-{imported2['id']} .home-option-desc"))
    check(page.locator(f"#home-deck-{imported2['id']} .deck-tag-imported").count() == 1, "imported tag class on the home deck option")
    check(
        text(page, f"#home-deck-{imported2['id']} .home-option-key") == str(BUNDLED_COUNT + 1)
        and text(page, "#home-import .home-option-key") == str(BUNDLED_COUNT + 2),
        "hotkeys after import: bundled decks 1–7, imported 8, import 9",
        (text(page, f"#home-deck-{imported2['id']} .home-option-key"), text(page, "#home-import .home-option-key")),
    )
    check(page.locator(".home-option[data-home-hotkey]").count() == BUNDLED_COUNT + 2, "nine hotkey buttons on the Anki deck step")
    check(
        page.locator(".home-deck-row").count() == 1 and page.locator('.home-deck-row[data-deck-id="1"]').count() == 0
        and page.locator(f'.home-deck-row[data-deck-id="{imported2["id"]}"] .home-deck-delete').count() == 1,
        "only the imported deck on the home deck step has a delete button",
    )
    home_del_sel = f'.home-deck-row[data-deck-id="{imported2["id"]}"] .home-deck-delete'
    home_del_btn = page.locator(home_del_sel)
    check(
        text(page, home_del_sel) == "Удалить"
        and home_del_btn.get_attribute("aria-label") == "Удалить колоду " + IMPORTED_TITLE,
        "home delete button is labelled with the imported deck title",
        home_del_btn.get_attribute("aria-label"),
    )
    home_del_btn.click()
    wait_visible(page, ".modal.is-small")
    wait_exact(page, ".modal #modal-title", "Удалить колоду?")
    check(IMPORTED_TITLE in norm(text(page, ".modal .modal-text")), "home delete asks to confirm the imported deck", norm(text(page, ".modal .modal-text")))
    page.click(".modal.is-small .modal-actions [data-close-modal]")
    wait_modal_closed(page)
    check(page.locator(".home-deck-option").count() == BUNDLED_COUNT + 1 and page.locator(f'#home-deck-{imported2["id"]}').count() == 1, "cancelling delete on home keeps the imported deck")
    page.keyboard.press(str(BUNDLED_COUNT + 1))
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", "一")
    check(page.locator(".type-badge.is-anki").count() == 1 and page.locator(".mode-badge").count() == 0, "home hotkey opens Anki SRS without a mode badge")
    home_train_bar = norm(text(page, ".train-bar"))
    check("Свободная" not in home_train_bar and "По расписанию" not in home_train_bar, "Anki train bar from home has no mode words", home_train_bar)
    check(text(page, ".train-deck") == IMPORTED_TITLE, "imported deck training shows its deck title")
    check(norm(text(page, ".train-count")) == "Осталось: 300", "imported deck SRS queue has 300 cards")
    pin_anki = page.locator("#anki-pinyin")
    pin_anki.click()
    page.keyboard.type("yi1")
    check(pin_anki.input_value() == "yī", "imported Anki live tone: yi1 -> yī", pin_anki.input_value())
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    verdicts = norm(text(page, "#flash-back .verdict-row"))
    check(verdicts == "Пиньинь: верно ✓" and page.locator("#flash-back .verdict.ok").count() == 1, "imported Anki typed pinyin yī gets the correct verdict", verdicts)
    check(text(page, ".flash-ru") == "one" and text(page, ".answer-pinyin") == "yī", "imported Anki card 1 translation and pinyin", (text(page, ".flash-ru"), text(page, ".answer-pinyin")))
    check(
        text(page, "#flash-back .answer-compare .compare-item.is-user .answer-mine") == "yī"
        and page.locator("#flash-back .answer-compare .compare-item.is-user[data-status='ok']").count() == 1
        and text(page, "#flash-back .answer-compare .compare-item.is-correct .answer-pinyin") == "yī",
        "imported Anki comparison keeps typed yī next to the correct yī",
    )
    check(text(page, ".context-hanzi") == "我买了一个苹果。" and text(page, ".context-ru") == "Я купил одно яблоко.", "imported Anki context from the package", (text(page, ".context-hanzi"), text(page, ".context-ru")))
    nb = audio_count(page)
    page.click("#say-btn")
    wait_audio_new(page, nb, f"/static/audio/decks/{imported2['id']}/w-001.mp3")
    wait_audio_ended(page, nb)
    page.wait_for_function("() => !document.querySelector('#say-btn').classList.contains('is-playing')", timeout=5000)
    # Rate Good with the custom D hotkey (saved in Settings): writes a review for the imported card.
    page.keyboard.press("d")
    page.wait_for_function(
        "() => { const f = document.querySelector('.flash-hanzi-front'); return !!f && !!document.querySelector('#anki-answer-form') && f.textContent.trim() !== '一'; }"
    )
    check(page.locator(".flash-back").count() == 0, "Good on the imported deck returns to the question side")
    check(norm(text(page, ".train-count")) == "Осталось: 300", "Good keeps the imported card on its learning step (counter stays 300)", text(page, ".train-count"))
    imp_card1 = [c for c in api(f"/api/cards?deck_id={imported2['id']}")["cards"] if c["idx"] == 1][0]
    imp1_w, imp1_a = imp_card1["modes"]["writing"], imp_card1["modes"]["anki"]
    check(
        imp1_a["state"] == "learning" and imp1_a["reps"] == 1 and imp1_a["remaining_steps"] == 1
        and imp1_a["interval_days"] == 0
        and imp1_w["state"] == "new" and imp1_w["reps"] == 0 and imp_card1["state"] == "new",
        "DB modes: imported card 1 Anki on the 10-minute learning step, its Writing progress stays new (legacy fields = Writing)",
        imp_card1["modes"],
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 10 and revs[9]["card_id"] == imp_card1["id"] and revs[9]["mode"] == "anki"
        and revs[9]["rating"] == "good" and revs[9]["revealed"] == 1 and revs[9]["was_new"] == 1,
        "DB: review 10 = good via Anki SRS on the imported deck (mode anki)",
        revs[-1],
    )
    check(revs[9]["hanzi_ok"] is None and revs[9]["pinyin_ok"] == 1, "DB: review 10 stores hanzi NULL and pinyin_ok=1", revs[9])
    page.click("#exit-session")
    wait_home(page)

    # ------------------------------------- 8. Cards: independent mode resets
    log("[8] Cards: independent Writing/Anki statuses and resets for the imported deck (other mode, cards/audio/reviews kept)")
    nav(page, "cards")
    wait_visible(page, "#cards-deck")
    page.select_option("#cards-deck", str(imported2["id"]))
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('#cards-tbody tr');
            if (rows.length !== 300) return false;
            const w = rows[0].querySelector('.status-cell[data-mode="writing"] .status-badges');
            const a = rows[0].querySelector('.status-cell[data-mode="anki"] .status-badges');
            return !!w && !!a && w.textContent.trim() === 'Новая' && a.textContent.trim() === 'Изучается';
        }"""
    )
    check(
        page.locator("#cards-deck").input_value() == str(imported2["id"])
        and page.locator("#cards-deck-title, .cards-deck-title, .cards-meta .deck-tag").count() == 0,
        "cards page keeps the imported deck in the selector without a duplicate title/tag row",
        page.locator("#cards-deck").input_value(),
    )
    check(norm(text(page, "#cards-count")) == "Карточек: 300", "imported deck has 300 cards on the cards page", text(page, "#cards-count"))
    check("one" in norm(page.locator("#cards-tbody tr").first.inner_text()) and "一" in norm(page.locator("#cards-tbody tr").first.inner_text()), "imported card 1 row before reset", norm(page.locator("#cards-tbody tr").first.inner_text()))
    before_cells_w = page.eval_on_selector_all('#cards-tbody .status-cell[data-mode="writing"] .status-badges', "els => els.map(e => e.textContent.trim())")
    before_cells_a = page.eval_on_selector_all('#cards-tbody .status-cell[data-mode="anki"] .status-badges', "els => els.map(e => e.textContent.trim())")
    check(
        before_cells_w == ["Новая"] * 300 and before_cells_a.count("Изучается") == 1 and before_cells_a.count("Новая") == 299,
        "imported table: Writing all new, Anki card 1 learning and 299 new",
        {"w_new": before_cells_w.count("Новая"), "a_learning": before_cells_a.count("Изучается"), "a_new": before_cells_a.count("Новая")},
    )
    imported_first = api(f"/api/cards?deck_id={imported2['id']}")["cards"][0]
    check(
        imported_first["modes"]["writing"]["state"] == "new" and imported_first["modes"]["anki"]["state"] == "learning"
        and imported_first["modes"]["anki"]["remaining_steps"] == 1
        and imported_first["state"] == "new",
        "API: imported card 1 Anki learning, Writing (and legacy fields) new",
        imported_first["modes"],
    )

    # Reset Writing only: Anki review status must survive.
    page.click("#reset-cards-writing")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Writing?", "Writing reset modal title for the imported deck", text(page, ".modal #modal-title"))
    warn = norm(text(page, ".modal .modal-text"))
    check(
        IMPORTED_TITLE in warn and "300" in warn and "Writing" in warn and "«Новая»" in warn
        and "Anki/Quizlet" in warn and "сохранятся" in warn,
        "Writing reset modal names the imported deck, mode and kept Anki statuses", warn,
    )
    check(
        text(page, ".modal #confirm-reset-cards") == "Сбросить Writing" and text(page, ".modal .modal-actions .btn-ghost") == "Отмена",
        "Writing reset modal has cancel and its own confirm button",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    imported_after_esc = api(f"/api/cards?deck_id={imported2['id']}")["cards"][0]
    check(
        imported_after_esc["modes"]["anki"]["state"] == "learning" and imported_after_esc["modes"]["anki"]["reps"] == 1,
        "Esc closes the Writing reset modal without touching Anki progress",
        imported_after_esc["modes"],
    )
    page.click("#reset-cards-writing")
    wait_visible(page, "#confirm-reset-cards")
    wait_modal_focus(page)
    page.click("#confirm-reset-cards")
    wait_modal_closed(page)
    toast_text(page, "Статус Writing сброшен: 300 карточек.")
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('#cards-tbody tr');
            if (rows.length !== 300) return false;
            const w = document.querySelectorAll('#cards-tbody .status-cell[data-mode="writing"] .status-badges');
            const a = document.querySelectorAll('#cards-tbody .status-cell[data-mode="anki"] .status-badges');
            return w.length === 300 && a.length === 300
                && Array.from(w).every(e => e.textContent.trim() === 'Новая')
                && a[0].textContent.trim() === 'Изучается';
        }"""
    )
    after_w_cells_a = page.eval_on_selector_all('#cards-tbody .status-cell[data-mode="anki"] .status-badges', "els => els.map(e => e.textContent.trim())")
    check(
        after_w_cells_a.count("Изучается") == 1 and after_w_cells_a.count("Новая") == 299,
        "resetting Writing leaves the Anki column untouched (card 1 still Изучается)",
        {"a_learning": after_w_cells_a.count("Изучается"), "a_new": after_w_cells_a.count("Новая")},
    )
    check(norm(text(page, "#cards-count")) == "Карточек: 300", "imported deck counter stays 300 after Writing reset")
    cards_after_w_reset = api(f"/api/cards?deck_id={imported2['id']}")["cards"]
    check(
        len(cards_after_w_reset) == 300 and all(
            c["modes"]["writing"]["state"] == "new" and c["modes"]["writing"]["reps"] == 0
            and c["modes"]["writing"]["interval_days"] == 0 and c["modes"]["writing"]["due_at"] == 0
            and c["state"] == "new"
            for c in cards_after_w_reset
        ),
        "API: Writing reset clears only Writing progress (and legacy fields); imported cards stay new in Writing",
        cards_after_w_reset[0]["modes"],
    )
    check(
        cards_after_w_reset[0]["modes"]["anki"]["state"] == "learning" and cards_after_w_reset[0]["modes"]["anki"]["reps"] == 1
        and cards_after_w_reset[0]["modes"]["anki"]["remaining_steps"] == 1
        and abs(cards_after_w_reset[0]["modes"]["anki"]["interval_days"]) < 1e-9,
        "API: imported card 1 keeps its Anki learning progress after the Writing reset",
        cards_after_w_reset[0]["modes"]["anki"],
    )
    check(
        db_query(
            "SELECT COUNT(*) AS n FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = ? AND p.mode = 'writing' AND (p.last_rating IS NOT NULL OR p.last_review_at IS NOT NULL)",
            (imported2["id"],),
        )[0]["n"] == 0,
        "DB: Writing progress of the imported deck cleared by the Writing reset",
    )
    anki_left = db_query(
        "SELECT p.card_id, p.state, p.last_rating FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = ? AND p.mode = 'anki' AND p.last_rating IS NOT NULL",
        (imported2["id"],),
    )
    check(
        len(anki_left) == 1 and anki_left[0]["card_id"] == imp_card1["id"] and anki_left[0]["state"] == "learning" and anki_left[0]["last_rating"] == "good",
        "DB: Anki learning progress of the imported deck survives the Writing reset",
        anki_left,
    )

    # Now reset Anki: its own modal, toast and confirmation.
    page.click("#reset-cards-anki")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Anki?", "Anki reset modal title for the imported deck", text(page, ".modal #modal-title"))
    anki_warn = norm(text(page, ".modal .modal-text"))
    check(
        IMPORTED_TITLE in anki_warn and "300" in anki_warn and "Anki/Quizlet" in anki_warn and "«Новая»" in anki_warn
        and "Writing" in anki_warn and "сохранятся" in anki_warn,
        "Anki reset modal names the imported deck, Anki/Quizlet mode and kept Writing statuses", anki_warn,
    )
    check(text(page, ".modal #confirm-reset-cards") == "Сбросить Anki", "Anki reset modal confirm button", text(page, ".modal #confirm-reset-cards"))
    page.click("#confirm-reset-cards")
    wait_modal_closed(page)
    toast_text(page, "Статус Anki сброшен: 300 карточек.")
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('#cards-tbody tr');
            if (rows.length !== 300) return false;
            const cells = document.querySelectorAll('#cards-tbody .status-cell .status-badges');
            return cells.length === 600 && Array.from(cells).every(e => e.textContent.trim() === 'Новая');
        }"""
    )
    check(norm(text(page, "#cards-tbody tr:first-child .status-cell[data-mode='writing'] .status-badges")) == "Новая" and norm(text(page, "#cards-tbody tr:first-child .status-cell[data-mode='anki'] .status-badges")) == "Новая", "imported card 1 is new in both columns after both resets")
    all_cells = page.eval_on_selector_all("#cards-tbody .status-cell .status-badges", "els => els.map(e => e.textContent.trim())")
    check(all_cells == ["Новая"] * 600, "all 600 cells (300 Writing + 300 Anki) show Новая after both resets", {s: all_cells.count(s) for s in set(all_cells)})
    imported_cards = api(f"/api/cards?deck_id={imported2['id']}")["cards"]
    def mode_cleared(m):
        return (
            m["state"] == "new" and m["reps"] == 0 and m["interval_days"] == 0 and m["due_at"] == 0
            and m["remaining_steps"] == 0 and abs(m["ease"] - 2.5) < 1e-9 and m["lapses"] == 0 and m["last_review_at"] is None
        )
    check(
        len(imported_cards) == 300 and all(
            mode_cleared(c["modes"]["writing"]) and mode_cleared(c["modes"]["anki"])
            and c["state"] == "new" and c["reps"] == 0
            for c in imported_cards
        ),
        "API: all imported deck cards are new with cleared scheduling in both modes",
        imported_cards[0]["modes"],
    )
    check(
        db_query(
            "SELECT COUNT(*) AS n FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = ? AND (p.last_rating IS NOT NULL OR p.last_review_at IS NOT NULL)",
            (imported2["id"],),
        )[0]["n"] == 0,
        "DB: imported deck progress cleared in both modes by the resets",
    )
    check(
        imported_cards[0]["audio"] == f"/static/audio/decks/{imported2['id']}/w-001.mp3"
        and imported_cards[0]["hanzi"] == "一" and imported_cards[0]["ru"] == "one",
        "reset keeps imported card content and audio", imported_cards[0],
    )
    imp_deck = [d for d in api("/api/decks")["decks"] if d["id"] == imported2["id"]][0]
    empty_mode = mode_stats(new_count=300)
    check(
        (imp_deck["cards_count"], imp_deck["new_count"], imp_deck["learning_count"], imp_deck["review_count"], imp_deck["due_count"], imp_deck["suspended_count"]) == (300, 300, 0, 0, 0, 0)
        and imp_deck["modes"]["writing"] == empty_mode and imp_deck["modes"]["anki"] == empty_mode,
        "API: imported deck is all new in both modes after the resets", imp_deck,
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 10 and revs[9]["card_id"] == imp_card1["id"] and revs[9]["mode"] == "anki",
        "resets keep the review history (10 rows including the imported Anki review)",
        len(revs),
    )
    builtin_cards = api("/api/cards?deck_id=1")["cards"]
    builtin_states = {c["idx"]: (c["modes"]["writing"]["state"], c["modes"]["writing"]["reps"]) for c in builtin_cards}
    builtin_anki = {c["idx"]: (c["modes"]["anki"]["state"], c["modes"]["anki"]["reps"]) for c in builtin_cards}
    check(
        builtin_states[1] == ("learning", 1) and builtin_states[2] == ("learning", 1) and builtin_states[3] == ("learning", 1)
        and builtin_states[4] == ("learning", 1) and builtin_states[5] == ("learning", 1) and builtin_states[6] == ("learning", 1)
        and builtin_states[7] == ("new", 0)
        and builtin_anki[1] == ("learning", 1) and builtin_anki[2] == ("learning", 1) and builtin_anki[3] == ("learning", 1)
        and builtin_anki[4] == ("new", 0),
        "resets of the imported deck leave the built-in deck progress untouched in both modes",
        (builtin_states, builtin_anki),
    )
    # Delete the imported deck from its details modal and confirm media/reviews are gone.
    media_dir2 = DECKS_AUDIO_DIR / str(imported2["id"])
    check(media_dir2.is_dir(), "imported deck media exists before delete")
    nav(page, "decks")
    imp2_sel = f'.deck-card[data-deck-id="{imported2["id"]}"]'
    wait_visible(page, imp2_sel)
    page.click(imp2_sel + ' [data-deck-action="details"]')
    wait_visible(page, ".deck-modal")
    wait_exact(page, ".deck-modal #modal-title", IMPORTED_TITLE)
    check(
        page.locator("#deck-details-delete").count() == 1 and text(page, "#deck-details-delete") == "Удалить колоду",
        "imported deck can be deleted from its details modal (after resets)",
    )
    page.click("#deck-details-delete")
    wait_visible(page, ".modal.is-small")
    wait_exact(page, ".modal #modal-title", "Удалить колоду?")
    warn2 = norm(text(page, ".modal .modal-text"))
    check(IMPORTED_TITLE in warn2 and "300 карточек" in warn2 and "нельзя отменить" in warn2, "details-modal delete asks to confirm the imported deck", warn2)
    page.click("#confirm-deck-delete")
    wait_modal_closed(page)
    toast_text(page, "Колода удалена.")
    page.wait_for_function(f"() => document.querySelectorAll('.deck-card').length === {BUNDLED_COUNT}")
    check(not media_dir2.exists(), "details-modal delete removed the media directory")
    check(db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"] == 9, "deleting the imported deck removes its review row (9 built-in reviews stay)")
    after_del = api("/api/decks")["decks"]
    check(
        len(after_del) == BUNDLED_COUNT and all(d["builtin"] for d in after_del)
        and [(d["id"], d["cards_count"]) for d in after_del] == [(deck_id, count) for deck_id, _slug, _title, count in BUNDLED_DECKS],
        "API: imported deck deleted from its details modal, all 7 built-in decks intact", after_del,
    )
    state["imported2_id"] = None
    nav(page, "home")
    wait_home(page)

    # --------------------------------- 9. restart server & persistence
    log("[9] Server restart: Georgia font, settings and card order persist")
    stop_server(state["proc"])
    state["proc"] = start_server()
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector('#top-status[data-state="ready"]', timeout=30000)
    page.wait_for_timeout(250)
    hook_audio(page)
    wait_home(page)
    persisted = page.evaluate(
        """() => ({
            dataFont: document.documentElement.dataset.font,
            saved: localStorage.getItem('kai-font'),
            bodyFont: getComputedStyle(document.body).fontFamily,
            dataTheme: document.documentElement.dataset.theme,
            savedTheme: localStorage.getItem('kai-theme'),
            accent: getComputedStyle(document.querySelector('.brand-mark')).backgroundColor,
        })"""
    )
    check(persisted["dataFont"] == "georgia" and persisted["saved"] == "georgia", "Georgia font persists after reload", persisted)
    check("Georgia" in persisted["bodyFont"], "body renders in Georgia after reload", persisted["bodyFont"])
    check(
        persisted["dataTheme"] == "blue" and persisted["savedTheme"] == "blue" and persisted["accent"] == "rgb(91, 141, 239)",
        "blue theme persists after reload", persisted,
    )
    check(
        api("/api/settings") == settings_with(theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y", card_order="forward", example_rate=0.5),
        "settings persist across restart", api("/api/settings"),
    )
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(page.locator("#set-font").input_value() == "georgia" and page.locator("#set-order").input_value() == "forward", "settings UI shows saved font and order after restart")
    check(page.locator("#set-theme").input_value() == "blue" and page.locator("#set-example-rate").input_value() == "0.5", "settings UI shows saved theme and sentence speed after restart")
    theme_dot = page.evaluate("getComputedStyle(document.querySelector('#theme-dot')).backgroundColor")
    check(theme_dot == "rgb(91, 141, 239)", "theme dot shows the saved blue accent after restart", theme_dot)
    check(
        text(page, '[data-capture="hotkey_again"]') == "A" and text(page, '[data-capture="hotkey_good"]') == "D"
        and text(page, '[data-capture="hotkey_word"]') == "G" and text(page, '[data-capture="hotkey_sentence"]') == "Y",
        "settings UI shows saved A/D/G/Y hotkeys after restart",
    )
    preview_font = page.evaluate("getComputedStyle(document.querySelector('#font-preview')).fontFamily")
    check("Georgia" in preview_font, "font preview is Georgia after restart", preview_font)

    # --------------- 10. Writing SRS after restart, custom A/D/G/Y hotkeys
    log("[10] Writing SRS after restart: custom A rating, G/Y audio hotkeys (word zhonga-007, sentence at 0.5x), requeue (independent of Anki progress)")
    c7 = cards_builtin[7]
    # Keep the 10-minute learning steps of cards 1-6 in the future regardless of how
    # long the smoke has been running: they must stay out of the queue (294 new).
    extend_learning_deadlines(1)
    nav(page, "home")
    wait_home(page)
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "Writing deck step after restart", text(page, ".home-crumbs"))
    page.keyboard.press("1")
    wait_exact(page, ".prompt-text", cards_builtin[7]["ru"])
    check(page.locator(".mode-badge").count() == 0 and page.locator(".type-badge.is-writing").count() == 1, "Writing badge without mode badge after restart")
    check(norm(text(page, ".train-count")) == "Осталось: 294", "SRS queue after restart has 294 cards (cards 1-6 not due yet)", text(page, ".train-count"))
    check(text(page, ".train-deck") == "HSK 1 · HSKStory", "deck title in train bar")
    check(page.locator(".cell-canvas").count() == 1, "card 7 三 has one cell")
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    check(text(page, ".answer-hanzi") == "三" and text(page, ".answer-pinyin") == "sān", "card 7 answer 三 / sān", (text(page, ".answer-hanzi"), text(page, ".answer-pinyin")))
    check(
        page.locator("#answer-panel .verdict-row").count() == 0
        and "Ответ показан" not in norm(page.locator("#answer-panel").inner_text()),
        "revealed answer has no verdict row and no «Ответ показан» label",
    )
    check(text(page, ".context-hanzi") == c7["example"]["hanzi"] and text(page, ".context-ru") == c7["example"]["ru"], "card 7 context in Writing", (text(page, ".context-hanzi"), text(page, ".context-ru")))
    check(page.locator('.answer-hanzi .hz-char[data-hz="三"]').count() == 1, "三 is clickable in the revealed answer")
    check(text(page, '.rate-btn[data-rating="again"] kbd') == "A" and text(page, '.rate-btn[data-rating="good"] kbd') == "D", "rating buttons show custom A/D keys")
    c7_say_meta = sound_button_meta(page, "#say-btn")
    c7_ex_meta = sound_button_meta(page, "#example-say-btn")
    check(
        c7_say_meta == {
            "text": "G", "spans": 0, "svg": 1, "key": "G",
            "title": "Прослушать произношение", "aria": "Прослушать произношение", "tag": "BUTTON",
        }
        and c7_ex_meta == {
            "text": "Y", "spans": 0, "svg": 1, "key": "Y",
            "title": "Прослушать предложение", "aria": "Прослушать предложение", "tag": "BUTTON",
        },
        "card 7 icon-only audio buttons show the saved custom G/Y hotkeys (no text)",
        (c7_say_meta, c7_ex_meta),
    )
    n4 = audio_count(page)
    page.keyboard.press("g")
    wait_audio_new(page, n4, "/static/audio/zhonga-007.mp3")
    st = btn_state(page, n4, "#say-btn")
    check(not st["paused"] and st["cls"], "G hotkey plays the revealed word recording zhonga-007.mp3", st)
    page.evaluate("(i) => { window.__audios[i].playbackRate = 0.25; }", n4)
    # Y plays the example sentence at the saved 0.5x speed and stops the word audio.
    n5 = audio_count(page)
    page.keyboard.press("y")
    wait_audio_new(page, n5, c7["example"]["audio"])
    ex_st = btn_state(page, n5, "#example-say-btn")
    word_after_y = page.evaluate("(i) => ({ paused: window.__audios[i].paused, ended: window.__audios[i].ended })", n4)
    check(
        not ex_st["paused"] and ex_st["cls"] and abs(ex_st["rate"] - 0.5) < 1e-9
        and word_after_y["paused"] and not word_after_y["ended"],
        "Y hotkey plays the context sentence audio at the saved 0.5x speed and stops the word audio",
        (ex_st, word_after_y),
    )
    page.evaluate("(i) => { window.__audios[i].playbackRate = 0.25; }", n5)
    page.keyboard.press("a")
    wait_exact(page, ".prompt-text", cards_builtin[8]["ru"])
    stopped = page.evaluate(
        "(i) => ({ paused: window.__audios[i].paused, ended: window.__audios[i].ended, say: document.querySelectorAll('#say-btn').length, exampleSay: document.querySelectorAll('#example-say-btn').length })",
        n5,
    )
    check(
        stopped["paused"] and not stopped["ended"] and stopped["say"] == 0 and stopped["exampleSay"] == 0,
        "custom A rating stops the sentence playback and advances",
        stopped,
    )
    check(norm(text(page, ".train-count")) == "Осталось: 294", "Again requeues the card (counter stays 294)", text(page, ".train-count"))
    c7_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[7]
    c7_w, c7_a = c7_db["modes"]["writing"], c7_db["modes"]["anki"]
    check(
        c7_w["state"] == "learning" and c7_w["reps"] == 1 and c7_w["remaining_steps"] == 2
        and c7_w["interval_days"] == 0
        and c7_a["state"] == "new" and c7_a["reps"] == 0 and c7_db["state"] == "learning",
        "DB modes: Writing card 7 is on the first learning step after Again; Anki card 7 stays new (legacy fields = Writing)",
        c7_db["modes"],
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    # Review 10 belonged to the deleted imported deck, so the next row has id 11 and total is 10.
    check(
        len(revs) == 10 and revs[-1]["card_id"] == c7["id"]
        and revs[-1]["mode"] == "writing" and revs[-1]["rating"] == "again"
        and revs[-1]["revealed"] == 1 and revs[-1]["was_new"] == 1,
        "DB: review 11 = again via Writing (mode writing, revealed, was new)",
        {"len": len(revs), "ids": [r["id"] for r in revs], "last": revs[-1]},
    )
    check(revs[-1]["hanzi_ok"] is None and revs[-1]["pinyin_ok"] is None, "DB: revealed Writing review stores no skill verdicts")
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing" and text(page, ".home-question") == "Выберите колоду",
        "Завершить after Writing returns to home on the Writing deck step",
        text(page, ".home-flow"),
    )

    # ----------------------- 11. Reverse order & a card without recordings
    log("[11] Card order 'reverse', a new word without audio/context, independent mode stats and resets of the built-in deck")
    new_card = api("/api/cards", "POST", {"ru": "слово без записи", "hanzi": "好", "pinyin": "hào"})["card"]
    state["new_card_id"] = new_card["id"]
    check(new_card["idx"] == 301 and new_card["deck_id"] == 1 and new_card["hanzi"] == "好" and new_card["pinyin"] == "hào", "API: created card 301 好 / hào", new_card)
    check(
        new_card["state"] == "new" and new_card["reps"] == 0
        and new_card["modes"]["writing"]["state"] == "new" and new_card["modes"]["anki"]["state"] == "new",
        "API: new card 301 starts new in both modes", new_card["modes"],
    )
    check(new_card["audio"] is None and new_card["example"] == {"hanzi": "", "pinyin": "", "ru": "", "en": "", "audio": None}, "new card has no audio and no context", new_card)
    check(new_card["char_count"] == 1, "new card is one character")

    # Switch the card order to "reverse" through the settings UI (auto-saved).
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    page.select_option("#set-order", "reverse")
    rev_expected = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="reverse", example_rate=0.5,
    )
    check(
        wait_settings(rev_expected) == rev_expected,
        "changing card order to reverse auto-saves the settings",
        api("/api/settings"),
    )

    # Home keeps the last chosen mode (Writing); Esc -> variant -> Anki shows
    # the same deck with Anki-only stats, then back to Writing for the reverse run.
    # Refresh learning deadlines again so the counters do not depend on elapsed time.
    extend_learning_deadlines(1)
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing" and text(page, ".home-question") == "Выберите колоду"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 294 · в процессе 7",
        "home keeps Writing and shows its own deck stats (294 new, 7 in progress)",
        (text(page, ".home-crumbs"), text(page, "#home-deck-1 .home-option-desc")),
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 298 · в процессе 3",
        "home Anki deck step shows Anki-only deck stats (298 new, 3 in progress)",
        (text(page, ".home-crumbs"), text(page, "#home-deck-1 .home-option-desc")),
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    page.keyboard.press("2")
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "Writing deck step before reverse training", text(page, ".home-crumbs"))
    page.keyboard.press("1")
    wait_exact(page, ".prompt-text", "слово без записи")
    check(page.locator(".mode-badge").count() == 0 and page.locator(".type-badge.is-writing").count() == 1, "reverse SRS Writing badge without mode badge")
    check(norm(text(page, ".train-count")) == "Осталось: 294", "reverse SRS queue has 294 cards (301 first)", text(page, ".train-count"))
    check(page.locator(".cell-canvas").count() == 1, "card 301 has one cell")
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    check(text(page, ".answer-hanzi") == "好" and text(page, ".answer-pinyin") == "hào", "card 301 answer 好 / hào", (text(page, ".answer-hanzi"), text(page, ".answer-pinyin")))
    check(page.locator("#say-btn").count() == 0 and page.locator("#example-say-btn").count() == 0, "card without recordings shows no pronunciation buttons")
    check(page.locator("#context-block").count() == 0 and page.locator(".context-hanzi").count() == 0, "card without a sentence shows no context block")
    check(page.locator(".writer-box").count() == 1, "revealed card 301 has its stroke-order writer")
    page.click('.answer-hanzi .hz-char[data-hz="好"]')
    wait_exact(page, ".components-modal .comp-hero-char", "好")
    check_formula(page, "⿰女子", "好 composition formula shows the left-right pictogram and parts 女 子")
    check(text(page, ".comp-op") == "слева и справа", "好 composition operator label", text(page, ".comp-op"))
    check(comp_cards(page) == ["女", "子"], "好 consists of 女 and 子", comp_cards(page))
    check(comp_badges(page, "女") == ["ключ"], "女 is the radical of 好", comp_badges(page, "女"))
    check(comp_badges(page, "子") == ["состоит из частей"], "子 is decomposable, not the radical of 好", comp_badges(page, "子"))
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#answer-panel").is_visible() and text(page, ".answer-hanzi") == "好", "closing the modal keeps the revealed card 301")
    page.keyboard.press("d")
    wait_exact(page, ".prompt-text", c300["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 294", "Good on card 301 advances to card 300 (counter stays 294 on its learning step)", text(page, ".train-count"))
    c301_db = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[301]
    c301_w, c301_a = c301_db["modes"]["writing"], c301_db["modes"]["anki"]
    check(
        c301_w["state"] == "learning" and c301_w["reps"] == 1 and c301_w["remaining_steps"] == 1
        and c301_w["interval_days"] == 0
        and c301_a["state"] == "new" and c301_a["reps"] == 0 and c301_db["state"] == "learning",
        "DB modes: card 301 moved to Writing's 10-minute learning step; stays new in Anki (legacy fields = Writing)",
        c301_db["modes"],
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 11 and revs[-1]["card_id"] == new_card["id"] and revs[-1]["mode"] == "writing"
        and revs[-1]["rating"] == "good" and revs[-1]["revealed"] == 1 and revs[-1]["was_new"] == 1,
        "DB: review 12 = good (revealed) for card 301 in Writing",
        {"len": len(revs), "last": revs[-1] if revs else None},
    )
    check(revs[-1]["hanzi_ok"] is None and revs[-1]["pinyin_ok"] is None, "DB: revealed Writing review 12 has no per-skill verdict")
    check(
        revs[9]["card_id"] == c7["id"] and revs[9]["mode"] == "writing" and revs[9]["rating"] == "again",
        "DB: review 11 from Writing card 7 is kept before the resets", revs[9],
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "Завершить after the reverse Writing card keeps home on Writing", text(page, ".home-crumbs"))

    # Cards page: two independent status columns for the 301-card built-in deck.
    nav(page, "cards")
    wait_visible(page, "#cards-deck")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    check(page.locator("#cards-deck").input_value() == "1", "cards page defaults back to the built-in deck")
    check(
        page.locator("#cards-deck").input_value() == "1" and page.locator("#cards-deck-title").count() == 0,
        "built-in deck is selected on the cards page without a duplicate deck title row",
        page.locator("#cards-deck").input_value(),
    )
    check(norm(text(page, "#cards-count")) == "Карточек: 301", "built-in deck shows 301 cards before reset", text(page, "#cards-count"))
    cols_before = page.evaluate(
        """() => {
            const cols = (mode) => Array.from(document.querySelectorAll('#cards-tbody .status-cell[data-mode="' + mode + '"] .status-badges')).map(e => e.textContent.trim());
            const count = (list, s) => list.filter(x => x === s).length;
            const cell = (n, mode) => document.querySelector('#cards-tbody tr:nth-child(' + n + ') .status-cell[data-mode="' + mode + '"] .status-badges').textContent.trim();
            const w = cols('writing'), a = cols('anki');
            return {
                w: {len: w.length, new: count(w, 'Новая'), learning: count(w, 'Изучается'), review: count(w, 'Повторение')},
                a: {len: a.length, new: count(a, 'Новая'), learning: count(a, 'Изучается'), review: count(a, 'Повторение')},
                c1: [cell(1, 'writing'), cell(1, 'anki')],
                c2: [cell(2, 'writing'), cell(2, 'anki')],
                c4: [cell(4, 'writing'), cell(4, 'anki')],
                c7: [cell(7, 'writing'), cell(7, 'anki')],
                c8: [cell(8, 'writing'), cell(8, 'anki')],
                c301: [cell(301, 'writing'), cell(301, 'anki')],
            };
        }"""
    )
    check(
        cols_before["w"] == {"len": 301, "new": 293, "learning": 8, "review": 0}
        and cols_before["a"] == {"len": 301, "new": 298, "learning": 3, "review": 0},
        "cards table before reset: Writing 293 new / 8 learning / 0 review; Anki 298 / 3 / 0",
        (cols_before["w"], cols_before["a"]),
    )
    check(
        cols_before["c1"] == ["Изучается", "Изучается"] and cols_before["c2"] == ["Изучается", "Изучается"]
        and cols_before["c4"] == ["Изучается", "Новая"] and cols_before["c7"] == ["Изучается", "Новая"]
        and cols_before["c8"] == ["Новая", "Новая"] and cols_before["c301"] == ["Изучается", "Новая"],
        "cards table rows show independent Writing/Anki statuses",
        {k: cols_before[k] for k in ("c1", "c2", "c4", "c7", "c8", "c301")},
    )

    # Reset Writing only: the Anki column must survive.
    page.click("#reset-cards-writing")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Writing?", "Writing reset modal title for the built-in deck", text(page, ".modal #modal-title"))
    warn = norm(text(page, ".modal .modal-text"))
    check(
        "HSK 1 · HSKStory" in warn and "301" in warn and "Writing" in warn and "«Новая»" in warn
        and "Anki/Quizlet" in warn and "сохранятся" in warn,
        "built-in Writing reset modal names the deck, 301 cards, the mode and kept Anki statuses", warn,
    )
    check(text(page, ".modal #confirm-reset-cards") == "Сбросить Writing", "built-in Writing reset confirm button")
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    still_before = {c["idx"]: (c["modes"]["writing"]["state"], c["modes"]["anki"]["state"]) for c in api("/api/cards?deck_id=1")["cards"]}
    check(
        still_before[1] == ("learning", "learning") and still_before[7] == ("learning", "new") and still_before[301] == ("learning", "new"),
        "Esc closes the built-in Writing reset modal without changing any status", (still_before[1], still_before[7], still_before[301]),
    )
    page.click("#reset-cards-writing")
    wait_visible(page, "#confirm-reset-cards")
    wait_modal_focus(page)
    page.click("#confirm-reset-cards")
    wait_modal_closed(page)
    toast_text(page, "Статус Writing сброшен: 301 карточка.")
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('#cards-tbody tr');
            if (rows.length !== 301) return false;
            const w = document.querySelectorAll('#cards-tbody .status-cell[data-mode="writing"] .status-badges');
            return w.length === 301 && Array.from(w).every(e => e.textContent.trim() === 'Новая');
        }"""
    )
    after_w = page.evaluate(
        """() => {
            const list = (mode) => Array.from(document.querySelectorAll('#cards-tbody .status-cell[data-mode="' + mode + '"] .status-badges')).map(e => e.textContent.trim());
            const cell = (n, mode) => document.querySelector('#cards-tbody tr:nth-child(' + n + ') .status-cell[data-mode="' + mode + '"] .status-badges').textContent.trim();
            const a = list('anki');
            return {
                w: list('writing'),
                a: {len: a.length, new: a.filter(x => x === 'Новая').length, learning: a.filter(x => x === 'Изучается').length, review: a.filter(x => x === 'Повторение').length},
                c1: [cell(1, 'writing'), cell(1, 'anki')],
                c2: [cell(2, 'writing'), cell(2, 'anki')],
                c301: [cell(301, 'writing'), cell(301, 'anki')],
            };
        }"""
    )
    check(
        after_w["w"] == ["Новая"] * 301 and after_w["a"] == {"len": 301, "new": 298, "learning": 3, "review": 0},
        "Writing reset turns all 301 Writing cells to Новая and leaves the Anki column untouched",
        (after_w["w"].count("Новая"), after_w["a"]),
    )
    check(
        after_w["c1"] == ["Новая", "Изучается"] and after_w["c2"] == ["Новая", "Изучается"] and after_w["c301"] == ["Новая", "Новая"],
        "rows after the Writing reset confirm Anki keeps its learning cards",
        (after_w["c1"], after_w["c2"], after_w["c301"]),
    )
    check(norm(text(page, "#cards-tbody tr:last-child .ru-cell")) == "слово без записи", "created card 301 is kept after the Writing reset", norm(text(page, "#cards-tbody tr:last-child .ru-cell")))
    check(norm(text(page, "#cards-count")) == "Карточек: 301", "cards counter stays 301 after the Writing reset")
    builtin_cards = api("/api/cards?deck_id=1")["cards"]
    check(len(builtin_cards) == 301, "API: built-in deck still has 301 cards")
    def mode_cleared(m):
        return (
            m["state"] == "new" and m["reps"] == 0 and m["interval_days"] == 0 and m["due_at"] == 0
            and m["remaining_steps"] == 0 and abs(m["ease"] - 2.5) < 1e-9 and m["lapses"] == 0 and m["last_review_at"] is None
        )
    bad_w = [c["idx"] for c in builtin_cards if not mode_cleared(c["modes"]["writing"]) or c["state"] != "new" or c["reps"] != 0]
    check(bad_w == [], "API: every built-in card's Writing progress (and legacy fields) cleared by the Writing reset", bad_w[:10])
    by_idx = {c["idx"]: c for c in builtin_cards}
    check(
        by_idx[1]["modes"]["anki"]["state"] == "learning" and by_idx[1]["modes"]["anki"]["reps"] == 1
        and by_idx[1]["modes"]["anki"]["remaining_steps"] == 2
        and by_idx[2]["modes"]["anki"]["state"] == "learning" and by_idx[2]["modes"]["anki"]["reps"] == 1
        and by_idx[2]["modes"]["anki"]["remaining_steps"] == 1
        and by_idx[2]["modes"]["anki"]["interval_days"] == 0
        and by_idx[3]["modes"]["anki"]["state"] == "learning" and by_idx[3]["modes"]["anki"]["reps"] == 1
        and by_idx[3]["modes"]["anki"]["remaining_steps"] == 1
        and by_idx[4]["modes"]["anki"]["state"] == "new" and by_idx[301]["modes"]["anki"]["state"] == "new",
        "API: Anki progress survives the Writing reset (card 1 learning step 1, cards 2-3 learning step 2)",
        {i: by_idx[i]["modes"]["anki"] for i in (1, 2, 3, 4)},
    )
    check(
        db_query(
            "SELECT COUNT(*) AS n FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = 1 AND p.mode = 'writing' AND (p.last_rating IS NOT NULL OR p.last_review_at IS NOT NULL OR p.state != 'new' OR p.reps != 0)"
        )[0]["n"] == 0,
        "DB: Writing progress of the built-in deck cleared by the Writing reset",
    )
    anki_left = db_query(
        "SELECT c.idx AS idx, p.state, p.reps, p.last_rating FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = 1 AND p.mode = 'anki' AND (p.last_rating IS NOT NULL OR p.state != 'new') ORDER BY c.idx"
    )
    check(
        [(r["idx"], r["state"], r["reps"], r["last_rating"]) for r in anki_left]
        == [(1, "learning", 1, "again"), (2, "learning", 1, "good"), (3, "learning", 1, "good")],
        "DB: Anki progress rows of the built-in deck survive the Writing reset", anki_left,
    )
    check(db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"] == 11, "Writing reset keeps all 11 review rows")

    # Reset Anki: its own modal, toast and confirmation; now both modes are clean.
    page.click("#reset-cards-anki")
    wait_visible(page, ".modal.is-small")
    wait_modal_focus(page)
    check(text(page, ".modal #modal-title") == "Сбросить статус Anki?", "Anki reset modal title for the built-in deck", text(page, ".modal #modal-title"))
    anki_warn = norm(text(page, ".modal .modal-text"))
    check(
        "HSK 1 · HSKStory" in anki_warn and "301" in anki_warn and "Anki/Quizlet" in anki_warn and "«Новая»" in anki_warn
        and "Writing" in anki_warn and "сохранятся" in anki_warn,
        "built-in Anki reset modal names the deck, 301 cards, Anki/Quizlet and kept Writing statuses", anki_warn,
    )
    check(text(page, ".modal #confirm-reset-cards") == "Сбросить Anki", "built-in Anki reset confirm button", text(page, ".modal #confirm-reset-cards"))
    page.click("#confirm-reset-cards")
    wait_modal_closed(page)
    toast_text(page, "Статус Anki сброшен: 301 карточка.")
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('#cards-tbody tr');
            const cells = document.querySelectorAll('#cards-tbody .status-cell .status-badges');
            return rows.length === 301 && cells.length === 602 && Array.from(cells).every(e => e.textContent.trim() === 'Новая');
        }"""
    )
    all_cells = page.eval_on_selector_all("#cards-tbody .status-cell .status-badges", "els => els.map(e => e.textContent.trim())")
    check(all_cells == ["Новая"] * 602, "all 602 cells (301 Writing + 301 Anki) show Новая after both resets", {s: all_cells.count(s) for s in set(all_cells)})
    builtin_cards = api("/api/cards?deck_id=1")["cards"]
    bad = [
        c["idx"] for c in builtin_cards
        if not (
            mode_cleared(c["modes"]["writing"]) and mode_cleared(c["modes"]["anki"])
            and c["state"] == "new" and c["reps"] == 0 and c["interval_days"] == 0 and c["due_at"] == 0
            and c["remaining_steps"] == 0
            and abs(c["ease"] - 2.5) < 1e-9 and c["lapses"] == 0 and c["last_review_at"] is None
        )
    ]
    check(bad == [], "API: every built-in card reset to new in both modes with cleared scheduling", bad[:10])
    check(
        db_query("SELECT COUNT(*) AS n FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = 1 AND p.mode IN ('writing', 'anki')")[0]["n"] == 602,
        "DB: each built-in card keeps one progress row per mode (602 rows)",
    )
    check(
        db_query(
            "SELECT COUNT(*) AS n FROM progress p JOIN cards c ON c.id = p.card_id WHERE c.deck_id = 1 AND (p.last_rating IS NOT NULL OR p.last_review_at IS NOT NULL OR p.state != 'new' OR p.reps != 0)"
        )[0]["n"] == 0,
        "DB: built-in progress cleared in both modes after the resets",
    )
    c301_after = [c for c in builtin_cards if c["idx"] == 301][0]
    check(c301_after["ru"] == "слово без записи" and c301_after["hanzi"] == "好" and c301_after["pinyin"] == "hào" and c301_after["audio"] is None, "resets keep the card content (301 without audio)", c301_after)
    c1_after = [c for c in builtin_cards if c["idx"] == 1][0]
    check(
        c1_after["ru"] == c1["ru"] and c1_after["hanzi"] == "一" and c1_after["audio"] == "/static/audio/zhonga-001.mp3"
        and c1_after["example"]["hanzi"] == "我买了一个苹果。" and c1_after["example"]["ru"] == "Я купил одно яблоко.",
        "resets keep context and audio of card 1", c1_after,
    )
    revs = db_query("SELECT * FROM reviews ORDER BY id")
    check(
        len(revs) == 11
        and all(r["id"] < n["id"] for r, n in zip(revs, revs[1:]))
        and [r["mode"] for r in revs] == ["anki", "anki", "anki"] + ["writing"] * 8
        and revs[-1]["card_id"] == new_card["id"] and revs[-1]["rating"] == "good",
        "built-in mode resets keep all 11 review rows (3 anki + 8 writing)",
        [(r["id"], r["mode"]) for r in revs],
    )
    ov = api("/api/overview")
    d1 = [d for d in ov["decks"] if d["id"] == 1][0]
    empty_301 = mode_stats(new_count=301)
    check(
        (d1["cards_count"], d1["new_count"], d1["learning_count"], d1["review_count"], d1["due_count"], d1["suspended_count"]) == (301, 301, 0, 0, 0, 0)
        and d1["modes"]["writing"] == empty_301 and d1["modes"]["anki"] == empty_301,
        "overview: built-in deck is all new in both modes after the resets", d1,
    )
    d1_list = [d for d in api("/api/decks")["decks"] if d["id"] == 1][0]
    check(
        d1_list["modes"]["writing"] == empty_301 and d1_list["modes"]["anki"] == empty_301,
        "API decks list: built-in deck is all new in both modes", d1_list,
    )
    for label, path, expected_type in (
        ("Writing", "/api/session?deck_id=1", "writing"),
        ("Anki", "/api/session?deck_id=1&type=anki", "anki"),
    ):
        q = api(path)
        check(
            len(q["queue"]) == 301 and all(item["kind"] == "new" for item in q["queue"]) and q["type"] == expected_type,
            "SRS queue after resets (" + label + ") has all 301 cards as new",
            {"type": q["type"], "len": len(q["queue"]), "first": q["queue"][0] if q["queue"] else None},
        )
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 301",
        "home deck stats after resets show 301 new in Writing",
        (text(page, ".home-crumbs"), text(page, "#home-deck-1 .home-option-desc")),
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 301",
        "home deck stats after resets show 301 new in Anki/Quizlet",
        (text(page, ".home-crumbs"), text(page, "#home-deck-1 .home-option-desc")),
    )
    page.keyboard.press("1")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", "好")
    check(norm(text(page, ".train-count")) == "Осталось: 301", "Anki SRS queue after resets has all 301 new cards", text(page, ".train-count"))
    check(page.locator(".type-badge.is-anki").count() == 1 and text(page, ".type-badge") == "Anki/Quizlet", "Anki badge on the first card after resets")
    check(page.locator("#anki-pinyin").count() == 1 and page.locator("#show-answer").count() == 1, "first Anki card after resets shows the question form")
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    check(text(page, ".flash-hanzi-front") == "好" and text(page, ".flash-ru") == "слово без записи", "revealed card 301 (好) without context", (text(page, ".flash-hanzi-front"), text(page, ".flash-ru")))
    check(text(page, ".answer-pinyin") == "hào" and page.locator("#context-block").count() == 0, "correct pinyin hào and no context block for card 301")
    verdicts = page.locator("#flash-back .verdict-row").count()
    check(
        verdicts == 0 and page.locator("#flash-back .verdict").count() == 0
        and norm(page.locator("#flash-back").inner_text()).count("не введён") == 1,
        "empty pinyin on card 301 shows no duplicate verdict chip",
        norm(page.locator("#flash-back").inner_text()),
    )
    compare_empty = page.evaluate(
        """() => {
            const box = document.querySelector('#flash-back .answer-compare');
            const user = box && box.querySelector('.compare-item.is-user');
            const mine = user && user.querySelector('.answer-mine');
            const correctItem = box && box.querySelector('.compare-item.is-correct');
            const correct = correctItem && correctItem.querySelector('.answer-pinyin');
            return {
                userStatus: user ? user.dataset.status : null,
                label: user && user.querySelector('.compare-label') ? user.querySelector('.compare-label').textContent.trim() : null,
                mine: mine ? mine.textContent.trim() : null,
                isEmpty: !!(mine && mine.classList.contains('is-empty')),
                correctLabel: correctItem && correctItem.querySelector('.compare-label') ? correctItem.querySelector('.compare-label').textContent.trim() : null,
                correct: correct ? correct.textContent.trim() : null,
            };
        }"""
    )
    check(
        compare_empty == {"userStatus": "bad", "label": "Ваш ответ", "mine": "не введён", "isEmpty": True, "correctLabel": "Правильный ответ", "correct": "hào"},
        "empty Anki comparison on card 301 shows «не введён» next to hào",
        compare_empty,
    )
    single = page.evaluate(
        """() => {
            const grid = document.querySelector('#flash-back .flash-back-grid');
            const main = grid && grid.querySelector('.flash-main');
            const rating = document.querySelector('#flash-back .rating-row');
            const card = document.querySelector('#flashcard');
            if (!grid || !main || !rating || !card) return null;
            const g = grid.getBoundingClientRect(), m = main.getBoundingClientRect(), r = rating.getBoundingClientRect();
            return {
                hasContext: grid.classList.contains('has-context'),
                ctx: !!grid.querySelector('#context-block'),
                cols: getComputedStyle(grid).gridTemplateColumns,
                gridLeft: g.left, gridRight: g.right, gridWidth: g.width,
                mainLeft: m.left, mainRight: m.right, mainWidth: m.width,
                ratingTop: r.top, mainBottom: m.bottom,
                gridOverflow: grid.scrollWidth - grid.clientWidth,
                cardOverflow: card.scrollWidth - card.clientWidth,
                docOverflow: document.documentElement.scrollWidth - window.innerWidth,
            };
        }"""
    )
    check(
        single is not None and not single["hasContext"] and not single["ctx"] and len(single["cols"].split()) == 1
        and abs(single["mainLeft"] - single["gridLeft"]) < 2 and abs(single["mainRight"] - single["gridRight"]) < 2
        and single["mainWidth"] >= single["gridWidth"] - 2
        and single["ratingTop"] >= single["mainBottom"] - 1
        and single["gridOverflow"] <= 1 and single["cardOverflow"] <= 1 and single["docOverflow"] <= 1,
        "Anki back without context is one full-width column with the rating row below and no overflow",
        single,
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Anki/Quizlet", "Завершить returns home on the Anki/Quizlet deck step")

    # --------------------------------------------- 11b. statistics tab
    log("[11b] Statistics tab: sidebar, tiles, mode cards, chart periods, decks and recent ratings")

    def fmt_int(value):
        return norm(f"{int(value):,}").replace(",", " ")

    def plural_reviews(n):
        n = abs(int(n))
        if n % 10 == 1 and n % 100 != 11:
            return "повторение"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return "повторения"
        return "повторений"

    def pct_text(counts):
        if not counts or not counts["checked"]:
            return "—"
        return f"{int(counts['correct'] / counts['checked'] * 100 + 0.5)}%"

    stats_tab = page.locator('.nav-item[data-view="stats"]')
    check(stats_tab.count() == 1 and norm(stats_tab.inner_text()) == "Статистика", "sidebar has the Статистика tab")
    nav(page, "stats")
    page.wait_for_selector(".stats-page #stat-total", timeout=15000)
    check(text(page, ".page-head h1") == "Статистика", "stats heading")
    st30 = api("/api/stats?days=30")
    totals30 = st30["totals"]
    check(totals30["reviews"] > 0 and st30["today"] > 0, "API: the smoke flow recorded reviews for statistics", (totals30["reviews"], st30["today"]))
    check(
        norm(text(page, "#stat-total")) == fmt_int(totals30["reviews"])
        and norm(text(page, "#stat-streak")) == fmt_int(st30["streak"])
        and norm(text(page, "#stat-pinyin")) == pct_text(totals30["pinyin"])
        and norm(text(page, "#stat-hanzi")) == pct_text(totals30["hanzi"]),
        "summary tiles (reviews, streak, pinyin and hanzi accuracy) match the API",
        (text(page, "#stat-total"), text(page, "#stat-streak"), text(page, "#stat-pinyin"), text(page, "#stat-hanzi")),
    )
    first_sub = norm(text(page, ".stat-tile .stat-tile-sub"))
    check(
        first_sub == f"сегодня: {fmt_int(st30['today'])} · за 30 дней: {fmt_int(st30['range_reviews'])}",
        "total tile explains today and 30-day counts",
        first_sub,
    )

    mode_pairs = page.eval_on_selector_all(
        '.stats-mode[data-mode="writing"] .stats-mode-item',
        "els => Object.fromEntries(els.map(e => [e.querySelector('span').textContent.trim(), e.querySelector('b').textContent.trim()]))",
    )
    w30 = st30["modes"]["writing"]
    check(
        mode_pairs.get("Сегодня") == fmt_int(w30["today"]) and mode_pairs.get("Снова") == fmt_int(w30["again"])
        and mode_pairs.get("Хорошо") == fmt_int(w30["good"]) and mode_pairs.get("Слов") == fmt_int(w30["unique_cards"])
        and mode_pairs.get("Пиньинь") == pct_text(w30["pinyin"]) and mode_pairs.get("Иероглифы") == pct_text(w30["hanzi"]),
        "Writing mode card matches the API",
        mode_pairs,
    )
    anki_pairs = page.eval_on_selector_all(
        '.stats-mode[data-mode="anki"] .stats-mode-item',
        "els => Object.fromEntries(els.map(e => [e.querySelector('span').textContent.trim(), e.querySelector('b').textContent.trim()]))",
    )
    a30 = st30["modes"]["anki"]
    check(
        anki_pairs.get("Сегодня") == fmt_int(a30["today"]) and anki_pairs.get("Снова") == fmt_int(a30["again"])
        and anki_pairs.get("Хорошо") == fmt_int(a30["good"]) and anki_pairs.get("Пиньинь") == pct_text(a30["pinyin"])
        and anki_pairs.get("Иероглифы") == "—",
        "Anki/Quizlet mode card matches the API and shows no hanzi accuracy",
        anki_pairs,
    )
    check(
        norm(text(page, '#stat-mode-writing-reviews')) == f"{fmt_int(w30['reviews'])} {plural_reviews(w30['reviews'])}"
        and norm(text(page, '#stat-mode-anki-reviews')) == f"{fmt_int(a30['reviews'])} {plural_reviews(a30['reviews'])}",
        "mode cards show review totals with Russian plural forms",
        (text(page, "#stat-mode-writing-reviews"), text(page, "#stat-mode-anki-reviews")),
    )

    last_day = st30["daily"][-1]
    expected_tip = (
        f"{last_day['label']}: {fmt_int(last_day['total'])} {plural_reviews(last_day['total'])} "
        f"(Writing {fmt_int(last_day['writing'])}, Anki/Quizlet {fmt_int(last_day['anki'])})"
    )
    chart_days = page.locator("#stats-chart .stats-day").count()
    last_tip = norm(page.locator("#stats-chart .stats-day").last.get_attribute("title") or "")
    check(
        chart_days == 30 and last_tip == expected_tip and last_day["total"] == st30["today"]
        and page.locator("#stats-chart .stats-day").last.locator(".stats-seg").count()
        == len([x for x in (last_day["writing"], last_day["anki"]) if x > 0]),
        "activity chart shows 30 days with today's Writing/Anki total in the tooltip",
        (chart_days, last_tip, expected_tip),
    )

    deck_rows = page.locator(".stats-decks-table tbody tr").count()
    first_deck_counts = [norm(x) for x in page.locator('.stats-decks-table tbody tr[data-deck-id="1"] .stats-deck-counts').all_inner_texts()]
    d1 = next(deck for deck in st30["decks"] if deck["id"] == 1)
    wd1, ad1 = d1["modes"]["writing"], d1["modes"]["anki"]
    exp_wd1 = f"новые {fmt_int(wd1['new_count'])} · изучается {fmt_int(wd1['learning_count'])} · повторение {fmt_int(wd1['review_count'])}"
    exp_ad1 = f"новые {fmt_int(ad1['new_count'])} · изучается {fmt_int(ad1['learning_count'])} · повторение {fmt_int(ad1['review_count'])}"
    check(
        deck_rows == len(st30["decks"]) and first_deck_counts == [exp_wd1, exp_ad1],
        "deck breakdown table lists every deck and matches API progress",
        (deck_rows, first_deck_counts, [exp_wd1, exp_ad1]),
    )

    recent_rows = page.locator(".stats-recent-table tbody tr").count()
    first_recent = page.evaluate(
        """() => {
            const tr = document.querySelector('.stats-recent-table tbody tr');
            return tr ? Array.from(tr.children).map(td => td.textContent.replace(/\\s+/g, ' ').trim()) : null;
        }"""
    )
    latest = st30["recent"][0]
    check(
        recent_rows == len(st30["recent"]) and first_recent is not None
        and latest["hanzi"] in first_recent[2] and latest["ru"] in first_recent[2]
        and first_recent[1] == ("Anki/Quizlet" if latest["mode"] == "anki" else "Writing")
        and first_recent[4] == ("Снова" if latest["rating"] == "again" else "Хорошо"),
        "recent ratings table matches the newest API row",
        (recent_rows, first_recent, latest),
    )

    page.select_option("#stats-range", "7")
    page.wait_for_function("() => document.querySelectorAll('#stats-chart .stats-day').length === 7", timeout=10000)
    st7 = api("/api/stats?days=7")
    sub7 = norm(text(page, ".stat-tile .stat-tile-sub"))
    check(
        sub7 == f"сегодня: {fmt_int(st7['today'])} · за 7 дней: {fmt_int(st7['range_reviews'])}"
        and norm(text(page, "#stat-total")) == fmt_int(st7["totals"]["reviews"]),
        "period switch reloads the 7-day summary and chart",
        (sub7, text(page, "#stat-total")),
    )
    page.select_option("#stats-range", "90")
    page.wait_for_function("() => document.querySelectorAll('#stats-chart .stats-day').length === 90", timeout=10000)
    st90 = api("/api/stats?days=90")
    check(
        norm(text(page, "#stat-total")) == fmt_int(st90["totals"]["reviews"]),
        "90-day period re-renders the chart and summary",
        text(page, "#stat-total"),
    )
    page.select_option("#stats-range", "30")
    page.wait_for_function("() => document.querySelectorAll('#stats-chart .stats-day').length === 30", timeout=10000)
    check(
        page.evaluate("() => localStorage.getItem('kai-stats-days')") == "30",
        "selected statistics period is remembered in localStorage",
    )
    check(page.locator("#view .stats-page .stats-footnote").count() == 1 and "Отмена оценки" in text(page, ".stats-footnote"), "stats footnote mentions rating undo")

    # --------------------------------------------- 11c. daily limits, suspended, leeches
    log("[11c] Daily limits: «На сегодня всё», continue over limit, suspend/resume, leech auto-suspend + undo")

    # Start from a clean training state on the test database: no reviews and
    # every card new in both modes, so all counts below are exact.
    db_exec("DELETE FROM reviews")
    db_exec(
        "UPDATE progress SET state = 'new', due_at = 0, interval_days = 0, ease = 2.5, reps = 0, "
        "lapses = 0, remaining_steps = 0, last_review_at = NULL, last_rating = NULL, suspended = 0"
    )
    deck1 = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}
    check(
        len(deck1) == 301 and deck1[301]["ru"] == "слово без записи"
        and all(
            m["state"] == "new" and not m["suspended"] and not m["leech"]
            for c in deck1.values() for m in c["modes"].values()
        ),
        "11c setup: 301 cards are new and unsuspended in both modes, no reviews",
    )
    base_blue = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="reverse", example_rate=0.5,
    )
    check(
        api("/api/settings") == base_blue,
        "11c setup: saved settings are blue/Georgia/A-D/G-Y/reverse/0.5 without limits",
        api("/api/settings"),
    )

    # --- Settings UI: limits, bounds, defaults and saving.
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(
        page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8",
        "settings form shows the stored limits 0 / 0 and leech threshold 8",
        (
            page.locator("#set-new-limit").input_value(),
            page.locator("#set-review-limit").input_value(),
            page.locator("#set-leech-threshold").input_value(),
        ),
    )
    limit_new_error = "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения)."
    limit_review_error = "Лимит повторений: целое число от 0 до 9999 (0 — без ограничения)."
    leech_error = "Порог трудных карточек: целое число от 1 до 99."

    def ui_valid_baseline():
        # With auto-save, a valid intermediate value is saved immediately, so each
        # invalid probe starts from the valid stored baseline (0 / 0 / 8).
        page.fill("#set-new-limit", "0")
        page.fill("#set-review-limit", "0")
        page.fill("#set-leech-threshold", "8")
        page.wait_for_function(
            "() => { const s = document.querySelector('#settings-success'); const e = document.querySelector('#settings-error');"
            " return !!s && !s.hidden && s.textContent.trim() === 'Сохранено.' && !!e && e.hidden; }",
            timeout=5000,
        )
        check(wait_settings(base_blue) == base_blue, "valid limits 0/0/8 auto-save back to the stored baseline", api("/api/settings"))

    def ui_invalid_limits(field_selector, bad_value, expected_error, label):
        ui_valid_baseline()
        page.fill(field_selector, bad_value)
        wait_visible(page, "#settings-error")
        shown = norm(text(page, "#settings-error"))
        check(shown == expected_error, label, shown)
        page.wait_for_timeout(650)
        check(
            api("/api/settings") == base_blue,
            "rejected limits are not saved automatically: " + label,
            api("/api/settings"),
        )

    ui_invalid_limits("#set-new-limit", "-1", limit_new_error, "settings UI rejects new limit -1")
    ui_invalid_limits("#set-new-limit", "10000", limit_new_error, "settings UI rejects new limit 10000")
    ui_invalid_limits("#set-new-limit", "2.5", limit_new_error, "settings UI rejects fractional new limit")
    ui_invalid_limits("#set-new-limit", "", limit_new_error, "settings UI rejects empty new limit")
    ui_invalid_limits("#set-review-limit", "-1", limit_review_error, "settings UI rejects review limit -1")
    ui_invalid_limits("#set-review-limit", "10000", limit_review_error, "settings UI rejects review limit 10000")
    ui_invalid_limits("#set-leech-threshold", "0", leech_error, "settings UI rejects leech threshold 0")
    ui_invalid_limits("#set-leech-threshold", "100", leech_error, "settings UI rejects leech threshold 100")
    ui_invalid_limits("#set-leech-threshold", "5.5", leech_error, "settings UI rejects fractional leech threshold")
    ui_valid_baseline()
    check(
        api("/api/settings") == base_blue
        and page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8",
        "invalid limit attempts from the UI left settings untouched; valid values clear the error",
        api("/api/settings"),
    )

    # «По умолчанию» resets every control and auto-saves the defaults.
    page.fill("#set-new-limit", "9")
    page.fill("#set-review-limit", "7")
    page.fill("#set-leech-threshold", "6")
    page.select_option("#set-theme", "amber")
    page.select_option("#set-font", "segoe")
    page.select_option("#set-order", "forward")
    page.select_option("#set-example-rate", "1")
    page.check("#set-context-spoiler")
    page.click("#settings-defaults")
    toast_text(page, "Настройки сброшены по умолчанию.")
    check(
        page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8"
        and page.locator("#set-theme").input_value() == "violet"
        and page.locator("#set-font").input_value() == "bahnschrift"
        and page.locator("#set-order").input_value() == "random"
        and page.locator("#set-example-rate").input_value() == "0.75"
        and not page.locator("#set-context-spoiler").is_checked()
        and text(page, '[data-capture="hotkey_again"]') == "Q"
        and text(page, '[data-capture="hotkey_good"]') == "E"
        and text(page, '[data-capture="hotkey_word"]') == "R"
        and text(page, '[data-capture="hotkey_sentence"]') == "T",
        "«По умолчанию» resets limits to 0/0/8, the spoiler switch, all four hotkeys to Q/E/R/T and every other control to defaults",
    )
    check(
        wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS,
        "«По умолчанию» auto-saves the default settings",
        api("/api/settings"),
    )

    # Save blue/Georgia/A-D/G-Y/reverse/0.5 with limits 2 new / 1 review and leech threshold 4.
    page.select_option("#set-theme", "blue")
    page.select_option("#set-font", "georgia")
    page.select_option("#set-order", "reverse")
    page.select_option("#set-example-rate", "0.5")
    page.click('[data-capture="hotkey_again"]')
    wait_exact(page, '[data-capture="hotkey_again"]', "Нажмите клавишу…")
    page.keyboard.press("a")
    wait_exact(page, '[data-capture="hotkey_again"]', "A")
    page.click('[data-capture="hotkey_good"]')
    wait_exact(page, '[data-capture="hotkey_good"]', "Нажмите клавишу…")
    page.keyboard.press("d")
    wait_exact(page, '[data-capture="hotkey_good"]', "D")
    page.click('[data-capture="hotkey_word"]')
    wait_exact(page, '[data-capture="hotkey_word"]', "Нажмите клавишу…")
    page.keyboard.press("g")
    wait_exact(page, '[data-capture="hotkey_word"]', "G")
    page.click('[data-capture="hotkey_sentence"]')
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Нажмите клавишу…")
    page.keyboard.press("y")
    wait_exact(page, '[data-capture="hotkey_sentence"]', "Y")
    page.fill("#set-new-limit", "2")
    page.fill("#set-review-limit", "1")
    page.fill("#set-leech-threshold", "4")
    check(page.locator(".hotkey-field.is-conflict").count() == 0, "no hotkey conflict for A/D/G/Y with limits")
    limit_settings = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="reverse", example_rate=0.5, new_limit=2, review_limit=1, leech_threshold=4,
    )
    check(
        wait_settings(limit_settings) == limit_settings,
        "auto-save stores blue, Georgia, A/D/G/Y, reverse, 0.5x, limits 2/1, leech threshold 4",
        api("/api/settings"),
    )
    wait_exact(page, "#settings-success", "Сохранено.")
    toast_text(page, "Настройки сохранены.")
    check(
        page.locator("#set-new-limit").input_value() == "2"
        and page.locator("#set-review-limit").input_value() == "1"
        and page.locator("#set-leech-threshold").input_value() == "4",
        "saved limits 2 / 1 / 4 stay in the settings inputs",
    )
    nav(page, "stats")
    page.wait_for_selector(".stats-page #stat-total", timeout=15000)
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(
        page.locator("#set-new-limit").input_value() == "2"
        and page.locator("#set-review-limit").input_value() == "1"
        and page.locator("#set-leech-threshold").input_value() == "4"
        and page.locator("#set-theme").input_value() == "blue"
        and page.locator("#set-font").input_value() == "georgia"
        and page.locator("#set-order").input_value() == "reverse"
        and page.locator("#set-example-rate").input_value() == "0.5"
        and text(page, '[data-capture="hotkey_again"]') == "A"
        and text(page, '[data-capture="hotkey_good"]') == "D"
        and text(page, '[data-capture="hotkey_word"]') == "G"
        and text(page, '[data-capture="hotkey_sentence"]') == "Y",
        "saved limits and other settings reload from the server on a fresh visit",
    )

    # --- API validation of the new numeric settings.
    def expect_settings_error(body, expected_error, label):
        status, payload = api_error("/api/settings", "PUT", body)
        check(
            status == 400 and isinstance(payload, dict) and payload.get("error") == expected_error,
            label,
            (status, payload),
        )

    for bad in (-1, 10000, "2", True, 1.5, None):
        expect_settings_error({"new_limit": bad}, limit_new_error, "API rejects new_limit " + repr(bad))
    for bad in (-1, 10000, "1", True, 0.5, None):
        expect_settings_error({"review_limit": bad}, limit_review_error, "API rejects review_limit " + repr(bad))
    for bad in (0, 100, -1, "5", True, 2.0, None):
        expect_settings_error({"leech_threshold": bad}, leech_error, "API rejects leech_threshold " + repr(bad))
    check(
        api("/api/settings") == limit_settings,
        "rejected API settings left the stored settings unchanged",
        api("/api/settings"),
    )

    # --- API validation of suspending cards.
    card1_id = deck1[1]["id"]
    for body, expected_error in (
        ({"mode": "all"}, "Недопустимый режим тренировки."),
        ({"mode": "free"}, "Недопустимый режим тренировки."),
        ({"mode": "writing", "suspended": "yes"}, "Некорректное значение отложения."),
        ({"mode": "anki", "suspended": 1}, "Некорректное значение отложения."),
    ):
        status, payload = api_error(f"/api/cards/{card1_id}/suspend", "POST", body)
        check(
            status == 400 and payload == {"error": expected_error},
            "suspend API rejects invalid payload " + repr(body),
            (status, payload),
        )
    status, payload = api_error("/api/cards/999999/suspend", "POST", {"mode": "writing", "suspended": True})
    check(
        status == 404 and payload == {"error": "Карточка не найдена."},
        "suspend API returns 404 for a missing card",
        (status, payload),
    )
    still_ok = {c["idx"]: c for c in api("/api/cards?deck_id=1&compact=1")["cards"]}
    check(
        not still_ok[1]["modes"]["writing"]["suspended"] and not still_ok[1]["modes"]["anki"]["suspended"],
        "failed suspend requests did not change card 1",
    )

    # --- Cards 201-203 become due reviews in Writing (Anki stays new).
    old_review_ms = int(time.time() * 1000) - 20 * 86400 * 1000
    for idx in (201, 202, 203):
        set_progress(
            deck1[idx]["id"], "writing",
            state="review", due_at=0, interval_days=10, ease=2.5, reps=3, lapses=0,
            remaining_steps=0, last_review_at=old_review_ms, last_rating="good", suspended=0,
        )
    setup_cards = {c["idx"]: c for c in api("/api/cards?deck_id=1&compact=1")["cards"]}
    check(
        all(setup_cards[i]["modes"]["writing"]["state"] == "review" and setup_cards[i]["modes"]["anki"]["state"] == "new" for i in (201, 202, 203)),
        "11c setup: cards 201-203 are due reviews in Writing only",
    )

    # --- Session queues respect the limits (reverse order: due reviews first).
    expected_w_limits = {
        "new_limit": 2, "review_limit": 1, "new_done": 0, "review_done": 0,
        "new_remaining": 2, "review_remaining": 1, "new_available": 298, "review_available": 3,
        "learning_available": 0, "queue_new": 2, "queue_review": 1,
        "hidden_new": 296, "hidden_review": 2, "hidden_total": 298, "ignored": False,
    }
    q_w = api("/api/session?deck_id=1")
    check(
        q_w["mode"] == "srs" and q_w["type"] == "writing" and q_w["settings"] == limit_settings
        and q_w["limits"] == expected_w_limits
        and [item["kind"] for item in q_w["queue"]] == ["review", "new", "new"]
        and [item["id"] for item in q_w["queue"]] == [deck1[203]["id"], deck1[301]["id"], deck1[300]["id"]]
        and q_w["queue"][0]["ru"] == deck1[203]["ru"] and "hanzi" not in q_w["queue"][0],
        "Writing session: queue [due review 203, new 301, new 300] with limits metadata (new 2, review 1)",
        {"queue": [(i["kind"], i["id"]) for i in q_w["queue"]], "limits": q_w["limits"]},
    )
    expected_a_limits = {
        "new_limit": 2, "review_limit": 1, "new_done": 0, "review_done": 0,
        "new_remaining": 2, "review_remaining": 1, "new_available": 301, "review_available": 0,
        "learning_available": 0, "queue_new": 2, "queue_review": 0,
        "hidden_new": 299, "hidden_review": 0, "hidden_total": 299, "ignored": False,
    }
    q_a = api("/api/session?deck_id=1&type=anki")
    check(
        q_a["type"] == "anki" and q_a["limits"] == expected_a_limits
        and [(item["kind"], item["id"]) for item in q_a["queue"]] == [("new", deck1[301]["id"]), ("new", deck1[300]["id"])]
        and all("hanzi" in item for item in q_a["queue"]),
        "Anki session: 301 new available, 2 queued, 299 hidden by the new limit",
        q_a["limits"],
    )
    hsk2_limits = {
        "new_limit": 2, "review_limit": 1, "new_done": 0, "review_done": 0,
        "new_remaining": 2, "review_remaining": 1, "new_available": 197, "review_available": 0,
        "learning_available": 0, "queue_new": 2, "queue_review": 0,
        "hidden_new": 195, "hidden_review": 0, "hidden_total": 195, "ignored": False,
    }
    q_h2 = api("/api/session?deck_id=2")
    check(
        q_h2["deck"]["id"] == 2 and q_h2["limits"] == hsk2_limits
        and [item["kind"] for item in q_h2["queue"]] == ["new", "new"],
        "HSK 2 Writing session: 2 of 197 new cards queued, 195 hidden",
        q_h2["limits"],
    )
    expected_w_ignore = dict(expected_w_limits)
    expected_w_ignore.update({"queue_new": 298, "queue_review": 3, "hidden_new": 0, "hidden_review": 0, "hidden_total": 0, "ignored": True})
    q_wi = api("/api/session?deck_id=1&ignore_limits=1")
    check(
        len(q_wi["queue"]) == 301 and q_wi["limits"] == expected_w_ignore
        and [(i["kind"], i["id"]) for i in q_wi["queue"][:4]]
        == [("review", deck1[203]["id"]), ("review", deck1[202]["id"]), ("review", deck1[201]["id"]), ("new", deck1[301]["id"])],
        "ignore_limits=1 returns all 301 cards (3 due reviews first, then 298 new)",
        q_wi["limits"],
    )
    # --- UI: Writing deck 1 hits the limits after 1 review + 2 new cards.
    def w_limits_at(**overrides):
        info = {
            "new_limit": 2, "review_limit": 1, "new_done": 2, "review_done": 1,
            "new_remaining": 0, "review_remaining": 0, "new_available": 296, "review_available": 2,
            "learning_available": 0, "queue_new": 0, "queue_review": 0,
            "hidden_new": 296, "hidden_review": 2, "hidden_total": 298, "ignored": False,
        }
        info.update(overrides)
        return info

    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    if norm(text(page, ".home-crumbs")) != "Writing":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-writing")
        page.keyboard.press("2")
        wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "home deck step switched to Writing for the limit run", text(page, ".home-crumbs"))
    page.keyboard.press("1")
    wait_exact(page, ".prompt-text", deck1[203]["ru"])
    check(
        page.locator(".type-badge.is-writing").count() == 1
        and norm(text(page, ".train-count")) == "Осталось: 3"
        and text(page, ".train-deck") == "HSK 1 · HSKStory",
        "Writing session with limits queues 3 cards (1 due review + 2 new)",
        text(page, ".train-count"),
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    check(
        text(page, ".answer-hanzi") == deck1[203]["hanzi"] and text(page, ".answer-pinyin") == deck1[203]["pinyin"],
        "first card 203 (due review) is revealed before rating",
    )
    page.keyboard.press("d")
    wait_exact(page, ".prompt-text", deck1[301]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 2" and page.locator("#answer-panel").count() == 0, "after Good on 203 card 301 (new) is next; 2 left", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    check(text(page, ".answer-hanzi") == "好" and text(page, ".answer-pinyin") == "hào", "new card 301 answer 好 / hào")
    page.keyboard.press("d")
    wait_exact(page, ".prompt-text", deck1[300]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 2" and page.locator("#answer-panel").count() == 0, "after Good on 301 card 300 (new) is next; 2 left (300 + 301 on learning step)", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("d")
    wait_visible(page, ".summary")
    check(text(page, ".summary h1") == "На сегодня всё", "limit reached: summary shows «На сегодня всё»", text(page, ".summary h1"))
    check(
        text(page, ".summary-type") == "Writing · HSK 1 · HSKStory",
        "limit summary names Writing and the deck",
        text(page, ".summary-type"),
    )
    limit_note = "Дневной лимит выполнен. На сегодня осталось: новых — 296, к повторению — 2."
    check(
        text(page, "#sum-limit-note") == limit_note,
        "limit summary note counts 296 hidden new and 2 hidden due reviews",
        text(page, "#sum-limit-note"),
    )
    check(
        text(page, "#sum-continue") == "Продолжить сверх лимита"
        and page.locator("#sum-continue.btn.btn-primary.btn-lg").count() == 1
        and norm(text(page, "#sum-undo")) == "Отменить последнюю оценку Ctrl+Z"
        and text(page, "#sum-undo kbd") == "Ctrl+Z"
        and text(page, "#sum-home") == "На главную"
        and text(page, "#sum-cards") == "К карточкам",
        "limit summary offers «Продолжить сверх лимита», undo with Ctrl+Z, home and cards buttons",
        (text(page, "#sum-continue"), norm(text(page, "#sum-undo"))),
    )

    after_w = api("/api/session?deck_id=1")
    check(
        after_w["queue"] == [] and after_w["limits"] == w_limits_at(),
        "after 3 ratings the Writing queue is empty: new_done 2, review_done 1, 296 new + 2 reviews hidden",
        after_w["limits"],
    )
    after_a = api("/api/session?deck_id=1&type=anki")
    check(
        after_a["limits"] == expected_a_limits
        and [(i["kind"], i["id"]) for i in after_a["queue"]] == [("new", deck1[301]["id"]), ("new", deck1[300]["id"])],
        "Writing ratings do not consume Anki/Quizlet limits (still 2 new queued, 299 hidden)",
        after_a["limits"],
    )
    h2_after = {
        "new_limit": 2, "review_limit": 1, "new_done": 2, "review_done": 1,
        "new_remaining": 0, "review_remaining": 0, "new_available": 197, "review_available": 0,
        "learning_available": 0, "queue_new": 0, "queue_review": 0,
        "hidden_new": 197, "hidden_review": 0, "hidden_total": 197, "ignored": False,
    }
    after_h2 = api("/api/session?deck_id=2")
    check(
        after_h2["queue"] == [] and after_h2["limits"] == h2_after,
        "daily limits are global per mode: HSK 2 Writing has no new slots left today (197 hidden)",
        after_h2["limits"],
    )
    revs3 = db_query("SELECT card_id, mode, rating, was_new, revealed FROM reviews ORDER BY id")
    check(
        [(r["card_id"], r["mode"], r["rating"], r["was_new"], r["revealed"]) for r in revs3]
        == [
            (deck1[203]["id"], "writing", "good", 0, 1),
            (deck1[301]["id"], "writing", "good", 1, 1),
            (deck1[300]["id"], "writing", "good", 1, 1),
        ],
        "DB: 3 Writing reviews — card 203 was a review, cards 301/300 were new",
        revs3,
    )

    # --- Ctrl+Z on the summary brings back the last card with its answer; re-rating hits the limit again.
    page.keyboard.press("Control+z")
    wait_exact(page, ".prompt-text", deck1[300]["ru"])
    wait_visible(page, "#answer-panel")
    check(
        norm(text(page, ".train-count")) == "Осталось: 2"
        and text(page, ".answer-hanzi") == deck1[300]["hanzi"]
        and text(page, ".answer-pinyin") == deck1[300]["pinyin"],
        "Ctrl+Z on the limit summary brings card 300 back with its revealed answer (2 left: 300 + learning 301)",
        (text(page, ".train-count"), text(page, ".answer-hanzi")),
    )
    undo_limits = w_limits_at(new_done=1, new_remaining=1, new_available=297, queue_new=1, hidden_new=296)
    q_undo = api("/api/session?deck_id=1")
    check(
        q_undo["limits"] == undo_limits and [(i["kind"], i["id"]) for i in q_undo["queue"]] == [("new", deck1[300]["id"])],
        "after undo the Writing queue has card 300 again (new_done 1, one new slot left)",
        q_undo["limits"],
    )
    revs_undo = db_query("SELECT card_id FROM reviews ORDER BY id")
    check(
        len(revs_undo) == 2 and all(r["card_id"] != deck1[300]["id"] for r in revs_undo),
        "undo deleted card 300's review row",
        revs_undo,
    )
    page.keyboard.press("d")
    wait_visible(page, ".summary")
    check(
        text(page, ".summary h1") == "На сегодня всё" and text(page, "#sum-limit-note") == limit_note,
        "after re-rating card 300 the limit summary appears again",
        text(page, "#sum-limit-note"),
    )
    check(
        norm(text(page, "#sum-undo")) == "Отменить последнюю оценку Ctrl+Z" and text(page, "#sum-undo kbd") == "Ctrl+Z",
        "the limit summary undo button shows «Отменить последнюю оценку» and Ctrl+Z",
    )
    # The visible undo button on the summary works like Ctrl+Z: card 300 comes back revealed.
    page.click("#sum-undo")
    wait_exact(page, ".prompt-text", deck1[300]["ru"])
    wait_visible(page, "#answer-panel")
    check(
        norm(text(page, ".train-count")) == "Осталось: 2" and text(page, ".answer-hanzi") == deck1[300]["hanzi"]
        and page.locator("#sum-undo").count() == 0,
        "clicking the summary undo button brings card 300 back with its answer (2 left: 300 + learning 301)",
        (text(page, ".train-count"), text(page, ".answer-hanzi")),
    )
    page.keyboard.press("d")
    wait_visible(page, ".summary")
    after_w2 = api("/api/session?deck_id=1")
    check(after_w2["queue"] == [] and after_w2["limits"] == w_limits_at(), "API after re-rating: queue empty, 296 new + 2 reviews hidden", after_w2["limits"])

    # --- «Продолжить сверх лимита» starts an unlimited session for the rest of this session only.
    page.click("#sum-continue")
    wait_exact(page, ".prompt-text", deck1[202]["ru"])
    check(
        norm(text(page, ".train-count")) == "Осталось: 298"
        and page.locator(".type-badge.is-writing").count() == 1
        and text(page, ".train-deck") == "HSK 1 · HSKStory",
        "«Продолжить сверх лимита» opens a 298-card Writing session",
        text(page, ".train-count"),
    )
    cont_limits = {
        "new_limit": 2, "review_limit": 1, "new_done": 2, "review_done": 1,
        "new_remaining": 0, "review_remaining": 0, "new_available": 296, "review_available": 2,
        "learning_available": 0, "queue_new": 296, "queue_review": 2,
        "hidden_new": 0, "hidden_review": 0, "hidden_total": 0, "ignored": True,
    }
    cont = api("/api/session?deck_id=1&ignore_limits=1")
    check(
        len(cont["queue"]) == 298 and cont["limits"] == cont_limits
        and [(i["kind"], i["id"]) for i in cont["queue"][:3]]
        == [("review", deck1[202]["id"]), ("review", deck1[201]["id"]), ("new", deck1[299]["id"])],
        "continue session ignores limits: 2 due reviews (202, 201) then 296 new cards",
        {"first": [(i["kind"], i["id"]) for i in cont["queue"][:3]], "limits": cont["limits"]},
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 296 · к повторению 2 · в процессе 5",
        "home Writing deck after the limit run: 296 new, 2 due, 5 in progress",
        text(page, "#home-deck-1 .home-option-desc"),
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 301",
        "home Anki/Quizlet deck stays all new (independent of Writing progress)",
        text(page, "#home-deck-1 .home-option-desc"),
    )

    # Cards 300/301 left on 10-minute learning steps in the limit run above:
    # keep them out of later fresh sessions regardless of elapsed smoke time.
    extend_learning_deadlines(1)

    # --- Cards tab: suspend / resume card 201 in Writing only.
    nav(page, "cards")
    wait_visible(page, "#cards-tbody tr")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    check(
        page.locator("#cards-deck").input_value() == "1"
        and page.locator("#cards-search").input_value() == ""
        and page.locator("#cards-sort").input_value() == "default"
        and norm(text(page, "#cards-count")) == "Карточек: 301",
        "Cards tab opens the built-in deck with 301 cards, empty search and default sort",
    )

    def card_cells(idx):
        return page.evaluate(
            """(idx) => {
                const row = document.querySelector('#cards-tbody tr:nth-child(' + idx + ')');
                if (!row) return null;
                const read = (mode) => {
                    const cell = row.querySelector('.status-cell[data-mode="' + mode + '"]');
                    if (!cell) return null;
                    const btn = cell.querySelector('button.status-toggle');
                    const badges = Array.from(cell.querySelectorAll('.status-badges .badge'));
                    return {
                        badges: badges.map(e => e.textContent.trim()),
                        classes: badges.map(e => e.className),
                        button: btn ? btn.textContent.trim() : null,
                        title: btn ? btn.getAttribute('title') : null,
                        action: btn ? btn.dataset.action : null,
                        mode: btn ? btn.dataset.mode : null,
                    };
                };
                return {writing: read('writing'), anki: read('anki')};
            }""",
            idx,
        )

    c1_201, c1_203, c1_300, c1_301 = card_cells(201), card_cells(203), card_cells(300), card_cells(301)
    check(
        c1_201["writing"]["badges"] == ["Повторение"] and c1_201["writing"]["button"] == "Отложить"
        and c1_201["writing"]["action"] == "suspend" and c1_201["writing"]["mode"] == "writing"
        and c1_201["writing"]["title"] == "Отложить карточку и не показывать в тренировке (Writing)"
        and c1_201["anki"]["badges"] == ["Новая"] and c1_201["anki"]["button"] == "Отложить"
        and c1_201["anki"]["mode"] == "anki"
        and page.locator("#cards-tbody .badge-suspended, #cards-tbody .badge-leech").count() == 0,
        "card 201: Writing «Повторение» + «Отложить», Anki «Новая» + «Отложить»; no suspended/leech badges yet",
        c1_201,
    )
    check(
        c1_300["writing"]["badges"] == ["Изучается"] and c1_300["anki"]["badges"] == ["Новая"]
        and c1_301["writing"]["badges"] == ["Изучается"] and c1_301["anki"]["badges"] == ["Новая"]
        and c1_203["writing"]["badges"] == ["Повторение"] and c1_203["anki"]["badges"] == ["Новая"],
        "cards 300/301 are «Изучается» in Writing and «Новая» in Anki; card 203 is «Повторение» in Writing",
    )
    page.locator('#cards-tbody tr:nth-child(201) .status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка отложена (Writing).")
    page.wait_for_function(
        """() => {
            const row = document.querySelector('#cards-tbody tr:nth-child(201)');
            if (!row) return false;
            const w = row.querySelector('.status-cell[data-mode="writing"]');
            return !!w && !!w.querySelector('.badge-suspended') && w.querySelector('button.status-toggle').textContent.trim() === 'Вернуть';
        }"""
    )
    c2_201 = card_cells(201)
    check(
        c2_201["writing"]["badges"] == ["Повторение", "Отложена"]
        and c2_201["writing"]["classes"] == ["badge badge-review", "badge badge-suspended"]
        and c2_201["writing"]["button"] == "Вернуть"
        and c2_201["writing"]["title"] == "Вернуть карточку в тренировку (Writing)"
        and c2_201["anki"]["badges"] == ["Новая"] and c2_201["anki"]["button"] == "Отложить",
        "«Отложить» adds the Writing «Отложена» badge and turns only Writing's button into «Вернуть»",
        c2_201,
    )
    s201 = {c["idx"]: c for c in api("/api/cards?deck_id=1&compact=1")["cards"]}[201]
    check(
        s201["modes"]["writing"]["suspended"] is True and s201["modes"]["writing"]["leech"] is False
        and s201["modes"]["writing"]["state"] == "review"
        and s201["modes"]["anki"]["suspended"] is False and s201["modes"]["anki"]["state"] == "new"
        and "suspended" not in s201,
        "API compact card 201: suspended in Writing only, schedule kept, Anki untouched",
        s201["modes"],
    )
    full_susp = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[201]
    check(
        full_susp["suspended"] is True and full_susp["leech"] is False and full_susp["state"] == "review"
        and full_susp["modes"]["writing"]["suspended"] is True,
        "full card payload mirrors Writing suspension/leech at top level",
        {k: full_susp.get(k) for k in ("state", "suspended", "leech")},
    )
    ov_s = api("/api/overview")["deck"]
    check(
        ov_s["modes"]["writing"] == mode_stats(new_count=296, learning_count=2, review_count=2, due_count=1, suspended_count=1)
        and ov_s["modes"]["anki"] == mode_stats(new_count=301)
        and (ov_s["new_count"], ov_s["learning_count"], ov_s["review_count"], ov_s["due_count"], ov_s["suspended_count"]) == (296, 2, 2, 1, 1),
        "overview while 201 is suspended: Writing 296 new / 2 learning / 2 review / 1 due / 1 suspended, Anki 301 new",
        ov_s["modes"],
    )
    decks_s = [d for d in api("/api/decks")["decks"] if d["id"] == 1][0]
    check(
        decks_s["modes"]["writing"]["suspended_count"] == 1 and decks_s["modes"]["writing"]["due_count"] == 1
        and decks_s["suspended_count"] == 1,
        "API decks list exposes the suspended count for deck 1",
        decks_s["modes"]["writing"],
    )
    sess_s = api("/api/session?deck_id=1")
    check(
        sess_s["queue"] == []
        and sess_s["limits"] == w_limits_at(review_available=1, hidden_review=1, hidden_total=297),
        "limited session after suspension hides 296 new + 1 due review (202); queue is empty",
        sess_s["limits"],
    )
    sess_si = api("/api/session?deck_id=1&ignore_limits=1")
    check(
        len(sess_si["queue"]) == 297 and sess_si["queue"][0]["id"] == deck1[202]["id"]
        and all(item["id"] != deck1[201]["id"] for item in sess_si["queue"])
        and sess_si["limits"] == w_limits_at(
            new_available=296, review_available=1, queue_new=296, queue_review=1,
            hidden_new=0, hidden_review=0, hidden_total=0, ignored=True,
        ),
        "ignore_limits session excludes suspended 201: 1 due review (202) + 296 new = 297 cards",
        {"len": len(sess_si["queue"]), "limits": sess_si["limits"]},
    )
    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    if norm(text(page, ".home-crumbs")) != "Writing":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-writing")
        page.keyboard.press("2")
        wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Writing"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 296 · к повторению 1 · отложено 1 · в процессе 4",
        "home Writing deck shows «· отложено 1» and reduces due/in-progress counts",
        text(page, "#home-deck-1 .home-option-desc"),
    )
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-anki")
    page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    check(
        norm(text(page, ".home-crumbs")) == "Anki/Quizlet"
        and norm(text(page, "#home-deck-1 .home-option-desc")) == "301 карточка · новых 301",
        "home Anki deck stays «301 карточка · новых 301» while card 201 is suspended only in Writing",
        text(page, "#home-deck-1 .home-option-desc"),
    )
    nav(page, "decks")
    wait_visible(page, '.deck-card[data-deck-id="1"]')
    deck_stats = page.evaluate(
        """() => Array.from(document.querySelectorAll('.deck-card[data-deck-id="1"] .deck-mode-stat')).map(e => e.textContent.replace(/\\s+/g, ' ').trim())"""
    )
    check(
        deck_stats == [
            "Writing: новых 296 · изучается 2 · повторение 2 · к повторению 1 · отложено 1",
            "Anki/Quizlet: новых 301 · изучается 0 · повторение 0 · к повторению 0",
        ],
        "Decks page card 1 shows «· отложено 1» for Writing only",
        deck_stats,
    )
    page.click('.deck-card[data-deck-id="1"] [data-deck-action="details"]')
    wait_visible(page, ".deck-modal")
    deck_facts = page.evaluate(
        """() => Object.fromEntries(Array.from(document.querySelectorAll('.deck-modal .facts > div')).map(d => [d.querySelector('.fact-label').textContent.trim(), d.querySelector('.fact-value').textContent.trim()]))"""
    )
    check(
        deck_facts.get("Карточек в колоде") == "301"
        and deck_facts.get("Writing") == "новых 296 · изучается 2 · в повторении 2 · к повторению 1 · отложено 1"
        and deck_facts.get("Anki/Quizlet") == "новых 301 · изучается 0 · в повторении 0 · к повторению 0",
        "deck details modal shows Writing facts with «· отложено 1» and unchanged Anki facts",
        deck_facts,
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    nav(page, "stats")
    page.wait_for_selector(".stats-page #stat-total", timeout=15000)
    stat_deck_counts = [norm(t) for t in page.locator('.stats-decks-table tbody tr[data-deck-id="1"] .stats-deck-counts').all_inner_texts()]
    check(
        stat_deck_counts == [
            "новые 296 · изучается 2 · повторение 2 · отложено 1",
            "новые 301 · изучается 0 · повторение 0",
        ],
        "Statistics deck row shows «· отложено 1» for Writing and none for Anki",
        stat_deck_counts,
    )
    dist_titles = page.eval_on_selector_all(
        '.stats-decks-table tbody tr[data-deck-id="1"] .stats-dist', "els => els.map(e => e.getAttribute('title'))"
    )
    check(
        dist_titles == ["новые 296, изучается 2, повторение 2, отложено 1", "новые 301, изучается 0, повторение 0"],
        "Statistics distribution tooltip names the suspended card",
        dist_titles,
    )
    nav(page, "cards")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    page.locator('#cards-tbody tr:nth-child(201) .status-cell[data-mode="writing"] button.status-toggle').click()
    toast_text(page, "Карточка возвращена в тренировку (Writing).")
    page.wait_for_function(
        """() => {
            const row = document.querySelector('#cards-tbody tr:nth-child(201)');
            if (!row) return false;
            const w = row.querySelector('.status-cell[data-mode="writing"]');
            return !!w && !w.querySelector('.badge-suspended') && w.querySelector('button.status-toggle').textContent.trim() === 'Отложить';
        }"""
    )
    c3_201 = card_cells(201)
    check(
        c3_201["writing"]["badges"] == ["Повторение"] and c3_201["writing"]["button"] == "Отложить"
        and c3_201["anki"]["badges"] == ["Новая"] and c3_201["anki"]["button"] == "Отложить",
        "«Вернуть» removes the Writing «Отложена» badge and restores «Отложить»",
        c3_201,
    )
    ov_r = api("/api/overview")["deck"]
    check(
        ov_r["modes"]["writing"] == mode_stats(new_count=296, learning_count=2, review_count=3, due_count=2)
        and ov_r["suspended_count"] == 0 and ov_r["modes"]["anki"] == mode_stats(new_count=301),
        "overview after «Вернуть»: Writing 296 new / 2 learning / 3 review / 2 due, no suspended",
        ov_r["modes"],
    )
    sess_r = api("/api/session?deck_id=1&ignore_limits=1")
    check(
        len(sess_r["queue"]) == 298 and sess_r["limits"] == cont_limits
        and [(i["kind"], i["id"]) for i in sess_r["queue"][:2]] == [("review", deck1[202]["id"]), ("review", deck1[201]["id"])],
        "returned card 201 is back in the Writing queue (298 cards with ignore_limits)",
        {"len": len(sess_r["queue"]), "first": [(i["kind"], i["id"]) for i in sess_r["queue"][:2]]},
    )
    # --- Leech: lapses reach the new threshold 2 on Again, the card is auto-suspended; Z restores it.
    leech_settings = settings_with(
        theme="blue", font="georgia", hotkey_again="a", hotkey_good="d", hotkey_word="g", hotkey_sentence="y",
        card_order="reverse", example_rate=0.5, new_limit=2, review_limit=1, leech_threshold=2,
    )
    res = api("/api/settings", "PUT", {"leech_threshold": 2})
    check(res == leech_settings, "leech threshold set to 2 through the API", res)
    now_ms = int(time.time() * 1000)
    # Card 201 is due in review with lapses == threshold: already «Трудная», not suspended yet.
    set_progress(
        deck1[201]["id"], "writing",
        state="review", due_at=0, interval_days=10, ease=2.5, reps=3, lapses=2,
        remaining_steps=0, last_review_at=now_ms - 20 * 86400 * 1000, last_rating="good", suspended=0,
    )
    c201_leech = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[201]
    check(
        c201_leech["modes"]["writing"]["leech"] is True and c201_leech["modes"]["writing"]["suspended"] is False
        and c201_leech["modes"]["writing"]["lapses"] == 2 and c201_leech["modes"]["writing"]["state"] == "review"
        and c201_leech["modes"]["anki"]["leech"] is False and c201_leech["modes"]["anki"]["suspended"] is False,
        "card 201 has lapses = threshold 2: «Трудная» in Writing, not suspended yet; Anki untouched",
        c201_leech["modes"],
    )

    nav(page, "home")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    if norm(text(page, ".home-crumbs")) != "Writing":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-writing")
        page.keyboard.press("2")
        wait_visible(page, "#home-deck-1")
    check(norm(text(page, ".home-crumbs")) == "Writing", "home on the Writing deck step for the leech run", text(page, ".home-crumbs"))
    page.keyboard.press("1")
    wait_visible(page, ".summary")
    check(
        text(page, ".summary h1") == "На сегодня всё"
        and text(page, "#sum-limit-note") == limit_note
        and page.locator("#sum-continue").count() == 1 and text(page, "#sum-continue") == "Продолжить сверх лимита"
        and page.locator("#sum-undo").count() == 0,
        "an exhausted limit opens directly on «На сегодня всё» without an undo button",
        (text(page, ".summary h1"), text(page, "#sum-limit-note")),
    )
    check(
        api("/api/session?deck_id=1")["queue"] == [] and api("/api/session?deck_id=1")["limits"] == w_limits_at(),
        "API: the limited Writing queue is empty with 296 new + 2 reviews hidden",
    )
    page.click("#sum-continue")
    wait_exact(page, ".prompt-text", deck1[202]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 298", "«Продолжить сверх лимита» starts the 298-card session", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("d")
    wait_exact(page, ".prompt-text", deck1[201]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 297", "after Good on review card 202, card 201 is next (297 left)", text(page, ".train-count"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("a")
    toast_text(page, "Трудная карточка отложена — вернуть её можно в разделе «Карточки».")
    wait_exact(page, ".prompt-text", deck1[299]["ru"])
    check(
        norm(text(page, ".train-count")) == "Осталось: 296" and page.locator("#answer-panel").count() == 0,
        "Again on the difficult card suspends it without requeue: the session moves on to card 299 (296 left)",
        text(page, ".train-count"),
    )
    c201_auto = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[201]
    w201, a201 = c201_auto["modes"]["writing"], c201_auto["modes"]["anki"]
    check(
        w201["state"] == "relearning" and w201["lapses"] == 3 and w201["reps"] == 4
        and w201["suspended"] is True and w201["leech"] is True and w201["remaining_steps"] == 1
        and w201["due_at"] > now_ms
        and a201["state"] == "new" and a201["suspended"] is False and a201["leech"] is False and a201["lapses"] == 0
        and c201_auto["suspended"] is True and c201_auto["leech"] is True and c201_auto["state"] == "relearning",
        "auto-suspended card 201: Writing relearning with 3 lapses, suspended + leech; Anki still new",
        {"writing": w201, "anki": a201},
    )
    last_rev = db_query(
        "SELECT r.rating, r.was_new, r.prev_progress, p.suspended, p.lapses FROM reviews r "
        "JOIN cards c ON c.id = r.card_id JOIN progress p ON p.card_id = c.id AND p.mode = r.mode "
        "WHERE c.idx = 201 AND r.mode = 'writing' ORDER BY r.id DESC LIMIT 1"
    )[0]
    prev = json.loads(last_rev["prev_progress"])
    check(
        last_rev["rating"] == "again" and last_rev["was_new"] == 0 and last_rev["suspended"] == 1 and last_rev["lapses"] == 3
        and prev["state"] == "review" and prev["lapses"] == 2 and prev["suspended"] == 0 and prev["due_at"] == 0,
        "DB: Again snapshot kept state review / lapses 2 / suspended 0; progress is now suspended with 3 lapses",
        {"prev": prev, "suspended": last_rev["suspended"], "lapses": last_rev["lapses"]},
    )
    ov_auto = api("/api/overview")["deck"]
    check(
        ov_auto["modes"]["writing"] == mode_stats(new_count=296, learning_count=2, review_count=2, due_count=0, suspended_count=1)
        and ov_auto["suspended_count"] == 1 and ov_auto["due_count"] == 0,
        "overview: auto-suspended card 201 is excluded from due/learning counts, suspended_count = 1",
        ov_auto["modes"]["writing"],
    )
    nav(page, "cards")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    c4_201 = card_cells(201)
    check(
        c4_201["writing"]["badges"] == ["Изучается", "Отложена", "Трудная"]
        and c4_201["writing"]["classes"] == ["badge badge-learning", "badge badge-suspended", "badge badge-leech"]
        and c4_201["writing"]["button"] == "Вернуть"
        and c4_201["writing"]["title"] == "Вернуть карточку в тренировку (Writing)"
        and c4_201["anki"]["badges"] == ["Новая"] and c4_201["anki"]["button"] == "Отложить",
        "Cards: auto-suspended 201 shows «Изучается», «Отложена», «Трудная» and «Вернуть» in Writing only",
        c4_201,
    )
    check(
        page.locator('#cards-tbody .badge-suspended').count() == 1
        and page.locator('#cards-tbody .badge-leech').count() == 1
        and page.locator('#cards-tbody tr:nth-child(201) .status-cell[data-mode="writing"] .badge-suspended').count() == 1
        and page.locator('#cards-tbody tr:nth-child(201) .status-cell[data-mode="writing"] .badge-leech').count() == 1,
        "exactly one suspended and one leech badge in the table, both on card 201 Writing",
    )
    nav(page, "train")
    wait_exact(page, ".prompt-text", deck1[299]["ru"])
    check(norm(text(page, ".train-count")) == "Осталось: 296", "returning to the train tab restores the running session on card 299", text(page, ".train-count"))
    # The restored Writing card auto-focuses its pinyin field; move focus out so
    # Ctrl+Z is the rating-undo shortcut (plain Z is stroke undo).
    page.locator(".prompt-text").click()
    page.keyboard.press("Control+z")
    wait_exact(page, ".prompt-text", deck1[201]["ru"])
    wait_visible(page, "#answer-panel")
    check(
        norm(text(page, ".train-count")) == "Осталось: 297"
        and text(page, ".answer-hanzi") == deck1[201]["hanzi"]
        and text(page, ".answer-pinyin") == deck1[201]["pinyin"],
        "Ctrl+Z undoes the auto-suspending rating: card 201 is back with its revealed answer (297 left)",
        (text(page, ".prompt-text"), text(page, ".train-count")),
    )
    c201_undone = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[201]
    w201u = c201_undone["modes"]["writing"]
    check(
        w201u["state"] == "review" and w201u["lapses"] == 2 and w201u["reps"] == 3 and w201u["leech"] is True
        and w201u["suspended"] is False and w201u["due_at"] == 0
        and c201_undone["suspended"] is False and c201_undone["leech"] is True and c201_undone["state"] == "review"
        and c201_undone["modes"]["anki"]["suspended"] is False,
        "after undo card 201 is due review with 2 lapses: «Трудная» stays, suspension is cleared",
        w201u,
    )
    check(
        db_query("SELECT r.id FROM reviews r JOIN cards c ON c.id = r.card_id WHERE c.idx = 201 AND r.mode = 'writing'") == [],
        "undo deleted the leech review row of card 201",
    )
    sess_undo_leech = api("/api/session?deck_id=1&ignore_limits=1")
    check(
        len(sess_undo_leech["queue"]) == 297 and sess_undo_leech["queue"][0]["id"] == deck1[201]["id"]
        and sess_undo_leech["limits"] == w_limits_at(
            new_done=2, review_done=2, new_available=296, review_available=1, queue_new=296, queue_review=1,
            hidden_new=0, hidden_review=0, hidden_total=0, ignored=True,
        ),
        "after undo the ignore-limits queue has 297 cards with 201 first (1 due review + 296 new)",
        {"len": len(sess_undo_leech["queue"]), "first": sess_undo_leech["queue"][0], "limits": sess_undo_leech["limits"]},
    )
    nav(page, "cards")
    page.wait_for_function("() => document.querySelectorAll('#cards-tbody tr').length === 301")
    c5_201 = card_cells(201)
    check(
        c5_201["writing"]["badges"] == ["Повторение", "Трудная"]
        and c5_201["writing"]["classes"] == ["badge badge-review", "badge badge-leech"]
        and c5_201["writing"]["button"] == "Отложить"
        and c5_201["writing"]["title"] == "Отложить карточку и не показывать в тренировке (Writing)"
        and c5_201["anki"]["badges"] == ["Новая"],
        "after undo the Writing cell shows «Повторение» + «Трудная» (no «Отложена») and «Отложить»",
        c5_201,
    )
    check(
        page.locator('#cards-tbody .badge-suspended').count() == 0
        and page.locator('#cards-tbody .badge-leech').count() == 1,
        "no suspended badges remain and the leech badge stays on card 201 Writing",
    )

    # --- Restore unlimited defaults (0/0/8) through the settings form so nothing is left limited.
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(
        page.locator("#set-new-limit").input_value() == "2"
        and page.locator("#set-review-limit").input_value() == "1"
        and page.locator("#set-leech-threshold").input_value() == "2",
        "settings form reloads the saved limits 2 / 1 and leech threshold 2",
        (
            page.locator("#set-new-limit").input_value(),
            page.locator("#set-review-limit").input_value(),
            page.locator("#set-leech-threshold").input_value(),
        ),
    )
    page.fill("#set-new-limit", "0")
    page.fill("#set-review-limit", "0")
    page.fill("#set-leech-threshold", "8")
    check(
        wait_settings(base_blue) == base_blue
        and page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8",
        "limits auto-saved back to 0/0 and threshold 8 through the settings form (other settings kept)",
        api("/api/settings"),
    )
    unlim = api("/api/session?deck_id=1")
    check(
        len(unlim["queue"]) == 297 and unlim["queue"][0]["id"] == deck1[201]["id"]
        and unlim["limits"] == w_limits_at(
            new_limit=0, review_limit=0, new_done=2, review_done=2, new_remaining=None, review_remaining=None,
            new_available=296, review_available=1, queue_new=296, queue_review=1,
            hidden_new=0, hidden_review=0, hidden_total=0, ignored=False,
        ),
        "with limits back at 0 the Writing session includes all 297 available cards (1 due review + 296 new)",
        unlim["limits"],
    )
    unlim_a = api("/api/session?deck_id=1&type=anki")
    check(
        len(unlim_a["queue"]) == 301 and all(i["kind"] == "new" for i in unlim_a["queue"]),
        "with limits back at 0 the Anki queue is all 301 new cards",
        unlim_a["limits"],
    )

    # --------------------------------------- 11d. backups and CSV export
    log("[11d] Data: full backups (DB + media + manifest), restore with auto backup and CSV export")
    snap_settings = api("/api/settings")
    snap_overview = api("/api/overview")
    snap_cards = api("/api/cards?deck_id=1&compact=1")["cards"]
    snap_reviews = db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"]
    check(
        snap_settings == base_blue and len(snap_cards) == 301
        and any(c["idx"] == 301 for c in snap_cards),
        "11d setup: deck 1 has 301 cards and the saved settings are base_blue",
        {"settings": snap_settings, "cards": len(snap_cards)},
    )
    total_cards_now = BUNDLED_TOTAL + 1
    expected_counts = {
        title: (count + 1 if deck_id == 1 else count)
        for deck_id, _slug, title, count in BUNDLED_DECKS
    }

    nav(page, "settings")
    wait_visible(page, "#settings-form")
    wait_visible(page, "#backup-panel")
    wait_visible(page, "#export-panel")
    check(
        text(page, "#backup-panel h2") == "Резервные копии базы и медиа"
        and text(page, "#export-panel h2") == "Экспорт карточек в CSV"
        and page.locator("#backup-list .data-row").count() == 0
        and page.locator("#export-list .data-row").count() == 0
        and page.locator("#backup-empty").is_visible()
        and page.locator("#export-empty").is_visible(),
        "settings page shows Data panels with empty backup and export lists",
    )
    backup_dir_text = norm(text(page, "#backup-dir"))
    export_dir_text = norm(text(page, "#export-dir"))
    check(
        str(BACKUP_DIR) in backup_dir_text and str(EXPORT_DIR) in export_dir_text,
        "Data panels name the backup and export folders next to the test database",
        (backup_dir_text, export_dir_text),
    )

    # --- Create a backup archive and inspect its manifest and SQLite database.
    page.click("#backup-create")
    wait_visible(page, "#backup-message")
    page.locator("#backup-list .data-row").first.wait_for(state="visible")
    toast_text(page, "Резервная копия создана.")
    check(
        page.locator("#backup-create").is_enabled()
        and text(page, "#backup-create") == "Создать резервную копию",
        "backup create button is re-enabled after saving",
    )
    backups_state = api("/api/backups")
    check(
        backups_state["dir"] == str(BACKUP_DIR) and len(backups_state["backups"]) == 1,
        "GET /api/backups lists one new backup in data/tmp/backups",
        backups_state,
    )
    backup_entry = backups_state["backups"][0]
    backup_name = backup_entry["name"]
    backup_path = BACKUP_DIR / backup_name
    check(
        re.fullmatch(r"kai-backup-\d{8}-\d{6}\.zip", backup_name) is not None
        and backup_entry.get("kind") == "archive"
        and backup_path.is_file() and backup_entry["size"] == backup_path.stat().st_size
        and backup_entry["size"] > 100_000,
        "backup has the kai-backup-YYYYMMDD-HHMMSS.zip name and a real archive on disk",
        backup_entry,
    )
    check(
        sorted(p.name for p in BACKUP_DIR.iterdir()) == [backup_name],
        "backup folder contains only the new .zip archive (no -wal/-shm sidecars)",
        sorted(p.name for p in BACKUP_DIR.iterdir()),
    )
    with zipfile.ZipFile(backup_path) as bzip:
        zip_names = sorted(bzip.namelist())
        zip_test = bzip.testzip()
        b_manifest = json.loads(bzip.read("manifest.json").decode("utf-8"))
        b_db_bytes = bzip.read("app.db")
    check(
        zip_names == ["app.db", "manifest.json"] and zip_test is None
        and b_manifest.get("format") == "kai-backup" and b_manifest.get("version") == 1
        and b_manifest.get("app_version") == "1.4.3"
        and str(b_manifest.get("created_at", "")).endswith("Z")
        and b_manifest.get("database") == {
            "path": "app.db", "size": len(b_db_bytes),
            "sha256": hashlib.sha256(b_db_bytes).hexdigest(),
        }
        and b_manifest.get("media") == {"count": 0, "size": 0, "files": []},
        "backup archive holds manifest.json with SHA-256 and an intact app.db",
        b_manifest,
    )
    BACKUP_CHECK_DB.write_bytes(b_db_bytes)
    bconn = sqlite_ro(BACKUP_CHECK_DB)
    try:
        b_integrity = bconn.execute("PRAGMA integrity_check").fetchone()[0]
        b_journal = bconn.execute("PRAGMA journal_mode").fetchone()[0]
        b_cards = bconn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        b_decks = bconn.execute("SELECT COUNT(*) FROM decks").fetchone()[0]
        b_custom = bconn.execute("SELECT ru FROM cards WHERE deck_id = 1 AND idx = 301").fetchone()
        b_settings = {r["key"]: r["value"] for r in bconn.execute("SELECT key, value FROM settings")}
        b_custom_ru = b_custom["ru"] if b_custom else None
    finally:
        bconn.close()
        BACKUP_CHECK_DB.unlink(missing_ok=True)
    check(
        b_integrity == "ok" and b_journal == "delete" and b_cards == total_cards_now
        and b_decks == BUNDLED_COUNT and b_custom_ru == "слово без записи",
        "backup is an intact standalone SQLite copy with all decks, cards and the custom card 301",
        (b_integrity, b_journal, b_cards, b_decks, b_custom_ru),
    )
    check(
        b_settings.get("theme") == "blue" and b_settings.get("font") == "georgia"
        and b_settings.get("hotkey_again") == "a" and b_settings.get("hotkey_good") == "d"
        and b_settings.get("hotkey_word") == "g" and b_settings.get("hotkey_sentence") == "y"
        and b_settings.get("card_order") == "reverse"
        and abs(float(b_settings.get("example_rate", "0")) - 0.5) < 1e-6
        and b_settings.get("new_limit") == "0" and b_settings.get("review_limit") == "0"
        and b_settings.get("leech_threshold") == "8",
        "backup stores current settings: blue, Georgia, A/D, G/Y, reverse, 0.5, limits 0/0, threshold 8",
        b_settings,
    )
    row_text = norm(text(page, "#backup-list .data-row"))
    backup_msg = norm(text(page, "#backup-message"))
    download_href = page.locator("#backup-list .data-download").first.get_attribute("href")
    download_attr = page.locator("#backup-list .data-download").first.get_attribute("download")
    action_texts = [norm(t) for t in page.locator("#backup-list .data-row-actions > *").all_inner_texts()]
    check(
        f"Резервная копия создана: {backup_name}" in backup_msg
        and backup_name in row_text and "база и медиа (.zip)" in row_text and "МБ" in row_text
        and download_href == f"/api/backups/{backup_name}/download" and download_attr == backup_name
        and action_texts == ["Скачать", "Восстановить", "Удалить"]
        and page.locator("#backup-empty").is_hidden(),
        "backup panel shows name, kind/size/date, download link, all three actions and the created message",
        (backup_msg, row_text, download_href, action_texts),
    )
    dl_status, dl_bytes, dl_ct, dl_disp = http_download(f"/api/backups/{backup_name}/download")
    check(
        dl_status == 200 and dl_bytes == backup_path.read_bytes()
        and "application/octet-stream" in dl_ct
        and "attachment" in dl_disp and backup_name in dl_disp,
        "backup download returns the exact .zip file as an attachment",
        (dl_status, len(dl_bytes), dl_ct, dl_disp),
    )
    check(
        api_error("/api/backups/app.db/download")[0] == 404
        and api_error("/api/backups/kai-backup-20260101-000000.zip/restore", "POST")[0] == 404
        and api_error("/api/backups/kai-backup-20260101-000000.db/restore", "POST")[0] == 404
        and api_error("/api/backups/app.db", "DELETE")[0] == 404,
        "backup API rejects foreign names and missing backups with 404",
    )

    # --- Change settings and add a temporary card after the backup.
    changed_settings = settings_with(
        theme="teal", font="tahoma", hotkey_again="k", hotkey_good="l", hotkey_word="g", hotkey_sentence="y",
        card_order="random", example_rate=1, new_limit=5, review_limit=7, leech_threshold=3,
    )
    check(
        api("/api/settings", "PUT", dict(changed_settings)) == changed_settings,
        "settings changed after the backup: teal, Tahoma, K/L, G/Y, random, 1x, limits 5/7, threshold 3",
    )
    temp_ru = "временная карточка до восстановления"
    temp_res = api("/api/cards", "POST", {"ru": temp_ru, "hanzi": "好", "pinyin": "hao3"})
    temp_idx = temp_res["card"]["idx"]
    cards_changed = api("/api/cards?deck_id=1&compact=1")["cards"]
    check(
        temp_idx == 302 and len(cards_changed) == 302
        and sum(1 for c in cards_changed if c["ru"] == temp_ru) == 1,
        "temporary card 302 is added after the backup",
        temp_idx,
    )

    # --- Cancel restore, then confirm it and wait for the page reload.
    page.locator(f'button[data-backup-restore="{backup_name}"]').click()
    wait_visible(page, ".modal.is-small[role='alertdialog']")
    restore_modal = norm(page.locator(".modal.is-small").inner_text())
    check(
        text(page, ".modal.is-small .modal-head h2") == "Восстановить базу и медиа из копии?"
        and backup_name in restore_modal
        and "заменят текущие карточки, прогресс, историю и настройки" in restore_modal
        and "Вместе с базой из архива восстановится аудио импортированных колод." in restore_modal
        and "Перед восстановлением текущие база и медиа автоматически сохранятся в новую резервную копию." in restore_modal,
        "restore modal names the copy, warns about replacement of DB and media, mentions the automatic backup",
        restore_modal,
    )
    page.locator(".modal.is-small .modal-actions [data-close-modal]").click()
    wait_modal_closed(page)
    check(
        api("/api/settings") == changed_settings
        and len(api("/api/cards?deck_id=1&compact=1")["cards"]) == 302
        and len(api("/api/backups")["backups"]) == 1,
        "cancelling the restore modal leaves the changed database untouched",
    )
    page.locator(f'button[data-backup-restore="{backup_name}"]').click()
    wait_visible(page, "#confirm-backup-restore")
    with page.expect_navigation(wait_until="domcontentloaded"):
        page.click("#confirm-backup-restore")
    wait_visible(page, "#settings-form")
    wait_visible(page, "#backup-message")
    page.locator("#backup-list .data-row").first.wait_for(state="visible")
    check(
        page.evaluate("() => location.hash") == "#/settings"
        and page.locator('.nav-item[data-view="settings"]').get_attribute("aria-current") == "page",
        "after restoring, the UI reloads and stays on the Settings tab",
    )
    backups_after = api("/api/backups")["backups"]
    auto_entry = next((b for b in backups_after if b["name"] != backup_name), None)
    auto_name = auto_entry["name"] if auto_entry else ""
    check(
        len(backups_after) == 2 and auto_entry is not None
        and re.fullmatch(r"kai-backup-\d{8}-\d{6}(?:-\d+)?\.zip", auto_name) is not None
        and auto_name != backup_name,
        "restore creates an automatic pre-restore backup archive beside the original copy",
        [b["name"] for b in backups_after],
    )
    restore_msg = norm(text(page, "#backup-message"))
    msg_class = page.locator("#backup-message").get_attribute("class") or ""
    row_names_ui = page.eval_on_selector_all(
        "#backup-list .data-row", "els => els.map(e => e.dataset.backup)"
    )
    check(
        f"База и медиа восстановлены из копии {backup_name}." in restore_msg
        and f"Перед восстановлением сохранена копия {auto_name}." in restore_msg
        and "is-ok" in msg_class
        and len(row_names_ui) == 2 and set(row_names_ui) == {backup_name, auto_name},
        "restored page shows a success message naming both copies and lists both backups",
        (restore_msg, row_names_ui),
    )
    check(
        api("/api/settings") == base_blue
        and page.locator("#set-font").input_value() == "georgia"
        and page.locator("#set-theme").input_value() == "blue"
        and page.locator("#set-order").input_value() == "reverse"
        and page.locator("#set-example-rate").input_value() == "0.5"
        and page.locator("#set-new-limit").input_value() == "0"
        and page.locator("#set-review-limit").input_value() == "0"
        and page.locator("#set-leech-threshold").input_value() == "8"
        and text(page, '[data-capture="hotkey_again"]') == "A"
        and text(page, '[data-capture="hotkey_good"]') == "D"
        and text(page, '[data-capture="hotkey_word"]') == "G"
        and text(page, '[data-capture="hotkey_sentence"]') == "Y",
        "restore rolls settings back in the API and the reloaded form (blue/Georgia/A-D-G-Y/reverse/0.5, 0/0, 8)",
        api("/api/settings"),
    )
    cards_restored = api("/api/cards?deck_id=1&compact=1")["cards"]
    check(
        len(cards_restored) == 301 and all(c["ru"] != temp_ru for c in cards_restored)
        and cards_restored == snap_cards,
        "restore removed temporary card 302 and returned deck 1 cards and progress to the backup snapshot",
    )

    # --- The automatic backup holds the database as it was right before restoring.
    auto_path = BACKUP_DIR / auto_name
    check(
        auto_path.is_file()
        and sorted(p.name for p in BACKUP_DIR.iterdir()) == sorted([backup_name, auto_name]),
        "backup folder holds both the original and the automatic copy, with no sidecars",
        sorted(p.name for p in BACKUP_DIR.iterdir()),
    )
    with zipfile.ZipFile(auto_path) as azip:
        a_manifest = json.loads(azip.read("manifest.json").decode("utf-8"))
        a_db_bytes = azip.read("app.db")
    check(
        a_manifest.get("format") == "kai-backup"
        and a_manifest.get("database", {}).get("sha256") == hashlib.sha256(a_db_bytes).hexdigest()
        and a_manifest.get("database", {}).get("size") == len(a_db_bytes),
        "automatic backup is a verified archive whose manifest matches its database",
        a_manifest.get("database"),
    )
    BACKUP_CHECK_DB.write_bytes(a_db_bytes)
    aconn = sqlite_ro(BACKUP_CHECK_DB)
    try:
        a_integrity = aconn.execute("PRAGMA integrity_check").fetchone()[0]
        a_journal = aconn.execute("PRAGMA journal_mode").fetchone()[0]
        a_cards = aconn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        a_temp = aconn.execute("SELECT ru FROM cards WHERE deck_id = 1 AND idx = 302").fetchone()
        a_settings = {r["key"]: r["value"] for r in aconn.execute("SELECT key, value FROM settings")}
        a_temp_ru = a_temp["ru"] if a_temp else None
    finally:
        aconn.close()
        BACKUP_CHECK_DB.unlink(missing_ok=True)
    check(
        a_integrity == "ok" and a_journal == "delete" and a_cards == total_cards_now + 1
        and a_temp_ru == temp_ru,
        "automatic backup is an intact standalone copy of the changed database with temporary card 302",
        (a_integrity, a_journal, a_cards, a_temp_ru),
    )
    check(
        a_settings.get("theme") == "teal" and a_settings.get("font") == "tahoma"
        and a_settings.get("hotkey_again") == "k" and a_settings.get("hotkey_good") == "l"
        and a_settings.get("hotkey_word") == "g" and a_settings.get("hotkey_sentence") == "y"
        and a_settings.get("card_order") == "random"
        and abs(float(a_settings.get("example_rate", "0")) - 1.0) < 1e-6
        and a_settings.get("new_limit") == "5" and a_settings.get("review_limit") == "7"
        and a_settings.get("leech_threshold") == "3",
        "automatic backup preserved pre-restore settings: teal, Tahoma, K/L, G/Y, random, 1x, 5/7, 3",
        a_settings,
    )

    # --- Corrupt backups (legacy .db and archive .zip) are rejected without
    # touching the live database.
    bad_backup = BACKUP_DIR / "kai-backup-20200101-000000.db"
    bad_backup.write_bytes(b"this is not a sqlite database")
    bad_zip = BACKUP_DIR / "kai-backup-20200102-000000.zip"
    bad_zip.write_bytes(b"this is not a zip archive")
    for corrupt in (bad_backup, bad_zip):
        bad_status, bad_payload = api_error(f"/api/backups/{corrupt.name}/restore", "POST")
        check(
            bad_status == 400 and "повреждена" in bad_payload.get("error", "")
            and api("/api/settings") == base_blue
            and len(api("/api/backups")["backups"]) == 4,
            f"restore API rejects corrupt backup {corrupt.suffix} with 400 and leaves the database unchanged",
            (bad_status, bad_payload),
        )
    for corrupt in (bad_backup, bad_zip):
        api(f"/api/backups/{corrupt.name}", "DELETE")
    check(
        not bad_backup.exists() and not bad_zip.exists()
        and len(api("/api/backups")["backups"]) == 2,
        "the corrupt probe backups were removed through the API",
    )

    # --- Delete backups through the confirmation modal (cancel, then confirm).
    page.locator(f'button[data-backup-delete="{backup_name}"]').click()
    wait_visible(page, "#confirm-backup-delete")
    delete_modal = norm(page.locator(".modal.is-small").inner_text())
    check(
        text(page, ".modal.is-small .modal-head h2") == "Удалить резервную копию?"
        and backup_name in delete_modal and "нельзя отменить" in delete_modal,
        "delete backup confirmation names the file and warns that deletion is permanent",
        delete_modal,
    )
    page.locator(".modal.is-small .modal-actions [data-close-modal]").click()
    wait_modal_closed(page)
    check(
        len(api("/api/backups")["backups"]) == 2 and backup_path.is_file()
        and page.locator("#backup-list .data-row").count() == 2,
        "cancelling backup deletion keeps both backups",
    )
    page.locator(f'button[data-backup-delete="{backup_name}"]').click()
    wait_visible(page, "#confirm-backup-delete")
    page.click("#confirm-backup-delete")
    wait_modal_closed(page)
    toast_text(page, "Резервная копия удалена.")
    page.wait_for_function(
        "(n) => document.querySelectorAll('#backup-list .data-row').length === 1"
        " && document.querySelector('#backup-message').textContent.includes(n)",
        arg=backup_name,
        timeout=10000,
    )
    check(
        not backup_path.exists()
        and [b["name"] for b in api("/api/backups")["backups"]] == [auto_name]
        and f"Резервная копия удалена: {backup_name}." in norm(text(page, "#backup-message"))
        and page.locator(f'button[data-backup-delete="{auto_name}"]').count() == 1,
        "deleting the original backup via its modal removes the file and leaves only the automatic copy",
    )
    page.locator(f'button[data-backup-delete="{auto_name}"]').click()
    wait_visible(page, "#confirm-backup-delete")
    page.click("#confirm-backup-delete")
    wait_modal_closed(page)
    page.wait_for_function(
        "() => document.querySelectorAll('#backup-list .data-row').length === 0"
        " && !document.querySelector('#backup-empty').hidden",
        timeout=10000,
    )
    check(
        not auto_path.exists() and api("/api/backups")["backups"] == []
        and page.locator("#backup-empty").is_visible()
        and sorted(p.name for p in BACKUP_DIR.iterdir()) == []
        and f"Резервная копия удалена: {auto_name}." in norm(text(page, "#backup-message")),
        "deleting the automatic backup via its modal empties the backup list and the folder",
    )

    # --- Export one deck (HSK 1) to CSV and inspect the file.
    expected_export_opts = [{"v": "all", "t": f"Все колоды · {fmt_spaces(total_cards_now)}"}] + [
        {
            "v": str(deck_id),
            "t": f"{title} · {fmt_spaces(count + (1 if deck_id == 1 else 0))}",
        }
        for deck_id, _slug, title, count in BUNDLED_DECKS
    ]
    export_opts = page.eval_on_selector_all(
        "#export-deck option", "els => els.map(e => ({v: e.value, t: e.textContent.trim()}))"
    )
    check(
        export_opts == expected_export_opts and page.locator("#export-deck").input_value() == "all",
        "export deck selector starts with «Все колоды · 10 899» and lists all 7 decks with counts",
        export_opts,
    )
    page.select_option("#export-deck", "1")
    page.click("#export-csv")
    wait_visible(page, "#export-message")
    page.wait_for_function(
        "() => document.querySelectorAll('#export-list .data-row').length === 1"
        " && document.querySelector('#export-message').textContent.includes('kai-cards-deck-1-')",
        timeout=10000,
    )
    toast_text(page, "Экспорт CSV сохранён.")
    exports_state = api("/api/exports")
    check(
        exports_state["dir"] == str(EXPORT_DIR) and len(exports_state["exports"]) == 1
        and page.locator("#export-csv").is_enabled()
        and text(page, "#export-csv") == "Экспортировать в CSV",
        "export button re-enables and GET /api/exports lists the saved deck-1 CSV",
        exports_state,
    )
    exp_entry = exports_state["exports"][0]
    exp_name = exp_entry["name"]
    exp_path = EXPORT_DIR / exp_name
    check(
        re.fullmatch(r"kai-cards-deck-1-\d{8}-\d{6}\.csv", exp_name) is not None
        and exp_path.is_file() and exp_entry["size"] == exp_path.stat().st_size
        and sorted(p.name for p in EXPORT_DIR.iterdir()) == [exp_name],
        "deck CSV is saved as kai-cards-deck-1-YYYYMMDD-HHMMSS.csv in data/tmp/exports",
        exp_entry,
    )
    exp_msg = norm(text(page, "#export-message"))
    exp_row_text = norm(text(page, "#export-list .data-row"))
    exp_dl_href = page.locator("#export-list .data-download").first.get_attribute("href")
    exp_dl_attr = page.locator("#export-list .data-download").first.get_attribute("download")
    exp_actions = [norm(t) for t in page.locator("#export-list .data-row-actions > *").all_inner_texts()]
    check(
        exp_name in exp_msg and "строк: 301" in exp_msg and ("КБ" in exp_msg or "МБ" in exp_msg)
        and exp_name in exp_row_text and ("КБ" in exp_row_text or "МБ" in exp_row_text)
        and exp_dl_href == f"/api/exports/{exp_name}/download" and exp_dl_attr == exp_name
        and exp_actions == ["Скачать", "Удалить"]
        and page.locator("#export-empty").is_hidden(),
        "export panel shows name, row count, size, date, Download/Delete actions and the saved message",
        (exp_msg, exp_row_text, exp_dl_href, exp_actions),
    )
    exp_bytes = exp_path.read_bytes()
    exp_rows = parse_cards_csv(exp_bytes)
    check(
        exp_bytes.startswith(b"\xef\xbb\xbf")
        and exp_rows[0] == CSV_HEADERS and len(exp_rows) == 302
        and all(len(r) == 24 for r in exp_rows),
        "saved deck CSV has a UTF-8 BOM, the 24-column header and 301 card rows",
        (len(exp_rows), len(exp_rows[0]) if exp_rows else 0),
    )
    row_first = exp_rows[1]
    row_201 = next((r for r in exp_rows[1:] if r[1] == "201"), None)
    row_last = exp_rows[-1]
    check(
        row_first[:5] == ["HSK 1 · HSKStory", "1", "один (число 1)", "一", "yī"]
        and row_last[:4] == ["HSK 1 · HSKStory", "301", "слово без записи", "好"]
        and row_201 is not None
        and row_201[8:10] == ["Повторение", ""]
        and row_201[13:17] == ["2", "нет", "нет", "Новая"]
        and row_201[17] == "" and row_201[23] == "нет",
        "CSV rows carry deck, word, hanzi, pinyin and both modes (card 201: review, 2 lapses, below threshold 8)",
        (row_first[:5], row_201[8:24] if row_201 else None, row_last[:4]),
    )
    csv_status, csv_bytes, csv_ct, csv_disp = http_download("/api/export/cards.csv?deck_id=1")
    check(
        csv_status == 200 and csv_bytes == exp_bytes
        and "text/csv" in csv_ct.lower()
        and "attachment" in csv_disp
        and re.search(r"kai-cards-deck-1-\d{8}-\d{6}\.csv", csv_disp) is not None,
        "GET /api/export/cards.csv?deck_id=1 streams the same BOM CSV as an attachment",
        (csv_status, csv_ct, csv_disp, len(csv_bytes)),
    )
    dl_status, exp_dl_bytes, dl_ct, exp_disp = http_download(f"/api/exports/{exp_name}/download")
    check(
        dl_status == 200 and exp_dl_bytes == exp_bytes
        and "text/csv" in dl_ct.lower()
        and "attachment" in exp_disp and exp_name in exp_disp,
        "stored deck CSV downloads as an attachment and matches the file on disk",
        (dl_status, len(exp_dl_bytes), dl_ct, exp_disp),
    )

    # --- Delete the deck export via the confirmation modal (cancel, then confirm).
    page.locator(f'button[data-export-delete="{exp_name}"]').click()
    wait_visible(page, "#confirm-export-delete")
    export_modal = norm(page.locator(".modal.is-small").inner_text())
    check(
        text(page, ".modal.is-small .modal-head h2") == "Удалить файл экспорта?"
        and exp_name in export_modal and "нельзя отменить" in export_modal,
        "delete export confirmation names the CSV file and warns that deletion is permanent",
        export_modal,
    )
    page.locator(".modal.is-small .modal-actions [data-close-modal]").click()
    wait_modal_closed(page)
    check(
        exp_path.is_file() and len(api("/api/exports")["exports"]) == 1
        and page.locator("#export-list .data-row").count() == 1,
        "cancelling export deletion keeps the file",
    )
    page.locator(f'button[data-export-delete="{exp_name}"]').click()
    wait_visible(page, "#confirm-export-delete")
    page.click("#confirm-export-delete")
    wait_modal_closed(page)
    toast_text(page, "Файл экспорта удалён.")
    page.wait_for_function(
        "() => document.querySelectorAll('#export-list .data-row').length === 0"
        " && !document.querySelector('#export-empty').hidden",
        timeout=10000,
    )
    check(
        not exp_path.exists() and api("/api/exports")["exports"] == []
        and sorted(p.name for p in EXPORT_DIR.iterdir()) == []
        and page.locator("#export-empty").is_visible()
        and f"Файл экспорта удалён: {exp_name}." in norm(text(page, "#export-message")),
        "deleting the deck CSV via its modal removes the file and empties the exports list",
    )

    # --- Export all decks and compare with the live streaming endpoint.
    page.select_option("#export-deck", "all")
    page.click("#export-csv")
    page.wait_for_function(
        "() => document.querySelectorAll('#export-list .data-row').length === 1"
        " && document.querySelector('#export-message').textContent.includes('kai-cards-all-')",
        timeout=10000,
    )
    wait_visible(page, "#export-message")
    all_exports = api("/api/exports")
    check(
        all_exports["dir"] == str(EXPORT_DIR) and len(all_exports["exports"]) == 1
        and page.locator("#export-csv").is_enabled(),
        "exporting all decks adds one saved CSV to the exports list",
        all_exports,
    )
    all_entry = all_exports["exports"][0]
    all_name = all_entry["name"]
    all_path = EXPORT_DIR / all_name
    check(
        re.fullmatch(r"kai-cards-all-\d{8}-\d{6}\.csv", all_name) is not None
        and all_path.is_file() and all_entry["size"] == all_path.stat().st_size
        and sorted(p.name for p in EXPORT_DIR.iterdir()) == [all_name]
        and all_name in norm(text(page, "#export-list .data-row")),
        "exporting all decks saves kai-cards-all-YYYYMMDD-HHMMSS.csv in data/tmp/exports",
        all_entry,
    )
    all_msg = norm(text(page, "#export-message"))
    check(
        all_name in all_msg and f"строк: {fmt_spaces(total_cards_now)}" in all_msg
        and ("КБ" in all_msg or "МБ" in all_msg),
        "all-decks export message shows the file name, 10 899 rows and size",
        all_msg,
    )
    all_bytes = all_path.read_bytes()
    all_rows = parse_cards_csv(all_bytes)
    all_data = all_rows[1:]
    all_counts = {}
    for row in all_data:
        all_counts[row[0]] = all_counts.get(row[0], 0) + 1
    check(
        all_bytes.startswith(b"\xef\xbb\xbf") and all_rows[0] == CSV_HEADERS
        and len(all_rows) == total_cards_now + 1 and all(len(r) == 24 for r in all_rows)
        and all_counts == expected_counts,
        "all-decks CSV contains 10 899 cards across all 7 decks with 24 columns",
        (len(all_rows), all_counts),
    )
    check(
        all_data[0][:3] == ["HSK 1 · HSKStory", "1", "один (число 1)"]
        and all_data[300][:3] == ["HSK 1 · HSKStory", "301", "слово без записи"]
        and all_data[301][:3] == ["HSK 2 · HSKStory", "1", "момент"]
        and all_data[-1][:3] == ["HSK 7–9 · HSKStory", "5562", "черепаха"],
        "all-decks CSV follows deck order and /api/cards ordering, with custom card 301 before HSK 2",
        (all_data[0][:3], all_data[300][:3], all_data[301][:3], all_data[-1][:3]),
    )
    csv_status, csv_all, csv_ct, csv_disp = http_download("/api/export/cards.csv")
    check(
        csv_status == 200 and csv_all == all_bytes
        and "text/csv" in csv_ct.lower() and "attachment" in csv_disp
        and re.search(r"kai-cards-all-\d{8}-\d{6}\.csv", csv_disp) is not None,
        "GET /api/export/cards.csv without deck_id streams the same all-decks CSV",
        (csv_status, csv_ct, csv_disp, len(csv_all)),
    )
    dl_status, all_dl_bytes, dl_ct, all_disp = http_download(f"/api/exports/{all_name}/download")
    check(
        dl_status == 200 and all_dl_bytes == all_bytes
        and "text/csv" in dl_ct.lower()
        and "attachment" in all_disp and all_name in all_disp,
        "stored all-decks CSV downloads as an attachment and matches the file on disk",
        (dl_status, len(all_dl_bytes), dl_ct, all_disp),
    )
    check(
        api_error("/api/export/cards.csv?deck_id=999")[0] == 404
        and api_error("/api/exports/cards", "POST", {"deck_id": 999})[0] == 404
        and api_error("/api/exports/app.db/download")[0] == 404
        and api_error("/api/exports/app.db", "DELETE")[0] == 404,
        "export API returns 404 for an unknown deck and foreign file names",
    )
    page.locator(f'button[data-export-delete="{all_name}"]').click()
    wait_visible(page, "#confirm-export-delete")
    page.click("#confirm-export-delete")
    wait_modal_closed(page)
    page.wait_for_function(
        "() => document.querySelectorAll('#export-list .data-row').length === 0"
        " && !document.querySelector('#export-empty').hidden",
        timeout=10000,
    )
    check(
        not all_path.exists() and api("/api/exports")["exports"] == []
        and sorted(p.name for p in EXPORT_DIR.iterdir()) == []
        and page.locator("#export-empty").is_visible()
        and f"Файл экспорта удалён: {all_name}." in norm(text(page, "#export-message")),
        "deleting the all-decks CSV via its modal leaves the exports list empty and the folder clean",
    )

    # --- The data tests leave the database, progress and settings exactly as they were.
    check(
        page.locator("#backup-empty").is_visible() and page.locator("#export-empty").is_visible()
        and page.locator("#backup-panel").is_visible() and page.locator("#export-panel").is_visible(),
        "both Data panels are empty and visible after cleaning up backups and exports",
    )
    check(
        api("/api/settings") == snap_settings
        and api("/api/overview") == snap_overview
        and api("/api/cards?deck_id=1&compact=1")["cards"] == snap_cards
        and db_query("SELECT COUNT(*) AS n FROM reviews")[0]["n"] == snap_reviews
        and api("/api/backups")["backups"] == [] and api("/api/exports")["exports"] == [],
        "11d teardown: settings, overview, cards, progress and review history are unchanged after data tests",
    )

    # ------------- 11e. Anki learning steps: timed returns, wait screen, undo
    log("[11e] Anki steps: Again returns after 1 minute ahead of the queue; Good waits 10 minutes on the countdown screen; tab switch and undo keep steps")
    # Clean slate after the data tests: deck 1 all new in both modes, deck 2
    # Writing has a single available card (all other HSK 2 cards suspended), so
    # the regular queue drains after one rating and the wait screen is shown.
    api("/api/decks/1/reset", "POST", {"mode": "anki"})
    api("/api/decks/1/reset", "POST", {"mode": "writing"})
    api("/api/settings", "PUT", {"card_order": "forward"})
    api("/api/decks/2/reset", "POST", {"mode": "writing"})
    db_exec(
        "UPDATE progress SET suspended = 1 WHERE mode = 'writing' "
        "AND card_id IN (SELECT id FROM cards WHERE deck_id = 2 AND idx > 1)"
    )
    hsk2_first = api("/api/cards?deck_id=2")["cards"][0]
    q_learn_deck2 = api("/api/session?deck_id=2")
    check(
        [item["id"] for item in q_learn_deck2["queue"]] == [hsk2_first["id"]]
        and q_learn_deck2["limits"]["learning_available"] == 0
        and q_learn_deck2["limits"]["hidden_total"] == 0,
        "11e setup: HSK 2 Writing has one available card and no hidden limit cards",
        q_learn_deck2["limits"],
    )
    freeze_kai_clock(page)

    # --- Anki: Again schedules the 1-minute step; the card returns before the queue continues.
    nav(page, "home")
    wait_home(page)
    if page.locator("#home-type-anki").count():
        page.keyboard.press("1")
    elif norm(text(page, ".home-crumbs")) != "Anki/Quizlet":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-anki")
        page.keyboard.press("1")
    wait_visible(page, "#home-deck-1")
    page.keyboard.press("1")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", "一")
    check(
        norm(text(page, ".train-count")) == "Осталось: 301",
        "fresh Anki deck 1 session has 301 cards",
        text(page, ".train-count"),
    )
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    page.keyboard.press("a")
    wait_exact(page, ".flash-hanzi-front", "一下")
    c1_learn = {c["idx"]: c for c in api("/api/cards?deck_id=1")["cards"]}[1]["modes"]["anki"]
    check(
        norm(text(page, ".train-count")) == "Осталось: 301"
        and page.locator("#flash-back").count() == 0 and page.locator("#anki-answer-form").count() == 1
        and c1_learn["state"] == "learning" and c1_learn["remaining_steps"] == 2,
        "Again on Anki card 1 puts it on the 1-minute learning step and moves to card 2 (counter 301)",
        c1_learn,
    )
    advance_kai_clock(page, 61_000)
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    page.keyboard.press("d")
    wait_exact(page, ".flash-hanzi-front", "一")
    page.wait_for_function("() => !document.querySelector('#flash-back') && !!document.querySelector('#anki-answer-form')", timeout=5000)
    check(
        norm(text(page, ".train-count")) == "Осталось: 301",
        "61s later the Again card returns as the very next card ahead of card 3 (counter 301)",
        text(page, ".train-count"),
    )
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    page.keyboard.press("d")
    wait_exact(page, ".flash-hanzi-front", "一些")
    check(
        norm(text(page, ".train-count")) == "Осталось: 301",
        "Good on the returned card moves it to the 10-minute step and continues to card 3 (counter 301)",
        text(page, ".train-count"),
    )
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")

    # --- Writing HSK 2 with one card: Again -> 1:00 wait; Good on step 1 -> 10:00 wait.
    if page.locator("#home-type-writing").count():
        page.keyboard.press("2")
    elif norm(text(page, ".home-crumbs")) != "Writing":
        page.keyboard.press("Escape")
        wait_visible(page, "#home-type-writing")
        page.keyboard.press("2")
    wait_visible(page, "#home-deck-2")
    page.keyboard.press("2")
    wait_exact(page, ".prompt-text", hsk2_first["ru"])
    check(
        norm(text(page, ".train-count")) == "Осталось: 1" and page.locator(".type-badge.is-writing").count() == 1,
        "Writing deck 2 session with the single available card shows «Осталось: 1»",
        text(page, ".train-count"),
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("a")
    wait_visible(page, "#waiting")
    wait_screen = {
        "title": text(page, ".waiting-title"),
        "count": norm(text(page, ".train-count")),
        "clock": text(page, "#wait-countdown"),
        "text": norm(text(page, ".waiting-text")),
        "note": norm(text(page, ".waiting-note")),
        "undoEnabled": page.locator("#undo-rating").is_enabled(),
        "exit": page.locator("#exit-session").count(),
        "answer": page.locator("#answer-panel").count(),
    }
    check(
        wait_screen["title"] == "Следующая карточка скоро вернётся"
        and wait_screen["count"] == "Осталось: 1"
        and wait_screen["clock"] == "1:00"
        and "1:00" in wait_screen["text"] and "Ctrl+Z" in wait_screen["note"]
        and wait_screen["undoEnabled"] and wait_screen["exit"] == 1 and wait_screen["answer"] == 0,
        "Again on the only card opens the wait screen with a 1:00 countdown instead of the summary",
        wait_screen,
    )
    p_again = db_query(
        "SELECT state, remaining_steps, due_at FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    again_delta = p_again["due_at"] - int(time.time() * 1000)
    check(
        p_again["state"] == "learning" and p_again["remaining_steps"] == 2
        and 0 < again_delta <= 60 * 1000,
        "DB: Writing card is on the 1-minute learning step after Again",
        (p_again["state"], p_again["remaining_steps"], again_delta),
    )
    advance_kai_clock(page, 30_000)
    page.wait_for_function(
        "() => { const el = document.querySelector('#wait-countdown'); return !!el && el.textContent.trim() === '0:30'; }",
        timeout=5000,
    )
    check(
        text(page, "#wait-countdown") == "0:30" and page.locator("#waiting").count() == 1
        and norm(text(page, ".train-count")) == "Осталось: 1",
        "30s later the wait screen counts down 0:30 and still shows «Осталось: 1»",
        text(page, "#wait-countdown"),
    )
    advance_kai_clock(page, 31_000)
    wait_exact(page, ".prompt-text", hsk2_first["ru"], timeout=5000)
    page.wait_for_function("() => !document.querySelector('#waiting')", timeout=5000)
    check(
        page.locator("#answer-panel").count() == 0 and norm(text(page, ".train-count")) == "Осталось: 1",
        "at 61s the Again card returns automatically on its question side",
        text(page, ".train-count"),
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("d")
    wait_visible(page, "#waiting")
    check(
        text(page, "#wait-countdown") == "10:00" and norm(text(page, ".train-count")) == "Осталось: 1",
        "Good on the returned card opens the wait screen with the 10-minute step countdown",
        text(page, "#wait-countdown"),
    )
    p_step2 = db_query(
        "SELECT state, remaining_steps, due_at FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    step2_delta = p_step2["due_at"] - int(time.time() * 1000)
    check(
        p_step2["state"] == "learning" and p_step2["remaining_steps"] == 1
        and 8 * 60 * 1000 < step2_delta <= 10 * 60 * 1000,
        "DB: Good moves the card to the 10-minute learning step (remaining_steps 1)",
        (p_step2["state"], p_step2["remaining_steps"], step2_delta),
    )
    # Undo right on the wait screen: the Good step is removed, the card is back revealed.
    page.click("#undo-rating")
    wait_exact(page, ".prompt-text", hsk2_first["ru"])
    wait_visible(page, "#answer-panel")
    page.wait_for_function("() => !document.querySelector('#waiting')", timeout=5000)
    p_undo_wait = db_query(
        "SELECT state, remaining_steps FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    check(
        norm(text(page, ".train-count")) == "Осталось: 1"
        and page.locator("#waiting").count() == 0 and page.locator("#answer-panel").count() == 1
        and page.locator("#undo-rating").is_enabled()
        and p_undo_wait["state"] == "learning" and p_undo_wait["remaining_steps"] == 2,
        "undo on the wait screen restores the 1-minute step with the card revealed (counter 1)",
        p_undo_wait,
    )
    advance_kai_clock(page, 700_000)
    page.wait_for_timeout(450)
    check(
        page.locator("#waiting").count() == 0 and page.locator("#answer-panel").count() == 1
        and norm(text(page, ".prompt-text")) == hsk2_first["ru"] and norm(text(page, ".train-count")) == "Осталось: 1",
        "after undo the wait timer is stopped: +700s does not replace the revealed card or reopen the wait screen",
    )
    # Good again -> 10:00 wait; switching tabs keeps the countdown; it returns at zero.
    page.keyboard.press("d")
    wait_visible(page, "#waiting")
    check(
        text(page, "#wait-countdown") == "10:00",
        "Good after the wait-screen undo opens the 10:00 countdown again",
        text(page, "#wait-countdown"),
    )
    advance_kai_clock(page, 20_000)
    page.wait_for_function(
        "() => { const el = document.querySelector('#wait-countdown'); return !!el && el.textContent.trim() === '9:40'; }",
        timeout=5000,
    )
    nav(page, "cards")
    wait_visible(page, "#cards-deck")
    nav(page, "train")
    wait_visible(page, "#waiting")
    check(
        text(page, "#wait-countdown") == "9:40" and norm(text(page, ".train-count")) == "Осталось: 1"
        and text(page, ".waiting-title") == "Следующая карточка скоро вернётся",
        "switching tabs while waiting restores the same countdown (9:40) and counter",
        text(page, "#wait-countdown"),
    )
    advance_kai_clock(page, 581_000)
    wait_exact(page, ".prompt-text", hsk2_first["ru"], timeout=5000)
    page.wait_for_function("() => !document.querySelector('#waiting')", timeout=5000)
    check(
        page.locator("#answer-panel").count() == 0 and norm(text(page, ".train-count")) == "Осталось: 1",
        "the 10-minute step returns automatically once the countdown expires",
        text(page, ".train-count"),
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("d")
    wait_visible(page, ".summary")
    p_grad = db_query(
        "SELECT state, remaining_steps, interval_days, due_at FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    check(
        text(page, ".summary h1") == "Готово"
        and text(page, ".summary-type") == "Writing · HSK 2 · HSKStory"
        and page.locator("#waiting").count() == 0 and page.locator("#sum-undo").count() == 1
        and p_grad["state"] == "review" and p_grad["remaining_steps"] == 0 and p_grad["interval_days"] == 1.0,
        "Good on the 10-minute step graduates the card to review and shows the «Готово» summary",
        (text(page, ".summary h1"), p_grad),
    )
    page.click("#sum-undo")
    wait_exact(page, ".prompt-text", hsk2_first["ru"])
    wait_visible(page, "#answer-panel")
    p_undo_sum = db_query(
        "SELECT state, remaining_steps FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    page.wait_for_timeout(350)
    check(
        norm(text(page, ".train-count")) == "Осталось: 1" and page.locator("#waiting").count() == 0
        and page.locator("#answer-panel").count() == 1
        and p_undo_sum["state"] == "learning" and p_undo_sum["remaining_steps"] == 1,
        "undo on the summary returns the graduated card revealed on its 10-minute step (no wait screen)",
        p_undo_sum,
    )
    page.keyboard.press("d")
    wait_visible(page, ".summary")
    p_grad2 = db_query(
        "SELECT state, interval_days FROM progress WHERE mode = 'writing' AND card_id = ?",
        (hsk2_first["id"],),
    )[0]
    check(
        text(page, ".summary h1") == "Готово" and page.locator("#sum-undo").count() == 1
        and p_grad2["state"] == "review" and p_grad2["interval_days"] == 1.0,
        "Good after the summary undo graduates the card again and returns to the summary",
        p_grad2,
    )
    page.click("#sum-home")
    wait_home(page)

    # --------------------------------------------- 12. final error checks
    log("[12] Final checks: no page errors and no unexpected console errors")
    check(not state["page_errors"], "no uncaught page errors", state["page_errors"])
    unexpected = [entry for entry in state["console_errors"] if "Failed to load resource" not in entry]
    check(not unexpected, "no unexpected console errors", unexpected)
    leftover = sorted(p.name for p in DECKS_AUDIO_DIR.iterdir()) if DECKS_AUDIO_DIR.is_dir() else []
    check(leftover == [], "static/audio/decks has no leftover imported media", leftover)
    leftover_data = []
    for folder in (BACKUP_DIR, EXPORT_DIR):
        if folder.is_dir():
            leftover_data.extend(folder.name + "/" + p.name for p in folder.iterdir())
    check(leftover_data == [], "backups and exports folders have no leftover files", leftover_data)
    log(f"ALL BROWSER CHECKS PASSED ({CHECK_TOTAL} checks)")


# ----------------------------------------------------------------- focus mode
def focus_android(page, state):
    log("  focus[android] -> " + BASE)
    api("/api/settings", "PUT", {"card_order": "forward"})
    focus_start(page)
    platform_info = page.evaluate(
        """() => {
            const visibleKbds = Array.from(document.querySelectorAll('kbd')).filter((el) => {
                const cs = getComputedStyle(el);
                return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getBoundingClientRect().width > 0;
            });
            return {
                htmlPlatform: document.documentElement.dataset.platform,
                meta: (document.querySelector('meta[name="kai-platform"]') || {}).content || '',
                hdPlatform: window.HD.platform,
                hdAndroid: !!window.HD.isAndroid,
                visibleKbds: visibleKbds.length,
                homeOptionKeys: document.querySelectorAll('.home-option-key:not(.is-empty)').length,
                hotkeyAttrs: document.querySelectorAll('[data-home-hotkey]').length,
            };
        }"""
    )
    check(
        platform_info["htmlPlatform"] == "android" and platform_info["meta"] == "android"
        and platform_info["hdPlatform"] == "android" and platform_info["hdAndroid"]
        and platform_info["visibleKbds"] == 0 and platform_info["homeOptionKeys"] == 0
        and platform_info["hotkeyAttrs"] == 0,
        "focus[android]: Android platform is passed to the UI and hotkey badges/keycaps are hidden",
        platform_info,
    )

    # Android navigation: no top panel; a fixed bottom bar holds six icon-only
    # tabs (house, sword, card, deck stack, bar chart, gear) plus the help icon.
    def android_bar_metrics():
        return page.evaluate(
            """() => {
                const sidebar = document.querySelector('.sidebar');
                const r = sidebar.getBoundingClientRect();
                const items = Array.from(document.querySelectorAll('.nav-item'));
                const help = document.querySelector('#help-btn');
                const active = document.querySelector('.nav-item.is-active');
                const inactive = items.find(el => !el.classList.contains('is-active'));
                const labels = Array.from(document.querySelectorAll('.brand, .sidebar-status, .nav-item .nav-label, #help-btn .nav-label'));
                const views = {};
                for (const el of items) {
                    const b = el.getBoundingClientRect();
                    const svg = el.querySelector('svg');
                    const label = el.querySelector('.nav-label');
                    views[el.dataset.view] = {
                        title: el.title, aria: el.getAttribute('aria-label'),
                        label: label ? label.textContent.trim() : '',
                        left: b.left, top: b.top, width: b.width, height: b.height,
                        inBar: b.left >= r.left - 1 && b.right <= r.right + 1 && b.top >= r.top - 1 && b.bottom <= r.bottom + 1,
                        iconVisible: !!svg && getComputedStyle(svg).display !== 'none' && svg.getBoundingClientRect().width >= 18,
                        labelHidden: !!label && getComputedStyle(label).display === 'none',
                    };
                }
                const hr = help.getBoundingClientRect();
                const activeAfter = active ? getComputedStyle(active, '::after') : null;
                const toast = document.querySelector('#toast-stack');
                return {
                    platform: document.documentElement.dataset.platform,
                    position: getComputedStyle(sidebar).position,
                    top: r.top, bottom: r.bottom, left: r.left, right: r.right, width: r.width, height: r.height,
                    vw: window.innerWidth, vh: window.innerHeight,
                    hidden: labels.every(el => getComputedStyle(el).display === 'none'),
                    navDisplay: getComputedStyle(document.querySelector('.nav')).display,
                    footDisplay: getComputedStyle(document.querySelector('.sidebar-foot')).display,
                    order: items.map(el => el.dataset.view),
                    views,
                    sameRow: items.every(el => Math.abs(el.getBoundingClientRect().top - items[0].getBoundingClientRect().top) < 1.5),
                    activeView: active ? active.dataset.view : '',
                    activeBg: active ? getComputedStyle(active).backgroundColor : '',
                    inactiveBg: inactive ? getComputedStyle(inactive).backgroundColor : '',
                    activeColor: active ? getComputedStyle(active).color : '',
                    inactiveColor: inactive ? getComputedStyle(inactive).color : '',
                    activeDot: activeAfter ? activeAfter.content : '',
                    activeDotWidth: activeAfter ? parseFloat(activeAfter.width) : 0,
                    help: {
                        left: hr.left, top: hr.top, width: hr.width, height: hr.height,
                        inBar: hr.left >= r.left - 1 && hr.right <= r.right + 1 && hr.top >= r.top - 1 && hr.bottom <= r.bottom + 1,
                        labelHidden: getComputedStyle(help.querySelector('.nav-label')).display === 'none',
                        iconVisible: getComputedStyle(help.querySelector('svg')).display !== 'none' && help.querySelector('svg').getBoundingClientRect().width >= 16,
                        separatorWidth: getComputedStyle(help, '::before').width,
                    },
                    toastBottom: toast ? parseFloat(getComputedStyle(toast).bottom) : 0,
                    viewPadBottom: parseFloat(getComputedStyle(document.querySelector('#view')).paddingBottom),
                    docOverflow: document.documentElement.scrollWidth - window.innerWidth,
                };
            }"""
        )

    def check_android_bar(metrics, tag, *, min_tab_width):
        expected_views = [
            ("home", "Главная", "Главная", "Главная"),
            ("train", "Тренировка", "Тренировка", "Тренировка"),
            ("cards", "Карточки", "Карточки", "Карточки"),
            ("decks", "Колоды", "Колоды", "Колоды"),
            ("stats", "Статистика", "Статистика", "Статистика"),
            ("settings", "Настройки", "Настройки", "Настройки"),
        ]
        views = metrics["views"]
        check(
            metrics["position"] == "fixed"
            and abs(metrics["bottom"] - metrics["vh"]) < 1.5
            and abs(metrics["left"]) < 0.5
            and abs(metrics["right"] - metrics["vw"]) < 1.5
            and metrics["top"] > metrics["vh"] - 85
            and 44 <= metrics["height"] <= 80
            and metrics["hidden"]
            and metrics["navDisplay"] == "contents"
            and metrics["footDisplay"] == "contents"
            and metrics["order"] == [view for view, _t, _a, _l in expected_views]
            and all(
                views[view]["title"] == title and views[view]["aria"] == aria and views[view]["label"] == label
                and views[view]["iconVisible"] and views[view]["labelHidden"] and views[view]["inBar"]
                and views[view]["height"] >= 44 and views[view]["width"] >= min_tab_width
                for view, title, aria, label in expected_views
            )
            and metrics["sameRow"]
            and metrics["help"]["inBar"] and metrics["help"]["iconVisible"] and metrics["help"]["labelHidden"]
            and metrics["help"]["width"] >= 28 and metrics["help"]["height"] >= 40
            and metrics["help"]["separatorWidth"] == "1px"
            and metrics["toastBottom"] >= 70
            and metrics["viewPadBottom"] >= 70
            and metrics["docOverflow"] <= 1,
            f"{tag}: fixed bottom bar holds six icon-only tabs (no captions) + help icon, full width, above safe area and toasts",
            {k: metrics[k] for k in ("position", "top", "bottom", "width", "vw", "vh", "hidden", "navDisplay", "footDisplay", "order", "sameRow", "help", "toastBottom", "viewPadBottom", "docOverflow")},
        )
        check(
            metrics["activeView"] == "home"
            and metrics["activeBg"] != metrics["inactiveBg"]
            and metrics["activeColor"] != metrics["inactiveColor"]
            and metrics["activeDot"] not in ("none", "") and metrics["activeDotWidth"] >= 3,
            f"{tag}: active tab is highlighted with a soft accent pill and a small dot",
            {k: metrics[k] for k in ("activeView", "activeBg", "inactiveBg", "activeColor", "inactiveColor", "activeDot", "activeDotWidth")},
        )

    def wait_active_tab():
        # The active pill/colour animates in with a short CSS transition; wait
        # until it settles before sampling computed colours.
        page.wait_for_function(
            """() => {
                const el = document.querySelector('.nav-item.is-active');
                if (!el) return false;
                const cs = getComputedStyle(el);
                const after = getComputedStyle(el, '::after');
                return cs.backgroundColor !== 'rgba(0, 0, 0, 0)'
                    && cs.color !== 'rgb(143, 143, 143)'
                    && after.content !== 'none' && after.content !== '';
            }""",
            timeout=4000,
        )

    # Tablet/desktop-width Android: the bar is still at the bottom (no top panel).
    wait_active_tab()
    tablet_bar = android_bar_metrics()
    check_android_bar(tablet_bar, "focus[android]", min_tab_width=44)

    # Phone width: all six tabs + help fit on one row with comfortable touch
    # targets, nothing overflows horizontally and every tab navigates.
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(160)
    phone_bar = android_bar_metrics()
    check(phone_bar["vw"] == 390 and phone_bar["width"] == 390, "focus[android]: phone viewport is 390 px wide", (phone_bar["vw"], phone_bar["width"]))
    check_android_bar(phone_bar, "focus[android] phone", min_tab_width=44)
    for view, label in (("cards", "Карточки"), ("decks", "Колоды"), ("stats", "Статистика"), ("settings", "Настройки"), ("train", "Тренировка"), ("home", "Главная")):
        page.click(f'.nav-item[data-view="{view}"]')
        page.wait_for_function(
            "(view) => { const el = document.querySelector('.nav-item[data-view=\"' + view + '\"]'); return el && el.classList.contains('is-active'); }",
            arg=view,
        )
        check(
            page.locator(f'.nav-item[data-view="{view}"].is-active').count() == 1
            and page.locator(f'.nav-item[data-view="{view}"]').get_attribute("aria-current") == "page"
            and page.locator(f'.nav-item[data-view="{view}"]').get_attribute("title") == label,
            f"focus[android]: bottom-bar tab «{label}» navigates and becomes active",
        )
    wait_home(page)
    page.set_viewport_size({"width": 1400, "height": 950})
    page.wait_for_timeout(160)
    page.keyboard.press("1")
    page.wait_for_timeout(180)
    check(
        page.locator(".home-title").is_visible() and page.locator("#home-type-anki").is_visible(),
        "focus[android]: digit hotkeys do not navigate the home screen on Android",
    )
    page.click("#help-btn")
    wait_visible(page, ".help-modal")
    help_text = norm(page.locator(".help-modal").inner_text()).casefold()
    help_html = page.locator(".help-modal").inner_html()
    check(
        "клавиш" not in help_text and "space/enter" not in help_text and "ctrl+z" not in help_text
        and "<kbd" not in help_html
        and "кнопка «назад» возвращает на предыдущий шаг" in help_text
        and "кнопка с иконкой разворачивания открывает поле для письма на весь экран" in help_text
        and "масштаб клеток (от 100% до 300%)" in help_text
        and "там же выбираются кисть — «перо» или одна из девяти кистей из krita 4" in help_text
        and "её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%)" in help_text
        and "а также цвет кисти — один из четырёх базовых или любой свой через палитру" in help_text
        and "звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено); для него выбирается один из двух звуков («мягкий деревянный клик» или «щелчок кнопки меню») и громкость (от 0% до 100%)" in help_text
        and "предпросмотр кисти" in help_text
        and "стиль кисти" not in help_text
        and "размер клеток в полноэкранном режиме (по размеру экрана или 800–1600 px)" in help_text
        and "загружаются только изменения между установленной и новой версией apk" in help_text
        and "кнопка с иконкой динамика" in help_text,
        "focus[android]: help is adapted for touch devices without hotkeys and documents the new Writing controls",
        help_text[:220],
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)

    # Anki on Android: no Space/Enter helper, Space does not reveal, no keycaps.
    focus_open_deck(page, "anki")
    wait_visible(page, "#flashcard")
    cards = api("/api/cards?deck_id=1")["cards"]
    c1 = cards[0]
    wait_exact(page, ".flash-hanzi-front", c1["hanzi"])
    check(
        page.locator("#show-answer .btn-sub").count() == 0
        and norm(text(page, "#show-answer")) == "Показать ответ",
        "focus[android]: Anki show-answer button has no Space/Enter helper",
        norm(text(page, "#show-answer")),
    )
    page.locator(".flash-hanzi-front").click()
    page.keyboard.press("Space")
    page.wait_for_timeout(220)
    check(
        page.locator("#flash-back").count() == 0 and page.locator(".rate-btn").count() == 0,
        "focus[android]: Space does not reveal the Anki answer on Android",
    )
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    check(
        page.locator("#flash-back kbd").count() == 0
        and page.locator(".rate-btn kbd").count() == 0
        and page.locator("#say-btn kbd").count() == 0
        and not page.locator("#say-btn").inner_text().strip()
        and page.locator("#undo-rating kbd").count() == 0,
        "focus[android]: Anki rating, audio and undo buttons have no keycaps on Android",
    )
    page.click("#exit-session")
    wait_home(page)

    # Writing on Android: touch drawing, no keycaps/tooltips with keys, fullscreen via button.
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    writing_android = page.evaluate(
        """() => {
            const hint = document.querySelector('#hint-btn');
            const undo = document.querySelector('#undo-stroke');
            const clear = document.querySelector('#clear-all');
            return {
                toolKeys: document.querySelectorAll('.draw-tools kbd').length,
                hintTitle: hint.title,
                undoTitle: undo.title,
                clearTitle: clear.title,
                hintText: hint.innerText.trim(),
                undoText: undo.innerText.trim(),
                clearText: clear.innerText.trim(),
                fullscreen: !!document.querySelector('#write-fullscreen'),
                inlineZoom: document.querySelectorAll('#zoom-out, #zoom-in, #zoom-value').length,
                cellWidth: Math.round(document.querySelector('#cells .cell').getBoundingClientRect().width),
            };
        }"""
    )
    check(
        writing_android["toolKeys"] == 0 and writing_android["inlineZoom"] == 0 and writing_android["fullscreen"]
        and writing_android["hintTitle"] == "Показать подсказку по штрихам"
        and writing_android["undoTitle"] == "Отменить последний штрих"
        and writing_android["clearTitle"] == "Очистить все клетки"
        and writing_android["hintText"] == "Подсказка"
        and "Z" not in writing_android["undoText"]
        and "Delete" not in writing_android["clearText"],
        "focus[android]: Writing tool buttons drop keycaps and keyboard hints on Android",
        writing_android,
    )
    draw_char(page, 0, c1["hanzi"][0], touch=True)
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "focus[android]: touch drawing works in Writing cells",
    )
    page.click("#write-fullscreen")
    fullscreen = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const rect = area.getBoundingClientRect();
            const word = document.querySelector('.draw-fullscreen-word');
            const cell = document.querySelector('#cells .cell');
            const cr = cell.getBoundingClientRect();
            const cv = cell.querySelector('canvas');
            return {
                active: area.classList.contains('is-fullscreen'),
                full: Math.round(rect.width) === window.innerWidth && Math.round(rect.height) === window.innerHeight,
                word: getComputedStyle(word).display !== 'none' && word.getBoundingClientRect().height > 0
                    ? word.textContent.trim() : '',
                pressed: document.querySelector('#write-fullscreen').getAttribute('aria-pressed'),
                cellW: Math.round(cr.width), cellH: Math.round(cr.height), cellCanvas: cv ? cv.width : 0,
            };
        }"""
    )
    check(
        fullscreen["active"] and fullscreen["full"] and fullscreen["word"] == c1["ru"]
        and fullscreen["pressed"] == "true"
        and fullscreen["cellW"] == fullscreen["cellH"]
        and fullscreen["cellW"] > writing_android["cellWidth"] * 2.5
        and fullscreen["cellCanvas"] >= 1024,
        "focus[android]: fullscreen button opens the maximized Writing grid over the viewport with the word",
        fullscreen,
    )
    page.click("#write-fullscreen")
    page.locator(".prompt-text").click()
    page.keyboard.press("Space")
    page.wait_for_timeout(220)
    check(
        page.locator("#draw-area.is-fullscreen").count() == 0
        and page.locator(".draw-fullscreen-word").is_hidden()
        and page.locator("#answer-panel").count() == 0,
        "focus[android]: second tap closes fullscreen and Space does not reveal the Writing answer",
    )

    # Settings on Android: no hotkey fields, Android update status and delta size note.
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    settings_android = page.evaluate(
        """() => {
            const headings = Array.from(document.querySelectorAll('#settings-form .settings-heading')).map(el => el.textContent.trim());
            return {
                headings,
                hotkeyFields: document.querySelectorAll('.hotkey-field').length,
                hotkeyText: document.querySelector('#settings-form').innerText.includes('Горячие клавиши'),
                autoPronounce: !!document.querySelector('#set-auto-pronounce'),
                writingHeading: headings.includes('Письмо'),
                writeZoom: !!document.querySelector('#set-write-zoom'),
                writeFullscreenSize: !!document.querySelector('#set-write-fullscreen-size'),
                brushStyleSelect: !!document.querySelector('#set-brush-style'),
                brushStyleOptions: Array.from(document.querySelectorAll('#set-brush-style option')).map(o => o.value),
                brushStyleValue: (document.querySelector('#set-brush-style') || {}).value || '',
                brushStyleSelectClass: (document.querySelector('#set-brush-style') || {}).className || '',
                brushStyleWrap: !!(document.querySelector('#set-brush-style') && document.querySelector('#set-brush-style').parentElement.classList.contains('select-wrap')),
                brushTiles: document.querySelectorAll('#brush-styles .brush-style-tile, .brush-style-tile, [data-brush-style]').length,
                brushSizeRange: !!document.querySelector('#set-brush-size'),
                brushSizeNum: !!document.querySelector('#set-brush-size-num'),
                brushOpacityRange: !!document.querySelector('#set-brush-opacity'),
                brushOpacityNum: !!document.querySelector('#set-brush-opacity-num'),
                brushPreview: !!document.querySelector('#brush-preview'),
                brushSwatches: document.querySelectorAll('#brush-swatches [data-brush-color]').length,
                brushCustom: !!document.querySelector('#set-brush-color-custom'),
            };
        }"""
    )
    check(
        settings_android["hotkeyFields"] == 0 and not settings_android["hotkeyText"]
        and settings_android["autoPronounce"] and settings_android["writingHeading"]
        and settings_android["writeZoom"] and settings_android["writeFullscreenSize"]
        and settings_android["brushStyleSelect"] and settings_android["brushStyleWrap"]
        and settings_android["brushStyleSelectClass"] == "select-input"
        and settings_android["brushStyleValue"] == "pen"
        and settings_android["brushStyleOptions"] == [
            "pen", "wet_bristles_rough", "wet_bristles", "charcoal_pencil_thin",
            "chalk_soft", "chalk_grainy", "dry_textured_creases", "dry_brushing",
            "bristles_5_flat", "bristles_4_glaze",
        ]
        and settings_android["brushTiles"] == 0
        and settings_android["brushSizeRange"] and settings_android["brushSizeNum"]
        and settings_android["brushOpacityRange"] and settings_android["brushOpacityNum"]
        and settings_android["brushPreview"] and settings_android["brushCustom"]
        and settings_android["brushSwatches"] == 4,
        "focus[android]: Settings has no hotkey section on Android but keeps Writing, fullscreen size, a font-style brush select with 10 brushes, size/opacity, preview, 4 preset colours + palette and auto-pronounce",
        settings_android,
    )
    check(
        text(page, "#update-platform") == "Android" and text(page, "#update-current") == "1.4.3",
        "focus[android]: update panel reports Android and version 1.4.3",
        (text(page, "#update-platform"), text(page, "#update-current")),
    )
    page.click("#update-check-btn")
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('Доступна новая версия Kai 9.9.9')",
        timeout=15000,
    )
    update_status = api("/api/update/status")
    check(
        update_status["platform"] == "android" and update_status["can_install"] is True
        and update_status["patch_available"] is True
        and update_status["patch_name"] == f"Kai-{UPDATE_FEED_VERSION}-from-1.4.3-android.patch"
        and update_status["patch_size"] == 1_200_000 and update_status["download_size"] == 1_200_000
        and update_status["asset_size"] == 25_000_000
        and "patch_url" not in update_status and "patch_sha256" not in update_status,
        "focus[android]: update status exposes the delta patch without leaking its URL/digest",
        {k: update_status.get(k) for k in ("platform", "patch_available", "patch_name", "patch_size", "download_size", "asset_size")},
    )
    check(
        norm(text(page, "#update-status")) == "Доступна новая версия Kai 9.9.9 · 2026-12-29."
        and norm(text(page, "#update-actions .update-meta")) == "Загрузка по частям: ~1,1 МБ вместо 23,8 МБ"
        and page.locator('#update-actions [data-update-action="download"]').count() == 1
        and page.locator('#update-actions [data-update-action="release"]').count() == 1
        and page.locator("#update-message").is_hidden(),
        "focus[android]: update panel offers the delta download and shows the partial download size",
        (norm(text(page, "#update-actions .update-meta")), norm(text(page, "#update-message"))),
    )


FOCUS_GROUPS = ("anki", "writing", "settings", "spoiler", "help", "android")


def focus_start(page):
    page.goto(BASE + "/", wait_until="domcontentloaded")
    # On Android the sidebar status is hidden by the bottom-bar layout, so
    # wait for the ready state to be attached instead of visible.
    page.wait_for_selector('#top-status[data-state="ready"]', state="attached", timeout=30000)
    page.wait_for_timeout(150)
    hook_audio(page)
    wait_home(page)


def focus_open_deck(page, kind):
    """Open the first bundled deck for 'anki' or 'writing' from a fresh home page."""
    selector = "#home-type-anki" if kind == "anki" else "#home-type-writing"
    page.click(selector)
    wait_visible(page, "#home-deck-1")
    page.click("#home-deck-1")


def focus_anki(page, state):
    log("  focus[anki] -> " + BASE)
    api("/api/settings", "PUT", {"card_order": "forward"})
    focus_start(page)
    focus_open_deck(page, "anki")
    wait_visible(page, "#flashcard")
    cards = api("/api/cards?deck_id=1")["cards"]
    c1, c2 = cards[0], cards[1]
    wait_exact(page, ".flash-hanzi-front", c1["hanzi"])
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 1
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "false",
        "focus[anki]: front hanzi starts locked",
    )
    page.click("#hz-lock-btn")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 0
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "true",
        "focus[anki]: padlock unlocks the front hanzi",
    )
    page.click("#hz-lock-btn")
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 1
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "false",
        "focus[anki]: padlock locks the front hanzi again",
    )
    # Empty answer reveal: only the comparison says «не введён» (no duplicate verdict chip).
    page.locator("#anki-pinyin").click()
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    page.wait_for_timeout(200)
    check(
        audio_count(page) == 0,
        "focus[anki]: auto-pronounce is off by default so revealing the answer starts no audio",
        audio_count(page),
    )
    back_text = norm(page.locator("#flash-back").inner_text())
    check(
        page.locator("#flash-back .verdict-row").count() == 0
        and page.locator("#flash-back .verdict").count() == 0
        and back_text.count("не введён") == 1
        and norm(text(page, "#flash-back .answer-compare .answer-mine")) == "не введён",
        "focus[anki]: empty answer shows «не введён» once, without the duplicate verdict chip",
        back_text,
    )
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 0
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "true"
        and page.locator("#hz-lock-btn").evaluate("el => el.classList.contains('is-unlocked')"),
        "focus[anki]: lock unlocks automatically after the answer is shown",
    )
    page.locator(".flash-hanzi-front .hz-char").first.click()
    wait_exact(page, ".components-modal .comp-hero-char", c1["hanzi"])
    check(
        text(page, "#components-title") == "Состав иероглифа",
        "focus[anki]: unlocked revealed hanzi opens its composition",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(
        text(page, ".context-hanzi") == c1["example"]["hanzi"]
        and text(page, ".context-ru") == c1["example"]["ru"]
        and text(page, ".context-pinyin") == c1["example"]["pinyin"],
        "focus[anki]: context sentence, pinyin and translation are rendered",
    )
    check(
        sound_button_meta(page, "#say-btn")["title"] == "Прослушать произношение"
        and sound_button_meta(page, "#say-btn")["text"] == "R",
        "focus[anki]: word audio button stays icon-only with its keycap",
    )
    page.keyboard.press("q")
    wait_exact(page, ".flash-hanzi-front", c2["hanzi"])
    check(
        page.locator('.flash-hanzi-front[data-hz-locked]').count() == 1
        and page.locator("#hz-lock-btn").get_attribute("aria-pressed") == "false",
        "focus[anki]: the next card starts locked again",
    )
    # Auto-pronounce: once enabled in settings, revealing the answer plays the
    # word immediately; the next card's front stays silent until it is revealed.
    enabled = page.evaluate(
        """async () => {
            const res = await fetch('/api/settings', {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({auto_pronounce: true}),
            });
            if (res.ok) HD.state.settings.auto_pronounce = true;
            return res.ok;
        }"""
    )
    before_auto = audio_count(page)
    page.locator("#anki-pinyin").click()
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    wait_audio_new(page, before_auto, c2["audio"])
    check(
        enabled and audio_count(page) == before_auto + 1,
        "focus[anki]: auto-pronounce plays the word right after «Показать ответ» is triggered",
        (enabled, before_auto, audio_count(page)),
    )
    c3 = cards[2]
    page.keyboard.press("q")
    wait_exact(page, ".flash-hanzi-front", c3["hanzi"])
    page.wait_for_timeout(250)
    check(
        audio_count(page) == before_auto + 1,
        "focus[anki]: auto-pronounce does not play on the next card's front before reveal",
        audio_count(page),
    )

    # Card 家 (idx 147): «我家在学校后边。» — 后边 is not a deck prompt but
    # must stay one word, with its own pinyin/meaning in the word modal.
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    family = next(c for c in cards if c["idx"] == 147)
    db_exec(
        "UPDATE progress SET suspended = 1 WHERE mode = 'anki' AND card_id != ?",
        (family["id"],),
    )
    page.click("#home-deck-1")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", family["hanzi"])
    page.locator("#anki-pinyin").click()
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    check(
        text(page, ".context-hanzi") == "我家在学校后边。" and text(page, ".context-ru") == "Мой дом находится за школой.",
        "focus[anki]: card 家 shows the context 我家在学校后边。",
        text(page, ".context-hanzi"),
    )
    context_buttons = page.eval_on_selector_all(
        ".context-hanzi .hz-char",
        """els => els.map(e => ({
            ch: e.dataset.hz, word: e.dataset.word || '', pinyin: e.dataset.wordPinyin || '',
            meaning: e.dataset.wordMeaning || '', target: e.classList.contains('is-target'),
        }))""",
    )
    check(
        "".join(item["ch"] for item in context_buttons) == "我家在学校后边"
        and [item["ch"] for item in context_buttons if item["target"]] == ["家"]
        and [item["word"] for item in context_buttons] == ["", "", "", "学校", "学校", "后边", "后边"]
        and context_buttons[3]["pinyin"] == "xué xiào" and context_buttons[3]["meaning"] == "школа (учебное заведение)"
        and context_buttons[5]["pinyin"] == "hòu bian"
        and context_buttons[5]["meaning"] == "задняя сторона; позади, сзади",
        "focus[anki]: 后边 stays one context word instead of standalone 后 + 边",
        context_buttons,
    )
    page.click('.context-hanzi .hz-char[data-hz="后"]')
    wait_exact(page, "#components-title", "Слово 后边")
    wait_exact(page, ".components-modal .comp-hero-char", "后")
    check(
        text(page, ".comp-word-card-label") == "СЛОВО В ПРЕДЛОЖЕНИИ"
        and text(page, ".comp-word-card-hanzi") == "后边"
        and text(page, ".comp-word-card-pinyin") == "hòu bian"
        and text(page, ".comp-word-card-meaning") == "задняя сторона; позади, сзади"
        and norm(text(page, ".comp-char-label")).casefold() == "иероглиф 后",
        "focus[anki]: clicking 后 opens the word 后边 above 后's own composition",
        (text(page, ".comp-word-card-hanzi"), text(page, ".comp-word-card-pinyin"), text(page, ".comp-word-card-meaning")),
    )
    page.click("#comp-word-all")
    wait_exact(page, "#components-title", "Состав слова 后边")
    wait_exact(page, ".components-modal .comp-word-item .comp-hero-char", "后")
    post_chars = page.eval_on_selector_all(
        ".components-modal .comp-word-item .comp-hero-char", "els => els.map(e => e.textContent)"
    )
    check(
        post_chars == ["后", "边"] and text(page, ".comp-word-card-meaning") == "задняя сторона; позади, сзади",
        "focus[anki]: whole-word view decomposes both characters of 后边",
        post_chars,
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible(), "focus[anki]: closing the 后边 modal keeps the flashcard")

    # Card 哪儿 (idx 101): «哪儿可以买到苹果和鸡蛋？» — 买 and 到 must stay
    # one word 买到 with pinyin and meaning in the context and word modal.
    page.click("#exit-session")
    wait_home(page)
    wait_visible(page, "#home-deck-1")
    buy_card = next(c for c in cards if c["idx"] == 101)
    db_exec(
        "UPDATE progress SET suspended = 1 WHERE mode = 'anki' AND card_id != ?",
        (buy_card["id"],),
    )
    db_exec(
        "UPDATE progress SET suspended = 0 WHERE mode = 'anki' AND card_id = ?",
        (buy_card["id"],),
    )
    page.click("#home-deck-1")
    wait_visible(page, "#flashcard")
    wait_exact(page, ".flash-hanzi-front", buy_card["hanzi"])
    page.locator("#anki-pinyin").click()
    page.keyboard.press("Space")
    wait_visible(page, "#flash-back")
    check(
        text(page, ".context-hanzi") == "哪儿可以买到苹果和鸡蛋？"
        and text(page, ".context-ru") == "Где я могу купить яблоки и яйца?",
        "focus[anki]: card 哪儿 shows the context 哪儿可以买到苹果和鸡蛋？",
        text(page, ".context-hanzi"),
    )
    context_buttons = page.eval_on_selector_all(
        ".context-hanzi .hz-char",
        """els => els.map(e => ({
            ch: e.dataset.hz, word: e.dataset.word || '', pinyin: e.dataset.wordPinyin || '',
            meaning: e.dataset.wordMeaning || '', target: e.classList.contains('is-target'),
        }))""",
    )
    check(
        "".join(item["ch"] for item in context_buttons) == "哪儿可以买到苹果和鸡蛋"
        and [item["ch"] for item in context_buttons if item["target"]] == ["哪", "儿"]
        and [item["word"] for item in context_buttons] == [
            "哪儿", "哪儿", "可以", "可以", "买到", "买到", "苹果", "苹果", "", "鸡蛋", "鸡蛋",
        ]
        and context_buttons[4]["pinyin"] == "mǎi dào" and context_buttons[4]["meaning"] == "купить, приобрести"
        and context_buttons[5]["pinyin"] == "mǎi dào" and context_buttons[5]["meaning"] == "купить, приобрести",
        "focus[anki]: 买 and 到 stay one context word 买到 with pinyin and meaning",
        context_buttons,
    )
    page.click('.context-hanzi .hz-char[data-hz="买"]')
    wait_exact(page, "#components-title", "Слово 买到")
    wait_exact(page, ".components-modal .comp-hero-char", "买")
    check(
        text(page, ".comp-word-card-label") == "СЛОВО В ПРЕДЛОЖЕНИИ"
        and text(page, ".comp-word-card-hanzi") == "买到"
        and text(page, ".comp-word-card-pinyin") == "mǎi dào"
        and text(page, ".comp-word-card-meaning") == "купить, приобрести"
        and norm(text(page, ".comp-char-label")).casefold() == "иероглиф 买",
        "focus[anki]: clicking 买 opens the word 买到 above 买's own composition",
        (text(page, ".comp-word-card-hanzi"), text(page, ".comp-word-card-pinyin"), text(page, ".comp-word-card-meaning")),
    )
    page.click("#comp-word-all")
    wait_exact(page, "#components-title", "Состав слова 买到")
    wait_exact(page, ".components-modal .comp-word-item .comp-hero-char", "买")
    post_chars = page.eval_on_selector_all(
        ".components-modal .comp-word-item .comp-hero-char", "els => els.map(e => e.textContent)"
    )
    check(
        post_chars == ["买", "到"] and text(page, ".comp-word-card-meaning") == "купить, приобрести",
        "focus[anki]: whole-word view decomposes both characters of 买到",
        post_chars,
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)
    check(page.locator("#flash-back").is_visible(), "focus[anki]: closing the 买到 modal keeps the flashcard")


def focus_writing(page, state):
    log("  focus[writing] -> " + BASE)
    api("/api/settings", "PUT", {"card_order": "random"})
    ids = sorted(c["id"] for c in api("/api/cards?deck_id=1")["cards"])
    q1 = [item["id"] for item in api("/api/session?type=writing")["queue"]]
    q2 = [item["id"] for item in api("/api/session?type=writing")["queue"]]
    check(
        len(q1) == len(ids) and sorted(q1) == ids and q1 != q2,
        "focus[writing]: random order shuffles the Writing queue between sessions",
    )
    focus_start(page)
    # The shuffle itself is verified above through the API; keep the UI scenario
    # deterministic so the drawn stroke matches the first card of the deck.
    api("/api/settings", "PUT", {"card_order": "forward"})
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    check(
        page.locator(".type-badge.is-writing").count() == 1
        and page.locator(".cell-canvas").count() >= 1
        and page.locator(".cell-live").count() == page.locator(".cell-canvas").count()
        and page.locator("#undo-stroke kbd.tool-key").inner_text().strip() == "Z",
        "focus[writing]: Writing session opens with drawing cells, live overlays and the Z undo keycap",
    )
    card = api("/api/cards?deck_id=1")["cards"][0]
    check(
        page.locator("#reveal-btn").count() == 0
        and page.locator("#check-btn").is_visible()
        and page.locator("#check-btn").is_enabled()
        and page.locator("#pinyin-input").input_value() == "",
        "focus[writing]: no «Показать ответ» button; «Проверить» is enabled with an empty field",
    )
    zoom_js = """() => {
        const cell = document.querySelector('#cells .cell');
        const rect = cell.getBoundingClientRect();
        const word = document.querySelector('.draw-fullscreen-word');
        const btn = document.querySelector('#write-fullscreen');
        return {
            width: Math.round(rect.width * 100) / 100,
            height: Math.round(rect.height * 100) / 100,
            zoomControls: document.querySelectorAll('#zoom-out, #zoom-in, #zoom-value').length,
            fullscreenBtn: !!btn,
            fullscreenTitle: btn ? btn.title : "",
            fullscreenPressed: btn ? btn.getAttribute('aria-pressed') : null,
            fullscreenIcon: btn ? btn.querySelectorAll('svg').length : 0,
            wordText: word ? word.textContent.trim() : null,
            wordVisible: !!(word && getComputedStyle(word).display !== 'none' && word.getBoundingClientRect().height > 0),
        };
    }"""
    zoom_100 = page.evaluate(zoom_js)
    check(
        zoom_100["zoomControls"] == 0 and zoom_100["fullscreenBtn"] and zoom_100["fullscreenIcon"] == 1
        and zoom_100["fullscreenTitle"] == "Открыть на весь экран"
        and zoom_100["fullscreenPressed"] == "false"
        and zoom_100["wordText"] == card["ru"] and not zoom_100["wordVisible"]
        and abs(zoom_100["width"] - zoom_100["height"]) < 0.5,
        "focus[writing]: drawing has no inline zoom buttons, starts square and shows a fullscreen icon button",
        zoom_100,
    )
    page.click("#write-fullscreen")
    fullscreen = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const word = document.querySelector('.draw-fullscreen-word');
            const btn = document.querySelector('#write-fullscreen');
            const rect = area.getBoundingClientRect();
            const close = btn.getBoundingClientRect();
            return {
                area: area.classList.contains('is-fullscreen'),
                body: document.body.classList.contains('write-fullscreen-open'),
                pressed: btn.getAttribute('aria-pressed'),
                title: btn.title,
                wordDisplay: getComputedStyle(word).display,
                words: Array.from(document.querySelectorAll('.draw-fullscreen-word')).map(w => w.textContent.trim()),
                position: getComputedStyle(area).position,
                left: Math.round(rect.left), top: Math.round(rect.top),
                width: Math.round(rect.width), height: Math.round(rect.height),
                vw: window.innerWidth, vh: window.innerHeight,
                buttonVisible: close.width > 0 && close.height > 0 && close.bottom <= window.innerHeight + 1,
                cells: document.querySelectorAll('#cells .cell').length,
            };
        }"""
    )
    check(
        fullscreen["area"] and fullscreen["body"] and fullscreen["pressed"] == "true"
        and fullscreen["title"] == "Выйти из полноэкранного режима"
        and fullscreen["wordDisplay"] != "none" and fullscreen["words"] == [card["ru"]]
        and fullscreen["position"] == "fixed"
        and [fullscreen["left"], fullscreen["top"], fullscreen["width"], fullscreen["height"]]
        == [0, 0, fullscreen["vw"], fullscreen["vh"]]
        and fullscreen["buttonVisible"] and fullscreen["cells"] == len(card["hanzi"]),
        "focus[writing]: fullscreen button opens the drawing area over the whole viewport and shows the word",
        fullscreen,
    )
    # On a standard 1920x1080 screen the fullscreen cells are maximized into a
    # grid: two cells of 你好 sit side by side at ~940px (> 80% of the height).
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.wait_for_timeout(180)
    fs_max = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const cells = Array.from(document.querySelectorAll('#cells .cell')).map(c => {
                const r = c.getBoundingClientRect();
                const cv = c.querySelector('canvas');
                return {left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right),
                        bottom: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height),
                        canvasW: cv.width, canvasH: cv.height};
            });
            return {
                vw: window.innerWidth, vh: window.innerHeight, cells,
                scrollW: area.scrollWidth, clientW: area.clientWidth,
                scrollH: area.scrollHeight, clientH: area.clientHeight,
            };
        }"""
    )
    fs_cells_max = fs_max["cells"]
    check(
        len(fs_cells_max) == len(card["hanzi"])
        and all(c["w"] == fs_cells_max[0]["w"] and c["h"] == c["w"] for c in fs_cells_max)
        and all(c["top"] == fs_cells_max[0]["top"] for c in fs_cells_max)
        and fs_cells_max[0]["w"] > 0.8 * fs_max["vh"]
        and fs_cells_max[0]["w"] <= fs_cells_max[0]["h"]
        and all(c["left"] >= 0 and c["right"] <= fs_max["vw"] and c["bottom"] <= fs_max["vh"] for c in fs_cells_max)
        and fs_max["scrollW"] <= fs_max["clientW"] + 1 and fs_max["scrollH"] <= fs_max["clientH"] + 1
        and all(c["canvasW"] >= 1024 and c["canvasH"] == c["canvasW"] for c in fs_cells_max),
        "focus[writing]: on 1920x1080 fullscreen cells maximize as a crisp grid (>80% viewport height, no scroll)",
        fs_max,
    )
    page.set_viewport_size({"width": 1400, "height": 950})
    page.wait_for_timeout(180)
    page.keyboard.press("Escape")
    zoom_esc = page.evaluate(zoom_js)
    check(
        page.evaluate(
            "() => !document.querySelector('#draw-area').classList.contains('is-fullscreen')"
            " && !document.body.classList.contains('write-fullscreen-open')"
            " && Array.from(document.querySelectorAll('.cell-canvas')).every(c => c.width === 512 && c.height === 512)"
        )
        and zoom_esc["fullscreenPressed"] == "false" and zoom_esc["fullscreenTitle"] == "Открыть на весь экран"
        and not zoom_esc["wordVisible"]
        and abs(zoom_esc["width"] - zoom_100["width"]) < 0.5,
        "focus[writing]: Escape leaves fullscreen, hides the fullscreen word and restores 512px canvases",
        zoom_esc,
    )
    # Zoom and pen colour live in Settings now: 150% enlarges the drawing cells
    # and the pen paints the stored strokes opaque with the chosen gold colour.
    api("/api/settings", "PUT", {"write_zoom": 150, "brush_style": "pen", "brush_color": "#f2c14e"})
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    zoom_150 = page.evaluate(zoom_js)
    check(
        abs(zoom_150["width"] / zoom_100["width"] - 1.5) < 0.01
        and abs(zoom_150["width"] - zoom_150["height"]) < 0.5,
        "focus[writing]: write_zoom 150% from settings enlarges the cells and keeps them square",
        zoom_150,
    )
    # The Check button submits even with an empty pinyin field: the drawn 一 is
    # recognized at 150% zoom and the verdict reports the missing pinyin without grading.
    draw_char(page, 0, card["hanzi"][0])
    brush_ink = page.evaluate(
        """() => {
            const canvas = document.querySelector('.cell-canvas');
            const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
            let painted = 0, gold = 0, opaque = 0;
            for (let i = 0; i < data.length; i += 4) {
                if (data[i + 3] > 0) {
                    painted += 1;
                    if (data[i + 3] === 255) opaque += 1;
                    if (Math.abs(data[i] - 242) <= 24 && Math.abs(data[i + 1] - 193) <= 24 && Math.abs(data[i + 2] - 78) <= 32) gold += 1;
                }
            }
            return {painted, gold, opaque};
        }"""
    )
    # The solid interior must be fully opaque; only the antialiased outline of
    # the filled perfect-freehand polygon may have partial alpha.
    check(
        brush_ink["painted"] > 40 and brush_ink["gold"] / max(1, brush_ink["painted"]) > 0.9
        and brush_ink["opaque"] / max(1, brush_ink["painted"]) > 0.75,
        "focus[writing]: the pen paints the drawn stroke opaque with the selected gold colour",
        brush_ink,
    )
    page.click("#check-btn")
    wait_visible(page, "#answer-panel")
    empty_check_verdicts = norm(text(page, ".verdict-row"))
    check(
        text(page, ".answer-hanzi") == card["hanzi"]
        and "Иероглифы: верно ✓" in empty_check_verdicts
        and "Пиньинь: не введён" in empty_check_verdicts
        and "Всё верно" not in empty_check_verdicts
        and page.locator("#check-btn").is_hidden()
        and page.locator("#reveal-btn").count() == 0,
        "focus[writing]: «Проверить» with an empty pinyin field recognizes a drawing made at 150% zoom and shows «Пиньинь: не введён»",
        empty_check_verdicts,
    )
    # Reload for the remaining scenario; checking did not record a review.
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    zoom_reloaded = page.evaluate(zoom_js)
    check(
        abs(zoom_reloaded["width"] / zoom_100["width"] - 1.5) < 0.01
        and abs(zoom_reloaded["width"] - zoom_reloaded["height"]) < 0.5,
        "focus[writing]: the chosen zoom persists when Writing opens again",
        zoom_reloaded,
    )
    # 300% is the new maximum zoom; an exact fullscreen size pins the cell to
    # that many pixels and lets the overlay scroll when it is larger than the screen.
    api("/api/settings", "PUT", {
        "write_zoom": 300, "write_fullscreen_size": 1000, "brush_style": "pen", "brush_color": "#ff7a6b",
    })
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    zoom_300 = page.evaluate(zoom_js)
    check(
        abs(zoom_300["width"] / zoom_100["width"] - 3.0) < 0.01
        and abs(zoom_300["width"] - zoom_300["height"]) < 0.5,
        "focus[writing]: write_zoom 300% from settings enlarges the cells 3× and keeps them square",
        zoom_300,
    )
    page.click("#write-fullscreen")
    exact_1000 = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const cells = Array.from(document.querySelectorAll('#cells .cell')).map(c => {
                const r = c.getBoundingClientRect();
                const cv = c.querySelector('canvas');
                return {w: Math.round(r.width), h: Math.round(r.height), top: Math.round(r.top), canvasW: cv.width};
            });
            return {
                cells, vw: window.innerWidth, vh: window.innerHeight,
                scrollW: area.scrollWidth, clientW: area.clientWidth,
                scrollH: area.scrollHeight, clientH: area.clientHeight,
            };
        }"""
    )
    exact_cells = exact_1000["cells"]
    check(
        len(exact_cells) == len(card["hanzi"])
        and all(c["w"] == 1000 and c["h"] == 1000 for c in exact_cells)
        and len({c["top"] for c in exact_cells}) == len(exact_cells)
        and exact_1000["scrollH"] >= 1000 and exact_1000["scrollH"] > exact_1000["clientH"] + 100
        and exact_1000["scrollW"] <= exact_1000["clientW"] + 1
        and all(c["canvasW"] >= 1024 for c in exact_cells),
        "focus[writing]: fullscreen size 1000 px makes exact 1000×1000 cells and scrolls vertically on a smaller screen",
        exact_1000,
    )
    page.keyboard.press("Escape")
    api("/api/settings", "PUT", {"write_fullscreen_size": 1600})
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    page.click("#write-fullscreen")
    exact_1600 = page.evaluate(
        """() => {
            const area = document.querySelector('#draw-area');
            const cell = document.querySelector('#cells .cell');
            const r = cell.getBoundingClientRect();
            return {
                w: Math.round(r.width), h: Math.round(r.height),
                scrollW: area.scrollWidth, clientW: area.clientWidth,
                scrollH: area.scrollHeight, clientH: area.clientHeight,
                vw: window.innerWidth, vh: window.innerHeight,
            };
        }"""
    )
    check(
        exact_1600["w"] == 1600 and exact_1600["h"] == 1600
        and exact_1600["w"] > exact_1600["vw"] and exact_1600["h"] > exact_1600["vh"]
        and exact_1600["scrollW"] > exact_1600["clientW"]
        and exact_1600["scrollH"] > exact_1600["clientH"],
        "focus[writing]: fullscreen size 1600 px scrolls both ways when larger than the viewport",
        exact_1600,
    )
    page.keyboard.press("Escape")
    api("/api/settings", "PUT", {
        "write_zoom": 100, "write_fullscreen_size": 0, "brush_style": "pen", "brush_color": "#ece9f4",
    })
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    # Regression: a clean hand-drawn 午 (four straight strokes, no hooks) used
    # to lose to 手 at HanziLookup's default looseness and was reported as not
    # recognized. Shape reranking must put the drawn character first.
    wu_ranking = page.evaluate(
        """async () => {
            const strokes = [
                [[96, 53], [60, 127]],
                [[96, 98], [184, 87]],
                [[28, 165], [236, 156]],
                [[122, 104], [132, 265]],
            ];
            const list = await window.Recognizer.recognize(strokes, 8);
            return list.map((item) => item.character);
        }"""
    )
    check(
        len(wu_ranking) >= 1 and wu_ranking[0] == "午",
        "focus[writing]: clear hand-drawn 午 is recognized first (looseness + shape rerank)",
        wu_ranking,
    )
    # Draw, undo with Z (outside the input), then verify native editing and
    # that Z stays a pinyin letter inside the field.
    draw_char(page, 0, card["hanzi"][0])
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "focus[writing]: drawing a stroke enables undo",
    )
    page.locator(".prompt-text").click()
    page.keyboard.press("z")
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 0
        and page.locator("#undo-stroke").is_disabled(),
        "focus[writing]: Z outside the pinyin field undoes the last stroke",
    )
    draw_char(page, 0, card["hanzi"][0])
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.type("ni")
    page.keyboard.press("Backspace")
    check(
        pin.input_value() == "n"
        and page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "focus[writing]: Backspace in a non-empty pinyin field edits text and keeps the stroke",
    )
    pin.fill("")
    page.keyboard.press("z")
    check(
        pin.input_value() == "z"
        and page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "focus[writing]: Z typed into the focused pinyin field (even when empty) stays text and keeps the stroke",
    )
    pin.fill("")

    # --- Krita brush drawing: live overlay opacity, committed layer, Z undo ---
    api("/api/settings", "PUT", {
        "brush_style": "chalk_soft", "brush_size": 140, "brush_opacity": 60,
        "draw_sound": True, "draw_sound_style": "soft_wood", "draw_sound_volume": 35,
    })
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    # Let the Writing view's deferred pinyin autofocus settle first so the
    # first stroke reliably exercises pointerdown's blur of the pinyin field.
    page.wait_for_function(
        "() => document.activeElement && document.activeElement.id === 'pinyin-input'",
        timeout=5000,
    )
    page.wait_for_function(
        "() => window.KaiSound && window.KaiSound.stats().loaded",
        timeout=5000,
    )
    check(
        page.evaluate(
            """() => {
                const s = window.KaiSound && window.KaiSound.stats();
                return !!window.KaiSound && s.context === false && s.loaded === true
                    && s.loadedStyles.join(',') === 'soft_wood,menu_click'
                    && s.strokes === 0 && s.taps === 0 && s.active === '' && s.lastStyle === ''
                    && HD.state.settings.draw_sound === true
                    && HD.state.settings.draw_sound_style === 'soft_wood'
                    && HD.state.settings.draw_sound_volume === 35;
            }"""
        ),
        "focus[writing]: the drawing sound is on at 35% volume and preloaded, yet no AudioContext is created and nothing plays before pointerdown",
    )
    brush_state_js = """() => {
        const count = (sel) => {
            const cv = document.querySelector(sel);
            const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
            let painted = 0, strong = 0, light = 0;
            for (let i = 0; i < d.length; i += 4) {
                if (d[i + 3] > 0) {
                    painted += 1;
                    if (d[i + 3] >= 32) {
                        strong += 1;
                        if (Math.abs(d[i] - 236) <= 24 && Math.abs(d[i + 1] - 233) <= 24 && Math.abs(d[i + 2] - 244) <= 24) light += 1;
                    }
                }
            }
            return {painted, strong, light, width: cv.width, height: cv.height};
        };
        const live = document.querySelector('.cell-box[data-cell="0"] canvas.cell-live');
        return {
            live: count('.cell-box[data-cell="0"] canvas.cell-live'),
            committed: count('.cell-box[data-cell="0"] canvas.cell-canvas'),
            liveOpacity: live.style.opacity,
            strokes: HD.state.session.current.cells[0].length,
        };
    }"""
    check(
        page.evaluate(
            """() => {
                const box = document.querySelector('.cell-box[data-cell="0"]');
                const live = box.querySelector('canvas.cell-live');
                return !!live && live.width === 512 && live.height === 512
                    && HD.state.settings.brush_style === 'chalk_soft'
                    && HD.state.settings.brush_size === 140 && HD.state.settings.brush_opacity === 60;
            }"""
        ),
        "focus[writing]: Chalk Soft 140% / 60% loads into Writing with a 512px live overlay",
    )
    brush_box = page.locator('.cell-box[data-cell="0"] canvas.cell-canvas').bounding_box()
    brush_pts = [(50, 70), (90, 96), (140, 118), (190, 150), (215, 172)]
    page.mouse.move(
        brush_box["x"] + brush_pts[0][0] / 256 * brush_box["width"],
        brush_box["y"] + brush_pts[0][1] / 256 * brush_box["height"],
    )
    page.mouse.down()
    sound_down = page.evaluate("() => window.KaiSound.stats()")
    check(
        sound_down["context"] and sound_down["active"] == "on" and sound_down["strokes"] == 1
        and sound_down["taps"] == 1 and sound_down["lastVolume"] == 35
        and sound_down["lastStyle"] == "soft_wood"
        and abs(sound_down["lastLevel"] - 0.35) < 1e-9 and sound_down["errors"] == 0,
        "focus[writing]: pointerdown plays exactly one bundled soft wood tap at the configured 35% volume",
        sound_down,
    )
    for px, py in brush_pts[1:]:
        page.mouse.move(
            brush_box["x"] + px / 256 * brush_box["width"],
            brush_box["y"] + py / 256 * brush_box["height"],
            steps=4,
        )
    brush_mid = page.evaluate(brush_state_js)
    sound_mid = page.evaluate("() => window.KaiSound.stats()")
    check(
        brush_mid["live"]["painted"] > 100 and brush_mid["committed"]["painted"] == 0
        and abs(float(brush_mid["liveOpacity"]) - 0.6) < 1e-6 and brush_mid["strokes"] == 0,
        "focus[writing]: while drawing with Chalk Soft only the live overlay paints (at 60% opacity), committed stays empty until pointerup",
        brush_mid,
    )
    check(
        sound_mid["context"] and sound_mid["active"] == "on" and sound_mid["loaded"]
        and sound_mid["strokes"] == 1 and sound_mid["taps"] == 1
        and sound_mid["lastStyle"] == "soft_wood"
        and sound_mid["lastVolume"] == 35 and abs(sound_mid["lastLevel"] - 0.35) < 1e-9
        and sound_mid["errors"] == 0,
        "focus[writing]: moving the pointer along the stroke never retriggers the tap (still exactly one tap)",
        sound_mid,
    )
    # Remember the live 512x512 pixels so pointerup can be checked not to
    # blur or downscale the stroke (the committed layer must stay 512x512).
    page.evaluate(
        """() => {
            const live = document.querySelector('.cell-box[data-cell="0"] canvas.cell-live');
            window.__kaiLiveSnapshot = new Uint8ClampedArray(live.getContext('2d').getImageData(0, 0, 512, 512).data);
        }"""
    )
    page.mouse.up()
    page.wait_for_timeout(80)
    brush_done = page.evaluate(brush_state_js)
    sound_done = page.evaluate("() => window.KaiSound.stats()")
    check(
        brush_done["committed"]["painted"] > 100
        and brush_done["committed"]["strong"] > 100
        and brush_done["committed"]["light"] / max(1, brush_done["committed"]["strong"]) > 0.9
        and brush_done["live"]["painted"] == 0 and brush_done["liveOpacity"] == "1"
        and brush_done["strokes"] == 1,
        "focus[writing]: pointerup commits the Chalk Soft stroke into the cell canvas, clears the live overlay and resets its opacity",
        brush_done,
    )
    check(
        sound_done["active"] == "" and sound_done["ended"] >= 1 and sound_done["lastLevel"] == 0
        and sound_done["loaded"] and sound_done["taps"] == 1
        and sound_done["lastStyle"] == "soft_wood"
        and sound_done["lastVolume"] == 35 and sound_done["errors"] == 0,
        "focus[writing]: pointerup ends the sound state and keeps the single tap count",
        sound_done,
    )
    brush_quality = page.evaluate(
        """() => {
            const live = window.__kaiLiveSnapshot;
            const cv = document.querySelector('.cell-box[data-cell="0"] canvas.cell-canvas');
            const d = cv.getContext('2d').getImageData(0, 0, 512, 512).data;
            let strongLive = 0, strongCommitted = 0, maxDiff = 0, diffSum = 0, big = 0, n = 0;
            for (let i = 3; i < live.length; i += 4) {
                const la = live[i], ca = d[i];
                if (la >= 16) {
                    strongLive += 1;
                    n += 1;
                    const diff = Math.abs(ca - Math.round(la * 0.6));
                    diffSum += diff;
                    if (diff > maxDiff) maxDiff = diff;
                    if (diff > 6) big += 1;
                }
                if (ca >= 10) strongCommitted += 1;
            }
            delete window.__kaiLiveSnapshot;
            return {strongLive, strongCommitted, n, maxDiff, meanDiff: diffSum / Math.max(1, n), big};
        }"""
    )
    check(
        brush_quality["n"] > 100
        and abs(brush_quality["strongCommitted"] - brush_quality["strongLive"]) <= max(2, round(brush_quality["strongLive"] * 0.01))
        and brush_quality["big"] == 0 and brush_quality["meanDiff"] < 1.5,
        "focus[writing]: pointerup keeps the live 512px stroke resolution and detail (no 256px blur step in the committed layer)",
        brush_quality,
    )
    # The exact same brush settings must reproduce the same committed stroke
    # after undo + redraw (deterministic seed from cell/stroke/first point).
    page.keyboard.press("z")
    page.wait_for_timeout(80)
    check(
        page.evaluate("() => HD.state.session.current.cells[0].length") == 0
        and page.evaluate(
            """() => {
                const cv = document.querySelector('.cell-box[data-cell="0"] canvas.cell-canvas');
                const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
                let n = 0;
                for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n += 1;
                return n;
            }"""
        ) == 0,
        "focus[writing]: Z undoes the committed Chalk Soft stroke after pointerup",
    )
    # The second bundled click ("Videogame Menu BUTTON CLICK" by
    # Christopherderp, CC0) is selected in Settings and plays on pointerdown
    # with the same single-tap, volume and end-state rules.
    api("/api/settings", "PUT", {
        "brush_style": "pen", "brush_size": 100, "brush_opacity": 100,
        "draw_sound": True, "draw_sound_style": "menu_click", "draw_sound_volume": 50,
    })
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    page.wait_for_function(
        "() => window.KaiSound && window.KaiSound.stats().loaded",
        timeout=5000,
    )
    check(
        page.evaluate(
            """() => {
                const s = window.KaiSound.stats();
                return s.context === false && s.loaded === true
                    && s.loadedStyles.join(',') === 'soft_wood,menu_click'
                    && s.strokes === 0 && s.taps === 0 && s.lastStyle === ''
                    && HD.state.settings.draw_sound === true
                    && HD.state.settings.draw_sound_style === 'menu_click'
                    && HD.state.settings.draw_sound_volume === 50;
            }"""
        ),
        "focus[writing]: the menu-button click is selected and preloaded with the soft wood click, still silent before pointerdown",
    )
    menu_box = page.locator('.cell-box[data-cell="0"] canvas.cell-canvas').bounding_box()
    page.mouse.move(menu_box["x"] + menu_box["width"] * 0.35, menu_box["y"] + menu_box["height"] * 0.4)
    page.mouse.down()
    menu_down = page.evaluate("() => window.KaiSound.stats()")
    check(
        menu_down["context"] and menu_down["active"] == "on" and menu_down["strokes"] == 1
        and menu_down["taps"] == 1 and menu_down["lastStyle"] == "menu_click"
        and menu_down["lastVolume"] == 50 and abs(menu_down["lastLevel"] - 0.5) < 1e-9
        and menu_down["loadedStyles"] == ["soft_wood", "menu_click"] and menu_down["errors"] == 0,
        "focus[writing]: pointerdown with the menu-button click selected plays one tap at 50% volume",
        menu_down,
    )
    page.mouse.move(menu_box["x"] + menu_box["width"] * 0.6, menu_box["y"] + menu_box["height"] * 0.65, steps=4)
    menu_mid = page.evaluate("() => window.KaiSound.stats()")
    check(
        menu_mid["active"] == "on" and menu_mid["taps"] == 1 and menu_mid["strokes"] == 1
        and menu_mid["lastStyle"] == "menu_click",
        "focus[writing]: moving the pointer never retriggers the menu-button click",
        menu_mid,
    )
    page.mouse.up()
    page.wait_for_timeout(80)
    menu_done = page.evaluate("() => window.KaiSound.stats()")
    check(
        menu_done["active"] == "" and menu_done["ended"] >= 1 and menu_done["lastLevel"] == 0
        and menu_done["taps"] == 1 and menu_done["lastStyle"] == "menu_click" and menu_done["errors"] == 0,
        "focus[writing]: pointerup ends the menu-button click sound state",
        menu_done,
    )
    # Restore the default pen and turn the drawing sound off for the remaining Writing scenarios.
    api("/api/settings", "PUT", {
        "brush_style": "pen", "brush_size": 100, "brush_opacity": 100,
        "draw_sound": False, "draw_sound_style": "soft_wood", "draw_sound_volume": 80,
    })
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    draw_char(page, 0, card["hanzi"][0])
    check(
        page.evaluate(
            """() => {
                const s = window.KaiSound.stats();
                return s.context === false && s.strokes === 0 && s.ended === 0 && s.taps === 0
                    && s.lastVolume === 0 && s.lastStyle === ''
                    && s.loadedStyles.join(',') === 'soft_wood,menu_click'
                    && HD.state.settings.draw_sound === false
                    && HD.state.settings.draw_sound_style === 'soft_wood'
                    && HD.state.settings.draw_sound_volume === 80;
            }"""
        ),
        "focus[writing]: with the drawing sound off (the default), strokes stay silent and no AudioContext is created",
    )
    # Hint reveals one pale stroke on demand.
    page.click("#hint-btn")
    page.wait_for_selector("#cells.has-hint", timeout=5000)
    page.wait_for_function("() => document.querySelectorAll('.cell-hint svg.hint-svg path').length === 1", timeout=3000)
    check(
        page.locator(".cell-hint svg.hint-svg path").count() == 1
        and page.evaluate("() => document.querySelector('#hint-btn').disabled") is True
        and page.locator("#hint-btn").get_attribute("title") == "Все черты подсказки показаны",
        "focus[writing]: hint shows the stroke of single-stroke 一 and disables once all strokes are shown",
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    panel_text = norm(page.locator("#answer-panel").inner_text())
    check(
        text(page, ".answer-hanzi") == card["hanzi"]
        and page.locator("#answer-panel .verdict-row").count() == 0
        and "Ответ показан" not in panel_text,
        "focus[writing]: reveal shows the answer without verdict row or «Ответ показан»",
    )
    check(
        text(page, ".context-hanzi") == card["example"]["hanzi"]
        and text(page, ".context-ru") == card["example"]["ru"],
        "focus[writing]: revealed Writing card shows the context sentence and translation",
    )
    check(
        not page.locator("#say-btn").inner_text().strip(" \n\tR") and "Прослушать" not in text(page, "#say-btn"),
        "focus[writing]: audio button has no text label",
        text(page, "#say-btn"),
    )

    # --- Every Writing/undo action bound to a custom key; old keys go inactive ---
    custom_keys = {
        "hotkey_undo_rating": "alt+z",
        "hotkey_hint": "f2",
        "hotkey_undo_stroke": "ctrl+backspace",
        "hotkey_clear_strokes": "alt+delete",
        "hotkey_replay_strokes": "f4",
    }
    saved_custom = api("/api/settings", "PUT", custom_keys)
    check(
        all(saved_custom.get(key) == value for key, value in custom_keys.items()),
        "focus[writing]: custom Writing/undo hotkeys save via PUT /api/settings",
        {key: saved_custom.get(key) for key in custom_keys},
    )
    focus_start(page)
    page.evaluate(
        """() => {
            if (!window.HanziWriter || window.__kaiReplaySpy) return;
            const orig = window.HanziWriter.create;
            window.__kaiReplayCalls = 0;
            window.HanziWriter.create = function () {
                const writer = orig.apply(this, arguments);
                if (writer && typeof writer.animateCharacter === 'function') {
                    const animate = writer.animateCharacter.bind(writer);
                    writer.animateCharacter = function () {
                        window.__kaiReplayCalls += 1;
                        return animate.apply(null, arguments);
                    };
                }
                return writer;
            };
            window.__kaiReplaySpy = true;
        }"""
    )
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    check(
        text(page, "#hint-btn .tool-key") == "F2"
        and page.locator("#hint-btn").get_attribute("title") == "Показать подсказку по штрихам (F2)"
        and text(page, "#undo-stroke .tool-key") == "Ctrl+Backspace"
        and page.locator("#undo-stroke").get_attribute("title") == "Отменить последний штрих (Ctrl+Backspace)"
        and text(page, "#clear-all .tool-key") == "Alt+Delete"
        and page.locator("#clear-all").get_attribute("title") == "Очистить все клетки (Alt+Delete)"
        and text(page, "#undo-rating kbd.undo-key") == "Alt+Z",
        "focus[writing]: Writing tool buttons and train-bar undo show the configured keycaps and tooltips",
        (
            text(page, "#hint-btn"), page.locator("#undo-stroke").get_attribute("title"),
            page.locator("#clear-all").get_attribute("title"), text(page, "#undo-rating kbd.undo-key"),
        ),
    )
    pin = page.locator("#pinyin-input")
    pin.click()
    page.keyboard.type("y")
    pin.fill("")
    # Drawing on a canvas blurs the pinyin input, so the custom hotkey works
    # immediately after drawing without clicking outside the field.
    draw_char(page, 0, card["hanzi"][0])
    blurred_id = page.evaluate("() => (document.activeElement ? document.activeElement.id : '')")
    check(
        blurred_id != "pinyin-input"
        and page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1,
        "focus[writing]: drawing on a canvas blurs the pinyin field so custom hotkeys apply at once",
        blurred_id,
    )
    page.keyboard.press("h")
    page.wait_for_timeout(150)
    check(
        page.locator("#cells.has-hint").count() == 0
        and page.locator(".cell-hint svg.hint-svg path").count() == 0,
        "focus[writing]: the old H hint key is inactive after hint was rebound to F2",
    )
    page.keyboard.press("F2")
    page.wait_for_selector("#cells.has-hint", timeout=5000)
    page.wait_for_function("() => document.querySelectorAll('.cell-hint svg.hint-svg path').length === 1", timeout=3000)
    check(
        page.locator(".cell-hint svg.hint-svg path").count() == 1
        and page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#hint-btn").get_attribute("title") == "Все черты подсказки показаны",
        "focus[writing]: F2 opens the next hint stroke while the drawn stroke stays",
    )
    page.keyboard.press("Backspace")
    page.wait_for_timeout(150)
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1
        and page.locator("#undo-stroke").is_enabled(),
        "focus[writing]: plain Backspace is inactive after stroke undo was rebound to Ctrl+Backspace",
    )
    page.keyboard.press("Control+Backspace")
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 0
        and page.locator("#undo-stroke").is_disabled()
        and page.locator("#cells.has-hint").count() == 1,
        "focus[writing]: Ctrl+Backspace undoes the last drawn stroke and keeps the hint",
    )
    draw_char(page, 0, card["hanzi"][0])
    page.keyboard.press("Delete")
    page.wait_for_timeout(150)
    check(
        page.locator('.cell-box[data-cell="0"].has-strokes').count() == 1,
        "focus[writing]: plain Delete is inactive after clear was rebound to Alt+Delete",
    )
    page.keyboard.press("Alt+Delete")
    check(
        page.locator(".cell-box.has-strokes").count() == 0
        and page.locator("#clear-all").is_disabled()
        and page.locator("#cells.has-hint").count() == 1,
        "focus[writing]: Alt+Delete clears drawn ink and keeps the hint",
    )
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.wait_for_selector(".writer-box svg", timeout=15000)
    page.wait_for_timeout(900)
    replay_before = page.evaluate("() => window.__kaiReplayCalls || 0")
    page.keyboard.press("p")
    page.wait_for_timeout(200)
    replay_old = page.evaluate("() => window.__kaiReplayCalls || 0")
    page.keyboard.press("F4")
    page.wait_for_timeout(200)
    replay_new = page.evaluate("() => window.__kaiReplayCalls || 0")
    check(
        replay_old == replay_before and replay_new == replay_before + 1,
        "focus[writing]: old P no longer replays strokes; custom F4 replays the stroke order",
        (replay_before, replay_old, replay_new),
    )
    # Good is still E; Alt+Z in the auto-focused empty pinyin field undoes it.
    cards_focus = api("/api/cards?deck_id=1")["cards"]
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", cards_focus[1]["ru"])
    page.wait_for_function("() => document.activeElement && document.activeElement.id === 'pinyin-input'", timeout=3000)
    check(
        page.locator("#undo-rating").is_enabled() and text(page, "#undo-rating kbd.undo-key") == "Alt+Z",
        "focus[writing]: after Good the train-bar undo is enabled and shows the custom Alt+Z keycap",
    )
    page.keyboard.press("Alt+z")
    wait_exact(page, ".prompt-text", card["ru"])
    wait_visible(page, "#answer-panel")
    reviews_custom = db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"]
    check(
        page.locator("#undo-rating").is_disabled() and reviews_custom == 0,
        "focus[writing]: Alt+Z works inside the empty auto-focused pinyin field and removes the review",
        reviews_custom,
    )
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", cards_focus[1]["ru"])
    # The next card focuses its pinyin field after a short delay; wait for it,
    # then click the prompt to move focus outside any text field.
    page.wait_for_function("() => document.activeElement && document.activeElement.id === 'pinyin-input'", timeout=3000)
    page.locator(".prompt-text").click()
    page.wait_for_function("() => !document.activeElement || document.activeElement.id !== 'pinyin-input'", timeout=3000)
    page.keyboard.press("Control+z")
    page.wait_for_timeout(150)
    page.keyboard.press("z")
    page.wait_for_timeout(150)
    check(
        norm(text(page, ".prompt-text")) == cards_focus[1]["ru"]
        and page.locator("#pinyin-input").input_value() == ""
        and page.locator("#undo-rating").is_enabled()
        and db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"] == 1,
        "focus[writing]: old Ctrl+Z and legacy plain Z do nothing after rating undo was rebound to Alt+Z",
        (norm(text(page, ".prompt-text")), page.locator("#pinyin-input").input_value()),
    )
    page.keyboard.press("Alt+z")
    wait_exact(page, ".prompt-text", card["ru"])
    wait_visible(page, "#answer-panel")
    check(
        page.locator("#undo-rating").is_disabled()
        and db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"] == 0,
        "focus[writing]: Alt+Z outside the field undoes the rating back to a clean card",
    )

    # --- Legacy plain Z alias is off while another action owns Z ---
    claimed_z = api("/api/settings", "PUT", {
        "hotkey_undo_rating": "ctrl+z",
        "hotkey_hint": "h",
        "hotkey_undo_stroke": "backspace",
        "hotkey_clear_strokes": "delete",
        "hotkey_replay_strokes": "p",
        "hotkey_sentence": "z",
    })
    check(
        claimed_z.get("hotkey_sentence") == "z" and claimed_z.get("hotkey_undo_rating") == "ctrl+z"
        and claimed_z.get("hotkey_hint") == "h" and claimed_z.get("hotkey_undo_stroke") == "backspace",
        "focus[writing]: Z can be assigned to sentence audio while undo stays on Ctrl+Z",
        {key: claimed_z.get(key) for key in ("hotkey_sentence", "hotkey_undo_rating")},
    )
    focus_start(page)
    focus_open_deck(page, "writing")
    wait_exact(page, ".prompt-text", card["ru"])
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    page.keyboard.press("e")
    wait_exact(page, ".prompt-text", cards_focus[1]["ru"])
    page.wait_for_function("() => document.activeElement && document.activeElement.id === 'pinyin-input'", timeout=3000)
    page.locator(".prompt-text").click()
    page.wait_for_function("() => !document.activeElement || document.activeElement.id !== 'pinyin-input'", timeout=3000)
    page.keyboard.press("z")
    page.wait_for_timeout(150)
    check(
        norm(text(page, ".prompt-text")) == cards_focus[1]["ru"]
        and page.locator("#pinyin-input").input_value() == ""
        and page.locator("#undo-rating").is_enabled(),
        "focus[writing]: plain Z no longer undoes a rating when Z is assigned to sentence audio",
        (norm(text(page, ".prompt-text")), page.locator("#pinyin-input").input_value()),
    )
    page.keyboard.press("Control+z")
    wait_exact(page, ".prompt-text", card["ru"])
    wait_visible(page, "#answer-panel")
    check(
        db_query("SELECT COUNT(*) AS n FROM reviews WHERE mode = 'writing'")[0]["n"] == 0,
        "focus[writing]: Ctrl+Z still undoes the rating while sentence audio owns plain Z",
    )


def focus_settings(page, state):
    log("  focus[settings] -> " + BASE)
    focus_start(page)
    nav(page, "settings")
    wait_visible(page, "#settings-form")
    check(
        page.locator('meta[name="kai-version"]').get_attribute("content") == "1.4.3"
        and text(page, "#settings-version") == "Kai · версия 1.4.3",
        "focus[settings]: app version 1.4.3 is shown",
    )
    check(
        page.locator("#settings-save").count() == 0
        and norm(text(page, "#settings-auto-note")) == "Изменения сохраняются автоматически"
        and page.locator("#set-context-spoiler").count() == 1
        and page.locator("#set-context-spoiler-pinyin").count() == 1
        and not page.locator("#set-context-spoiler").is_checked()
        and not page.locator("#set-context-spoiler-pinyin").is_checked(),
        "focus[settings]: auto-save note, both spoiler switches off, no Save button",
    )
    check(
        page.locator("#set-auto-update").count() == 1
        and not page.locator("#set-auto-update").is_checked()
        and page.locator("#update-panel").count() == 1
        and text(page, "#update-current") == "1.4.3"
        and text(page, "#update-platform") == "Windows",
        "focus[settings]: update panel, auto-update switch off and version 1.4.3 are shown",
    )
    page.click("#update-check-btn")
    page.wait_for_function(
        "() => document.querySelector('#update-status').textContent.includes('Доступна новая версия Kai 9.9.9')",
        timeout=15000,
    )
    check(
        norm(text(page, "#update-status")) == "Доступна новая версия Kai 9.9.9 · 2026-12-29."
        and page.locator('#update-actions a[data-update-action="release"]').get_attribute("href") == UPDATE_FEED_RELEASE_URL
        and page.locator('#update-actions a[data-update-action="release"]').inner_text().strip() == "Открыть релиз на GitHub",
        "focus[settings]: update check reports release 9.9.9 with a GitHub release link",
        norm(text(page, "#update-status")),
    )
    check_update_panel_states(page, "focus[settings]")
    page.check("#set-context-spoiler")
    expected = settings_with(context_spoiler=True)
    check(wait_settings(expected) == expected, "focus[settings]: translation spoiler switch auto-saves")
    page.check("#set-context-spoiler-pinyin")
    expected = settings_with(context_spoiler=True, context_spoiler_pinyin=True)
    check(wait_settings(expected) == expected, "focus[settings]: pinyin spoiler switch auto-saves independently")
    wait_visible(page, "#settings-success")
    check(text(page, "#settings-success") == "Сохранено.", "focus[settings]: auto-save shows «Сохранено.»")
    # Auto-update: switch auto-saves and a page reload performs the startup check.
    page.check("#set-auto-update")
    expected = settings_with(context_spoiler=True, context_spoiler_pinyin=True, auto_update=True)
    check(wait_settings(expected) == expected, "focus[settings]: auto-update switch auto-saves")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector('#top-status[data-state="ready"]', timeout=30000)
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('.toast')).some(t => t.textContent.includes('Доступна новая версия Kai 9.9.9'))",
        timeout=15000,
    )
    nav(page, "settings")
    wait_visible(page, "#update-panel")
    check(
        page.locator("#set-auto-update").is_checked()
        and "Доступна новая версия Kai 9.9.9" in text(page, "#update-status"),
        "focus[settings]: auto-update checks for a new release at startup when enabled",
        (page.locator("#set-auto-update").is_checked(), text(page, "#update-status")),
    )
    page.uncheck("#set-auto-update")
    expected = settings_with(context_spoiler=True, context_spoiler_pinyin=True)
    check(
        wait_settings(expected) == expected,
        "focus[settings]: auto-update switch turns off and saves",
        api("/api/settings"),
    )
    page.select_option("#set-font", "georgia")
    page.select_option("#set-theme", "blue")
    page.select_option("#set-example-rate", "0.5")
    page.select_option("#set-order", "forward")
    expected = settings_with(
        context_spoiler=True, context_spoiler_pinyin=True, font="georgia", theme="blue",
        example_rate=0.5, card_order="forward",
    )
    check(wait_settings(expected) == expected, "focus[settings]: font, theme, rate and order auto-save")
    check(
        "Georgia" in page.evaluate("getComputedStyle(document.body).fontFamily")
        and page.evaluate("document.documentElement.dataset.theme") == "blue",
        "focus[settings]: font and theme apply immediately without a Save button",
    )
    page.click("#settings-defaults")
    check(wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS, "focus[settings]: defaults reset and save automatically")
    check(
        page.locator("#set-font").input_value() == "bahnschrift"
        and page.locator("#set-theme").input_value() == "violet"
        and not page.locator("#set-context-spoiler").is_checked()
        and not page.locator("#set-context-spoiler-pinyin").is_checked(),
        "focus[settings]: defaults reset both spoiler switches and selects",
    )

    # --- Writing section: zoom (up to 300%), exact fullscreen size, a
    # font-style brush <select> with ten brushes (Перо + nine Krita 4 presets)
    # and a per-brush 100% scale, thickness 20..400%, opacity 1..100%,
    # brush colour (4 presets + free palette), brush preview, auto-pronounce.
    valid_styles = [
        "pen", "wet_bristles_rough", "wet_bristles", "charcoal_pencil_thin",
        "chalk_soft", "chalk_grainy", "dry_textured_creases", "dry_brushing",
        "bristles_5_flat", "bristles_4_glaze",
    ]
    brush_labels = [
        "Перо", "Wet Bristles Rough", "Wet Bristles", "Charcoal Pencil Thin",
        "Chalk Soft", "Chalk Grainy", "Dry Textured Creases", "Dry Brushing",
        "Bristles-5 Flat", "Bristles-4 Glaze",
    ]
    writing_controls = page.evaluate(
        """() => {
            const zoom = document.querySelector('#set-write-zoom');
            const fullscreen = document.querySelector('#set-write-fullscreen-size');
            const swatches = Array.from(document.querySelectorAll('#brush-swatches [data-brush-color]'));
            const custom = document.querySelector('#set-brush-color-custom');
            const customLabel = document.querySelector('#brush-custom');
            const colorValue = document.querySelector('#brush-color-value');
            const canvas = document.querySelector('#brush-preview');
            const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
            let painted = 0, opaque = 0, previewEdge = 0;
            for (let i = 0; i < data.length; i += 4) {
                const p = i / 4;
                const x = p % canvas.width, y = (p / canvas.width) | 0;
                if (data[i + 3] > 0) {
                    painted += 1;
                    if (data[i + 3] === 255) opaque += 1;
                    if (x <= 2 || x >= canvas.width - 3 || y <= 2 || y >= canvas.height - 3) previewEdge += 1;
                }
            }
            const attr = (sel) => {
                const el = document.querySelector(sel);
                return el ? {
                    type: el.type, min: el.min, max: el.max, step: el.step, value: el.value,
                    inputmode: el.getAttribute('inputmode'),
                } : null;
            };
            const styleSelect = document.querySelector('#set-brush-style');
            const brushRow = styleSelect ? styleSelect.closest('.setting-row') : null;
            const brushLabel = brushRow ? brushRow.querySelector('.setting-label') : null;
            const soundToggle = document.querySelector('#set-draw-sound');
            const soundRow = soundToggle ? soundToggle.closest('.setting-row') : null;
            const soundLabel = soundRow ? soundRow.querySelector('.setting-label') : null;
            const soundVolumeRange = document.querySelector('#set-draw-sound-volume');
            const soundVolumeRow = soundVolumeRange ? soundVolumeRange.closest('.setting-row') : null;
            const soundVolumeLabel = soundVolumeRow ? soundVolumeRow.querySelector('.setting-label') : null;
            const soundStyleSelect = document.querySelector('#set-draw-sound-style');
            const soundStyleRow = soundStyleSelect ? soundStyleSelect.closest('.setting-row') : null;
            const soundStyleLabel = soundStyleRow ? soundStyleRow.querySelector('.setting-label') : null;
            return {
                headings: Array.from(document.querySelectorAll('#settings-form .settings-heading')).map(el => el.textContent.trim()),
                zoomValues: Array.from(zoom.options).map(o => o.value),
                zoomLabels: Array.from(zoom.options).map(o => o.textContent.trim()),
                zoomValue: zoom.value,
                fullscreenValues: Array.from(fullscreen.options).map(o => o.value),
                fullscreenLabels: Array.from(fullscreen.options).map(o => o.textContent.trim()),
                fullscreenValue: fullscreen.value,
                styleSelects: document.querySelectorAll('#set-brush-style').length,
                styleTag: styleSelect ? styleSelect.tagName.toLowerCase() : '',
                styleClass: styleSelect ? styleSelect.className : '',
                styleInWrap: !!(styleSelect && styleSelect.parentElement
                    && styleSelect.parentElement.classList.contains('select-wrap')
                    && styleSelect.parentElement.querySelector('svg')),
                styleValue: styleSelect ? styleSelect.value : '',
                styleOptions: styleSelect ? Array.from(styleSelect.options).map(o => o.value) : [],
                styleLabels: styleSelect ? Array.from(styleSelect.options).map(o => o.textContent.trim()) : [],
                styleRowLabel: brushLabel ? brushLabel.childNodes[0].textContent.trim() : '',
                styleHintClass: brushLabel && brushLabel.querySelector('#brush-style-hint')
                    ? brushLabel.querySelector('#brush-style-hint').className : '',
                brushTiles: document.querySelectorAll('#brush-styles .brush-style-tile, .brush-style-tile, [data-brush-style]').length,
                brushStyles: Array.from(window.HD.BRUSH_STYLES || []).map(item => ({key: item.key, label: item.label, baseSize: item.baseSize})),
                defaultBrushStyle: window.HD.DEFAULT_BRUSH_STYLE,
                effectiveSizes: (window.HD.BRUSH_STYLES || []).map(item => window.HD.effectiveBrushSize(item.key, 100)),
                effectiveSizes400: (window.HD.BRUSH_STYLES || []).map(item => window.HD.effectiveBrushSize(item.key, 400)),
                sizeMin: window.HD.BRUSH_SIZE_MIN, sizeMax: window.HD.BRUSH_SIZE_MAX, sizeDefault: window.HD.DEFAULT_BRUSH_SIZE,
                opacityMin: window.HD.BRUSH_OPACITY_MIN, opacityMax: window.HD.BRUSH_OPACITY_MAX,
                opacityDefault: window.HD.DEFAULT_BRUSH_OPACITY,
                hint: (document.querySelector('#brush-style-hint') || {}).textContent || '',
                sizeRange: attr('#set-brush-size'),
                sizeNum: attr('#set-brush-size-num'),
                opacityRange: attr('#set-brush-opacity'),
                opacityNum: attr('#set-brush-opacity-num'),
                sizeLabel: ((document.querySelector('label[for="set-brush-size"]') || {}).textContent || ''),
                opacityLabel: ((document.querySelector('label[for="set-brush-opacity"]') || {}).textContent || ''),
                previewLabel: (document.querySelector('.brush-preview-row .setting-label') || {}).textContent || '',
                swatches: swatches.map(s => s.dataset.brushColor),
                activeSwatch: swatches.filter(s => s.getAttribute('aria-checked') === 'true').map(s => s.dataset.brushColor),
                customType: custom ? custom.type : '',
                customValue: custom ? custom.value : '',
                customLabelText: customLabel ? customLabel.innerText.trim() : '',
                customActive: customLabel ? customLabel.classList.contains('is-active') : null,
                colorValue: colorValue ? colorValue.textContent.trim() : '',
                previewPainted: painted,
                previewOpaque: opaque,
                previewEdge,
                soundCount: document.querySelectorAll('#set-draw-sound').length,
                soundTag: soundToggle ? soundToggle.tagName.toLowerCase() : '',
                soundClass: soundToggle ? soundToggle.className : '',
                soundType: soundToggle ? soundToggle.type : '',
                soundRole: soundToggle ? soundToggle.getAttribute('role') : '',
                soundChecked: soundToggle ? soundToggle.checked : null,
                soundInWrap: !!(soundToggle && soundToggle.parentElement
                    && soundToggle.parentElement.classList.contains('select-wrap')),
                soundRowLabel: soundLabel ? soundLabel.childNodes[0].textContent.trim() : '',
                soundHintClass: soundLabel && soundLabel.querySelector('#draw-sound-hint')
                    ? soundLabel.querySelector('#draw-sound-hint').className : '',
                soundHint: (document.querySelector('#draw-sound-hint') || {}).textContent || '',
                soundVolumeRange: attr('#set-draw-sound-volume'),
                soundVolumeNum: attr('#set-draw-sound-volume-num'),
                soundVolumeLabel: soundVolumeLabel ? soundVolumeLabel.textContent : '',
                soundVolumeInControl: !!(soundVolumeRange && soundVolumeRange.parentElement
                    && soundVolumeRange.parentElement.classList.contains('brush-range-control')),
                soundVolumeUnit: soundVolumeRange && soundVolumeRange.parentElement
                    ? (soundVolumeRange.parentElement.querySelector('.brush-range-unit') || {}).textContent || '' : '',
                soundStyleCount: document.querySelectorAll('#set-draw-sound-style').length,
                soundStyleTag: soundStyleSelect ? soundStyleSelect.tagName.toLowerCase() : '',
                soundStyleClass: soundStyleSelect ? soundStyleSelect.className : '',
                soundStyleInWrap: !!(soundStyleSelect && soundStyleSelect.parentElement
                    && soundStyleSelect.parentElement.classList.contains('select-wrap')
                    && soundStyleSelect.parentElement.querySelector('svg')),
                soundStyleValue: soundStyleSelect ? soundStyleSelect.value : '',
                soundStyleOptions: soundStyleSelect ? Array.from(soundStyleSelect.options).map(o => o.value) : [],
                soundStyleLabels: soundStyleSelect ? Array.from(soundStyleSelect.options).map(o => o.textContent.trim()) : [],
                soundStyleRowLabel: soundStyleLabel ? soundStyleLabel.childNodes[0].textContent.trim() : '',
                soundStyleHintClass: soundStyleLabel && soundStyleLabel.querySelector('#draw-sound-style-hint')
                    ? soundStyleLabel.querySelector('#draw-sound-style-hint').className : '',
                soundStyleHint: (document.querySelector('#draw-sound-style-hint') || {}).textContent || '',
                soundRetiredNames: !Array.isArray(window.HD.DRAW_SOUNDS) && !window.HD.drawSoundByKey,
                defaultDrawSound: window.HD.DEFAULT_DRAW_SOUND,
                defaultDrawSoundStyle: window.HD.DEFAULT_DRAW_SOUND_STYLE,
                drawSoundStyles: Array.isArray(window.HD.DRAW_SOUND_STYLES)
                    ? window.HD.DRAW_SOUND_STYLES.map(item => item.key) : [],
                defaultDrawSoundVolume: window.HD.DEFAULT_DRAW_SOUND_VOLUME,
                drawSoundVolumeMin: window.HD.DRAW_SOUND_VOLUME_MIN,
                drawSoundVolumeMax: window.HD.DRAW_SOUND_VOLUME_MAX,
                soundStats: window.KaiSound ? window.KaiSound.stats() : null,
                autoPronounce: document.querySelector('#set-auto-pronounce').checked,
                inCellZoomControls: document.querySelectorAll('#zoom-out, #zoom-in, #zoom-value').length,
            };
        }"""
    )
    base_sizes = [125, 20, 20, 450, 15, 15, 15, 40, 30, 30]
    check(
        "Письмо" in writing_controls["headings"]
        and writing_controls["zoomValues"] == ["100", "125", "150", "175", "200", "225", "250", "275", "300"]
        and writing_controls["zoomValue"] == "100"
        and writing_controls["zoomLabels"][-1] == "300% — максимальный"
        and writing_controls["fullscreenValues"] == ["0", "800", "1000", "1200", "1400", "1600"]
        and writing_controls["fullscreenLabels"] == [
            "По размеру экрана", "800 × 800 px", "1000 × 1000 px", "1200 × 1200 px", "1400 × 1400 px", "1600 × 1600 px",
        ]
        and writing_controls["fullscreenValue"] == "0"
        and writing_controls["styleSelects"] == 1
        and writing_controls["styleTag"] == "select" and writing_controls["styleClass"] == "select-input"
        and writing_controls["styleInWrap"]
        and writing_controls["styleValue"] == "pen"
        and writing_controls["styleOptions"] == valid_styles
        and writing_controls["styleLabels"] == brush_labels
        and writing_controls["styleRowLabel"] == "Кисть"
        and writing_controls["styleHintClass"] == "setting-hint"
        and writing_controls["brushTiles"] == 0
        and writing_controls["brushStyles"] == [
            {"key": k, "label": l, "baseSize": b}
            for k, l, b in zip(valid_styles, brush_labels, base_sizes)
        ]
        and writing_controls["defaultBrushStyle"] == "pen"
        and all(abs(a - b) < 1e-9 for a, b in zip(writing_controls["effectiveSizes"], base_sizes))
        and all(abs(a - b * 4) < 1e-9 for a, b in zip(writing_controls["effectiveSizes400"], base_sizes))
        and (writing_controls["sizeMin"], writing_controls["sizeMax"], writing_controls["sizeDefault"]) == (20, 400, 100)
        and (writing_controls["opacityMin"], writing_controls["opacityMax"], writing_controls["opacityDefault"]) == (1, 100, 100)
        and writing_controls["hint"] == "Лёгкая линия с нажимом — прежнее перо Kai"
        and writing_controls["sizeRange"] == {"type": "range", "min": "20", "max": "400", "step": "1", "value": "100", "inputmode": None}
        and writing_controls["sizeNum"] == {"type": "number", "min": "20", "max": "400", "step": "1", "value": "100", "inputmode": "numeric"}
        and writing_controls["opacityRange"] == {"type": "range", "min": "1", "max": "100", "step": "1", "value": "100", "inputmode": None}
        and writing_controls["opacityNum"] == {"type": "number", "min": "1", "max": "100", "step": "1", "value": "100", "inputmode": "numeric"}
        and "Толщина кисти" in norm(writing_controls["sizeLabel"])
        and "От 20% до 400%" in norm(writing_controls["sizeLabel"])
        and "100% — стандартный размер выбранной кисти" in norm(writing_controls["sizeLabel"])
        and "krita" not in norm(writing_controls["sizeLabel"]).casefold()
        and "opacity" not in norm(writing_controls["sizeLabel"]).casefold()
        and "Непрозрачность кисти" in norm(writing_controls["opacityLabel"])
        and "От 1% до 100%" in norm(writing_controls["opacityLabel"])
        and "krita" not in norm(writing_controls["opacityLabel"]).casefold()
        and "opacity" not in norm(writing_controls["opacityLabel"]).casefold()
        and writing_controls["previewLabel"] == "Предпросмотр кисти"
        and writing_controls["swatches"] == ["#ece9f4", "#f2c14e", "#ff7a6b", "#5cc8ff"]
        and writing_controls["activeSwatch"] == ["#ece9f4"]
        and writing_controls["customType"] == "color"
        and writing_controls["customValue"] == "#ece9f4"
        and writing_controls["customLabelText"] == "Свой цвет"
        and not writing_controls["customActive"]
        and writing_controls["colorValue"] == "#ECE9F4"
        and writing_controls["previewPainted"] > 100
        and writing_controls["previewOpaque"] / max(1, writing_controls["previewPainted"]) > 0.75
        and writing_controls["previewEdge"] == 0
        and writing_controls["soundCount"] == 1
        and writing_controls["soundTag"] == "input" and writing_controls["soundClass"] == "switch-input"
        and writing_controls["soundType"] == "checkbox" and writing_controls["soundRole"] == "switch"
        and writing_controls["soundChecked"] is False
        and not writing_controls["soundInWrap"]
        and writing_controls["soundRowLabel"] == "Звук рисования"
        and writing_controls["soundHintClass"] == "setting-hint"
        and writing_controls["soundHint"] == "Короткий щелчок при нажатии на клетку (по умолчанию выключен)"
        and writing_controls["soundStyleCount"] == 1
        and writing_controls["soundStyleTag"] == "select" and writing_controls["soundStyleClass"] == "select-input"
        and writing_controls["soundStyleInWrap"]
        and writing_controls["soundStyleValue"] == "soft_wood"
        and writing_controls["soundStyleOptions"] == ["soft_wood", "menu_click"]
        and writing_controls["soundStyleLabels"] == ["Мягкий деревянный клик", "Щелчок кнопки меню"]
        and writing_controls["soundStyleRowLabel"] == "Звук нажатия"
        and writing_controls["soundStyleHintClass"] == "setting-hint"
        and writing_controls["soundStyleHint"] == "Мягкий деревянный щелчок от zenosounds (по умолчанию)"
        and writing_controls["soundRetiredNames"]
        and writing_controls["defaultDrawSound"] is False
        and writing_controls["defaultDrawSoundStyle"] == "soft_wood"
        and writing_controls["drawSoundStyles"] == ["soft_wood", "menu_click"]
        and writing_controls["defaultDrawSoundVolume"] == 80
        and writing_controls["soundVolumeRange"] == {"type": "range", "min": "0", "max": "100", "step": "1", "value": "80", "inputmode": None}
        and writing_controls["soundVolumeNum"] == {"type": "number", "min": "0", "max": "100", "step": "1", "value": "80", "inputmode": "numeric"}
        and "Громкость звука рисования" in norm(writing_controls["soundVolumeLabel"])
        and "От 0% до 100%" in norm(writing_controls["soundVolumeLabel"])
        and writing_controls["soundVolumeInControl"]
        and writing_controls["soundVolumeUnit"] == "%"
        and writing_controls["drawSoundVolumeMin"] == 0 and writing_controls["drawSoundVolumeMax"] == 100
        and writing_controls["soundStats"] and not writing_controls["soundStats"]["context"]
        and writing_controls["soundStats"]["loaded"]
        and writing_controls["soundStats"]["loadedStyles"] == ["soft_wood", "menu_click"]
        and not writing_controls["autoPronounce"],
        "focus[settings]: «Письмо» has zoom to 300%, exact fullscreen size, a font-style brush select (Перо + 9 Krita) with per-brush 100% scales, thickness/opacity sliders without Krita wording, four preset colours, a colour palette, a painted pen preview, an off-by-default drawing-sound switch, a select with the two bundled sounds (soft wood or menu click) and a 0-100% volume slider/number defaulting to 80%, both preloaded without an AudioContext, and auto-pronounce off",
        writing_controls,
    )
    check(
        page.locator("#set-auto-pronounce").count() == 1
        and norm(text(page, 'label[for="set-auto-pronounce"]')).startswith("Автоматически озвучивать слово после показа ответа"),
        "focus[settings]: auto-pronounce switch is labelled as playing the word after the answer is shown",
    )
    # Retired styles from 1.4.2 and unknown brush values are rejected by the API.
    for retired_style in ("calligraphy", "fountain", "standard", "watercolor", "ordinary", "ink"):
        retired_status, retired_body = api_raw("/api/settings", "PUT", {"brush_style": retired_style})
        check(
            retired_status == 400 and retired_body == {"error": "Стиль кисти: выберите значение из списка."}
            and api("/api/settings") == DEFAULT_SETTINGS,
            "focus[settings]: the API rejects the retired style " + retired_style + " and keeps defaults",
            (retired_status, retired_body),
        )
    for bad_size in (19, 401, 0, "100", 100.5):
        bad_status, bad_body = api_raw("/api/settings", "PUT", {"brush_size": bad_size})
        check(
            bad_status == 400 and bad_body == {"error": "Толщина кисти: целое число от 20 до 400%."}
            and api("/api/settings") == DEFAULT_SETTINGS,
            "focus[settings]: the API rejects invalid brush_size " + repr(bad_size),
            (bad_status, bad_body),
        )
    for bad_opacity in (0, 101, -5, "50", 50.5):
        bad_status, bad_body = api_raw("/api/settings", "PUT", {"brush_opacity": bad_opacity})
        check(
            bad_status == 400 and bad_body == {"error": "Непрозрачность кисти: целое число от 1 до 100%."}
            and api("/api/settings") == DEFAULT_SETTINGS,
            "focus[settings]: the API rejects invalid brush_opacity " + repr(bad_opacity),
            (bad_status, bad_body),
        )
    for style in valid_styles:
        saved_style = api("/api/settings", "PUT", {"brush_style": "  " + style.upper() + "  "})
        check(
            saved_style.get("brush_style") == style,
            "focus[settings]: the API accepts brush_style " + style + " case-insensitively",
            saved_style.get("brush_style"),
        )
    check(
        api("/api/settings", "PUT", {"brush_style": "pen", "brush_size": 100, "brush_opacity": 100}) == DEFAULT_SETTINGS,
        "focus[settings]: brush style, size and opacity boundaries restore to defaults",
    )

    def set_range(selector, value):
        page.evaluate(
            """([sel, v]) => {
                const el = document.querySelector(sel);
                el.value = String(v);
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
            }""",
            [selector, value],
        )

    def set_num(selector, value):
        page.fill(selector, str(value))
        page.locator(selector).dispatch_event("change")

    # Drawing sound: a bundled click played once on pointerdown, off by
    # default, with a select of the two bundled sounds and an integer 0..100%
    # volume. Every control auto-saves without creating an AudioContext or
    # playing anything in Settings.
    sound_hint = "Короткий щелчок при нажатии на клетку (по умолчанию выключен)"
    check(
        not page.locator("#set-draw-sound").is_checked()
        and page.locator("#set-draw-sound").get_attribute("role") == "switch"
        and page.locator("#set-draw-sound-style").input_value() == "soft_wood"
        and page.eval_on_selector_all("#set-draw-sound-style option", "els => els.map(e => e.value)") == ["soft_wood", "menu_click"]
        and text(page, "#draw-sound-style-hint") == "Мягкий деревянный щелчок от zenosounds (по умолчанию)"
        and text(page, "#draw-sound-hint") == sound_hint,
        "focus[settings]: drawing sound is an off-by-default switch with a chooser of the two bundled clicks (soft wood by default)",
    )
    page.check("#set-draw-sound")
    expected_on = settings_with(draw_sound=True)
    check(
        wait_settings(expected_on) == expected_on
        and page.locator("#set-draw-sound").is_checked()
        and text(page, "#draw-sound-hint") == sound_hint,
        "focus[settings]: turning the drawing sound switch on auto-saves",
        (api("/api/settings"), text(page, "#draw-sound-hint")),
    )
    page.uncheck("#set-draw-sound")
    expected_off = settings_with(draw_sound=False)
    check(
        wait_settings(expected_off) == expected_off
        and not page.locator("#set-draw-sound").is_checked(),
        "focus[settings]: turning the drawing sound switch off auto-saves",
        api("/api/settings"),
    )
    # Choosing the second bundled click auto-saves, updates its hint, and the
    # API accepts both names case-insensitively while rejecting unknown ones.
    page.select_option("#set-draw-sound-style", "menu_click")
    expected_menu = settings_with(draw_sound=False, draw_sound_style="menu_click")
    check(
        wait_settings(expected_menu) == expected_menu
        and page.locator("#set-draw-sound-style").input_value() == "menu_click"
        and text(page, "#draw-sound-style-hint") == "Короткий щелчок кнопки меню от Christopherderp (CC0)",
        "focus[settings]: selecting the menu-button click auto-saves and shows its hint",
        (api("/api/settings"), text(page, "#draw-sound-style-hint")),
    )
    for bad_style in ("wood", "chalk", "sleep", "menu", "", "   ", None, 0, 1, True, ["menu_click"], {"style": "menu_click"}):
        bad_status, bad_body = api_raw("/api/settings", "PUT", {"draw_sound_style": bad_style})
        check(
            bad_status == 400
            and bad_body == {"error": "Звук нажатия: выберите значение из списка."}
            and api("/api/settings") == expected_menu,
            "focus[settings]: the API rejects invalid draw_sound_style " + repr(bad_style),
            (bad_status, bad_body),
        )
    for style in ("soft_wood", "menu_click"):
        saved_style = api("/api/settings", "PUT", {"draw_sound_style": "  " + style.upper() + "  "})
        check(
            saved_style.get("draw_sound_style") == style and saved_style.get("draw_sound") is False,
            "focus[settings]: the API accepts draw_sound_style " + style + " case-insensitively",
            saved_style.get("draw_sound_style"),
        )
    page.select_option("#set-draw-sound-style", "soft_wood")
    check(
        wait_settings(expected_off) == expected_off
        and page.locator("#set-draw-sound-style").input_value() == "soft_wood"
        and text(page, "#draw-sound-style-hint") == "Мягкий деревянный щелчок от zenosounds (по умолчанию)",
        "focus[settings]: selecting the soft wood click again restores the default sound and hint",
        (api("/api/settings"), text(page, "#draw-sound-style-hint")),
    )
    for bad_sound in ("on", "off", "chalk", "music", "", None, 0, 1, ["on"], {"on": True}):
        bad_status, bad_body = api_raw("/api/settings", "PUT", {"draw_sound": bad_sound})
        check(
            bad_status == 400
            and bad_body == {"error": "Настройка звука рисования принимает только значение «включено» или «выключено»."}
            and api("/api/settings") == expected_off,
            "focus[settings]: the API rejects invalid draw_sound " + repr(bad_sound),
            (bad_status, bad_body),
        )
    for bad_volume in (-1, 101, 50.5, "50", "", None, True, [50], {"volume": 50}):
        bad_status, bad_body = api_raw("/api/settings", "PUT", {"draw_sound_volume": bad_volume})
        check(
            bad_status == 400
            and bad_body == {"error": "Громкость звука рисования: целое число от 0 до 100%."}
            and api("/api/settings") == expected_off,
            "focus[settings]: the API rejects invalid draw_sound_volume " + repr(bad_volume),
            (bad_status, bad_body),
        )
    for volume in (0, 1, 80, 100):
        saved_volume = api("/api/settings", "PUT", {"draw_sound_volume": volume})
        check(
            saved_volume.get("draw_sound_volume") == volume
            and saved_volume.get("draw_sound") is False,
            "focus[settings]: the API accepts draw_sound_volume " + str(volume),
            saved_volume.get("draw_sound_volume"),
        )
    check(
        api("/api/settings", "PUT", {"draw_sound_volume": 80}) == expected_off,
        "focus[settings]: volume boundaries restore to the default 80%",
    )
    # Volume slider + number input stay in sync and auto-save (35% / 60%).
    set_range("#set-draw-sound-volume", 35)
    expected_volume_35 = settings_with(draw_sound=False, draw_sound_volume=35)
    check(
        wait_settings(expected_volume_35) == expected_volume_35,
        "focus[settings]: drawing-sound volume slider 35% auto-saves",
        api("/api/settings"),
    )
    volume_ui = page.evaluate(
        """() => ({
            range: document.querySelector('#set-draw-sound-volume').value,
            num: document.querySelector('#set-draw-sound-volume-num').value,
        })"""
    )
    check(
        volume_ui == {"range": "35", "num": "35"},
        "focus[settings]: changing the drawing-sound volume slider updates the number field",
        volume_ui,
    )
    set_num("#set-draw-sound-volume-num", 60)
    expected_volume_60 = settings_with(draw_sound=False, draw_sound_volume=60)
    check(
        wait_settings(expected_volume_60) == expected_volume_60,
        "focus[settings]: drawing-sound volume number input 60% auto-saves",
        api("/api/settings"),
    )
    volume_ui = page.evaluate(
        """() => ({
            range: document.querySelector('#set-draw-sound-volume').value,
            num: document.querySelector('#set-draw-sound-volume-num').value,
        })"""
    )
    check(
        volume_ui == {"range": "60", "num": "60"},
        "focus[settings]: changing the drawing-sound volume number field updates the slider",
        volume_ui,
    )
    set_num("#set-draw-sound-volume-num", 101)
    wait_visible(page, "#settings-error")
    check(
        norm(text(page, "#settings-error")) == "Громкость звука рисования: целое число от 0 до 100%."
        and api("/api/settings") == expected_volume_60,
        "focus[settings]: drawing-sound volume 101% is rejected in the UI with the 0..100% error and not saved",
        norm(text(page, "#settings-error")),
    )
    set_num("#set-draw-sound-volume-num", 60)
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(
        wait_settings(expected_volume_60) == expected_volume_60,
        "focus[settings]: valid drawing-sound volume restores the controls",
    )
    # Restore the default 80% before the remaining Writing checks.
    set_range("#set-draw-sound-volume", 80)
    check(
        wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS
        and page.locator("#set-draw-sound-volume").input_value() == "80"
        and page.locator("#set-draw-sound-volume-num").input_value() == "80",
        "focus[settings]: restoring 80% brings the sound controls back to defaults",
        api("/api/settings"),
    )
    check(
        page.evaluate(
            """() => {
                const s = window.KaiSound.stats();
                return s.context === false && s.loaded && s.loadedStyles.join(',') === 'soft_wood,menu_click'
                    && s.strokes === 0 && s.taps === 0 && s.lastVolume === 0 && s.lastStyle === '';
            }"""
        ),
        "focus[settings]: toggling the drawing sound, choosing a sound and changing volume never creates an AudioContext or plays before drawing",
    )
    page.select_option("#set-write-zoom", "300")
    page.select_option("#set-write-fullscreen-size", "1000")
    page.click('#brush-swatches [data-brush-color="#f2c14e"]')
    page.check("#set-auto-pronounce")
    expected = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="pen", brush_size=100, brush_opacity=100,
        brush_color="#f2c14e", auto_pronounce=True,
    )
    check(
        wait_settings(expected) == expected,
        "focus[settings]: zoom 300%, fullscreen size 1000, pen defaults at 100%/100%, pen colour and auto-pronounce auto-save",
        api("/api/settings"),
    )

    def preview_info():
        return page.evaluate(
            """() => {
                const canvas = document.querySelector('#brush-preview');
                const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
                let painted = 0, opaque = 0, alphaSum = 0, gold = 0, sky = 0, edge = 0;
                for (let i = 0; i < data.length; i += 4) {
                    if (data[i + 3] > 0) {
                        const p = i / 4;
                        const x = p % canvas.width, y = (p / canvas.width) | 0;
                        painted += 1;
                        alphaSum += data[i + 3];
                        if (data[i + 3] === 255) opaque += 1;
                        if (x <= 2 || x >= canvas.width - 3 || y <= 2 || y >= canvas.height - 3) edge += 1;
                        if (Math.abs(data[i] - 242) <= 24 && Math.abs(data[i + 1] - 193) <= 24 && Math.abs(data[i + 2] - 78) <= 32) gold += 1;
                        if (Math.abs(data[i] - 92) <= 24 && Math.abs(data[i + 1] - 200) <= 24 && Math.abs(data[i + 2] - 255) <= 32) sky += 1;
                    }
                }
                return {painted, opaque, alphaSum, gold, sky, edge, width: canvas.width, height: canvas.height};
            }"""
        )

    brush_ui = page.evaluate(
        """() => {
            const swatches = Array.from(document.querySelectorAll('#brush-swatches [data-brush-color]'));
            const custom = document.querySelector('#set-brush-color-custom');
            const customLabel = document.querySelector('#brush-custom');
            const canvas = document.querySelector('#brush-preview');
            const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
            let painted = 0, gold = 0;
            for (let i = 0; i < data.length; i += 4) {
                if (data[i + 3] > 0) {
                    painted += 1;
                    if (Math.abs(data[i] - 242) <= 24 && Math.abs(data[i + 1] - 193) <= 24 && Math.abs(data[i + 2] - 78) <= 32) gold += 1;
                }
            }
            return {
                active: swatches.filter(s => s.getAttribute('aria-checked') === 'true').map(s => s.dataset.brushColor),
                goldClass: swatches.find(s => s.dataset.brushColor === '#f2c14e').classList.contains('is-active'),
                customActive: customLabel.classList.contains('is-active'),
                customValue: custom.value,
                hex: document.querySelector('#brush-color-value').textContent.trim(),
                painted, gold,
            };
        }"""
    )
    check(
        brush_ui["active"] == ["#f2c14e"] and brush_ui["goldClass"] and not brush_ui["customActive"]
        and brush_ui["customValue"] == "#f2c14e" and brush_ui["hex"] == "#F2C14E"
        and brush_ui["painted"] > 100 and brush_ui["gold"] / max(1, brush_ui["painted"]) > 0.9,
        "focus[settings]: choosing the gold preset marks it active and repaints the preview and palette swatch in gold",
        brush_ui,
    )
    # Free colour palette: any #rrggbb colour is accepted, previewed and saved.
    page.evaluate(
        """(value) => {
            const input = document.querySelector('#set-brush-color-custom');
            input.value = value;
            input.dispatchEvent(new Event('input', {bubbles: true}));
            input.dispatchEvent(new Event('change', {bubbles: true}));
        }""",
        "#12ab34",
    )
    expected_custom = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="pen", brush_size=100, brush_opacity=100,
        brush_color="#12ab34", auto_pronounce=True,
    )
    check(
        wait_settings(expected_custom) == expected_custom,
        "focus[settings]: custom palette colour #12ab34 auto-saves",
        api("/api/settings"),
    )
    custom_ui = page.evaluate(
        """() => {
            const swatches = Array.from(document.querySelectorAll('#brush-swatches [data-brush-color]'));
            const custom = document.querySelector('#set-brush-color-custom');
            const customLabel = document.querySelector('#brush-custom');
            const canvas = document.querySelector('#brush-preview');
            const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
            let painted = 0, green = 0;
            for (let i = 0; i < data.length; i += 4) {
                if (data[i + 3] > 0) {
                    painted += 1;
                    if (Math.abs(data[i] - 18) <= 24 && Math.abs(data[i + 1] - 171) <= 24 && Math.abs(data[i + 2] - 52) <= 32) green += 1;
                }
            }
            return {
                active: swatches.filter(s => s.getAttribute('aria-checked') === 'true').map(s => s.dataset.brushColor),
                customActive: customLabel.classList.contains('is-active'),
                customValue: custom.value,
                hex: document.querySelector('#brush-color-value').textContent.trim(),
                painted, green,
            };
        }"""
    )
    check(
        custom_ui["active"] == [] and custom_ui["customActive"]
        and custom_ui["customValue"] == "#12ab34" and custom_ui["hex"] == "#12AB34"
        and custom_ui["painted"] > 100 and custom_ui["green"] / max(1, custom_ui["painted"]) > 0.9,
        "focus[settings]: a custom palette colour clears the presets, shows its hex and repaints the preview",
        custom_ui,
    )
    page.click('#brush-swatches [data-brush-color="#5cc8ff"]')
    expected_sky = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="pen", brush_size=100, brush_opacity=100,
        brush_color="#5cc8ff", auto_pronounce=True,
    )
    check(
        wait_settings(expected_sky) == expected_sky,
        "focus[settings]: picking the sky preset replaces the custom colour",
        api("/api/settings"),
    )
    sky_ui = page.evaluate(
        """() => {
            const swatches = Array.from(document.querySelectorAll('#brush-swatches [data-brush-color]'));
            return {
                active: swatches.filter(s => s.getAttribute('aria-checked') === 'true').map(s => s.dataset.brushColor),
                customActive: document.querySelector('#brush-custom').classList.contains('is-active'),
                customValue: document.querySelector('#set-brush-color-custom').value,
                hex: document.querySelector('#brush-color-value').textContent.trim(),
            };
        }"""
    )
    check(
        sky_ui["active"] == ["#5cc8ff"] and not sky_ui["customActive"]
        and sky_ui["customValue"] == "#5cc8ff" and sky_ui["hex"] == "#5CC8FF",
        "focus[settings]: sky preset is active and the custom palette control follows it",
        sky_ui,
    )

    # --- Brush select, thickness and opacity sliders with live preview ---
    brush_hints = [
        "Лёгкая линия с нажимом — прежнее перо Kai",
        "Жёсткая щетина: зернистый след и размытые края",
        "Мокрая плоская кисть с гладким размывом",
        "Тонкий угольный карандаш с зернистой текстурой",
        "Мягкая пастель с зернистым штрихом",
        "Зернистый мелок: фактура камня и неровный край",
        "Сухая кисть с выраженными складками и потёртостями",
        "Сухой мазок с бумажной фактурой",
        "Широкая плоская кисть с ровным плотным мазком",
        "Мягкая кисть для полупрозрачной лессировки",
    ]
    pen_preview = preview_info()
    # Pick Chalk Soft: select value, hint, saved brush_style and a repainted preview.
    page.select_option("#set-brush-style", "chalk_soft")
    expected_chalk = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="chalk_soft", brush_size=100, brush_opacity=100,
        brush_color="#5cc8ff", auto_pronounce=True,
    )
    check(
        wait_settings(expected_chalk) == expected_chalk,
        "focus[settings]: choosing Chalk Soft in the brush select auto-saves brush_style",
        api("/api/settings"),
    )
    select_ui = page.evaluate(
        """() => ({
            value: document.querySelector('#set-brush-style').value,
            hint: document.querySelector('#brush-style-hint').textContent,
            tiles: document.querySelectorAll('.brush-style-tile, [data-brush-style]').length,
        })"""
    )
    chalk_preview = preview_info()
    check(
        select_ui == {"value": "chalk_soft", "hint": "Мягкая пастель с зернистым штрихом", "tiles": 0}
        and chalk_preview["painted"] > 100 and chalk_preview["alphaSum"] != pen_preview["alphaSum"]
        and pen_preview["edge"] == 0 and chalk_preview["edge"] == 0,
        "focus[settings]: Chalk Soft becomes the selected option, shows its hint and repaints the preview with the brush",
        (select_ui, pen_preview, chalk_preview),
    )
    # Thickness slider + number input stay in sync and auto-save (140%).
    set_range("#set-brush-size", 140)
    expected_size = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="chalk_soft", brush_size=140, brush_opacity=100,
        brush_color="#5cc8ff", auto_pronounce=True,
    )
    check(
        wait_settings(expected_size) == expected_size,
        "focus[settings]: thickness slider value 140% auto-saves brush_size",
        api("/api/settings"),
    )
    size_ui = page.evaluate(
        """() => ({
            range: document.querySelector('#set-brush-size').value,
            num: document.querySelector('#set-brush-size-num').value,
        })"""
    )
    size_preview = preview_info()
    check(
        size_ui == {"range": "140", "num": "140"}
        and size_preview["painted"] > 100 and size_preview["alphaSum"] != chalk_preview["alphaSum"]
        and size_preview["edge"] == 0,
        "focus[settings]: changing the thickness slider updates the number field and repaints the preview at the new size",
        (size_ui, size_preview),
    )
    # Opacity number input + slider stay in sync and auto-save (65%).
    set_num("#set-brush-opacity-num", 65)
    expected_opacity = settings_with(
        write_zoom=300, write_fullscreen_size=1000, brush_style="chalk_soft", brush_size=140, brush_opacity=65,
        brush_color="#5cc8ff", auto_pronounce=True,
    )
    check(
        wait_settings(expected_opacity) == expected_opacity,
        "focus[settings]: opacity number input 65% auto-saves brush_opacity",
        api("/api/settings"),
    )
    opacity_ui = page.evaluate(
        """() => ({
            range: document.querySelector('#set-brush-opacity').value,
            num: document.querySelector('#set-brush-opacity-num').value,
        })"""
    )
    opacity_preview = preview_info()
    check(
        opacity_ui == {"range": "65", "num": "65"}
        and opacity_preview["painted"] > 100
        and opacity_preview["alphaSum"] < size_preview["alphaSum"] * 0.9
        and opacity_preview["edge"] == 0,
        "focus[settings]: changing opacity updates its slider and makes the preview visibly more transparent",
        (opacity_ui, size_preview, opacity_preview),
    )
    # Invalid thickness: the UI error explains the 20..400% bounds and does not save.
    set_num("#set-brush-size-num", 500)
    wait_visible(page, "#settings-error")
    check(
        norm(text(page, "#settings-error")) == "Толщина кисти: целое число от 20 до 400%."
        and api("/api/settings") == expected_opacity,
        "focus[settings]: thickness 500% is rejected in the UI with the 20..400% error and not saved",
        norm(text(page, "#settings-error")),
    )
    set_num("#set-brush-size-num", 140)
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(wait_settings(expected_opacity) == expected_opacity, "focus[settings]: valid thickness restores the controls")
    # Invalid opacity: the UI error explains the 1..100% bounds and does not save.
    set_num("#set-brush-opacity-num", 0)
    wait_visible(page, "#settings-error")
    check(
        norm(text(page, "#settings-error")) == "Непрозрачность кисти: целое число от 1 до 100%."
        and api("/api/settings") == expected_opacity,
        "focus[settings]: opacity 0% is rejected in the UI with the 1..100% error and not saved",
        norm(text(page, "#settings-error")),
    )
    set_num("#set-brush-opacity-num", 65)
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    check(wait_settings(expected_opacity) == expected_opacity, "focus[settings]: valid opacity restores the controls")
    # Every brush option renders a non-empty preview with the chosen 140% / 65% settings.
    current_style = "chalk_soft"
    for style, label, expected_hint in zip(valid_styles, brush_labels, brush_hints):
        if style != current_style:
            page.select_option("#set-brush-style", style)
            expected_style = settings_with(
                write_zoom=300, write_fullscreen_size=1000, brush_style=style, brush_size=140, brush_opacity=65,
                brush_color="#5cc8ff", auto_pronounce=True,
            )
            check(
                wait_settings(expected_style) == expected_style,
                "focus[settings]: brush select option " + style + " auto-saves while keeping size/opacity",
                api("/api/settings"),
            )
            current_style = style
        info = preview_info()
        hint = text(page, "#brush-style-hint")
        check(
            info["painted"] > 100 and info["width"] == 480 and info["height"] == 144
            and info["edge"] == 0 and hint == expected_hint,
            "focus[settings]: " + label + " repaints a non-empty preview and shows its hint",
            (info, hint),
        )
    # Set a non-default sound and volume before the preview sweep; defaults must reset both.
    before_volume = api("/api/settings")
    page.select_option("#set-draw-sound-style", "menu_click")
    expected_style = dict(before_volume, draw_sound_style="menu_click")
    check(
        wait_settings(expected_style) == expected_style,
        "focus[settings]: non-default menu-button click auto-saves before the defaults reset",
        api("/api/settings"),
    )
    set_range("#set-draw-sound-volume", 35)
    expected_volume_35 = dict(expected_style, draw_sound_volume=35)
    check(
        wait_settings(expected_volume_35) == expected_volume_35,
        "focus[settings]: drawing-sound volume 35% auto-saves before the defaults reset",
        api("/api/settings"),
    )
    # Preview fit regression: for every brush at the extreme slider values
    # (20/100/200/400 %) the whole stroke must stay inside the strip — the
    # preview used to clip the pen at the bottom and thick dab brushes at
    # the sides.
    preview_fit = page.evaluate(
        """() => {
            const sel = document.querySelector('#set-brush-style');
            const num = document.querySelector('#set-brush-size-num');
            const cv = document.querySelector('#brush-preview');
            const ctx = cv.getContext('2d');
            const W = cv.width, H = cv.height;
            const rows = [];
            const bad = [];
            for (const style of Array.from(sel.options).map(o => o.value)) {
                sel.value = style;
                sel.dispatchEvent(new Event('change', {bubbles: true}));
                for (const size of [20, 100, 200, 400]) {
                    num.value = String(size);
                    num.dispatchEvent(new Event('input', {bubbles: true}));
                    const d = ctx.getImageData(0, 0, W, H).data;
                    let painted = 0, edge = 0, minX = W, maxX = -1, minY = H, maxY = -1;
                    for (let y = 0; y < H; y += 1) for (let x = 0; x < W; x += 1) {
                        const a = d[(y * W + x) * 4 + 3];
                        if (a > 0) {
                            painted += 1;
                            if (x < minX) minX = x; if (x > maxX) maxX = x;
                            if (y < minY) minY = y; if (y > maxY) maxY = y;
                            if (x <= 2 || x >= W - 3 || y <= 2 || y >= H - 3) edge += 1;
                        }
                    }
                    const row = {style, size, painted, edge, x0: minX, x1: maxX, y0: minY, y1: maxY};
                    rows.push(row);
                    if (painted < 100 || edge > 0) bad.push(row);
                }
            }
            return {total: rows.length, bad,
                    minPainted: Math.min(...rows.map(r => r.painted)),
                    widest: Math.max(...rows.map(r => r.x1 - r.x0 + 1)),
                    tallest: Math.max(...rows.map(r => r.y1 - r.y0 + 1))};
        }"""
    )
    check(
        preview_fit["total"] == 40 and not preview_fit["bad"]
        and preview_fit["minPainted"] > 100
        and preview_fit["widest"] <= 480 and preview_fit["tallest"] <= 144,
        "focus[settings]: every brush at 20/100/200/400% draws a visible preview stroke fully inside the 480x144 strip (no clipped edges, no detached pen tick)",
        preview_fit,
    )
    # Defaults reset every Writing control, including the sampled brush option and sliders.
    page.click("#settings-defaults")
    check(
        wait_settings(DEFAULT_SETTINGS) == DEFAULT_SETTINGS,
        "focus[settings]: defaults also reset the «Письмо» brush settings, drawing sound, volume and auto-pronounce",
        api("/api/settings"),
    )
    reset_preview = preview_info()
    reset_state = page.evaluate(
        """() => ({
            styleValue: document.querySelector('#set-brush-style').value,
            hint: document.querySelector('#brush-style-hint').textContent,
            tiles: document.querySelectorAll('.brush-style-tile, [data-brush-style]').length,
            sizeRange: document.querySelector('#set-brush-size').value,
            sizeNum: document.querySelector('#set-brush-size-num').value,
            opacityRange: document.querySelector('#set-brush-opacity').value,
            opacityNum: document.querySelector('#set-brush-opacity-num').value,
            activeSwatch: Array.from(document.querySelectorAll('#brush-swatches [data-brush-color][aria-checked="true"]')).map(s => s.dataset.brushColor),
            customActive: document.querySelector('#brush-custom').classList.contains('is-active'),
            customValue: document.querySelector('#set-brush-color-custom').value,
            hex: document.querySelector('#brush-color-value').textContent.trim(),
            soundChecked: document.querySelector('#set-draw-sound').checked,
            soundHint: document.querySelector('#draw-sound-hint').textContent,
            soundStyle: document.querySelector('#set-draw-sound-style').value,
            soundStyleHint: document.querySelector('#draw-sound-style-hint').textContent,
            soundVolumeRange: document.querySelector('#set-draw-sound-volume').value,
            soundVolumeNum: document.querySelector('#set-draw-sound-volume-num').value,
        })"""
    )
    check(
        page.locator("#set-write-zoom").input_value() == "100"
        and page.locator("#set-write-fullscreen-size").input_value() == "0"
        and page.locator("#set-brush-style").count() == 1
        and reset_state["styleValue"] == "pen" and reset_state["tiles"] == 0
        and reset_state["hint"] == "Лёгкая линия с нажимом — прежнее перо Kai"
        and reset_state["sizeRange"] == "100" and reset_state["sizeNum"] == "100"
        and reset_state["opacityRange"] == "100" and reset_state["opacityNum"] == "100"
        and reset_state["activeSwatch"] == ["#ece9f4"] and not reset_state["customActive"]
        and reset_state["customValue"] == "#ece9f4" and reset_state["hex"] == "#ECE9F4"
        and reset_state["soundChecked"] is False
        and reset_state["soundHint"] == "Короткий щелчок при нажатии на клетку (по умолчанию выключен)"
        and reset_state["soundStyle"] == "soft_wood"
        and reset_state["soundStyleHint"] == "Мягкий деревянный щелчок от zenosounds (по умолчанию)"
        and reset_state["soundVolumeRange"] == "80" and reset_state["soundVolumeNum"] == "80"
        and not page.locator("#set-auto-pronounce").is_checked()
        and reset_preview["painted"] > 100
        and reset_preview["opaque"] / max(1, reset_preview["painted"]) > 0.75
        and reset_preview["edge"] == 0,
        "focus[settings]: controls show defaults again after the reset (select back to Перо, thickness/opacity 100%, light colour, sound switch off, soft wood click, volume 80%, painted opaque preview)",
        {"reset": reset_state, "preview": reset_preview, "zoom": page.locator("#set-write-zoom").input_value()},
    )
    page.fill("#set-new-limit", "-1")
    wait_visible(page, "#settings-error")
    check(
        norm(text(page, "#settings-error"))
        == "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения)."
        and api("/api/settings") == DEFAULT_SETTINGS,
        "focus[settings]: invalid number is rejected and not saved",
    )
    page.fill("#set-new-limit", "0")
    page.wait_for_function("() => document.querySelector('#settings-error').hidden", timeout=5000)
    page.click('[data-capture="hotkey_again"]')
    wait_exact(page, '[data-capture="hotkey_again"]', "Нажмите клавишу…")
    page.keyboard.press("e")
    wait_exact(page, '[data-capture="hotkey_again"]', "E")
    wait_visible(page, "#settings-error")
    check(
        text(page, "#settings-error") == "Клавиши «Снова» и «Хорошо» не должны совпадать."
        and api("/api/settings") == DEFAULT_SETTINGS,
        "focus[settings]: duplicate hotkey is rejected and not saved",
    )

def focus_spoiler(page, state):
    log("  focus[spoiler] -> " + BASE)
    api("/api/settings", "PUT", {
        "card_order": "forward", "context_spoiler": True, "context_spoiler_pinyin": True,
    })
    cards = api("/api/cards?deck_id=1")["cards"]
    c1 = cards[0]
    ex = c1["example"]
    focus_start(page)
    focus_open_deck(page, "anki")
    wait_visible(page, "#flashcard")
    page.click("#show-answer")
    wait_visible(page, "#flash-back")
    wait_visible(page, "#context-spoiler")
    wait_visible(page, "#context-pinyin-spoiler")
    state_js = """(root) => {
        const block = document.querySelector(root);
        const trans = block && block.querySelector('#context-spoiler');
        const pin = block && block.querySelector('#context-pinyin-spoiler');
        const ru = block && block.querySelector('.context-ru');
        const py = block && block.querySelector('.context-pinyin');
        return {
            text: block ? block.innerText : '',
            hanzi: block && block.querySelector('.context-hanzi') ? block.querySelector('.context-hanzi').innerText.trim() : '',
            transAria: trans ? trans.getAttribute('aria-expanded') : null,
            transHint: trans ? trans.innerText.replace(/\\s+/g, ' ').trim() : '',
            transTitle: trans ? trans.title : '',
            transShown: ru ? ru.textContent.trim() : null,
            pinAria: pin ? pin.getAttribute('aria-expanded') : null,
            pinHint: pin ? pin.innerText.replace(/\\s+/g, ' ').trim() : '',
            pinTitle: pin ? pin.title : '',
            pinShown: py ? py.textContent.trim() : null,
        };
    }"""
    hidden = page.evaluate(state_js, "#context-block")
    check(
        hidden["transAria"] == "false" and hidden["pinAria"] == "false"
        and hidden["transHint"] == "Перевод скрыт · нажмите, чтобы показать"
        and hidden["pinHint"] == "Пиньинь скрыт · нажмите, чтобы показать"
        and hidden["transShown"] is None and hidden["pinShown"] is None
        and ex["ru"] not in hidden["text"] and ex["pinyin"] not in hidden["text"]
        and hidden["hanzi"] == ex["hanzi"],
        "focus[spoiler]: Anki hides both translation and pinyin behind spoilers",
        hidden,
    )
    page.click("#context-pinyin-spoiler")
    p_open = page.evaluate(state_js, "#context-block")
    check(
        p_open["pinAria"] == "true" and p_open["pinShown"] == ex["pinyin"]
        and p_open["pinTitle"] == "Нажмите, чтобы скрыть пиньинь"
        and p_open["transAria"] == "false" and p_open["transShown"] is None
        and ex["ru"] not in p_open["text"],
        "focus[spoiler]: pinyin spoiler opens while translation stays hidden",
        p_open,
    )
    page.click("#context-pinyin-spoiler")
    page.click("#context-spoiler")
    t_open = page.evaluate(state_js, "#context-block")
    check(
        t_open["transAria"] == "true" and t_open["transShown"] == ex["ru"]
        and t_open["transTitle"] == "Нажмите, чтобы скрыть перевод"
        and t_open["pinAria"] == "false" and t_open["pinShown"] is None
        and ex["pinyin"] not in t_open["text"],
        "focus[spoiler]: translation spoiler opens while pinyin stays hidden",
        t_open,
    )
    page.click("#context-spoiler")
    closed = page.evaluate(state_js, "#context-block")
    check(
        closed["transShown"] is None and closed["pinShown"] is None
        and closed["transAria"] == "false" and closed["pinAria"] == "false",
        "focus[spoiler]: clicking the spoilers again hides both texts",
        closed,
    )
    page.click("#exit-session")
    wait_home(page)
    page.keyboard.press("Escape")
    wait_visible(page, "#home-type-writing")
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    wait_visible(page, "#answer-panel #context-spoiler")
    wait_visible(page, "#answer-panel #context-pinyin-spoiler")
    w_hidden = page.evaluate(state_js, "#answer-panel")
    check(
        w_hidden["transShown"] is None and w_hidden["pinShown"] is None
        and ex["ru"] not in w_hidden["text"] and ex["pinyin"] not in w_hidden["text"]
        and w_hidden["hanzi"] == ex["hanzi"],
        "focus[spoiler]: Writing hides both translation and pinyin behind spoilers",
        w_hidden,
    )
    page.click("#answer-panel #context-pinyin-spoiler")
    page.click("#answer-panel #context-spoiler")
    w_open = page.evaluate(state_js, "#answer-panel")
    check(
        w_open["pinShown"] == ex["pinyin"] and w_open["transShown"] == ex["ru"],
        "focus[spoiler]: both spoilers open in Writing",
        w_open,
    )
    # Independent settings: translation on, pinyin hidden.
    api("/api/settings", "PUT", {"context_spoiler": False, "context_spoiler_pinyin": True})
    page.goto(BASE + "/", wait_until="domcontentloaded")
    page.wait_for_selector('#top-status[data-state="ready"]', timeout=30000)
    wait_home(page)
    focus_open_deck(page, "writing")
    wait_visible(page, ".prompt-text")
    check(text(page, ".prompt-text") == c1["ru"], "focus[spoiler]: Writing starts with card 1 after reload", text(page, ".prompt-text"))
    reveal_writing(page)
    wait_visible(page, "#answer-panel")
    wait_visible(page, "#context-pinyin-spoiler")
    only_pinyin = page.evaluate(state_js, "#answer-panel")
    check(
        only_pinyin["transAria"] is None and only_pinyin["transShown"] == ex["ru"]
        and only_pinyin["pinAria"] == "false" and only_pinyin["pinShown"] is None
        and ex["pinyin"] not in only_pinyin["text"],
        "focus[spoiler]: pinyin spoiler alone hides only the pinyin, translation stays visible",
        only_pinyin,
    )


def focus_help(page, state):
    log("  focus[help] -> " + BASE)
    focus_start(page)
    page.click("#help-btn")
    wait_visible(page, ".help-modal")
    titles = page.eval_on_selector_all(".help-modal .help-section h3", "els => els.map(e => e.textContent.trim())")
    check(titles == HELP_TITLES, "focus[help]: help modal lists all reference sections", titles)
    help_text = norm(page.locator(".help-modal").inner_text()).casefold()
    for phrase, label in (
        ("отдельный переключатель «скрывать пиньинь предложения под спойлером»", "pinyin context spoiler"),
        ("оба спойлера работают независимо", "independent translation and pinyin spoilers"),
        ("после показа правильного ответа замочек открывается автоматически", "lock auto-unlock after reveal"),
        ("на следующей карточке иероглифы снова заблокированы", "lock resets on the next card"),
        ("клавишей z", "Z stroke undo"),
        ("пока поле пиньиня в фокусе, z вводится как обычная буква, а backspace удаляет символы", "Z stays a pinyin letter in the field"),
        ("переназначаются все действия тренировки", "all training actions are rebindable"),
        ("«подсказка writing» (h)", "Writing hint hotkey"),
        ("«отменить последний штрих writing» (z)", "Writing stroke undo hotkey"),
        ("«очистить все клетки writing» (delete)", "Writing clear hotkey"),
        ("«повторить порядок черт writing» (p)", "Writing replay hotkey"),
        ("«отменить оценку» (по умолчанию ctrl+z)", "rating undo hotkey"),
        ("пока отмена оценки не переназначена, также работает z", "legacy plain Z alias"),
        ("все изменения сохраняются автоматически сразу после изменения настройки", "automatic settings saving"),
        ("маленькая кнопка с иконкой zhonga.ru", "zhonga.ru icon button"),
        ("«проверить» работает и с пустым полем пиньиня", "Check button works with an empty pinyin field"),
        ("кнопка с иконкой разворачивания открывает поле для письма на весь экран", "fullscreen writing field"),
        ("клетки максимально увеличиваются под размер экрана", "fullscreen cells maximized to the screen"),
        ("масштаб клеток (от 100% до 300%)", "writing zoom up to 300%"),
        ("размер клеток в полноэкранном режиме (по размеру экрана или 800–1600 px)", "exact fullscreen field size"),
        ("выбираются в «настройках» в разделе «письмо»", "writing controls in Settings"),
        ("а также цвет кисти", "pen colour in Settings"),
        ("звук рисования", "drawing sound in Settings"),
        ("короткий щелчок при нажатии на клетку", "short click on pointerdown"),
        ("по умолчанию выключено", "drawing sound off by default"),
        ("выбирается один из двух звуков", "two drawing sounds to choose from"),
        ("мягкий деревянный клик", "soft wood click option"),
        ("щелчок кнопки меню", "menu button click option"),
        ("громкость (от 0% до 100%)", "drawing sound volume 0-100%"),
        ("одна из девяти кистей, перенесённых из krita 4", "nine Krita brushes plus the pen"),
        ("её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%)", "brush size 20-400% and opacity 1-100%"),
        ("предпросмотр кисти", "brush preview"),
        ("в версии для windows при запуске и после обновления также удаляются временные копии и недокачанные архивы", "Windows update cleanup of stale copies"),
        ("файлы прошлых версий, которых больше нет в новом релизе, вычищаются по списку файлов релиза", "Windows manifest prune of obsolete files"),
        ("импортированное аудио колод, загруженные данные иероглифов и папка data сохраняются", "user data and runtime cache survive updates"),
        ("один из четырёх базовых или любой свой через палитру", "base colours and free colour palette"),
        ("автоматически озвучивать слово после показа ответа", "auto-pronounce setting"),
        ("загружаются только изменения между установленной и новой версией apk", "Android delta updates"),
        ("старые загруженные обновления и устаревшие файлы веб-интерфейса удаляются", "Android cleanup of old data"),
        ("обновление приложения", "in-app update panel"),
        ("проверить обновления", "update check button"),
        ("sha-256", "SHA-256 verification"),
        ("автообновление", "auto-update switch"),
        ("папка data", "user data folder is kept during updates"),
        ("резервную копию заменяемых файлов", "update rollback backup"),
        ("прежние файлы автоматически восстанавливаются", "update rollback on failure"),
        ("файл до 150 мб", "apkg import size limit"),
        ("аномальные архивы отклоняются", "apkg archive validation"),
        ("контрольными суммами sha-256", "backup manifest checksums"),
        ("kai-backup-", "backup archive name"),
        ("старые копии .db", "legacy .db backups"),
    ):
        check(phrase in help_text, "focus[help]: help explains " + label)
    check(
        "стиль кисти" not in help_text
        and all(word not in help_text for word in ("каллиграф", "аэрограф", "акварел")),
        "focus[help]: help no longer mentions the removed brush styles",
    )
    page.keyboard.press("Escape")
    wait_modal_closed(page)


FOCUS_RUNNERS = {
    "anki": focus_anki,
    "writing": focus_writing,
    "settings": focus_settings,
    "spoiler": focus_spoiler,
    "help": focus_help,
    "android": focus_android,
}


def run_focus_mode(groups):
    """Run quick focused scenarios on a fresh temporary database without requiring SOURCE_APKG."""
    log("FOCUS GROUPS: " + ", ".join(groups))
    try:
        from playwright.sync_api import sync_playwright
    except Exception as err:
        print("ERROR: для --focus нужен playwright: " + str(err), file=sys.stderr)
        return 2
    code = 0
    for group in groups:
        reset_state_files()
        state = {"proc": None, "console_errors": [], "page_errors": [], "new_card_id": None}
        page = None
        browser = None
        pw_manager = None
        started = time.time()
        try:
            if group == "android":
                state["proc"] = start_server(platform="android", extra_env=prepare_android_fixture())
            else:
                state["proc"] = start_server()
            pw_manager = sync_playwright().start()
            browser = pw_manager.chromium.launch(
                executable_path=EDGE,
                headless=True,
                args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"],
            )
            context = browser.new_context(viewport={"width": 1400, "height": 950}, locale="ru-RU")
            page = context.new_page()
            page.set_default_timeout(15000)
            page.set_default_navigation_timeout(30000)
            page.on("pageerror", lambda err: state["page_errors"].append(str(err)))
            page.on(
                "console",
                lambda msg: state["console_errors"].append(msg.text) if msg.type == "error" else None,
            )
            FOCUS_RUNNERS[group](page, state)
            check(not state["page_errors"], "focus[" + group + "]: no uncaught page errors", state["page_errors"])
            unexpected = [entry for entry in state["console_errors"] if "Failed to load resource" not in entry]
            check(not unexpected, "focus[" + group + "]: no unexpected console errors", unexpected)
            log(f"FOCUS {group} PASSED in {time.time() - started:.1f}s")
        except Exception:
            code = 1
            traceback.print_exc()
            if page is not None:
                try:
                    shot = TMP_DIR / f"focus_fail_{group}.png"
                    page.screenshot(path=str(shot), full_page=True)
                    log("failure screenshot saved to " + str(shot))
                except Exception:
                    traceback.print_exc()
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    traceback.print_exc()
            if pw_manager is not None:
                try:
                    pw_manager.stop()
                except Exception:
                    traceback.print_exc()
            if state.get("proc") is not None:
                try:
                    stop_server(state["proc"])
                except Exception:
                    traceback.print_exc()
            try:
                reset_state_files(remove_fail_shot=False)
            except Exception:
                traceback.print_exc()
        if code:
            break
    return code


# ---------------------------------------------------------------------- main
FAIL_SHOT = ROOT / "data" / "smoke_fail.png"


def reset_state_files(remove_fail_shot: bool = True) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            Path(str(DB) + suffix).unlink()
        except FileNotFoundError:
            pass
    try:
        BACKUP_CHECK_DB.unlink()
    except FileNotFoundError:
        pass
    for folder in (BACKUP_DIR, EXPORT_DIR):
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
    targets = [SERVER_LOG] + ([FAIL_SHOT] if remove_fail_shot else [])
    for path in targets:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    if DECKS_AUDIO_DIR.is_dir():
        for child in DECKS_AUDIO_DIR.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink()
            except OSError:
                pass


def parse_focus_groups(raw: str):
    groups = []
    for part in raw.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name == "all":
            return list(FOCUS_GROUPS)
        if name not in FOCUS_RUNNERS:
            raise ValueError(name)
        if name not in groups:
            groups.append(name)
    return groups


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Kai browser smoke test. Без --focus запускается полный релизный прогон.",
    )
    parser.add_argument(
        "--focus",
        metavar="GROUP",
        nargs="?",
        const="all",
        default=None,
        help="быстрый режим на временной БД: anki, writing, settings, spoiler, help, android, all (или список через запятую)",
    )
    args = parser.parse_args(argv)
    if args.focus is not None:
        try:
            groups = parse_focus_groups(args.focus)
        except ValueError as err:
            print(
                f"ERROR: неизвестная группа --focus: {err}. Доступно: {', '.join(FOCUS_GROUPS)}, all.",
                file=sys.stderr,
            )
            return 2
        if not groups:
            print("ERROR: --focus требует хотя бы одну группу.", file=sys.stderr)
            return 2
        return run_focus_mode(groups)
    if not SOURCE_APKG.is_file():
        print(
            "ERROR: для smoke-теста импорта нужен исходный архив "
            f"{SOURCE_APKG.name} в папке source/ или в KAI_SOURCE_DIR.",
            file=sys.stderr,
        )
        return 2
    reset_state_files()
    state: dict = {"proc": None, "console_errors": [], "page_errors": [], "new_card_id": None}
    page = None
    browser = None
    pw_manager = None
    code = 0
    try:
        state["proc"] = start_server()
        log("server ready on " + BASE)
        from playwright.sync_api import sync_playwright

        pw_manager = sync_playwright().start()
        browser = pw_manager.chromium.launch(
            executable_path=EDGE,
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"],
        )
        context = browser.new_context(viewport={"width": 1400, "height": 950}, locale="ru-RU")
        page = context.new_page()
        page.set_default_timeout(15000)
        page.set_default_navigation_timeout(30000)
        # Controllable Date.now() for deterministic learning steps: freeze it
        # while rating cards so 1/10-minute steps do not expire just because
        # the smoke run takes minutes, then advance it explicitly to verify
        # timed returns.  Timers and performance.now() stay real.
        page.add_init_script(
            """
            (() => {
                const realNow = Date.now.bind(Date);
                const clock = window.__kaiClock = {
                    frozen: false,
                    now: 0,
                    freeze() { this.now = realNow(); this.frozen = true; return this.now; },
                    advance(ms) { this.now += ms; return this.now; },
                    unfreeze() { this.frozen = false; },
                };
                Date.now = () => (clock.frozen ? clock.now : realNow());
            })();
            """
        )
        page.on("pageerror", lambda err: state["page_errors"].append(str(err)))
        page.on(
            "console",
            lambda msg: state["console_errors"].append(msg.text) if msg.type == "error" else None,
        )
        run_flow(page, state)
        log("ALL SMOKE CHECKS COMPLETED")
    except Exception:
        code = 1
        traceback.print_exc()
        if page is not None:
            try:
                page.screenshot(path=str(FAIL_SHOT), full_page=True)
                log("failure screenshot saved to " + str(FAIL_SHOT))
            except Exception:
                traceback.print_exc()
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                traceback.print_exc()
        if pw_manager is not None:
            try:
                pw_manager.stop()
            except Exception:
                traceback.print_exc()
        if state.get("proc") is not None:
            try:
                stop_server(state["proc"])
            except Exception:
                traceback.print_exc()
        try:
            reset_state_files(remove_fail_shot=code == 0)
        except Exception:
            traceback.print_exc()
    return code


if __name__ == "__main__":
    sys.exit(main())
