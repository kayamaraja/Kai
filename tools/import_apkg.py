"""Build seed_cards.json (HSK 1) from the HSKStory Anki deck.

The generated JSON is a maintenance source for ``tools/pack_seed_data.py``,
which packs it into ``kai_seed_data.py`` (used by the app and tests).  The
source archive is not shipped with the repository; point to it with
``KAI_SOURCE_DIR`` or keep it in ``source/``.

Usage:
    python tools/import_apkg.py path/to/deck.apkg
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SOURCE_DIR = Path(os.environ.get("KAI_SOURCE_DIR") or (ROOT / "source"))
DEFAULT_APKG = SOURCE_DIR / "hskstory-hsk1-anki-v11.apkg"
PROMPTS = ROOT / "tools" / "ru_prompts.json"
TRANSLATIONS = ROOT / "tools" / "ru_translations.json"
OUT = ROOT / "seed_cards.json"
MMAH = ROOT / "static" / "vendor" / "mmah.json"
EXAMPLES_DIR = ROOT / "static" / "audio" / "examples"

TAG_RE = re.compile(r"<[^>]+>")
AUDIO_TAG_RE = re.compile(r"""<audio\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
SOUND_RE = re.compile(r"\[sound:([^\]]+)\]")
CJK_RE = re.compile(r"[\u3400-\u9fff]")
AUDIO_NAME = "zhonga-{idx:03d}.mp3"
EXAMPLE_AUDIO_NAME = "examples/example-{idx:03d}.mp3"


def strip_html(value: str) -> str:
    text = TAG_RE.sub("", value or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def audio_refs(value: str) -> list[str]:
    return AUDIO_TAG_RE.findall(value or "") + SOUND_RE.findall(value or "")


def tidy_example_pinyin(raw: str) -> str:
    """Replace full-width Chinese punctuation with ASCII and tidy spacing."""
    text = strip_html(raw)
    replacements = {
        "，": ", ",
        "。": ".",
        "！": "!",
        "？": "?",
        "：": ": ",
        "；": "; ",
        "、": ", ",
        "（": " (",
        "）": ")",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def tidy_pinyin(raw: str) -> str:
    """Normalise spacing in the deck's pinyin (attach erhua 'r' to the syllable)."""
    parts = raw.split()
    result: list[str] = []
    for part in parts:
        if part == "r" and result:
            result[-1] += "r"
        else:
            result.append(part)
    return " ".join(result)


def read_deck(apkg: Path) -> tuple[str, list[dict], dict[str, bytes]]:
    """Read notes and the example-sentence audio they reference from an .apkg."""
    with zipfile.ZipFile(apkg) as archive:
        names = archive.namelist()
        collection_name = next(
            (n for n in ("collection.anki21", "collection.anki2") if n in names),
            None,
        )
        if collection_name is None:
            raise SystemExit("В архиве нет collection.anki2 / collection.anki21")
        payload = archive.read(collection_name)
        media: dict[str, str] = {}
        if "media" in names:
            try:
                media = json.loads(archive.read("media").decode("utf-8"))
            except ValueError:
                media = {}
        media_inv = {name: entry for entry, name in media.items()}
        example_audio: dict[str, bytes] = {}

        tmp_parent = ROOT / "data" / "tmp"
        tmp_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp_parent) as tmp:
            db_path = Path(tmp) / "collection.anki2"
            db_path.write_bytes(payload)
            con = sqlite3.connect(db_path)
            try:
                col = con.execute("SELECT models, decks FROM col").fetchone()
                models = json.loads(col[0])
                decks = json.loads(col[1])
                deck_names = [d.get("name", "") for d in decks.values() if d.get("name") not in ("Default", "Default::Default")]
                deck_name = deck_names[0] if deck_names else "HSK 1"

                rows = con.execute(
                    """
                    SELECT n.id, n.flds, n.tags
                    FROM notes n
                    JOIN cards c ON c.nid = n.id
                    GROUP BY n.id
                    ORDER BY MIN(c.due), MIN(c.id)
                    """
                ).fetchall()
                sample_fields = next(iter(models.values())).get("flds", [])
                field_names = [f.get("name") for f in sample_fields]
                records: list[dict] = []
                for note_id, flds, tags in rows:
                    fields = flds.split("\x1f")
                    by_name = dict(zip(field_names, fields))
                    example_audio_src = ""
                    for candidate in (by_name.get("ExampleHanzi", ""), by_name.get("StoryTitle", "")):
                        refs = audio_refs(candidate)
                        if refs:
                            example_audio_src = refs[0]
                            break
                    if example_audio_src and example_audio_src not in example_audio:
                        entry = media_inv.get(example_audio_src)
                        if entry and entry in names:
                            blob = archive.read(entry)
                            if 0 < len(blob) <= 20 * 1024 * 1024:
                                example_audio[example_audio_src] = blob
                    records.append(
                        {
                            "note_id": note_id,
                            "hanzi": strip_html(by_name.get("Hanzi", fields[0])),
                            "tone_hanzi": strip_html(by_name.get("ToneHanzi", "")),
                            "pinyin_raw": strip_html(by_name.get("TonePinyin", "")),
                            "meaning_en": strip_html(by_name.get("Meaning", "")),
                            "example_hanzi": strip_html(by_name.get("ExampleHanzi", "")),
                            "example_pinyin": tidy_example_pinyin(by_name.get("ExamplePinyin", "")),
                            "example_en": strip_html(by_name.get("ExampleEnglish", "")),
                            "example_audio_src": example_audio_src,
                            "tags": tags.strip(),
                        }
                    )
                return deck_name, records, example_audio
            finally:
                con.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apkg", nargs="?", default=str(DEFAULT_APKG))
    parser.add_argument("--prompts", default=str(PROMPTS))
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()

    apkg = Path(args.apkg)
    prompts: dict[str, str] = json.loads(Path(args.prompts).read_text(encoding="utf-8"))
    if TRANSLATIONS.is_file():
        translations = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    else:
        from kai.kai_seed_data import load_translations as load_embedded_translations

        translations = dict(load_embedded_translations())
    mmah = json.loads(MMAH.read_text(encoding="utf-8"))
    supported = {entry[0] for entry in mmah["chars"]}

    deck_name, records, example_audio = read_deck(apkg)
    errors: list[str] = []
    cards: list[dict] = []
    seen: set[str] = set()
    example_blobs: list[tuple[str, bytes]] = []

    for index, rec in enumerate(records, start=1):
        hanzi = rec["hanzi"]
        if not hanzi or hanzi in seen:
            errors.append(f"#{index}: пустой или повторяющийся Hanzi: {hanzi!r}")
            continue
        seen.add(hanzi)
        if hanzi not in prompts:
            errors.append(f"#{index} {hanzi}: нет русского промпта")
            continue
        ru = prompts[hanzi].strip()
        if not ru or CJK_RE.search(ru) or re.search(r"[A-Za-z]", ru):
            errors.append(f"#{index} {hanzi}: промпт содержит латиницу/иероглифы или пуст: {ru!r}")
        missing_chars = [ch for ch in hanzi if ch not in supported]
        if missing_chars:
            errors.append(f"#{index} {hanzi}: нет в базе распознавания: {missing_chars}")
        pinyin = tidy_pinyin(rec["pinyin_raw"])
        if not pinyin:
            errors.append(f"#{index} {hanzi}: пустой пиньинь")
        example_hanzi = rec["example_hanzi"].strip()
        example_pinyin = rec["example_pinyin"].strip()
        example_en = rec["example_en"].strip()
        if not example_hanzi or not example_pinyin or not example_en:
            errors.append(f"#{index} {hanzi}: неполный пример предложения")
        if example_hanzi and hanzi not in example_hanzi:
            errors.append(f"#{index} {hanzi}: слово не встречается в примере: {example_hanzi!r}")
        example_ru = re.sub(
            r"\s+",
            " ",
            re.sub(r"[\u200b\u200c\u200d\ufeff]", "", translations.get(example_en) or ""),
        ).strip()
        if example_en and not example_ru:
            errors.append(f"#{index} {hanzi}: нет русского перевода примера: {example_en!r}")
        audio_src = rec["example_audio_src"]
        blob = example_audio.get(audio_src) if audio_src else None
        if not blob:
            errors.append(f"#{index} {hanzi}: нет аудио примера в архиве ({audio_src!r})")
        else:
            example_blobs.append((EXAMPLE_AUDIO_NAME.format(idx=index), blob))
        # Pronunciations come from zhonga.ru (tools/fetch_audio.py); the file
        # name is tied to the card index, not to the Anki deck.
        audio = AUDIO_NAME.format(idx=index)
        cards.append(
            {
                "idx": index,
                "ru": ru,
                "hanzi": hanzi,
                "pinyin": pinyin,
                "en": rec["meaning_en"],
                "audio": audio,
                "example_hanzi": re.sub(r"\s+", " ", example_hanzi),
                "example_pinyin": re.sub(r"\s+", " ", example_pinyin),
                "example_en": example_en,
                "example_ru": example_ru,
                "example_audio": EXAMPLE_AUDIO_NAME.format(idx=index),
            }
        )

    extra = sorted(set(prompts) - seen)
    if extra:
        errors.append(f"Лишние промпты: {extra}")
    if len(cards) != 300:
        errors.append(f"Ожидалось 300 карточек, получено {len(cards)}")
    if errors:
        print("\n".join(errors))
        return 1

    # Write example-sentence recordings next to the word pronunciation files.
    EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    for old in EXAMPLES_DIR.glob("example-*.mp3"):
        old.unlink()
    for rel, blob in example_blobs:
        (ROOT / "static" / "audio" / rel).write_bytes(blob)

    payload = {
        "deck": {
            "slug": "hskstory-hsk1",
            "title": "HSK 1 · HSKStory",
            "full_title": deck_name,
            "source_file": apkg.name,
            "source_format": "Anki (.apkg)",
            "cards_count": len(cards),
        },
        "cards": cards,
    }
    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OK: {len(cards)} карточек -> {out}; примеров с аудио: {len(example_blobs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
