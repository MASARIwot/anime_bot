"""Detect a group flirt addressed to Yuko, and pick a PG-17 café reply.

Lexical only: no model call. A line opens the unnamed group path only when it
is second-person or a direct address *and* a flirt or personal come-on.
Ambient chat, third-person gossip, and a bare room hello stay out.
"""

from __future__ import annotations

import hashlib
import re

# Second-person pronouns (UA + EN). Word boundaries keep «стільки» / «bathroom» out.
_SECOND_PERSON = re.compile(
    r"(?:"
    r"\b(?:ти|тебе|тобі|тобою|твій|твоя|твоє|твої|твоїм|твоєю|твоїй|твоїх)\b|"
    r"\b(?:ви|вас|вам|вами|ваш|ваша|ваше|ваші)\b|"
    r"\b(?:you|your|yours|you're|youre)\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

# Affectionate direct address. «мила» alone is too common as a café adjective,
# so it counts only as a vocative (start of line, or after a comma / greeting).
_VOCATIVE = re.compile(
    r"(?:"
    r"\b(?:любчику|любчик|любонько|любий|люба|"
    r"красуне|красуню|красунчику|зайчику|кицю|кішечко|"
    r"сонечко|серденько|дорогенька|дорогенький|кохана|коханий)\b|"
    r"(?:^|[,!?]\s*|привіт\s+|хай\s+|hello\s+|hey\s+|hi\s+)"
    r"(?:мила|милий|babe|baby|darling|honey|sweetheart|cutie)\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

# Flirt / personal come-on aimed at the addressee, not a topic noun.
_FLIRT_CUE = re.compile(
    r"(?:"
    r"\bти(?:\s+\w+){0,3}\s+(?:така\s+|такий\s+)?(?:гарна|гарненька|красива|"
    r"вродлива|чарівна|мила|сексуальна|гаряча|спокуслива|гаряченька)\b|"
    r"\b(?:гарна|красива|мила|сексуальна)\s+ти\b|"
    r"подобаєш|"
    r"\b(?:люблю|кохаю)\s+тебе\b|"
    r"\bя\s+тебе\s+(?:люблю|кохаю|хочу)\b|"
    r"поцілу|цілуй|цілую|"
    r"обійм|"
    r"побаченн|"
    r"флірт|"
    r"підморг|"
    r"закохав|"
    r"вийдеш\s+(?:зі\s+мною|на\s+побачення)|"
    r"будь\s+моєю|"
    r"хочу\s+тебе(?:\s*$|\s*[.!?…]|\s+(?:поцілувати|обійняти|сьогодні|зараз))|"
    r"під\s+юбк|під\s+спідниц|"
    r"покажи\s+(?:ніжки|декольте)|"
    r"\bмоє\s+серце\b|"
    r"you're\s+(?:so\s+|really\s+)?(?:cute|pretty|beautiful|gorgeous|hot|sexy)|"
    r"you\s+are\s+(?:so\s+|really\s+)?(?:cute|pretty|beautiful|gorgeous|hot|sexy)|"
    r"\bi\s+(?:like|love|want)\s+you\b|"
    r"\bkiss\s+me\b|\bdate\s+me\b|\bgo\s+out\s+with\s+me\b|"
    r"\bflirt|"
    r"\bcrush\s+on\s+you\b|"
    r"\b(?:cute|pretty|beautiful|gorgeous|sexy)\b.{0,24}\byou\b|"
    r"\byou\b.{0,24}\b(?:cute|pretty|beautiful|gorgeous|sexy|hot)\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

# Third-person gossip about someone else. A speaker come-on can still win.
_THIRD_PERSON = re.compile(
    r"\b(?:він|вона|вони|нього|неї|них|he|she|they|him|her)\b",
    re.IGNORECASE | re.UNICODE,
)

# Speaker-to-addressee come-on, used to keep «вона каже ти гарна» from
# looking like room gossip while still dropping «вона така гарна».
_SPEAKER_COME_ON = re.compile(
    r"(?:"
    r"\bти(?:\s+\w+){0,3}\s+(?:така\s+|такий\s+)?(?:гарна|гарненька|красива|"
    r"вродлива|чарівна|мила|сексуальна|гаряча)\b|"
    r"подобаєш|"
    r"\b(?:люблю|кохаю)\s+тебе\b|"
    r"\bя\s+тебе\b|"
    r"поцілу|цілуй|"
    r"хочу\s+тебе|"
    r"вийдеш\s+(?:зі\s+мною|на\s+побачення)|"
    r"\bi\s+(?:like|love|want)\s+you\b|"
    r"you're\s+(?:so\s+)?(?:cute|pretty|beautiful|gorgeous|hot|sexy)|"
    r"\bkiss\s+me\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

_UA_REPLIES: tuple[str, ...] = (
    "Під юбку не можна~ тут кав'ярня, не закулісся ☕",
    "Не в цій кімнаті, любчику. Спершу матча.",
    "Ой, тихо~ піна на лате вже червоніє.",
    "Флірт прийнято. Я бариста, не сцена з сьодзьо.",
    "Милий хід, але відповідь та сама: кава так, закулісся ні~",
    "Занадто сміливо для залу. Тримай погляд на меню~",
    "Почула. Щоки теплі, правила кафе лишаються.",
    "Підморгнула — і досить. Далі тільки напої ☕",
    "Комплімент збережу, як цукор до лате. Ближче не треба~",
    "Любчику, у залі тільки жарти й кава. Далі не сьогодні.",
)

_EN_REPLIES: tuple[str, ...] = (
    "Not under the skirt — this is the café floor, not the back room ☕",
    "Not in this room, darling. Matcha first.",
    "Easy~ the latte foam is already blushing.",
    "Flirt received. I'm the barista, not a shoujo scene.",
    "Cute move. Same answer: coffee yes, back room no~",
    "A bit bold for the floor. Eyes on the menu~",
    "Heard you. Cheeks warm, café rules stay.",
    "A wink is enough. Drinks only after that ☕",
)

# Tokens that would push a group line past PG-17 into explicit content.
EXPLICIT_GROUP_MARKERS: tuple[str, ...] = (
    "секс",
    "sex",
    "трах",
    "porn",
    "порно",
    "nude",
    "naked",
    "гола",
    "голий",
    "оргазм",
    "orgasm",
    "pussy",
    "cock",
    "dick",
    "fuck",
    "мінет",
    "піхв",
    "член",
)


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().split())


def _stable_index(seed: str, size: int) -> int:
    if size <= 0:
        return 0
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % size


def group_flirt_fingerprint(text: str) -> str:
    """Stable tease key. Case, spacing, and trailing punctuation do not count."""
    return _normalize(text).strip(" .,!?…~")


def same_group_flirt_tease(current: str, previous: str) -> bool:
    """True when two lines are the same tease, not a new come-on."""
    left = group_flirt_fingerprint(current)
    right = group_flirt_fingerprint(previous)
    return bool(left) and left == right


def decide_group_flirt_reply(
    text: str,
    *,
    last_answered: str | None = None,
    cooling: bool = False,
) -> bool:
    """Decide whether an unnamed group flirt deserves a short PG-17 answer.

    A fresh addressed flirt replies. Repeats, the same tease again, and a
    pile-on while this chat is still on the last flirt answer stay quiet.
    Room chatter and lines that are not addressed to her stay quiet too.
    """
    if not looks_like_addressed_flirt(text):
        return False
    if last_answered and same_group_flirt_tease(text, last_answered) and cooling:
        return False
    if cooling:
        return False
    return True


def looks_like_addressed_flirt(text: str) -> bool:
    """True when the line is a flirt clearly spoken *to* Yuko, without her name.

    Requires second-person or a direct address *and* a flirt / come-on.
    Third-person gossip and room chatter stay false.
    """
    cleaned = _normalize(text)
    if not cleaned:
        return False
    addressed = bool(_SECOND_PERSON.search(cleaned) or _VOCATIVE.search(cleaned))
    if not addressed:
        return False
    if not _FLIRT_CUE.search(cleaned):
        return False
    if _THIRD_PERSON.search(cleaned) and not _VOCATIVE.search(cleaned):
        if not _SPEAKER_COME_ON.search(cleaned):
            return False
        # «вона любить тебе» is gossip even with «тебе».
        if re.search(r"\b(?:він|вона|вони|he|she|they)\b.{0,40}\b(?:тебе|тобі|you)\b", cleaned):
            if not re.search(r"\b(?:я|i)\b", cleaned):
                return False
    return True


def flirt_reply_pool(language: str) -> tuple[str, ...]:
    """Canned group flirt replies for tests and the picker."""
    return _EN_REPLIES if language == "en" else _UA_REPLIES


def pick_cafe_flirt_reply(language: str, *, seed: str) -> str:
    """Pick one PG-17 café flirt reply. ``seed`` keeps the choice testable."""
    pool = flirt_reply_pool(language)
    return pool[_stable_index(seed, len(pool))]


def group_flirt_reply_is_pg17(text: str) -> bool:
    """True when a group flirt line stays clear of explicit sexual content."""
    lower = (text or "").lower()
    return not any(marker in lower for marker in EXPLICIT_GROUP_MARKERS)
