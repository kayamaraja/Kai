"""Build static/vendor/components.json from the Make Me a Hanzi dictionary.

Source: tools/mmah_dictionary.txt (one JSON object per line, LGPLv3) with the
Russian glosses from tools/ru_translations.json or, when that generated cache
file is absent, from the embedded kai_seed_data.py.

Usage:
    python tools/build_components.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DICT_PATH = ROOT / "tools" / "mmah_dictionary.txt"
TRANSLATIONS = ROOT / "tools" / "ru_translations.json"
OUT = ROOT / "static" / "vendor" / "components.json"

CJK_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]$")


def norm(value: str) -> str:
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", value or "")
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def dedupe_meaning(value: str) -> str:
    """Drop repeated Russian glosses while keeping the original groups.

    Machine translations often repeat a word inside one group or across the
    semicolon-separated groups ("человек, человек; люди").  Compare tokens
    case-insensitively and with ё/е unified, keep the first spelling and the
    original comma/semicolon layout of the remaining senses.
    """
    text = norm(str(value or ""))
    if not text:
        return ""
    groups: list[str] = []
    seen: set[str] = set()
    for group in text.split(";"):
        items: list[str] = []
        for item in group.split(","):
            item = norm(item)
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


def main() -> int:
    if not DICT_PATH.is_file():
        raise SystemExit(f"Нет файла словаря: {DICT_PATH}")
    translations: dict[str, str] = {}
    if TRANSLATIONS.is_file():
        translations = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    else:
        from kai.kai_seed_data import load_translations as load_embedded_translations

        translations = dict(load_embedded_translations())

    chars: dict[str, dict[str, str]] = {}
    missing_ru = 0
    for line in DICT_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        ch = row.get("character") or ""
        if not ch:
            continue
        definition = norm(row.get("definition") or "")
        ru = dedupe_meaning(translations.get(definition, "")) if definition else ""
        if definition and not ru:
            missing_ru += 1
        decomposition = (row.get("decomposition") or "").strip()
        entry: dict[str, str] = {}
        pinyin = row.get("pinyin") or []
        if isinstance(pinyin, str):
            pinyin = [pinyin]
        if pinyin:
            entry["p"] = ", ".join(str(p) for p in pinyin if p)
        if ru or definition:
            entry["d"] = ru or definition
        radical = (row.get("radical") or "").strip()
        if radical:
            entry["r"] = radical
        # Only keep meaningful decompositions ("？" means unknown).
        if decomposition and decomposition.strip("？"):
            entry["dec"] = decomposition
        if entry:
            chars[ch] = entry

    payload = {
        "source": "Make Me a Hanzi dictionary (LGPLv3); Russian glosses cached offline",
        "chars": chars,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"OK: {len(chars)} иероглифов -> {OUT} ({OUT.stat().st_size} байт), без перевода: {missing_ru}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
