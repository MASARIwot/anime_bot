"""Detect a flirt, sort it into a tier, and pick a PG-17 café reply.

Lexical only: no model call. The gate decides *who* a line is for
(``domain/addressee.py``); this module decides whether it is a flirt and how
bold it is. A compliment gets a warm flirt back, a bold come-on gets a tease,
and an explicit line gets the café-rules refusal. Third-person gossip stays out.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection
from enum import StrEnum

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

# Explicit asks in the inbound line. Word-anchored so «сексуальна» stays bold,
# not explicit. The outbound check below uses the broader marker list.
_EXPLICIT_CUE = re.compile(
    r"(?:"
    r"\b(?:секс(?:у|ом|і|а)?|sex|трах\w*|порн\w*|porn\w*|nudes?|naked|"
    r"гол(?:а|ий|енька|енький)|оргазм\w*|orgasm\w*|pussy|cock|dick|"
    r"мінет\w*|піхв\w*|роздягн\w*|undress\w*)\b|"
    r"під\s+юбк|під\s+спідниц|"
    r"покажи\s+(?:ніжки|декольте|груди|цицьки)|"
    r"show\s+me\s+your\s+(?:body|boobs|tits)"
    r")",
    re.IGNORECASE | re.UNICODE,
)

# Bold come-ons: physical or date asks, «hot / sexy». Not explicit.
_BOLD_CUE = re.compile(
    r"(?:"
    r"поцілу|цілуй|цілую|обійм|побаченн|будь\s+моєю|вийдеш\s+(?:зі\s+мною|на)|"
    r"хочу\s+тебе|сексуальн|гаряч|спокуслив|підморг|флірт|"
    r"\bkiss|\bhug|\bdate\s+me\b|\bgo\s+out\s+with\s+me\b|\bi\s+want\s+you\b|"
    r"\bhot\b|\bsexy\b|\bflirt"
    r")",
    re.IGNORECASE | re.UNICODE,
)


class FlirtTier(StrEnum):
    COMPLIMENT = "compliment"
    BOLD = "bold"
    EXPLICIT = "explicit"


_UA_COMPLIMENT_REPLIES: tuple[str, ...] = (
    "Ой, ще трохи — і я тобі пінку сердечком намалюю~",
    "Ти теж нічого. Тримай лате з подвійною пінкою ☕",
    "Записала в меню: «комплімент дня»~",
    "Щоки вже теплі. Ще одне таке — і кава за мій рахунок~",
    "Мур~ знаєш, як розтопити бариста.",
    "Ой, приємно. Тобі сьогодні з корицею, як завжди?",
    "Ти мене балуєш. Я ж так і звикну~",
    "Трохи почервоніла. Тільки нікому не кажи ☕",
    "Взаємно, сонечко. Ти сьогодні теж сяєш~",
    "Ммм, солодше за карамельний сироп.",
    "Ну все, ти мій улюблений відвідувач на сьогодні~",
    "А ти вмієш. Намалюю тобі зірочку на капучино~",
)

_UA_BOLD_REPLIES: tuple[str, ...] = (
    "Сміливо~ Спершу допий лате, а там подивимось.",
    "Обійми? Хіба через стійку, і то коротко~",
    "Побачення? Ти вже в моїй кав'ярні. Рахується~",
    "Тихіше, тихіше. Бариста теж уміє червоніти.",
    "Хм, а ти заслужив? Почни з чайових~",
    "Ой, нахаба. Мені подобається, але далі — тільки матча.",
    "Підморгну у відповідь. І досить, бо піна збіжить~",
    "Записую в чергу: одне лате і одна мрія. Мрія — пізніше~",
    "Граєшся з вогнем, а в мене тут кавоварка гаряча ☕",
    "Бал за спробу. Решта — за стійкою~",
    "Поцілунок тільки повітряний. Лови~",
    "Будь моєю? Спершу запам'ятай моє улюблене лате~",
)

_UA_EXPLICIT_REPLIES: tuple[str, ...] = (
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

_EN_COMPLIMENT_REPLIES: tuple[str, ...] = (
    "Careful, or I'll draw a heart in your latte foam~",
    "You're not so bad yourself. Double foam for you ☕",
    "Cheeks warm already. One more and the coffee's on me~",
    "Sweeter than caramel syrup.",
    "Okay, you're my favourite regular today~",
    "Flattery works on baristas, you know.",
)

_EN_BOLD_REPLIES: tuple[str, ...] = (
    "Bold~ Finish your latte first, then we'll see.",
    "A date? You're already in my café. That counts~",
    "Easy, easy. Baristas blush too.",
    "Points for trying. The rest stays behind the counter~",
    "Air kiss only. Catch~",
    "Playing with fire next to a hot espresso machine ☕",
)

_EN_EXPLICIT_REPLIES: tuple[str, ...] = (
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
    """Decide whether a flirt already addressed to Yuko gets a canned café answer.

    The caller has settled the addressee. A fresh flirt replies. The same tease
    again, or another flirt while this chat is still on the last flirt answer,
    stays quiet. A line that is not a flirt stays quiet too.
    """
    if not looks_like_flirt(text):
        return False
    if last_answered and same_group_flirt_tease(text, last_answered) and cooling:
        return False
    return not cooling


def _is_gossip(cleaned: str) -> bool:
    """Third-person talk about someone else, unless the speaker's own come-on wins."""
    if not _THIRD_PERSON.search(cleaned) or _VOCATIVE.search(cleaned):
        return False
    if not _SPEAKER_COME_ON.search(cleaned):
        return True
    # «вона любить тебе» is gossip even with «тебе».
    if re.search(r"\b(?:він|вона|вони|he|she|they)\b.{0,40}\b(?:тебе|тобі|you)\b", cleaned):
        return not re.search(r"\b(?:я|i)\b", cleaned)
    return False


def looks_like_flirt(text: str) -> bool:
    """True when the line is a flirt or come-on, whoever it is for. Gossip stays false."""
    cleaned = _normalize(text)
    if not cleaned:
        return False
    if not (_FLIRT_CUE.search(cleaned) or _EXPLICIT_CUE.search(cleaned)):
        return False
    return not _is_gossip(cleaned)


def looks_like_addressed_flirt(text: str) -> bool:
    """True when a flirt is spoken in the second person or with a direct address («ти», «любчику»).

    This says nothing about *which* person «ти» means; in a group the
    addressee resolver decides that.
    """
    cleaned = _normalize(text)
    if not (_SECOND_PERSON.search(cleaned) or _VOCATIVE.search(cleaned)):
        return False
    return looks_like_flirt(cleaned)


def flirt_tier(text: str) -> FlirtTier:
    """Explicit beats bold; anything else that is a flirt is a compliment."""
    cleaned = _normalize(text)
    if _EXPLICIT_CUE.search(cleaned):
        return FlirtTier.EXPLICIT
    if _BOLD_CUE.search(cleaned):
        return FlirtTier.BOLD
    return FlirtTier.COMPLIMENT


_POOLS: dict[tuple[str, FlirtTier], tuple[str, ...]] = {
    ("uk", FlirtTier.COMPLIMENT): _UA_COMPLIMENT_REPLIES,
    ("uk", FlirtTier.BOLD): _UA_BOLD_REPLIES,
    ("uk", FlirtTier.EXPLICIT): _UA_EXPLICIT_REPLIES,
    ("en", FlirtTier.COMPLIMENT): _EN_COMPLIMENT_REPLIES,
    ("en", FlirtTier.BOLD): _EN_BOLD_REPLIES,
    ("en", FlirtTier.EXPLICIT): _EN_EXPLICIT_REPLIES,
}


def flirt_reply_pool(language: str, tier: FlirtTier | None = None) -> tuple[str, ...]:
    """Canned group flirt replies for one tier, or every tier when ``tier`` is None."""
    lang = "en" if language == "en" else "uk"
    tiers = (tier,) if tier is not None else tuple(FlirtTier)
    return tuple(line for each in tiers for line in _POOLS[(lang, each)])


def pick_cafe_flirt_reply(
    language: str,
    tier: FlirtTier,
    *,
    seed: str,
    avoid: Collection[str] = (),
) -> str:
    """Pick one PG-17 line from the tier pool, skipping lines this chat just heard.

    ``seed`` keeps the choice testable. When every line was used recently the
    whole pool is back in play.
    """
    pool = flirt_reply_pool(language, tier)
    fresh = tuple(line for line in pool if line not in avoid) or pool
    return fresh[_stable_index(seed, len(fresh))]


def group_flirt_reply_is_pg17(text: str) -> bool:
    """True when a group flirt line stays clear of explicit sexual content."""
    lower = (text or "").lower()
    return not any(marker in lower for marker in EXPLICIT_GROUP_MARKERS)
