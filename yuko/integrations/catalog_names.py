"""Resolve user franchise queries into Latin forms catalog APIs accept.

The live Genshin catalog (Project Amber) is Latin-only. UA traffic often uses Cyrillic
spellings (Альбедо, Ху Тао). Alias map covers common mismatches; transliteration
covers phonetic UA/RU spellings that already match English names.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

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
        return self._aliases.get(key)

    def candidates(self, query: str) -> tuple[str, ...]:
        """Deduped search forms: alias → translit → original → title-case Latin variants."""
        raw = (query or "").strip()
        if not raw:
            return ()

        ordered: list[str] = []

        def add(value: str | None) -> None:
            text = (value or "").strip()
            if text and text not in ordered:
                ordered.append(text)

        aliased = self.alias(raw)
        add(aliased)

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
