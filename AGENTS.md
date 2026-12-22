# Agent notes

Read **[`docs/architecture.md`](docs/architecture.md)** for product intent, stack defaults, and module boundaries (accurate to code on `main`).

Read **[`docs/capabilities.md`](docs/capabilities.md)** for what Yuko can do today (accurate to code on `main`). `/capabilities` publishes that file to Telegraph in any chat, the same way `/docs` publishes architecture.

When you change a **boundary** (new layer dependency, new injected collaborator in `app.build_runtime`, new browse/metrics module), update `docs/architecture.md` in the same PR.

When you change **behavior** a person can ask, tap, or receive (command, menu, lookup, moderation, memory, café gesture, or similar), update `docs/capabilities.md` in the same PR.

Operator runbook: **[`README.md`](README.md)** (Compose + `.env` from `.env.example`).

Dependency source of truth: **`pyproject.toml`** (ranges). Docker/CI install **`requirements.txt`** (pinned). There is no `project.toml`.

Prefer changing `yuko/` for new behavior. The legacy SQLite bot (`main.py`, `agent/`, `handlers/`, `services/`) is still the image `CMD` and still tested — do not delete it until cutover.

Live UX / egress debt (e.g. `/tasks` keyboard, Jikan vs AniList posters, Genshin catalog flakiness) is summarized under **Live UX / ops debt** in [`docs/architecture.md`](docs/architecture.md); the durable checklist lives in the Project store as `docs/yuko-live-ux-debt.md`. Prefer Ukrainian for user-facing `/tasks` examples (~99% traffic); keep EN i18n working.
