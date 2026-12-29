"""Build ``kai_dictionary.py``: extra Chinese words for context segmentation.

Context sentences are split into words so that clicking a character shows the
meaning of its word in the sentence.  The HSKStory decks cover 10 898 card
words, but natural sentences also use common words that are not card prompts
(for example 后边 in «我家在学校后边。»).  This script builds a compact bundled
lexicon of such words:

* word list and frequencies: jieba ``dict.txt.big`` (MIT);
* pinyin and English definitions: CC-CEDICT (CC BY-SA 4.0);
* Russian glosses: curated overrides for frequent words plus Google Translate
  of the cleaned CC-CEDICT definitions, cached locally while building.

Words already present in the HSKStory seeds are skipped (the app uses the
curated card meanings for them).  The generated ``kai_dictionary.py`` is
checked in, so the application works fully offline and needs no source files.

Usage:
    python tools/build_word_dict.py            # translate missing strings and write module
    python tools/build_word_dict.py --dry-run  # only report counts
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import math
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from pypinyin import Style, pinyin as pypinyin

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kai.kai_seed_data import bundled_seed_entries  # noqa: E402
from kai.pinyin_utils import numeric_pinyin_to_marks  # noqa: E402

OUT = ROOT / "kai" / "kai_dictionary.py"
CACHE_DIR = ROOT / "data" / "tmp" / "word-dict-build"
JIEBA_PATH = CACHE_DIR / "jieba_dict.txt"
CEDICT_PATH = CACHE_DIR / "cedict.txt.gz"
EN_RU_CACHE = CACHE_DIR / "en_ru_cache.json"
CURATION_PATH = ROOT / "tools" / "word_curation.json"
JIEBA_URL = "https://raw.githubusercontent.com/fxsjy/jieba/master/extra_dict/dict.txt.big"
CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
TRANSLATE_ENDPOINTS = (
    "https://translate.googleapis.com/translate_a/t",
    "https://clients5.google.com/translate_a/t",
)

MIN_FREQ = 20          # rare entries need a higher bar unless used in a bundled example
TOP_FREQ_WORDS = 8000  # most frequent extra words always bundled
BATCH_SIZE = 40
LINE_WIDTH = 120
CJK_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]+$")
UNKNOWN_CHAR_COST = 30.0

# Segmentation costs (in natural-log units, later stored as integer hundredths).
# Curated words are capped below their character split so they can win in context;
# a few very short/ambiguous strings are blocked from ever winning as a token.
BLOCK = set("""
他用 里加 文书 上装 长三 美的 中流 进水 性行为 台前 开行 双方同意 把门
""".split())
BOOST_CARD = {"网购", "有一点儿", "段落"}
COST_ADJ = {
    "段落": -2.2, "分钟": -1.0, "家乡": -1.3,
    "周一": -3.5, "周二": -3.5, "周三": -3.5, "周四": -3.5,
    "周五": -3.5, "周六": -3.5, "周日": -3.5,
    "主打": -4.0, "污水": -0.5,
}
CUSTOM_BASE = {
    "有一点儿": 15.9, "十天干": 19.8, "坐下来": 16.1,
    "好几天": 16.1, "出门前": 16.6, "每到": 13.5,
}

META_PREFIXES = (
    "variant of", "see ", "also written", "surname ", "old variant", "abbr.",
    "used in", "erhua variant", "Japanese variant", "archaic variant",
    "ancient variant", "same as", "CL:", "Classifier:", "Taiwan pr.",
)

# Frequent context words where machine translation of CC-CEDICT glosses reads
# poorly or misses the everyday meaning.  These Russian glosses are authored
# for the app and take priority over automatic translations.
MEANING_OVERRIDES: dict[str, str] = {
    "一个": "один; какой-то",
    "这种": "такой, подобный; этого рода",
    "这位": "этот (о человеке)",
    "不能": "нельзя, не мочь",
    "警方": "полиция",
    "多年": "много лет; долгие годы",
    "一点": "немного, чуть-чуть",
    "一次": "один раз; однажды",
    "有人": "кто-то; есть люди",
    "村民": "сельские жители, деревенские",
    "第一": "первый",
    "年轻人": "молодой человек; молодёжь",
    "人们": "люди",
    "一块": "кусок; вместе",
    "北京": "Пекин",
    "几个": "несколько",
    "放进": "класть внутрь, положить в",
    "有点": "немного, слегка",
    "不少": "немало, довольно много",
    "越来越": "всё более, всё больше",
    "第一次": "в первый раз, впервые",
    "轻轻": "легонько, тихо, слегка",
    "小狗": "щенок, собачка",
    "一种": "один вид, разновидность",
    "喝茶": "пить чай",
    "走进": "входить, войти",
    "令人": "заставлять, вызывать (чувство)",
    "远处": "даль, отдалённое место",
    "不会": "не уметь; вряд ли",
    "带来": "приносить, принести",
    "二十": "двадцать",
    "小店": "маленький магазин, ларёк",
    "河水": "речная вода",
    "不该": "не следует, не должен",
    "多种": "многие виды; разнообразный",
    "村里": "в деревне; деревня",
    "唱歌": "петь",
    "不是": "не; нет",
    "大雨": "сильный дождь, ливень",
    "小事": "мелочь, пустяк",
    "河边": "берег реки",
    "全家": "вся семья",
    "海边": "морской берег, побережье",
    "古城": "древний город",
    "春节": "Праздник весны (Китайский Новый год)",
    "就要": "вот-вот, собираться (сделать)",
    "街上": "на улице",
    "下月": "в следующем месяце",
    "不好": "плохо, нехорошо",
    "大声": "громко, громким голосом",
    "还有": "ещё есть; кроме того",
    "热水": "горячая вода",
    "十二": "двенадцать",
    "不停": "не переставая, беспрестанно",
    "双手": "обеими руками",
    "沿着": "вдоль, по",
    "变得": "становиться, стать",
    "小鸟": "птичка",
    "写下": "записывать, записать",
    "洗衣": "стирать, стирка",
    "本月": "в этом месяце",
    "百年": "сто лет, век",
    "海上": "в море, морской",
    "一遍": "один раз, ещё раз",
    "传来": "доноситься (о звуке)",
    "聊天": "болтать, беседовать",
    "今晚": "сегодня вечером",
    "家里": "дома; в семье",
    "在家": "дома, на дому",
    "后边": "задняя сторона; позади, сзади",
    "前边": "передняя сторона; впереди, спереди",
    "里边": "внутренняя сторона; внутри",
    "上边": "верх; наверху, сверху",
    "下边": "низ; внизу, снизу",
    "后边儿": "задняя сторона; позади, сзади",
    "前边儿": "передняя сторона; впереди, спереди",
    "里边儿": "внутренняя сторона; внутри",
    "上边儿": "верх; наверху, сверху",
    "下边儿": "низ; внизу, снизу",
    "每天": "каждый день, ежедневно",
    "每周": "каждую неделю, еженедельно",
    "每月": "каждый месяц, ежемесячно",
    "每年": "каждый год, ежегодно",
    "回家": "возвращаться домой",
    "吃饭": "есть, принимать пищу",
    "听到": "слышать, услышать",
    "看到": "видеть, увидеть",
    "找到": "находить, найти",
    "看书": "читать книги",
    "地上": "на земле, на полу",
    "一家": "одна семья; один (о заведении)",
    "不想": "не хотеть, не желать",
    "大桥": "большой мост",
    "上海": "Шанхай",
    "一声": "один звук; возглас",
    "大雪": "сильный снег, снегопад",
    "早点": "пораньше; завтрак",
    "小路": "тропинка, дорожка",
    "毕业典礼": "выпускная церемония",
    "露出": "показывать, обнажать; появляться",
    "驶入": "въезжать, входить (о транспорте)",
    "总会": "всегда, постоянно; штаб-квартира",
    "百米": "сто метров",
    "递给": "передавать, дать (кому-то)",
    "赶到": "поспевать, вовремя добраться",
    "坐车": "ехать на транспорте",
    "推开": "открывать толчком; отталкивать",
    "国内": "внутри страны, внутренний",
    "受害者": "пострадавший, жертва",
    "心中": "в душе, в мыслях",
    "大门": "входная дверь, ворота",
    "一口": "один глоток, кусок; за один раз",
    "下雪": "идти (о снеге), снегопад",
    "带回": "привезти обратно, принести с собой",
    "带上": "взять с собой",
    "楼上": "наверху; на верхнем этаже",
    "老朋友": "старый друг",
    "三次": "три раза",
    "拿出": "вынуть, достать",
    "考上": "сдать экзамен и поступить (в вуз)",
    "放下": "положить, опустить; отложить",
    "小树": "деревце, маленькое дерево",
    "深受": "сильно (подвергаться); пользоваться (уважением)",
    "建成": "построить, быть построенным",
    "有权": "иметь право",
    "各方": "все стороны",
    "落叶": "опавшие листья; листопад",
    "响起": "прозвучать, раздаться (о звуке)",
    "日渐": "день ото дня, постепенно",
    "结冰": "замерзать, покрываться льдом",
    "遇难者": "жертва, погибший",
    "一周": "одна неделя",
    "紧紧": "крепко, плотно",
    "赶来": "поспешить, примчаться (сюда)",
    "青蛙": "лягушка",
    "救出": "спасти, извлечь (из опасности)",
    "花瓶": "ваза для цветов",
    "闻到": "уловить запах, почувствовать запах",
    "房产": "недвижимость",
    "木板": "доска, деревянная плита",
    "呼喊": "кричать, выкрикивать; звать",
    "见到": "увидеть, встретить",
    "想到": "подумать о; вспомнить",
    "往前": "вперёд; раньше",
    "回老家": "вернуться на родину, в родные места",
    "错字": "опечатка, ошибочно написанный иероглиф",
    "事事": "всё, каждое дело",
    "事由": "причина, обстоятельства дела",
    "下山": "спуститься с горы; зайти (о солнце)",
    "带给": "принести, доставить (кому-то)",
    "存钱": "копить деньги; класть деньги на счёт",
    "大风": "сильный ветер",
    "挤满": "быть забитым, переполненным",
    "差点": "чуть не, едва не",
    "行李箱": "чемодан",
    "对准": "направить на, прицелиться в",
    "大笔": "крупный (о сумме денег)",
    "看不清": "не разглядеть, не видеть чётко",
    "离不开": "не обойтись без, быть неотделимым от",
    "登上": "подняться на, взойти на",
    "开门": "открывать дверь; открываться (о заведении)",
    "爬山": "подниматься в горы, ходить в поход",
    "骑车": "ехать на велосипеде",
    "洗手": "мыть руки",
    "停电": "отключение электроэнергии",
    "不再": "больше не",
    "两边": "обе стороны, с обеих сторон",
    "一套": "набор, комплект",
    "升起": "подниматься, восходить",
    "赚钱": "зарабатывать деньги",
    "省钱": "экономить деньги",
    "那天": "в тот день",
    "小桥": "мостик, маленький мост",
    "小牛": "телёнок, бычок",
    "流星": "метеор; падающая звезда",
    "元宵节": "Праздник фонарей (Юаньсяо)",
    "自带": "приносить с собой (своё)",
    "外科医生": "хирург",
    "甲乙": "первые два (из десяти небесных стволов); А и Б",
    "模具": "форма, пресс-форма; шаблон",
    "止损": "стоп-лосс; остановить убытки",
    "老将": "старый военачальник; опытный игрок",
    "麋鹿": "олень Давида (редкий китайский олень)",
    "重庆": "Чунцин",
    "春分": "весеннее равноденствие (Чуньфэнь)",
    "木瓜": "папайя",
    "铁丝": "железная проволока",
    "海龟": "морская черепаха",
    "主持人": "ведущий (теле- или радиопередачи); распорядитель",
    "清明节": "Цинмин (праздник поминовения усопших)",
    "三国": "Троецарствие; три государства",
    "临场": "на месте (выступления, экзамена); по ситуации",
    "乡镇": "посёлки и волости; небольшие города",
    "外企": "иностранное предприятие",
    "花坛": "клумба, цветник",
    "义诊": "бесплатная медицинская помощь (консультация)",
}

# Pinyin fixes for overridden words where CC-CEDICT capitalises common words
# due to a separate surname/brand reading.
PINYIN_OVERRIDES: dict[str, str] = {
    "一家": "yī jiā",
    "全家": "quán jiā",
    "大桥": "dà qiáo",
    "大雪": "dà xuě",
    "春节": "Chūn jié",
    "北京": "Běi jīng",
    "上海": "Shàng hǎi",
    "小桥": "xiǎo qiáo",
    "重庆": "Chóng qìng",
    "系上": "xì shàng",
}


def ensure_sources() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for path, url in ((JIEBA_PATH, JIEBA_URL), (CEDICT_PATH, CEDICT_URL)):
        if path.is_file() and path.stat().st_size > 0:
            continue
        print(f"Downloading {url} -> {path}", flush=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as response, path.open("wb") as out:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)


def load_jieba(path: Path) -> tuple[dict[str, int], int]:
    freq: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split(" ")
        if len(parts) >= 2:
            try:
                value = int(parts[1])
            except ValueError:
                continue
            if value > 0:
                freq[parts[0]] = value
    return freq, sum(freq.values())


def load_cedict(path: Path) -> dict[str, dict[str, Any]]:
    variants: dict[str, list[dict[str, Any]]] = {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("#") or not line.strip():
                continue
            trad, simp, rest = line.split(" ", 2)
            start = rest.index("[")
            end = rest.index("]", start)
            pinyin = rest[start + 1:end]
            defs = [d.strip() for d in rest[end + 1:].strip().strip("/").split("/") if d.strip()]
            variants.setdefault(simp, []).append({"pinyin": pinyin, "defs": defs, "trad": trad})
    # CC-CEDICT may list a proper noun (Da4 men2 «the Doors», Xiao3 dao3
    # «Kojima», Qing1 shui3 «Shimizu») before the common word.  Prefer the
    # entry whose pinyin starts lowercase; fall back to the first one (e.g.
    # 北京, 春节 are only listed capitalised).
    entries: dict[str, dict[str, Any]] = {}
    for simp, items in variants.items():
        entries[simp] = next((item for item in items if item["pinyin"][:1].islower()), items[0])
    return entries


def clean_defs(defs: list[str]) -> list[str]:
    """Keep translation-worthy CEDICT senses, without classifiers/pointers."""
    result: list[str] = []
    seen: set[str] = set()
    for raw in defs:
        text = unicodedata.normalize("NFC", raw or "").strip()
        if not text:
            continue
        if text.startswith(META_PREFIXES):
            continue
        # Drop classifier notes and long example citations in parentheses.
        text = re.sub(r"\s*\(CL:[^)]*\)", "", text)
        text = re.sub(r"\s*\((?:Example|lit\.|fig\.|coll\.|dial\.|slang)[^)]*\)", "", text)
        text = re.sub(r"\s+", " ", text).strip(" ;,")
        if not text or text.startswith(META_PREFIXES):
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def english_gloss(defs: list[str]) -> str | None:
    cleaned = clean_defs(defs)
    if not cleaned:
        return None
    parts = []
    for sense in cleaned[:2]:
        if len(sense) > 110:
            sense = sense[:107].rsplit(";", 1)[0].rstrip(" ;,") or sense[:110].rstrip(" ;,")
        parts.append(sense)
    return "; ".join(parts)


def dedupe_glosses(text: str) -> str:
    text = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
    groups: list[str] = []
    seen: set[str] = set()
    for group in text.split(";"):
        items: list[str] = []
        for item in group.split(","):
            item = item.strip()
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


def _translate_once(lines: list[str], timeout: float = 60.0) -> list[str | None] | None:
    fields = [("client", "dict-chrome-ex"), ("sl", "en"), ("tl", "ru")]
    fields.extend(("q", line) for line in lines)
    query = urllib.parse.urlencode(fields)
    last_error: Exception | None = None
    for endpoint in TRANSLATE_ENDPOINTS:
        req = urllib.request.Request(f"{endpoint}?{query}", headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            continue
        if not isinstance(payload, list) or len(payload) != len(lines):
            continue
        result: list[str | None] = []
        for item in payload:
            if isinstance(item, str):
                result.append(dedupe_glosses(item) or None)
            else:
                result.append(None)
        return result
    if last_error is not None:
        return None
    return None


def translate_lines(lines: list[str], cache: dict[str, str]) -> None:
    """Translate uncached lines in batches, storing results in ``cache``."""
    pending = [line for line in lines if line not in cache]
    if not pending:
        return
    started = time.time()
    done = 0
    for offset in range(0, len(pending), BATCH_SIZE):
        batch = pending[offset:offset + BATCH_SIZE]
        result = None
        for attempt in range(4):
            result = _translate_once(batch)
            if result is not None and all(item is not None for item in result):
                break
            time.sleep(1.5 * (attempt + 1))
        if result is None:
            continue
        for src, dst in zip(batch, result):
            if dst:
                cache[src] = dst
                done += 1
        if (offset // BATCH_SIZE) % 5 == 4:
            save_cache(cache)
            elapsed = time.time() - started
            print(f"  translated {min(offset + BATCH_SIZE, len(pending))}/{len(pending)} in {elapsed:.0f}s", flush=True)
        time.sleep(0.15)
    save_cache(cache)


def save_cache(cache: dict[str, str]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    EN_RU_CACHE.write_text(
        json.dumps(dict(sorted(cache.items())), ensure_ascii=False, indent=0) + "\n",
        encoding="utf-8",
    )


def encode_json(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.b85encode(zlib.compress(raw, 9)).decode("ascii")


def wrap_blob(name: str, blob: str) -> str:
    lines = [blob[i:i + LINE_WIDTH] for i in range(0, len(blob), LINE_WIDTH)]
    return f'{name} = """\n' + "\n".join(lines) + '\n"""\n'


HEADER = '''"""Compressed extra word dictionary for context sentence segmentation.

Generated by ``tools/build_word_dict.py`` - do not edit by hand.  Word
frequencies come from jieba's ``dict.txt.big`` (MIT); pinyin and definitions
are derived from CC-CEDICT (CC BY-SA 4.0, https://cc-cedict.org/) and
curated overrides from ``tools/word_curation.json``; Russian glosses are
machine-translated with curated overrides for frequent words.  The app merges
these entries with the HSKStory card vocabulary.  ``_COSTS_B85`` stores the
unified segmentation cost table in integer hundredths.
"""
from __future__ import annotations

import base64
import json
import zlib
from functools import lru_cache
from typing import Any

'''

FOOTER = '''

def _unpack(blob: str) -> Any:
    raw = zlib.decompress(base64.b85decode("".join(blob.split()).encode("ascii")))
    return json.loads(raw.decode("utf-8"))


@lru_cache(maxsize=1)
def load_extra_words() -> dict[str, tuple[str, str, float]]:
    """Return ``{word: (pinyin, russian_meaning, legacy_cost)}``."""
    data = _unpack(_WORDS_B85)
    return {
        word: (str(item[0]), str(item[1]), float(item[2]))
        for word, item in data.items()
    }


@lru_cache(maxsize=1)
def load_word_costs() -> dict[str, float]:
    """Return ``{word_or_char: segmentation_cost}`` in log-frequency units.

    The bundled table stores integer hundredths to keep the generated module
    compact and deterministic; values are converted back to floats here.
    """
    data = _unpack(_COSTS_B85)
    return {str(word): int(cents) / 100.0 for word, cents in data.items()}
'''


def collect_hsk_lexicon() -> tuple[set[str], list[str]]:
    words: set[str] = set()
    sentences: set[str] = set()
    for _name, seed in bundled_seed_entries():
        for card in seed.get("cards") or ():
            word = str(card.get("hanzi") or "")
            if word:
                words.add(word)
            example = str(card.get("example_hanzi") or "")
            if example:
                sentences.add(example)
    return words, sorted(sentences)


def load_curation() -> tuple[set[str], dict[str, str], dict[str, str]]:
    """Load curated word categories, glosses and pinyin overrides."""
    if not CURATION_PATH.is_file():
        raise SystemExit(f"missing curation source: {CURATION_PATH}")
    data = json.loads(CURATION_PATH.read_text(encoding="utf-8"))
    curated: set[str] = set()
    for words in (data.get("categories") or {}).values():
        curated.update(str(word) for word in words)
    meanings = {str(word): str(text) for word, text in (data.get("meanings") or {}).items()}
    overrides = {
        str(word): str(text)
        for word, text in (data.get("pinyin_overrides") or {}).items()
    }
    return curated, meanings, overrides


def pinyin_for_word(word: str) -> str:
    parts = ["".join(syllable) for syllable in pypinyin(word, style=Style.TONE, errors="ignore")]
    return " ".join(part for part in parts if part).strip()


def select_words(freq: dict[str, int], cedict: dict[str, dict[str, Any]]) -> list[str]:
    hsk_words, sentences = collect_hsk_lexicon()
    candidates = {
        word: entry
        for word, entry in cedict.items()
        if len(word) >= 2 and CJK_RE.match(word) and word not in hsk_words and freq.get(word, 0) > 0
    }
    occurring: set[str] = set()
    max_len = max((len(word) for word in candidates), default=2)
    for sentence in sentences:
        length = len(sentence)
        for i in range(length):
            for size in range(2, min(max_len, length - i) + 1):
                word = sentence[i:i + size]
                if word in candidates:
                    occurring.add(word)
    ranked = sorted(candidates, key=lambda word: -freq[word])
    top = set(ranked[:TOP_FREQ_WORDS])
    selected = [
        word for word in ranked
        if (word in occurring and freq[word] >= 1) or word in top
    ]
    return selected


def build_cost_table(
    freq: dict[str, int],
    total: int,
    base_words: set[str],
    curated: set[str],
    new_words: set[str],
) -> dict[str, int]:
    """Build integer-hundredth segmentation costs for chars and words.

    Follows the unified DP scheme: single CJK characters use their jieba
    frequency cost; curated/boosted multi-character words are capped below
    their character split; blocked words get no cost and can only be forced
    as the studied target word.
    """
    jcost = {
        word: -math.log(count / total)
        for word, count in freq.items()
        if count > 0
    }
    chars = {
        ch: cost for ch, cost in jcost.items()
        if len(ch) == 1 and CJK_RE.match(ch)
    }

    def split_cost(word: str) -> float:
        return sum(chars.get(ch, UNKNOWN_CHAR_COST) for ch in word)

    mcost: dict[str, float] = {}

    def put(word: str, base: float) -> None:
        if word in COST_ADJ:
            base += COST_ADJ[word]
        mcost[word] = max(base, 0.5)

    for word in base_words:
        if len(word) < 2 or not CJK_RE.match(word) or word in BLOCK:
            continue
        if word in CUSTOM_BASE:
            put(word, CUSTOM_BASE[word])
        elif word in curated or word in BOOST_CARD:
            put(word, min(jcost.get(word, 1e9), split_cost(word) - 0.5))
        elif word in jcost:
            put(word, jcost[word])

    for word in new_words:
        if len(word) < 2 or not CJK_RE.match(word) or word in BLOCK or word in mcost:
            continue
        base = CUSTOM_BASE.get(word, min(jcost.get(word, 1e9), split_cost(word) - 0.5))
        put(word, base)

    costs: dict[str, int] = {}
    for ch, cost in chars.items():
        costs[ch] = max(1, int(round(cost * 100)))
    for word, cost in mcost.items():
        costs[word] = max(1, int(round(cost * 100)))
    return costs


def build_entries(
    dry_run: bool = False,
) -> tuple[dict[str, list[Any]], dict[str, int], int]:
    ensure_sources()
    freq, total = load_jieba(JIEBA_PATH)
    cedict = load_cedict(CEDICT_PATH)
    curated, curation_meanings, curation_overrides = load_curation()
    pinyin_overrides = {**PINYIN_OVERRIDES, **curation_overrides}
    selected = select_words(freq, cedict)
    cache: dict[str, str] = {}
    if EN_RU_CACHE.is_file():
        try:
            cache = json.loads(EN_RU_CACHE.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}

    prepared: list[tuple[str, str, str | None, int]] = []
    skipped_no_gloss = 0
    for word in selected:
        entry = cedict[word]
        pinyin = pinyin_overrides.get(word) or numeric_pinyin_to_marks(entry["pinyin"])
        gloss = english_gloss(entry["defs"])
        if not pinyin:
            continue
        if word in MEANING_OVERRIDES:
            prepared.append((word, pinyin, None, freq[word]))
        elif gloss is None:
            skipped_no_gloss += 1
        else:
            prepared.append((word, pinyin, gloss, freq[word]))

    sources = sorted({gloss for _w, _p, gloss, _f in prepared if gloss})
    missing = [src for src in sources if src not in cache]
    print(
        f"selected={len(selected)} with_gloss={len(prepared)} skipped_no_gloss={skipped_no_gloss} "
        f"overrides={sum(1 for w in MEANING_OVERRIDES if w in cedict)} "
        f"auto_sources={len(sources)} missing_translations={len(missing)} "
        f"curated={len(curated)}",
        flush=True,
    )
    if dry_run:
        return {}, {}, len(missing)
    translate_lines(sources, cache)

    entries: dict[str, list[Any]] = {}
    unresolved = 0
    for word, pinyin, gloss, count in prepared:
        if gloss is None:
            meaning = MEANING_OVERRIDES[word]
        else:
            meaning = MEANING_OVERRIDES.get(word) or cache.get(gloss, "")
        meaning = dedupe_glosses(meaning)
        if not meaning:
            unresolved += 1
            continue
        cost = round(-math.log(count / total), 2)
        entries[word] = [pinyin, meaning, cost]

    hsk_words, _sentences = collect_hsk_lexicon()
    base_words = set(hsk_words) | set(entries)
    new_words = curated - base_words
    for word in sorted(new_words):
        pinyin = pinyin_overrides.get(word) or pinyin_for_word(word)
        meaning = dedupe_glosses(curation_meanings.get(word, ""))
        if not pinyin or not meaning:
            unresolved += 1
            print(f"warning: curated word skipped (missing data): {word}", flush=True)
            continue
        entries[word] = [pinyin, meaning, 0.0]

    costs = build_cost_table(freq, total, base_words, curated, new_words)
    for word in new_words:
        if word in entries:
            entries[word][2] = round(costs.get(word, 0) / 100.0, 2)

    if unresolved:
        print(f"warning: {unresolved} words without a Russian gloss were skipped", flush=True)
    print(
        f"entries={len(entries)} new_supplement={len(new_words)} "
        f"costs={len(costs)} (single_chars={sum(1 for w in costs if len(w) == 1)})",
        flush=True,
    )
    return entries, costs, 0


def build_module(entries: dict[str, list[Any]], costs: dict[str, int]) -> str:
    word_payload = {word: entries[word] for word in sorted(entries)}
    cost_payload = {word: int(costs[word]) for word in sorted(costs)}
    words_blob = encode_json(word_payload)
    costs_blob = encode_json(cost_payload)
    return (
        HEADER
        + wrap_blob("_WORDS_B85", words_blob)
        + "\n"
        + wrap_blob("_COSTS_B85", costs_blob)
        + FOOTER
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    entries, costs, missing = build_entries(dry_run=args.dry_run)
    if args.dry_run:
        print(f"dry run: {missing} translations missing")
        return 0
    module = build_module(entries, costs)
    namespace: dict[str, Any] = {}
    exec(compile(module, str(OUT), "exec"), namespace)  # noqa: S102 - generated local source
    loaded = namespace["load_extra_words"]()
    loaded_costs = namespace["load_word_costs"]()
    if len(loaded) != len(entries) or len(loaded_costs) != len(costs):
        raise SystemExit("generated dictionary failed self-check")
    OUT.write_text(module, encoding="utf-8", newline="\n")
    print(
        f"OK: {OUT.name} ({OUT.stat().st_size:,} bytes), "
        f"words={len(entries):,}, costs={len(costs):,}",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
