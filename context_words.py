"""Word segmentation for Kai context sentences.

Pure dynamic-programming algorithm over the unified cost table from
``kai_dictionary.py``.  ``app.load_word_data`` builds the data dictionary
once (card vocabulary, extra dictionary words, components, costs) and the
Flask layer calls :func:`segment_context_words` with it.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

CJK_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]+$")
CJK_ANY_RE = re.compile(r"[\u3400-\u9fff]")
WORD_JOIN_COST = 2.0
UNKNOWN_CHAR_COST = 30.0


def build_word_data(
    cards: Iterable[dict[str, Any]],
    components: dict[str, Any],
    extra_words: dict[str, tuple[str, str, float]],
    costs: dict[str, float],
) -> dict[str, Any]:
    """Build the cached word data dictionary from cards and extra words."""
    lexicon: dict[str, dict[str, str]] = {}
    for card in cards:
        word = str(card.get("hanzi") or "")
        if word and word not in lexicon:
            lexicon[word] = {
                "pinyin": str(card.get("pinyin") or ""),
                "meaning": str(card.get("ru") or ""),
            }
    for word, entry in extra_words.items():
        if word in lexicon:
            continue
        pinyin, meaning = entry[0], entry[1]
        lexicon[word] = {"pinyin": pinyin, "meaning": meaning}
    max_len = max((len(word) for word in lexicon), default=1)
    return {
        "words": lexicon,
        "costs": costs,
        "components": components,
        "max_len": max_len,
    }


def segment_context_words(
    text: str,
    target: str = "",
    target_entry: dict[str, str] | None = None,
    *,
    data: dict[str, Any],
) -> list[dict[str, str]]:
    """Split a context sentence into words with pinyin and Russian meanings.

    Every token concatenates back to the original sentence.  Words known from
    the HSK decks use their pinyin/card meaning; extra words from
    ``kai_dictionary.py`` (such as 后边, 每天 or 买到) use their dictionary
    pinyin and Russian gloss; other single characters fall back to the
    character gloss.  Multi-character words can win only when they are both
    in the lexicon and present in the unified cost table (blocked strings are
    absent from it).  The studied target word is always kept as one token
    when it occurs in the sentence.
    """
    value = str(text or "")
    if not value:
        return []
    lexicon = data["words"]
    costs = data["costs"]
    components = data["components"]
    max_len = data["max_len"]
    target = str(target or "")
    forced: dict[int, int] = {}
    if target and target in value:
        start = 0
        while True:
            pos = value.find(target, start)
            if pos < 0:
                break
            forced[pos] = pos + len(target)
            start = pos + len(target)
    forced_inside: set[int] = set()
    for start, end in forced.items():
        forced_inside.update(range(start + 1, end))
    length = len(value)
    inf = float("inf")
    best = [inf] * (length + 1)
    back: list[tuple[str, int] | None] = [None] * (length + 1)
    best[0] = 0.0
    for i in range(length):
        if best[i] == inf:
            continue
        if i in forced:
            end = forced[i]
            word = value[i:end]
            cost = costs.get(word, WORD_JOIN_COST) + 0.01
            if best[i] + cost < best[end]:
                best[end] = best[i] + cost
                back[end] = ("forced", i)
            continue
        if i in forced_inside:
            continue
        ch = value[i]
        if not CJK_ANY_RE.match(ch):
            j = i + 1
            while j < length and not CJK_ANY_RE.match(value[j]) and j not in forced:
                j += 1
            if best[i] <= best[j]:
                best[j] = best[i]
                back[j] = ("plain", i)
            continue
        cost = costs.get(ch, UNKNOWN_CHAR_COST)
        if best[i] + cost < best[i + 1]:
            best[i + 1] = best[i] + cost
            back[i + 1] = ("char", i)
        for size in range(2, min(max_len, length - i) + 1):
            if any(i < start < i + size for start in forced):
                continue
            word = value[i:i + size]
            if word not in lexicon or not CJK_RE.match(word):
                continue
            cost = costs.get(word)
            if cost is None:
                continue
            if best[i] + cost < best[i + size]:
                best[i + size] = best[i] + cost
                back[i + size] = ("word", i)
    if back[length] is None:
        return [{"text": value}]
    pieces: list[tuple[str, int, int]] = []
    cursor = length
    while cursor > 0:
        step = back[cursor]
        if step is None:
            return [{"text": value}]
        kind, start = step
        pieces.append((kind, start, cursor))
        cursor = start
    pieces.reverse()
    tokens: list[dict[str, str]] = []
    for kind, start, end in pieces:
        part = value[start:end]
        if kind == "plain":
            if tokens and not CJK_ANY_RE.search(tokens[-1]["text"]):
                tokens[-1]["text"] += part
            else:
                tokens.append({"text": part})
            continue
        if target and part == target and target_entry is not None:
            entry = target_entry
        elif part in lexicon:
            entry = lexicon[part]
        elif len(part) == 1:
            comp = components.get(part) or {}
            entry = {"pinyin": str(comp.get("p") or ""), "meaning": str(comp.get("d") or "")}
        else:
            entry = {"pinyin": "", "meaning": ""}
        tokens.append({
            "text": part,
            "pinyin": str(entry.get("pinyin") or ""),
            "meaning": str(entry.get("meaning") or ""),
        })
    return tokens
