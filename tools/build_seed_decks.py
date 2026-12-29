"""Build bundled seed decks (HSK 2 – HSK 7–9) from HSKStory .apkg archives.

The original HSK 1 deck comes from ``seed_cards.json`` (built by
``tools/import_apkg.py``).  This script prepares the added levels the same way:
it keeps the deck order, tidies pinyin and example sentences, takes Russian
prompts and example translations from the local translation cache
(``tools/ru_translations.json``, or the embedded ``kai_seed_data.py`` when the
cache file is absent), and copies the word/example recordings from the archive
into ``static/audio/bundled/<deck>/``.  After rebuilding, run
``tools/pack_seed_data.py`` so the app uses the updated decks.

The source archives are not shipped with the repository; put them into
``source/`` or set ``KAI_SOURCE_DIR``.

Usage:
    python tools/build_seed_decks.py            # build every added deck
    python tools/build_seed_decks.py hsk2 hsk3  # build selected decks
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SOURCE_DIR = Path(os.environ.get("KAI_SOURCE_DIR") or (ROOT / "source"))
SEED_DECKS_DIR = ROOT / "seed_decks"
AUDIO_DIR = ROOT / "static" / "audio" / "bundled"
TRANSLATIONS = ROOT / "tools" / "ru_translations.json"
MMAH = ROOT / "static" / "vendor" / "mmah.json"

TAG_RE = re.compile(r"<[^>]+>")
AUDIO_TAG_RE = re.compile(r"""<audio\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
SOUND_RE = re.compile(r"\[sound:([^\]]+)\]")
CJK_ONLY_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]+$")
CJK_ANY_RE = re.compile(r"[\u3400-\u9fff]")
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
CJK_CLASS = "\u3400-\u4dbf\u4e00-\u9fff"
CJK_NOTE_RE = re.compile(rf"\s*\(CL:[^)]*\)")
CJK_PAREN_RE = re.compile(rf"\s*\([^()]*[{CJK_CLASS}][^()]*\)")
CJK_TAIL_RE = re.compile(rf"\s*[{CJK_CLASS}]+(?:\|[{CJK_CLASS}]+)?(?:\[[A-Za-z0-9 ]+\])?")
PINYIN_BRACKET_RE = re.compile(r"\s*\[[A-Za-z0-9 ]+\]")

# Dictionary glosses often embed Chinese characters (classifier notes, variant
# references, pinyin annotations).  A training prompt needs plain English;
# these cleaned sources are translated separately and take precedence.
PROMPT_SOURCE_OVERRIDES: dict[str, str] = {
    "noun suffix, as in 椅子 (chair)": "noun suffix (as in chair)",
    "(possessive particle, literary equivalent of 的[de5])": "possessive particle (literary equivalent)",
    "the head of an institution whose name ends in 院[yuan4]; chair of a board; university president; college dean; premier of the Republic of China": "the head of an institution; chair of a board; university president; college dean",
    "sentence-final particle, contraction of 了啊, indicating exclamation": "sentence-final particle indicating exclamation",
    "equivalent to 就可以": "to be enough; can simply",
    "erhua variant of 沒準|没准[mei2 zhun3]": "maybe; perhaps",
    "classical final particle, similar to modern 了[le5]": "classical final particle",
    "erhua variant of 老伴[lao3 ban4]": "husband or wife (of an old married couple)",
    "embryonic period (contrasted with 後天|后天[hou4 tian1])": "congenital; innate",
    "triumphant; pleased with oneself; variant of 得意洋洋[de2 yi4 yang2 yang2]": "triumphant; pleased with oneself",
    "to temper; to toughen through experience; variant of 磨練|磨练[mo2 lian4]": "to temper; to toughen through experience",
    "simple and sincere; unspoiled (variant of 淳朴)": "simple and sincere; unspoiled",
    "outrageous; unreasonable (erhua form of 离谱)": "outrageous; unreasonable",
    "to doze; to nod off (erhua form of 打盹)": "to doze; to nod off",
    "to feel puzzled; to wonder (erhua form of 纳闷)": "to feel puzzled; to wonder",
    "being well liked; good relations with others (erhua form of 人缘)": "being well liked; good relations with others",
    "to make the decision; to be in charge (variant of 作主)": "to make the decision; to be in charge",
    "to testify; to give evidence (variant of 作证)": "to testify; to give evidence",
    "thing; object; erhua variant of 玩意[wan2 yi4]": "thing; object",
    "dictionary (variant of 詞典|词典[ci2 dian3])": "dictionary",
    "to spoil things by excessive eagerness for results (idiom); literally, to pull up seedlings to help them grow; see also 拔苗助长": "to spoil things by excessive eagerness for results (idiom); literally, to pull up seedlings to help them grow",
    "leading authority; distinguished expert; abbr. for 泰山北斗[Tai4 shan1 Bei3 dou3]": "leading authority; distinguished expert",
    "emotional intelligence; emotional intelligence quotient (EQ) (abbr. for 情緒商數|情绪商数[qing2 xu4 shang1 shu4])": "emotional intelligence; emotional quotient",
    "(orthographic borrowing from Japanese 民宿 \"minshuku\") property rented via Airbnb or similar platform; guesthouse; bed-and-breakfast; homestay; pension": "short-term rental property; guesthouse; bed-and-breakfast; homestay; pension",
    "Zhonghua, historical and cultural term for China, often used to denote Chinese civilization and identity (as in 中華文化|中华文化[Zhong1 hua2 wen2 hua4] \"Chinese culture\")": "Zhonghua (historical and cultural name for China)",
    "identity; aspect of one's identity (e.g. mayor, father, permanent resident); role; capacity (as in \"in his capacity as ...\" 以[yi3] + ... + 的身份[de5 shen1 fen4]); status (social, legal etc); position; rank": "identity; status; position; role",
}

# Final Russian prompts for glosses whose machine translation keeps Latin
# abbreviations, pinyin notes or English leftovers, and for overly long
# dictionary-style entries.
RU_PROMPT_OVERRIDES: dict[str, str] = {
    "to go out; out (directional complement)": "выходить; наружу (направленное дополнение)",
    "giant panda (Ailuropoda melanoleuca)": "большая панда",
    "by (introduces the agent in a passive sentence); passive marker": "показатель деятеля в страдательном предложении; пассивный маркер",
    "(PRC) (D- or C-class) high-speed train": "скоростной электропоезд",
    "to scan a QR code or barcode": "отсканировать код или штрихкод",
    "°C (degrees Celsius)": "градус Цельсия",
    "web address; URL": "веб-адрес; адрес сайта",
    "the top and bottom of sth": "верх и низ (чего-либо)",
    "2D barcode; matrix code": "двумерный штрих-код; матричный код",
    "Renminbi (RMB)": "жэньминьби (денежная единица Китая)",
    "suffix meaning to make or become (-ize, -ify)": "суффикс со значением «делать» или «становиться»",
    "curriculum vitae (CV)": "резюме; краткая биография",
    "(after a noun N and before a predicate P) the reason why N P": "причина, по которой это так (после существительного перед сказуемым)",
    "carbon dioxide CO2": "углекислый газ",
    "CE (Common Era)": "наша эра",
    "to lower or adjust downward; (xià diào) to transfer to a lower unit; to demote": "понижать; снижать; переводить в нижестоящее подразделение",
    "mid- (e.g. mid-century)": "середина (например, середина века)",
    "red-crowned crane (Grus japonensis)": "японский журавль",
    "compact disc (CD); DVD; CD-ROM": "компакт-диск; лазерный диск",
    "weight; amount; importance; (read fēn liàng) a vector component": "вес; количество; важность; компонент вектора",
    "monosodium glutamate (MSG)": "глутамат натрия (усилитель вкуса)",
    "spacious; roomy; uncrowded; loose-fitting": "просторный; свободный (об одежде); не переполненный",
    "merger and acquisition (M and A)": "слияние и поглощение (компаний)",
    "to size sb up": "оценивающе разглядывать; прикидывать",
    "ornaments; furnishings; something merely for show; (bǎishè) to set out or arrange": "украшения; обстановка; что-либо просто для показа; расставлять; устраивать",
    "to curl (one’s lip); left-falling stroke; (piē) to cast away": "скривить (губу); откидная черта влево; отбрасывать",
    "IQ (intelligence quotient)": "коэффициент интеллекта",
    "(gǎn) shaft; stem; classifier for long-handled objects; (gān) pole": "стержень; древко; счётное слово для предметов с длинной ручкой; шест",
    "locust tree (Sophora japonica)": "софора японская",
    "proper; legitimate; (zhèngdāng) just when or timely": "правильный; законный; как раз вовремя",
    "starch; amylum (C6H10O5)n": "крахмал",
    "tree peony (Paeonia suffruticosa)": "древовидный пион",
    "to ponder; to think over; (zhuómó) to carve and polish jade or refine writing": "обдумывать; размышлять; вырезать и полировать нефрит",
    "to stretch tight; to strain; (běng) to keep a taut or stern face": "туго натягивать; напрягать; сохранять строгое лицо",
    "radish (Raphanus sativus), esp. daikon": "редис; дайкон",
    "tailor; dressmaker; (cáiféng) to cut and sew clothing": "портной; портниха; кроить и шить одежду",
    "to cause sb's death": "стать причиной чьей-либо смерти",
    # Long dictionary-style glosses -> concise training prompts.
    "(used to describe sb or sth that makes a very strong impression, whether favorable or unfavorable) terrible; intense; severe; devastating; amazing; awesome; outstanding": "внушительный; потрясающий; ужасный; очень сильный",
    "cheongsam, a traditional Chinese dress for women, originally a long robe worn by Manchu women, later modernized in 20th-century Shanghai into a close-fitting dress with a high collar and side slits": "ципао (традиционное китайское женское платье)",
    "(idiom) (of two or more people) to take the same action without prior consultation; (usu. used adverbially) all (or both) of them, independently; as if by prior agreement": "не сговариваясь; единодушно; как по уговору",
    "(idiom) (of people) born and raised in the locality; (of art forms, political parties, enterprises, products etc) developed locally from the outset; wholly indigenous": "местный; коренной; родившийся и выросший здесь",
    "(idiom) (of one's circumstances) beyond one's control; unable to do anything about it; (of one's actions) not subject to conscious control (i.e. done in spite of oneself)": "не властный над собой; не зависящий от собственной воли",
    "autonomous region – a provincial-level administrative division of China with self-governance for ethnic minorities (five in total: Guangxi, Inner Mongolia, Ningxia, Xinjiang and Tibet)": "автономный район (административная единица Китая)",
    "traditional Han Chinese attire (including various styles of clothing worn by the Han ethnic group before the Qing Dynasty, and in the 21st century, revived as part of a cultural movement)": "ханьфу (традиционная китайская одежда хань)",
    "kite (lit. \"wind zither\", traditionally explained as being named after kites fitted with bamboo whistles that produced musical sounds when flown)": "воздушный змей",
    "(idiom) the four arts of the Chinese scholar (guqin, Go, calligraphy and painting); (by extension) the accomplishments of a well-educated person": "четыре искусства учёного (цинь, го, каллиграфия, живопись)",
    "Chinese set expression, typically of 4 characters, often alluding to a story or historical quotation; idiom; proverb; saying; adage": "идиома; устойчивое выражение (обычно из четырёх иероглифов)",
    "lit. a notch on the side of a boat to locate a sword dropped overboard (idiom); fig. an action made pointless by changed circumstances": "действовать по-старому, не считаясь с переменами (идиома)",
    "(idiom, from the Analects) (usu. of a passer-by who comes across a critical situation) to step in and help; to take brave or selfless action": "проявлять самоотверженность и смелость ради справедливости",
    "one's ancestral home (registered place of family origin, typically inherited patrilineally and recorded in official documents)": "место происхождения семьи; малая родина предков",
    "to open (a new road or railway line); to set up (a hotline); to launch (a service); to subscribe to (a members-only service)": "открыть (линию); подключить (услугу)",
    "(of a nation) to join an alliance; (of an athlete) to join a sports team; (of an entrepreneur) to join a franchise; (of an actor) to join the cast of a movie; (of a recording artist) to sign with a label": "вступить (в союз, команду, франшизу)",
    # Machine-translation fixes: duplicated senses, dangling punctuation and
    # lost nuances (cards where the raw translation was misleading).
    "to have a holiday or vacation": "быть в отпуске; отдыхать; получить выходной",
    "to put on or wear (glasses, hat, gloves etc)": "надевать (очки, шапку, перчатки и т. п.); носить",
    "to fall or drop": "падать; ронять",
    "less than, <": "меньше (чем); менее",
    "(of an area) vast or extensive": "обширный; просторный (о площади)",
    "hotpot": "хого (китайский самовар); хот-пот",
    "link; step (in a process); segment": "звено; шаг (в процессе); сегмент",
    'to be called; to be known as; to call it "..."': "называться; быть известным как; называть (что-либо)",
    "line of thought; way of thinking": "линия мышления; способ мышления",
    "not at all; without the slightest": "вовсе нет; ни малейшего",
    "link; hyperlink; to link": "связь; гиперссылка; связывать",
    "only if (..., or otherwise,...)": "только если (..., иначе ...)",
    "to enjoy (i.e. have the use or benefit of)": "наслаждаться; пользоваться (благами)",
    "(literary) I; remaining; over or more than (after a quantity)": "(книжн.) я; оставшийся; с лишним (после числительного)",
    "the Absolute or Supreme Ultimate, the source of all things according to some interpretations of Chinese mythology; tai chi (short for tai chi chuan)": "абсолют (Высший предел) — источник всего сущего по некоторым представлениям китайской мифологии; тайцзи (сокращение от тайцзицюань)",
    "tranquilizer; figuratively, something that reassures or puts one at ease": "успокоительное; перен. то, что придаёт уверенность",
    "the mountain road twists around each new peak; (idiom) an unexpected turn for the better": "горная дорога извивается вокруг каждой новой вершины; (идиома) неожиданный поворот к лучшему",
    "to fool or con (colloquial); to rock or sway (regional)": "обманывать (разг.); раскачивать (обл.)",
    "incorporeal; invisible; intangible": "нематериальный; невидимый; неуловимый",
    "to examine or inspect": "проверять; анализировать; заниматься самокритикой",
    "vast (of ocean)": "необъятный; бескрайний (о просторе, океане)",
    "to obscure; to confuse or mix up": "затуманивать; путать; смешивать",
    "to rage; to surge or churn": "бушевать; бурлить; волновать",
    "to have (a (motivating etc) effect); to play (a (stabilizing etc) role)": "оказывать (например, мотивирующее воздействие); играть (например, стабилизирующую роль)",
    "only have ...; there is only ...": "только иметь...; есть только...",
    "difficult (to...)": "трудный; трудно (сделать что-либо)",
    "to be at a distance of ... from": "находиться на расстоянии от; отстоять от",
    "to begin (with...)": "начать (с чего-либо); приступить",
    # Fixes for literal/erroneous machine translations found in the full-deck
    # Russian proofreading pass (misspellings, wrong relatives, calques).
    "maternal grandfather (dialectal)": "дедушка по материнской линии (диалект); дед с материнской стороны",
    "long distance": "дальнее расстояние; междугородный; дальний (о рейсе)",
    "ice cream bar; ice cream popsicle": "мороженое на палочке; эскимо",
    "topolect": "диалект; местный говор",
    "to approve of": "одобрять; принимать; разделять (мнение)",
    "Zen saying repeated as cant; habitual saying; catchphrase": "привычная фраза; крылатое словцо; любимая поговорка",
    "face glowing (idiom); looking radiant": "сияющее лицо (идиома); цветущий вид; сияющий от радости",
    "locally": "на месте; не отходя от места; локально",
    "therefore; hence (formal); deliberately; happening; event; cause; reason": "поэтому; следовательно (книжн.); намеренно; случай; событие; причина; повод",
    "school (of thought or art); genre; (literary) tributary": "школа (мысли или искусства); жанр; направление; (литературный) приток",
    "to be destroyed; to become extinct; to perish; to die out": "быть уничтоженным; вымереть; погибнуть; исчезнуть",
    "to cower; to flinch; to quail; to recoil": "съёживаться; вздрагивать; робеть; отшатываться",
    "to break in": "притираться; приспосабливаться; обкатывать (новую команду)",
    "to destroy (by melting or burning)": "уничтожить (расплавив или сжечь)",
    "gluttonous; greedy for tasty food; to crave food": "лакомый; падкий на вкусное; очень хотеть есть",
    "young and tender; immature; unpracticed": "молодой и нежный; незрелый; неопытный",
    "to edify": "наставлять; просвещать; духовно развивать",
    "(detectable) movement; (sign of) activity": "(уловимое) движение; (признак) активности; шум; звук",
    "seeking instant benefit (idiom); shortsighted vision, looking only for fast return": "стремление к мгновенной выгоде (идиома); близорукое мышление; ориентация только на быструю отдачу",
    "to dredge": "углублять и очищать русло; отводить (воду)",
    "bubbling and gurgling (literal image); (idiom) in an uproar; widely discussed": "бурлящий и клокочущий (буквальный образ); (идиома) шумный переполох; бурно обсуждаемый",
    "the eight divinatory trigrams of the Book of Changes; gossip; gossipy": "восемь триграмм «Книги перемен»; сплетни; болтливый",
    "to excise": "иссекать; удалять (опухоль, орган)",
    "bean vermicelli; mung bean starch noodles; cellophane noodles": "бобовая вермишель (фунчоза); стеклянная лапша",
    "in; at; to (a literary preposition)": "в; к; на (книжная предложная форма)",
    "to pull; to drag; (zhuāi, regional) to throw": "тянуть; тащить; (чжуай, обл.) бросать",
}

# Full-sentence translations that need a manual touch (e.g. sentences about a
# character itself would keep the Chinese glyph in the Russian text).
TRANSLATION_OVERRIDES: dict[str, str] = {
    "Classical texts commonly use 曰 to mean “say”.": "В классических текстах этот иероглиф обычно используется в значении «сказать».",
    "The Zhou dynasty practiced the system of enfeoffment.": "Династия Чжоу практиковала систему феодальных пожалований.",
    "This book costs thirty yuan in renminbi.": "Эта книга стоит тридцать юаней.",
    "There is a tall Japanese pagoda tree in the park.": "В парке растёт высокая софора японская.",
    "Two red-crowned cranes circled above the wetland.": "Над болотом кружили два японских журавля.",
    # Example sentences with awkward literal translations found in the same pass.
    "The child bought an ice cream bar and ate it as they walked.": "Ребенок купил эскимо и съел его на ходу.",
    "This village is eighteen hundred meters above sea level.": "Эта деревня расположена на высоте тысяча восемьсот метров над уровнем моря.",
    "The weather was cold, and moreover the roads were icy, so vehicles stopped running one after another.": "Погода была холодной, к тому же дороги обледенели, поэтому машины одна за другой перестали ездить.",
    "She is wearing a cheongsam embroidered with peonies.": "На ней ципао, расшитое пионами.",
    "People commemorated the martyrs before the monument.": "Перед памятником люди почтили память павших героев.",
    "At New Year, my family lays out food as an offering to our ancestors.": "На Новый год моя семья раскладывает еду как подношение нашим предкам.",
    "He runs very fast, so everyone gave him the nickname Speedy Legs.": "Он очень быстро бегает, поэтому все дали ему прозвище «Быстроногий».",
    "This book edified countless young people.": "Эта книга наставила бесчисленное множество молодых людей.",
    "Workers are dredging the blocked river channel.": "Рабочие углубляют дно перекрытого русла реки.",
}


def prompt_source(meaning_en: str) -> str:
    """English gloss without Chinese-character dictionary annotations."""
    raw = norm_text(meaning_en)
    if raw in PROMPT_SOURCE_OVERRIDES:
        return PROMPT_SOURCE_OVERRIDES[raw]
    text = CJK_NOTE_RE.sub("", raw)
    for _ in range(4):
        cleaned = CJK_PAREN_RE.sub("", text)
        if cleaned == text:
            break
        text = cleaned
    stripped = text.strip()
    if CJK_ANY_RE.search(stripped) and stripped.startswith("(") and stripped.endswith(")"):
        inner = PINYIN_BRACKET_RE.sub("", CJK_TAIL_RE.sub("", stripped[1:-1]))
        if not CJK_ANY_RE.search(inner):
            text = inner
    text = CJK_TAIL_RE.sub("", text)
    text = PINYIN_BRACKET_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([,.;:)])", r"\1", text)
    text = text.replace("( ", "(")
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r";\s*;", ";", text)
    text = re.sub(r"^\s*[;,:]\s*", "", text)
    text = re.sub(r"\s*;\s*$", "", text)
    return text.strip(" ;,")

DECKS: list[dict[str, str]] = [
    {
        "key": "hsk2",
        "slug": "hskstory-hsk2",
        "title": "HSK 2 · HSKStory",
        "source": "hskstory-hsk2-anki-v10.apkg",
    },
    {
        "key": "hsk3",
        "slug": "hskstory-hsk3",
        "title": "HSK 3 · HSKStory",
        "source": "hskstory-hsk3-anki-v9.apkg",
    },
    {
        "key": "hsk4",
        "slug": "hskstory-hsk4",
        "title": "HSK 4 · HSKStory",
        "source": "hskstory-hsk4-anki-v10.apkg",
    },
    {
        "key": "hsk5",
        "slug": "hskstory-hsk5",
        "title": "HSK 5 · HSKStory",
        "source": "hskstory-hsk5-anki-v8.apkg",
    },
    {
        "key": "hsk6",
        "slug": "hskstory-hsk6",
        "title": "HSK 6 · HSKStory",
        "source": "hskstory-hsk6-anki-v9.apkg",
    },
    {
        "key": "hsk7-9",
        "slug": "hskstory-hsk7-9",
        "title": "HSK 7–9 · HSKStory",
        "source": "hskstory-hsk7-9-anki-v8.apkg",
    },
]


def norm_text(value: str) -> str:
    text = unicodedata.normalize("NFC", value or "")
    text = ZERO_WIDTH_RE.sub("", text)
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def strip_html(value: str) -> str:
    text = TAG_RE.sub("", value or "")
    text = html.unescape(text)
    return norm_text(text)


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
    parts = norm_text(raw).split()
    result: list[str] = []
    for part in parts:
        if part == "r" and result:
            result[-1] += "r"
        else:
            result.append(part)
    return " ".join(result)


HOMOGLYPH_SOURCE = "aeopcxykmthbdAEOPCXYKMTHBD"
HOMOGLYPH_TARGET = "аеорсхукмтнвдАЕОРСХУКМТНВД"
HOMOGLYPHS = str.maketrans(HOMOGLYPH_SOURCE, HOMOGLYPH_TARGET)
HOMOGLYPH_KEYS = set(HOMOGLYPH_SOURCE)
CYR_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+")
PROPER_WORDS = {
    "китай", "китая", "китае", "китаю", "китаем", "китайской", "китайский", "китайская", "китайское", "китайские",
    "европа", "европе", "европы", "европу", "америка", "америке", "америки", "москва", "пекин", "шанхай",
    "гонконг", "тайвань", "тибет", "конфуций", "пангу", "чжунхуа", "гуанси", "нинся", "синьцзян",
    "монголия", "япония", "корея", "англия", "франция", "германия", "индия", "россия",
}


def _fix_homoglyphs(value: str) -> str:
    """Turn Latin lookalikes inside Cyrillic words back into Cyrillic letters."""

    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        latin = [ch for ch in word if ch.isascii() and ch.isalpha()]
        if not latin or not CYRILLIC_RE.search(word):
            return word
        if any(ch not in HOMOGLYPH_KEYS for ch in latin):
            return word
        return word.translate(HOMOGLYPHS)

    return CYR_WORD_RE.sub(repl, value)


def _strip_cjk(value: str) -> str:
    text = CJK_PAREN_RE.sub("", value)
    text = CJK_TAIL_RE.sub("", text)
    text = PINYIN_BRACKET_RE.sub("", text)
    return text


def _dedupe_senses(text: str) -> str:
    result: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"\s*;\s*", text):
        piece = part.strip(" ,;")
        if not piece:
            continue
        kept: list[str] = []
        subseen: set[str] = set()
        for sub in piece.split(", "):
            sub = sub.strip()
            key = re.sub(r"[\s.,;:!?()«»\"']+", " ", sub.lower()).strip()
            if not key or key in subseen:
                continue
            subseen.add(key)
            kept.append(sub)
        piece = ", ".join(kept)
        key = re.sub(r"[\s.,;:!?()«»\"']+", " ", piece.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(piece)
    return "; ".join(result)


def _lower_initial(text: str) -> str:
    idx = next((i for i, ch in enumerate(text) if ch.isalpha()), None)
    if idx is None:
        return text
    match = CYR_WORD_RE.match(text[idx:])
    if not match:
        return text
    word = match.group(0)
    if len(word) < 2 or not word[0].isupper() or not word[1:].islower():
        return text
    if word.lower() in PROPER_WORDS:
        return text
    return text[:idx] + word[0].lower() + text[idx + 1 :]


def _strip_stress_marks(text: str) -> str:
    """Remove leftover combining accents (stress marks) without touching й/ё."""
    text = unicodedata.normalize("NFC", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _dedupe_adjacent_or(text: str) -> str:
    """Collapse 'X или X' artifacts of machine translation into a single 'X'."""
    previous = None
    while previous != text:
        previous = text
        text = re.sub(
            r"\b([А-Яа-яЁё][А-Яа-яЁё-]+)\s+или\s+\1\b",
            r"\1",
            text,
            flags=re.IGNORECASE,
        )
    return text


def _dedupe_adjacent_words(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = re.sub(
            r"\b([А-Яа-яЁё]{3,})\s+\1\b",
            r"\1",
            text,
            flags=re.IGNORECASE,
        )
    return text


def clean_ru_prompt(raw: str) -> str:
    """Turn a translated English gloss into a concise Russian prompt."""
    text = _strip_cjk(norm_text(raw))
    text = _strip_stress_marks(text)
    text = _fix_homoglyphs(text)
    text = re.sub(r"\bт\.\s*д\.?", "т. д.", text)
    text = re.sub(r"\bт\.\s*п\.?", "т. п.", text)
    text = re.sub(r"\bт\.\s*е\.?", "т. е.", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r";\s*;", ";", text)
    text = _dedupe_adjacent_or(text)
    text = _dedupe_adjacent_words(text)
    text = _dedupe_senses(text)
    text = text.strip(" .;,")
    return _lower_initial(text)


def clean_example_ru(raw: str) -> str:
    text = _strip_cjk(norm_text(raw))
    text = _fix_homoglyphs(text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text.strip()


def read_deck(apkg: Path) -> tuple[str, list[dict], dict[str, bytes]]:
    """Read the ordered notes and referenced word/example recordings."""
    with zipfile.ZipFile(apkg) as archive:
        names = set(archive.namelist())
        collection_name = next(
            (n for n in ("collection.anki21", "collection.anki2") if n in names),
            None,
        )
        if collection_name is None:
            raise SystemExit(f"{apkg.name}: нет collection.anki2 / collection.anki21")
        payload = archive.read(collection_name)
        media: dict[str, str] = {}
        if "media" in names:
            try:
                media = json.loads(archive.read("media").decode("utf-8"))
            except ValueError:
                media = {}
        media_inv = {name: entry for entry, name in media.items()}

        tmp_parent = ROOT / "data" / "tmp"
        tmp_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp_parent) as tmp:
            db_path = Path(tmp) / "collection.anki2"
            db_path.write_bytes(payload)
            con = sqlite3.connect(db_path)
            try:
                models_raw, decks_raw = con.execute("SELECT models, decks FROM col").fetchone()
                models = json.loads(models_raw)
                decks = json.loads(decks_raw)
                deck_names = [
                    d.get("name", "")
                    for d in decks.values()
                    if d.get("name") not in ("Default", "Default::Default")
                ]
                deck_name = deck_names[0] if deck_names else ""
                rows = con.execute(
                    """
                    SELECT n.id, n.flds, n.tags
                    FROM notes n
                    JOIN cards c ON c.nid = n.id
                    GROUP BY n.id
                    ORDER BY MIN(c.due), MIN(c.id)
                    """
                ).fetchall()
                field_names = [f.get("name") for f in next(iter(models.values())).get("flds", [])]
            finally:
                con.close()

        records: list[dict] = []
        media_blobs: dict[str, bytes] = {}
        for _note_id, flds, _tags in rows:
            fields = flds.split("\x1f")
            by_name = dict(zip(field_names, fields))
            word_refs: list[str] = []
            for name, value in by_name.items():
                if name in ("ExampleHanzi", "ExamplePinyin", "ExampleEnglish", "StoryTitle", "StoryURL"):
                    continue
                word_refs = audio_refs(value)
                if word_refs:
                    break
            example_refs: list[str] = []
            for candidate in (by_name.get("ExampleHanzi", ""), by_name.get("StoryTitle", "")):
                example_refs = audio_refs(candidate)
                if example_refs:
                    break
            for ref in (word_refs[:1] + example_refs[:1]):
                if ref in media_blobs or not ref:
                    continue
                entry = media_inv.get(ref)
                if entry and entry in names:
                    blob = archive.read(entry)
                    if 0 < len(blob) <= 20 * 1024 * 1024:
                        media_blobs[ref] = blob
            records.append(
                {
                    "hanzi": strip_html(by_name.get("Hanzi", fields[0])),
                    "pinyin_raw": strip_html(by_name.get("TonePinyin", "")),
                    "meaning_en": strip_html(by_name.get("Meaning", "")),
                    "example_hanzi": strip_html(by_name.get("ExampleHanzi", "")),
                    "example_pinyin": tidy_example_pinyin(by_name.get("ExamplePinyin", "")),
                    "example_en": strip_html(by_name.get("ExampleEnglish", "")),
                    "word_audio_ref": word_refs[0] if word_refs else "",
                    "example_audio_ref": example_refs[0] if example_refs else "",
                }
            )
        return deck_name, records, media_blobs


def build_deck(spec: dict[str, str], translations: dict[str, str], supported: set[str]) -> tuple[int, list[str]]:
    apkg = SOURCE_DIR / spec["source"]
    if not apkg.is_file():
        return 0, [f"{apkg}: файл не найден"]
    deck_name, records, media_blobs = read_deck(apkg)
    key = spec["key"]
    errors: list[str] = []
    cards: list[dict] = []
    audio_files: dict[str, bytes] = {}
    seen: set[str] = set()

    for index, rec in enumerate(records, start=1):
        hanzi = re.sub(r"\s+", "", norm_text(rec["hanzi"]))
        if not hanzi or not CJK_ONLY_RE.match(hanzi):
            errors.append(f"#{index}: некорректный Hanzi: {rec['hanzi']!r}")
            continue
        if hanzi in seen:
            errors.append(f"#{index}: повтор Hanzi: {hanzi!r}")
            continue
        seen.add(hanzi)
        if len(hanzi) > 6:
            errors.append(f"#{index} {hanzi}: длиннее 6 иероглифов")
            continue
        missing = [ch for ch in hanzi if ch not in supported]
        if missing:
            errors.append(f"#{index} {hanzi}: нет в базе распознавания: {missing}")

        pinyin = tidy_pinyin(rec["pinyin_raw"])
        if not pinyin:
            errors.append(f"#{index} {hanzi}: пустой пиньинь")
        example_hanzi = norm_text(rec["example_hanzi"])
        example_pinyin = norm_text(rec["example_pinyin"])
        example_en = norm_text(rec["example_en"])
        if not example_hanzi or not example_pinyin or not example_en:
            errors.append(f"#{index} {hanzi}: неполный пример предложения")
        if example_hanzi and hanzi not in example_hanzi:
            errors.append(f"#{index} {hanzi}: слово не встречается в примере: {example_hanzi!r}")

        meaning_en = norm_text(rec["meaning_en"])
        en_prompt = prompt_source(meaning_en)
        raw_prompt = RU_PROMPT_OVERRIDES.get(meaning_en) or RU_PROMPT_OVERRIDES.get(en_prompt)
        if raw_prompt is None:
            raw_prompt = TRANSLATION_OVERRIDES.get(meaning_en)
        if raw_prompt is None:
            raw_prompt = translations.get(en_prompt) or translations.get(meaning_en, "")
        ru = clean_ru_prompt(raw_prompt)
        if not ru:
            errors.append(f"#{index} {hanzi}: нет русского промпта для {meaning_en!r}")
        elif not CYRILLIC_RE.search(ru):
            errors.append(f"#{index} {hanzi}: промпт без кириллицы: {ru!r}")
        if CJK_ANY_RE.search(ru):
            errors.append(f"#{index} {hanzi}: иероглифы в промпте: {ru!r}")

        example_ru = clean_example_ru(
            TRANSLATION_OVERRIDES.get(example_en) or translations.get(example_en, "")
        )
        if example_en and not example_ru:
            errors.append(f"#{index} {hanzi}: нет перевода примера: {example_en!r}")
        if CJK_ANY_RE.search(example_ru):
            errors.append(f"#{index} {hanzi}: иероглифы в переводе примера: {example_ru!r}")

        word_blob = media_blobs.get(rec["word_audio_ref"])
        example_blob = media_blobs.get(rec["example_audio_ref"])
        if not word_blob:
            errors.append(f"#{index} {hanzi}: нет аудио слова в архиве ({rec['word_audio_ref']!r})")
        if not example_blob:
            errors.append(f"#{index} {hanzi}: нет аудио примера в архиве ({rec['example_audio_ref']!r})")

        word_rel = f"bundled/{key}/word-{index:03d}.mp3"
        example_rel = f"bundled/{key}/example-{index:03d}.mp3"
        if word_blob:
            audio_files[word_rel] = word_blob
        if example_blob:
            audio_files[example_rel] = example_blob
        cards.append(
            {
                "idx": index,
                "ru": ru,
                "hanzi": hanzi,
                "pinyin": pinyin,
                "en": meaning_en,
                "audio": word_rel,
                "example_hanzi": example_hanzi,
                "example_pinyin": example_pinyin,
                "example_en": example_en,
                "example_ru": example_ru,
                "example_audio": example_rel,
            }
        )

    if errors:
        return 0, errors

    out_dir = AUDIO_DIR / key
    if out_dir.exists():
        shutil.rmtree(out_dir)
    for rel, blob in audio_files.items():
        target = ROOT / "static" / "audio" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)

    SEED_DECKS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "deck": {
            "slug": spec["slug"],
            "title": spec["title"],
            "full_title": deck_name or spec["title"],
            "source_file": apkg.name,
            "source_format": "Anki (.apkg)",
            "cards_count": len(cards),
        },
        "cards": cards,
    }
    out_path = SEED_DECKS_DIR / f"{key}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(cards), []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="deck keys to build (default: all)")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    if TRANSLATIONS.is_file():
        translations: dict[str, str] = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    else:
        from kai.kai_seed_data import load_translations as load_embedded_translations

        translations = dict(load_embedded_translations())
    mmah = json.loads(MMAH.read_text(encoding="utf-8"))
    supported = {entry[0] for entry in mmah["chars"]}
    selected = [d for d in DECKS if not args.keys or d["key"] in args.keys]
    if not selected:
        print("Неизвестные колоды:", args.keys)
        return 1
    total = 0
    failed = False
    for spec in selected:
        count, errors = build_deck(spec, translations, supported)
        if errors:
            failed = True
            print(f"FAIL {spec['key']} ({spec['source']}): {len(errors)} ошибок")
            for line in errors[:30]:
                print("  ", line)
        else:
            total += count
            print(f"OK {spec['key']}: {count} карточек -> seed_decks/{spec['key']}.json")
    if not failed:
        print(f"Всего: {total} карточек")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
