"""Download Hanzi Writer stroke data for a set of characters.

Files are cached locally as ``static/vendor/hanzi-writer-data/uXXXX.json`` so
stroke-order animation works offline.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "static" / "vendor" / "hanzi-writer-data"
CDN = "https://cdn.jsdelivr.net/npm/hanzi-writer-data@2.0/{}.json"
UA = "Kai/1.0 (local study app)"


def cache_path(char: str) -> Path:
    return CACHE / f"u{ord(char):04x}.json"


def fetch_one(char: str) -> tuple[str, bool, str]:
    path = cache_path(char)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("strokes"):
                return char, True, "cached"
        except Exception:
            pass
    url = CDN.format(urllib.parse.quote(char))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
        data = json.loads(raw.decode("utf-8"))
        if not data.get("strokes"):
            return char, False, "unexpected payload"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(path)
        return char, True, "downloaded"
    except urllib.error.HTTPError as exc:
        return char, False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return char, False, str(exc)


def fetch_many(chars: list[str], workers: int = 12) -> list[tuple[str, bool, str]]:
    unique = sorted(set(chars))
    results: list[tuple[str, bool, str]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_one, ch): ch for ch in unique}
        for fut in as_completed(futures):
            results.append(fut.result())
    return sorted(results)


def default_seed_files() -> list[Path]:
    """Generated seed JSON files if present (fallback: embedded kai_seed_data)."""
    paths = [ROOT / "seed_cards.json"]
    decks_dir = ROOT / "seed_decks"
    if decks_dir.is_dir():
        paths.extend(sorted(decks_dir.glob("*.json")))
    return [path for path in paths if path.is_file()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chars", nargs="*", help="characters (default: from all bundled seed files)")
    parser.add_argument(
        "--seed",
        action="append",
        default=None,
        help="generated seed JSON file (repeatable; default: embedded kai_seed_data.py)",
    )
    args = parser.parse_args()

    if args.chars:
        chars = list("".join(args.chars))
    else:
        seeds = [Path(path) for path in args.seed] if args.seed else default_seed_files()
        chars = []
        if seeds:
            for seed_path in seeds:
                seed = json.loads(seed_path.read_text(encoding="utf-8"))
                chars.extend(ch for card in seed["cards"] for ch in card["hanzi"])
        else:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            from kai.kai_seed_data import bundled_seed_entries

            for _name, seed in bundled_seed_entries():
                chars.extend(ch for card in seed["cards"] for ch in card["hanzi"])

    results = fetch_many(chars)
    failed = [(c, msg) for c, ok, msg in results if not ok]
    for c, msg in failed:
        print(f"FAILED {c}: {msg}", file=sys.stderr)
    print(f"Ready: {len(results) - len(failed)}/{len(results)} characters")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
