from types import SimpleNamespace

import pytest

from agent.nodes import route_intent as route_intent_module


def make_message(text):
    return SimpleNamespace(
        text=text,
        caption=None,
        reply_to_message=None,
        photo=None,
        video=None,
        animation=None,
        document=None,
    )


@pytest.mark.asyncio
async def test_route_intent_falls_back_to_web_search_on_keyword(monkeypatch):
    async def fake_classify(text, chat_context=""):
        return "none", None

    monkeypatch.setattr(route_intent_module, "_classify", fake_classify)

    state = {
        "message": make_message("погугли новини аніме"),
        "text": "погугли новини аніме",
        "bot": None,
    }
    result = await route_intent_module.route_intent(state)
    assert result["intent"] == "web_search"
    assert result["intent_query"]


@pytest.mark.asyncio
async def test_route_intent_maps_classifier_intents(monkeypatch):
    async def fake_classify(text, chat_context=""):
        return "airing", None

    monkeypatch.setattr(route_intent_module, "_classify", fake_classify)
    state = {
        "message": make_message("що зараз виходить?"),
        "text": "що зараз виходить?",
        "bot": None,
    }
    result = await route_intent_module.route_intent(state)
    assert result["intent"] == "anime_airing"


@pytest.mark.asyncio
async def test_route_intent_defaults_to_none_for_casual_chat(monkeypatch):
    async def fake_classify(text, chat_context=""):
        return "none", None

    monkeypatch.setattr(route_intent_module, "_classify", fake_classify)

    state = {
        "message": make_message("яка кава смачніша?"),
        "text": "яка кава смачніша?",
        "bot": None,
    }
    result = await route_intent_module.route_intent(state)
    assert result["intent"] == "none"
