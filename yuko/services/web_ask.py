"""Detect a direct web-search ask and recover the topic to look up.

A bare «Погугли» / “google it” has no query of its own. The topic then
comes from the classifier or from recent user lines in the same chat.
"""

from __future__ import annotations

import re

from yuko.integrations.web_search import normalize_query
from yuko.services.entity_lookup import looks_like_entity_ask
from yuko.services.language import conversation_text

# Imperative / “go search” phrasing. Word tokens, so “research” is not “search”.
_SEARCH_ASK_RE = re.compile(
    r"(?:"
    r"\bпогугл\w*|\bзагугл\w*|\bгугл\w*|"
    r"\bпошукай\b|\bпошукайте\b|"
    r"\bgoogle\b|\bsearch\b|"
    r"\blook\s+up\b|"
    r"\bзнайди\b|\bзнайдіть\b"
    r")",
    re.IGNORECASE,
)

# «погугли» / google / пошукай stay web search even when the topic is an anime title.
_EXPLICIT_WEB_ASK_RE = re.compile(
    r"(?:"
    r"\bпогугл\w*|\bзагугл\w*|\bгугл\w*|"
    r"\bпошукай\b|\bпошукайте\b|"
    r"\bgoogle\b|\bsearch\b|"
    r"\blook\s+up\b"
    r")",
    re.IGNORECASE,
)
_FIND_VERB_RE = re.compile(r"\bзнайди\b|\bзнайдіть\b|\bfind\b", re.IGNORECASE)
_ANIME_WORD_RE = re.compile(r"\bаніме\b|\banime\b", re.IGNORECASE)
_ANIME_FIND_NOISE = re.compile(
    r"(?:"
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b|"
    r"\bзнайди\b|\bзнайдіть\b|\bfind\b|"
    r"\bаніме\b|\banime\b|"
    r"\bмені\b|\bбудь ласка\b|\bplease\b"
    r")",
    re.IGNORECASE,
)
_FIND_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
# Request phrasing that means the ask is broader than one title card.
# Title-internal words such as «про», «голос», or Online stay part of the title.
_BROADER_FIND_RE = re.compile(
    r"(?:"
    r"\bновин\w*|\bnews\b|"
    r"\bінформац\w*|\binformation\b|\binfo\b|"
    r"\bде\b|\bwhere\b|"
    r"\bподивит\w*|\bдив[иі]т\w*|\bwatch\b|"
    r"\bонлайн\b|\bстрім\w*|\bstream\w*|"
    r"\bсхож\w*|\bsimilar\b|\blike\b|"
    r"\bрекоменд\w*|\brecommend\w*|\bпорадь\b|"
    r"\bна\s+(?:вечір|вихідн\w*|сьогодні|завтра|тижн\w*)|"
    r"\bна\s+цих\s+вихідн\w*|"
    r"\btonight\b|\bthis\s+weekend\b|"
    r"\bfor\s+(?:tonight|today|the\s+weekend)\b|"
    r"\bопитуван\w*|\bpoll\b|\bголосуван\w*|"
    r"\bстеж\w*|\bслідк\w*|\bfollow\b|"
    r"\bжанр\w*|\bgenre\b|"
    r"\bзараз\b|\bвиходит\w*|\bcurrently\b|\bairing\b|"
    r"\bщо\s+(?:зараз|виходит\w*)"
    r")",
    re.IGNORECASE,
)
_TITLE_ARTICLE_RE = re.compile(r"\b(?:the|a|an)\b", re.IGNORECASE)
# Trailing time cues on a named title are extras, not the catalog query.
_TRAILING_TIME_ASK_RE = re.compile(
    r"(?:"
    r"\s+this\s+weekend|"
    r"\s+for\s+(?:the\s+)?(?:weekend|today|tonight)|"
    r"\s+на\s+цих\s+вихідн\w*|"
    r"\s+на\s+(?:сьогодні|вихідн\w*|вечір|завтра)|"
    r"\s+(?:today|tonight|weekend|сьогодні|завтра|вихідн\w*|"
    r"now|evening|ввечері|зараз)"
    r")+$",
    re.IGNORECASE,
)
_LEADING_TIME_ASK_RE = re.compile(
    r"^(?:today|tonight|weekend|сьогодні|завтра|вихідн\w*)\s+",
    re.IGNORECASE,
)
_TIME_ONLY_LEFTOVER_RE = re.compile(
    r"^(?:today|tonight|weekend|this\s+weekend|сьогодні|завтра|"
    r"вихідн\w*|на\s+(?:сьогодні|вихідн\w*|вечір|завтра)|"
    r"for\s+(?:the\s+)?(?:weekend|today|tonight))$",
    re.IGNORECASE,
)
_RECOMMENDATION_FILLER = frozenset(
    {
        "today",
        "tonight",
        "weekend",
        "this",
        "now",
        "evening",
        "сьогодні",
        "завтра",
        "ввечері",
        "вечір",
        "зараз",
        "for",
        "на",
        "цих",
    }
)
# Titles whose last word is Online. A trailing watch “online” is extra.
_ONLINE_TITLE_NAMES = frozenset(
    {
        "sword art online",
        "gun gale online",
        "sword art online alternative gun gale online",
        "phantasy star online",
        "destiny unchain online",
    }
)
# Words after a trailing watch “online”, such as “online dubbed” or “online with subs”.
_ONLINE_WATCH_EXTRAS = frozenset(
    {
        "free",
        "hd",
        "sub",
        "subs",
        "dub",
        "dubbed",
        "eng",
        "english",
        "raw",
        "now",
        "with",
        "in",
        "and",
        "1080p",
        "720p",
        "480p",
    }
)
_DEDICATED_FIND_INTENTS = frozenset(
    {"watch_create", "poll_create", "steam_news", "stock", "anime_airing", "anime_team"}
)

# Current-events phrasing that should hit live search even without «погугли».
_CURRENT_INFO_RE = re.compile(
    r"(?:"
    r"останн\w*\s+відкритт|"
    r"нов\w*\s+відкритт|"
    r"recent\s+discover|"
    r"latest\s+discover|"
    r"що\s+нового\s+дізнал|"
    r"steam\s*awards|стім\s*awards|стим\s*awards|"
    r"нагороди?\s+(?:steam|стім|стим)|"
    r"(?:steam|стім|стим)\s+нагород|"
    r"голосуван\w*.{0,24}(?:steam|стім|стим|awards)|"
    r"(?:steam|стім|стим|awards).{0,24}голосуван"
    r")",
    re.IGNORECASE,
)

_QUESTIONISH_RE = re.compile(r"[?？]|^(?:чи|що|як|де|коли|хто|why|what|who|where|when|is|are)\b", re.IGNORECASE)

_MAX_QUERY_CHARS = 200


def looks_like_search_ask(text: str) -> bool:
    """True when the user is asking Yuko to search / google something."""
    return bool(_SEARCH_ASK_RE.search(text or ""))


def looks_like_explicit_web_search(text: str) -> bool:
    """True for «погугли» / google / пошукай, which always stay on the web."""
    return bool(_EXPLICIT_WEB_ASK_RE.search(text or ""))


def extract_anime_title_find_query(text: str) -> str:
    """Title left after dropping «знайди», «аніме», her name, and punctuation."""
    cleaned = conversation_text(text or "")
    cleaned = _ANIME_FIND_NOISE.sub(" ", cleaned)
    cleaned = _TITLE_ARTICLE_RE.sub(" ", cleaned)
    cleaned = _FIND_PUNCT_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    cleaned = _TRAILING_TIME_ASK_RE.sub("", cleaned).strip()
    # «Today's Menu» starts with Today; a leading today on another title is extra.
    if not re.match(r"^today\s+s\b", cleaned, re.IGNORECASE):
        stripped = _LEADING_TIME_ASK_RE.sub("", cleaned).strip()
        if len(stripped) >= 2:
            cleaned = stripped
    return cleaned[:_MAX_QUERY_CHARS]


def _leftover_is_recommendation_only(leftover: str) -> bool:
    """True when leftover is only time or recommendation filler, not a title."""
    words = leftover.casefold().split()
    return bool(words) and all(
        word in _RECOMMENDATION_FILLER or word.startswith("вихідн") for word in words
    )


def _leftover_is_online_title(leftover: str) -> bool:
    """True when leftover is a known Online title, including a sequel suffix."""
    lowered = leftover.casefold()
    for name in sorted(_ONLINE_TITLE_NAMES, key=len, reverse=True):
        if lowered == name:
            return True
        prefix = name + " "
        if lowered.startswith(prefix):
            rest = lowered[len(prefix) :].split()
            return "online" not in rest
    return False


def _english_online_is_watch_request(_raw: str, leftover: str) -> bool:
    """True when English online is a where-to-watch cue, not part of the title.

    Sword Art Online, Phantasy Star Online 2, and Destiny Unchain Online
    stay titles, including a longer official name after Online. A trailing
    online, or online followed only by watch extras such as free, dubbed,
    or with subs, is a watch ask.
    """
    parts = leftover.split()
    if not parts:
        return False
    if _leftover_is_online_title(leftover):
        return False
    online_at = [i for i, part in enumerate(parts) if part.casefold() == "online"]
    if not online_at:
        return False
    after = [part.casefold() for part in parts[online_at[-1] + 1 :]]
    # Online inside a longer official name is title text, not a watch cue.
    if after and not all(part in _ONLINE_WATCH_EXTRAS for part in after):
        return False
    return True


def looks_like_anime_title_find(text: str) -> bool:
    """True for a clear anime-title find such as «знайди Фрірен Аніме».

    «погугли Фрірен Аніме» stays web search. «знайди інформацію про каву»
    has no anime word, so it is not a title find. «знайди аніме» with no
    leftover title is not enough. News, where to watch, similar titles,
    genre, airing, and other leftover request words are not a title card.
    English “find Frieren anime” counts too.
    """
    raw = conversation_text(text or "")
    if looks_like_explicit_web_search(raw):
        return False
    if not _FIND_VERB_RE.search(raw) or not _ANIME_WORD_RE.search(raw):
        return False
    leftover = extract_anime_title_find_query(raw)
    if len(leftover) < 2:
        return False
    if _TIME_ONLY_LEFTOVER_RE.fullmatch(leftover):
        return False
    if _leftover_is_recommendation_only(leftover):
        return False
    if _english_online_is_watch_request(raw, leftover):
        return False
    return _BROADER_FIND_RE.search(raw) is None


def keeps_dedicated_find_intent(intent: str) -> bool:
    """True when a find line already belongs to poll, watch, news, or stock."""
    return intent in _DEDICATED_FIND_INTENTS


def looks_like_current_info_ask(text: str) -> bool:
    """True when the user is asking for recent discoveries or similar live news."""
    return bool(_CURRENT_INFO_RE.search(text or ""))


# Short lore/canon follow-ups only. A longer line that merely contains
# «перевір» or "check" («перевір пошту») is ordinary chat.
_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_SHORT_VERIFY_RE = re.compile(
    r"^(?:ну|ок|окей|ok|okay)?\s*"
    r"(?:перевіряй(?:те)?|перевір(?:те)?|check|verify)"
    r"(?:\s+(?:це|this|it|that|лор|lore|канон|canon))?"
    r"(?:\s+(?:будь ласка|please))?"
    r"[\s.!?]*$",
    re.IGNORECASE,
)
_VERIFY_VERB_RE = re.compile(
    r"\b(?:перевіряй(?:те)?|перевір(?:те)?|check|verify)\b",
    re.IGNORECASE,
)
_VERIFY_SKIP_MAX_WORDS = 5
_LORE_REPLY_MIN_WORDS = 6
_VERIFY_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)


def _verify_body(text: str) -> str:
    """Drop the bot name and leftover punctuation so «Юко, ну перевіряй» is a check."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = _VERIFY_PUNCT_RE.sub(" ", cleaned)
    return " ".join(cleaned.split()).strip()


def looks_like_short_verify_follow_up(text: str) -> bool:
    """True for a bare check such as «Ну перевіряй» or «перевір це»."""
    body = _verify_body(text)
    return bool(body) and _SHORT_VERIFY_RE.fullmatch(body) is not None


def looks_like_lore_reply(reply_text: str) -> bool:
    """True when the replied-to line is long enough to be a lore claim."""
    words = " ".join((reply_text or "").split()).split()
    return len(words) >= _LORE_REPLY_MIN_WORDS


def looks_like_verify_ask(text: str, *, reply_text: str = "") -> bool:
    """True for a short lore check, or a check that replies to lore.

    Ordinary asks such as «перевір пошту» or a sentence with "check" stay out.
    """
    if looks_like_short_verify_follow_up(text):
        return True
    if not looks_like_lore_reply(reply_text):
        return False
    body = _verify_body(text)
    if not body or not _VERIFY_VERB_RE.search(body):
        return False
    return _SHORT_VERIFY_RE.fullmatch(body) is not None or bool(
        re.search(r"\b(?:це|this|лор|lore|канон|canon)\b", body, re.IGNORECASE)
    )


def topic_for_verify_ask(
    lines: list[str],
    *,
    current_text: str = "",
    reply_text: str = "",
    classified_query: str | None = None,
) -> str:
    """Topic for a bare check: replied lore, a classified subject, or recent talk."""
    replied = " ".join((reply_text or "").split()).strip()
    if len(replied.split()) > _VERIFY_SKIP_MAX_WORDS and not looks_like_short_verify_follow_up(
        replied
    ):
        return replied[:_MAX_QUERY_CHARS]
    current = " ".join((current_text or "").split()).casefold()
    best = ""
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_short_verify_follow_up(line) or looks_like_search_ask(line):
            continue
        if len(line.split()) <= _VERIFY_SKIP_MAX_WORDS:
            continue
        if len(line) > len(best):
            best = line
    if best:
        return best[:_MAX_QUERY_CHARS]
    query = " ".join((classified_query or "").split()).strip()
    if query and not looks_like_short_verify_follow_up(query):
        return query[:_MAX_QUERY_CHARS]
    return ""


def contentful_search_query(text: str | None) -> str:
    """Topic left after dropping search-command words, bot names, and punctuation."""
    cleaned = normalize_query(text or "")
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return ""
    return cleaned[:_MAX_QUERY_CHARS]


def topic_from_recent_user_lines(lines: list[str], *, current_text: str = "") -> str:
    """Pick a search topic from earlier user lines in this chat.

    Prefer a recent question or current-info ask (Habib’s pyramid question)
    over a later meta aside. Skip the current message and bare search asks.
    """
    current = " ".join((current_text or "").split()).casefold()
    candidates: list[tuple[str, str]] = []
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_search_ask(line) and not contentful_search_query(line):
            continue
        topic = contentful_search_query(line) or line
        if len(topic) < 2:
            continue
        candidates.append((topic[:_MAX_QUERY_CHARS], line))
    if not candidates:
        return ""
    for topic, line in candidates:
        if "?" in line or "？" in line or _QUESTIONISH_RE.search(line):
            return topic
        if looks_like_current_info_ask(line) or looks_like_entity_ask(line):
            return topic
    return candidates[0][0]


WEB_GROUNDING_NOTE = (
    "[Answer only from the live web results in this turn. "
    "Do not treat conspiracy, rumor, or unverified claims as confirmed facts. "
    "If the results do not support a claim, say it is unconfirmed. "
    "Do not say you searched unless this search block is present.]"
)

WEB_SEARCH_EMPTY_QUERY = (
    "[Web search was requested, but there is no topic to look up. "
    "Ask what to search. Do not claim you searched.]"
)

WEB_SEARCH_UNAVAILABLE = (
    "[Web search is unavailable right now. Do not claim you searched.]"
)
