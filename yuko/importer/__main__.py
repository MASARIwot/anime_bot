"""Run the cutover importer: python -m yuko.importer [source-path]."""

from __future__ import annotations

import argparse
import asyncio
import sys

from yuko.db.migrate import prepare_schema
from yuko.db.pool import create_engine, create_session_factory, dispose_engine
from yuko.importer.service import HistoryImportError, HistoryImporter
from yuko.settings import ConfigLoader, SettingsError


async def _run(source_path: str | None) -> int:
    try:
        config = ConfigLoader.from_environment()
    except SettingsError:
        print("configuration is incomplete", file=sys.stderr)
        return 1
    engine = create_engine(config)
    try:
        await prepare_schema(engine, config.database_url)
        sessions = create_session_factory(engine)
        result = await HistoryImporter(config, sessions).run(source_path)
        print(result.summary())
        return 0
    except HistoryImportError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        await dispose_engine(engine)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the current SQLite history into Postgres")
    parser.add_argument("source", nargs="?", default=None, help="SQLite database or JSON export")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args.source))


if __name__ == "__main__":
    raise SystemExit(main())
