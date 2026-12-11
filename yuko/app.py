"""Wire repositories, services, and Telegram handlers for the rewrite."""

from __future__ import annotations

from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yuko.agents.intent import PydanticIntentAgent
from yuko.agents.triage import PydanticTriageAgent
from yuko.agents.research import PydanticResearchAgent
from yuko.agents.reply import PydanticReplyAgent
from yuko.agents.sensitivity import PydanticSensitivityAgent
from yuko.agents.translate import PydanticTranslateAgent
from yuko.agents.vibe import PydanticVibeAgent
from yuko.integrations.anime import JikanClient
from yuko.integrations.models import ModelClient
from yuko.integrations.web_search import DuckDuckGoSearch
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.deletable import PostgresDeletableMessageRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.commands import CommandService
from yuko.services.memory import MemoryService
from yuko.services.menu import MenuService
from yuko.services.menu_seed import seed_menu_if_empty
from yuko.services.ops import OpsService
from yuko.services.picker import AnimePickerService
from yuko.services.reports import ReportService
from yuko.services.scheduler import Scheduler
from yuko.services.watch import WatchService
from yuko.services.persona import PersonaBuilder
from yuko.services.privacy import PrivacyService
from yuko.services.recall import RecallService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import TurnService
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers import admin, callbacks, commands, membership, messages
from yuko.telegram.middleware import IdentityMiddleware


@dataclass
class RewriteRuntime:
    config: ConfigLoader
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    models: ModelClient
    turns: TurnService
    commands: CommandService
    memory: MemoryService
    privacy: PrivacyService
    callbacks: CallbackService
    stickers: StickerCatalog
    sticker_cooldown: StickerCooldown
    anime: JikanClient
    chats: PostgresChatRepository
    users: PostgresUserRepository
    identity: BotIdentity
    menu_board: MenuService
    picker: AnimePickerService
    ops: PostgresOpsRepository
    ops_service: OpsService
    reports: ReportService
    watches: WatchService
    scheduler: Scheduler


class _Embedder:
    def __init__(self, models: ModelClient) -> None:
        self._models = models

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await self._models.embed(texts)


async def build_runtime(
    config: ConfigLoader,
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    models: ModelClient,
    *,
    identity: BotIdentity | None = None,
) -> RewriteRuntime:
    chats = PostgresChatRepository(sessions)
    users = PostgresUserRepository(sessions)
    messages_repo = PostgresMessageRepository(sessions)
    facts = PostgresFactRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    menu = PostgresMenuRepository(sessions)
    ops = PostgresOpsRepository(sessions)
    rules = PostgresPromptRuleRepository(sessions)
    await seed_menu_if_empty(menu)

    stickers = StickerCatalog.load(config.sticker_catalog_override)
    anime = JikanClient()
    web = DuckDuckGoSearch()
    watches = PostgresWatchTaskRepository(sessions)
    deletable = PostgresDeletableMessageRepository(sessions)
    privacy = PrivacyService(
        users,
        facts=facts,
        messages=messages_repo,
        summaries=summaries,
        watches=watches,
        pending=pending,
        ops=ops,
        moderation=moderation,
        chats=chats,
        deletable=deletable,
    )
    recall = RecallService(messages_repo, facts, summaries, users)
    memory = MemoryService(facts, pending, PydanticSensitivityAgent(models), chats)
    persona = PersonaBuilder(rules, menu, stickers)
    picker = AnimePickerService(pending, anime, PydanticTranslateAgent(models), messages_repo)
    menu_board = MenuService(menu, pending, config)
    ops_service = OpsService(ops, config, chats)
    watch_service = WatchService(
        watches,
        pending,
        PydanticResearchAgent(models),
        anime=anime,
        web=web,
        users=users,
        ops=ops_service,
    )
    turns = TurnService(
        messages=messages_repo,
        users=users,
        moderation=moderation,
        pending=pending,
        privacy=privacy,
        recall=recall,
        memory=memory,
        persona=persona,
        stickers=stickers,
        vibe=PydanticVibeAgent(models),
        intent=PydanticIntentAgent(models),
        reply=PydanticReplyAgent(models),
        anime=anime,
        web=web,
        embedder=_Embedder(models),
        picker=picker,
        ops=ops_service,
        watch=watch_service,
    )
    reports = ReportService(
        moderation=moderation,
        users=users,
        chats=chats,
        pending=pending,
        config=config,
        triage=PydanticTriageAgent(models),
        privacy=privacy,
    )
    commands_service = CommandService(
        users=users,
        privacy=privacy,
        menu=menu,
        ops=ops,
        moderation=moderation,
        anime=anime,
        web=web,
        config=config,
        privacy_service=privacy,
    )
    callback_service = CallbackService(
        pending, memory, privacy, users, menu=menu_board, picker=picker, watch=watch_service
    )
    scheduler = Scheduler(watch_service, ops=ops_service)
    return RewriteRuntime(
        config=config,
        engine=engine,
        sessions=sessions,
        models=models,
        turns=turns,
        commands=commands_service,
        memory=memory,
        privacy=privacy,
        callbacks=callback_service,
        stickers=stickers,
        sticker_cooldown=StickerCooldown(),
        anime=anime,
        chats=chats,
        users=users,
        identity=identity or BotIdentity(id=0, username=""),
        menu_board=menu_board,
        picker=picker,
        ops=ops,
        ops_service=ops_service,
        reports=reports,
        watches=watch_service,
        scheduler=scheduler,
    )


def build_dispatcher(runtime: RewriteRuntime) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher["commands"] = runtime.commands
    dispatcher["memory"] = runtime.memory
    dispatcher["privacy"] = runtime.privacy
    dispatcher["callbacks"] = runtime.callbacks
    dispatcher["turns"] = runtime.turns
    dispatcher["stickers"] = runtime.stickers
    dispatcher["sticker_cooldown"] = runtime.sticker_cooldown
    dispatcher["bot_identity"] = runtime.identity
    dispatcher["anime"] = runtime.anime
    dispatcher["menu_board"] = runtime.menu_board
    dispatcher["picker"] = runtime.picker
    dispatcher["ops"] = runtime.ops
    dispatcher["config"] = runtime.config
    dispatcher["reports"] = runtime.reports
    dispatcher["watch"] = runtime.watches
    dispatcher["privacy"] = runtime.privacy
    dispatcher["ops_service"] = runtime.ops_service
    dispatcher["chats"] = runtime.chats
    dispatcher.message.middleware(IdentityMiddleware(runtime.chats, runtime.users, runtime.ops_service))
    dispatcher.include_router(commands.router)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(callbacks.router)
    dispatcher.include_router(membership.router)
    dispatcher.include_router(messages.router)

    @dispatcher.errors()
    async def on_error(event, bot: Bot) -> bool:
        from yuko.telegram.notices import send_notice

        notice = await runtime.ops_service.handler_error(event.exception)
        await send_notice(bot, notice)
        return True

    return dispatcher


async def register_command_scopes(bot: Bot) -> None:
    private = [
        BotCommand(command="start", description="Почати / Start"),
        BotCommand(command="help", description="Допомога / Help"),
        BotCommand(command="settings", description="Налаштування / Settings"),
        BotCommand(command="memory", description="Пам'ять / Memory"),
        BotCommand(command="menu", description="Меню / Menu"),
        BotCommand(command="news", description="Аніме / Anime"),
        BotCommand(command="search", description="Пошук / Search"),
        BotCommand(command="privacy", description="Конфіденційність / Privacy"),
        BotCommand(command="language", description="Мова / Language"),
        BotCommand(command="idea", description="Ідея / Idea"),
    ]
    groups = [
        BotCommand(command="help", description="Допомога / Help"),
        BotCommand(command="menu", description="Меню / Menu"),
        BotCommand(command="news", description="Аніме / Anime"),
        BotCommand(command="search", description="Пошук / Search"),
        BotCommand(command="report", description="Скарга / Report"),
        BotCommand(command="privacy", description="Конфіденційність / Privacy"),
        BotCommand(command="idea", description="Ідея / Idea"),
    ]
    await bot.set_my_commands(private, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(groups, scope=BotCommandScopeAllGroupChats())


def make_bot(config: ConfigLoader) -> Bot:
    return Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
