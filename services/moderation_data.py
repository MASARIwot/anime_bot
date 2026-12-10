"""Static blocklist word/phrase lists and lemma-based toxicity matching.

Two kinds of entries are kept separate on purpose:

  _DEFAULT_LEMMAS  – single words. Matched after lemmatizing the message,
                      so "тупа", "тупого", "тупіший" all match "тупий"
                      without listing every inflected form by hand.
  _DEFAULT_PHRASES – multi-word strings. Lemmatizing word-by-word loses
                      word order/adjacency, so phrases are matched as
                      normalized substrings instead.

Kept dependency-free from services/db.py (no persistence here) to avoid a
circular import between db.py (seeds defaults) and moderation.py (reads them).
"""

import re

import pymorphy3

morph = pymorphy3.MorphAnalyzer(lang="uk")

_DEFAULT_LEMMAS = [
    # English
    "idiot",
    "stupid",
    "hate",
    "kill",
    "trash",
    "moron",
    "dumbass",
    "loser",
    "retard",
    "freak",
    "pathetic",
    "worthless",
    "garbage",
    "scum",
    "clown",
    "imbecile",
    "asshole",
    "bitch",
    "bastard",
    "ugly",
    "disgusting",
    # Ukrainian — mild insults / dismissive
    "Блять",
    "тупий",
    "дурень",
    "дура",
    "дурепа",
    "дурило",
    "дурник",
    "ідіот",
    "ідіотка",
    "ідіотський",
    "кретин",
    "кретинка",
    "придурок",
    "придурка",
    "придуркуватий",
    "телепень",
    "бовдур",
    "осел",
    "ослиця",
    "лошара",
    "лох",
    "лохиня",
    "невдаха",
    "лузер",
    "нікчема",
    "нікчемний",
    # Ukrainian — strong insults / profanity
    "мудак",
    "мудачка",
    "мудило",
    "довбойоб",
    "довбень",
    "дебіл",
    "дебілка",
    "дебільний",
    "виродок",
    "виродка",
    "гнида",
    "падло",
    "сволота",
    "паскуда",
    "погань",
    "чмо",
    "опущений",
    "свиня",
    "тварюка",
    "тварина",
    "скотина",
    "скот",
    "гімно",
    "гомно",
    "лайно",
    "мотлох",
    "сміття",
    "сука",
    "сучка",
    "сучий",
    "хуйло",
    "хуйня",
    "пизда",
    "піздюк",
    "йобаний",
    "довбаний",
    # Ukrainian — ableist slurs
    "даун",
    "відсталий",
    "ущербний",
    # Ukrainian — threats (highest severity; consider routing separately)
    "здохнути",
]

_DEFAULT_PHRASES = [
    "shut up",
    "hate you",
    "screw you",
    "go to hell",
    "заткни пащу",
    "стули пельку",
    "закрий рота",
    "заткнись",
    "заткнися",
    "відвали",
    "ненавиджу тебе",
    "іди нахуй",
    "пішов нахуй",
    "пішла нахуй",
    "іди в сраку",
    "пішов в сраку",
    "в пизду",
    "іди до біса",
    "іди на хрін",
    "вб'ю тебе",
    "вбий себе",
    "іди здохни",
    "я тебе знайду",
    "ти труп",
]

DEFAULT_KEYWORDS = _DEFAULT_LEMMAS + _DEFAULT_PHRASES

_WORD_RE = re.compile(r"\b[а-яіїєґa-z]+\b", re.UNICODE)


def _lemma(word: str) -> str:
    """Lemmatize a single word. Ukrainian via pymorphy3; ASCII words pass
    through unchanged (pymorphy3's uk dict doesn't cover English)."""
    if re.fullmatch(r"[a-z]+", word):
        return word
    return morph.parse(word)[0].normal_form


def _collapse_letter_spacing(text: str) -> str:
    """Collapse spaced-out single-letter evasion, e.g. 'т у п и й' -> 'тупий',
    without merging genuinely separate words like 'ти тупий'.

    Works by finding runs of 3+ single letters each separated by exactly
    one space/dot/dash/underscore and squashing each run.
    """
    pattern = re.compile(r"\b(?:\w[.\*\-_]?\s){2,}\w\b", re.UNICODE)

    def squash(match: re.Match) -> str:
        return re.sub(r"[\s.\*\-_]+", "", match.group(0))

    return pattern.sub(squash, text)


def normalize(text: str) -> str:
    """Lowercase, collapse letter-spacing evasion, strip punctuation."""
    text = text.lower()
    text = _collapse_letter_spacing(text)
    text = re.sub(r"[^\w\sіїєґ]", " ", text, flags=re.UNICODE)
    return text


def _get_lemmas(text: str) -> set[str]:
    words = _WORD_RE.findall(text)
    return {_lemma(w) for w in words}


def split_keywords(keywords: list[str]) -> tuple[set[str], list[str]]:
    """Split flat keyword list into {lemmas} and [phrases] for matching."""
    lemmas = set()
    phrases = []
    for kw in keywords:
        kw = kw.strip().lower()
        if not kw:
            continue
        if " " in kw:
            phrases.append(kw)
        else:
            # Normalize stored keyword to its own lemma too, so manually
            # added inflected forms (e.g. someone adds "тупого") still work.
            lemmas.add(_lemma(kw))
    return lemmas, phrases


def is_toxic(text: str, keywords: list[str]) -> bool:
    norm = normalize(text)
    lemma_set, phrase_list = split_keywords(keywords)

    if any(phrase in norm for phrase in phrase_list):
        return True

    return bool(_get_lemmas(norm) & lemma_set)
