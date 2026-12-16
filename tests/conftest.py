import pytest


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Redirect the SQLite file used by services/db.py to a per-test temp path."""
    from services import db as db_module

    monkeypatch.setattr(db_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db_module, "DB_PATH", tmp_path / "test.db")
    yield


@pytest.fixture(autouse=True)
def reset_runtime_state():
    """Clear in-memory cooldown trackers between tests."""
    from agent import runtime_state

    runtime_state._last_sticker.clear()
    runtime_state._last_reply.clear()
    runtime_state._bot_messages.clear()
    try:
        from yuko.telegram.media import recent_media_cache

        recent_media_cache().clear()
    except Exception:
        pass
    yield
