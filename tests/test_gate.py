from types import SimpleNamespace

import pytest

from agent.nodes.gate import gate


def make_message(text, reply_to_message=None, entities=None, chat_id=555):
    return SimpleNamespace(
        text=text,
        reply_to_message=reply_to_message,
        entities=entities or [],
        caption_entities=[],
        chat=SimpleNamespace(id=chat_id),
    )


@pytest.mark.asyncio
async def test_gate_replies_to_direct_name_mention():
    state = {
        "message": make_message("Юко привіт"),
        "bot_id": 999,
        "text": "Юко привіт",
    }
    result = await gate(state)
    assert result["should_reply"] is True
    assert result["reply_trigger"] == "direct"


@pytest.mark.asyncio
async def test_gate_tolerates_common_name_typo():
    # "youko" is a common misspelling of "yuko" and must still trigger a reply.
    state = {
        "message": make_message("youko what is on photo"),
        "bot_id": 999,
        "text": "youko what is on photo",
    }
    result = await gate(state)
    assert result["should_reply"] is True
    assert result["reply_trigger"] == "direct"


@pytest.mark.asyncio
async def test_gate_ignores_unrelated_message():
    state = {
        "message": make_message("just chatting about the weather"),
        "bot_id": 999,
        "text": "just chatting about the weather",
    }
    result = await gate(state)
    assert result["should_reply"] is False


@pytest.mark.asyncio
async def test_gate_replies_when_reply_to_bots_message():
    bot_message = SimpleNamespace(message_id=42, from_user=SimpleNamespace(id=999))
    state = {
        "message": make_message("what do you mean?", reply_to_message=bot_message),
        "bot_id": 999,
        "text": "what do you mean?",
    }
    result = await gate(state)
    assert result["should_reply"] is True


@pytest.mark.asyncio
async def test_gate_replies_on_mention_entity():
    state = {
        "message": make_message(
            "@yuko_bot what's up", entities=[SimpleNamespace(type="mention")]
        ),
        "bot_id": 999,
        "text": "@yuko_bot what's up",
    }
    result = await gate(state)
    assert result["should_reply"] is True
