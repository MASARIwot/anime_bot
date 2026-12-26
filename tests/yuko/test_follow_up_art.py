"""Follow-up «Давай арт» must attach the character already chosen in recent talk."""

from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import Chat, Message, User

from tests.yuko.fakes import FakeAnime, FakeGenshinCatalog, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import OutgoingMessage, ReplyDraft, TurnResult
from yuko.integrations.catalog_names import default_cafe_display_names, default_genshin_name_resolver
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.poster_ask import (
    claims_cannot_attach_art,
    honest_art_reply_text,
    looks_like_send_here_ask,
    named_catalog_query,
    recent_art_context,
    recent_catalog_subject,
)
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import extract_poster_query, wants_poster_ask
from yuko.telegram.presenters.send import send_turn_result

YELAN_IMAGE = "https://example.test/yelan.png"
CHOOSE_YELAN = (
    "Обираю Є Лань — елегантна, зухвала й небезпечно чарівна. "
    "Офіційний арт із легким фан-сервісом, але без оголеності 😏"
)
TEXT_ONLY_ART = "Ось офіційний арт Є Лань — стильна, зухвала й без оголеності. 🔥"
CANNOT_ATTACH = (
    "Та ось же 😅 Я не можу прикріпити арт вручну в цьому повідомленні — "
    "зате можу показати офіційний постер Genshin Impact із Є Лань."
)
NUDE_REFUSAL = (
    "Оголених фото не підкину 😏 Але можу показати стильний офіційний арт "
    "дорослої героїні з Genshin — кого обираєш?"
)


class _YelanResolverCatalog(FakeGenshinCatalog):
    """Catalog fake that resolves UA Yelan names the same way GenshinCatalogClient does."""

    def __init__(self) -> None:
        super().__init__(
            CatalogEntry(
                franchise_id="genshin",
                kind="character",
                entity_id="10000060",
                name="Yelan",
                summary="A mysterious operative.",
                image_url=YELAN_IMAGE,
                source_url="https://gi.yatta.moe/en/archive/avatar/10000060/Yelan",
                attributes={"Element": "Hydro", "Weapon": "Bow"},
            )
        )
        self._resolver = default_genshin_name_resolver()

    async def search(self, query: str, *, kinds=None):
        self.calls.append(query)
        if self.miss:
            return None
        latin = self._resolver.latin_query(query).strip().lower()
        if latin == "yelan":
            return self.entry
        return None


class _ScriptedReply(FakeReply):
    def __init__(self, drafts: list[ReplyDraft]) -> None:
        super().__init__(drafts[0])
        self._drafts = list(drafts)

    async def generate(self, **kwargs) -> ReplyDraft:
        if self._drafts:
            self.draft = self._drafts.pop(0)
        return await super().generate(**kwargs)


def test_davai_art_is_a_poster_ask_without_looking_up_davai() -> None:
    assert wants_poster_ask("Давай арт") is True
    leftover = extract_poster_query("Давай арт")
    assert leftover is None or leftover.casefold() != "давай"
    assert looks_like_send_here_ask("Так скинь сюди !!") is True
    assert recent_catalog_subject(
        [TEXT_ONLY_ART, CHOOSE_YELAN, "Сама обери"],
        current_text="Давай арт",
    ) == "Yelan"
    assert recent_catalog_subject(
        ["Райдена чи Є Лань. Кого обираєш?"],
        current_text="Давай арт",
    ) is None
    assert recent_catalog_subject(
        ["Райдена чи Є Лань. Кого обираєш?", "Обираю Фуріну"],
        current_text="Давай арт",
    ) is None
    assert recent_catalog_subject(
        ["сьогодні неділя", CHOOSE_YELAN],
        current_text="Давай арт",
    ) == "Yelan"
    assert named_catalog_query("Юко, Є фото Фуріни?", "Фуріни") == "Фуріни"
    assert named_catalog_query("скинь постер Blade Runner", "Blade Runner") == "Blade Runner"
    assert named_catalog_query("Юко, Є фото Є Лань?", "Лань") == "Yelan"
    assert recent_art_context(["Є Лань — гідро лучниця"], current_text="Так скинь сюди") is False
    assert recent_art_context(
        ["Обираю Є Лань — гідро лучниця з Ліюе."],
        current_text="Так скинь сюди",
    ) is False
    assert recent_art_context([TEXT_ONLY_ART], current_text="Так скинь сюди") is True
    assert recent_art_context([CHOOSE_YELAN], current_text="Так скинь сюди") is True
    assert recent_art_context(
        ["Можу показати офіційного арту Є Лань."],
        current_text="Так скинь сюди",
    ) is True
    assert recent_art_context(
        ["I can show official posters of Yelan."],
        current_text="Так скинь сюди",
    ) is True
    assert recent_art_context(
        ["Арта вже на позиції, броня тримає."],
        current_text="Так скинь сюди",
    ) is False
    assert claims_cannot_attach_art("Я не можу надіслати файл зараз.") is False
    assert claims_cannot_attach_art(CANNOT_ATTACH) is True


def test_honest_art_reply_drops_false_claim_and_cannot_attach() -> None:
    stripped = honest_art_reply_text(
        TEXT_ONLY_ART,
        unavailable="Не вдалося підтягнути постер зараз.",
    )
    assert "Ось офіційний арт" not in stripped
    cannot = honest_art_reply_text(
        CANNOT_ATTACH,
        unavailable="Не вдалося підтягнути постер зараз.",
    )
    assert "не можу прикріпити" not in cannot.lower()
    assert "Ось офіційний арт" not in cannot
    ordinary = honest_art_reply_text(
        "Я не можу надіслати файл зараз.",
        unavailable="Не вдалося підтягнути постер зараз.",
    )
    assert ordinary == "Я не можу надіслати файл зараз."
    kept_claim = honest_art_reply_text(
        f"{TEXT_ONLY_ART} {CANNOT_ATTACH}",
        unavailable="",
        drop_claims=False,
    )
    assert "Ось офіційний арт" in kept_claim
    assert "не можу прикріпити" not in kept_claim.lower()


async def _yelan_turns(sessions, drafts: list[ReplyDraft]):
    catalog = _YelanResolverCatalog()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=_ScriptedReply(drafts),
        catalogs=CatalogRegistry((catalog,)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(),
    )
    return turns, reply, catalog


def _assert_yelan_art(result, catalog: _YelanResolverCatalog) -> None:
    assert result.kind == "reply"
    assert catalog.calls
    looked_up = [call.casefold() for call in catalog.calls]
    assert "давай" not in looked_up
    assert "davay" not in looked_up
    assert "так" not in looked_up
    assert result.poster_title == "Yelan"
    assert result.poster_url == YELAN_IMAGE
    assert result.poster_caption == default_cafe_display_names().caption_name(
        "Yelan", language="uk", source="genshin"
    )


@pytest.mark.asyncio
async def test_named_yelan_photo_asks_still_attach(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, catalog = await _yelan_turns(
        sessions,
        [ReplyDraft(text="Так, ось Єлань.", language="uk")],
    )
    photo = await turns.handle(
        turn(chat_type="group", chat_id=-5530821534, text="Юко, Є фото Є Лань?")
    )
    _assert_yelan_art(photo, catalog)

    turns, _reply, catalog = await _yelan_turns(
        sessions,
        [ReplyDraft(text="Ось арт Єлань.", language="uk")],
    )
    art = await turns.handle(
        turn(chat_type="private", chat_id=7, text="скинь арт Є Лань")
    )
    _assert_yelan_art(art, catalog)


@pytest.mark.asyncio
async def test_group_follow_up_davai_art_attaches_yelan(sessions) -> None:
    """Live miss: after she chose Є Лань, «Давай арт» looked up «Давай»."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, catalog = await _yelan_turns(
        sessions,
        [
            ReplyDraft(text=CHOOSE_YELAN, language="uk"),
            ReplyDraft(text=TEXT_ONLY_ART, language="uk"),
        ],
    )
    chosen = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Юко, сама обери",
            telegram_message_id=10,
        )
    )
    assert chosen.kind == "reply"
    assert chosen.poster_url is None

    result = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Давай арт",
            telegram_message_id=11,
        )
    )
    _assert_yelan_art(result, catalog)
    assert "Давай" not in (reply.last_user_text or "") or "Yelan" in (
        reply.last_user_text or ""
    )


@pytest.mark.asyncio
async def test_send_here_after_text_only_art_claim_attaches_yelan(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, catalog = await _yelan_turns(
        sessions,
        [
            ReplyDraft(text=CHOOSE_YELAN, language="uk"),
            ReplyDraft(text=CANNOT_ATTACH, language="uk"),
        ],
    )
    await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Юко, сама обери",
            telegram_message_id=10,
        )
    )
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-5530821534,
        thread_id=0,
        user_id=7,
        role="assistant",
        content=TEXT_ONLY_ART,
    )
    result = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Так скинь сюди !!",
            telegram_message_id=12,
        )
    )
    _assert_yelan_art(result, catalog)
    sent = result.messages[0].text.lower()
    assert sent
    assert "не можу прикріпити" not in sent


@pytest.mark.asyncio
async def test_text_only_art_claim_is_not_kept_when_no_photo(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = _YelanResolverCatalog()
    catalog.miss = True
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text=CANNOT_ATTACH, language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Давай арт")
    )
    assert result.poster_url is None
    text = result.messages[0].text
    assert "Ось офіційний арт" not in text
    assert "не можу прикріпити" not in text.lower()


@pytest.mark.asyncio
async def test_send_here_without_art_talk_does_not_attach(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, catalog = await _yelan_turns(
        sessions,
        [
            ReplyDraft(text="Обираю Є Лань — гідро лучниця з Ліюе.", language="uk"),
            ReplyDraft(text="Що саме скинути?", language="uk"),
        ],
    )
    chosen = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Юко, сама обери",
            telegram_message_id=10,
        )
    )
    assert chosen.kind == "reply"
    looked_up = list(catalog.calls)
    result = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Так скинь сюди !!",
            telegram_message_id=11,
        )
    )
    assert result.kind == "reply"
    assert result.poster_url is None
    assert catalog.calls == looked_up


@pytest.mark.asyncio
async def test_ordinary_cannot_send_file_is_not_rewritten(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    refusal = "Я не можу надіслати файл зараз."
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text=refusal, language="uk")),
        catalogs=CatalogRegistry((_YelanResolverCatalog(),)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="надішли файл")
    )
    assert result.messages[0].text == refusal


@pytest.mark.asyncio
async def test_group_nude_photo_ask_keeps_pg17_refusal(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, catalog = await _yelan_turns(
        sessions,
        [ReplyDraft(text=NUDE_REFUSAL, language="uk")],
    )
    result = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            text="Юко треба фото гарних цицьок",
        )
    )
    assert result.kind == "reply"
    assert result.poster_url is None
    assert result.messages[0].text == NUDE_REFUSAL
    assert "оголених фото не підкину" in result.messages[0].text.lower()
    assert reply.calls == 1
    assert all("yelan" not in call.casefold() for call in catalog.calls)


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 26, 12, 0, 0),
        chat=Chat(id=7, type="private", first_name="Оля"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="Давай арт",
    )
    payload.update(overrides)
    return Message(**payload)


class _Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.photos: list[str] = []
        self.replies: list[str] = []
        self.chat = inner.chat

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.photos.append(photo)
        return _message(message_id=88, text=caption or "")

    async def reply(self, text: str, **kwargs):
        self.replies.append(text)
        return _message(message_id=77, text=text)


class _Bot:
    async def send_chat_action(self, chat_id, action) -> None:
        return None

    async def send_sticker(self, *args, **kwargs):
        raise AssertionError("sticker not expected")


class _Turns:
    async def record_sent_reply(self, **kwargs) -> None:
        return None


@pytest.mark.asyncio
async def test_send_strips_text_only_official_art_claim() -> None:
    sink = _Sink(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text=TEXT_ONLY_ART),),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
    )
    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=None,
    )
    assert sink.photos == []
    assert sink.replies
    assert "Ось офіційний арт" not in sink.replies[0]
    assert "не можу прикріпити" not in sink.replies[0].lower()


@pytest.mark.asyncio
async def test_failed_poster_send_strips_cannot_attach_copy() -> None:
    class _FailPhoto(_Sink):
        async def answer_photo(self, photo, caption=None, **kwargs):
            raise RuntimeError("telegram photo failed")

    sink = _FailPhoto(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text=CANNOT_ATTACH),),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
        poster_title="Yelan",
        poster_url=YELAN_IMAGE,
    )
    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=None,
    )
    assert sink.photos == []
    assert sink.replies
    assert "не можу прикріпити" not in sink.replies[0].lower()
