from __future__ import annotations

from yuko.integrations.models import ModelClient, ModelRole
from yuko.settings import ConfigLoader


def test_model_client_routes_roles_and_overrides(settings: ConfigLoader) -> None:
    client = ModelClient(settings)
    assert client.model_name_for(ModelRole.CHAT) == "gpt-4o-mini"
    assert client.model_name_for(ModelRole.CLASSIFY) == settings.classify_model
    assert client.model_name_for(ModelRole.TRANSLATE) == settings.translate_model
    assert client.model_name_for(ModelRole.EMBEDDING) == "text-embedding-3-small"
    assert client.model_name_for(ModelRole.CHAT, "gpt-4.1") == "gpt-4.1"

    chat = client.model_for(ModelRole.CHAT)
    classify = client.model_for(ModelRole.CLASSIFY)
    assert chat.model_name == "gpt-4o-mini"
    assert classify.model_name == "gpt-4o-mini"
    assert client.model_for(ModelRole.CHAT) is chat
    stronger = client.model_for(ModelRole.CHAT, "gpt-4.1")
    assert stronger.model_name == "gpt-4.1"
