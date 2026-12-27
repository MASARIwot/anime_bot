# Yuko — Anime Café Telegram Bot

Yuko is a **Postgres-backed, multi-chat** anime café Telegram bot (Ukrainian + English). The production-shaped path is the rewrite under `yuko/`: **PydanticAI** for model calls, **aiogram 3** for Telegram, and application services for the turn pipeline.

She chats casually, knows the café menu, fetches anime info, remembers regulars per chat, and can look at photos and short video clips.

> Coding agents: start with [`docs/architecture.md`](docs/architecture.md) and [`docs/capabilities.md`](docs/capabilities.md). Update those docs in the same change as a matching boundary or behavior change.

---

## Requirements

- Python **3.13** (GIL; see `requires-python` in `pyproject.toml`)
- [ffmpeg](https://ffmpeg.org/) on `PATH` (video keyframes)
- A Telegram bot token ([@BotFather](https://t.me/BotFather))
- An OpenAI API key
- Docker Compose (recommended) **or** a local Postgres 16 for host-side runs

---

## How to run (recommended): Compose

Compose runs the rewrite (`python -m yuko.main`) beside **Postgres 16**. Compose injects `DATABASE_URL` for the `postgres` service — you do **not** need an external database URL for the default stack.

```bash
cp .env.example .env
# fill required vars (see below)
# Shared with MVS-Index so Yuko can read the public stock API internally.
docker network create mvs-shared
docker compose up -d --build
docker compose logs -f yuko
```

Stop (keeps the Postgres volume):

```bash
docker compose down
```

On a server with the published image (`oleksandrtretiak/anime-bot:latest`):

```bash
cp .env.example .env   # secrets on the server only
docker compose pull && docker compose up -d
# or: make deploy
```

### GitHub Actions → OVH test VPS

Workflow: [`.github/workflows/deploy-ovh.yml`](.github/workflows/deploy-ovh.yml). After **Docker Publish** succeeds for a push to `main`, the job waits until `oleksandrtretiak/anime-bot:<short-sha>` exists, then deploys that commit to the OVH test VPS. Manual dispatch is still available. DigitalOcean production is out of scope.

Auto-deploy is always on; there is no feature-flag variable. Setup:

1. GitHub Environment `ovh-test` (optional: required reviewers or a wait timer).
2. Secrets on that environment (or as repository secrets): `OVH_SSH_HOST`, `OVH_SSH_USER`, `OVH_SSH_KEY`, `OVH_SSH_KNOWN_HOSTS`. If any is missing, the deploy run fails.
3. Optional manual run: **Actions → Deploy OVH (test) → Run workflow**, with `confirm_target` = `ovh-test`.

A green Deploy OVH run means the VPS was updated. A run that cannot deploy (Docker Publish failed, missing secrets, bad confirmation) fails instead of skipping. Docker Publish runs for tags do not start the deploy workflow.

The job SSHs to the VPS, optionally syncs `docker-compose.yml`, pulls the published SHA image, retags it as `:latest` for Compose, then recreates service `yuko`. The server `.env` stays on the VPS only.

---

## Environment

Copy `.env.example` → `.env`. **Chat titles/names are free-form and ignored for routing — only numeric Telegram IDs matter.**

### Required for the rewrite (Compose / `python -m yuko.main`)

| Variable | Purpose |
|---|---|
| `BOT_TOKEN` | Telegram bot token |
| `OPENAI_API_KEY` | OpenAI API key |
| `ADMIN_IDS` | Comma-separated Telegram **user** IDs (admins) |
| `MODERATION_CHAT_ID` | Numeric chat ID for `/report` cases |
| `MAINTENANCE_CHAT_ID` | Numeric chat ID for maintenance notices and operator `/stats` |
| `ALARM_CHAT_ID` | Numeric chat ID for alarm / membership notices |

### Optional

| Variable | Purpose |
|---|---|
| `FEEDBACK_CHAT_ID` | `/idea` destination; defaults to `MAINTENANCE_CHAT_ID` |
| `CHAT_MODEL` / `CLASSIFY_MODEL` / `TRANSLATE_MODEL` / `EMBEDDING_MODEL` | Model overrides (defaults: `gpt-6-luna` chat, classify, and translate; `text-embedding-3-small` embeddings). Chat, classify, and translate use reasoning effort `none`. |
| `MODEL_TIMEOUT_SECONDS` / `MODEL_MAX_RETRIES` / `AGENT_DEADLINE_SECONDS` | OpenAI per-request timeout (default `25`), retry cap (default `1`, max `3`), and whole-agent-run deadline (default `45`, must be ≥ the timeout). A missed deadline sends the fallback reply with an owner-bound «Ще раз» button instead of holding the chat. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Compose Postgres credentials (default `yuko`); keep in sync if changed |
| `STICKER_CATALOG_OVERRIDE` | Optional path to a sticker catalog JSON (file_ids are bot-scoped; refresh via `python -m yuko.tools.resolve_stickers --token …` or `--dump`) |
| `IMPORT_ORIGIN_CHAT_ID` / `IMPORT_SOURCE_PATH` | One-shot SQLite→Postgres importer |
| `GENSHIN_API_BASE` | Genshin catalog host (default `https://gi.yatta.moe/api/v2/en`; no auth) |
| `GENSHIN_ASSET_BASE` | Genshin character/weapon image CDN (default `https://gi.yatta.moe/assets/UI`) |
| `WARHAMMER40K_API_BASE` | Warhammer 40k catalog host (default `https://wahapedia.ru/wh40k11ed`; Wahapedia CSV export, no auth) |
| `STARRAIL_API_BASE` | Honkai: Star Rail catalog host (default `https://sr.yatta.moe/api/v2/en`; Project Yatta, no auth) |
| `STARRAIL_ASSET_BASE` | Star Rail character/light-cone image CDN (default `https://sr.yatta.moe/hsr/assets/UI`) |
| `STEAM_STORE_BASE` | Steam store host for game lookup (default `https://store.steampowered.com`; public storesearch/appdetails, no API key) |
| `ANILIST_API_URL` | AniList GraphQL endpoint for rewrite anime lookup (default `https://graphql.anilist.co`) |
| `STOCK_API_URL` | MVS-Index public read API (default `http://api:8000` on Docker network `mvs-shared`). Yuko GETs prices, index, and digest only |

`DATABASE_URL` is set by Compose to the in-stack Postgres. Set it yourself only for host-side rewrite runs, pytest, or the importer (example in `.env.example`).

Find a user ID by forwarding a message to [@userinfobot](https://t.me/userinfobot). For a group/channel ID, use a bot that reports chat IDs or check Telegram client APIs — the title string alone is not enough.

Missing required rewrite settings fail startup (validated in `yuko.settings.ConfigLoader`).

---

## Install / dependency source of truth

| File | Role |
|---|---|
| **`pyproject.toml`** | Source of truth for project metadata and dependency ranges (`requires-python = ">=3.13,<3.14"`). There is no `project.toml`. |
| **`requirements.txt`** | Pinned lockfile from `pip-compile pyproject.toml -o requirements.txt`. **Docker and CI install from this file.** |

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # runtime (matches Docker/CI)
pip install -r requirements.txt && pip install pytest pytest-asyncio   # tests
# optional editable/dev extras when the setuptools backend allows:
# pip install -e ".[dev]"
```

Refresh the lockfile after changing `pyproject.toml`:

```bash
pip install pip-tools
pip-compile pyproject.toml -o requirements.txt
```

---

## Host-side rewrite (without Compose)

You need Postgres reachable at `DATABASE_URL`, plus the required env vars above.

```bash
pip install -r requirements.txt
python -m yuko.main
```

One-shot import from the pre-rewrite SQLite DB (optional):

```bash
python -m yuko.importer data/yuko.db
```

---

## Tests

```bash
pip install -r requirements.txt
pip install pytest pytest-asyncio
# Repo/migration tests need Postgres, e.g.:
export DATABASE_URL=postgresql+asyncpg://yuko:yuko@localhost:5432/yuko_test
export BOT_TOKEN=dummy OPENAI_API_KEY=sk-dummy
pytest -q
# or: make test   # expects .venv/bin/pytest
```

CI (`.github/workflows/ci.yml`) uses Python 3.13, installs `requirements.txt`, and runs pytest against a Postgres 16 service.

---

## Project layout (short)

```
anime_bot/
├── pyproject.toml          # dependency ranges (source of truth)
├── requirements.txt        # pinned install for Docker/CI
├── docker-compose.yml      # rewrite bot + Postgres 16
├── Dockerfile              # CMD = python -m yuko.main
├── docs/architecture.md    # product intent, stack, boundaries (for humans + LLMs)
├── docs/capabilities.md    # what Yuko can do today, English (for humans + LLMs)
├── docs/capabilities.uk.md # the same page in Ukrainian (default for /capabilities)
├── yuko/                   # rewrite: settings, domain, repos, services, telegram, agents
└── tests/                  # tests/yuko/ + entrypoint guard
```

---

## Commands (product)

| Command | Description |
|---|---|
| `/start` | Intro + your Telegram ID |
| `/help` | Phrase examples, then the commands |
| `/menu` | Café menu |
| `/news` | Currently airing anime (AniList) |
| `/search <query>` | Web search with sources |
| `/dontreadme` / `/readmeplease` | Privacy opt-out / opt-in |
| `/idea <text>` | Feedback to the café team |
| `/privacy` | Privacy policy |
| `/report` | Report a message for moderation |
| `/docs` | Publish architecture docs to Telegraph (any chat); linked pages when the document is long |
| `/capabilities` | Publish what Yuko can do to Telegraph (any chat); Ukrainian by default, `/capabilities en` for English; linked pages when the document is long |
| `/taro` | Deal a three-card tarot spread (any chat); `/taro day` deals the card of the day |

Admin menu CRUD (`/menu_add`, `/menu_remove`, `/menu_price`, …) is limited to `ADMIN_IDS`. Operator `/stats` is limited to `ADMIN_IDS` inside `MAINTENANCE_CHAT_ID`.

---

## Deeper docs

- [`docs/architecture.md`](docs/architecture.md) — rewrite intent, stack defaults, module boundaries. `/docs` publishes this file to Telegraph from any chat; Mermaid fences become Instant View images. A document longer than Telegraph's 64 KiB UTF-8 page cap continues on linked pages, and after a restart the same first and linked pages are reused.
- [`docs/capabilities.md`](docs/capabilities.md) — what Yuko can do today: commands, menus, lookups, moderation, memory, café, tarot menu and spreads. `/capabilities` publishes this file in English, or its Ukrainian twin [`docs/capabilities.uk.md`](docs/capabilities.uk.md) by default, to Telegraph from any chat, with the same linked-page split when needed.
- [`AGENTS.md`](AGENTS.md) — short pointer for coding agents
- `.env.example` — full env template with comments
- `yuko/settings.py` — validated settings and `ConfigLoader`
- `docker-compose.yml` — bot + Postgres wiring
