"""Resolve user franchise queries into Latin forms catalog APIs accept.

Live franchise catalogs (Genshin / Project Amber, Warhammer 40k / Wahapedia,
Honkai: Star Rail / Project Yatta) are Latin-only. UA traffic often uses
Cyrillic spellings (Альбедо, Ху Тао, Гілліман, Кафка).
Alias map covers common mismatches; transliteration covers phonetic UA/RU
spellings that already match English names. Café asks also inflect names
(фото Фуріни, Гіллімана); nominative guesses map those cases back onto the same
alias / transliteration path.

Photo captions reverse the same café spellings for display (Furina → Фуріна)
while catalog search and API ids stay Latin.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Final

_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_CYR_CONSONANTS = frozenset("бвгґджзйклмнпрстфхцчшщ")
_UK_MARKERS = frozenset("іїєґ")
_RU_MARKERS = frozenset("ыэёъ")
_NAME_SPLIT_RE = re.compile(r"[•·:—–\-_\/&]+")
_APOSTROPHE_CLASS = r"'’ʼ`"
_MATCH_TOKEN_RE = re.compile(
    rf"[^\W_]+(?:[{_APOSTROPHE_CLASS}][^\W_]+)*",
    re.UNICODE,
)
_QUERY_PUNCT_RE = re.compile(rf"[^\w\s\-{_APOSTROPHE_CLASS}]+", re.UNICODE)
_EDGE_APOSTROPHE_RE = re.compile(
    rf"(?<![^\W_])[{_APOSTROPHE_CLASS}]|[{_APOSTROPHE_CLASS}](?![^\W_])"
)
_POSSESSIVE_RE = re.compile(rf"(?<=[^\W_])[{_APOSTROPHE_CLASS}]s$", re.IGNORECASE)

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


def title_case_cafe(value: str) -> str:
    """Title-case café display tokens (фуріна → Фуріна, елден рінг → Елден Рінг)."""
    parts = [part for part in (value or "").split() if part]
    return " ".join(part[:1].upper() + part[1:] for part in parts)


def has_cyrillic(value: str) -> bool:
    return bool(_CYRILLIC_RE.search(value or ""))


def name_tokens(value: str) -> tuple[str, ...]:
    """Lowercase tokens for catalog-name matching (keeps word boundaries)."""
    cleaned = _NAME_SPLIT_RE.sub(" ", (value or "").strip().lower())
    return tuple(part for part in cleaned.split() if part)


def strip_trailing_possessive(value: str) -> str:
    """Drop a trailing English possessive so ``Yukong's`` still names Yukong."""
    return _POSSESSIVE_RE.sub("", (value or "").strip())


def catalog_match_tokens(value: str) -> tuple[str, ...]:
    """Whole-word tokens for catalog index match; apostrophes stay inside a name."""
    return tuple(part.casefold() for part in _MATCH_TOKEN_RE.findall(value or ""))


def strip_token_possessives(tokens: Sequence[str]) -> tuple[str, ...]:
    """Drop a trailing English possessive from each query token."""
    stripped: list[str] = []
    for token in tokens:
        value = strip_trailing_possessive(token)
        if value:
            stripped.append(value)
    return tuple(stripped)


def strip_catalog_query_punct(value: str) -> str:
    """Drop sentence punctuation; keep apostrophes inside names such as Дех'я."""
    text = _QUERY_PUNCT_RE.sub(" ", value or "")
    text = _EDGE_APOSTROPHE_RE.sub(" ", text)
    return " ".join(text.split())


def _contains_token_span(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    span = len(needle)
    if span == 0 or span > len(haystack):
        return False
    return any(tuple(haystack[i : i + span]) == tuple(needle) for i in range(len(haystack) - span + 1))


def _unique_folded_index(indices: Sequence[int], folded_names: Sequence[str]) -> int | None:
    if not indices:
        return None
    names = {folded_names[i] for i in indices}
    if len(names) == 1:
        return indices[0]
    return None


def best_precise_catalog_index(
    needle: str,
    compact_query: str,
    folded_names: Sequence[str],
    compact_names: Sequence[str],
    *,
    compact_token: Callable[[str], str] | None = None,
) -> int | None:
    """Pick a catalog row by exact, compact, or whole-token name match.

    Mid-token substring containment is not a hit: ``yuko`` is not Yukong.
    A whole catalog name may still appear as a token span inside a longer query.
    """
    if len(folded_names) != len(compact_names):
        raise ValueError("folded_names and compact_names must be the same length")
    needle = (needle or "").strip()
    compact_query = compact_query or ""
    if (not needle and not compact_query) or not folded_names:
        return None

    picked = _exact_or_compact_index(needle, compact_query, folded_names, compact_names)
    if picked is not None:
        return picked

    compact_of = compact_token or (lambda value: _NON_ALNUM_RE.sub("", (value or "").lower()))
    needle_tokens = catalog_match_tokens(needle) if needle else ()
    raw_hits = _token_hits(
        needle_tokens,
        compact_query,
        folded_names,
        compact_of=compact_of,
    )
    if raw_hits:
        return _unique_folded_index(raw_hits, folded_names)

    stripped_needle = strip_trailing_possessive(needle)
    stripped_tokens = strip_token_possessives(needle_tokens)
    if stripped_needle == needle and stripped_tokens == needle_tokens:
        return None
    picked = _exact_or_compact_index(
        stripped_needle,
        compact_query,
        folded_names,
        compact_names,
    )
    if picked is not None:
        return picked
    return _token_match_index(
        stripped_tokens,
        compact_query,
        folded_names,
        compact_of=compact_of,
    )


def _exact_or_compact_index(
    needle: str,
    compact_query: str,
    folded_names: Sequence[str],
    compact_names: Sequence[str],
) -> int | None:
    if needle:
        exact = [i for i, name in enumerate(folded_names) if name == needle]
        picked = _unique_folded_index(exact, folded_names)
        if picked is not None:
            return picked
    if compact_query:
        compact_hits = [
            i for i, compact in enumerate(compact_names) if compact and compact == compact_query
        ]
        return _unique_folded_index(compact_hits, folded_names)
    return None


def _token_hits(
    needle_tokens: Sequence[str],
    compact_query: str,
    folded_names: Sequence[str],
    *,
    compact_of: Callable[[str], str],
) -> list[int]:
    needle_token = needle_tokens[0] if len(needle_tokens) == 1 else ""
    token_hits: list[int] = []
    for i, name in enumerate(folded_names):
        tokens = catalog_match_tokens(name)
        if needle_token and needle_token in tokens:
            token_hits.append(i)
            continue
        if compact_query and any(compact_of(part) == compact_query for part in tokens):
            token_hits.append(i)
            continue
        if needle_tokens and tokens and _contains_token_span(needle_tokens, tokens):
            token_hits.append(i)
    return token_hits


def _token_match_index(
    needle_tokens: Sequence[str],
    compact_query: str,
    folded_names: Sequence[str],
    *,
    compact_of: Callable[[str], str],
) -> int | None:
    return _unique_folded_index(
        _token_hits(
            needle_tokens,
            compact_query,
            folded_names,
            compact_of=compact_of,
        ),
        folded_names,
    )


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


def _preferred_cafe_spelling(spellings: list[str], canonical: str = "") -> str | None:
    """Pick a nominative Ukrainian café spelling from alias keys for one catalog name."""
    cyrillic = [item for item in spellings if has_cyrillic(item)]
    if not cyrillic:
        return None
    keys = {normalize_name_key(item) for item in cyrillic}
    nominative: list[str] = []
    for spelling in cyrillic:
        inflected = any(normalize_name_key(guess) in keys for guess in uk_nominative_guesses(spelling))
        if not inflected:
            nominative.append(spelling)
    pool = nominative or cyrillic
    ukrainian = [item for item in pool if any(ch in _UK_MARKERS for ch in item.lower())]
    if ukrainian:
        pool = ukrainian
    else:
        non_ru = [item for item in pool if not any(ch in _RU_MARKERS for ch in item.lower())]
        pool = non_ru or pool
    digits = tuple(tok for tok in name_tokens(canonical) if tok.isdigit())
    if digits:
        numbered = [item for item in pool if all(digit in item for digit in digits)]
        pool = numbered or pool
    return pool[0]


class CatalogNameResolver:
    """Turn mixed-script franchise queries into ordered Latin API search candidates."""

    def __init__(self, aliases: Mapping[str, str] | None = None) -> None:
        self._aliases: dict[str, str] = {}
        spellings_by_latin: dict[str, list[str]] = {}
        latin_order: list[str] = []
        self._latin_canonical: dict[str, str] = {}
        for key, canonical in (aliases or {}).items():
            spelling = (key or "").strip()
            norm = normalize_name_key(spelling)
            name = (canonical or "").strip()
            if not norm or not name:
                continue
            self._aliases[norm] = name
            latin_key = normalize_name_key(name)
            if not latin_key:
                continue
            if latin_key not in spellings_by_latin:
                spellings_by_latin[latin_key] = []
                latin_order.append(latin_key)
                self._latin_canonical[latin_key] = name
            if spelling:
                spellings_by_latin[latin_key].append(spelling)
        self._cafe_by_latin: dict[str, str] = {}
        self._cafe_entries: list[tuple[str, str, tuple[str, ...]]] = []
        for latin_key in latin_order:
            chosen = _preferred_cafe_spelling(
                spellings_by_latin[latin_key],
                canonical=self._latin_canonical[latin_key],
            )
            if not chosen:
                continue
            display = title_case_cafe(chosen)
            canonical = self._latin_canonical[latin_key]
            self._cafe_by_latin[latin_key] = display
            self._cafe_entries.append((canonical, display, name_tokens(canonical)))

    @property
    def alias_count(self) -> int:
        return len(self._aliases)

    def cafe_name(self, catalog_name: str, *, allow_partial: bool = False) -> str | None:
        """UA café caption for a Latin catalog/store name, when a café spelling exists."""
        raw = (catalog_name or "").strip()
        if not raw or has_cyrillic(raw):
            return None
        exact = self._cafe_by_latin.get(normalize_name_key(raw))
        if exact:
            return exact
        if not allow_partial:
            return None
        tokens = name_tokens(raw)
        if len(tokens) < 2:
            return None
        best: str | None = None
        best_span = 0
        for _canonical, display, latin_tokens in self._cafe_entries:
            span = len(latin_tokens)
            if span == 0 or span >= len(tokens) or span <= best_span:
                continue
            if tokens[:span] == latin_tokens or tokens[-span:] == latin_tokens:
                best = display
                best_span = span
        return best

    def alias(self, query: str) -> str | None:
        raw = strip_catalog_query_punct(query) or (query or "").strip()
        key = normalize_name_key(raw)
        if not key:
            return None
        hit = self._aliases.get(key)
        if hit:
            return hit
        if not has_cyrillic(raw):
            return None
        for guess in uk_nominative_guesses(raw):
            hit = self._aliases.get(normalize_name_key(guess))
            if hit:
                return hit
        return None

    def canonical_name(self, query: str) -> str | None:
        """Latin catalog name for an alias, inflected UA form, or the Latin name itself."""
        hit = self.alias(query)
        if hit:
            return hit
        raw = strip_catalog_query_punct(query) or (query or "").strip()
        key = normalize_name_key(raw)
        if not key:
            return None
        return self._latin_canonical.get(key)

    def mentioned_names(self, text: str) -> tuple[str, ...]:
        """Canonical catalog names that appear as whole words in ``text``."""
        tokens = catalog_match_tokens(text)
        if not tokens:
            return ()
        found: list[str] = []
        seen: set[str] = set()
        index = 0
        while index < len(tokens):
            matched_span = 0
            matched_name = ""
            for span in (3, 2, 1):
                if index + span > len(tokens):
                    continue
                phrase = " ".join(tokens[index : index + span])
                name = self.canonical_name(phrase)
                if name:
                    matched_span = span
                    matched_name = name
                    break
            if matched_name:
                key = normalize_name_key(matched_name)
                if key not in seen:
                    seen.add(key)
                    found.append(matched_name)
                index += matched_span
                continue
            index += 1
        return tuple(found)

    def candidates(self, query: str) -> tuple[str, ...]:
        """Deduped search forms: alias → case-lemma → translit → original → Latin variants."""
        raw = strip_catalog_query_punct(query) or (query or "").strip()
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


# Common UA (and mixed RU) café spellings → Project Yatta English names.
STARRAIL_NAME_ALIASES: Final[dict[str, str]] = {
    "март 7": "March 7th",
    "март7": "March 7th",
    "березень 7": "March 7th",
    "березня 7": "March 7th",
    "марта 7": "March 7th",
    "дань хен": "Dan Heng",
    "даньхэн": "Dan Heng",
    "дань хэн": "Dan Heng",
    "дан хен": "Dan Heng",
    "пожирач місяця": "Imbibitor Lunae",
    "пожиратель луны": "Imbibitor Lunae",
    "імбібітор люне": "Imbibitor Lunae",
    "визволитель пусток": "Permansor Terrae",
    "освободитель пустошей": "Permansor Terrae",
    "хімеко": "Himeko",
    "химеко": "Himeko",
    "гімеко": "Himeko",
    "хімеко нова": "Himeko • Nova",
    "химеко нова": "Himeko • Nova",
    "вельт": "Welt",
    "кафка": "Kafka",
    "кафки": "Kafka",
    "срібний вовк": "Silver Wolf",
    "серебряный волк": "Silver Wolf",
    "сільвер вульф": "Silver Wolf",
    "арлан": "Arlan",
    "аста": "Asta",
    "герта": "Herta",
    "велика герта": "The Herta",
    "великая герта": "The Herta",
    "сейбер": "Saber",
    "сейбр": "Saber",
    "арчер": "Archer",
    "броня": "Bronya",
    "зеле": "Seele",
    "зеелле": "Seele",
    "зеель": "Seele",
    "сервал": "Serval",
    "гепард": "Gepard",
    "наташа": "Natasha",
    "пела": "Pela",
    "клара": "Clara",
    "сампо": "Sampo",
    "хук": "Hook",
    "рись": "Lynx",
    "рысь": "Lynx",
    "лука": "Luka",
    "топаз": "Topaz & Numby",
    "топаз і рахівник": "Topaz & Numby",
    "топаз и счетовод": "Topaz & Numby",
    "цінцюе": "Qingque",
    "цинцюэ": "Qingque",
    "цінцює": "Qingque",
    "тіньюнь": "Tingyun",
    "тинъюнь": "Tingyun",
    "тін'юнь": "Tingyun",
    "тін юнь": "Tingyun",
    "фуга": "Fugue",
    "фуґа": "Fugue",
    "лоча": "Luocha",
    "цзін юань": "Jing Yuan",
    "цзин юань": "Jing Yuan",
    "цзіньюань": "Jing Yuan",
    "блейд": "Blade",
    "блэйд": "Blade",
    "мортенакс блейд": "Mortenax Blade",
    "сушан": "Sushang",
    "юйкун": "Yukong",
    "юкун": "Yukong",
    "фу сюань": "Fu Xuan",
    "фусюань": "Fu Xuan",
    "яньцін": "Yanqing",
    "яньцин": "Yanqing",
    "ґуйнайфен": "Guinaifen",
    "гуйнайфень": "Guinaifen",
    "байлу": "Bailu",
    "цзінлю": "Jingliu",
    "цзинлю": "Jingliu",
    "сюеї": "Xueyi",
    "сюэи": "Xueyi",
    "ханья": "Hanya",
    "ханя": "Hanya",
    "хохо": "Huohuo",
    "цзяоцю": "Jiaoqiu",
    "цзяоцюй": "Jiaoqiu",
    "фейсяо": "Feixiao",
    "фэйсяо": "Feixiao",
    "юньлі": "Yunli",
    "юньли": "Yunli",
    "лінша": "Lingsha",
    "линша": "Lingsha",
    "модзе": "Moze",
    "моцзэ": "Moze",
    "галлахер": "Gallagher",
    "ґаллахер": "Gallagher",
    "аргенті": "Argenti",
    "аргенти": "Argenti",
    "жуань мей": "Ruan Mei",
    "жуаньмей": "Ruan Mei",
    "руан мей": "Ruan Mei",
    "авантюрин": "Aventurine",
    "доктор раціо": "Dr. Ratio",
    "доктор рацио": "Dr. Ratio",
    "раціо": "Dr. Ratio",
    "рацио": "Dr. Ratio",
    "іскорка": "Sparkle",
    "искорка": "Sparkle",
    "спаркл": "Sparkle",
    "спарксі": "Sparxie",
    "искра": "Sparxie",
    "чорний лебідь": "Black Swan",
    "чёрный лебедь": "Black Swan",
    "черный лебедь": "Black Swan",
    "ахерон": "Acheron",
    "ахерона": "Acheron",
    "робін": "Robin",
    "робин": "Robin",
    "зарянка": "Robin",
    "світлячок": "Firefly",
    "світлячка": "Firefly",
    "светлячок": "Firefly",
    "светлячка": "Firefly",
    "фаєрфлай": "Firefly",
    "файрфлай": "Firefly",
    "фаерфлай": "Firefly",
    "міша": "Misha",
    "миша": "Misha",
    "неділя": "Sunday",
    "неділі": "Sunday",
    "воскресенье": "Sunday",
    "сандей": "Sunday",
    "сандея": "Sunday",
    "яшма": "Jade",
    "джейд": "Jade",
    "бутхілл": "Boothill",
    "бутхилл": "Boothill",
    "раппа": "Rappa",
    "жоржина": "The Dahlia",
    "георгина": "The Dahlia",
    "далія": "The Dahlia",
    "аглая": "Aglaea",
    "аглея": "Aglaea",
    "тріббі": "Tribbie",
    "трибби": "Tribbie",
    "мідей": "Mydei",
    "мидей": "Mydei",
    "анакса": "Anaxa",
    "цифер": "Cipher",
    "сайфер": "Cipher",
    "касторія": "Castorice",
    "кастория": "Castorice",
    "касторіс": "Castorice",
    "касторис": "Castorice",
    "фаенон": "Phainon",
    "фаєнон": "Phainon",
    "файнон": "Phainon",
    "гіацина": "Hyacine",
    "гиацина": "Hyacine",
    "гіяцина": "Hyacine",
    "гісиленс": "Hysilens",
    "гисиленса": "Hysilens",
    "гісиленса": "Hysilens",
    "керідра": "Cerydra",
    "керидра": "Cerydra",
    "темінь": "Evernight",
    "темень": "Evernight",
    "евернайт": "Evernight",
    "кірена": "Cyrene",
    "кирена": "Cyrene",
    "цирена": "Cyrene",
    "яо ґуан": "Yao Guang",
    "яо гуан": "Yao Guang",
    "перлина": "Pearl",
    "жемчуг": "Pearl",
    "ешвейл": "Ashveil",
    "эшвейл": "Ashveil",
    "еванесія": "Evanescia",
    "эванесса": "Evanescia",
    "рін тосака": "Rin Tohsaka",
    "рин тосака": "Rin Tohsaka",
    "ґільгамеш": "Gilgamesh",
    "гильгамеш": "Gilgamesh",
    "гільгамеш": "Gilgamesh",
    "першопроходець": "Trailblazer",
    "першопрохідця": "Trailblazer",
    "первопроходец": "Trailblazer",
    "первопроходца": "Trailblazer",
}


def default_starrail_name_resolver() -> CatalogNameResolver:
    return CatalogNameResolver(STARRAIL_NAME_ALIASES)


# Common UA (and mixed RU) café spellings → Steam English store titles.
STEAM_NAME_ALIASES: Final[dict[str, str]] = {
    "елден рінг": "Elden Ring",
    "елден ринг": "Elden Ring",
    "елденрінг": "Elden Ring",
    "стардью веллі": "Stardew Valley",
    "стардью валлі": "Stardew Valley",
    "стардью": "Stardew Valley",
    "стардьювеллі": "Stardew Valley",
    "террарія": "Terraria",
    "террария": "Terraria",
    "терарія": "Terraria",
    "кіберпанк": "Cyberpunk 2077",
    "киберпанк": "Cyberpunk 2077",
    "кіберпанк 2077": "Cyberpunk 2077",
    "киберпанк 2077": "Cyberpunk 2077",
    "відьмак 3": "The Witcher 3",
    "ведьмак 3": "The Witcher 3",
    "відьмак 3 дикий гін": "The Witcher 3",
    "портал 2": "Portal 2",
    "портал2": "Portal 2",
    "дота 2": "Dota 2",
    "дота2": "Dota 2",
    "кс2": "Counter-Strike 2",
    "кс 2": "Counter-Strike 2",
    "cs2": "Counter-Strike 2",
    "контр страйк 2": "Counter-Strike 2",
    "каунтер страйк 2": "Counter-Strike 2",
    "холлоу найт": "Hollow Knight",
    "холлов найт": "Hollow Knight",
    "хеллоу найт": "Hollow Knight",
}


def default_steam_name_resolver() -> CatalogNameResolver:
    return CatalogNameResolver(STEAM_NAME_ALIASES)


class CafeDisplayNames:
    """UA café captions for catalog/store names. Lookup ids stay English."""

    def __init__(
        self,
        *,
        genshin: CatalogNameResolver | None = None,
        warhammer40k: CatalogNameResolver | None = None,
        starrail: CatalogNameResolver | None = None,
        steam: CatalogNameResolver | None = None,
    ) -> None:
        self._by_id: dict[str, CatalogNameResolver] = {
            "genshin": genshin or default_genshin_name_resolver(),
            "warhammer40k": warhammer40k or default_warhammer40k_name_resolver(),
            "starrail": starrail or default_starrail_name_resolver(),
        }
        self._steam = steam or default_steam_name_resolver()
        self._franchise = tuple(self._by_id.values())

    def caption_name(
        self,
        catalog_name: str,
        *,
        language: str,
        source: str | None = None,
    ) -> str:
        raw = (catalog_name or "").strip()
        if not raw:
            return raw
        if (language or "uk").strip().lower() == "en":
            return raw
        if has_cyrillic(raw):
            return raw
        source_id = (source or "").strip().lower() or None
        if source_id == "steam":
            return self._steam.cafe_name(raw, allow_partial=False) or raw
        if source_id in self._by_id:
            return self._by_id[source_id].cafe_name(raw, allow_partial=True) or raw
        for resolver in self._franchise:
            hit = resolver.cafe_name(raw, allow_partial=True)
            if hit:
                return hit
        return self._steam.cafe_name(raw, allow_partial=False) or raw


def default_cafe_display_names() -> CafeDisplayNames:
    return CafeDisplayNames()
