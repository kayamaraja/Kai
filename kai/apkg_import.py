"""Import Anki ``.apkg`` decks without external dependencies.

The module reads the SQLite collection packed inside the archive, guesses the
meaning of the note fields (hanzi, pinyin, translation, example sentence,
audio) and returns ready-to-store cards plus the media files they reference.

Supported collections: ``collection.anki21`` and ``collection.anki2`` (the
legacy export format).  Newer zstd-compressed ``collection.anki21b`` packages
are reported with a clear error message.
"""
from __future__ import annotations

import html
import io
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .pinyin_utils import display_pinyin, normalize_pinyin, numeric_pinyin_to_marks

TAG_RE = re.compile(r"<[^>]+>")
AUDIO_TAG_RE = re.compile(r"""<audio\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
SOURCE_TAG_RE = re.compile(r"""<source\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
SOUND_RE = re.compile(r"\[sound:([^\]]+)\]")
CJK_ONLY_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]+$")
CJK_ANY_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
PINYIN_ALLOWED_RE = re.compile(
    r"^[A-Za-z0-9üÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜńňǹḿü\s'’\-]+$"
)
PINYIN_EXAMPLE_ALLOWED_RE = re.compile(
    r"^[A-Za-z0-9üÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜńňǹḿ\s'’\-.,!?;:\"“”()（）…，。！？：；、]+$"
)
TONE_OR_DIGIT_RE = re.compile(r"[āáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜńňǹḿ0-5]")
MAX_AUDIO_BYTES = 30 * 1024 * 1024
MAX_DECK_CARDS = 5000
# Guards against anomalous archives (zip bombs, oversized collections and
# media sets).  The upload size itself is capped in app.py (150 MB).
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
MAX_COLLECTION_BYTES = 100 * 1024 * 1024
MAX_COLLECTION_NOTES = 20_000
MAX_MEDIA_MAP_BYTES = 4 * 1024 * 1024
MAX_MEDIA_FILES = 10_000
MAX_MEDIA_TOTAL_BYTES = 300 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
NOTES_BATCH_SIZE = 200
VALID_AUDIO_EXT = {".mp3", ".wav", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".flac"}
ZSTD_MESSAGE = (
    "База колоды сжата (zstd) — такой формат пока не поддерживается. "
    "Переэкспортируйте колоду с совместимостью со старыми версиями Anki."
)
NEW_ANKI_MESSAGE = (
    "Колода сохранена в новом формате Anki (collection.anki21b) — он пока не поддерживается. "
    "Переэкспортируйте колоду с совместимостью со старыми версиями Anki."
)

HANZI_NAMES = ("hanzi", "word", "chinese", "expression", "simplified", "front", "слово", "иероглифы", "иероглиф")
EXAMPLE_HINTS = ("example", "sentence", "context", "sample", "story", "пример", "предложение", "контекст")
MEANING_NAMES = ("meaning", "definition", "english", "translation", "back", "gloss")
PROMPT_NAMES = ("ru", "russian", "русский", "перевод", "значение", "prompt")
AUDIO_NAMES = ("audio", "sound", "pronunciation", "voice", "озвучка")


class ApkgError(ValueError):
    """User-facing import error."""


@dataclass
class ParsedApkg:
    deck_name: str
    full_title: str
    cards: list[dict[str, Any]] = field(default_factory=list)
    # Media files are written to a staging folder on disk while parsing;
    # each value is the path of the staged file for that card media name.
    media: dict[str, Path] = field(default_factory=dict)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    total_notes: int = 0
    staging_dir: Path | None = None

    def cleanup(self) -> None:
        """Remove the temporary staging folder with extracted media files."""
        if self.staging_dir is not None:
            shutil.rmtree(self.staging_dir, ignore_errors=True)
            self.staging_dir = None


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

def strip_html(value: str) -> str:
    text = TAG_RE.sub("", value or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def tidy_example_pinyin(raw: str) -> str:
    text = strip_html(raw)
    replacements = {
        "，": ", ", "。": ".", "！": "!", "？": "?", "：": ": ", "；": "; ", "、": ", ",
        "（": " (", "）": ")", "“": '"', "”": '"', "‘": "'", "’": "'",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def audio_refs(raw: str) -> list[str]:
    refs = AUDIO_TAG_RE.findall(raw or "") + SOURCE_TAG_RE.findall(raw or "") + SOUND_RE.findall(raw or "")
    seen: list[str] = []
    for ref in refs:
        ref = html.unescape(ref).strip()
        if ref and ref not in seen:
            seen.append(ref)
    return seen


def _norm_key(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")).strip()


def _looks_like_pinyin(text: str) -> bool:
    value = (text or "").strip()
    if not value or len(value) > 90 or not PINYIN_ALLOWED_RE.match(value):
        return False
    if not re.search(r"[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]", value):
        return False
    # Every whitespace-separated token should be a short syllable-like piece.
    for token in value.split():
        if len(token) > 9:
            return False
    return True


def _looks_like_example_pinyin(text: str) -> bool:
    value = (text or "").strip()
    if not value or len(value) > 400 or not PINYIN_EXAMPLE_ALLOWED_RE.match(value):
        return False
    return bool(re.search(r"[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]", value))


def _is_example_field(lname: str) -> bool:
    return any(hint in lname for hint in EXAMPLE_HINTS)


def _field(raw: str, name: str) -> dict[str, str]:
    return {"name": name or "", "lname": (name or "").strip().lower(), "raw": raw or "", "text": strip_html(raw)}


def _pick_hanzi(fields: list[dict[str, str]]) -> str | None:
    for exact in HANZI_NAMES:
        for f in fields:
            if f["lname"] == exact and f["text"] and CJK_ONLY_RE.match(f["text"]):
                return re.sub(r"\s+", "", f["text"])
    for f in fields:
        if f["text"] and CJK_ONLY_RE.match(f["text"]):
            return re.sub(r"\s+", "", f["text"])
    return None


def _pick_pinyin(fields: list[dict[str, str]], hanzi: str) -> tuple[str | None, dict[str, str] | None]:
    """Return (tidy pinyin, field used)."""
    named = [f for f in fields if "pinyin" in f["lname"] or "reading" in f["lname"] or "пиньинь" in f["lname"]]
    ordered = [f for f in named if not _is_example_field(f["lname"])] + [
        f for f in fields if f not in named and not _is_example_field(f["lname"])
    ]
    for f in ordered:
        if not _looks_like_pinyin(f["text"]):
            continue
        # A hanzi-only field or the prompt itself never is pinyin.
        if f["text"] == hanzi:
            continue
        converted = numeric_pinyin_to_marks(f["text"])
        converted = display_pinyin(converted)
        if not re.search(r"[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]", converted):
            continue
        if not normalize_pinyin(converted):
            continue
        return converted, f
    return None, None


def _clean_prompt(text: str, hanzi: str) -> str:
    value = text or ""
    value = re.sub(r"[\u3400-\u4dbf\u4e00-\u9fff]", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" ;,./-—–")
    return value


def _pick_meaning(fields: list[dict[str, str]], used: set[int], hanzi: str, pinyin_field: dict[str, str] | None) -> tuple[str, str]:
    """Return (prompt for the front side, English meaning)."""
    candidates: list[tuple[int, dict[str, str]]] = []
    for idx, f in enumerate(fields):
        if idx in used or f is pinyin_field or not f["text"]:
            continue
        if _is_example_field(f["lname"]):
            continue
        if f["lname"] in ("tags", "tag", "url", "storyurl", "link", "id", "note"):
            continue
        if any(word in f["lname"] for word in AUDIO_NAMES):
            continue
        text = f["text"]
        if CJK_ONLY_RE.match(text):
            continue
        if not text or len(text) > 300:
            continue
        if "[sound:" in text or re.fullmatch(r"\[[^\]]*\]", text):
            continue
        if text.startswith("/") or "://" in text:
            continue
        candidates.append((idx, f))

    # 1. Russian / Cyrillic prompt fields.
    for _, f in candidates:
        if CYRILLIC_RE.search(f["text"]):
            ru = _clean_prompt(f["text"], hanzi)
            if ru:
                en = ""
                for _, other in candidates:
                    if other is f:
                        continue
                    if not CYRILLIC_RE.search(other["text"]) and LATIN_WORD_RE.search(other["text"]):
                        if not _looks_like_pinyin(other["text"]) or any(
                            word in other["lname"] for word in MEANING_NAMES
                        ):
                            en = other["text"][:300]
                            break
                return ru, en

    # 2. English gloss becomes the prompt when the deck has no Russian fields.
    def priority(item: tuple[int, dict[str, str]]) -> tuple[int, int]:
        idx, f = item
        lname = f["lname"]
        score = 0 if lname in MEANING_NAMES else 1 if any(word in lname for word in MEANING_NAMES) else 2
        return score, idx

    for _, f in sorted(candidates, key=priority):
        text = f["text"]
        if not re.search(r"[A-Za-z]", text):
            continue
        if _looks_like_pinyin(text) and not any(word in f["lname"] for word in MEANING_NAMES):
            continue
        ru = _clean_prompt(text, hanzi)
        if ru:
            return ru[:300], text[:300]
    return "", ""


# --------------------------------------------------------------------------
# Collection parsing
# --------------------------------------------------------------------------

def _default_tmp_root() -> Path:
    app_root = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    return app_root / "data" / "tmp"


def _inspect_archive(zf: zipfile.ZipFile) -> tuple[dict[str, zipfile.ZipInfo], set[str]]:
    """Check archive-level limits (entries, uncompressed size, encryption)."""
    by_name: dict[str, zipfile.ZipInfo] = {}
    duplicates: set[str] = set()
    count = 0
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        count += 1
        if count > MAX_ZIP_ENTRIES:
            raise ApkgError(f"В архиве колоды слишком много файлов (максимум {MAX_ZIP_ENTRIES}).")
        if info.flag_bits & 0x1:
            raise ApkgError("Архив колоды защищён паролем — импорт невозможен.")
        if info.file_size < 0:
            raise ApkgError("Файл не является архивом колоды Anki (.apkg).")
        total += info.file_size
        if total > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ApkgError("Распакованный размер архива колоды слишком большой.")
        if info.filename in by_name:
            duplicates.add(info.filename)
        else:
            by_name[info.filename] = info
    return by_name, duplicates


def _read_media_map(
    zf: zipfile.ZipFile,
    by_name: dict[str, zipfile.ZipInfo],
    duplicates: set[str],
) -> dict[str, str]:
    info = by_name.get("media")
    if info is None:
        return {}
    if "media" in duplicates:
        raise ApkgError("Повреждённый архив колоды Anki (повторяющиеся записи).")
    if info.file_size > MAX_MEDIA_MAP_BYTES:
        raise ApkgError("Слишком большой список медиафайлов в колоде.")
    try:
        with zf.open(info) as handle:
            raw = handle.read(MAX_MEDIA_MAP_BYTES + 1)
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ApkgError("Не удалось прочитать список медиафайлов колоды.") from exc
    if len(raw) > MAX_MEDIA_MAP_BYTES:
        raise ApkgError("Слишком большой список медиафайлов в колоде.")
    try:
        raw_media = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(raw_media, dict):
        return {}
    return {str(k): str(v) for k, v in raw_media.items()}


def _extract_collection(
    zf: zipfile.ZipFile,
    by_name: dict[str, zipfile.ZipInfo],
    duplicates: set[str],
    dest: Path,
) -> None:
    """Stream the packed SQLite collection to ``dest`` with size limits."""
    entry = next((n for n in ("collection.anki21", "collection.anki2") if n in by_name), None)
    if entry is None:
        if "collection.anki21b" in by_name:
            raise ApkgError(NEW_ANKI_MESSAGE)
        raise ApkgError("В архиве нет базы колоды Anki (collection.anki21 / collection.anki2).")
    if entry in duplicates:
        raise ApkgError("Повреждённый архив колоды Anki (повторяющиеся записи).")
    info = by_name[entry]
    limit_mb = MAX_COLLECTION_BYTES // (1024 * 1024)
    too_big = f"База колоды слишком большая (максимум {limit_mb} МБ)."
    if info.file_size > MAX_COLLECTION_BYTES:
        raise ApkgError(too_big)
    try:
        with zf.open(info) as src, dest.open("wb") as out:
            header = src.read(16)
            if header[:4] == b"\x28\xb5\x2f\xfd":
                raise ApkgError(ZSTD_MESSAGE)
            if header[:16] != b"SQLite format 3\x00":
                raise ApkgError("Не удалось прочитать базу колоды Anki.")
            out.write(header)
            written = len(header)
            while True:
                chunk = src.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_COLLECTION_BYTES:
                    raise ApkgError(too_big)
                out.write(chunk)
    except ApkgError:
        raise
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ApkgError("Не удалось прочитать базу колоды Anki.") from exc


def _read_collection_meta(con: sqlite3.Connection, filename: str) -> tuple[str, dict[str, Any]]:
    try:
        row = con.execute("SELECT models, decks FROM col").fetchone()
        if row is None:
            raise ApkgError("Пустая база колоды Anki.")
        try:
            models = json.loads(row[0] or "{}")
            decks = json.loads(row[1] or "{}")
        except (TypeError, ValueError) as exc:
            raise ApkgError("Не удалось прочитать базу колоды Anki.") from exc
        if not isinstance(models, dict):
            models = {}
        if not isinstance(decks, dict):
            decks = {}
        found = con.execute("SELECT COUNT(*) FROM notes").fetchone()
        note_total = int(found[0]) if found else 0
        if note_total > MAX_COLLECTION_NOTES:
            raise ApkgError(f"В колоде слишком много заметок (максимум {MAX_COLLECTION_NOTES}).")
        try:
            did_rows = con.execute("SELECT did, COUNT(*) AS cnt FROM cards GROUP BY did ORDER BY cnt DESC").fetchall()
        except sqlite3.Error:
            did_rows = []
    except sqlite3.Error as exc:
        raise ApkgError("Не удалось прочитать карточки из базы колоды Anki.") from exc

    deck_names: dict[str, str] = {}
    for key, deck in decks.items():
        if isinstance(deck, dict) and deck.get("name"):
            deck_names[str(key)] = str(deck["name"])
    best = None
    for did, cnt in did_rows:
        name = deck_names.get(str(did), "")
        if not name or name in ("Default", "Default::Default"):
            continue
        best = name
        break
    if not best:
        for did, _cnt in did_rows:
            best = deck_names.get(str(did), "")
            if best:
                break
    if not best:
        other = [n for n in deck_names.values() if n not in ("Default", "Default::Default")]
        best = other[0] if other else ""
    if not best:
        best = Path(filename).stem or "Импортированная колода"
    return best, models


def _iter_note_rows(
    con: sqlite3.Connection,
    models: dict[str, Any],
) -> Iterator[tuple[str, list[dict[str, str]]]]:
    """Yield ``(mid, fields)`` for notes with cards, in deck order, in batches."""
    try:
        cur = con.execute(
            """
            SELECT n.id, n.mid, n.flds, MIN(c.due) AS due, MIN(c.id) AS cid
            FROM notes n JOIN cards c ON c.nid = n.id
            GROUP BY n.id
            ORDER BY due ASC, cid ASC
            """
        )
        while True:
            rows = cur.fetchmany(NOTES_BATCH_SIZE)
            if not rows:
                break
            for _note_id, mid, flds, _due, _cid in rows:
                model = models.get(str(mid)) or models.get(mid) or {}
                if not isinstance(model, dict):
                    model = {}
                raw_model_fields = model.get("flds")
                if not isinstance(raw_model_fields, list):
                    raw_model_fields = []
                names_list = [
                    str(f.get("name", "")) if isinstance(f, dict) else ""
                    for f in raw_model_fields
                ]
                raw_fields = str(flds).split("\x1f")
                fields = []
                for i, raw in enumerate(raw_fields):
                    name = names_list[i] if i < len(names_list) else ""
                    fields.append(_field(raw, name))
                yield str(mid), fields
    except sqlite3.Error as exc:
        raise ApkgError("Не удалось прочитать карточки из базы колоды Anki.") from exc


def parse_apkg(
    source: bytes | bytearray | memoryview | str | Path,
    filename: str,
    translations: dict[str, str] | None = None,
    supported_chars: set[str] | None = None,
    *,
    tmp_root: str | Path | None = None,
) -> ParsedApkg:
    """Parse an ``.apkg`` archive into cards and staged media files.

    ``source`` may be raw archive bytes or a path to the uploaded file.  The
    archive is inspected with entry/size limits, the collection is streamed to
    a temporary SQLite file and notes are read in batches; referenced audio is
    streamed into a staging folder (paths are in :attr:`ParsedApkg.media`).
    Call :meth:`ParsedApkg.cleanup` when the import is finished.

    Raises ApkgError with a Russian user-facing message when the archive cannot
    be used as a deck.
    """
    if isinstance(source, (bytes, bytearray, memoryview)):
        if not source:
            raise ApkgError("Файл пустой.")
        archive_source: Any = io.BytesIO(bytes(source))
    else:
        archive_source = source
    try:
        zf = zipfile.ZipFile(archive_source)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ApkgError("Файл не является архивом колоды Anki (.apkg).") from exc

    base = Path(tmp_root) if tmp_root is not None else _default_tmp_root()
    try:
        base.mkdir(parents=True, exist_ok=True)
        staging_root = Path(tempfile.mkdtemp(prefix="kai_import_", dir=base))
    except OSError as exc:
        zf.close()
        raise ApkgError(f"Не удалось подготовить временную папку для импорта: {exc}") from exc
    try:
        return _parse_archive(zf, filename, translations or {}, supported_chars, staging_root)
    except BaseException:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise


def _parse_archive(
    zf: zipfile.ZipFile,
    filename: str,
    translations: dict[str, str],
    supported_chars: set[str] | None,
    staging_root: Path,
) -> ParsedApkg:
    with zf:
        by_name, duplicates = _inspect_archive(zf)
        media = _read_media_map(zf, by_name, duplicates)
        media_inv = {name: key for key, name in media.items()}

        media_stage = staging_root / "media"
        media_stage.mkdir(parents=True, exist_ok=True)
        db_dir = staging_root / "collection"
        db_dir.mkdir(parents=True, exist_ok=True)
        db_path = db_dir / "collection.anki2"
        _extract_collection(zf, by_name, duplicates, db_path)
        try:
            con = sqlite3.connect(str(db_path))
        except sqlite3.Error as exc:
            raise ApkgError("Не удалось прочитать базу колоды Anki.") from exc
        try:
            deck_name, models = _read_collection_meta(con, filename)

            parsed = ParsedApkg(deck_name=deck_name, full_title=deck_name, staging_dir=staging_root)
            media_cache: dict[str, str | None] = {}
            file_names: set[str] = set()
            media_total = 0

            def save_audio(ref: str, prefix: str, idx: int) -> str | None:
                """Stream a referenced media file into the staging folder."""
                nonlocal media_total
                if ref in media_cache:
                    return media_cache[ref]
                entry = media_inv.get(ref, ref)
                info = by_name.get(entry)
                if info is None or entry in duplicates:
                    media_cache[ref] = None
                    return None
                if info.file_size <= 0 or info.file_size > MAX_AUDIO_BYTES:
                    media_cache[ref] = None
                    return None
                if len(parsed.media) >= MAX_MEDIA_FILES:
                    raise ApkgError(f"В колоде слишком много медиафайлов (максимум {MAX_MEDIA_FILES}).")
                if media_total + info.file_size > MAX_MEDIA_TOTAL_BYTES:
                    limit_mb = MAX_MEDIA_TOTAL_BYTES // (1024 * 1024)
                    raise ApkgError(f"Общий размер медиафайлов в колоде слишком большой (максимум {limit_mb} МБ).")
                ext = Path(ref).suffix.lower()
                if ext not in VALID_AUDIO_EXT:
                    ext = ".mp3"
                rel = f"{prefix}-{idx:03d}{ext}"
                if rel in file_names:
                    n = 2
                    while rel in file_names:
                        rel = f"{prefix}-{idx:03d}-{n}{ext}"
                        n += 1
                staged = media_stage / rel
                written = 0
                try:
                    with zf.open(info) as src, staged.open("wb") as out:
                        while True:
                            chunk = src.read(CHUNK_SIZE)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > MAX_AUDIO_BYTES:
                                raise ApkgError("Аудиофайл в колоде слишком большой (максимум 30 МБ).")
                            out.write(chunk)
                except ApkgError:
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:
                        pass
                    media_cache[ref] = None
                    return None
                if written <= 0:
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:
                        pass
                    media_cache[ref] = None
                    return None
                file_names.add(rel)
                parsed.media[rel] = staged
                media_total += written
                media_cache[ref] = rel
                return rel

            seen_keys: set[tuple[str, str]] = set()
            note_no = 0
            for note_no, (_mid, fields) in enumerate(_iter_note_rows(con, models), start=1):
                if len(parsed.cards) >= MAX_DECK_CARDS:
                    parsed.skipped.append({"note": note_no, "reason": f"превышен лимит в {MAX_DECK_CARDS} карточек"})
                    continue

                def skip(reason: str) -> None:
                    parsed.skipped.append({"note": note_no, "reason": reason})

                hanzi = _pick_hanzi(fields)
                if not hanzi:
                    skip("не найден иероглифический текст")
                    continue
                if len(hanzi) > 6:
                    skip(f"слово длиннее 6 иероглифов ({hanzi})")
                    continue
                if supported_chars is not None:
                    missing = [ch for ch in hanzi if ch not in supported_chars]
                    if missing:
                        skip("иероглифы вне базы распознавания: " + " ".join(missing))
                        continue

                pinyin, pinyin_field = _pick_pinyin(fields, hanzi)
                if not pinyin:
                    skip("не найден пиньинь")
                    continue
                pinyin_norm = normalize_pinyin(pinyin)
                if not pinyin_norm or not re.search(r"[a-zü]", pinyin_norm):
                    skip("некорректный пиньинь")
                    continue

                # Which fields are structural/used?
                hanzi_idx = next((i for i, f in enumerate(fields) if f["text"] and CJK_ONLY_RE.match(f["text"]) and re.sub(r"\s+", "", f["text"]) == hanzi), None)
                pinyin_idx = next((i for i, f in enumerate(fields) if f is pinyin_field), None)
                used: set[int] = {i for i in (hanzi_idx, pinyin_idx) if i is not None}

                key = (hanzi, pinyin_norm)
                if key in seen_keys:
                    skip("повтор слова")
                    continue

                # Example fields.
                example_fields = [(i, f) for i, f in enumerate(fields) if _is_example_field(f["lname"])]
                example_hanzi = ""
                example_hanzi_idx = None
                for i, f in example_fields:
                    text = f["text"].strip()
                    if not text or not CJK_ANY_RE.search(text):
                        continue
                    if text == hanzi or len(text) < 2:
                        continue
                    if not any("\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf" for ch in text):
                        continue
                    example_hanzi = re.sub(r"\s+", " ", text)
                    example_hanzi_idx = i
                    break
                example_pinyin = ""
                example_pinyin_idx = None
                for i, f in example_fields:
                    if i == example_hanzi_idx:
                        continue
                    text = f["text"].strip()
                    if not text or text == pinyin or not _looks_like_example_pinyin(text):
                        continue
                    if not re.search(r"[A-Za-züÜāáǎàōóǒòēéěèīíǐìūúǔùǖǘǚǜ]", text):
                        continue
                    # English sentences also match the broad character set above;
                    # pinyin is distinguished by tone marks/digits or a field name.
                    if not TONE_OR_DIGIT_RE.search(text) and "pinyin" not in f["lname"]:
                        continue
                    example_pinyin = tidy_example_pinyin(text)
                    example_pinyin_idx = i
                    break
                example_ru = ""
                example_en = ""
                for i, f in example_fields:
                    if i in (example_hanzi_idx, example_pinyin_idx) or not f["text"]:
                        continue
                    if any(word in f["lname"] for word in AUDIO_NAMES):
                        continue
                    text = f["text"].strip()
                    if "[sound:" in text or re.fullmatch(r"\[[^\]]*\]", text):
                        continue
                    if text.startswith("/") or "://" in text or len(text) > 400:
                        continue
                    if CYRILLIC_RE.search(text):
                        if not example_ru and len(text) >= 2:
                            example_ru = text
                    elif LATIN_WORD_RE.search(text) and text != example_pinyin and text != example_hanzi:
                        if not example_en and len(text) >= 2:
                            example_en = text
                if not example_hanzi:
                    example_pinyin = ""
                    example_ru = ""
                    example_en = ""
                elif example_en and not example_ru:
                    example_ru = _norm_key(translations.get(example_en, "")) if translations else ""
                if example_ru:
                    example_ru = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", example_ru)

                # Audio references: word pronunciation and sentence example.
                word_audio_ref = ""
                word_audio_field_idx = None
                for i, f in enumerate(fields):
                    if _is_example_field(f["lname"]):
                        continue
                    refs = audio_refs(f["raw"])
                    if not refs:
                        continue
                    if any(name in f["lname"] for name in AUDIO_NAMES) or not f["text"]:
                        word_audio_ref = refs[0]
                        word_audio_field_idx = i
                        break
                example_audio_ref = ""
                for i, f in example_fields:
                    refs = audio_refs(f["raw"])
                    if refs:
                        example_audio_ref = refs[0]
                        break
                if not example_audio_ref:
                    for i, f in enumerate(fields):
                        if i == word_audio_field_idx:
                            continue
                        refs = audio_refs(f["raw"])
                        if refs and refs[0] != word_audio_ref:
                            example_audio_ref = refs[0]
                            break

                ru, en = _pick_meaning(fields, used, hanzi, pinyin_field)
                if not ru:
                    skip("не найден перевод для лицевой стороны")
                    continue

                idx = len(parsed.cards) + 1
                word_audio = save_audio(word_audio_ref, "w", idx) if word_audio_ref else None
                # Save example audio even when it shares the word recording name.
                example_audio = save_audio(example_audio_ref, "e", idx) if example_audio_ref else None

                seen_keys.add(key)
                parsed.cards.append(
                    {
                        "idx": idx,
                        "ru": ru,
                        "hanzi": hanzi,
                        "pinyin": pinyin,
                        "pinyin_norm": pinyin_norm,
                        "en": en,
                        "example_hanzi": example_hanzi,
                        "example_pinyin": example_pinyin,
                        "example_en": example_en,
                        "example_ru": example_ru,
                        "audio_name": word_audio,
                        "example_audio_name": example_audio,
                    }
                )
            parsed.total_notes = note_no
        finally:
            con.close()

        if not parsed.cards:
            detail = ""
            counts: dict[str, int] = {}
            for item in parsed.skipped:
                counts[item["reason"]] = counts.get(item["reason"], 0) + 1
            if counts:
                top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
                detail = " Причины: " + "; ".join(f"{reason} ({count})" for reason, count in top) + "."
            if parsed.total_notes == 0:
                raise ApkgError("В колоде нет карточек.")
            raise ApkgError("В колоде не найдено подходящих карточек для тренировки." + detail)
        return parsed
