# Agent notes

Read **[`docs/architecture.md`](docs/architecture.md)** for product intent, stack defaults, and module boundaries (accurate to code on `main`).

Operator runbook: **[`README.md`](README.md)** (Compose + `.env` from `.env.example`).

Dependency source of truth: **`pyproject.toml`** (ranges). Docker/CI install **`requirements.txt`** (pinned). There is no `project.toml`.

Prefer changing `yuko/` for new behavior. The legacy SQLite bot (`main.py`, `agent/`, `handlers/`, `services/`) is still the image `CMD` and still tested — do not delete it until cutover.
