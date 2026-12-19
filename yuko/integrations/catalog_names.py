"""Resolve user franchise queries into Latin forms catalog APIs accept.

Live franchise catalogs (Genshin / Project Amber, Warhammer 40k / Wahapedia) are
Latin-only. UA traffic often uses Cyrillic spellings (Альбедо, Ху Тао, Гілліман).
Alias map covers common mismatches; transliteration covers phonetic UA/RU
spellings that already match English names. Café asks also inflect names
(фото Фуріни, Гіллімана); nominative guesses map those cases back onto the same
alias / transliteration path.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_CYR_CONSONANTS = frozenset("бвгґджзйклмнпрстфхцчшщ")

# Informal UA/RU → Latin for game names (х→h so «Ху»≈Hu; г→g so «геншин»≈genshin).
_CYRILLIC_LATIN: Final[dict[str, str]] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "ґ": "g",
    "д": "d",
    "е": "e",
    "ё": "yo",
    "є": "ye",
    "ж": "zh",
    "з": "z",
    "и": "y",
    "і": "i",
    "ї": "yi",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
    "'": "",
    "’": "",
    "ʼ": "",
}


def normalize_name_key(value: str) -> str:
    """Compact lowercase key for alias lookup (spaces/hyphens/apostrophes ignored)."""
    text = (value or "").strip().lower().replace("ё", "е")
    text = text.replace("'", "").replace("’", "").replace("ʼ", "").replace("`", "")
    text = text.replace("-", " ").replace("_", " ")
    text = " ".join(text.split())
    return text.replace(" ", "")


def title_case_latin(value: str) -> str:
    """Title-case Latin tokens; gsi search is case-sensitive ('hu tao' → 'Hu Tao')."""
    cleaned = (value or "").replace("-", " ").replace("_", " ")
    parts = [part for part in cleaned.split() if part]
    return " ".join(part[:1].upper() + part[1:].lower() if part else "" for part in parts)


def has_cyrillic(value: str) -> bool:
    return bool(_CYRILLIC_RE.search(value or ""))


def _restore_token_case(original: str, lemma_lower: str) -> str:
    if original[:1].isupper():
        return lemma_lower[:1].upper() + lemma_lower[1:]
    return lemma_lower


def _uk_lemma_token(token: str) -> tuple[str, ...]:
    """Cheap UA/RU case → nominative guesses for one name token.

    Photo asks use genitive (Фуріни, Нахіди, Розарії, Ділюка). Other café cases
    (Фуріну, Фуріні) follow the same endings. Exact alias hits stay first, so
    indeclinable names such as Клі / Альбедо keep their nominative mapping.
    """
    raw = (token or "").strip()
    if len(raw) < 3 or not has_cyrillic(raw):
        return ()
    lower = raw.lower()
    lemmas: list[str] = []

    def add(lemma_lower: str) -> None:
        if lemma_lower and lemma_lower != lower and lemma_lower not in lemmas:
            lemmas.append(lemma_lower)

    if lower.endswith("ою") and len(lower) >= 4:
        add(lower[:-2] + "а")
    if (lower.endswith("ею") or lower.endswith("єю")) and len(lower) >= 4:
        add(lower[:-2] + "я")

    if lower.endswith("и") or lower.endswith("ы"):
        add(lower[:-1] + "а")
    if lower.endswith("ї"):
        add(lower[:-1] + "я")
    if lower.endswith("і"):
        add(lower[:-1] + "а")
        add(lower[:-1] + "я")

    if lower.endswith("у"):
        add(lower[:-1] + "а")
        stem = lower[:-1]
        if stem[-1:] in _CYR_CONSONANTS or stem.endswith("ь"):
            add(stem)
    if lower.endswith("ю"):
        add(lower[:-1] + "я")
        stem = lower[:-1]
        if stem[-1:] in _CYR_CONSONANTS:
            add(stem)
            add(stem + "ь")

    if lower.endswith("а") and len(lower) >= 4:
        stem = lower[:-1]
        if stem[-1:] in _CYR_CONSONANTS or stem.endswith("ь"):
            add(stem)
            if not stem.endswith("ь"):
                add(stem + "ь")
    if lower.endswith("я") and len(lower) >= 4:
        stem = lower[:-1]
        if stem[-1:] in _CYR_CONSONANTS:
            add(stem)
            add(stem + "ь")

    return tuple(_restore_token_case(raw, item) for item in lemmas)


def uk_nominative_guesses(query: str) -> tuple[str, ...]:
    """Nominative guesses for an inflected UA/RU franchise query."""
    raw = (query or "").strip()
    if not raw or not has_cyrillic(raw):
        return ()
    parts = raw.split()
    last = parts[-1]
    prefix = parts[:-1]
    guesses: list[str] = []
    seen: set[str] = set()
    for lemma in _uk_lemma_token(last):
        text = " ".join([*prefix, lemma]) if prefix else lemma
        key = normalize_name_key(text)
        if key and key not in seen:
            seen.add(key)
            guesses.append(text)
    return tuple(guesses)


def transliterate_cyrillic(value: str) -> str | None:
    """Map Cyrillic letters to Latin; return None when there is nothing to convert."""
    raw = (value or "").strip()
    if not raw or not has_cyrillic(raw):
        return None
    out: list[str] = []
    for ch in raw:
        lower = ch.lower()
        if lower in _CYRILLIC_LATIN:
            mapped = _CYRILLIC_LATIN[lower]
            if ch.isupper() and mapped:
                mapped = mapped[:1].upper() + mapped[1:]
            out.append(mapped)
        else:
            out.append(ch)
    text = "".join(out)
    text = " ".join(text.replace("-", " ").replace("_", " ").split())
    return text or None


class CatalogNameResolver:
    """Turn mixed-script franchise queries into ordered Latin API search candidates."""

    def __init__(self, aliases: Mapping[str, str] | None = None) -> None:
        self._aliases: dict[str, str] = {}
        for key, canonical in (aliases or {}).items():
            norm = normalize_name_key(key)
            name = (canonical or "").strip()
            if norm and name:
                self._aliases[norm] = name

    @property
    def alias_count(self) -> int:
        return len(self._aliases)

    def alias(self, query: str) -> str | None:
        key = normalize_name_key(query)
        if not key:
            return None
        hit = self._aliases.get(key)
        if hit:
            return hit
        if not has_cyrillic(query):
            return None
        for guess in uk_nominative_guesses(query):
            hit = self._aliases.get(normalize_name_key(guess))
            if hit:
                return hit
        return None

    def candidates(self, query: str) -> tuple[str, ...]:
        """Deduped search forms: alias → case-lemma → translit → original → Latin variants."""
        raw = (query or "").strip()
        if not raw:
            return ()

        ordered: list[str] = []

        def add(value: str | None) -> None:
            text = (value or "").strip()
            if text and text not in ordered:
                ordered.append(text)

        exact = self._aliases.get(normalize_name_key(raw))
        add(exact)
        if not exact:
            add(self.alias(raw))
            for guess in uk_nominative_guesses(raw):
                add(self._aliases.get(normalize_name_key(guess)))
                add(transliterate_cyrillic(guess))

        translit = transliterate_cyrillic(raw)
        add(translit)

        add(raw)

        for base in list(ordered):
            if has_cyrillic(base):
                continue
            add(title_case_latin(base))
            # Compact hyphen form for catalog matching (Hu Tao → already handled by slugify).
            spaced = base.replace("-", " ").replace("_", " ")
            add(spaced)
            add(title_case_latin(spaced))

        return tuple(ordered)

    def latin_query(self, query: str) -> str:
        """Best single Latin form for logging / slugify (alias, else translit, else original)."""
        forms = self.candidates(query)
        for form in forms:
            if form and not has_cyrillic(form):
                return form
        return (query or "").strip()


# Common UA (and mixed RU) café spellings → English catalog names.
GENSHIN_NAME_ALIASES: Final[dict[str, str]] = {
    "альбедо": "Albedo",
    "ху тао": "Hu Tao",
    "хутао": "Hu Tao",
    "чжун лі": "Zhongli",
    "чжунли": "Zhongli",
    "чжунлі": "Zhongli",
    "райден": "Raiden",
    "райден шьогун": "Raiden",
    "райден шегун": "Raiden",
    "сьогун": "Raiden",
    "сегун": "Raiden",
    "фуріна": "Furina",
    "фурина": "Furina",
    "нахіда": "Nahida",
    "нахида": "Nahida",
    "вандерер": "Wanderer",
    "мандрівник": "Wanderer",
    "скарамучча": "Wanderer",
    "скарамуча": "Wanderer",
    "скара": "Wanderer",
    "яе міко": "Yae Miko",
    "яеміко": "Yae Miko",
    "яе мико": "Yae Miko",
    "кадзуха": "Kazuha",
    "казуха": "Kazuha",
    "аяка": "Ayaka",
    "аято": "Ayato",
    "йоімія": "Yoimiya",
    "йоимия": "Yoimiya",
    "кокомі": "Kokomi",
    "кокоми": "Kokomi",
    "ітто": "Itto",
    "итто": "Itto",
    "сара": "Sara",
    "шінобу": "Kuki Shinobu",
    "шинобу": "Kuki Shinobu",
    "кукі": "Kuki Shinobu",
    "куки": "Kuki Shinobu",
    "гань юй": "Ganyu",
    "ґань юй": "Ganyu",
    "ганьюй": "Ganyu",
    "кецин": "Keqing",
    "ке цин": "Keqing",
    "кецін": "Keqing",
    "сяо": "Xiao",
    "ділюк": "Diluc",
    "дилюк": "Diluc",
    "венті": "Venti",
    "венти": "Venti",
    "клі": "Klee",
    "кли": "Klee",
    "джинн": "Jean",
    "джин": "Jean",
    "мона": "Mona",
    "ціці": "Qiqi",
    "цици": "Qiqi",
    "сінцю": "Xingqiu",
    "синцю": "Xingqiu",
    "сянлін": "Xiangling",
    "сянлин": "Xiangling",
    "бейдоу": "Beidou",
    "нінгуан": "Ningguang",
    "нингуан": "Ningguang",
    "чунь юнь": "Chongyun",
    "чуньюнь": "Chongyun",
    "єлань": "Yelan",
    "елань": "Yelan",
    "є лань": "Yelan",
    "шеньхе": "Shenhe",
    "шенхе": "Shenhe",
    "юнь цзінь": "Yun Jin",
    "юнь цзинь": "Yun Jin",
    "тарталья": "Tartaglia",
    "чайлд": "Tartaglia",
    "фішль": "Fischl",
    "фишль": "Fischl",
    "беннет": "Bennett",
    "барбара": "Barbara",
    "ембер": "Amber",
    "амбер": "Amber",
    "ноель": "Noelle",
    "сахароза": "Sucrose",
    "розарія": "Rosaria",
    "розария": "Rosaria",
    "ян фей": "Yanfei",
    "янфей": "Yanfei",
    "альхайтам": "Alhaitham",
    "аль хайтам": "Alhaitham",
    "сайно": "Cyno",
    "тігнарі": "Tighnari",
    "тигнари": "Tighnari",
    "нілу": "Nilou",
    "нилу": "Nilou",
    "дех'я": "Dehya",
    "дехя": "Dehya",
    "дея": "Dehya",
    "кавех": "Kaveh",
    "нейвілетт": "Neuvillette",
    "невілетт": "Neuvillette",
    "невиллетт": "Neuvillette",
    "клоринда": "Clorinde",
    "навія": "Navia",
    "навия": "Navia",
    "арлекіно": "Arlecchino",
    "арлекино": "Arlecchino",
    "ліні": "Lyney",
    "лини": "Lyney",
    "лінетт": "Lynette",
    "линетт": "Lynette",
    "шарлотта": "Charlotte",
    "сіґевін": "Sigewinne",
    "сигевин": "Sigewinne",
    "муалані": "Mualani",
    "муалани": "Mualani",
    "кініч": "Kinich",
    "кинич": "Kinich",
    "шилонен": "Xilonen",
}


def default_genshin_name_resolver() -> CatalogNameResolver:
    return CatalogNameResolver(GENSHIN_NAME_ALIASES)


# Common UA (and mixed RU) café spellings → Wahapedia English datasheet names.
WARHAMMER40K_NAME_ALIASES: Final[dict[str, str]] = {
    "гілліман": "Guilliman",
    "ґілліман": "Guilliman",
    "гиллиман": "Guilliman",
    "робаут": "Guilliman",
    "робут": "Guilliman",
    "робуте": "Guilliman",
    "робаут гілліман": "Guilliman",
    "робут ґілліман": "Guilliman",
    "абаддон": "Abaddon",
    "абаддон розпусник": "Abaddon",
    "тітус": "Titus",
    "титус": "Titus",
    "капітан тітус": "Titus",
    "деметріан тітус": "Titus",
    "каїн": "Cain",
    "каин": "Cain",
    "кайфас каїн": "Cain",
    "кайафас каин": "Cain",
    "ціфас каїн": "Cain",
    "ейзенгорн": "Eisenhorn",
    "айзенгорн": "Eisenhorn",
    "ґазґкулл": "Ghazghkull",
    "газгкулл": "Ghazghkull",
    "газкул": "Ghazghkull",
    "газгкулл трак": "Ghazghkull",
    "кхарн": "Kharn",
    "карн": "Kharn",
    "харн": "Kharn",
    "магнус": "Magnus",
    "ангрон": "Angron",
    "анґрон": "Angron",
    "мортаріон": "Mortarion",
    "мортиріон": "Mortarion",
    "фульгрим": "Fulgrim",
    "фулгрим": "Fulgrim",
    "кальгар": "Calgar",
    "марней калгар": "Calgar",
    "сікарій": "Sicarius",
    "сикарий": "Sicarius",
    "като сікарій": "Sicarius",
    "командор данте": "Dante",
    "мефістон": "Mephiston",
    "мефистон": "Mephiston",
    "азраель": "Azrael",
    "азраил": "Azrael",
    "траян": "Valoris",
    "траян валоріс": "Valoris",
    "целестина": "Celestine",
    "свята целестина": "Celestine",
    "тразин": "Trazyn",
    "іммотек": "Imotekh",
    "иммотех": "Imotekh",
    "ельдрад": "Eldrad",
    "інтерцесор": "Intercessor Squad",
    "интерцессор": "Intercessor Squad",
    "інтерцесори": "Intercessor Squad",
    "тактична дружина": "Intercessor Squad",
}


def default_warhammer40k_name_resolver() -> CatalogNameResolver:
    return CatalogNameResolver(WARHAMMER40K_NAME_ALIASES)
