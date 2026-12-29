"""Download word pronunciations from zhonga.ru for every seeded card.

The zhonga.ru dictionary plays a short MP3 for each article via
``https://zhonga.ru/tts/audio?code=<5-char code>&lang=zh_ZH``.  The code is
exposed in the article's speaker button (``data-unit-code``); it is found by
searching the site for the card's hanzi.

The tool works in two stages:

1. Fetch (resumable): find the code for every card and download the MP3 into
   a staging directory (``data/tmp/zhonga_fetch`` by default).
2. Apply (``--apply``): copy the verified recordings to
   ``static/audio/zhonga-NNN.mp3`` and write the updated audio fields to the
   generated ``seed_cards.json`` (then run ``tools/pack_seed_data.py`` to embed
   them into kai_seed_data.py).  If seed_cards.json is absent, the primary seed
   is read from kai_seed_data.py.

Usage:
    python tools/fetch_audio.py             # fetch only, resumable
    python tools/fetch_audio.py --apply     # fetch + install into the app
    python tools/fetch_audio.py --force     # ignore cached search/audio files

The site asks crawlers for Crawl-delay: 2, so search requests are spaced by
``--delay`` seconds (default 2.0).  Audio files are cached by the site and are
fetched more gently (``--audio-delay``, default 0.8 s).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SEED_PATH = ROOT / "seed_cards.json"
AUDIO_DIR = ROOT / "static" / "audio"
DEFAULT_STAGE = ROOT / "data" / "tmp" / "zhonga_fetch"


def read_seed() -> dict[str, Any]:
    if SEED_PATH.is_file():
        return json.loads(SEED_PATH.read_text(encoding="utf-8"))
    from kai.kai_seed_data import load_primary_seed

    return copy.deepcopy(load_primary_seed())

SITE = "https://zhonga.ru"
SEARCH_URL = SITE + "/search?q="
TTS_URL = SITE + "/tts/audio?"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

ARTICLE_RE = re.compile(r'<article\b[^>]*class="[^"]*\bdict-entry\b[^"]*"[^>]*>.*?</article>', re.S)
UNIT_RE = re.compile(r'\bdata-unit="([^"]*)"')
UNIT_ID_RE = re.compile(r'\bdata-unit-id="([^"]*)"')
CODE_RE = re.compile(r'\bdata-unit-code="([^"]*)"')
PINYIN_RE = re.compile(r'class="pinyin-main"[^>]*>([^<]*)<')
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)

AUDIO_NAME = "zhonga-{idx:03d}.mp3"


class FetchError(RuntimeError):
    pass


class Fetcher:
    def __init__(self, delay: float, audio_delay: float, timeout: float = 30.0) -> None:
        self.delay = max(0.0, delay)
        self.audio_delay = max(0.0, audio_delay)
        self.timeout = timeout
        self._last_at = 0.0

    def _get(self, url: str, delay: float, referer: str = SITE + "/") -> bytes:
        wait = self._last_at + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Accept-Language": "ru-RU,ru;q=0.9",
                "Accept": "*/*",
                "Referer": referer,
            },
        )
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read()
                self._last_at = time.monotonic()
                return body
            except urllib.error.HTTPError as exc:
                last_error = exc
                self._last_at = time.monotonic()
                if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(4.0 * (attempt + 1))
                    continue
                raise FetchError(f"HTTP {exc.code} for {url}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                self._last_at = time.monotonic()
                if attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise FetchError(f"network error for {url}: {exc}") from exc
        raise FetchError(f"failed to fetch {url}: {last_error}")

    def search(self, word: str) -> str:
        body = self._get(SEARCH_URL + urllib.parse.quote(word), self.delay)
        return body.decode("utf-8", "replace")

    def audio(self, code: str) -> bytes:
        query = urllib.parse.urlencode({"code": code, "lang": "zh_ZH"})
        return self._get(TTS_URL + query, self.audio_delay, referer=SITE + "/")


def is_mp3_frame(data: bytes) -> bool:
    """True when data starts with an MPEG audio frame sync (no ID3 tag)."""
    if len(data) < 4 or data[0] != 0xFF or (data[1] & 0xE0) != 0xE0:
        return False
    version = (data[1] >> 3) & 0x03
    layer = (data[1] >> 1) & 0x03
    bitrate = (data[2] >> 4) & 0x0F
    sample_rate = (data[2] >> 2) & 0x03
    return version != 1 and layer != 0 and bitrate not in (0, 15) and sample_rate != 3


def normalize_unit(value: str) -> str:
    return re.sub(r"\s+", "", html.unescape(value or "")).strip()


def parse_search(page: str, word: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for art in ARTICLE_RE.findall(page):
        unit_match = UNIT_RE.search(art)
        code_match = CODE_RE.search(art)
        unit = normalize_unit(unit_match.group(1) if unit_match else "")
        code = (code_match.group(1) if code_match else "").strip()
        if not unit or not code:
            continue
        pinyin_match = PINYIN_RE.search(art)
        unit_id = UNIT_ID_RE.search(art)
        candidates.append(
            {
                "unit": unit,
                "code": code,
                "unit_id": unit_id.group(1) if unit_id else None,
                "pinyin": html.unescape(pinyin_match.group(1)).strip() if pinyin_match else "",
                "exact": unit == word,
            }
        )
    return candidates


def log_line(log_path: Path, text: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {text}"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def fetch_all(stage: Path, delay: float, audio_delay: float, force: bool) -> list[dict[str, Any]]:
    seed = read_seed()
    cards = seed.get("cards", [])
    search_dir = stage / "search"
    audio_dir = stage / "audio"
    log_path = stage / "fetch.log"
    search_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    fetcher = Fetcher(delay, audio_delay)
    total = len(cards)
    results: list[dict[str, Any]] = []

    for pos, card in enumerate(cards, start=1):
        idx = int(card.get("idx") or pos)
        word = normalize_unit(str(card.get("hanzi") or ""))
        pinyin = str(card.get("pinyin") or "")
        meta_path = search_dir / f"{idx:03d}.json"
        audio_path = audio_dir / f"{idx:03d}.mp3"

        meta: dict[str, Any] | None = None
        if meta_path.exists() and not force:
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = None

        if meta is None or not meta.get("code"):
            title = ""
            candidates: list[dict[str, Any]] = []
            error = None
            try:
                page = fetcher.search(word)
                title_match = TITLE_RE.search(page)
                title = html.unescape(title_match.group(1)).strip() if title_match else ""
                candidates = parse_search(page, word)
            except FetchError as exc:
                error = str(exc)
            exact = [item for item in candidates if item["exact"]]
            chosen = exact[0] if exact else None
            meta = {
                "idx": idx,
                "hanzi": word,
                "pinyin": pinyin,
                "code": chosen["code"] if chosen else None,
                "unit": chosen["unit"] if chosen else None,
                "unit_id": chosen["unit_id"] if chosen else None,
                "zhonga_pinyin": chosen["pinyin"] if chosen else None,
                "title": title,
                "candidate_count": len(candidates),
                "candidates": candidates[:6],
                "error": error,
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            if chosen:
                log_line(log_path, f"[{pos}/{total}] search {word}: {chosen['code']} ({chosen['pinyin']})")
            else:
                log_line(log_path, f"[{pos}/{total}] search {word}: NOT FOUND error={error} candidates={len(candidates)}")

        entry: dict[str, Any] = {
            "idx": idx,
            "hanzi": word,
            "pinyin": pinyin,
            "code": meta.get("code"),
            "unit": meta.get("unit"),
            "unit_id": meta.get("unit_id"),
            "zhonga_pinyin": meta.get("zhonga_pinyin"),
            "audio": AUDIO_NAME.format(idx=idx) if meta.get("code") else None,
            "bytes": None,
            "md5": None,
            "ok": False,
            "error": meta.get("error"),
        }

        if not meta.get("code"):
            results.append(entry)
            continue

        valid_cached = False
        if audio_path.exists() and not force:
            cached = audio_path.read_bytes()
            valid_cached = is_mp3_frame(cached) and len(cached) > 1000
        if not valid_cached:
            try:
                body = fetcher.audio(str(meta["code"]))
                content_type = ""
                if not is_mp3_frame(body):
                    raise FetchError(
                        f"response is not an MP3 frame ({len(body)} bytes, {body[:16]!r})"
                    )
                audio_path.write_bytes(body)
                log_line(log_path, f"[{pos}/{total}] audio {word}: {len(body)} bytes")
            except FetchError as exc:
                entry["error"] = str(exc)
                log_line(log_path, f"[{pos}/{total}] audio {word}: ERROR {exc}")
                results.append(entry)
                continue

        data = audio_path.read_bytes()
        if is_mp3_frame(data) and len(data) > 1000:
            entry["ok"] = True
            entry["bytes"] = len(data)
            entry["md5"] = hashlib.md5(data).hexdigest()
            entry["error"] = None
        else:
            entry["error"] = "downloaded file failed MP3 header check"
        results.append(entry)

    (stage / "manifest.json").write_text(
        json.dumps({"source": SITE, "generated_at": int(time.time()), "cards": results}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return results


def apply_results(stage: Path, results: list[dict[str, Any]]) -> None:
    failed = [item for item in results if not item["ok"]]
    if failed:
        names = ", ".join(f"#{item['idx']} {item['hanzi']}" for item in failed[:12])
        more = f" (+{len(failed) - 12})" if len(failed) > 12 else ""
        raise SystemExit(f"Cannot apply: {len(failed)} card(s) without a valid recording: {names}{more}")

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    for old in AUDIO_DIR.glob("zhonga-*.mp3"):
        if old.name not in {item["audio"] for item in results}:
            old.unlink()
    for item in results:
        src = stage / "audio" / f"{int(item['idx']):03d}.mp3"
        shutil.copyfile(src, AUDIO_DIR / item["audio"])

    seed = read_seed()
    by_idx = {int(item["idx"]): item for item in results}
    for card in seed.get("cards", []):
        item = by_idx.get(int(card.get("idx") or 0))
        if item:
            card["audio"] = item["audio"]
    SEED_PATH.write_text(json.dumps(seed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Installed {len(results)} recordings into {AUDIO_DIR} and updated seed_cards.json")
    print("Run tools/pack_seed_data.py to embed the updated seed into kai_seed_data.py.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, default=DEFAULT_STAGE, help="staging directory (default: data/tmp/zhonga_fetch)")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between search requests (robots.txt asks for 2)")
    parser.add_argument("--audio-delay", type=float, default=0.8, help="seconds between audio downloads")
    parser.add_argument("--force", action="store_true", help="ignore cached search results and audio files")
    parser.add_argument("--apply", action="store_true", help="copy recordings into static/audio and update seed_cards.json")
    args = parser.parse_args(argv)

    stage: Path = args.stage
    stage.mkdir(parents=True, exist_ok=True)
    results = fetch_all(stage, args.delay, args.audio_delay, args.force)
    ok = sum(1 for item in results if item["ok"])
    print(f"Fetched {ok}/{len(results)} recordings (stage: {stage})")
    for item in results:
        if not item["ok"]:
            print(f"  FAILED #{item['idx']} {item['hanzi']}: {item.get('error') or 'no code'}")
    if args.apply:
        apply_results(stage, results)
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
