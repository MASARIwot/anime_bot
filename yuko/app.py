"""Wire repositories, services, and Telegram handlers for the rewrite."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yuko.agents.intent import PydanticIntentAgent
from yuko.agents.poll import PydanticPollDrafter
from yuko.agents.triage import PydanticTriageAgent
from yuko.agents.research import PydanticResearchAgent
from yuko.agents.reply import PydanticReplyAgent
from yuko.agents.search_take import PydanticSearchTakeAgent
from yuko.agents.sensitivity import PydanticSensitivityAgent
from yuko.agents.translate import PydanticTranslateAgent
from yuko.agents.summarize import PydanticSummarizer
from yuko.agents.tarot_analysis import PydanticTarotAnalysisAgent
from yuko.data.tarot import TarotDeck
from yuko.agents.vibe import PydanticVibeAgent
from yuko.integrations.anilist import AniListClient
from yuko.integrations.anime import AnimeLookup, FallbackAnimeLookup
from yuko.integrations.melvoice_channel import MelvoiceChannelClient
from yuko.integrations.mikai import MikaiClient
from yuko.integrations.franchise import CatalogRegistry
from yuko.integrations.gallery40k import Gallery40kImageClient
from yuko.integrations.genshin import GenshinCatalogClient
from yuko.integrations.http_metrics import OutboundHttpSession
from yuko.integrations.http_session import create_outbound_session
from yuko.integrations.image_disk_cache import ImageDiskCache
from yuko.integrations.mermaid_images import MermaidImageClient
from yuko.integrations.models import ModelClient
from yuko.integrations.starrail import StarRailCatalogClient
from yuko.integrations.steam import SteamStoreClient
from yuko.integrations.steam_news import SteamNewsClient
from yuko.integrations.stock import StockApiClient
from yuko.integrations.telegraph import TelegraphClient
from yuko.integrations.warhammer40k import Warhammer40kCatalogClient
from yuko.integrations.web_search import DuckDuckGoSearch
from yuko.telegram.command_scopes import register_command_scopes
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.deletable import PostgresDeletableMessageRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.gaps import PostgresGapRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.metrics import PostgresMetricsRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.retention import PostgresRetentionRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.telegraph_docs import PostgresTelegraphDocsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.catalog_browse_busy import CatalogBrowseBusyLock
from yuko.services.catalog_browse_cache import CatalogBrowseCache
from yuko.services.commands import CommandService
from yuko.services.gap_notes import GapNoteService
from yuko.services.memory import MemoryService
from yuko.services.menu import MenuService
from yuko.services.menu_seed import seed_menu_if_empty
from yuko.services.docs_diagrams import DocsDiagramService
from yuko.services.docs_publish import DocsPublishService
from yuko.services.metrics import MetricsRecorder, MetricsRetentionService, StatsService
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.services.ops import OpsService
from yuko.services.picker import AnimePickerService
from yuko.services.polls import PollService
from yuko.services.steam_news import SteamNewsPickerService, SteamNewsTool
from yuko.services.stock import StockTool
from yuko.services.reports import ReportService
from yuko.services.retention import RetentionService
from yuko.services.summaries import SummaryService
from yuko.services.scheduler import Scheduler
from yuko.services.watch import WatchService
from yuko.services.work import WorkService
from yuko.services.work_reminders import WorkReminderService
from yuko.services.persona import PersonaBuilder
from yuko.services.privacy import PrivacyService
from yuko.services.recall import RecallService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_analysis import TarotAnalysisGuard, TarotAnalysisService
from yuko.services.tarot_follow_up import TarotFollowUpCover
from yuko.services.tarot_guard import TarotCardMentions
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
    anime: AnimeLookup
    catalogs: CatalogRegistry
    steam: SteamStoreClient
    steam_news: SteamNewsClient
    stock: StockApiClient
    chats: PostgresChatRepository
    users: PostgresUserRepository
    identity: BotIdentity
    menu_board: MenuService
    picker: AnimePickerService
    steam_news_board: SteamNewsPickerService
    catalog_browse: CatalogBrowseService
    tarot_spread: TarotSpreadService
    ops: PostgresOpsRepository
    ops_service: OpsService
    reports: ReportService
    watches: WatchService
    work: WorkService
    work_reminders: WorkReminderService
    polls: PollService
    gaps: GapNoteService
    scheduler: Scheduler
    summaries: SummaryService
    retention: RetentionService
    metrics_recorder: MetricsRecorder
    metrics_retention: MetricsRetentionService
    stats: StatsService
    docs: DocsPublishService
    image_cache: ImageDiskCache
    http_session: aiohttp.ClientSession | OutboundHttpSession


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
    gap_rows = PostgresGapRepository(sessions)
    rules = PostgresPromptRuleRepository(sessions)
    await seed_menu_if_empty(menu)

    stickers = StickerCatalog.load(config.sticker_catalog_override)
    metrics_repo = PostgresMetricsRepository(sessions)
    metrics_recorder = MetricsRecorder(metrics_repo)
    metrics_retention = MetricsRetentionService(metrics_repo)
    operator_gate = MaintenanceOperatorGate(config)
    stats = StatsService(metrics_repo, config, recorder=metrics_recorder, gate=operator_gate)
    # One keep-alive ClientSession for outbound catalog/poster HTTP (closed in main).
    # The session records each call into the metrics queue (fire-and-forget).
    http_session = create_outbound_session(metrics=metrics_recorder)
    mikai = MikaiClient(
        endpoint=config.mikai_api_url,
        api_key=config.mikai_api_key,
        primary_team_id=config.mikai_primary_team_id,
        primary_team_name=config.mikai_primary_team_name,
        primary_team_aliases=config.mikai_primary_team_aliases,
        session=http_session,
    )
    await mikai.introduce()
    anime = FallbackAnimeLookup(
        (
            mikai,
            AniListClient(endpoint=config.anilist_api_url, session=http_session),
        )
    )
    # One live public catalog per franchise. Misses stay honest — no dead-host chain.
    genshin = GenshinCatalogClient(
        base_url=config.genshin_api_base,
        asset_base=config.genshin_asset_base,
        session=http_session,
    )
    warhammer40k = Warhammer40kCatalogClient(
        base_url=config.warhammer40k_api_base,
        session=http_session,
    )
    starrail = StarRailCatalogClient(
        base_url=config.starrail_api_base,
        asset_base=config.starrail_asset_base,
        session=http_session,
    )
    catalogs = CatalogRegistry((genshin, warhammer40k, starrail))
    # One live public Steam host (store.steampowered.com). No API key; misses stay honest.
    steam = SteamStoreClient(base_url=config.steam_store_base, session=http_session)
    steam_news_client = SteamNewsClient(
        base_url=config.steam_store_base, session=http_session
    )
    steam_news_tool = SteamNewsTool(steam, steam_news_client)
    # Public MVS-Index reads on the shared Docker network. No stock DB, no collection.
    stock_client = StockApiClient(base_url=config.stock_api_url, session=http_session)
    stock_tool = StockTool(stock_client)
    web = DuckDuckGoSearch(session=http_session)
    watches = PostgresWatchTaskRepository(sessions)
    work_items = PostgresWorkItemRepository(sessions)
    deletable = PostgresDeletableMessageRepository(sessions)
    privacy = PrivacyService(
        users,
        facts=facts,
        messages=messages_repo,
        summaries=summaries,
        watches=watches,
        work_items=work_items,
        pending=pending,
        ops=ops,
        moderation=moderation,
        chats=chats,
        deletable=deletable,
        gaps=gap_rows,
    )
    gap_notes = GapNoteService(gap_rows, users, config)
    recall = RecallService(messages_repo, facts, summaries, users)
    memory = MemoryService(facts, pending, PydanticSensitivityAgent(models), chats)
    persona = PersonaBuilder(rules, menu, stickers)
    steam_news_board = SteamNewsPickerService(
        pending, steam_news_tool, messages_repo, gaps=gap_notes
    )
    translator = PydanticTranslateAgent(models)
    docs = DocsPublishService(
        config,
        TelegraphClient(api_base=config.telegraph_api_base, session=http_session),
        diagrams=DocsDiagramService(MermaidImageClient(session=http_session)),
        store=PostgresTelegraphDocsRepository(sessions),
    )
    # Size-capped disk cache for catalog/poster bytes (Telegram file_id is primary).
    image_cache = ImageDiskCache(Path("data/image_cache"), session=http_session)
    catalog_browse = CatalogBrowseService(
        pending,
        catalogs,
        warhammer=warhammer40k,
        genshin=genshin,
        translator=translator,
        metrics=metrics_recorder,
        cache=CatalogBrowseCache(),
        primarch_images=Gallery40kImageClient(session=http_session),
    )
    melvoice_channel = MelvoiceChannelClient(session=http_session)
    picker = AnimePickerService(
        pending,
        anime,
        translator,
        messages_repo,
        steam_news=steam_news_board,
        melvoice_channel=melvoice_channel,
    )
    menu_board = MenuService(menu, pending, config)
    ops_service = OpsService(ops, config, chats)
    poll_service = PollService(
        pending,
        messages_repo,
        PydanticPollDrafter(models),
    )
    watch_service = WatchService(
        watches,
        pending,
        PydanticResearchAgent(models),
        anime=anime,
        web=web,
        users=users,
        ops=ops_service,
    )
    work_service = WorkService(work_items, users, chats, pending=pending)
    work_reminder_service = WorkReminderService(work_items, users, chats)
    reports = ReportService(
        moderation=moderation,
        users=users,
        chats=chats,
        pending=pending,
        config=config,
        triage=PydanticTriageAgent(models),
        privacy=privacy,
    )
    # «Аналіз Юко» exists only with a reply model; dealing itself never calls one.
    analysis_enabled = bool(config.chat_model)
    tarot_deck = TarotDeck()
    tarot_spread = TarotSpreadService(
        pending=pending, deck=tarot_deck, analysis_enabled=analysis_enabled
    )
    tarot_analysis = (
        TarotAnalysisService(
            PydanticTarotAnalysisAgent(models),
            spreads=tarot_spread,
            pending=pending,
            messages=messages_repo,
            guard=TarotAnalysisGuard(tarot_deck.cards()),
        )
        if analysis_enabled
        else None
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
        melvoice_channel=melvoice_channel,
        catalogs=catalogs,
        steam=steam,
        web=web,
        embedder=_Embedder(models),
        picker=picker,
        steam_news=steam_news_board,
        steam_news_tool=steam_news_tool,
        stock_tool=stock_tool,
        catalog_browse=catalog_browse,
        tarot_spread=tarot_spread,
        tarot_cover=TarotFollowUpCover(tarot_spread.reader, TarotCardMentions(tarot_deck.cards())),
        ops=ops_service,
        watch=watch_service,
        work=work_service,
        reports=reports,
        polls=poll_service,
        gaps=gap_notes,
        metrics=metrics_recorder,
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
        gaps=gap_notes,
        search_take=PydanticSearchTakeAgent(models) if config.chat_model else None,
    )
    callback_service = CallbackService(
        pending,
        memory,
        privacy,
        users,
        menu=menu_board,
        picker=picker,
        steam_news=steam_news_board,
        catalog_browse=catalog_browse,
        catalog_busy=CatalogBrowseBusyLock(),
        watch=watch_service,
        polls=poll_service,
        tarot_spread=tarot_spread,
        tarot_analysis=tarot_analysis,
        turns=turns,
        work=work_service,
    )
    summary_service = SummaryService(
        messages_repo,
        summaries,
        PydanticSummarizer(models),
        users,
        embedder=models,
    )
    retention_service = RetentionService(
        messages_repo,
        summaries,
        pending,
        PostgresRetentionRepository(sessions),
        summary_service,
        gaps=gap_rows,
    )
    scheduler = Scheduler(
        watch_service,
        ops=ops_service,
        summaries=summary_service,
        retention=retention_service,
        gaps=gap_notes,
        metrics_retention=metrics_retention,
        work_reminders=work_reminder_service,
    )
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
        catalogs=catalogs,
        steam=steam,
        steam_news=steam_news_client,
        stock=stock_client,
        chats=chats,
        users=users,
        identity=identity or BotIdentity(id=0, username=""),
        menu_board=menu_board,
        picker=picker,
        steam_news_board=steam_news_board,
        catalog_browse=catalog_browse,
        tarot_spread=tarot_spread,
        ops=ops,
        ops_service=ops_service,
        reports=reports,
        watches=watch_service,
        work=work_service,
        work_reminders=work_reminder_service,
        polls=poll_service,
        gaps=gap_notes,
        scheduler=scheduler,
        summaries=summary_service,
        retention=retention_service,
        metrics_recorder=metrics_recorder,
        metrics_retention=metrics_retention,
        stats=stats,
        docs=docs,
        image_cache=image_cache,
        http_session=http_session,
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
    dispatcher["catalogs"] = runtime.catalogs
    dispatcher["steam"] = runtime.steam
    dispatcher["menu_board"] = runtime.menu_board
    dispatcher["picker"] = runtime.picker
    dispatcher["ops"] = runtime.ops
    dispatcher["config"] = runtime.config
    dispatcher["reports"] = runtime.reports
    dispatcher["watch"] = runtime.watches
    dispatcher["work"] = runtime.work
    dispatcher["polls"] = runtime.polls
    dispatcher["privacy"] = runtime.privacy
    dispatcher["ops_service"] = runtime.ops_service
    dispatcher["chats"] = runtime.chats
    dispatcher["stats"] = runtime.stats
    dispatcher["docs"] = runtime.docs
    dispatcher["image_cache"] = runtime.image_cache
    dispatcher["tarot_spread"] = runtime.tarot_spread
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


def make_bot(config: ConfigLoader) -> Bot:
    return Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
