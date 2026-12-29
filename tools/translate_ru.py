"""Build the Russian translation cache used by seed examples and character glosses.

Sources are short English glosses from the Make Me a Hanzi dictionary and the
example sentences of the source Anki deck.  Translations are obtained once via
Google Translate and cached in tools/ru_translations.json, so the application
itself stays fully offline.  When the cache file is absent the tool starts
from the translations embedded in kai_seed_data.py; after updating the cache
run ``tools/pack_seed_data.py`` to embed the new entries.

Usage:
    python tools/translate_ru.py            # translate everything missing
    python tools/translate_ru.py --dry-run  # only report how many strings are missing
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
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DICT_PATH = ROOT / "tools" / "mmah_dictionary.txt"
SOURCE_DIR = Path(os.environ.get("KAI_SOURCE_DIR") or (ROOT / "source"))
CACHE_PATH = ROOT / "tools" / "ru_translations.json"
TAG_RE = re.compile(r"<[^>]+>")
ENDPOINTS = (
    "https://translate.googleapis.com/translate_a/t",
    "https://clients5.google.com/translate_a/t",
)


def source_apkgs() -> list[Path]:
    """Every bundled HSKStory deck archive (HSK 1 plus the added levels)."""
    if not SOURCE_DIR.is_dir():
        return []
    return sorted(SOURCE_DIR.glob("*.apkg"))


def norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\xa0", " ")).strip()


def _apkg_sources(path: Path) -> set[str]:
    """English strings of one deck: prompts (Meaning) and example sentences."""
    found: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        entry = next((n for n in ("collection.anki21", "collection.anki2") if n in names), None)
        if entry is None:
            return found
        payload = archive.read(entry)
    tmp_root = ROOT / "data" / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kai_translate_", dir=tmp_root) as tmp:
        db = Path(tmp) / "collection.anki2"
        db.write_bytes(payload)
        con = sqlite3.connect(db)
        try:
            models = json.loads(con.execute("SELECT models FROM col").fetchone()[0])
            fields_by_mid = {
                str(mid): [f.get("name") for f in model.get("flds", [])]
                for mid, model in models.items()
            }
            for mid, flds in con.execute("SELECT mid, flds FROM notes"):
                values = flds.split("\x1f")
                names = fields_by_mid.get(str(mid)) or []
                for field_name in ("Meaning", "ExampleEnglish", "ExampleTranslation", "ExampleMeaning"):
                    if field_name not in names:
                        continue
                    idx = names.index(field_name)
                    if idx >= len(values):
                        continue
                    text = norm_text(html.unescape(TAG_RE.sub("", values[idx])))
                    if text:
                        found.add(text)
        finally:
            con.close()
    return found


def load_sources() -> list[str]:
    sources: set[str] = set()
    if DICT_PATH.is_file():
        for line in DICT_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            definition = norm_text(row.get("definition") or "")
            if definition:
                sources.add(definition)
    for apkg in source_apkgs():
        sources.update(_apkg_sources(apkg))
    return sorted(sources)


def needs_translation(text: str) -> bool:
    return bool(text) and bool(re.search(r"[A-Za-z]", text))


def _request_once(endpoint: str, lines: list[str], timeout: float = 60.0) -> list[str] | None:
    fields = [("client", "dict-chrome-ex"), ("sl", "en"), ("tl", "ru")]
    fields.extend(("q", line) for line in lines)
    url = f"{endpoint}?{urllib.parse.urlencode(fields)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not isinstance(payload, list) or len(payload) != len(lines):
        return None
    result: list[str] = []
    for item in payload:
        if isinstance(item, str):
            result.append(norm_text(norm_text_key(item)))
        else:
            return None
    return result


def _request(lines: list[str], timeout: float = 60.0) -> list[str] | None:
    last_error: Exception | None = None
    for endpoint in ENDPOINTS:
        try:
            result = _request_once(endpoint, lines, timeout=timeout)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            continue
        if result is not None:
            return result
    if last_error is not None:
        raise last_error
    return None


def norm_text_key(value: str) -> str:
    return value.replace("\xa0", " ")


def translate_lines(lines: list[str]) -> list[str | None]:
    """Translate lines; returns translations aligned with input (None on failure)."""
    if not lines:
        return []
    if len(lines) == 1:
        for attempt in range(4):
            try:
                got = _request(lines)
                if got is not None:
                    return [got[0] or None]
                break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
                time.sleep(1.5 * (attempt + 1))
        return [None]
    for attempt in range(3):
        try:
            got = _request(lines)
            if got is not None:
                return got
            break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
            time.sleep(2.0 * (attempt + 1))
    mid = len(lines) // 2
    if mid == 0:
        mid = 1
    return translate_lines(lines[:mid]) + translate_lines(lines[mid:])


def save_cache(cache: dict[str, str]) -> None:
    CACHE_PATH.write_text(
        json.dumps(dict(sorted(cache.items())), ensure_ascii=False, indent=0) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="translate at most N missing strings")
    parser.add_argument("--batch", type=int, default=60)
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    cache: dict[str, str] = {}
    if CACHE_PATH.is_file():
        try:
            cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    else:
        from kai.kai_seed_data import load_translations as load_embedded_translations

        cache = dict(load_embedded_translations())
    sources = load_sources()
    missing = [s for s in sources if s not in cache and needs_translation(s)]
    skipped = len(sources) - len(missing) - sum(1 for s in sources if not needs_translation(s))
    print(f"sources={len(sources)} cached={len(cache)} missing={len(missing)} non_english={sum(1 for s in sources if not needs_translation(s))}")
    if args.dry_run or not missing:
        return 0
    todo = missing[: args.limit] if args.limit > 0 else missing
    batch_size = max(1, args.batch)
    done = 0
    idx = 0
    started = time.time()
    while idx < len(todo):
        batch = todo[idx : idx + batch_size]
        results = translate_lines(batch)
        failures = 0
        for src, dst in zip(batch, results):
            if dst:
                cache[src] = dst
                done += 1
            else:
                failures += 1
        idx += len(batch)
        save_cache(cache)
        elapsed = time.time() - started
        print(f"[{idx}/{len(todo)}] +{len(batch) - failures} (failed {failures}) in {elapsed:.0f}s; cache={len(cache)}")
        time.sleep(0.3)
    remaining = [s for s in sources if s not in cache and needs_translation(s)]
    print(f"done: missing now {len(remaining)}")
    return 0 if not remaining else 2


if __name__ == "__main__":
    raise SystemExit(main())
