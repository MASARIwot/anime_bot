# Yuko — Anime Café Telegram Bot

Yuko is a Japanese-themed anime fan bot for a Telegram group, tied to a real anime-themed coffee shop. She chats casually, knows the menu, fetches anime news, remembers regulars long-term, and can look at photos and short video clips — all orchestrated by a LangGraph agent using OpenAI GPT-4o-mini as her brain.

---

## Requirements

- Python 3.13
- [ffmpeg](https://ffmpeg.org/) on PATH (used to extract keyframes from video clips)
- A Telegram bot token ([create one via @BotFather](https://t.me/BotFather))
- An OpenAI API key

---

## Setup

### 1. Clone / navigate to the project

```bash
cd anime_bot
```

### 2. Create a virtual environment (recommended)

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install .
```

This reads all dependencies from `pyproject.toml` automatically.

### 4. Configure environment

Copy the example env file and fill in your tokens:

```bash
cp .env .env.local  # optional — or just edit .env directly
```

Edit `.env` (see `.env.example`):

```
BOT_TOKEN=your_telegram_bot_token_here
OPENAI_API_KEY=your_openai_api_key_here
ADMIN_IDS=123456789
FEEDBACK_CHAT_ID=-100123456789
MODERATION_CHAT_ID=-100123456789
```

### 5. Set your Telegram admin ID

`ADMIN_IDS` accepts a comma-separated list of Telegram user IDs (e.g. `ADMIN_IDS=123456789,987654321`).
To find your ID, forward any message to [@userinfobot](https://t.me/userinfobot).

`FEEDBACK_CHAT_ID` and `MODERATION_CHAT_ID` are the chat IDs where `/idea` feedback and
`/report` moderation cases get forwarded, respectively.

---

## Run

```bash
python main.py
```

Yuko will print `Yuko is online 🌸` and start polling Telegram.

The rewrite stays beside this process. Start it only when Postgres settings are present:

```bash
python -m yuko.main
```

Copy the current SQLite history into Postgres once, before the rewrite takes over. Set `IMPORT_ORIGIN_CHAT_ID` to the café chat where old warns were recorded. The source may be `data/yuko.db` or a JSON export of the same tables. A second run leaves the imported rows unchanged.

```bash
python -m yuko.importer data/yuko.db
```

---

## Project structure

```
anime_bot/
├── main.py               # entry point, initializes the SQLite DB on startup
├── config.py             # env-driven tokens, admin IDs, rate limits, sticker IDs
├── persona.py            # system prompt builder (persona + vibe + long-term memories)
├── pyproject.toml        # project metadata and dependencies
├── .env                  # secrets (never commit this)
├── agent/                # LangGraph agent: routes, gates, and answers every message
│   ├── graph.py          # builds and compiles the StateGraph
│   ├── state.py          # AgentState TypedDict passed between nodes
│   ├── runtime_state.py  # in-memory sticker/reply cooldown trackers
│   ├── text_utils.py     # trigger keywords, message/media text extraction
│   ├── telegram_media.py # photo/video download helpers
│   └── nodes/            # moderate → gate → recall → vibe → route_intent → tools → respond → persist
├── handlers/
│   ├── commands.py       # /start /menu /news /search /dontreadme /readmeplease /idea /report /privacy
│   ├── admin.py          # /menu_add /menu_remove /menu_price /menu_show_admin + report actions
│   └── messages.py       # thin Telegram plumbing — delegates to agent/graph.py
├── services/
│   ├── db.py             # SQLite schema + connection helper (data/yuko.db)
│   ├── coffee.py / coffee_data.py       # menu (DB-backed) + static pairings/extras
│   ├── moderation.py / moderation_data.py  # blocklist/warns (DB-backed) + lemma matching
│   ├── memory.py         # facts, chat history and group log (DB-backed)
│   ├── vector_memory.py  # OpenAI embeddings + cosine-similarity long-term recall
│   ├── video.py          # ffmpeg keyframe extraction for video understanding
│   ├── anime.py          # Jikan API fetcher for anime search/airing shows
│   ├── web_search.py     # DuckDuckGo web search
│   └── users.py          # opt-out state (DB-backed)
└── tests/                # pytest suite for db, memory, moderation, gate/routing
```

---

## User commands

| Command | Description |
|---|---|
| `/start` | Intro message + your Telegram ID |
| `/help` | Full explanation of what Yuko can do |
| `/menu` | Full menu with prices |
| `/news` | Currently airing anime (via Jikan API) |
| `/search <query>` | Web search (current info/news with sources) |
| `/dontreadme` | Opt out — Yuko ignores your messages |
| `/readmeplease` | Opt back in |
| `/idea <text>` | Send feedback or an idea to the café team |
| `/privacy` | Privacy policy — what is collected and how to opt out |

## Admin commands

> Only users listed in `ADMIN_IDS` can use these.

| Command | Format | Example |
|---|---|---|
| Add item | `/menu_add section \| Name \| price \| desc` | `/menu_add cold \| Iced Raf \| 115 \| Cream espresso, chilled` |
| Remove item | `/menu_remove section \| Name` | `/menu_remove coffee \| Hot Milk` |
| Update price | `/menu_price section \| Name \| new_price` | `/menu_price coffee \| Espresso \| 55` |
| View full menu | `/menu_show_admin` | — |

Sections: `coffee` · `tea` · `cold`

---

## Production deployment

There are two practical options depending on your setup.

---

### Option A — systemd on a Linux VPS (simplest)

Best if you have a cheap VPS (Hetzner, DigitalOcean, etc.) and don't need containers.

**1. Copy files to the server**

```bash
scp -r anime_bot ubuntu@your-server-ip:/home/ubuntu/
```

**2. Set up the environment**

```bash
ssh ubuntu@your-server-ip
cd anime_bot
sudo apt-get update && sudo apt-get install -y ffmpeg
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # generated by pip-compile, see below
cp .env.example .env              # fill in BOT_TOKEN, OPENAI_API_KEY, ADMIN_IDS, etc.
```

**3. Create `/etc/systemd/system/yuko.service`**

```ini
[Unit]
Description=Yuko Telegram Bot
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/anime_bot
EnvironmentFile=/home/ubuntu/anime_bot/.env
ExecStart=/home/ubuntu/anime_bot/.venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

**4. Enable and start**

```bash
sudo systemctl daemon-reload
sudo systemctl enable yuko
sudo systemctl start yuko
sudo systemctl status yuko
```

**View logs:**

```bash
journalctl -u yuko -f
```

**Deploy an update:**

```bash
git pull          # or scp new files
sudo systemctl restart yuko
```

---

### Option B — Docker Compose (recommended if you already use Docker)

`Dockerfile` and `docker-compose.yml` are included in the project.

> **Persistence note**: `data/yuko.db` only survives restarts if `/app/data` is bound to real
> disk on the host. This works out of the box on a Droplet/VPS running `docker compose`
> (see `docker-compose.yml`'s `./data:/app/data` mount). Managed container platforms like
> DigitalOcean App Platform typically do **not** persist local volumes across redeploys —
> if you deploy there, plan on the DB resetting per deploy until you move to a host with a
> real disk mount.

#### B1) Local build-only run (no registry)

**Build and start:**

```bash
docker compose up -d --build
```

**View logs:**

```bash
docker compose logs -f
```

**Deploy an update:**

```bash
docker compose up -d --build
```

The `data/` folder is mounted as a volume — menu and user memory survive restarts and rebuilds.

**Stop:**

```bash
docker compose down
```

#### B2) Publish image to Docker Hub and deploy on server

Use this when your Linux server should pull a prebuilt image.

**1. Login to Docker Hub (local machine):**

```bash
docker login
```

**2. Build and tag image (local machine):**

```bash
docker build -t <dockerhub-username>/anime-bot:latest .
docker tag <dockerhub-username>/anime-bot:latest <dockerhub-username>/anime-bot:1.0.0
```

**3. Push tags (local machine):**

```bash
docker push <dockerhub-username>/anime-bot:latest
docker push <dockerhub-username>/anime-bot:1.0.0
```

**4. Update compose on server to use image (not build):**

```yaml
services:
    hana:
        image: <dockerhub-username>/anime-bot:latest
        restart: unless-stopped
        env_file: .env
        volumes:
            - ./data:/app/data
```

**5. Deploy on server:**

```bash
docker compose pull
docker compose up -d
docker compose logs -f
```

**6. Deploy next release:**

```bash
# local
docker build -t <dockerhub-username>/anime-bot:1.0.1 .
docker tag <dockerhub-username>/anime-bot:1.0.1 <dockerhub-username>/anime-bot:latest
docker push <dockerhub-username>/anime-bot:1.0.1
docker push <dockerhub-username>/anime-bot:latest

# server
docker compose pull
docker compose up -d
```

Keep `.env` only on the server. Do not commit secrets.

---

### Locking dependencies before deploy

Always compile a pinned lockfile before deploying so the server installs exact versions:

```bash
pip install pip-tools
pip-compile pyproject.toml -o requirements.txt
```

Commit `requirements.txt`. To update later:

```bash
pip-compile --upgrade pyproject.toml -o requirements.txt
```

---

## Notes

- All persistent state (menu, blocklist, warns, opt-outs, per-user facts/history, group chat
  log, and long-term memory embeddings) lives in `data/yuko.db` (SQLite), created automatically
  on first run with default menu/blocklist seeded.
- To add stickers: forward a sticker to [@idstickerbot](https://t.me/idstickerbot) to get its file ID, then add it to `STICKERS` in `config.py`.
- Jikan API is free with no key required (~3 req/sec rate limit).
- Video understanding (frame extraction) requires `ffmpeg` on PATH; clips over 15MB or 45s are
  skipped to bound cost/latency — see `services/video.py`.

## Running tests

```bash
pip install -e ".[dev]"
make test        # or: pytest
```

Repository and migration tests for the `yuko` package need Postgres. Set
`DATABASE_URL` to a Postgres database, for example
`postgresql+asyncpg://yuko:yuko@localhost:5432/yuko_test`. The current bot
still starts with `python main.py`.
