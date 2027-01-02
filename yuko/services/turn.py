"""Named steps for one inbound message."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Protocol

from yuko.agents.deps import AgentDeps
from yuko.agents.intent import IntentClassifier, IntentResult
from yuko.agents.reply import ReplyGenerator
from yuko.agents.vibe import VibeClassifier
from yuko.domain.catalog_browse import (
    CatalogBrowseAsk,
    looks_like_catalog_browse,
    parse_catalog_browse_ask,
)
from yuko.domain.character_menu import looks_like_unnamed_character_menu_ask
from yuko.domain.tarot import DealtSpread, looks_like_tarot_spread, parse_tarot_spread_ask
from yuko.domain.forecast import ForecastOddsPolicy, gives_percentages
from yuko.domain.gap import GapKind
from yuko.domain.news_claim import NewsClaimPolicy
from yuko.domain.pending_memory import PendingMemoryReplyPolicy
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.reply_length import ReplyLength, ReplyLengthPolicy
from yuko.domain.reply_style import omit_repeated_trailing_emoji
from yuko.domain.steam import SteamNewsAsk, SteamNewsFeed
from yuko.domain.turn import (
    REPLY_RETRY_KIND,
    REPLY_RETRY_VERB,
    OutgoingMessage,
    ReplyDraft,
    TurnRequest,
    TurnResult,
    turn_request_payload,
)
from yuko.domain.view import Button, ConfirmationPrompt, Screen
from yuko.domain.work import looks_like_work_ask
from yuko.i18n import catalog
from yuko.integrations.anime import AnimeLookup
from yuko.integrations.mikai import (
    format_airing_reply,
    format_anime_evidence,
    format_latest_releases_reply,
    looks_like_release_list_html,
    format_link_reply,
    format_team_works_reply,
    format_ukrainian_releases_reply,
    localize_poster_credit,
    localize_status,
    looks_like_anime_follow_up,
    looks_like_anime_whats_new_ask,
    looks_like_latest_releases_ask,
    looks_like_link_ask,
    looks_like_team_works_ask,
    looks_like_ukrainian_dub_ask,
    mikai_urls_in,
)
from yuko.integrations.catalog_names import default_cafe_display_names
from yuko.integrations.franchise import (
    CatalogRegistry,
    ensure_franchise_image_note,
    extract_catalog_query,
)
from yuko.integrations.genshin import MATCH_KEYWORDS as GENSHIN_KEYWORDS
from yuko.integrations.starrail import MATCH_KEYWORDS as STARRAIL_KEYWORDS
from yuko.integrations.steam import (
    SteamLookup,
    extract_steam_query,
    looks_like_steam_ask,
)
from yuko.integrations.warhammer40k import MATCH_KEYWORDS as WARHAMMER40K_KEYWORDS
from yuko.integrations.web_search import WebSearch
from yuko.repositories.messages import MessageRepository
from yuko.repositories.moderation import ModerationRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.services.admission import SilentAdmission, TurnAdmission
from yuko.services.cafe_aside import obvious_grammar_fix, pick_grammar_aside
from yuko.services.cafe_flirt import flirt_tier, looks_like_addressed_flirt, pick_cafe_flirt_reply
from yuko.services.entity_lookup import (
    EntityLookupChain,
    _BOT_NOISE,
    extract_entity_query,
    looks_like_entity_ask,
)
from yuko.services.gap_notes import GapNoteService
from yuko.services.gate import ReplyClock, decide
from yuko.services.presence import ConversationPresence
from yuko.services.language import (
    choose_language,
    conversation_language,
    is_language_neutral_name,
)
from yuko.services.memory import MemoryService, callback_data
from yuko.services.moderation import (
    NUDGE_STICKER_MOOD,
    FloodTracker,
    NudgeCooldown,
    pick_cafe_nudge,
    should_auto_nudge,
)
from yuko.services.persona import PersonaBuilder
from yuko.services.poster_ask import (
    claims_cannot_attach_art,
    claims_official_art,
    franchise_names_mentioned,
    honest_art_reply_text,
    is_filler_poster_query,
    looks_like_send_here_ask,
    named_catalog_query,
    recent_art_context,
    recent_catalog_subject,
)
from yuko.services.privacy import PrivacyService
from yuko.services.recall import RecallService
from yuko.services.polls import (
    PollService,
    claims_poll_sent,
    looks_like_poll_ask,
    looks_like_poll_option_add,
    wants_poll_photo,
)
from yuko.services.tarot import TarotSpreadService, TarotSpreadView
from yuko.services.tarot_follow_up import TarotFollowUpCover
from yuko.services.tarot_guard import TarotCardMentions
from yuko.services.steam_news import (
    RecordingSteamNewsTool,
    SteamNewsCaller,
    SteamNewsPickerService,
    format_steam_news_context,
    reply_may_fetch_steam_news,
    steam_news_ask_from_text,
)
from yuko.services.stock import StockCaller, format_stock_context, reply_may_fetch_stock
from yuko.services.work import WorkContext
from yuko.services.web_ask import (
    WEB_GROUNDING_NOTE,
    WEB_SEARCH_EMPTY_QUERY,
    WEB_SEARCH_UNAVAILABLE,
    contentful_search_query,
    keeps_dedicated_find_intent,
    looks_like_anime_title_find,
    looks_like_current_info_ask,
    looks_like_explicit_web_search,
    looks_like_search_ask,
    looks_like_verify_ask,
    topic_for_verify_ask,
    topic_from_recent_user_lines,
)
from yuko.domain.metrics import MetricName
from yuko.services.metrics import MetricsRecorder, span, timed
from yuko.services.stickers import StickerCatalog

logger = logging.getLogger(__name__)
_REPLY_LENGTH = ReplyLengthPolicy()
_NEWS_CLAIM = NewsClaimPolicy()
_PENDING_MEMORY = PendingMemoryReplyPolicy()
_FORECAST_ODDS = ForecastOddsPolicy()
REPLY_SNIPPET_MAX_CHARS = 200
# A whole three-card spread with question and answer fits well under this.
REPLY_CONTEXT_MAX_CHARS = 2000


def _whole_phrase_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """Match any phrase as a whole word or whole phrase."""
    parts = [
        re.escape(phrase).replace(r"\ ", r"\s+")
        for phrase in sorted(phrases, key=len, reverse=True)
    ]
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)", re.IGNORECASE)


# Demonstratives only, so «що на цьому фото» matches without treating
# «що на столі фото немає» as a nearby-media ask. The pattern covers the
# цей / той paradigms, emphatic о- forms, and colloquial цім / тім.
_NEARBY_FILLER = (
    r"(?:\s+(?:"
    r"о?ц(?:ей|я|е|і|ю|ього|ьому|ій|им|іми|их|ими|ьою)|о?цім|"
    r"о?т(?:ой|е|і|у|ого|ому|ій|им|их|ими|ією)|о?тім|ота|"
    r"там|тут|ось|this|that|these|those|the"
    r")(?!\w)){0,2}"
)
_NEARBY_MEDIA_NOUN = re.compile(
    r"фото|фотц|фоті|картин|photo|image|picture|clip|video|скрін|зображ",
    re.IGNORECASE,
)


def _nearby_media_ask_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """Match a media ask at a word start, allowing an inflected photo noun."""
    parts: list[str] = []
    for phrase in sorted(phrases, key=len, reverse=True):
        tokens = phrase.split()
        token_parts: list[str] = []
        for index, token in enumerate(tokens):
            escaped = re.escape(token)
            last = index == len(tokens) - 1
            if last and token == "фото":
                # фото → фотографії, but not фотограф / фотошоп.
                escaped += r"(?:графі(?:я|ї|ю|єю|й|ям|ями|ях))?"
            elif last and token in {"photo", "image"}:
                escaped += r"s?"
            token_parts.append(escaped)
        # Fillers only on asks that already name a picture or clip, so
        # «what is this» does not swallow «what is in this photoshoot?».
        gap = rf"{_NEARBY_FILLER}\s+" if _NEARBY_MEDIA_NOUN.search(phrase) else r"\s+"
        body = token_parts[0]
        for token in token_parts[1:]:
            body += gap + token
        parts.append(body + r"(?!\w)")
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})", re.IGNORECASE)


VISION_HINTS = (
    "що на фото",
    "що на фотці",
    "опиши фото",
    "що на картинці",
    "what is in this image",
    "what is in this photo",
    "describe the image",
    "describe this photo",
    "що це",
    "what is this",
    "what do you see",
    # Identity / "is this you" asks on a photo (UA-first live traffic).
    "це ти",
    "ти це",
    "на фото ти",
    "ти на фото",
    "ти на фоті",
    "ти на фотці",
    "це ти на",
    "is this you",
    "is that you",
    "you in the photo",
    "you on the photo",
    "you in this photo",
)

# Identity asks that do not name a picture. They still send a captioned or
# replied photo to vision, but they must not reload the chat's last cached
# media: «Юко це ти» is ordinary chat about her, not a photo ask.
VISION_IDENTITY_HINTS = (
    "це ти",
    "ти це",
    "це ти на",
    "is this you",
    "is that you",
)

# Nearby cache reload: the line has to ask about a photo, clip, or image.
NEARBY_MEDIA_HINTS = tuple(
    hint for hint in VISION_HINTS if hint not in VISION_IDENTITY_HINTS
)

_NEARBY_MEDIA_ASK = _nearby_media_ask_pattern(NEARBY_MEDIA_HINTS)
_VISION_IDENTITY = _whole_phrase_pattern(VISION_IDENTITY_HINTS)
_MEDIA_NOUN = re.compile(
    r"(?<!\w)(?:"
    r"фото|фотографі(?:я|ї|ю|єю|й|ям|ями|ях)|"
    r"фотк(?:а|и|у|ою|ами|ах)?|фоток|фотці|фоті|"
    r"картинк(?:а|и|у|ою|ами|ах)?|картинці|картинок|"
    r"відео|кліп(?:а|у|ом|и|ів|ами|ах|і)?|"
    r"скрін(?:шот)?(?:а|у|ом|и|ів|ами|ах|і|ї)?|"
    r"зображенн(?:я|ю|ям|і|ями|ях)|"
    r"анімаці(?:я|ї|ю|єю|й|ями|ях)|гіф(?:ка|ки|ку|ці)?|"
    r"photos?|photographs?|images?|videos?|pictures?|clips?|"
    r"screenshots?|gifs?|animations?|pics?"
    r")(?!\w)",
    re.IGNORECASE,
)

# Short look-again follow-ups after an answer ("так подивися") must not resend
# the same memory text — even when the model paraphrases the previous reply.
_LOOK_AGAIN_RE = re.compile(
    r"(?i)^(?:"
    r"так\s*подивис\w*|подивис\w*|глянь(?:\s+будь\s*ласка)?|"
    r"так\s*глянь|ну\s*подивис\w*|ну\s*глянь|"
    r"look(?:\s+again)?|so\s+look|yes\s*look|check(?:\s+again)?"
    r")[\s.!?]*$"
)
_REPEAT_NUDGE_RE = re.compile(
    r"(?i)^(?:"
    r"так\s*подивис\w*|подивис\w*|глянь(?:\s+будь\s*ласка)?|"
    r"так\s*глянь|ну\s*подивис\w*|ну\s*глянь|"
    r"look(?:\s+again)?|so\s+look|yes\s*look|check(?:\s+again)?|"
    r"так\.?|yes\.?|ok\.?"
    r")[\s.!?]*$"
)

_ALREADY_SAID = {
    "uk": "Так, як уже казала щойно.",
    "en": "Same as I just said.",
}

ANIME_IMAGE_KEYWORDS = (
    "аніме",
    "anime",
    "манга",
    "manga",
    "сері",
    "епізод",
    "episode",
    "дивит",
    "watch",
    "season",
    "сезон",
    "recommend",
    "poster",
    "постер",
    "скрін",
    "screenshot",
)

# Explicit asks for a visual (poster / photo / art). Prefer anime lookup + answer_photo
# over web shopping links (Pinterest/Etsy). Require a media word (not bare "покажи").
_POSTER_ASK_RE = re.compile(
    r"(?i)(?:"
    r"\bposters?\b|\bпостер(?:и|ів|а)?\b|"
    r"\bфото\b|\bфотк\w*|\bкартинк\w*|\bзображен\w*|"
    r"\bimages?\b|\bpictures?\b|\bphotos?\b|\bphotosets?\b|\bpics\b|"
    r"\bарт\b|\bofficial art\b|\bpromo art\b|\bпромо[- ]?арт\b|"
    r"\bскрін\w*|\bscreenshots?\b"
    r")"
)

_POSTER_QUERY_NOISE = re.compile(
    r"\b("
    r"poster|постер|фото|фотку|фотка|фотки|картинка|картинки|картинку|зображення|"
    r"image|images|picture|pictures|photoset|pics|арт|art|скрін|скріншот|screenshot|"
    r"скинь|надішли|покажи|закинь|закинути|кинь|кинути|сюди|here|"
    r"show|send|me|the|a|an|of|for|please|будь\s*ласка|"
    r"find|look|up|search|google|пошукай|погугли|знайди|"
    r"is|are|there|any|have|got|є|"
    r"official|офіційн\w*|anime|аніме|manga|манга|"
    r"давай|давайте|так|ну"
    r")\b",
    re.IGNORECASE,
)

NAME_ONLY = {
    "юко",
    "yuko",
    "yoko",
    "youko",
    "юка",
    "йоко",
    "привіт юко",
    "юко привіт",
    "hi yuko",
    "hey yuko",
    "hello yuko",
}

WEB_FALLBACK = (
    "google",
    "search",
    "find",
    "look up",
    "пошукай",
    "погугли",
    "гугл",
    "знайди",
    "новини",
    "news",
    "latest",
)

FRANCHISE_KEYWORDS = GENSHIN_KEYWORDS + WARHAMMER40K_KEYWORDS + STARRAIL_KEYWORDS

GAME_ASK_HINTS = (
    "who is",
    "what is",
    "tell me",
    "about",
    "хто такий",
    "хто така",
    "що за",
    "розкажи",
    "про ",
)


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass
class _TurnState:
    request: TurnRequest
    admission: TurnAdmission = field(default_factory=SilentAdmission)
    admitted: bool = False
    text: str = ""
    language: str = "uk"
    steps: list[str] = field(default_factory=list)
    logged_id: int | None = None
    gate_reason: str = ""
    name_ping: bool = False
    replied: RepliedBotMessage | None = None
    recalled_block: str = ""
    vibe: str = "chill"
    intent: str = "none"
    query: str | None = None
    tool_context: str = ""
    reply_tool_evidence: list[str] = field(default_factory=list)
    anime_context: str | None = None
    franchise_context: str | None = None
    draft: ReplyDraft | None = None
    preferred_language: str | None = None
    confirmations: tuple[ConfirmationPrompt, ...] = ()
    airing_shows: list[dict] = field(default_factory=list)
    anime_hit: dict | None = None
    franchise_hit: object | None = None
    steam_hit: object | None = None
    picker_screen: Screen | None = None
    retry_screen: Screen | None = None
    reply_failed: bool = False
    staff_case: object | None = None
    reply_prompt: _ReplyPrompt | None = None
    dealt_spread: DealtSpread | None = None


@dataclass(frozen=True, slots=True)
class _ReplyPrompt:
    """What the reply model was asked this turn, so one retry can ask again."""

    system: str
    user_text: str
    images: tuple[bytes, ...]
    image_mime: str


class ChatTurnLock:
    """One turn at a time per chat. Different chats may run together."""

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def lock_for(self, chat_id: int) -> asyncio.Lock:
        async with self._guard:
            lock = self._locks.get(chat_id)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[chat_id] = lock
            return lock


def normalize_ingest(request: TurnRequest) -> str:
    base = (request.text or "").strip()
    marker = (request.media_marker or "").strip()
    if marker and base and not base.startswith(marker):
        base = f"{marker} {base}"
    elif marker and not base:
        base = marker
    label = (request.forward_label or "").strip()
    if label and base:
        base = f"[{label}] {base}"
    elif label and not base:
        base = f"[{label}]"
    return " ".join(base.split()) if base else ""


def wants_media_analysis(
    text: str,
    media_kind: str | None,
    *,
    has_bytes: bool = False,
) -> bool:
    """True when this turn should run the vision/video path.

    Downloaded photo/video bytes always win: a mention or reply on a post that
    already has a picture must reach the vision model even without an exact
    "що на фото" phrase. Without bytes, keep the stricter caption/hint check
    so a bare ``[photo]`` marker from a failed download does not force vision
    unless the user clearly asked about the media.
    """
    if not media_kind:
        return False
    if has_bytes and media_kind in {"photo", "video", "animation"}:
        return True
    lower = " ".join((text or "").lower().split())
    return any(hint in lower for hint in VISION_HINTS) or "?" in lower


def wants_nearby_media(text: str) -> bool:
    """True when the user is asking about a photo that may not be on reply_to.

    Identity-only lines such as «Юко це ти» stay ordinary chat unless the
    line also names a picture or clip. A demonstrative may sit between the
    hint words, so «що на цьому фото?» still counts. A reply to media still
    loads that picture without this check.
    """
    lower = " ".join((text or "").lower().split())
    if not lower:
        return False
    # Word-start match keeps inflected asks such as «ти на фотографії?»
    # without treating «що церемонія» as a «що це» media ask.
    if _NEARBY_MEDIA_ASK.search(lower):
        return True
    return bool(_VISION_IDENTITY.search(lower) and _MEDIA_NOUN.search(lower))


def _cleaned_nudge_text(text: str) -> str:
    cleaned = re.sub(
        r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
        " ",
        text or "",
        flags=re.IGNORECASE,
    )
    return " ".join(cleaned.split())


def looks_like_look_again(text: str) -> bool:
    """True for bare 'так подивися' / 'look again' follow-ups."""
    cleaned = _cleaned_nudge_text(text)
    if not cleaned:
        return False
    return _LOOK_AGAIN_RE.match(cleaned) is not None


def looks_like_repeat_nudge(text: str) -> bool:
    """Short 'look again / так подивися' follow-ups after an answer."""
    cleaned = _cleaned_nudge_text(text)
    if not cleaned:
        return False
    return _REPEAT_NUDGE_RE.match(cleaned) is not None


def replies_are_near_duplicates(left: str, right: str, *, threshold: float = 0.82) -> bool:
    """True when two assistant replies are the same answer with minor fluff."""
    from difflib import SequenceMatcher

    a = " ".join((left or "").lower().split())
    b = " ".join((right or "").lower().split())
    if not a or not b:
        return False
    if a == b:
        return True
    return SequenceMatcher(None, a, b).ratio() >= threshold


def wants_poster_ask(text: str) -> bool:
    """True when the user is asking for a poster, photo, or official art of a show."""
    lower = " ".join((text or "").lower().split())
    if not lower or lower in NAME_ONLY:
        return False
    return _POSTER_ASK_RE.search(lower) is not None


def wants_art_attach(text: str) -> bool:
    """True for a poster/art ask, or a short send-here follow-up after recent art talk."""
    return wants_poster_ask(text) or looks_like_send_here_ask(text)


def extract_poster_query(text: str) -> str | None:
    """Best-effort anime title from a poster/photo ask."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = _POSTER_QUERY_NOISE.sub(" ", cleaned)
    cleaned = re.sub(r"[^\w\s\-':.]", " ", cleaned, flags=re.UNICODE)
    cleaned = " ".join(cleaned.split()).strip(" -_.:'")
    if len(cleaned) < 2:
        return None
    return cleaned


def should_send_poster(text: str, anime_context: str | None, title: str | None) -> bool:
    if not title:
        return False
    # "так подивися" contains "дивит" but is a look-again nudge, not a poster ask.
    if looks_like_look_again(text):
        return False
    lower = " ".join((text or "").lower().split())
    if lower in NAME_ONLY:
        return False
    if wants_poster_ask(text):
        return True
    if any(keyword in lower for keyword in ANIME_IMAGE_KEYWORDS):
        return True
    if anime_context and (
        "[Live anime data" in anime_context or "[Live currently-airing anime" in anime_context
    ):
        return True
    return False


def poster_image_from_hit(title: str | None, hit: dict | None, airing: list[dict] | None = None) -> str | None:
    """Reuse an image URL already fetched in this turn so poster send skips a second anime lookup."""
    needle = (title or "").strip().lower()
    if not needle:
        return None
    candidates: list[dict] = []
    if hit:
        candidates.append(hit)
    if airing:
        candidates.extend(airing)
    for show in candidates:
        image = show.get("image_url")
        if not image:
            continue
        names = [
            str(show.get("title") or "").strip().lower(),
            str(show.get("title_english") or "").strip().lower(),
        ]
        if any(name and (needle == name or needle in name or name in needle) for name in names):
            return str(image)
    return None


def resolve_poster_title(
    text: str,
    *,
    anime_image: str | None,
    anime_context: str | None,
    anime_hit: dict | None,
) -> str | None:
    """Pick a poster title: model anime_image, else the live anime hit on a poster ask."""
    title = (anime_image or "").strip() or None
    if not title and wants_poster_ask(text) and anime_hit:
        hit_title = str(anime_hit.get("title") or "").strip()
        title = hit_title or None
    if not should_send_poster(text, anime_context, title):
        return None
    return title


def resolve_franchise_poster(
    text: str,
    franchise_hit: object | None,
) -> tuple[str | None, str | None]:
    """Attach franchise catalog media (e.g. Genshin from gsi) like anime posters."""
    if franchise_hit is None or not wants_art_attach(text):
        return None, None
    image_url = getattr(franchise_hit, "image_url", None)
    name = getattr(franchise_hit, "name", None)
    if not image_url or not name:
        return None, None
    return str(name).strip() or None, str(image_url).strip() or None


def resolve_steam_poster(steam_hit: object | None) -> tuple[str | None, str | None]:
    """Attach the Steam header/capsule whenever a store hit has an image URL."""
    if steam_hit is None:
        return None, None
    image_url = getattr(steam_hit, "image_url", None)
    name = getattr(steam_hit, "name", None)
    if not image_url or not name:
        return None, None
    return str(name).strip() or None, str(image_url).strip() or None


class TurnService:
    def __init__(
        self,
        *,
        messages: MessageRepository,
        users: UserRepository,
        moderation: ModerationRepository,
        pending: PendingActionRepository,
        privacy: PrivacyService,
        recall: RecallService,
        memory: MemoryService,
        persona: PersonaBuilder,
        stickers: StickerCatalog,
        vibe: VibeClassifier,
        intent: IntentClassifier,
        reply: ReplyGenerator,
        anime: AnimeLookup | None = None,
        melvoice_channel: object | None = None,
        catalogs: CatalogRegistry | None = None,
        steam: SteamLookup | None = None,
        web: WebSearch | None = None,
        embedder: Embedder | None = None,
        nudge_cooldown: NudgeCooldown | None = None,
        flood_tracker: FloodTracker | None = None,
        reply_clock: ReplyClock | None = None,
        presence: ConversationPresence | None = None,
        locks: ChatTurnLock | None = None,
        picker: object | None = None,
        steam_news: SteamNewsPickerService | None = None,
        steam_news_tool: SteamNewsCaller | None = None,
        stock_tool: StockCaller | None = None,
        catalog_browse: object | None = None,
        tarot_spread: TarotSpreadService | None = None,
        tarot_cover: TarotFollowUpCover | None = None,
        ops: object | None = None,
        watch: object | None = None,
        work: object | None = None,
        reports: object | None = None,
        polls: PollService | None = None,
        gaps: GapNoteService | None = None,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self._messages = messages
        self._users = users
        self._moderation = moderation
        self._pending = pending
        self._privacy = privacy
        self._recall = recall
        self._memory = memory
        self._persona = persona
        self._stickers = stickers
        self._vibe = vibe
        self._intent = intent
        self._reply = reply
        self._anime = anime
        self._melvoice_channel = melvoice_channel
        self._catalogs = catalogs or CatalogRegistry()
        self._steam = steam
        self._web = web
        self._entity_lookup = EntityLookupChain(
            catalogs=self._catalogs if self._catalogs else None,
            steam=steam,
            anime=anime,
            web=web,
        )
        self._embedder = embedder
        self._nudges = nudge_cooldown or NudgeCooldown()
        self._flood = flood_tracker or FloodTracker()
        self._clock = reply_clock or ReplyClock()
        self._presence = presence or ConversationPresence()
        self._locks = locks or ChatTurnLock()
        self._picker = picker
        self._steam_news = steam_news
        self._steam_news_tool = steam_news_tool
        self._stock_tool = stock_tool
        self._catalog_browse = catalog_browse
        self._tarot_spread = (
            tarot_spread if tarot_spread is not None else TarotSpreadService(pending=pending)
        )
        self._tarot_cover = tarot_cover or TarotFollowUpCover(
            self._tarot_spread.reader, TarotCardMentions(self._tarot_spread.cards())
        )
        self._ops = ops
        self._watch = watch
        self._work = work
        self._reports = reports
        self._polls = polls
        self._gaps = gaps
        self._metrics = metrics
        self._intent_ambiguous = False

    async def handle(self, request: TurnRequest, *, admission: TurnAdmission | None = None) -> TurnResult:
        lock = await self._locks.lock_for(request.chat_id)
        async with lock:
            try:
                async with span(self._metrics, MetricName.HANDLER_TURN):
                    return await self._handle_locked(request, admission or SilentAdmission())
            except Exception as exc:
                logger.exception("Turn failed for chat %s", request.chat_id)
                if self._ops is not None:
                    module = type(exc).__module__ or ""
                    if "sqlalchemy" in module or "asyncpg" in module:
                        notice = await self._ops.note_database_error(exc)
                    else:
                        notice = await self._ops.handler_error(exc)
                    await self._ops.publish(notice)
                language = await self._fallback_language(request)
                return TurnResult(
                    kind="fallback",
                    messages=(OutgoingMessage(text=catalog(language).FALLBACK),),
                    chat_id=request.chat_id,
                    thread_id=request.thread_id,
                    user_id=request.user_id,
                    language=language,
                    steps=("fallback",),
                )

    async def _handle_locked(self, request: TurnRequest, admission: TurnAdmission) -> TurnResult:
        state = _TurnState(request=request, admission=admission)
        early = await self.ingest(state)
        if early is not None:
            return early
        early = await self.moderate(state)
        if early is not None:
            return early
        early = await self.check_privacy(state)
        if early is not None:
            return early
        await self.log_chat(state)
        early = await self.pending(state)
        if early is not None:
            return early
        early = await self.gate(state)
        if early is not None:
            return early
        await self.admit(state)
        early = await self.cafe_flirt(state)
        if early is not None:
            return early
        early = await self.cafe_aside(state)
        if early is not None:
            return early
        await self._note_capability_ask(state)
        early = await self.tarot_spread(state)
        if early is not None:
            return early
        early = await self.catalog_browse(state)
        if early is not None:
            return early
        early = await self.character_menu(state)
        if early is not None:
            return early
        early = await self.work_list(state)
        if early is not None:
            return early
        early = await self.mikai_direct(state)
        if early is not None:
            return early
        early = await self._maybe_poll_turn(state)
        if early is not None:
            return early
        await self.recall(state)
        await self.classify_vibe(state)
        early = await self.route_intent(state)
        if early is not None:
            return early
        await self.run_tools(state)
        await self.respond(state)
        if not state.reply_failed:
            await self._collapse_duplicate_reply(state)
            self._fit_reply_length(state)
            self._ground_news_claim(state)
        await self._cover_dealt_spread(state)
        if not state.reply_failed:
            await self._refuse_forecast_odds(state)
            await self._soften_group_trailing_emoji(state)
            self._ground_mikai_reply(state)
        await self._settle_failed_reply(state)
        self._honest_art_reply(state)
        await self.persist(state)
        return self.present(state)

    def _result(
        self,
        state: _TurnState,
        kind: str,
        messages: tuple[OutgoingMessage, ...] = (),
        **extra: object,
    ) -> TurnResult:
        if "staff_case" not in extra and state.staff_case is not None:
            extra = {**extra, "staff_case": state.staff_case}
        return TurnResult(
            kind=kind,
            messages=messages,
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
            user_id=state.request.user_id,
            language=state.language,
            steps=tuple(state.steps),
            chat_type=state.request.chat_type,
            confirmations=state.confirmations,
            **extra,  # type: ignore[arg-type]
        )

    async def _fallback_language(self, request: TurnRequest) -> str:
        preferred = None
        try:
            user = await self._users.get(request.user_id)
            preferred = user.preferred_language if user else None
        except Exception:
            logger.exception("Could not load saved language for fallback")
        caption = (request.text or "").strip()
        return choose_language(
            caption,
            preferred=preferred,
            language_code=request.language_code,
            chat_type=request.chat_type,
            unclear=not caption and bool(request.media_marker or request.forward_label),
        )

    async def ingest(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("ingest")
        state.text = normalize_ingest(state.request)
        user = await self._users.get(state.request.user_id)
        state.preferred_language = user.preferred_language if user else None
        caption = (state.request.text or "").strip()
        conversation = None
        if is_language_neutral_name(caption):
            conversation = await self._recent_conversation_language(state)
        state.language = choose_language(
            caption,
            preferred=state.preferred_language,
            language_code=state.request.language_code,
            chat_type=state.request.chat_type,
            unclear=not caption
            and bool(state.request.media_marker or state.request.forward_label),
            conversation=conversation,
        )
        if not state.text:
            return self._result(state, "silence")
        return None

    async def moderate(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("moderate")
        # Support for a person asking for help is /report or /moderate only.
        # Flood stays automatic: many messages in a short window still alert staff.
        if not state.request.rerun:
            flooded = await self._maybe_flood_alert(state)
            if flooded is not None:
                return flooded
        keywords = [item.keyword for item in await self._moderation.list_keywords()]
        # Soft café banter skips auto-nudge; hard abuse / staff terms still fire.
        if not should_auto_nudge(state.text, keywords):
            return None
        if not self._nudges.allow(state.request.user_id):
            return None
        name = state.request.display_name or state.request.username or ""
        recent_context = await self._recent_nudge_context(state)
        pick = pick_cafe_nudge(
            state.language,
            name,
            trigger_text=state.text,
            recent_context=recent_context,
            seed=f"{state.request.user_id}|{state.request.telegram_message_id}|{state.text}",
        )
        mood = self._stickers.pick_cafe_mod_mood(pick.mood) or (
            pick.mood
            if pick.mood in self._stickers.moods()
            else (
                NUDGE_STICKER_MOOD
                if NUDGE_STICKER_MOOD in self._stickers.moods()
                else "shy"
            )
        )
        file_id = self._stickers.file_id_for(mood)
        return self._result(
            state,
            "nudge",
            (
                OutgoingMessage(
                    text=pick.text,
                    sticker_mood=mood,
                    sticker_file_id=file_id,
                ),
            ),
            sticker_mood=mood,
        )

    async def _recent_nudge_context(self, state: _TurnState) -> str:
        """Light recent-chat snippet for café nudge flavor (no LLM)."""
        try:
            rows = await self._messages.recent_in_thread(
                state.request.chat_id,
                state.request.thread_id or 0,
                limit=8,
            )
        except Exception:
            logger.exception("Failed loading recent context for café nudge")
            return ""
        snippets: list[str] = []
        # Repository returns newest first; keep chronological order for cue matching.
        for row in reversed(rows):
            content = (row.content or "").strip()
            if not content or row.role == "assistant":
                continue
            snippets.append(content)
        return "\n".join(snippets[-6:])

    async def _maybe_flood_alert(self, state: _TurnState) -> TurnResult | None:
        """Many messages at once → Support alert with Block/No (+ delete)."""
        req = state.request
        if req.chat_type not in {"group", "supergroup"}:
            return None
        hit = self._flood.observe(req.chat_id, req.user_id)
        if hit.should_alert and self._reports is not None:
            case = await self._reports.open_flood_case(
                chat_id=req.chat_id,
                thread_id=req.thread_id,
                reported_user_id=req.user_id,
                reported_name=req.display_name or req.username or "",
                reported_message_id=req.telegram_message_id,
                excerpt=state.text,
                message_count=hit.count,
                message_date=req.message_date,
                reported_username=req.username,
                bot_user_id=req.bot_id,
                chat_type=req.chat_type,
            )
            state.staff_case = case
            return self._result(state, "flood_alert", staff_case=case)
        if hit.flooding:
            # Still over the burst threshold — skip the LLM for this line.
            return self._result(state, "silence")
        return None

    async def check_privacy(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("check_privacy")
        if await self._privacy.is_opted_out(state.request.user_id):
            return self._result(state, "silence")
        return None

    async def log_chat(self, state: _TurnState) -> None:
        state.steps.append("log_chat")
        if state.request.rerun:
            return
        stored = await self._messages.add(
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
            user_id=state.request.user_id,
            role="user",
            content=state.text,
            telegram_message_id=state.request.telegram_message_id,
        )
        state.logged_id = stored.id

    async def pending(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("pending")
        request = state.request
        found = None
        if request.reply_to_message_id is not None:
            found = await self._pending.find_open_prompt(
                request.chat_id, request.user_id, request.reply_to_message_id
            )
        if found is None:
            return None
        # Button actions stay open without blocking the next message.
        if found.kind in {
            "confirm_fact",
            "forget_fact",
            "memory_page",
            "settings_action",
            "watch_confirm",
            "task_pause",
            "task_resume",
            "task_cancel",
            "poll_send",
            "poll_fix",
            "poll_cancel",
            REPLY_RETRY_KIND,
        }:
            return None
        await self.admit(state)
        request = state.request
        if found.kind in {"poll_draft", "poll_fix_reply"} and self._polls is not None:
            # A named catalog menu, unnamed character menu, or tarot spread is
            # not a poll correction or a cancel.
            if (
                looks_like_catalog_browse(state.text)
                or looks_like_unnamed_character_menu_ask(state.text)
                or looks_like_tarot_spread(state.text)
            ):
                await self._polls.drop_open(request)
                return None
            return await self._polls.handle_reply(request, found, state.language)
        if found.kind in {"watch_candidate", "watch_schedule"} and self._watch is not None:
            return await self._watch.handle_reply(request, found, state.language)
        if found.kind in {"watch_candidate", "watch_schedule"}:
            return self._result(
                state,
                "pending",
                (OutgoingMessage(text=catalog(state.language).PENDING_WAIT),),
            )
        return self._result(
            state,
            "pending",
            (OutgoingMessage(text=catalog(state.language).PENDING_WAIT),),
        )

    async def gate(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("gate")
        request = state.request
        if request.reply_to_message_id is not None:
            stored = await self._messages.get_bot_message(request.chat_id, request.reply_to_message_id)
            if stored is not None:
                state.replied = RepliedBotMessage.from_stored(stored)
        decision = decide(
            request,
            replied=state.replied,
            replied_to_bot_message=state.replied is not None,
            clock=self._clock,
            presence=self._presence,
        )
        state.gate_reason = decision.reason
        state.name_ping = decision.name_ping
        if not decision.should_reply:
            if await self._poll_followup_opens_gate(state):
                state.gate_reason = "poll"
                return None
            if await self._tarot_follow_up_opens_gate(state):
                state.gate_reason = "tarot"
                return None
            return self._result(state, "silence")
        return None

    async def admit(self, state: _TurnState) -> None:
        """She has decided to reply: start the typing cue and attach media once.

        Runs after the gate (or an open pending prompt), never before, so
        ignored lines and opted-out people get no «друкує…» and no download.
        A reply to a message stored whole (a dealt spread) reads that text, not
        the one card photo on screen, so the replied media stays out.
        """
        if state.admitted:
            return
        state.admitted = True
        reply_media = state.replied is None or state.replied.reads_replied_media
        state.request = await state.admission.open(state.request, reply_media=reply_media)
        state.text = normalize_ingest(state.request) or state.text

    async def cafe_flirt(self, state: _TurnState) -> TurnResult | None:
        """Follow-up group flirt: canned tier pool (compliment, bold, explicit), no model call.

        Named, mentioned, and reply-to-bot flirts stay on the ordinary directed
        path. DMs never enter this pool — private turns keep reason ``private``.
        """
        if state.gate_reason != "flirt":
            return None
        if state.request.chat_type not in {"group", "supergroup"}:
            return None
        state.steps.append("cafe_flirt")
        seed = (
            f"{state.request.user_id}|"
            f"{state.request.telegram_message_id}|"
            f"{state.text}"
        )
        reply = pick_cafe_flirt_reply(
            state.language,
            flirt_tier(state.text),
            seed=seed,
            avoid=self._clock.recent_flirt_replies(state.request.chat_id),
        )
        self._clock.note_flirt_reply(state.request.chat_id, reply)
        state.draft = ReplyDraft(text=reply, language=state.language)
        await self._soften_group_trailing_emoji(state)
        await self.persist(state)
        return self.present(state)

    async def cafe_aside(self, state: _TurnState) -> TurnResult | None:
        """Rare group grammar hint for a line spoken to the room: canned, no model."""
        if state.gate_reason != "grammar":
            return None
        if state.request.chat_type not in {"group", "supergroup"}:
            return None
        fix = obvious_grammar_fix(state.text)
        if fix is None:
            return None
        state.steps.append("cafe_aside")
        state.draft = ReplyDraft(text=pick_grammar_aside(fix), language="uk")
        await self._soften_group_trailing_emoji(state)
        await self.persist(state)
        return self.present(state)

    async def tarot_spread(self, state: _TurnState) -> TurnResult | None:
        """Deal a hash-seeded spread before catalog browse, polls, or models."""
        if self._tarot_spread is None:
            return None
        request = state.request
        has_bytes = bool(request.media_bytes_list or request.media_bytes)
        if wants_media_analysis(state.text, request.media_kind, has_bytes=has_bytes):
            return None
        ask = parse_tarot_spread_ask(state.text) or await self._tarot_spread.follow_up_ask(
            state.text, chat_id=request.chat_id, thread_id=request.thread_id
        )
        if ask is None:
            return None
        view = await self._tarot_spread.open_view(
            request,
            language=state.language,
            ask=ask,
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
        )
        if view is None:
            return None
        messages = (view.message,)
        state.steps.append("tarot_repeat" if view.repeat else "tarot_spread")
        state.intent = "tarot_spread"
        self._clock.mark(state.request.chat_id)
        await self.remember_tarot_spread(state.request, view)
        if state.request.chat_type in {"group", "supergroup"}:
            self._note_presence(state)
        extra: dict[str, object] = {}
        if view.screen is not None:
            extra["screen"] = view.screen
        if view.prompt is not None:
            extra["tarot_prompt"] = view.prompt
        return self._result(state, "reply", messages, **extra)

    async def remember_tarot_spread(self, request: TurnRequest, view: TarotSpreadView) -> None:
        """Keep every dealt card in chat history, so a follow-up can ask about any of them."""
        history = view.history_text or plain_screen_text(view.message.text)
        if not history:
            return
        await self._messages.add(
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            role="assistant",
            content=history,
        )

    async def work_list(self, state: _TurnState) -> TurnResult | None:
        """Named work-list phrases, plans, and progress asks. Slash /todo stays on the command handler."""
        if self._work is None:
            return None
        if not looks_like_work_ask(state.text):
            return None
        request = state.request
        screen = await self._work.handle_phrase(
            state.text,
            WorkContext(
                user_id=request.user_id,
                chat_id=request.chat_id,
                thread_id=request.thread_id,
                chat_type=request.chat_type,
                language=state.language,
                reply_to_user_id=request.reply_to_user_id,
                mentions=request.mentions,
                bot_id=request.bot_id,
            ),
        )
        if screen is None:
            return None
        state.steps.append("work_list")
        self._clock.mark(request.chat_id)
        if screen.text:
            await self._messages.add(
                chat_id=request.chat_id,
                thread_id=request.thread_id,
                user_id=request.user_id,
                role="assistant",
                content=plain_screen_text(screen.text),
            )
        return self._result(
            state,
            "reply",
            (OutgoingMessage(text=screen.text, html=True),),
            screen=screen,
        )

    async def mikai_direct(self, state: _TurnState) -> TurnResult | None:
        """Latest Melvoice releases, team works, and Mikai links skip the reply model."""
        if self._anime is None:
            return None
        text = state.text
        mentions = getattr(self._anime, "mentions_primary_team", None)
        team_only = getattr(self._anime, "is_primary_team_only", None)
        previous_user = await self._previous_user_text(state)
        previous_assistant = await self._last_assistant_text(state)
        follow_up = looks_like_anime_follow_up(text) and self._anime_conversation(
            previous_user, previous_assistant
        )
        topic = f"{previous_user} {text}".strip() if follow_up else text
        team_named_now = callable(mentions) and mentions(text)
        team_named = team_named_now or (follow_up and callable(mentions) and mentions(topic))
        named_team_only = callable(team_only) and team_only(text)
        if looks_like_link_ask(text):
            reply = await self._mikai_link_reply(state)
            if reply:
                return await self._mikai_text_reply(state, reply)
        wants_team_releases = (
            (looks_like_latest_releases_ask(text) and team_named)
            or named_team_only
            or (
                follow_up
                and team_named
                and (
                    looks_like_ukrainian_dub_ask(topic)
                    or looks_like_anime_whats_new_ask(previous_user)
                    or looks_like_latest_releases_ask(previous_user)
                    or looks_like_ukrainian_dub_ask(previous_user)
                )
            )
        )
        if wants_team_releases:
            fetch = getattr(self._anime, "latest_team_releases", None)
            if callable(fetch) or callable(
                getattr(self._melvoice_channel, "latest_post_releases", None)
            ):
                rows = await self._latest_melvoice_rows(limit=8)
                reply = format_latest_releases_reply(rows, state.language)
                return await self._mikai_text_reply(state, reply, html=True)
        if looks_like_ukrainian_dub_ask(text) or (
            follow_up and looks_like_ukrainian_dub_ask(topic)
        ):
            fetch = getattr(self._anime, "latest_ukrainian_releases", None)
            if callable(fetch):
                rows = await fetch(limit=8)
                reply = format_ukrainian_releases_reply(list(rows or []), state.language)
                return await self._mikai_text_reply(state, reply, html=True)
        if looks_like_anime_whats_new_ask(text) or (
            follow_up
            and looks_like_anime_whats_new_ask(previous_user)
            and not looks_like_ukrainian_dub_ask(text)
            and not team_named
        ):
            shows = await self._anime.currently_airing(limit=8)
            releases = await self._news_melvoice_releases()
            reply = format_airing_reply(
                list(shows or []),
                state.language,
                releases=releases,
            )
            return await self._mikai_text_reply(state, reply, html=True)
        if (
            team_named_now
            and not wants_poster_ask(text)
            and not self._mikai_keeps_other_path(text)
            and (looks_like_team_works_ask(text) or not named_team_only)
        ):
            fetch = getattr(self._anime, "team_works_snapshot", None)
            if callable(fetch):
                snapshot = await fetch(self._team_title_query(text))
                if snapshot is not None:
                    reply = format_team_works_reply(snapshot, state.language)
                    return await self._mikai_text_reply(state, reply)
        return None

    async def _news_melvoice_releases(self) -> list[dict]:
        try:
            return await self._latest_melvoice_rows(limit=5)
        except Exception:
            return []

    async def _latest_melvoice_rows(self, *, limit: int) -> list[dict]:
        posted = getattr(self._melvoice_channel, "latest_post_releases", None)
        if callable(posted):
            try:
                rows = await posted(limit=limit)
            except Exception:
                rows = None
            if rows is not None:
                from yuko.integrations.melvoice_channel import supplement_post_releases

                return await supplement_post_releases(list(rows), self._anime)
        fetch = getattr(self._anime, "latest_team_releases", None)
        if not callable(fetch):
            return []
        try:
            rows = await fetch(limit=limit)
        except Exception:
            return []
        return await self._with_melvoice_links(list(rows or []))

    async def _with_melvoice_links(self, rows: list[dict]) -> list[dict]:
        attach = getattr(self._melvoice_channel, "attach", None)
        if not rows or not callable(attach):
            return rows
        try:
            linked = await attach(rows)
        except Exception:
            return rows
        return list(linked or rows)

    async def _mikai_link_reply(self, state: _TurnState) -> str | None:
        previous = await self._last_assistant_text(state)
        urls = mikai_urls_in(state.text) or mikai_urls_in(previous)
        if urls:
            return format_link_reply(urls[0], "", state.language)
        title = (state.text or "").strip()
        title = re.sub(
            r"(?i)\b(?:юко|yuko|дай|скинь|надішли|give|send|me|the|посилання|лінк|link)\b",
            " ",
            title,
        )
        title = re.sub(r"\s+", " ", title).strip(" ?!.,:")
        if title and self._anime is not None and not looks_like_link_ask(title):
            hit = await self._anime.search(title)
            url = str((hit or {}).get("url") or "").strip()
            if url:
                shown = str((hit or {}).get("title") or title)
                if state.language != "en":
                    shown = str((hit or {}).get("title_ukrainian") or shown)
                return format_link_reply(url, shown, state.language)
        if previous and self._anime is not None:
            hit = await self._anime.search(previous.split("\n", 1)[0][:80])
            url = str((hit or {}).get("url") or "").strip()
            if url:
                shown = str((hit or {}).get("title") or "")
                if state.language != "en":
                    shown = str((hit or {}).get("title_ukrainian") or shown)
                return format_link_reply(url, shown, state.language)
        return None

    async def _mikai_text_reply(
        self,
        state: _TurnState,
        text: str,
        *,
        html: bool = False,
    ) -> TurnResult:
        state.steps.append("mikai_direct")
        self._clock.mark(state.request.chat_id)
        self._note_presence(state)
        await self._messages.add(
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
            user_id=state.request.user_id,
            role="assistant",
            content=text,
        )
        return self._result(
            state,
            "reply",
            (OutgoingMessage(text=text, html=html, disable_preview=html),),
        )

    def _anime_conversation(self, previous_user: str, previous_assistant: str) -> bool:
        blob = f"{previous_user}\n{previous_assistant}"
        mentions = getattr(self._anime, "mentions_primary_team", None)
        return bool(
            looks_like_anime_whats_new_ask(blob)
            or looks_like_ukrainian_dub_ask(blob)
            or looks_like_latest_releases_ask(blob)
            or looks_like_team_works_ask(blob)
            or "mikai.me" in blob.casefold()
            or "аніме" in blob.casefold()
            or "anime" in blob.casefold()
            or (callable(mentions) and mentions(blob))
        )

    async def _recent_conversation_language(self, state: _TurnState) -> str | None:
        recent = await self._messages.recent_in_thread(
            state.request.chat_id, state.request.thread_id, limit=12
        )
        own = [
            row.content or ""
            for row in recent
            if row.role == "user" and row.user_id == state.request.user_id
        ]
        found = conversation_language(own)
        if found:
            return found
        chat = [row.content or "" for row in recent if row.role == "user"]
        return conversation_language(chat)

    async def _previous_user_text(self, state: _TurnState) -> str:
        recent = await self._messages.recent_in_thread(
            state.request.chat_id, state.request.thread_id, limit=12
        )
        skipped_current = False
        for row in recent:
            if row.role != "user":
                continue
            content = (row.content or "").strip()
            if not skipped_current and content == (state.text or "").strip():
                skipped_current = True
                continue
            if content:
                return content
        return ""

    def _mikai_keeps_other_path(self, text: str) -> bool:
        lowered = (text or "").casefold()
        return any(
            cue in lowered
            for cue in ("опитуван", "poll", "стеж", "watch", "слідкуй")
        )

    async def catalog_browse(self, state: _TurnState) -> TurnResult | None:
        """Named catalog menu: parse the ask and open the set before recall or models.

        Photo/video analysis still wins when the message carries media. A parsed
        ask with an empty live set stays the honest empty menu copy.
        """
        if self._catalog_browse is None:
            return None
        request = state.request
        has_bytes = bool(request.media_bytes_list or request.media_bytes)
        if wants_media_analysis(state.text, request.media_kind, has_bytes=has_bytes):
            return None
        ask = parse_catalog_browse_ask(state.text)
        if ask is None:
            return None
        state.steps.append("catalog_browse")
        return await self._open_catalog_browse(state, ask)

    async def character_menu(self, state: _TurnState) -> TurnResult | None:
        """Unnamed «меню з персонажами»: ask which roster before recall or models.

        Named catalog sets already opened above. This ask is not the café board,
        not a button-menu poll, and not a new unnamed catalog set.
        """
        request = state.request
        has_bytes = bool(request.media_bytes_list or request.media_bytes)
        if wants_media_analysis(state.text, request.media_kind, has_bytes=has_bytes):
            return None
        if not looks_like_unnamed_character_menu_ask(state.text):
            return None
        state.steps.append("character_menu")
        text = catalog(state.language).CHARACTER_MENU_ASK_ROSTER
        self._clock.mark(request.chat_id)
        await self._messages.add(
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            role="assistant",
            content=text,
        )
        if request.chat_type in {"group", "supergroup"}:
            self._note_presence(state)
        return self._result(
            state,
            "reply",
            (OutgoingMessage(text=text),),
        )

    async def recall(self, state: _TurnState) -> None:
        state.steps.append("recall")
        query_embedding = await self._embed_one(state.text)
        loaded = await self._recall.load(
            state.request,
            query_embedding=query_embedding,
            replied=state.replied,
        )
        state.recalled_block = loaded.prompt_block

    async def classify_vibe(self, state: _TurnState) -> None:
        state.steps.append("classify_vibe")
        deps = self._deps(state)
        try:
            state.vibe = await timed(
                self._metrics,
                MetricName.LLM_VIBE,
                self._vibe.classify(text=state.text, context=state.recalled_block, deps=deps),
            )
        except Exception as exc:
            logger.warning("Vibe classification failed for chat %s", state.request.chat_id)
            state.vibe = "chill"
            if self._ops is not None:
                await self._ops.publish(await self._ops.note_openai_error(exc))

    async def route_intent(self, state: _TurnState) -> TurnResult | None:
        state.steps.append("route_intent")
        request = state.request
        has_bytes = bool(request.media_bytes_list or request.media_bytes)
        if wants_media_analysis(state.text, request.media_kind, has_bytes=has_bytes):
            if request.media_kind in {"video", "animation"}:
                state.intent = "video"
            else:
                state.intent = "vision"
            return None
        deps = self._deps(state)
        self._intent_ambiguous = False
        try:
            classified: IntentResult = await timed(
                self._metrics,
                MetricName.LLM_INTENT,
                self._intent.classify(text=state.text, context=state.recalled_block, deps=deps),
            )
            state.intent = classified.intent
            state.query = classified.query
            self._intent_ambiguous = bool(classified.ambiguous)
        except Exception as exc:
            logger.warning("Intent classification failed for chat %s", request.chat_id)
            state.intent = "none"
            state.query = None
            if self._ops is not None:
                await self._ops.publish(await self._ops.note_openai_error(exc))
        # A classified vision turn with no picture on this message is ordinary chat.
        # Nearby media is attached in admission before this step when the ask named it.
        if state.intent in {"vision", "video"} and not has_bytes and not request.media_kind:
            state.intent = "none"
            state.query = None
        steam_news = await self._maybe_steam_news_menu(state)
        if steam_news is not None:
            return steam_news
        poll = await self._maybe_poll_turn(state)
        if poll is not None:
            return poll
        self._apply_primary_team_route(state)
        await self._apply_web_search_route(state)
        await self._apply_verify_route(state)
        self._keep_franchise_off_steam(state)
        if state.intent == "none" and self._catalogs and self._looks_like_game_search(state.text):
            state.intent = "game_search"
            state.query = (
                extract_catalog_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS)
                or state.query
            )
        if (
            state.intent in {"none", "web_search", "game_search"}
            and self._steam is not None
            and looks_like_steam_ask(state.text)
            and not (self._catalogs and self._catalogs.matching(state.text))
        ):
            state.intent = "steam_search"
            state.query = extract_steam_query(state.text) or state.query
        # Poster/photo asks must use anime lookup media, not web shopping links.
        await self._prefer_anime_for_poster_ask(state)
        await self._reuse_recent_art_subject(state)
        # Ambiguous / “tell me about X”: franchise → Steam → anime → web.
        if self._should_entity_lookup(state):
            state.intent = "entity_lookup"
            state.query = (
                state.query
                or extract_entity_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS)
            )
        # Re-assert after entity_lookup: visual asks still prefer anime posters.
        await self._prefer_anime_for_poster_ask(state)
        await self._reuse_recent_art_subject(state)
        if state.intent == "watch_create":
            self._clock.mark(request.chat_id)
            if self._watch is not None:
                return await self._watch.start(
                    request,
                    query=state.query,
                    ambiguous=self._intent_ambiguous,
                    language=state.language,
                )
            return self._result(
                state,
                "reply",
                (OutgoingMessage(text=catalog(state.language).WATCH_LATER),),
            )
        return None

    def _apply_primary_team_route(self, state: _TurnState) -> None:
        """A question about the primary dub team stays on the Mikai team card."""
        if self._anime is None or looks_like_explicit_web_search(state.text):
            return
        mentions = getattr(self._anime, "mentions_primary_team", None)
        if not callable(mentions) or not mentions(state.text):
            return
        if state.intent in {
            "watch_create",
            "poll_create",
            "vision",
            "video",
            "steam_search",
            "steam_news",
            "game_search",
            "stock",
        }:
            return
        if wants_poster_ask(state.text):
            return
        query = (state.query or "").strip()
        if state.intent == "anime_search" and query and not mentions(query):
            return
        state.intent = "anime_team"

    async def _apply_web_search_route(self, state: _TurnState) -> None:
        """Force a real web search for «погугли» / current-info asks.

        The classifier can return ``web_search`` with an empty query, or
        ``none`` for a bare follow-up. Either case used to skip DuckDuckGo
        while the reply model could still claim it had searched.
        """
        search_ask = looks_like_search_ask(state.text)
        current_info = looks_like_current_info_ask(state.text)
        weak_fallback = state.intent == "none" and any(
            word in state.text.lower() for word in WEB_FALLBACK
        )
        classified_web = state.intent == "web_search"
        # A bare «чого так» is a brief take, not a research dump.
        # Ordinary group chat is also brief, but a news or awards ask still searches.
        title_find = looks_like_anime_title_find(state.text)
        if (
            _REPLY_LENGTH.is_short_reaction(state.text)
            and not search_ask
            and not title_find
        ):
            if state.intent == "web_search":
                state.intent = "none"
                state.query = None
            return
        # Polls, watch tasks, Steam news, stock, and airing keep their path
        # unless the person explicitly asked to google / search the web.
        if keeps_dedicated_find_intent(state.intent) and not looks_like_explicit_web_search(
            state.text
        ):
            return
        # A title find stays on the catalog only when the classifier already
        # named a title. Leftover request words are not a catalog query.
        # «погугли» and a general «знайди інформацію про каву» stay on search.
        # Steam still wins later when the same line names Steam or a game.
        classified_title = (state.query or "").strip()
        if (
            title_find
            and not looks_like_steam_ask(state.text)
            and self._anime is not None
            and state.intent == "anime_search"
            and classified_title
        ):
            state.query = classified_title
            return
        if not (
            search_ask
            or classified_web
            or weak_fallback
            or title_find
            or (state.intent == "none" and current_info)
        ):
            return
        # Keep a dedicated watch flow unless the user explicitly asked to search now.
        if state.intent == "watch_create" and not search_ask:
            return
        state.intent = "web_search"
        resolved = await self._resolve_web_query(state)
        state.query = resolved or None

    async def _apply_verify_route(self, state: _TurnState) -> None:
        """A lore/canon check uses the recent topic on the web, never Steam.

        The classifier may treat «Ну перевіряй» as a Genshin or Steam follow-up.
        """
        if not looks_like_verify_ask(
            state.text, reply_text=state.request.reply_text
        ):
            return
        if looks_like_steam_ask(state.text):
            return
        if state.intent == "watch_create":
            return
        state.intent = "web_search"
        topic = await self._resolve_verify_topic(state)
        state.query = topic or None

    async def _resolve_verify_topic(self, state: _TurnState) -> str:
        try:
            rows = await self._messages.recent_in_thread(
                state.request.chat_id, state.request.thread_id, limit=12
            )
        except Exception:
            logger.warning("Failed loading recent lines for lore check")
            rows = []
        user_lines = [row.content for row in rows if row.role == "user"]
        return topic_for_verify_ask(
            user_lines,
            current_text=state.text,
            reply_text=state.request.reply_text,
            classified_query=state.query,
        )

    def _keep_franchise_off_steam(self, state: _TurnState) -> None:
        """Genshin / Star Rail / 40k titles are not Steam store lookups."""
        if state.intent != "steam_search" or self._catalogs is None:
            return
        if looks_like_steam_ask(state.text):
            return
        hint = " ".join(
            part
            for part in (state.text, state.query or "", state.request.reply_text or "")
            if part
        )
        if not (self._catalogs.matching(hint) or self._catalogs.matching(state.query or "")):
            return
        state.intent = "game_search"

    async def _resolve_web_query(self, state: _TurnState) -> str:
        for candidate in (state.text, state.query):
            topic = contentful_search_query(candidate)
            if topic:
                return topic
        try:
            rows = await self._messages.recent_in_thread(
                state.request.chat_id, state.request.thread_id, limit=12
            )
        except Exception:
            logger.warning("Failed loading recent lines for web search query")
            rows = []
        user_lines = [row.content for row in rows if row.role == "user"]
        return topic_from_recent_user_lines(user_lines, current_text=state.text)

    async def _prefetch_web(self, state: _TurnState) -> None:
        query = (state.query or "").strip() or contentful_search_query(state.text)
        if not query:
            state.tool_context = WEB_SEARCH_EMPTY_QUERY
            return
        if self._web is None:
            state.tool_context = WEB_SEARCH_UNAVAILABLE
            return
        try:
            block = await self._web.context(query)
        except Exception:
            logger.warning("Web search failed for chat %s", state.request.chat_id)
            state.tool_context = WEB_SEARCH_UNAVAILABLE
            return
        state.query = query
        body = (block or "").strip() or "[Web search found no clear results]"
        state.tool_context = f"{body}\n{WEB_GROUNDING_NOTE}"

    async def _fallback_anime_miss_to_web(self, state: _TurnState) -> None:
        """A catalog miss still searches the web instead of skipping both."""
        state.intent = "web_search"
        resolved = await self._resolve_web_query(state)
        if resolved:
            state.query = resolved
        await self._prefetch_web(state)

    async def run_tools(self, state: _TurnState) -> None:
        state.steps.append("run_tools")
        today = datetime.now().strftime("%B %Y")
        try:
            if state.intent == "anime_airing" and self._anime is not None:
                shows = await timed(
                    self._metrics, MetricName.TOOL_ANIME, self._anime.currently_airing(limit=8)
                )
                if shows:
                    state.airing_shows = list(shows)
                    source = str(shows[0].get("source") or "anime API")
                    lines = [f"[Live currently-airing anime from {source}, {today}:]"]
                    for show in shows:
                        score = show.get("score")
                        score_bit = (
                            f" — {score}"
                            if score not in (None, "", "N/A")
                            else ""
                        )
                        lines.append(f"• {show.get('title')}{score_bit} | {show.get('synopsis')}")
                    state.tool_context = "\n".join(lines)
                    state.anime_context = state.tool_context
                    if self._picker is not None:
                        state.picker_screen = await self._picker.airing_screen(
                            shows,
                            language=state.language,
                            chat_id=state.request.chat_id,
                            thread_id=state.request.thread_id,
                        )
            elif state.intent == "anime_team" and self._anime is not None:
                fetch = getattr(self._anime, "primary_team_context", None)
                block = None
                if callable(fetch):
                    block = await timed(
                        self._metrics,
                        MetricName.TOOL_ANIME,
                        fetch(state.query),
                    )
                if block:
                    state.tool_context = block
                    state.anime_context = block
                else:
                    await timed(
                        self._metrics,
                        MetricName.TOOL_WEB,
                        self._fallback_anime_miss_to_web(state),
                    )
            elif state.intent == "anime_search" and state.query and self._anime is not None:
                anime = await timed(
                    self._metrics, MetricName.TOOL_ANIME, self._anime.search(state.query)
                )
                if anime:
                    state.anime_hit = anime
                    source = str(anime.get("source") or "anime API")
                    has_poster = bool(anime.get("image_url"))
                    poster_note = (
                        "Official poster image is available. "
                        "Set anime_image to this exact title so Telegram attaches the photo. "
                        "Do not substitute Pinterest, Etsy, or shopping links for the poster; "
                        "links are optional extras only."
                        if has_poster
                        else "No poster URL in live data; say so honestly if asked for a photo."
                    )
                    state.tool_context = (
                        f"[Live anime data from {source}, {today}:]\n"
                        f"Title: {anime.get('title')}\n"
                        f"Score: {anime.get('score')} | Status: {localize_status(anime.get('status'), state.language)}\n"
                        f"Synopsis: {anime.get('synopsis')}\n"
                        f"URL: {anime.get('url')}\n"
                        f"{format_anime_evidence(anime, language=state.language)}\n"
                        f"{poster_note}"
                    )
                    state.anime_context = state.tool_context
                else:
                    await timed(
                        self._metrics,
                        MetricName.TOOL_WEB,
                        self._fallback_anime_miss_to_web(state),
                    )
            elif (
                state.intent == "steam_news"
                and self._steam_news_tool is not None
                and reply_may_fetch_steam_news(state.text)
            ):
                query = (state.query or "").strip() or None
                feed = await timed(
                    self._metrics,
                    MetricName.TOOL_STEAM_NEWS,
                    self._steam_news_tool.call(query, language=state.language),
                )
                await self._note_steam_news(state, feed)
                state.tool_context = format_steam_news_context(feed, language=state.language)
            elif (
                state.intent == "stock"
                and self._stock_tool is not None
                and reply_may_fetch_stock(state.text)
            ):
                snapshot = await timed(
                    self._metrics,
                    MetricName.TOOL_STOCK,
                    self._stock_tool.call(query=state.query),
                )
                state.tool_context = format_stock_context(snapshot, language=state.language)
            elif state.intent == "steam_search" and self._steam is not None:
                await timed(
                    self._metrics, MetricName.TOOL_STEAM, self._prefetch_steam(state, today=today)
                )
            elif state.intent == "game_search":
                franchise_hint = " ".join(
                    part
                    for part in (state.text, state.query or "", state.request.reply_text or "")
                    if part
                )
                franchise_ask = bool(
                    self._catalogs
                    and (
                        self._catalogs.matching(state.text)
                        or self._catalogs.matching(state.query or "")
                        or self._catalogs.matching(franchise_hint)
                    )
                )
                if franchise_ask:
                    await timed(
                        self._metrics,
                        MetricName.TOOL_FRANCHISE,
                        self._prefetch_franchise(state, today=today),
                    )
                    if (
                        state.franchise_hit is None
                        and self._steam is not None
                        and looks_like_steam_ask(state.text)
                    ):
                        await timed(
                            self._metrics,
                            MetricName.TOOL_STEAM,
                            self._prefetch_steam(state, today=today),
                        )
                elif self._steam is not None:
                    await timed(
                        self._metrics,
                        MetricName.TOOL_STEAM,
                        self._prefetch_steam(state, today=today),
                    )
                elif self._catalogs:
                    await timed(
                        self._metrics,
                        MetricName.TOOL_FRANCHISE,
                        self._prefetch_franchise(state, today=today),
                    )
            elif state.intent == "entity_lookup":
                await timed(
                    self._metrics,
                    MetricName.TOOL_ENTITY_LOOKUP,
                    self._prefetch_entity_lookup(state, today=today),
                )
            elif state.intent in {"vision", "video"} and self._catalogs:
                await timed(
                    self._metrics,
                    MetricName.TOOL_FRANCHISE,
                    self._prefetch_franchise_for_vision(state, today=today),
                )
            elif state.intent == "web_search":
                await timed(self._metrics, MetricName.TOOL_WEB, self._prefetch_web(state))
        except Exception:
            logger.warning("Tool prefetch failed for chat %s", state.request.chat_id)

    async def respond(self, state: _TurnState) -> None:
        state.steps.append("respond")
        previous_reply = await self._last_assistant_text(state)
        reply_length = self._reply_length(state)
        system = await self._persona.build(
            chat_type=state.request.chat_type,
            language=state.language,
            vibe=state.vibe,
            context=state.recalled_block,
            name_ping=state.name_ping and " ".join(state.text.lower().split()) in NAME_ONLY,
            previous_reply=previous_reply,
            reply_length=reply_length,
            steam_news=reply_may_fetch_steam_news(state.text),
            stock=reply_may_fetch_stock(state.text),
        )
        state.dealt_spread = await self._replied_spread(state)
        spread_cue = (
            self._tarot_cover.instruction(state.dealt_spread) if state.dealt_spread else ""
        )
        parts = [state.recalled_block, state.tool_context, state.text, spread_cue]
        user_text = "\n\n".join(part for part in parts if part)
        images: tuple[bytes, ...] = ()
        if state.request.media_bytes_list:
            images = state.request.media_bytes_list
        elif state.request.media_bytes:
            images = (state.request.media_bytes,)
        if state.intent in {"vision", "video"}:
            if not images:
                user_text += "\n\n[Media could not be prepared. Answer from the caption and say the picture was unavailable.]"
            elif state.intent == "vision":
                user_text += "\n\n[User asked about an image. Analyze the image when bytes are present.]"
            else:
                user_text += "\n\n[User asked about a short video. Analyze the frames when bytes are present.]"
        elif images:
            # Mention/reply attached media even when the classifier picked another intent.
            user_text += "\n\n[User shared media with this message. Consider the image(s) when answering.]"
        elif state.request.media_kind in {"photo", "video", "animation"}:
            user_text += (
                "\n\n[Media could not be prepared. Answer from the caption and say the "
                "picture was unavailable.]"
            )
        else:
            user_text += (
                "\n\n[No image is attached to this turn. Do not describe or invent what a "
                "photo or video shows, and do not say a picture failed to load. If they "
                "asked what is in a picture you cannot see, say you cannot see it. If they "
                "only asked whether you are in a picture, answer as ordinary chat about yourself.]"
            )
        state.reply_prompt = _ReplyPrompt(
            system=system,
            user_text=user_text,
            images=images,
            image_mime=state.request.media_mime or "image/jpeg",
        )
        state.draft = await self._generate_reply(state, state.reply_prompt)

    async def _generate_reply(self, state: _TurnState, prompt: _ReplyPrompt) -> ReplyDraft:
        """One reply model call; a failure becomes the fallback line."""
        try:
            draft = await timed(
                self._metrics,
                MetricName.LLM_REPLY,
                self._reply.generate(
                    system=prompt.system,
                    user_text=prompt.user_text,
                    deps=self._deps(state),
                    images=prompt.images,
                    image_mime=prompt.image_mime,
                ),
            )
        except Exception as exc:
            logger.warning("Reply model failed for chat %s", state.request.chat_id)
            if self._ops is not None:
                await self._ops.publish(await self._ops.note_openai_error(exc))
            state.reply_failed = True
            return ReplyDraft(text=catalog(state.language).FALLBACK, language=state.language)
        state.reply_failed = False
        self._keep_reply_tool_evidence(state)
        return draft

    async def _settle_failed_reply(self, state: _TurnState) -> None:
        """After a model error: silence an unnamed group keyword turn, else offer «Ще раз»."""
        draft = state.draft
        fallback = catalog(state.language).FALLBACK
        if draft is None or draft.text != fallback:
            state.reply_failed = False
            return
        if not state.reply_failed:
            return
        group = state.request.chat_type in {"group", "supergroup"}
        if group and state.gate_reason == "keyword":
            state.steps.append("keyword_fallback_silence")
            state.draft = ReplyDraft(text="", language=state.language)
            return
        try:
            action = await self._pending.add(
                kind=REPLY_RETRY_KIND,
                chat_id=state.request.chat_id,
                owner_user_id=state.request.user_id,
                thread_id=state.request.thread_id,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                payload={
                    "language": state.language,
                    "request": turn_request_payload(state.request),
                },
            )
        except Exception:
            logger.exception("Could not store a reply retry for chat %s", state.request.chat_id)
            return
        state.steps.append("reply_retry")
        state.retry_screen = Screen(
            text=fallback,
            html=False,
            rows=(
                (
                    Button(
                        text=catalog(state.language).RETRY_TURN,
                        callback_data=callback_data(action.id, REPLY_RETRY_VERB),
                    ),
                ),
            ),
        )

    async def _replied_spread(self, state: _TurnState) -> DealtSpread | None:
        """The dealt spread this message replies to, if it replies to one."""
        message_id = state.request.reply_to_message_id
        if state.replied is None or not state.replied.whole or message_id is None:
            return None
        return await self._tarot_spread.spread_for_message(state.request.chat_id, message_id)

    async def _cover_dealt_spread(self, state: _TurnState) -> None:
        """A reply about a dealt spread names every dealt card, or the template recap goes out.

        One retry names the cards the first reply left out. The recap never re-deals:
        it reads the stored deal.
        """
        spread, prompt, draft = state.dealt_spread, state.reply_prompt, state.draft
        if spread is None or prompt is None or draft is None:
            return
        coverage = self._tarot_cover.coverage(draft.text, spread)
        if coverage.complete:
            return
        state.steps.append("tarot_cover_retry")
        retry = replace(
            prompt,
            user_text=f"{prompt.user_text}\n\n{self._tarot_cover.retry_note(spread, coverage)}",
        )
        retried = await self._generate_reply(state, retry)
        retried = replace(
            retried,
            text=_NEWS_CLAIM.fit(retried.text, evidence=state.tool_context, language=state.language),
        )
        if self._tarot_cover.coverage(retried.text, spread).complete:
            state.draft = retried
            return
        logger.info("Tarot follow-up still dropped a card in chat %s; sent the recap", state.request.chat_id)
        state.steps.append("tarot_recap")
        state.draft = ReplyDraft(text=self._tarot_cover.recap(spread), language=spread.language)

    async def _refuse_forecast_odds(self, state: _TurnState) -> None:
        """Invented odds on a war, or odds read from a spread, never go out.

        The reply becomes a short refusal plus the latest spread's own reading
        (its mood, read from the stored deal), or a hint to ask for one.
        """
        draft = state.draft
        if draft is None or not gives_percentages(draft.text):
            return
        spread = state.dealt_spread or await self._tarot_spread.latest_spread(
            state.request.chat_id, state.request.thread_id
        )
        if not _FORECAST_ODDS.blocks(ask=state.text, reply=draft.text, tarot_context=spread is not None):
            return
        state.steps.append("forecast_odds_refused")
        strings = catalog(state.language)
        mood = self._tarot_cover.recap(spread) if spread is not None else strings.FORECAST_ODDS_DEAL_HINT
        state.draft = ReplyDraft(
            text=f"{strings.FORECAST_ODDS_REFUSAL}\n{mood}", language=state.language
        )

    def _already_said_draft(self, state: _TurnState, draft: ReplyDraft) -> ReplyDraft:
        return ReplyDraft(
            text=_ALREADY_SAID.get(state.language, _ALREADY_SAID["uk"]),
            sticker=draft.sticker,
            remember=(),
            anime_image=None,
            language=state.language,
        )

    async def _last_assistant_text(self, state: _TurnState) -> str:
        recent = await self._messages.recent_in_thread(
            state.request.chat_id, state.request.thread_id, limit=12
        )
        last_assistant = next((row for row in recent if row.role == "assistant"), None)
        last_text = (last_assistant.content or "").strip() if last_assistant else ""
        if not last_text and state.replied is not None:
            last_text = state.replied.snippet.strip()
        return last_text

    async def _soften_group_trailing_emoji(self, state: _TurnState) -> None:
        """Group replies may omit a closer emoji; they must not reuse the last one."""
        if state.request.chat_type not in {"group", "supergroup"}:
            return
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        previous = await self._last_assistant_text(state)
        softened = omit_repeated_trailing_emoji(draft.text, previous)
        if softened == draft.text:
            return
        state.steps.append("emoji_style")
        state.draft = replace(draft, text=softened)

    async def _collapse_duplicate_reply(self, state: _TurnState) -> None:
        """Avoid re-sending the same memory answer on 'так подивися' follow-ups."""
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        last_text = await self._last_assistant_text(state)
        if not last_text:
            return
        # Live TEST: the model paraphrases ARIA on «так подивися», so a 0.82
        # near-duplicate check misses. A look-again after a prior answer is enough.
        # Collapse even when the draft still has remember candidates, so a
        # follow-up cannot restate a fact that is still waiting for Save / Skip.
        if looks_like_look_again(state.text):
            state.steps.append("dedupe_reply")
            state.draft = self._already_said_draft(state, draft)
            return
        if not replies_are_near_duplicates(draft.text, last_text):
            return
        # A new remember candidate must still reach persist, even if the
        # model reply matches the previous hold line.
        if draft.remember:
            return
        # Always collapse near-duplicates; short nudges are the live TEST case.
        if looks_like_repeat_nudge(state.text) or replies_are_near_duplicates(
            draft.text, last_text, threshold=0.9
        ):
            state.steps.append("dedupe_reply")
            state.draft = self._already_said_draft(state, draft)

    def _keep_reply_tool_evidence(self, state: _TurnState) -> None:
        """Copy reply-tool Steam headlines into this turn's live evidence."""
        extra = "\n\n".join(part.strip() for part in state.reply_tool_evidence if part.strip())
        if not extra:
            return
        if extra in (state.tool_context or ""):
            return
        state.tool_context = "\n\n".join(
            part for part in (state.tool_context, extra) if part
        )

    def _ground_news_claim(self, state: _TurnState) -> None:
        """Do not send a news, vote, or award claim that live results did not support."""
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        fitted = _NEWS_CLAIM.fit(
            draft.text,
            evidence=state.tool_context,
            language=state.language,
        )
        if fitted == draft.text:
            return
        state.steps.append("news_claim")
        state.draft = replace(draft, text=fitted)

    def _reply_length(self, state: _TurnState) -> ReplyLength:
        return _REPLY_LENGTH.classify(
            state.text,
            chat_type=state.request.chat_type,
            about_whole_message=state.replied is not None and state.replied.whole,
        )

    def _fit_reply_length(self, state: _TurnState) -> None:
        """Short questions and ordinary group chat stay short even if the model lectures."""
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        length = self._reply_length(state)
        fitted = _REPLY_LENGTH.fit(draft.text, ask=state.text, length=length)
        if fitted == draft.text:
            return
        state.steps.append("reply_length")
        state.draft = replace(draft, text=fitted)

    def _team_title_query(self, text: str) -> str | None:
        cleaned = text or ""
        strip_team = getattr(self._anime, "catalog_query", None)
        mentions = getattr(self._anime, "mentions_primary_team", None)
        if callable(strip_team):
            stripped = strip_team(cleaned)
            if (
                callable(mentions)
                and mentions(cleaned)
                and mentions(stripped)
                and stripped.casefold() == cleaned.casefold()
            ):
                cleaned = ""
            else:
                cleaned = stripped
        cleaned = re.sub(
            r"(?i)\b(?:юко|yuko|що|яке|які|зараз|нині|скільки|серій|серії|"
            r"озвучив|озвучила|озвучує|озвучують|серія|прогрес|роботи|тайтли|"
            r"what|which|now|dubbed|episodes?|works?)\b",
            " ",
            cleaned,
        )
        cleaned = re.sub(r"(?i)^\s*у\s+", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
        if not cleaned or len(cleaned) < 3:
            return None
        return cleaned

    def _ground_mikai_reply(self, state: _TurnState) -> None:
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        if "dedupe_reply" in state.steps:
            return
        hit = state.anime_hit if isinstance(state.anime_hit, dict) else None
        if not hit or str(hit.get("source") or "") != "mikai":
            return
        fitted = self._lead_with_ukrainian_title(state, draft.text)
        fitted = self._keep_mikai_url(state, fitted)
        if fitted != draft.text:
            state.draft = replace(draft, text=fitted)

    def _lead_with_ukrainian_title(self, state: _TurnState, text: str) -> str:
        if state.language == "en" or not isinstance(state.anime_hit, dict):
            return text
        ukrainian = str(
            state.anime_hit.get("title_ukrainian") or state.anime_hit.get("title") or ""
        ).strip()
        english = str(state.anime_hit.get("title_english") or "").strip()
        body = (text or "").strip()
        if not ukrainian or not body or ukrainian in body[: max(len(ukrainian) + 8, 40)]:
            return text
        if english and body.casefold().startswith(english.casefold()):
            return ukrainian + body[len(english) :]
        return f"{ukrainian}. {body}"

    def _keep_mikai_url(self, state: _TurnState, text: str) -> str:
        hit = state.anime_hit if isinstance(state.anime_hit, dict) else None
        url = str((hit or {}).get("url") or "").strip()
        body = text or ""
        if url.startswith("https://mikai.me/") and url not in body:
            return f"{body.rstrip()}\n{url}"
        return text

    def _poster_url_for(self, state: _TurnState) -> str | None:
        draft = state.draft or ReplyDraft(text="")
        poster_title = resolve_poster_title(
            state.text,
            anime_image=draft.anime_image,
            anime_context=state.anime_context,
            anime_hit=state.anime_hit,
        )
        poster_url = (
            poster_image_from_hit(poster_title, state.anime_hit, state.airing_shows)
            if poster_title
            else None
        )
        if not poster_url:
            _title, franchise_url = resolve_franchise_poster(
                state.text, state.franchise_hit
            )
            poster_url = franchise_url
        if not poster_url:
            _title, steam_url = resolve_steam_poster(state.steam_hit)
            poster_url = steam_url
        if looks_like_look_again(state.text) or draft.text in _ALREADY_SAID.values():
            return None
        return poster_url

    def _honest_art_reply(self, state: _TurnState) -> None:
        """Keep a text-only art claim or cannot-attach line off the chat."""
        draft = state.draft
        if draft is None or not (draft.text or "").strip():
            return
        attached = bool(self._poster_url_for(state))
        if attached:
            if not claims_cannot_attach_art(draft.text):
                return
            cleaned = honest_art_reply_text(
                draft.text,
                unavailable="",
                drop_claims=False,
            )
            if not (cleaned or "").strip():
                cleaned = self._attached_art_fallback(state)
        else:
            art_turn = (
                wants_art_attach(state.text)
                or claims_official_art(draft.text)
                or claims_cannot_attach_art(draft.text)
            )
            if not art_turn:
                return
            if not claims_official_art(draft.text) and not claims_cannot_attach_art(draft.text):
                return
            cleaned = honest_art_reply_text(
                draft.text,
                unavailable=catalog(state.language).POSTER_UNAVAILABLE,
            )
        if cleaned != draft.text:
            state.steps.append("honest_art")
            state.draft = replace(draft, text=cleaned)

    def _attached_art_fallback(self, state: _TurnState) -> str:
        """Keep a short confirmation when cannot-attach copy was the whole reply."""
        title, _url = resolve_franchise_poster(state.text, state.franchise_hit)
        caption = ""
        if title:
            source = getattr(state.franchise_hit, "franchise_id", None)
            caption = default_cafe_display_names().caption_name(
                title,
                language=state.language,
                source=str(source) if source else None,
            )
        if state.language == "en":
            return f"Here is {caption}." if caption else "Here."
        return f"Ось {caption}." if caption else "Ось."

    async def persist(self, state: _TurnState) -> None:
        state.steps.append("persist")
        draft = state.draft or ReplyDraft(text="")
        if state.logged_id is not None:
            embedding = await self._embed_one(state.text)
            if embedding is not None:
                await self._messages.set_embedding(state.logged_id, embedding)
        if draft.text and claims_poll_sent(draft.text) and (
            looks_like_poll_ask(state.text) or looks_like_poll_option_add(state.text)
        ):
            # The reply model cannot send a Telegram poll. Keep that claim off the chat.
            draft = ReplyDraft(
                text=catalog(state.language).POLL_NEED_OPTIONS,
                language=state.language,
            )
            state.draft = draft
        fallback = catalog(state.language).FALLBACK
        if draft.remember:
            prompts = await self._memory.apply(
                user_id=state.request.user_id,
                chat_id=state.request.chat_id,
                thread_id=state.request.thread_id,
                candidates=draft.remember,
                deps=self._deps(state),
                language=state.language,
            )
            state.confirmations = tuple(prompts)
            draft = self._hide_pending_memory_reply(state, draft)
        if draft.text and draft.text != fallback:
            embedding = await self._embed_one(draft.text)
            await self._messages.add(
                chat_id=state.request.chat_id,
                thread_id=state.request.thread_id,
                user_id=state.request.user_id,
                role="assistant",
                content=draft.text,
                embedding=embedding,
            )
        self._clock.mark(state.request.chat_id)
        if (
            draft.text
            and state.request.chat_type in {"group", "supergroup"}
            and (
                state.gate_reason == "flirt"
                or looks_like_addressed_flirt(state.text)
            )
        ):
            self._clock.mark_group_flirt(state.request.chat_id, state.text)
        if (
            draft.text
            and draft.text != fallback
            and state.request.chat_type in {"group", "supergroup"}
        ):
            self._note_presence(state)

    def _pending_memory_hold(self, state: _TurnState) -> str | None:
        return _PENDING_MEMORY.public_hold(
            pending=bool(state.confirmations),
            chat_type=state.request.chat_type,
            hold=catalog(state.language).MEMORY_PENDING_GROUP_REPLY,
        )

    def _hide_pending_memory_reply(self, state: _TurnState, draft: ReplyDraft) -> ReplyDraft:
        """Store the group hold line so history matches the public reply."""
        hold = self._pending_memory_hold(state)
        if hold is None:
            return draft
        rewritten = replace(draft, text=hold, sticker=None, anime_image=None)
        if rewritten != draft:
            state.steps.append("pending_memory")
        state.draft = rewritten
        return rewritten

    def _note_presence(self, state: _TurnState) -> None:
        """Open or spend her presence window with the person she just answered."""
        request = state.request
        key = (request.chat_id, request.thread_id, request.user_id)
        if state.gate_reason == "grammar":
            self._clock.mark_grammar_hint(request.chat_id, request.user_id)
        elif state.gate_reason in {"follow_up", "flirt"}:
            self._presence.note_follow_up(*key)
        else:
            self._presence.open(*key)

    def present(self, state: _TurnState) -> TurnResult:
        state.steps.append("present")
        hold = self._pending_memory_hold(state)
        if hold is not None:
            return self._result(
                state,
                "reply",
                (OutgoingMessage(text=hold),),
                screen=None,
            )
        draft = state.draft or ReplyDraft(text="")
        if not draft.text and not draft.sticker:
            return self._result(state, "silence")
        mood = draft.sticker if draft.sticker in self._stickers.moods() else None
        poster_title: str | None = None
        poster_url: str | None = None
        poster_caption: str | None = None
        poster_source: str | None = None
        poster_title = resolve_poster_title(
            state.text,
            anime_image=draft.anime_image,
            anime_context=state.anime_context,
            anime_hit=state.anime_hit,
        )
        poster_url = (
            poster_image_from_hit(poster_title, state.anime_hit, state.airing_shows)
            if poster_title
            else None
        )
        # Franchise catalog media (Genshin) — same Telegram send_photo path.
        if not poster_url:
            franchise_title, franchise_url = resolve_franchise_poster(
                state.text, state.franchise_hit
            )
            if franchise_url:
                poster_title = franchise_title
                poster_url = franchise_url
                franchise_id = getattr(state.franchise_hit, "franchise_id", None)
                poster_source = str(franchise_id) if franchise_id else None
        if not poster_url:
            steam_title, steam_url = resolve_steam_poster(state.steam_hit)
            if steam_url:
                poster_title = steam_title
                poster_url = steam_url
                poster_source = "steam"
        poster_credit: str | None = None
        if poster_title:
            poster_caption = default_cafe_display_names().caption_name(
                poster_title,
                language=state.language,
                source=poster_source,
            )
        hit = state.anime_hit if isinstance(state.anime_hit, dict) else None
        if (
            hit
            and str(hit.get("source") or "") == "mikai"
            and poster_url
            and poster_url == hit.get("image_url")
        ):
            ukrainian = str(hit.get("title_ukrainian") or hit.get("title") or "").strip()
            if state.language != "en" and ukrainian:
                poster_caption = ukrainian
            credit = localize_poster_credit(
                str(hit.get("poster_credit") or "").strip(),
                state.language,
            )
            if credit:
                poster_credit = credit
        if looks_like_look_again(state.text) or draft.text in _ALREADY_SAID.values():
            poster_title = None
            poster_url = None
            poster_caption = None
            poster_credit = None
        reply_text = (state.draft or draft).text
        kind = "fallback" if reply_text == catalog(state.language).FALLBACK else "reply"
        formatted = looks_like_release_list_html(reply_text)
        return self._result(
            state,
            kind,
            (
                OutgoingMessage(
                    text=reply_text,
                    sticker_mood=mood,
                    html=formatted,
                    disable_preview=formatted,
                ),
            ),
            sticker_mood=mood,
            poster_title=poster_title,
            poster_url=poster_url,
            poster_caption=poster_caption,
            poster_credit=poster_credit,
            screen=state.retry_screen or state.picker_screen,
        )

    async def record_sent_reply(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int,
        snippet: str,
        reply_context: str = "",
    ) -> None:
        """Keep what a reply to this message should see: the full context, or the first lines."""
        full_text = bool(reply_context.strip())
        stored = (
            reply_context[:REPLY_CONTEXT_MAX_CHARS]
            if full_text
            else snippet[:REPLY_SNIPPET_MAX_CHARS]
        )
        await self._messages.add_bot_message(
            chat_id=chat_id,
            message_id=message_id,
            user_id=user_id,
            snippet=stored,
            full_text=full_text,
        )

    async def _embed_one(self, text: str) -> list[float] | None:
        if self._embedder is None or not text.strip():
            return None
        try:
            vectors = await self._embedder.embed([text])
        except Exception:
            logger.warning("Embedding failed")
            return None
        if not vectors:
            return None
        return list(vectors[0])

    def _looks_like_game_search(self, text: str) -> bool:
        matching = self._catalogs.matching(text)
        if not matching:
            return False
        lower = text.lower()
        if any(hint in lower for hint in GAME_ASK_HINTS):
            return True
        return extract_catalog_query(text, franchise_keywords=FRANCHISE_KEYWORDS) is not None

    async def _prefer_anime_for_poster_ask(self, state: _TurnState) -> None:
        """Route poster/photo asks toward lookup that can attach media (not shopping links).

        Prefer entity_lookup (franchise → anime → web) when catalogs are wired so Genshin
        character photos attach from catalog media; plain anime_search when no catalogs.
        Never clobber an existing entity_lookup / game_search intent.
        """
        if not wants_art_attach(state.text):
            return
        if state.intent in {"entity_lookup", "game_search", "steam_search"}:
            return
        if state.intent not in {"web_search", "none", "anime_search"}:
            return
        # Prefer a cleaned title from the user text; web queries often add pinterest/etsy noise.
        query = named_catalog_query(
            state.text,
            extract_poster_query(state.text) or (state.query or "").strip(),
        ) or ""
        if is_filler_poster_query(query):
            query = ""
        if not query:
            return
        # Skip override when the ask is clearly a franchise catalog entity (e.g. Genshin art).
        if self._catalogs and self._looks_like_game_search(state.text):
            return
        if self._catalogs:
            state.intent = "entity_lookup"
            state.query = query
            return
        if self._anime is None:
            return
        state.intent = "anime_search"
        state.query = query

    async def _reuse_recent_art_subject(self, state: _TurnState) -> None:
        """A nameless art follow-up looks up the character already chosen in recent talk."""
        if not wants_art_attach(state.text):
            return
        named_here = named_catalog_query(state.text, extract_poster_query(state.text))
        if named_here and not is_filler_poster_query(named_here):
            if franchise_names_mentioned(state.text) and self._catalogs:
                state.intent = "entity_lookup"
                state.query = named_here
            return
        extracted = extract_poster_query(state.text)
        current = (extracted or state.query or "").strip()
        if current and not is_filler_poster_query(current):
            return
        if looks_like_send_here_ask(state.text) and not await self._recent_art_context(state):
            return
        subject = await self._recent_catalog_subject(state)
        if not subject:
            if is_filler_poster_query(state.query):
                state.query = None
            return
        if self._catalogs:
            state.intent = "entity_lookup"
            state.query = subject
            return
        if self._anime is not None:
            state.intent = "anime_search"
            state.query = subject

    async def _recent_catalog_subject(self, state: _TurnState) -> str | None:
        try:
            rows = await self._messages.recent_in_thread(
                state.request.chat_id, state.request.thread_id, limit=12
            )
        except Exception:
            logger.warning("Failed loading recent lines for art follow-up")
            return None
        lines = [row.content for row in rows]
        return recent_catalog_subject(lines, current_text=state.text)

    async def _recent_art_context(self, state: _TurnState) -> bool:
        try:
            rows = await self._messages.recent_in_thread(
                state.request.chat_id, state.request.thread_id, limit=12
            )
        except Exception:
            logger.warning("Failed loading recent lines for send-here art follow-up")
            return False
        return recent_art_context([row.content for row in rows], current_text=state.text)

    def _should_entity_lookup(self, state: _TurnState) -> bool:
        if state.intent == "entity_lookup":
            return True
        # Classifier marked the subject unclear while picking anime/game — run the chain.
        if self._intent_ambiguous and state.intent in {"anime_search", "game_search", "steam_search", "none"}:
            if state.query or extract_entity_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS):
                # Keep clear franchise asks on the dedicated game path.
                if state.intent == "game_search" and self._catalogs and self._catalogs.matching(state.text):
                    return False
                if state.intent == "steam_search" and looks_like_steam_ask(state.text):
                    return False
                return True
        if state.intent != "none":
            return False
        if not looks_like_entity_ask(state.text):
            return False
        return (
            extract_entity_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS) is not None
            or bool(state.query)
        )

    async def _prefetch_entity_lookup(self, state: _TurnState, *, today: str) -> None:
        query = (state.query or "").strip()
        if not query:
            query = extract_entity_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS) or ""
        if not query:
            return
        hit = await self._entity_lookup.resolve(
            query, text_hint=state.text, today=today, language=state.language
        )
        if hit is None:
            await self._note_entity_miss(state)
            state.tool_context = (
                f"[Entity lookup for {query!r} found no solid franchise, Steam, anime, or web hit "
                f"as of {today}. Say you could not confirm facts right now.]"
            )
            return
        context = hit.context
        if hit.source == "franchise" and hit.franchise_entry is not None:
            context = ensure_franchise_image_note(
                context, hit.franchise_entry, photo_ask=wants_poster_ask(state.text)
            )
            state.franchise_hit = hit.franchise_entry
            state.franchise_context = context
        elif hit.source == "steam" and hit.steam_game is not None:
            state.steam_hit = hit.steam_game
        elif hit.source == "anime":
            state.anime_hit = hit.anime_hit
            state.anime_context = context
        state.tool_context = context
        # web: tool_context only

    async def _prefetch_steam(self, state: _TurnState, *, today: str) -> None:
        query = (state.query or "").strip()
        if not query:
            query = extract_steam_query(state.text) or ""
        if not query or self._steam is None:
            return
        game = await self._steam.search(query, language=state.language)
        if game is None:
            await self._note_gap(state, GapKind.STEAM_MISS)
            state.tool_context = self._steam.miss_context(
                query, as_of=today, language=state.language
            )
            return
        state.steam_hit = game
        state.tool_context = self._steam.format_context(
            game, as_of=today, language=state.language
        )

    async def _prefetch_franchise(self, state: _TurnState, *, today: str) -> None:
        query = (state.query or "").strip()
        if not query:
            query = extract_catalog_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS) or ""
        if not query:
            return
        entry = await self._catalogs.search(query, text_hint=state.text)
        if entry is None:
            # Honest miss: tell the model the static lookup failed/missed.
            await self._note_gap(state, GapKind.CATALOG_MISS)
            state.tool_context = (
                f"[Franchise catalog lookup for {query!r} returned nothing as of {today}. "
                "Say you could not confirm static game facts right now.]"
            )
            state.franchise_context = state.tool_context
            return
        catalog = self._catalogs.get(entry.franchise_id)
        if catalog is not None:
            block = catalog.format_context(entry, as_of=today)
        else:
            from yuko.integrations.franchise import format_entry_context

            block = format_entry_context(entry, source_label=entry.franchise_id, as_of=today)
        block = ensure_franchise_image_note(
            block, entry, photo_ask=wants_poster_ask(state.text)
        )
        state.franchise_hit = entry
        state.tool_context = block
        state.franchise_context = block

    async def _prefetch_franchise_for_vision(self, state: _TurnState, *, today: str) -> None:
        matching = self._catalogs.matching(state.text)
        if not matching:
            return
        query = extract_catalog_query(state.text, franchise_keywords=FRANCHISE_KEYWORDS)
        blocks: list[str] = []
        for catalog in matching:
            hint = getattr(catalog, "vision_hint", None)
            if callable(hint):
                blocks.append(hint(as_of=today))
            else:
                blocks.append(
                    f"[User is discussing {catalog.display_name} while sharing media, {today}.]"
                )
        if query:
            entry = await self._catalogs.search(query, text_hint=state.text)
            if entry is not None:
                state.franchise_hit = entry
                catalog = self._catalogs.get(entry.franchise_id)
                if catalog is not None:
                    blocks.append(catalog.format_context(entry, as_of=today))
                else:
                    from yuko.integrations.franchise import format_entry_context

                    blocks.append(
                        format_entry_context(entry, source_label=entry.franchise_id, as_of=today)
                    )
            else:
                await self._note_gap(state, GapKind.CATALOG_MISS)
                blocks.append(
                    f"[Franchise catalog lookup for {query!r} returned nothing as of {today}.]"
                )
        state.tool_context = "\n\n".join(blocks)
        state.franchise_context = state.tool_context

    async def _poll_followup_opens_gate(self, state: _TurnState) -> bool:
        if self._polls is None or not looks_like_poll_option_add(state.text):
            return False
        chat_id = state.request.chat_id
        thread_id = state.request.thread_id
        return await self._polls.chat_has_open_menu(
            chat_id, thread_id
        ) or await self._polls.recently_requested_menu(chat_id, thread_id)

    async def _tarot_follow_up_opens_gate(self, state: _TurnState) -> bool:
        """Open the group gate for a bare deal verb after a recent spread."""
        if self._tarot_spread is None:
            return False
        if state.request.chat_type not in {"group", "supergroup"}:
            return False
        if state.gate_reason == "other_member":
            return False
        ask = await self._tarot_spread.follow_up_ask(
            state.text,
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
        )
        return ask is not None

    async def _maybe_poll_turn(self, state: _TurnState) -> TurnResult | None:
        """Draft a poll or button menu before the reply model can describe one."""
        followup = await self._maybe_poll_followup(state)
        if followup is not None:
            return followup
        return await self._maybe_poll(state)

    async def _maybe_poll_followup(self, state: _TurnState) -> TurnResult | None:
        if self._polls is None or not looks_like_poll_option_add(state.text):
            return None
        result = await self._polls.apply_option_followup(
            state.request,
            language=state.language,
            deps=self._deps(state),
        )
        if result is None:
            return None
        self._clock.mark(state.request.chat_id)
        return await self._publish_poll(state, result)

    async def _maybe_poll(self, state: _TurnState) -> TurnResult | None:
        """Draft or send a poll. Missing asks fall through to ordinary chat."""
        if self._polls is None:
            return None
        if (
            looks_like_catalog_browse(state.text)
            or looks_like_unnamed_character_menu_ask(state.text)
            or looks_like_tarot_spread(state.text)
        ):
            # Named catalog menus, unnamed character menus, and tarot spreads
            # stay off the poll path, even if classify says poll_create.
            return None
        if not looks_like_poll_ask(state.text) and state.intent != "poll_create":
            return None
        self._clock.mark(state.request.chat_id)
        context = await self._polls.recent_context(state.request.chat_id, state.request.thread_id)
        result = await self._polls.start(
            state.request,
            language=state.language,
            context=context,
            deps=self._deps(state),
        )
        return await self._publish_poll(state, result)

    async def _publish_poll(self, state: _TurnState, result: TurnResult) -> TurnResult:
        result = await self._with_poll_photo(state, result)
        text = ""
        if result.poll_prompt is not None:
            text = plain_screen_text(result.poll_prompt.screen.text)
        elif result.messages:
            text = result.messages[0].text
        if text:
            await self._messages.add(
                chat_id=state.request.chat_id,
                thread_id=state.request.thread_id,
                user_id=state.request.user_id,
                role="assistant",
                content=text,
            )
        return result

    async def _with_poll_photo(self, state: _TurnState, result: TurnResult) -> TurnResult:
        if result.poll_prompt is None or self._polls is None:
            return result
        wants = wants_poll_photo(state.text) or await self._polls.menu_wants_photo(
            state.request.chat_id, state.request.thread_id
        )
        if not wants:
            return result
        title, url = await self._lookup_poll_photo(state, result)
        if not url:
            return result
        prompt = replace(result.poll_prompt, photo_url=url, photo_title=title)
        return replace(result, poll_prompt=prompt, poster_url=url, poster_title=title)

    async def _lookup_poll_photo(
        self, state: _TurnState, result: TurnResult
    ) -> tuple[str | None, str | None]:
        queries: list[str] = []
        raw = result.poll_prompt.screen.text if result.poll_prompt else ""
        draft_text = re.sub(r"<[^>]+>", " ", raw)
        for line in draft_text.splitlines():
            item = line.strip(" .")
            numbered = item.split(". ", 1)
            queries.append(numbered[1] if len(numbered) == 2 and numbered[0].isdigit() else item)
        queries.append(state.text)
        seen: set[str] = set()
        for query in queries:
            needle = " ".join((query or "").split())
            key = needle.casefold()
            if (
                not needle
                or key in seen
                or looks_like_poll_ask(needle)
                or "чернетка опитування" in key
                or "poll draft" in key
                or "можеш відповісти" in key
                or "you can reply" in key
            ):
                continue
            seen.add(key)
            if self._catalogs:
                try:
                    hit = await self._catalogs.search(needle, text_hint=needle)
                except Exception:
                    hit = None
                image_url = getattr(hit, "image_url", None) if hit is not None else None
                if image_url:
                    name = str(getattr(hit, "name", "") or needle)
                    return name, str(image_url)
            if self._anime is not None:
                try:
                    anime = await self._anime.search(needle)
                except Exception:
                    anime = None
                image_url = (anime or {}).get("image_url")
                if image_url:
                    return str((anime or {}).get("title") or needle), str(image_url)
        return None, None

    async def _maybe_steam_news_menu(self, state: _TurnState) -> TurnResult | None:
        """Show the Steam news board. Do not fall through to DuckDuckGo."""
        if self._steam_news is None:
            return None
        ask = steam_news_ask_from_text(state.text)
        # A classifier steam_news label still needs a Steam / game news phrase.
        if ask is None and state.intent == "steam_news" and reply_may_fetch_steam_news(state.text):
            needle = (state.query or "").strip() or None
            ask = SteamNewsAsk(named=bool(needle), query=needle, steam_cued=True)
        if ask is None:
            return None
        screen = await self._steam_news.screen_for_ask(
            ask,
            language=state.language,
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
            user_id=state.request.user_id,
        )
        if screen is None:
            return None
        state.intent = "steam_news"
        self._clock.mark(state.request.chat_id)
        if screen.text:
            await self._messages.add(
                chat_id=state.request.chat_id,
                thread_id=state.request.thread_id,
                user_id=state.request.user_id,
                role="assistant",
                content=plain_screen_text(screen.text),
            )
        return self._result(
            state,
            "reply",
            (OutgoingMessage(text=screen.text, html=True),),
            screen=screen,
        )

    async def _open_catalog_browse(
        self, state: _TurnState, ask: CatalogBrowseAsk
    ) -> TurnResult | None:
        """Named catalog set as menu → photo/blurb → next (Primarchs, Genshin, …)."""
        if self._catalog_browse is None:
            return None
        screen = await self._catalog_browse.screen_for_ask(
            ask,
            language=state.language,
            chat_id=state.request.chat_id,
            thread_id=state.request.thread_id,
        )
        if screen is None:
            return None
        state.intent = "catalog_browse"
        self._clock.mark(state.request.chat_id)
        if screen.text:
            await self._messages.add(
                chat_id=state.request.chat_id,
                thread_id=state.request.thread_id,
                user_id=state.request.user_id,
                role="assistant",
                content=plain_screen_text(screen.text),
            )
        return self._result(
            state,
            "reply",
            (OutgoingMessage(text=screen.text, html=True),),
            screen=screen,
        )

    async def _note_capability_ask(self, state: _TurnState) -> None:
        if self._gaps is None:
            return
        try:
            await self._gaps.record_capability_ask(
                state.text,
                user_id=state.request.user_id,
                chat_id=state.request.chat_id,
            )
        except Exception:
            logger.warning("Gap note record failed for chat %s", state.request.chat_id)

    async def _note_gap(self, state: _TurnState, kind: GapKind) -> None:
        if self._gaps is None:
            return
        try:
            await self._gaps.record(
                kind,
                user_id=state.request.user_id,
                chat_id=state.request.chat_id,
            )
        except Exception:
            logger.warning("Gap note record failed for chat %s", state.request.chat_id)

    async def _note_entity_miss(self, state: _TurnState) -> None:
        if self._catalogs and self._catalogs.matching(state.text):
            await self._note_gap(state, GapKind.CATALOG_MISS)
            return
        if looks_like_steam_ask(state.text):
            await self._note_gap(state, GapKind.STEAM_MISS)

    async def _note_steam_news(self, state: _TurnState, feed: SteamNewsFeed) -> None:
        if self._gaps is None:
            return
        try:
            await self._gaps.record_steam_news(
                feed,
                language=state.language,
                user_id=state.request.user_id,
                chat_id=state.request.chat_id,
            )
        except Exception:
            logger.warning("Gap note record failed for chat %s", state.request.chat_id)

    def _deps(self, state: _TurnState) -> AgentDeps:
        media: tuple[bytes, ...] = state.request.media_bytes_list
        if not media and state.request.media_bytes:
            media = (state.request.media_bytes,)
        return AgentDeps(
            chat_id=state.request.chat_id,
            user_id=state.request.user_id,
            chat_type=state.request.chat_type,
            language=state.language,
            recalled_context=state.recalled_block,
            media=media,
            steam_news=(
                RecordingSteamNewsTool(self._steam_news_tool, state.reply_tool_evidence)
                if self._steam_news_tool is not None
                and reply_may_fetch_steam_news(state.text)
                else None
            ),
            stock=self._stock_tool if reply_may_fetch_stock(state.text) else None,
        )


def plain_screen_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(text.split()).strip()


# Keep replace imported for callers that adjust requests in tests.
_ = replace
_ = Callable
_ = Awaitable
