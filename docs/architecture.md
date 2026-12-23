# Yuko architecture (code on `main`)

Living map for humans and coding agents. Prefer this file over older planning notes when they disagree with the tree. Update it when a boundary or composition-root wire changes — not when every leaf file moves.

What Yuko can do today (commands, menus, lookups, moderation, memory, café, tarot menu and spreads) is listed in [`capabilities.md`](capabilities.md). `/capabilities` publishes that file to Telegraph in any chat. Update that file in the same change that alters user-visible behavior.

## Product intent

- **Yuko** is a multi-chat anime café Telegram bot (Ukrainian + English).
- Milder persona in groups, freer in DMs. Group tone is PG-17 (bolder than PG-13, not explicit). DMs may use unrestricted adult tone when the user steers; group replies stay on the group rail.
- Café voice stays light and funny (sometimes flirty); public auto-moderation is rare — hard line for spam/abuse/bots only.
- Group model replies may use a trailing emoji, but a smiley is never required. Consecutive group replies do not reuse the same trailing emoji: omit it or pick a different one (`domain/reply_style.py`). The persona prompt states that rule; the turn pipeline drops a repeated closer before send.
- Short questions and short reactions get a brief take (`domain/reply_length.py`). In groups, ordinary chat stays brief too: a short answer, a light joke or light flirt when it fits, then stop. A joke or tease in the room gets that tone back, not a lecture or a stacked apology. A real request can still get a fuller answer. Group replies stay PG-17 and on the asked topic. A news, vote, or award claim that this turn's live results did not return is dropped (`domain/news_claim.py`). Do not invent legal or news facts.
- In groups, who a line is for is decided once (see [Reply gate and turn admission](#reply-gate-and-turn-admission)). A short nameless follow-up from the person she just answered still reaches her; a line that names, @mentions, or replies to another member never takes an unnamed path.
- A flirt inside her presence window answers from a tiered PG-17 café pool (`services/cafe_flirt.py`), not a new model call: a compliment gets a warm flirt back, a bold come-on gets a tease, and an explicit line gets the café-rules refusal. The picker skips the lines that chat heard recently (`ReplyClock`). The same tease again, or another flirt within **3 minutes** of her last flirt answer in that chat, stays silent. A real ask in that window (catalog menu, her name, a reply to her) still gets the normal reply. An unnamed flirt with no open window stays silent, because in a group «ти» is usually someone else. Named, mentioned, and reply-to-bot flirts stay on the reply model.
- There is no unsolicited swear remark; café swearing is punctuation, and hard abuse stays on the blocklist nudge and `/report`. A line spoken to the room with an obvious Ukrainian miss (missing labial apostrophe, or `-тся` instead of `-ться`) may get one short Ukrainian hint (`services/cafe_aside.py`). It needs positive Ukrainian evidence (і / ї / є / ґ and no Russian letters or function words) and skips quotes and forwards. `ReplyClock` caps it to one per chat every **6 hours** and one per person per **24 hours**. DMs stay on the ordinary reply path.
- Hard auto-nudges stay one short café line (UA-first pool, light recent-chat flavor, optional shy / warn-light / clown sticker); 30-minute per-user cooldown still applies.
- Durable state is **chat-scoped** (personal state is chat + user).
- Important closed discussions become chat-scoped summaries (`domain/discussion.py`, `services/summaries.py`). An important open group talk that involves Yuko (`domain/group_talk.py`) gets a running summary that updates while people are still talking with her. Ambient greetings stay out. Later gated turns load those summaries through recall.
- Postgres is the production store. The pre-rewrite SQLite bot was removed; its data can still be imported once (`yuko/importer/`).

## Entrypoint

One process: `python -m yuko.main` (Docker image `CMD` and Compose `command`). Store: Postgres via SQLAlchemy async + asyncpg; Alembic runs on startup.

The pre-rewrite SQLite + LangGraph bot (`main.py`, `agent/`, `handlers/`, `services/`, `config.py`, `persona.py`) is gone. `tests/test_entrypoint.py` fails CI if any of those paths return, if the image `CMD` stops running `yuko.main`, or if the Dockerfile copies them.

## Stack defaults (rewrite)

- **Python 3.13** with the GIL (`requires-python = ">=3.13,<3.14"`). Docker and CI match.
- **aiogram ≥ 3.34** — Telegram handlers under `yuko/telegram/`.
- **PydanticAI** (`pydantic-ai-slim[openai]`) — model calls and validated outputs under `yuko/agents/`.
- **Application services** (`yuko/services/`) own the turn pipeline, commands, watch jobs, reports, retention.
- **SQLAlchemy 2 async + asyncpg + Alembic** — repositories in `yuko/repositories/`; migrations in `yuko/db/migrations/`.
- **One injected config** — `yuko.settings.ConfigLoader` (built once at startup from env). No hardcoded admin/chat IDs in the rewrite.
- **OpenAI** — default chat, classify, and translate model `gpt-6-luna` (reasoning effort `none` for Telegram latency and Chat Completions function calling); embeddings `text-embedding-3-small`. Model names are settings.
- **Model time budget** — `ModelClient` owns the single `AsyncOpenAI` client (shared with the PydanticAI provider) with a per-request timeout (`MODEL_TIMEOUT_SECONDS`, default 25 s) and a retry cap (`MODEL_MAX_RETRIES`, default 1). Every agent in `yuko/agents/` runs through `ModelClient.run`, which wraps the whole run (retries and tool calls included) in `asyncio.timeout(AGENT_DEADLINE_SECONDS)` (default 45 s); embeddings get the same deadline. A deadline raises `TimeoutError`, and callers already degrade on any model error (reply → `FALLBACK` copy, vibe → `chill`, intent → `none`, translate → original text). This bounds how long one turn can hold the per-chat `ChatTurnLock`.
- **Integrations** — Anime lookup (AniList GraphQL), franchise catalogs (Genshin via Project Amber `gi.yatta.moe`; Warhammer 40k via Wahapedia 11th-edition CSV; Honkai: Star Rail via Project Yatta `sr.yatta.moe`), Steam game lookup (`store.steampowered.com` storesearch + appdetails, no API key), Steam news (official per-app store RSS, no API key), DuckDuckGo (search), ffmpeg keyframes (video) under `yuko/integrations/`. A direct search ask («погугли» / google / пошукай) always runs DuckDuckGo; a follow-up «Погугли» uses the recent chat topic. Current-info asks such as «останні відкриття» also search. A short lore check («Ну перевіряй», «перевір це», «Юко, ну перевіряй») searches the replied lore or the recent topic on the web, not Steam. Franchise titles stay off Steam unless the ask names Steam. The reply must stay grounded in those results and must not treat conspiracy or unverified claims as confirmed.
- **Ambiguous-name tools** — for “tell me about X” / unclear entity (`entity_lookup`), `EntityLookupChain` tries an exact franchise catalog name, then Steam, then a weaker franchise token/substring hit, then anime → web, and stops on the first solid hit. Memory embeddings stay for user prefs/facts only (no catalog vector DB).

Dependency ranges live in **`pyproject.toml`**. Docker/CI install the pinned **`requirements.txt`** (`pip-compile` output). There is no `project.toml`.

## Layers (rewrite)

Dependencies point inward. Document **boundaries**, not every file under a package.

```mermaid
flowchart TB
  subgraph presentation ["Presentation — yuko/telegram"]
    H[handlers / middleware]
    P[presenters / delivery]
  end
  subgraph application ["Application — yuko/services"]
    S[turn / commands / callbacks / watch / …]
  end
  subgraph domain_layer ["Domain — yuko/domain"]
    D[dataclasses / enums — no I/O]
  end
  subgraph adapters ["Adapters"]
    R[repositories — Postgres SQL]
    A[agents — PydanticAI model I/O]
    I[integrations — HTTP / media / ModelClient]
  end
  H --> S
  H --> P
  S --> D
  S --> R
  S --> A
  S --> I
  R --> D
  A --> D
  I --> D
```

| Layer | Package | Owns | Must not |
|---|---|---|---|
| **Presentation** | `yuko/telegram/` | aiogram handlers, middleware, presenters, send/delivery | Business rules, SQL, model prompts |
| **Application** | `yuko/services/` | Turn pipeline, commands, callbacks, browse, metrics, `/docs` publish, scheduler | Import aiogram types; raw SQL |
| **Domain** | `yuko/domain/` | Plain dataclasses/enums (`turn`, `catalog_browse`, `metrics`, `view`, `addressing`, …) | I/O of any kind |
| **Adapters** | `repositories/`, `agents/`, `integrations/` | Postgres, PydanticAI, external HTTP/media (incl. Telegraph and Mermaid PNG hosts) | Call each other sideways into handlers |

**Boundary rule:** handlers depend on services; services depend on repository protocols, agent facades, and clients. Layers below handlers should not import aiogram types.

## Reply gate and turn admission

- **Name match** — `domain/addressing.py` (`BotAddress`, shared instance `YUKO`) is the one word-boundary matcher for her name forms (Юко, Юка, Юкочко / Юкочка and case forms, Yuko, Youko) and for `@handle` in text. `services/gate.py` uses it in `decide` (reason `name`) and `addresses_bot`, and to strip name noise before report hints. «Йоко» / «Yoko» are not name forms. The older per-module `_BOT_NAME_NOISE` strip regexes (catalog browse, tarot, polls, Steam…) only clean text and still carry their own lists.
- **Addressee** — `domain/addressee.py` (`AddresseeResolver`, shared instance `ADDRESSEE`, no I/O) classifies a group line as `yuko`, `other_member`, or `room`, with the strongest signal. Precedence: reply to her, @mention of her, her name; then a reply to, @mention of, or comma-vocative for another member («Оль, …», «…, Петре?»); then a call to the whole room («всім», «вас усіх»); then a short follow-up (at most 12 words) while her presence window with this person is open. A reply to the forum topic's opening message, or to one's own message, is not a reply to another member. `services/gate.py` `decide` asks once: `yuko` signals open the gate (reasons `reply` / `mention` / `name` / `follow_up`, or `flirt` for a flirt follow-up); named catalog, tarot, and poll asks open on their own phrase match; `other_member` closes every remaining path (reason `other_member`); `room` lines can still hit directed keywords or a grammar hint.
- **Presence window** — `services/presence.py` (`ConversationPresence`, process memory, per chat + thread + person). `TurnService` opens it after a group reply to a direct address and spends one follow-up after each follow-up or flirt answer. It closes after **2 minutes** without a reply from her or after **3** follow-ups. `TurnService` takes it as an optional collaborator next to `ReplyClock` and builds a default one.
- **Admission port** — `services/admission.py` defines `TurnAdmission.open(request, *, reply_media=True) -> request`. `TurnService.handle(request, admission=…)` calls it once, right after the gate opens (or when an open pending prompt is answered). Moderation, flood, privacy opt-out, and a closed gate return before it. `reply_media=False` keeps only the message's own media (`MessageMedia.own`). `SilentAdmission` is the pass-through default.
- **Telegram admission** — `telegram/admission.py` (`TelegramReplyAdmission`) implements the port: private draft, then the `TypingIndicator` loop, then vision media. The handler wraps `turns.handle` in it so typing always stops. `telegram/media.py` `MessageMedia` downloads on first `load()` only; `RecentMediaCache` keeps that lazy handle per chat, so a silent photo costs no download until a later answered «на фото ти» needs it.

Other packages: `settings.py` (one `ConfigLoader`), `db/` (engine + Alembic), `importer/` (SQLite → Postgres cutover), `i18n/` + `data/` (strings and static menu/sticker data).

## Composition root

Startup and wiring are split on purpose:

| Piece | Role |
|---|---|
| `yuko/main.py` | Process entry: load config → engine/pool → Alembic → `build_runtime` → poll + scheduler; registers Bot session middlewares (`RetryAfterMiddleware`, `DepartureMiddleware`) |
| `yuko/app.py` | **Composition root**: construct repositories, integrations, services, inject them into `RewriteRuntime`, build the aiogram dispatcher |

```mermaid
flowchart LR
  ENV[env / ConfigLoader] --> MAIN["yuko.main.run"]
  MAIN --> APP["app.build_runtime"]
  APP --> RT[RewriteRuntime]
  RT --> DISP["build_dispatcher"]
  DISP --> TG[Telegram poll]
  RT --> SCH[Scheduler]
```

`build_runtime` is the only place that should `new` shared process-local collaborators (browse cache, browse busy lock, tarot deck, tarot spread, tarot analysis, tarot follow-up cover, metrics recorder, operator gate, catalog clients, outbound HTTP session, …) and pass them in. Handlers read collaborators from the dispatcher; they do not construct them.

**Outbound HTTP:** `integrations/http_session.create_outbound_session` builds one keep-alive `aiohttp.ClientSession` (bounded connector + DNS cache). It is injected into AniList, franchise catalogs, Steam store/news, DuckDuckGo, Gallery40k (Primarch portraits), Fandom pageimages helper, Telegraph, Mermaid PNG hosts (mermaid.ink / Kroki), and `ImageDiskCache`, then closed in `yuko.main.close_runtime`. Clients still accept `session=None` for tests (ephemeral session per call). When a `MetricsRecorder` is passed in, `OutboundHttpSession` wraps that session and records each `get` / `post` / `head` (counts, latency including body read, HTTP ≥400 and transport errors) without awaiting Postgres.

Bot session middlewares (registered in `yuko.main` after runtime exists): **`RetryAfterMiddleware`** (inner) sleeps on Telegram 429 `retry_after` with a retry cap; **`DepartureMiddleware`** (outer) notes send failures that look like the bot left a chat — it does not treat flood-control `TelegramRetryAfter` as departure.

Compose sets `DATABASE_URL` to the in-stack `postgres` service.

## Catalog browse + cache

Reusable café UX: named set → inline menu → photo + short sourced blurb → **Далі** / **Меню**. Ask → parse the browse phrase and open the menu before recall, vibe, or intent (no LLM reply). New sets plug in as providers on `CatalogBrowseService`, not Warhammer-only forks. In groups, a named-set catalog ask (`looks_like_catalog_browse`) opens the reply gate without @ or «Юко»; bare «меню» stays silent. An empty live set still returns the honest empty-menu copy.

| Module | Responsibility |
|---|---|
| `domain/catalog_browse.py` | Ask parsing, set/card shapes — no I/O |
| `services/catalog_browse.py` | Load set, build menu/card screens, pending callbacks |
| `services/catalog_browse_cache.py` | **Injected** in-process TTL store for built `CatalogBrowseSet` + menu `Screen` |
| `services/catalog_browse_busy.py` | **Injected** per-session busy gate; second Далі/Меню/pick → toast only |
| `integrations/image_disk_cache.py` | **Injected** size-capped disk cache for portrait bytes (`data/image_cache`) |
| `telegram/presenters/callback_delivery.py` | Prefer ops `file_id` → disk bytes → URL; persist `file_id` after edit/send |

**`CatalogBrowseCache` is its own module**, constructed once in `app.build_runtime` and passed as `cache=` into `CatalogBrowseService`. It is not a module-global dict and not a bag other services mutate. Keys are `chat_id` + `set_id` + `language` + `thread_id` (default TTL 1h). Redis is out of scope: café session reuse inside one bot process is enough; process restart → cold miss.

**`CatalogBrowseBusyLock`** is likewise injected at the composition root (not a global). While a catalog callback is in flight, further taps get «Чекай…» / «Wait…»; the lock releases after Telegram delivery so double-taps do not queue a photo train.

**Media delivery:** catalog taps answer the callback **before** load/send (spinner stops). Telegram `file_id` in `media_files` is the primary reuse path (including after successful `editMessageMedia`). `ImageDiskCache` (default 64 MiB total / 5 MiB per file) backs URL failures and warm re-uploads.

```mermaid
flowchart TB
  ASK[UA/EN browse ask] --> TURN[TurnService]
  CB[callback Далі/Меню/pick] --> CBSVC[CallbackService]
  CBSVC --> BUSY[CatalogBrowseBusyLock]
  TURN --> BROWSE[CatalogBrowseService]
  CBSVC --> BROWSE
  BROWSE --> CACHE[CatalogBrowseCache]
  BROWSE --> CAT[CatalogRegistry / providers]
  BROWSE --> MET[MetricsRecorder]
  BROWSE --> PENDING[pending_actions repo]
```

Live sets today: Primarchs (`warhammer40k:primarchs`), Genshin characters (`genshin:characters`), Tarot Major Arcana (`tarot:cards`). Portrait/egress quirks stay under [Live UX / ops debt](#live-ux--ops-debt-pointer).

Tarot spreads (`domain/tarot.py`, `services/tarot.py`) deal from the same `TarotDeck` (`yuko/data/tarot.py`). The full 78-card 1909 Rider–Waite–Smith faces live under `yuko/data/tarot/` (public domain; source and license in `SOURCE.md`). `/taro` is the public slash path for the same default three-card deal (see [`/taro`](#taro-any-chat)). The seed (`spread_seed`) is SHA-256 of the asking message's identity (`chat_id:message_id`) plus the question text — the replied-to message text when the ask is a reply, otherwise the ask — so every new ask deals a new spread, while re-dealing the same request is reproducible. The digest seeds a shuffle and each card's side. Paging never re-deals: the pager reads the cards stored in its `tarot_spread` pending action. Default deal is three cards (Past / Now / Next); «одна карта» deals one. A three-card spread is **one** photo message. Each page is a `TarotPage` built from one `DealtCard`: the photo path, media cache key (`tarot:<key>`), title, one-line meaning and slot reading all come from that card, and the pager callback returns that same page, so photo and caption cannot diverge. The same «Разом:» synthesis sits under every page. Inline **Попередня** / **Наступна** and the position names flip that message in place (`editMessageMedia`); callbacks are bound to that spread's `message_id` and stay public in any chat. The synthesis is deterministic from the dealt cards (`yuko/data/tarot_reading.py`). A one-card ask stays one photo with «Ця карта:» and no three-card pager. Group copy stays brief.

Reversed cards read their own line from `yuko/data/tarot_reversed.py` (`REVERSED_MEANINGS`, one UA/EN pair per deck key; a test keeps it complete). When the ask carries a question, `tarot_question` (domain, no I/O) cuts it out of the ask or the replied-to message (from the first question word outside the deal phrase, or a clause ending in «?»; yes/no for «чи» or an English auxiliary at a clause start). Reading text lives in `services/tarot_reader.py` (`TarotReader`, no I/O); `TarotSpreadService` owns dealing, pending actions, and the pager. `answer_for` reads all three cards: a yes/no verdict, or the last card's lean, the three holds, and its step. `ANSWER_TONE_PACE` and `_STEP_PACES` give each tone and step a `Pace`; on a clash (`paces_clash`) the lean falls back to `PACE_LEAN_*`, so tone never contradicts step. With a question, the summary drops its step. `_theme` compares motifs and sides. `TarotQuestion.collective` (place or group cue, no first or second person) selects impersonal frames and a closing mood line. The question rides in the pending payload so flips keep the answer.

**Spread reply context.** `OutgoingMessage.reply_context` carries `history_text`; `record_sent_reply` stores it (cap 2000) and sets `bot_messages.full_text`. The turn loads it as `RepliedBotMessage` (`domain/replied.py`). `RecallService` puts that cue into the prompt once; `respond` does not append it again. When `whole`, admission skips the replied photo, the cue names it the whole message, and `ReplyLengthPolicy` skips the brief clip.

**Spread follow-up cover.** For a reply to a spread, `TarotSpreadService.spread_for_message` reads the deal (`find_for_prompt`). `respond` adds a cue with every card label. `_cover_dealt_spread` (injected `TarotFollowUpCover`, `services/tarot_follow_up.py`) checks the text with `TarotCardMentions` (`services/tarot_guard.py`, shared with `TarotAnalysisGuard`): every dealt title, no other. A miss gets one retry naming what was missing; a second miss sends `TarotReader.recap` (labels plus template answer). It never re-deals.

**Analysis button.** With a chat model configured, `build_runtime` sets `analysis_enabled` on `TarotSpreadService` (button verb `a` on three-card pagers) and builds `TarotAnalysisService` with an injected `TarotAnalyst` (`agents/tarot_analysis.py`), the spread service, pending and message repositories, and `TarotAnalysisGuard`. `CallbackService` routes the verb to it. It checks the message binding, toasts when `analysis` is cached or a call is in flight, and runs the analyst under a 12 s timeout. A guard reject or failure returns a retry toast. Success returns `CallbackOutcome.reply`; `deliver_reply` sends it, then awaits `settle(sent_id)`, which alone writes the cache (`merge_payload`), history, and `bot_messages`. «Карта дня» (`TarotSpreadAsk.daily`) seeds with `daily_seed(user_id, Kyiv date)` instead of the message, so it is stable per person per day; the service takes an injectable clock. `RecentGroupDeals` (in-process, per chat and user, `GROUP_REPEAT_WINDOW` = 2 min) turns a group repeat into a short text line (`TarotSpreadView.repeat`). Every deal also returns `history_text`: all cards with slot, side and meaning, «Разом:», and the answer, as plain text. `TurnService.remember_tarot_spread` writes it to chat history for both phrase asks and `/taro`, so follow-up model turns see the real cards.

## Operator command gate

`/stats` uses `services/operator_gate.py` (`MaintenanceOperatorGate`): `ADMIN_IDS` and `chat_id == MAINTENANCE_CHAT_ID`. Any other chat, including moderation and café, stays a silent drop. The composition root builds one gate and injects it into `StatsService`.

Slash commands ignore a `/cmd@username` that does not match the running bot from `getMe`. Bare `/cmd` and `/cmd@` plus the live username still run. Operator `/stats` is the exception: a maintenance admin who addresses another username gets a short hint to resend `/stats` for the live bot. Other chats and non-admins stay silent.

## Metrics package

Operator `/stats` (no Prometheus). Hot-path timing writes samples; the scheduler rolls them up.

| Module | Responsibility |
|---|---|
| `domain/metrics.py` | `MetricName`, sample/aggregate shapes, retention constants |
| `repositories/metrics.py` | SQL for samples / minute / hourly |
| `services/metrics/recorder.py` | Non-blocking queue → Postgres samples |
| `services/metrics/timing.py` | `span` / `timed` (talks to `SampleSink` only) |
| `services/metrics/retention.py` | Age TTL + minute/hour downsample |
| `services/metrics/stats.py` | Maintenance gate + load the display window |
| `services/metrics/render.py` | Telegram HTML table for that window (UA default) |
| `integrations/http_metrics.py` | Classify outbound URLs; meter the shared session |

Wired in the composition root: `MetricsRecorder`, `MetricsRetentionService`, `StatsService`, `MaintenanceOperatorGate`. Catalog browse records `catalog_browse.menu` / `catalog_browse.card` through the injected recorder. The shared outbound session records `api.*` samples (AniList, Steam, DuckDuckGo, Gallery40k, Fandom, Telegraph, franchise catalogs, image fetches) through the same recorder.

## Docs publish (`/docs`, `/capabilities`)

| Module | Responsibility |
|---|---|
| `integrations/telegraph.py` | Thin Telegraph HTTP client (`createAccount` / `createPage` / `editPage`) |
| `integrations/mermaid_images.py` | Public PNG URLs for Mermaid (mermaid.ink, then Kroki) after a PNG fetch check |
| `services/docs_mermaid.py` | Extract and fingerprint Mermaid fences from published Markdown |
| `services/docs_diagrams.py` | Markdown diagrams → verified image URLs |
| `services/docs_markdown.py` | Repo Markdown → Telegraph Node arrays; Mermaid → `figure`/`img` when a URL exists |
| `services/docs_publish.py` | Disk read + diagram URLs + edit-or-create for `DOC_CATALOG` (`architecture`: `en`; `capabilities`: `uk` default, `en`). Unknown language falls back to the doc's first variant |

Wired in the composition root as `DocsPublishService`, with `TelegraphClient` on the shared outbound HTTP session. Always re-reads the catalog file from disk so deploys that change `docs/architecture.md`, `docs/capabilities.uk.md`, or `docs/capabilities.md` show up on the next `/docs` or `/capabilities`. The Docker image must include `docs/` (see Dockerfile); Compose only bind-mounts `./data`, so host `docs/` is not visible otherwise. Each catalog id and language variant keeps its own Telegraph path.

## Config surface (rewrite)

Required env: `BOT_TOKEN`, `OPENAI_API_KEY`, `DATABASE_URL` (Compose-provided), `ADMIN_IDS`, `MODERATION_CHAT_ID`, `MAINTENANCE_CHAT_ID`, `ALARM_CHAT_ID`.  
`FEEDBACK_CHAT_ID` defaults to `MAINTENANCE_CHAT_ID`. Repeated honest gaps (catalog/Steam miss, English-only news asked in Ukrainian, repeated asks to add a capability) post a few short Ukrainian lines with a count and gap type to `FEEDBACK_CHAT_ID`. That is not moderation Support. The job does not change code, prompt rules, or deploy.  
Optional Telegraph for `/docs` and `/capabilities`: `TELEGRAPH_ACCESS_TOKEN`, `TELEGRAPH_DOCS_PATH` (stable architecture `editPage` path), `TELEGRAPH_CAPABILITIES_PATH` (stable Ukrainian capabilities `editPage` path, the default page), `TELEGRAPH_CAPABILITIES_EN_PATH` (stable English capabilities `editPage` path), `TELEGRAPH_AUTHOR_NAME` (default `Yuko`), `TELEGRAPH_API_BASE` (default `https://api.telegra.ph`). Without token/path the bot creates an account and page per process.  
**Only numeric Telegram IDs matter**; chat display names are irrelevant to config.

## Discussion memory

The scheduler still runs summaries about every five minutes. A topic no longer waits for 80 stored lines. `SummaryService` looks at lines that have left the 30-line live window, or at a topic that has been quiet for 10 minutes, splits idle gaps, and writes a closed summary only when a stretch has enough non-chatter talk. Separately, `GroupTalkMemoryPolicy` marks an open group talk as memorable when people addressed Yuko or she already replied, and the stretch has enough non-chatter substance. That open talk is stored as a running `chat_open` summary and updated as the talk continues, so later turns still have it after the live window moves on, even before the talk is fully closed. When the talk closes, the running row is finalized as a normal chat summary. Chatter-only traffic, including greetings aimed at her, stays out. Retention uses the same importance gate before raw messages expire. Summaries stay scoped to `chat_id` + `thread_id`. Ukrainian talks stay Ukrainian. Recall puts up to five of them into the later-turn prompt; embeddings rank them when present, otherwise recency wins. Facts stay a separate path and are written only when the reply model emits remember candidates.

## Tests and ops

- `tests/yuko/` — rewrite (needs Postgres `DATABASE_URL`).
- `tests/test_entrypoint.py` — single-entrypoint guard (no Postgres).
- CI: `.github/workflows/ci.yml` (Python 3.13 + Postgres 16 + `requirements.txt`).
- Image publish: `.github/workflows/docker-publish.yml` → Docker Hub `oleksandrtretiak/anime-bot`.
- OVH test deploy: `.github/workflows/deploy-ovh.yml` — after a successful Docker Publish of a push to `main`, wait for that commit’s Hub SHA tag, then SSH-pull it onto the test VPS; `workflow_dispatch` remains. No feature flag: SHA-pinned, Environment `ovh-test` holds the SSH secrets, manual dispatch needs `confirm_target=ovh-test`. A run that cannot deploy fails rather than skipping, so green means deployed. Not DigitalOcean production.
- Local/VPS stack: `docker-compose.yml` (service `yuko` + `postgres`).

## Chat-lifecycle alarms (rewrite)

Alarm chat (`ALARM_CHAT_ID`) gets membership events (added/left/kicked/rights) and anomalous reappearance: a chat marked `left`/`kicked` that starts receiving messages again without a join update. Missing `chats` rows are bootstrapped silently on first message (cold DB is not a “bot detected” incident). Alarm text includes chat id, title, type, and a Telegram deep link (`t.me/c/…` for `-100…` chats, otherwise `tg://openmessage` with chat_id + message_id when known).

Automatic join/bot checks (Telegram practice: `User.is_bot`, `new_chat_members`, admin `chat_member`, `chat_join_request`):
- Another bot joining (`new_chat_members` or `chat_member`) → alarm. Yuko herself is skipped.
- A bot `chat_join_request` → alarm, and decline when the bot has invite rights.
- A burst of human joins (8 in 60s) → alarm. A join burst is not greeted.
- An ordinary single human join gets a short Ukrainian café hello. Bot joins, Yuko’s own join, and staff chats stay without that greeting. A join never opens a Support case.
- A delivered message from another bot → ignored, alarm. Yuko does not chat with other bots.
- `chat_member` needs the bot to be a group admin; service-message joins still cover the default case. The same person is greeted once if both updates arrive.

## Quiet café gestures (rewrite)

- A hello or a thanks gets one free `setMessageReaction` (🤗 / 🙏). Those are allowed `ReactionTypeEmoji` values.
- Other messages stay without a reaction. Commands, bot messages, opted-out users, and staff chats are skipped.

## Operator `/stats` (maintenance)

- `/stats` is operator-only: `ADMIN_IDS` inside `MAINTENANCE_CHAT_ID`. Gate: [Operator command gate](#operator-command-gate). Module map: [Metrics package](#metrics-package). Bare `/stats` from that admin in Maintenance replies with the metrics window.
- Retention: raw → **minute** (~90s), minutes keep **48h** → **hourly**, hourly keep **14 days**. A raw-row cap is only an emergency backstop.
- Display: last 6h handlers / LLM / external tools / catalog browse / outbound HTTP (`n`, errors, `p50`, `p95`, `max`). Layout is a monospace `<pre>` table with 🟢 / 🟡 / 🔴 marks (Telegram cannot color text). Ukrainian by default; English when the admin language is English. Large latencies render as seconds. Retention copy stays on short unbroken lines.

## `/docs` and `/capabilities` (any chat)

- Available in any chat, including café, moderation, maintenance, and DMs. No `ADMIN_IDS` or `MAINTENANCE_CHAT_ID` check.
- `/docs` reads `docs/architecture.md`. `/capabilities` reads `docs/capabilities.uk.md` (Ukrainian, default) or `docs/capabilities.md` (English). `CommandService.reference_language` (`services/language.reference_language`) picks English only for `/capabilities en` or a saved `/language en`; Telegram's `language_code` alone does not switch the page. The publish-failure reply uses the same language. Both re-read disk on every call (fresh after deploy), publish via the same Telegraph path (`integrations/telegraph.py` + `services/docs_publish.py` + `services/docs_markdown.py`), and reply with a plain `telegra.ph` URL (Instant View / page — not a Mini App).
- Prefer `editPage` when `TELEGRAPH_ACCESS_TOKEN` is set together with `TELEGRAPH_DOCS_PATH` (`/docs`) or `TELEGRAPH_CAPABILITIES_PATH` / `TELEGRAPH_CAPABILITIES_EN_PATH` (`/capabilities` Ukrainian / English); otherwise create a page (token/path remembered in-process). Edit failure falls back to create. The three pages stay separate.
- Mermaid fences stay source in this file for GitHub. `/docs` asks mermaid.ink (Kroki if needed) for a PNG and embeds that HTTPS image on the Telegraph page. Telegraph does not run Mermaid. A render miss leaves the fence as a `pre` block.

## `/taro` (any chat)

- Available in any chat, including café, moderation, maintenance, groups, and DMs. No `ADMIN_IDS` or `MAINTENANCE_CHAT_ID` check.
- Deals the same hash-seeded three-card spread as «Розклади карти таро»: one photo message with Past / Now / Next paging, short Ukrainian meanings by default, and the «Разом» synthesis always on the caption. English copy is used only when the saved or DM language is English.
- Each `/taro` deals a new spread keyed to that command message. A reply plus `/taro` reads the replied-to message as its question, same as the phrase ask. Phrase asks stay on the turn pipeline and use the same deal, photos, flip menu, and «Разом» (`parse_tarot_spread_ask`; lore questions and «картинки» stay out). The matcher tokenizes the ask and needs a spread or request word next to the tarot noun (`таро` / `tarot`), on either side, with at most four short fillers between (`мені`, `одну`, `карту`, `на`, `a`, `the`, …) and no punctuation: a comma or dash ends the clause, so «таро це фігня, давай краще кави» does not deal (#118). One-letter slips of long deal verbs still deal; a lore reply still deals. «будь ласка» / «please» is dropped first. A lore cue («що таке», «історія», «чому») earlier in the same clause blocks the deal. The other path is an imperative deal verb directly before a card noun (`карт[аиу]`, `cards?`). «Карта дня» / «card of the day» / `/taro day` is a one-card daily ask. Spread stems alone («розклад» = schedule, «тягнути», «ворожий») never deal, so the unnamed group gate (`services/gate.py`, reason `tarot`) stays closed on them. The persona forbids model-written spreads, so a parser miss never becomes fake prose cards.
- `/taro@mvsyukobot` runs. A mention of another bot stays silent, matching the other public commands.
- Handler: `telegram/handlers/commands.py`. The composition root injects the same `TarotSpreadService` used by phrase asks. The handler parses its args (`/taro day` → card of the day) and calls `TurnService.remember_tarot_spread`, so `/taro` spreads reach chat history like phrase asks.

## Moderation → Support (`MODERATION_CHAT_ID`)

- Hard blocklist hits (soft seed banter skipped) → public café nudge from `yuko/services/cafe_nudge.py` (varied copy; may lean on recent chat cues; sticker shy / warn-light / clown). Cooldown 30 minutes per user.
- `/report` (reply) → triage + staff keyboard (dismiss / warn / keyword / delete). This is the manual path when a person asks for help.
- `/moderate` (reply, and `/moderate@bot`) → Support **Block / No** (+ **Delete**) after triage; anyone who can post may use it. Needs a reply to a member's message, not the bot.
- **Flood** (many messages in a short window, groups) → automatic Support alert with deep link + quote, inline **Block / No** (+ **Delete** when rights allow). Block tries `banChatMember` and records a warn.
- Ordinary café chat stays conversation: a bare «Юко», a reply, a poll correction, or a tag on someone else's text does **not** auto-forward to Support. Photo/video asks stay on the vision path. Staff review needs `/report` or `/moderate`.

## Live UX / ops debt (pointer)

Project store checklist (not in git): `docs/yuko-live-ux-debt.md` under the MVS-BOT-20 Project store. Keep it current when live TEST finds UX or egress debt.

Known themes agents should not re-discover blindly:

- **`/tasks` keyboard** — one labeled row per task (**UA-first**, e.g. `Пауза · n` / `Скасувати · n`; EN i18n keys stay); tidy status lines (no cluttered `— —`); clear stale force-reply placeholders when listing or advancing setup.
- **Anime lookup** — rewrite path is AniList only. The public Jikan API was discontinued on 1 Oct 2026; live lookups, `/news`, and posters use AniList.
- **Posters** — AniList covers (verified Totoro/Mushishi).
- **Genshin catalog** — live path is **Project Amber** (`gi.yatta.moe`) only: current roster (Raiden, Furina, …) and character splash/icon PNGs. A catalog miss stays an honest miss — no genshin.dev / gsi.fly.dev chain, and an LLM-only answer is not a catalog hit. UA Cyrillic names (Альбедо, Ху Тао, Фуріна, Райден) and common case forms (фото Фуріни) resolve via `CatalogNameResolver` alias + nominative guesses + transliteration before index match. Character photo asks attach catalog media via the same Telegram `send_photo` path as anime posters. Photo captions use the café UA name when one exists (`Фуріна`); catalog search and API ids stay Latin.
- **Warhammer 40k catalog** — live path is **Wahapedia 11th-edition CSV** (`wahapedia.ru/wh40k11ed`) only: current datasheets (Guilliman, Captain Titus, Intercessor Squad, …). Wahapedia has no query API, so the client parses the public export. OpenHammer is a thinner Railway wrapper without art; Lexicanum’s API returned 403; Fandom is a lore wiki rather than the current unit roster. Datasheet pages have no unit portraits, so ordinary single-unit photo asks stay honest. UA names (Гілліман, Гіллімана, Абаддон) resolve via `CatalogNameResolver` before index match.
- **Catalog browse menu** — module map: [Catalog browse + cache](#catalog-browse--cache) (includes injected `CatalogBrowseCache` + `CatalogBrowseBusyLock`). Live Primarch portraits from `40k.gallery` / `artwork.40k.gallery` (Fandom `pageimages` CDN Cloudflare-blocked for Telegram attach). Genshin menus reuse Project Amber splash art; UA/EN «меню genshin» / «Меню для геншин» / «те саме для геншин» / roster phrasing open browse even without a name ping (named single-character photo asks stay on franchise attach). «Зроби меню карток таро» / «меню таро» open the Major Arcana pick grid (`tarot:cards`) from the in-process Rider–Waite deck, not a poll; spreads (also not polls) are under [Catalog browse + cache](#catalog-browse--cache). Cards never dump English Role/Edition/Loadout spam; UA faction labels fold curly apostrophes (`Emperor’s Children` → `Діти Імператора`).
- **Honkai: Star Rail catalog** — live path is **Project Yatta** (`sr.yatta.moe`) only: current playable roster (Kafka, Firefly, Castorice, Cyrene, …) and character splash/icon PNGs on the same host. A catalog miss stays an honest miss — no StarRailRes / Hakush / Fandom chain. StarRailRes is a GitHub JSON dump without a query API; Hakush.in did not resolve here; Honey Hunter is Cloudflare-walled; Fandom is a lore wiki; Enka is a player showcase. UA Cyrillic names (Кафка, Світлячок, Ахерон) and common case forms (фото Кафки) resolve via `CatalogNameResolver` before index match. Character photo asks attach catalog media via the same Telegram `send_photo` path as anime posters. Splash PNGs over Telegram’s 5 MB URL cap fall back to the medium icon.
- **Steam game lookup** — live path is the public **Steam store** (`store.steampowered.com`) only: `/api/storesearch/` to resolve a UA/EN name, then `/api/appdetails` for name, public price, platforms, short description, and header/capsule image. No Steam Web API key. A miss stays an honest miss — no SteamSpy / CheapShark chain, and an LLM-only answer is not a store hit. UA titles (Відьмак 3, Елден Рінг, Кіберпанк) resolve via `CatalogNameResolver` alias + transliteration before search. Header image attaches on a store hit via the same Telegram `send_photo` path as anime posters. UA captions use the café name when one exists (`Елден Рінг`); store search stays on the English alias. UA price copy uses `грн`. The café menu currency wording is unchanged.
- **Steam news** — `/news` stays anime. Free-text «новини Steam», «що нового в іграх», and a Steam row on the anime news board open a pick/detail/back menu of official headlines. Named asks («новини Відьмак 3») resolve through the existing store lookup, then that app's official RSS (`/feeds/news/app/{appid}/?l=ukrainian&cc=UA`, English otherwise). The unnamed board is seeded from games people already ask (Witcher 3, Hades, Elden Ring, Cyberpunk, and similar) and merged by date — not all of Steam. Empty or English-only feeds are stated honestly. The reply model can also call the same `steam_news` tool during a turn. Unfiltered `GetNewsForApp` and the global `/feeds/news/` board are not used. Free-text Steam news must not fall through to DuckDuckGo.
- **Ambiguous names** — `entity_lookup` chains exact franchise name → Steam → weaker franchise hit → anime → web; do not build a catalog embedding index for this. A partial catalog token such as Hades → Hades Breaching Drill must not hide the Steam game.
- **Polls** — a free-text ask such as «зроби опитування» or «зроби опитування хто з них краще» drafts a UA question and 2–6 options from recent chat, then shows Send / Fix / Cancel. A clear «меню з кнопочками» ask (text, buttons, optional photo) uses that same draft menu. Named catalog menus stay on catalog browse, including «меню карток таро». A catalog-menu ask is not `poll_create`, even when the classifier is unsure. The poll path runs before the reply model, so Yuko does not claim a poll was sent or say she cannot make buttons. When the ask includes a photo and a catalog or anime image is found, the draft goes out as a photo with caption and buttons. A later «а як же …?» that adds an option republishes the updated menu. Callback copy follows the draft language (café default Ukrainian unless the user saved English), even when Telegram `language_code=en`. A correction that starts with «Питання:» keeps that prefix out of the poll question. The native `sendPoll` goes out only after confirm, unless the ask already gave the exact question and options. Polls are non-anonymous when Telegram allows it. One open draft per user. A 90-second cooldown blocks an accidental repeat of the same ask or the same draft; a different new poll request is allowed. Poll confirmation and cooldown copy follow the draft or turn language.
- **Language** — ~99% real traffic is Ukrainian; prefer UA for user-facing `/tasks` and similar UX examples; keep EN catalogs working. Slash commands in groups use saved `preferred_language`, else UA even when Telegram `language_code=en`. Explicit `/language en` still wins. Watch setup and `/tasks` callbacks keep the watch-flow language the same way poll and menu callbacks keep their draft or board language.

## Out of scope for drive-by changes

- Do not read env ad hoc outside `ConfigLoader`.
- Do not introduce free-threaded Python or a second ORM beside SQLAlchemy async for the rewrite.

## Keeping this doc alive

When you change a **boundary** (new layer dependency, new injected collaborator in `app.build_runtime`, new browse/metrics module), update the matching section here in the same PR. Do not dump file inventories; name the module and what it owns.

When you change **behavior** a person can ask, tap, or receive (command, menu, lookup, moderation, memory, café gesture, or similar), update [`capabilities.md`](capabilities.md) in the same PR.
