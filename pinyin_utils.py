"""Pinyin normalisation and strict tone-aware comparison.

The learner types tone marks directly (the browser turns digits 1–5 into
accented vowels) or pastes accented pinyin.  Comparison ignores spaces,
apostrophes and letter case, treats ü as plain u, but never ignores tones.
"""
from __future__ import annotations

import re
import unicodedata

TONE_MARKS = {
    1: {"a": "ā", "o": "ō", "e": "ē", "i": "ī", "u": "ū", "ü": "ǖ"},
    2: {"a": "á", "o": "ó", "e": "é", "i": "í", "u": "ú", "ü": "ǘ"},
    3: {"a": "ǎ", "o": "ǒ", "e": "ě", "i": "ǐ", "u": "ǔ", "ü": "ǚ"},
    4: {"a": "à", "o": "ò", "e": "è", "i": "ì", "u": "ù", "ü": "ǜ"},
    5: {"a": "a", "o": "o", "e": "e", "i": "i", "u": "u", "ü": "ü"},
}

TONED_TO_BASE: dict[str, str] = {}
for _table in TONE_MARKS.values():
    for _base, _marked in _table.items():
        if _marked != _base:
            TONED_TO_BASE[_marked] = _base
# Rare syllabic interjections (呣, 嗯, etc.)
TONED_TO_BASE.update({"ń": "n", "ň": "n", "ǹ": "n", "ḿ": "m", "m̀": "m"})

VOWELS = "aeiouü"
_SEPARATORS_RE = re.compile(r"[\s'’‘\-·]+")

# Toneless Hanyu Pinyin syllables, used to find where the toned syllable starts
# when continuous input merges neutral-tone syllables with the next one
# (for example "zen3meyang4" or "mashi4").
PINYIN_SYLLABLES = frozenset(
    """
    a ai an ang ao ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu
    ca cai can cang cao ce cen ceng ci cong cou cu cuan cui cun cuo
    cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo
    da dai dan dang dao de dei den deng di dia dian diao die ding diu dong dou du duan dui dun duo
    e ei en eng er fa fan fang fei fen feng fo fou fu
    ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo
    ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo
    ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun
    ka kai kan kang kao ke kei ken keng kong kou ku kua kuai kuan kuang kui kun kuo
    la lai lan lang lao le lei leng li lia lian liang liao lie lin ling liu lo long lou lu luan lun luo lü lüe
    ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu
    na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu nuan nun nuo nü nüe
    o ou pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu
    qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun
    ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo
    sa sai san sang sao se sen seng si song sou su suan sui sun suo
    sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo
    ta tai tan tang tao te teng ti tian tiao tie ting tong tou tu tuan tui tun tuo
    wa wai wan wang wei wen weng wo wu
    xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun
    ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun
    za zai zan zang zao ze zei zen zeng zi zong zou zu zuan zui zun zuo
    zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui zhun zhuo
    m n ng hm hng
    """.split()
)


def _normalize_syllable_text(text: str) -> str:
    return text.lower().replace("u:", "ü").replace("v", "ü")


def _split_last_syllable(text: str) -> tuple[str, str]:
    """Split a toneless run into ``(prefix, last_syllable)``.

    Returns ``("", text)`` when the whole run is one syllable or cannot be
    split; erhua (``dianr``) is kept as the last syllable.
    """
    value = _normalize_syllable_text(text)
    if value in PINYIN_SYLLABLES:
        return "", value
    for idx in range(1, len(value)):
        if value[idx:] in PINYIN_SYLLABLES:
            return value[:idx], value[idx:]
    if len(value) > 2 and value.endswith("r"):
        base = value[:-1]
        if base in PINYIN_SYLLABLES:
            return "", base + "r"
        prefix, last = _split_last_syllable(base)
        if last in PINYIN_SYLLABLES:
            return prefix, last + "r"
    return "", value


def apply_tone_to_run(run: str, tone: int) -> str:
    """Apply a tone to the last syllable of a typed run (continuous input)."""
    clean = _replace_vowels(run, TONED_TO_BASE)
    prefix, last = _split_last_syllable(clean)
    if prefix and last:
        return prefix + apply_tone(last, tone)
    return apply_tone(clean, tone)


def _replace_vowels(text: str, mapping: dict[str, str]) -> str:
    return "".join(mapping.get(ch, ch) for ch in text)


def normalize_pinyin(text: str) -> str:
    """Case/space/apostrophe-insensitive key that keeps tone marks.

    Numeric pinyin (``ni3 hao3``) is converted to tone marks first.
    """
    value = unicodedata.normalize("NFC", text or "").strip().lower()
    if re.search(r"[0-5]", value):
        value = numeric_pinyin_to_marks(value).lower()
    value = value.replace("u:", "ü").replace("v", "ü")
    value = _SEPARATORS_RE.sub("", value)
    return unicodedata.normalize("NFC", value)


_U_DIAERESIS_RE = re.compile(r"([uU])\u0308")


def _fold_u_umlaut(text: str) -> str:
    """Equate ü (and ǖǘǚǜ) with plain u (and ūúǔù) for answer checking.

    Stored keys from ``normalize_pinyin`` keep ü, so database and audio
    lookups stay stable.
    """
    decomposed = unicodedata.normalize("NFD", text or "")
    return unicodedata.normalize("NFC", _U_DIAERESIS_RE.sub(r"\1", decomposed))


def pinyin_plain(text: str, keep_spaces: bool = False) -> str:
    """Toneless pinyin (ü is preserved)."""
    value = unicodedata.normalize("NFC", text or "").strip().lower()
    value = _replace_vowels(value, TONED_TO_BASE)
    value = value.replace("u:", "ü").replace("v", "ü").replace("ń", "n").replace("ň", "n").replace("ǹ", "n")
    if keep_spaces:
        return re.sub(r"\s+", " ", value).strip()
    return normalize_pinyin(value)


def has_tone_marks(text: str) -> bool:
    value = unicodedata.normalize("NFC", text or "")
    return any(ch in TONED_TO_BASE for ch in value)


def display_pinyin(text: str) -> str:
    """Tidy spacing for display: single spaces, no spaces around apostrophes."""
    value = unicodedata.normalize("NFC", (text or "").strip())
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s*'\s*", "'", value)
    return value


def compare_pinyin(expected: str, entered: str) -> dict:
    """Compare pinyin strictly, including tones.

    ü and its toned forms are equated to u / ūúǔù because the learner may not
    have ü on the Latin keyboard layout.  Returns ``status`` in
    {correct, tone_error, wrong, empty} and a ``detail`` explaining tone
    errors (missing_tones / wrong_tones).
    """
    exp = _fold_u_umlaut(normalize_pinyin(expected))
    usr = _fold_u_umlaut(normalize_pinyin(entered))
    if not usr:
        return {
            "status": "empty",
            "detail": "empty",
            "normalized_input": "",
            "expected_normalized": exp,
        }
    if usr == exp:
        return {
            "status": "correct",
            "detail": "exact",
            "normalized_input": usr,
            "expected_normalized": exp,
        }
    if pinyin_plain(usr) == pinyin_plain(exp):
        detail = "missing_tones" if not has_tone_marks(usr) else "wrong_tones"
        return {
            "status": "tone_error",
            "detail": detail,
            "normalized_input": usr,
            "expected_normalized": exp,
        }
    return {
        "status": "wrong",
        "detail": "letters",
        "normalized_input": usr,
        "expected_normalized": exp,
    }


def _tone_position(syllable: str) -> int | None:
    """Index of the vowel that receives the tone mark (standard rules)."""
    lower = syllable.lower()
    if "a" in lower:
        return lower.index("a")
    if "e" in lower:
        return lower.index("e")
    if "ou" in lower:
        return lower.index("ou")
    for idx in range(len(lower) - 1, -1, -1):
        if lower[idx] in VOWELS:
            return idx
    return None


def apply_tone(syllable: str, tone: int) -> str:
    """Apply tone 1–5 to a single pinyin syllable (v is treated as ü)."""
    syl = syllable.replace("u:", "ü").replace("U:", "Ü").replace("v", "ü").replace("V", "Ü")
    tone = int(tone)
    if tone in (0, 5) or tone not in TONE_MARKS:
        return syl
    pos = _tone_position(syl)
    if pos is None:
        return syl
    base = syl[pos].lower()
    if base not in TONE_MARKS[tone]:
        return syl
    marked = TONE_MARKS[tone][base]
    return syl[:pos] + marked + syl[pos + 1 :]


_SYLLABLE_RE = re.compile(r"([A-Za-züÜ]+)([0-5])?")


def numeric_pinyin_to_marks(text: str) -> str:
    """Convert numeric pinyin such as ``ping2guo3`` / ``nv3er2`` to tone marks.

    Already accented pinyin without digits is returned with spacing tidied.
    """
    raw = unicodedata.normalize("NFC", (text or "").strip())
    if not raw:
        return ""
    raw = raw.replace("u:", "ü").replace("U:", "Ü")
    has_digit = bool(re.search(r"[0-5]", raw))
    if not has_digit:
        raw = raw.replace("v", "ü").replace("V", "Ü")
        return display_pinyin(raw)

    def repl(match: re.Match[str]) -> str:
        syllable, digit = match.group(1), match.group(2)
        if digit is None:
            return syllable.replace("v", "ü").replace("V", "Ü")
        return apply_tone_to_run(syllable, int(digit))

    converted = _SYLLABLE_RE.sub(repl, raw)
    converted = converted.replace("v", "ü").replace("V", "Ü")
    return display_pinyin(converted)
